"""pipeline/prescore_items.py: candidate lists become item records the gear scorer accepts."""
from pathlib import Path
import unittest

import yaml

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline import prescore_items as pi
from pipeline import score_tables as bis

ROOT = Path(__file__).resolve().parents[1]


class Records(unittest.TestCase):
    def test_the_alcaz_list_loads_and_keys(self):
        spec = yaml.safe_load((ROOT / "config" / "candidates" / "alcaz_prison.yaml").read_text(encoding="utf-8"))
        recs = pi.records(spec)
        self.assertEqual(len(recs), len(spec["items"]))
        self.assertEqual(len({bis.item_key(r["link"]) for r in recs}), len(recs))
        girdle = next(r for r in recs if r["name"] == "Girdle of Extracted Answers")
        self.assertNotIn("Shield spike damage", girdle["stats"])
        effect, = girdle["effects"]
        self.assertEqual((effect["trigger"], effect["amount"], effect["school"]), ("block", 25, "Physical"))
        buckler = next(r for r in recs if r["name"] == "Fatebound Buckler")
        self.assertIs(buckler["mithril_spike"], False)
        self.assertTrue(all(r["usable"] and r["slot"] is None for r in recs))

    def test_candidate_obeys_worn_copy_limit_without_sharing_its_cache_key(self):
        spec = {"items": [dict(id=17774, name="Mark", equip_loc="INVTYPE_TRINKET")]}
        mark, = pi.records(spec)
        self.assertEqual(mark["item_id"], 17774)
        self.assertNotEqual(bis.item_key(mark["link"]), bis.item_key("item:17774"))
        worn = {13: dict(item_id=17774, equip_limit=dict(group=None, count=1))}
        self.assertTrue(bis.model_modes.can_equip_copy(mark, worn, 13))
        self.assertFalse(bis.model_modes.can_equip_copy(mark, worn, 14))
        worn[13]["equip_limit"] = False
        self.assertTrue(bis.model_modes.can_equip_copy(mark, worn, 14))

    def test_unscored_effects_are_kept(self):
        recs = pi.records({"items": [dict(name="T", equip_loc="INVTYPE_TRINKET", stats={"Defense": 1},
                                          unscored=["Use: something"])]})
        self.assertEqual(recs[0]["unscored"], ["Use: something"])
        self.assertNotIn("mithril_spike", recs[0])

    def test_wowhead_struck_proc_is_read_with_its_cooldown(self):
        text = ("Has a 2% chance when struck in combat of increasing all stats by 21 for 1 min. "
                "(Proc chance: 2%, 2m cooldown)")
        recs = pi.records({"items": [dict(name="Mark", equip_loc="INVTYPE_TRINKET", stats={}, unscored=[text])]})
        self.assertEqual(recs[0]["unscored"], [])
        self.assertEqual(recs[0]["effects"][0]["cooldown_s"], 120)
        self.assertEqual(recs[0]["effects"][0]["chance"], 0.02)
        self.assertEqual(recs[0]["effects"][0]["stats"]["Stamina"], 21)

    def test_set_thresholds_and_procs_follow_forever_item_ids(self):
        spec = yaml.safe_load((ROOT / "config" / "candidates" / "levels_48_60.yaml").read_text(encoding="utf-8"))
        records = pi.records(spec)
        sets = [r for r in records if r["set_lines"]]
        from pipeline import gear_plan
        summary = gear_plan.set_table([dict(set_name=r["set_name"], bonuses=r["set_lines"]) for r in sets])
        self.assertEqual(sum(s.startswith("| ") for s in summary), 31)
        self.assertTrue(any("Assumed proc rate" in s for s in summary))
        self.assertTrue(any("control or utility" in s for s in summary))
        self.assertEqual(len(sets), 34)
        self.assertEqual(len({r["set_id"] for r in sets}), 8)
        for item in sets:
            self.assertFalse(any(t.startswith("Set bonuses") for t in item["unscored"]))
            self.assertTrue(all(not line["active"] for line in item["set_lines"]))
        soul = next(r for r in sets if r["item_id"] == 226989)
        self.assertEqual(soul["set_id"], 1673)
        for sid, n, value, trigger in ((1673, 4, 65, "attack"), (124, 3, 70, "struck")):
            rec = next(r for r in sets if r["set_id"] == sid)
            line = next(ln for ln in rec["set_lines"] if ln["pieces"] == n)
            self.assertEqual(line["stats"], {})
            effect, = line["effects"]
            self.assertEqual(effect["trigger"], trigger)
            self.assertEqual(effect["seconds"], 10)
            self.assertEqual(effect["stats"], {"Spell power": value})
        gladiator = next(r for r in sets if r["set_id"] == 1)
        gained = bis.model_modes.set_completion(gladiator, None, {1: dict(pieces=2)})
        self.assertEqual(gained["stats"], {"Attack power": 20.})
        self.assertIsNone(bis.model_modes.set_completion(gladiator, None, {}))

    def test_omission_reason_reaches_the_tooltip(self):
        rec, = pi.records({"items": [dict(name="Carrot", equip_loc="INVTYPE_TRINKET",
                                         unscored=["Increases mount speed by 3%."])]})
        note, = bis.model_modes.unscored_caveats(rec)
        self.assertIn("mounted only", note)
        self.assertIn("3%", note)

    def test_every_candidate_list_loads(self):
        for path in sorted((ROOT / "config" / "candidates").glob("*.yaml")):
            spec = yaml.safe_load(path.read_text(encoding="utf-8"))
            recs = pi.records(spec)
            self.assertEqual(len({bis.item_key(r["link"]) for r in recs}), len(recs), path.name)
            for r in recs:
                if r["equip_loc"] in ("INVTYPE_WEAPON", "INVTYPE_WEAPONMAINHAND"):
                    self.assertTrue(all(r["weapon"][k] > 0 for k in ("min", "max", "speed")), r["name"])


