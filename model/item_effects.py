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
- helper: a creature that fights beside you for a while, at an assumed damage per second (model/item_judgements.py)
- summon_weapon: a weapon a use effect summons, valued by model_modes as a main-hand swap for its share of time
- none: an effect with no value in a fight the model plays, with the reason (mount speed, a profession, crowd
  control the model doesn't play, a pet whose damage is unknown)

A line nothing here reads gives []: the caller lists it as unread, so coverage can be counted.

equivalents(effect, rates) turns one record into the model's swap stats ("Item Holy damage per s", "Use healing
per s", "Stamina" and the rest) for one encounter, from the rates of rates(inputs): your landed weapon hits, your
harmful spells, the swings that land on you, the pull's length and the time between pulls. Proc rates follow
model/procs.py (a cooldown after each proc). A use effect is used once per cooldown of dungeon time, spread over
the pulls (Chris's rule, 10 December 2026), except that one with a long cooldown is used on the pulls where the
whole-run rule measured on his recorded runs spends it (USE_POLICY, uses_per_pull): saving it for bosses is his
habit, not a constraint (19 December).

DEFAULTS gives the rate a proc uses when its tooltip states none; each entry says its source or that it is a
judgement. A use effect that summons or creates something is valued as the product in model/item_products.py.
"""
import math
from pathlib import Path
import re

from model.ability_formulas import FLAT_REDUCTION_CAP, enemy_crit, physical_share
from model import biomes as biomes_mod
from model import conditions
from model.effect_text import NUM, SCHOOL, outcomes, stat_targets, value_range
from model.tooltip_numbers import number as _n
from model.tooltip_numbers import seconds as _seconds
from model import item_effect_rules as rules
from model import item_effect_values
from model import item_judgements
from model import paladin_mods
from model import set_procs
from model.guardians import GUARDIANS, summon_damage, summons_per_pull
from model.item_products import PRODUCTS
from model.procs import RECKONING_LOCKOUT, Proc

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
# "Effect and duration are doubled in Forest and Grassland areas" (Golden Banana): the biome lengthens the buff too.
DURATION_BONUS = re.compile(r"\bEffect and duration are (?:doubled|tripled|quadrupled) in ")
BIOME_MULT = {"doubled": 2.0, "tripled": 3.0, "quadrupled": 4.0}
VS_TYPE = re.compile(r"\.?\s*(?:This (?:spell damage increase|effect) (?:is|deals) |Deals |Restores "
                     r")?(?:(\d+) times as "
                     r"much(?: damage)?(?: to| if attacking an?)|doubled against) ([\w ,'-]+?)(?: "
                     r"enemies| enemy| units)?"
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
    (re.compile(r"(?:Calls forth (?!Anathema|Benediction)|Summons|raise a Skeleton|tracking hound)", re.I),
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


def _effect_trigger(t):
    """Separate the item label and trigger from the effect text."""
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
    return t, pieces, kind_label, trig, chance, rest


def _struck_chance(trig, chance, chance_wh, outs):
    """Chance per incoming hit for effects triggered by spells or by any hit."""
    if trig == "struck_spell":
        trig = "struck"
        chance = (chance or 0) * 0.15   # judgement: about one in seven hits on you is a spell (PHYS_SHARE 0.876)
    if trig == "struck" and outs[0]["kind"] == "damage" and chance is None and not chance_wh:
        chance = 1.0                    # "When struck in combat inflicts N damage to the attacker": every hit
    return trig, chance


def parse(text):
    """Effect records for one tooltip line (see the module docstring), or [] when nothing here reads it."""
    m = re.match(r"^Enchanted: (?:Enchant Weapon - )?(.+?)\.?$", text.strip())
    if m and m.group(1) in ENCHANT_EFFECTS:
        return [dict(_base(text, e["trigger"]), **e) for e in ENCHANT_EFFECTS[m.group(1)]]
    t = re.sub(r"\s*Allows the acquisition of Scourgestones on behalf of the Argent Dawn\.?", "", text.strip())
    t, cooldown, chance_wh, ppm_wh = _rate_tails(t)
    longer = DURATION_BONUS.search(t)
    t, zone, zone_mult, vs = _zone_and_types(t)
    t, pieces, kind_label, trig, chance, rest = _effect_trigger(t)
    if trig == "use" and SUMMONS.match(rest):
        return _summon(text, rest, cooldown, vs)
    guardian = GUARDIAN_LINE.match(rest)
    if trig in PROC_TRIGGERS and guardian and guardian.group(1) in GUARDIANS:
        return [_record(text, trig, dict(kind="guardian", product=guardian.group(1)), cooldown, chance, chance_wh,
                        ppm_wh, {})]
    judged = item_judgements.read(rest) if trig in ("equip", "use") else None
    if judged:
        outs = judged
    elif trig == "equip":
        outs = paladin_mods.read(rest) or _passive(rest)
    elif trig == "use":
        outs = _use(rest) or outcomes(rest)
    else:
        outs = outcomes(rest)
    if not outs:
        reason = next((why for rx, why in NO_VALUE if rx.search(t)), None) or rules.no_value(t)
        return [dict(_base(text, trig or "equip", kind="none", reason=reason), cooldown_s=cooldown)] if reason else []
    trig, chance = _struck_chance(trig, chance, chance_wh, outs)
    extra = dict(vs=vs, zone_bonus=zone, zone_mult=zone_mult, zone_longer=bool(zone and longer), pieces=pieces,
                 set=kind_label == "Set")
    records = [_record(text, trig, o, cooldown, chance, chance_wh, ppm_wh, extra) for o in outs]
    return [set_procs.fill(t, e) for e in records] if kind_label == "Set" else records


def _rate_tails(t):
    """Take Wowhead's rate and cooldown text off a line: (rest, cooldown seconds, chance, procs per minute)."""
    cooldown, chance_wh, ppm_wh = 0.0, None, None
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
    return t.strip().rstrip("."), cooldown, chance_wh, ppm_wh


def _zone_and_types(t):
    """Take a biome bonus and an enemy type multiplier off a line: (rest, biome, its multiple, {type: multiplier})."""
    zone, zone_mult = None, None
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
    return t, zone, zone_mult, vs


def _record(text, trig, o, cooldown, chance, chance_wh, ppm_wh, extra):
    """One effect record with its rate and where the rate came from; extra's empty fields are left out."""
    own, own_cd = o.pop("chance", None), o.pop("cooldown_s", None)  # item_effect_rules: its own trigger etc.
    rec = _base(text, o.pop("trigger", trig), **{k: v for k, v in o.items() if k != "seconds"})
    rec["seconds"] = o.get("seconds", 0.0)
    rec["cooldown_s"] = own_cd or cooldown
    rec["chance"] = own if own is not None else chance if chance is not None else chance_wh
    if own is not None or chance is not None:
        rec["rate_source"] = "tooltip"
    elif chance_wh is not None or ppm_wh is not None:
        rec["rate_source"] = "wowhead"
        if chance_wh is None:
            rec["ppm"] = ppm_wh
    rec.update((k, v) for k, v in extra.items() if v)
    return rec


# "Chance on hit: Calls forth an Emerald Dragon Whelp to protect you in battle for a short period of time."
GUARDIAN_LINE = re.compile(r"^Calls forth (?:an? |the )?([A-Z][\w' -]+?) to (?:protect|fight|aid)\b")
SUMMONS = re.compile(r"^(?:Summons|Creates|Conjures) (?:an? |the )?([A-Z][\w' -]+?)(?: that\b.*|\.?)$")


def _summon(text, rest, cooldown, vs):
    """A "Use: Summons a <name>" line, valued as what item_products says the summon is."""
    match = SUMMONS.match(rest)
    assert match is not None  # parse only delegates lines matching SUMMONS.
    name = match.group(1)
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
            return [dict(kind="stats", stats={"MP5": _n(m.group(1))},
                         **(dict(zone_only=m.group(3)) if m.group(3) else {}))]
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
        return [dict(kind="stats", stats={s: _n(m.group(1)) for s in stat_targets(m.group(2))})]
    m = re.match(r"^Reduces the hit chance of Bleed effects against you by " + NUM + r"%$", r)
    if m:
        return [dict(kind="bleed_resist", share=_n(m.group(1)) / 100)]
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
    return _passive_combat(r)


def _passive_combat(r):
    """Damage, mitigation and threat effects after checking character stats."""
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
    return rules.passive(r, outcomes)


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
                dict(kind="stats", stats={stat_targets(m.group(3))[0]: -_n(m.group(4))},
                     seconds=_seconds(m.group(5), m.group(6)))]
    m = re.match(r"^Reduces the Mana cost of all spells by " + NUM + r" for " + NUM + r" sec$", r)
    if m:
        return [dict(kind="mana", per_cast=_n(m.group(1)), seconds=_n(m.group(2)))]
    m = re.match(r"^Absorbs " + NUM + r"(?: to " + NUM + r")? (\w+) damage\.?\s+(?:Lasts|for) " + NUM + r" sec$",
                 r) or \
        re.match(r"^Absorbs " + NUM + r"(?: to " + NUM + r")? (\w+) damage for " + NUM + r" sec$", r) or \
        re.match(r"^absorbs " + NUM + r"(?: to " + NUM + r")? (\w+) damage for " + NUM + r" sec$", r)
    if m:
        return [dict(kind="absorb", amount=value_range(m.group(1), m.group(2)), school=m.group(3).capitalize(),
                     seconds=_n(m.group(4)))]
    m = re.match(r"^A protective mana shield surrounds the caster absorbing " + NUM + r" damage\. While the shield "
                 r"holds, increases mana regeneration by " + NUM + r" every 5 sec for " + NUM + r" min$", r)
    if m:
        return [dict(kind="absorb", amount=_n(m.group(1)), school="All", seconds=60.0, mana_shield=True)]
    return _use_bonus(r)


def _use_bonus(r):
    """Stat bonuses and damage after checking mana and absorb effects."""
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
    # Chained Essence of Eranikus (facts item.chained_essence_cloud): the tooltip's 140 Nature every 2 s for 20 s.
    # The cloud stays where it was cast. targets=4 for all ten ticks, or the enemies on you when fewer: LOG, the cloud
    # placed in recorded fights lands 39.1 hits a use on 5 or more attackers (40 counted, 311 pulls) and 16.0 on bosses
    # (16.1 counted, 204 pulls). It assumes that a tick has no limit on enemies (research/cloud_hits.py). Ticks can crit and
    # deal twice the base to Trolls (measured): the Troll share comes from config/creature_races.txt by creature ID
    # (_type_factor). The crits are not counted.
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
        stats = stat_targets(m.group(1))
        if stats:
            return [dict(kind="stats", stats={s: _n(m.group(2)) for s in stats},
                         seconds=_seconds(m.group(4), m.group(5)))]
    # "Increases all Resistances by 10 and grants Immunity to Fear for 30 sec" (Glimmering Mithril Insignia)
    m = re.match(r"^Increases (.+?) by " + NUM + r" and grants [Ii]mmunity to [Ff]ear for "
                 + NUM + r" (sec|min)\w*$", r)
    if m and stat_targets(m.group(1)):
        secs = _seconds(m.group(3), m.group(4))
        return [dict(kind="stats", stats={s: _n(m.group(2)) for s in stat_targets(m.group(1))}, seconds=secs),
                dict(kind="fear_immunity", seconds=secs)]
    m = re.match(r"^(?:Grants|Gives you) [Ii]mmunity to [Ff]ear for " + NUM + r" (sec|min)\w*$", r)
    if m:
        return [dict(kind="fear_immunity", seconds=_seconds(m.group(1), m.group(2)))]
    m = re.match(r"^Restores " + NUM + r"(?: to " + NUM + r")? (health|mana)$", r)
    if m:
        kind = "heal" if m.group(3) == "health" else "mana"
        return [dict(kind=kind, amount=value_range(m.group(1), m.group(2)))]
    return rules.use(r)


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


def _assign_rate(e, row):
    """Keep a tooltip chance ahead of observed rates and defaults."""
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
        if row.get("rate_sd") is not None:
            e["rate_sd"] = float(row["rate_sd"])     # the row's own error where its evidence is mixed
    else:
        e["rate_source"] = "default"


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
        if row and row.get("cooldown_s") and row.get("trigger") == e["trigger"] and not e.get("cooldown_s"):
            e["cooldown_s"] = float(row["cooldown_s"])
        if e.get("rate_source"):
            continue
        _assign_rate(e, row)
    return effects


def addon_rates():
    """{item id: {ppm or chance, sd}} of the known table, for ItemScores.lua."""
    out = {}
    for item_id, row in known_rates().items():
        src = str(row.get("source") or "")
        sd = RATE_SD["measured" if src.startswith("EV-") else src if src in RATE_SD else "observed"]
        sd = float(row["rate_sd"]) if row.get("rate_sd") is not None else sd
        key = "ppm" if row.get("ppm") else "chance" if row.get("chance") else None
        if key:
            out[int(item_id)] = {key: float(row[key]), "sd": sd}
    return out


def struck_cooldowns():
    """{item id: seconds} of the known table's pauses between "when struck" procs, for ItemEstimate.lua."""
    return {int(item_id): float(row["cooldown_s"]) for item_id, row in known_rates().items()
            if row.get("trigger") == "struck" and row.get("cooldown_s")}


def rate_sd(effect):
    """Relative standard error of an effect's value: judged_sd where the effect itself is an assumption
    (model/item_judgements.py), else that of a proc's rate (0 for an effect that isn't a proc)."""
    if effect.get("judged_sd"):
        return float(effect["judged_sd"])
    if effect.get("trigger") not in PROC_TRIGGERS or effect.get("kind") == "none":
        return 0.0
    if effect.get("rate_source") == "log" or effect.get("rate_sd") is not None:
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
    # The share of the swings that reach you (not missed, dodged or parried) that do damage. A "when struck" proc with a
    # chance rolls only on those: LOG, Mark of the Chosen had no proc of its own on 568 fully blocked and 562 fully
    # absorbed swings while ready, where an equal rate gives 11.8 and 11.7 (15 to 19 December), and wowsims/forever's log
    # of a Skullflame Shield wearer agrees. LOG, 202 pulls of level 45 and up of 13 to 19 December: full blocks 9.7%, full
    # absorbs 12.6% of such swings; the share is 0.76 with 5 or more enemies, 0.81 to 0.84 otherwise.
    struck_hurts=0.78,
    spell_chance=0.10,    # judgement: "chance on harmful spellcast" with no number
    attack_chance=0.05,   # judgement: "dealing damage has a chance" / "chance on melee autoattack and spellcast"
    block_chance=1.0,     # "Chance on block" with no number: every block (Krol'dok Resolve, measured 31.5 per block)
    buff_seconds=30.0,    # judgement: a buff with no duration
    # LOG, the 12 fears on Phiir of 7 Nov - 15 Dec (constants fears): your damage done per second while feared
    # against the 10 s before, weighted by fear length, fell by 0.78 (21.4 feared seconds; fears lasted 0.4 to 4.0 s,
    # 1.8 s on average). Threat follows your damage. Damage taken while feared moved in no consistent direction (lower
    # in 7 fears, higher in 4), so a fear counts no survival cost.
    fear_lost_share=0.78,
    # From this cooldown up a use is spent where USE_POLICY measured the whole-run rule spending it; shorter ones are
    # used on cooldown, spread over the pulls. 5 min: the shortest cooldown pipeline/cooldown_runs.py measured, and
    # the 14 Dec Maraudon run met a boss about every 10 min (8 bosses in 75 pulls 70 s apart).
    long_use_s=300.0,
)
# Uses per pull of a use effect with a long cooldown, by the kind of effect (use_kind) and its cooldown, in each
# profile band: (boss, 1 attacker, 2-4, 5+). LOG, pipeline/cooldown_runs.py on the 26 combat logs of 1 to 19
# December 2026: 16 dungeon visits, 369 pulls (76 boss, 51 of one attacker, 94 of 2-4, 148 of 5+). The rule spends
# a use when it is ready and what the use looks worth from what Chris can see at that second (enemies within reach
# now and how fast their health falls, boss or not) reaches a threshold fitted on the other visits; it has only
# the run so far. area: 140 Nature every 2 s for 20 s on enemies within 6 yd of the spot (Chained Essence of
# Eranikus); target: the same on the enemy you are hitting; defensive: 20% less damage taken for 20 s. Against the
# boss-only habit, the area rule dealt 2.8 times the damage at 10 min; survival gains were inside the error, and at
# 30 min the two tie (docs/parser-validation.md, "Long cooldowns over whole runs"). Linear between cooldowns, the
# end rows outside them.
USE_POLICY = {
    "area": ((300, (0.329, 0.0, 0.011, 0.297)), (600, (0.184, 0.0, 0.011, 0.196)),
             (1800, (0.158, 0.0, 0.0, 0.014))),
    "target": ((300, (0.224, 0.118, 0.202, 0.284)), (600, (0.132, 0.039, 0.128, 0.169)),
               (1800, (0.079, 0.0, 0.064, 0.068))),
    "defensive": ((300, (0.105, 0.0, 0.117, 0.230)), (600, (0.026, 0.0, 0.053, 0.155)),
                  (1800, (0.013, 0.0, 0.011, 0.074))),
}
USE_BANDS = ("boss", "1", "2-4", "5+")
# Stats whose use buff is defensive (spent when the damage taken is high); any other stat buff counts as damage on
# your target. A judgement by what the stat does.
DEFENSIVE_STATS = ("Armor", "Stamina", "Health", "Dodge", "Parry", "Block", "Defense", "Resist", "resist",
                   "damage taken")


