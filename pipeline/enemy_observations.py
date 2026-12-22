"""Enemy profiles by creature ID from native swings, spells and health observations."""
import math
import typing
from collections import Counter, defaultdict
from datetime import datetime

from pipeline import history_files
from pipeline.generated import write_atomic
from pipeline.combatlog_lines import offhand_miss
from model import pull_sim as ps

# A kind is called dual wielding, or not, when its misses are this many times likelier under one rate
# than the other. A judgement: at the rates measured it takes about 30 swings, and it leaves a kind with
# fewer swings unclassified, which the simulator treats as one weapon.
LIKELIHOOD_RATIO = 100.0


def session_key(log_name):
    """The dungeon history's session key for a combat log file name, or None."""
    from pipeline import fpl_logs
    match = fpl_logs.LOG_NAME.fullmatch(log_name or "")
    return datetime.strptime("".join(match.groups()), "%m%d%y%H%M%S").isoformat() if match else None


def tallies(sessions, skip=()):
    """{creature id: [swings that rolled on the hit table, misses, name]} over the history's sessions, leaving
    out the session keys in `skip` (a validation must not classify an enemy from the pulls it checks)."""
    out: dict[int, list] = {}
    for key, session in (sessions or {}).items():
        if key in skip:
            continue
        for row in session["rows"]:
            for enemy in row["enemies"]:
                if enemy.get("rolls") is None:
                    continue
                kind = out.setdefault(enemy["id"], [0, 0, enemy["name"]])
                kind[0] += enemy["rolls"]
                kind[1] += enemy["misses"]
    return out


def dual_wield(rolls, misses, base):
    """True or False when the misses decide it by LIKELIHOOD_RATIO, None when they do not. `base` is the miss
    rate of an enemy with one weapon."""
    low = min(max(base, 1e-6), 1 - ps.DUAL_WIELD_MISS - 1e-6)
    high = low + ps.DUAL_WIELD_MISS
    log_ratio = misses * math.log(high / low) + (rolls - misses) * math.log((1 - high) / (1 - low))
    limit = math.log(LIKELIHOOD_RATIO)
    return True if log_ratio > limit else False if log_ratio < -limit else None


def dual_wielders(sessions, skip=()):
    """Use a native off-hand flag or the miss-rate test. Neither may draw from excluded sessions."""
    observed = frozenset(e["id"] for key, session in (sessions or {}).items() if key not in skip
                         for row in session["rows"] for e in row["enemies"] if e.get("offhand"))
    counted = tallies(sessions, skip)
    rolls, misses = (sum(kind[k] for kind in counted.values()) for k in (0, 1))
    if not rolls:
        return observed
    inferred = (npc for npc, kind in counted.items() if dual_wield(kind[0], kind[1], misses / rolls))
    return observed.union(inferred)


def replay_sample(sessions, data):
    """Exclude the export's sessions from both the one-weapon rate and the per-kind counts."""
    skip = {session_key(p.get("log")) for p in data.get("per_pull", ()) if not p.get("skip")}
    if not skip or None in skip:
        return {}
    return {key: session for key, session in (sessions or {}).items() if key not in skip
            and any(e.get("rolls") for row in session["rows"] for e in row["enemies"])}


def mark(sessions, skip=(), kinds=None):
    """Set dual_wield on every enemy row of the sessions, from the sessions outside `skip`, and with kind profiles
    (kind_profiles) set `kind`: the kind's mean swing before armor at the row's level, its seconds between swings
    and the share of those swings aimed at you. Returns the dual wielding ids."""
    ids = dual_wielders(sessions, skip)
    for session in (sessions or {}).values():
        for row in session["rows"]:
            for enemy in row["enemies"]:
                enemy["dual_wield"] = enemy["id"] in ids
                if kinds:
                    profile = kinds["kinds"].get(str(enemy["id"]))
                    hit = hit_at(kinds, enemy["id"], enemy.get("level"))
                    enemy["kind"] = dict(hit=hit, speed=profile["speed"] if profile else kinds["speed"],
                                         power=profile.get("power") if profile else None,
                                         swing_school=profile.get("swing_school", 1) if profile else 1,
                                         uptime=profile["uptime"] if profile else kinds["uptime"])
    return ids


