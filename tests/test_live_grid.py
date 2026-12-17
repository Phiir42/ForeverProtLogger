"""Live grid ordering, affordability, independent samples and mana margin."""

from dataclasses import replace
from itertools import product
import unittest
from unittest.mock import patch

import checkout_paths  # noqa: F401
from model import pull_sim as ps
from pipeline import seal_events as se
from test_seal_events import character, ALL
from test_seal_eligibility import FIGHT


class LiveGrid(unittest.TestCase):
    def test_every_live_cell_uses_the_display_order(self):
        with patch.object(se, "pick", return_value="Fury"):
            rows = se.grid(character(), FIGHT, dict(priority=ALL, reserve=False), False, 0.)
        live = list(product((False, True), range(10, 101, 10), range(5, 71, 5)))
        self.assertEqual([(r["up"], r["percent"], r["seconds"]) for r in rows], live)
        self.assertTrue(all(r["best"] == "Fury" and r["stable"] for r in rows))

    def test_margin_is_relative_to_fury(self):
        base = replace(character(), char={"MANA": 1000})
        for best in ("Crusader", "Wisdom", "Hold", "Late"):
            for extra in (0, 9.99, 10, 11):
                choices = [dict(best="Fury", spend=100), dict(best=best, spend=100 - extra)]
                with patch.object(se, "score", side_effect=choices), patch.object(se.le, "select",
                    return_value=choices[1]):
                    self.assertEqual(se.pick((base, None, None), [1, 2], 0, 1, 0), best if extra >= 10 else "Fury")

    def test_wisdom_must_win_on_new_seeds_and_at_half_returns(self):
        for loss in (1, 2, None):
            answers = ["Wisdom"] * 4
            if loss is not None:
                answers[loss] = "Fury"
            with patch.object(se, "pick", side_effect=answers + ["Fury"]), \
                    patch.object(se, "LIVE_BANDS", (50,)), patch.object(se, "LIVE_SECONDS", (20,)):
                rows = se.grid(character(), FIGHT, dict(priority=ALL, reserve=False), False, 0.)
            self.assertEqual(rows[0]["stable"], loss is None)

    def test_unaffordable_wisdom_cannot_replace_fury(self):
        sheet = character()
        expensive = ps.Spell(cost=sheet.char["MANA"] + 1)
        base = replace(sheet, spells={**sheet.spells, ps.WISDOM: expensive})
        with patch.object(se, "pick", side_effect=AssertionError("unaffordable plan")):
            rows = se.grid(base, FIGHT, dict(priority=ALL, reserve=False), False, 0.)
        self.assertTrue(all(r["best"] == "Fury" for r in rows))
