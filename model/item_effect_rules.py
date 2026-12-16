"""More ways to read item effect lines, for the phrasings model/item_effects.py's own rules leave unread.

item_effects.parse() falls back on these when its own rules read nothing: outcomes() for the part of a proc or use
line after its trigger, passive() for an "Equip:" or "Set:" line, use() for a "Use:" line, and NO_VALUE for lines
with no value in a fight the model plays. model/item_effect_values.py values the kinds below. They return the same plain dict records as item_effects (kinds stats,
damage, heal, mana, absorb, extra_attacks, enemy_slow, enemy_armor, threat), plus:

- enemy_ap: attack power taken off the enemies an effect lands on, valued by equivalents() as the share of their
  melee damage it removes (14 attack power is 1 damage per second of an enemy's swing, the game's rule for melee)
- enemy_stun: an enemy that can't attack for a while, valued as the share of the enemies' melee damage it stops;
  nothing on a boss profile (bosses are immune to stuns)
- attack_speed: faster melee swings for a while, valued as the same share of extra swings ("Extra attack chance")
- mana_cost: a percent off your spells' mana cost, valued as MP5 at the encounter's casts and costs
- school_taken: more damage taken from one school, valued through that school's share of the damage you take
- melee_immune: no melee damage taken for a while, valued as the melee share of your damage taken it removes
- stats with "condition": stats that hold only while a bleed or stun is on you, counted by item_effects at the share
  of pull time under it (model/conditions.py)
- stat_pct: a percent of your Strength, Agility, Stamina, Intellect, Spirit or Armor, turned into that many points by
  in_points()
- spell_taken: more spell damage taken by the target for a while, valued as threat: your spell damage's share of your
  threat (SPELL_THREAT_SHARE) on the target's share of the pull at the debuff's uptime
- enemy_silence: an enemy that can't cast for a while, valued as the share of the enemies' spell damage it stops;
  nothing on a boss profile
- enemy_disarm: an enemy without its weapon for a while, valued as DISARM_CUT of its melee damage on the share of
  enemies that wield weapons (Humanoids; half when the pull's creature types are hidden); nothing on a boss profile

A record with beyond_tokens adds to stats the item's stat tokens already hold (the game folds an equip line's base
amount into the item's stats), so fpl_items keeps those tokens. A record may carry "trigger" and "chance" of its own,
for an "Equip:" line whose trigger is written before or after its effect ("5% chance of dealing 30 to 50 Fire damage on
a successful melee attack"); parse() takes those over the line's.

The lines were collected by running every effect line of every wearable item in Forever's client data
(config/items/forever_items.json.gz) through item_effects.parse; pipeline/effect_coverage.py --catalog lists what is
still unread.
"""
import re

from item_effect_values import AP_PER_DPS, STAT_KEYS

NUM = r"(\d[\d,]*(?:\.\d+)?)"
SCHOOL = r"(Physical|Holy|Fire|Nature|Frost|Shadow|Arcane|Holyfire|Holystorm)"
SPAN = r"(?: to " + NUM + r")?"
RESISTANCES = ("Fire resistance", "Nature resistance", "Frost resistance", "Shadow resistance", "Arcane resistance")
# Model stat names for the words of stat lists ("13 Defense, 300 Armor, 30 Attack Power").
STAT_NAMES = {"strength": "Strength", "agility": "Agility", "stamina": "Stamina", "intellect": "Intellect",
              "spirit": "Spirit", "armor": "Armor", "attack power": "Attack power", "defense": "Defense",
              "defense skill": "Defense", "block value": "Block value", "spell damage": "Spell power",
              "spell power": "Spell power"}
CLASS_WORDS = ("Ghost Wolf", "Sprint", "Mana Shield", "Searing Pain", "Mind Blast", "Shock", "Psychic Scream",
               "Intercept", "Concussive Shot", "Blink", "Gouge", "Multi-Shot", "Flash Heal", "pet", "pets",
               "Bear", "Cat", "Travel Form", "Moonkin", "Stealth", "stealth", "Totem", "Totems", "Frostbolt",
               "Fireball", "Arcane Missiles", "Arcane Explosion", "Shadow Bolt", "Corruption", "Immolate",
               "Rejuvenation", "Healing Touch", "Regrowth", "Moonfire", "Starfire", "Wrath", "Lightning Bolt",
               "Chain Lightning", "Chain Heal", "Healing Wave", "Lesser Healing Wave", "Renew", "Prayer of Healing",
               "Power Word: Shield", "Power Word: Fortitude", "Smite", "Holy Nova", "Mind Flay", "Shadow Word: Pain",
               "Backstab", "Sinister Strike", "Eviscerate", "Rupture", "Kidney Shot", "Vanish", "Evasion", "Feint",
               "Ambush", "Garrote", "Sap", "Poisons", "Aimed Shot", "Arcane Shot", "Serpent Sting", "Hunter's Mark",
               "Aspect", "Trap", "Traps", "Feign Death", "Raptor Strike", "Mongoose Bite", "Wing Clip",
               "Heroic Strike", "Rend", "Cleave", "Whirlwind", "Slam", "Execute", "Shield Slam", "Revenge",
               "Sunder Armor", "Taunt", "Bloodthirst", "Mortal Strike", "Overpower", "Battle Shout",
               "Demoralizing Shout", "Berserker Rage", "Hamstring", "Shield Wall", "Last Stand", "Polymorph",
               "Frost Nova", "Fire Blast", "Scorch", "Flamestrike", "Blizzard", "Cone of Cold", "Evocation",
               "Counterspell", "Drain Life", "Drain Soul", "Life Tap", "Curse", "Curses", "Imp", "Voidwalker",
               "Succubus", "Felhunter", "Healthstone", "Soulstone", "Banish", "Hellfire", "Rain of Fire",
               "Windfury", "Rockbiter", "Flametongue", "Frostbrand", "Purge", "Stormstrike", "Reincarnation",
               "Innervate", "Barkskin", "Entangling Roots", "Hurricane", "Swipe", "Maul", "Claw", "Rake", "Shred",
               "Ferocious Bite", "Tiger's Fury", "Dash", "Prowl", "Faerie Fire", "Thorns", "Insect Swarm",
               "Tranquility", "Rebirth", "Thunder Clap", "Mocking Blow", "Piercing Howl", "Intimidating Shout",
               "Disengage", "Volley", "Scatter Shot", "Shadowform", "Inner Fire", "Fade", "Mana Burn",
               "Lightning Shield", "Earth Shield", "Water Shield", "Bloodrage", "Shield Bash", "Pummel", "Kick",
               "Cheap Shot", "Blade Flurry", "Adrenaline Rush", "Riposte", "Expose Armor", "Slice and Dice",
               "Hemorrhage", "Conflagrate", "Shadowburn", "Death Coil", "Howl of Terror", "Pyroblast",
               "Ice Barrier", "Ice Block", "Mage Armor", "Frost Armor", "Ice Armor", "Demon Armor", "Demon Skin",
               "Rip", "Pounce", "Ravage", "Revive Pet", "Destruction spells", "Energy", "combo point",
               "Combo Point", "Shapeshift", "Riptide", "Ritual of Summoning", "Drain Mana", "Fear Ward",
               "Feral Combat", "Earth Shock", "Frost Shock", "Flame Shock", "Holy Fire", "Greater Heal",
               "Lesser Heal", "Heal spell", "Mend Pet", "Steady Shot", "Arcane Intellect", "Frost Ward",
               "Fire Ward", "Shadow Ward", "Dire Bear", "Mark of the Wild", "Gift of the Wild", "Starshards",
               "Desperate Prayer", "Elune's Grace", "Feedback", "Hex of Weakness", "Touch of Weakness",
               "Mind Control", "Mind Soothe", "Psychic", "Shackle", "Rogue", "Druid", "Hunter", "Mage",
               "Priest", "Shaman", "Warlock", "Warrior", "Arcane Power", "Presence of Mind", "Combustion",
               "Cold Snap", "Conjure", "Nature's Swiftness", "Elemental Mastery", "Searing Totem", "Sentry",
               "Rapid Fire", "Rapid Shot", "Kill Shot", "Shoot", "Fire Nova", "Healing Stream", "Mana Spring",
               "Tremor", "Grounding", "Stoneskin", "Strength of Earth", "Magma", "Seed", "Siphon", "Amplify Curse",
               "Shadow Mend", "Lacerate", "Mangle", "Savage Roar", "Fel Armor", "Quick Shots", "Improved Hawk",
               "Hawk", "Monkey", "Cheetah", "Pack", "Beast", "Shadow Weaving", "Challenging Shout", "Penance",
               "Prayer of Mending", "Shadow Word: Death", "Lightning Mastery", "Swiftmend", "Challenging Roar",
               "Nature's Grasp", "Shifting Power", "Blind", "finishing moves", "Maelstrom Weapon", "Primal Bite",
               "Rumination", "totem", "totems", "totem spells", "Shadow Bolts", "Arcane Shots", "ranged critical hits",
               "Life Tap", "Siphon Life", "Curse of Agony", "Clearcasting", "shapeshifting", "Well Fed")
