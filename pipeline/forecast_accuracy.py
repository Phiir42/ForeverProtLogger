"""Score earlier predictions against later observations without fitting to the outcome."""
from math import isfinite
from pathlib import Path
from statistics import mean, median

from pipeline.fpl_sv import as_list
from pipeline import lua_data
from pipeline.pull_bands import PROFILE_BANDS


def live_data(path, guid):
    """Forecasts are character-specific. The separate diagnostics list is account-wide."""
    text = Path(path).read_text(encoding="utf-8-sig")
    db = lua_data.assigned(text, "FPLRotationDB")
    if db is None:
        return [], []
    records = as_list(db.get("accuracy")) if isinstance(db, dict) else []
    pulls = as_list(db.get("pulls")) if isinstance(db, dict) else []
    attach_reads(records, pulls)
    return ([x for x in records if isinstance(x, dict) and x.get("guid") == guid],
            [p for p in pulls if isinstance(p, dict) and isinstance(p.get("reads"), dict)])


def live(path, guid):
    return live_data(path, guid)[0]


def attach_reads(records, pulls):
    """Pull diagnostics have no character ID. Require a unique forecast across all characters."""
    def key(row, field):
        return row.get("start"), row.get(field)

    from collections import Counter
    counts = Counter(key(r, "snapshot") for r in records if isinstance(r, dict))
    for r in records:
        if not isinstance(r, dict):
            continue
        k = key(r, "snapshot")
        duration = r.get("duration")
        seconds = duration.get("observed") if isinstance(duration, dict) else None
        if None in k or counts[k] != 1 or not positive(seconds):
            continue
        matches = [p for p in pulls if isinstance(p, dict) and key(p, "data_snapshot") == k
                   and positive(p.get("seconds")) and abs(p["seconds"] - seconds) <= .051]
        if len(matches) == 1 and isinstance(matches[0].get("reads"), dict):
            r["reads"] = matches[0]["reads"]


def party_threat_checks(pulls):
    from datetime import datetime
    lines = []
    checks = [p for p in reversed(pulls) if positive(p.get("start")) and p["start"] <= 4102444800
              and p["reads"].get("player_tanking")]
    if checks:
        lines += ["### Party threat checks", "",
                  "Flags means the player was not tanking and a party member was. Player means the player "
                  "was not tanking and had a positive threat amount. A pull can include both checks.", "",
                  "| Local time | Player tanking flag | Player threat amount | Party tanking flags | "
                  "Party threat amounts | Recovery source |", "|---|---|---|---|---|---|"]
        for p in checks:
            when = datetime.fromtimestamp(p["start"]).strftime("%m-%d %H:%M:%S")
            fields = [p["reads"].get(k) for k in ("player_tanking", "player_amount", "party_tanking",
                                                   "party_amount", "threat_recovery")]
            lines.append(f"| {when} | " + " | ".join(str(v or "—").replace("|", "/").replace("\n", " ")
                                                    for v in fields) + " |")
        lines += ["", "### Rotation checks", ""]
    else:
        lines += ["No party tanking checks were recorded in these pulls.", ""]
    return lines


def recent_readings(pulls):
    """Report lines on the addon's recent pull diagnostics: the party threat checks and, per pull, what the client
    let the rotation display read. These rows describe client access and never count as forecasts."""
    lines = ["", "## Recent combat diagnostics", "",
             "The addon keeps up to 20 pulls across the account, including fights outside the forecast zone. "
             "These rows describe client access only. They never add forecast pairs. A dash means no "
             "check was recorded. "
             "Plain means the call was readable, even if no spell was active.", ""]
    lines.extend(party_threat_checks(pulls))
    lines += ["Peak and last are attacker counts. Last uses the last nonempty sample. A legacy profile with a zero "
             "peak can be a fallback or a manual choice. The spell mana flag describes "
             "individual spell checks. Macro hints record the requested highlight. Button match describes "
             "whether the selected Consecration rank mapped to a visible button. Opening mana identifies "
             "the reading source. None of these confirms a key press.", "",
             "| Local time | Instance type | Final profile | Peak | Last | Snapshot | Cast | Channel "
             "| Buff list | Stance count "
             "| Stance forms | Mana | Spell mana flag | Consecration macro | Target health | Button "
             "match | Opening mana |",
             "|---|---|---|---:|---:|---:|---|---|---|---|---|---|---|---|---|---|---|"]
    casts, pairs = [], []
    for pull in reversed(pulls):
        row = _diagnostic_row(pull, casts, pairs)
        if row is not None:
            lines.append(row)
    return lines + _ground_hint_lines(casts) + _pair_lines(pairs)


