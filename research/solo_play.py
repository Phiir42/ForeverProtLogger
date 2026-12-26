"""What to wear and press when you play alone: the gear and orders that kill fastest, recovery included.

    python -m research.solo_play enemies LOG... [--out FILE]
    python -m research.solo_play advice [--pause 20 300] [--out FILE]

`enemies` measures the ordinary outdoor enemies in combat logs and writes inputs/solo-enemies.json. `advice` reads that
file, the newest export, the save and the installed orders, and writes a Markdown report. Nothing in the game changes.
Method, assumptions and limits: research/docs/solo-play.md.
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field, replace
import json
import math
import multiprocessing
from pathlib import Path
import random
import re
from statistics import fmean, median, stdev

from model import ability_formulas as af
from model import enchants, item_effects, model_modes, pull_rules
from model import pull_sim as ps
from pipeline import aura_comparison, fpl_common, fpl_sv, gear_trials, history_store, item_events, kit_spells
from pipeline import locations, priority_comparison, pull_replay, run_predictions, seal_comparison, sim_pool
from pipeline import rotation_character as rt
from pipeline.cooldown_runs import CONTINENTS
from pipeline.generated import write_atomic
from pipeline.replay_experiment import load_orders

GATHER = 5.            # seconds to reach each further enemy of a pull, an assumption
RETRIBUTION, DEVOTION = "Retribution", "Devotion"
RANK_1 = f"{ps.GROUND} (Rank 1)"
COSTLY = ps.GROUND, RANK_1, ps.HAMMER, ps.EXORCISM, ps.HOLY_WRATH
RIGHTEOUS = "Seal of Righteousness"
KINGS, MIGHT, WISDOM = "Blessing of Kings", "Blessing of Might", "Blessing of Wisdom"
ENEMIES = locations.INPUTS / "solo-enemies.json"

# Outdoor enemies. 363 of them in 12 logs of November and December 2026 (levels 45 to 55) had a median health of 4,495
# at level 54 and 4.25% more a level. Their hits before armor grew 4.6% a level.
HEALTH_54, HEALTH_GROWTH, HIT_GROWTH = 4495., .0425, .046
# The simulator takes too little damage alone: 115 a fight against 133 in the logs, over 111 fights of 9 to 18 December
# 2026 replayed with the casts made (enemies 6 or more levels below you). Every enemy hits this much harder here. It
# closes a third of the gap in those fights (121), where absorbs take most of it, and all of it in the 8 fights near
# your level (308 against 302, one standard error 47). Raising spell damage as well is an assumption.
UNDERSTATED = 133 / 115
ORDINARY = .7, 1.3     # share of that health an ordinary enemy has. Elites have two to three times as much
LEAST_LEVEL = 45
# Enemies you meet: up to this many levels below you. A judgement
BELOW = 3

# The route. All judgements but the two measured recovery rates
FIGHTS = 12            # fights in a row, starting rested
PACK_SHARE = .25       # share of the fights with 2 or 3 enemies
CHAINS = 120           # routes a plan plays in one set of random rolls
HEALTH_RATE = 13.7     # health a second out of combat, measured at level 54
DRINK = 79.8           # mana a second while sitting: Moonberry Juice's tooltip, the drink he carries
FOOD = 55.8            # health a second while sitting: Spotted Yellowtail's tooltip, the food he carries
DEATH_SECONDS = 210.   # median time from the owner's death to his next fight (6 cases). The reserve limits deaths

# Cannibalize, from its tooltip: 7% of maximum mana and health every 2 s for 10 s on a humanoid's or undead's corpse.
CANNIBALIZE, FEED_SECONDS, FEED_COOLDOWN, FED = "Cannibalize", 10., 120., .35
CORPSES = .5           # share of the fights that leave such a corpse, an assumption

# Seal of Righteousness, from its tooltips of rank 6 and 7: a swing deals K/87 + 0.0765 spell power with the fastest
# weapon and K/25 + 0.12 with the slowest, so K/100 for each second of speed.
FASTEST = 100 / 87
JUDGED_POWER = .429

# The reserve. Judgements. It is measured without your emergency buttons and heals, which come on top of it
STRESSED = 200         # fights with unexpected enemies, for each of the two kinds of fight
SAMPLED = 25           # routes whose fights give the mana and health these fights start with
UNEXPECTED = 2, 1      # enemies that join a fight against one enemy, and one against a pack
LOWEST = .20           # health left in the worst of 20 such fights
DEATHS = .01

# A change must save this share of the time you spend fighting and sitting, in two sets of random rolls, and stand two
# standard errors clear of zero. A judgement: the simulator's own error is larger, so a smaller gain is no reason to
# change what you do
WORTH = .01
ROUNDS = 6


# Enemies


def usual_health(level):
    return HEALTH_54 * math.exp(HEALTH_GROWTH * (level - 54))


def outdoor_zones(path):
    """Names of the zones of a combat log that are not instances."""
    pattern = re.compile(r'ZONE_CHANGE,(\d+),"([^"]*)"')
    with open(path, encoding="utf-8", errors="replace") as lines:
        found = [m for line in lines if "ZONE_CHANGE" in line and (m := pattern.search(line))]
    return {m[2] for m in found if int(m[1]) in CONTINENTS}


def measured(rows):
    """The ordinary enemies of history rows that swung at you at least three times."""
    out = []
    for row in rows:
        for e in row["enemies"]:
            level, times = e.get("level") or 0, e["swing_times"]
            if level < LEAST_LEVEL or not e["hp"] or not e["raw"] or len(times) < 3:
                continue
            if not ORDINARY[0] <= e["hp"] / usual_health(level) <= ORDINARY[1]:
                continue
            gaps = [b - a for a, b in zip(times, times[1:]) if b > a]
            speed = min(3.5, max(1., median(gaps))) if gaps else 2.
            end = e["health_events"][-1][0] if e["health_events"] else row["seconds"]
            spells = sum(hit[1] for hit in e["other"]) + sum(hit[1] for hit in e["magic"])
            out.append(dict(name=e["name"], level=level, hp=e["hp"], raw=e["raw"],
                            armor=e["armor"] or af.mob_armor(level), speed=speed,
                            uptime=min(1., (len(times) - 1) * speed / max(1., times[-1] - times[0])),
                            other=spells / max(3., end - e["first"])))
    return out


def scan(paths, cfg):
    out = []
    for path in paths:
        zones = outdoor_zones(path)
        if zones:
            out += measured(r for r in history_store.scan(path, cfg, zones) if r["zone"] in zones)
    return out


def at_level(enemy, level):
    """The enemy moved to another level, with its health, hits and armor scaled as outdoor enemies grow."""
    old = enemy["level"]
    hits = math.exp(HIT_GROWTH * (level - old))
    return dict(enemy, level=level, hp=enemy["hp"] * usual_health(level) / usual_health(old), raw=enemy["raw"] * hits,
                other=enemy["other"] * hits, armor=enemy["armor"] * af.mob_armor(level) / af.mob_armor(old))


def mob(enemy, arrive):
    # Spell damage lands every 8 s. As a steady stream it would set every cast back without end.
    hits = tuple((arrive + 8. * k, 8. * enemy["other"] * UNDERSTATED) for k in range(1, 100)) if enemy["other"] else ()
    return ps.Mob(level=enemy["level"], name=enemy["name"], hp=enemy["hp"], armor=enemy["armor"],
                  swing=enemy["raw"] * UNDERSTATED,
                  speed=enemy["speed"], swing_uptime=max(.05, enemy["uptime"]), arrive=arrive, other_hits=hits,
                  creature_type=enemy.get("type"))


def meet(rng, enemies, level, count, first=0.):
    """count enemies near your level that arrive within two seconds of each other."""
    times = [first] + sorted(first + rng.uniform(0, 2) for _ in range(count - 1))
    return tuple(mob(at_level(rng.choice(enemies), level - rng.randint(0, BELOW)), t) for t in times)


# Plans and the character


@dataclass(frozen=True)
class Play:
    """What you press in one kind of fight."""
    order: tuple
    aura: str
    opener: str = ps.CRUSADER
    reserve: bool = False      # Consecration leaves Holy Shield's mana
    spare: float = 0.          # share of your mana that Consecration and Hammer of Wrath must leave


@dataclass(frozen=True)
class Plan:
    """What you press against one enemy and against a pack, and the shares of mana and health under which you sit."""
    one: Play
    pack: Play
    drink: float = .3
    eat: float = .6
    blessing: str = KINGS
    feed: float = 0.       # Cannibalize after a fight when mana or health is under this share. 0 never
    gift: str = WISDOM     # your blessing on a partner


@dataclass(frozen=True)
class Partner:
    """A priest who fights beside you: damage on your target while not healing you, and heals on you alone. Both spend one
    mana pool, carried from fight to fight. Your partner is never attacked here; Result.at_risk counts the seconds an
    enemy would rather attack your partner."""
    healer: ps.Healer          # sized for your health (pull_healer.sized_for)
    mana: float
    dps: float                 # damage a second on your target while attacking
    cleave: float              # and on each other enemy
    price: float               # mana a point of that damage costs
    wand: float                # damage a second without mana
    delay: float               # seconds from your first contact to your partner's first damage
    regen: float               # mana a second between fights, standing
    active: float              # mana a second during a fight
    drink: float               # mana a second while sitting
    sits: float                # share of mana under which your partner sits down to drink
    saves: float = .2          # share of mana kept for heals: below it your partner only uses the wand
    hits: float = .5           # attacks a second that Judgement of Wisdom can answer
    gifts: dict = field(default_factory=dict, compare=False)     # {your blessing: mana a second it adds}
    hot_cast: float = 1.5      # seconds a heal over time takes


@dataclass(frozen=True)
class Use:
    """An item you use when a fight starts and it is ready: damage each reached enemy takes over some seconds."""
    name: str
    cooldown: float
    damage: float
    seconds: float
    targets: int


@dataclass(frozen=True)
class Righteous:
    """Seal of Righteousness from its tooltip: Holy damage of a swing grows with the weapon's speed."""
    base: float           # damage a swing for each second of weapon speed, without spell power
    judged: float         # Judgement's damage without spell power

    def values(self, speed):
        share = .0765 + (.12 - .0765) * (min(4., max(FASTEST, speed)) - FASTEST) / (4. - FASTEST)
        return dict(SOF_BASE=self.base * speed, C_SOF=share, JOF_BASE=self.judged, C_JOF=JUDGED_POWER)


