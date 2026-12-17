"""The learned kit spells the event simulator's checks add to an order (live_encounters), as pull_sim Spells read
from the export's tooltips: Turn Undead, Hammer of Justice, Exorcism and Holy Wrath."""
import re

from pipeline import fpl_sv
from model import pull_sim as ps


def turn_spell(ch):
    """The learned Turn Undead as a pull_sim Spell, or None without its cost, cooldown, cast time or the tooltip's
    longest fear."""
    rule = (ch.spells or {}).get(ps.TURN) or {}
    flee = re.search(r"flee for up to (\d+(?:\.\d+)?) sec", rule.get("tooltip") or "")
    if not (flee and rule.get("mana_cost") and rule.get("cooldown") and rule.get("cast_time") and rule.get("gcd")):
        return None
    return ps.Spell(cost=rule["mana_cost"], cooldown=rule["cooldown"], gcd=rule["gcd"], cast_time=rule["cast_time"],
                    flee_seconds=float(flee.group(1)))


def justice_rule(ch):
    """The learned Hammer of Justice as a pull_sim Spell with its stun. Raises ValueError when the export lacks its
    rank's duration, cost, cooldown or global cooldown."""
    rule = ch.spells.get(ps.JUSTICE) or {}
    if not all(rule.get(k) for k in ("duration", "mana_cost", "cooldown", "gcd")):
        raise ValueError("Need a learned Hammer of Justice with a duration, cost, cooldown and global cooldown.")
    return ps.Spell(cost=rule["mana_cost"], cooldown=rule["cooldown"], gcd=rule["gcd"],
                    stun_seconds=rule["duration"])


def exorcism_rule(ch):
    """The learned Exorcism as a pull_sim Spell. Raises ValueError when the export lacks its tooltip, Holy power or
    costs at the character's level."""
    rule = ch.spells.get(ps.EXORCISM) or {}
    power = fpl_sv.holy_sp(ch.snap)
    match = re.search(r"Causes (\d+) to (\d+) Holy damage to an Undead or Demon target", rule.get("tooltip") or "")
    if (not match or power is None or rule.get("cast_time") != 0
            or fpl_sv.level_of(ch.snap) != ch.char["LEVEL"]
            or not all((rule.get(k) or 0) > 0 for k in ("mana_cost", "cooldown", "gcd"))):
        raise ValueError("Need the learned instant Exorcism tooltip, Holy power and cast costs at this level.")
    # The tooltip already includes the snapshot bonus. The simulated sheet can differ.
    low, high = (int(x) - ps.EXORCISM_COEFFICIENT * power for x in match.groups())
    if not 0 < low <= high:
        raise ValueError("Invalid Exorcism damage range.")
    return ps.Spell(cost=rule["mana_cost"], cooldown=rule["cooldown"], gcd=rule["gcd"], holy_range=(low, high))


def holy_wrath_rule(ch, stun=True):
    """The learned Holy Wrath as a pull_sim Spell with its stun (none with stun=False). Raises ValueError when the
    export lacks its tooltip, Holy power, cast time or costs at the character's level."""
    rule = ch.spells.get(ps.HOLY_WRATH) or {}
    power = fpl_sv.holy_sp(ch.snap)
    text = rule.get("tooltip") or ""
    match = re.search(r"causing (\d+) to (\d+) Holy damage to all Undead and Demon targets", text)
    held = re.search(r"stunning them for (\d+(?:\.\d+)?) sec", text)
    if (not match or not held or power is None or not (rule.get("cast_time") or 0) > 0
            or fpl_sv.level_of(ch.snap) != ch.char["LEVEL"]
            or not all((rule.get(k) or 0) > 0 for k in ("mana_cost", "cooldown", "gcd"))):
        raise ValueError("Need the learned Holy Wrath tooltip, Holy power, cast time and costs at this level.")
    # The tooltip already includes the snapshot's Holy power, as Exorcism's does (assumed: no cast to check yet).
    low, high = (int(x) - ps.HOLY_WRATH_COEFFICIENT * power for x in match.groups())
    if not 0 < low <= high:
        raise ValueError("Invalid Holy Wrath damage range.")
    return ps.Spell(cost=rule["mana_cost"], cooldown=rule["cooldown"], gcd=rule["gcd"], cast_time=ps.HOLY_WRATH_CAST,
                    holy_range=(low, high), stun_seconds=float(held[1]) if stun else None)


def holy_wrath_spell(ch, stun=True):
    """The learned Holy Wrath as a pull_sim Spell, or None when the export lacks what holy_wrath_rule needs."""
    if ps.HOLY_WRATH not in (ch.spells or {}):
        return None
    try:
        return holy_wrath_rule(ch, stun)
    except ValueError:
        return None


def justice_spell(ch):
    """The learned Hammer of Justice as a pull_sim Spell with its stun, or None when the export lacks its rank's
    duration, cost, cooldown or global cooldown."""
    if ps.JUSTICE not in (ch.spells or {}):
        return None
    try:
        return justice_rule(ch)
    except ValueError:
        return None


def exorcism_spell(ch):
    """The learned Exorcism as a pull_sim Spell, or None when the export lacks its tooltip, Holy power or costs."""
    if ps.EXORCISM not in (ch.spells or {}):
        return None
    try:
        return exorcism_rule(ch)
    except ValueError:
        return None
