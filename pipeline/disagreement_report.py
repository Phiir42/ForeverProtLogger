"""Write and report the disagreements between your play and the advice on finished dungeon runs
(play_disagreements.py), one file per run, and the patterns and simulator checks that recur across runs.

Reads inputs/auto (dungeon-history.json, RotationData.lua, the newest whole export, the combat log of the run's
session) and writes inputs/auto/disagreements/<session>_<zone>.json and inputs/auto/disagreements.md: the newest
run's findings, then what recurs across every run file. A run is pending once its after-run row file exists;
`after_run.py --auto` analyses the pending runs after its own reports and adds each run's section to its after-run
report.

`after_run.py --disagreements` rebuilds the report, or with a session and zone analyses one run.
"""
import datetime as dt
import hashlib
import json
import statistics
import time
import traceback
from collections import Counter, defaultdict
from pathlib import Path
from pipeline import locations
from pipeline import carried_runs
from pipeline import fpl_common
from pipeline import fpl_sv
from pipeline import play_disagreements as pd
from pipeline import pack_replay
from pipeline import pull_bands
from pipeline import run_predictions as rp
from pipeline.generated import write_atomic
from pipeline.replay_experiment import orders_shown

ROOT = Path(__file__).resolve().parents[1]
WORK = locations.WORK
REPORT = "disagreements.md"
STATE = "state.json"            # retry counts and runs without a replayable pull, beside the run files
RUNS = 20                 # trials per replay, as run_predictions.RUNS
RATIO_OFF = 0.10          # a spell whose replay-to-log damage ratio is off by more than this in every run is listed
RETRIES = 2               # failed attempts at one run before it is skipped, as run_predictions.RETRIES
HEADING = "Where your play and the advice disagreed"
# Names of the simulator's damage sources in the report.
LABELS = dict(pd.SOURCE_SPELLS, grave="Touch of the Grave", ret_aura="Retribution Aura", shield_spike="shield spike",
              party="party damage credited to you", item="item procs", exorcism="Exorcism", hammer="Hammer of Wrath",
              holy_wrath="Holy Wrath")


def folder(work=WORK):
    return work / "disagreements"


def run_id(session, zone):
    return f"{session.replace(':', '')}_{''.join(c if c.isalnum() else '_' for c in zone)}"


# ----- writing a run's file -----

def run_file(run, consts, sessions, work=WORK, runs=RUNS, log=None, sv=None):
    """Analyse one finished run ({session, zone}) and write its file. Returns the run's document, or None when the
    log has no replayable pull of it."""
    log = log or rp.log_for(consts, run["session"])
    if log is None:
        raise fpl_common.Stop(f"no combat log for the session {run['session']}")
    db = fpl_sv.load_sv(sv or consts["paths"]["saved_variables"])
    template, _ = rp.template(consts, db, work)
    cases = pd.collect_cases(template, log, run["zone"], sessions, runs)
    if not cases:
        return None
    level = cases[0][0].level
    changes = carried_runs.own_mana(log, consts["character"]["guid"])
    orders = orders_shown(work / "RotationData.lua", run, sessions)
    doc = pd.analyse_run(cases, orders, run["zone"], run["session"], level, changes)
    pulls = fpl_sv.recorded_pulls(db)
    doc["pack"] = pack_replay.compare(cases, pulls)
    doc["pack"]["starts"] = pack_replay.in_run(pack_replay.starts(pulls), run, sessions)
    write_atomic(folder(work) / f"{run_id(run['session'], run['zone'])}.json", json.dumps(doc, default=str))
    return doc


def run_patterns(run, consts, sessions, work=WORK):
    """The patterns of a run that is being reported, for its review's tips, or None when they can't be measured. The run's
    file is then written, so auto only publishes it. After a failure auto analyses the run again, and the review stays
    without tips."""
    try:
        doc = run_file(run, consts, sessions, work)
    except Exception:  # the review and the report don't depend on the tips
        traceback.print_exc()
        return None
    return doc and doc["patterns"]


