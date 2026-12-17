"""Track player-specific combat effects by native session and observed equipment."""
if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import fpl_common
from pipeline.defense_observations import refresh


if __name__ == "__main__":
    refresh(fpl_common.load_constants())