class Enhancements(unittest.TestCase):
    def test_valued_with_each_profiles_weights(self):
        cache = {"profiles": [{"label": "A", "weights": {"Spell power": 0.5, "Armor": 0.05}},
                              {"label": "B", "weights": {"Spell power": 0.4}}]}
        spec = {"enhancements": [dict(name="Kit", count=4, stats={"Spell power": 5, "Armor": 32}),
                                 dict(name="Elixir", stats={"Spell power": 40})]}
        kit, elixir = pi.enhancements(cache, spec)
        self.assertEqual(kit["name"], "Kit x4")
        self.assertAlmostEqual(kit["cells"][0], 4 * (2.5 + 1.6))
        self.assertIsNone(kit["cells"][1])               # B has no armor weight: no value rather than a wrong one
        self.assertAlmostEqual(elixir["cells"][1], 16.0)
        self.assertIn("| Kit x4 | +16.4 | — |", pi.enhancement_table(cache, [kit, elixir]))

    def test_an_enchant_on_listed_slots_is_net_of_the_one_it_replaces(self):
        cache = {"profiles": [{"label": "A", "weights": {"Spell power": 0.5, "Armor": 0.05, "Strength": 0.2}}]}
        spec = {"enhancements": [dict(name="Kit", slots=[7, 10], stats={"Spell power": 5, "Armor": 32})]}
        worn = [dict(slot=10, enchant={"Strength": 7}), dict(slot=7, enchant={})]
        kit, = pi.enhancements(cache, spec, worn)
        self.assertEqual(kit["name"], "Kit x2")
        self.assertAlmostEqual(kit["cells"][0], 2 * (2.5 + 1.6) - 7 * 0.2)

    def test_an_empty_slot_gets_no_kit_and_an_unread_enchant_is_named(self):
        cache = {"profiles": [{"label": "A", "weights": {"Spell power": 0.5, "Armor": 0.05}}]}
        spec = {"enhancements": [dict(name="Kit", slots=[5, 10], stats={"Spell power": 5, "Armor": 32})]}
        worn = [dict(slot=5, name="Chest", enchant={}, unscored=["Enchanted: +100 Health"])]
        kit, = pi.enhancements(cache, spec, worn)
        self.assertEqual(kit["name"], "Kit")
        self.assertAlmostEqual(kit["cells"][0], 2.5 + 1.6)
        self.assertIn("'Enchanted: +100 Health' on Chest", kit["note"])

    def test_item_level_and_unread_enchants(self):
        cache = {"profiles": [{"label": "A", "weights": {"Spell power": 0.5, "Armor": 0.05}}]}
        spec = {"enhancements": [dict(name="Kit", slots=[5, 10], min_item_level=35, stats={"Spell power": 6})]}
        worn = [dict(slot=5, name="Chest", item_level=30, enchant={}),
                dict(slot=10, name="Gloves", item_level=40, enchant={}, link="|Hitem:1:866::|h[Gloves]|h")]
        kit, = pi.enhancements(cache, spec, worn)
        self.assertAlmostEqual(kit["cells"][0], 3.0)     # the item-level-30 chest can't take it
        self.assertIn("enchant on Gloves the export couldn't read", kit["note"])


if __name__ == "__main__":
    unittest.main()

    def test_catalog_moves_listed_rows_out_of_the_bag_items(self):
        from pipeline import candidate_items
        spec = {"items": [dict(name="A", id=111, equip_loc="INVTYPE_WAIST", stats={}),
                          dict(name="B", equip_loc="INVTYPE_WAIST", stats={})]}
        recs = candidate_items.records(spec)
        keys = [bis.item_key(r["link"]) for r in recs]
        cache = {"items": {keys[0]: {"name": "A"}, keys[1]: {"name": "B"}, "item:5:0:0:0:0:0:0": {"name": "own"}}}
        self.assertEqual(candidate_items.catalog(cache, recs, spec), {111: {"name": "A"}})
        self.assertEqual(list(cache["items"]), ["item:5:0:0:0:0:0:0"])
