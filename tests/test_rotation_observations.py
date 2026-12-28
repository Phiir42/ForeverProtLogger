"""Tests of pipeline/rotation_observations.py: spellbook ranks, global cooldowns and talent-adjusted cooldowns, and
the player's ordered casts, costs and enemy health in a pull."""

import tempfile
import unittest
from pathlib import Path

import checkout_paths  # noqa: F401  (the checkout root on the import path)
import log_clock
from pipeline import fpl_build
from pipeline import rotation_observations as observations

setUpModule = log_clock.read_as_local


ME = "Player-1-123"
ALLY = "Player-1-456"
MOB = "Creature-0-1-2-3-444-5"
NULL = "0000000000000000"
LOG = "WoWCombatLog-121026_120000.txt"
SNAPSHOT = {
    "talents": {"nodes": [
        {"name": "Improved Judgement", "rank": 2,
         "desc_rank": "Decreases the cooldown of your Judgement ability by 2 sec."},
        {"name": "Holy Shield", "rank": 1, "desc_rank": "Each block expends a charge. 4 charges."},
    ]},
    "spellbook": {"spells": [
        {"name": "Holy Shield", "spell_id": 20927, "rank": "Rank 2", "base_cd": [10000, 1500],
         "cost": [{"name": "MANA", "cost": 135}], "desc": "Instant. Increases chance to block by 30% for 10 sec."},
        {"name": "Judgement", "spell_id": 20271, "base_cd": [10000, 0],
         "cost": [{"name": "MANA", "cost": 64}], "desc": "Instant. Unleash the energy of a Seal."},
        {"name": "Swift Judgement", "spell_id": 1310994, "base_cd": [60000, 0],
         "desc": "Instant. Does not share a cooldown with your Judgement ability."},
        {"name": "Seal of Fury", "spell_id": 20421, "rank": "Rank 5", "base_cd": [0, 1500],
         "cost": [{"name": "MANA", "cost": 126}], "desc": "Instant. Fills the Paladin with fury for 30 sec."},
    ]},
}


def row(seconds, event, source, target, spell=(), advanced=(), suffix=()):
    def unit(guid):
        flags = "0x840" if guid == MOB else "0x410"
        return [guid, "Target" if guid == MOB else "Player", flags, "0x0"]

    fields = [event, *unit(source), *unit(target), *spell, *advanced, *suffix]
    return f"12/10/2026 12:00:{seconds:06.3f}-5  " + ",".join(map(str, fields))


def adv(guid, *, health=700, maximum=1000, mana=700, cost=0):
    return (guid, NULL, health, maximum, 0, 0, 10, 0, 0, 0, 0, mana, 1000, cost, 0, 0, 0, 0, 47)


