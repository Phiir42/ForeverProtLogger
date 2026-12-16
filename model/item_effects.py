"""Item effects read from tooltip text, and what each is worth in the model's terms.

parse(text) reads one "Equip:", "Use:", "Chance on hit", "Set:" or Wowhead tooltip line into a list of effect
records (plain dicts, so they go into exports as JSON). Each record has the line's trigger, its chance or rate, its
cooldown and duration, and one of these kinds:

- stats: stats for a while (a proc or use buff) or for good (trigger "equip"), in the model's stat names
- damage: damage to enemies (one hit, a damage over time total, or damage to whoever strikes you)
- heal: healing to you, including the healing part of a life steal
- mana: mana to you
- absorb: a shield that absorbs damage, or a flat reduction of damage taken (absorb_per_hit)
- extra_attacks: extra white swings
- enemy_slow: longer enemy swing times
- enemy_armor: armor taken off the target
- threat: a change to all threat you make, in percent
- fear_immunity: immunity to fear for a while, worth the threat the measured fears on you would have cost
- summon_weapon: a weapon a use effect summons, valued by model_modes as a main-hand swap for its share of time
- none: an effect with no value in a fight the model plays, with the reason (mount speed, a profession, crowd
  control the model doesn't play, a pet whose damage is unknown)

A line nothing here reads gives []: the caller lists it as unread, so coverage can be counted.

equivalents(effect, rates) turns one record into the model's swap stats ("Item Holy damage per s", "Use healing
per s", "Stamina" and the rest) for one encounter, from the rates of rates(inputs): your landed weapon hits, your
harmful spells, the swings that land on you, the pull's length and the time between pulls. Proc rates follow
model/procs.py (a cooldown after each proc). A use effect is used once per cooldown of dungeon time, spread over
the pulls (Chris's rule, 10 December 2026), except that one with a long cooldown is saved for bosses: ready on
every boss profile and unused on trash (Chris, 16 December; uses_per_pull).

DEFAULTS gives the rate a proc uses when its tooltip states none; each entry says its source or that it is a
judgement. A use effect that summons or creates something is valued as the product in model/item_products.py.
"""
import math
from pathlib import Path
import re

from ability_formulas import physical_share
import biomes as biomes_mod
from item_products import PRODUCTS
from procs import Proc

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


# ---------------------------------------------------------------------------
# Reading a line
# ---------------------------------------------------------------------------
WOWHEAD_TAIL = re.compile(r"\s*\(Proc chance: ([\d.]+)%(?:, ([\d.]+) ?(ms|s|m|min|sec) cooldown)?\)\s*$")
COOLDOWN_TAIL = re.compile(r"\s*\((?:(\d+) Min, )?(\d+(?:\.\d+)?) (Sec|Min|Hrs?|Hour|Day)s?(?: \|4[^;]*;)? "
                           r"Cooldown\)\s*$", re.I)
INLINE_COOLDOWN = re.compile(r"\s*\((\d+)(s|m) cooldown\)\s*$")
ONCE_EVERY = re.compile(r"(?:This effect )?(?:cannot|can only) (?:occur|trigger) (?:more than )?once every (\d+) "
                        r"(sec|min)\w*\.?", re.I)
ZONE_BONUS = re.compile(r"[.,]?\s*(?:This [\w ]*? is |[Cc]hance )?(doubled|tripled|quadrupled) in ((?:the )?[A-Z][\w']+"
                        r"(?: (?:and|or) [A-Z][\w']+)?)(?: areas)?\.?")
BIOME_MULT = {"doubled": 2.0, "tripled": 3.0, "quadrupled": 4.0}
VS_TYPE = re.compile(r"\.?\s*(?:This (?:spell damage increase|effect) (?:is|deals) |Deals |Restores )?(?:(\d+) times as "
                     r"much(?: damage)?(?: to| if attacking an?)|doubled against) ([\w ,'-]+?)(?: enemies| enemy| units)?"
                     r"(?:\.|$)")


def _trigger(t):
    """(trigger, chance or None, ppm or None, rest of the text) from the start of an effect line."""
    rules = (
        (r"^Chance on hit: ", "hit"),
        (r"^Chance on hit to ", "hit"),
        (r"^Chance on melee attack to ", "hit"),
        (r"^(?:Melee and Ranged )?[Aa]ttacks have a chance to ", "hit"),
        (r"^(?:Grants your )?melee attacks a chance to ", "hit"),
        (r"^" + NUM + r"% chance on [Mm]elee hit to ", "hit"),
        (r"^Chance on melee autoattack and spellcast to ", "attack"),
        (r"^Dealing damage has a chance to ", "attack"),
        (r"^Chance on harmful spellcast to ", "spell"),
        (r"^Chance on landing a damaging spell to ", "spell"),
        (r"^(?:Has an? )?" + NUM + r"% chance when struck(?: in (?:combat|melee))? (?:of|to) ", "struck"),
        (r"^When struck in combat,? has an? " + NUM + r"% chance (?:of|to) ", "struck"),
        (r"^When struck in combat,? has a chance to ", "struck"),
        (r"^When struck in combat,? ", "struck"),
        (r"^Grants a chance when struck in combat to ", "struck"),
        (r"^When struck by a harmful spell, has an? " + NUM + r"% chance (?:of|to) ", "struck_spell"),
        (r"^Taking damage has a (?:high )?chance to ", "struck"),
        (r"^Taking damage while at or below (\d+)% health causes you to ", "low_health"),
        (r"^Chance on block to ", "block"),
        (r"^Killing an? [\w-]+ enemy has a chance to ", "kill"),
        (r"^After entering combat, ", "combat_start"),
        (r"^Dying ", "death"),
    )
    for rx, trig in rules:
        m = re.match(rx, t)
        if m:
            chance = None
            if m.groups() and trig != "low_health":
                chance = _n(m.group(1)) / 100
            return trig, chance, m, t[m.end():]
    return None, None, None, t


