"""pipeline/prescore_items.py: candidate lists become item records the gear scorer accepts."""
from pathlib import Path
import sys
import unittest

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import prescore_items as pi  # noqa: E402
import build_item_scores as bis  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


class Records(unittest.TestCase):
    def test_the_alcaz_list_loads_and_keys(self):
        spec = yaml.safe_load((ROOT / "config" / "candidates" / "alcaz_prison.yaml").read_text(encoding="utf-8"))
        recs = pi.records(spec, 1.25)
        self.assertEqual(len(recs), len(spec["items"]))
        self.assertEqual(len({bis.item_key(r["link"]) for r in recs}), len(recs))
        girdle = next(r for r in recs if r["name"] == "Girdle of Extracted Answers")
        self.assertAlmostEqual(girdle["stats"]["Shield spike damage"], 25 / 1.25)
        buckler = next(r for r in recs if r["name"] == "Fatebound Buckler")
        self.assertIs(buckler["mithril_spike"], False)
        self.assertTrue(all(r["usable"] and r["slot"] is None for r in recs))

    def test_unscored_effects_are_kept(self):
        recs = pi.records({"items": [dict(name="T", equip_loc="INVTYPE_TRINKET", stats={"Defense": 1},
                                          unscored=["Use: something"])]}, 1.2)
        self.assertEqual(recs[0]["unscored"], ["Use: something"])
        self.assertNotIn("mithril_spike", recs[0])


if __name__ == "__main__":
    unittest.main()