def _diagnostic_row(pull, casts, pairs):
    """The pull's table row of client readings, or None for a pull without a start time; adds its Consecration
    hints to casts and its paired hints to pairs as (local time, entry)."""
    from datetime import datetime
    start = pull.get("start")
    if not positive(start) or start > 4102444800:
        return None
    when = datetime.fromtimestamp(start).strftime("%m-%d %H:%M:%S")
    for entry in as_list(pull.get("pairCasts")):
        if (isinstance(entry, dict) and type(entry.get("at")) in (float, int) and isfinite(entry["at"])
                and all(isinstance(entry.get(k), str) and entry[k] for k in ("pick", "pair", "first"))
                and entry["first"] in (entry["pick"], entry["pair"])):
            pairs.append((when, entry))
    for entry in as_list(pull.get("groundCasts")):
        if isinstance(entry, dict) and type(entry.get("at")) in (float, int) and isfinite(entry["at"]):
            casts.append((when, entry))
    reads = pull["reads"]
    profile = _profile_text(pull)
    peak, last = pull.get("attackers"), pull.get("lastCount")
    cells = [when, pull.get("instance") or "Unspecified", profile, peak,
             last or None, pull.get("data_snapshot")]
    cells.extend(reads.get(k) for k in ("casting", "channel", "combat_aura", "stance_count", "stance_forms",
                                       "advisor_mana", "usable_mana", "ground_macro", "seal_health",
                                       "ground_button", "opening_mana"))
    return "| " + " | ".join(str("—" if v is None else v).replace("|", "/").replace("\n", " ")
                             for v in cells) + " |"


def _profile_text(pull):
    """The pull's final profile as the addon chose it: manual, legacy count unknown, or after a boss profile."""
    profile = pull.get("profile")
    peak = pull.get("attackers")
    if pull.get("profileSource") == "chosen":
        profile = f"{profile} (manual)"
    elif not pull.get("profileSource") and peak == 0 and profile and not pull.get("boss"):
        profile = "Count unknown (legacy)"
    if pull.get("bossProfile") and profile:
        profile = f"{profile} after {pull['bossProfile']}"
    return profile


def _ground_hint_lines(casts):
    """The Consecration hints before casts, as report lines."""
    lines = []
    if casts:
        lines += ["", "### Consecration hints before casts", "",
                  "The last 12 readable successes per pull are compared with panel hints at most half a second old. "
                  "A matching spell ID does not identify the button used. A dash means the reading "
                  "was unavailable.", "",
                  "| Pull start | Seconds | Suggested rank | Modifier | Button | Cast rank | Same spell ID |",
                  "|---|---:|---:|---|---|---:|---|"]
        for when, entry in casts:
            same = entry.get("same")
            status = "Yes" if same is True else "No" if same is False else "—"
            cells = [entry.get(k) for k in ("recommended", "key", "button", "cast")]
            fields = " | ".join(str(v or "—").replace("|", "/").replace("\n", " ") for v in cells)
            lines.append(f"| {when} | {entry['at']:.1f} | {fields} | {status} |")
    return lines