# Spell names common words share (Shock, Heal, Wrath): counted only after "your", "of", "cast" and the like.
GENERIC_WORDS = {"Shock", "Wrath", "Smite", "Fade", "Cat", "Bear", "Pack", "Beast", "Hawk", "Monkey", "Trap", "Traps",
                 "Seed", "Kick", "Rip", "Claw", "Rake", "Maul", "Swipe", "Slam", "Sap", "Imp", "Curse", "Curses",
                 "Poisons", "Execute", "Taunt", "Cleave", "Rend", "Dash", "Prowl", "Thorns", "Purge", "Feedback",
                 "Blind", "Energy", "pet", "pets", "Stealth", "stealth", "Shoot", "Sentry", "Siphon", "Psychic",
                 "Aspect", "totem", "totems", "Shapeshift", "Hunter", "Mage", "Priest", "Shaman", "Warlock",
                 "Warrior", "Rogue", "Druid"}
CLASS_RX = re.compile(r"\b(?:your|of|by|the|when you cast|casting|cast|Causes|Increases|Increased|Reduces|"
                      r"Improves) (?:[\w' ]+ )?(?:" + "|".join(re.escape(w) for w in CLASS_WORDS) + r")\b(?! damage)|"
                      r"\b(?:" + "|".join(re.escape(w) for w in CLASS_WORDS if w not in GENERIC_WORDS) +
                      r")\b(?! damage)|\b\d+ [Ee]nergy\b|\byour energy\b|\benergy cost|\b(?:pets?|Rage|Cat Form|Bear Form|Travel Form|Moonkin Form|Rogue|"
                      r"Druid|Hunter|Mage's|Priest|Shaman|Warlock|Warrior)\b")
# Paladin abilities a line changes that the gear model has no channel for (the rotation and event simulators play
# them, but no swap stat carries a change to them).
PALADIN_RX = re.compile(r"\b(?:Hammer of Justice|Seal spells|Seal of the Crusader|Judgement of the Crusader|"
                        r"Judgement|Flash of Light|Holy Light|Holy Shock|Repentance|Cleanse|Purify|Seal of|"
                        r"Lay on Hands|Divine|Blessings?|Consecration|Exorcism|Hammer of Wrath|Righteous|Aura|"
                        r"Turn Undead|Forbearance|Judgements)\b")

NO_VALUE = (
    (re.compile(r"in the Battle Ring and The Maul", re.I), "only in Dire Maul's arena"),
    (re.compile(r"duration of all Blessings", re.I), "Blessings already last longer than a pull; recast time only"),
    (re.compile(r"(?:Your Flash of Light and Holy Light spells|Your casts of Greater Heal, Healing Touch, Healing Wave, "
                r"or Holy Light)", re.I),
     "procs from Flash of Light or Holy Light, which your simulated pulls don't cast"),
    (re.compile(r"\byour (?:Arcane|Fire|Frost|Shadow|Nature) spells|(?:Frost|Fire|Shadow|Arcane|Nature) and (?:Frost|Fire|"
                r"Shadow|Arcane|Nature) spell damage", re.I), "school you don't cast"),
    (re.compile(r"\b(?:Charms?|chicken|knocking you both away|Knockback|unable to move|preventing all actions|"
                r"Disorient|Disease effects|Dispel 1 beneficial|Slows nearby enemies)\b", re.I),
     "control or utility the model doesn't play"),
    (re.compile(r"\b(?:experience gained|walk on water|melee attack range|Disenchant|full inventory|if you are not "
                r"worthy|Misses with)\b", re.I), "utility outside a fight"),
    (re.compile(r"\b(?:your healing spells|Healing spells have|your heals on others|magical heals provide|"
                r"healing received|grant an ally|Increases healing done (?:by magical spells and effects |by spells and "
                r"effects |by the next \d+ spells )?by up to \d+(?: for \d+ sec)?$)", re.I),
     "healing others or healing power only (the model counts spell power)"),
    (re.compile(r"\b(?:Whelpling|spirit of Eskhandar)\b", re.I), "summoned helper (damage unmeasured)"),
    (re.compile(r"\blook-alike, causing nearby creatures to attack it", re.I),
     "pulls enemies off you (a tank doesn't use it)"),
    (re.compile(r"\bCalls forth (?:Anathema|Benediction)\b", re.I), "turns the staff into its other form"),
    (re.compile(r"against Frozen targets|one of your spells is resisted|mana regeneration to continue|Mana "
                r"Regeneration|your damage spells have a chance|Each spell you cast can trigger|absorbing 0 damage|"
                r"Cheat Death|Return to Sender|Ranged damage taken|Off Hand attacks", re.I),
     "condition the model doesn't track (rare or not your play)"),
    (re.compile(r"Imbues your weapon with (?:Fire|Frost|Shadow|Arcane|Nature)|Thrown attacks|ranged auto-attacks|"
                r"ranged attacks? (?:with|from)", re.I), "school or weapon type you don't use"),
    (re.compile(r"Must remain seated while drinking|Conjures? \d* ?food|Conjures food", re.I), "food or drink"),
    (re.compile(r"^Smite your target with the power", re.I), "no trigger stated (rate unknown)"),
    (re.compile(r"\b(?:run|swim|swimming|running|movement|travel) speed|Lets you walk on water|fall speed|"
                r"damage from falling|from falls|Water ?[Bb]reath|Underwater Breath", re.I), "movement or travel"),
    (re.compile(r"\b(?:Returns you to|teleport|portal|Transforms?|Transform into|resemble|Become a|look like|"
                r"appearance|firework|dance|rose petals|Traveler's Sign|sonar|look far into the distance|"
                r"treasure chest|lockpicking|Open a difficult lock|Cooking|invisib|Stealth|Detect large objects|"
                r"Reveals the grave|Right Click|Empty to create|Jumper Cables|resurrect|revive targets|"
                r"reduces their size|Shrinks)", re.I), "utility outside a fight"),
    (re.compile(r"\b(?:Weakens the servants|protective enchantments|Dispels \w+'s Aura|Charm a targeted|"
                r"Usable at|Must be within close proximity|Razelikh|Morbent|Invokes \w+ spirits|"
                r"control of a mechanical target|control their mind|Captures the target)", re.I),
     "quest or special target"),
    (re.compile(r"\bChance to embed a seed|Healing Blossom|killing blow|when you kill|Static Electricity", re.I),
     "after a kill or a mechanic the model doesn't track"),
    (re.compile(r"\b(?:Charm effects|movement impairing|loss of control|Root effect|Snare effect|Knocks? down|"
                r"Disorients|horrified|freezing the attacker|flee in terror|Roots? the target|Rooted|Slows? the "
                r"target's movement|reduces their movement|Knocks target silly|wander aimlessly)", re.I),
     "control or utility the model doesn't play"),
    (re.compile(r"\b(?:party members|nearby party|all party|group members)\b", re.I),
     "helps your group, not you (not in your scores)"),
    (re.compile(r"\bReduces? (?:the )?(?:your )?threat|making them less likely to attack you|Reduce your threat",
                re.I), "lowers your threat (a tank doesn't use it)"),
    (re.compile(r"\b(?:Reflects \w+ spells|spell shield that absorbs \d[\d,]* to \d[\d,]* of that school|"
                r"invulnerable to melee damage|Prevents an attack that would otherwise kill you)", re.I),
     "rare emergency effect (rate of qualifying hits unmeasured)"),
    (re.compile(r"\b(?:healing and mana potions|Allows \d+% of your Mana regeneration to continue while casting)",
                re.I), "consumable or regeneration rule the model doesn't track"),
    (re.compile(r"\b(?:Dragonling|mobile bomb|Mechanical Dragonling|look-alike|Zombie Troll|Blood Parrot)\b", re.I),
     "summoned helper (damage unmeasured)"),
    (re.compile(r"\b(?:magical resistances of your spell targets|Spell Piercing)", re.I),
     "enemies have no Holy resistance to lower (level-based resistance is not lowered)"),
    (re.compile(r"\bincreases Fire damage done to target|Nature resistance by \d+\. Affects", re.I),
     "spell debuff for casters"),
    (re.compile(r"\b(?:physical damage taken by \d+|Tenderize|lacerations)\b", re.I),
     "tiny physical damage taken increase (under 1 damage a hit)"),
    (re.compile(r"\bWeapon damage plus|weapon damage plus|alternates your attack speed|guaranteed to land and "
                r"will be critical|transferred to the caster|Unleash|cannot cast spells or attack", re.I),
     "weapon swing effect the model doesn't simulate"),
)

