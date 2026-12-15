"""The import graph of pipeline/ and model/: no module in model/ imports a script, and no new import cycle appears.

Imports inside functions count, because a function-level import that closes a cycle still makes the two modules
depend on each other. KNOWN_CYCLE lists the modules of the one cycle not yet broken (docs/repo-standard.md); a module
may leave it but not join it.
"""
import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

KNOWN_CYCLE = frozenset({
    "ability_comparison", "build_item_scores", "enemy_health", "exorcism_comparison", "gear_comparison",
    "item_score_report", "live_encounters", "priority_comparison", "pull_sim_report", "rotation_cumulative",
    "rotation_data", "rotation_report", "rotation_theory", "seal_planner", "shieldsworn_respec", "stun_comparison",
    "upcoming_dungeons",
})


def modules():
    """{module name: folder} for every Python file in pipeline/ and model/."""
    return {p.stem: folder for folder in ("pipeline", "model") for p in (ROOT / folder).glob("*.py")}


def imports(found):
    """{module: set of checkout modules it imports anywhere in its source}."""
    out = {}
    for name, folder in found.items():
        tree = ast.parse((ROOT / folder / f"{name}.py").read_text(encoding="utf-8"))
        used = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                used.update(a.name.split(".")[-1] for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                used.add((node.module or "").split(".")[-1])
                used.update(a.name for a in node.names)
        out[name] = {m for m in used if m in found and m != name}
    return out


def cycles(graph):
    """The strongly connected components with more than one module (Tarjan's algorithm, iterative)."""
    index, low, on, stack, out, counter = {}, {}, set(), [], [], [0]
    for root in graph:
        if root in index:
            continue
        work = [(root, iter(sorted(graph[root])))]
        index[root] = low[root] = counter[0]
        counter[0] += 1
        stack.append(root)
        on.add(root)
        while work:
            node, children = work[-1]
            child = next(children, None)
            if child is None:
                work.pop()
                if work:
                    low[work[-1][0]] = min(low[work[-1][0]], low[node])
                if low[node] == index[node]:
                    group = set()
                    while True:
                        member = stack.pop()
                        on.discard(member)
                        group.add(member)
                        if member == node:
                            break
                    if len(group) > 1:
                        out.append(group)
            elif child not in index:
                index[child] = low[child] = counter[0]
                counter[0] += 1
                stack.append(child)
                on.add(child)
                work.append((child, iter(sorted(graph[child]))))
            elif child in on:
                low[node] = min(low[node], index[child])
    return out


class ImportGraph(unittest.TestCase):
    def setUp(self):
        self.found = modules()
        self.graph = imports(self.found)

    def test_model_imports_no_script(self):
        # model/__init__.py imports pipeline/_paths for `python -m model.x`; that is path setup, not a dependency.
        for name, folder in self.found.items():
            if folder == "model" and name != "__init__":
                scripts = sorted(m for m in self.graph[name] if self.found[m] == "pipeline")
                self.assertEqual(scripts, [], f"model/{name}.py imports pipeline modules")

    def test_no_new_import_cycle(self):
        for group in cycles(self.graph):
            self.assertLessEqual(group, KNOWN_CYCLE, f"new import cycle: {sorted(group - KNOWN_CYCLE)}")

    def test_known_cycle_is_current(self):
        # A module that left the cycle is removed from KNOWN_CYCLE, so it cannot rejoin unnoticed.
        members = set().union(*cycles(self.graph)) if cycles(self.graph) else set()
        self.assertEqual(sorted(KNOWN_CYCLE - members), [], "modules no longer in a cycle")

    def test_cycle_finder(self):
        graph = {"a": {"b"}, "b": {"c"}, "c": {"a"}, "d": {"a"}, "e": set()}
        self.assertEqual(cycles(graph), [{"a", "b", "c"}])


if __name__ == "__main__":
    unittest.main()