def _pair_lines(pairs):
    """The paired recommendations before casts, as report lines."""
    lines = []
    if pairs:
        lines += ["", "### Paired recommendations before casts", "",
                  "The addon keeps the last 12 pairs per pull where either spell succeeded within 500 ms "
                  "of a panel hint. It checks the next readable rotation cast for the other spell within "
                  "500 ms of the first. Newer records also flag delays of 501 to 1,000 ms as later casts "
                  "unless a new pair matches. The Consecration columns compare the original paired hint with "
                  "the latest hint before Consecration and the successful cast. A dash means unavailable. "
                  "Missing observations do not establish that a cast failed. Delays use client event times.", "",
                  "| Pull start | Seconds | Profile at hint | Suggested pair | First cast | Other spell | "
                  "Paired rank | Modifier | Latest rank | Cast rank | Matched paired spell ID |",
                  "|---|---:|---|---|---|---|---|---|---|---|---|"]
        for when, entry in pairs:
            delay = entry.get("delay")
            outcome = f"{delay} ms" if type(delay) is int and 0 <= delay <= 500 else "Unobserved"
            if type(delay) is int and 500 < delay <= 1000:
                outcome = f"{delay} ms (later)"
            same = entry.get("groundSame")
            cells = [entry.get("profile"), f"{entry['pick']} + {entry['pair']}", entry["first"], outcome,
                     entry.get("groundRank"), entry.get("groundKey"), entry.get("latestRank"),
                     entry.get("groundCast"), "Yes" if same is True else "No" if same is False else None]
            fields = " | ".join(str(v or "—").replace("|", "/").replace("\n", " ") for v in cells)
            lines.append(f"| {when} | {entry['at']:.1f} | {fields} |")
    return lines


def read_report(records):
    """Report lines counting, for each combat read the addon tries, the matched forecasts where the client returned a
    plain value, a hidden one, both, or nothing."""
    samples = [r["reads"] for r in records if isinstance(r.get("reads"), dict)]
    lines = ["", "## Combat readings", ""]
    if not samples:
        return lines + ["No retained combat diagnostics matched a duration forecast."]
    lines += [f"{len(samples)} duration forecasts matched recent pull diagnostics by start time, "
              f"snapshot and duration. "
              "Counts are pulls. Plain means the client allowed the read, even if no spell was active. "
              "Mixed means the same read was both plain and restricted or unavailable during a pull.", "",
              "| Read | Plain only | Mixed | Hidden only | Unavailable with missing API or error | No record |",
              "|---|---:|---:|---:|---:|---:|"]
    for field, label in (("forecast_power", "Opening mana"), ("advisor_mana", "Current mana"),
                         ("seal_health", "Target health for seals"), ("target_guid", "Target ID"),
                         ("target_threat", "Target threat"), ("plate_threat", "Nameplate threat"),
                         ("player_tanking", "Player tanking flag"), ("player_amount", "Player threat amount"),
                         ("party_tanking", "Party tanking flags"), ("party_amount", "Party threat amounts"),
                         ("combat_aura", "Combat aura"), ("cast_id", "Successful cast ID"),
                         ("casting", "Current cast"), ("channel", "Current channel")):
        totals = [0]*5
        for row in samples:
            status = row.get(field)
            flags = set(status.split("+")) if isinstance(status, str) and status else set()
            if not flags:
                totals[4] += 1
            elif "plain" in flags:
                totals[int(len(flags) > 1)] += 1
            elif flags <= {"hidden", "secret"}:
                totals[2] += 1
            else:
                totals[3] += 1
        lines.append(f"| {label} | " + " | ".join(map(str, totals)) + " |")
    observed = [r for r in samples if r.get("player_tanking")]
    if observed:
        sources = [str(r.get("threat_recovery", "")).split("+") for r in observed]
        noun = "pull" if len(observed) == 1 else "pulls"
        lines += ["", f"Of {len(observed)} {noun} with tanking checks, {sum('flags' in s for s in sources)} "
                  "used both tanking flags to detect lost threat with zero or unavailable player threat. "
                  f"{sum('player' in s for s in sources)} detected it with a positive player threat amount. "
                  "One pull can include both kinds of reading."]
    return lines


def mana_bounds(native, trace):
    """Use readings within one second of each boundary, before the opener and after the last cost."""
    mana = native.get("mana") or {}
    cap = mana.get("max")
    readings = trace.get("mana_readings", [])
    start = mana.get("start")
    previous = trace.get("pre_pull_mana")
    if ((mana.get("start_age_s") or 0) > 1 or
            (mana.get("start_age_s") and previous and previous.get("native_cost"))):
        start = None
    if not readings or "length" not in trace:
        return start, None, cap
    first = readings[0]
    if (0 <= first["t"] <= 1 and first["mana_max"] == cap
            and not any(c["order"] < first["order"] for c in trace["casts"])
            and not any(e["order"] <= first["order"] for e in trace["mana_changes"])):
        start = first["mana"]
    return start, ending_mana(trace, cap)[0], cap


