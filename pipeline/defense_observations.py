"""Track player-specific combat effects by native session and observed equipment."""
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from datetime import datetime
from itertools import groupby
import json
from math import isfinite
from pathlib import Path

from pipeline.generated import write_atomic
from pipeline import fpl_logs
from model import item_effects
from pipeline import combatant_info
from pipeline import combatlog_lines
from pipeline import reckoning_observations
from pipeline import redoubt_observations
from pipeline import rotation_observations as ro

SET = {275006, 287014, 275005, 287013, 287012}
ROOT = Path(__file__).resolve().parents[1] / "inputs" / "auto"
CACHE_VERSION = 7
# 505 of 508 isolated blocks at least 1 s after a trigger healed, 0 of 129 earlier
# blocks did (docs/parser-validation.md, Krol'dok Resolve cooldown).
RESOLVE_ICD_MS = 1000
# A worn item's proc from the known table (config/proc_rates.yaml) is counted against its trigger events while the
# last COMBATANT_INFO shows the item worn. Events within this many ms of a counted proc are the same proc (a damage
# and its aura, a heal and its buff).
PROC_SAME_MS = 100
PROC_EVENTS = {"SPELL_DAMAGE", "SPELL_MISSED", "SPELL_HEAL", "SPELL_ENERGIZE", "SPELL_AURA_APPLIED",
               "SPELL_AURA_REFRESH", "SPELL_EXTRA_ATTACKS", "SPELL_CAST_SUCCESS"}
# The harmful spells that roll a "spell" proc (item_effects.rates counts the same ones).
PROC_SPELLS = ("Judgement", "Exorcism", "Hammer of Wrath", "Consecration")
# A log rate replaces the prior once it rests on this many trigger events and procs (judgement; with 400 events at
# a 5% chance the binomial error is 22% of the rate, under the 25% of an unvalidated rate).
PROC_MIN_EVENTS, PROC_MIN_PROCS, PROC_PRIOR_WEIGHT = 400, 10, 20
# A proc with an internal cooldown (constants.yaml struck_cooldowns) is counted only against trigger events while the
# item is ready. A proc sooner than the cooldown less PROC_EARLY_S after the last one counts as early: early procs
# mean the listed cooldown is too long (judgement: 1 s covers log timestamps and aura order).
PROC_EARLY_S = 1.0
# The kind of hit that struck you, for the struck procs' split by trigger (does a spell hit roll the proc?).
STRUCK_KINDS = {"SWING_DAMAGE": "melee", "RANGE_DAMAGE": "ranged", "SPELL_PERIODIC_DAMAGE": "periodic"}
# Ogre Dominance gains and refreshes after physical contact, including fully blocked
# and absorbed swings (docs/parser-validation.md, Ogre Dominance triggers).
OGRE_ICD_MS = 3000
# Satchel of Potions (item 280766) outcomes by the spell ID each use logs (config/constants.yaml use_effects, read
# from the owner's logs): a Healing Potion, Restore Mana, Speed, or Nature damage on yourself.
SATCHEL_HEAL, SATCHEL_MANA, SATCHEL_SPEED, SATCHEL_HIT = 1309725, 1309726, 1309728, 1309685
RESOLVE_HEAL = 1324296     # Krol'dok Resolve's heal (config/constants.yaml)


def _amount(fields, index, optional=False):
    """An omitted suffix on a partial log line is not a measured zero."""
    try:
        raw = fields[index]
        if raw in ("nil", "") and not optional:
            return None
        value = combatlog_lines.log_num(raw)
    except (IndexError, ValueError):
        return None
    return value if isfinite(value) and value >= 0 else None


def _gross_mana(fields):
    if _amount(fields, 2) != 0:
        return None
    gained, over = _amount(fields, 0), _amount(fields, 1, optional=True)
    if gained is not None and over is not None:
        return gained + over
    return None


def _potion_amount(sid, fields):
    if sid == SATCHEL_MANA:
        return _gross_mana(fields)
    if sid == SATCHEL_SPEED:
        return 0
    raw = _amount(fields, 0)
    if sid == SATCHEL_HIT:
        return -raw if raw is not None else None
    over, absorbed = (_amount(fields, i, optional=True) for i in (2, 3))
    if None not in (raw, over, absorbed):
        return max(0, raw - over - absorbed)
    return None