# Lines whose effect is a buff with no number on the tooltip: the number is in the triggered spell only.
_NEXT = object()      # a rule group read nothing: try the next group
NO_NUMBER = (re.compile(r"^[^\d]*$"), "no number in the tooltip (the effect's size is in its triggered spell)")


def _n(s):
    return float(s.replace(",", "")) if s is not None else None


def _range(a, b=None):
    return (_n(a) + _n(b)) / 2 if b else _n(a)


def _secs(n, unit):
    return _n(n) * (60 if unit.lower().startswith("min") else 1)


def no_value(text):
    """The reason a line has no value in a fight the model plays, or None."""
    for rx, reason in NO_VALUE:
        if rx.search(text):
            return reason
    if PALADIN_RX.search(text) and not re.search(r"Holy spells|Holy damage to|Holy damage\.", text):
        return "paladin ability modifier the gear model has no channel for (needs a simulator run)"
    if CLASS_RX.search(text):
        return "another class's ability"
    bare = re.sub(r"\(\d[^)]*Cooldown\)|for \d+ (?:sec|min|hour)\w*|\d+ (?:sec|min)\w*", "", text)
    if NO_NUMBER[0].search(bare):
        return NO_NUMBER[1]
    return None


def _targets(r):
    m = re.search(r"(?:up to|Affects|affect up to) (\d+) targets|jumping to (\d+) additional", r)
    if m:
        return int(m.group(1) or 0) or 1 + int(m.group(2))
    if re.search(r"split between", r):
        return 1
    if re.search(r"targets in an? \d+ y(?:ar)?ds? radius|all (?:nearby )?enemies|all targets around|all enemies within|any enemy in an|nearby enemies|"
                 r"enemies in front|all targets in a cone|in a cone", r, re.I):
        return 4
    return 1


def _vs(r):
    """{creature type: multiplier} from "Deals 3 times as much damage to Plants", "Mechanical targets take 2x"."""
    out = {}
    m = re.search(r"(?:Deals? )?(\d+) times as much damage to ([\w ,'-]+?)(?: enemies| targets)?(?:\.|$)", r)
    if m:
        for name in re.split(r",\s*(?:or |and )?|\s+(?:and|or)\s+", m.group(2)):
            name = re.sub(r"^(?:an? |the )", "", name.strip()).rstrip("s")
            if name:
                out[name] = float(m.group(1))
    m = re.search(r"(\w+?)s? take (\d+) times as much damage", r)
    if m:
        out[m.group(1)] = float(m.group(2))
    m = re.search(r"(\w+) targets take (\d+)x damage", r)
    if m:
        out[m.group(1)] = float(m.group(2))
    m = re.search(r"Damage is (doubled|tripled) against (\w+)", r)
    if m:
        out[m.group(2).rstrip("s")] = 2.0 if m.group(1) == "doubled" else 3.0
    return out


DAMAGE = re.compile(NUM + SPAN + r" (?:total )?(?:\w+ or )?(?:" + SCHOOL + r" )?damage")
OVER = re.compile(r"(?:and )?(?:an )?additional " + NUM + r"(?: \w+)? damage over " + NUM + r" (sec|min)")
EVERY = re.compile(NUM + r"(?: " + SCHOOL + r")? damage every " + NUM + r" sec(?:onds?)?(?: to [\w ]+?)?"
                   r"(?: for " + NUM + r" (sec|min))?")


def damage(r):
    """Damage records from a line's text, or None. Direct hits, the damage over time after them, and periodic
    damage with its length; the targets and creature type multipliers the line names."""
    if re.search(r"damage (?:taken|absorbed|done (?:to|by) (?:you|your))|reduces? (?:all )?damage|increases? "
                 r"(?:the )?(?:your )?damage|absorbs?|damage dealt to that target|"
                 r"attackers when hit|damage bonus|bonus of up to|but deals|Your next|your next", r, re.I):
        return None
    vs, targets, out = _vs(r), _targets(r), []
    school = None
    m = EVERY.search(r)
    if m:
        per, school = _n(m.group(1)), m.group(2) or "Physical"
        length = _secs(m.group(4), m.group(5)) if m.group(4) else None
        if length is None:
            m2 = re.search(r"for " + NUM + r" (sec|min)", r)
            length = _secs(m2.group(1), m2.group(2)) if m2 else _n(m.group(3))
        ticks = max(1.0, length / _n(m.group(3)))
        head = r[:m.start()]
        m3 = DAMAGE.search(head)
        if m3:
            out.append(dict(kind="damage", amount=_range(m3.group(1), m3.group(2)),
                            school=m3.group(3) or school, targets=targets))
        out.append(dict(kind="damage", amount=per * ticks, school=school, targets=targets, over_s=length))
    else:
        m = DAMAGE.search(r)
        if not m:
            m = re.search(r"(?:over|for) " + NUM + SPAN + r" (?:damage )?over " + NUM + r" sec", r)
            if not m:
                return None
        school = m.group(3) if m.lastindex and m.lastindex >= 3 and m.group(3) and not m.group(3)[0].isdigit() \
            else ("Physical" if "Physical" in r or "wound" in r.lower() else None)
        if school is None:
            school = next((s for s in ("Holy", "Fire", "Nature", "Frost", "Shadow", "Arcane") if s.lower() in
                           r.lower()), "Physical")
        if school == "Holyfire":
            school = "Holy"
        amount = _range(m.group(1), m.group(2))
        if re.search(r"Each target after the first takes less damage|Each jump reduces the damage by 50%", r):
            targets = 1 + (targets - 1) * 0.5
        if re.search(r"increased damage to targets below 25% health", r):
            m4 = re.search(r"Deals (\d+)% increased damage", r)
            amount *= 1 + 0.2 * (_n(m4.group(1)) / 100 if m4 else 0.5)     # judgement: a fifth of a target's life
        out.append(dict(kind="damage", amount=amount, school=school, targets=targets))
        m5 = OVER.search(r)
        if m5:
            out.append(dict(kind="damage", amount=_n(m5.group(1)), school=school, targets=targets,
                            over_s=_secs(m5.group(2), m5.group(3))))
    for o in out:
        if o["school"] == "Holyfire":
            o["school"] = "Holy"
        if vs:
            o["vs"] = vs
    if re.search(r"Steals?|steal(?:ing)?|transfers? it to|Drains?", r):
        out.append(dict(kind="heal", amount=sum(o["amount"] for o in out if o["kind"] == "damage")))
    return out


ZONE_TAIL = re.compile(r"\.?\s*(?:Healing|Damage|This effect|Mana Regeneration) is (?:doubled|increased) (?:in|during|"
                       r"at) [\w ]+\.?$|\.?\s*Damage range and school change with the Season\.?$|\.? Restore 0 times as "
                       r"much .*$|\.\s*Restore\b.*$|\.\s*(?:Healing|Damage|Mana Regeneration) is$|\.\s*Effect and duration are(?: doubled in [\w ]+)?\.?$")


def _outcomes_1(r, base):
    """One group of outcomes() rules: a list of effects, None to stop, or _NEXT."""
    m = re.match(r"^(?:Stuns|Knocks) target(?: silly)?(?: (\w+?)s?)? for " + NUM + r" sec(?:\. .*)?$", r)
    if m and "yourself" not in r:
        rec = dict(kind="enemy_stun", seconds=_n(m.group(2)), targets=1)
        if m.group(1) and m.group(1) != "silly":
            rec["only_vs"] = m.group(1)
        return [rec]
    m = re.match(r"^(?:Knocks target silly|Stuns? (?:the )?target) for \d+ sec and (.+)$", r)
    if m:     # the stun is not modeled; the rest of the line is
        return base(m.group(1))
    m = re.match(r"^(?:Increases|increase) (?:your )?(?:melee )?[Aa]ttack [Ss]peed by " + NUM + r"% for " + NUM +
                 r" (sec|min)", r)
    if m:
        return [dict(kind="attack_speed", percent=_n(m.group(1)), seconds=_secs(m.group(2), m.group(3)))]
    m = re.match(r"^Increases Attack Power by " + NUM + r"(?:,)? and (?:melee attack speed by " + NUM + r"%|Attack "
                 r"Power against (\w+) by an additional " + NUM + r") for " + NUM + r" sec$", r)
    if m:
        secs = _n(m.group(5))
        out = [dict(kind="stats", stats={"Attack power": _n(m.group(1))}, seconds=secs)]
        if m.group(2):
            out.append(dict(kind="attack_speed", percent=_n(m.group(2)), seconds=secs))
        else:
            out[0]["vs_bonus"] = {m.group(3).rstrip("s"): _n(m.group(4))}
        return out
    m = re.match(r"^(?:Grants the wielder|A burst of energy fills the caster, increasing his) (.+?) for " + NUM +
                 r" sec$", r)
    if m:
        stats, vs_bonus = {}, {}
        for n, what in re.findall(NUM + r" (?:additional )?([A-Za-z ]+?)(?:,| and|$)", m.group(1)):
            what = what.strip().lower().replace("damage", "attack power")
            mv = re.match(r"attack power against (\w+)", what)
            if mv:
                vs_bonus[mv.group(1).rstrip("s").capitalize()] = _n(n)
            elif what in STAT_NAMES:
                stats[STAT_NAMES[what]] = _n(n)
        if stats:
            rec = dict(kind="stats", stats=stats, seconds=_n(m.group(2)))
            if vs_bonus:
                rec["vs_bonus"] = vs_bonus
            return [rec]
    return _NEXT


