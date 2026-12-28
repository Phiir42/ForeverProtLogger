"""Healing the character receives in recorded pulls: from the group's healer, from other players and from"""
import bisect
import functools
import heapq
import math
import random
from collections import Counter, defaultdict
from dataclasses import replace
from itertools import count
from pathlib import Path
from statistics import mean, median

from pipeline import combatlog_pulls
from pipeline import combatlog_lines
from pipeline import game_paths
from model import pull_sim as ps
from model.pull_healer import sized_for

# Seconds after a pull's last exchange in which heals still count toward it. A judgement: one Renew's 15 s of
# ticks, which also covers a top-off heal cast after the fight.
AFTER_S = 15.0
HEAL_EVENTS = ("SPELL_HEAL", "SPELL_PERIODIC_HEAL")
F_PARTY, F_RAID = 0x2, 0x4
BANDS = ((1, 1, "1 attacker"), (2, 4, "2-4 attackers"), (5, 99, "5+ attackers"))
# Deficit bins (share of maximum health missing just before a heal from the healer lands).
DEFICIT_BINS = (0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 1.01)
QUANTILES = 21        # points of each fitted distribution (every 5%)
# A heal is matched to its caster's last start of the same spell at most this long before it lands. Heal casts
# measured 2.2 to 2.9 s (10th to 90th percentile of 1,371 Heals), Greater Heal 2.5 s.
CAST_MATCH_S = 4.5
# Logs before this date fit the healer; the later ones check it (held out by date, which also holds out the
# character's higher levels and two of the three healers seen in December).
SPLIT = "2026-12-01"
RUNS = 200
# hot_chance comes from the newest HOT_RECENT pulls with the healer. The same priest healed nearly every pull, and
# her heals over time per pull rose from 0.74 (588 pulls before 1 December) to 1.06 (247 pulls, 1 to 13 December)
# and 1.23 (77 pulls, Maraudon). Predicting each of four later runs from the pulls before it, the newest 160 pulls
# came closest (mean error 0.45 heals over time per pull, against 0.53 from all earlier pulls and 0.47 to 0.62
# from the newest 80, 120, 240 or 320; docs/parser-validation.md, "The healer's Renew rate").
HOT_RECENT = 160
# Direct heals (thresholds, sizes, cast time and mana) come from the newest HEAL_RECENT pulls of MAIN_HEALER (None:
# all of them). Predicting each of the five logs of 5 to 16 December with 25 or more of her healed pulls from her
# pulls before it, direct casts came to 0.81 to 1.18 times the log's with all earlier pulls (mean distance from 1:
# 0.13), against 0.16, 0.19 and 0.16 from the newest 160, 320 and 640; lowest health moved by under 0.2 points
# (archive validation/2026-12-16.md, the main healer's heals apart from the Alcaz Prison healer's). An earlier fit took the
# newest 320 pulls of any healer, which then included the Alcaz Prison healer's 36 pulls.
HEAL_RECENT = None
# The priest who heals the character in nearly every group (Chris, 16 December 2026: he always groups with her).
# The advice and gear scores plan for her, so GROUP_HEALER is fitted on her pulls only.
# config/local.yaml names her as `main`, and the healers of OTHER_HEALERS by their names there (game_paths.py).
MAIN_HEALER = "main"


@functools.lru_cache(maxsize=None)
def _healers(path):
    return dict(game_paths.local_settings(path).get("healers") or {})


def healer_ids():
    """{name: GUID} of the healers in this PC's config/local.yaml. They are other players, so no tracked file has them."""
    return _healers(game_paths.LOCAL)


# Heals that land on the next hit you take instead of after a cast the healer decides on (Healer.mend). They are
# left out of the direct heals' sizes and thresholds and fitted on their own (mending_samples).
MENDING = frozenset({"Prayer of Mending"})
# Healing that reaches you while the healer casts something else: group heals centered on the caster or the party,
# and Shadow damage that heals the party. None is a heal the healer started because your health was low, and none is
# a cast aimed at you. Until 25 December 2026 the fit took them for direct heals: 492 of the main healer's 2,724
# (Holy Nova 228 at 4% of your health, Prayer of Healing 141 at 9%, Vampiric Embrace 123 at 0.4%), each charged a
# full direct heal.
UNAIMED = frozenset({"Holy Nova", "Prayer of Healing", "Vampiric Embrace"})
# The log gives a cast's cost before the caster's talents. The main healer's mana bar has paid DIRECT_PAID of it for
# the DISCOUNTED heals since 24 November 2026 (18 of her readings within 0.3 s of the next one: Greater Heal 0.85 on
# 12, Heal 0.85 to 0.87 on 6), and the whole cost of Renew (29) and Holy Nova (17); the Alcaz Prison healer paid all
# of Flash Heal (33) and 0.85 of Lesser Heal (2). The Forever talent Improved Healing fits this. Her casts before 24
# November cost the whole price (25 readings) and are counted with the discount too, because the advice plans for her
# as she is now.
DISCOUNTED = frozenset({"Lesser Heal", "Heal", "Greater Heal"})
DIRECT_PAID = 0.85

# While enemies attack the healer it starts a heal on you within a second of your missing health reaching 40%
# about half as often as otherwise: 0.092 of 642 half-second samples on the 12 attacked pulls healed by one healer
# against 0.180 of 6,918 on the others, logs of 7 November to 17 December 2026 (0.54 before 14 December, 0.31
# after on 3 pulls). Enemies dealt the healer at least HEALER_ATTACKED of your maximum health in 7 of 41 healed
# pulls of LARGE_PULL or more attackers and 6 of 961 smaller ones (docs/parser-validation.md, "The healer under
# attack"). Both are fitted on all healers' pulls; the Alcaz Prison healer's 36 pulls are too few for their own.
ATTACKED_SHARE = 0.51
ATTACKED_CHANCE = ((1, 0.0062), (13, 0.17))

