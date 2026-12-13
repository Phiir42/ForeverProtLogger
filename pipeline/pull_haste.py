"""Apply a native pull's attack speed to its melee calibration."""
from math import isfinite


def replay_fight(fight, saved, inputs, *, sheet_haste=1.0):
    """Return per-pull overrides for calibrate() using the merged sheet inputs.

    MELEE_ACTIVE is regular swings divided by the number possible at the observed
    speed. Apply the multiplier relative to the sheet before the model adds
    Reckoning swings. Leave weapon damage, GCDs and native event times alone.
    """
    haste = saved.get("haste")
    if haste is None:
        return dict(fight)
    if not (isfinite(haste) and haste > 0 and isfinite(sheet_haste) and sheet_haste > 0):
        raise ValueError("Attack speed multipliers must be finite and positive")
    if haste == sheet_haste:
        return dict(fight)
    active = fight.get("MELEE_ACTIVE")
    if active is None:
        active = inputs["ASSUMPTIONS"]["MELEE_ACTIVE"]
    return dict(fight, MELEE_ACTIVE=active * (haste / sheet_haste))
