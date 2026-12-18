"""Shared decision margins relative to worn gear, expressed as fractions.

The owner requires both losses to stay inside replay error before a mana gain can decide a swap.
These conservative limits are judgements within that error, not statistical confidence intervals.
"""

# Plans whose damage taken differs by less than this share count as equal for survival. A judgement, not a
# measurement: the rotation controls 7 to 18% of the damage taken, and a 2% difference is below the pull-to-pull
# spread of the healing received.
TAKEN_TOLERANCE = 0.02
# The gear search ties threat within this share. Reordering the same abilities
# moves threat by under 1% in every band, well inside the
# formulas' 5 to 19% error against the logs (docs/parser-validation.md).
VALUE_TOLERANCE = 0.01
