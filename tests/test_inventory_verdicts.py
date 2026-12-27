"""Wear, Keep or Sell for saved bag and bank gear: pipeline/inventory_verdicts.py and ItemVerdicts.lua."""
import os
import unittest

import checkout_paths  # noqa: F401
from model import item_effects
from model.item_lines import PROFESSION_ONLY
from pipeline import inventory_verdicts as iv
from harness import ADDON_DIR, ITEM_SCORE_FILES, Game

PROFILES = [{"label": "1 attacker"}, {"label": "2-4 attackers"}, {"label": "5+ attackers"}, {"label": "Boss X"}]


def scores(*deltas, margin=1.0, scenarios=None, slot=15):
    return {i + 1: {"delta": d, "margin": margin, "slot": slot, "scenarios": scenarios or []}
            for i, d in enumerate(deltas)}


def cache(items, loadouts=None, level=52):
    return {"level": level, "profiles": PROFILES, "items": items, "loadouts": loadouts or {},
            "equipped": {15: {"name": "Worn Cloak"}}}


def item(key, **kw):
    base = {"link": key, "name": key, "usable": True, "cls": "Armor", "subclass": "Plate",
            "equip_loc": "INVTYPE_CHEST", "sell_price": 6976}
    base.update(kw)
    return base


def key_for(link):
    if not link:
        raise ValueError("no link")
    return link