def ending_mana(trace, cap):
    """Return a direct reading and an exclusion reason. One second is the forecast's freshness judgement."""
    readings = trace.get("mana_readings")
    if not readings or "length" not in trace:
        return None, "no reading"
    last = readings[-1]
    if not 0 <= trace["length"] - last["t"] <= 1:
        return None, "outside final second"
    if last.get("zero_health"):
        return None, "zero health"
    # The native cost can omit talent discounts. A paid cast's own reading
    # cannot establish the remaining balance even when its timestamp matches.
    if (last.get("player_cast") and last.get("native_cost") is None) or last.get("native_cost"):
        return None, "cast before payment"
    if not cap or last.get("mana_max") != cap:
        return None, "unconfirmed mana cap"
    if (any(c["order"] > last["order"] and c.get("native_cost") != 0 for c in trace["casts"])
            or any(e["order"] > last["order"] for e in trace["mana_changes"])):
        return None, "later mana event"
    return last["mana"], None


def historical(groups, traces=None):
    """Use only completed, earlier pulls of the same profile within this recording."""
    for label, group in groups:
        past = []
        for saved, native in sorted(group, key=lambda pair: pair[0]["start"]):
            mana = native.get("mana") or {}
            start, end, cap = (mana.get(k) for k in ("start", "end", "max"))
            if traces is not None:
                start, end, cap = mana_bounds(native, traces[saved["log"], saved["index"]])
            row = dict(label=label)
            duration = saved["length"]
            if past:
                row["duration"] = dict(predicted=median(t for t, _ in past), observed=duration)
            costs = [cost for _, cost in past if cost is not None]
            spend = None
            if cap and start is not None and end is not None:
                spend = (start-end)/cap
                if costs:
                    row["mana"] = dict(predicted=min(cap, max(0, start-cap*median(costs))), observed=end)
            past.append((duration, spend))
            yield row


def errors(records, metric):
    out = []
    for row in records:
        sample = row.get(metric)
        if isinstance(sample, dict):
            x, y = sample.get("predicted"), sample.get("observed")
            if all(type(v) in (float, int) and isfinite(v) for v in (x,y)):
                out.append(x-y)
    return out



def lead_report(records):
    """Compare all three estimates on identical complete target and party observations."""
    pairs = []
    for row in records:
        lead = row.get("lead")
        if not isinstance(lead, dict):
            continue
        if not all(type(lead.get(k)) in (int, float) and isfinite(lead[k])
                   for k in ("predicted", "current", "trend", "observed", "seconds")):
            continue
        if 3 <= lead["seconds"] <= 3.75:
            pairs.append(lead)
    lines = ["", "## Party threat lead", "",
             "The live warning projects a shrinking lead for three seconds but ignores a growing lead. "
             "The signed trend projects both directions for each rival and uses the smallest projected lead. "
             "The unchanged estimate holds the starting lead fixed. Only the warning affects recommendations."]
    if not pairs:
        return lines + ["", "No pulls have all three estimates and a matching outcome yet."]
    lines += ["", f"These {len(pairs)} pulls have the same target and party at the later reading, "
              "3 to 3.75 seconds after prediction. Positive bias means the estimate was high. "
              "Values use the client's threat units. A negative lead means a rival has more threat.",
              "", "| Estimate | Bias | Mean absolute error | Median absolute error |",
              "|---|---:|---:|---:|"]
    for key, label in (("predicted", "Live warning"), ("current", "Unchanged"), ("trend", "Signed trend")):
        diffs = [p[key] - p["observed"] for p in pairs]
        lines.append(f"| {label} | {mean(diffs):+.1f} | {mean(map(abs, diffs)):.1f} | "
                     f"{median(map(abs, diffs)):.1f} |")
    return lines


def positive(value):
    return type(value) in (int, float) and isfinite(value) and value > 0