# ----- kind profiles read straight from the combat logs -----
#
# Every creature's swings and spells at the character, from every current and archived combat log, cached by file
# size and modification time. Measurements in docs/parser-validation.md, "Enemy kinds by NPC ID".

SCAN_VERSION = 4
KINDS_VERSION = 1
NO_ROLL = ("IMMUNE", "EVADE")
GAP_RANGE = (0.3, 6.0)      # s between two swings of one creature; a longer gap is a pause, not its speed
MIN_GAPS = 20               # a kind's own speed needs this many gaps, otherwise the pooled median is used
RATE_PRIOR_SECONDS = 20.0   # judgement: a kind's swing rate at you counts the pooled rate as this much contact
SPELL_PRIOR_SECONDS = 60.0  # judgement: the same for its spell damage per second, by school
MIN_CONTACT = 3.0           # s of contact a unit needs to count toward rates
MIN_LANDED = 10             # landed hits a kind needs before its hit size is estimated
# Advanced block layout: 0 unit GUID, 3 maximum health, 10 power type (0 mana, 1 rage, 3 energy), 18 level (NPC)
# or item level (player).
ADV_N, ADV_HP, ADV_PTYPE, ADV_LEVEL = 19, 3, 10, 18


def _stamp(text):
    """Seconds since the epoch for a log timestamp such as 12/13/2026 21:29:19.391-5 (the offset is dropped:
    only differences within one file are used)."""
    head = text.rsplit("-", 1)[0].rsplit("+", 1)[0]
    return datetime.strptime(head, "%m/%d/%Y %H:%M:%S.%f").timestamp()


def _num(value):
    try:
        return int(float(value))
    except ValueError:
        return None


def scan_log(path, me):
    """Every creature's swings and damaging spells at `me` in one combat log.

    units: {guid: [name, first, last, death, level, max health, power type]} for creatures that exchanged damage
    with you.
    swings: [t, guid, outcome, base, crit, crush, school, offhand]. Base precedes armor and crits.
    Only SWING_MISSED identifies the off hand. False means no observation.
    spells: [t, guid, spell id, name, school, amount, crit, miss type].
    gaps: {guid: seconds between its swings at anyone, within GAP_RANGE}. levels: [t, your level], from your
    COMBATANT_INFO lines at boss encounters (talent points + 9, docs/parser-validation.md)."""
    scan = _LogScan(me)
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            scan.add(line)
    return scan.result()


def _creature(guid):
    return guid.startswith(("Creature-", "Vehicle-"))


