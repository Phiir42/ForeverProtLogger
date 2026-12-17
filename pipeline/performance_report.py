"""Summarize one dungeon export and compare each recorded pull with event simulations."""
import argparse
import typing
from collections import Counter, defaultdict
from math import isfinite
from pathlib import Path

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import score_tables as gear
from pipeline import recordings
from pipeline import combatlog_lines
from pipeline import recorded_casts as rr
from pipeline import seal_planner
from pipeline import performance_trials
from pipeline import threat_observations
from pipeline import mana_audit
from pipeline import pull_chain
from pipeline import forecast_accuracy
from pipeline import pull_alternatives
from pipeline.generated import write_atomic
from pipeline import fpl_common
from pipeline import fpl_items
from pipeline import fpl_logvalues
from pipeline import fpl_sv
from model import model_modes


def tanking_samples(saved, addons, losses=None):
    """Count changed target readings in the native window. Repeated readings are not stored."""
    start = fpl_sv.epoch_of(saved["start"])
    readings = []
    for ident in dict.fromkeys(saved.get("addon_ids", [])):
        pull = addons.get(ident)
        if not pull:
            continue
        parsed = threat_observations.parse_threat(pull.get("threat"))
        previous = None
        for t, values, serial in (parsed or {}).get("samples", []):
            elapsed = pull["start"] - start + t
            if (0 <= elapsed <= saved["length"] and values and values["tanking"] in (0, 1)
                    and values["value"] is not None and isfinite(values["value"]) and values["value"] >= 0):
                readings.append(int(values["tanking"]))
                if (losses is not None and previous and previous[0] == serial and previous[1] <= elapsed
                        and previous[2]["tanking"] and not values["tanking"]):
                    losses.append((previous[1], elapsed, previous[2]["value"], values["value"]))
                previous = serial, elapsed, values
            else:
                previous = None
    return sum(readings), len(readings)


def baseline(row):
    """The event mean for comparisons. The separate payment audit still uses the recorded ledger."""
    return row.get("baseline") or row["pull"].actual


def build(data, db, consts, paths=None, reference=None, forecasts=()):
    """The performance report's data for an export: each matched pull replayed with the recorded casts and the
    alternative orders, its mana readings and recovery, the Consecration and Iron Creed checks, and the forecasts
    saved during play."""
    matched = recordings.match_recordings(data, consts, paths)
    recordings.saved_character(data, db, consts)
    zone, groups = recordings.encounter_groups(matched)
    replays = _Replays(data, db, consts, paths, reference, matched, groups)
    rows: list[dict] = []
    for saved, native in sorted(matched, key=lambda pair: pair[0]["start"]):
        rows.append(replays.row(saved, native, len(rows)))
    report = describe(zone, data, rows)
    report += forecast_accuracy.describe(groups, forecasts, replays.traces)
    if replays.prepared:
        plan = seal_planner.build(data, db, consts, matched, replays.traces)
        report += ("\n## Simulation assumptions\n\n"
                   "The following plans compare simulated scenarios. Trial counts describe simulated fights. "
                   "A profile based on one recorded pull has no repeat observation to verify a plan.\n\n"
                   "Matched pulls by profile: " + ", ".join(f"{name} ({len(group)})" for name, group in groups)
                   + ".\n\n")
        report += "\n".join(seal_planner.describe(plan)) + "\n"
        report += pull_alternatives.describe(data, db, consts, paths)
    return report