def scan(path, me, cooldowns=None):
    """Counts for one log. cooldowns: {item id: internal cooldown in seconds} of worn procs."""
    counts: Counter[str] = Counter()
    events = combatlog_lines.iter_events(path, dict(bad_lines=0, events=Counter(), unexpected_layout=Counter()))
    # Logging can restart in the same file. No observations span that gap.
    for header, segment in groupby(events, key=lambda e: e.ev == "COMBAT_LOG_VERSION"):
        if not header:
            _scan_segment(segment, me, counts, cooldowns or {})
    return counts


def _combatant(e, cooldowns):
    """_scan_segment's state from your COMBATANT_INFO record: the time it holds until (30 minutes), talent ranks,
    worn set pieces, worn items with known proc rates and their proc spell IDs, the main hand and whether it has
    Shadow Oil (enchant 25). None when the record can't be read."""
    try:
        info = combatant_info.parse_combatant_info(e.raw)
    except ValueError:
        return None
    known = e.t + 1800
    ranks = {n["node_id"]: n["rank"] for n in info["talents"]}
    pieces = len(SET.intersection(i["item_id"] for i in info["items"]))
    table = item_effects.known_rates()
    worn = {i["item_id"]: table[i["item_id"]] for i in info["items"] if i["item_id"] in table}
    proc_ids = {sid: item for item, row in worn.items() for sid in (row.get("spell"), row.get("buff")) if sid}
    for item in worn:
        cd = (cooldowns or {}).get(item, (cooldowns or {}).get(str(item)))
        if cd:
            worn[item] = dict(worn[item], cooldown=float(cd))
    main = next((i for i in info["items"] if i["slot"] == 16), None)
    weapon = main["item_id"] if main else None
    coated = bool(main and main["enchants"][1:2] == [25])
    return known, ranks, pieces, worn, proc_ids, weapon, coated


def _attack_outcome(e, v):
    """An enemy attack on you: (its block or crit kind, whether it did damage), or None for a row without the fields
    a trial needs."""
    hurt = False
    if v in combatlog_lines.DAMAGE_EVENTS:
        if len(e.sfx) < 8 or _amount(e.sfx, 0) is None or _amount(e.sfx, 5, optional=True) is None:
            return None
        try:
            damage = combatlog_lines.damage_fields(e.sfx)
        except ValueError:
            return None
        hurt = damage["amount"] > 0
        kind = None
        if v in reckoning_observations.HIT_EVENTS:
            if damage["crit"]:
                kind = "blocked_crit" if damage["blocked"] else "crit"
            elif damage["blocked"]:
                kind = "block"
    elif e.sfx:
        kind = reckoning_observations.taken(e)
    else:
        return None
    return kind, hurt


def _count_potions(uses, potions, counts):
    """Pair each potion use with the one heal, mana or buff record within 100 ms after it."""
    for t in uses:
        counts["uses"] += 1
        matches = [p for p in potions if 0 <= p[0] - t <= 100]
        if len(matches) == 1:
            when, sid, value = matches[0]
            if value is None or sum(0 <= when - u <= 100 for u in uses) != 1:
                continue
            counts["outcomes"] += 1
            counts["mana" if sid == SATCHEL_MANA else "health"] += value


def _scan_segment(events, me, counts, cooldowns=None):
    """Add one log segment's trials to counts: talent ranks and worn items from your COMBATANT_INFO records, the
    defensive effects and item procs that followed incoming attacks (match_attacks), and health and mana from potions
    used. cooldowns carries each effect's internal cooldown between segments."""
    segment = _Segment(me, counts, cooldowns)
    for e in events:
        segment.add(e)
    _count_potions(segment.uses, segment.potions, counts)
    match_attacks(segment.attacks, segment.effects, counts, segment.contacts)


