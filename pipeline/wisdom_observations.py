"""Refit Wisdom from isolated native attacks, predicting each session before including it."""
import json
import re
from datetime import datetime
from bisect import bisect_right, bisect_left
from collections import Counter, defaultdict
from itertools import pairwise
from math import prod, sqrt
from pathlib import Path
import typing

from pipeline.generated import write_atomic
from model import procs
from pipeline import fpl_logs
from pipeline import fpl_sv
from pipeline import combatant_info
from pipeline import combatlog_lines
S = "Seal of Wisdom"
J = "Judgement of Wisdom"
HITS = {"Melee", "Holy Strike", "Windfury Totem", "Judgement of Fury", "Hammer of Wrath", "Exorcism"}
CASTS = {"Judgement", "Swift Judgement", "Consecration", "Hammer of Justice"}


def read(path, me, *, ground_casts=None):
    """From one combat log: (opportunities, mana returns, main-hand item ID or 'unknown'). An opportunity is a white
    swing, Holy Strike, Consecration tick or Judgement with the Seal or Judgement of Wisdom ranks active on it."""
    reader = _WisdomReader(me, ground_casts)
    stats = dict(bad_lines=0, events=Counter(), unexpected_layout=Counter())
    for e in combatlog_lines.iter_events(path, stats):
        reader.event(e)
    weapons = reader.weapons
    return reader.hits, reader.gains, next(iter(weapons)) if len(weapons) == 1 else "unknown"


class _WisdomReader:
    """read's state over one log: active Wisdom auras by (effect, target) as (rank, end ms), the last Consecration
    cast with Judgement targets, opportunities, mana returns by effect, and main-hand item IDs."""

    def __init__(self, me, ground_casts):
        self.me, self.ground_casts = me, ground_casts
        self.active, self.ground, self.hits = {}, None, []
        self.gains, self.weapons = defaultdict(list), set()

    def event(self, e):
        me = self.me
        if e.ev == "COMBATANT_INFO" and me in e.raw:
            try:
                info = combatant_info.parse_combatant_info(e.raw)
            except ValueError:
                self.weapons.add("unknown")
                return
            if info["guid"] == me:
                self.weapons.update(i["item_id"] for i in info["items"] if i["slot"] == 16)
        if e.ev == "UNIT_DIED":
            self.active.pop((J, e.dst), None)
        if e.src != me:
            return
        t, v, n = round(e.t * 1000), e.ev, e.spell_name or "Melee"
        self.late_tick(e, t, v, n)
        self.aura(e, t, v, n)
        if ((n in HITS and v in ("SWING_DAMAGE", "SPELL_DAMAGE", "SWING_MISSED", "SPELL_MISSED"))
                or (v == "SPELL_CAST_SUCCESS" and n in CASTS)):
            self.opportunity(e, t, v, n)

    def late_tick(self, e, t, v, n):
        """A previous cast's last tick can land just after the next cast."""
        ground = self.ground
        if (ground is not None and n == "Consecration" and 900 <= t - ground["time"] <= 1100
                and e.dst in ground["targets"]):
            if v in ("SPELL_DAMAGE", "SPELL_PERIODIC_DAMAGE"):
                ground["damage"].add(e.dst)
            elif v in ("SPELL_MISSED", "SPELL_PERIODIC_MISSED"):
                ground["miss"].add(e.dst)

    def aura(self, e, t, v, n):
        """Wisdom mana returns, Seal and Judgement of Wisdom applied or removed (30 s seal, 40 s judgement), and
        another seal replacing the Seal of Wisdom."""
        if n in (S, J):
            if v == "SPELL_ENERGIZE" and e.dst == self.me:
                self.gains[n].append(t)
            if v in ("SPELL_AURA_APPLIED", "SPELL_AURA_REFRESH"):
                self.active[n, e.dst] = (e.spell_id, t + (30000 if n == S else 40000))
            elif v == "SPELL_AURA_REMOVED":
                self.active.pop((n, e.dst), None)
        if n.startswith("Seal of ") and n != S and v == "SPELL_AURA_APPLIED":
            self.active.pop((S, self.me), None)

    def opportunity(self, e, t, v, n):
        me, active, hits = self.me, self.active, self.hits
        eligible = {effect: rank for (effect, target), (rank, end) in active.items()
                    if end > t and (target == me if effect == S else target == e.dst or n == "Consecration")}
        if n == "Consecration":
            targets = {target: rank for (key, target), (rank, end) in active.items() if key == J and end > t}
            if len(targets) != 1:
                eligible.pop(J, None)
            self.ground = None
            if targets and self.ground_casts is not None:
                self.ground = dict(time=t, targets=targets, damage=set(), miss=set())
                self.ground_casts[t] = self.ground
        # Judgement's cast and the damage it causes are one opportunity.
        if (n == "Judgement of Fury" and hits and hits[-1][1] in ("Judgement", "Swift Judgement")
                and t-hits[-1][0] <= 80):
            hits.pop()
        hits.append((t, n + (" miss" if "MISSED" in v else ""), eligible))


