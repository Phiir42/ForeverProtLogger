"""Inventory decisions use exact saved variants, conditional totals and complete sets."""
import unittest

import checkout_paths  # noqa: F401
from pipeline import score_tables as scores
from pipeline import inventory_review as review


class InventoryReview(unittest.TestCase):
    def setUp(self):
        self.item = dict(name="Cape", usable=True, link="item:7:2", bag=0, bag_slot=5)
        self.key = scores.item_key(self.item["link"])
        self.scores = {1: dict(delta=-10, slot=15), 2: dict(delta=-5, slot=15)}
        self.cache = dict(profiles=[dict(label=label, gear=dict(exact=True)) for label in ("Solo", "Pack")],
                          equipped={}, items={self.key: dict(scores=self.scores)})

    def text(self, **changes):
        inventory = dict(bags=[dict(self.item, **changes)], bags_scanned=True)
        return "\n".join(review.lines(self.cache, inventory, scores.item_key))

    def test_smelting_pants_have_a_profession_reason_instead_of_missing_scores(self):
        self.assertIn("Keep for smelting", self.text(item_id=5199, link="item:5199:0"))

    def test_best_adjustment_is_not_necessarily_the_best_swap(self):
        self.scores[1]["scenarios"] = [dict(label="underwater", value=8)]
        self.assertIn("-2.00 for Solo, underwater", self.text())
        self.assertIn("Check special uses", self.text())
        self.scores[2]["scenarios"] = [dict(label="undead", value=6)]
        self.assertIn("+1.00 for Pack, undead", self.text())
        self.assertIn("Compare for this encounter", self.text())

    def test_measured_and_fallback_survival_gains_keep_separate_units(self):
        row = dict(name="Hat", source="bank", bag=5, slot=2, label="Solo", pulls=75, samples=3, exact=True,
                   goal="survival", covered=0, without=0, best=5, fallback=2, swaps=1, link=self.item["link"])
        copies = [row, dict(row, measured=True, best=4)]
        text = "\n".join(review.copy_lines(copies))
        self.assertIn("survival (Stamina equivalents) | +4.00 | +2.00 | 2.00", text)
        notes = review.contribution_text(self.cache, dict(bags=[self.item], copies=copies), scores.item_key)
        self.assertIn("2.00 survival Stamina equivalents", notes[self.key])
        self.assertIn("3.00% of equipped time to death", notes[self.key])

    def test_set_loss_uses_coverage_before_survival_and_marks_limited_searches(self):
        row = dict(name="Hat|Helm", source="bank", bag=5, slot=2, label="Solo", pulls=75, samples=3, exact=False,
                   goal="survival", covered=2, without=1, best=-20, fallback=40, swaps=1)
        text = "\n".join(review.copy_lines([row, dict(row, goal="damage", best=40.001, covered=0, without=0),
                                           dict(row, goal="mana", best=0.1, fallback=0, covered=0,
                                                without=0, swaps=0)]))
        self.assertIn("Hat&#124;Helm | bank 5, slot 2 | Solo | 75 | 3 | Limited | survival | 2 covered "
                      "| 1 covered | 1 covered", text)
        self.assertIn("damage | +40.00% | +40.00% | <0.01 pp", text)
        self.assertIn("mana | +0.10 | +0.00 (worn) | 0.10", text)

    def test_tooltip_contribution_is_the_gain_over_the_best_alternative_for_each_goal(self):
        row = dict(link=self.item["link"], exact=True, goal="mana", best=200, fallback=199.96, covered=0)
        inventory = dict(bags=[self.item], copies=[row, dict(row, fallback=199.99),
                                                 dict(row, goal="threat", best=2, fallback=.75)])
        notes = review.contribution_text(self.cache, inventory, scores.item_key)
        self.assertIn("0.04 ending mana", notes[self.key])
        self.assertIn("1.25% of equipped threat", notes[self.key])
        self.assertNotIn("200", notes[self.key])
        for changed in (dict(bank=[self.item]), dict(copies=[dict(row, exact=False)]),
                        dict(copies=[dict(row, covered=1, goal="survival")])):
            self.assertFalse(review.contribution_text(self.cache, dict(inventory, **changed), scores.item_key))
        self.cache["equipped"][15] = dict(key=self.key)
        self.assertFalse(review.contribution_text(self.cache, inventory, scores.item_key))

    def test_use_exact_variant_even_without_a_legal_single_swap(self):
        self.scores.clear()
        self.cache["loadouts"] = {self.key: dict(summary="Used in the mana set")}
        self.assertIn("Used in the mana set", self.text())
        self.assertNotIn("mana set", self.text(link="item:7:3"))
        self.assertIn("Unknown variant", self.text(link=None))

    def test_review_does_not_treat_missing_results_as_losses(self):
        self.assertIn("No gain in tested swaps", self.text())
        self.assertIn("Check other set combinations", self.text(set_id=3))
        self.assertIn("Check special uses", self.text(unscored=["Travel"]))
        self.cache["profiles"][0]["gear"]["exact"] = False
        self.assertIn("Set search incomplete", self.text())
        self.scores[2]["delta"] = -.001
        self.assertIn("Tied at displayed precision", self.text())
        self.scores.pop(1)
        self.assertIn("Incomplete swap coverage", self.text())

    def test_locations_remain_separate_and_tooltips_do_not_split_the_table(self):
        inventory = dict(bags=[self.item], bank=[dict(self.item, bag=6, bag_slot=12, unscored=["A|B\nC"])],
                         bank_date="9 Dec")
        text = "\n".join(review.lines(self.cache, inventory, scores.item_key))
        self.assertIn("bags 0, slot 5", text)
        self.assertIn("bank 6, slot 12", text)
        self.assertIn("9 Dec", text)
        self.assertIn("A&#124;B C", text)
        self.assertIn("Bag coverage is unconfirmed", text)
        self.assertIn("not usable", self.text(usable=False, why_not="not usable"))