class _Segment:
    """The state of one log segment's scan: your latest COMBATANT_INFO (talent ranks, worn items, weapon) and the
    attacks, effects, potions and contacts seen so far."""

    def __init__(self, me, counts, cooldowns):
        self.me, self.counts, self.cooldowns = me, counts, cooldowns
        self.effects = defaultdict(list)
        self.attacks, self.uses, self.potions, self.contacts = [], [], [], []
        self.ranks, self.pieces, self.known, self.coated = {}, 0, float("-inf"), False
        self.worn, self.proc_ids, self.last_proc = {}, {}, {}
        self.weapon = None
        self.pool = None

    def add(self, e):
        me = self.me
        if e.ev == "COMBATANT_INFO":
            self._combatant(e)
            return
        if me not in (e.src, e.dst):
            return
        _, maximum = ro.mana_reading(e, me)
        if maximum and isfinite(maximum):
            self.pool = maximum
        if self.worn and e.t <= self.known:
            _count_procs(e, me, self.worn, self.proc_ids, self.last_proc, self.counts)
        if (e.ev in ("ENCHANT_APPLIED", "ENCHANT_REMOVED") and e.dst == me and self.weapon and len(e.row) >= 11
                and e.row[9] == "Shadow Oil" and combatlog_lines.int_or_none(e.row[10]) == self.weapon):
            self.coated = e.ev == "ENCHANT_APPLIED"
        if e.src == me:
            self._own_use(e)
        if e.dst != me:
            return
        if (combatlog_lines.is_hostile_npc(e.src, e.src_flags)
                and e.ev in combatlog_lines.DAMAGE_EVENTS | combatlog_lines.MISS_EVENTS):
            self._attack(e)
        if e.src == me:
            self._own_effect(e)

    def _combatant(self, e):
        if len(e.row) <= combatant_info.CI_GUID or e.row[combatant_info.CI_GUID] != self.me:
            return
        state = _combatant(e, self.cooldowns)
        if state is None:
            self.known = float("-inf")
            return
        self.known, self.ranks, self.pieces, self.worn, self.proc_ids, self.weapon, self.coated = state

    def _own_use(self, e):
        """Satchel uses and potions you took, and Shadow Oil attacks and hits while your weapon is coated."""
        t, v, sid, counts = e.t, e.ev, e.spell_id, self.counts
        if v == "SPELL_CAST_SUCCESS" and sid == SATCHEL_HIT:
            self.uses.append(round(t * 1000))
        if e.dst == self.me and (sid, v) in ((SATCHEL_HEAL, "SPELL_HEAL"), (SATCHEL_MANA, "SPELL_ENERGIZE"),
                                            (SATCHEL_SPEED, "SPELL_AURA_APPLIED"), (SATCHEL_HIT, "SPELL_DAMAGE")):
            self.potions.append((round(t * 1000), sid, _potion_amount(sid, e.sfx)))
        if not (self.coated and t <= self.known):
            return
        if v == "SWING_DAMAGE" or (v == "SPELL_DAMAGE" and e.spell_name == "Holy Strike"):
            if _amount(e.sfx, 0) is not None:
                counts["oil_attacks"] += 1
        if sid == 350026 and v in ("SPELL_DAMAGE", "SPELL_MISSED"):
            amount = _amount(e.sfx, 0) if v == "SPELL_DAMAGE" else 0
            if amount is not None:
                counts["oil_hits"] += 1
                counts["oil_damage"] += amount

    def _attack(self, e):
        """An enemy's attack on you, with the talent ranks and set pieces known at the time."""
        outcome = _attack_outcome(e, e.ev)
        if outcome is None:
            return
        kind, hurt = outcome
        t, known = e.t, self.known
        self.attacks.append((t, e.ev.startswith("SWING_"), kind, hurt,
                             self.ranks if t <= known else {}, self.pieces if t <= known else 0))
        if ro.ogre_contact(e):
            self.contacts.append(t)

    def _own_effect(self, e):
        """A defensive effect of yours landing on you: refund, Redoubt, Reckoning, Resolve, Ogre stacks."""
        t, v, sid, effects, counts = e.t, e.ev, e.spell_id, self.effects, self.counts
        if v == "SPELL_ENERGIZE" and sid == 1310925:
            amount = _gross_mana(e.sfx)
            if amount is None:
                return
            effects["refund"].append(t)
            if self.pool and self.ranks.get(110874) == 2 and t <= self.known:
                counts["refund_samples"] += 1
                counts["refund_fraction"] += amount / self.pool
                counts["refund_match"] += int(abs(amount - self.pool * .04) <= 1)
        if e.spell_name == "Redoubt" and v in redoubt_observations.PROC_EVENTS:
            effects["red"].append(t)
        if sid == 1326084 and v in ("SPELL_AURA_APPLIED", "SPELL_AURA_APPLIED_DOSE"):
            effects["reck"].append(t)
        if sid == RESOLVE_HEAL and v == "SPELL_HEAL":
            effects["resolve"].append(t)
        if sid == 1324308 and v in ("SPELL_AURA_APPLIED", "SPELL_AURA_APPLIED_DOSE"):
            effects["stack"].append(t)
            effects["ogre"].append(t)
        elif sid == 1324308 and v == "SPELL_AURA_REFRESH":
            # A dose can have a second record 0 or 1 ms later. At 20 stacks only
            # the refresh remains. Use the same 60 ms pairing limit as other trials.
            if not effects["ogre"] or round(t * 1000) - round(effects["ogre"][-1] * 1000) > 60:
                effects["ogre"].append(t)