def addon_use_policy():
    """USE_POLICY for ItemEstimate.lua: per kind, rows of {cooldown, boss, "1", "2-4", "5+"}."""
    return {kind: [dict(cooldown=cd, **dict(zip(USE_BANDS, rates))) for cd, rates in rows]
            for kind, rows in USE_POLICY.items()}


def use_kind(effect):
    """Which USE_POLICY row a use effect follows: area damage, damage or buffs on your target, or defensive."""
    kind = effect.get("kind")
    if kind == "damage":
        return "area" if (effect.get("targets") or 1) > 1 else "target"
    if kind in ("absorb", "heal", "fear_immunity", "enemy_slow"):
        return "defensive"
    if kind == "stats" and any(word in name for name in effect.get("stats") or {} for word in DEFENSIVE_STATS):
        return "defensive"
    return "target"


def use_band(boss, n_mobs, band=None):
    """The USE_POLICY band of a profile: boss, else the band its label names (ASSUMPTIONS USE_BAND), else by its
    attacker count. The label wins because n_mobs is the mean number attacking you at once: the 5+ attackers profile
    had 4.0 on 19 December 2026."""
    if boss:
        return "boss"
    if band in USE_BANDS:
        return band
    n = n_mobs or 1
    return "1" if n < 1.5 else "2-4" if n < 4.5 else "5+"