def _base(text, trigger, **kw):
    return dict(text=text, trigger=trigger, chance=None, ppm=None, cooldown_s=0.0, seconds=0.0, **kw)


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


def _outcomes(rest, trigger):
    """Effects in the part of a line after its trigger: [dict(kind, ...)], or None when none is read."""
    r = rest.strip().rstrip(".")
    # "has a 5% chance of restoring 30 mana", "of giving you 100 mana", "of healing you for 40": the gerund forms
    r = re.sub(r"^giving you (" + NUM + r"(?: to " + NUM + r")? mana)", r"restore \1", r)
    for ing, base in (("restoring", "restore"), ("healing", "heal"), ("dealing", "deal"), ("causing", "cause"),
                      ("increasing", "increase"), ("granting", "grant")):
        if r.startswith(ing + " "):
            r = base + r[len(ing):]
            break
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


# Lines with no value in a fight the model plays, with the reason shown in tooltips and the coverage report.
NO_VALUE = (
    (re.compile(r"\bmount speed\b", re.I), "mounted only"),
    (re.compile(r"\b(?:Fishing|Herbalism|Mining|Skinning|Smelt\w*|crafting time|Pick Pocket|Un'Goro Dirt Pile|"
                r"Skin a Humanoid|Scourgestones)\b", re.I), "profession or quest"),
    (re.compile(r"stealth detection|detect stealth|range enemies detect you|Unable to be tracked", re.I), "detection"),
    (re.compile(r"hit chance of Charm effects", re.I), "charm resistance (charms on you are not modeled)"),
    (re.compile(r"chance to hit with ranged weapons|Increased (?:Daggers|Bows|Guns|"
                r"Crossbows|Staves|Fist Weapons|Polearms|Thrown) \+", re.I), "weapon type you don't use"),
    (re.compile(r"Increased (?:One-Handed |Two-Handed )?(?:Swords|Maces|Axes) \+", re.I), "weapon skill (unmodeled)"),
    (re.compile(r"(?:Your spells pierce|Spell Hit chance|casting time|next spell cast within|Next spell cast within)",
                re.I), "spell casting you don't rely on"),
    (re.compile(r"Increases damage done by (?:Fire|Frost|Nature|Shadow|Arcane) spells", re.I), "school you don't cast"),
    (re.compile(r"(?:Silenc|stunn|Stun|Disarm|slowing movement|Fear|Sleep|Bleed|poison effect|immobiliz|Lava|Combines)",
                re.I), "control or utility the model doesn't play"),
    (re.compile(r"(?:Calls forth|Summons|raise a Skeleton|tracking hound)", re.I),
     "summoned helper (damage unmeasured)"),
    (re.compile(r"^Dying ", re.I), "after death"),
    (re.compile(r"(?:Movement|mount) speed .* in [\w ]+ areas", re.I), "outdoor zones only"),
    (re.compile(r"^\d+ Charges$"), "charges, not an effect"),
    (re.compile(r"Undead corpse", re.I), "after a kill"),
    (re.compile(r"Rage\b", re.I), "rage (warriors)"),
    (re.compile(r"while affected by a Bleed", re.I), "needs a bleed on you (uptime unmeasured)"),
)


# Weapon enchants whose procs the tooltip line "Enchanted: <name>" leaves out, from Wowhead Forever's spell tooltips
# and wowsims/forever's rates (tools/database/overrides/enchant_procs.go).
ENCHANT_EFFECTS = {
    # Enchant 803, spell 13897: "often strike for 40 additional fire damage" (spell 13898). 6 a minute: EV-0130.
    # LOG, 14 December: 740 hits averaged 42.4 (crits included); 756 procs fit 6 a minute (SEAL_ROLLS).
    "Fiery Weapon": (dict(trigger="hit", kind="damage", amount=40.0, school="Fire", targets=1, ppm=6.0,
                          rate_source="measured", rate_note="wowsims/forever EV-0130"),),
    # Enchant 1900, Holy Strength (spell 20007): "Heal self for 75 to 125 and Increases Strength by 100 for 15 sec."
    # 1 a minute: EV-0135.
    "Crusader": (dict(trigger="hit", kind="heal", amount=100.0, ppm=1.0, rate_source="measured",
                      rate_note="wowsims/forever EV-0135"),
                 dict(trigger="hit", kind="stats", stats={"Strength": 100.0}, seconds=15.0, ppm=1.0,
                      rate_source="measured", rate_note="wowsims/forever EV-0135")),
}


# Wowhead's spell line for a rate the client's data holds: "Approximately 3 procs per minute"
PPM_TEXT = re.compile(r"\(?\s*Approximately " + NUM + r" procs? per minute\s*\)?\.?", re.I)