def run_paths(work=WORK):
    """The run files: every JSON file in the folder but the retry state."""
    return [p for p in sorted(folder(work).glob("*.json")) if p.name != STATE]


def load_runs(work=WORK):
    """The valid run documents (those _stamps accepts)."""
    return [doc for _, doc in _stamps(work).values()]


RUN_KEYS = ("session", "zone", "reaction", "pulls", "patterns", "spell_ratios", "block_ratio")


RUN_TYPES: tuple[type | tuple[type, ...], ...] = (str, str, (int, float), list, list, dict, dict)


def is_run(doc):
    """Whether a loaded file is of the current format and has the fields the report reads, of analyse_run's types.
    A file of an earlier format is pending again (pending), so the run is analysed again."""
    return (isinstance(doc, dict) and doc.get("format") == pd.FORMAT
            and all(isinstance(doc.get(k), t) for k, t in zip(RUN_KEYS, RUN_TYPES)))


def write_report(work=WORK):
    runs = load_runs(work)
    if not runs:
        return None
    text = None
    for newest in sorted(runs, key=lambda r: r["session"], reverse=True):
        try:
            text = "\n".join(["# Your play against the advice", ""] + run_lines(newest, level=2))
            break
        except Exception:  # a run file that can't be rendered: report the newest one that can
            traceback.print_exc()
    if text is None:
        return None
    try:
        text += "\n" + "\n".join(recurring_lines(runs))
    except Exception:  # the newest run's findings still go out without the recurring lines
        traceback.print_exc()
    write_atomic(work / REPORT, text + "\n")
    return work / REPORT


# ----- one run -----

def _pct(value, base):
    return f"{value / base:+.0%}" if base else "-"


def _band_name(band):
    return {"1 attacker": "single enemies", "Single boss": "boss pulls"}.get(band, f"{band[:-1]} pulls"
                                                                        if band.endswith("s") else band)