# MAIN_HEALER fitted on the logs of 7 November to 19 December 2026 (2,198 pulls, 1,024 healed by her with damage
# taken). Direct heals (thresholds, sizes, cast time, mana) come from all of them (HEAL_RECENT None: 2,245 heals),
# without UNAIMED ones and at the price she pays. hot_chance comes from her 237 pulls since HOT_SINCE: the newest
# HOT_RECENT begin inside the Maraudon run of 14 December and left its first pulls with the rate of November. Fitted
# with LOOKBACK and THRESHOLD; docs/parser-validation.md, "What the healer pays for extra damage". Shares are of the
# character's maximum health and of the healer's mana pool.
GROUP_HEALER = ps.Healer(
    start_deficit=(0.0, 0.2225, 0.2521, 0.2729, 0.2931, 0.3116, 0.329, 0.3445, 0.3609, 0.3735, 0.39, 0.4082, 0.4246,
                   0.4428, 0.4613, 0.4835, 0.5088, 0.5431, 0.5943, 0.6732, 0.9947),
    size=(0.0536, 0.1592, 0.1951, 0.2214, 0.2433, 0.2581, 0.2676, 0.2754, 0.2816, 0.2871, 0.2942, 0.3046, 0.3183,
          0.3263, 0.3358, 0.3467, 0.3609, 0.3752, 0.3964, 0.4348, 0.6155),
    cast=2.504, lookback=3.0,
    hot_deficit=(0.0, 0.033, 0.0617, 0.0859, 0.1029, 0.1179, 0.129, 0.1461, 0.1555, 0.1663, 0.1755, 0.1881, 0.196,
                 0.2054, 0.2178, 0.2286, 0.2435, 0.262, 0.2849, 0.3446, 0.8053),
    hot=0.1453, hot_chance=0.744, heal_mana=0.0912, hot_mana=0.0607,
    # Prayer of Mending, fitted on her pulls from its first use (Maraudon, 15 December 2026, and later; fit with
    # mending_samples and fit_mend_wait).
    mend=0.08,
    mend_first=(0.0, 0.0, 0.031, 0.043, 0.138, 4.075, 6.391, 7.567, 8.837, 10.085, 12.422, 13.763, 15.127, 16.97,
                21.178, 23.436, 26.4, 32.08, 40.087, 55.243, 85.677),
    mend_gap=(0.114, 1.343, 1.745, 2.517, 3.129, 4.132, 4.959, 5.683, 6.606, 7.512, 8.749, 10.036, 11.541, 12.504,
              13.806, 14.871, 16.754, 18.745, 21.628, 28.378, 90.511),
    attacked_share=ATTACKED_SHARE, attacked_chance=ATTACKED_CHANCE)
# Healers other than MAIN_HEALER with a fit of their own, used to replay the pulls they healed (healer_on). The
# planning healer stays GROUP_HEALER. alcaz_prison: the priest who healed the Alcaz Prison run of 16 December
# 2026 while the main healer played Shadow (36 pulls, 105 direct heals; fit(rows, healer_guid=...)). It healed at a median
# 25% missing health against her 39%, with smaller heals (median 15% of maximum health against 29%), Renew on nearly
# every chance and Prayer of Mending from the first pull.
OTHER_HEALERS = {
    "alcaz_prison": ps.Healer(
        start_deficit=(0.0, 0.0597, 0.0863, 0.1377, 0.1522, 0.1792, 0.187, 0.2057, 0.2178, 0.2327, 0.2484, 0.271,
                       0.2819, 0.3058, 0.3128, 0.3554, 0.3734, 0.4103, 0.477, 0.5581, 0.8086),
        size=(0.0184, 0.0376, 0.0387, 0.0419, 0.0582, 0.1091, 0.1271, 0.1349, 0.1376, 0.141, 0.1462, 0.1556, 0.1846,
              0.1914, 0.1988, 0.2094, 0.2165, 0.2709, 0.2889, 0.309, 0.4547),
        cast=2.502, lookback=3.0,
        hot_deficit=(0.0, 0.0, 0.0053, 0.0286, 0.0434, 0.059, 0.0652, 0.0705, 0.0788, 0.0896, 0.1068, 0.1332, 0.1385,
                     0.1611, 0.2105, 0.2249, 0.2369, 0.2474, 0.2616, 0.3207, 0.38),
        hot=0.1774, hot_chance=0.994, heal_mana=0.0644, hot_mana=0.0655,
        mend=0.069,
        mend_first=(0.039, 2.423, 4.59, 5.748, 6.863, 7.754, 9.707, 10.208, 10.414, 11.029, 11.419, 11.461, 13.072,
                    13.449, 14.165, 15.808, 20.612, 23.887, 32.405, 34.128, 51.523),
        mend_gap=(0.829, 1.665, 2.275, 2.719, 3.43, 3.696, 3.913, 4.522, 5.184, 6.678, 9.189, 11.382, 12.314, 13.138,
                  15.059, 15.892, 16.073, 17.776, 22.27, 27.999, 61.144),
        attacked_share=ATTACKED_SHARE, attacked_chance=ATTACKED_CHANCE),
}
# Between the end of the last pull without the healer's Prayer of Mending (00:18:11) and the start of the first one
# with it (00:18:33), Maraudon; 32 of the run's 79 pulls with the healer came before it. Replays of earlier pulls
# use the healer without it (healer_on).
MENDING_SINCE = "2026-12-15T00:18:20"


# GROUP_HEALER.hot_chance is fitted on MAIN_HEALER's 237 pulls since HOT_SINCE (HOT_RECENT when it was chosen). On
# her 787 pulls before them the same fit gives EARLIER_HOT_CHANCE; replays of those pulls use it.
HOT_SINCE = "2026-12-08T23:06:31"
EARLIER_HOT_CHANCE = 0.404


def healer_on(start, heals=()):
    """The healer of a recorded pull: OTHER_HEALERS' model when `heals` (party heals on the character, dicts with
    src and amount) came mostly from one of them, otherwise GROUP_HEALER as it was at the pull starting at `start`
    (ISO local time): without Prayer of Mending before MENDING_SINCE, and with EARLIER_HOT_CHANCE before HOT_SINCE."""
    by: Counter[str] = Counter()
    for h in heals or ():
        by[h.get("src")] += h.get("amount") or 0
    top = by.most_common(1)[0][0] if by else None
    for name, guid in healer_ids().items():
        if guid == top and name in OTHER_HEALERS:
            return OTHER_HEALERS[name]
    start = start or ""
    healer = GROUP_HEALER if start >= MENDING_SINCE else replace(GROUP_HEALER, mend=0.0)
    return healer if start >= HOT_SINCE else replace(healer, hot_chance=EARLIER_HOT_CHANCE)