def parse(text):
    """Effect records for one tooltip line (see the module docstring), or [] when nothing here reads it."""
    m = re.match(r"^Enchanted: (?:Enchant Weapon - )?(.+?)\.?$", text.strip())
    if m and m.group(1) in ENCHANT_EFFECTS:
        return [dict(_base(text, e["trigger"]), **e) for e in ENCHANT_EFFECTS[m.group(1)]]
    t = re.sub(r"\s*Allows the acquisition of Scourgestones on behalf of the Argent Dawn\.?", "", text.strip())
    cooldown, chance_wh, zone, zone_mult, ppm_wh = 0.0, None, None, 1.0, None
    m = PPM_TEXT.search(t)
    if m:
        ppm_wh = _n(m.group(1))
        t = (t[:m.start()] + t[m.end():]).strip()
    m = WOWHEAD_TAIL.search(t)
    if m:
        chance_wh = _n(m.group(1)) / 100
        if m.group(2):
            unit = m.group(3)
            cooldown = _n(m.group(2)) * (0.001 if unit == "ms" else 60 if unit.startswith("m") and unit != "ms" else 1)
        t = t[:m.start()]
    m = COOLDOWN_TAIL.search(t)
    if m:
        cooldown = (_n(m.group(1)) * 60 if m.group(1) else 0) + _seconds(m.group(2), m.group(3))
        t = t[:m.start()]
    m = INLINE_COOLDOWN.search(t)
    if m:
        cooldown = _n(m.group(1)) * (60 if m.group(2) == "m" else 1)
        t = t[:m.start()]
    m = ONCE_EVERY.search(t)
    if m:
        cooldown = _seconds(m.group(1), m.group(2))
        t = (t[:m.start()] + t[m.end():]).strip()
    t = t.strip().rstrip(".")
    m = ZONE_BONUS.search(t)
    if m:
        zone, zone_mult = m.group(2), BIOME_MULT[m.group(1)]
        t = (t[:m.start()] + t[m.end():]).strip().rstrip(".,")
    vs = {}
    # "Deals 3 times as much damage to Undead", "Attacks against Dwarves are 3 times as likely to activate this
    # effect" (more procs against one race: left at the base chance), "doubled against Orcs and Ogres"
    t = re.sub(r"\.?\s*Attacks against \w+ are \d+ times as likely to activate this effect", "", t)
    m = VS_TYPE.search(t)
    if m:
        mult = float(m.group(1)) if m.group(1) else 2.0
        names = m.group(2)
        for name in re.split(r",\s*(?:or |and )?|\s+(?:and|or)\s+", names):
            name = re.sub(r"^(?:an? |the )", "", name.strip()).rstrip("s")
            if name:
                vs[name] = mult
        t = (t[:m.start()] + ". " + t[m.end():]).strip().rstrip(". ,")
    label = re.match(r"^(?:\((\d)\) )?(Equip|Use|Set): ", t)
    pieces = None
    if label:
        pieces = int(label.group(1)) if label.group(1) else None
        kind_label = label.group(2)
        t = t[label.end():]
    else:
        kind_label = "Chance" if t.startswith("Chance on hit") else None
    if kind_label == "Use":
        rest, trig, chance = t, "use", None
    else:
        trig, chance, _, rest = _trigger(t)
        if trig is None and kind_label in (None, "Equip", "Set"):
            trig, rest = "equip", t
    if trig == "use" and SUMMONS.match(rest):
        return _summon(text, rest, cooldown, vs)
    if trig == "equip":
        outs = _passive(rest)
    elif trig == "use":
        outs = _use(rest) or _outcomes(rest, trig)
    else:
        outs = _outcomes(rest, trig)
    if not outs:
        for rx, reason in NO_VALUE:
            if rx.search(t):
                return [dict(_base(text, trig or "equip", kind="none", reason=reason), cooldown_s=cooldown)]
        return []
    if trig == "struck_spell":
        trig = "struck"
        chance = (chance or 0) * 0.15   # judgement: about one in seven hits on you is a spell (PHYS_SHARE 0.876)
    if trig == "struck" and outs[0]["kind"] == "damage" and chance is None and not chance_wh:
        chance = 1.0                    # "When struck in combat inflicts N damage to the attacker": every hit
    records = []
    for o in outs:
        rec = _base(text, trig, **{k: v for k, v in o.items() if k != "seconds"})
        rec["seconds"] = o.get("seconds", 0.0)
        rec["cooldown_s"] = cooldown
        rec["chance"] = chance if chance is not None else chance_wh
        if chance is not None:
            rec["rate_source"] = "tooltip"
        elif chance_wh is not None or ppm_wh is not None:
            rec["rate_source"] = "wowhead"
            if chance_wh is None:
                rec["ppm"] = ppm_wh
        if vs:
            rec["vs"] = vs
        if zone:
            rec["zone_bonus"], rec["zone_mult"] = zone, zone_mult
        if pieces:
            rec["pieces"] = pieces
        if kind_label == "Set":
            rec["set"] = True
        records.append(rec)
    return records


SUMMONS = re.compile(r"^(?:Summons|Creates|Conjures) (?:an? |the )?([A-Z][\w' -]+?)(?: that\b.*|\.?)$")


def _summon(text, rest, cooldown, vs):
    """A "Use: Summons a <name>" line, valued as what item_products says the summon is."""
    name = SUMMONS.match(rest).group(1)
    product = PRODUCTS.get(name)
    base = dict(_base(text, "use"), cooldown_s=cooldown, seconds=0.0)
    if product is None:
        return [dict(base, kind="none", reason="summoned or created item not in item_products")]
    if product.get("weapon"):
        inner = with_known_rate([e for line in product.get("lines", ()) for e in parse(line)], product.get("item_id"))
        return [dict(base, kind="summon_weapon", product=name, weapon=dict(product["weapon"]),
                     lasts_s=product["lasts_s"], effects=inner)]
    records = []
    for e in product.get("effects", ()):
        rec = dict(base, **e, product=name)
        if vs:
            rec["vs"] = vs
        records.append(rec)
    return records