def _count_procs(e, me, worn, proc_ids, last_proc, counts):
    """One event toward the worn items' proc rates: a trigger event for each item whose trigger it is, or a proc.
    last_proc holds, by item, the ms of its last counted proc and, under "struck", the ms and kind of the last hit
    that struck you; under ("pending", item) a struck proc logged before its hit waits for that hit's kind."""
    v = e.ev
    ms = round(e.t * 1000)
    if e.src == me and e.spell_id in proc_ids and v in PROC_EVENTS:
        _count_proc(proc_ids[e.spell_id], ms, worn, last_proc, counts)
        return
    trigger = _trigger(e, me)
    if trigger is None or _amount(e.sfx, 0) is None:
        return
    kind = None
    if trigger == "struck":
        kind = STRUCK_KINDS.get(v, "spell")
        last_proc["struck"] = (ms, kind)
    for item, row in worn.items():
        if row.get("trigger", "hit") == trigger:
            _count_roll(item, row, ms, kind, last_proc, counts)


def _count_proc(item, ms, worn, last_proc, counts):
    """Count a proc of item at ms (procs within PROC_SAME_MS of the last count as one), whether it came early for
    the item's cooldown, and the kind of hit that struck you when it is a struck proc."""
    before = last_proc.get(item)
    if before is not None and ms - before <= PROC_SAME_MS:
        return
    last_proc[item] = ms
    counts[f"proc_{item}"] += 1
    row = worn.get(item, {})
    cd = row.get("cooldown")
    if cd and before is not None:
        counts[f"proc_{item}_spaced"] += 1
        if ms - before < (cd - PROC_EARLY_S) * 1000:
            counts[f"proc_{item}_early"] += 1
    if row.get("trigger") == "struck":
        hit = last_proc.get("struck")
        if hit and 0 <= ms - hit[0] <= PROC_SAME_MS:
            counts[f"proc_{item}_by_{hit[1]}"] += 1
        else:
            last_proc[("pending", item)] = ms


def _trigger(e, me):
    """The proc trigger event e is: "hit" (your swing or Holy Strike), "spell" (a proc spell's damage), "struck"
    (an enemy's damage to you) or None."""
    v = e.ev
    if e.src == me and e.dst != me and v in ("SWING_DAMAGE", "SPELL_DAMAGE"):
        if v == "SWING_DAMAGE" or e.spell_name == "Holy Strike":
            return "hit"
        if e.spell_name and e.spell_name.startswith(PROC_SPELLS):
            return "spell"
        return None
    if e.dst == me and v in combatlog_lines.DAMAGE_EVENTS and combatlog_lines.is_hostile_npc(e.src, e.src_flags):
        return "struck"
    return None


