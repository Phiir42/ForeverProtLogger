"""Effect outcomes read from the part of a tooltip line after its trigger, and the number and stat words they use.

outcomes(rest) gives the effect records' kind fields for one line ("stats", "damage", "heal", "mana", "absorb",
"extra_attacks", "enemy_slow", "enemy_armor"), or None when no pattern here reads it; model/item_effect_rules.py reads the phrasings these patterns leave.
model/item_effects.py adds the trigger, chance and cooldown.
"""
import re

import item_effect_rules as rules

# Model stat names for the words a buff or a passive line uses.
STAT_WORDS = {
    "strength": "Strength", "agility": "Agility", "stamina": "Stamina", "intellect": "Intellect",
    "spirit": "Spirit", "armor": "Armor", "attack power": "Attack power", "defense": "Defense",
    "block value": "Block value", "maximum health": "Health", "health": "Health",
    "chance to parry attacks": "Parry (1%)", "chance to parry": "Parry (1%)", "parry chance": "Parry (1%)",
    "chance to dodge attacks": "Dodge (1%)", "chance to dodge": "Dodge (1%)", "dodge chance": "Dodge (1%)",
    "chance to block attacks": "Block (1%)", "chance to block": "Block (1%)", "block chance": "Block (1%)",
    "block": "Block (1%)",
    "spell damage and healing": "Spell power", "spell damage": "Spell power",
    "damage and healing done by magical spells and effects": "Spell power",
    "your damage and healing done by magical spells and effects": "Spell power",
    "critical strike chance": "Crit (1%)", "chance to get a critical strike": "Crit (1%)",
}
ALL_STATS = ("Strength", "Agility", "Stamina", "Intellect", "Spirit")
RESISTANCES = ("Fire resistance", "Nature resistance", "Frost resistance", "Shadow resistance", "Arcane resistance")
PERCENT_STATS = {"Parry (1%)", "Dodge (1%)", "Block (1%)", "Crit (1%)", "Hit (1%)"}
CREATURE_TYPES = ("Undead", "Demon", "Beast", "Elemental", "Dragonkin", "Giant", "Humanoid", "Mechanical",
                  "Critter", "Plant", "Dinosaur", "Orc", "Dwarf", "Troll", "Ogre", "Murloc")

NUM = r"(\d[\d,]*(?:\.\d+)?)"
SCHOOL = r"(Physical|Holy|Fire|Nature|Frost|Shadow|Arcane)"


def _n(s):
    return float(s.replace(",", "")) if s is not None else None


def _seconds(n, unit):
    unit = unit.lower()
    return _n(n) * (60 if unit.startswith("min") else 3600 if unit.startswith(("hr", "hour")) else 1)


def _range(a, b=None):
    return (_n(a) + _n(b)) / 2 if b else _n(a)


def _stat_targets(what):
    """Model stats for the words of a buff ("all stats", "armor", "chance to Dodge"), or None."""
    w = what.lower().strip()
    w = re.sub(r"^(?:your|the wielder's|all party member's|all party members') ", "", w)
    if w == "all stats":
        return list(ALL_STATS)
    if w in ("all resistances", "resistance to all schools of magic"):
        return list(RESISTANCES)
    m = re.match(r"(fire|nature|frost|shadow|arcane) resistance$", w)
    if m:
        return [m.group(1).capitalize() + " resistance"]
    s = STAT_WORDS.get(w)
    return [s] if s else None


def outcomes(rest):
    """Effects in the part of a line after its trigger: [dict(kind, ...)], or None when none is read."""
    r = rest.strip().rstrip(".")
    # "has a 5% chance of restoring 30 mana", "of giving you 100 mana", "of healing you for 40": the gerund forms
    r = re.sub(r"^giving you (" + NUM + r"(?: to " + NUM + r")? mana)", r"restore \1", r)
    for ing, base in (("restoring", "restore"), ("healing", "heal"), ("dealing", "deal"), ("causing", "cause"),
                      ("increasing", "increase"), ("granting", "grant")):
        if r.startswith(ing + " "):
            r = base + r[len(ing):]
            break
    for read in (_stat_buff, _mixed_stats, _damage, _drain, _heal_mana, _defense, _attacks):
        out = read(r)
        if out:
            return out
    return rules.outcomes(r, outcomes)


