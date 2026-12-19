"""Tests for the model's command-line modes (model/model_modes.py) and its unchanged default run.

The default run must print exactly fixtures/model_default_output.txt: a regression check, regenerated on purpose
when a model change moves the default weights (last: the model review fixes, 2026-12-10). The modes are tested on
made-up inputs files, and on the real one when the
SavedVariables and combat log are on this machine.
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL = os.path.join(ROOT, "model", "forever_prot_weights_model.py")

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from model import forever_prot_weights_model as m
import local_data
from model import item_effects
from model import model_modes as mm
from model import weights_cli


def V(v, src="test"):
    return dict(value=v, source=src)


def inputs_file(**over):
    """A minimal fpl_export.py-shaped file built from the model's own numbers."""
    d = {
        "snapshot": dict(id=1, level=m.CHAR["LEVEL"]),
        "CHAR": {"recorded": {k: V(v) for k, v in m.CHAR.items()},
                 "buff_independent": {k: V(v) for k, v in m.CHAR.items()}},
        "FIGHT": {k: V(v) for k, v in m.FIGHT.items()},
        "TALENTS": {k: V(v) for k, v in m.TALENTS.items()},
        "ASSUMPTIONS": {k: V(v) for k, v in m.ASSUMPTIONS.items()},
        "buff_independent_overrides": {"MANA_SPRING": V(0.0)},
        "per_pull": [dict(start_mana=0.3, length=30.0), dict(start_mana=0.9, length=50.0),
                     dict(start_mana=None, length=10.0)],
        "items": {"slots": {"INVTYPE_FINGER": [11, 12], "INVTYPE_SHOULDER": [3], "INVTYPE_CLOAK": [15],
                            "INVTYPE_WEAPONMAINHAND": [16]},
                  "equipped": [], "sets": [], "bags": [], "bank": []},
    }
    for k, v in over.items():
        d[k] = v
    return d


class DefaultRunUnchanged(unittest.TestCase):
    def test_no_arguments_prints_the_saved_default_output(self):
        got = subprocess.run([sys.executable, MODEL], capture_output=True, text=True, cwd=ROOT, check=True).stdout
        with open(os.path.join(ROOT, "tests", "fixtures", "model_default_output.txt"), encoding="utf-8") as f:
            self.assertEqual(got, f.read())

    def test_model_returns_ln_ttd(self):
        r = m.model()
        self.assertIn("ln_ttd", r)
        self.assertGreater(r["ln_ttd"], 0)


class UseEffects(unittest.TestCase):
    def test_use_healing_lowers_net_damage_taken(self):
        r = m.model(swaps={"heal": {"Use healing per s": 2.0}, "none": {}})
        self.assertGreater(r["swaps"]["heal"]["value"], 0)
        self.assertAlmostEqual(r["swaps"]["none"]["value"], 0)

    def test_one_use_per_cooldown_of_dungeon_time(self):
        # A cooldown under item_effects' long_use_s (5 min) is used on cooldown, spread over the pulls.
        a = dict(PULL_INTERVAL=60.0, T_PULL=40.0)
        satchel = dict(name="Satchel", use_effect=dict(cooldown_s=240, heal=80, mana=188))
        got = mm.use_effect_stats(satchel, a)
        self.assertAlmostEqual(got["Use healing per pull"], 80 * 0.25)
        self.assertAlmostEqual(got["Use mana per pull"], 188 * 0.25)
        self.assertAlmostEqual(mm.use_effect_stats(satchel, dict(a, PULL_INTERVAL=900.0))["Use healing per pull"], 80)
        self.assertEqual(mm.use_effect_stats(dict(name="Plain"), a), {})
        self.assertIn("ready in 25% of pulls", mm.use_effect_text(satchel, a))

    def test_a_long_cooldown_follows_the_whole_run_rule(self):
        # 10 min: a heal is a defensive use, spent on item_effects.USE_POLICY's share of pulls in the profile's band.
        satchel = dict(name="Satchel", use_effect=dict(cooldown_s=600, heal=80, mana=188))
        for boss, n, band in ((0.0, 6, "5+"), (0.0, 1, "1"), (1.0, 1, "boss")):
            a = dict(PULL_INTERVAL=60.0, T_PULL=40.0, BOSS_PROFILE=boss, ITEM_RATES=dict(n_mobs=n))
            got = mm.use_effect_stats(satchel, a)
            self.assertAlmostEqual(got["Use healing per pull"], 80 * item_effects.policy_uses(600, "defensive", band))
        self.assertIn("by the whole-run rule", mm.use_effect_text(satchel, a))

    def test_a_use_per_pull_is_worth_more_in_a_short_pull(self):
        # The same amount per pull: a 10 s pull gets it in a quarter of the time a 40 s pull does.
        short = m.model(T_PULL=10.0, swaps={"use": {"Use healing per pull": 80}})["swaps"]["use"]["value"]
        long = m.model(T_PULL=40.0, swaps={"use": {"Use healing per pull": 80}})["swaps"]["use"]["value"]
        self.assertGreater(short, 2 * long)