def _count_roll(item, row, ms, kind, last_proc, counts):
    """Count one roll of item at ms unless it is cooling down; a struck hit (kind) first settles a proc logged
    before it."""
    if kind:
        pending = last_proc.pop(("pending", item), None)
        if pending is not None and 0 <= ms - pending <= PROC_SAME_MS:
            counts[f"proc_{item}_by_{kind}"] += 1
            counts[f"proc_{item}_n"] += 1       # the hit that rolled the proc logged after it
            counts[f"proc_{item}_n_{kind}"] += 1
            return
    cd = row.get("cooldown")
    before = last_proc.get(item)
    if cd and before is not None and ms - before < cd * 1000:
        return                                  # the item is cooling down: no roll
    counts[f"proc_{item}_n"] += 1
    if kind:
        counts[f"proc_{item}_n_{kind}"] += 1


def item_procs(items, counts):
    """Replace a worn item's proc rate by the rate in your logs once PROC_MIN_EVENTS trigger events and
    PROC_MIN_PROCS procs back it: the chance per trigger event, with PROC_PRIOR_WEIGHT events of the earlier rate as
    a prior, and its binomial error."""
    for section in ("equipped", "bags", "bank"):
        for item in items.get(section) or []:
            key = f"proc_{item.get('item_id')}"
            n, hits = counts.get(key + "_n", 0), counts.get(key, 0)
            if n < PROC_MIN_EVENTS or hits < PROC_MIN_PROCS:
                continue
            for e in item.get("effects") or []:
                if (e.get("trigger") not in item_effects.PROC_TRIGGERS or e.get("kind") == "none"
                        or e.get("rate_source") == "tooltip"):     # the game's own number stays
                    continue
                prior = e.get("chance")
                if prior is None:
                    prior = (e.get("ppm") or item_effects.DEFAULTS["hit_ppm"]) * 2.0 / 60   # a 2.0 s swing
                p = (hits + PROC_PRIOR_WEIGHT * prior) / (n + PROC_PRIOR_WEIGHT)
                e.update(chance=round(p, 5), ppm=None, rate_source="log",
                         rate_sd=round((p * (1 - p) / n) ** 0.5 / p, 3) if p > 0 else 1.0,
                         rate_note=f"{hits} procs in {n} trigger events in your logs")


def _take_trigger(times, when):
    """Consume the most recent unused attack in the 60 ms attribution window."""
    i = bisect_right(times, when) - 1
    if i >= 0 and when - times[i] <= 60:
        return times.pop(i)
    return None


def _trigger_times(procs, eligible, crits=(), *, include_unmatched=False):
    """Find cooldown starts in milliseconds, including attacks excluded from trials."""
    eligible, crits = list(eligible), list(crits)
    starts = []
    for when in procs:
        if _take_trigger(crits, when) is not None:
            continue
        trigger = _take_trigger(eligible, when)
        if trigger is not None:
            starts.append(trigger)
        elif include_unmatched:
            starts.append(when)
    return sorted(starts)


def _ready(starts, t, cooldown):
    j = bisect_left(starts, t)
    return not j or t - starts[j-1] >= cooldown


def match_attacks(attacks, effects, counts, contacts=()):
    """Count proc trials and matches in counts for one session's incoming attacks. An attack within 60 ms of another
    is skipped, because the effect it caused cannot be told apart. A trial matches when the effect occurs within 60
    ms after the attack. Reckoning on a block, Shield Specialization, Krol'dok Resolve and Ogre Dominance trials are
    split by whether their internal cooldown was over."""
    # Native timestamps have millisecond precision, including at the 60 ms boundary.
    attacks = sorted(attacks, key=lambda a: a[0])
    stamps = [round(a[0] * 1000) for a in attacks]
    procs = {name: sorted(round(t * 1000) for t in times) for name, times in effects.items()}
    crits = [t for t, a in zip(stamps, attacks) if a[2] in ("crit", "blocked_crit")]
    blocks = [t for t, a in zip(stamps, attacks) if a[2] in ("block", "absorb")]
    # Reckoning gives crits priority. A blocked crit still qualifies for a mana refund.
    reck_starts = _trigger_times(procs.get("reck", ()), blocks, crits)
    refund_blocks = [t for t, a in zip(stamps, attacks) if a[2] in ("block", "blocked_crit", "absorb")]
    refund_starts = _trigger_times(procs.get("refund", ()), refund_blocks, include_unmatched=True)
    # An unmatched self-heal still establishes that the cooldown started, just as a refund does.
    resolve_starts = _trigger_times(procs.get("resolve", ()), refund_blocks, include_unmatched=True)
    contact_ms = sorted(round(t * 1000) for t in contacts)
    ogre_starts = _trigger_times(procs.get("ogre", ()), contact_ms, include_unmatched=True)
    contact_times = set(contact_ms)

    starts = dict(reck=reck_starts, refund=refund_starts, resolve=resolve_starts, ogre=ogre_starts)
    for i, attack in enumerate(attacks):
        t = stamps[i]
        if (i and t - stamps[i-1] <= 60) or (i+1 < len(attacks) and stamps[i+1] - t <= 60):
            continue
        _attack_trials(counts, procs, t, attack, starts, t in contact_times)