def policy_uses(cooldown, kind, band):
    """USE_POLICY's uses per pull for a cooldown, kind and band: linear between its cooldowns."""
    rows = USE_POLICY[kind]
    k = USE_BANDS.index(band)
    if cooldown <= rows[0][0]:
        return rows[0][1][k]
    for (a, x), (b, y) in zip(rows, rows[1:]):
        if cooldown <= b:
            return x[k] + (y[k] - x[k]) * (cooldown - a) / (b - a)
    return rows[-1][1][k]


def uses_per_pull(cooldown, interval, boss, defaults=None, kind="target", n_mobs=1, band=None):
    """Uses of a use effect a pull: a long cooldown (DEFAULTS long_use_s and up) follows the whole-run rule
    (policy_uses for its kind and the profile's band); a shorter one is used on cooldown, min(1, PULL_INTERVAL /
    cooldown)."""
    if not cooldown:
        return 0.0
    if cooldown >= (defaults or DEFAULTS)["long_use_s"]:
        return policy_uses(cooldown, kind, use_band(boss, n_mobs, band))
    return min(1.0, interval / cooldown)


def long_use(item, r):
    """(uses a pull, effect) of an item's use effect with a long cooldown, as the scores count it at rates r, or None
    when it has none or none is counted there. r needs interval, boss, n_mobs and use_band (rates)."""
    use = item.get("use_effect") or {}
    # fpl_export keeps plain healing and mana uses apart from the effect records (model_modes.use_effect_stats).
    plain = dict(kind="heal" if use.get("heal") else "mana", trigger="use", cooldown_s=use.get("cooldown_s"))
    effects: list[dict] = [*(item.get("effects") or ()), plain]
    found = []
    for effect in effects:
        if (effect["trigger"] == "use" and effect["kind"] not in ("none", "summon_weapon")
                and (effect.get("cooldown_s") or 0) >= DEFAULTS["long_use_s"]):
            uses = uses_per_pull(effect["cooldown_s"], r["interval"], r.get("boss"), kind=use_kind(effect),
                                 n_mobs=r.get("n_mobs"), band=r.get("use_band"))
            if uses > 0:
                found.append((uses, effect))
    return max(found, key=lambda pair: pair[0], default=None)