def _passive(rest):
    """Lasting effects of an "Equip:" or "Set:" line that fpl_items.EQUIP_LINES leaves to this module."""
    r = rest.strip().rstrip(".")
    m = re.match(r"^Restores " + NUM + r" (health|mana) per 5 sec(?: in ([\w ]+) areas)?$", r, re.I)
    if m:
        if m.group(2).lower() == "mana":
            return [dict(kind="stats", stats={"MP5": _n(m.group(1))}, **(dict(zone_only=m.group(3)) if m.group(3) else {}))]
        return [dict(kind="heal", amount=_n(m.group(1)), per_s=1 / 5)]
    m = re.match(r"^\+" + NUM + r" Attack Power(?:, doubled against ([\w ]+?) units| against ([\w ]+?)s?)?$", r)
    if m:
        n = _n(m.group(1))
        if m.group(2):
            return [dict(kind="stats", stats={"Attack power": n}, vs={m.group(2).rstrip("s"): 2.0})]
        if m.group(3):
            return [dict(kind="stats", stats={"Attack power": n}, only_vs=m.group(3).rstrip("s"))]
        return [dict(kind="stats", stats={"Attack power": n})]
    m = re.match(r"^Increases damage done to (\w+?)s? by magical spells and effects by up to " + NUM + r"$", r)
    if m:
        return [dict(kind="stats", stats={"Spell power": _n(m.group(2))}, only_vs=m.group(1))]
    m = re.match(r"^\+" + NUM + r" (All Resistances|(?:Fire|Nature|Frost|Shadow|Arcane) Resistance)$", r)
    if m:
        return [dict(kind="stats", stats={s: _n(m.group(1)) for s in _stat_targets(m.group(2))})]
    # "Reduces the hit chance of Stun and Fear effects against you by 1%" (Mark of Resolution): that share of the
    # fears on you are prevented; the stun part is not modeled.
    m = re.match(r"^Reduces the hit chance of (?:Stun and )?Fear effects against you by " + NUM + r"%$", r)
    if m:
        return [dict(kind="fear_immunity", share=_n(m.group(1)) / 100)]
    m = re.match(r"^\+" + NUM + r" (Strength|Agility|Stamina|Intellect|Spirit|Armor)$", r)
    if m:
        return [dict(kind="stats", stats={m.group(2): _n(m.group(1))})]
    # read by fpl_items.EQUIP_LINES on its own; here when a zone sentence follows it
    m = re.match(r"^Increases damage and healing done by magical spells and effects by up to " + NUM + r"$", r)
    if m:
        return [dict(kind="stats", stats={"Spell power": _n(m.group(1))})]
    m = re.match(r"^Increases healing done by up to " + NUM + r" and damage done by up to " + NUM +
                 r" for all magical spells and effects$", r)
    if m:
        return [dict(kind="stats", stats={"Spell power": _n(m.group(2))})]
    m = re.match(r"^Improves your chance to get a Critical Strike with Spells by " + NUM + r"%$", r)
    if m:
        return [dict(kind="stats", stats={"Spell crit (1%)": _n(m.group(1))})]
    m = re.match(r"^Improves your chance to get a Critical Strike with Melee and Ranged attacks by " + NUM + r"%$", r)
    if m:
        return [dict(kind="stats", stats={"Crit (1%)": _n(m.group(1))})]
    m = re.match(r"^Reduces the chance for your attacks to be dodged or parried by " + NUM + r"%$", r)
    if m:
        return [dict(kind="stats", stats={"Expertise (1%)": _n(m.group(1))})]
    m = re.match(r"^Spell Damage received is reduced by " + NUM + r"$", r)
    if m:
        return [dict(kind="absorb", absorb_per_hit=_n(m.group(1)), school="Magic")]
    m = re.match(r"^Decreases all threat generated by " + NUM + r"%$", r)
    if m:
        return [dict(kind="threat", percent=-_n(m.group(1)))]
    m = re.match(r"^Adds " + NUM + r" " + SCHOOL + r" damage to your melee attacks$|^Melee attacks with this weapon "
                 r"deal " + NUM + r" " + SCHOOL + r" damage$|^Spells and attacks deal " + NUM + r" " + SCHOOL +
                 r" damage$", r)
    if m:
        n = next(g for g in (m.group(1), m.group(3), m.group(5)) if g)
        school = next(g for g in (m.group(2), m.group(4), m.group(6)) if g)
        trig = "attack" if m.group(5) else "hit"
        return [dict(kind="damage", amount=_n(n), school=school, targets=1, every=trig)]
    return None