def _stat_buff(r):
    """A stat buff for some seconds, or a passive one when no duration is given."""
    out = []
    # Stat buffs: "Increases attack power by 84 for 10 sec", "increasing all stats by 21 for 1 min",
    # "+8% block for 15 sec", "increase your spell damage and healing by up to 35 for 10 sec"
    m = re.match(r"^(?:[Ii]ncreas(?:e|es|ing)|[Gg]rants?|[Gg]ain) (?:you )?(.+?) by (?:up to )?" + NUM +
                 r"(%?)(?: for " + NUM + r" (sec|min)\w*)?(?: or until .*)?$", r)
    if not m:
        m2 = re.match(r"^\+" + NUM + r"(%?) (.+?) for " + NUM + r" (sec|min)\w*$", r)
        if m2:
            m = (m2.group(3), m2.group(1), m2.group(2), m2.group(4), m2.group(5))
        else:
            m = None
    else:
        m = m.groups()
    if m:
        what, n, pct, dur, unit = m
        stats = _stat_targets(what)
        if stats and (bool(pct) == (stats[0] in PERCENT_STATS) or stats[0] == "Block (1%)"):
            secs = _seconds(dur, unit) if dur else 0.0
            party = "party member" in what.lower()
            out.append(dict(kind="stats", stats={s: _n(n) for s in stats}, seconds=secs,
                            **(dict(party=True) if party else {})))
            return out
    return None


def _mixed_stats(r):
    """Stats up and down with physical and magical damage taken (Ragged John's Neverending Cup)."""
    out = []
    # "Increases Stamina by 40 and reduces physical damage taken by 20 for 2.1 min. However, lowers Strength and
    # Agility by 10 and increases magical damage taken by up to 80" (Ragged John's Neverending Cup)
    m = re.match(r"^Increases (\w+) by " + NUM + r" and reduces physical damage taken by " + NUM + r" for " + NUM +
                 r" (sec|min)\w*\. However, lowers (\w+) and (\w+) by " + NUM +
                 r" and increases magical damage taken by up to " + NUM + r"$", r)
    if m:
        secs = _seconds(m.group(4), m.group(5))
        stat = _stat_targets(m.group(1))[0]
        lower = _n(m.group(8))
        out.append(dict(kind="stats", stats={stat: _n(m.group(2)), _stat_targets(m.group(6))[0]: -lower,
                                              _stat_targets(m.group(7))[0]: -lower}, seconds=secs))
        out.append(dict(kind="absorb", absorb_per_hit=_n(m.group(3)), school="Physical", seconds=secs))
        out.append(dict(kind="absorb", absorb_per_hit=-_n(m.group(9)), school="Magic", seconds=secs))
        return out
    return None


