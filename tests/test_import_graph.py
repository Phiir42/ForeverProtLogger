"""The import graph of pipeline/ and model/: no module in model/ imports a script, no import cycle appears, and no
script other than those listed is imported by another module.

Imports inside functions count, because a function-level import that closes a cycle still makes the two modules
depend on each other.
"""
import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def modules():
    """{module name: folder} for every Python file in pipeline/ and model/. The two __init__.py files only set the
    import path and are left out; every other file name is unique (test_module_names_are_unique)."""
    return {p.stem: folder for folder in ("pipeline", "model") for p in (ROOT / folder).glob("*.py")
            if p.stem != "__init__"}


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


# Scripts (modules with a `__main__` block) that other modules still import, against the rule in
# docs/repo-standard.md that shared code lives in a module no command line lives in. The list may only shrink.
SHARED_SCRIPTS = {
    "advice_vs_play", "after_run", "auction_prices", "build_item_scores", "consumables", "defense_calibration",
    "dungeon_history", "enemy_health", "enemy_profiles", "forever_prot_weights_model", "fpl_refresh",
    "gear_comparison", "holdout_runs", "incoming_healing", "log_sheet_replays", "parse_combatlog", "prescore_items",
    "pull_sim_report", "reckoning_rate", "redoubt_rate", "rotation_report", "rotation_theory", "self_checks",
    "shieldsworn_respec", "sim_errors", "switch_thresholds", "talent_events", "talent_path", "threat_join",
    "wisdom_calibration",
}


def scripts(found):
    """The modules with an `if __name__ == "__main__"` block."""
    out = set()
    for name, folder in found.items():
        tree = ast.parse((ROOT / folder / f"{name}.py").read_text(encoding="utf-8"))
        if any(isinstance(n, ast.If) and "__main__" in ast.unparse(n.test) for n in tree.body):
            out.add(name)
    return out


class ImportGraph(unittest.TestCase):
    def setUp(self):
        self.found = modules()
        self.graph = imports(self.found)

    def test_model_imports_no_script(self):
        # model/__init__.py imports pipeline/_paths for `python -m model.x`; that is path setup, not a dependency.
        for name, folder in self.found.items():
            if folder == "model":
                scripts = sorted(m for m in self.graph[name] if self.found[m] == "pipeline")
                self.assertEqual(scripts, [], f"model/{name}.py imports pipeline modules")

    def test_no_import_cycle(self):
        self.assertEqual([sorted(group) for group in cycles(self.graph)], [])

    def test_model_reads_no_local_data_and_has_no_other_command_line(self):
        # model/ reads tracked config/ files only; the stat-weight model's command line (model_modes.py, run through
        # forever_prot_weights_model.py) is the one the project brief asks for (docs/prompt.md).
        cli = {"model_modes", "forever_prot_weights_model"}
        found = []
        for name, folder in self.found.items():
            if folder != "model":
                continue
            text = (ROOT / "model" / f"{name}.py").read_text(encoding="utf-8")
            if '"inputs"' in text or "'inputs'" in text:
                found.append(f"{name}: reads inputs/")
            if name not in cli and ("argparse" in text or "__main__" in text or "sys.argv" in text):
                found.append(f"{name}: command line")
        self.assertEqual(found, [])

    def test_no_new_script_is_imported(self):
        shared = {s for s in scripts(self.found) if any(s in self.graph[m] for m in self.graph if m != s)}
        self.assertEqual(sorted(shared - SHARED_SCRIPTS), [], "move the shared code into a module with no command line")
        self.assertEqual(sorted(SHARED_SCRIPTS - shared), [], "no longer imported: take these off SHARED_SCRIPTS")

    def test_module_names_are_unique(self):
        # Scripts import each other by bare name from both folders, so a name in both would shadow one of them.
        names = [p.stem for folder in ("pipeline", "model") for p in (ROOT / folder).glob("*.py") if p.stem != "__init__"]
        self.assertEqual(sorted({n for n in names if names.count(n) > 1}), [])

    def test_cycle_finder(self):
        graph = {"a": {"b"}, "b": {"c"}, "c": {"a"}, "d": {"a"}, "e": set()}
        self.assertEqual(cycles(graph), [{"a", "b", "c"}])


if __name__ == "__main__":
    unittest.main()
