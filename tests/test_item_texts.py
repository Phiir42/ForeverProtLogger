"""Item tooltips that a cold client cache left short: bare "Set:" lines, missing Equip lines (pipeline/item_texts)."""
import copy
import re
import unittest

import checkout_paths  # noqa: F401
from pipeline import fpl_common, fpl_items, item_texts

CONSTS = fpl_common.load_constants()
GREEN, GREY = "00ff00", "808080"
FULL_SET = ["Set: +100 Armor.", "Set: Increased Defense +5.",
            "Set: Chance on block to heal for 14 to 22. Healing is doubled in Strongholds and Cities.",
            "Set: Taking damage has a high chance to increase your Stamina by 1 for 30 sec, stacking up to 20 times."]
PIECES = [275006, 287014, 275005, 287013, 287012]   # Krol'dok Battlegear, set 2135
BELT_LINE = "Equip: Deals 20 to 30 Physical damage every time you block."


def istr(item_id, level=54):
    return f"item:{item_id}:0:0:0:0:0:0:0:{level}:66:0:0:0"


def piece(item_id, slot, set_texts, level=54):
    tip = [dict(l=f"Piece {item_id}"), dict(l="Plate", r="Head"), dict(l="40 Armor"), dict(l="+10 Stamina"),
           dict(l="Krol'dok Battlegear (5/5)")] + [dict(l=t, c=GREEN) for t in set_texts]
    return dict(item_id=item_id, item_string=istr(item_id, level), name=f"Piece {item_id}", slot=slot, set_id=2135,
                equip_loc="INVTYPE_HEAD", req_level=50, stats={"ITEM_MOD_STAMINA_SHORT": 10}, tooltip=tip,
                **{"class": "Armor", "subclass": "Plate"})


def belt(lines, level=54):
    return dict(item_id=276742, item_string=istr(276742, level), name="Girdle of Extracted Answers", slot=6,
                equip_loc="INVTYPE_WAIST", req_level=50, stats={"ITEM_MOD_STAMINA_SHORT": 8},
                tooltip=[dict(l="Girdle of Extracted Answers"), dict(l="+8 Stamina")] + [dict(l=t) for t in lines],
                **{"class": "Armor", "subclass": "Plate"})


def snapshot(sid, set_texts, belt_lines, level=54):
    eq = [piece(i, s, set_texts, level) for i, s in zip(PIECES, (1, 3, 5, 7, 10))] + [belt(belt_lines, level)]
    return dict(id=sid, header=dict(level=level), equipped=eq, bags=dict(gear=[]))


def archive_of(*snaps):
    """DB.texts["item"] as the addon keeps it: one entry per distinct text, first and last seen."""
    store = {}
    for s in snaps:
        for it in s["equipped"]:
            key = f"{it['item_string']}#{len(store)}"
            store[key] = dict(item_string=it["item_string"], lines=copy.deepcopy(it["tooltip"]),
                              first=s["id"], last=s["id"])
    return dict(item=store)


def bodies(texts):
    return [re.sub(r"^\(\d\) ", "", t) for t in texts]


def worn_sets(db, snap):
    return {s["set_id"]: s for s in fpl_items.items_section(db, snap, CONSTS, {})["sets"]}


