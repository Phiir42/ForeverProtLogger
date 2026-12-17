"""How much of a pull you spend under a condition an item line names ("while affected by a Bleed", "while Stunned").

pipeline/condition_uptime.py measures it from the combat logs per pull band; pipeline/fpl_common.py loads its file
with load(). share(condition, r) is the band's share for an encounter's rates (paladin_mods.band), 0 when nothing
was measured.
"""
from model import paladin_mods

_data: dict = {}


def load(data):
    global _data
    _data = data or {}


def bleed_dps(r):
    """Health lost to verified bleed ticks per second in the pull band. No extrapolation to unobserved bands."""
    return (_data.get("bleed_dps") or {}).get(paladin_mods.band(r), 0.0)


def share(condition, r):
    """The share of pull time under the condition in the encounter's band; a band without pulls takes the mean."""
    shares = (_data.get("bands") or {}).get(condition) or {}
    if not shares:
        return 0.0
    band = paladin_mods.band(r)
    if band in shares:
        return shares[band]
    return sum(shares.values()) / len(shares)