# Seal of Fury hits that roll weapon procs, per landed white swing. LOG, 14 December (Maraudon): 1,630 Seal of Fury
# hits beside 1,929 landed white swings (0.85). The same log's 756 Fiery Weapon procs make 19.0% of 3,986 rolls
# counting the seal's hits (6.0 a minute at the 1.9 s sword worn in 6 of its 8 boss records, the 6 that
# wowsims/forever measured, EV-0130) and 32.1% of 2,356 without them (10.1 a minute): the seal's hits roll.
SEAL_ROLLS = 0.85


# Landed enemy swings that a shield blocks, as the averaged model takes them. LOG: 0.34 of 13,030 at level 48 and above.
BLOCK_SHARE = 0.3


def reckoning_attacks(c, f, t, struck):
    """Extra attacks a second from Reckoning when `struck` enemy swings reach you a second. A block brings one at the
    tooltip's chance and then none from blocks for RECKONING_LOCKOUT seconds; a critical hit taken brings one at its own
    chance. LOG, 240 minutes at level 48 and above (9 to 22 December): 9.0 a minute, where the logged blocks (18.4) and
    crits (2.0) give 8.2."""
    blocks = struck * BLOCK_SHARE * (t.get("RECK_BLOCK") or 0.0)
    crit = enemy_crit(c.get("DEF") or 0, f.get("MOB_LVL") or 0, c.get("LEVEL") or 1) / 100
    return blocks / (1 + blocks * RECKONING_LOCKOUT) + struck * crit * (t.get("RECK_CRIT") or 0.0)


