"""What the recorded swings say about each kind of enemy (by creature id), for the simulator's enemies: which
kinds wield two weapons, and each kind's hit size, swing speed, swing rate and spell damage (kind_profiles).

Dual wielding: an enemy with a weapon in each hand misses 19 points more often (Classic's rule). In the logs
of 7 November to 13 December 2026, 6 of the 146 creature kinds with 100 or more swings at the character
missed 23.5% to 30.6% of them (Lord Pythas, Druid of the Fang, Gelihast, Scarlet Myrmidon, Edwin VanCleef,
Scarlet Monk; 3,630 swings) and one 17.8% of 101. The other 139 missed 14% or less, 119 of them 4% to 9%.
The six also show two hit sizes (spread 0.33 to 0.49 of the mean against 0.08 to 0.12) and swing gaps under
a second. Measurements are in docs/parser-validation.md.
"""
if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline.enemy_observations import refresh


if __name__ == "__main__":
    from pathlib import Path
    from pipeline import fpl_common
    result = refresh(fpl_common.load_constants(), Path(fpl_common.REPO) / "inputs" / "auto")
    print(f"{len(result['kinds'])} enemy kinds written to inputs/auto/enemy-kinds.md" if result
          else "No enemy swings found")