# How the healer's threshold is fitted (Healer). Compared on the pulls before SPLIT, fitted and replayed there
# (docs/parser-validation.md): thresholds from the missing health when heals land, with the damage of the last
# 3 s projected over the cast, matched the log's lowest health, healing and healer mana best. A judgement among
# the lookbacks tried (0 to 12 s).
LOOKBACK = 3.0
THRESHOLD = "land"


def _flags(text):
    return combatlog_lines.flag(text) or 0


def _heal_fields(sfx):
    """(amount, overheal, absorbed, critical) from a heal suffix. amount includes the overheal."""
    g = lambda i: sfx[i] if i < len(sfx) else "nil"
    return combatlog_lines.log_num(g(0)), combatlog_lines.log_num(g(2)), combatlog_lines.log_num(g(3)), g(4) == "1"


def scan(path, consts):
    """Pulls and heal records of one log, as JSON-ready rows."""
    pulls = combatlog_pulls.Parser(consts).run(path)
    events = _HealEvents(consts["character"]["guid"])
    stats = {"events": Counter(), "unexpected_layout": Counter(), "bad_lines": 0}
    for e in combatlog_lines.iter_events(path, stats):
        events.add(e)
    opens = [p["t_start"] for p in pulls] + [math.inf]
    return [events.pull_row(Path(path).name, p, min(opens[n + 1], p["t_end"] + AFTER_S))
            for n, p in enumerate(pulls)]


class _HealEvents:
    """One log's heals on the character, damage it took, party casts and cast starts, and heals the party gave."""

    def __init__(self, me):
        self.me = me
        self.heals, self.hits, self.casts, self.given, self.cast_starts = [], [], [], [], []
        self.party_hits = []
        self.hp = None

    def own_reading(self, e):
        return bool(e.adv) and e.adv[combatlog_lines.A_GUID] == self.me

    def add(self, e):
        ev, me = e.ev, self.me
        if self.own_reading(e):
            self.hp = (combatlog_lines.log_num(e.adv[combatlog_lines.A_HP]),
                       combatlog_lines.log_num(e.adv[combatlog_lines.A_HPMAX]))
        other_player = e.src.startswith("Player-") and e.src != me
        if ev in HEAL_EVENTS:
            self.heal(e)
        elif ev in combatlog_lines.DAMAGE_EVENTS and e.dst == me:
            f = combatlog_lines.damage_fields(e.sfx)
            self.hits.append((round(e.t, 3), f["amount"], self.hp[0] if self.hp and self.own_reading(e) else None))
        elif ev in combatlog_lines.DAMAGE_EVENTS and e.dst.startswith("Player-") and not e.src.startswith("Player-"):
            self.party_hits.append((round(e.t, 3), e.dst, combatlog_lines.damage_fields(e.sfx)["amount"]))
        elif ev == "SPELL_CAST_SUCCESS" and other_player and e.adv \
                and e.adv[combatlog_lines.A_GUID] == e.src and e.adv[combatlog_lines.A_PTYPE] == "0":
            self.casts.append((round(e.t, 3), e.src, e.spell_name,
                               combatlog_lines.log_num(e.adv[combatlog_lines.A_COST]),
                               combatlog_lines.log_num(e.adv[combatlog_lines.A_POW]),
                               combatlog_lines.log_num(e.adv[combatlog_lines.A_POWMAX]), e.dst == me))
        elif ev == "SPELL_CAST_START" and other_player:
            # A cast start names no target; a heal on the character is matched to its caster's last start.
            self.cast_starts.append((round(e.t, 3), e.src, e.spell_name))

    def heal(self, e):
        me = self.me
        amount, over, absorbed, crit = _heal_fields(e.sfx)
        if e.dst == me:
            player = e.src.startswith("Player-")
            kind = ("self" if e.src == me else "party" if player and _flags(e.src_flags) & (F_PARTY | F_RAID) else
                    "player" if player else "npc")
            after = self.hp if self.own_reading(e) else None
            self.heals.append(dict(t=round(e.t, 3), src=e.src, kind=kind, spell=e.spell_name,
                                   periodic=e.ev == "SPELL_PERIODIC_HEAL", amount=amount, over=over,
                                   absorbed=absorbed, crit=crit, hp=after[0] if after else None,
                                   hp_max=after[1] if after else None))
        elif e.src.startswith("Player-") and e.src != me:
            self.given.append((round(e.t, 3), e.src, amount, over))

    def pull_row(self, log, p, hi):
        """One pull's row: its records from its start to hi, with times from its start."""
        lo, end = p["t_start"], p["t_end"]

        def inside(t):
            return lo <= t < hi
        return dict(
            log=log, index=p["index"], zone=p["zone"], start=p["start"], duration=p["duration_s"],
            n_attackers=p["n_attackers"], hp_max=p["health"]["max"], hp_start=p["health"]["start"],
            hp_min=p["health"]["min"], end=round(end - lo, 3), window=round(hi - lo, 3),
            levels=[a.get("level") for a in p["attackers"].values()],
            heals=[dict(h, t=round(h["t"] - lo, 3)) for h in self.heals if inside(h["t"])],
            hits=[(round(t - lo, 3), a, h) for t, a, h in self.hits if inside(t)],
            casts=[(round(t - lo, 3), *rest) for t, *rest in self.casts if inside(t)],
            given=[(round(t - lo, 3), *rest) for t, *rest in self.given if inside(t)],
            party_hits=[(round(t - lo, 3), *rest) for t, *rest in self.party_hits if inside(t)],
            starts=[(round(t - lo, 3), *rest) for t, *rest in self.cast_starts if lo - 10 <= t < hi])


def paid(spell):
    """The share of a heal's logged cost that the healer's mana bar pays."""
    return DIRECT_PAID if spell in DISCOUNTED else 1.0


