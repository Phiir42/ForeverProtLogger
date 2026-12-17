"""pipeline/gear_plan.py: candidate scores averaged over the recorded pulls, grouped by place and ordered by slot."""
from pathlib import Path
import unittest

import yaml

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline import score_tables as bis
from pipeline import gear_plan as gp
from pipeline import prescore_items as pi

ROOT = Path(__file__).resolve().parents[1]


def cache_for(cands, deltas, samples=(1, 3), slots=None):
    """A score cache holding each candidate's delta per profile. deltas: {name: [delta or None per profile]}."""
    items = {}
    for c in cands:
        scores = {i: dict(delta=d, slot=(slots or {}).get(c["name"], 5), caveats=[])
                  for i, d in enumerate(deltas.get(c["name"], []), start=1) if d is not None}
        if scores:
            items[bis.item_key(c["link"])] = dict(name=c["name"], scores=scores)
    return dict(level=48, snapshot_id=7, zone="Test Keep", items=items,
                profiles=[dict(label=f"P{i}", samples=n) for i, n in enumerate(samples, start=1)])


SPEC = {
    "source": "Test list",
    "places": [{"name": "Keep", "levels": "48-53"}, {"name": "Spire", "levels": "55-60"}],
    "items": [
        dict(name="Keep Shield", place="Keep", **{"from": "Quest: Hold the Keep"}, equip_loc="INVTYPE_SHIELD",
             req_level=48, stats={"Armor": 1900, "Block value": 40}, mithril_spike=False),
        dict(name="Keep Belt", place="Keep", **{"from": "Warden"}, chance=0.25, equip_loc="INVTYPE_WAIST",
             req_level=48, stats={"Stamina": 15, "Hit (1%)": 0.5}, stats_per_block_damage=25),
        dict(name="Keep Helm", place="Keep", **{"from": "Warden"}, chance=0.5, equip_loc="INVTYPE_HEAD",
             req_level=50, stats={"Stamina": 20}),
        dict(name="Keep Gloves", place="Keep", **{"from": "Trash"}, equip_loc="INVTYPE_HAND",
             req_level=47, stats={"Stamina": 12}),
        dict(name="Spire Shield", place="Spire", **{"from": "Overlord"}, chance=0.2, equip_loc="INVTYPE_SHIELD",
             req_level=56, stats={"Armor": 2100, "Block value": 60}, mithril_spike=False),
        dict(name="Spire Sword", place="Spire", **{"from": "Overlord"}, chance=0.1, equip_loc="INVTYPE_WEAPON",
             req_level=40, weapon=dict(min=60, max=110, speed=2.4), stats={},
             unscored=["Chance on hit: something."]),
        dict(name="Crafted Belt", **{"from": "Blacksmithing 270"}, equip_loc="INVTYPE_WAIST", req_level=50,
             stats={"Stamina": 14, "Use healing per s": 2.4, "Fire resistance": 10}),
        dict(name="Unscored Relic", place="Keep", **{"from": "Warden"}, equip_loc="INVTYPE_RELIC", req_level=48,
             stats={}),
    ],
}
DELTAS = {"Keep Shield": [40.0, 80.0], "Keep Belt": [8.0, 12.0], "Keep Helm": [20.0, 20.0],
          "Keep Gloves": [6.0, 6.0], "Spire Shield": [100.0, 120.0], "Spire Sword": [-4.0, -8.0],
          "Crafted Belt": [None, 18.0]}
HARDER = {"Keep Shield": [30.0, 30.0], "Keep Belt": [10.0, 10.0], "Keep Helm": [15.0, 15.0],
          "Keep Gloves": [7.0, 7.0], "Spire Shield": [60.0, 60.0], "Spire Sword": [2.0, 2.0],
          "Crafted Belt": [16.0, 16.0]}
SLOTS = {"Keep Helm": 1, "Keep Gloves": 10}


def rows(harder=True):
    cands = pi.records(SPEC)
    return gp.plan_rows(cache_for(cands, DELTAS, slots=SLOTS), SPEC, cands,
                        cache_for(cands, HARDER, slots=SLOTS) if harder else None, set_slots={1, 10})


