"""Item lines whose tooltip leaves out a number the model needs, valued with an assumption and a wide error.

item_effects.parse asks read() first. Each rule returns the usual effect records (item_effects, item_effect_rules)
with judged_sd: the relative standard error of the value, which item_effects.rate_sd passes on to the score's margin.
The sizes of judged_sd are judgements: 0.5 where one number is assumed or taken from a Classic source, 0.7 where the
whole effect is a guess. Replace a rule's number and lower its judged_sd once a log of Forever shows it.

"Classic" below is the Classic client's spell data as classicdb.ch shows it (read 25 December 2026). Forever kept many
of those spells, but nobody has checked these.
"""
import re

from model.tooltip_numbers import number as _n

NUM = r"(\d[\d,]*(?:\.\d+)?)"
# The share of the hits on you that are spells (item_effects._struck_chance uses the same number).
SPELL_HITS = 0.15
# Damage per second of the one summoned creature that has been measured in Forever, the Emerald Dragon Whelp (level 57,
# model/guardians.py): 2.31 spits of 250 and 2.94 swings of about 60 in 15 s.
HELPER_DPS = 50.0


def _helper(dps, seconds, sd=0.7):
    return dict(kind="helper", dps=dps, seconds=seconds, judged_sd=sd)


def _reactive_disk(m):
    # Force Reactive Disk (18168): spell 22600 in Classic deals 25 Nature damage within 5 yards. Every block. What the
    # shield loses in durability is not counted.
    return [dict(kind="damage", amount=25.0, school="Nature", targets=4, trigger="block", chance=1.0, judged_sd=0.5)]


def _healing_received(m):
    # Seed of Eternity (278208). A heal with a 3.5 s cast gets the whole bonus and faster ones their share, so a healer
    # who casts without a break adds the bonus once per 3.5 s. Assumed: your healer casts on you half of that time.
    return [dict(kind="heal", amount=_n(m.group(1)) * _n(m.group(2)) / 3.5 * 0.5, judged_sd=0.5)]


def _spell_shield(m):
    # Thick Obsidian Breastplate (22196). Assumed: what comes in while the shield lasts is of the school that raised it.
    return [dict(kind="absorb", amount=(_n(m.group(3)) + _n(m.group(4))) / 2, school="Magic", seconds=_n(m.group(2)),
                 trigger="struck", chance=_n(m.group(1)) / 100 * SPELL_HITS, judged_sd=0.5)]


def _silence_caster(m):
    return [dict(kind="enemy_silence", seconds=_n(m.group(2)), targets=1, trigger="struck",
                 chance=_n(m.group(1)) / 100 * SPELL_HITS, judged_sd=0.5)]


def _judgement_heal(m):
    # Libram of Divinity (23201). Your own share only, and you are assumed to be one of the "nearby party members". A
    # Judgement every 10 s, as item_effects.rates counts them.
    return [dict(kind="heal", amount=(_n(m.group(1)) + _n(m.group(2))) / 2, per_s=1 / 10, judged_sd=0.5)]


def _barov(m):
    # Barov Peasant Caller (14022): the servants last 20 s and hit for 30 to 35 in Classic (warcraft.wiki.gg, read
    # 4 December 2026). Assumed: a swing every 2 s.
    return [_helper(_n(m.group(1)) * 32.5 / 2.0, 20.0)]


def _ancestor(m):
    # Defender of the Timbermaw (21326) and of the Barkskin (268873): no source has the Ancestor's numbers. Assumed: it
    # spends half of its time on the measured creature's damage and half on healing you for as much.
    seconds = _n(m.group(1))
    return [_helper(HELPER_DPS / 2, seconds),
            dict(kind="heal", amount=HELPER_DPS / 2 * seconds, judged_sd=0.7)]


def _short_helper(m):
    # Zarla's Snack Pouch (276744) says "for a short period of time", as the measured whelp's line does: 15 s.
    return [_helper(HELPER_DPS, 15.0)]


def _hound(m):
    # Dog Whistle (3456), a level 25 item. Assumed: half of the measured level 57 creature's damage.
    return [_helper(HELPER_DPS / 2, 60 * _n(m.group(1)))]


def _undead_corpse(m):
    # Spectral Essence (13544). It needs a corpse, so it counts at the share of Undead and never on a boss.
    return [dict(kind="heal", amount=(_n(m.group(1)) + _n(m.group(2))) / 2, only_vs="Undead", needs_corpse=True,
                 judged_sd=0.5)]


def _dragonkin_kill(m):
    # Shard and Bark of the Scale (17064, 278476). Every enemy of the pull dies once, and the line's 10 s limit holds.
    # Assumed: half of what the kills return comes too late in the pull to be of use.
    kind = "mana" if m.group(2).lower() == "mana" else "heal"
    return [dict(kind=kind, amount=_n(m.group(1)) / 2, only_vs=m.group(3), per_kill=True, judged_sd=0.7)]


