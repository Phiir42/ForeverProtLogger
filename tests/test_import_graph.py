"""The import graph of the pipeline and model packages: every checkout import names its package, no module in model/
imports pipeline/, no import cycle appears, no script is imported by another module, and no module reaches into
another's private (underscore) names.

Imports inside functions count, because a function-level import that closes a cycle still makes the two modules
depend on each other.
"""
import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PACKAGES = ("pipeline", "model")


def modules():
    """{qualified module name: file} for every Python file in pipeline/ and model/ except the __init__.py files and
    the _paths.py files, which only put the checkout root on the import path for a script run as a file."""
    return {f"{folder}.{p.stem}": p for folder in PACKAGES for p in (ROOT / folder).glob("*.py")
            if p.stem not in ("__init__", "_paths")}


def imports(found):
    """{module: set of checkout modules it imports anywhere in its source}."""
    out = {}
    for name, path in found.items():
        used = set()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                used.update(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                used.add(node.module)
                used.update(f"{node.module}.{a.name}" for a in node.names)
        out[name] = {m for m in used if m in found and m != name}
    return out


def bare_imports(path, bare):
    """Lines of path that import a checkout module by its bare file name instead of its package."""
    out = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
            [node.module] if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module else []
        if any(n.split(".")[0] in bare for n in names):
            out.append(f"{path.name}:{node.lineno}")
    return out


def private_uses(path, found):
    """Lines of path that import or read another checkout module's underscore name (not a dunder)."""
    private = lambda name: name.startswith("_") and not name.startswith("__")
    tree = ast.parse(path.read_text(encoding="utf-8"))
    aliases, out = {}, []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            for a in node.names:
                if f"{node.module}.{a.name}" in found:
                    aliases[a.asname or a.name] = f"{node.module}.{a.name}"
                elif node.module in found and private(a.name):
                    out.append(f"{path.name}:{node.lineno} {node.module}.{a.name}")
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in aliases \
                and private(node.attr):
            out.append(f"{path.name}:{node.lineno} {aliases[node.value.id]}.{node.attr}")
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


def scripts(found):
    """The modules with an `if __name__ == "__main__"` block."""
    out = set()
    for name, path in found.items():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        if any(isinstance(n, ast.If) and "__main__" in ast.unparse(n.test) for n in tree.body):
            out.add(name)
    return out


class ImportGraph(unittest.TestCase):
    def setUp(self):
        self.found = modules()
        self.graph = imports(self.found)

    def test_model_imports_no_pipeline_module(self):
        for name in self.found:
            if name.startswith("model."):
                used = sorted(m for m in self.graph[name] if m.startswith("pipeline."))
                self.assertEqual(used, [], f"{name} imports pipeline modules")

    def test_no_import_cycle(self):
        self.assertEqual([sorted(group) for group in cycles(self.graph)], [])

    def test_model_reads_no_local_data_and_has_no_other_command_line(self):
        # model/ reads tracked config/ files only; the stat-weight model's command line (model_modes.py, run through
        # forever_prot_weights_model.py) is the one the project brief asks for (docs/prompt.md).
        cli = {"model_modes", "forever_prot_weights_model"}
        found = []
        for name, path in self.found.items():
            if not name.startswith("model."):
                continue
            text = path.read_text(encoding="utf-8")
            name = name.split(".", 1)[1]
            if '"inputs"' in text or "'inputs'" in text:
                found.append(f"{name}: reads inputs/")
            if name not in cli and ("argparse" in text or "__main__" in text or "sys.argv" in text):
                found.append(f"{name}: command line")
        self.assertEqual(found, [])

    def test_no_script_is_imported(self):
        shared = {s for s in scripts(self.found) if any(s in self.graph[m] for m in self.graph if m != s)}
        self.assertEqual(sorted(shared), [], "move shared code into a module with no command line")

    def test_checkout_imports_name_their_package(self):
        # A bare `import fpl_common` would load a second copy of a module that `pipeline.fpl_common` also loads.
        bare = {name.split(".", 1)[1] for name in self.found}
        files = [*self.found.values(), *(ROOT / "tests").glob("*.py")]
        self.assertEqual([line for path in files for line in bare_imports(path, bare)], [])

    def test_no_module_uses_another_modules_private_names(self):
        self.assertEqual([line for path in self.found.values() for line in private_uses(path, self.found)], [])

    def test_cycle_finder(self):
        graph = {"a": {"b"}, "b": {"c"}, "c": {"a"}, "d": {"a"}, "e": set()}
        self.assertEqual(cycles(graph), [{"a", "b", "c"}])


if __name__ == "__main__":
    unittest.main()