def _attack_rates(c, a, extra=0.0):
    """(landing hits a second, harmful spells a second, white swings a second, landing share, weapon speed) from
    the CHAR and ASSUMPTIONS inputs. extra is Reckoning's attacks a second: each is a white swing with its own seal hit."""
    speed = c.get("SPEED") or 2.0
    landing = max(0.0, 1 - ((a.get("OWN_MISS") or 0) + (a.get("MOB_DODGE") or 0) + (a.get("MOB_PARRY") or 0)) / 100)
    white = (a.get("MELEE_ACTIVE") or 0.87) / speed + extra
    strike = 0.0 if c.get("UNARMED") else 1 / (a.get("HSTRIKE_CD_TRUE") or 10.0)
    hits = (white * (1 + SEAL_ROLLS) + strike) * landing
    # Harmful spells you cast: Judgement on cooldown and Consecration at its measured uptime (8 s per cast).
    spells = 1 / (a.get("JUDGE_CD_TRUE") or 8.0) + (a.get("CONS_UPTIME") or 0.46) / 8
    return hits, spells, white, landing, speed


def _struck_rates(c, f):
    """(enemy swings that strike you a second, their size before armor and landed, magic damage a second, magic hits
    a second) from the CHAR and FIGHT inputs."""
    # struck: enemy swings that reach you per second, less misses, dodges and parries (a swing from behind can only
    # miss). Blocks and crits count, full blocks and full absorbs included: proc_rate leaves those out for a proc
    # (DEFAULTS["struck_hurts"]).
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
    return struck, raw, landed_hit, magic_dps, magic_hits


