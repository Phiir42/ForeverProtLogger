"""Enchants apart from items: model/enchants.py (taking an item's enchant off), model/enchant_values.py (each enchant's
own value), pipeline/enchant_catalog.py and config/enchants.yaml, and the enchant fields build_item_scores writes."""
import unittest

from test_model_modes import inputs_file, m
import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline import enchant_catalog
from model import enchants
from model.encounter_scores import score_profile


def item(name, location, slot=None, *, link=None, **stats):
    return dict(name=name, item_id=1, link=link, equip_loc=location, slot=slot, usable=True, stats=stats,
                enchant={}, unscored=[])


SPIKED = dict(item("Twilight Barrier", "INVTYPE_SHIELD", 17, link="item:275051:463:::::::51", Armor=1500),
              unscored=["Enchanted: Mithril Spike (16-20)"], mithril_spike=True)


class BaseItem(unittest.TestCase):
    def test_the_enchant_comes_off_and_is_kept_apart(self):
        sword = dict(item("Sword", "INVTYPE_WEAPONMAINHAND", 16, link="item:17719:803:::", Strength=5),
                     enchant={"Agility": 3}, unscored=["Use: something", "Enchanted: Weapon Damage +4"],
                     effects=[dict(text="Enchanted: Fiery Weapon", kind="damage"), dict(text="Chance on hit: x")],
                     procs=["Chance on hit: x"])
        base = enchants.base_item(sword)
        self.assertEqual(base["enchant"], {})
        self.assertEqual(base["unscored"], ["Use: something"])
        self.assertEqual([e["text"] for e in base["effects"]], ["Chance on hit: x"])
        self.assertEqual(base["stats"], {"Strength": 5})
        part = base["enchant_part"]
        self.assertEqual((part["key"], part["id"], part["name"]), ("803", 803, "Weapon Damage +4"))
        self.assertEqual(part["weapon_damage"], 4)
        self.assertEqual(part["stats"], {"Agility": 3})
        self.assertEqual([e["text"] for e in part["effects"]], ["Enchanted: Fiery Weapon"])

    def test_a_shield_without_its_spike_and_an_item_without_an_enchant(self):
        base = enchants.base_item(SPIKED)
        self.assertIs(base["mithril_spike"], False)
        self.assertEqual(base["unscored"], [])
        self.assertTrue(base["enchant_part"]["spike"])
        self.assertEqual(base["enchant_part"]["name"], "Mithril Spike")
        plain = item("Cloak", "INVTYPE_CLOAK", 15, Stamina=5)
        self.assertIs(enchants.base_item(plain), plain)
        self.assertIsNone(enchants.enchant_part(plain))

    def test_a_stats_enchant_without_a_line_is_named_by_its_stats(self):
        bracer = dict(item("Shackles", "INVTYPE_WRIST", 9, link="item:17746:927:::"), enchant={"Strength": 7})
        part = enchants.enchant_part(bracer)
        self.assertEqual((part["key"], part["name"]), ("927", "+7 Strength"))
        self.assertEqual(enchants.enchant_part(dict(bracer, link=None))["key"], "+7 Strength")


class Catalogue(unittest.TestCase):
    def test_entries_are_unique_and_go_on_known_slots(self):
        rows = enchants.load_catalog()
        ids = [r["id"] for r in rows]
        self.assertEqual(len(ids), len(set(ids)))
        for r in rows:
            self.assertTrue(set(r["slots"]) <= {1, 2, 3, 5, 6, 7, 8, 9, 10, 15, 16, 17}, r)
            self.assertTrue(r.get("stats") or r.get("effect") or r.get("spike") or r.get("weapon_damage"), r)
        by_id = {r["id"]: r for r in rows}
        self.assertEqual(by_id[463]["slots"], [17])
        self.assertEqual(by_id[1900]["effect"], "Crusader")

    def test_records_parse_the_proc_enchants(self):
        records = {r["link"]: r for r in enchants.catalog_records()}
        crusader = enchants.enchant_part(records["item:0:1900"])
        self.assertEqual(crusader["key"], "1900")
        self.assertEqual({e["kind"] for e in crusader["effects"]}, {"heal", "stats"})
        self.assertEqual(enchants.enchant_part(records["item:0:805"])["weapon_damage"], 4)
        self.assertTrue(enchants.enchant_part(records["item:0:463"])["spike"])

    def test_the_list_holds_what_a_paladin_can_get(self):
        by_id = {r["id"]: r for r in enchants.load_catalog()}
        for eid in (2583, 2589, 2605, 2622, 7603):  # Warrior only, Warlock only, Zul'Gurub, Ahn'Qiraj, unreleased
            self.assertNotIn(eid, by_id)
        self.assertEqual(by_id[1503]["stats"], {"Health": 150})
        self.assertEqual(by_id[1504]["stats"], {"Armor": 125})
        self.assertEqual(by_id[2545]["stats"], {"Dodge (1%)": 1})

    def test_other_classes_and_later_phases_are_left_out(self):
        stats = [0] * 40
        stats[2] = 10
        row = dict(effectId=1, spellId=1, name="Sigil", type=1, phase=1, unitStats=dict(stats=stats))
        self.assertTrue(enchant_catalog.wanted(row))
        self.assertTrue(enchant_catalog.wanted(dict(row, classAllowlist=[2])))
        self.assertFalse(enchant_catalog.wanted(dict(row, classAllowlist=[1])))
        self.assertFalse(enchant_catalog.wanted(dict(row, phase=2)))

    def test_a_kit_waits_for_its_character_level(self):
        links = [{r["link"] for r in enchants.catalog_records(level)} for level in (54, 60)]
        self.assertNotIn("item:0:8719", links[0])       # Wild Leather Armor Kit: "Requires Level 60"
        self.assertIn("item:0:8490", links[0])          # Rugged Armor Kit, which the Wild kit must not hide
        self.assertIn("item:0:8719", links[1])

    def test_dominated_stat_enchants_are_dropped(self):
        rows = [dict(id=1, spells=["a"], slots=[9], stats={"Stamina": 7}, name="+7 Stamina"),
                dict(id=2, spells=["b"], slots=[9, 17], stats={"Stamina": 9}, name="+9 Stamina"),
                dict(id=3, spells=["c"], slots=[8, 9], stats={"Stamina": 5}, name="+5 Stamina")]
        self.assertTrue(enchant_catalog.dominated(rows[0], rows))
        self.assertFalse(enchant_catalog.dominated(rows[2], rows))     # nothing better on feet