class RotationObservations(unittest.TestCase):
    def test_only_unambiguous_observations_for_real_attackers_reach_the_export(self):
        other = MOB + "0"
        rows = [dict(creature_types={MOB: "Undead", other: "Beast", ME: "Demon", "bad": "Giant"}), {}]
        native = dict(attackers={MOB: {}, ME: {}, "bad": {}})
        self.assertEqual(fpl_build.creature_types(rows, native), {MOB: "Undead"})
        for conflict in (False, "Demon", "<secret>", "", []):
            rows[1] = dict(creature_types={MOB: conflict})
            self.assertEqual(fpl_build.creature_types(rows, native), {})

    def test_hammer_uses_the_players_enemy_debuff_and_not_the_parallel_self_buff(self):
        spell = (5589, "Hammer of Justice", 2)
        lines = [row(1, "SPELL_AURA_APPLIED", ME, ME, (1324516, spell[1], 2), suffix=("BUFF",)),
                 row(1, "SPELL_AURA_APPLIED", ME, MOB, spell, suffix=("DEBUFF",)),
                 row(2, "SPELL_AURA_APPLIED", ALLY, MOB, spell, suffix=("DEBUFF",)),
                 row(3.5, "SPELL_AURA_REMOVED", ME, MOB, spell, suffix=("DEBUFF",))]
        saved = dict(log=LOG, index=1, start="2026-12-10T12:00:00.000", zone="Dungeon")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / LOG
            path.write_text("\n".join(lines), encoding="utf-8")
            pairs = [(saved, dict(duration_s=5, attackers={MOB: dict(name="Target")}))]
            trace = observations.extract_timelines(pairs, {"character": {"guid": ME}}, [path])[LOG, 1]
        self.assertEqual([(e["target"], e["event"], e["t"]) for e in trace["aura_events"]],
                         [(MOB, "applied", 1), (MOB, "removed", 3.5)])

    def test_deaths_just_after_the_pull_count_and_feign_death_does_not(self):
        late = MOB[:-1] + "6"
        damage = (100, 120, -1, 1, 0, 0, 0, "nil", "nil", "nil", "nil")
        lines = [row(1, "SWING_DAMAGE", MOB, ME, advanced=adv(MOB), suffix=damage),
                 row(2, "UNIT_DIED", NULL, ALLY, suffix=(1,)), row(3, "UNIT_DIED", NULL, MOB, suffix=(0,)),
                 row(5.4, "UNIT_DIED", NULL, late, suffix=(0,)), row(5.5, "UNIT_DIED", NULL, ME, suffix=(0,)),
                 row(11, "UNIT_DIED", NULL, ALLY, suffix=(0,))]
        saved = dict(log=LOG, index=1, start="2026-12-10T12:00:00.000", zone="Dungeon")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / LOG
            path.write_text("\n".join(lines), encoding="utf-8")
            pairs = [(saved, dict(duration_s=5, attackers={MOB: dict(name="Target"), late: dict(name="Late")}))]
            trace = observations.extract_timelines(pairs, {"character": {"guid": ME}}, [path], damage_tail=5)[LOG, 1]
        self.assertEqual({guid: (enemy["death"], enemy["died"]) for guid, enemy in trace["targets"].items()},
                         {MOB: (3, 3), late: (None, 5.4)})
        self.assertEqual(trace["player_deaths"], [dict(t=5.5, target=ME, you=True)])

    def test_ogre_refresh_preserves_the_last_dose_across_pulls(self):
        spell = (1324308, "Ogre Dominance", 1)
        lines = [row(1, "SPELL_AURA_APPLIED", ME, ME, spell, suffix=("BUFF",)),
                 row(5, "SPELL_AURA_APPLIED_DOSE", ME, ME, spell, suffix=("BUFF", 2)),
                 row(5, "SPELL_AURA_REFRESH", ME, ME, spell, suffix=("BUFF",)),
                 row(6, "SPELL_AURA_APPLIED", ALLY, ME, spell, suffix=("BUFF",)),
                 row(32, "SPELL_MISSED", MOB, ME, (123, "Strike", 1), suffix=("ABSORB", 0)),
                 row(33, "SPELL_MISSED", MOB, ME, (124, "Bolt", 8), suffix=("ABSORB", 0))]
        saved = dict(log=LOG, index=1, start="2026-12-10T12:00:31.000", zone="Dungeon")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / LOG
            path.write_text("\n".join(lines), encoding="utf-8")
            pairs = [(saved, dict(duration_s=5, attackers={MOB: dict(name="Target")}))]
            trace = observations.extract_timelines(pairs, {"character": {"guid": ME}}, [path])[LOG, 1]
        aura, = trace["carry_in"]["auras"]
        self.assertEqual((aura["charges"], aura["remaining"]), (2, 4))
        self.assertEqual([e.get("ogre_contact") for e in trace["incoming_damage"]], [True, None])

    def test_full_opening_requires_a_matching_first_swing_and_no_other_hit(self):
        damage = (50, 100, -1, 1, 0, 0, 0, 0, 0, 0)
        swing = row(0, "SWING_DAMAGE", MOB, ME, advanced=adv(MOB), suffix=damage)

        def found(hp=950, at=0.01, extra=(), suffix=damage):
            landed = row(at, "SWING_DAMAGE_LANDED", MOB, ME, advanced=adv(ME, health=hp), suffix=suffix)
            saved = dict(log=LOG, index=1, start="2026-12-10T12:00:00.000", zone="Dungeon")
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / LOG
                path.write_text("\n".join([swing, *extra, landed]), encoding="utf-8")
                pairs = [(saved, dict(duration_s=5, attackers={MOB: dict(name="Target")}))]
                trace = observations.extract_timelines(pairs, {"character": {"guid": ME}}, [path])[LOG, 1]
            return trace.get("full_before_swing")

        self.assertTrue(found())
        self.assertFalse(found(hp=949))
        self.assertFalse(found(hp=951))
        self.assertFalse(found(at=0.026))
        self.assertFalse(found(extra=[swing]))
        heal = row(0.004, 'SPELL_HEAL', ALLY, ME, (1, 'Heal', 2), adv(ME, health=950), (100, 100, 0, 0, 0))
        self.assertFalse(found(extra=[heal]))
        self.assertFalse(found(suffix=(50, 125, *damage[2:])))

    def test_delayed_armor_is_unique_and_does_not_extend_combat(self):
        damage = (50, 100, 0, 1, 0, 0, 0, 0, 0, 0)

        def swing(t):
            return row(t, "SWING_DAMAGE", MOB, ME, advanced=adv(MOB), suffix=damage)

        def landed(t):
            return row(t, "SWING_DAMAGE_LANDED", MOB, ME, advanced=adv(ME), suffix=damage)

        lines = [swing(1), landed(1.025), swing(2), landed(2.026), swing(3), swing(3.001), landed(3.002),
                 landed(4), swing(4), swing(5), landed(5.001), swing(5.002)]
        saved = dict(log=LOG, index=1, start="2026-12-10T12:00:00.000", zone="Dungeon")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / LOG
            path.write_text("\n".join(lines), encoding="utf-8")
            pairs = [(saved, dict(duration_s=5, attackers={MOB: dict(name="Target")}))]
            trace = observations.extract_timelines(pairs, {"character": {"guid": ME}}, [path])[LOG, 1]
        self.assertEqual([h.get("defender_armor") for h in trace["incoming"]], [10, None, None, None, None, 10])
        self.assertEqual(trace["length"], 5)
        self.assertLessEqual(max(h["t"] for h in trace["mana_readings"]), 5)

    def test_only_unique_matching_landed_swings_supply_defender_armor(self):
        damage = (50, 100, 0, 1, 0, 0, 0, 0, 0, 0)
        lines = []
        for t, defender, copies in [(1, ME, 1), (2, MOB, 1), (3, ME, 2), (4, ME, 0)]:
            lines.append(row(t, "SWING_DAMAGE", MOB, ME, advanced=adv(MOB), suffix=damage))
            lines.extend([row(t, "SWING_DAMAGE_LANDED", MOB, ME,
                              advanced=adv(defender, maximum=1015 if t == 3 else 1000), suffix=damage)] * copies)
        saved = dict(log=LOG, index=1, start="2026-12-10T12:00:00.000", zone="Dungeon")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / LOG
            path.write_text("\n".join(lines), encoding="utf-8")
            pairs = [(saved, dict(duration_s=5, attackers={MOB: dict(name="Target")}))]
            trace = observations.extract_timelines(pairs, {"character": {"guid": ME}}, [path])[LOG, 1]
        self.assertEqual([h.get("defender_armor") for h in trace["incoming_damage"]], [10, None, None, None])
        self.assertEqual(trace["hp_changes"], [(3, 1015)])
        self.assertAlmostEqual(trace["lowest_share"], 700 / 1015)

    def test_spellbook_reads_base_gcd_rank_and_talent_adjusted_cooldown(self):
        rules = observations.spell_rules(SNAPSHOT)
        self.assertEqual(rules["Holy Shield"]["rank"], "Rank 2")
        self.assertEqual(rules["Holy Shield"]["duration"], 10)
        self.assertEqual(rules["Holy Shield"]["charges"], 4)
        self.assertEqual(rules["Judgement"]["cooldown"], 8)
        self.assertEqual(rules["Judgement"]["gcd"], 0)
        self.assertEqual(rules["Swift Judgement"]["cooldown"], 60)
        self.assertEqual(rules["Seal of Fury"]["duration"], 30)

    def test_gcd_remaining_uses_the_pull_haste_and_elapsed_time(self):
        from datetime import datetime, timedelta
        start = datetime(2026, 12, 11)
        name = "Seal of the Crusader"
        casts = [(start - timedelta(seconds=0.325), dict(name=name, native_cost=30))]
        for haste, gcd in [(1.15, 1.5 / 1.15), (None, 1.5)]:
            carry = observations._carry_in(start, casts, {}, {}, {name: dict(gcd=1.5)}, haste)
            self.assertAlmostEqual(carry["gcd"], gcd - 0.325)

    def test_pull_resolves_ordered_own_casts_carry_state_cost_and_enemy_health(self):
        shield = (20927, "Holy Shield", "0x2")
        fury = (20421, "Seal of Fury", "0x2")
        judgement = (20271, "Judgement", "0x2")
        cons = (999, "Unknown utility", "0x2")
        damage = (100, 120, -1, 1, 0, 20, 0, 0, 0, 0)
        lines = [
            row(1, "SPELL_CAST_SUCCESS", ME, NULL, fury, adv(ME, cost=140)),
            row(1, "SPELL_AURA_APPLIED", ME, ME, fury, suffix=["BUFF"]),
            row(2, "SPELL_CAST_SUCCESS", ME, NULL, shield, adv(ME, mana=560, cost=150)),
            row(2, "SPELL_AURA_APPLIED", ME, ME, shield, suffix=["BUFF"]),
            row(2.2, "SPELL_AURA_REMOVED_DOSE", ME, ME, shield, suffix=["BUFF", 3]),
            row(3, "SWING_DAMAGE", MOB, ME, advanced=adv(MOB, health=800), suffix=damage),
            row(3, "SWING_DAMAGE_LANDED", MOB, ME, advanced=adv(MOB, health=800), suffix=damage),
            row(3, "SPELL_CAST_SUCCESS", ALLY, MOB, judgement, adv(ALLY)),
            row(4, "SPELL_CAST_SUCCESS", ME, MOB, judgement, adv(ME, mana=400, cost=71)),
            row(4.02, "SWING_DAMAGE", MOB, ME, advanced=adv(ME, mana=336), suffix=damage),
            row(4.25, "SPELL_CAST_SUCCESS", ME, NULL, cons, adv(ME, mana=300, cost=100)),
            row(4.26, "SPELL_ENERGIZE", ALLY, ME, (42, "Mana", "0x2"), adv(ALLY), (25, 0, 0)),
            row(4.27, "SWING_DAMAGE", MOB, ME, advanced=adv(ME, mana=230), suffix=damage),
            row(4.5, "SPELL_HEAL", ME, ME, (2800, "Lay on Hands", 2), adv(ME), (1000, 0, 700)),
            row(4.6, "SPELL_HEAL", ME, ALLY, (3472, "Holy Light", 2), adv(ALLY), (600, 0, 0)),
            row(4.7, "SPELL_HEAL", ALLY, ME, (3472, "Holy Light", 2), adv(ME), (700, 0, 0)),
            row(4.8, "SPELL_HEAL", ME, ME, (1260198, "Touch of the Grave", 32), adv(ME), (50, 0, 0)),
            row(4.81, "SPELL_HEAL", ME, ME, (1324296, "Krol'dok Resolve", 2), adv(ME), (44, 44, 10, 2)),
            row(4.82, "SPELL_HEAL", ALLY, ME, (1324296, "Krol'dok Resolve", 2), adv(ME), (44, 44, 10, 2)),
            row(4.9, "SWING_MISSED", ME, MOB, suffix=("DODGE", 0)),
            row(5, "SPELL_DAMAGE", ALLY, MOB, judgement, adv(MOB, health=150), damage),
            row(5.1, "UNIT_DIED", NULL, MOB),
            row(5.6, "SPELL_CAST_SUCCESS", ME, MOB, judgement, adv(ME, mana=336, cost=71)),
        ]
        saved = dict(log=LOG, index=1, start="2026-12-10T12:00:03.000", zone="Dungeon")
        native = dict(duration_s=2.5, attackers={MOB: dict(name="Target")})
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / ("Archive-" + LOG)
            path.write_text("\n".join(lines), encoding="utf-8")
            consts = {"character": {"guid": ME}}
            got = observations.extract_timelines([(saved, native)], consts, [path], spellbook_snapshots=[SNAPSHOT])
        timeline = got[(LOG, 1)]
        self.assertEqual(timeline["player_max_hp"], 1000)
        self.assertNotIn("hp_changes", timeline)
        self.assertEqual(timeline["self_heals"], [dict(t=1.5, name="Lay on Hands", amount=1000, over=700)])
        self.assertEqual(timeline["resolve"], dict(count=1, gross=44, effective=32))
        self.assertEqual([(row["t"], row["name"]) for row in timeline["casts"]],
                         [(1.0, "Judgement"), (1.25, "Unknown utility")])
        self.assertEqual(timeline["casts"][0]["target"], MOB)
        self.assertEqual(timeline["casts"][0]["native_cost"], 71)
        self.assertEqual(timeline["before"][0]["rank"], "Rank 5")
        self.assertEqual([x["t"] for x in timeline["incoming"]], [0, 1.02, 1.27])
        self.assertEqual(timeline["melee"][0]["miss_type"], "DODGE")
        self.assertEqual(timeline["pre_pull_mana"]["mana"], 560)
        self.assertEqual(timeline["carry_in"]["cooldowns"], {"Holy Shield": 9})
        self.assertEqual(timeline["carry_in"]["gcd"], 0.5)
        auras = {row["name"]: row for row in timeline["carry_in"]["auras"]}
        self.assertEqual(auras["Seal of Fury"]["remaining"], 28)
        self.assertEqual(auras["Holy Shield"]["remaining"], 9)
        self.assertEqual(auras["Holy Shield"]["charges"], 3)
        target = timeline["targets"][MOB]
        self.assertEqual(target["first"], 0)
        self.assertEqual(target["death"], 2.1)
        self.assertEqual(target["health"][-1], {"t": 2.0, "hp": 150, "max_hp": 1000})