class ModelInputs(unittest.TestCase):
    def test_holy_school_crit_is_independent_of_melee_sheet_crit(self):
        base = m.model(HOLY_CRIT=11.7)
        melee = m.model(HOLY_CRIT=11.7, CRIT=m.CHAR["CRIT"] + 2)
        holy = m.model(HOLY_CRIT=13.7)
        self.assertGreater(melee["dmg"]["white"], base["dmg"]["white"])
        self.assertEqual(melee["dmg"]["seal"], base["dmg"]["seal"])
        self.assertGreater(holy["dmg"]["seal"], base["dmg"]["seal"])
        self.assertEqual(holy["dmg"]["white"], base["dmg"]["white"])

    def test_extra_tick_damage_only_changes_consecration_beyond_four_targets(self):
        for n in (4, 5):
            kw = dict(N_MOBS=n, MANA_LIMITED=False)
            baseline = m.model(**kw)["dmg"]["consecration"]
            measured = m.model(**kw, CONS_EXTRA_TARGET_TICK=5.5)["dmg"]["consecration"]
            if n == 4:
                self.assertEqual(measured, baseline)
            else:
                self.assertLess(measured, baseline)

    def test_bonuses_are_inputs(self):
        r, low = m.model(), m.model(RF_ALL=0.33)
        self.assertLess(low["threat"], r["threat"])
        add = m.model(RF="add")
        self.assertLess(add["threat"], r["threat"])                   # x 2.7 on Holy threat instead of x (1.8 x 1.9)
        self.assertEqual(m.model(RF_ALL=0.8, RF_HOLY=0.9)["threat"], r["threat"])


class Merged(unittest.TestCase):
    def test_file_values_win_and_gaps_keep_the_model(self):
        data = inputs_file()
        data["FIGHT"]["N_MOBS"] = V(4)
        data["ASSUMPTIONS"]["RF"] = V(None)
        del data["ASSUMPTIONS"]["LAM"]
        data["ASSUMPTIONS"]["NEW_THING"] = V(15)
        d, kept, extra = mm.merged(m, data, "recorded")
        self.assertEqual(d["FIGHT"]["N_MOBS"], 4)
        self.assertEqual(d["ASSUMPTIONS"]["RF"], m.ASSUMPTIONS["RF"])
        self.assertIn("ASSUMPTIONS.RF", kept)
        self.assertIn("ASSUMPTIONS.LAM", kept)
        self.assertEqual(extra, ["ASSUMPTIONS.NEW_THING"])
        self.assertEqual(m.FIGHT["N_MOBS"], 5)          # the module's own dicts are untouched

    def test_an_older_exports_block_fit_over_every_swing_is_not_used(self):
        data = inputs_file()
        data["TALENTS"].update(HS_BLOCK=V(0.197, "pulls:n=17"), REDOUBT=V(0.2, "pulls:n=17"))
        d, kept, _ = mm.merged(m, data, "recorded")             # no schema_version: an export of schema 1
        self.assertEqual((d["TALENTS"]["HS_BLOCK"], d["TALENTS"]["REDOUBT"]),
                         (m.TALENTS["HS_BLOCK"], m.TALENTS["REDOUBT"]))
        self.assertTrue({"TALENTS.HS_BLOCK", "TALENTS.REDOUBT"} <= set(kept))
        data["TALENTS"]["REDOUBT"] = V(0.0, "sheet")            # not talented: no fit, so the file's value stands
        self.assertEqual(mm.merged(m, data, "recorded")[0]["TALENTS"]["REDOUBT"], 0.0)
        data.update(schema_version=2)                           # fitted to the swings from the front
        self.assertEqual(mm.merged(m, data, "recorded")[0]["TALENTS"]["HS_BLOCK"], 0.197)

    def test_weapon_speed_comes_from_the_worn_main_hand(self):
        data = inputs_file()
        self.assertIsNone(mm.merged(m, data, "recorded")[0]["CHAR"]["W_SPEED"])     # no weapon in the export
        data["items"]["equipped"] = [dict(slot=16, name="Sacrificial Sword", weapon=dict(min=25, max=47, speed=1.9))]
        data["CHAR"]["recorded"]["SPEED"] = V(1.66)                                 # a 14.5% haste buff
        d, kept, _ = mm.merged(m, data, "recorded")
        self.assertEqual((d["CHAR"]["SPEED"], d["CHAR"]["W_SPEED"]), (1.66, 1.9))
        self.assertNotIn("CHAR.W_SPEED", kept)

    def test_haste_changes_the_swing_rate_not_holy_strike(self):
        kw = dict(only_stamina_weight=True, MANA_LIMITED=False)
        plain = m.model(c=dict(m.CHAR, SPEED=1.9), **kw)
        hasted = m.model(c=dict(m.CHAR, SPEED=1.66, W_SPEED=1.9), **kw)
        self.assertAlmostEqual(hasted["info"]["holy_strike_per_cast"], plain["info"]["holy_strike_per_cast"])
        self.assertGreater(hasted["dmg"]["white"], plain["dmg"]["white"])
        self.assertEqual(mm.weapon_char(dict(m.CHAR, W_SPEED=1.9), dict(min=25, max=47, speed=1.9),
                                        dict(min=40, max=60, speed=2.6))["W_SPEED"], 2.6)

    def test_buff_independent_takes_its_char_and_overrides(self):
        data = inputs_file()
        data["CHAR"]["buff_independent"]["HP"] = V(4000)
        data["ASSUMPTIONS"]["MANA_SPRING"] = V(1.7)
        d, _, _ = mm.merged(m, data, "buff_independent")
        self.assertEqual(d["CHAR"]["HP"], 4000)
        self.assertEqual(d["ASSUMPTIONS"]["MANA_SPRING"], 0.0)
        d, _, _ = mm.merged(m, data, "recorded")
        self.assertEqual(d["ASSUMPTIONS"]["MANA_SPRING"], 1.7)