class Scores(unittest.TestCase):
    def test_cumulative_weights_and_full_stack_totals_share_the_same_sample(self):
        cands = pi.records(SPEC)
        cache = cache_for(cands, {"Keep Helm": [10, -2]}, slots=SLOTS)
        for profile, weight in zip(cache["profiles"], (9, 3)):
            profile["enemy_history"] = dict(pulls=20, weight=weight)
        scores = next(iter(cache["items"].values()))["scores"]
        for s in scores.values():
            s["scenarios"] = [dict(label="at 0 Stamina stacks", value=2),
                              dict(label="at 20 Stamina stacks", value=-18)]
        row, = gp.plan_rows(cache, SPEC, cands, set_slots={1})
        self.assertEqual((row["score"], row["no_stacks"], row["full_stacks"]), (7, 9, -11))
        text = gp.render(cache, [row], SPEC["places"], SPEC["source"])
        self.assertIn("| P1 | 20 | 9.0 |", text)
        self.assertIn("| Keep Helm | Head | 50 | +7.0 | +9.0 | -11 | Keep |", text)
        scores[1]["scenarios"].pop()
        row, = gp.plan_rows(cache, SPEC, cands)
        self.assertIsNone(row["full_stacks"])
        self.assertNotIn("Swaps that depend", gp.render(cache, [row], SPEC["places"], SPEC["source"]))

    def test_mean_weighs_each_profile_by_its_pulls(self):
        profiles = [dict(samples=1), dict(samples=3)]
        self.assertAlmostEqual(gp.mean_score({1: dict(delta=40.0), 2: dict(delta=80.0)}, profiles), 70.0)
        self.assertAlmostEqual(gp.mean_score({2: dict(delta=18.0)}, profiles), 18.0)   # only the profile that scored it
        self.assertIsNone(gp.mean_score({}, profiles))

    def test_rows_carry_place_source_and_set_slot(self):
        by_name = {r["name"]: r for r in rows()}
        self.assertNotIn("Unscored Relic", by_name)
        shield = by_name["Keep Shield"]
        self.assertAlmostEqual(shield["score"], 70.0)
        self.assertAlmostEqual(shield["harder"], 30.0)
        self.assertEqual((shield["place"], shield["slot"], shield["set_slot"]), ("Keep", "Shield", False))
        self.assertEqual(shield["by_profile"], [40.0, 80.0])
        self.assertTrue(by_name["Keep Helm"]["set_slot"])
        self.assertEqual(by_name["Crafted Belt"]["place"], gp.OTHER)
        self.assertEqual(by_name["Crafted Belt"]["by_profile"], [None, 18.0])
        self.assertIsNone(rows(harder=False)[0]["harder"])

    def test_stats_on_one_line(self):
        by_name = {r["name"]: r for r in rows()}
        self.assertEqual(by_name["Keep Belt"]["stats"], "15 Sta, 0.5% hit, 25 damage per block")
        self.assertEqual(by_name["Spire Sword"]["stats"], "60-110 dmg, speed 2.40")
        self.assertEqual(by_name["Crafted Belt"]["stats"], "14 Sta, 12 health/5s, 10 fire res")

    def test_worn_set_slots_need_two_pieces_of_one_set(self):
        worn = [dict(slot=1, set_id=5), dict(slot=10, set_id=5), dict(slot=7, set_id=9), dict(slot=6, set_id=None)]
        self.assertEqual(gp.worn_set_slots(worn), {1, 10})

    def test_stronger_enemies(self):
        fight = dict(MOB_LVL=45, MOB_RAW_HIT=200.0, N_MOBS=3)
        self.assertEqual(gp.stronger(5, 1.5)(fight), dict(MOB_LVL=50, MOB_RAW_HIT=300.0, N_MOBS=3))
        self.assertEqual(fight["MOB_LVL"], 45)                    # the measured inputs are left as they were
        self.assertEqual(gp.stronger(5, 1.5)({"N_MOBS": 1}), {"N_MOBS": 1})