class ColdCacheTooltips(unittest.TestCase):
    def test_blank_login_takes_the_set_and_effect_lines_from_the_archive(self):
        # Fails without item_texts: the bare lines give no active Krol'dok bonus and the belt no effect.
        good, blank = snapshot(309, FULL_SET, [BELT_LINE]), snapshot(310, ["Set:"] * 4, [])
        db = dict(snapshots=[good, blank], texts=archive_of(good, blank))
        saved = copy.deepcopy(blank)
        expected = worn_sets(db, good)[2135]
        got = worn_sets(db, blank)[2135]
        self.assertEqual(bodies(got["active"]), expected["active"])
        self.assertEqual(got["stats"], {"Armor": 100.0, "Defense": 5.0})
        self.assertEqual([ln.get("effect") for ln in got["active_lines"]],
                         [None, None, "Krol'dok Resolve healing", None])
        belt_rec = fpl_items.items_section(db, blank, CONSTS, {})["equipped"][-1]
        self.assertEqual([e["text"] for e in belt_rec["effects"]], [BELT_LINE])
        self.assertEqual(belt_rec["tooltip_filled"], {"archive": 1})
        self.assertEqual(blank, saved)          # the snapshot itself stays as saved

    def test_a_level_up_between_the_good_text_and_the_blank_login_still_matches(self):
        good, blank = snapshot(309, FULL_SET, [BELT_LINE], level=53), snapshot(310, ["Set:"] * 4, [], level=54)
        db = dict(snapshots=[good, blank], texts=archive_of(good, blank))
        self.assertEqual(worn_sets(db, blank)[2135]["stats"], {"Armor": 100.0, "Defense": 5.0})

    def test_without_an_archived_text_the_catalog_fills_the_set_lines_with_their_piece_counts(self):
        blank = snapshot(310, ["Set:"] * 4, [])
        db = dict(snapshots=[blank], texts=archive_of(blank))
        got = worn_sets(db, blank)[2135]
        self.assertEqual(got["stats"], {"Armor": 100.0, "Defense": 5.0})
        lines = got["active_lines"]
        self.assertEqual([ln["pieces"] for ln in lines], [2, 3, 4, 5])
        self.assertEqual(lines[2].get("effect"), "Krol'dok Resolve healing")
        self.assertTrue(lines[3]["text"].endswith("stacking up to 20 times."))
        rec = fpl_items.items_section(db, blank, CONSTS, {})["equipped"][0]
        self.assertEqual(rec["tooltip_filled"], {"catalog": 4})

    def test_inactive_bonuses_keep_their_colour_and_count(self):
        texts = ["Set: +100 Armor.", "(3) Set:", "(4) Set:", "(5) Set:"]
        blank = snapshot(310, texts, [])
        for it in blank["equipped"][:5]:
            for ln in it["tooltip"][-3:]:
                ln["c"] = GREY
        db = dict(snapshots=[blank], texts=archive_of(blank))
        got = worn_sets(db, blank)[2135]
        self.assertEqual(got["active"], ["Set: +100 Armor."])
        self.assertEqual(got["stats"], {"Armor": 100.0})
        self.assertEqual(len(got["inactive"]), 3)
        self.assertTrue(got["inactive"][0].startswith("(3) Set: Increased Defense"))

    def test_complete_tooltips_and_unrelated_archive_entries_change_nothing(self):
        good = snapshot(309, FULL_SET, [BELT_LINE])
        other = dict(equipped=[dict(item_string=istr(12345), tooltip=[dict(l="Equip: +5 Stamina.")])], id=200)
        plain = fpl_items.items_section(dict(snapshots=[good]), good, CONSTS, {})
        db = dict(snapshots=[good], texts=archive_of(other, good))
        self.assertEqual(fpl_items.items_section(db, good, CONSTS, {}), plain)
        index = item_texts.archive_index(db)
        for it in good["equipped"]:
            self.assertIs(item_texts.complete_item(it, index, 309), it)

    def test_one_piece_with_an_archived_text_fills_every_piece_so_the_bonuses_count_once(self):
        # Fails when each piece picks its own source: archive lines and catalog lines doubled the bonuses.
        good, blank = snapshot(309, FULL_SET, [BELT_LINE]), snapshot(310, ["Set:"] * 4, [])
        db = dict(snapshots=[good, blank], texts=archive_of(dict(id=309, equipped=good["equipped"][:1]), blank))
        got = worn_sets(db, blank)[2135]
        self.assertEqual(got["stats"], {"Armor": 100.0, "Defense": 5.0})
        self.assertEqual(len(got["active_lines"]), 4)
        self.assertEqual(bodies(got["active"]), FULL_SET)

    def test_an_archived_effect_with_other_numbers_is_not_added_beside_the_current_one(self):
        # Fails when lines are compared as exact strings: both block effects were summed.
        old, now = snapshot(300, FULL_SET, [BELT_LINE]), snapshot(310, FULL_SET, [BELT_LINE.replace("30", "29")])
        db = dict(snapshots=[old, now], texts=archive_of(old))
        belt_rec = fpl_items.items_section(db, now, CONSTS, {})["equipped"][-1]
        self.assertEqual(len(belt_rec["effects"]), 1)
        self.assertNotIn("tooltip_filled", belt_rec)

    def test_bag_and_bank_items_are_filled_too(self):
        good, blank = snapshot(309, FULL_SET, [BELT_LINE]), snapshot(310, ["Set:"] * 4, [])
        db = dict(snapshots=[good, blank], texts=archive_of(good, blank), bank=dict(gear=[belt([])]))
        blank["bags"]["gear"] = [blank["equipped"].pop()]
        items = fpl_items.items_section(db, blank, CONSTS, {})
        for rec in (items["bags"][0], items["bank"][0]):
            self.assertEqual([e["text"] for e in rec["effects"]], [BELT_LINE])

    def test_a_sparse_tooltip_table_keeps_its_lines(self):
        item = belt([])
        item["tooltip"] = {1: dict(l="Girdle of Extracted Answers"), 2: dict(l="+8 Stamina")}
        index = item_texts.archive_index(dict(texts=archive_of(snapshot(309, FULL_SET, [BELT_LINE]))))
        out = item_texts.complete_item(item, index, 310)
        self.assertEqual([ln["l"] for ln in out["tooltip"]], ["Girdle of Extracted Answers", "+8 Stamina", BELT_LINE])

    def test_an_archived_inactive_line_lends_its_piece_count_to_the_active_bare_line(self):
        # Fails when the shared source drops the count: removing a piece then took off no set bonus.
        inactive = [f"({n}) {t}" for n, t in zip((2, 3, 4, 5), FULL_SET)]
        old, blank = snapshot(300, inactive, [BELT_LINE]), snapshot(310, ["Set:"] * 4, [])
        for it in old["equipped"][:5] + blank["equipped"][:5]:
            it["set_id"] = 999999            # a set without set_thresholds: only the archive knows the counts
        db = dict(snapshots=[old, blank], texts=archive_of(old))
        got = worn_sets(db, blank)[999999]
        self.assertEqual([ln["pieces"] for ln in got["active_lines"]], [2, 3, 4, 5])
        self.assertEqual(got["stats"], {"Armor": 100.0, "Defense": 5.0})

    def test_current_complete_text_wins_over_an_older_archived_text_in_any_order(self):
        # Fails when the archive of the first piece wins a tie: +110 and +100 Armor were both counted.
        old = snapshot(300, ["Set: +110 Armor."] + FULL_SET[1:], [BELT_LINE])
        now = snapshot(310, FULL_SET, [BELT_LINE])
        now["equipped"][0]["tooltip"][-4:] = [dict(l="Set:", c=GREEN) for _ in range(4)]
        db = dict(snapshots=[old, now], texts=archive_of(old))
        for order in (now["equipped"], now["equipped"][::-1]):
            snap = dict(now, equipped=order)
            got = worn_sets(db, snap)[2135]
            self.assertEqual(got["stats"], {"Armor": 100.0, "Defense": 5.0})
        first = fpl_items.items_section(db, now, CONSTS, {})["equipped"][0]
        self.assertEqual(first["tooltip_filled"], {"tooltip": 4})

    def test_the_newest_complete_set_text_wins_and_keeps_the_counts_an_older_text_named(self):
        # Fails when the longest archived text wins: the older numbered +110 Armor beat the newer +100 Armor.
        older = snapshot(290, [f"({n}) Set: +110 Armor." if n == 2 else f"({n}) {t}"
                               for n, t in zip((2, 3, 4, 5), FULL_SET)], [BELT_LINE])
        newer, blank = snapshot(300, FULL_SET, [BELT_LINE]), snapshot(310, ["Set:"] * 4, [])
        for it in older["equipped"][:5] + newer["equipped"][:5] + blank["equipped"][:5]:
            it["set_id"] = 999999            # no set_thresholds and no catalog entry: counts come from the archive
        db = dict(snapshots=[older, newer, blank], texts=archive_of(older, newer))
        got = worn_sets(db, blank)[999999]
        self.assertEqual(got["stats"], {"Armor": 100.0, "Defense": 5.0})
        self.assertEqual([ln["pieces"] for ln in got["active_lines"]], [None, 3, 4, 5])
        older["equipped"][0]["tooltip"][-4]["l"] = "(2) Set: +100 Armor."
        db = dict(snapshots=[older, newer, blank], texts=archive_of(older, newer))
        self.assertEqual([ln["pieces"] for ln in worn_sets(db, blank)[999999]["active_lines"]], [2, 3, 4, 5])

    def test_a_reworded_effect_is_not_added_beside_the_current_one(self):
        # Fails when lines are matched by text: both wordings of the block damage were summed.
        old = snapshot(300, FULL_SET, [BELT_LINE])
        now = snapshot(310, FULL_SET, [BELT_LINE.replace("every time", "whenever")])
        db = dict(snapshots=[old, now], texts=archive_of(old))
        belt_rec = fpl_items.items_section(db, now, CONSTS, {})["equipped"][-1]
        self.assertEqual(len(belt_rec["effects"]), 1)

    def test_an_older_bank_text_does_not_override_the_archived_set_text(self):
        # Fails when bank tooltips count as current: the bank's +110 Armor beat the archived +100.
        good, blank = snapshot(309, FULL_SET, [BELT_LINE]), snapshot(310, ["Set:"] * 4, [])
        banked = piece(PIECES[0], None, ["Set: +110 Armor."] + FULL_SET[1:])
        db = dict(snapshots=[good, blank], texts=archive_of(good), bank=dict(gear=[banked]))
        self.assertEqual(worn_sets(db, blank)[2135]["stats"], {"Armor": 100.0, "Defense": 5.0})

    def test_item_key_ignores_link_level_and_specialization(self):
        self.assertEqual(item_texts.item_key(istr(5, 53)), item_texts.item_key(istr(5, 54)))
        self.assertNotEqual(item_texts.item_key(istr(5)), item_texts.item_key(istr(6)))


if __name__ == "__main__":
    unittest.main()