@dataclass(frozen=True)
class Kit:
    """Your character and what it meets. The setup has no aura and the blessing of the export."""
    setup: ps.Setup
    devotion: float
    enemies: tuple
    uses: tuple = ()
    pause: float = 20.
    joins: tuple = (10., 25.)     # when unexpected enemies join a fight against one enemy, and one against a pack
    health_rate: float = HEALTH_RATE
    drink: float = DRINK
    food: float = FOOD
    size: int = 0                 # enemies in every fight of a route. 0 mixes single enemies with packs of 2 or 3
    gather: float = 0.            # seconds to reach each enemy of a fight after the first. They count as fighting
    apart: int = 0                # single enemies standing gather seconds apart, with the pause after each such group
    blessings: dict = field(default_factory=dict, compare=False)     # {blessing: what it changes on the sheet}
    righteous: Righteous | None = None
    corpses: float = 0.           # share of the fights that leave a corpse for Cannibalize. 0 without the racial
    counts: tuple = ()            # numbers of enemies to draw a fight's from, instead of PACK_SHARE
    pauses: tuple = ()            # seconds between fights to draw from, instead of pause
    elites: tuple = ()            # elite enemies, and the share of the single fights that are against one of them
    elite_share: float = 0.
    partner: Partner | None = None

    def blessed(self, blessing):
        delta = self.blessings.get(blessing)
        return replace(self, setup=gear_trials.changed(self.setup, delta, 1)) if delta else self

    def sheet(self, aura, righteous=False):
        s = self.setup
        if righteous:
            s = replace(s, values=s.values | self.righteous.values(s.char.get("W_SPEED") or s.char["SPEED"]), lf_share=0.)
        if aura == RETRIBUTION:
            return replace(s, values=dict(s.values, RET=True))
        return replace(s, char=dict(s.char, ARMOR=s.char["ARMOR"] + self.devotion))


def righteous_seal(ch):
    """The learned Seal of Righteousness, or None. Its tooltip already counts the snapshot's spell power."""
    text = (ch.spells.get(RIGHTEOUS) or {}).get("tooltip") or ""
    swing = re.search(r"additional ([\d,]+) to ([\d,]+) Holy damage", text)
    judged = re.search(r"will cause ([\d,]+) to ([\d,]+) Holy damage", text)
    if not swing or not judged:
        return None
    power = ch.snap["stats"]["GetSpellBonusDamage"][1]
    low, high, least, most = (float(x.replace(",", "")) for x in (*swing.groups(), *judged.groups()))
    grows = ((high - low) - (.12 - .0765) * power) / (4. - FASTEST)
    return Righteous(grows, (least + most) / 2 - JUDGED_POWER * power)


