"""Kinds of event on pull_sim's queue. Events at the same second run in the order they were pushed."""

(_ARRIVE, _LEAVE, _DIE, _MOB_SWING, _SWING, _TICK, _WAKE, _CAST, _MANA, _MOVE, _EXTRA, _OTHER, _END, _HEAL, _TARGET,
 _FINISH, _HEALER, _FURY_CHANGE, _SELF_HEAL, _MAX_HEALTH, _SPECIAL_BLOCK, _SPECIAL_CONTACT, _PRIEST_SHIELD,
 _SPECIAL_REDOUBT, _MAGIC, _RET_CHANGE) = range(26)
# Items in the arg of a recorded enemy action before the stun delay that a moved one carries.
_RECORDED_ARGS = {_MOB_SWING: 2, _HEAL: 3, _OTHER: 2, _MAGIC: 3}
# Tolerance for comparing simulated times and amounts that come from sums of floats.
EPS = 1e-9
