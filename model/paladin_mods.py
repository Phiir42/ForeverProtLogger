"""Item lines that change one of your paladin abilities ("Reduces the cooldown of your Hammer of Justice by 10 sec"),
read into ability_mod records and valued by the event simulator.

read(rest) gives [dict(kind="ability_mod", mod=..., amount=...)] for the part of an "Equip:" or "Set:" line after
its label, or None. mod is "<change>:<spell>" or a bare change:
- cooldown:<spell>, cost_pct:<spell>, cost:<spell>, cast_time:<spell> (seconds, percent or mana off), stun:<spell>
  and flee:<spell> (seconds added to a stun or a fear), heal_add:<spell> (healing added), heal_crit:<spell> and
  crit:<spell> (percent critical strike chance added); <spell> is pull_rules' name, or "seals" for every seal
- judge_damage_pct, judge_duration_pct, seal_s, forbearance_s, crusader_power, crusader_ap, light_judged_heal,
  strike_cd_beast (seconds off Holy Strike's cooldown per Judgement on a Beast), shock_light_cast (seconds off the
  next Holy Light after Holy Shock), shield_block_pct (percent more block value while Holy Shield is up)

pipeline/modifier_events.py plays each one on the pulls of each band (the same pulls, orders and scoring as
talent_events.py) and writes the Stamina equivalents to inputs/auto/ability-modifiers.json. equivalents() reads
that file through load() (pipeline/fpl_common.py) and item_effects.rates (r["ability_mods"]): a modifier counts as
that many points of Stamina in the
profile's band; a modifier with no simulator value yet counts nothing, and line_values names it with a reason.
"""
import re

from model.tooltip_numbers import number as _n
from model.tooltip_numbers import seconds as _seconds

NUM = r"(\d[\d,]*(?:\.\d+)?)"
SPELLS = {"Hammer of Justice": "Hammer of Justice", "Blessing of Protection": "Blessing of Protection",
          "Lay on Hands": "Lay on Hands", "Holy Shock": "Holy Shock", "Judgement": "Judgement",
          "Swift Judgement": "Swift Judgement", "Holy Light": "Holy Light", "Flash of Light": "Flash of Light",
          "Cleanse": "Cleanse", "Purify": "Purify", "Turn Undead": "Turn Undead", "Seal": "seals",
          "Repentance": "Repentance"}
SPELL = "(" + "|".join(sorted(SPELLS, key=len, reverse=True)) + ")"
METHOD = 2      # written into the simulator's table; raise it when older tables hold wrong values, and the PC replaces them
_data = None    # modifier_events.py's JSON, set by load(); None: not loaded, so reason() judges nothing
_loads = 0


def _mod(mod, amount):
    return dict(kind="ability_mod", mod=mod, amount=amount)


RULES = (
    # "Reduces the cooldown of your Hammer of Justice spell by 5 sec", "Reduces cooldown on your Lay on Hands by
    # 12 min", "Reduces the cooldown of your Swift Judgement talent by 10 sec"
    (r"^Reduces (?:the )?cooldown (?:of|on) (?:your )?" + SPELL + r"(?: spell| ability| talent)? by " + NUM +
     r" (sec|min)",
     lambda m: [_mod("cooldown:" + SPELLS[m.group(1)], _seconds(m.group(2), m.group(3)))]),
    # "Reduces the Mana cost of Purify and Cleanse by 10%", "Reduces the mana cost of your Seal spells by 5%",
    # "Reduces the mana cost of your Cleanse spell by 25"
    (r"^Reduces the [Mm]ana cost of (?:your )?" + SPELL + r"(?: and " + SPELL + r")?(?: spells?| ability)? by " +
     NUM + r"(%?)$",
     lambda m: [_mod(("cost_pct:" if m.group(4) else "cost:") + SPELLS[s], _n(m.group(3)))
                for s in (m.group(1), m.group(2)) if s]),
    # "Reduces the cast time on your Turn Undead spell by 1.5 sec", "Reduces the casting time of your Holy Light
    # spell by 0.1 sec"
    (r"^Reduces the cast(?:ing)? time (?:on|of) your " + SPELL + r" spell by " + NUM + r" sec$",
     lambda m: [_mod("cast_time:" + SPELLS[m.group(1)], _n(m.group(2)))]),
    (r"^Increases the duration of (?:your )?(Hammer of Justice) by " + NUM + r" sec$",
     lambda m: [_mod("stun:Hammer of Justice", _n(m.group(2)))]),
    (r"^Increases the duration of your (Repentance) by " + NUM + r" sec$",
     lambda m: [_mod("flee:Repentance", _n(m.group(2)))]),
    (r"^Increases healing done by " + SPELL + r" by up to " + NUM + r"$",
     lambda m: [_mod("heal_add:" + SPELLS[m.group(1)], _n(m.group(2)))]),
    (r"^Your Cleanse spell also heals the target for " + NUM + r"$",
     lambda m: [_mod("heal_add:Cleanse", _n(m.group(1)))]),
    (r"^Increases the critical strike chance of your (Flash of Light|Holy Light) by " + NUM + r"%$",
     lambda m: [_mod("heal_crit:" + m.group(1), _n(m.group(2)))]),
    (r"^Increases the critical strike chance of your (Holy Shock) spell by " + NUM + r"%$",
     lambda m: [_mod("crit:Holy Shock", _n(m.group(2)))]),
    (r"^Increases the damage of your Judgement ability by " + NUM + r"%$",
     lambda m: [_mod("judge_damage_pct", _n(m.group(1)))]),
    (r"^Increases the duration of your Judgements by " + NUM + r"%$",
     lambda m: [_mod("judge_duration_pct", _n(m.group(1)))]),
    (r"^Increases the duration of your Seal spells by " + NUM + r" sec$",
     lambda m: [_mod("seal_s", _n(m.group(1)))]),
    (r"^Reduces the duration of Forbearance any time you gain it by " + NUM + r" sec$",
     lambda m: [_mod("forbearance_s", _n(m.group(1)))]),
    (r"^Increases the Holy damage bonus of your Judgement of the Crusader by " + NUM + r"$",
     lambda m: [_mod("crusader_power", _n(m.group(1)))]),
    (r"^Increases the melee attack power bonus of your Seal of the Crusader by " + NUM + r" and the Holy damage "
     r"increase of your Judgement of the Crusader by " + NUM + r"$",
     lambda m: [_mod("crusader_ap", _n(m.group(1))), _mod("crusader_power", _n(m.group(2)))]),
    (r"^Increases the amount healed by your Judgement of Light by " + NUM + r"$",
     lambda m: [_mod("light_judged_heal", _n(m.group(1)))]),
    (r"^Judgement casts against Beasts reduce the remaining cooldown on Holy Strike by " + NUM + r" sec$",
     lambda m: [_mod("strike_cd_beast", _n(m.group(1)))]),
    (r"^Increases the Block Value of your shield by " + NUM + r"% while Holy Shield is active$",
     lambda m: [_mod("shield_block_pct", _n(m.group(1)))]),
    (r"^Causes Holy Shock to reduce the cast time of your next Holy Light cast within \d+ sec by " + NUM + r" sec$",
     lambda m: [_mod("shock_light_cast", _n(m.group(1)))]),
)
_RULES = tuple((re.compile(rx), build) for rx, build in RULES)