class Values(unittest.TestCase):
    def score(self, equipped, catalog=()):
        data = inputs_file()
        data["items"].update(equipped=equipped, bags=[])
        data["enchant_catalog"] = list(catalog)
        return score_profile(m, data, dict(N_MOBS=3), [(0.5, 30.0)])

    def test_a_worn_stat_enchant_is_worth_its_stats_and_leaves_the_item_value(self):
        bracer = dict(item("Shackles", "INVTYPE_WRIST", 9, link="item:17746:927:::", Strength=8),
                      enchant={"Strength": 7})
        result = self.score([bracer])
        run = m.model(N_MOBS=3, START_MANA=0.5, T_PULL=30, swaps={"e": {"Strength": -7}, "i": {"Strength": -8}})
        self.assertAlmostEqual(result["enchants"]["927"]["value"], -run["swaps"]["e"]["value"])
        self.assertAlmostEqual(result["worn"][9]["value"], -run["swaps"]["i"]["value"])
        self.assertTrue(result["enchants"]["927"]["worn"])
        self.assertEqual(result["enchants"]["927"]["slot"], 9)

    def test_spike_crusader_and_striking_have_value(self):
        data_sword = dict(item("Sword", "INVTYPE_WEAPONMAINHAND", 16, link="item:17719:0:::", Strength=5),
                          weapon=dict(min=40, max=75, speed=2.4))
        catalog = [r for r in enchants.catalog_records() if r["link"] in ("item:0:1900", "item:0:805")]
        result = self.score([SPIKED, data_sword], catalog)
        values = result["enchants"]
        self.assertGreater(values["463"]["value"], 0)       # the worn spike: what taking it off would lose
        self.assertGreater(values["1900"]["value"], 0)
        self.assertGreater(values["805"]["value"], 0)
        self.assertIn("Procs counted at their rates", values["1900"]["caveats"])
        self.assertEqual(values["1900"]["slots"], [16])


class TableFields(unittest.TestCase):
    def test_equipped_entries_and_profile_enchants(self):
        from pipeline import score_tables as bis
        shield = dict(SPIKED, link="|Hitem:275051:463:::::::51:1486::|h[Twilight Barrier]|h")
        out = bis.equipped_entries([shield])
        self.assertEqual(out[17]["enchant"], "463")
        self.assertEqual(out[17]["stats"], {"Armor": 1500})
        self.assertTrue(out[17]["simple"])                  # without the spike a shield is its stats
        profile, info = {}, {}
        bis.add_enchants(profile, {"463": dict(name="Mithril Spike", worn=True, value=2.5, caveats=[], slot=17,
                                             item="Twilight Barrier")}, info)
        self.assertEqual(profile["enchants"], {"463": {"value": 2.5}})
        self.assertEqual(info, {"463": {"name": "Mithril Spike", "slot": 17, "item": "Twilight Barrier"}})

    def test_a_worn_weapon_says_whether_its_estimate_leaves_anything_out(self):
        """Inventor's Focal Sword has critical chance, spell power and a Fiery Weapon enchant, which is scored apart."""
        from pipeline import fpl_common, fpl_items
        from pipeline import score_tables as bis
        consts = fpl_common.load_constants()
        lines = ["Inventor's Focal Sword", dict(l="36 - 67 Damage", r="Speed 2.20"),
                 "Equip: Improves your chance to get a critical strike by 1.0%.",
                 "Equip: Increases damage and healing done by magical spells and effects by up to 60."]

        def worn(*extra, **fields):
            tooltip = [ln if isinstance(ln, dict) else dict(l=ln) for ln in [*lines, *extra]]
            sword = dict(name=lines[0], slot=16, link="item:17719:803:::", equip_loc="INVTYPE_WEAPONMAINHAND",
                         tooltip=tooltip, **{"class": "Weapon", "subclass": "One-Handed Swords"})
            return bis.equipped_entries([dict(fpl_items.item_record(sword, consts, {}, 57), **fields)])[16]

        sword = worn("Enchanted: Fiery Weapon")
        self.assertEqual(sword["stats"], {"Crit (1%)": 1, "Spell power": 60})
        self.assertFalse(sword["simple"])                   # the scores still treat it as a weapon
        self.assertTrue(sword["counted"])
        for extra in ("Chance on hit: Blasts a target for 50 Fire damage.", "Equip: Grow wings.", "Use: Grow wings.",
                      dict(l="Brilliant Mana Oil", v_left=600)):
            with self.subTest(extra=extra):
                self.assertNotIn("counted", worn(extra))
        self.assertNotIn("counted", worn(set_id=1))


if __name__ == "__main__":
    unittest.main()