def validate(records, sessions):
    """Pair advisor observations to unique native pulls. Never infer an opening profile from the outcome."""
    from collections import defaultdict
    linked, counts = _linked(records, sessions)
    checks, groups = [], defaultdict(list)
    for row, match in linked:
        checks.append(_check(row, match if match and counts[id(match[1])] == 1 else None, groups))
    return dict(checks=checks, fits=_fits(groups))


def _linked(records, sessions):
    """([(record, (session key, native pull) or None)], how many records each native pull matched)."""
    from collections import Counter
    native = [(key, p) for key, session in sessions.items() for p in session["rows"]]
    linked, counts = [], Counter()
    for row in records:
        sample = row.get("duration") or {}
        if not isinstance(sample, dict):
            continue
        observed = sample.get("observed")
        if not positive(row.get("start")) or not positive(observed) or not positive(sample.get("predicted")):
            continue
        matches = [(key, p) for key, p in native
                   if abs(row["start"] - p["t0"]) <= 2 and abs(observed - p["seconds"]) <= 3
                   and (not row.get("zone") or row["zone"] == p["zone"])]
        match = matches[0] if len(matches) == 1 else None
        if match:
            counts[id(match[1])] += 1
        linked.append((row, match))

    return linked, counts


def _check(row, match, groups):
    """One forecast's check against its uniquely matched native pull (match, or None); an eligible one is added
    to groups by zone, level and profile."""
    sample = row["duration"]
    item = dict(start=row["start"], snapshot=row.get("snapshot"), opening=row.get("opening"),
                predicted=sample["predicted"], observed=sample["observed"], status="No unique match")
    revised = row.get("revised") or {}
    if (isinstance(revised, dict) and positive(revised.get("at")) and revised["at"] < sample["observed"]
            and positive(revised.get("predicted"))):
        item.update(revised=revised["predicted"], revision_time=revised["at"])
    if not match:
        return item
    key, pull = match
    name = PROFILE_BANDS.get(pull["profile"], pull["profile"])
    item.update(zone=pull["zone"], profile=name, enemies=len(pull["enemies"]), time=pull["start"])
    if positive(pull.get("cap")) and pull.get("mana") is not None and pull.get("end") is not None:
        for field, error in (("spend", "native_mana_error"), ("planSpend", "plan_mana_error")):
            spend = sample.get(field)
            if type(spend) in (float, int) and isfinite(spend):
                item[error] = max(0, min(pull["cap"], pull["mana"] - spend)) - pull["end"]
        if "plan_mana_error" in item:
            item["objective"] = sample.get("objective")
    item["status"] = _status(row, item, pull, name, sample)
    if item["status"] == "Eligible":
        groups[pull["zone"], row["level"], name].append((key, row["start"], sample["raw"], sample["observed"]))
        _mana_band(item, row, pull, name, sample)
    return item


def _status(row, item, pull, name, sample):
    if not row.get("opening") or not row.get("zone") or not positive(row.get("level")):
        return "Opening not recorded"
    if row["opening"] != name or row.get("expanded") or (row.get("final") and row["final"] != name):
        return "Profile changed"
    if row.get("uncertain") or row.get("failed"):
        return "Uncertain reading"
    if pull.get("boss_exclusion"):
        return pull["boss_exclusion"]
    if not name.endswith(" attacker") and not name.endswith(" attackers") and item["enemies"] > 1:
        return "Boss with adds"
    if not positive(sample.get("raw")):
        return "Missing baseline"
    return "Eligible"


def _mana_band(item, row, pull, name, sample):
    """The starting-mana band the plan used against the native one, and the full-spend mana error."""
    band, source, full = sample.get("planBand"), sample.get("bandSource"), sample.get("fullSpend")
    if (band in (25, 50, 75) and source in ("live", "prepull")
            and row.get("final") == name and "revised" not in item
            and item.get("objective") in ("speed", "sustain", "survival")
            and type(full) in (float, int) and isfinite(full)
            and 0 <= pull["mana"] <= pull["cap"] and 0 <= pull["end"] <= pull["cap"]):
        native_band = max(1, int(4 * pull["mana"] / pull["cap"] + .5)) * 25
        item.update(plan_band=band, band_source=source, native_band=native_band,
                    full_mana_error=max(0, min(pull["cap"], pull["mana"] - full)) - pull["end"])


