"""Refit Wisdom from isolated native attacks, predicting each session before including it."""
if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import fpl_common
from pipeline import fpl_sv
from pipeline.wisdom_observations import ROOT, refresh


if __name__ == "__main__":
    config = fpl_common.load_constants()
    refresh(config, fpl_sv.snapshots(fpl_sv.load_sv(config["paths"]["saved_variables"])))
    print(ROOT / "wisdom-validation.md")