class Runs(unittest.TestCase):
    def setUp(self):
        self.d, _, _ = mm.merged(m, inputs_file(), "recorded")

    def test_same_numbers_as_the_model(self):
        w, _, _, _ = mm.run(m, self.d)
        self.assertEqual(w, m.model()["weights"])

    def test_per_pull_is_the_mean_of_the_pulls(self):
        pulls = mm.pull_list(inputs_file())
        self.assertEqual(pulls, [(0.3, 30.0), (0.9, 50.0)])         # the pull without a start mana is left out
        w, _, _, runs = mm.run(m, self.d, pulls)
        one = m.model(START_MANA=0.3, T_PULL=30.0)["weights"]
        two = m.model(START_MANA=0.9, T_PULL=50.0)["weights"]
        for k in w:
            self.assertAlmostEqual(w[k], (one[k] + two[k]) / 2)

    def test_general_weights_average_pull_and_single_target(self):
        W, wp, w1 = mm.general_weights(m, self.d, None)
        self.assertEqual(wp, m.model()["weights"])
        self.assertEqual(w1, m.model(**mm.SINGLE)["weights"])
        self.assertAlmostEqual(W["Intellect"], (wp["Intellect"] + w1["Intellect"]) / 2)


class Swaps(unittest.TestCase):
    def test_no_swaps_leaves_the_result_alone(self):
        self.assertNotIn("swaps", m.model())
        self.assertEqual(m.model(swaps=None)["weights"], m.model()["weights"])

    def test_ten_stamina_is_worth_ten(self):
        r = m.model(swaps={"s": {"Stamina": 10}})
        self.assertAlmostEqual(r["swaps"]["s"]["value"], 10.0)

    def test_losing_hit_at_the_cap_costs_what_gaining_it_does_not(self):
        r = m.model(swaps={"up": {"Hit (1%)": 1.0}, "down": {"Hit (1%)": -1.0}})
        self.assertGreater(r["weights"]["Hit (1%)"], 0)                 # the model's own Judgement misses
        a = dict(m.ASSUMPTIONS, OWN_MISS=0.0, JUDGE_MISS=0.0, CONS_MISS=0.0)
        r = m.model(a=a, swaps={"up": {"Hit (1%)": 1.0}, "down": {"Hit (1%)": -1.0}})
        self.assertAlmostEqual(r["swaps"]["up"]["value"], 0.0)
        self.assertLess(r["swaps"]["down"]["value"], -1.0)

    def test_unknown_stat_is_refused(self):
        with self.assertRaises(ValueError):
            m.model(swaps={"x": {"Haste": 1}})