def _fits(groups):
    """Each zone, level and profile's duration calibration, tested on later sessions held out from the fit."""
    from itertools import groupby
    fits = []
    for (zone, level, name), values in sorted(groups.items()):
        ratios, baseline, candidate = [], [], []
        held = 0
        for _, batch in groupby(sorted(values), key=lambda v: v[0]):
            current = list(batch)
            if len(ratios) >= 3:
                factor = max(.75, min(1.25, median(ratios)))
                held += 1
                for _, _, raw, observed in current:
                    baseline.append(abs(raw - observed))
                    candidate.append(abs(raw * factor - observed))
            ratios.extend(observed / raw for _, _, raw, observed in current)
        fit = dict(zone=zone, level=level, profile=name, samples=len(values), tests=len(candidate),
                   sessions=held, applied=False, factor=max(.75, min(1.25, median(ratios))))
        if candidate:
            fit.update(baseline=mean(baseline), candidate=mean(candidate))
            fit["applied"] = (len(candidate) >= 8 and held >= 2 and mean(baseline) > 0
                              and mean(candidate) <= .90 * mean(baseline))
        fits.append(fit)
    return fits


def validation_report(result):
    """Report lines on the live duration forecasts: the 20 newest checks against native pulls, the error change on
    revised pulls, the offline mana check, opening errors, starting mana plans and the duration calibration per zone
    and profile."""
    lines = ["", "## Live duration checks", "",
             "Matches require a unique native pull within two seconds of the opening and three seconds of "
             "the observed duration. Enemies are distinct targets across the pull. Older forecasts lack an opening "
             "profile and are excluded from calibration.", "",
             "| Native start | Zone | Opening | Recorded | Enemies | Forecast (s) | Actual (s) | Calibration |",
             "|---|---|---|---|---:|---:|---:|---|"]
    for r in sorted(result["checks"], key=lambda r: r["start"], reverse=True)[:20]:
        lines.append(f"| {r.get('time', r['start'])} | {r.get('zone', '—')} | {r['opening'] or '—'} | "
                     f"{r.get('profile', '—')} | {r.get('enemies', '—')} | {r['predicted']:.1f} | "
                     f"{r['observed']:.1f} | {r['status']} |")
    lines += _revised_and_mana_lines(result)
    lines += _objective_lines(result)
    lines += _starting_mana_lines(result)
    lines += ["", "## Duration calibration", "",
              "Each zone, level and profile uses only earlier log sessions to test a median actual-to-baseline "
              "ratio limited to 0.75–1.25. A correction requires three earlier observations, eight test pulls "
              "across at least two later sessions and at least 10% lower mean absolute error.", ""]
    if not result["fits"]:
        return lines + ["No eligible forecasts yet. Original estimates remain in use."]
    lines += ["| Zone | Level | Profile | Samples | Tests | Test sessions | Original MAE (s) | Adjusted "
              "MAE (s) | Applied |",
              "|---|---:|---|---:|---:|---:|---:|---:|---|"]
    for r in result["fits"]:
        scores = f"{r['baseline']:.1f} | {r['candidate']:.1f}" if r["tests"] else "— | —"
        action = f"{r['factor']:.3f}x" if r["applied"] else "No"
        lines.append(f"| {r['zone']} | {r['level']} | {r['profile']} | {r['samples']} | {r['tests']} | "
                     f"{r['sessions']} | {scores} | {action} |")
    return lines


def _revised_and_mana_lines(result):
    """The error change on revised pulls and the offline mana check, as report lines."""
    lines = []
    revised = [r for r in result["checks"] if "revised" in r]
    mana = [abs(r["native_mana_error"]) for r in result["checks"] if "native_mana_error" in r]
    if revised:
        first = mean(abs(r["predicted"] - r["observed"]) for r in revised)
        later = mean(abs(r["revised"] - r["observed"]) for r in revised)
        lines += ["", f"On the same {len(revised)} revised pulls, mean absolute duration error changed "
                  f"from {first:.1f} to {later:.1f} seconds after the profile changed."]
    lines += ["", "The offline mana check subtracts the opening spend estimate from the native starting mana. "
              "Both samples must be within one second of the pull boundaries. A final reading before "
              "payment is excluded.",
              "", (f"Mean absolute ending mana error was {mean(mana):.1f} across {len(mana)} matched pulls."
                   if mana else "No native mana pairs with a saved spend estimate yet.")]
    return lines