def healer_of(row):
    """The party member who healed the character most in the pull, or None."""
    by: Counter[str] = Counter()
    for h in row["heals"]:
        if h["kind"] == "party":
            by[h["src"]] += h["amount"] - h["over"]
    return by.most_common(1)[0][0] if by else None


def band(n):
    return next(label for lo, hi, label in BANDS if lo <= max(1, n) <= hi)


def pull_summary(row):
    """One pull's damage taken, healing by source, healer mana and timing."""
    healer = healer_of(row)
    taken = sum(a for _, a, _ in row["hits"])
    taken_fight = sum(a for t, a, _ in row["hits"] if t <= row["end"])
    eff: Counter[tuple[str, str]] = Counter()
    raw: Counter[tuple[str, str]] = Counter()
    for h in row["heals"]:
        src = "healer" if healer and h["src"] == healer else h["kind"]
        key = (src, h["spell"])
        eff[key] += h["amount"] - h["over"]
        raw[key] += h["amount"]
    out = dict(log=row["log"], zone=row["zone"], start=row["start"], band=band(row["n_attackers"]),
               duration=row["duration"], hp_max=row["hp_max"], hp_min=row["hp_min"], taken=taken,
               taken_fight=taken_fight, healer=healer, eff={f"{a}|{b}": v for (a, b), v in eff.items()},
               raw={f"{a}|{b}": v for (a, b), v in raw.items()})
    if healer:
        out.update(_healer_summary(row, healer))
    return out


def _reaction(row, mine):
    """Seconds between the first damage and the first heal, including heals over time."""
    first_hit = next((t for t, a, _ in row["hits"] if a > 0), None)
    first_heal = next((h["t"] for h in mine), None)
    return (first_heal - first_hit) if first_hit is not None and first_heal is not None else None


def _heal_deficits(mine):
    """Health missing just before each direct heal from the healer."""
    return [round((h["hp_max"] - (h["hp"] - (h["amount"] - h["over"]))) / h["hp_max"], 4)
            for h in mine if not h["periodic"] and h["hp"] is not None and h["hp_max"]]


def _healer_summary(row, healer):
    """The healer's mana spent, healing on the character and on others, mana readings, reaction time, the health
    missing before each direct heal and the direct heal spells."""
    mine = [h for h in row["heals"] if h["src"] == healer]
    mana = [(c[0], c[4], c[5]) for c in row["casts"] if c[1] == healer]
    out = dict(healer_spent=sum(c[3] for c in row["casts"] if c[1] == healer),
               healer_on_me=sum(h["amount"] - h["over"] for h in mine),
               healer_on_me_raw=sum(h["amount"] for h in mine),
               healer_on_others=sum(g[2] - g[3] for g in row["given"] if g[1] == healer),
               healer_in_fight=sum(h["amount"] - h["over"] for h in mine if h["t"] <= row["end"]),
               healer_mana_first=mana[0][1:] if mana else None, healer_mana_last=mana[-1][1:] if mana else None,
               reaction=_reaction(row, mine))
    out["deficits"] = _heal_deficits(mine)
    out["heal_spells"] = Counter(h["spell"] for h in mine if not h["periodic"])
    return out


def health_at(row):
    """A function of the second giving the character's health: the last reading from an advanced block, less the
    damage and plus the effective healing logged since it (most swings carry no reading of the character)."""
    readings = sorted([(t, h) for t, _, h in row["hits"] if h is not None]
                      + [(h["t"], h["hp"]) for h in row["heals"] if h["hp"] is not None])
    changes = sorted([(t, -a) for t, a, _ in row["hits"] if a > 0]
                     + [(h["t"], h["amount"] - h["over"]) for h in row["heals"]])
    times, values = [r[0] for r in readings], [r[1] for r in readings]
    change_times = [c[0] for c in changes]
    hp_max = row["hp_max"]

    def at(t):
        i = bisect.bisect_right(times, t) - 1
        base, since = (values[i], times[i]) if i >= 0 else (row["hp_start"] or hp_max, -math.inf)
        lo, hi = bisect.bisect_right(change_times, since), bisect.bisect_right(change_times, t)
        return max(0.0, min(hp_max, base + sum(c[1] for c in changes[lo:hi])))
    return at


def _readings(row):
    """(seconds, health) read after damage taken and after heals from anyone but the healer. A melee swing's
    advanced block describes the attacker, so most swings carry no reading; the replay reads its own health at
    these same moments, so both lowest-health values come from the same samples."""
    who = healer_of(row)
    return sorted([(t, h) for t, _, h in row["hits"] if h is not None]
                  + [(x["t"], x["hp"]) for x in row["heals"] if x["src"] != who and x["hp"] is not None])


def _quantiles(values, n=QUANTILES):
    v = sorted(values)
    return tuple(round(v[round(k * (len(v) - 1) / (n - 1))], 4) for k in range(n)) if v else ()


def healer_samples(rows, lookback=0.0, cast=2.5):
    """The healer's decisions on the character in the rows: the share expected missing at each cast start of a
    direct heal (pull_sim.HealerState.expected with this lookback and cast time), the share missing at each heal
    over time, heal sizes, cast times and mana shares."""
    out: defaultdict[str, list[float]] = defaultdict(list)
    for row in rows:
        healer = healer_of(row)
        if not healer or not row["hp_max"]:
            continue
        hp_max = row["hp_max"]
        health = health_at(row)

        def missing(t):
            # Just before t: a decision at t does not see an event logged at the same moment.
            return 1 - health(t - 1e-6) / hp_max
        mine = [h for h in row["heals"] if h["src"] == healer and h["spell"] not in MENDING | UNAIMED]
        _direct_heal_samples(out, row, healer, mine, missing, lookback, cast)
        _healer_cast_samples(out, row, healer, mine, missing)
    return out