class _Replays:
    """build's replays of the matched pulls (replay_groups), their event cases and timelines, and the snapshots
    and spell ranks each report row reads. reason holds why the replays or cases stopped, when they did."""

    def __init__(self, data, db, consts, paths, reference, matched, groups):
        self.data, self.consts = data, consts
        self.addons = {p["id"]: p for p in fpl_sv.recorded_pulls(db)}
        self.labels = {(s["log"], s["index"]): name for name, group in groups for s, _ in group}
        self.errors: dict[tuple[str, int], str] = {}
        self.traces: dict[tuple[str, int], dict] = {}
        self.prepared, self.cases = {}, {}
        self.reason = None
        try:
            for _, _, _, pulls in rr.replay_groups(data, db, consts, reference, False, matched, groups, paths,
                                                    errors=self.errors, traces=self.traces):
                self.prepared.update({(p.log, p.index): p for p in pulls})
        except (ValueError, fpl_common.Stop) as exc:
            self.reason = str(exc)
        if self.prepared:
            try:
                self.cases = performance_trials.cases(data, db, consts, paths, reference)
            except (ValueError, fpl_common.Stop) as exc:
                self.reason = str(exc)
        if not self.traces:
            self.traces = rr.observations.extract_timelines(matched, consts, paths)
        snapshots = fpl_sv.snapshots(db)
        self.ranks = fpl_logvalues.spell_ranks(snapshots)
        self.by_id = {s["id"]: s for s in snapshots if s.get("id")}

    def at_level(self):
        """Whether every matched pull was recorded at the snapshot's level."""
        return set(self.data["selection"]["pull_levels"]) == {self.data["snapshot"]["level"]}

    def recovery(self, trace, sheet):
        spirit = rr.rotation_conditions.spirit_income(sheet)
        if spirit is None:
            return []
        passive = fpl_sv.as_list(sheet["stats"]["GetManaRegen"])[1]
        return list(mana_audit.post_payment_windows(trace, passive, spirit))

    def alternatives(self, key, pull, n_rows):
        """(baseline, alternative, issue, reserve) of the pull's alternative orders, or the reason there are none."""
        base = alt = reserve = None
        issue = self.errors.get(key) or self.reason or "No encounter profile."
        if pull and key in self.cases:
            base, alt, issue, reserve = performance_trials.alternatives(
                pull, self.cases[key], self.labels[key], n_rows * performance_trials.RUNS)
        elif pull and not self.reason:
            issue = "No event case with starting mana and enemies."
        return base, alt, issue, reserve

    def row(self, saved, native, n_rows):
        key = saved["log"], saved["index"]
        trace, consts, ranks = self.traces[key], self.consts, self.ranks
        sheet = self.by_id.get(saved.get("snapshot"), {})
        hits = [hit for hit in trace["incoming_damage"] if hit["event"] in combatlog_lines.DAMAGE_EVENTS]
        damage = sum(hit["amount"] for hit in hits)
        ground = [(c["t"], ranks.get(c.get("spell_id")) or f"Spell {c.get('spell_id', '?')}")
                  for c in trace.get("casts", []) if c["name"] == rr.GROUND]
        pull = self.prepared.get(key)
        base, alt, issue, reserve = self.alternatives(key, pull, n_rows)
        compare_creed = (alt and pull is not None and not pull.actual.issues and not native["health"]["died"]
                         and self.at_level()
                         and fpl_items.talents(sheet).get("Iron Creed", (0,))[0] == 1)
        losses: list[tuple] = []
        tanking = tanking_samples(saved, self.addons, losses)
        return dict(saved=saved, label=self.labels.get(key, "Other"), damage=damage,
                    casts=Counter({name: info["n"] for name, info in native["casts"].items()}),
                    last_spend=(trace.get("carry_in") or {}).get("last_spend"),
                    burst=damage_window(hits), ground=ground, post_payment_windows=self.recovery(trace, sheet),
                    creed=creed_coverage(trace, hits, consts.get("character", {}).get("guid"),
                                         consts.get("export", {}).get("imp_rf_min_base", 40),
                                         alternative=alt.casts if compare_creed else None),
                    successes=[(c["t"], c["name"]) for c in trace.get("casts", [])],
                    effects=[dict(e, rank=ranks.get(e["spell_id"])) for e in native.get("effects", [])],
                    died=native["health"]["died"], tanking=tanking, losses=losses,
                    mana=[r["mana"] for r in trace.get("mana_readings", [])], pull=pull, baseline=base, alt=alt,
                    issue=issue, reserve=reserve,
                    audit=mana_audit.audit(pull, trace) if pull and self.at_level() else None)


def cast_text(counts):
    return ", ".join(f"{name} ×{n}" for name, n in sorted(counts.items())) or "none"


def damage_window(hits):
    """Earliest maximum over [first hit, first hit + 5s). Compare integer microseconds."""
    positive = [h for h in hits if h["amount"] > 0]
    if not positive or any(h.get("t") is None for h in positive):
        return None
    positive.sort(key=lambda h: h["t"])
    times = [round(h["t"] * 1_000_000) for h in positive]
    left = total = peak = 0
    for right, hit in enumerate(positive):
        total += hit["amount"]
        while times[right] - times[left] >= 5_000_000:
            total -= positive[left]["amount"]
            left += 1
        if total > peak:
            peak, first, last = total, left, right
    sources: Counter[str] = Counter()
    for hit in positive[first:last+1]:
        sources[hit.get("name") or hit["event"]] += hit["amount"]
    name, amount = sources.most_common(1)[0]
    return positive[first]["t"], positive[last]["t"], peak, last-first+1, name, amount


def damage_lines(rows):
    lines = ["", "## Incoming damage windows", "",
             "Review the first and last hits below against defensive casts in Cast review. "
             "Each row covers the largest sum of logged damage in less than five seconds, "
             "including short pulls. Ties use the earliest window. Healing is excluded. "
             "A missing window means no positive hits or incomplete timing.", "",
             "| Pull | First to last hit (s) | Hits | Damage | Largest source by ability |",
             "|---:|---:|---:|---:|---|"]
    for i, row in enumerate(rows, 1):
        if row.get("burst"):
            start, end, total, count, name, amount = row["burst"]
            lines.append(f"| {i} | {start:.3f} to {end:.3f} | {count} | {total:,} | {name} ({amount:,}) |")
        else:
            lines.append(f"| {i} | unknown | — | — | — |")
    return lines