def _damage(r):
    """Direct, area and over-time damage to enemies. [dict(kind, ...)] or None."""
    out = []
    # Damage: "Blasts a target for 140 Fire damage", "Wounds the target for 71 to 83 Physical damage",
    # "Smites a target for 105 Holy damage", "deal 112 to 168 Fire damage", "Deal an additional 74 to 137 Frost damage"
    m = re.match(r"^(?:[\w ]*?(?:Blasts?|Wounds?|Smites?|[Ss]lices?|[Ss]trikes?)(?: a| the)? target(?: with magically "
                 r"enhanced precision,)? (?:for |dealing )|[Dd]eal(?:s|ing)? (?:an additional )?)" + NUM +
                 r"(?: to " + NUM + r")? " + SCHOOL + r" damage(?: to (?:you or )?(?:your current target|them))?"
                 r"(?: and (?:slow|an additional) .*)?$", r)
    if m:
        out.append(dict(kind="damage", amount=_range(m.group(1), m.group(2)), school=m.group(3), targets=1))
        if "to you or your current target" in r:
            out[-1]["self_share"] = 0.5     # judgement: either target, even odds (Bolt's Charged Eyeball)
        return out
    # "Hurls a fiery ball that causes 77 Fire damage and an additional 14 damage over 7 sec"
    m = re.match(r"^Hurls a [\w ]+ that causes " + NUM + r" " + SCHOOL + r" damage and an additional " + NUM +
                 r" damage over " + NUM + r" sec$", r)
    if m:
        out.append(dict(kind="damage", amount=_n(m.group(1)) + _n(m.group(3)), school=m.group(2), targets=1))
        return out
    # Area damage: "Blasts nearby enemies with thunder increasing the time between their attacks by 11% for 10 sec
    # and doing 42 Nature damage to them.  Will affect up to 4 targets."
    m = re.match(r"^Blasts nearby enemies with \w+ increasing the time between their attacks by " + NUM + r"% for " +
                 NUM + r" sec and doing " + NUM + r" " + SCHOOL + r" damage to them\.\s+Will affect up to (\d+) "
                 r"targets$", r)
    if m:
        n = int(m.group(5))
        out.append(dict(kind="damage", amount=_n(m.group(3)), school=m.group(4), targets=n))
        out.append(dict(kind="enemy_slow", percent=_n(m.group(1)), seconds=_n(m.group(2)), targets=n))
        return out
    # Damage over time: "Corrupts the target, causing 84 damage over 9 sec", "Inflicts 21 Nature damage every 2 sec
    # for 10 sec", "Poisons target for 7 Nature damage every 1 sec for 15 sec"
    m = re.match(r"^Corrupts the target, causing " + NUM + r" damage over " + NUM + r" sec$", r)
    if m:
        out.append(dict(kind="damage", amount=_n(m.group(1)), school="Shadow", targets=1, over_s=_n(m.group(2))))
        return out
    m = re.match(r"^(?:Inflicts|Poisons target for) " + NUM + r" " + SCHOOL + r" damage every " + NUM +
                 r" sec for " + NUM + r" sec$", r)
    if m:
        ticks = _n(m.group(4)) / _n(m.group(3))
        out.append(dict(kind="damage", amount=_n(m.group(1)) * ticks, school=m.group(2), targets=1,
                        over_s=_n(m.group(4))))
        return out
    return None


def _drain(r):
    """Life steal and health drain from the target. [dict(kind, ...)] or None."""
    # Life steal: "Steals 56 life from target enemy", "Drains target for 21 Shadow damage every 1 sec and transfers it
    # to the caster. Lasts for 10 sec", "Transfers 10 health every 1 seconds from the target to the caster for 5 sec"
    m = re.match(r"^Steals " + NUM + r" life from (?:the )?target enemy$", r)
    if m:
        n = _n(m.group(1))
        return [dict(kind="damage", amount=n, school="Shadow", targets=1), dict(kind="heal", amount=n)]
    m = re.match(r"^Drains target for " + NUM + r" " + SCHOOL + r" damage every " + NUM + r" sec and transfers it to "
                 r"the caster\. Lasts for " + NUM + r" sec$", r)
    if m:
        n = _n(m.group(1)) * _n(m.group(4)) / _n(m.group(3))
        return [dict(kind="damage", amount=n, school=m.group(2), targets=1, over_s=_n(m.group(4))),
                dict(kind="heal", amount=n)]
    m = re.match(r"^Transfers " + NUM + r" health every " + NUM + r" seconds? from the target to the caster for " +
                 NUM + r" sec$", r)
    if m:
        n = _n(m.group(1)) * _n(m.group(3)) / _n(m.group(2))
        return [dict(kind="damage", amount=n, school="Shadow", targets=1, over_s=_n(m.group(3))),
                dict(kind="heal", amount=n)]
    m = re.match(r"^Target enemy loses " + NUM + r" health and mana every " + NUM + r" sec for " + NUM + r" sec$", r)
    if m:
        n = _n(m.group(1)) * _n(m.group(3)) / _n(m.group(2))
        return [dict(kind="damage", amount=n, school="Shadow", targets=1, over_s=_n(m.group(3)))]
    return None