class VerdictTest(unittest.TestCase):
    def run_one(self, record, table):
        return iv.verdict(record, table, record["link"])

    def test_smelting_is_the_only_use_even_against_an_empty_slot(self):
        # Smelting Pants are legs (slot 7), and the cache has nothing worn there. The same record under another item
        # ID is a combat upgrade, so the Keep comes from the smelting rule.
        table = cache({"a": {"scores": scores(20, 20, 20, 20, slot=7)}})
        pants = item("a", item_id=5199, name="Smelting Pants", equip_loc="INVTYPE_LEGS")
        self.assertEqual(self.run_one(pants, table), ("Keep", "smelting"))
        self.assertEqual(self.run_one(dict(pants, item_id=51990), table)[0], "Wear")

    def test_a_piece_that_a_quest_trades_for_a_better_one_is_kept_until_you_have_that_one(self):
        # Lightforge Legplates lose to worn gear, and the vendor would take them for good (they bind on pickup).
        table = cache({"a": {"scores": scores(-9, -8, -7, -5)}})
        legs = item("a", item_id=16728, name="Lightforge Legplates")
        table["trade_ups"] = iv.trade_ups(table, {"bags": [legs]})
        self.assertEqual(self.run_one(legs, table), ("Keep", "a level 58 quest trades it for Soulforge Legguards"))
        better = cache({"a": {"scores": scores(9, 8, 7, 5)}})
        better["trade_ups"] = table["trade_ups"]
        self.assertEqual(self.run_one(legs, better)[0], "Wear")
        for place in ({"equipped": {7: {"name": "Soulforge Legguards"}}}, {}):
            owned = {**table, **place}
            bank = [] if place else [{"name": "Soulforge Legguards"}]
            owned["trade_ups"] = iv.trade_ups(owned, {"bags": [legs], "bank": bank})
            self.assertEqual(self.run_one(legs, owned)[0], "Sell")
            self.assertIn(16727, owned["trade_ups"])

    @staticmethod
    def judge(costs, situation=None, usual=(-30.0, 0.0, 0.0), **kw):
        """The verdict of an item that wins no fight. costs has a changed cost, {goal: (gap, se, rate)}, for some
        profiles, in the situation; the item is a clear loss elsewhere. usual is its cost in damage without the
        situation."""
        table = cache({"a": {"scores": scores(-9, -8, -7, -5, -5)}})
        table["profiles"] = []
        for label, share in (("1 attacker", .1), ("2-4 attackers", .3), ("5+ attackers", .4), ("Boss X", .1), ("Boss Y", .1)):
            clear = {goal: dict(gap=-30.0, se=0.0, rate=0.0) for goal in ("balanced", "survival", "damage")}
            changed = costs.get(label, {})
            special = changed if changed is None else {
                **clear, **{goal: dict(zip(("gap", "se", "rate"), made)) for goal, made in changed.items()}}
            plain = {**clear, "damage": dict(zip(("gap", "se", "rate"), usual))}
            rows = [(None, special)] if situation is None else [(None, plain), (situation, special)]
            table["profiles"].append(dict(label=label, share=share, regret=dict(equal=8.0, items={"a": rows})))
        return iv.verdict(item("a", **kw), table, "a")

    def test_sell_needs_a_loss_that_is_certain(self):
        self.assertEqual(self.judge({}), ("Sell", "69s 76c"))
        # A loss of 5 with an error of 6 can be a gain of 7, less than the 8 that count as equal. With 7 it can be 9.
        self.assertEqual(self.judge({"5+ attackers": {"balanced": (-5.0, 6.0, 0.0)}})[0], "Sell")
        self.assertEqual(self.judge({"5+ attackers": {"balanced": (-5.0, 7.0, 0.0)}}),
                         ("Keep", "undecided for 5+ mobs"))
        self.assertEqual(self.judge({"5+ attackers": {"survival": (-5.0, 5.0, 5.0)}})[0], "Keep")
        # A difference that is itself more than what counts as equal is no matter of doubt.
        self.assertEqual(self.judge({"5+ attackers": {"balanced": (9.0, 0.0, 0.0)}}),
                         ("Keep", "may be better for 5+ mobs"))

    def test_one_set_is_judged_over_a_whole_run(self):
        # An uncertain loss in small pulls, a tenth of the run, can't make up for a certain one in the others.
        self.assertEqual(self.judge({"1 attacker": {"balanced": (-1.0, 9.6, 0.0)}})[0], "Sell")
        # Bosses share one simulation: their errors don't average out, where those of other pulls do.
        both = {boss: {"balanced": (0.0, 5.0, 0.0)} for boss in ("Boss X", "Boss Y")}
        self.assertEqual(self.judge(both), ("Keep", "undecided for bosses"))
        pulls = ("1 attacker", "2-4 attackers", "5+ attackers", "Boss X", "Boss Y")
        self.assertEqual(self.judge({label: {"balanced": (3.0, 0.0, 2.4)} for label in pulls})[0], "Sell")
        self.assertEqual(self.judge({label: {"balanced": (3.0, 0.0, 2.6)} for label in pulls}),
                         ("Keep", "undecided for whole dungeon runs"))

    def test_a_weapon_that_kills_faster_is_kept_for_questing(self):
        def judged(one, few, **kw):
            return self.judge({"1 attacker": {"damage": (one, 0.1, 0.0)}, "2-4 attackers": {"damage": (few, 0.1, 0.0)}},
                              **kw)
        self.assertEqual(judged(1.0, 1.0)[0], "Sell")
        self.assertEqual(judged(3.0, 3.0), ("Keep", "may kill faster in small pulls"))
        self.assertEqual(judged(9.0, 7.0, situation=("enchant", "Fiery Weapon")),
                         ("Keep", "may kill faster in small pulls once it has Fiery Weapon too"))
        # The price of a weapon's damage can be off by 0.9 points (one standard error).
        weapon = dict(equip_loc="INVTYPE_WEAPONMAINHAND")
        self.assertEqual(judged(-1.0, -1.0, **weapon)[0], "Sell")
        self.assertEqual(judged(0.6, 0.6, **weapon)[0], "Sell")
        self.assertEqual(judged(0.6, 0.6)[0], "Sell")
        self.assertEqual(judged(0.8, 0.8, **weapon), ("Keep", "undecided if it kills faster in small pulls"))
        self.assertEqual(judged(0.8, 0.8)[0], "Sell")
        self.assertEqual(judged(3.0, 3.0, **weapon), ("Keep", "may kill faster in small pulls"))
        # A gain with the enchant is named before the doubt without it.
        self.assertEqual(judged(9.0, 7.0, situation=("enchant", "Fiery Weapon"), usual=(1.0, 0.0, 0.0), **weapon),
                         ("Keep", "may kill faster in small pulls once it has Fiery Weapon too"))

    def test_a_weapon_with_extra_attacks_needs_a_larger_loss(self):
        # The price missed Ironfoe by 4.8 points, and Flurry Axe is faster outdoors than its price says.
        def judged(gap, text):
            costs = {label: {"damage": (gap, 0.1, 0.0)} for label in ("1 attacker", "2-4 attackers")}
            effects = item_effects.parse(text)
            self.assertTrue(effects)
            return self.judge(costs, equip_loc="INVTYPE_WEAPONMAINHAND", effects=effects)
        for text in ("Chance on hit: Grants 1 extra attack on your next swing.",
                     "Chance on hit: Increases your attack speed by 30% for 5 sec."):
            with self.subTest(text):
                self.assertEqual(judged(-1.0, text), ("Keep", "undecided if it kills faster in small pulls"))
                self.assertEqual(judged(-2.6, text)[0], "Sell")
        self.assertEqual(judged(-1.0, "Chance on hit: Wounds the target for 50 damage.")[0], "Sell")

    def test_an_item_for_some_areas_or_enemies_is_judged_there(self):
        best = {"5+ attackers": {"balanced": (12.0, 1.0, 0.0)}}
        self.assertEqual(self.judge(best, ("area", "Forest")), ("Keep", "may be better for 5+ mobs in Forest areas"))
        self.assertEqual(self.judge(best, ("creature", "Demon")), ("Keep", "may be better for 5+ mobs against Demon enemies"))
        self.assertEqual(self.judge({}, ("creature", "Demon"))[0], "Sell")
        self.assertEqual(self.judge({"5+ attackers": None}, ("area", "Night")), ("Keep", "not fully scored in Night areas"))
        self.assertEqual(self.judge({"5+ attackers": None}), ("Keep", "not fully scored"))

    def test_wins_every_pull_size_is_wear(self):
        table = cache({"a": {"scores": scores(2, 3, 4, -1)}})
        self.assertEqual(self.run_one(item("a"), table), ("Wear", "replaces Worn Cloak"))

    def test_wear_names_the_worn_trinket_for_each_pull_size(self):
        def table(*slots):
            rows = scores(*[5] * len(slots))
            for i, slot in enumerate(slots):
                rows[i + 1]["slot"] = slot
            return dict(cache({"a": {"scores": rows}}), equipped={13: {"name": "Essence"}, "14": {"name": "Jewel"}},
                        profiles=[*PROFILES, {"label": "Boss Y"}])
        self.assertEqual(self.run_one(item("a"), table(13, 13, 14, 14, 14)),
                         ("Wear", "replaces Essence on single target and 2-4 mobs, Jewel on 5+ mobs and bosses"))
        self.assertEqual(self.run_one(item("a"), table(14, 14, 14, 14, 14)), ("Wear", "replaces Jewel"))
        self.assertEqual(self.run_one(item("a"), table(14, 14, 14, 14, 13)),
                         ("Wear", "replaces Jewel on single target, 2-4 mobs, 5+ mobs and Boss X, Essence on Boss Y"))
        self.assertEqual(self.run_one(item("a"), table(13, 13, 14, 14, 12)), ("Wear", "beats worn gear"))

    def test_the_verdict_states_a_counted_use_and_a_lost_enchant(self):
        cloud = dict(kind="damage", trigger="use", cooldown_s=600.0, targets=4, over_s=20.0, amount=1400.0)
        table = cache({"a": {"scores": scores(-1, -1, 4, 5)}})
        rates = dict(interval=90, n_mobs=4)
        table["profiles"] = [dict(p, effect_rates=dict(rates, use_band=band, boss=band == "boss"))
                             for p, band in zip(PROFILES, ("1", "2-4", "5+", "boss"))]
        self.assertEqual(self.run_one(item("a", effects=[cloud]), table),
                         ("Keep", "5+ mobs, Boss X; counts on a use in about 1 in 5 pulls"))
        table = cache({"a": {"scores": scores(2, 3, 4, 5, slot=16)}})
        table.update(equipped={16: {"name": "Sword", "enchant": "803"}}, enchants={"803": {"name": "Fiery Weapon"}})
        fist = item("a", cls="Weapon", subclass="Fist Weapon", equip_loc="INVTYPE_WEAPON", name="Fist")
        self.assertEqual(self.run_one(fist, table),
                         ("Wear", "replaces Sword; not counted: you lose Fiery Weapon on Sword"))
        self.assertEqual(self.run_one(dict(fist, enchant_name="Fiery Weapon"), table), ("Wear", "replaces Sword"))

    def test_a_lost_weapon_enchant_counts_against_wearing_the_new_weapon(self):
        # Level 55, 25 December 2026: Fist of the Damned against Inventor's Focal Sword with Fiery Weapon.
        table = cache({"a": {"scores": scores(9.1, 17.7, 7.5, 4, slot=16)}})
        table.update(equipped={16: {"name": "Sword", "enchant": "803"}}, enchants={"803": {"name": "Fiery Weapon"}},
                     profiles=[dict(p, enchants={"803": {"value": v}, "1900": {"value": v + 12}})
                               for p, v in zip(PROFILES, (20.7, 15.4, 14.2, 14))])
        fist = item("a", cls="Weapon", subclass="One-Handed Maces", equip_loc="INVTYPE_WEAPON", name="Fist")
        self.assertEqual(self.run_one(fist, table), ("Keep", "replaces Sword once it has Fiery Weapon too"))
        self.assertEqual(self.run_one(dict(fist, enchant_name="Fiery Weapon"), table), ("Wear", "replaces Sword"))
        crusader = dict(fist, enchant_name="Crusader", link="item:10804:1900:::")
        table["items"][crusader["link"]] = table["items"]["a"]
        self.assertEqual(self.run_one(crusader, table),
                         ("Wear", "replaces Sword; counts losing Fiery Weapon on Sword and gaining Crusader on Fist"))
        table["items"]["a"]["scores"] = scores(30, 30, 30, 30, slot=16)
        self.assertEqual(self.run_one(fist, table), ("Wear", "replaces Sword; counts losing Fiery Weapon on Sword"))

    def test_wins_some_fights_is_keep_for_those(self):
        table = cache({"a": {"scores": scores(-2, -1, 4, 5)}})
        self.assertEqual(self.run_one(item("a"), table), ("Keep", "5+ mobs, Boss X"))

    def test_loses_everywhere_is_sell_with_price(self):
        table = cache({"a": {"scores": scores(-2, -1, -4, -5)}})
        self.assertEqual(self.run_one(item("a"), table), ("Sell", "69s 76c"))

    def test_off_type_must_clear_its_margin(self):
        table = cache({"a": {"scores": scores(1.5, 1.5, 1.5, 1.5, margin=1.0)}})
        self.assertEqual(self.run_one(item("a", subclass="Leather"), table)[0], "Sell")
        self.assertEqual(self.run_one(item("a", subclass="Mail"), table)[0], "Wear")
        self.assertEqual(self.run_one(item("a", subclass="Mail"), dict(table, level=30))[0], "Wear")
        self.assertEqual(self.run_one(item("a", subclass="Cloth", equip_loc="INVTYPE_CLOAK"), table)[0], "Wear")

    def test_scenario_win_names_the_situation(self):
        under = [{"label": "underwater (swim speed +33%)", "value": 6}]
        table = cache({"a": {"scores": scores(-2, -2, -2, -2, scenarios=under)}})
        self.assertEqual(self.run_one(item("a"), table), ("Keep", "underwater"))

    def test_travel_profession_and_level_items_are_kept(self):
        table = cache({"c": {"scores": scores(-9, -9, -9, -9)}})
        swim = item("c", unscored=["Equip: Swim speed increased by 33%."])
        self.assertEqual(self.run_one(swim, table), ("Keep", "swimming"))
        pole = item("p", usable=False, subclass="Fishing Pole", why_not="can't use Weapon / Fishing Pole")
        self.assertEqual(self.run_one(pole, table), ("Keep", "fishing"))
        pick = item("m", usable=False, item_id=2901, why_not="can't use Weapon / Miscellaneous")
        self.assertEqual(self.run_one(pick, table), ("Keep", "mining"))
        pants = item("s", effects=[{"text": "Equip: Reduces the crafting time of Smelt Copper by 25%.",
                                    "reason": "profession or quest"}])
        self.assertEqual(self.run_one(pants, cache({"s": {"scores": scores(-9, -9, -9, -9)}})),
                         ("Keep", "smelting"))
        later = item("l", usable=False, req_level=55, why_not="requires level 55")
        self.assertEqual(self.run_one(later, table), ("Keep", "level 55"))

    def test_only_balanced_or_survival_sets_keep_an_item(self):
        loss = {"a": {"scores": scores(-2, -2, -2, -2)}}
        threat = {"a": {"details": ["2-4 attackers, threat set, time to death -12.4%, threat +0.0%"]}}
        self.assertEqual(self.run_one(item("a"), cache(loss, threat))[0], "Sell")
        survival = {"a": {"details": ["Boss X, survival set (2 swaps), time to death +1.0%, threat +0.0%"]}}
        self.assertEqual(self.run_one(item("a"), cache(loss, survival))[1], "part of a best set (/fpl gear)")

    def test_unscored_usable_item_is_not_sold(self):
        self.assertEqual(self.run_one(item("z"), cache({})), ("Keep", "not scored yet"))

    def test_verdicts_and_report(self):
        table = cache({"a": {"scores": scores(-2, -1, -4, -5)}})
        found = iv.verdicts(table, {"bags": [item("a"), item("a"), {"link": None}],
                                    "bank": [item("b", sell_price=0, usable=False, why_not="can't use x")]}, key_for)
        self.assertEqual(set(found), {"a", "b"})
        self.assertEqual(found["b"]["why"], "no vendor price")
        text = "\n".join(iv.lines(found))
        self.assertIn("| a | bags | Sell | 69s 76c |", text)
        self.assertIn("Selling every Sell item brings 69s 76c.", text)
        self.assertEqual(iv.money(1234567), "123g 45s 67c")


