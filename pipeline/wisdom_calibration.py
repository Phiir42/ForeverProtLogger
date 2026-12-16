"""Refit Wisdom from isolated native attacks, predicting each session before including it."""
import _paths  # noqa: F401
import fpl_common
import fpl_sv
from wisdom_observations import ROOT, refresh


if __name__ == "__main__":
    config = fpl_common.load_constants()
    refresh(config, fpl_sv.snapshots(fpl_sv.load_sv(config["paths"]["saved_variables"])))
    print(ROOT / "wisdom-validation.md")