def last_ground_options(pull, at):
    """Change one rank while keeping the recorded cast times and mana event order."""
    actions = pull.rules.actions
    for index in reversed(range(len(pull.casts))):
        time, name = pull.casts[index]
        action = actions.get(name)
        if action and (action.family or name) == rr.GROUND:
            break
    else:
        return
    if time != at or pull.actual.issues or not action.searchable:
        return
    for lower, rule in sorted(actions.items(), key=lambda item: item[1].cost, reverse=True):
        if rule.family != rr.GROUND or not rule.searchable or not 0 < rule.cost < action.cost:
            continue
        casts = list(pull.casts)
        casts[index] = (time, lower)
        order = dict(pull.post_payment or {})
        if (time, name) in order:
            order[time, lower] = order.pop((time, name))
        result = rr.replay(pull.rules, pull.duration, pull.mana, casts, observed_durations=pull.observed_durations,
                           post_payment=order, **pull.fight)
        if not result.issues:
            yield (lower, action.cost - rule.cost, result.mana_remaining - pull.actual.mana_remaining,
                   result.threat - pull.actual.threat)


def ground_lines(rows):
    counts = Counter(rank for row in rows for _, rank in row.get("ground", ()))
    if not counts:
        return []
    lines = ["", "## Consecration ranks", "",
             "Recorded casts by rank. " + ", ".join(f"{rank} × {n}" for rank, n in sorted(counts.items())) + ".",
             "", "Each row changes only the final Consecration of a pull. The replay keeps the same enemies, "
             "duration and other casts. Cost saved uses the modeled spell costs. Ending mana can gain less "
             "when regeneration or returns hit the cap. Threat changes cover the entire pull. "
             "These estimates do not establish whether a lower rank would retain aggro.", ""]
    comparisons = []
    for i, row in enumerate(rows, 1):
        if not row.get("ground") or not row.get("pull") or row["died"]:
            continue
        time, recorded = row["ground"][-1]
        for name, cost, mana, threat in last_ground_options(row["pull"], time):
            lower = name.removeprefix("Consecration (").removesuffix(")")
            left = row["pull"].duration - time
            comparisons.append(f"| {i} | {left:.1f} | {recorded} → {lower} | {cost:.0f} | {mana:+.1f} "
                               f"| {threat:+.1f} |")
    if comparisons:
        lines += ["| Pull | Seconds left | Rank change | Cost saved | Ending mana change | Threat change |",
                  "|---:|---:|---|---:|---:|---:|", *comparisons]
    return lines + ["", "Comparisons exclude deaths, replay warnings and ranks without comparable spell data."]


def review_exclusion(row):
    """Give the first reason a pull cannot support a recurring change."""
    if row["died"]:
        return "the player died"
    if not row.get("reserve"):
        return "no warning-free reserve comparison"
    actual = baseline(row)
    if row["pull"].actual.issues or actual.issues or not actual.casts or actual.threat <= 0:
        return "no usable recorded sequence"
    audit = row.get("audit")
    if not audit:
        return "no same-level mana audit"
    if audit["first"]:
        return "the mana discrepancy reached 5 or more"
    if sum(event[-1] is not None for event in audit["events"]) < 2:
        return "fewer than two comparable mana readings"
    if row["reserve"].threat <= actual.threat:
        return "no modeled threat gain at the mana reserve"
    return None


def repeated_changes(rows):
    """Require agreement across the whole encounter group, including failed comparisons."""
    groups = defaultdict(list)
    for i, row in enumerate(rows, 1):
        groups[row["label"]].append((i, row))
    lines = ["", "## Cast changes to test", "",
             "A change must recur in every matched pull of a profile (at least two). "
             "Each replay must have no warnings, no death and a same-level mana audit with a "
             "minimum of two comparable readings and no discrepancy of 5 mana or more. Each reserve sequence "
             "must improve threat while preserving modeled prevention and ending mana. "
             "The gain belongs to the full sequences. An individual cast change may have a different effect.", ""]
    results, exclusions = [], []
    for label, group in groups.items():
        if label == "Other":
            continue
        if len(group) < 2:
            exclusions.append(f"- {label} had only one matched pull (pull {group[0][0]}).")
            continue
        shared = None
        gain = seconds = 0
        for i, row in group:
            reason = review_exclusion(row)
            if reason:
                exclusions.append(f"- {label} (pull {i}) — {reason}.")
                break
            pull, keep = row["pull"], row["reserve"]
            actual = baseline(row)
            delta = Counter(name for _, name in keep.casts)
            delta.subtract(name for _, name in actual.casts)
            changes = {("more" if n > 0 else "fewer", name) for name, n in delta.items() if n}
            shared = changes if shared is None else shared & changes
            if not shared:
                exclusions.append(f"- {label} had no common cast count change through pull {i}.")
                break
            gain += keep.threat - actual.threat
            seconds += pull.duration
        else:
            ids = ", ".join(str(i) for i, _ in group)
            assert shared is not None  # Each group has at least two pulls.
            text = ", ".join(f"{direction} {name} casts" for direction, name in sorted(shared))
            results.append(f"- For {label} (pulls {ids}), the reserve sequences used {text}. Modeled gain "
                           f"was {gain/seconds:+.2f} threat/s.")
    lines += results or ["No repeated change met these conditions."]
    if exclusions:
        lines += ["", "First reason for withholding a change in each remaining profile", ""] + exclusions
    return lines


