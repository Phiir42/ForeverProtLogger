"""The stat value errors pipeline/after_run.py measures after each dungeon run (inputs/auto/weight-errors.json),
read for encounter_scores.error_table."""
import json
from pathlib import Path

MEASURED_ERRORS = Path(__file__).resolve().parents[1] / "inputs" / "auto" / "weight-errors.json"
# A stat measured on this many band samples or more replaces encounter_scores.WEIGHT_ERROR's figure; a judgement on
# the spread of the error with few samples.
MEASURED_MIN_SAMPLES = 20


def measured_errors(path=MEASURED_ERRORS):
    """{stat: error} from after_run's weight-errors.json, or {} when it is missing or unreadable."""
    try:
        stats = json.loads(Path(path).read_text(encoding="utf-8")).get("stats", {})
    except (OSError, ValueError, AttributeError):
        return {}
    return {name: float(v["error"]) for name, v in stats.items()
            if isinstance(v, dict) and isinstance(v.get("error"), (int, float))
            and v.get("samples", 0) >= MEASURED_MIN_SAMPLES}