def _use(rest):
    """Effects of a "Use:" line on equipped gear (consumables are left out by the callers)."""
    r = rest.strip().rstrip(".")
    m = re.match(r"^Restores " + NUM + r" [Mm]ana every " + NUM + r" sec for " + NUM + r" sec$", r)
    if m:
        return [dict(kind="mana", amount=_n(m.group(1)) * _n(m.group(3)) / _n(m.group(2)))]
    m = re.match(r"^Tap your mind, restoring " + NUM + r" mana over " + NUM + r" sec, but reducing (\w+) by " + NUM +
                 r" for " + NUM + r" (sec|min)$", r)
    if m:
        return [dict(kind="mana", amount=_n(m.group(1))),
                dict(kind="stats", stats={_stat_targets(m.group(3))[0]: -_n(m.group(4))},
                     seconds=_seconds(m.group(5), m.group(6)))]
    m = re.match(r"^Reduces the Mana cost of all spells by " + NUM + r" for " + NUM + r" sec$", r)
    if m:
        return [dict(kind="mana", per_cast=_n(m.group(1)), seconds=_n(m.group(2)))]
    m = re.match(r"^Absorbs " + NUM + r"(?: to " + NUM + r")? (\w+) damage\.?\s+(?:Lasts|for) " + NUM + r" sec$", r) or \
        re.match(r"^Absorbs " + NUM + r"(?: to " + NUM + r")? (\w+) damage for " + NUM + r" sec$", r) or \
        re.match(r"^absorbs " + NUM + r"(?: to " + NUM + r")? (\w+) damage for " + NUM + r" sec$", r)
    if m:
        return [dict(kind="absorb", amount=_range(m.group(1), m.group(2)), school=m.group(3).capitalize(),
                     seconds=_n(m.group(4)))]
    m = re.match(r"^A protective mana shield surrounds the caster absorbing " + NUM + r" damage\. While the shield "
                 r"holds, increases mana regeneration by " + NUM + r" every 5 sec for " + NUM + r" min$", r)
    if m:
        return [dict(kind="absorb", amount=_n(m.group(1)), school="All", seconds=60.0, mana_shield=True)]
    m = re.match(r"^Increases Fire Resistance by " + NUM + r" and deals " + NUM + r" Fire damage to anyone who strikes "
                 r"you with a melee attack for " + NUM + r" min$", r)
    if m:
        secs = _n(m.group(3)) * 60
        return [dict(kind="stats", stats={"Fire resistance": _n(m.group(1))}, seconds=secs),
                dict(kind="damage", amount=_n(m.group(2)), school="Fire", targets=1, every="struck", seconds=secs)]
    m = re.match(r"^Increase your agility by " + NUM + r" for " + NUM + r" sec\. If there is an elemental nearby, gain "
                 r"an additional " + NUM + r"$", r)
    if m:
        return [dict(kind="stats", stats={"Agility": _n(m.group(1))}, seconds=_n(m.group(2)),
                     vs_bonus={"Elemental": _n(m.group(3))})]
    m = re.match(r"^Marks your target, increasing your Critical Strike chance against them by " + NUM + r"% for " +
                 NUM + r" sec$", r)
    if m:
        return [dict(kind="stats", stats={"Crit (1%)": _n(m.group(1))}, seconds=_n(m.group(2)))]
    m = re.match(r"^Increases Fire damage taken by " + NUM + r"% and movement speed by " + NUM + r"% for " + NUM +
                 r" sec$", r)
    if m:
        return [dict(kind="stats", stats={"Fire damage taken (%)": _n(m.group(1))}, seconds=_n(m.group(3)))]
    m = re.match(r"^Creates a cloud of poison .* Enemies inside the cloud suffer " + NUM + r" (\w+) damage every " +
                 NUM + r" sec\.\s+Lasts for " + NUM + r" sec$", r)
    if m:
        ticks = _n(m.group(4)) / _n(m.group(3))
        return [dict(kind="damage", amount=_n(m.group(1)) * ticks, school=m.group(2), targets=4, over_s=_n(m.group(4)))]
    m = re.match(r"^Flick the lighter, dealing " + NUM + r" (\w+) damage to all enemies in a cone in front of you$", r)
    if m:
        return [dict(kind="damage", amount=_n(m.group(1)), school=m.group(2), targets=4)]
    m = re.match(r"^(?:Increases|Increase) (.+?) by " + NUM + r"(%?) for " + NUM + r" (sec|min)\w*(?: or until .*)?$",
                 r)
    if m:
        stats = _stat_targets(m.group(1))
        if stats:
            return [dict(kind="stats", stats={s: _n(m.group(2)) for s in stats}, seconds=_seconds(m.group(4), m.group(5)))]
    # "Increases all Resistances by 10 and grants Immunity to Fear for 30 sec" (Glimmering Mithril Insignia)
    m = re.match(r"^Increases (.+?) by " + NUM + r" and grants [Ii]mmunity to [Ff]ear for " + NUM + r" (sec|min)\w*$", r)
    if m and _stat_targets(m.group(1)):
        secs = _seconds(m.group(3), m.group(4))
        return [dict(kind="stats", stats={s: _n(m.group(2)) for s in _stat_targets(m.group(1))}, seconds=secs),
                dict(kind="fear_immunity", seconds=secs)]
    m = re.match(r"^(?:Grants|Gives you) [Ii]mmunity to [Ff]ear for " + NUM + r" (sec|min)\w*$", r)
    if m:
        return [dict(kind="fear_immunity", seconds=_seconds(m.group(1), m.group(2)))]
    m = re.match(r"^Restores " + NUM + r"(?: to " + NUM + r")? (health|mana)$", r)
    if m:
        kind = "heal" if m.group(3) == "health" else "mana"
        return [dict(kind=kind, amount=_range(m.group(1), m.group(2)))]
    return None


def parse_lines(texts):
    """(effect records, lines nothing read) for a list of tooltip lines."""
    effects, unread = [], []
    for t in texts:
        got = parse(t)
        if got:
            effects.extend(got)
        else:
            unread.append(t)
    return effects, unread


# ---------------------------------------------------------------------------
# Where a proc's rate comes from, and how far it can be off
# ---------------------------------------------------------------------------
PROC_TRIGGERS = ("hit", "attack", "spell", "struck", "block")
# Relative standard error of a rate by its source. tooltip: the game's own number. wowhead and client data: the
# client's spell data (Wowhead's "Proc chance" or "procs per minute", wowsims' reading of the same tables).
# measured: wowsims/forever's Warcraft Logs measurement (95% interval within 10%, so about 5%). observed: their fit
# not yet validated (judgement: 25%). default: the spread of the 137 weapon rates measured on Forever around their
# mean (0.46 of it, config/proc_rates.yaml EV rows). A "log" rate carries its own binomial error.
RATE_SD = {"tooltip": 0.0, "wowhead": 0.02, "client data": 0.02, "measured": 0.05, "observed": 0.25, "default": 0.46}
PROC_RATES_PATH = Path(__file__).resolve().parents[1] / "config" / "proc_rates.yaml"
_known = None


def known_rates():
    """config/proc_rates.yaml: {item id: {ppm or chance, spell, source}} (wowsims/forever's Forever rates)."""
    global _known
    if _known is None:
        try:
            import yaml
            _known = yaml.safe_load(PROC_RATES_PATH.read_text(encoding="utf-8")) or {}
        except (OSError, ImportError):
            _known = {}
    return _known


def with_known_rate(effects, item_id, table=None, name=None):
    """Fill the rate of each proc whose tooltip gives none from the known table for its item (by id, or by name for
    a candidate list without ids), recording the source; a proc with no known rate is marked "default" (DEFAULTS).
    Returns the same list."""
    table = known_rates() if table is None else table
    row = table.get(item_id) if item_id is not None else None
    if row is None and name:
        row = next((r for r in table.values() if r.get("name") == name), None)
    for e in effects:
        if e.get("trigger") not in PROC_TRIGGERS or e.get("kind") == "none" or e.get("every"):
            continue
        if e.get("rate_source"):
            continue
        if e.get("chance") is not None:
            e["rate_source"] = "tooltip"
        elif row and (row.get("ppm") or row.get("chance")):
            if row.get("ppm"):
                e["ppm"] = float(row["ppm"])
            else:
                e["chance"] = float(row["chance"])
            src = str(row.get("source") or "")
            e["rate_source"] = ("measured" if src.startswith("EV-") else src if src in RATE_SD else "observed")
            e["rate_note"] = f"wowsims/forever {src}".strip()
        else:
            e["rate_source"] = "default"
    return effects