def _direct_heal_samples(out, row, healer, mine, missing, lookback, cast):
    """Add each direct heal's size, the health missing when it landed and, when its cast start is logged, its cast
    time and the share expected missing at the start."""
    hp_max = row["hp_max"]
    hits = [(t, a) for t, a, _ in row["hits"] if a > 0]
    starts = [s for s in row["starts"] if s[1] == healer]
    for h in mine:
        if h["periodic"]:
            continue
        out["size"].append(h["amount"] / hp_max)
        if h["hp"] is not None:
            # Health missing just before the heal: the advanced block's health is after it.
            out["land_deficit"].append(1 - (h["hp"] - (h["amount"] - h["over"])) / hp_max)
        begun = [s[0] for s in starts if s[2] == h["spell"] and 0 < h["t"] - s[0] <= CAST_MATCH_S]
        if begun:
            t0 = begun[-1]
            out["cast"].append(h["t"] - t0)
            recent = sum(a for t, a in hits if t0 - lookback <= t <= t0) if lookback > 0 else 0.0
            out["start_deficit"].append(missing(t0) + (recent / lookback * cast / hp_max if lookback > 0 else 0))


def _healer_cast_samples(out, row, healer, mine, missing):
    """Add the healer's casts on the character: for a heal over time the share missing and its total ticks, and the
    mana share of each cast."""
    hp_max = row["hp_max"]
    periodic = {h["spell"] for h in mine if h["periodic"]}
    direct = {h["spell"] for h in mine if not h["periodic"]}
    ticks = [h for h in mine if h["periodic"]]
    for c in row["casts"]:
        if c[1] != healer or not c[6] or not c[5]:
            continue
        if c[2] in periodic:
            out["hot_deficit"].append(missing(c[0]))
            total = sum(h["amount"] for h in ticks if h["spell"] == c[2]
                        and c[0] < h["t"] <= c[0] + ps.HOT_TICKS * ps.HOT_EVERY + 0.5)
            out["hot"].append(total / hp_max)
            out["hot_mana"].append(c[3] / c[5])
        elif c[2] in direct:
            out["heal_mana"].append(paid(c[2]) * c[3] / c[5])


def mending_rows(rows):
    """The pulls healed by a healer at or after its first Prayer of Mending on the character. Maraudon, 14 December
    2026: 6 heals in the first 38 pulls with the healer, 158 in the other 39 (the spell was learned during the run)."""
    first: dict[str, str] = {}
    for r in rows:
        healer = healer_of(r)
        if any(h["spell"] in MENDING and h["src"] == healer for h in r["heals"]):
            first[healer] = min(first.get(healer, r["start"]), r["start"])
    return [r for r in rows if healer_of(r) in first and r["start"] >= first[healer_of(r)]]


def mending_samples(rows):
    """Prayer of Mending on the character (Healer.mend) in the pulls from the healer's first use of it on
    (mending_rows):
    heal sizes as shares of maximum health, seconds from the first hit to the first heal and from each heal to the
    next. A pull in which no
    charge healed you counts its last hit as the first heal's time, and the time from a pull's last heal to its last
    hit counts as a gap: both are shorter than the true wait, so fit() stretches both by fit_mend_wait."""
    out: defaultdict[str, list[float]] = defaultdict(list)
    for row in mending_rows(rows):
        healer = healer_of(row)
        hits = [t for t, a, _ in row["hits"] if a > 0]
        if not row["hp_max"] or not hits:
            continue
        heals = [h for h in row["heals"] if h["src"] == healer and h["spell"] in MENDING and h["t"] <= hits[-1] + 1]
        out["size"].extend(h["amount"] / row["hp_max"] for h in heals)
        out["first"].append(max(0.0, (heals[0]["t"] if heals else hits[-1]) - hits[0]))
        times = [h["t"] for h in heals]
        out["gap"].extend(b - a for a, b in zip(times, times[1:]))
        if heals and hits[-1] > times[-1]:
            out["gap"].append(hits[-1] - times[-1])
    return out


def fit_mend_wait(rows, healer, runs=40):
    """healer with mend_first and mend_gap multiplied by the factor at which the replayed pulls get as many Prayer
    of Mending heals as the log, by bisection on 1 to 4 (the count falls as the factor grows)."""
    target = sum(logged(r)["mends"] for r in rows if healer_of(r) and r["hp_max"] and r["hits"])

    def stretched(k):
        return replace(healer, mend_first=tuple(round(x * k, 3) for x in healer.mend_first),
                       mend_gap=tuple(round(x * k, 3) for x in healer.mend_gap))
    lo, hi = 1.0, 4.0
    for _ in range(8):
        mid = (lo + hi) / 2
        got = sum(mean(x["mends"] for x in c["sim"]) for c in validate(rows, stretched(mid), runs))
        lo, hi = (mid, hi) if got > target else (lo, mid)
    return stretched(round((lo + hi) / 2, 3))


def fit_hot_chance(rows, healer, runs=40, mend_since=None):
    """The hot_chance at which the replayed pulls cast as many heals over time on the character as the log, by
    bisection (the count rises with the chance). Pulls before mend_since replay without Prayer of Mending."""
    target = sum(logged(r)["hots"] for r in rows if healer_of(r) and r["hp_max"] and r["hits"])
    lo, hi = 0.0, 1.0
    for _ in range(8):
        mid = (lo + hi) / 2
        got = sum(mean(x["hots"] for x in c["sim"])
                  for c in validate(rows, replace(healer, hot_chance=mid), runs, mend_since))
        lo, hi = (mid, hi) if got < target else (lo, mid)
    return round((lo + hi) / 2, 3)


def recent_rows(rows, n=HOT_RECENT):
    """The newest n pulls with a healer, by start time (where fit() takes hot_chance from); all of them for None."""
    healed = sorted((r for r in rows if healer_of(r) and r["hp_max"] and r["hits"]), key=lambda r: r["start"])
    return healed if n is None else healed[-n:]