def _strike_again(m):
    # Rumination (278218). Assumed: 5% of your swings miss, the game's miss chance against an enemy of your level.
    return [dict(kind="stats", stats={"Extra attack chance": 0.05 * _n(m.group(1)) / 100}, judged_sd=0.5)]


def _full_bags(m):
    # Warplate of Burden (278452). Assumed: your bags are full half of the time.
    return [dict(kind="stats", stats={m.group(1): _n(m.group(2)) / 2}, judged_sd=0.5)]


def _shrink(m):
    # Gnomish Shrink Ray (10716): spell 13003 in Classic lasts 20 s. Assumed: your armor and blocks already stop half of
    # what that attack power deals, so half of it counts. Its misfires are not counted.
    return [dict(kind="enemy_ap", amount=_n(m.group(1)) / 2, seconds=20.0, targets=1, judged_sd=0.5)]


def _reflect(m):
    # The reflectors (18634, 18638, 18639): all damage of that school for the time. What the caster takes is not counted.
    return [dict(kind="absorb", amount=10000.0, school=m.group(1), seconds=_n(m.group(2)), judged_sd=0.5)]


def _dispel_fear(m):
    # The Insignias. Assumed: you press it halfway through a fear.
    return [dict(kind="fear_immunity", share=0.5, seconds=600.0, judged_sd=0.5)]


def _night_or_day(m):
    # The base amount is in the item's stats. Assumed: half of your play is in each half of the day.
    return [dict(kind="stats", stats={"Spell power": _n(m.group(1)) / 2}, beyond_tokens=True, judged_sd=0.5)]


def _extra_in_biome(m):
    return [dict(kind="stats", stats={"Attack power": _n(m.group(2))}, zone_only=m.group(1), beyond_tokens=True)]


RULES = tuple((re.compile(rx, re.I), rule) for rx, rule in (
    (r"^When the shield blocks, it releases an electrical charge that damages all nearby enemies", _reactive_disk),
    (r"^Increases healing received by up to " + NUM + r" for " + NUM + r" sec$", _healing_received),
    (r"^When struck by a non-periodic damage spell you have a " + NUM + r"% chance of getting a " + NUM + r" sec spell "
     r"shield that absorbs " + NUM + r" to " + NUM + r" of that school of damage$", _spell_shield),
    (r"^When struck by a harmful spell, the caster of that spell has a " + NUM + r"% chance to be silenced for " + NUM
     + r" sec$", _silence_caster),
    (r"^Causes Judgement to heal all nearby party members for " + NUM + r" to " + NUM + r"$", _judgement_heal),
    (r"^Calls forth " + NUM + r" servants of the House Barov", _barov),
    (r"^Calls forth a \w+ Ancestor to fight at your side and heal you for " + NUM + r" sec$", _ancestor),
    (r"^Calls forth a Black Dragon Whelp to protect you in battle for a short period of time$", _short_helper),
    (r"^Summons a tracking hound that will protect you for " + NUM + r" min$", _hound),
    (r"^Releases the spirit from an Undead corpse .* restoring " + NUM + r" to " + NUM + r" Health$", _undead_corpse),
    (r"^Restores " + NUM + r" (Mana|Health) when you kill an? (\w+) that gives experience$", _dragonkin_kill),
    (r"^Misses with \w+ have a " + NUM + r"% chance to strike again$", _strike_again),
    (r"^Increases (Strength|Stamina|Agility) by " + NUM + r" while carrying a full inventory$", _full_bags),
    (r"^Shrinks the target reducing their attack power by " + NUM, _shrink),
    (r"^Reflects (\w+) spells back at their caster for " + NUM + r" sec$", _reflect),
    (r"^Dispels all [\w ,]*Fear\b", _dispel_fear),
    (r"^Removes all movement impairing effects and all effects which cause loss of control", _dispel_fear),
    (r"^Increases healing done by up to [\d,]+ and damage done by up to " + NUM + r" for all magical spells and "
     r"effects\. This effect is doubled (?:at Night|during the Day)$", _night_or_day),
    (r"^\+[\d,]+ Attack Power\. In ([\w ]+?) areas, gain an additional " + NUM + r" Attack Power$", _extra_in_biome),
))
# Lines with a plain stat that fpl_items reads by itself and an extra that only read() knows.
EXTRA = re.compile(r"doubled (?:at Night|during the Day)|In [\w ]+ areas, gain an additional", re.I)


def read(rest):
    """Effect records for a line's text after its label, or None when no rule here is for it."""
    text = rest.strip().rstrip(".")
    for rx, rule in RULES:
        m = rx.search(text)
        if m:
            return rule(m)
    return None