def _alternative_strikes(trace, strikes, starts, player, alternative, valid, rf_changed, carry):
    matched = len(starts) == len(strikes) and all(abs(t - cast[0]) <= .025 for t, cast in zip(starts, strikes))
    moved = None
    if (alternative is not None and valid and _fury_on(trace.get("carry_in", {}).get("auras", ()), player)
            and not rf_changed and matched):
        moved = [t for t, name in alternative if name == "Holy Strike"]
        if carry:
            moved.append(carry["t"])
    return moved


def creed_coverage(trace, hits, player, min_base=40, *, alternative=None):
    """Compare native Iron Creed windows with six seconds after each successful Holy Strike."""
    if not player:
        return None

    def own(e):
        return e.get("spell_id") == 1311033 and e.get("target") == player and e.get("source") == player

    events = [e for e in trace.get("aura_events", ()) if own(e)]
    carry = next((e for e in trace.get("carry_in", {}).get("auras", ()) if own(e)), None)
    strikes = [(c["t"], c["order"]) for c in trace.get("casts", ())
               if c["name"] == "Holy Strike" and "order" in c]
    if not (events or carry or strikes):
        return None
    length = trace["length"]
    windows, starts, valid = _creed_windows(events, carry, length)
    strikes_with_carry = [(carry["t"], -1), *strikes] if carry else strikes
    predicted = [(s, (round(s[0] + 6, 3), -1)) for s in strikes_with_carry]
    rf_changed = _fury_on(trace.get("aura_events", ()), player)
    moved = _alternative_strikes(trace, strikes, starts, player, alternative, valid, rf_changed, carry)
    tally = _CreedTally(windows, predicted, moved, min_base if valid and not rf_changed else None)
    for hit in hits:
        tally.add(hit)
    comparisons = _creed_comparisons(tally.groups, trace)
    return dict(strikes=len(strikes), starts=len(starts), valid=valid, total=tally.total, covered=tally.covered,
                modeled=tally.modeled, different=tally.different, length=length, carry=bool(carry),
                seconds=sum(b[0] - a[0] for a, b in windows), comparisons=comparisons, timing=tally.timing)


class _CreedTally:
    """creed_coverage's sums over the hits taken: damage inside logged (observed) and predicted Iron Creed windows,
    clean swings grouped by target, armor and crushing with and without the aura, and with moved Holy Strike times
    the swings the alternative schedule would cover differently. min_base None leaves the swing groups empty."""

    def __init__(self, windows, predicted, moved, min_base):
        self.windows, self.predicted, self.moved, self.min_base = windows, predicted, moved, min_base
        self.covered = self.modeled = self.different = self.total = 0
        self.groups: defaultdict[tuple, tuple[list[float], list[float]]] = defaultdict(lambda: ([], []))
        self.timing = dict(swings=0, gained=0, lost=0, delta=0.0) if moved is not None else None

    def add(self, hit):
        point = hit["t"], hit["order"]
        observed = any(a <= point < b for a, b in self.windows)
        expected = any(a <= point < b for a, b in self.predicted)
        self.total += hit["amount"]
        self.covered += hit["amount"] if observed else 0
        self.modeled += hit["amount"] if expected else 0
        self.different += hit["amount"] if observed != expected else 0
        if self.min_base is not None and _clean_swing(hit, self.min_base):
            key = hit["target"], hit["defender_armor"], bool(hit.get("crushing"))
            self.groups[key][int(observed)].append(hit["amount"] / hit["base"])
            if self.timing is not None:
                _add_timing(self.timing, self.moved, hit, observed, expected)


def _fury_on(auras, player):
    """Whether any of the aura rows is Righteous Fury on player."""
    return any(e.get("name") == "Righteous Fury" and e.get("target") == player for e in auras)


def _clean_swing(hit, min_base):
    """A landed physical swing with a target, its defender armor and a base of at least min_base, and nothing that
    changes its size besides armor: no block, crit, absorb, glance or resist."""
    return (hit.get("event") == "SWING_DAMAGE" and hit.get("target")
            and hit.get("defender_armor") is not None and hit["amount"] > 0
            and (hit.get("base") or 0) >= min_base and hit.get("school") == 1
            and not any(hit.get(k) for k in ("blocked", "crit", "absorbed", "glancing", "resisted")))


def _add_timing(timing, moved, hit, observed, expected):
    """Count a clean swing under the alternative Holy Strike times (moved): whether Iron Creed's 2% would cover it
    there when the logged schedule did not, or the reverse, and the damage that changes."""
    timing["swings"] += 1
    changed = any(t <= hit["t"] < round(t + 6, 3) for t in moved)
    if changed != expected:
        # Remove the logged reduction once. Compare both schedules on that same base.
        amount = hit["amount"] / (.98 if observed else 1)
        timing["gained" if changed else "lost"] += 1
        timing["delta"] += amount * (-.02 if changed else .02)