class _LogScan:
    """scan_log's running state over one log's lines."""

    def __init__(self, me):
        self.me = me
        self.units, self.swings, self.spells, self.levels = {}, [], [], []
        self.times = {}
        self.info = "COMBATANT_INFO," + me

    def add(self, line):
        if self.info in line:
            self._combatant(line)
            return
        if "Creature-" not in line and "Vehicle-" not in line:
            return
        parsed = _creature_event(line)
        if parsed is None:
            return
        t, event, row = parsed
        src, dst = row[1], row[5]
        if event == "UNIT_DIED":
            if dst in self.units:
                self.units[dst][3] = t
            return
        if self.me not in (src, dst):
            if _creature(src) and event in ("SWING_DAMAGE", "SWING_MISSED"):
                self.times.setdefault(src, []).append(t)
            return
        suffix = self._note_units(t, event, row)
        if _creature(src) and dst == self.me:
            self._attack(t, event, row, suffix)

    def _combatant(self, line):
        from pipeline import combatant_info
        stamp, _, rest = line.rstrip("\r\n").partition("  ")
        try:
            self.levels.append([_stamp(stamp), combatant_info.parse_combatant_info(rest)["talent_points"] + 9])
        except ValueError:
            pass

    def _note_units(self, t, event, row):
        """Record the creatures in an event with you (name, first and last time, level and max health from the
        advanced fields); returns the event's suffix fields."""
        from pipeline import combatlog_lines
        units = self.units
        for guid, name in ((row[1], row[2]), (row[5], row[6])):
            if _creature(guid):
                unit = units.setdefault(guid, [name, t, t, None, None, None, None])
                unit[2] = t
        at = 9 + (3 if event.startswith(("SPELL_", "RANGE_")) else 0)
        adv = row[at:at + ADV_N] if len(row) >= at + ADV_N and combatlog_lines.looks_like_guid(row[at]) else None
        if adv and adv[0] in units:
            level, hp, power = _num(adv[ADV_LEVEL]), _num(adv[ADV_HP]), _num(adv[ADV_PTYPE])
            if level and level > 0:
                units[adv[0]][4] = level
            if hp:
                units[adv[0]][5] = hp
            if power is not None and power >= 0:
                units[adv[0]][6] = power
        return row[at + ADV_N:] if adv else row[at:]

    def _attack(self, t, event, row, suffix):
        """A creature's swing or damaging spell at you."""
        from pipeline import combatlog_lines
        src = row[1]
        g = lambda k: suffix[k] if k < len(suffix) else "nil"
        if event == "SWING_DAMAGE":
            self.times.setdefault(src, []).append(t)
            self.swings.append([t, src, "HIT", _num(g(1)), g(7) == "1", g(9) == "1", _num(g(3)), False])
        elif event == "SWING_MISSED":
            self.times.setdefault(src, []).append(t)
            base = _num(g(3)) if g(0) in ("BLOCK", "ABSORB") and g(3) != "nil" else None
            self.swings.append([t, src, g(0), base, g(4) == "1", False, None, offhand_miss(suffix)])
        elif event in combatlog_lines.DAMAGE_EVENTS and event != "DAMAGE_SHIELD" and row[9].isdigit():
            amount = _num(g(0))
            if amount is not None:
                self.spells.append([t, src, int(row[9]), row[10], combatlog_lines.flag(row[11]),
                                    amount, g(7) == "1", None])
        elif event in combatlog_lines.MISS_EVENTS and event != "DAMAGE_SHIELD_MISSED" and row[9].isdigit():
            self.spells.append([t, src, int(row[9]), row[10], combatlog_lines.flag(row[11]), 0, False, g(0)])

    def result(self):
        keep = {s[1] for s in self.swings} | {s[1] for s in self.spells}
        gaps = {}
        for guid in keep:
            stamps = sorted(self.times.get(guid, ()))
            gaps[guid] = [round(b - a, 3) for a, b in zip(stamps, stamps[1:]) if GAP_RANGE[0] < b - a < GAP_RANGE[1]]
        return dict(units={g: self.units[g] for g in keep if g in self.units}, swings=self.swings,
                    spells=self.spells, gaps=gaps, levels=self.levels)


def _creature_event(line):
    """(time, event, csv row) of a damage, miss or death line with at least 9 fields; None for other lines."""
    import csv
    stamp, sep, rest = line.rstrip("\r\n").partition("  ")
    event = rest[:rest.find(",")]
    if not sep or not event.startswith(("SWING_DAMAGE", "SWING_MISSED", "SPELL_", "RANGE_", "UNIT_DIED")) \
            or event == "SWING_DAMAGE_LANDED" or event.startswith(("SPELL_AURA", "SPELL_CAST", "SPELL_ENERGIZE",
                                                                   "SPELL_PERIODIC_ENERGIZE")):
        return None
    try:
        row = next(csv.reader([rest]))
        t = _stamp(stamp)
    except (ValueError, csv.Error, StopIteration):
        return None
    return (t, event, row) if len(row) >= 9 else None