def isolated(hits, window):
    # Drop collisions symmetrically even when neither hit procced. A single
    # energize can never count for two attacks of the same type.
    for i, (t, name, active) in enumerate(hits):
        if i and hits[i-1][0] >= t-window or i+1 < len(hits) and hits[i+1][0] <= t+window:
            continue
        yield t, name, active


def trials(hits, gains, window):
    for t, name, active in isolated(hits, window):
        for effect, rank in active.items():
            times = gains[effect]
            yield t, effect, rank, name, bisect_right(times, t+window) - bisect_left(times, t)


ROOT = Path(__file__).resolve().parents[1] / "inputs" / "auto"
AMOUNT = {20166: 50, 20356: 71, 20186: 33, 20354: 46}
VERSION = 1


def _ground_diagnostics(gains, hits, ground_casts, weapon, diagnostics):
    times = gains.get(J, ())
    for t, trigger, _ in isolated(hits, 80):
        if trigger == "Consecration" and t in ground_casts:
            count = bisect_right(times, t + 80) - bisect_left(times, t)
            cast = ground_casts[t]
            ranks = list(cast["targets"].values())
            if len(ranks) > 1:
                diagnostics["multi_ground"].append(dict(ranks=ranks, weapon=weapon, returns=count))
            diagnostics["ground_ticks"].append(dict(judged=len(ranks), damage=len(cast["damage"]),
                                                    missed=len(cast["miss"] - cast["damage"]), returns=count))


def scan(path, guid, *, diagnostics=None):
    """Return isolated trials and optionally collect pair and first-tick diagnostics from the same read."""
    if diagnostics is not None:
        diagnostics["clusters"] = []
        diagnostics["multi_ground"] = []
        diagnostics["ground_ticks"] = []
    with open(path, "rb") as stream:
        if not any(guid.encode() in line and (b'Seal of Wisdom"' in line or b'Judgement of Wisdom"' in line)
                   for line in stream):
            return []
    ground_casts: dict[float, dict] | None = {} if diagnostics is not None else None
    hits, gains, weapon = read(path, guid, ground_casts=ground_casts)
    if diagnostics is not None:
        try:
            diagnostics["clusters"] = [dict(row, weapon=weapon) for row in count_pairs(hits, gains)]
        except ValueError:
            # An unordered log cannot establish isolated pairs. Keep the original calibration behavior.
            diagnostics["clusters"] = None
            diagnostics["multi_ground"] = None
            diagnostics["ground_ticks"] = None
        else:
            _ground_diagnostics(gains, hits, ground_casts, weapon, diagnostics)
    groups: defaultdict[tuple, Counter[int]] = defaultdict(Counter)
    for _, name, rank, trigger, n in trials(hits, gains, 80):
        rule = procs.SEAL if name == S else procs.JUDGED
        if trigger in rule.triggers:
            groups["Seal" if name == S else "Judgement", rank, trigger][n] += 1
    return [dict(effect=effect, rank=rank, weapon=weapon, trigger=trigger, n=sum(c.values()),
                 hits=sum(c.values()) - c[0], returns=sum(k*v for k, v in c.items()))
            for (effect, rank, trigger), c in groups.items()]


def speeds(snaps):
    result = {}
    for snap in snaps:
        for item in fpl_sv.as_list(snap.get("equipped")):
            if not isinstance(item, dict) or item.get("slot") != 16:
                continue
            for line in fpl_sv.as_list(item.get("tooltip")):
                m = re.fullmatch(r"Speed (\d+(?:\.\d+)?)", line.get("r") or "") if isinstance(line, dict) else None
                if m and item.get("item_id"):
                    result[str(item["item_id"])] = float(m[1])
    return result