class Gear(unittest.TestCase):
    def setUp(self):
        # incoming damage close to what Resolve heals; Touch of the Grave's heal would cover it
        grave = patch.dict(m.ASSUMPTIONS, GRAVE=False)
        grave.start()
        self.addCleanup(grave.stop)
        self.data = inputs_file()
        self.d, _, _ = mm.merged(m, self.data, "buff_independent")
        W, _, _ = mm.general_weights(m, self.d, None)
        self.W = W

    def value(self, **stats):
        return mm.swap_values(m, self.d, None, {"x": stats})["x"]

    def item(self, name, loc, slot=None, usable=True, **stats):
        return dict(name=name, equip_loc=loc, slot=slot, usable=usable, why_not=None if usable else "no", stats=stats,
                    enchant={}, unscored=[], set_id=None, weapon=None)

    def gear(self):
        buf = io.StringIO()
        rows = weights_cli.gear(m, self.data, self.d, None, buf)
        return rows, buf.getvalue()

    def test_ring_against_the_weaker_ring(self):
        it = self.data["items"]
        it["equipped"] = [self.item("Big Ring", "INVTYPE_FINGER", 11, Stamina=20),
                          self.item("Small Ring", "INVTYPE_FINGER", 12, Stamina=5)]
        it["bags"] = [self.item("New Ring", "INVTYPE_FINGER", Stamina=10), self.item("Cursed Ring", "INVTYPE_FINGER",
                                                                                     usable=False, Stamina=99)]
        rows, text = self.gear()
        (row,) = rows
        self.assertEqual(row["old"]["name"], "Small Ring")
        self.assertAlmostEqual(row["delta"], self.value(Stamina=5))
        self.assertAlmostEqual(row["delta"], 5 * self.W["Stamina"], delta=0.05)
        self.assertIn("New Ring", text)
        self.assertIn("Can't use: Cursed Ring", text)
        self.assertIn("Bank: not scanned", text)

    def test_the_ring_kept_is_chosen_by_the_model_not_by_the_linear_score(self):
        # The hit ring scores lower by the upward weights (hit 0 at the cap) but costs more to take off.
        self.d["ASSUMPTIONS"].update(OWN_MISS=0.0, JUDGE_MISS=0.0, CONS_MISS=0.0)
        it = self.data["items"]
        it["equipped"] = [self.item("Hit Ring", "INVTYPE_FINGER", 11, Stamina=10, **{"Hit (1%)": 1.0}),
                          self.item("Plain Ring", "INVTYPE_FINGER", 12, Stamina=12)]
        it["bags"] = [self.item("New Ring", "INVTYPE_FINGER", Stamina=14)]
        (row,), _ = self.gear()
        self.assertEqual(row["old"]["name"], "Plain Ring")
        self.assertAlmostEqual(row["delta"], self.value(Stamina=2))

    def test_lost_hit_is_counted_and_shown_without_its_cost(self):
        self.d["ASSUMPTIONS"].update(OWN_MISS=0.0, JUDGE_MISS=0.0, CONS_MISS=0.0)
        it = self.data["items"]
        it["equipped"] = [self.item("Hit Pauldrons", "INVTYPE_SHOULDER", 3, Stamina=14, **{"Hit (1%)": 1.0})]
        it["bags"] = [self.item("Big Pauldrons", "INVTYPE_SHOULDER", Stamina=15)]
        (row,), text = self.gear()
        self.assertAlmostEqual(row["delta"], self.value(Stamina=1, **{"Hit (1%)": -1.0}))
        self.assertAlmostEqual(row["nohit"], self.value(Stamina=1))
        self.assertLess(row["delta"], 0)
        self.assertGreater(row["nohit"], 0)
        self.assertIn("with no hit cost", text)
        self.assertIn("Hit: +1% is worth 0.00", text)

    def test_empty_slot_is_a_pure_gain(self):
        self.data["items"]["bags"] = [self.item("Cape", "INVTYPE_CLOAK", Armor=50)]
        (row,), _ = self.gear()
        self.assertIsNone(row["old"])
        self.assertAlmostEqual(row["delta"], self.value(Armor=50))

    def test_observed_misses_disable_spare_hit_alternative(self):
        self.d["ASSUMPTIONS"]["OWN_MISS"] = 1.6
        it = self.data["items"]
        it["equipped"] = [self.item("Hit Cloak", "INVTYPE_CLOAK", 15, **{"Hit (1%)": 1.0})]
        it["bags"] = [self.item("Replacement", "INVTYPE_CLOAK")]
        (row,), text = self.gear()
        self.assertAlmostEqual(row["delta"], self.value(**{"Hit (1%)": -1.0}))
        self.assertIsNone(row["nohit"])
        self.assertNotIn("no hit cost", text)

    def test_shields_compare_without_mithril_spike(self):
        # The spike is an enchant: enchant_values scores it, and it doesn't count for or against either shield.
        it = self.data["items"]
        it["slots"]["INVTYPE_SHIELD"] = [17]
        old = self.item("Spiked Shield", "INVTYPE_SHIELD", 17)
        old["unscored"] = ["Enchanted: Mithril Spike (16-20)"]
        new = self.item("Plain Shield", "INVTYPE_SHIELD", 17, Stamina=1)
        it["equipped"], it["bags"] = [old], [new]
        (row,), text = self.gear()
        self.assertAlmostEqual(row["delta"], self.value(Stamina=1))
        self.assertIn("enchants (Mithril Spike on Spiked Shield)", text)
        it["equipped"], it["bags"] = [new], [old]
        (row,), _ = self.gear()
        self.assertAlmostEqual(row["delta"], self.value(Stamina=-1))

    def test_unscored_effects_on_the_item_being_removed_are_visible(self):
        it = self.data["items"]
        old = self.item("Old cloak", "INVTYPE_CLOAK", 15)
        old["unscored"] = ["Use: restores mana."]
        it["equipped"], it["bags"] = [old], [self.item("New cloak", "INVTYPE_CLOAK")]
        _, text = self.gear()
        self.assertIn("lost effects outside the score: Use: restores mana.", text)

    def test_set_piece_shows_a_worst_case(self):
        it = self.data["items"]
        old = self.item("Set Pauldrons", "INVTYPE_SHOULDER", 3, Stamina=10)
        old.update(set_id=7, enchant={"Stamina": 3})
        it["equipped"] = [old]
        it["sets"] = [dict(set_id=7, name="Test Set", pieces=3, active=["Set: +5 Defense."], stats={"Defense": 5},
                           unscored=[])]
        it["bags"] = [self.item("Plain Pauldrons", "INVTYPE_SHOULDER", Stamina=14)]
        (row,), text = self.gear()
        self.assertAlmostEqual(row["delta"], self.value(Stamina=4))         # 14 - 10: the enchant is left out
        self.assertAlmostEqual(row["worst"], self.value(Stamina=4, Defense=-5))
        self.assertIn("may break Test Set", text)
        self.assertIn("enchants (+3 Stamina on Set Pauldrons)", text)

    def test_only_known_crossed_set_threshold_and_resolve_healing_are_lost(self):
        self.d["ASSUMPTIONS"]["KROLDOK_HEAL_PER_BLOCK"] = 30
        item = self.item("Set Pauldrons", "INVTYPE_SHOULDER", 3)
        item["set_id"] = 2135
        armor = dict(text="Set: +100 Armor.", pieces=2, stats={"Armor": 100})
        resolve = dict(text="Set: Chance on block to heal.", pieces=4, effect="Krol'dok Resolve healing")
        stamina = dict(text="Set: Taking damage can grant Stamina.", pieces=5)
        worn = dict(set_id=2135, name="Set", pieces=4, active=[l["text"] for l in (armor, resolve)],
                    active_lines=[armor, resolve])
        self.data["items"].update(equipped=[item], bags=[self.item("Replacement", "INVTYPE_SHOULDER")], sets=[worn])
        (row,), text = self.gear()
        self.assertAlmostEqual(row["delta"], self.value(**{"Krol'dok Resolve healing": -30}))
        self.assertLess(row["delta"], 0)
        self.assertIsNone(row["worst"])
        self.assertIn("Chance on block to heal. (scored)", text)
        self.assertNotIn("+100 Armor", text)
        worn.update(pieces=5, active=[l["text"] for l in (armor, resolve, stamina)],
                    active_lines=[armor, resolve, stamina])
        (row,), text = self.gear()
        self.assertAlmostEqual(row["delta"], 0)
        self.assertIn("Taking damage can grant Stamina. (outside the score)", text)
        self.assertNotIn("Chance on block to heal", text)

    def test_resolve_gain_uses_confirmed_calibration_without_a_baseline_heal(self):
        worn_item = self.item("Set helm", "INVTYPE_HEAD", 1)
        worn_item.update(set_id=2135, set_lines=[dict(text="(4) Set: Chance on block to heal.", pieces=4,
                                                      effect="Krol'dok Resolve healing")])
        boots = self.item("Set boots", "INVTYPE_FEET")
        boots.update(set_id=2135, set_lines=[dict(text="Set: Chance on block to heal.", pieces=4,
                                                  effect="Krol'dok Resolve healing")])
        self.data["items"]["slots"]["INVTYPE_FEET"] = [8]
        self.data["items"].update(equipped=[worn_item], bank=[boots],
                                  sets=[dict(set_id=2135, name="Test set", pieces=3)])
        self.data["checks"] = {"kroldok_resolve": {"equipped": False, "healing_per_block": 30}}
        (row,), text = self.gear()
        self.assertAlmostEqual(row["delta"], self.value(**{"Krol'dok Resolve healing": 30}))
        self.assertAlmostEqual(row["noset"], 0)
        self.assertIn("(4) Set: Chance on block to heal.", text)
        self.data.pop("checks")
        (row,), text = self.gear()
        self.assertAlmostEqual(row["delta"], 0)
        self.assertIn("outside the score", text)

    def test_fully_sustainable_model_reports_no_finite_time_to_death(self):
        with self.assertRaisesRegex(m.SurvivalRateError, "Time to death.*cannot be calculated"):
            m.model(KROLDOK_HEAL_PER_BLOCK=1000)

    def test_items_compare_without_their_enchants(self):
        it = self.data["items"]
        old = self.item("Old Cloak", "INVTYPE_CLOAK", 15, Armor=40)
        old["enchant"] = {"Agility": 3}
        new = self.item("New Cloak", "INVTYPE_CLOAK", Armor=60)
        it["equipped"], it["bags"] = [old], [new]
        (row,), text = self.gear()
        self.assertAlmostEqual(row["delta"], self.value(Armor=20))
        self.assertIn("not counted, scored on their own: enchants (+3 Agility on Old Cloak)", text)
        new["enchant"] = {"Stamina": 7}
        (row,), text = self.gear()
        self.assertAlmostEqual(row["delta"], self.value(Armor=20))
        self.assertIn("+3 Agility on Old Cloak; +7 Stamina on New Cloak", text)

    def test_a_piece_that_completes_a_worn_set_shows_the_bonus(self):
        it = self.data["items"]
        worn = self.item("Set Helm", "INVTYPE_HEAD", 1, Stamina=10)
        worn["set_id"] = 9
        it["slots"]["INVTYPE_HEAD"] = [1]
        it["slots"]["INVTYPE_FEET"] = [8]
        it["equipped"] = [worn, self.item("Old Boots", "INVTYPE_FEET", 8, Stamina=8)]
        it["sets"] = [dict(set_id=9, name="Nine Set", pieces=4, active=[], stats={}, unscored=[])]
        boots = self.item("Set Boots", "INVTYPE_FEET", Stamina=8)
        boots.update(set_id=9, set_lines=[dict(text="(5) Set: Increased Defense +10.", active=False,
                                               stats={"Defense": 10}),
                                          dict(text="(6) Set: +50 Armor.", active=False, stats={"Armor": 50})])
        it["bags"] = [boots]
        (row,), text = self.gear()
        self.assertAlmostEqual(row["delta"], self.value(Defense=10))    # the 6-piece bonus stays out of reach
        self.assertAlmostEqual(row["noset"], 0.0, places=6)
        self.assertIn("turns on a bonus of Nine Set (counted; +0.0 without it): (5) Set: Increased Defense +10.", text)
        self.assertNotIn("+50 Armor", text)

    def test_items_without_a_slot_and_the_bank_date_are_reported(self):
        it = self.data["items"]
        it["bags"] = [self.item("Fishing Pole", "INVTYPE_2HWEAPON")]
        it["bank_date"] = "2026-12-10 20:00:00"
        _, text = self.gear()
        self.assertIn("Not scored (no slot this mode handles): Fishing Pole (INVTYPE_2HWEAPON)", text)
        self.assertIn("Bank: scanned 2026-12-10 20:00:00; no gear in it.", text)

    def test_held_off_hand_items_are_not_scored_against_the_shield(self):
        it = self.data["items"]
        it["slots"]["INVTYPE_SHIELD"] = it["slots"]["INVTYPE_HOLDABLE"] = [17]
        it["equipped"] = [self.item("Spiked Shield", "INVTYPE_SHIELD", 17, Armor=1400)]
        it["bags"] = [self.item("Test Orb", "INVTYPE_HOLDABLE", Stamina=10)]
        rows, text = self.gear()
        self.assertEqual(rows, [])
        self.assertIn("Not scored (no slot this mode handles): Test Orb (INVTYPE_HOLDABLE)", text)

    def test_a_shield_is_not_scored_without_a_worn_shield(self):
        # check of a1b4ac8..be14061, export-values-3: the sheet behind the model was recorded without a shield's block
        it = self.data["items"]
        it["slots"]["INVTYPE_SHIELD"] = it["slots"]["INVTYPE_HOLDABLE"] = [17]
        it["bags"] = [self.item("New Shield", "INVTYPE_SHIELD", Armor=1400)]
        for worn in ([self.item("Worn Orb", "INVTYPE_HOLDABLE", 17, Intellect=5)], []):
            with self.subTest(off_hand=[w["name"] for w in worn]):
                it["equipped"] = worn
                rows, text = self.gear()
                self.assertEqual(rows, [])
                self.assertIn("Not scored (no shield worn to compare with): New Shield", text)

    def test_stale_bank_tooltip_uses_current_set_count_and_worn_bonus(self):
        it = self.data["items"]
        it["slots"]["INVTYPE_FEET"] = [8]
        worn = self.item("Set helm", "INVTYPE_HEAD", 1)
        reached = dict(text="(3) Set: +5 Defense.", active=False, stats={"Defense": 5})
        next_bonus = dict(text="(6) Set: +10 Stamina.", active=False, stats={"Stamina": 10})
        worn.update(set_id=3, set_lines=[next_bonus])
        it["equipped"] = [worn, self.item("Boots", "INVTYPE_FEET", 8, Stamina=50)]
        it["sets"] = [dict(set_id=3, name="Test set", pieces=5)]
        boots = self.item("Bank boots", "INVTYPE_FEET")
        boots.update(set_id=3, set_lines=[reached, dict(text="Set: +10 Stamina.", active=True, stats={"Stamina": 10})])
        it["bank"] = [boots]
        (row,), text = self.gear()
        self.assertEqual(row["set_gain"]["stats"], {"Stamina": 10})
        self.assertAlmostEqual(row["delta"], self.value(Stamina=-40))
        self.assertIn(f"{row['noset']:+.1f} without it", text)

    def test_incomplete_weapon_does_not_get_ranked_as_a_stat_upgrade(self):
        it = self.data["items"]
        old = self.item("Old sword", "INVTYPE_WEAPONMAINHAND", 16)
        old["weapon"] = dict(min=25, max=47, speed=1.9)
        sword = self.item("Unknown speed", "INVTYPE_WEAPONMAINHAND", Stamina=100)
        sword["weapon"] = dict(min=32, max=60, speed=None)
        it["equipped"], it["bags"] = [old], [sword, self.item("Valid cloak", "INVTYPE_CLOAK", Armor=50)]
        (scored,), text = self.gear()
        self.assertEqual(scored["item"]["name"], "Valid cloak")
        self.assertIn("missing damage or speed: Unknown speed", text)

    def test_weapon_swap(self):
        cur = dict(min=25, max=47, speed=1.9)
        self.assertAlmostEqual(mm.weapon_swap(m, self.d, None, cur, dict(cur)), 0.0)
        self.assertGreater(mm.weapon_swap(m, self.d, None, cur, dict(min=40, max=60, speed=1.9)), 0)
        it = self.data["items"]
        old = self.item("Old Sword", "INVTYPE_WEAPONMAINHAND", 16, Stamina=5)
        old["weapon"] = cur
        new = self.item("New Sword", "INVTYPE_WEAPONMAINHAND", Stamina=5)
        new["weapon"] = dict(min=40, max=60, speed=1.9)
        it["equipped"], it["bags"] = [old], [new]
        (row,), text = self.gear()
        self.assertGreater(row["delta"], 0)
        self.assertAlmostEqual(row["delta"], row["weapon"])
        self.assertIn("weapon damage and speed", text)


    def test_summoned_weapon_counts_while_it_beats_the_main_hand(self):
        from model import item_effects
        it = self.data["items"]
        it["slots"]["INVTYPE_TRINKET"] = [13]
        main = self.item("Weak sword", "INVTYPE_WEAPONMAINHAND", 16)
        main["weapon"] = dict(min=10, max=20, speed=2.0)
        it["equipped"] = [main, self.item("Old trinket", "INVTYPE_TRINKET", 13)]
        signet = self.item("Signet of Expertise", "INVTYPE_TRINKET")
        signet["effects"] = item_effects.parse("Use: Summons a Hammer of Expertise. (3 Hrs Cooldown)")
        it["bags"] = [signet]
        (row,), text = self.gear()
        alone = mm.weapon_swap(m, self.d, None, main["weapon"], dict(min=54, max=101, speed=2.1))
        self.assertGreater(row["summon"], 0)
        self.assertGreater(row["summon"], alone / 3 * 0.99)     # a third of the time, plus the Fire proc
        self.assertAlmostEqual(row["delta"], row["summon"])
        self.assertIn("Hammer of Expertise from Signet of Expertise counted at", text)
        # against a better main hand the hammer stays in the bag: worth nothing
        main["weapon"] = dict(min=90, max=160, speed=2.1)
        main["stats"] = {"Stamina": 30}
        (row,), _ = self.gear()
        self.assertEqual(row["summon"], 0.0)