class Places(unittest.TestCase):
    def setUp(self):
        self.summaries = {s["name"]: s for s in gp.place_summaries(rows(), SPEC["places"], 48)}

    def test_order_follows_the_list_then_other_sources(self):
        names = [s["name"] for s in gp.place_summaries(rows(), SPEC["places"], 48)]
        self.assertEqual(names, ["Keep", "Spire", gp.OTHER])

    def test_totals_take_the_best_item_per_slot_and_one_for_a_worn_set(self):
        keep = self.summaries["Keep"]
        self.assertEqual((keep["scored"], keep["listed"]), (4, 4))
        self.assertAlmostEqual(keep["total"], 70.0 + 11.0 + 20.0)          # the helm, not the helm and the gloves
        self.assertAlmostEqual(keep["harder"], 30.0 + 10.0 + 15.0)         # the same three items
        self.assertAlmostEqual(keep["now"], 70.0 + 11.0 + 6.0)             # the helm needs level 50
        self.assertAlmostEqual(keep["expected"], 11.0 * 0.25 + 20.0 * 0.5)  # the quest shield has no chance
        self.assertEqual([r["name"] for r in keep["top"]], ["Keep Shield", "Keep Helm", "Keep Belt"])

    def test_a_place_above_your_level_has_nothing_usable_now(self):
        spire = self.summaries["Spire"]
        self.assertEqual(spire["now"], 0)
        self.assertEqual(spire["listed"], 2)                      # the sword is listed for its harder score
        self.assertAlmostEqual(spire["total"], 115.0)             # and stays out of the total: it scores below worn
        self.assertEqual([r["name"] for r in spire["top"]], ["Spire Shield"])

    def test_upgrade_order_keeps_rising_scores_per_slot(self):
        steps = [(r["slot"], r["name"]) for r in gp.progression(rows())]
        self.assertEqual(steps, [("Shield", "Keep Shield"), ("Shield", "Spire Shield"), ("Head", "Keep Helm"),
                                 ("Hands", "Keep Gloves"), ("Waist", "Keep Belt"), ("Waist", "Crafted Belt")])


class Report(unittest.TestCase):
    def test_encounter_gains_survive_a_negative_average_without_changing_totals(self):
        cands = pi.records(SPEC)
        cache = cache_for(cands, {"Keep Helm": [3, -4, None], "Keep Belt": [.5, -1, -1],
                                  "Keep Shield": [8, 9, 10]}, samples=(1, 3, 1), slots=SLOTS)
        items = gp.plan_rows(cache, SPEC, cands, set_slots={1})
        helm = next(r for r in items if r["name"] == "Keep Helm")
        helm["unscored"] = ["Missing | effect"]
        text = gp.render(cache, items, SPEC["places"], SPEC["source"])
        section = text.split("## Upgrades for specific encounters")[1].split("## Places compared")[0]
        self.assertIn("| Keep Helm | Head † | 50 | -2.2 | P1 +3.00 |", section)
        self.assertIn("| P3 | Missing &#124; effect |", section)
        self.assertNotIn("Keep Belt", section)
        self.assertNotIn("Keep Shield", section)
        self.assertEqual(gp.place_summaries(items, SPEC["places"], 48)[0]["listed"], 1)

    def test_tables(self):
        cands = pi.records(SPEC)
        text = gp.render(cache_for(cands, DELTAS, slots=SLOTS), rows(), SPEC["places"], SPEC["source"], "Note.")
        self.assertIn("averaged over the 4 recorded pulls", text)
        self.assertIn("| Keep | 48-53 | 4 of 4 | +87 | +101 | +55 | +13 | Keep Shield (+70), Keep Helm (+20), "
                      "Keep Belt (+11) |", text)
        self.assertIn("| Keep Helm | Head † | 50 | +20 | +20 / +20 | +15 | 20 Sta | Warden (50%) |  |", text)
        self.assertIn("| Spire Sword | Weapon | 40 | -7.0 | -4.0 / -8.0 | +2.0 | 60-110 dmg, speed 2.40 | "
                      "Overlord (10%) | Chance on hit: something. (no number in the tooltip", text)
        self.assertIn("| Crafted Belt | Waist | 50 | +18 | — / +18 | +16 |", text)
        self.assertIn("| Waist | 50 | Crafted Belt | +18 | +16 | Other sources: Blacksmithing 270 |", text)
        self.assertIn("## Spire (levels 55-60)", text)

    def test_the_summary_line_counts_scored_and_listed_items(self):
        some = [dict(score=3.0, harder=None), dict(score=0.2, harder=0.9), dict(score=-1.0, harder=0.1)]
        self.assertEqual(gp.summary(some, Path("out.md")), "3 items scored, 2 listed; plan written to out.md.")

    def test_a_score_that_rounds_to_zero_has_no_sign(self):
        self.assertEqual([gp.fmt(x) for x in (-0.04, 0.0, 0.04, -0.06, 9.94, 9.96, None)],
                         ["0.0", "0.0", "0.0", "-0.1", "+9.9", "+10", "—"])

    def test_no_harder_column_without_harder_scores(self):
        cands = pi.records(SPEC)
        cache = cache_for(cands, DELTAS, slots=SLOTS)
        text = gp.render(cache, gp.plan_rows(cache, SPEC, cands), SPEC["places"], SPEC["source"])
        self.assertNotIn("Harder enemies", text)
        self.assertNotIn("†", text)                               # no worn set slots were given
        self.assertIn("| Keep Shield | Shield | 48 | +70 | +40 / +80 | 1900 armor, 40 block value | "
                      "Quest: Hold the Keep |  |", text)


