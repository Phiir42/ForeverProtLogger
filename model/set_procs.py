"""Proc rates of set bonuses whose tooltip gives none, by the wording of the bonus.

config/proc_rates.yaml is keyed by item, and a set bonus belongs to no single item, so its rates are kept here.
item_effects.parse asks fill() for each "Set:" line. Fields:
- swing_ppm: procs a minute of white swings. A landed white swing rolls swing_ppm x weapon speed / 60. Holy Strike and
  a seal's extra hit do not roll.
- cast_chance: chance per cast of an instant ability that costs mana (Judgement of Fury, Consecration, Holy Shield).
- chance and cooldown_s: chance per enemy swing that hurts you, and the seconds after a proc without another.

Source: wowsims/forever (MIT licence, commit 81ff9b7, read 25 December 2026). EV-<n> is a file in its docs/evidence,
with rates counted in public Warcraft Logs reports. No set here has been worn in Chris's own logs.
"""
import re

RATES = (
    # Lightforge Armor (5), Soulforge Armor (4) and two shaman sets, trigger spell 450625. Counted on 1,033 players:
    # 1.00 a minute on 75,321 landed white swings (0.96 to 1.03) and 1.00 on 404,779 casts that cost mana (0.98 to
    # 1.02), which is 2.5% per instant cast (Judgement 2.48%, Consecration 2.45%, Holy Shield 2.48%). Holy Strike had
    # none in 88,222 casts and Hammer of Wrath none in 20,945.
    (re.compile(r"^Chance on melee autoattack and spellcast to increase your damage and healing done by magical spells "
                r"and effects by up to 65 for 10 sec"),
     dict(swing_ppm=1.0, cast_chance=0.025, rate_source="measured", rate_note="wowsims/forever EV-0144")),
    # Battlegear of Valor (5) and Battlegear of Heroism (4), trigger spell 450587. 16 wearers, 21,667 swings: 0.94 a
    # minute (0.87 to 1.01), white swings only. wowsims uses 1, as here.
    (re.compile(r"^Chance on melee attack to heal for 88 to 132"),
     dict(swing_ppm=1.0, rate_source="measured", rate_note="wowsims/forever EV-0144")),
    # Deathbone Guardian (3), trigger spell 1299743. The client's spell data; nobody has counted it in logs.
    (re.compile(r"^Grants a chance when struck in combat to increase damage and healing done by magical spells and "
                r"effects by up to 70 for 10 sec"),
     dict(chance=0.15, cooldown_s=60.0, rate_source="client data", rate_note="wowsims/forever, spell 1299743")),
)


def fill(line, record):
    """The effect record of a set bonus with its known rate, or unchanged when the table has no row for the line (the
    text after the "(n) Set: " label)."""
    if record["kind"] == "none" or record.get("rate_source"):
        return record
    row = next((rate for rx, rate in RATES if rx.search(line)), None)
    return {**record, **row} if row else record


def swing_and_cast_rate(effect, r, cooldown):
    """Procs a second of an effect with swing_ppm, at item_effects.rates()' event rates. cooldown: its seconds of combat."""
    raw = r["swings"] * min(1.0, effect["swing_ppm"] * r["weapon_speed"] / 60)
    raw += r["spell_casts"] * effect.get("cast_chance", 0.0)
    return raw / (1 + raw * cooldown)