def _outcomes_2(r, base):
    """One group of outcomes() rules: a list of effects, None to stop, or _NEXT."""
    m = re.match(r"^Spell damage taken by target increased by " + NUM + r"% for " + NUM + r" sec$", r)
    if m:
        return [dict(kind="spell_taken", percent=_n(m.group(1)), seconds=_n(m.group(2)), targets=1)]
    m = re.match(r"^(?:heal for|[\w ]+, healing you for) " + NUM + SPAN + r"$", r)
    if m:
        return [dict(kind="heal", amount=_range(m.group(1), m.group(2)))]
    m = re.match(r"^gain " + NUM + r" mana per 5 sec for " + NUM + r" sec$", r)
    if m:
        return [dict(kind="stats", stats={"MP5": _n(m.group(1))}, seconds=_n(m.group(2)))]
    m = re.match(r"^(?:gain )?" + NUM + r"% attack speed for " + NUM + r" sec", r)
    if m:
        return [dict(kind="attack_speed", percent=_n(m.group(1)), seconds=_n(m.group(2)))]
    m = re.match(r"^grant [\w ]+ for " + NUM + r" sec, causing your melee attacks to deal " + NUM + r" (\w+) damage(?:\. "
                 r"Deals (\d+) times as much damage to (\w+?)s?)?$", r)
    if m:
        rec = dict(kind="damage", amount=_n(m.group(2)), school=m.group(3), targets=1, every="hit",
                   seconds=_n(m.group(1)))
        if m.group(4):
            rec["vs"] = {m.group(5): float(m.group(4))}
        return [rec]
    m = re.match(r"^increase your Attack Power by " + NUM + r" and your healing spells .* for " + NUM + r" sec$", r)
    if m:
        return [dict(kind="stats", stats={"Attack power": _n(m.group(1))}, seconds=_n(m.group(2)))]
    m = re.match(r"^increase your Critical Strike chance by " + NUM + r"% for " + NUM + r" sec", r, re.I)
    if m:
        return [dict(kind="stats", stats={"Crit (1%)": _n(m.group(1))}, seconds=_n(m.group(2)))]
    m = re.match(r"^Wax, dealing " + NUM + r" (\w+) damage or Wane, granting " + NUM + r" (\w+) for " + NUM + r" sec$", r)
    if m:     # either half of the time: half the damage and half the buff
        return [dict(kind="damage", amount=_n(m.group(1)) / 2, school=m.group(2), targets=1),
                dict(kind="stats", stats={m.group(4): _n(m.group(3)) / 2}, seconds=_n(m.group(5)))]
    m = re.match(r"^(?:Your attacks )?ignore " + NUM + r" of your enemies' armor for " + NUM + r" sec\. This effect "
                 r"stacks up to (\d+) times$", r)
    if m:
        return [dict(kind="enemy_armor", amount=_n(m.group(1)), stacks=int(m.group(3)), seconds=_n(m.group(2)))]
    m = re.match(r"^leeching " + NUM + r" health every " + NUM + r" sec for " + NUM + r" sec$", r)
    if m:
        n = _n(m.group(1)) * _n(m.group(3)) / _n(m.group(2))
        return [dict(kind="damage", amount=n, school="Shadow", targets=1, over_s=_n(m.group(3))),
                dict(kind="heal", amount=n)]
    m = re.match(r"^drain " + NUM + r" mana from the attacker$", r)
    if m:
        return [dict(kind="mana", amount=_n(m.group(1)))]
    return _NEXT


def _outcomes_3(r, base):
    """One group of outcomes() rules: a list of effects, None to stop, or _NEXT."""
    m = re.match(r"^grant you " + NUM + r" armor for " + NUM + r" sec$", r)
    if m:
        return [dict(kind="stats", stats={"Armor": _n(m.group(1))}, seconds=_n(m.group(2)))]
    m = re.match(r"^(?:Restores|restore) " + NUM + r" mana$", r)
    if m:
        return [dict(kind="mana", amount=_n(m.group(1)))]
    m = re.match(r"^A burst of energy fills the caster, increasing his damage by " + NUM + r" and armor by " + NUM +
                 r" for " + NUM + r" sec$", r)
    if m:
        secs = _n(m.group(3))
        return [dict(kind="damage", amount=_n(m.group(1)), school="Physical", targets=1, every="hit", seconds=secs),
                dict(kind="stats", stats={"Armor": _n(m.group(2))}, seconds=secs)]
    m = re.match(r"^(\w+) \+" + NUM + r" for " + NUM + r" sec$", r)
    if m and m.group(1).lower() in STAT_NAMES:
        return [dict(kind="stats", stats={STAT_NAMES[m.group(1).lower()]: _n(m.group(2))}, seconds=_n(m.group(3)))]
    m = re.match(r"^[Hh]eal (?:yourself )?for " + NUM + SPAN + r" and increase your (\w+) by " + NUM + r" for " +
                 NUM + r" sec$", r)
    if m:
        return [dict(kind="heal", amount=_range(m.group(1), m.group(2))),
                dict(kind="stats", stats={STAT_NAMES[m.group(3).lower()]: _n(m.group(4))}, seconds=_n(m.group(5)))]
    m = re.match(r"^[Hh]eals? (?:the )?(?:wielder|yourself|you|bearer) (?:of |for )" + NUM + SPAN +
                 r"(?: damage)?(?: over " + NUM + r" sec)?", r)
    if m:
        return [dict(kind="heal", amount=_range(m.group(1), m.group(2)))]
    m = re.search(r"(?:[Rr]educes?|[Ll]owers?|lowering|Punctures) (?:the )?(?:target(?: enemy)?'?s?|an enemy's|their|target "
                  r"enemy's) (?:physical )?armor(?:,)? (?:lowering it )?by " + NUM +
                  r"(?: for " + NUM + r" sec)?(?:\. Stacks up to (\d+) times)?", r)
    if m:
        out = [dict(kind="enemy_armor", amount=_n(m.group(1)), stacks=int(m.group(3) or 1),
                    seconds=_n(m.group(2)) if m.group(2) else 30.0)]
        dmg = damage(r) if DAMAGE.search(r[:m.start()]) else None
        return (dmg or []) + out
    m = re.search(r"(?:[Rr]educes?|[Rr]educing|[Ll]owers?|lowers their) (?:the )?(?:target(?: enemy)?'?s? |an enemy's )?"
                  r"(?:[Aa]ttack [Pp]ower)(?: of the target)? by " + NUM + r" for " + NUM + r" (sec|min)", r)
    if m:
        out = [dict(kind="enemy_ap", amount=_n(m.group(1)), seconds=_secs(m.group(2), m.group(3)), targets=1)]
        dmg = damage(r[:m.start()]) if DAMAGE.search(r[:m.start()]) else None
        return (dmg or []) + out
    return _NEXT


