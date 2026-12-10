"""Tests of pipeline/rotation_report.py: the addon table, observed target lifetimes, per-cast scores against the
gear model, and the Zul'Farrak comparison when the local exports exist."""
import json
from pathlib import Path
import unittest

import local_data

ROOT = Path(__file__).resolve().parents[1]
import checkout_paths  # noqa: F401  (pipeline/ and model/ on the import path)
import rotation_report as rr
from test_model_modes import inputs_file, m


class RotationComparison(unittest.TestCase):
    def test_addon_data_names_profiles_and_their_timers(self):
        result = dict(zone="Zul'Farrak", level=48, snapshot=22, combat_levels=[47], profiles={
            "Gahz'rilla": dict(priority=[rr.CRUSADER, rr.JUDGE, rr.FURY], reserve=False, pulls=[{}]),
            "5+ attackers": dict(priority=[rr.JUDGE, rr.GROUND, "Consecration (Rank 1)", rr.SHIELD], reserve=True,
                                 pulls=[{}, {}])})
        spells = {rr.CRUSADER: dict(spell_id=1, cooldown=None, gcd=1.5, duration=30, judgement_duration=40),
                  rr.JUDGE: dict(spell_id=2, cooldown=8, gcd=0, duration=None),
                  rr.FURY: dict(spell_id=3, cooldown=None, gcd=1.5, duration=None),
                  rr.GROUND: dict(spell_id=4, cooldown=8, gcd=1.5, duration=None),
                  rr.SHIELD: dict(spell_id=5, cooldown=10, gcd=1.5, duration=10)}
        consts = dict(character=dict(guid="Player-1"))
        table = rr.addon_data(result, consts, spells)
        boss, pack = table["profiles"]
        self.assertEqual((boss["kind"], boss["pulls"]), ("boss", 1))
        self.assertEqual((pack["min"], pack["max"], pack["reserve_shield"]), (5, 99, True))
        self.assertEqual(pack["priority"], [rr.JUDGE, rr.GROUND, rr.SHIELD])
        self.assertEqual(pack["lower_ranks"], ["Consecration (Rank 1)"])
        self.assertFalse(table["spells"][rr.JUDGE]["gcd"])
        self.assertEqual(table["spells"][rr.FURY]["duration"], 30)
        self.assertEqual(table["spells"][rr.GROUND]["duration"], 8)
        self.assertEqual(table["spells"][rr.CRUSADER]["judgement_duration"], 40)
        self.assertEqual((table["guid"], table["level"], table["snapshot_id"]), ("Player-1", 48, 22))
        self.assertEqual(table["known"], sorted(spells))
        self.assertIn("FPLRotationData", "FPLRotationData = " + rr.gear.lua(table))
        del spells[rr.SHIELD]
        with self.assertRaisesRegex(ValueError, "spellbook has no Holy Shield"):
            rr.addon_data(result, consts, spells)

    def test_execute_and_consecration_use_observed_target_lifetimes(self):
        target = dict(first=0, last=3, death=3, health=[dict(t=2, hp=10, max_hp=100)])
        trace = dict(length=4, targets={"a": target, "b": {**target, "first": 1, "last": 4, "death": None,
                                                         "health": []}},
                     casts=[dict(t=0, name=rr.GROUND)], carry_in=dict(last_casts={}),
                     damage=[dict(t=1.025, name=rr.GROUND, target="a"), dict(t=2.03, name=rr.GROUND, target="b")])
        counts, execute = rr.opportunities(trace)
        self.assertEqual(counts, [(0, 1), (1, 2), (3.001, 1), (4, 0)])
        self.assertEqual(execute, [(2, 3.001)])
        coverage = rr.ground_coverage([trace])
        self.assertEqual(coverage["seen"], [2, 0])
        self.assertLess(coverage["fraction"][0], 1)

    def test_action_scores_reproduce_the_gear_models_per_cast_coefficients(self):
        data = inputs_file()
        encounter = dict(N_MOBS=3, CONS_UPTIME=0.75)
        spells = {rr.SHIELD: {}, rr.CRUSADER: {"tooltip": "increasing Holy damage taken by up to 127"}}
        fields, direct, evidence = rr.calibrate(m, data, encounter, spells)
        inputs = rr.gear.model_modes.merged(m, data, "buff_independent")[0]
        run = m.model(c=inputs["CHAR"], t=inputs["TALENTS"], f=inputs["FIGHT"], a=inputs["ASSUMPTIONS"],
                      MANA_LIMITED=False, only_stamina_weight=True, **encounter)
        self.assertAlmostEqual(direct[rr.STRIKE][0], run["parts"]["holy_strike"] * inputs["ASSUMPTIONS"]["HSTRIKE_CD"])
        self.assertAlmostEqual(fields["consecration_primary_threat_per_tick"] * 3 * 0.75, run["parts"]["consecration"])
        self.assertTrue(0 < evidence["conditional_block"] < 1)
        self.assertGreater(fields["shield_prevention_per_proc"], 0)

    def test_real_zulfarrak_rotation_comparison_when_local_exports_exist(self):
        current = ROOT / "inputs" / "fpl_rotation_level48_zulfarrak.json"
        reference = ROOT / "inputs" / "fpl_inputs_zulfarrak_2026-12-09.json"
        c = rr.gear.fe.load_constants()
        sv = Path(local_data.saved_variables(c))
        if not (current.is_file() and reference.is_file() and sv.is_file()):
            self.skipTest("Local Zul'Farrak exports and SavedVariables required")
        with current.open(encoding="utf-8") as fp, reference.open(encoding="utf-8") as other:
            data, ref = json.load(fp), json.load(other)
        db = rr.gear.fe.load_sv(sv)
        lost = local_data.slimmed(db, [data["snapshot"]["id"], ref["snapshot"]["id"]])
        if lost:
            self.skipTest(local_data.skip_message(lost))
        result = rr.analyze(data, db, c, None, 16, 0.5, ref)
        profiles = result["profiles"]
        self.assertEqual([len(p["pulls"]) for p in profiles.values()], [1, 2, 5, 8])
        self.assertEqual(rr.cast_counts(profiles["5+ attackers"]["pulls"], "actual")[rr.GROUND], 35)
        boss = profiles["Gahz'rilla"]["pulls"][0]
        self.assertEqual(rr.cast_counts([boss], "actual")[rr.JUDGE], 4)
        for profile in profiles.values():
            for row in profile["pulls"]:
                self.assertFalse(row["search"]["issues"])
                self.assertTrue(row["floor_met"])
                for event in row["fixed"]:
                    self.assertIn(event, row["search"]["casts"])
        self.assertIn("held-out", rr.describe(result))