def _trial(counts, procs, t, key, event):
    """Count a trial under key and a match when event follows the attack at t (ms) within 60 ms."""
    times = procs.get(event, ())
    j = bisect_left(times, t)
    counts[key + "_n"] += 1
    counts[key] += int(bisect_right(times, t + 60) > j)


def _attack_trials(counts, procs, t, attack, starts, contact):
    """The proc trials one isolated attack at t (ms) gives: Redoubt, Reckoning on a crit or a ready block, the Shield
    Specialization refund, Krol'dok Resolve, the stacking bonus and Ogre Dominance on first contact."""
    _, swing, kind, hurt, ranks, pieces = attack
    if swing and ranks.get(105626) == 5:
        _trial(counts, procs, t, "red", "red")
    if kind in ("crit", "blocked_crit") and ranks.get(105627):
        _trial(counts, procs, t, f"reck_{ranks[105627]}_crit", "reck")
    if kind == "block" and ranks.get(105627) and _ready(starts["reck"], t, 1500):
        _trial(counts, procs, t, f"reck_{ranks[105627]}_block", "reck")
    if kind in ("block", "blocked_crit"):
        if ranks.get(110874) == 2 and _ready(starts["refund"], t, 3000):
            _trial(counts, procs, t, "refund", "refund")
        if pieces >= 4:
            _trial(counts, procs, t, "resolve", "resolve")
            ready = _ready(starts["resolve"], t, RESOLVE_ICD_MS)
            _trial(counts, procs, t, "resolve_ready" if ready else "resolve_cooling", "resolve")
    if hurt and pieces >= 5:
        _trial(counts, procs, t, "stack", "stack")
    if pieces >= 5 and contact:
        ready = _ready(starts["ogre"], t, OGRE_ICD_MS)
        _trial(counts, procs, t, "ogre_ready" if ready else "ogre_cooling", "ogre")
        if ready and not hurt:
            _trial(counts, procs, t, "ogre_prevented", "ogre")


def load(guid, root=ROOT):
    """The cached defense.json for this character. An older cache version keeps its sessions under legacy_sessions,
    out of the estimates until a rescan of the same log replaces them. Empty when the file is missing, unreadable or
    another character's."""
    try:
        state = json.loads((root / "defense.json").read_text(encoding="utf8"))
        if state.get("guid") != guid:
            return {}
        version = state.get("version")
        if version == CACHE_VERSION:
            return state
        if version in (1, 2, 3, 4, 5, 6):
            # Original logs may be offline. Only a stable rescan can replace
            # these records or admit their counts into current estimates.
            legacy = state.get("legacy_sessions", {})
            for date, session in state.get("sessions", {}).items():
                legacy[date] = dict(session, version=version)
            return dict(guid=guid, version=CACHE_VERSION, sessions={}, counts={}, legacy_sessions=legacy)
    except (OSError, ValueError, AttributeError):
        pass
    return {}


def fitted(counts, key, prior):
    n = counts.get(key+"_n", 0)
    return (counts.get(key, 0) + 20*prior)/(n + 20)


