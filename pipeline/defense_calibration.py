"""Track player-specific combat effects by native session and observed equipment."""
import _paths  # noqa: F401
import fpl_common
from defense_observations import refresh


if __name__ == "__main__":
    refresh(fpl_common.load_constants())