def validate(sessions, speed):
    """Each session's Wisdom trials checked against the rates fitted from the sessions before it: expected returns,
    their variance, the theoretical and flat-fit values. Returns (the history of all rows, the checks)."""
    history: list[dict] = []
    checks = []
    prior_sessions: Counter[tuple] = Counter()
    for date, session in sorted(sessions.items()):
        batch = []
        keys = set()
        for row in session["rows"]:
            n = row["n"]
            procs.check_counts(n, row["hits"])
            if not n:
                continue
            effect, trigger, weapon = row["effect"], row["trigger"], row["weapon"]
            key = procs.evidence_key(effect, trigger, weapon)
            base_speed = speed.get(str(weapon))
            args = (history, effect, trigger, row["rank"], weapon, base_speed)
            p, _, matched, sd = procs.fit(*args)
            expected = p * n
            variance = n * p * (1 - p) + n * (n - 1) * sd**2
            factor = procs.multiplicity(history, effect, trigger) if trigger == "Judgement of Fury" else 1.
            checks.append(dict(**row, date=date, expected=expected, projected_returns=expected * factor,
                               theory=procs.theory(effect, trigger, base_speed) * n,
                               flat=procs.fit(*args, flat=True)[0] * n,
                               variance=variance, prior_sessions=prior_sessions[key], prior_matched=matched))
            batch.append(dict(**row, date=date))
            keys.add(key)
        history.extend(batch)
        prior_sessions.update(keys)
    return history, checks


def brier(rows, field):
    """Mean squared probability error per opportunity, from grouped binary outcomes."""
    loss = trials = 0
    for row in rows:
        n, hits = row["n"], row["hits"]
        p = row[field] / n
        loss += hits * (1 - p)**2 + (n - hits) * p**2
        trials += n
    return loss / trials