def fit(rows, lookback=LOOKBACK, threshold=THRESHOLD, healer_guid=MAIN_HEALER):
    """A pull_sim.Healer from the healer's decisions in the rows, with the sample sizes. threshold "start" takes
    the healer's threshold from the share expected missing at its cast starts, "land" from the share missing
    when its heals land, both from the newest HEAL_RECENT pulls. hot_chance is set so that the newest HOT_RECENT
    replayed pulls cast as many heals over time as the log. Only the pulls healed by healer_guid count (None: any
    healer)."""
    if healer_guid == MAIN_HEALER:
        healer_guid = healer_ids()[MAIN_HEALER]
    if healer_guid:
        rows = [r for r in rows if healer_of(r) == healer_guid]
    direct = recent_rows(rows, HEAL_RECENT)
    cast = median(healer_samples(direct)["cast"] or [2.5])
    s = healer_samples(direct, lookback, cast)
    key = "start_deficit" if threshold == "start" else "land_deficit"
    healer = ps.Healer(start_deficit=tuple(max(0.0, x) for x in _quantiles(s[key])),
                       size=_quantiles(s["size"]), cast=round(cast, 3), lookback=lookback,
                       hot_deficit=tuple(max(0.0, x) for x in _quantiles(s["hot_deficit"])),
                       hot=round(median(s["hot"]), 4) if s["hot"] else 0.0,
                       heal_mana=round(median(s["heal_mana"]), 4) if s["heal_mana"] else 0.0,
                       hot_mana=round(median(s["hot_mana"]), 4) if s["hot_mana"] else 0.0)
    m = mending_samples(rows)
    if m["size"]:
        healer = fit_mend_wait(mending_rows(rows),
                               replace(healer, mend=round(median(m["size"]), 4), mend_first=_quantiles(m["first"]),
                                       mend_gap=_quantiles(m["gap"])))
    sizes = dict({k: len(v) for k, v in s.items()}, mend=len(m["size"]))
    if healer.hot > 0:
        recent = recent_rows(rows)
        newest = {id(r) for r in recent}
        since = min((r["start"] for r in mending_rows(rows)), default=None)
        sizes.update(hot_since=recent[0]["start"] if recent else None,
                     earlier_hot_chance=fit_hot_chance([r for r in rows if id(r) not in newest], healer,
                                                       mend_since=since))
        healer = replace(healer, hot_chance=fit_hot_chance(recent, healer, mend_since=since))
    return healer, sizes


def _logged_minima(row):
    """Lowest recorded reading and lowest health reconstructed after each damaging hit."""
    hp_max = row["hp_max"]
    low = min([row["hp_start"] or hp_max] + [h for _, h in _readings(row)])
    health = health_at(row)
    true_low = min([row["hp_start"] or hp_max] + [health(t) for t, a, _ in row["hits"] if a > 0])
    return low, true_low


def logged(row):
    """The log's values for one pull with a healer: healing on you from the healer's aimed heals and Prayer of Mending
    (overheal included and left out), lowest health share, and what the healer's mana bar paid for the heals aimed at
    you, as a share of its pool. Shields, dispels and buffs on you and UNAIMED heals are left out, as in the model."""
    healer = healer_of(row)
    hp_max = row["hp_max"]
    mine = [h for h in row["heals"] if h["src"] == healer and h["spell"] not in UNAIMED]
    low, true_low = _logged_minima(row)
    healing = {h["spell"] for h in mine} - MENDING
    at_me = [c for c in row["casts"] if c[1] == healer and c[6] and c[5] and c[2] in healing]
    periodic = {h["spell"] for h in mine if h["periodic"]}
    return dict(mends=sum(1 for h in mine if h["spell"] in MENDING), raw=sum(h["amount"] for h in mine),
                healed=sum(h["amount"] - h["over"] for h in mine),
                low=low / hp_max, true_low=true_low / hp_max,
                mana=sum(paid(c[2]) * c[3] / c[5] for c in at_me),
                heals=sum(1 for c in at_me if c[2] not in periodic), hots=sum(1 for c in at_me if c[2] in periodic))


def replay(row, healer, runs=RUNS, seed=0):
    """The recorded damage, the heals from anyone but the healer and its UNAIMED heals, with the healer modeled
    (attacked when the recorded enemy damage on it reached HEALER_ATTACKED of your maximum health): per run the
    healing on you from the healer (overheal included and left out), lowest health share, the healer's mana share
    and whether health reached 0."""
    hp_max = row["hp_max"]
    who = healer_of(row)
    outside = [(h["t"], h["amount"], h["hp"] is not None and h["src"] != who) for h in row["heals"]
               if h["src"] != who or h["spell"] in UNAIMED]
    timeline = sorted([(t, 0, -a, h is not None) for t, a, h in row["hits"] if a > 0]
                      + [(t, 1, a, read) for t, a, read in outside])
    out = []
    for k in range(runs):
        out.append(_replay_trial(row, hp_max, healer, timeline, seed + k))
    return out


def _replay_trial(row, hp_max, healer, timeline, seed):
    """Merge recorded hits and outside heals with the healer's scheduled casts and ticks."""
    state = ps.HealerState(healer, hp_max, random.Random(seed), attacked=healer_hit(row) >= HEALER_ATTACKED)
    health = min(hp_max, row["hp_start"] or hp_max)
    low, raw, healed, died = health, 0.0, 0.0, False
    true_low = health
    queue: list[tuple[float, int, str, float]] = []
    order = count()
    n = 0
    events = [(t, k, amount, None, read) for t, k, amount, read in timeline]
    kind: str | None
    while n < len(events) or queue:
        if queue and (n >= len(events) or queue[0][0] <= events[n][0]):
            t, _, kind, amount = heapq.heappop(queue)
            read = False
        else:
            t, _, amount, kind, read = events[n]
            n += 1
        if t > row["window"]:
            break
        if kind == "free":
            pass
        elif amount < 0:
            health += amount
            true_low = min(true_low, health)
            died = died or health <= 0
            state.took(t, -amount)
        else:
            gain = min(amount, hp_max - health)
            if kind is not None:
                raw += amount
                healed += gain
            health += gain
        if read:
            low = min(low, health)
        for at, what, size in state.act(t, health):
            heapq.heappush(queue, (at, next(order), what, size))
    return dict(raw=raw, healed=healed, low=low / hp_max, true_low=true_low / hp_max, mana=state.mana,
                died=died, heals=state.casts["heal"], hots=state.casts["hot"], mends=state.mends)


