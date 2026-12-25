"""Explain why a tooltip line has no value in the modeled fight."""

import re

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
                      r")\b(?! damage)|\b\d+ [Ee]nergy\b|\byour energy\b|\benergy cost|\b(?:pets?|Rage|Cat "
                      r"Form|Bear Form|Travel Form|Moonkin Form|Rogue|"
                      r"Druid|Hunter|Mage's|Priest|Shaman|Warlock|Warrior)\b")
# Paladin abilities a line changes that the gear model has no channel for (the rotation and event simulators play
# them, but no swap stat carries a change to them).
PALADIN_RX = re.compile(r"\b(?:Hammer of Justice|Seal spells|Seal of the Crusader|Judgement of the Crusader|"
                        r"Judgement|Flash of Light|Holy Light|Holy Shock|Repentance|Cleanse|Purify|Seal of|"
                        r"Lay on Hands|Divine|Blessings?|Consecration|Exorcism|Hammer of Wrath|Righteous|Aura|"
                        r"Turn Undead|Forbearance|Judgements)\b")

NO_VALUE = (
    (re.compile(r"doubled while in or on Water", re.I), "the base amount is in the item's stats; more only on water"),
    (re.compile(r"in the Battle Ring and The Maul", re.I), "only in Dire Maul's arena"),
    (re.compile(r"duration of all Blessings", re.I), "Blessings already last longer than a pull; recast time only"),
    (re.compile(r"(?:Your Flash of Light and Holy Light spells|Your casts of Greater Heal, Healing "
                r"Touch, Healing Wave, "
                r"or Holy Light)", re.I),
     "procs from Flash of Light or Holy Light, which your simulated pulls don't cast"),
    (re.compile(r"\byour (?:Arcane|Fire|Frost|Shadow|Nature) spells|(?:Frost|Fire|Shadow|Arcane|Nature) "
                r"and (?:Frost|Fire|"
                r"Shadow|Arcane|Nature) spell damage", re.I), "school you don't cast"),
    (re.compile(r"\b(?:Charms?|chicken|knocking you both away|Knockback|unable to move|preventing all actions|"
                r"Disorient|Disease effects|Dispel 1 beneficial|Slows nearby enemies)\b", re.I),
     "control or utility the model doesn't play"),
    (re.compile(r"\b(?:experience gained|walk on water|melee attack range|Disenchant|full inventory|if you are not "
                r"worthy|Misses with)\b", re.I), "utility outside a fight"),
    (re.compile(r"\b(?:your healing spells|Healing spells have|your heals on others|magical heals provide|"
                r"healing received|grant an ally|Increases healing done (?:by magical spells and "
                r"effects |by spells and "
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
NO_NUMBER = (re.compile(r"^[^\d]*$"), "no number in the tooltip (the effect's size is in its triggered spell)")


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