def _outcomes_4(r, base):
    """One group of outcomes() rules: a list of effects, None to stop, or _NEXT."""
    m = re.match(r"^Damage caused by the target is reduced by " + NUM + r" for " + NUM + r" (sec|min)$", r)
    if m:
        return [dict(kind="enemy_ap", amount=_n(m.group(1)) * AP_PER_DPS * 2.0, seconds=_secs(m.group(2), m.group(3)),
                     targets=1)]    # judgement: a 2 s enemy swing, so N per hit is N/2 per second
    m = re.search(r"increases the time between (?:their|target's|melee and ranged) attacks by " + NUM + r"% for " +
                  NUM + r" sec", r)
    if m:
        out = [dict(kind="enemy_slow", percent=_n(m.group(1)), seconds=_n(m.group(2)), targets=_targets(r))]
        dmg = damage(r[:m.start()]) if DAMAGE.search(r[:m.start()]) else None
        return (dmg or []) + out
    m = re.match(r"^(?:energize you for|restore) " + NUM + SPAN + r" mana$", r, re.I)
    if m:
        return [dict(kind="mana", amount=_range(m.group(1), m.group(2)))]
    m = re.match(r"^deal " + NUM + r" (\w+) damage and restore " + NUM + r" mana to you$", r)
    if m:
        return [dict(kind="damage", amount=_n(m.group(1)), school=m.group(2), targets=1),
                dict(kind="mana", amount=_n(m.group(3)))]
    m = re.match(r"^(?:encase the caster in bone, )?increas(?:e|ing) (?:your )?(armor|Spirit|chance to block) by " +
                 NUM + r"(%?) for " + NUM + r" sec", r)
    if m:
        stat = {"armor": "Armor", "Spirit": "Spirit", "chance to block": "Block (1%)"}[m.group(1)]
        return [dict(kind="stats", stats={stat: _n(m.group(2))}, seconds=_n(m.group(4)))]
    m = re.match(r"^(?:shielding the wearer in a protective shield which will absorb|Protects the caster with a [\w ]+"
                 r"absorbing) " + NUM + r" damage", r)
    if m:
        return [dict(kind="absorb", amount=_n(m.group(1)), school="All", seconds=10.0)]
    m = re.match(r"^raising a thorny shield that inflicts " + NUM + r" (\w+) damage to attackers when hit and "
                 r"increases (\w+) resistance by " + NUM + r" for " + NUM + r" sec$", r)
    if m:
        secs = _n(m.group(5))
        return [dict(kind="damage", amount=_n(m.group(1)), school=m.group(2), targets=1, every="struck",
                     seconds=secs),
                dict(kind="stats", stats={m.group(3) + " resistance": _n(m.group(4))}, seconds=secs)]
    m = re.match(r"^(?:stealing|steal) " + NUM + r" life from (?:the )?(?:target enemy|attacker)(?: over " + NUM +
                 r" sec)?$", r)
    if m:
        n = _n(m.group(1))
        return [dict(kind="damage", amount=n, school="Shadow", targets=1), dict(kind="heal", amount=n)]
    m = re.match(r"^increase the damage of your spells and effects by " + NUM + r" for " + NUM + r" sec$", r)
    if m:
        return [dict(kind="stats", stats={"Spell power": _n(m.group(1))}, seconds=_n(m.group(2)))]
    return _NEXT


def _control(r, base):
    """Stuns, fears and slows that stop or slow an enemy's swings, and prefixes in front of an effect the model reads:
    a list of effects, None to stop, or _NEXT."""
    m = re.match(r"^(?:Stun the target|Knocks down all nearby enemies|(?:inflict [\w ]+|[\w ]+ to strike the target), "
                 r"stunning (?:the target|them)|(?:causing|cause) the attacker to flee in terror) for " + NUM + r" sec", r)
    if m:     # a fleeing enemy does not swing either
        return [dict(kind="enemy_stun", seconds=_n(m.group(1)), targets=10 if "all nearby" in r else 1)]
    m = re.match(r"^Cripples the target, reducing movement speed by \d+%, increasing time between melee attacks by " +
                 NUM + r"%.*Lasts " + NUM + r" sec$", r)
    if m:
        return [dict(kind="enemy_slow", percent=_n(m.group(1)), seconds=_n(m.group(2)), targets=1)]
    m = re.match(r"^Silences an enemy, preventing it from casting spells for " + NUM + r" sec$", r)
    if m:
        return [dict(kind="enemy_silence", seconds=_n(m.group(1)), targets=1)]
    m = re.match(r"^(?:Disarm target's weapon|.+, Disarming them) for " + NUM + r" sec$", r)
    if m:
        return [dict(kind="enemy_disarm", seconds=_n(m.group(1)), targets=1)]
    m = re.match(r"^make you invulnerable to melee damage for " + NUM + r" sec$", r)
    if m:
        return [dict(kind="melee_immune", seconds=_n(m.group(1)))]
    m = re.match(r"^Decrease the armor of (?:the )?target by " + NUM + r" for " + NUM + r" sec$", r)
    if m:
        return [dict(kind="enemy_armor", amount=_n(m.group(1)), stacks=1, seconds=_n(m.group(2)))]
    m = re.match(r"^(?:become \w+, |Immobilizes the target and )(.+)$", r)
    if m:     # the mood or the root is not modeled; the rest of the line is
        return base(m.group(1)) or outcomes(m.group(1), base)
    return _NEXT


def outcomes(rest, base):
    """Effects in the part of a proc or use line after its trigger, or None. base is effect_text.outcomes, which
    reads what follows an effect this module does not model ("Stuns target for 3 sec and ...")."""
    r = ZONE_TAIL.sub("", rest.strip()).rstrip(".")
    r = re.sub(r"\. While affected, the target cannot stealth or turn invisible$", "", r)
    if CLASS_RX.search(r) and (re.search(r"\byour\b|\bpets?\b", r, re.I) or not DAMAGE.search(r)):
        return None
    for part in (_control, _outcomes_1):
        got = part(r, base)
        if got is not _NEXT:
            return got
    r = re.sub(r"^afflict the target with an? [\w ]+, ", "", r)
    for part in (_outcomes_2, _outcomes_3, _outcomes_4):
        got = part(r, base)
        if got is not _NEXT:
            return got
    return damage(r)


CONDITION_TAILS = ((re.compile(r"^(.+?) while (?:affected by a Bleed|you have a Bleed on you)$"), "bleed"),)
PRIMARY = r"(Strength|Agility|Stamina|Intellect|Spirit|Armor|Defense|Attack Power)"


def _conditional(r):
    """Stats that hold only while a condition is on you ("+38 Strength while you have a Bleed on you", "reducing
    damage taken while Stunned by 15%"): stats records with "condition", which item_effects counts at the share of
    pull time under it (model/conditions.py). A list of effects or _NEXT."""
    m = re.match(r"^.*reducing damage taken while Stunned by " + NUM + r"%$", r)
    if m:
        return [dict(kind="stats", stats={"Incoming damage (%)": -_n(m.group(1))}, condition="stun")]
    for rx, condition in CONDITION_TAILS:
        m = rx.match(r)
        if not m:
            continue
        stat = (re.match(r"^Increases " + PRIMARY + r" by " + NUM + r"$", m.group(1))
                or re.match(r"^\+" + NUM + r" " + PRIMARY + r"$", m.group(1)))
        if stat:
            name, n = (stat.group(1), stat.group(2)) if not stat.group(1)[0].isdigit() else (stat.group(2), stat.group(1))
            name = STAT_NAMES[name.lower()]
            return [dict(kind="stats", stats={name: _n(n)}, condition=condition)]
    return _NEXT


def _passive_1(r):
    """One group of passive() rules: a list of effects, None to stop, or _NEXT."""
    m = re.match(r"^(Increases all Resistances by|Restores) " + NUM + r"(?: Mana per 5 sec)?\. (?:Gain|Restores) an "
                 r"additional " + NUM + r" (?:to all Resistances|Mana per 5 sec) in ([\w ]+?) areas$", r)
    if m:     # the base amount is in the item's stat tokens; the extra counts in one biome only
        names = RESISTANCES if m.group(1).startswith("Increases") else ("MP5",)
        return [dict(kind="stats", stats={s: _n(m.group(3)) for s in names}, zone_only=m.group(4), beyond_tokens=True)]
    m = re.match(r"^Increases (?:spell damage and healing|damage and healing done) by up to " + NUM + r"(?: for all "
                 r"magical spells and effects)?(?:\. Grants an additional " + NUM + r" spell damage against (\w+?)s)?$", r)
    if m and m.group(2):      # the base amount is in the item's stat tokens; the extra counts against one type
        return [dict(kind="stats", stats={"Spell power": _n(m.group(2))}, only_vs=m.group(3), beyond_tokens=True)]
    if m:
        return [dict(kind="stats", stats={"Spell power": _n(m.group(1))})]
    m = re.match(r"^Increases your chance to Block attacks with a shield by " + NUM + r"%$", r)
    if m:
        return [dict(kind="stats", stats={"Block (1%)": _n(m.group(1))})]
    m = re.match(r"^(?:Increased Defense \+|Increases Defense by |Increases your Defense by )" + NUM + r"$", r)
    if m:
        return [dict(kind="stats", stats={"Defense": _n(m.group(1))})]
    m = re.match(r"^Increases (Strength|Agility|Stamina|Intellect|Spirit|Armor) by " + NUM + r"$", r)
    if m:
        return [dict(kind="stats", stats={m.group(1): _n(m.group(2))})]
    m = re.match(r"^Increases all threat generated by " + NUM + r"%$", r)
    if m:
        return [dict(kind="threat", percent=_n(m.group(1)))]
    m = re.match(r"^Increases your damage against (\w+?)s? by " + NUM + r"%$", r, re.I)
    if m:
        # damage done is most of a protection paladin's threat: the percent counts as threat against that type
        return [dict(kind="threat", percent=_n(m.group(2)), only_vs=m.group(1).capitalize())]
    m = re.match(r"^Increases Attack Power against (\w+?)s? by " + NUM + r"$", r)
    if m:
        return [dict(kind="stats", stats={"Attack power": _n(m.group(2))}, only_vs=m.group(1))]
    m = re.match(r"^Increases damage done by your spells and effects by up to " + NUM + r" when fighting (\w+?)s?$", r)
    if m:
        return [dict(kind="stats", stats={"Spell power": _n(m.group(1))}, only_vs=m.group(2))]
    m = re.match(r"^Increases the critical effect chance of your Holy spells by " + NUM + r"%$", r)
    if m:
        return [dict(kind="stats", stats={"Spell crit (1%)": _n(m.group(1))})]
    return _NEXT