def scanned(paths, me, cache_path=None):
    """{session key: scan_log result} for the log files, reusing the cache where a file is unchanged."""
    import json
    import os
    try:
        cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path and cache_path.exists() else {}
    except (OSError, ValueError):
        cache = {}
    if cache.get("version") != SCAN_VERSION or cache.get("guid") != me:
        cache = dict(version=SCAN_VERSION, guid=me, logs={})
    out = {}
    for path in paths:
        key = session_key(os.path.basename(path))
        if key is None:
            continue
        stat = os.stat(path)
        fingerprint = [stat.st_size, stat.st_mtime_ns]
        entry = cache["logs"].get(key)
        if not entry or entry["fingerprint"] != fingerprint:
            entry = cache["logs"][key] = dict(fingerprint=fingerprint, scan=scan_log(path, me))
        out[key] = entry["scan"]
    if cache_path:
        history_files.write_json(cache_path, cache, json.dumps(cache, separators=(",", ":")) + "\n")
    return out


def unit_rows(sessions):
    """One row per creature in each session: its kind, level, contact time, swing outcomes at you, landed hit sizes
    before armor, swing gaps and spell damage by school. Your level is the latest COMBATANT_INFO reading before
    the creature's first contact, else the earliest one after it, else the last one of an earlier session."""
    rows = []
    carried = None
    for key in sorted(sessions):
        scan = sessions[key]
        levels = sorted(scan["levels"])
        own = defaultdict(list)
        for swing in scan["swings"]:
            own[swing[1]].append(swing)
        casts = defaultdict(list)
        for spell in scan["spells"]:
            casts[spell[1]].append(spell)
        for guid, unit in scan["units"].items():
            npc = guid_npc_id(guid)
            if npc is not None:
                rows.append(_unit_row(key, scan, guid, npc, unit, (levels, carried), (own[guid], casts[guid])))
        if levels:
            carried = levels[-1][1]
    return rows


def _player_level(first, levels_carried):
    levels, carried = levels_carried
    before = [lv for t, lv in levels if t <= first]
    return before[-1] if before else levels[0][1] if levels else carried


def _landed_hits(swings):
    return [s[3] for s in swings if s[2] == "HIT" and s[3] and not s[4] and not s[5]]


def _unit_row(key, scan, guid, npc, unit, levels_carried, events):
    """unit_rows' row for one creature: (name, first, last, death, level, hp) from the scan, your level from the
    session's readings or the carried one, and its swings at you and spells."""
    name, first, last, death, level, hp = unit[:6]
    own, casts = events
    player = _player_level(first, levels_carried)
    end = death if death is not None and death >= first else last
    swings = [s for s in own if s[2] not in NO_ROLL]
    schools: defaultdict[str, list[float]] = defaultdict(lambda: [0, 0])
    for spell in casts:
        schools[str(spell[4])][0] += 1
        schools[str(spell[4])][1] += spell[5]
    return dict(
        session=key, npc=npc, name=name, level=level, player=player, contact=max(0.0, end - first),
        power=unit[6] if len(unit) > 6 else None,
        life=death - first if death is not None and death >= first else None, hp=hp,
        rolls=len(swings), misses=sum(s[2] == "MISS" for s in swings), crits=sum(bool(s[4]) for s in swings),
        offhand=any(len(s) > 7 and s[7] for s in own),
        crushes=sum(bool(s[5]) for s in swings),
        swing_schools=sorted({s[6] for s in swings if len(s) > 6 and s[6]}),
        landed=_landed_hits(swings),
        gaps=scan["gaps"].get(guid, []), schools={k: v for k, v in schools.items()},
        spell_names=sorted({s[3] for s in casts if s[5] > 0}))


def guid_npc_id(guid):
    """The sixth GUID field as an NPC ID for any unit type, pets included (combatlog_lines.npc_id takes only
    Creature and Vehicle GUIDs), or None."""
    parts = guid.split("-")
    return int(parts[5]) if len(parts) > 5 and parts[5].isdigit() else None


def level_curve(rows):
    """(a, b) of log(hit before armor) = a + b x enemy level, least squares over every landed hit."""
    xs, ys = [], []
    for row in rows:
        if row["level"]:
            for base in row["landed"]:
                xs.append(row["level"])
                ys.append(math.log(base))
    if len(xs) < 2:
        return None
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx if sxx else 0.0
    return my - b * mx, b