def rates(inputs, defaults=None):
    """The event rates the effects of one encounter's inputs (CHAR, FIGHT, TALENTS, ASSUMPTIONS) roll on."""
    c, f, a = inputs.get("CHAR") or {}, inputs.get("FIGHT") or {}, inputs.get("ASSUMPTIONS") or {}
    d = {**DEFAULTS, **(defaults or {})}
    struck, raw_hit, landed_hit, magic_dps, magic_hits = _struck_rates(c, f)
    extra = reckoning_attacks(c, f, inputs.get("TALENTS") or {}, struck)
    hits, spells, white, landing, speed = _attack_rates(c, a, extra)
    return dict(hits=hits, spells=spells, attacks=hits + spells, struck=struck, blocks=struck * BLOCK_SHARE,
                swings=white * landing, weapon_speed=c.get("W_SPEED") or speed,
                magic_hits=magic_hits, raw_hit=raw_hit, landed_hit=landed_hit, phys_dps=struck * landed_hit, magic_dps=magic_dps,
                t_pull=a.get("T_PULL") or 37.0, interval=a.get("PULL_INTERVAL") or 92.0,
                n_mobs=f.get("N_MOBS") or 1, types=a.get("TYPE_SHARES") or {},
                **({"races": a["RACE_SHARES"]} if a.get("RACE_SHARES") else {}), mag_shares={
                    s: f.get("MAG_" + s.upper()) or 0.0 for s in ("Fire", "Nature", "Frost", "Shadow", "Arcane")},
                mana_cost=sum((a.get(k) or 0) for k in ("COST_J", "COST_CONS", "COST_HSHIELD")) / 3 or 100.0,
                spell_casts=spells + 1 / 10.0, max_health=c.get("HP") or 0.0, char=c,
                ability_mods=paladin_mods.table(), ability_mod_errors=paladin_mods.errors(),
                feared_s=f.get("FEARED_S") or 0.0, fear_pulls=f.get("FEAR_PULLS") or 0.0, boss=bool(a.get("BOSS_PROFILE")),
                use_band=a.get("USE_BAND") or "",
                biomes=biomes_mod.biomes_of(a.get("ZONE")), defaults=d,
                mob_level=f.get("MOB_LVL"), mob_armor=f.get("MOB_ARMOR"))


def _type_factor(effect, r):
    """Average multiplier from "N times as much against <type>", over the encounter's creature types and the races
    item lines name (Trolls, by creature ID: pipeline/creature_races.py)."""
    vs = effect.get("vs") or {}
    types = {**r["types"], **(r.get("races") or {})}
    return 1 + sum((mult - 1) * types.get(name, 0.0) for name, mult in vs.items())


def _only_share(effect, r):
    """The share of the encounter's enemies of the one creature type the effect needs; 1 when it names none."""
    return r["types"].get(effect["only_vs"], 0.0) if effect.get("only_vs") else 1.0


def proc_rate(effect, r):
    """Procs a second for a triggered effect; uses a second for a use effect."""
    trig = effect["trigger"]
    d = r["defaults"]
    if trig == "use":
        cd = effect.get("cooldown_s") or 0
        return uses_per_pull(cd, r["interval"], r.get("boss"), d, use_kind(effect), r.get("n_mobs"),
                             r.get("use_band")) / r["t_pull"]
    if trig == "combat_start":
        return 1 / r["t_pull"]
    if trig in ("kill", "death", "low_health"):
        return 0.0
    if trig == "equip":
        return 0.0
    if effect.get("swing_ppm"):
        return set_procs.swing_and_cast_rate(effect, r, combat_seconds(effect.get("cooldown_s") or 0.0, r))
    opportunity = {"hit": r["hits"], "attack": r["attacks"], "spell": r["spells"], "struck": r["struck"],
                   "block": r["blocks"]}[trig]
    if effect.get("every") or (effect.get("chance") is None and effect.get("ppm") is None and effect.get("kind") ==
                                "damage" and trig == "struck"):
        return opportunity
    chance, ppm = effect.get("chance"), effect.get("ppm")
    if trig == "struck" and chance != 1:
        opportunity *= d.get("struck_hurts", 1.0)
    if chance is None and ppm is None:
        if trig == "hit":
            ppm = d["hit_ppm"]
        else:
            chance = d[{"attack": "attack_chance", "spell": "spell_chance", "struck": "struck_chance",
                        "block": "block_chance"}[trig]]
    proc = Proc(frozenset([trig]), chance=chance if ppm is None else None, ppm=ppm,
                cooldown=combat_seconds(effect.get("cooldown_s") or 0, r))
    return proc.rate({trig: opportunity}, r["weapon_speed"])


def combat_seconds(seconds, r):
    """How many of the `seconds` after a moment in combat are combat too, on average. A proc's buff and its cooldown keep
    running while you walk to the next pull. Pulls of t_pull s and the pauses between them (interval less t_pull) count as
    varying in length by chance (exponentially), as recorded ones roughly do."""
    pull, pause = r.get("t_pull") or 0.0, (r.get("interval") or 0.0) - (r.get("t_pull") or 0.0)
    if pull <= 0 or pause <= 0:
        return seconds
    share = pull / (pull + pause)
    memory = share * pause              # seconds for which the present pull still counts
    return share * seconds + (1 - share) * memory * (1 - math.exp(-seconds / memory))


