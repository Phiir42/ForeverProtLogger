"""Cache dungeon observations by log session and score chronological forecasts."""
if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import fpl_common
from pipeline import fpl_sv
from pipeline.history_store import refresh


if __name__ == "__main__":
    cfg = fpl_common.load_constants()
    sv = cfg["paths"]["saved_variables"]
    print(len(refresh(cfg,fpl_sv.load_sv(sv),sv)), "pulls")