def kind_profiles(rows, skip=()):
    """Per creature kind: hit size relative to the level curve, spread, swing speed, swing rate at you, spell
    damage per second by school, lifetime and health, each shrunk toward the pooled value by its sample.

    Hit size: the mean log ratio of a kind's landed hits to the level curve, shrunk by tau2 / (tau2 + within / n)
    (empirical Bayes: tau2 is the spread of the kind means less their sampling variance)."""
    rows = [r for r in rows if r["session"] not in skip]
    curve = level_curve(rows)
    if curve is None:
        return None
    a, b = curve
    groups = defaultdict(list)
    for row in rows:
        groups[row["npc"]].append(row)
    residuals = {npc: [math.log(x) - (a + b * r["level"]) for r in group if r["level"] for x in r["landed"]]
                 for npc, group in groups.items()}
    pooled = _pooled_kind(rows, residuals)
    dual = dual_wielders_from_rows(rows)
    kinds = {npc: _one_kind(group, residuals[npc], pooled, npc in dual) for npc, group in groups.items()}
    mu, tau2, speed0, rate0, spell0 = (pooled[k] for k in ("mu", "tau2", "speed", "rate", "spells"))
    return dict(version=KINDS_VERSION, curve=[round(a, 4), round(b, 5)], hit_shift=round(mu, 4),
                tau=round(math.sqrt(tau2), 4),
                speed=round(speed0, 3), rate=round(rate0, 4), uptime=round(min(1.0, rate0 * speed0), 3),
                spells={k: round(v, 2) for k, v in spell0.items()}, units=len(rows),
                sessions=len({r["session"] for r in rows}), kinds={str(k): v for k, v in kinds.items()})


def _pooled_kind(rows, residuals):
    """The values every kind is shrunk toward: mean log hit ratio (mu), its within-kind variance, the spread of kind
    means (tau2), median swing gap, swing rate per second of contact and spell damage per second by school."""
    from statistics import mean, median, pvariance
    pooled = [v for values in residuals.values() for v in values]
    mu, within = mean(pooled), pvariance(pooled)
    means = [(mean(v), len(v)) for v in residuals.values() if len(v) >= MIN_LANDED]
    tau2 = max(1e-4, pvariance([m for m, _ in means]) - mean([within / n
        for _, n in means])) if len(means) > 1 else 1e-4
    gaps = [g for row in rows for g in row["gaps"]]
    timed = [r for r in rows if r["contact"] >= MIN_CONTACT]
    contact0 = sum(r["contact"] for r in timed)
    spell0: defaultdict[str, float] = defaultdict(float)
    for row in timed:
        for school, (_, damage) in row["schools"].items():
            spell0[school] += damage / contact0
    return dict(mu=mu, within=within, tau2=tau2, speed=median(gaps) if gaps else 2.0,
                rate=sum(r["rolls"] for r in timed) / contact0 if contact0 else 0.0, spells=spell0)


def _kind_spells(mine, contact, spell0):
    """Spell damage per second by school for one kind, shrunk toward spell0 by SPELL_PRIOR_SECONDS; schools under
    0.05 are left out."""
    spells = {}
    for school in set(spell0) | {s for r in mine for s in r["schools"]}:
        damage = sum(r["schools"].get(school, (0, 0))[1] for r in mine)
        value = (damage + spell0[school] * SPELL_PRIOR_SECONDS) / (contact + SPELL_PRIOR_SECONDS)
        if value >= 0.05:
            spells[school] = round(value, 2)
    return spells


def _kind_hit(res, pooled):
    """(log hit ratio shrunk toward pooled mu, spread of the landed hits or None under MIN_LANDED) for one kind's
    log hit residuals res."""
    from statistics import mean, pvariance
    if not res:
        return pooled["mu"], None
    mu, tau2 = pooled["mu"], pooled["tau2"]
    ratio = mu + (mean(res) - mu) * tau2 / (tau2 + pooled["within"] / len(res))
    if len(res) < MIN_LANDED:
        return ratio, None
    hits = [math.exp(v) for v in res]
    return ratio, min(0.5, 1.7 * math.sqrt(pvariance(hits)) / mean(hits))