def _heal_mana(r):
    """Damage to the attacker, heals and mana. [dict(kind, ...)] or None."""
    # Damage to the attacker: "inflicts 7 Nature damage to the attacker", "deals 20 Fire damage to anyone who strikes
    # you with a melee attack"
    m = re.match(r"^inflicts " + NUM + r" " + SCHOOL + r" damage to the attacker$", r, re.I)
    if m:
        return [dict(kind="damage", amount=_n(m.group(1)), school=m.group(2), targets=1)]
    # Heals: "heal for 14 to 22", "heal for 88to_lc132 and generate 10 Rage" (Wowhead's text), "restore 100 health
    # and mana over 5 sec"
    m = re.match(r"^heal (?:you |yourself )?for " + NUM + r"(?: ?to(?:_lc)? ?" + NUM + r")?(?: and generate \d+ Rage)?$",
                 r)
    if m:
        return [dict(kind="heal", amount=_range(m.group(1), m.group(2)))]
    m = re.match(r"^restore " + NUM + r" health and mana over " + NUM + r" sec$", r)
    if m:
        return [dict(kind="heal", amount=_n(m.group(1))), dict(kind="mana", amount=_n(m.group(1)))]
    # Mana: "restore 32 mana", "restore 48 mana to you", "energize you for 66 to 110 mana"
    m = re.match(r"^(?:restores? |energize you for )" + NUM + r"(?: to " + NUM + r")? mana(?: to you)?$", r, re.I)
    if m:
        return [dict(kind="mana", amount=_range(m.group(1), m.group(2)))]
    return None


def _defense(r):
    """Absorbs and flat damage reduction. [dict(kind, ...)] or None."""
    # Absorbs: "Shields the wielder from physical damage, absorbing 83 to 128 damage. Lasts 20 sec",
    # "gain a shield absorbing 216 for 15 sec", "gain a holy shield, absorbing 216 damage for 15 sec"
    m = re.match(r"^Shields the wielder from (\w+) damage, absorbing " + NUM + r"(?: to " + NUM + r")? damage\. "
                 r"Lasts " + NUM + r" sec$", r)
    if m:
        return [dict(kind="absorb", amount=_range(m.group(2), m.group(3)), school=m.group(1).capitalize(),
                     seconds=_n(m.group(4)))]
    m = re.match(r"^gain a (?:holy )?shield,? absorbing " + NUM + r"(?: damage)? for " + NUM + r" sec$", r)
    if m:
        return [dict(kind="absorb", amount=_n(m.group(1)), school="All", seconds=_n(m.group(2)))]
    # Flat reduction: "reduce all damage taken by 51 for 10 sec", "reduce the next instance of Physical damage taken
    # within 20 sec by 60"
    m = re.match(r"^reduce all damage taken by " + NUM + r" for " + NUM + r" sec$", r)
    if m:
        return [dict(kind="absorb", absorb_per_hit=_n(m.group(1)), school="All", seconds=_n(m.group(2)))]
    m = re.match(r"^reduce the next instance of (\w+) damage taken within " + NUM + r" sec by " + NUM + r"$", r)
    if m:
        return [dict(kind="absorb", amount=_n(m.group(3)), school=m.group(1).capitalize(), seconds=_n(m.group(2)))]
    return None


def _attacks(r):
    """Extra attacks and enemy armor. [dict(kind, ...)] or None."""
    # Extra attacks: "Grants 1 extra attack on your next swing", "1 extra attack", "gain 1 extra attack", "grant 2
    # extra attacks on your next swing", "Grants an extra attack on your next swing"
    m = re.match(r"^(?:[Gg]rants? |gain )?(\d+|an) extra attacks?(?: on your next swing)?$", r)
    if m:
        return [dict(kind="extra_attacks", attacks=1 if m.group(1) == "an" else int(m.group(1)))]
    # Enemy armor: "Punctures target's armor lowering it by 100. Can be applied up to 3 times"
    m = re.match(r"^Punctures target's armor lowering it by " + NUM + r"\. Can be applied up to (\d+) times$", r)
    if m:
        return [dict(kind="enemy_armor", amount=_n(m.group(1)), stacks=int(m.group(2)), seconds=30.0)]
    return None