def _objective_lines(result):
    """Opening objective mana errors on the same pulls, as report lines."""
    lines = []
    paired = [r for r in result["checks"] if "native_mana_error" in r and "plan_mana_error" in r]
    if paired:
        lines += ["", "Opening recommendations can change during combat. These errors compare the two "
                  "forecasts on the same pulls regardless of which spells the player cast.", "",
                  "| Opening objective | Pulls | Profile MAE (mana) | Objective MAE (mana) | Objective bias (mana) |",
                  "|---|---:|---:|---:|---:|"]
        for key in ("speed", "sustain", "survival", "threat"):
            rows = [r for r in paired if r.get("objective") == key]
            if rows:
                baseline = mean(abs(r["native_mana_error"]) for r in rows)
                errors = [r["plan_mana_error"] for r in rows]
                lines.append(f"| {key.title()} | {len(rows)} | {baseline:.1f} | "
                             f"{mean(map(abs, errors)):.1f} | {mean(errors):+.1f} |")
    return lines


def _starting_mana_lines(result):
    """The starting mana plans against the full plan, as report lines."""
    lines = []
    comparisons = [r for r in result["checks"] if "full_mana_error" in r]
    if comparisons:
        lines += ["", "## Starting mana plans", "",
                  "Both estimates subtract simulated spend from the same native starting balance. "
                  "Only uniquely matched, stable profiles using a partial-mana plan count. Band matches "
                  "compare the selected percentage with the nearest simulated percentage in the log. "
                  "A pre-pull sample can precede an opening cast. Lower mean absolute error is better.", "",
                  "| Reading | Selected | Pulls | Band matches | Full plan MAE (mana) | Selected MAE (mana) |",
                  "|---|---:|---:|---:|---:|---:|"]
        for source in ("live", "prepull"):
            for band in (25, 50, 75):
                group = [r for r in comparisons if r["band_source"] == source and r["plan_band"] == band]
                if group:
                    matches = sum(r["native_band"] == band for r in group)
                    full = mean(abs(r["full_mana_error"]) for r in group)
                    chosen = mean(abs(r["plan_mana_error"]) for r in group)
                    lines.append(f"| {source} | {band}% | {len(group)} | {matches} | {full:.1f} | {chosen:.1f} |")
    return lines


def describe(groups, records, traces=None):
    lines = ["", "## Prediction accuracy", "",
             "Positive bias means the forecast was high. The historical comparison uses earlier pulls in the "
             "same profile to predict duration and net mana spent as a fraction of capacity. Mana comparisons "
             "exclude stale readings and final casts without a later balance. Live rows cover this "
             "character's retained advisor history across zones. "
             "They compare forecasts saved during play with later readings, including changes in player choices. "
             "A missing observation does not count as a success.", "",
             "| Source | Forecast | Pairs | Mean error | Mean absolute error |",
             "|---|---|---:|---:|---:|"]
    past = list(historical(groups, traces))
    for source, samples in (("Historical median", past), ("Live advisor", records)):
        for key, label in (("duration","Pull seconds"), ("revised","Revised pull seconds"), ("mana","Ending mana"),
                           ("planMana","Advisor ending mana"), ("lifetime","Target seconds left"),
                           ("lead","Three-second threat lead")):
            if samples is past and key in ("revised", "planMana", "lifetime", "lead"):
                continue
            values = errors(samples, key)
            summary = f"{mean(values):+.1f} | {mean(map(abs, values)):.1f}" if values else "— | —"
            lines.append(f"| {source} | {label} | {len(values)} | {summary} |")
    lines.extend(lead_report(records))
    return "\n".join(lines)+"\n"