def addon_rates():
    """{item id: {ppm or chance, sd}} of the known table, for ItemScores.lua."""
    out = {}
    for item_id, row in known_rates().items():
        src = str(row.get("source") or "")
        sd = RATE_SD["measured" if src.startswith("EV-") else src if src in RATE_SD else "observed"]
        key = "ppm" if row.get("ppm") else "chance" if row.get("chance") else None
        if key:
            out[int(item_id)] = {key: float(row[key]), "sd": sd}
    return out


def rate_sd(effect):
    """Relative standard error of an effect's rate (0 for an effect that isn't a proc)."""
    if effect.get("trigger") not in PROC_TRIGGERS or effect.get("kind") == "none":
        return 0.0
    if effect.get("rate_source") == "log":
        return float(effect.get("rate_sd") or 0.0)
    if effect.get("rate_source") is None and effect.get("chance") is None and effect.get("ppm") is None:
        return RATE_SD["default"]
    return RATE_SD.get(effect.get("rate_source"), RATE_SD["default"])


# ---------------------------------------------------------------------------
# Value in one encounter
# ---------------------------------------------------------------------------
DEFAULTS = dict(
    hit_ppm=1.95,         # median of the 137 weapon rates wowsims/forever measured on Forever (config/proc_rates.yaml)
    struck_chance=0.05,   # judgement: "when struck ... has a chance" with no number
    spell_chance=0.10,    # judgement: "chance on harmful spellcast" with no number
    attack_chance=0.05,   # judgement: "dealing damage has a chance" / "chance on melee autoattack and spellcast"
    block_chance=1.0,     # "Chance on block" with no number: every block (Krol'dok Resolve, measured 31.5 per block)
    heal_efficiency=0.60,  # LOG: Touch of the Grave's heals were 40% overhealing (395 heals since 8 December)
    buff_seconds=30.0,    # judgement: a buff with no duration
    # LOG, the 12 fears on Phiir of 7 Nov - 15 Dec (constants fears): your damage done per second while feared
    # against the 10 s before, weighted by fear length, fell by 0.78 (21.4 feared seconds; fears lasted 0.4 to 4.0 s,
    # 1.8 s on average). Threat follows your damage. Damage taken while feared moved in no consistent direction (lower
    # in 7 fears, higher in 4), so a fear counts no survival cost.
    fear_lost_share=0.78,
    # Chris (16 Dec): a trinket use with a long cooldown is saved for bosses, not spent on trash. From this cooldown
    # up, a use is ready on every boss profile and counts nothing on trash; shorter ones are used on cooldown, spread
    # over the pulls. 5 min: the 14 Dec Maraudon run met a boss about every 10 min (8 bosses in 75 pulls 70 s apart),
    # so a 5 to 10 min cooldown is back by the next boss. Real cooldown timing waits for a whole-run simulation.
    long_use_s=300.0,
)


def uses_per_pull(cooldown, interval, boss, defaults=None):
    """Uses of a use effect a pull: a long cooldown (DEFAULTS long_use_s and up) is saved for bosses, so 1 on a boss
    profile and 0 on trash; a shorter one is used on cooldown, min(1, PULL_INTERVAL / cooldown)."""
    if not cooldown:
        return 0.0
    if cooldown >= (defaults or DEFAULTS)["long_use_s"]:
        return 1.0 if boss else 0.0
    return min(1.0, interval / cooldown)


# Seal of Fury hits that roll weapon procs, per landed white swing. LOG, 14 December (Maraudon): 1,630 Seal of Fury
# hits beside 1,929 landed white swings (0.85). The same log's 756 Fiery Weapon procs make 19.0% of 3,986 rolls
# counting the seal's hits (6.0 a minute at the 1.9 s sword worn in 6 of its 8 boss records, the 6 that
# wowsims/forever measured, EV-0130) and 32.1% of 2,356 without them (10.1 a minute): the seal's hits roll.
SEAL_ROLLS = 0.85


def rates(inputs, defaults=None):
    """The event rates the effects of one encounter's inputs (CHAR, FIGHT, TALENTS, ASSUMPTIONS) roll on."""
    c, f, a = inputs.get("CHAR") or {}, inputs.get("FIGHT") or {}, inputs.get("ASSUMPTIONS") or {}
    d = {**DEFAULTS, **(defaults or {})}
    speed = c.get("SPEED") or 2.0
    landing = max(0.0, 1 - ((a.get("OWN_MISS") or 0) + (a.get("MOB_DODGE") or 0) + (a.get("MOB_PARRY") or 0)) / 100)
    white = (a.get("MELEE_ACTIVE") or 0.87) / speed
    strike = 0.0 if c.get("UNARMED") else 1 / (a.get("HSTRIKE_CD_TRUE") or 10.0)
    hits = (white * (1 + SEAL_ROLLS) + strike) * landing
    # Harmful spells you cast: Judgement on cooldown and Consecration at its measured uptime (8 s per cast).
    spells = 1 / (a.get("JUDGE_CD_TRUE") or 8.0) + (a.get("CONS_UPTIME") or 0.46) / 8
    # struck: enemy swings that reach you per second, less misses, dodges and parries (a swing from behind can only
    # miss). Blocks and crits count. Whether Forever's "when struck" procs also roll on dodged or parried swings is
    # unmeasured, so this is the lower of the two readings.
    miss = max(0.0, 5 + 0.04 * ((c.get("DEF") or 0) - (f.get("MOB_LVL") or 0) * 5)) / 100
    front = max(0.0, 1 - miss - ((c.get("DODGE") or 0) + (c.get("PARRY") or 0)) / 100)
    behind = f.get("BEHIND") or 0.0
    swings_in = (f.get("N_MOBS") or 0) / (f.get("MOB_SPEED") or 1e9)
    struck = swings_in * ((1 - behind) * front + behind * (1 - miss))
    raw = f.get("MOB_RAW_HIT") or 0.0
    phys = f.get("PHYS_SHARE") or 1.0
    landed_hit = raw * physical_share(c.get("ARMOR") or 0, f.get("MOB_LVL") or c.get("LEVEL") or 1) * 0.88
    magic_dps = swings_in * raw * (1 - phys) / phys if phys else 0.0
    # Magic hits on you a second: the non-swing damage in hits the size of a raw swing (a judgement; spells are
    # not counted by number in the exports).
    magic_hits = magic_dps / raw if raw else 0.0
    return dict(hits=hits, spells=spells, attacks=hits + spells, struck=struck, blocks=struck * 0.3,
                swings=white * landing, weapon_speed=c.get("W_SPEED") or speed,
                magic_hits=magic_hits, landed_hit=landed_hit, phys_dps=struck * landed_hit, magic_dps=magic_dps,
                t_pull=a.get("T_PULL") or 37.0, interval=a.get("PULL_INTERVAL") or 92.0,
                n_mobs=f.get("N_MOBS") or 1, types=a.get("TYPE_SHARES") or {}, mag_shares={
                    s: f.get("MAG_" + s.upper()) or 0.0 for s in ("Fire", "Nature", "Frost", "Shadow", "Arcane")},
                mana_cost=sum((a.get(k) or 0) for k in ("COST_J", "COST_CONS", "COST_HSHIELD")) / 3 or 100.0,
                spell_casts=spells + 1 / 10.0, feared_s=f.get("FEARED_S") or 0.0,
                fear_pulls=f.get("FEAR_PULLS") or 0.0, boss=bool(a.get("BOSS_PROFILE")),
                biomes=biomes_mod.biomes_of(a.get("ZONE")), defaults=d)