def blessings(ch, setup):
    """{blessing: what wearing it changes on the setup's sheet} for the ones you know. The sheet has your Kings or no
    blessing (planned_sheet)."""
    known = steps_of_setup(ch, setup)
    base = {n: s[1] for n, s in zip(("Strength", "Agility", "Stamina", "Intellect", "Spirit"), ch.snap["stats"]["UnitStat"])}
    on = setup.values["KINGS"]
    # 'known' multiplies item points by Kings where it is on, so the points here are those without it.
    share = {k: v / on * (1 - 1.1) / 1.1 for k, v in base.items()} if on > 1 else {}
    bare = item_events.sheet_delta(known, share)
    out = {KINGS: {}} if on > 1 else {}
    for name, pattern, stat in ((MIGHT, r"attack power by (\d+)", "Attack power"),
                                (WISDOM, r"(\d+) mana every 5", "MP5")):
        found = re.search(pattern, (ch.spells.get(name) or {}).get("tooltip") or "")
        if found:
            out[name] = model_modes.plus(bare, item_events.sheet_delta(known, {stat: float(found[1])}))
    return out


def solo_kit(data, db, consts, enemies, sheet="buff_independent"):
    """(the Kit with only your own buffs, its rotation_character.Character). The sheet "planned" adds a priest's
    Fortitude."""
    ch = rt.Character(data, db, consts, sheet)
    level = ch.char["LEVEL"]
    setup = pull_replay.event_setup(ch, dict(ch.fight, MOB_LVL=level - 1, MOB_ARMOR=af.mob_armor(level - 1), N_MOBS=1))
    spells, fields = seal_comparison.seal_setup(ch)
    try:
        spells[ps.JUSTICE] = kit_spells.justice_rule(ch)
    except ValueError:
        pass                      # not learned, so no plan can use it
    for name, spell in ((ps.EXORCISM, kit_spells.exorcism_spell(ch)), (ps.HOLY_WRATH, kit_spells.holy_wrath_spell(ch))):
        if spell and any(e.get("type") in ("Undead", "Demon") for e in enemies):
            spells[name] = spell
    worn = aura_comparison.worn_devotion(ch, setup) or 0.
    setup = replace(setup, char=dict(setup.char, ARMOR=setup.char["ARMOR"] - worn),
                    values=dict(setup.values, RET=False), spells={**setup.spells, **spells}, **fields)
    devotion = aura_comparison.devotion_armor(ch)
    if not devotion:
        raise fpl_common.Stop("The export has no Devotion Aura to compare with.")
    righteous = righteous_seal(ch)
    if righteous:
        setup.spells[RIGHTEOUS] = ps.Spell(cost=ch.spells[RIGHTEOUS]["mana_cost"], gcd=setup.spells[ps.FURY].gcd)
    kit = Kit(setup, devotion, tuple(enemies), blessings=blessings(ch, setup), righteous=righteous,
              corpses=CORPSES if CANNIBALIZE in ch.spells else 0.)
    parts = [effects_of(r, kit) for r in data["items"]["equipped"]]
    stats = {k: v for k, v in model_modes.plus(*(p.stats for p in parts)).items() if k in steps_of(ch, kit)}
    return replace(kit, setup=with_stats(ch, kit, stats), uses=tuple(u for p in parts for u in p.uses)), ch


def installed_plan(orders, setup):
    def play(band, aura):
        order, reserve = orders[band]["threat"]
        return Play(tuple(n for n in order if n in setup.spells and n != ps.CRUSADER), aura, reserve=reserve)
    return Plan(play("1 attacker", RETRIBUTION), play("2-4 attackers", DEVOTION))


# Fights


def _with_use(mobs, use):
    """The enemies with the item's damage on them, two seconds apart from the third second of the fight."""
    ticks = max(1, round(use.seconds / 2))
    out = []
    for i, m in enumerate(mobs):
        times = tuple(t for t in (3. + 2 * k for k in range(ticks)) if t > m.arrive) if i < use.targets else ()
        each = use.damage / ticks
        out.append(replace(m, party=ps.PartyDamage(times, tuple(each * (k + 1) for k in range(len(times))),
                                                   times[-1], 0.)) if times else m)
    return tuple(out)


def _helped(enc, partner, mana, share=1.):
    """The encounter with the partner's damage, for the share of the time not spent healing, and heals."""
    rich = mana > partner.saves * partner.mana
    rate, others = (partner.dps, partner.cleave) if rich else (partner.wand, 0.)
    able = mana > partner.healer.heal_mana * partner.mana
    return replace(enc, group_dps=rate * share, group_cleave_dps=others * share, group_delay=partner.delay, top_threat_share=1., healer_attacked=False,
                   healer=partner.healer if able else None)


def helped(partner, pull, result, mana, gift=0.):
    """(the partner's mana after the fight, seconds spent healing)."""
    state = pull.healer
    healing = state.casts["heal"] * partner.healer.cast + state.casts["hot"] * partner.hot_cast if state else 0.
    enc = pull.enc
    dealt = max(0., math.fsum(m.hp for m in enc.mobs) - math.fsum(result.damage_by_source.values()))
    paid = dealt * partner.price if mana > partner.saves * partner.mana else 0.
    judged = next((t for t, name, *_ in result.casts if name in ps.JUDGEMENTS), result.seconds)
    returned = 0.
    if any(end > 0 for end in pull.wis_end):
        returned = (result.seconds - judged) * partner.hits * pull_rules.WISDOM_JUDGED_CHANCE * pull.setup.wisdom_judged_mana
    spent = paid + result.healing.get("healer_mana", 0.) * partner.mana
    return min(partner.mana, max(0., mana - spent + returned + (partner.active + gift) * result.seconds)), healing


NEVER = 1e9             # seconds, later than any fight ends


def _beside(kit, play, mobs, *rest):
    """fight() when an item's damage and a partner's run together. The simulator plays one or the other, so each enemy
    starts without the health that the item takes before it dies: the time of its death stays right, and its health
    before that is a little low."""
    def taken(ends):
        return [m.party.delivered(end) if m.party else 0. for m, end in zip(mobs, ends)]
    ends = [NEVER] * len(mobs)
    for _ in range(6):
        pull, result = fight(kit, play, tuple(replace(m, hp=max(1., m.hp - x), party=None)
                                              for m, x in zip(mobs, taken(ends))), *rest)
        died = {i: at for at, i, *_ in result.deaths}
        seen = [died.get(i, NEVER) for i in range(len(mobs))]
        if taken(seen) == taken(ends):
            break
        ends = seen
    return pull, result