def uptime(effect, r):
    """Share of combat time a buff with a duration is up."""
    secs = effect.get("seconds") or r["defaults"]["buff_seconds"]
    if effect["trigger"] == "use":
        cd = effect.get("cooldown_s") or 0
        uses = uses_per_pull(cd, r["interval"], r.get("boss"), r["defaults"], use_kind(effect), r.get("n_mobs"),
                             r.get("use_band"))
        return uses * min(secs, r["t_pull"]) / r["t_pull"]
    if effect["trigger"] == "combat_start":
        return min(1.0, secs / r["t_pull"])
    p = proc_rate(effect, r)
    if p <= 0:
        return 0.0
    cd = effect.get("cooldown_s") or 0
    fought = combat_seconds(secs, r)
    if cd >= secs:
        return min(1.0, p * fought)
    # without a lockout at least the buff's length a new proc refreshes the buff: the share of time with a proc in
    # the last `secs` seconds, at the raw rate
    raw = p / max(1e-9, 1 - p * combat_seconds(cd, r))
    return 1 - math.exp(-raw * fought)


def equivalents(effect, r):
    """Model swap stats for one effect record in the encounter with rates r (from rates()). A biome effect counts
    where the encounter's zone has that biome: "in <biome> areas" only there, "doubled/tripled in <biome> areas"
    times its factor there and once elsewhere; zone_longer multiplies the buff's duration as well. A record with a
    condition ("while affected by a Bleed") counts at the share of pull time under it in the encounter's band
    (model/conditions.py)."""
    biomes = r.get("biomes") or ()
    if effect.get("zone_only") and not biomes_mod.in_biome(effect["zone_only"], biomes):
        return {}
    mult = 1.0
    if effect.get("zone_bonus") and biomes_mod.in_biome(effect["zone_bonus"], biomes):
        mult = effect.get("zone_mult") or 2.0
        if effect.get("zone_longer"):
            effect = {**effect, "seconds": effect["seconds"] * mult}
    out = {k: v * mult for k, v in _equivalents(rules.in_points(effect, r), r).items()}
    if effect.get("condition"):
        share = conditions.share(effect["condition"], r)
        out = {k: v * share for k, v in out.items() if share}
    return out


def _equivalents(effect, r):
    kind = effect["kind"]
    if kind in ("none", "summon_weapon") or effect["trigger"] in ("kill", "death", "low_health"):
        return {}
    if kind == "bleed_resist":
        # Bloodclot Band tooltip. Assume preventing an application saves its share of recorded tick damage.
        return {"Absorb per s": effect["share"] * conditions.bleed_dps(r)}
    if kind == "fear_immunity":
        return fear_immunity(effect, r)
    if kind == "stats":
        return _stat_equivalents(effect, r)
    rate = _event_rate(effect, r)
    if kind in _RATED:
        return _RATED[kind](effect, r, rate) if rate > 0 else {}
    if rate <= 0 and effect["trigger"] != "equip":
        return {}
    # An "Equip:" line works all the time and happens at no rate: item_effect_values decides what it is worth.
    return item_effect_values.equivalents(effect, r, proc_rate, uptime)


def _stat_equivalents(effect, r):
    """Stats on equip (scaled by the share of enemies it counts against) or for the effect's uptime."""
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


def _event_rate(effect, r):
    """Times per second the effect happens: per hit, attack or strike taken, a fixed rate, or its proc rate."""
    if effect.get("every"):
        rate = {"hit": r["hits"], "attack": r["attacks"], "struck": r["struck"]}[effect["every"]]
        if effect["trigger"] == "use":
            rate *= uptime(dict(effect, kind="stats"), r)
        return rate
    if effect["trigger"] == "equip" and effect.get("per_s"):
        return effect["per_s"]
    if effect.get("per_kill"):
        return min(r["n_mobs"] / r["t_pull"], 1 / max(1e-9, effect.get("cooldown_s") or 0))
    return proc_rate(effect, r)


def _damage(effect, r, rate):
    """Item damage per second by school, less any share the effect deals to you."""
    per = effect["amount"] * _type_factor(effect, r) * min(effect.get("targets") or 1, r["n_mobs"])
    per *= 1 - (effect.get("self_share") or 0)
    school = effect.get("school") or "Physical"
    if effect["trigger"] == "block" and school == "Physical" and r["blocks"]:
        # Physical damage at a block passes the enemy's armor, as a shield spike's does: the Girdle of Extracted
        # Answers ("Deals 20 to 30") did 25.0 on average over 779 hits in Sunken Temple on 18 December, one with every
        # Mithril Shield Spike hit (778, 17.9 on average).
        return {"Shield spike damage": per * rate / r["blocks"]}
    name = {"Physical": "Item physical damage per s", "Holy": "Item Holy damage per s"}.get(
        school, "Item magic damage per s")
    out = {name: per * rate}
    if effect.get("self_share"):
        # Damage the effect deals to you counts as an absorb with its sign turned: both change the damage that
        # reaches you whatever your health is.
        out["Absorb per s"] = -effect["amount"] * effect["self_share"] * rate
    return out


def _heal(effect, r, rate):
    """Healing per second, gross: the simulator applies it to missing health, so the share that full health can't
    take is lost there (gear_trials.ITEM_RATES)."""
    if effect.get("needs_corpse") and r.get("boss"):
        return {}
    channel = "Use healing per s" if effect.get("per_s") else "Proc healing per s"
    return {channel: effect["amount"] * _type_factor(effect, r) * _only_share(effect, r) * rate}