def _kind_swings(group, pooled):
    """(swing gap median, gaps seen, rows with MIN_CONTACT, their contact seconds, swing rate shrunk toward the
    pooled rate by RATE_PRIOR_SECONDS) for one kind."""
    from statistics import median
    own_gaps = [g for r in group for g in r["gaps"]]
    speed = median(own_gaps) if len(own_gaps) >= MIN_GAPS else pooled["speed"]
    mine = [r for r in group if r["contact"] >= MIN_CONTACT]
    contact = sum(r["contact"] for r in mine)
    rate = (sum(r["rolls"] for r in mine) + pooled["rate"] * RATE_PRIOR_SECONDS) / (contact + RATE_PRIOR_SECONDS)
    return speed, own_gaps, mine, contact, rate


def _rounded_median(values, digits):
    from statistics import median
    return round(median(values), digits) if values else None


def _one_kind(group, res, pooled, dual):
    """One kind's profile from its rows (group) and log hit residuals (res), shrunk toward pooled."""
    ratio, spread = _kind_hit(res, pooled)
    speed, own_gaps, mine, contact, rate = _kind_swings(group, pooled)
    levels = [r["level"] for r in group if r["level"]]
    lives = [r["life"] for r in group if r["life"] is not None]
    # One school per NPC ID across 42,508 landed swings. Mixed or missing
    # samples retain the physical assumption. See parser validation.
    masks = {s for r in group for s in r.get("swing_schools", ())}
    powers = Counter(r["power"] for r in group if r.get("power") is not None)
    return dict(
        power=powers.most_common(1)[0][0] if powers else None,
        swing_school=next(iter(masks)) if len(masks) == 1 else 1,
        name=group[-1]["name"], units=len(group), sessions=len({r["session"] for r in group}),
        levels=[min(levels), max(levels)] if levels else None, landed=len(res), hit_ratio=round(math.exp(ratio), 4),
        spread=round(spread, 3) if spread is not None else None, speed=round(speed, 3), gaps=len(own_gaps),
        rate=round(rate, 4), contact=round(contact, 1), uptime=round(min(1.0, rate * speed), 3),
        spells=_kind_spells(mine, contact, pooled["spells"]),
        spell_names=sorted({n for r in group for n in r["spell_names"]})[:6],
        rolls=sum(r["rolls"] for r in group), misses=sum(r["misses"] for r in group),
        crits=sum(r["crits"] for r in group), dual_wield=dual, life=_rounded_median(lives, 1),
        kills=len(lives), hp=_rounded_median([r["hp"] for r in group if r["hp"]], None))


def dual_wielders_from_rows(rows):
    observed = frozenset(r["npc"] for r in rows if r.get("offhand"))
    rolls = sum(r["rolls"] for r in rows)
    misses = sum(r["misses"] for r in rows)
    if not rolls:
        return observed
    counted: defaultdict[int, list[int]] = defaultdict(lambda: [0, 0])
    for row in rows:
        counted[row["npc"]][0] += row["rolls"]
        counted[row["npc"]][1] += row["misses"]
    return observed.union(npc for npc, (n, m) in counted.items() if dual_wield(n, m, misses / rolls))


def hit_at(profiles, npc, level):
    """A kind's mean swing before armor at an enemy level, or the pooled value at that level when the kind is
    unknown, or None without profiles or a level."""
    if not profiles or not level:
        return None
    a, b = profiles["curve"]
    kind = profiles["kinds"].get(str(npc))
    shift = math.log(kind["hit_ratio"]) if kind else profiles["hit_shift"]
    return math.exp(a + b * level + shift)