def read(rest):
    """ability_mod records for the text of an "Equip:" or "Set:" line after its label, or None."""
    r = rest.strip().rstrip(".")
    for rx, build in _RULES:
        m = rx.match(r)
        if m:
            return build(m)
    return None


def key(effect):
    """The record's key in the simulator's table: "<mod>=<amount>"."""
    return f"{effect['mod']}={effect['amount']:g}"


def load(data):
    """Use modifier_events.py's JSON ({"bands", "reasons", ...}; {} when there is none). pipeline/fpl_common.py loads
    inputs/auto/ability-modifiers.json when imported."""
    global _data, _loads
    _data, _loads = data or {}, _loads + 1


def loads():
    """How many times load() has run (callers that cache a judgement key on it)."""
    return _loads


def table():
    """The loaded {band: {key: Stamina equivalents}}, or {}."""
    return (_data or {}).get("bands") or {}


def errors():
    """The loaded {band: {key: standard error of the value from the simulator's dice, in Stamina equivalents}}."""
    return (_data or {}).get("errors") or {}


def reason(effects):
    """Why a line's ability_mod records are worth nothing in every band, or None when one of them has a value or no
    table was loaded."""
    if _data is None:
        return None
    t = table()
    if not t:
        return "not valued yet: the PC's next refresh plays it on the event simulator"
    why = _data.get("reasons") or {}
    out = []
    for e in effects:
        rates = [dict(boss=b == "Single boss", n_mobs={"1 attacker": 1, "2-4 attackers": 3}.get(b, 5),
                      ability_mods=t) for b in t]
        if any(value(e, r) for r in rates):
            return None
        out.append(why.get(key(e)) or why.get(next((k for k in why if k.split("=", 1)[0] == e["mod"]), ""))
                   or "no gain in your simulated pulls")
    return "; ".join(dict.fromkeys(out)) if out else None


def band(r):
    """The event simulator's band for an encounter's rates (pipeline/pull_bands.py's names): a boss profile is the
    single boss band, a pack profile the one its label names (use_band), any other goes by the number of attackers.
    The label wins because n_mobs is the mean number attacking you at once: 4.0 in the 5+ attackers profile."""
    if r.get("boss"):
        return "Single boss"
    named = {"1": "1 attacker", "2-4": "2-4 attackers", "5+": "5+ attackers"}.get(r.get("use_band"))
    if named:
        return named
    n = r.get("n_mobs") or 1
    return "1 attacker" if n <= 1 else "2-4 attackers" if n <= 4 else "5+ attackers"


def value(effect, r):
    """Stamina equivalents of an ability_mod record in the encounter's band, or None when the simulator has not
    valued it. A band the table lacks takes the 1 attacker band (bosses) or the mean of the bands it has; an amount
    the table lacks scales a valued amount of the same mod linearly."""
    return _look_up(r.get("ability_mods") or {}, effect, r)


def dice_error(effect, r):
    """Standard error of value() from the simulator's dice, in Stamina equivalents; 0 for any other kind of effect."""
    if effect.get("kind") != "ability_mod":
        return 0.0
    return abs(_look_up(r.get("ability_mod_errors") or {}, effect, r) or 0.0)


def _look_up(t, effect, r):
    """The figure of table t ({band: {key: figure}}) for the effect in the encounter's band, as value() describes."""
    if not t:
        return None
    rows = t.get(band(r)) or (t.get("1 attacker") if r.get("boss") else None)
    if rows is None:
        keys = set().union(*t.values())
        rows = {k: sum(b.get(k, 0.0) for b in t.values()) / len(t) for k in keys}
    k = key(effect)
    if k in rows:
        return rows[k]
    same = [(float(x.split("=", 1)[1]), v) for x, v in rows.items() if x.split("=", 1)[0] == effect["mod"]]
    same = [(a, v) for a, v in same if a]
    if not same:
        return None
    a, v = max(same)
    return v / a * effect["amount"]


def equivalents(effect, r):
    v = value(effect, r)
    return {"Stamina": v} if v else {}