def fight(kit, play, mobs, mana, health, cooldowns, seed, partner_mana=None):
    """(Pull, Result) of one fight. The opening seal is cast before it when the mana allows. A partner opens with
    partner_mana, all of it by default."""
    if kit.partner and any(m.party for m in mobs):
        return _beside(kit, play, mobs, mana, health, cooldowns, seed, partner_mana)
    # The simulator plays Righteousness as Fury with other damage and no absorb. Both cost the same.
    righteous = RIGHTEOUS in play.order
    if righteous:
        order, opener = (tuple(ps.FURY if n == RIGHTEOUS else n for n in names) for names in (play.order, (play.opener,)))
        play = replace(play, order=order, opener=opener[0])
    sheet = kit.sheet(play.aura, righteous)
    cost = sheet.spells[play.opener].cost
    sealed = mana >= cost
    start = ps.Start(mana=mana - cost * sealed, seal=play.opener if sealed else None, health=health,
                     cooldowns=cooldowns, since_spend=ps.AURA_GCD if sealed else None)
    template = pull_replay.described_pull(sheet, dict(MOB_SPEED=2., MOB_LVL=1, MOB_ARMOR=0, MOB_RAW_HIT=1), 1, 20.)[1]
    enc = replace(template, mobs=mobs, max_seconds=900., behind_share=ps.band_behind(len(mobs)))
    policy = priority_comparison.policy_for(play.order, play.reserve, sheet.spells)
    if play.spare:
        policy.reserve.update({n: max(policy.reserve.get(n, 0.), play.spare * sheet.char["MANA"]) for n in COSTLY})
    partner = kit.partner
    if partner:
        partner_mana = partner.mana if partner_mana is None else partner_mana
        alone, enc = enc, _helped(enc, partner, partner_mana)
    pull = ps.Pull(sheet, enc, start, policy, seed=seed)
    result = pull.run()
    if partner and pull.healer and result.died_at is None:
        # A heal takes the time of an attack. The first run says how much, the second plays with what is left.
        busy = helped(partner, pull, result, partner_mana)[1]
        if busy:
            enc = _helped(alone, partner, partner_mana, 1 - min(.9, busy / result.seconds))
            pull = ps.Pull(sheet, enc, start, policy, seed=seed)
            result = pull.run()
    if result.died_at is None and len(result.deaths) != len(mobs):
        raise ValueError(f"A fight did not end within {enc.max_seconds:g} s.")
    return pull, result


def route(kit, plan, seed, watch=None):
    """One route of FIGHTS fights with your mana, health and cooldowns carried along. each is the seconds of fighting,
    sitting and dying for each fight won, without the pauses. starts holds the mana and health at each fight's start.
    watch(opening mana, pull, result) sees every fight."""
    rng = random.Random(seed)
    kit = kit.blessed(plan.blessing)
    top = kit.setup.char
    mana, health, cooldowns = top["MANA"], top["HP"], {}
    partner = kit.partner
    theirs = partner.mana if partner else 0.
    gift = partner.gifts.get(plan.gift, 0.) if partner else 0.
    paused = risk = healed = 0.
    lows, partners = [], []
    seconds = sitting = 0.
    won, starts, lengths = 0, [], {1: [], 2: []}
    fights = FIGHTS - FIGHTS % max(1, kit.apart)
    for n in range(fights):
        # Drawn before anything the plan decides, so every plan meets the same enemies.
        count = kit.size or (rng.choice(kit.counts) if kit.counts else
                             rng.choice((2, 3)) if rng.random() < PACK_SHARE else 1)
        elite = kit.elite_share and count == 1 and rng.random() < kit.elite_share
        mobs = meet(rng, kit.elites if elite else kit.enemies, top["LEVEL"], count)
        pause = rng.choice(kit.pauses) if kit.pauses else kit.pause
        corpse = rng.random() < kit.corpses
        if n:
            if partner and health < top["HP"]:
                # Your partner heals you on the way, down to the mana kept back.
                full = partner.healer.heal_mana * partner.mana / fmean(partner.healer.size)     # mana for all your health
                share = min(1 - health / top["HP"], max(0., theirs - partner.saves * partner.mana) / full)
                if health < plan.eat * top["HP"]:
                    health, theirs = health + share * top["HP"], theirs - share * full
            if (mana < plan.drink * top["MANA"] or health < plan.eat * top["HP"]
                    or partner and theirs < partner.sits * partner.mana):
                sat = max((top["MANA"] - mana) / kit.drink, (top["HP"] - health) / kit.food,
                          (partner.mana - theirs) / partner.drink if partner else 0.)
                mana, health = top["MANA"], top["HP"]
                theirs = partner.mana if partner else 0.
                cooldowns = {k: left - sat for k, left in cooldowns.items()}
                seconds, sitting = seconds + sat, sitting + sat
        starts.append((mana, health, theirs) if partner else (mana, health))
        for use in kit.uses:
            if cooldowns.get(use.name, 0.) <= 0:
                mobs = _with_use(mobs, use)
                cooldowns = {**cooldowns, use.name: use.cooldown}
        spells = {k: left for k, left in cooldowns.items() if left > 0 and k in kit.setup.spells}
        pull, result = fight(kit, plan.one if count == 1 else plan.pack, mobs, mana, health, spells, seed * 100 + n,
                             *((theirs,) if partner else ()))
        if watch:
            watch(mana, pull, result)
        lows.append(0. if result.died_at is not None else result.lowest_share)
        lengths[min(count, 2)].append(result.seconds)
        seconds += result.seconds + kit.gather * (count - 1)
        if result.died_at is not None:
            seconds += DEATH_SECONDS
            mana, health, cooldowns, theirs = top["MANA"], top["HP"], {}, partner.mana if partner else 0.
            continue
        won += 1
        items = {k: left for k, left in cooldowns.items() if k not in kit.setup.spells}
        ate = (corpse and cooldowns.get(CANNIBALIZE, 0.) <= pull.now
               and (result.mana_end < plan.feed * top["MANA"] or pull.health < plan.feed * top["HP"]))
        rest = (kit.gather if kit.apart and (n + 1) % kit.apart else pause) + ate * FEED_SECONDS
        paused += rest - ate * FEED_SECONDS
        if partner:
            theirs, busy = helped(partner, pull, result, theirs, gift)
            partners.append(theirs / partner.mana)
            theirs = min(partner.mana, theirs + (partner.regen + gift) * rest)
            risk, healed = risk + result.at_risk, healed + busy
        # Spirit gives mana again five seconds after the last cast.
        idle = max(0., rest - max(0., 5. - (pull.now - pull.last_spend)))
        mana = min(top["MANA"], result.mana_end + pull.base_mps * rest + pull.spirit_mps * idle
                   + ate * FED * top["MANA"])
        health = min(top["HP"], pull.health + kit.health_rate * rest + ate * FED * top["HP"])
        if ate:
            seconds, sitting = seconds + FEED_SECONDS, sitting + FEED_SECONDS
            items[CANNIBALIZE] = FEED_COOLDOWN + pull.now
        cooldowns = {k: left - pull.now - rest for k, left in (items | pull.ready).items()}
    return dict(each=seconds / max(won, 1), sitting=sitting / fights, died=fights - won, starts=starts,
                one=lengths[1], pack=lengths[2], paused=paused / fights, lows=lows, risk=risk / fights,
                healed=healed / fights, partners=partners)


