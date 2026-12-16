"""Size limits from docs/repo-standard.md: a Python module or addon Lua file stays under FILE_LIMIT lines and a
Python function under FUNCTION_LIMIT lines. The files and functions listed below were over the limit when the
limits became tests; each may shrink but not grow, and leaves its list once it is under the limit."""
import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILE_LIMIT = 1000
FUNCTION_LIMIT = 100

# Files over FILE_LIMIT: {path: lines when listed}.
LONG_FILES = {
    "model/pull_rules.py": 1005,
    "model/pull_sim.py": 1031,
    "pipeline/fpl_refresh.py": 1003,
    "pipeline/live_encounters.py": 1045,
    "pipeline/pull_sim_report.py": 1020,
}

# Functions over FUNCTION_LIMIT: {module.function: lines when listed}.
LONG_FUNCTIONS = {
    "build_item_scores.build": 211,
    "combat_summary.summarize": 196,
    "defense_calibration._scan_segment": 120,
    "encounter_scores.worn_values": 114,
    "forever_prot_weights_model.evaluate": 205,
    "forever_prot_weights_model.model": 369,
    "forever_prot_weights_model.simulate": 127,
    "fpl_buffs.classify_auras": 130,
    "fpl_char.buff_independent": 128,
    "fpl_export.build": 159,
    "fpl_fits.measure_conversions": 116,
    "fpl_items.item_record": 120,
    "fpl_logs.scan_logs": 155,
    "fpl_logvalues.log_values": 199,
    "fpl_refresh.build_tables": 149,
    "fpl_sections.assumption_values": 162,
    "fpl_sv.fill_for_replay": 103,
    "item_effects._outcomes": 154,
    "item_effects.parse": 102,
    "item_score_report.report": 153,
    "model_modes._describe_option": 104,
    "model_modes.evaluate_gear": 142,
    "parse_combatlog.collect": 169,
    "parse_combatlog.run": 109,
    "performance_report.describe": 115,
    "pull_incoming._mob_swing": 168,
    "pull_sim.cast": 120,
    "pull_sim.run": 150,
    "pull_sim_report.prepared_pulls": 108,
    "pull_sim_report.recorded_pull": 196,
    "replay_validation.validation_lines": 176,
    "rotation_data.complete_profiles": 106,
    "rotation_observations._native_timelines": 104,
    "rotation_report.describe": 153,
    "rotation_report.prepare": 107,
    "rotation_search.run_priority": 105,
}


def sources():
    """Every checked file: Python in pipeline/ and model/, Lua in the addon except the generated tables."""
    for folder in ("pipeline", "model"):
        yield from sorted((ROOT / folder).glob("*.py"))
    yield from sorted(p for p in (ROOT / "addon" / "ForeverProtLogger").glob("*.lua") if not p.name.endswith("Data.lua"))


def function_lengths():
    """{module.function: lines} of every Python function, the longest of a repeated name."""
    out = {}
    for path in sources():
        if path.suffix != ".py":
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                key = f"{path.stem}.{node.name}"
                out[key] = max(out.get(key, 0), node.end_lineno - node.lineno + 1)
    return out


class SizeLimits(unittest.TestCase):
    def test_files(self):
        over = {}
        for path in sources():
            name = path.relative_to(ROOT).as_posix()
            lines = len(path.read_text(encoding="utf-8").splitlines())
            if lines > LONG_FILES.get(name, FILE_LIMIT):
                over[name] = lines
        self.assertEqual(over, {}, f"split these below {FILE_LIMIT} lines")

    def test_functions(self):
        lengths = function_lengths()
        over = {k: n for k, n in lengths.items() if n > LONG_FUNCTIONS.get(k, FUNCTION_LIMIT)}
        self.assertEqual(over, {}, f"split these below {FUNCTION_LIMIT} lines")

    def test_lists_are_current(self):
        # An entry that dropped under the limit leaves the list, so it cannot grow back unnoticed.
        lengths = function_lengths()
        stale = sorted(k for k in LONG_FUNCTIONS if lengths.get(k, 0) <= FUNCTION_LIMIT)
        stale += sorted(k for k in LONG_FILES
                        if not (ROOT / k).exists() or len((ROOT / k).read_text(encoding="utf-8").splitlines()) <= FILE_LIMIT)
        self.assertEqual(stale, [])


if __name__ == "__main__":
    unittest.main()
