"""Where the tests that read recorded data find the SavedVariables, and when they skip.

The addon keeps whole only the newest 20 snapshots, so a check on the 9 December Zul'Farrak recording stops working
once the game has stored enough newer snapshots. A frozen copy at inputs/sv-pinned/ForeverProtLogger.lua (ignored by
git, like the rest of inputs/) is read instead of the game's file when it exists. A test that needs a snapshot the
file holds slimmed skips and says so.
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PINNED = os.path.join(ROOT, "inputs", "sv-pinned", "ForeverProtLogger.lua")


def saved_variables(consts):
    """The pinned copy if there is one, else the game's SavedVariables."""
    return PINNED if os.path.isfile(PINNED) else consts["paths"]["saved_variables"]


def slimmed(db, ids):
    """The snapshot ids among ids that the file holds slimmed."""
    return sorted(s.get("id") for s in (db.get("snapshots") or []) if isinstance(s, dict)
                  and s.get("id") in ids and s.get("slim"))


def skip_message(ids):
    return (f"snapshot{'s' if len(ids) > 1 else ''} {', '.join(f'#{i}' for i in ids)} slimmed in the SavedVariables; "
            f"copy a file that holds {'them' if len(ids) > 1 else 'it'} whole to {PINNED}")