def routes(kit, plan, rolls):
    return [route(kit, plan, rolls * 1_000_003 + c) for c in range(CHAINS)]


def stressed(kit, plan, rolls=0):
    """(health share left in the worst of 20 fights, share of deaths) for the worse of the two kinds of fight, when
    unexpected enemies join halfway. You start with the mana and health the plan has at the start of a fight."""
    out = []
    starts = [s for c in range(SAMPLED) for s in route(kit, plan, rolls * 1_000_003 + 500_000 + c)["starts"]]
    kit = kit.blessed(plan.blessing)
    top = kit.setup.char
    packs = tuple(n for n in kit.counts if n > 1) or (2, 3)
    for play, extra, when, pack in ((plan.one, UNEXPECTED[0], kit.joins[0], False),
                                    (plan.pack, UNEXPECTED[1], kit.joins[1], True)):
        if kit.size and pack != (kit.size > 1):
            continue
        lows, died = [], 0
        for n in range(STRESSED):
            rng = random.Random(rolls * 7_000_003 + n)
            mobs = meet(rng, kit.enemies, top["LEVEL"], kit.size or (rng.choice(packs) if pack else 1))
            mobs += meet(rng, kit.enemies, top["LEVEL"], extra, when)
            yours, health, *theirs = starts[n % len(starts)]
            _, result = fight(kit, play, mobs, yours, health, {}, rolls * 7_000_003 + n, *theirs)
            lows.append(0. if result.died_at is not None else result.lowest_share)
            died += result.died_at is not None
        out.append((sorted(lows)[STRESSED // 20], died / STRESSED))
    return min(low for low, _ in out), max(died for _, died in out)


def keeps(found):
    """Whether what stressed() found is the reserve asked for."""
    return found[0] >= LOWEST and found[1] <= DEATHS


# The search


def _job(job):
    what, args = job
    return {"routes": routes, "stressed": stressed}[what](*args)


class Trials:
    """Plays plans in worker processes and keeps what it played. FPL_SIM_WORKERS sets their number."""

    def __init__(self):
        self.done, self.pool = {}, None

    def __enter__(self):
        if sim_pool.workers() > 1:
            self.pool = ProcessPoolExecutor(sim_pool.workers(), mp_context=multiprocessing.get_context("spawn"))
        return self

    def __exit__(self, *_):
        if self.pool:
            self.pool.shutdown(cancel_futures=True)

    def play(self, jobs):
        """The results of (name, "routes" or "stressed", kit, plan, rolls) jobs. name stands for the kit."""
        new = [j for j in dict.fromkeys((n, w, p, r) for n, w, _, p, r in jobs) if j not in self.done]
        kits = {n: kit for n, _, kit, _, _ in jobs}
        calls = [(w, (kits[n], p, r)) for n, w, p, r in new]
        self.done.update(zip(new, self.pool.map(_job, calls) if self.pool else map(_job, calls)))
        return [self.done[n, w, p, r] for n, w, _, p, r in jobs]


@dataclass(frozen=True)
class Option:
    """A change to try: another plan, or other gear (a kit under its own name)."""
    label: str
    name: str
    kit: Kit = field(compare=False)
    plan: Plan = field(compare=False)


def saved(old, new):
    """(share of the time a change saves, its standard error), on the same routes."""
    gaps = [a["each"] - b["each"] for a, b in zip(old, new, strict=True)]
    mean = fmean(r["each"] for r in old)
    return fmean(gaps) / mean, stdev(gaps) / math.sqrt(len(gaps)) / mean


def _clear(gain):
    return gain[0] >= WORTH and gain[0] > 2 * gain[1]


def _reserve(trials, options):
    return trials.play([(o.name, "stressed", o.kit, o.plan, 0) for o in options])


def _safer(trials, now, tried, gains):
    """The change to make while the reserve is short, or None: the quickest that restores it, or else the one with the
    fewest deaths."""
    found = dict(zip(tried, _reserve(trials, tried)))
    enough = [o for o in tried if keeps(found[o])]
    if enough:
        return max(enough, key=lambda o: gains[o][0])
    best = min(tried, key=lambda o: (found[o][1], -found[o][0]), default=None)
    # Two of the simulated fights fewer, so that chance alone rarely decides it.
    return best if best and found[best][1] <= _reserve(trials, [now])[0][1] - 2 / STRESSED else None


def _faster(trials, now, tried, gains):
    """The largest gain that keeps the reserve and that a second set of rolls confirms, or None."""
    for o in sorted(filter(lambda o: _clear(gains[o]), tried), key=lambda o: -gains[o][0]):
        if keeps(_reserve(trials, [o])[0]):
            again = trials.play([(x.name, "routes", x.kit, x.plan, 1) for x in (now, o)])
            if _clear(saved(*again)):
                return o
    return None


def improve(trials, now, options):
    """(the best Option, the labels of the changes made, [(label, share saved, standard error, whether it keeps the
    reserve or None for a slower one)] of what was tried last). options(option) gives the changes to try. The reserve
    comes first, then time."""
    made: list[str] = []
    while True:
        tried = options(now)
        played = trials.play([(o.name, "routes", o.kit, o.plan, 0) for o in (now, *tried)])
        gains = {o: saved(played[0], rows) for o, rows in zip(tried, played[1:])}
        short = not keeps(_reserve(trials, [now])[0])
        better = (_safer if short else _faster)(trials, now, tried, gains) if len(made) < ROUNDS else None
        if better is None:
            ranked = sorted(tried, key=lambda o: -gains[o][0])
            quicker = [o for o in ranked if gains[o][0] > 0]
            enough = dict(zip(quicker, map(keeps, _reserve(trials, quicker))))
            return now, made, [(o.label, *gains[o], enough.get(o)) for o in ranked]
        now = better
        made.append(better.label)


def _orders(order, spells):
    """{what changes: order} for the abilities you could leave out, add or move."""
    out = {}
    for name in order:
        if name not in (ps.JUDGE, ps.SWIFT, ps.FURY, RIGHTEOUS, ps.WISDOM, ps.LIGHT):
            out[f"without {name}"] = tuple(n for n in order if n != name)
    judged = max((i + 1 for i, n in enumerate(order) if n in ps.JUDGEMENTS), default=0)
    for name, places in ((ps.JUSTICE, (0,)), (ps.SHIELD, (judged,)), (ps.HAMMER, (len(order),)),
                         (ps.GROUND, (judged + 1, len(order))), (RANK_1, (judged + 1, len(order))),
                         (ps.EXORCISM, (judged, len(order))), (ps.HOLY_WRATH, (len(order),))):
        same = {ps.GROUND, RANK_1} if name in (ps.GROUND, RANK_1) else {name}
        if name in spells and not same & {*order}:
            for at in places:
                where = "first" if at == 0 else "last" if at == len(order) else f"after {order[at - 1]}"
                out[f"{name} {where}"] = order[:at] + (name,) + order[at:]
    seals = [n for n in (ps.FURY, RIGHTEOUS, ps.WISDOM, ps.LIGHT) if n in spells]
    for old in set(order) & set(seals):
        for new in seals:
            if new != old:
                out[f"{new} instead of {old}"] = tuple(new if n == old else n for n in order)
    return out


def plays(play, spells):
    """{what changes: Play} one change away."""
    out = {k: replace(play, order=o) for k, o in _orders(play.order, spells).items()}
    # With short pauses a costly spell pays only with a floor, so the two are tried together as well.
    out |= {f"{k}, leaving 40% mana": replace(p, spare=.4) for k, p in [*out.items()]
            if set(p.order) & set(COSTLY) - set(play.order) and play.spare < .4}
    if set(play.order) & set(COSTLY):
        out |= {f"Consecration and Hammer of Wrath leave {x:.0%} mana": replace(play, spare=x)
                for x in (0., .2, .3, .4, .5, .6) if x != play.spare}
    other = DEVOTION if play.aura == RETRIBUTION else RETRIBUTION
    out[f"{other} Aura"] = replace(play, aura=other)
    for seal in (ps.CRUSADER, RIGHTEOUS if RIGHTEOUS in play.order else ps.FURY):
        if seal in spells and seal != play.opener:
            out[f"open with {seal}"] = replace(play, opener=seal)
    return out


def changes(now):
    """The plans one change away from an Option."""
    plan, spells = now.plan, now.kit.setup.spells
    size = now.kit.size
    out = [(f"One enemy: {k}", replace(plan, one=p)) for k, p in plays(plan.one, spells).items() if size < 2]
    out += [(f"{size or '2-3'} enemies: {k}", replace(plan, pack=p)) for k, p in plays(plan.pack, spells).items()
            if size != 1]
    out += [(f"Cannibalize under {x:.0%}", replace(plan, feed=x)) for x in (0., .4, .6, .8)
            if now.kit.corpses and x != plan.feed]
    out += [(k, replace(plan, blessing=k)) for k in dict.fromkeys((KINGS, *now.kit.blessings)) if k != plan.blessing]
    if now.kit.partner:
        out += [(f"{k} on your partner", replace(plan, gift=k)) for k in now.kit.partner.gifts if k != plan.gift]
    out += [(f"Drink under {x:.0%} mana", replace(plan, drink=x)) for x in (.1, .2, .3, .45, .6) if x != plan.drink]
    out += [(f"Eat under {x:.0%} health", replace(plan, eat=x)) for x in (.4, .5, .6, .7, .8) if x != plan.eat]
    return [Option(k, now.name, now.kit, p) for k, p in out]


# Gear


@dataclass(frozen=True)
class Effects:
    """An item's effects as the trials play them. left_out names what they don't."""
    stats: dict
    procs: tuple = ()
    uses: tuple = ()
    left_out: tuple = ()


def effects_of(record, kit):
    """Procs roll in the trials. Stats that come and go count at their average uptime against one enemy."""
    char = kit.setup.char
    speed = (record.get("weapon") or {}).get("speed") or char.get("W_SPEED") or char["SPEED"]
    fighting = dict(CHAR=char, ASSUMPTIONS=kit.setup.values, FIGHT=dict(N_MOBS=1, MOB_SPEED=2., MOB_LVL=char["LEVEL"]))
    rates = item_effects.rates(fighting)
    stats, procs, uses, left = {}, [], [], []
    for e in model_modes.item_effects_of(enchants.base_item(record)):
        if e["kind"] == "none":
            continue
        if e["trigger"] == "use" and e["kind"] == "damage" and e.get("cooldown_s"):
            uses.append(Use(record["name"], e["cooldown_s"], e["amount"], e.get("over_s") or 2., e.get("targets") or 1))
        elif e["trigger"] != "use" and e["kind"] == "stats":
            stats = model_modes.plus(stats, item_effects.stats_for([e], rates))
        elif found := pull_rules.item_procs([e], speed):
            procs += found
        else:
            left.append(e["text"])
    if record.get("use_effect"):
        left.append("its use")
    return Effects(stats, tuple(procs), tuple(uses), (*left, *(enchants.base_item(record).get("unscored") or ())))


def steps_of_setup(ch, setup):
    return ch.model.stat_steps(setup.char, {}, setup.talents, setup.values)


def steps_of(ch, kit):
    return steps_of_setup(ch, kit.setup)


def with_stats(ch, kit, stats):
    return gear_trials.changed(kit.setup, item_events.sheet_delta(steps_of(ch, kit), stats), 1)


def wear(ch, kit, new, worn):
    """(Kit with the item record new in place of worn, what isn't counted). The new item gets no enchant and the old
    one's is ignored, except that a weapon's enchant stays on."""
    bare, old = enchants.base_item(new), enchants.base_item(worn)
    gets, loses = effects_of(new, kit), effects_of(worn, kit)
    delta = model_modes.plus(bare.get("stats"), gets.stats, old.get("stats"), loses.stats, sign=[1, 1, -1, -1])
    known = steps_of(ch, kit)
    missing = [f"{v:+g} {k}" for k, v in delta.items() if k not in known]
    setup = with_stats(ch, kit, {k: v for k, v in delta.items() if k in known})
    gone, procs = Counter(p.name for p in loses.procs), []
    for p in setup.item_procs:
        if gone[p.name]:
            gone[p.name] -= 1
        else:
            procs.append(p)
    if model_modes.complete_weapon(new) and model_modes.complete_weapon(worn):
        setup = replace(setup, char=model_modes.weapon_char(setup.char, worn["weapon"], new["weapon"]))
    uses = [u for u in kit.uses if u.name != worn["name"]]
    return (replace(kit, setup=replace(setup, item_procs=(*procs, *gets.procs)), uses=(*uses, *gets.uses)),
            (*missing, *gets.left_out, *(f"{worn['name']}: {text}" for text in loses.left_out)))


def refusal(new, worn, equipped):
    """Why the trials can't compare an item with the worn one, or None."""
    if not new.get("usable", True):
        return new.get("why_not") or "you can't use it"
    if worn is None:
        return "the slot is empty"
    if new.get("equip_loc") == "INVTYPE_2HWEAPON":
        return "the simulator has no two-hander without a shield"
    if (new.get("equip_loc") == "INVTYPE_SHIELD") != (worn.get("equip_loc") == "INVTYPE_SHIELD"):
        return "the simulator needs a shield in the off hand"
    if model_modes.complete_weapon(new) != model_modes.complete_weapon(worn):
        return "the damage or speed of a weapon is unknown"
    if not model_modes.can_equip_copy(new, equipped, worn["slot"]):
        return "you can wear only one of it"
    sets = Counter(r["set_id"] for r in equipped.values() if r.get("set_id"))
    if worn.get("set_id") != new.get("set_id") and (sets[worn.get("set_id")] > 1 or sets[new.get("set_id")]):
        return "it changes how many pieces of a set you wear, and the trials don't play set bonuses"
    return None


def owned(ch, kit, data):
    """({label: (slot, worn record, item record)} of the swaps the trials can play, {label: why not} of the others)."""
    items = data["items"]
    equipped = {r["slot"]: r for r in items["equipped"]}
    fits, left = {}, {}
    for r in (*(items.get("bags") or ()), *(items.get("bank") or ())):
        for slot in items["slots"].get(r.get("equip_loc") or "") or ():
            if slot not in model_modes.SLOT_NAMES or r["name"] == (equipped.get(slot) or {}).get("name"):
                continue
            worn = equipped.get(slot)
            label = f"{r['name']} for {worn['name'] if worn else model_modes.SLOT_NAMES[slot]}"
            reason = refusal(r, worn, equipped)
            if not reason:
                unknown = wear(ch, kit, r, worn)[1]
                serious = [text for text in unknown if not text.endswith(" resistance")]
                reason = f"not counted: {'; '.join(serious)}" if serious else None
            if reason:
                left[label] = reason
            else:
                fits[label] = slot, worn, r
    return fits, left


def stat_values(trials, ch, now):
    """[(stat, amount, share saved, standard error)] of more of each stat, largest first."""
    options = []
    for stat, amount in (("Strength", 30), ("Agility", 30), ("Stamina", 30), ("Intellect", 30), ("Spirit", 30),
                         ("Spell power", 30), ("Attack power", 60), ("Hit (1%)", 2), ("Crit (1%)", 4),
                         ("Expertise (1%)", 2), ("Armor", 500), ("Defense", 20)):
        if stat in steps_of(ch, now.kit):
            name = f"{now.name} +{amount} {stat}"
            options.append((stat, amount, Option(stat, name, replace(now.kit, setup=with_stats(
                ch, now.kit, {stat: amount})), now.plan)))
    base, *played = trials.play([(o.name, "routes", o.kit, o.plan, 0) for o in (now, *(o for _, _, o in options))])
    return sorted(((stat, amount, *saved(base, rows)) for (stat, amount, _), rows in zip(options, played)),
                  key=lambda row: -row[2])


# The study


def study(trials, ch, kit, plan, data, pause):
    """The advice for one pause between fights."""
    name = f"{pause:g}"
    kit = replace(kit, pause=pause)
    first = trials.play([(f"{name} first", "routes", kit, plan, 0)])[0]
    kit = replace(kit, joins=tuple(fmean([t for r in first for t in r[k]] or [20.]) / 2 for k in ("one", "pack")))
    today = Option("today", name, kit, plan)
    best, made, tried = improve(trials, today, changes)
    fits, left = owned(ch, kit, data)

    def swaps(now):
        done = set(now.name.split(" | ")[1:])
        out = []
        for label, (slot, worn, record) in fits.items():
            if any(slot == fits[d][0] or record["name"] == fits[d][2]["name"] for d in done):
                continue
            out.append(Option(label, f"{now.name} | {label}", wear(ch, now.kit, record, worn)[0], now.plan))
        return out

    geared, gear, swapped = improve(trials, best, swaps)
    old, new = trials.play([(o.name, "routes", o.kit, o.plan, 2) for o in (today, geared)])
    before, after = trials.play([(o.name, "stressed", o.kit, o.plan, 2) for o in (today, geared)])
    return dict(pause=pause, best=geared, made=made, gear=gear, gain=saved(old, new), old=old, new=new, before=before,
                after=after, tried=tried, swapped=swapped, left=left, stats=stat_values(trials, ch, geared))


def pull_sizes(trials, kit, plan, sizes, pause, gather=GATHER):
    """[dict(size, best Option, made, rows, reserve, alone)] for fights that all have the same number of enemies. Each
    size gets its own search from the given plan. alone is the routes of the same group fought one enemy at a time."""
    out: list[dict] = []
    for size in sizes:
        name = f"{pause:g} s, {size} enemies"
        sized = replace(kit, pause=pause, size=size, gather=gather)
        first = trials.play([(f"{name} first", "routes", sized, plan, 0)])[0]
        # Half of an average fight, as in study(). A fight you lose has a length too.
        half = fmean(t for r in first for k in ("one", "pack") for t in r[k]) / 2
        best, made, _ = improve(trials, Option("today", name, replace(sized, joins=(half, half)), plan), changes)
        rows, = trials.play([(best.name, "routes", best.kit, best.plan, 2)])
        reserve, = trials.play([(best.name, "stressed", best.kit, best.plan, 2)])
        single = replace(sized, size=1, apart=size)
        now = Option("today", f"{name} one by one", replace(single, joins=(half, half)), plan)
        alone = improve(trials, now, changes)[0]
        lone, = trials.play([(alone.name, "routes", alone.kit, alone.plan, 2)])
        out.append(dict(size=size, best=best, made=made, rows=rows, reserve=reserve, pause=pause, alone=lone))
    return out


def enemies_an_hour(row):
    """(fighting the whole group at once, fighting its enemies one at a time). Walks and pauses count."""
    size, pause = row["size"], row["pause"]
    once = fmean(r["each"] for r in row["rows"]) + pause
    apart = size * fmean(r["each"] for r in row["alone"]) + (size - 1) * GATHER + pause
    return 3600 * size / once, 3600 * size / apart


def _size_lines(rows):
    yield f"## How many enemies to fight at once, {rows[0]['pause']:g} seconds between fights"
    yield ""
    yield (f"The enemies of a group stand {GATHER:g} s apart, and the pause comes after the group. You fight them all at "
           "once or one after the other, each with its own best plan. In the two last columns one more enemy joins "
           "halfway, or two when you fight one.")
    yield ""
    yield ("| Enemies | Killed an hour, all at once | One at a time | Deaths in 100 fights | Order for all at once | Aura | "
           "Blessing | Health left in the worst of 20 with more joining | Deaths then |")
    yield "|---:|---:|---:|---:|---|---|---|---:|---:|"
    for r in rows:
        plan = r["best"].plan
        play = plan.one if r["size"] == 1 else plan.pack
        died = fmean(x["died"] for x in r["rows"]) / FIGHTS
        once, apart = enemies_an_hour(r)
        yield (f"| {r['size']} | {once:.0f} | {apart:.0f} | {100 * died:.1f} | {play.opener}, {', '.join(play.order)} | "
               f"{play.aura} | {plan.blessing} | {r['reserve'][0]:.0%} | {r['reserve'][1]:.1%} |")
    yield ""


def _share(gain, se):
    return f"{100 * gain:+.1f}% ± {200 * se:.1f}"


def _per_hour(rows, pause):
    return 3600 / (pause + fmean(r["each"] for r in rows))


def _lines(found):
    plan, old, new = found["best"].plan, found["old"], found["new"]
    yield f"## {found['pause']:g} seconds between fights"
    yield ""
    yield "| | One enemy | 2 or 3 enemies |"
    yield "|---|---|---|"
    for title, get in (("Open with", lambda p: p.opener), ("Then, in this order", lambda p: ", ".join(p.order)),
                       ("Mana that Consecration and Hammer of Wrath must leave", lambda p: f"{p.spare:.0%}"),
                       ("Aura", lambda p: p.aura)):
        yield f"| {title} | {get(plan.one)} | {get(plan.pack)} |"
    yield ""
    each, sat = (fmean(r[k] for r in new) for k in ("each", "sitting"))
    yield (f"- Drink under {plan.drink:.0%} mana and eat under {plan.eat:.0%} health." if sat else
           "- The pauses restore you, so you never need to sit.")
    yield f"- Blessing: {plan.blessing}." + (f" Cannibalize under {plan.feed:.0%}." if plan.feed else "")
    yield f"- Changed from the installed orders: {'; '.join(found['made']) or 'nothing'}."
    yield f"- Gear: {'; '.join(found['gear']) or 'keep what you wear'}."
    if found["best"].kit.uses:
        yield f"- Use as a fight starts, whenever ready: {', '.join(u.name for u in found['best'].kit.uses)}."
    yield (f"- A fight takes {each:.1f} s, of which {sat:.1f} s is sitting. With the installed orders it takes "
           f"{fmean(r['each'] for r in old):.1f} s. Time saved: {_share(*found['gain'])}.")
    yield (f"- Fights won an hour, pauses included: {_per_hour(new, found['pause']):.0f}, installed "
           f"{_per_hour(old, found['pause']):.0f}.")
    yield (f"- When {UNEXPECTED[0]} more enemies join one, or {UNEXPECTED[1]} more a pack, the worst of 20 fights "
           f"leaves {found['after'][0]:.0%} health and you die in {found['after'][1]:.1%} (installed "
           f"{found['before'][0]:.0%} and {found['before'][1]:.1%}).")
    if not keeps(found["after"]):
        yield f"- **This is short of the reserve asked for: {LOWEST:.0%} health and at most {DEATHS:.0%} deaths.**"
    # A threshold the pauses never reach changes nothing at all.
    tried = [row for row in found["tried"] if row[1] or row[2]]
    for title, rows in (("Other ways to play, against this plan", tried),
                        ("Other gear you own, against this plan", found["swapped"])):
        yield ""
        yield f"### {title}"
        yield ""
        if not rows:
            yield "None that the trials can play."
            continue
        yield "| Change | Time saved | |"
        yield "|---|---:|---|"
        for label, gain, se, enough in rows:
            yield f"| {label} | {_share(gain, se)} | {'short of the reserve' if enough is False else ''} |"
    if found["left"]:
        yield ""
        yield "Not compared:"
        yield ""
        yield from (f"- {label}: {reason}" for label, reason in found["left"].items())
    yield ""
    yield "### What stats are worth alone"
    yield ""
    yield "| More of | Time saved |"
    yield "|---|---:|"
    yield from (f"| {amount} {stat} | {_share(gain, se)} |" for stat, amount, gain, se in found["stats"])
    yield ""


def report(founds, ch, count, sizes=()):
    lines = ["# What to wear and press alone", "",
             f"Level {ch.char['LEVEL']:g}, snapshot {ch.snap['id']}, only your own buffs. Simulated against enemies up "
             f"to {BELOW} levels below you, made from {count} measured outdoor enemies. ± is two standard errors and "
             "leaves out the simulator's own error. Time saved is a share of the time spent fighting and sitting, "
             "without the pauses.", "",
             f"A change is advised only when it saves {WORTH:.0%} in two sets of random rolls and keeps the reserve. The "
             "reserve leaves out your emergency buttons and heals.", ""]
    for found in founds:
        lines += _lines(found)
    for rows in sizes:
        lines += _size_lines(rows)
    lines += ["Not modelled: Seal of Command, a two-hander, enemies that flee, casters you interrupt, elites, potions, "
              "and healing yourself. Only one complete fight against 2 outdoor enemies near your level has been "
              "recorded, so nothing checks the pack results near your level."]
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    make = sub.add_parser("enemies", help="measure outdoor enemies in combat logs")
    make.add_argument("logs", type=Path, nargs="+")
    make.add_argument("--out", type=Path, default=ENEMIES)
    ask = sub.add_parser("advice", help="compare ways to play and owned gear")
    ask.add_argument("--enemies", type=Path, default=ENEMIES)
    ask.add_argument("--inputs", type=Path, help="the export to use (default: the newest whole one in inputs/auto)")
    ask.add_argument("--sv", type=Path, help="the save that holds the export's snapshot (default: the game's)")
    ask.add_argument("--rotation", type=Path, default=locations.WORK / "RotationData.lua")
    ask.add_argument("--pause", type=float, nargs="+", default=[20., 300.], help="seconds between two fights")
    ask.add_argument("--sizes", type=int, nargs="+", default=[], help="also compare fights with these enemy counts")
    ask.add_argument("--drink", type=float, default=DRINK, help="mana a second while drinking")
    ask.add_argument("--food", type=float, default=FOOD, help="health a second while eating")
    ask.add_argument("--out", type=Path, help="write the report here instead of printing it")
    args = parser.parse_args(argv)
    consts = fpl_common.load_constants()
    try:
        if args.command == "enemies":
            found = scan(args.logs, consts)
            write_atomic(args.out, json.dumps(found) + "\n")
            print(f"{len(found)} enemies of {len({e['name'] for e in found})} kinds in {args.out}")
            return
        enemies = json.loads(args.enemies.read_text(encoding="utf-8"))
        if not enemies:
            raise fpl_common.Stop(f"{args.enemies} holds no enemies.")
        db = fpl_sv.load_sv(args.sv or consts["paths"]["saved_variables"])
        path = args.inputs or run_predictions.template(consts, db)[1]
        data = model_modes.load_inputs(path)
        kit, ch = solo_kit(data, db, consts, enemies)
        kit = replace(kit, drink=args.drink, food=args.food)
        plan = installed_plan(load_orders(args.rotation), kit.setup)
        with Trials() as trials:
            founds = [study(trials, ch, kit, plan, data, pause) for pause in args.pause]
            sizes = [pull_sizes(trials, f["best"].kit, f["best"].plan, args.sizes, f["pause"]) for f in founds
                     if args.sizes]
            text = report(founds, ch, len(enemies), sizes)
    except (fpl_common.Stop, OSError, ValueError, KeyError) as exc:
        parser.error(repr(exc))
    if args.out:
        write_atomic(args.out, text)
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