def _type_factor(effect, r):
    """Average multiplier from "N times as much against <type>", over the encounter's creature types."""
    vs = effect.get("vs") or {}
    types = r["types"]
    return 1 + sum((mult - 1) * types.get(name, 0.0) for name, mult in vs.items())


def proc_rate(effect, r):
    """Procs a second for a triggered effect; uses a second for a use effect."""
    trig = effect["trigger"]
    d = r["defaults"]
    if trig == "use":
        cd = effect.get("cooldown_s") or 0
        return uses_per_pull(cd, r["interval"], r.get("boss"), d) / r["t_pull"]
    if trig == "combat_start":
        return 1 / r["t_pull"]
    if trig in ("kill", "death", "low_health"):
        return 0.0
    if trig == "equip":
        return 0.0
    opportunity = {"hit": r["hits"], "attack": r["attacks"], "spell": r["spells"], "struck": r["struck"],
                   "block": r["blocks"]}[trig]
    if effect.get("every") or (effect.get("chance") is None and effect.get("ppm") is None and effect.get("kind") ==
                                "damage" and trig == "struck"):
        return opportunity
    chance, ppm = effect.get("chance"), effect.get("ppm")
    if chance is None and ppm is None:
        if trig == "hit":
            ppm = d["hit_ppm"]
        else:
            chance = d[{"attack": "attack_chance", "spell": "spell_chance", "struck": "struck_chance",
                        "block": "block_chance"}[trig]]
    proc = Proc(frozenset([trig]), chance=chance if ppm is None else None, ppm=ppm, cooldown=effect.get("cooldown_s") or 0)
    return proc.rate({trig: opportunity}, r["weapon_speed"])


def uptime(effect, r):
    """Share of combat time a buff with a duration is up."""
    secs = effect.get("seconds") or r["defaults"]["buff_seconds"]
    if effect["trigger"] == "use":
        cd = effect.get("cooldown_s") or 0
        return uses_per_pull(cd, r["interval"], r.get("boss"), r["defaults"]) * min(secs, r["t_pull"]) / r["t_pull"]
    if effect["trigger"] == "combat_start":
        return min(1.0, secs / r["t_pull"])
    p = proc_rate(effect, r)
    if p <= 0:
        return 0.0
    cd = effect.get("cooldown_s") or 0
    if cd >= secs:
        return min(1.0, p * secs)
    # without a lockout at least the buff's length a new proc refreshes the buff: the share of time with a proc in
    # the last `secs` seconds, at the raw rate
    raw = p / max(1e-9, 1 - p * cd)
    return 1 - math.exp(-raw * secs)


def equivalents(effect, r):
    """Model swap stats for one effect record in the encounter with rates r (from rates()). A biome effect counts
    where the encounter's zone has that biome: "in <biome> areas" only there, "doubled/tripled in <biome> areas"
    times its factor there and once elsewhere."""
    biomes = r.get("biomes") or ()
    if effect.get("zone_only") and not biomes_mod.in_biome(effect["zone_only"], biomes):
        return {}
    out = _equivalents(effect, r)
    if effect.get("zone_bonus") and biomes_mod.in_biome(effect["zone_bonus"], biomes):
        out = {k: v * (effect.get("zone_mult") or 2.0) for k, v in out.items()}
    return out