def held_out(rows):
    """Leave one session out: each unit's mean landed hit and its swings at you per second of contact, predicted
    from the other sessions by the pooled level curve and by its kind's profile. Returns the hit-weighted mean
    absolute relative error of each, and the same for the rate weighted by contact."""
    totals: defaultdict[str, float] = defaultdict(float)
    for key in sorted({r["session"] for r in rows}):
        test = [r for r in rows if r["session"] == key]
        profiles = kind_profiles(rows, skip={key})
        if profiles is None:
            continue
        a, b = profiles["curve"]
        for row in test:
            kind = profiles["kinds"].get(str(row["npc"]))
            if row["landed"] and row["level"]:
                seen = sum(row["landed"]) / len(row["landed"])
                n = len(row["landed"])
                pooled = math.exp(a + b * row["level"] + profiles["hit_shift"])
                totals["hit_n"] += n
                totals["hit_pooled"] += n * abs(pooled / seen - 1)
                totals["hit_kind"] += n * abs(hit_at(profiles, row["npc"], row["level"]) / seen - 1)
                totals["hit_known"] += n * bool(kind)
                if kind:
                    totals["hit_known_pooled"] += n * abs(pooled / seen - 1)
                    totals["hit_known_kind"] += n * abs(hit_at(profiles, row["npc"], row["level"]) / seen - 1)
            if row["contact"] >= MIN_CONTACT:
                seen = row["rolls"] / row["contact"]
                w = row["contact"]
                totals["rate_w"] += w
                totals["rate_pooled"] += w * abs(profiles["rate"] - seen)
                totals["rate_kind"] += w * abs((kind["rate"] if kind else profiles["rate"]) - seen)
                totals["rate_seen"] += w * seen
    out = {}
    if totals["hit_n"]:
        out["hit"] = dict(landed=int(totals["hit_n"]), known_share=round(totals["hit_known"] / totals["hit_n"], 3),
                          pooled=round(totals["hit_pooled"] / totals["hit_n"], 3),
                          kind=round(totals["hit_kind"] / totals["hit_n"], 3),
                          known_pooled=round(totals["hit_known_pooled"] / max(1.0, totals["hit_known"]), 3),
                          known_kind=round(totals["hit_known_kind"] / max(1.0, totals["hit_known"]), 3))
    if totals["rate_w"]:
        mean_rate = totals["rate_seen"] / totals["rate_w"]
        out["rate"] = dict(seconds=round(totals["rate_w"]), mean=round(mean_rate, 4),
                           pooled=round(totals["rate_pooled"] / totals["rate_w"] / mean_rate, 3),
                           kind=round(totals["rate_kind"] / totals["rate_w"] / mean_rate, 3))
    return out


SCHOOLS = {"1": "Physical", "2": "Holy", "4": "Fire", "8": "Nature", "16": "Frost", "32": "Shadow", "64": "Arcane"}


def swing_mix(weighted):
    """Relative damage before avoidance, armor and block. Each enemy contributes
    its attempt count times its own mean raw hit, including for avoided attempts."""
    # Fractional weights need real totals and zero for missing schools.
    attempts = typing.cast(dict[str, float], Counter())
    damage = typing.cast(dict[str, float], Counter())
    samples = pulls = 0
    for weight, row in weighted:
        pulls += 1
        for enemy in row["enemies"]:
            rolls = enemy.get("rolls", len(enemy.get("swing_times", ())))
            kind = enemy.get("kind") or {}
            raw = enemy.get("raw") or kind.get("hit") or row.get("raw")
            if not rolls or not raw:
                continue
            school = SCHOOLS.get(str(kind.get("swing_school", 1)), "Physical").upper()
            samples += rolls
            attempts[school] += weight * rolls
            damage[school] += weight * rolls * raw
    total = sum(damage.values())
    if not total or damage["PHYSICAL"] == total:
        return None
    return dict(physical=attempts["PHYSICAL"] / sum(attempts.values()), pulls=pulls, samples=samples,
                damage={s: n / total for s, n in damage.items() if s != "PHYSICAL"})