def _mana(effect, r, rate):
    """Mana returned, as MP5."""
    if effect.get("per_cast"):
        amount = min(effect["per_cast"], r["mana_cost"]) * r["spell_casts"] * effect["seconds"]
    else:
        amount = effect["amount"] * _type_factor(effect, r) * _only_share(effect, r)
    return {"MP5": amount * rate * 5}


def _absorb(effect, r, rate):
    """Damage absorbed per second: per hit, or a shield's size up to what comes in while it lasts."""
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
        if effect.get("before_armor"):
            # Off the hit before armor, at most half of it, so armor also shrinks what it saves.
            off = min(per_hit, FLAT_REDUCTION_CAP * r["raw_hit"])
            share = r["landed_hit"] / r["raw_hit"] if r["raw_hit"] else 0.0
            magic = hits - r["struck"]
            return {"Absorb per s": off * (share * r["struck"] + magic) * uptime(effect, r)}
        per_hit = min(per_hit, r["landed_hit"]) if per_hit > 0 else per_hit
        if effect["trigger"] == "equip":
            return {"Absorb per s": per_hit * hits}
        return {"Absorb per s": per_hit * hits * uptime(effect, r)}
    # a shield takes what comes in while it lasts, up to its size
    held = min(effect["amount"], incoming * secs) if secs else effect["amount"]
    return {"Absorb per s": held * rate}


def _extra_attacks(effect, r, rate):
    """Extra attacks per swing, for effects on hit or attack."""
    if effect["trigger"] not in ("hit", "attack"):
        return {}
    per_swing = rate / max(1e-9, r["hits"])
    return {"Extra attack chance": per_swing * effect["attacks"]}


def _enemy_slow(effect, r, rate):
    """Incoming damage removed by slowing enemies' attacks."""
    share = min(1.0, (effect.get("targets") or 1) / max(1.0, r["n_mobs"]))
    up = 1 - math.exp(-rate * effect["seconds"])
    return {"Incoming damage (%)": -100 * (1 - 1 / (1 + effect["percent"] / 100)) * share * up}


def _enemy_armor(effect, r, rate):
    """Enemy armor removed at the mean stack count."""
    stacks = min(effect["stacks"], rate * effect["seconds"])
    return {"Enemy armor": -effect["amount"] * stacks}


def _threat(effect, r, rate):
    """Threat percent, against the enemy types it names."""
    share = r["types"].get(effect["only_vs"], 0.0) if effect.get("only_vs") else 1.0
    return {"Threat (%)": effect["percent"] * share}


def _guardian(effect, r, rate):
    """A summoned guardian's damage per second of pull, with no threat of yours (model/guardians.py): the summons a
    pull gets with the cooldown ready as it opens, each at the logged damage of a full summon against the profile's
    enemy level and armor and at the share of its time inside the pull. `rate` (procs a second over a long fight) is
    not used: a pull is shorter than a cooldown and a wait."""
    g = GUARDIANS[effect["product"]]
    chance = effect.get("chance")
    if chance is None:
        chance = (effect.get("ppm") or r["defaults"]["hit_ppm"]) * r["weapon_speed"] / 60
    opportunity = {"hit": r["hits"], "attack": r["attacks"], "spell": r["spells"], "struck": r["struck"],
                   "block": r["blocks"]}[effect["trigger"]]
    per_pull = summons_per_pull(g, opportunity * min(1.0, chance), effect.get("cooldown_s") or 0.0, r["t_pull"])
    damage = summon_damage(g, r.get("mob_level") or g.level, r.get("mob_armor") or 0.0)
    return {"Guardian damage per s": per_pull * damage / r["t_pull"]}


_RATED = dict(damage=_damage, heal=_heal, mana=_mana, absorb=_absorb, extra_attacks=_extra_attacks,
              enemy_slow=_enemy_slow, enemy_armor=_enemy_armor, threat=_threat, guardian=_guardian)


def fear_immunity(effect, r):
    """Threat that immunity to fear keeps: the feared seconds it prevents per pull, as a share of the pull, times the
    share of your threat a feared second loses. FEARED_S is the encounter's (a boss's own pulls, or a band's), and
    FEAR_PULLS the whole run's share of pulls with a fear. A long cooldown follows the whole-run rule for defensive
    uses (uses_per_pull); a shorter one is used on the pulls that have a fear, so a use reaches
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
        ready = (uses_per_pull(cd, r["interval"], r.get("boss"), r["defaults"], "defensive", r.get("n_mobs"),
                               r.get("use_band"))
                 if cd >= r["defaults"]["long_use_s"]
                 else min(1.0, r["interval"] / (cd * share)))
        prevented = feared * ready * min(1.0, secs / r["t_pull"]) * effect.get("share", 1.0)
    else:
        return {}
    return {"Threat (%)": 100 * r["defaults"]["fear_lost_share"] * prevented / r["t_pull"]} if prevented > 0 else {}


def stats_for(effects, r):
    """The summed swap stats of a list of effect records."""
    out: dict[str, float] = {}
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