def _equivalents(effect, r):
    kind = effect["kind"]
    if kind in ("none", "summon_weapon") or effect["trigger"] in ("kill", "death", "low_health"):
        return {}
    if kind == "fear_immunity":
        return fear_immunity(effect, r)
    if kind == "stats":
        if effect["trigger"] == "equip":
            share = 1.0
            if effect.get("only_vs"):
                share = r["types"].get(effect["only_vs"], 0.0)
            elif effect.get("vs"):
                share = _type_factor(effect, r)
            return {s: v * share for s, v in effect["stats"].items()}
        up = uptime(effect, r)
        out = {s: v * up for s, v in effect["stats"].items()}
        for name, extra in (effect.get("vs_bonus") or {}).items():
            for s in out:
                out[s] += extra * up * r["types"].get(name, 0.0)
        if "Health" in out:
            out["Health"] = out.pop("Health")
        if "Fire damage taken (%)" in out:
            pct = out.pop("Fire damage taken (%)")
            out["Incoming damage (%)"] = pct * r["mag_shares"].get("Fire", 0.0)
        return out
    if effect.get("every"):
        rate = {"hit": r["hits"], "attack": r["attacks"], "struck": r["struck"]}[effect["every"]]
        if effect["trigger"] == "use":
            rate *= uptime(dict(effect, kind="stats"), r)
    elif effect["trigger"] == "equip" and effect.get("per_s"):
        rate = effect["per_s"]
    else:
        rate = proc_rate(effect, r)
    if rate <= 0:
        return {}
    if kind == "damage":
        per = effect["amount"] * _type_factor(effect, r) * min(effect.get("targets") or 1, r["n_mobs"])
        per *= 1 - (effect.get("self_share") or 0)
        school = effect.get("school") or "Physical"
        name = {"Physical": "Item physical damage per s", "Holy": "Item Holy damage per s"}.get(
            school, "Item magic damage per s")
        out = {name: per * rate}
        if effect.get("self_share"):
            out["Use healing per s"] = -effect["amount"] * effect["self_share"] * rate
        return out
    if kind == "heal":
        return {"Use healing per s": effect["amount"] * _type_factor(effect, r) * rate *
                (1.0 if effect.get("per_s") else r["defaults"]["heal_efficiency"])}
    if kind == "mana":
        if effect.get("per_cast"):
            amount = min(effect["per_cast"], r["mana_cost"]) * r["spell_casts"] * effect["seconds"]
        else:
            amount = effect["amount"] * _type_factor(effect, r)
        return {"MP5": amount * rate * 5}
    if kind == "absorb":
        school = effect.get("school") or "All"
        if school == "Physical":
            incoming, hits = r["phys_dps"], r["struck"]
        elif school == "Magic":
            incoming, hits = r["magic_dps"], r["magic_hits"]
        elif school == "All":
            incoming, hits = r["phys_dps"] + r["magic_dps"], r["struck"] + r["magic_hits"]
        else:
            share = r["mag_shares"].get(school, 0.0)
            incoming, hits = r["magic_dps"] * share, r["magic_hits"] * share
        secs = effect.get("seconds") or 0
        if effect.get("absorb_per_hit") is not None:
            per_hit = effect["absorb_per_hit"]
            per_hit = min(per_hit, r["landed_hit"]) if per_hit > 0 else per_hit
            if effect["trigger"] == "equip":
                return {"Use healing per s": per_hit * hits}
            return {"Use healing per s": per_hit * hits * uptime(effect, r)}
        # a shield takes what comes in while it lasts, up to its size
        held = min(effect["amount"], incoming * secs) if secs else effect["amount"]
        return {"Use healing per s": held * rate}
    if kind == "extra_attacks":
        if effect["trigger"] not in ("hit", "attack"):
            return {}
        per_swing = rate / max(1e-9, r["hits"])
        return {"Extra attack chance": per_swing * effect["attacks"]}
    if kind == "enemy_slow":
        share = min(1.0, (effect.get("targets") or 1) / max(1.0, r["n_mobs"]))
        up = 1 - math.exp(-rate * effect["seconds"])
        return {"Incoming damage (%)": -100 * (1 - 1 / (1 + effect["percent"] / 100)) * share * up}
    if kind == "enemy_armor":
        stacks = min(effect["stacks"], rate * effect["seconds"])
        return {"Enemy armor": -effect["amount"] * stacks}
    if kind == "threat":
        return {"Threat (%)": effect["percent"]}
    return {}


def fear_immunity(effect, r):
    """Threat that immunity to fear keeps: the feared seconds it prevents per pull, as a share of the pull, times the
    share of your threat a feared second loses. FEARED_S is the encounter's (a boss's own pulls, or a band's), and
    FEAR_PULLS the whole run's share of pulls with a fear. A long cooldown is ready on a boss and unused on trash
    (uses_per_pull); a shorter one is used on the pulls that have a fear, so a use reaches
    min(1, PULL_INTERVAL / (cooldown x FEAR_PULLS)) of them. Inside a pull it covers the fears that fall in its
    duration, min(1, duration / pull length) of them. An equip effect prevents its share of the fears (all, when it
    names none). A use or equip effect only."""
    feared, share = r.get("feared_s") or 0.0, r.get("fear_pulls") or 0.0
    if feared <= 0 or share <= 0:
        return {}
    secs = effect.get("seconds") or 0.0
    if effect["trigger"] == "equip":
        prevented = feared * effect.get("share", 1.0)
    elif effect["trigger"] == "use" and effect.get("cooldown_s"):
        cd = effect["cooldown_s"]
        ready = (uses_per_pull(cd, r["interval"], r.get("boss"), r["defaults"]) if cd >= r["defaults"]["long_use_s"]
                 else min(1.0, r["interval"] / (cd * share)))
        prevented = feared * ready * min(1.0, secs / r["t_pull"])
    else:
        return {}
    return {"Threat (%)": 100 * r["defaults"]["fear_lost_share"] * prevented / r["t_pull"]} if prevented > 0 else {}


def stats_for(effects, r):
    """The summed swap stats of a list of effect records."""
    out = {}
    for e in effects or ():
        for k, v in equivalents(e, r).items():
            out[k] = out.get(k, 0.0) + v
    return {k: v for k, v in out.items() if abs(v) > 1e-9}


def describe(effect, r=None):
    """A short line for a tooltip or report: what the effect counts as, or why it counts as nothing."""
    if effect["kind"] == "none":
        return f"no fight value ({effect['reason']})"
    if effect["kind"] == "summon_weapon":
        w = effect["weapon"]
        share = min(1.0, effect["lasts_s"] / effect["cooldown_s"]) if effect["cooldown_s"] else 1.0
        return (f"summons {effect['product']} ({w['min']}-{w['max']} at {w['speed']:g}) for {share:.0%} of the time, "
                "counted as a main-hand swap while it beats your main hand")
    if r is None:
        return effect["kind"]
    eq = equivalents(effect, r)
    if not eq:
        return "no value in this fight"
    return ", ".join(f"{v:+.2f} {k}" for k, v in eq.items())
