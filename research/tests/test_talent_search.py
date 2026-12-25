"""research/talent_search.py: its search against every legal build of a small made-up tree."""
from itertools import product
import json
from pathlib import Path
import random
import tempfile
import unittest
from contextlib import redirect_stdout
import io

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline.talent_tree import legal
from research import talent_search as study


def node(name, tab, row, most):
    return dict(name=name, tab=tab, y=2130 + 600 * row, rank=0, max_rank=most)


# Swift Judgement needs Templar's Bulwark, and Shieldsworn needs Holy Shield, which stands in its row here.
TREE = [node("a", 1, 0, 5), node("b", 1, 0, 2), node("c", 1, 1, 2),
        node("d", 2, 0, 5), node("Templar's Bulwark", 2, 0, 1), node("Swift Judgement", 2, 1, 1), node("e", 2, 1, 4),
        node("Holy Shield", 2, 2, 1), node("Shieldsworn", 2, 2, 1)]


def every_build(points):
    names = {n["name"]: n for n in TREE}
    for ranks in product(*(range(n["max_rank"] + 1) for n in TREE)):
        build = dict(zip(names, ranks))
        if sum(ranks) == points and legal(names, build):
            yield build


def made_up_values(seed):
    rng = random.Random(seed)
    return {n["name"]: [rng.uniform(-1, 3) for _ in range(n["max_rank"])] for n in TREE}


class BestBuilds(unittest.TestCase):
    def test_it_finds_the_best_of_all_legal_builds(self):
        for seed, points in enumerate((4, 8, 11, 13, 16)):
            values = made_up_values(seed)
            sums = sorted((sum(study.worth(values, *t) for t in b.items()) for b in every_build(points)), reverse=True)
            found = study.best_builds(TREE, values, points, keep=6)
            for (value, build), best in zip(found, sums[:6], strict=True):
                self.assertAlmostEqual(value, best)
                self.assertAlmostEqual(value, sum(study.worth(values, *t) for t in build.items()))
                self.assertEqual(sum(build.values()), points)

    def test_it_keeps_needed_talents_and_leaves_out_the_others(self):
        values = made_up_values(9)
        wanted = [b for b in every_build(12) if b["Swift Judgement"] and b["d"] >= 3 and not b["c"]]
        best = max(sum(study.worth(values, *t) for t in b.items()) for b in wanted)
        (value, build), = study.best_builds(TREE, values, 12, 1, {"Swift Judgement": 1, "d": 3}, ["c"])
        self.assertAlmostEqual(value, best)
        self.assertEqual((build["Templar's Bulwark"], build.get("c")), (1, None))

    def test_builds_that_differ_only_in_talents_without_a_value_count_once(self):
        found = study.best_builds(TREE, {"a": [1, 2, 3, 4, 5]}, 7, 20)
        self.assertEqual([round(v) for v, _ in found], [5, 4, 3, 2, 1, 0])

    def test_it_refuses_a_wrong_name_and_a_missing_rank(self):
        with self.assertRaisesRegex(ValueError, "no talent named f"):
            study.best_builds(TREE, {}, 5, need={"f": 1})
        with self.assertRaisesRegex(ValueError, "every rank of a"):
            study.best_builds(TREE, {"a": [1]}, 5)

    def test_the_command_prints_the_split_and_the_ranks(self):
        with tempfile.TemporaryDirectory() as folder:
            tree, values = Path(folder, "tree.json"), Path(folder, "values.json")
            tree.write_text(json.dumps(TREE), encoding="utf-8")
            values.write_text(json.dumps({"d": [1, 2, 3, 4, 5]}), encoding="utf-8")
            out = io.StringIO()
            with redirect_stdout(out):
                study.main(["--tree", str(tree), "--values", str(values), "--points", "5", "--keep", "1"])
        self.assertEqual(out.getvalue(), "5.00  0/5  d 5\n".replace("0/5", "0/5/0"))


if __name__ == "__main__":
    unittest.main()