def cluster_lines(sessions):
    """Report lines on attacks that came close together: per effect and trigger, how many returns each pair of attacks
    produced, and the distinct double returns with their attack times."""
    groups: defaultdict[tuple, Counter[str]] = defaultdict(Counter)
    details = []
    covered = 0
    for date, session in sorted(sessions.items()):
        if session.get("clusters") is None:
            continue
        covered += 1
        for row in session["clusters"]:
            key = row["effect"], row["trigger"]
            counts = groups[key]
            counts.update({k: row[k] for k in ("pairs", "zero", "one", "two", "more", "before_and_after")})
            counts["distinct"] += len(row["distinct_doubles"])
            for pair in row["distinct_doubles"]:
                first, second = pair["attacks_ms"]
                a, b = pair["returns_ms"]
                line = (f"| {date} | {key[0]} | {key[1]} | {row['rank']} | {first} | {second-first} | "
                        f"{a-first}, {b-first} |")
                details.append((date, first, line))
    lines = ["", "## Paired melee attacks", "",
             f"Pair counts are available for {covered} of {len(sessions)} sessions. "
             "Two landed attacks of the same kind must be 1 to 80 ms apart with the same active aura ID "
             "and no other candidate within 80 ms of either attack. Each effect counts separately. "
             "Returns count once from the first attack through 80 ms after the second. "
             "These pairs are excluded from training. Timing cannot identify the triggering attack or "
             "establish independent rolls."]
    if covered < len(sessions):
        lines += ["", "Sessions with missing or unordered logs retain their isolated trials. "
                  "Older sessions gain pair counts when a refresh finds their logs. "
                  "Unordered logs need a file change before the next scan."]
    if not groups:
        if covered:
            lines += ["", "No qualifying pairs were found in the scanned sessions."]
        return lines
    lines += ["", "The distinct column counts pairs with two returns at different times. "
              "The last column counts pairs with one return strictly between attacks and one after the second.", "",
              "| Effect | Trigger | Pairs | 0 returns | 1 | 2 | 3+ | Distinct | Before and after |",
              "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for (effect, trigger), c in sorted(groups.items()):
        lines.append(f"| {effect} | {trigger} | {c['pairs']} | {c['zero']} | {c['one']} | {c['two']} | "
                     f"{c['more']} | {c['distinct']} | {c['before_and_after']} |")
    if details:
        lines += ["", "For each distinct double return, the first attack time is relative to the log start. "
                  "Other times are relative to that attack.", "",
                  "| Session | Effect | Trigger | Aura ID | First attack (ms) | Second (ms) | Returns (ms) |",
                  "|---|---|---|---:|---:|---:|---|"]
        lines.extend(line for _, _, line in sorted(details))
    return lines


def multi_ground_lines(sessions):
    """Evaluate independent rolls on each judged enemy without training on ambiguous casts."""
    # Expected returns are fractional. Counter supplies zero for missing keys.
    groups = typing.cast(defaultdict[int, dict[str, float]], defaultdict(Counter))
    history: list[dict] = []
    scanned = 0
    for _, session in sorted(sessions.items()):
        casts = session.get("multi_ground")
        if casts is not None:
            scanned += 1
        for cast in casts or ():
            chances = [procs.fit(history, "Judgement", "Consecration", rank, cast["weapon"])[0]
                       for rank in cast["ranks"]]
            row = groups[len(chances)]
            row["casts"] += 1
            row["expected"] += sum(chances)
            row["any"] += 1 - prod(1 - p for p in chances)
            row["hits"] += int(cast["returns"] > 0)
            row["multiple"] += int(cast["returns"] > 1)
            row["returns"] += cast["returns"]
        history.extend(session["rows"])
    lines = ["", "## Consecration with multiple Judgements of Wisdom", "",
             f"Checked {scanned} of {len(sessions)} sessions. Each isolated cast is tested against one independent "
             "roll per judged enemy using earlier single-target sessions. Active debuffs do not prove enemies "
             "were in range. Return counts include repeat energizes within 80 ms. These casts do not train the model."]
    if not groups:
        return lines + ["", "No qualifying casts."]
    lines += ["", "| Judged enemies | Casts | Expected with a return | Observed with a return | "
              "Multiple returns | Expected returns | Observed returns |", "|---:|---:|---:|---:|---:|---:|---:|"]
    for n, r in sorted(groups.items()):
        lines.append(f"| {n} | {r['casts']} | {r['any']:.1f} | {r['hits']} | {r['multiple']} | "
                     f"{r['expected']:.1f} | {r['returns']} |")
    return lines


def ground_tick_lines(sessions):
    groups: defaultdict[tuple, Counter[str]] = defaultdict(Counter)
    scanned = 0
    for session in sessions.values():
        casts = session.get("ground_ticks")
        if casts is None:
            continue
        scanned += 1
        for cast in casts:
            key = cast["judged"], cast["damage"], cast["missed"]
            row = groups[key]
            row["casts"] += 1
            row["hits"] += int(cast["returns"] > 0)
            row["returns"] += cast["returns"]
    if not groups:
        return []
    lines = ["", "## First Consecration tick on judged enemies", "",
             f"Checked {scanned} of {len(sessions)} sessions. For each isolated cast, match the player's "
             "damage and misses 900 to 1,100 ms later to enemies judged at cast time. Each enemy counts once. "
             "A missing tick does not establish range. The mana returns occur within 80 ms of the cast, "
             "before the tick. Tick evidence does not filter training.", "",
             "| Judged | Damaged | Missed | No matching tick | Casts | Casts with returns | Returns |",
             "|---:|---:|---:|---:|---:|---:|---:|"]
    for (judged, damage, missed), row in sorted(groups.items()):
        lines.append(f"| {judged} | {damage} | {missed} | {judged-damage-missed} | {row['casts']} | "
                     f"{row['hits']} | {row['returns']} |")
    return lines


def report(state):
    """wisdom-validation.md: the prediction checks per effect and trigger with their warnings, Brier scores of the
    theory, fitted and flat predictions, then the close-attack, multiple-ground and ground tick sections."""
    lines = ["# Wisdom calibration", "", f"Scanned {len(state['sessions'])} log sessions. "
             "Each prediction uses only earlier sessions. The first observation uses theory. "
             "Counts are isolated opportunities, excluding other candidate attacks within 80 ms. "
             "Consecration counts casts with one judged enemy and at least one return as a success. "
             "Predicted successes count attacks with a return. Predicted mana includes repeat returns "
             "from Judgement of Fury. Mana uses gross rank values before the cap. Unknown ranks have "
             "no mana estimate.", "",
             "## Prediction checks", "", "A warning requires at least 30 trials across three sessions and a cumulative "
             "difference exceeding two estimated standard deviations. This is a diagnostic, not a "
             "significance test.", "",
             "| Effect | Trigger | Trials | Predicted | Observed | Rate (95% Wilson) | Check |",
             "|---|---|---:|---:|---:|---|---|"]
    groups = defaultdict(list)
    for r in state["checks"]:
        groups[r["effect"], r["trigger"]].append(r)
    for (effect, trigger), rows in sorted(groups.items()):
        n, hits, pred, var = (sum(r[k] for r in rows) for k in ("n", "hits", "expected", "variance"))
        p = hits/n
        z = 1.96
        mid = (p + z*z/(2*n))/(1+z*z/n)
        half = z*sqrt((p*(1-p)+z*z/(4*n))/n)/(1+z*z/n)
        small = n < 30 or len({r["date"] for r in rows}) < 3
        status = "limited" if small else "review" if abs(hits-pred) > 2*sqrt(var) else "within range"
        lines.append(f"| {effect} | {trigger} | {n} | {pred:.1f} | {hits} | {p:.1%} "
                     f"({max(0,mid-half):.1%} to {mid+half:.1%}) | {status} |")
    lines += ["", "## Accuracy after the first eligible session", "",
              "Brier scores average squared probability errors over individual opportunities. Lower is better. "
              "Theory uses no outcomes. Fitted and Flat use the same earlier trials, with Flat starting at 50%. "
              "Seal requires earlier trials on the same weapon ID or, for unknown weapons, other unknown weapons. "
              "Scores are descriptive and do not select a model. An attack with both effects active contributes "
              "one opportunity to each effect.", "",
              "| Effect | Trigger | Sessions | Trials | Theory | Fitted | Flat |",
              "|---|---|---:|---:|---:|---:|---:|"]
    for (effect, trigger), rows in [*sorted(groups.items()), (("All", "All"), state["checks"])]:
        later = [r for r in rows if r["prior_sessions"]]
        if later:
            scores = " | ".join(f"{brier(later, k):.4f}" for k in ("theory", "expected", "flat"))
            lines.append(f"| {effect} | {trigger} | {len({r['date'] for r in later})} | "
                         f"{sum(r['n'] for r in later)} | {scores} |")
        else:
            lines.append(f"| {effect} | {trigger} | 0 | 0 | — | — | — |")
    lines.extend(cluster_lines(state["sessions"]))
    lines.extend(multi_ground_lines(state["sessions"]))
    lines.extend(ground_tick_lines(state["sessions"]))
    lines += ["", "## Session predictions", "", "Weapon IDs come from boss snapshots. A session with mixed or missing "
              "equipment is unknown. Without base speed the Seal prior is 50%. Prior matches count earlier trials "
              "with the same effect, trigger, known rank and known weapon.", "",
              "| Session | Effect | Aura ID | Weapon | Trigger | Prior matches | Trials | Predicted "
              "| Flat | Observed | Mana predicted / observed |",
              "|---|---|---:|---|---|---:|---:|---:|---:|---:|---|"]
    for r in state["checks"]:
        amount = AMOUNT.get(r["rank"])
        mana = f"{r['projected_returns']*amount:.0f} / {r['returns']*amount}" if amount else "unknown"
        lines.append(f"| {r['date']} | {r['effect']} | {r['rank']} | {r['weapon']} | {r['trigger']} | "
                     f"{r['prior_matched']} | {r['n']} | {r['expected']:.1f} | {r['flat']:.1f} | "
                     f"{r['hits']} | {mana} |")
    return "\n".join(lines) + "\n"


def load(guid, root=ROOT):
    try:
        state = json.loads((root / "wisdom.json").read_text(encoding="utf-8"))
        if isinstance(state, dict) and state.get("version") == VERSION and state.get("guid") == guid:
            # Preserve counts for archived sessions even if their logs have since been removed.
            if any("prior_matched" not in r for r in state.get("checks", [])):
                state["history"], state["checks"] = validate(state["sessions"], state.get("speeds", {}))
            return state
    except (OSError, ValueError):
        pass
    return {}


def refresh(cfg, snaps, root=ROOT):
    """Rescan the combat logs that changed, then write wisdom.json and wisdom-validation.md under
    root and return the state."""
    guid = cfg["character"]["guid"]
    state = load(guid, root)
    sessions = state.get("sessions", {})
    speed = {**state.get("speeds", {}), **speeds(snaps)}
    for filename in fpl_logs.find_logs(cfg, None, 0, 4102444800):
        path = Path(filename)
        match = fpl_logs.LOG_NAME.fullmatch(path.name)
        assert match is not None  # find_logs returns matching filenames.
        stamp = "".join(match.groups())
        date = datetime.strptime(stamp, "%m%d%y%H%M%S").isoformat()
        try:
            stat = path.stat()
            fingerprint = [stat.st_size, stat.st_mtime_ns]
            previous = sessions.get(date, {})
            changed = previous.get("fingerprint") != fingerprint
            # An empty list records a completed scan with no pairs. Older sessions have no field.
            if not changed and all(k in previous for k in ("clusters", "multi_ground", "ground_ticks")):
                continue
            diagnostics: dict[str, list | None] = dict(clusters=[], multi_ground=[], ground_ticks=[])
            rows = scan(path, guid, diagnostics=diagnostics)
            after = path.stat()
        except FileNotFoundError:
            # A log can move into the archive between discovery and the scan.
            continue
        if fingerprint == [after.st_size, after.st_mtime_ns]:
            session = dict(rows=rows, fingerprint=fingerprint) if changed else previous
            sessions[date] = {**session, **diagnostics}
    history, checks = validate(sessions, speed)
    state = dict(version=VERSION, guid=guid, speeds=speed, sessions=sessions, history=history, checks=checks)
    write_atomic(root / "wisdom.json", json.dumps(state, indent=2, allow_nan=False) + "\n")
    write_atomic(root / "wisdom-validation.md", report(state))
    return state




def _count_returns(row, times, first, second, window_ms):
    # The two windows overlap. A return in both counts once for the pair.
    lo, hi = bisect_left(times, first), bisect_right(times, second + window_ms)
    n = hi - lo
    row["pairs"] += 1
    row[("zero", "one", "two", "more")[min(n, 3)]] += 1
    if n == 2 and times[lo] < times[lo+1]:
        a, b = times[lo:hi]
        row["distinct_doubles"].append(dict(attacks_ms=[first, second], returns_ms=[a, b]))
        row["before_and_after"] += int(first < a < second < b)


def count_pairs(hits, gains, window_ms=80):
    """Summarize one session from wisdom_calibration.read without changing its observations.

    Require exactly two landed attacks of the same kind, at distinct times,
    with no other candidate within the window on either side. Count each
    effect separately when both attacks have the same active aura ID.
    A pair with both effects contributes to both summaries.

    Group pairs by the number of energize records from the first attack
    through window_ms after the second. The count "two" includes tied times.
    "distinct_doubles" lists pairs with exactly two returns at different
    timestamps. "before_and_after" counts the subset with one strictly
    between attacks and one after the second.
    """
    if type(window_ms) is not int or window_ms <= 0:
        raise ValueError("Expected a positive window in milliseconds")
    if any(a[0] > b[0] for a, b in pairwise(hits)) or any(
            a > b for effect in (S, J) for a, b in pairwise(gains.get(effect, ()))):
        raise ValueError("Expected chronological attacks and returns from one session")

    groups = {}
    for i, ((first, trigger, left), (second, other, right)) in enumerate(pairwise(hits)):
        # Judgement of Fury can give two returns on its own. Limit this check to melee attacks.
        if trigger != other or trigger not in ("Melee", "Holy Strike") or not 0 < second - first <= window_ms:
            continue
        # Misses and attacks without an eligible aura still disqualify a nearby pair.
        if ((i and first - hits[i-1][0] <= window_ms)
                or (i+2 < len(hits) and hits[i+2][0] - second <= window_ms)):
            continue
        for effect, label in ((S, "Seal"), (J, "Judgement")):
            rank, next_rank = left.get(effect), right.get(effect)
            if type(rank) is not int or type(next_rank) is not int or rank <= 0 or rank != next_rank:
                continue
            key = label, rank, trigger
            if key not in groups:
                groups[key] = dict(effect=label, rank=rank, trigger=trigger, pairs=0, zero=0, one=0, two=0,
                                   more=0, distinct_doubles=[], before_and_after=0)
            row = groups[key]
            _count_returns(row, gains.get(effect, ()), first, second, window_ms)
    return [groups[key] for key in sorted(groups)]


def scan_pairs(path, guid, window_ms=80):
    """count_pairs for one native log. Keep these diagnostic counts separate from calibration rows."""
    hits, gains, weapon = read(path, guid)
    return [dict(row, weapon=weapon) for row in count_pairs(hits, gains, window_ms)]