def advice_table(doc):
    """The advice alone against your casts per band, three ways, on the pulls where you did something; the first
    column also counts the pulls where nothing happened, as the after-run report does."""
    lines = ["| Pull size | Pulls (no action) | Threat, at once, all pulls | At once | After your reaction | "
             "Not before your first action | Damage taken, after your reaction | Mana left per pull |",
             "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for band in pull_bands.BANDS:
        pulls = [p for p in doc["pulls"] if p["band"] == band]
        if not pulls:
            continue
        acted = [p for p in pulls if p["engaged"]]
        idle = len(pulls) - len(acted)
        yours = sum(p["replay"]["threat"] for p in acted)
        # A pull with no action replays to no threat with your casts; the advice there casts at an enemy that
        # never reached you, which the after-run figure counts.
        all_advice = sum(p["advice"]["instant"]["threat"] for p in pulls)
        cells = [f"{len(pulls)} ({idle})", _pct(all_advice - sum(p["replay"]["threat"] for p in pulls), yours)]
        for way in ("instant", "delayed", "from first action"):
            cells.append(_pct(sum(p["advice"][way]["threat"] for p in acted) - yours, yours))
        taken = sum(p["replay"]["taken"] for p in acted)
        cells.append(_pct(sum(p["advice"]["delayed"]["taken"] for p in acted) - taken, taken))
        mana = statistics.fmean(p["advice"]["delayed"]["mana_end"] - p["replay"]["mana_end"] for p in acted) \
            if acted else 0.0
        cells.append(f"{mana:+.0f}")
        lines.append(f"| {band} | " + " | ".join(cells) + " |")
    return lines


def _moment(inst):
    """One instance's log facts in words."""
    parts = [f"{inst['t']:.1f} s"]
    if inst.get("mana") is not None:
        parts.append(f"mana {inst['mana']:.0%}")
    parts.append("swinging at an enemy" if inst.get("swinging") else "not swinging at anything")
    parts.append(f"{inst.get('alive', 0)} enemies alive, {inst.get('attacking', 0)} hitting you")
    if inst.get("enemy_left") is not None:
        parts.append(f"the last of them died {inst['enemy_left']:.0f} s later")
    if inst.get("utility"):
        parts.append("you also cast " + ", ".join(inst["utility"]))
    return "; ".join(parts)


def _title(item):
    where = _band_name(item["band"])
    if item["kind"] == "idle":
        what = f"{item['advice']} where you cast nothing"
    elif item["kind"] == "extra":
        what = f"nothing where you cast {item['yours']}"
    else:
        what = f"{item['advice']} where you cast {item['yours']}"
    return f"On {where}, the advice casts {what}"


def _times(n, pulls):
    return f"{'Once' if n == 1 else f'{n} times'} in {pulls} {'pull' if pulls == 1 else 'pulls'}"


def _did(item):
    when = _times(item["instances"], item["pulls"])
    if item["kind"] == "idle":
        return (f"{when} a cooldown sat ready past your reaction time with nothing cast "
                f"(the advice would have cast {item['advice']}).")
    if item["kind"] == "extra":
        return f"{when} you cast {item['yours']} where the advice casts nothing."
    return (f"{when} you cast {item['yours']} where the advice, in the same state, casts "
            f"{item['advice']}.")


def _difference(item):
    e, b, noise = item["effect"], item["base"], item["noise"]
    return (f"threat {e['threat']:+,.0f} ({_pct(e['threat'], b['threat'])} of those pulls, trial noise "
            f"±{noise['threat']:,.0f}), damage taken {e['taken']:+,.0f} ({_pct(e['taken'], b['taken'])}), "
            f"lowest health {100 * e['lowest']:+.1f} pts on average, mana left {e['mana_end']:+,.0f}")


def _num(value, fmt):
    return "-" if value is None else format(value, fmt)


def _run_difference(item):
    """The pattern over the whole run with your mana carried, or None for a run file without it."""
    run = item.get("run")
    if not run:
        return None
    e, b, noise = run["effect"], run["base"], run["noise"]
    lowest = "-" if e.get("lowest") is None else f"{100 * e['lowest']:+.1f} pts"
    return (f"threat {_num(e['threat'], '+,.0f')} ({_pct(e['threat'] or 0.0, b['threat'])} of the {run['pulls']} pulls "
            f"it changed, {run['later']} of them later pulls; trial noise ±{_num(noise['threat'], ',.0f')}), damage "
            f"taken {_num(e['taken'], '+,.0f')} ({_pct(e['taken'] or 0.0, b['taken'])}), lowest health {lowest} per "
            f"pull, survival cost {_num(e.get('survival'), '+.2f')} healer pools")


def _evidence(item, doc):
    out = []
    lt, b = item["log_total"], item["base"]
    out.append("Your casts replayed on these pulls against the log: threat "
               f"{_pct(b['threat'] - lt['threat'], lt['threat'])}, damage taken "
               f"{_pct(b['taken'] - lt['taken'], lt['taken'])}.")
    sources = [s for s, spell in pd.SOURCE_SPELLS.items() if spell in (item["advice"], item["yours"])]
    for s in sources:
        r = doc["spell_ratios"].get(s)
        if r and r["replay"]:
            out.append(f"{pd.SOURCE_SPELLS[s]} damage in that replay is {r['ratio']:.2f} times the log's over the run.")
    if item["advice"] == pd.ps.SHIELD or item["yours"] == pd.ps.SHIELD:
        br = doc["block_ratio"]
        if br.get("ratio"):
            out.append(f"Blocks in the replay: {br['replay']:.0f} against the log's {br['log']} ({br['ratio']:.2f}).")
    threat = pd.measured(item)[0]["threat"] or 0.0
    if abs(item["corrected_threat"] - threat) >= 0.05 * max(abs(threat), 1):
        out.append(f"Valued as the log values each spell, the threat change is {item['corrected_threat']:+,.0f}.")
    run = item.get("run")
    if run:
        e = run["effect"]
        low, empty = e.get("low") or 0.0, e.get("empty") or 0.0
        if abs(low) >= 0.05 or abs(empty) >= 0.05:
            out.append(f"Carried through the run, it changes the pulls you open under {pd.LOW_MANA:.0%} mana by "
                       f"{low:+.1f} and those you open empty by {empty:+.1f} per trial.")
        if abs(run.get("drink_s") or 0.0) >= 1:
            out.append(f"A player who drinks every opening up to {pd.rm.RESERVE:.0%} would drink about "
                       f"{run['drink_s']:+.0f} s more over the run (at {pd.rm.DRINK:.0%} of maximum a second, an "
                       "assumption, with each drink's mana carried to the next pull); the figures above assume no "
                       "drinking, as you play.")
    if abs(item.get("skipped", 0.0)) >= 0.05 or abs(item.get("delayed", 0.0)) >= 0.05:
        out.append(f"Against the replay of your casts, the change makes {item['skipped']:+.1f} casts skip and "
                   f"{item['delayed']:+.1f} wait for mana or a seal over those pulls; the difference above includes "
                   "them.")
    reasons = item["flagged"]["reasons"]
    if reasons:
        out.append("Moments the log cannot explain: " + ", ".join(f"{k} {v}" for k, v in sorted(reasons.items()))
                   + f" of {item['instances']}.")
    return out


def pattern_lines(item, doc, k):
    ex = item["examples"]
    start = str(ex["start"])[11:19]
    out = [f"**{k}. {_title(item)}.** Verdict: {item['verdict']}, because {item['why']}.", "",
           f"- What you did (log): {_did(item)} For example pull {ex['pull']} at {start} ({ex['mobs']} enemies, "
           f"{ex['seconds']:.0f} s): " + "; then ".join(_moment(i) for i in ex["instances"][:3]) + ".",
           f"- Estimated difference (replay of your casts with only these moments changed, same dice, summed over "
           f"those pulls at their recorded opening mana): {_difference(item)}."]
    run = _run_difference(item)
    if run:
        out.append(f"- Over the whole run, your mana carried from pull to pull: {run}.")
    out += [
           "- Evidence: " + " ".join(_evidence(item, doc)), ""]
    return out


def pattern_table(items):
    lines = ["| Pull size | Disagreement | Times (pulls) | Threat, its pulls | Threat, whole run | Damage taken, "
             "whole run | Lowest health, whole run | Mana left, its pulls | Verdict |",
             "|---|---|---:|---:|---:|---:|---:|---:|---|"]
    for it in items:
        what = (f"nothing → {it['advice']}" if it["kind"] == "idle" else f"{it['yours']} → nothing"
                if it["kind"] == "extra" else f"{it['yours']} → {it['advice']}")
        e, b = it["effect"], it["base"]
        run = it.get("run")
        if run:
            re_, rb = run["effect"], run["base"]
            whole = [_pct(re_["threat"] or 0.0, rb["threat"]), _pct(re_["taken"] or 0.0, rb["taken"]),
                     "-" if re_.get("lowest") is None else f"{100 * re_['lowest']:+.1f} pts"]
        else:
            whole = ["-", "-", "-"]
        lines.append(f"| {it['band']} | {what} | {it['instances']} ({it['pulls']}) | {_pct(e['threat'], b['threat'])} "
                     f"| " + " | ".join(whole) + f" | {e['mana_end']:+,.0f} | {it['verdict']} |")
    return lines


def carry_lines(doc):
    """The carried opening mana against the log's, for a run file that has it."""
    c = doc.get("carry_check")
    if not c or not c.get("pulls"):
        return []
    gap = "" if c["gap"][0] is None else (f" From the log's own ending mana of the pull before, the gap model alone "
                                         f"misses by {c['gap'][0]:+.0f} on average ({c['gap'][1]:.0f} absolute).")
    return [f"Your casts replayed through the run with the mana carried open the {c['pulls']} pulls after each run's "
            f"first {c['carry'][0]:+.0f} mana from the log's reading on average ({c['carry'][1]:.0f} absolute; maximum "
            f"mana {c['top']}).{gap} Gains between pulls that the model doesn't explain, fitted on this run: "
            f"{c['outside'][0]:.0f} mana per gap and {c['outside'][1]:.1f} a second.", ""]


WHOLE_ROWS = (("threat", "Threat", "+,.0f"), ("dealt", "Damage dealt", "+,.0f"), ("taken", "Damage taken", "+,.0f"),
              ("survival", "Survival cost (healer pools)", "+.2f"), ("lowest", "Lowest health, mean per pull", "pts"),
              ("least", "Lowest health, worst pull", "pts"), ("deaths", "Deaths", "+.2f"),
              ("wait", "Drinking (s)", "+.0f"), ("time", "Run time, pulls and drinking (s)", "+.0f"),
              ("low", f"Pulls opened under {pd.LOW_MANA:.0%} mana", "+.1f"),
              ("empty", "Pulls opened empty", "+.1f"))


def _whole_cell(value, se, fmt):
    if value is None:
        return "-"
    if fmt == "pts":
        return f"{100 * value:+.1f} pts" + ("" if se is None else f" ± {100 * se:.1f}")
    return format(value, fmt) + ("" if se is None else f" ± {format(se, fmt.lstrip('+'))}")


def whole_run_lines(doc, h):
    """Your casts against the advice over the whole run with the mana carried, without and with drinking."""
    whole = doc.get("whole_run")
    if not whole:
        return []
    ways = [w for w in pd.rm.WAYS[1:]]
    out = [f"{h}# The advice against your casts over the whole run", "",
           "Every pull replayed in order, the advice on the pulls where you did something, the same dice. Each pull "
           "opens at its recorded mana plus the difference the advice's mana carries against your casts' through "
           "the pulls before (regeneration and your logged mana changes between pulls, Wisdom returns inside them). "
           f"Without drinking, every pull opens at that mana, as you play. With drinking, a pull that would "
           f"open under {pd.rm.RESERVE:.0%} of maximum waits to drink up to it at {pd.rm.DRINK:.0%} of maximum a "
           "second (an assumption: the combat log doesn't record drinking); that wait is the downtime. Pull lengths "
           "stay as recorded. Each cell is the advice less your casts, ± two standard errors over paired trials.", ""]
    for label, entry in whole.items():
        yours = entry.get("yours", {})
        out += [f"{label.capitalize()}:", "", "| Measure | Your casts | " + " | ".join(w.capitalize() for w in ways)
                + " |", "|---|---:|" + "---:|" * len(ways)]
        for key, name, fmt in WHOLE_ROWS:
            base = yours.get(key)
            own = "-" if base is None else (f"{100 * base:.1f}%" if fmt == "pts" else format(base, fmt.lstrip("+")))
            cells = []
            for w in ways:
                pair = entry.get(w, {}).get("vs_yours", {}).get(key) or [None, None]
                cells.append(_whole_cell(pair[0], pair[1], fmt))
            out.append(f"| {name} | {own} | " + " | ".join(cells) + " |")
        out.append("")
    return out


def ratio_lines(doc):
    lines = ["| Damage source | Log | Replay of your casts | Replay / log |", "|---|---:|---:|---:|"]
    for s, r in sorted(doc["spell_ratios"].items()):
        if r["replay"]:
            lines.append(f"| {LABELS.get(s, s)} | {r['log']:,} | {r['replay']:,} | {r['ratio']:.2f} |")
    br = doc["block_ratio"]
    if br.get("ratio"):
        lines.append(f"| blocks (count) | {br['log']} | {br['replay']:.0f} | {br['ratio']:.2f} |")
    return lines


def afford_line(pulls):
    """How many of your own casts the replay's mana couldn't pay for on time: a measure of its mana against yours."""
    acted = [p for p in pulls if p["engaged"]]
    casts = sum(sum(p.get("casts", {}).values()) for p in acted)
    skipped = sum(p["replay"].get("skipped", 0.0) for p in acted)
    delayed = sum(p["replay"].get("delayed", 0.0) for p in acted)
    return ("A cast the replay's mana can't pay for waits for the mana until your next press on the same cooldown, "
            "and is skipped if it doesn't come by then (a Judgement whose seal didn't go up waits for the seal the "
            "same way), so a change that spends mana early loses the later casts it "
            f"can't afford. In the replay of your own casts, {skipped:.1f} of your {casts} casts were skipped and "
            f"{delayed:.1f} delayed on average, where the game let you cast them: the replay's mana runs that much "
            "below yours.")


def run_lines(doc, level=2):
    h = "#" * level
    pulls = doc["pulls"]
    acted = sum(p["engaged"] for p in pulls)
    first = min((str(p["start"]) for p in pulls), default=doc["session"])
    when = dt.datetime.fromisoformat(first).strftime("%d %B %Y").lstrip("0")
    patterns = doc["patterns"]
    top = [p for p in patterns if p["decided"] is not None][:pd.TOP]
    out = [f"{h} {HEADING}: {doc['zone']}, {when}", "",
           f"{len(pulls)} pulls replayed with your casts; {len(pulls) - acted} had no swing, cast or hit and are "
           f"left out below. At each moment you cast something, and at each moment a cooldown of yours sat ready, "
           f"the installed advice was asked what it would cast in the pull's state then; nothing it answered was "
           f"cast. A disagreement's effect is the replay with only those moments changed, on the same dice. Your "
           f"median reaction after a global cooldown: {doc['reaction']:.2f} s. Observed facts come from the log; "
           "differences are simulated.", "", afford_line(pulls), "",
           f"{h}# The advice alone against your casts", "",
           "The after-run report's figure presses the advice at once from the first second, on every pull. The "
           "next columns press it after your own reaction, and also not before your first action in the pull.", ""]
    out += advice_table(doc) + [""]
    out += pack_replay.lines(doc.get("pack"))
    out += whole_run_lines(doc, h)
    out += carry_lines(doc)
    out += [f"{h}# The {len(top)} largest disagreements" if top else f"{h}# No disagreement passed its tolerance", ""]
    for k, item in enumerate(top, 1):
        out += pattern_lines(item, doc, k)
    out += [f"{h}# Every disagreement", ""] + pattern_table(patterns) + [""]
    out += [f"{h}# The simulator against your log, on your own casts", ""] + ratio_lines(doc) + [""]
    return out


# ----- across runs -----

def recurring_lines(runs):
    """Patterns seen in two or more runs, and spells the replay values off the log the same way in every run."""
    seen = defaultdict(list)
    for doc in runs:
        for p in doc["patterns"]:
            if _is_pattern(p):
                seen[(p["band"], p["kind"], p["yours"], p["advice"])].append((doc, p))
    lines = ["## Across runs", "", f"{len(runs)} runs analysed: "
             + ", ".join(f"{d['zone']} {d['session'][:10]}" for d in sorted(runs, key=lambda d: d["session"])) + ".",
             ""]
    repeats = sorted(((k, v) for k, v in seen.items() if len(v) >= 2), key=lambda kv: -len(kv[1]))
    if repeats:
        lines += ["| Pull size | Disagreement | Runs | Verdicts | Threat over each whole run |",
                  "|---|---|---:|---|---|"]
        for (band, kind, yours, advice), found in repeats:
            what = (f"nothing → {advice}" if kind == "idle" else f"{yours} → nothing" if kind == "extra"
                    else f"{yours} → {advice}")
            verdicts = Counter(p["verdict"] for _, p in found)
            lines.append(f"| {band} | {what} | {len(found)} | "
                         + ", ".join(f"{v} {n}" for v, n in verdicts.most_common()) + " | "
                         + ", ".join(_whole_threat(p) for _, p in found) + " |")
        lines.append("")
    else:
        lines += ["No disagreement has appeared in more than one run yet.", ""]
    lines += consistent_ratio_lines(runs)
    return lines


def _whole_threat(p):
    """A stored pattern's threat change over its whole run, or on its own pulls for a run file without it."""
    run = p.get("run") if isinstance(p.get("run"), dict) else None
    if run and isinstance(run.get("effect"), dict) and isinstance(run.get("base"), dict):
        return _pct(run["effect"].get("threat") or 0.0, run["base"].get("threat") or 0.0)
    return _pct(p["effect"]["threat"], p["base"]["threat"]) + " (its pulls)"


def _is_pattern(p):
    """Whether a stored pattern has the fields recurring_lines reads."""
    return (isinstance(p, dict) and isinstance(p.get("band"), str) and isinstance(p.get("kind"), str)
            and isinstance(p.get("verdict"), str) and isinstance(p.get("effect"), dict)
            and isinstance(p.get("base"), dict) and isinstance(p["effect"].get("threat"), (int, float))
            and isinstance(p["base"].get("threat"), (int, float))
            and all(p.get(k) is None or isinstance(p.get(k), str) for k in ("yours", "advice"))
            and "yours" in p and "advice" in p)


def consistent_ratio_lines(runs):
    by_source = defaultdict(list)
    for doc in runs:
        for s, r in doc["spell_ratios"].items():
            if isinstance(r, dict) and r.get("replay") and isinstance(r.get("ratio"), (int, float)):
                by_source[s].append(r["ratio"])
        if isinstance(doc["block_ratio"].get("ratio"), (int, float)):
            by_source["blocks"].append(doc["block_ratio"]["ratio"])
    off = {s: v for s, v in by_source.items() if len(v) >= 2 and len(v) == len(runs)
           and (all(x > 1 + RATIO_OFF for x in v) or all(x < 1 - RATIO_OFF for x in v))}
    if not off:
        return ["No damage source or block count is off the log by more than "
                f"{RATIO_OFF:.0%} in the same direction in every run.", ""]
    return [f"Off the log by more than {RATIO_OFF:.0%} in the same direction in every run (replay / log): "
            + "; ".join(f"{LABELS.get(s, s)} " + ", ".join(f"{x:.2f}" for x in v) for s, v in sorted(off.items()))
            + ".", ""]


# ----- command line -----

def pending(work=WORK, sessions=None):
    """Finished runs (run_predictions.finished_runs) that have an after-run row file, no disagreement file and fewer
    than RETRIES + 1 failed attempts, newest first."""
    if sessions is None:
        sessions = json.loads((work / "dungeon-history.json").read_text(encoding="utf-8"))["sessions"]
    state = _state(work)
    docs = {name: doc for name, (_, doc) in _stamps(work).items()}
    done = set(docs) | set(state.get("empty", []))
    # A combat log can settle before the next logout saves its pack readings.
    if any("pack" in doc for doc in docs.values()):
        available = pack_replay.available()
        for name, doc in docs.items():
            if "pack" in doc and set(pack_replay.in_run(available, doc, sessions)) - set(doc["pack"].get("starts", [])):
                done.discard(name)
    rows = {p.stem for p in (rp.folder(work) / "rows").glob("*.json")}
    failures = state.get("failures", {})
    return [r for r in rp.finished_runs(sessions, time.time())
            if (name := run_id(r["session"], r["zone"])) in rows and name not in done
            and failures.get(name, 0) <= RETRIES]


STATE_FIELDS = (("published", dict, str), ("failures", dict, int), ("empty", list, str))


def _state(work):
    """The state file, with any field of the wrong shape left out (read as empty)."""
    try:
        raw = json.loads((folder(work) / STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for key, kind, item in STATE_FIELDS:
        value = raw.get(key) if isinstance(raw, dict) else None
        if not isinstance(value, kind):
            continue
        values = list(value.values()) if isinstance(value, dict) else list(value)
        if all(isinstance(v, item) and not isinstance(v, bool) for v in values):
            out[key] = value
    return out


def _md(doc, work):
    return rp.folder(work) / f"{rp.run_id(doc['session'], doc['zone'])}.md"


def write_section(doc, work=WORK):
    """Put the run's section at the end of its after-run report, replacing the one an earlier analysis wrote.
    Returns False when the report doesn't exist yet."""
    md = _md(doc, work)
    if not md.exists():
        return False
    text = md.read_text(encoding="utf-8")
    start = text.find(f"## {HEADING}")
    if start >= 0:
        text = text[:start]
    write_atomic(md, text.rstrip("\n") + "\n\n" + "\n".join(run_lines(doc, level=2)) + "\n")
    return True


def _stamps(work):
    """{run file stem: (hash of its bytes, document)} for the run files that load as runs."""
    out = {}
    for path in run_paths(work):
        try:
            raw = path.read_bytes()
            doc = json.loads(raw)
        except (OSError, ValueError):
            continue
        if is_run(doc) and path.stem == run_id(doc["session"], doc["zone"]) and _renders(doc):
            out[path.stem] = (hashlib.sha1(raw).hexdigest(), doc)
    return out


def _renders(doc):
    """Whether the run's section can be written: a run file that can't be is analysed again, not published."""
    try:
        run_lines(doc, level=2)
    except Exception:  # any fault in a stored document; the run is pending again and its retries are bounded
        return False
    return True


def due_key(work=WORK):
    """None when the after-run job has no disagreement work left, else a value that names that work: the pending
    runs and the run files publish() has not finished with since they last changed (a job stopped part way, or a run
    analysed again), with the failures counted for those runs. The watcher doesn't start the job again for the same
    value once a job has ended by itself on it, so a failure that can't even be counted (an unwritable state file)
    or a section that can't be written stops being retried until something changes. None while
    dungeon-history.json can't be read, since the job reads it first."""
    try:
        runs = tuple(run_id(r["session"], r["zone"]) for r in pending(work))
    except (OSError, ValueError, KeyError):
        return None
    state = _state(work)
    published = state.get("published", {})
    stale = tuple(sorted((k, h, _md(doc, work).exists()) for k, (h, doc) in _stamps(work).items()
                         if published.get(k) != h))   # a report that appears later is new work
    if not runs and not stale:
        return None
    tries = tuple(state.get("failures", {}).get(r, 0) for r in runs)   # a counted failure is new work: retried
    return runs, tries, stale


def due(work=WORK):
    return due_key(work) is not None


def publish(work=WORK):
    """Write the after-run section of each run file that changed since it was last published, then after-run.md
    and disagreements.md, and record the hashes of the runs written last, so a job stopped part way publishes them
    again at its next start. A run whose section can't be written doesn't stop the others; it stays unpublished."""
    state = _state(work)
    published = dict(state.get("published", {}))
    written = {}
    for stem, (digest, doc) in _stamps(work).items():
        if published.get(stem) == digest:
            continue
        try:
            if write_section(doc, work):
                written[stem] = digest
        except Exception:  # an unwritable report or a run that can't be rendered stays unpublished; the rest go on
            traceback.print_exc()
    rp.write_index(work)
    write_report(work)
    state["published"] = {**published, **written}
    write_atomic(folder(work) / STATE, json.dumps(state, indent=1))


def _count(work, key, name):
    state = _state(work)
    if key == "empty":
        state["empty"] = sorted(set(state.get("empty", [])) | {name})
    else:
        state.setdefault(key, {})[name] = state.get(key, {}).get(name, 0) + 1
    try:
        write_atomic(folder(work) / STATE, json.dumps(state, indent=1))
    except OSError:   # the watcher's due_key check still ends the retries
        traceback.print_exc()


def auto(work=WORK):
    """Analyse every pending run, newest first, then publish every run file. A run that fails is counted and tried
    again up to RETRIES times; a run whose log has no replayable pull is recorded and not tried again. Returns the
    number of runs written."""
    sessions = json.loads((work / "dungeon-history.json").read_text(encoding="utf-8"))["sessions"]
    consts = fpl_common.load_constants()
    done = 0
    for run in pending(work, sessions):
        name = run_id(run["session"], run["zone"])
        print(f"{dt.datetime.now():%H:%M:%S} disagreements: {run['zone']} ({run['session']})", flush=True)
        try:
            if run_file(run, consts, sessions, work) is None:
                _count(work, "empty", name)
            else:
                done += 1
        except Exception:  # one run's failure must not stop the others or the after-run job; counted, then skipped
            traceback.print_exc()
            _count(work, "failures", name)
    try:
        publish(work)
    except Exception:  # the watcher stops retrying once a job ends on the same work (due_key)
        traceback.print_exc()
    return done