def _creed_windows(events, carry, length):
    """(windows, starts, valid): the logged Iron Creed windows as ((t, order), (t, order)) pairs, the application
    times, and False when a removal is missing past the six seconds or a removal or refresh has no application."""
    active = (0, -1) if carry else None
    windows, starts = [], []
    # An active window always has an expiration.
    until = carry["remaining"] if carry else None
    valid = True
    for e in events:
        point = (e["t"], e["order"])
        if e["event"] in ("applied", "refresh"):
            if active is not None and point[0] > typing.cast(float, until) + .05:
                valid = False
            if active is None and e["event"] == "refresh":
                valid = False
            active = active or point
            until = point[0] + 6
            starts.append(point[0])
        elif e["event"] == "removed":
            if active is None:
                valid = False
            else:
                windows.append((active, point))
                active = None
    if active is not None:
        if length > typing.cast(float, until) + .05:
            valid = False
        windows.append((active, (length, float("inf"))))
    return windows, starts, valid


def _creed_comparisons(groups, trace):
    """Swing damage per base without and with Iron Creed, for each enemy, armor and crushing group with two or more
    swings each way."""
    comparisons = []
    for (target, armor, crush), (off, on) in groups.items():
        if min(len(off), len(on)) < 2:
            continue
        before, during = sum(off) / len(off), sum(on) / len(on)
        comparisons.append(dict(enemy=trace.get("targets", {}).get(target, {}).get("name") or "Unknown",
                                armor=armor, crush=crush, off=len(off), on=len(on), before=before, during=during,
                                reduction=1 - during / before))
    return comparisons