def validate(rows, healer, runs=RUNS, mend_since=None):
    """Per pull with a healer: the log's values and the replay's runs. Pulls that start before mend_since replay
    the healer without Prayer of Mending."""
    checked = []
    for n, row in enumerate(rows):
        if not healer_of(row) or not row["hp_max"] or not row["hits"]:
            continue
        h = replace(healer, mend=0.0) if mend_since and row["start"] < mend_since else healer
        checked.append(_checked(row, h, runs, n * runs))
    return checked


def _checked(row, healer, runs, seed):
    return dict(band=band(row["n_attackers"]), attackers=row["n_attackers"], log=logged(row),
                sim=replay(row, healer, runs, seed), name=row["log"], start=row["start"], healer_hit=healer_hit(row))


def shipped_replays(rows, runs=RUNS):
    """validate() with each pull's own healer as the simulator plays it (healer_on): the shipped fit, so pulls it
    was fitted on are included. calibration_lines of these is the survival target of ROADMAP.md."""
    checked = []
    for n, row in enumerate(rows):
        if not healer_of(row) or not row["hp_max"] or not row["hits"]:
            continue
        healer = healer_on(row["start"], [h for h in row["heals"] if h["kind"] == "party"])
        checked.append(_checked(row, healer, runs, n * runs))
    return checked