def satchel(items, counts):
    n = counts.get("outcomes", 0)
    if n >= 20:
        for section in ("equipped", "bags", "bank"):
            for item in items.get(section) or []:
                if item.get("item_id") == 280766 and item.get("use_effect"):
                    item["use_effect"].update(heal=round(counts.get("health", 0)/n, 2),
                                              mana=round(counts.get("mana", 0)/n, 2))


def apply(talents, values, items, counts):
    """Preserve the tooltip as a prior. A missed log match is not proof a guaranteed effect failed."""
    satchel(items, counts)
    item_procs(items, counts)
    rank = talents.get("Reckoning", (0,))[0]
    red = talents.get("Redoubt", (0,))[0]
    updates = [("REDOUBT_PROC", "red", .1)] if red == 5 else []
    if rank:
        for kind in ("block", "crit"):
            field = "RECK_" + kind.upper()
            prior = (values.get(field) or {}).get("value")
            if prior and prior < 1:
                updates.append((field, f"reck_{rank}_{kind}", prior))
    for field, key, prior in updates:
        n = counts.get(key+"_n", 0)
        if n >= 30:
            values[field] = dict(value=fitted(counts, key, prior), source="native archive", n=n,
                                 note=f"{key}, 20 prior trials at {prior:.1%}")


def summarize(sessions):
    history: Counter[str] = Counter()
    rows = []
    for date, session in sorted(sessions.items()):
        c = Counter(session["counts"])
        for name in sorted(k[:-2] for k in c if k.endswith("_n")):
            n, prior = c[name+"_n"], history[name+"_n"]
            if prior:
                rows.append((date, name, n, n*history[name]/prior, c[name]))
        history.update(c)
    return history, rows


def proc_report(counts, table=None):
    """The worn items' procs in your logs against the rate the scores use: the item's tooltip or the known table."""
    table = item_effects.known_rates() if table is None else table
    items = sorted(int(k[5:-2]) for k in counts if k.startswith("proc_") and k.endswith("_n") and k[5:-2].isdigit())
    if not items:
        return []
    lines = ["", "## Worn item procs", "",
             "Trigger events are the item's own (your landed swings and Holy Strikes, your harmful spells, or hits "
             "that struck you) while the item was worn and, for a proc with an internal cooldown, ready. "
             "Expected procs use the rate in the table, a chance per event or procs a minute at a 2.0 s swing. "
             "Early procs came sooner than the listed cooldown and would mean that cooldown is too long.", "",
             "| Item | Trigger | Events | Procs | Rate | Table rate | Expected | Procs by hit | Early |",
             "|---|---|---:|---:|---:|---:|---:|---|---:|"]
    for item in items:
        row = table.get(item) or {}
        n, hits = counts.get(f"proc_{item}_n", 0), counts.get(f"proc_{item}", 0)
        rate = row.get("chance") or (row["ppm"] * 2.0 / 60 if row.get("ppm") else None)
        source = row.get("source") or "unknown"
        prior = f"{rate:.2%} ({source})" if rate else "none"
        expected = f"{n * rate:.1f}" if rate else ""
        kinds = ", ".join(f"{k} {counts[f'proc_{item}_by_{k}']}/{counts.get(f'proc_{item}_n_{k}', 0)}"
                          for k in ("melee", "ranged", "spell", "periodic") if counts.get(f"proc_{item}_n_{k}"))
        early = f"{counts.get(f'proc_{item}_early', 0)} of {counts[f'proc_{item}_spaced']}" \
            if counts.get(f"proc_{item}_spaced") else ""
        lines.append(f"| {row.get('name', item)} ({item}) | {row.get('trigger', 'hit')} | {n} | {hits} | "
                     f"{hits / n:.2%} | {prior} | {expected} | {kinds} | {early} |" if n else
                     f"| {row.get('name', item)} ({item}) | {row.get('trigger', 'hit')} | 0 | {hits} "
                     f"| | {prior} | | | |")
    lines += ["", f"A log rate replaces a table rate other than the tooltip's once it rests on {PROC_MIN_EVENTS} "
              f"events and {PROC_MIN_PROCS} procs. Procs by hit give procs/events for each kind of hit that struck "
              "you; a kind with events and no procs over many events does not roll the proc."]
    return lines


