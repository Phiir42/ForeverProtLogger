"""Kinds of event on pull_sim's queue. Events at the same second run in the order they were pushed."""

(
    EV_ARRIVE, EV_LEAVE, EV_DIE, EV_MOB_SWING, EV_SWING, EV_TICK, EV_WAKE, EV_CAST, EV_MANA, EV_MOVE, EV_EXTRA,
    EV_OTHER, EV_END, EV_HEAL, EV_TARGET, EV_FINISH, EV_HEALER, EV_FURY_CHANGE, EV_SELF_HEAL, EV_MAX_HEALTH,
    EV_SPECIAL_BLOCK, EV_SPECIAL_CONTACT, EV_PRIEST_SHIELD, EV_SPECIAL_REDOUBT, EV_MAGIC, EV_RET_CHANGE,
    EV_OGRE_EXPIRE, EV_ITEM_HEAL
) = range(28)
# Items in the arg of a recorded enemy action before the stun delay that a moved one carries.
RECORDED_ARGS = {EV_MOB_SWING: 2, EV_HEAL: 3, EV_OTHER: 2, EV_MAGIC: 3, EV_SPECIAL_CONTACT: 1}
# Tolerance for comparing simulated times and amounts that come from sums of floats.
EPS = 1e-9