def validation_table(checked):
    """Markdown: per band, the log's total against the replay's mean, the mean absolute error per pull, and how
    often the log's value falls inside the middle 80% of the runs (80% when the model's spread is right)."""
    lines = ["| Pulls | Measure | Log | Model | Mean abs. error per pull | Log inside middle 80% |",
             "|---|---|---:|---:|---:|---:|"]
    for label in [b[2] for b in BANDS] + ["all"]:
        group = [c for c in checked if label in ("all", c["band"])]
        if not group:
            continue
        for key, name, scale in (("healed", "Healing on you, overheal left out", 1), ("raw", "Healing on you", 1),
                                 ("low", "Lowest health read, % of maximum", 100),
                                 ("true_low", "Lowest health after any hit, % of maximum", 100),
                                 ("mana", "Healer mana, % of pool", 100), ("heals", "Direct heals cast", 1),
                                 ("hots", "Heals over time cast", 1), ("mends", "Prayer of Mending heals", 1)):
            log = [c["log"][key] for c in group]
            sim = [mean(r[key] for r in c["sim"]) for c in group]
            inside = 0
            for c in group:
                v = sorted(r[key] for r in c["sim"])
                lo, hi = v[len(v) // 10], v[(9 * len(v)) // 10]
                inside += lo <= c["log"][key] <= hi
            if scale == 1:
                tot = f"{sum(log):,.0f} | {sum(sim):,.0f}"
            else:
                tot = f"{scale * mean(log):.1f} | {scale * mean(sim):.1f}"
            mae = scale * mean(abs(a - b) for a, b in zip(log, sim))
            lines.append(f"| {label} ({len(group)}) | {name} | {tot} | {mae:,.1f} | {inside / len(group):.0%} |")
    died = sum(mean(r["died"] for r in c["sim"]) for c in checked)
    lines += ["", f"Replayed pulls in which health reached 0: {died:.1f} expected over {len(checked)} pulls.", ""]
    lines += calibration_lines(checked)
    return "\n".join(lines)


# Pulls this large, and pulls in which enemies dealt the healer at least HEALER_ATTACKED of your maximum health,
# are reported apart in calibration_lines. On the logs of 7 November to 17 December 2026 the large pulls were 41 of
# 1,002 healed pulls with 3 of the 9 logged deaths, and the attacked healer 13 pulls with 5 of them, where the
# replay expected 0.2 (docs/parser-validation.md, "Healer replays by pull size and attacks on the healer"). The
# 0.6 cut is the bin edge of that table: below it the logged and expected deaths matched (4 against 4.0).
LARGE_PULL = 13
HEALER_ATTACKED = 0.6


def trace_healer(trace, sheet_hp):
    """Encounter fields for the healer of a recorded pull (rotation_observations trace): `healer` from healer_on,
    None without party heals, and `healer_attacked` from trace_healer_attacked."""
    heals = trace.get("party_heals")
    return dict(healer=healer_on(trace["start"], heals) if heals else None,
                healer_attacked=trace_healer_attacked(trace, sheet_hp))


def recorded_size(row, overrides=None):
    """A prepared pull's encounter. Under a health override the healer's heals stay sized for the recorded maximum."""
    encounter = row["encounter"]
    if "HP" not in (overrides or {}):
        return encounter
    recorded = (row["native"].get("health") or {}).get("max") or row["setup"].char["HP"]
    return replace(encounter, healer=sized_for(encounter.healer, recorded))


def trace_healer_attacked(trace, sheet_hp):
    """Whether enemies dealt the healer of a recorded pull (rotation_observations trace) at least HEALER_ATTACKED of
    your maximum health in the log, or `sheet_hp` without one; None for a trace read before enemy damage on other
    players was recorded, or without party heals."""
    max_hp = trace.get("player_max_hp") or sheet_hp
    if "party_hits" not in trace or not trace.get("party_heals") or not max_hp:
        return None
    by: Counter[str] = Counter()
    for h in trace["party_heals"]:
        by[h["src"]] += h["amount"] - h.get("over", 0)
    healer = by.most_common(1)[0][0]
    return trace["party_hits"].get(healer, 0) >= HEALER_ATTACKED * max_hp


def healer_hit(row):
    """Damage enemies dealt the healer during the fight, as a share of your maximum health (0 for rows scanned
    before party_hits was recorded)."""
    healer = healer_of(row)
    hit = sum(a for t, dst, a in row.get("party_hits", ()) if dst == healer and t <= row["end"])
    return hit / row["hp_max"] if row["hp_max"] else 0.0


def _in_group(c, label):
    if label == f"{LARGE_PULL}+ attackers":
        return c.get("attackers", 0) >= LARGE_PULL
    if label == "healer attacked":
        return c.get("healer_hit", 0) >= HEALER_ATTACKED
    if label == "healer not attacked":
        return c.get("healer_hit", 0) < HEALER_ATTACKED
    return label in ("all", c["band"])


def calibration_lines(checked):
    """Markdown: per pull size, how the replay's lowest health (read at the log's readings) compares with the log:
    mean bias, mean absolute error, the share of pulls whose logged value falls between the runs' 5th and 95th
    percentiles (90% when the spread is right), and pulls in which health reached 0 in the log (after any hit)
    against the replay's expected count."""
    lines = ["| Pulls | Lowest health, log | Model | Model minus log | Mean abs. error | Log inside 5th to 95th "
             "| Deaths, log | Deaths, model |", "|---|---:|---:|---:|---:|---:|---:|---:|"]
    labels = [label for _, _, label in BANDS]
    labels += [f"{LARGE_PULL}+ attackers", "healer attacked", "healer not attacked", "all"]
    for label in labels:
        group = [c for c in checked if _in_group(c, label)]
        if not group:
            continue
        log = [c["log"]["low"] for c in group]
        sim = [mean(r["low"] for r in c["sim"]) for c in group]
        inside = 0
        for c in group:
            v = sorted(r["low"] for r in c["sim"])
            inside += v[len(v) // 20] <= c["log"]["low"] <= v[(19 * len(v)) // 20]
        deaths = sum(c["log"]["true_low"] <= 0 for c in group)
        expected = sum(mean(r["died"] for r in c["sim"]) for c in group)
        lines.append(f"| {label} ({len(group)}) | {100 * mean(log):.1f} | {100 * mean(sim):.1f} | "
                     f"{100 * mean(b - a for a, b in zip(log, sim)):+.1f} | "
                     f"{100 * mean(abs(b - a) for a, b in zip(log, sim)):.1f} | {inside / len(group):.0%} | "
                     f"{deaths} | {expected:.1f} |")
    return lines


def _pct(a, b):
    return f"{100 * a / b:.1f}%" if b else "n/a"


def report(rows):
    """Markdown tables of the measurements over every row."""
    pulls = [pull_summary(r) for r in rows if r["hits"] or r["heals"]]
    grouped = [p for p in pulls if p["healer"]]
    lines = [f"Pulls with damage or healing: {len(pulls)}. Pulls in which a party member healed the character: "
             f"{len(grouped)} in {len({p['log'] for p in grouped})} logs.", ""]
    lines += _healing_by_spell_lines(pulls)
    lines += _band_lines(grouped)
    lines += _timing_lines(grouped)
    lines += _lowest_health_lines(pulls)
    return "\n".join(lines), pulls


def _healing_by_spell_lines(pulls):
    """Effective healing and overheal by source and spell, over 500 effective."""
    lines = []
    eff: Counter[str] = Counter()
    raw: Counter[str] = Counter()
    for p in pulls:
        eff.update(p["eff"])
        raw.update(p["raw"])
    lines += ["| Source | Spell | Effective | Overheal |", "|---|---|---:|---:|"]
    for key, v in eff.most_common():
        if v < 500:
            continue
        src, spell = key.split("|", 1)
        lines.append(f"| {src} | {spell} | {v:,.0f} | {_pct(raw[key] - v, raw[key])} |")
    lines.append("")
    return lines


def _band_lines(grouped):
    """Healer pulls by band: damage taken, healing returned and the healer's mana."""
    lines = []
    lines += ["| Pulls with a healer | Pulls | Damage taken | Healer on you | in the fight | Other healing "
              "| Healer mana, all casts | Healing on you per mana | Healer's share on you |",
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for _, _, label in BANDS:
        ps_ = [p for p in grouped if p["band"] == label]
        if not ps_:
            continue
        taken = sum(p["taken"] for p in ps_)
        on_me = sum(p["healer_on_me"] for p in ps_)
        fight = sum(p["healer_in_fight"] for p in ps_)
        other = sum(v for p in ps_ for k, v in p["eff"].items() if not k.startswith("healer|"))
        spent = sum(p["healer_spent"] for p in ps_)
        others = sum(p["healer_on_others"] for p in ps_)
        lines.append(f"| {label} | {len(ps_)} | {taken:,.0f} | {on_me:,.0f} ({_pct(on_me, taken)}) | "
                     f"{_pct(fight, taken)} | {other:,.0f} ({_pct(other, taken)}) | {spent:,.0f} | "
                     f"{on_me / spent if spent else 0:.2f} | {_pct(on_me, on_me + others)} |")
    lines.append("")
    return lines


def _timing_lines(grouped):
    """Health missing before each direct heal from the healer, and the healer's reaction time."""
    lines = []
    deficits = [d for p in grouped for d in p["deficits"]]
    if deficits:
        lines += [f"Health missing just before a direct heal from the healer ({len(deficits)} heals, median "
                  f"{median(deficits):.1%}):", "", "| Missing | Heals |", "|---|---:|"]
        for lo, hi in zip(DEFICIT_BINS, DEFICIT_BINS[1:]):
            n = sum(1 for d in deficits if lo <= d < hi)
            lines.append(f"| {lo:.0%} to {min(hi, 1):.0%} | {n} |")
        lines.append("")
    reactions = [p["reaction"] for p in grouped if p["reaction"] is not None]
    if reactions:
        lines += [f"Seconds from the first damage taken to the healer's first heal on you: median "
                  f"{median(reactions):.1f}, mean {mean(reactions):.1f} over {len(reactions)} pulls.", ""]
    return lines


def _lowest_health_lines(pulls):
    """Lowest health by band with and without a healer."""
    lines = []
    lines += ["| Lowest health in the pull | Pulls | Median | 10th percentile | Under 30% |",
              "|---|---:|---:|---:|---:|"]
    for healer in (True, False):
        for _, _, label in BANDS:
            ps_ = [p for p in pulls if bool(p["healer"]) == healer and p["band"] == label
                   and p["hp_min"] is not None and p["hp_max"]]
            if not ps_:
                continue
            low = sorted(p["hp_min"] / p["hp_max"] for p in ps_)
            lines.append(f"| {label}, {'healer' if healer else 'no healer'} | {len(low)} | {median(low):.0%} | "
                         f"{low[len(low) // 10]:.0%} | {sum(1 for x in low if x < 0.3)} |")
    lines.append("")
    return lines