def _passive_2(r):
    """One group of passive() rules: a list of effects, None to stop, or _NEXT."""
    m = re.match(r"^" + NUM + r"% chance to regain " + NUM + r" mana when you cast a Judgement$", r)
    if m:     # Judgement is this share of the harmful spells item_effects.rates counts (one per 8 s of 1.46 per 8 s)
        return [dict(kind="mana", amount=_n(m.group(2)), trigger="spell", chance=_n(m.group(1)) / 100 / 1.46)]
    m = re.match(r"^(?:Deals|Inflicts) " + NUM + SPAN + r" (\w+ )?damage (?:to anyone who strikes you with a melee "
                 r"attack|every time you block|whenever you block)$", r)
    if m:
        trig = "block" if "block" in r else "struck"
        return [dict(kind="damage", amount=_range(m.group(1), m.group(2)), school=(m.group(3) or "Physical ").strip(),
                     targets=1, trigger=trig, chance=1.0)]
    m = re.match(r"^Your melee weapon attacks deal " + NUM + r" (\w+) damage to both you and your target$", r)
    if m:
        return [dict(kind="damage", amount=2 * _n(m.group(1)), school=m.group(2), targets=1, every="hit",
                     self_share=0.5)]
    m = re.match(r"^Harmful spell casts sear the target for " + NUM + r" (\w+) damage$", r)
    if m:
        return [dict(kind="damage", amount=_n(m.group(1)), school=m.group(2), targets=1, trigger="spell", chance=1.0)]
    m = re.match(r"^Increases (\w+) by " + NUM + r" at night$", r, re.I)
    if m:
        return [dict(kind="stats", stats={m.group(1).capitalize(): _n(m.group(2))}, zone_only="Night")]
    m = re.match(r"^Improves your chance to get a critical strike or heal by " + NUM + r"% against targets below 25% "
                 r"Health$", r)
    if m:     # judgement: a target spends about a fifth of its life below 25% health
        return [dict(kind="stats", stats={"Crit (1%)": _n(m.group(1)) * 0.2})]
    m = re.match(r"^Increases healing done by (?:spells and effects )?by up to " + NUM + r" and damage done by "
                 r"(?:spells and effects )?by up to " + NUM + r"$", r)
    if m:
        return [dict(kind="stats", stats={"Spell power": _n(m.group(2))})]
    m = re.match(r"^Reduces the Mana cost of (?:all )?spells by " + NUM + r"%$", r, re.I)
    if m:
        return [dict(kind="mana_cost", percent=_n(m.group(1)))]
    m = re.match(r"^When your Mana falls below \d+%, restore " + NUM + r" Mana over \d+ sec\..*once every " + NUM +
                 r" (sec|min)", r)
    if m:     # a low-mana trigger with a long lockout: one use per lockout, like a use effect
        return [dict(kind="mana", amount=_n(m.group(1)), trigger="use", cooldown_s=_secs(m.group(2), m.group(3)))]
    m = re.match(r"^Reduces the target enemy's attack power by " + NUM + r" for " + NUM + r" sec$", r)
    if m:     # an "Equip:" line the game gives no trigger: read as a chance on hit at the default rate
        return [dict(kind="enemy_ap", amount=_n(m.group(1)), seconds=_n(m.group(2)), targets=1, trigger="hit")]
    m = re.match(r"^Adds " + NUM + r" (\w+) damage to your (?:weapon|melee) attacks?$", r, re.I)
    if m:
        return [dict(kind="damage", amount=_n(m.group(1)), school=m.group(2).capitalize(), targets=1, every="hit")]
    m = re.match(r"^Melee attacks with this weapon torture the target, dealing " + NUM + r" (\w+) damage", r)
    if m:
        return [dict(kind="damage", amount=_n(m.group(1)) * 6, school=m.group(2), targets=1, every="hit")]
    return _NEXT


def _passive_3(r):
    """One group of passive() rules: a list of effects, None to stop, or _NEXT."""
    m = re.match(r"^Increases (Strength|Agility|Stamina|Intellect|Spirit) by " + NUM + r"%$", r)
    if m:
        return [dict(kind="stat_pct", stat=m.group(1), percent=_n(m.group(2)))]
    m = re.match(r"^Increases your Armor contribution from items by " + NUM + r"%$", r)
    if m:     # the character's armor less Agility's part is about what items give; the rest is a judgement
        return [dict(kind="stat_pct", stat="Armor", percent=_n(m.group(1)))]
    m = re.match(r"^Spells and attacks against (\w+) deal " + NUM + r" (\w+) damage$", r)
    if m:
        return [dict(kind="damage", amount=_n(m.group(2)), school=m.group(3), targets=1, every="attack",
                     vs={m.group(1).rstrip("s"): 1.0}, only_vs=m.group(1).rstrip("s"))]
    m = re.match(r"^On successful melee or ranged attack gain " + NUM + r" mana", r)
    if m:
        return [dict(kind="mana", amount=_n(m.group(1)), trigger="hit", chance=1.0)]
    m = re.match(r"^Increases movement speed by " + NUM + r"% and restores " + NUM + r" health every 5", r)
    if m:
        return [dict(kind="heal", amount=_n(m.group(2)), per_s=0.2)]
    m = re.match(r"^Improves your chance to get a critical strike with (melee attacks|spells) by " + NUM + r"%$", r,
                 re.I)
    if m:
        return [dict(kind="stats", stats={"Crit (1%)" if m.group(1).lower() == "melee attacks" else "Spell crit (1%)":
                                          _n(m.group(2))})]
    m = re.match(r"^Reduces the chance for your (?:melee )?attacks to be dodged or parried by " + NUM + r"%$", r, re.I)
    if m:
        return [dict(kind="stats", stats={"Expertise (1%)": _n(m.group(1))})]
    m = re.match(r"^Increases your attack speed and casting speed by " + NUM + r"%$", r)
    if m:
        return [dict(kind="attack_speed", percent=_n(m.group(1)))]
    m = re.match(r"^(\w+) damage taken increased by " + NUM + r"%$", r)
    if m:
        return [dict(kind="school_taken", school=m.group(1).capitalize(), percent=_n(m.group(2)))]
    m = re.match(r"^Melee attacks with this weapon deal " + NUM + r" to " + NUM + r" (\w+) damage$", r)
    if m:
        return [dict(kind="damage", amount=_range(m.group(1), m.group(2)), school=m.group(3), targets=1, every="hit")]
    m = re.match(r"^Increases (Strength|Agility|Stamina|Intellect|Spirit|Armor) by " + NUM + r" in ([\w ]+?)(?: or "
                 r"Underground)? areas$", r)
    if m:
        return [dict(kind="stats", stats={m.group(1): _n(m.group(2))}, zone_only=m.group(3))]
    m = re.match(r"^Each melee hit grants you a stack of [\w ]+\. At (\d+) stacks perfect your form, inflicting " + NUM +
                 r" (\w+) damage to your current target and increasing all your stats by " + NUM + r" for " + NUM +
                 r" sec$", r)
    if m:
        chance, secs = 1 / int(m.group(1)), _n(m.group(5))
        return [dict(kind="damage", amount=_n(m.group(2)), school=m.group(3), targets=1, trigger="hit", chance=chance),
                dict(kind="stats", stats={s: _n(m.group(4)) for s in ("Strength", "Agility", "Stamina", "Intellect",
                     "Spirit")}, seconds=secs, trigger="hit", chance=chance)]
    return _NEXT