PRELUDE = """
Enum.TooltipDataType = { Item = 0 }
TooltipDataProcessor = { AddTooltipPostCall = function(_, fn) FPLTestVerdictCall = fn end }
"""


class VerdictAddonTest(unittest.TestCase):
    def setUp(self):
        files = [*ITEM_SCORE_FILES, os.path.join(ADDON_DIR, "ItemVerdicts.lua")]
        self.game = Game(addon_files=files, prelude=PRELUDE).login()
        self.link = "|Hitem:19509:8204:::::::52:1486::1::1:28:5247:::::|h[Dusty Mail Boots]|h"
        key = "item:19509:8204:0:0:0:0:0:0:1:0:1:28:5247"
        self.game.G.FPLGearScores = self.game.to_lua({"snapshot_id": 266, "character_guid": self.game.G.UnitGUID("player"),
                                                        "verdicts": {
            key: {"name": "Dusty Mail Boots", "verdict": "Sell", "why": "69s 76c", "sell": 6976, "where": "bags"},
            "item:273084:0:0:0:0:0:0:0:1:0:1:28:5254": {"name": "Cloak of Hermitic Bliss", "verdict": "Keep",
                                                        "why": "swimming", "where": "bags"}}})

    def lines(self, tip):
        name = tip.GetName(tip)
        g = self.game.G
        return [g[f"{name}TextLeft{i}"].GetText(g[f"{name}TextLeft{i}"]) for i in range(1, tip.NumLines(tip) + 1)]

    def test_addon_profession_rules_match_the_pc_before_a_bag_scan(self):
        rule = self.game.ns.itemEstimate.professionOnly
        for item_id, purpose in PROFESSION_ONLY.items():
            self.assertEqual(rule(f"item:{item_id}:0:0:0:0:0:0"), purpose)
            self.assertEqual(rule(f"item:{item_id}:8204:0:0:0:0:0"), purpose)
        self.assertIsNone(rule("item:51990:0:0:0:0:0:0"))

    def test_smelting_pants_tooltip_before_first_bag_scan(self):
        for link in ("|Hitem:5199|h[Pants]|h", self.link.replace("19509", "5199")):
            entry = self.game.ns.itemVerdicts.verdictFor(link)
            self.assertIsNotNone(entry)
            self.assertEqual((entry.verdict, entry.why), ("Keep", "smelting"))

    def test_a_trade_up_piece_shows_its_reason_before_it_is_in_the_bags(self):
        why = "a level 58 quest trades it for Soulforge Legguards"
        table, verdict_for = self.game.G.FPLGearScores, self.game.ns.itemVerdicts.verdictFor
        table.trade_ups = self.game.to_lua({16728: why})
        link = "|Hitem:16728::::::::54:1486::1::::::|h[Lightforge Legplates]|h"
        self.assertEqual((verdict_for(link).verdict, verdict_for(link).why), ("Keep", why))
        self.assertIsNone(verdict_for(link.replace("16728", "16727")))
        table.character_guid = "Player-1-00000000"
        self.assertIsNone(verdict_for(link))

    def test_tooltip_line_once(self):
        g = self.game.G
        tip = g.GameTooltip
        tip.SetText(tip, "Dusty Mail Boots")
        data = self.game.to_lua({"hyperlink": self.link})
        g.FPLTestVerdictCall(tip, data)
        g.FPLTestVerdictCall(tip, data)
        self.assertEqual(self.lines(tip).count("FPL: Sell (69s 76c)"), 1)

    def test_smelting_pants_override_an_old_sell_verdict_without_changing_other_items(self):
        saved = self.game.G.FPLGearScores.verdicts
        saved["item:5199:1:0:0:0:0:0"] = self.game.to_lua(dict(
            name="Smelting Pants", verdict="Sell", sell=10000, where="bank"))
        lines = []
        self.game.ns.showVerdicts(lines.append)
        self.assertIn("  Keep: Smelting Pants (smelting) [bank]", lines)
        self.assertIn("  Selling all Sell items: 69s 76c", lines)

    def test_list_command(self):
        said = []
        self.game.ns.showVerdicts(said.append)
        self.assertEqual(said[0], "Bags and bank from snapshot #266:")
        self.assertEqual(said[1:], ["  Keep: Cloak of Hermitic Bliss (swimming)", "  Sell: Dusty Mail Boots (69s 76c)",
                                    "  Selling all Sell items: 69s 76c"])


if __name__ == "__main__":
    unittest.main()
