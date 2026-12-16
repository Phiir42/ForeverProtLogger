"""Cache dungeon observations by log session and score chronological forecasts."""
import _paths  # noqa: F401
import fpl_common
import fpl_sv
from history_store import refresh


if __name__ == "__main__":
    cfg = fpl_common.load_constants()
    sv = cfg["paths"]["saved_variables"]
    print(len(refresh(cfg,fpl_sv.load_sv(sv),sv)), "pulls")