def creed_lines(rows):
    """Report lines on Iron Creed coverage per pull: Holy Strikes, applications, uptime and the incoming damage covered
    by the logged aura and by the six-second timing check. Empty when no pull had Iron Creed."""
    entries = [(i, r["creed"]) for i, r in enumerate(rows, 1) if r.get("creed")]
    if not any(c["starts"] or c["carry"] for _, c in entries):
        return []
    lines = ["", "## Iron Creed coverage", "",
             "The log column counts incoming damage while Iron Creed was active. The timing check uses "
             "six seconds after every successful Holy Strike, even if the buff did not trigger. Both include "
             "aura time carried into the pull. Differing damage counts hits covered by only one method. "
             "These are recorded damage amounts, not damage prevented. A missing removal beyond the expected "
             "duration or an unmatched removal leaves coverage unknown.", "",
             "| Pull | Holy Strikes | Applications and refreshes | Uptime | Total damage | Log | "
             "Timing check | Differing damage |",
             "|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for i, c in entries:
        uptime = f"{c['seconds']/c['length']:.1%}" if c["valid"] and c["length"] else "Unknown"
        log, diff = (c["covered"], c["different"]) if c["valid"] else ("Unknown", "Unknown")
        lines.append(f"| {i} | {c['strikes']} | {c['starts']} | {uptime} | {c['total']} | {log} | "
                     f"{c['modeled']} | {diff} |")
    scenarios = [(i, c["timing"]) for i, c in entries if c["timing"] and c["timing"]["swings"]]
    if scenarios:
        lines += ["", "### Moving Holy Strike", "",
                  "This check moves only Holy Strike to the suggested times. It removes the logged rank 1 "
                  "reduction first and applies 2% for six seconds under each schedule. Positive damage change "
                  "means the alternative would take more damage on these swings. All other events stay fixed. "
                  "The estimate is separate from the search and its damage prevention requirement.", "",
                  "| Pull | Eligible swings | Newly covered | No longer covered | Damage change |",
                  "|---:|---:|---:|---:|---:|"]
        for i, item in scenarios:
            lines.append(f"| {i} | {item['swings']} | {item['gained']} | {item['lost']} | {item['delta']:+.2f} |")
    pairs = [(i, item) for i, c in entries for item in c["comparisons"]]
    if pairs:
        lines += ["", "### Iron Creed and melee damage", "",
                  "Each row compares one attacker at the same armor in one pull. Each side requires at least two "
                  "unblocked physical swings without absorbs, resists, crits or glancing blows. The ratios average "
                  "damage taken divided by logged base damage. Positive reduction means a lower ratio with the buff. "
                  "Rounding and other effects can change this estimate.", "",
                  "| Pull | Attacker | Armor | Swing | Without | With | Ratio without | Ratio with | Reduction |",
                  "|---:|---|---:|---|---:|---:|---:|---:|---:|"]
        for i, item in pairs:
            swing = "Crushing" if item["crush"] else "Normal"
            lines.append(f"| {i} | {item['enemy']} | {item['armor']} | {swing} | {item['off']} | {item['on']} | "
                         f"{item['before']:.4f} | {item['during']:.4f} | {item['reduction']:+.2%} |")
    return lines


def effect_lines(rows):
    """Keep source and target copies separate. A missing removal leaves the end unknown."""
    if not any(row.get("effects") for row in rows):
        return ["", "## Effects", "", "No player debuffs or external enemy effects observed."]
    lines = ["", "## Effects", "",
             "Player debuffs use the combat log's DEBUFF label. External effects are on enemies you fought. "
             "Times are seconds from pull start. Carried effects were observed before combat. "
             "An unknown end means no removal was observed in the pull. Incoming hits count while a debuff "
             "was on you. Outgoing hits count while an effect was on that enemy. Hits can overlap several "
             "effects. Overlap alone does not establish a damage modifier.", "",
             "| Pull | Debuffs on you | External effects on enemies |", "|---:|---|---|"]
    for i, row in enumerate(rows, 1):
        effects = row.get("effects", [])
        if effects:
            summary = [cast_text(Counter(e["name"] for e in effects if e["player"] == player))
                       for player in (True, False)]
            lines.append(f"| {i} | {summary[0]} | {summary[1]} |")
    for i, row in enumerate(rows, 1):
        if not row.get("effects"):
            continue
        lines += ["", f"<details><summary>Pull {i} ({row['label']})</summary>", "",
                  "| Target | Effect | Caster | Changes (seconds) | End | Hits |",
                  "|---|---|---|---|---|---:|"]
        units: dict[str, int] = {}
        for effect in row.get("effects", []):
            def unit(which):
                guid = effect[which]
                if not guid:
                    return "unknown"
                index = units.setdefault(guid, len(units) + 1)
                return f"{effect[which + '_name'] or 'Unit'} #{index}"

            target = "You" if effect["player"] else unit("target")
            source = unit("source")
            rank = f" ({effect['rank']})" if effect.get("rank") else ""
            name = f"{effect['name']}{rank} [{effect['spell_id']}]"
            changes = []
            for change in effect["changes"]:
                stacks = f" ×{change['stacks']}" if change["stacks"] is not None else ""
                label = change["event"].replace("_", " ")
                changes.append(f"{change['t']:.2f} {label}{stacks}")
            end = "unknown" if effect["end"] is None else f"{effect['end']:.2f} {effect['ended_by'].replace('_', ' ')}"
            cells = [target, name, source, ", ".join(changes), end, sum(effect["hits"].values())]
            lines.append("| " + " | ".join(str(x).replace("|", r"\|") for x in cells) + " |")
        lines += ["", "</details>"]
    return lines


def reserve_lines(rows):
    eligible = [(i, r) for i, r in enumerate(rows, 1) if r.get("reserve")]
    if not eligible:
        return []
    base = sum(baseline(r).threat for _, r in eligible)
    gain = sum(r["reserve"].threat for _, r in eligible) - base
    lines = ["", "## Mana for the next pull", "",
             "Keep at least the replay's ending mana and damage prevention on each pull. "
             "The gap is time until the next consecutive native pull in this report. "
             "Mana is simulated independently on each pull. Recovery during the gap is unknown. "
             "Only replays without warnings qualify.", ""]
    if base > 0:
        lines += [f"Across {len(eligible)} pulls, modeled threat changed by {100 * gain / base:+.1f}% "
                  "while preserving ending mana.", ""]
    lines += ["| Pull | Gap | Threat/s replay → reserve | Ending mana replay → reserve | "
              "Mana saved vs alternative | Threat/s forgone |", "|---:|---:|---:|---:|---:|---:|"]
    for i, row in eligible:
        s, p, alt, keep = row["saved"], row["pull"], row["alt"], row["reserve"]
        gap = "unknown"
        if i < len(rows):
            nxt = rows[i]["saved"]
            if nxt["log"] == s["log"] and nxt["index"] == s["index"] + 1:
                seconds = fpl_sv.epoch_of(nxt["start"]) - fpl_sv.epoch_of(s["start"]) - s["length"]
                if seconds >= 0:
                    gap = f"{seconds:.1f} s"
        lines.append(f"| {i} | {gap} | {baseline(row).threat/p.duration:.1f} → {keep.threat/p.duration:.1f} "
                     f"| {baseline(row).mana_remaining:.0f} → {keep.mana_remaining:.0f} "
                     f"| {keep.mana_remaining-alt.mana_remaining:.0f} | {(alt.threat-keep.threat)/p.duration:.1f} |")
    return lines


def cast_spacing(rows):
    """Count adjacent native successes in log order, including either order of a combination."""
    shared = {"Consecration", "Holy Shield", "Holy Strike"}
    groups: dict[str, list[int]] = {"Judgement": [], "Swift Judgement": [], "Shared cooldown": []}
    for row in rows:
        casts = row.get("successes", ())
        for (start, a), (end, b) in zip(casts, casts[1:]):
            if end < start:
                continue
            if a in shared and b in shared:
                group = "Shared cooldown"
            elif a in shared and b in ("Judgement", "Swift Judgement"):
                group = b
            elif b in shared and a in ("Judgement", "Swift Judgement"):
                group = a
            else:
                continue
            groups[group].append(round((end - start) * 1000))
    if not any(groups.values()):
        return []
    lines = ["", "## Time between consecutive casts", "",
             "Native successes within each pull, in either order. Each Judgement is next to Holy Shield, "
             "Holy Strike or Consecration. The shared cooldown row compares those three spells with one "
             "another. Adjacent intervals can share a cast. These counts do not measure whether a hint was followed.",
             "", "| Spells | Intervals | Within 500 ms | 501–1,000 ms | Over 1,000 ms | Shortest (ms) |",
             "|---|---:|---:|---:|---:|---:|"]
    for label, delays in groups.items():
        if delays:
            quick = sum(d <= 500 for d in delays)
            later = sum(500 < d <= 1000 for d in delays)
            lines.append(f"| {label} | {len(delays)} | {quick} | {later} | "
                         f"{len(delays) - quick - later} | {min(delays)} |")
    return lines


def describe(zone, data, rows):
    """The zone's performance report: totals for the matched pulls, the pull with the highest incoming damage rate, the
    recorded combat per pull, and the comparison with the advised order where a replay exists."""
    seconds = sum(r["saved"]["length"] for r in rows)
    total = sum(r["damage"] for r in rows)
    comparable = [r for r in rows if r["alt"]]
    clean = [r for r in comparable if not r["pull"].actual.issues]
    lines = [f"# {zone} performance", "",
             f"{rows[0]['saved']['start'][:19].replace('T', ' ')} local time. {len(rows)} matched pulls, "
             f"{seconds:.1f} seconds in combat, {total:,} damage taken ({total / seconds:.1f}/s), "
             f"{sum(r['died'] for r in rows)} deaths.", ""]
    if len(rows) > 1 and total:
        i, peak = max(enumerate(rows, 1), key=lambda pair: pair[1]["damage"] / pair[1]["saved"]["length"])
        lines += [f"Pull {i} ({peak['label']}) had the highest average incoming damage rate at "
                  f"{peak['damage']/peak['saved']['length']:.1f}/s over {peak['saved']['length']:.1f}s.", ""]
    lines += _recorded_lines(rows)
    lines.extend(damage_lines(rows))
    lines.extend(cast_spacing(rows))
    lines.extend(repeated_changes(rows))
    lines.extend(ground_lines(rows))
    lines += ["", "## Simulated alternatives", "",
              f"Snapshot #{data['snapshot']['id']} at level {data['snapshot']['level']}, combat level "
              f"{', '.join(map(str, data['selection']['pull_levels']))}. Compared {len(comparable)} "
              f"of {len(rows)} pulls. "
              f"Each pair uses {performance_trials.RUNS} event trials per order. The recorded casts compete with "
              "orders that preserve utility casts. Selection checks survival, threat and damage. The first trial "
              "supplies the example casts. An independent payment replay checks legality and prevention before "
              "accepting that example. Ending mana can fall."]
    if comparable:
        lines += _alternative_lines(rows, comparable, clean)
    lines.extend(reserve_lines(rows))
    lines.extend(pull_chain.describe(rows))
    lines.extend(mana_audit.describe(rows))
    lines.extend(mana_audit.post_payment_report(rows))
    lines.extend(creed_lines(rows))
    lines.extend(effect_lines(rows))
    lines += ["", "## Cast review"]
    for i, row in enumerate(rows, 1):
        lines += _cast_review(i, row)
    skipped = [s for s in data["per_pull"] if s.get("skip") or s.get("start_mana") is None
               or (s.get("length") or 0) <= 0]
    if skipped:
        lines += ["", "## Excluded records", ""]
        for s in skipped:
            lines.append(f"- {s['start']} — {s.get('skip') or 'Missing starting mana or duration'}")
    return "\n".join(lines) + "\n"


def _recorded_lines(rows):
    """The recorded combat table per pull and the target aggro changes."""
    lines = []
    lines += ["## Recorded combat", "",
             "The last raw mana reading can precede payment for the final spell.", "",
             "| Pull | Encounter | Seconds | Damage taken | Mana first / low / last | Tanking samples | Casts |",
             "|---|---|---:|---:|---:|---:|---:|"]
    for i, row in enumerate(rows, 1):
        s, mana = row["saved"], row["mana"]
        power = f"{mana[0]} / {min(mana)} / {mana[-1]}" if mana else "unknown"
        tank, n = row["tanking"]
        samples = f"{tank}/{n}" if n else "unknown"
        death = " (died)" if row["died"] else ""
        lines.append(f"| {i} | {row['label']}{death} | {s['length']:.1f} | {row['damage']:,} | {power} | "
                     f"{samples} | {sum(row['casts'].values())} |")
    lines += ["", "Damage includes hostile melee, ranged and spell hits. Mana uses in-combat samples. "
              "The last reading can precede the final mana cost. Tanking counts changes in target threat readings "
              "that showed you tanking out of all usable readings. This does not measure time tanking or total threat."]
    changes = [(i, change) for i, row in enumerate(rows, 1) for change in row.get("losses", ())]
    if changes:
        lines += ["", "### Target aggro changes", "",
                  "Each row spans adjacent readings on one selected target, from tanking to not tanking. "
                  "The exact time of the change is unknown. Zero threat on either side makes the loss uncertain.",
                  "", "| Pull | Last tanking (s) | First not tanking (s) | Threat before | Threat after | Evidence |",
                  "|---:|---:|---:|---:|---:|---|"]
        for i, (start, stop, before, after) in changes:
            evidence = "Positive threat" if before and after else "Uncertain"
            lines.append(f"| {i} | {start:.3f} | {stop:.3f} | {before:g} | {after:g} | {evidence} |")
    return lines


def _alternative_lines(rows, comparable, clean):
    """The combined threat change and the replay against the event alternative per pull."""
    lines = []
    if len(clean) < len(comparable):
        lines += ["", "Rows marked * are diagnostic only. The replay counted casts earlier than the modeled "
                  "global cooldown allows. The alternative obeys that cooldown. These rows are excluded from totals."]
    base = sum(baseline(r).threat for r in clean)
    gain = sum(r["alt"].threat for r in clean) - base
    if not clean:
        lines += ["", "No pull qualified for a combined threat estimate."]
    if base > 0:
        spent = sum(r["alt"].mana_remaining < baseline(r).mana_remaining - 0.5 for r in clean)
        lines += ["", f"Modeled total threat across {len(clean)} pulls without replay warnings changed by "
                  f"{100 * gain / base:+.1f}%. The alternative ended with less mana on {spent} of those pulls."]
    lines += ["", "| Pull | Threat/s replay → alternative | Damage taken | Ending mana |",
              "|---|---:|---:|---:|"]
    for i, row in enumerate(rows, 1):
        p, alt = row["pull"], row["alt"]
        if not alt:
            continue
        a = baseline(row)
        measured = row.get("baseline") or p.rules.base_damage_per_second > 0
        damage = f"{a.damage_taken:.0f} → {alt.damage_taken:.0f}" if measured else "unknown"
        mark = " *" if p.actual.issues else ""
        lines.append(f"| {i}{mark} | {a.threat/p.duration:.1f} → {alt.threat/p.duration:.1f} | {damage} | "
                     f"{a.mana_remaining:.0f} → {alt.mana_remaining:.0f} |")
    return lines


def _cast_review(i, row):
    """One pull's cast review: recorded spells, early casts, and the alternative's and reserve search's changes."""
    lines = []
    s, p, alt = row["saved"], row["pull"], row["alt"]
    lines += ["", f"### {i}. {row['label']} at {s['start'][11:19]} (native #{s['index']})", "",
              "Recorded spells: " + cast_text(row["casts"]) + ".", ""]
    if row.get("successes"):
        lines += ["Logged cast successes (seconds from pull start) " + ", ".join(
            f"{t:.3f}s {name}" for t, name in row["successes"]) + ".", ""]
    if p and p.actual.issues and all(reason == "global cooldown" for _, _, reason in p.actual.issues):
        lines += ["Early casts under the modeled global cooldown: " + rr.sequence(
            [(t, name) for t, name, _ in p.actual.issues], len(p.actual.issues)) + ".", ""]
    if row["issue"]:
        lines.append("Comparison unavailable. " + row["issue"].rstrip(".") + ".")
    elif alt.casts == baseline(row).casts:
        lines.append("The search kept the recorded sequence.")
    else:
        before = Counter(name for _, name in baseline(row).casts)
        after = Counter(name for _, name in alt.casts)
        changes = [f"{name} {after[name]-before[name]:+d}" for name in sorted(before.keys() | after.keys())
                   if before[name] != after[name]]
        lines += ["Cast changes: " + (", ".join(changes) or "timing or order only") + ".", "",
                  "Replay: " + rr.sequence(baseline(row).casts, len(baseline(row).casts)), "",
                  "Alternative: " + rr.sequence(alt.casts, len(alt.casts))]
    keep = row.get("reserve")
    if keep and keep.casts != alt.casts:
        lines += ["", "The reserve search kept the recorded casts." if keep.casts == baseline(row).casts
                  else "Reserve sequence: " + rr.sequence(keep.casts, len(keep.casts))]
    return lines


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", required=True, type=Path)
    parser.add_argument("--reference-inputs", type=Path)
    parser.add_argument("--sv", type=Path)
    parser.add_argument("--logs", nargs="+")
    parser.add_argument("--out", type=Path, default=gear.ROOT / "inputs" / "dungeon-performance.md")
    args = parser.parse_args()
    try:
        data = model_modes.load_inputs(args.inputs)
        ref = model_modes.load_inputs(args.reference_inputs) if args.reference_inputs else None
        c = fpl_common.load_constants()
        path = args.sv or data.get("saved_variables") or c["paths"]["saved_variables"]
        db = fpl_sv.load_sv(path)
        forecasts = forecast_accuracy.live(path, c["character"]["guid"])
        write_atomic(args.out, build(data, db, c, args.logs, ref, forecasts=forecasts))
    except (ValueError, OSError, fpl_common.Stop) as exc:
        parser.exit(2, f"Cannot report dungeon performance: {exc}\n")
    print(f"Performance report written to {args.out}")


if __name__ == "__main__":
    main()
