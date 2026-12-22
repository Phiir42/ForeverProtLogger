"""The stat value errors pipeline/after_run.py measures after each dungeon run (inputs/auto/weight-errors.json),
read for encounter_scores.error_table."""
import json
from pathlib import Path

MEASURED_ERRORS = Path(__file__).resolve().parents[1] / "inputs" / "auto" / "weight-errors.json"
# A stat measured on this many band samples or more replaces encounter_scores.WEIGHT_ERROR's figure; a judgement on
# the spread of the error with few samples.
MEASURED_MIN_SAMPLES = 20
# How the Stamina step behind the measured errors treats the healer's heals (holdout_trials.play). Every error is
# relative to Stamina's value, so row files and errors from another rule are left out, and encounter_scores.WEIGHT_ERROR
# stands until enough runs are measured under this one.
HEALS = "worn health"


def current(saved):
    """Whether a row file or weight-errors.json was measured under HEALS."""
    return isinstance(saved, dict) and saved.get("heals") == HEALS


def measured_errors(path=MEASURED_ERRORS):
    """{stat: error} from after_run's weight-errors.json, or {} when it is missing, unreadable or not current."""
    try:
        saved = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not current(saved):
        return {}
    stats = saved.get("stats", {})
    return {name: float(v["error"]) for name, v in stats.items()
            if isinstance(v, dict) and isinstance(v.get("error"), (int, float))
            and v.get("samples", 0) >= MEASURED_MIN_SAMPLES}