def _passive_triggers(r, base):
    """A passive line whose trigger is written before the effect ("Chance on block to ..."), or None."""
    triggers = (
        (r"^(?:Has an? )?" + NUM + r"% chance (?:on successful spellcast|when landing a harmful spell or attack) to ",
         "attack"),
        (r"^" + NUM + r"% chance of ", None),
        (r"^Harmful spell casts have a chance to ", "spell"),
        (r"^Harmful spell casts and attacks against (?:\w+) have a chance to ", "attack"),
        (r"^" + NUM + r"% chance when struck in combat to ", "struck"),
        (r"^When damaged, has a chance to ", "struck"),
        (r"^Taking damage has an? " + NUM + r"% chance to ", "struck"),
        (r"^Melee attacks have a chance to ", "hit"),
        (r"^Chance on hit to (?=gain)", "hit"),
        (r"^Chance on (?:[Hh]it: |melee swing to )", "hit"),
        (r"^Grants your melee attacks a chance to ", "hit"),
        (r"^Your attacks have a chance to ", "hit"),
        (r"^Your normal melee swings have a chance to ", "hit"),
        (r"^Chance on block to ", "block"),
        (r"^Chance on harmful spell cast to ", "spell"),
        (r"^Gives a chance when your harmful spells land to ", "spell"),
        (r"^Chance (?:on hit )?to (?=strike|blast|light|grant)", "hit"),
        (r"^Grants a chance on striking the enemy for ", "hit"),
        (r"^Chance to (?=strike your melee target)", "hit"),
        (r"^Sometimes (?=heals bearer)", "hit"),
        (r"^When struck (?:in (?:melee )?combat,? )?has an? " + NUM + r"% chance (?:of |to )", "struck"),
        (r"^When struck has an? " + NUM + r"% chance of ", "struck"),
        (r"^Has a chance when struck in combat to ", "struck"),
        (r"^Your (?:melee and ranged autoattacks|spellcasts) have an? " + NUM + r"% chance to ", None),
    )
    for rx, trig in triggers:
        m = re.match(rx, r)
        if not m:
            continue
        tail = r[m.end():]
        if trig is None:
            trig = ("hit" if "melee" in r or "autoattack" in r else "spell" if "spellcast" in r else "attack")
        chance = _n(m.group(1)) / 100 if m.groups() and m.group(1) else None
        tail = re.sub(r"\s*on a successful melee attack$", "", tail)
        tail = re.sub(r"^(?:heals bearer of)", "heal yourself for", tail)
        tail = re.sub(r"^(?:dealing|inflicting|stealing) ", lambda x: x.group(0).replace("ing", "") + "", tail)
        tail = re.sub(r"\.?\s*(?:This effect occurs twice as often in [\w ]+|Undead that strike you are \d+ times as "
                      r"likely to activate this effect)\.?$", "", tail)
        got = outcomes(tail, base)
        mv = re.match(r"^Harmful spell casts and attacks against (\w+?)s? ", r)
        if got and mv:
            for g in got:
                g["only_vs"] = mv.group(1)
        if got:
            for g in got:
                g.setdefault("trigger", trig)
                if chance is not None:
                    g.setdefault("chance", chance)
            return got
        return None
    return None


def passive(rest, base):
    """Lasting effects of an "Equip:" or "Set:" line, or None. A trigger written before the effect becomes the
    record's own trigger; base is effect_text.outcomes, passed on to outcomes()."""
    r = rest.strip().rstrip(".")
    if CLASS_RX.search(r):
        return None
    got = _conditional(r)
    if got is not _NEXT:
        return got
    got = _passive_1(r)
    if got is not _NEXT:
        return got
    r = ZONE_TAIL.sub("", r).rstrip(".")
    for part in (_passive_2, _passive_3):
        got = part(r)
        if got is not _NEXT:
            return got
    return _passive_triggers(r, base)


def _use_1(r):
    """One group of use() rules: a list of effects, None to stop, or _NEXT."""
    m = re.match(r"^Creates a mobile bomb that charges the nearest enemy and explodes for " + NUM + SPAN + r" fire damage$", r)
    if m:
        return [dict(kind="damage", amount=_range(m.group(1), m.group(2)), school="Fire", targets=1)]
    m = re.match(r"^Summons a Mana Spring Totem for " + NUM + r" sec, restoring " + NUM + r" Mana every " + NUM +
                 r" sec to party members", r)
    if m:     # the totem's mana to you over its life
        return [dict(kind="mana", amount=_n(m.group(2)) * _n(m.group(1)) / _n(m.group(3)))]
    m = re.match(r"^Your next (\d+) damage or healing spells cast within " + NUM + r" seconds will grant a bonus of up to " +
                 NUM + r" damage", r)
    if m:     # stacks build one a spell: the casts it covers average half of the five stacks plus one (judgement)
        n = int(m.group(1))
        return [dict(kind="stats", stats={"Spell power": _n(m.group(3)) * (n + 1) / 2},
                     seconds=min(_n(m.group(2)), n * 1.5))]
    m = re.match(r"^Stuns target(?: (\w+?)s?)? for " + NUM + r" sec(?:\. .*)?$", r)
    if m and "yourself" not in r:
        rec = dict(kind="enemy_stun", seconds=_n(m.group(2)), targets=1)
        if m.group(1):
            rec["only_vs"] = m.group(1)
        return [rec]
    m = re.match(r"^Increases all attributes by " + NUM + r" for " + NUM + r" sec$", r)
    if m:
        return [dict(kind="stats", stats={s: _n(m.group(1)) for s in ("Strength", "Agility", "Stamina", "Intellect",
                 "Spirit")}, seconds=_n(m.group(2)))]
    m = re.match(r"^Increases your critical strike chance with all spells and attacks by " + NUM + r"% for " + NUM +
                 r" sec", r)
    if m:
        return [dict(kind="stats", stats={"Crit (1%)": _n(m.group(1))}, seconds=_n(m.group(2)))]
    m = re.match(r"^Absorbs " + NUM + r" damage for " + NUM + r" sec\. If this shield expires", r)
    if m:
        return [dict(kind="absorb", amount=_n(m.group(1)), school="All", seconds=_n(m.group(2)))]
    m = re.match(r"^Absorbs " + NUM + r" (\w+) damage, healing for all damage absorbed$", r)
    if m:     # judgement: the shield is used up within half a minute; what it takes is healed as well
        return [dict(kind="absorb", amount=2 * _n(m.group(1)), school=m.group(2), seconds=30.0)]
    m = re.match(r"^Invoke the will of [\w' ]+, increasing Spirit by " + NUM + r".* for " + NUM + r" sec$", r)
    if m:
        return [dict(kind="stats", stats={"Spirit": _n(m.group(1))}, seconds=_n(m.group(2)))]
    m = re.match(r"^Increases (armor|the target's Intellect) by " + NUM + r" for 1 hour$", r)
    if m:
        stat = "Armor" if m.group(1) == "armor" else "Intellect"
        return [dict(kind="stats", stats={stat: _n(m.group(2))}, seconds=3600.0)]
    m = re.match(r"^Transfers " + NUM + r" health every " + NUM + r" seconds? from the target to the caster\. Lasts " +
                 NUM + r" sec$", r)
    if m:
        n = _n(m.group(1)) * _n(m.group(3)) / _n(m.group(2))
        return [dict(kind="damage", amount=n, school="Shadow", targets=1, over_s=_n(m.group(3))),
                dict(kind="heal", amount=n)]
    m = re.match(r"^(?:Crack open the bone, healing yourself|Heals a friendly target) for " + NUM + SPAN, r)
    if m:
        return [dict(kind="heal", amount=_range(m.group(1), m.group(2)))]
    m = re.match(r"^Restores " + NUM + r" health every " + NUM + r" sec for " + NUM + r" sec$", r)
    if m:
        return [dict(kind="heal", amount=_n(m.group(1)) * _n(m.group(3)) / _n(m.group(2)))]
    m = re.match(r"^(?:Instantly restores|Restores) " + NUM + SPAN + r" (?:life|Health|health)(?:,? increased by .*| "
                 r"over " + NUM + r" sec.*|\. Can only be used at \d+% health)?$", r)
    if m:
        return [dict(kind="heal", amount=_range(m.group(1), m.group(2)))]
    m = re.match(r"^Heals? (?:yourself|your target|friendly target) for " + NUM + SPAN + r"$", r)
    if m:
        return [dict(kind="heal", amount=_range(m.group(1), m.group(2)))]
    return _NEXT