def describe(profiles, check, rows):
    """Markdown report of the kind profiles: the pooled values, the held-out check and one line per kind."""
    a, b = profiles["curve"]
    young = [r for r in rows if r["player"] is not None and r["player"] < 40]
    old = [r for r in rows if r["player"] is not None and r["player"] >= 40]
    rate = lambda group, key: sum(r[key] for r in group) / max(1, sum(r["rolls"] for r in group))
    lines = ["# Enemy kinds", "",
             f"{profiles['units']:,} enemies of {len(profiles['kinds'])} kinds in {profiles['sessions']} combat logs, "
             "every swing and damaging spell aimed at you. Hit is the mean swing before armor and crits; the pooled "
             f"value is e^({a:.3f} + {b:.4f} x enemy level), {math.exp(b) - 1:.1%} more per level. A kind's hit is "
             "that value times its ratio, shrunk toward 1 by its sample. Speed is the median time between its swings "
             "at anyone; rate is its swings at you per second of contact, with the pooled rate counted as "
             f"{RATE_PRIOR_SECONDS:g} s. Spells are damage per second of contact by school, the pooled value counted "
             f"as {SPELL_PRIOR_SECONDS:g} s.", "",
             f"Pooled: speed {profiles['speed']:.2f} s, {profiles['rate']:.3f} swings at you per second of contact, "
             f"between-kind spread of log hit ratio {profiles['tau']:.2f}.", ""]
    if check.get("hit"):
        h, r = check["hit"], check.get("rate", {})
        lines += ["Each session predicted from the others: mean absolute error of a unit's mean hit "
                  f"{h['pooled']:.1%} from the level curve, {h['kind']:.1%} from kind profiles "
                  f"({h['known_pooled']:.1%} and {h['known_kind']:.1%} for the {h['known_share']:.0%} "
                  f"of hits from kinds "
                  f"seen before); swing rate at you {r.get('pooled', 0):.1%} and {r.get('kind', 0):.1%} "
                  f"of the mean.", ""]
    if young and old:
        lines += [f"Crits: {rate(young, 'crits'):.2%} of {sum(r['rolls'] for r in young):,} swings while you were "
                  f"below level 40, {rate(old, 'crits'):.2%} of {sum(r['rolls'] for r in old):,} from level 40.", ""]
    lines += ["| Enemy (ID) | Levels | Units | Landed | Swing school | Hit ratio | Spread | Speed | "
              "Rate | Spells (dps) | Misses | "
              "Crits | Lifetime | HP |", "|---|---|---:|---:|---|---:|---:|---:|---:|---|---:|---:|---:|---:|"]
    for npc, k in sorted(profiles["kinds"].items(), key=lambda kv: -kv[1]["rolls"]):
        if k["rolls"] < 20:
            continue
        levels = f"{k['levels'][0]}-{k['levels'][1]}" if k["levels"] else "—"
        spells = ", ".join(f"{SCHOOLS.get(s, s)} {v:.1f}" for s, v in sorted(k["spells"].items(), key=lambda kv: -kv[1])
                           if v >= 0.5) or "—"
        lines.append(
            f"| {k['name']} ({npc}){' DW' if k['dual_wield'] else ''} | {levels} | {k['units']} | {k['landed']} | "
            f"{SCHOOLS.get(str(k.get('swing_school', 1)), 'Unknown')} | "
            f"{k['hit_ratio']:.2f} | {k['spread'] if k['spread'] is not None else '—'} | {k['speed']:.2f} | "
            f"{k['rate']:.3f} | {spells} | {k['misses'] / k['rolls']:.1%} | {k['crits']} | "
            f"{k['life'] if k['life'] is not None else '—'} | {k['hp'] or '—'} |")
    return "\n".join(lines) + "\n"


def load_kinds(path, guid):
    """The kind profiles written by refresh for this character, or None."""
    import json
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if data.get("guid") == guid and data.get("version") == KINDS_VERSION else None


def refresh(consts, root):
    """Scan every combat log (cached in enemy-scan.json) and write enemy-kinds.json and enemy-kinds.md."""
    import json
    from pipeline import fpl_logs
    guid = consts["character"]["guid"]
    sessions = scanned(fpl_logs.find_logs(consts, None, 0, 4102444800), guid, root / "enemy-scan.json")
    rows = unit_rows(sessions)
    profiles = kind_profiles(rows)
    if profiles is None:
        return None
    check = held_out(rows)
    write_atomic(root / "enemy-kinds.json", json.dumps(dict(profiles, guid=guid, check=check), allow_nan=False) + "\n")
    write_atomic(root / "enemy-kinds.md", describe(profiles, check, rows))
    return profiles