class ArmorTypeAndMargin(unittest.TestCase):
    def setUp(self):
        self.spec = dict(SPEC, items=SPEC["items"] + [
            dict(name="Keep Mail Helm", place="Keep", **{"from": "Warden"}, chance=0.3, equip_loc="INVTYPE_HEAD",
                 req_level=48, armor_type="Mail", stats={"Stamina": 30})])
        self.cands = pi.records(self.spec)
        deltas = dict(DELTAS, **{"Keep Mail Helm": [30.0, 30.0]})
        self.cache = cache_for(self.cands, deltas, slots=SLOTS)
        for entry in self.cache["items"].values():
            for i, score in entry["scores"].items():
                score["margin"] = 4.0 if i == 1 else 8.0
        self.rows = gp.plan_rows(self.cache, self.spec, self.cands, set_slots={1, 10})

    def test_margin_is_weighted_like_the_score(self):
        helm = next(r for r in self.rows if r["name"] == "Keep Helm")
        self.assertAlmostEqual(helm["margin"], (4.0 * 1 + 8.0 * 3) / 4)

    def test_other_class_armor_is_listed_but_left_out_of_totals_and_order(self):
        mail = next(r for r in self.rows if r["name"] == "Keep Mail Helm")
        self.assertEqual(mail["off_type"], "mail, meant for hunters and shamans")
        keep = next(s for s in gp.place_summaries(self.rows, SPEC["places"], 48) if s["name"] == "Keep")
        self.assertAlmostEqual(keep["total"], 70.0 + 11.0 + 20.0)         # the plate helm, not the mail one
        self.assertIn("Keep Mail Helm", [r["name"] for r in keep["rows"]])
        self.assertNotIn("Keep Mail Helm", [r["name"] for r in gp.progression(self.rows)])
        text = gp.render(self.cache, self.rows, SPEC["places"], SPEC["source"])
        self.assertIn("| Keep Mail Helm | Head ‡ | 48 | +30 ±7 |", text)
        self.assertIn("‡ is armor meant for other classes (mail, meant for hunters and shamans)", text)
        self.assertIn("A score's ± is its margin", text)


class Levels48To60(unittest.TestCase):
    def test_every_item_names_a_listed_place_and_a_valid_chance(self):
        spec = yaml.safe_load((ROOT / "config" / "candidates" / "levels_48_60.yaml").read_text(encoding="utf-8"))
        places = [p["name"] for p in spec["places"]]
        self.assertEqual(len(places), len(set(places)))
        names = [it["name"] for it in spec["items"]]
        self.assertEqual(len(names), len(set(names)))
        for it in spec["items"]:
            self.assertIn(it["place"], places, it["name"])
            self.assertIn(it["equip_loc"], gp.SLOT_LABEL, it["name"])
            self.assertGreater(it["req_level"], 0, it["name"])
            if "chance" in it:
                self.assertTrue(0.01 <= it["chance"] <= 1, it["name"])


if __name__ == "__main__":
    unittest.main()