def report(counts, rows, pending=0):
    """defense-validation.md: matched trials, eligible trials and rate for each defensive and item effect in counts,
    then the estimate rows."""
    lines = ["# Defensive and item effects", "",
             "Talent ranks and equipment use the last player boss record for up to 30 minutes. "
             "Trials exclude attacks within 60 ms of another incoming attack. The block cooldowns are "
             "3 seconds for Shield Specialization, 1.5 seconds for Reckoning and 1 second for Krol'dok Resolve. "
             "The resolve row includes all isolated blocks with the set. The ready and cooling rows "
             "split those trials. "
             "The stack row counts Ogre Dominance gains on positive damage. The ogre rows count gains and "
             "refreshes on direct physical hits with a 3-second cooldown. Prevented hits are the subset of "
             "ready hits fully blocked or absorbed. "
             "A match measures event timing and does not prove causality.", "",
             "| Effect | Matched | Eligible | Rate |", "|---|---:|---:|---:|"]
    for key in sorted(k[:-2] for k in counts if k.endswith("_n")):
        n = counts[key+"_n"]
        lines.append(f"| {key} | {counts[key]} | {n} | {counts[key]/n:.1%} |")
    if counts["refund_samples"]:
        n = counts["refund_samples"]
        lines += ["", f"Shield Specialization averaged {counts['refund_fraction']/n:.2%} of the last known "
                  f"mana cap. {counts['refund_match']}/{n} gross refunds were within one mana of 4%."]
    if counts["oil_attacks"]:
        lines += ["", f"Shadow Oil had {counts['oil_hits']} Shadow Bolt outcomes and {counts['oil_damage']:.0f} damage "
                  f"across {counts['oil_attacks']} landed melee swings and Holy Strikes during observed coverage. "
                  "This ratio includes travel time and does not identify the triggering swing."]
    if counts["outcomes"]:
        n = counts["outcomes"]
        lines += ["", f"Satchel of Potions had {n} unambiguous outcomes from {counts['uses']} uses. "
                  f"Mean net health {counts['health']/n:.1f}, gross mana {counts['mana']/n:.1f} per known outcome."]
    lines += proc_report(counts)
    lines += ["", "## Later sessions compared with earlier rates", "",
              "| Session | Effect | Trials | Expected matches | Observed |", "|---|---|---:|---:|---:|"]
    lines += [f"| {date} | {key} | {n} | {expected:.1f} | {hits} |" for date, key, n, expected, hits in rows]
    if pending:
        unit = "session" if pending == 1 else "sessions"
        lines += ["", f"The estimates exclude {pending} older {unit} awaiting a stable rescan."]
    return "\n".join(lines) + "\n"


def refresh(cfg, root=ROOT):
    """Scan every combat log whose size or modification time changed, then write defense.json and defense-
    validation.md under root. A log that changes during its scan is left for the next refresh."""
    guid = cfg["character"]["guid"]
    cached = load(guid, root)
    sessions = cached.get("sessions", {})
    legacy = cached.get("legacy_sessions", {})
    for filename in fpl_logs.find_logs(cfg, None, 0, 4102444800):
        path = Path(filename)
        match = fpl_logs.LOG_NAME.fullmatch(path.name)
        assert match is not None  # find_logs returns matching filenames.
        stamp = "".join(match.groups())
        date = datetime.strptime(stamp, "%m%d%y%H%M%S").isoformat()
        stat = path.stat()
        fingerprint = [stat.st_size, stat.st_mtime_ns]
        if sessions.get(date, {}).get("fingerprint") != fingerprint:
            counts = scan(path, guid, cfg.get("struck_cooldowns"))
            after = path.stat()
            if fingerprint == [after.st_size, after.st_mtime_ns]:
                sessions[date] = dict(counts=counts, fingerprint=fingerprint)
                legacy.pop(date, None)
    counts, rows = summarize(sessions)
    state = dict(guid=guid, version=CACHE_VERSION, sessions=sessions, counts=counts, legacy_sessions=legacy)
    write_atomic(root / "defense.json", json.dumps(state, indent=2) + "\n")
    write_atomic(root / "defense-validation.md", report(counts, rows, len(legacy)))
    return state