class SkippedPulls(unittest.TestCase):
    def test_marked_pulls_are_left_out_and_listed(self):
        data = inputs_file()
        data["per_pull"].append(dict(start_mana=0.1, length=0.02, addon_ids=[18], skip="shorter than 5 s"))
        self.assertEqual(mm.pull_list(data), [(0.3, 30.0), (0.9, 50.0)])
        self.assertEqual(mm.skipped_pulls(data), ["a pull of 10.0 s: no start mana or length in the inputs",
                                                  "#18: shorter than 5 s"])
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "in.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump(data, f)
            buf = io.StringIO()
            weights_cli.main(["--inputs", p, "--per-pull"], m, out=buf)
        self.assertIn("pulls left out (2): a pull of 10.0 s: no start mana or length in the inputs; #18: shorter "
                      "than 5 s", buf.getvalue())
        self.assertIn("2 pulls, 2 left out); CHAR recorded", buf.getvalue())
        self.assertIn("(averaged over 2 pulls)", buf.getvalue())


class Cli(unittest.TestCase):
    def test_needs_inputs(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            weights_cli.main(["--per-pull"], m, out=io.StringIO())

    def test_runs_on_a_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "in.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump(inputs_file(selection={"pull_levels": [45]}), f)
            buf = io.StringIO()
            self.assertEqual(weights_cli.main(["--inputs", p, "--per-pull"], m, out=buf), 0)
            text = buf.getvalue()
            self.assertIn("(averaged over 2 pulls)", text)
            self.assertIn("5-mob pull", text)
            self.assertIn("level-46 sheet using combat recorded at level 45", text)

    def test_script_hands_arguments_to_the_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "in.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump(inputs_file(), f)
            r = subprocess.run([sys.executable, MODEL, "--inputs", p], capture_output=True, text=True, cwd=ROOT)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("inputs: ", r.stdout)


class RealInputs(unittest.TestCase):
    """The modes on the real Zul'Farrak export, when the game's files are on this machine."""

    @classmethod
    def setUpClass(cls):
        try:
            from pipeline import fpl_common
            from pipeline import fpl_export
            from pipeline import fpl_sv
        except ImportError as e:
            raise unittest.SkipTest(f"can't import fpl_export: {e}")
        sv = local_data.saved_variables(fpl_common.load_constants())
        if not os.path.isfile(sv):
            raise unittest.SkipTest("the game's SavedVariables aren't on this machine")
        lost = local_data.slimmed(fpl_sv.load_sv(sv), [9])
        if lost:
            raise unittest.SkipTest(local_data.skip_message(lost))
        folder = cls.enterClassContext(tempfile.TemporaryDirectory())
        cls.path = os.path.join(folder, "zf.json")
        with contextlib.redirect_stdout(io.StringIO()):
            code = fpl_export.main(["--sv", sv, "--snapshot", "9", "--since", "2026-12-09T02:04",
                            "--until", "2026-12-09T02:30", "--out", cls.path, "--bootstrap", "2", "--no-diff"])
        if code not in (0, None) or not os.path.exists(cls.path):
            raise unittest.SkipTest("the Zul'Farrak export didn't run here")

    def test_gear(self):
        buf = io.StringIO()
        weights_cli.main(["--inputs", self.path, "--gear"], m, out=buf)
        text = buf.getvalue()
        self.assertIn("General-purpose weights", text)
        self.assertIn("Upgrades (", text)

    def test_per_pull_buff_independent(self):
        buf = io.StringIO()
        weights_cli.main(["--inputs", self.path, "--char", "buff-independent", "--per-pull"], m, out=buf)
        self.assertIn("averaged over 17 pulls", buf.getvalue())
        self.assertIn("pulls left out (2): #18: the log has only 0.023 s of it", buf.getvalue())
        self.assertIn("#19: not in the logs", buf.getvalue())


class ExtraAttacks(unittest.TestCase):
    def test_an_extra_attack_chance_adds_threat_and_value(self):
        run = m.model(swaps={"xa": {"Extra attack chance": 0.1}})
        self.assertGreater(run["swaps"]["xa"]["threat"], run["threat"])
        self.assertGreater(run["swaps"]["xa"]["value"], 0)
        # Seal of Fury's absorb comes with each extra swing: survival gains too, not only threat
        self.assertGreater(run["swaps"]["xa"]["ln_ttd"], m.model()["ln_ttd"])


class ManaGating(unittest.TestCase):
    def test_holy_shield_without_mana_gives_neither_blocks_nor_threat(self):
        kw = dict(MANA_LIMITED=True, START_MANA=0.0, MP5=0, MANA_SPRING=0, SS_REFUND=0, REGEN_BASE=0, SPI_REGEN=0)
        on, off = m.model(**kw), m.model(HOLY_SHIELD=False, **kw)
        self.assertEqual(on["info"]["shield_and_seal_kept"], 0)
        self.assertAlmostEqual(on["info"]["block_avg"], off["info"]["block_avg"])
        self.assertAlmostEqual(on["info"]["net_dtps"], off["info"]["net_dtps"])
        self.assertEqual(on["dmg"]["holy_shield"], 0)
        self.assertEqual(on["dmg"]["seal"], 0)

    def test_refunds_from_blocks_cannot_fund_the_shield_that_makes_them(self):
        # No mana and no block of your own: Holy Shield's own blocks would bring refunds, but never enough to cast it.
        r = m.model(MANA_LIMITED=True, START_MANA=0, MP5=0, REGEN_BASE=0, SPI_REGEN=0, MANA_SPRING=0, BLOCK=0,
                    REDOUBT=0, DEF=230, MOB_LVL=46, N_MOBS=1, MOB_SPEED=2, SS_REFUND=0.04)
        self.assertEqual(r["info"]["shield_and_seal_kept"], 0)
        self.assertEqual(r["dmg"]["holy_shield"], 0)


if __name__ == "__main__":
    unittest.main()