def _use_2(r):
    """One group of use() rules: a list of effects, None to stop, or _NEXT."""
    m = re.match(r"^Heals yourself for " + NUM + r"% of your maximum health, and increases your maximum health by " +
                 NUM + r"% for " + NUM + r" sec$", r)
    if m:
        return [dict(kind="heal", amount_pct=_n(m.group(1))),
                dict(kind="stats", stats={"Health (%)": _n(m.group(2))}, seconds=_n(m.group(3)))]
    m = re.search(r"[Rr]estores " + NUM + SPAN + r" Health and " + NUM + SPAN + r" Mana$", r)
    if m:
        return [dict(kind="heal", amount=_range(m.group(1), m.group(2))),
                dict(kind="mana", amount=_range(m.group(3), m.group(4)))]
    m = re.match(r"^Restores " + NUM + r" mana over " + NUM + r" sec$", r)
    if m:
        return [dict(kind="mana", amount=_n(m.group(1)))]
    m = re.match(r"^Absorbs " + NUM + SPAN + r"(?: (magical|\w+))? damage\.? Lasts " + NUM + r" (sec|min)$", r)
    if m:
        school = {"magical": "Magic", None: "All"}.get(m.group(3), (m.group(3) or "All").capitalize())
        return [dict(kind="absorb", amount=_range(m.group(1), m.group(2)), school=school,
                     seconds=_secs(m.group(4), m.group(5)))]
    m = re.match(r"^Increases (\w+) resistance by " + NUM + r" and absorbs " + NUM + r" \w+ damage\. Lasts " + NUM +
                 r" sec$", r, re.I)
    if m:
        school, secs = m.group(1).capitalize(), _n(m.group(4))
        return [dict(kind="stats", stats={school + " resistance": _n(m.group(2))}, seconds=secs),
                dict(kind="absorb", amount=_n(m.group(3)), school=school, seconds=secs)]
    m = re.match(r"^A shield of force protects you from the next " + NUM + r" damage", r)
    if m:
        return [dict(kind="absorb", amount=_n(m.group(1)), school="All", seconds=600.0)]
    m = re.match(r"^Increases (?:your )?armor by " + NUM + r"(?: and defense skill by " + NUM + r")? for " + NUM +
                 r" sec\.? Every time you take melee or ranged damage, this bonus is reduced by " + NUM + r" armor", r)
    if m:
        # the bonus wears off in steps: on average half of it lasts while it takes hits (judgement)
        stats = {"Armor": _n(m.group(1)) / 2}
        if m.group(2):
            stats["Defense"] = _n(m.group(2)) / 2
        return [dict(kind="stats", stats=stats, seconds=_n(m.group(3)))]
    m = re.match(r"^Increases armor by " + NUM + r", and heals " + NUM + r" damage every time you take ranged or "
                 r"melee damage for " + NUM + r" sec$", r)
    if m:
        secs = _n(m.group(3))
        return [dict(kind="stats", stats={"Armor": _n(m.group(1))}, seconds=secs),
                dict(kind="absorb", absorb_per_hit=_n(m.group(2)), school="Physical", seconds=secs)]
    m = re.match(r"^Increases your melee and ranged damage by " + NUM + r" for " + NUM + r" sec\. Every time you hit "
                 r"a target, this bonus is reduced by " + NUM + r"$", r)
    if m:
        hits = _n(m.group(1)) / _n(m.group(3))
        return [dict(kind="damage", amount=_n(m.group(1)) * (hits + 1) / 2, school="Physical", targets=1)]
    m = re.match(r"^Increases your (?:melee and ranged )?attack power by " + NUM + r"(?:\. Effect lasts for| for) " + NUM +
                 r" sec", r, re.I)
    if m:
        return [dict(kind="stats", stats={"Attack power": _n(m.group(1))}, seconds=_n(m.group(2)))]
    m = re.match(r"^Increases attack power by " + NUM + r" and an additional " + NUM + r" every " + NUM +
                 r" sec\. Lasts " + NUM + r" sec$", r)
    if m:
        secs = _n(m.group(4))
        avg = _n(m.group(1)) + _n(m.group(2)) * (secs / _n(m.group(3))) / 2
        return [dict(kind="stats", stats={"Attack power": avg}, seconds=secs)]
    return _NEXT


def _use_3(r):
    """One group of use() rules: a list of effects, None to stop, or _NEXT."""
    m = re.match(r"^Increases resistances to all schools of magic by " + NUM + r" for " + NUM + r" sec$", r)
    if m:
        return [dict(kind="stats", stats={s: _n(m.group(1)) for s in ("Fire resistance", "Nature resistance",
                 "Frost resistance", "Shadow resistance", "Arcane resistance")}, seconds=_n(m.group(2)))]
    m = re.match(r"^Increases your spell resistances by " + NUM + r" for " + NUM + r" (sec|min)", r)
    if m:
        return [dict(kind="stats", stats={s: _n(m.group(1)) / 2 for s in ("Fire resistance", "Nature resistance",
                 "Frost resistance", "Shadow resistance", "Arcane resistance")}, seconds=_secs(m.group(2), m.group(3)))]
    m = re.match(r"^Increases your attack speed by " + NUM + r"% for " + NUM + r" sec$", r)
    if m:
        return [dict(kind="attack_speed", percent=_n(m.group(1)), seconds=_n(m.group(2)))]
    m = re.match(r"^Energizes a Paladin with light, increasing melee attack speed by " + NUM + r"% and spell casting "
                 r"speed by " + NUM + r"% for " + NUM + r" sec$", r)
    if m:
        return [dict(kind="attack_speed", percent=_n(m.group(1)), seconds=_n(m.group(3)))]
    m = re.match(r"^Increases your spell damage by up to " + NUM + r" and your healing by up to " + NUM + r" for " +
                 NUM + r" sec\. Every time you cast a spell, the bonus is reduced by " + NUM, r)
    if m:
        casts = _n(m.group(1)) / _n(m.group(4))
        return [dict(kind="stats", stats={"Spell power": _n(m.group(1)) / 2}, seconds=min(_n(m.group(3)),
                     casts * 1.5))]     # judgement: about one spell every 1.5 s while it lasts
    m = re.match(r"^Increases damage done by magical spells and effects by up to " + NUM + r",? and .* for " + NUM +
                 r" sec$", r)
    if m:
        return [dict(kind="stats", stats={"Spell power": _n(m.group(1))}, seconds=_n(m.group(2)))]
    m = re.match(r"^Decrease the armor of (?:the )?target by " + NUM + r" for " + NUM + r" (sec|min)$", r)
    if m:
        return [dict(kind="enemy_armor", amount=_n(m.group(1)), stacks=1, seconds=_secs(m.group(2), m.group(3)))]
    m = re.match(r"^Increases time between target's attacks by " + NUM + r"%.* for " + NUM + r" sec$", r)
    if m:
        return [dict(kind="enemy_slow", percent=_n(m.group(1)), seconds=_n(m.group(2)), targets=1)]
    m = re.match(r"^Spikes sprout from you causing " + NUM + r" (\w+) damage to attackers when hit\. Lasts " + NUM +
                 r" sec$", r)
    if m:
        return [dict(kind="damage", amount=_n(m.group(1)), school=m.group(2), targets=1, every="struck",
                     seconds=_n(m.group(3)))]
    m = re.match(r"^Melee attacks deal an additional " + NUM + r" (\w+) damage for " + NUM + r" sec$", r)
    if m:
        return [dict(kind="damage", amount=_n(m.group(1)), school=m.group(2), targets=1, every="hit",
                     seconds=_n(m.group(3)))]
    m = re.match(r"^Increases the critical hit chance of spells by " + NUM + r"% for " + NUM + r" sec$", r)
    if m:
        return [dict(kind="stats", stats={"Spell crit (1%)": _n(m.group(1))}, seconds=_n(m.group(2)))]
    m = re.match(r"^Channels " + NUM + SPAN + r" health into mana every " + NUM + r" sec for " + NUM + r" sec$", r)
    if m:
        n = _range(m.group(1), m.group(2)) * _n(m.group(4)) / _n(m.group(3))
        return [dict(kind="mana", amount=n), dict(kind="heal", amount=-n)]
    m = re.match(r"^Imbues your weapon with \w+, increasing your spell (?:critical strike chance|haste) by " + NUM +
                 r"% and the damage done by your (\w+) spells by up to " + NUM + r"$", r)
    if m:
        return None
    m = re.match(r"^Gives a chance on melee or ranged attack to apply an armor penetration effect on you for " + NUM +
                 r" sec, lowering the target's physical armor by " + NUM + r" to your own attacks\. The armor "
                 r"penetration effect can be applied up to (\d+) times", r)
    if m:
        return [dict(kind="enemy_armor", amount=_n(m.group(2)), stacks=int(m.group(3)) / 2, seconds=_n(m.group(1)))]
    return _NEXT


def use(rest):
    """Effects of a "Use:" line, or None."""
    r = re.sub(r"\.\s*Usable while Silenced$", "", rest.strip().rstrip("."))
    if CLASS_RX.search(r) and (re.search(r"\byour\b|\bpets?\b", r, re.I) or not re.search(r"\d", r)):
        return None
    r = ZONE_TAIL.sub("", r).rstrip(".")
    for part in (_use_1, _use_2, _use_3):
        got = part(r)
        if got is not _NEXT:
            return got
    return damage(r)


def in_points(effect, r):
    """The effect with a share of your maximum health ("Heals yourself for 15% of your maximum health") turned into
    health points at the encounter's maximum health (r["max_health"]; 0 when unknown, so the share counts nothing),
    and a stat_pct record into stats at the character's total (r["char"])."""
    if effect["kind"] == "stat_pct":
        total = (r.get("char") or {}).get(STAT_KEYS[effect["stat"]]) or 0.0
        return dict(effect, kind="stats", stats={effect["stat"]: effect["percent"] / 100 * total})
    pct = effect.get("amount_pct")
    stats = effect.get("stats") or {}
    if pct is None and "Health (%)" not in stats:
        return effect
    hp = r.get("max_health") or 0.0
    out = {k: v for k, v in effect.items() if k != "amount_pct"}
    if pct is not None:
        out["amount"] = pct / 100 * hp
    if "Health (%)" in stats:
        out["stats"] = {("Health" if k == "Health (%)" else k): (v / 100 * hp if k == "Health (%)" else v)
                        for k, v in stats.items()}
    return out
