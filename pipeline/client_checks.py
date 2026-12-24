"""Compare the addon's own records from play (SelfCheck.lua) with the installed addon, and write the result."""
import datetime as dt
from pathlib import Path
import re

from pipeline import fpl_sv
from pipeline import lua_data
from pipeline.generated import write_atomic

# Longest single panel refresh, in milliseconds, before the check fails: one frame at 60 frames a second, a judgement.
# The mock measures the refresh's Lua lines, not client time (tests/measure_scenarios.py).
FRAME_MS = 16.7
# Pull rows checked: the newest ones, as many as the addon keeps accuracy rows for.
PULLS = 200
TABLES = (("rotation_data", "RotationData.lua"), ("gear_scores", "ItemScoreData.lua"), ("advice", "AdviceData.lua"))


def rotation_db(path):
    """FPLRotationDB from the SavedVariables file, or {} when the file has none."""
    text = Path(path).read_text(encoding="utf-8")
    db = lua_data.assigned(text, "FPLRotationDB")
    return db if isinstance(db, dict) else {}


def installed_state(addon):
    """The installed addon's version and build (the commit tools/deploy.ps1 wrote as ## X-Build, None for a copy
    installed without it), each generated table's snapshot ID (None when the file is missing), and in "installed_at"
    each file's modification time in seconds since 1970 (UTC), the clock the addon's time() uses."""
    addon = Path(addon)
    state, stamps = {}, {}
    try:
        toc_path = addon / "ForeverProtLogger.toc"
        toc = toc_path.read_text(encoding="utf-8-sig")
        match = re.search(r"^## Version:\s*(\S+)", toc, re.M)
        state["version"] = match[1] if match else None
        build = re.search(r"^## X-Build:\s*(\S+)", toc, re.M)
        state["build"] = build[1] if build else None
        stamps["version"] = toc_path.stat().st_mtime
    except OSError:
        state["version"] = state["build"] = None
    for key, name in TABLES:
        try:
            table = (addon / name).read_text(encoding="utf-8")
            match = re.search(r'(?:\bsnapshot_id|\["snapshot_id"\])\s*=\s*(\d+)', table)
            state[key] = int(match[1]) if match else True
            stamps[key] = (addon / name).stat().st_mtime
        except OSError:
            state[key] = None
    state["installed_at"] = stamps
    return state


def loaded_check(name, last, key, installed, loaded_text, installed_text, values=None):
    """(name, result, detail) for one file the session should have loaded: values (loaded, installed) when given, else
    the session's and the installed state's key. A file installed after the session began could not have been loaded
    by it: the client reads the AddOns folder at login and /reload, so that result is "waiting" until the next session
    row."""
    loaded, expected = values or (last.get(key), installed.get(key))
    if loaded == expected:
        return name, "pass", f"loaded {loaded_text}"
    began = last.get("time")
    at = (installed.get("installed_at") or {}).get(key)
    if isinstance(began, (int, float)) and at is not None and at > began:
        return (name, "waiting",
                f"loaded {loaded_text}; {installed_text} was installed after this session began, so the next "
                "/reload or login loads it")
    return name, "fail", f"loaded {loaded_text}, installed {installed_text}"


def addon_label(version, build):
    """How the report names an addon build: its version, and the commit it was installed from when known."""
    return f"{version} build {build}" if build else f"{version}"


def version_loaded(sessions, version):
    """Whether the game has loaded the addon version (any of its builds), for the rule that a change to the addon's
    Lua joins the version on master until that version has been loaded in game (docs/addon-rules.md)."""
    if not version:
        return "The installed addon has no version, so whether it was loaded in game is unknown."
    first = next((s for s in sessions if s.get("version") == version), None)
    if not first:
        return (f"Addon {version} has not been loaded in game yet: a change to the addon's Lua keeps this version "
                "and adds its entries under the version's changelog heading.")
    when = dt.datetime.fromtimestamp(first["time"]) if isinstance(first.get("time"), (int, float)) else None
    # The addon keeps the last 20 session rows (SelfCheck.lua SESSIONS): the first kept may not be the first load.
    return (f"Addon {version} was loaded in game, first recorded" + (f" on {when:%Y-%m-%d %H:%M}" if when else "")
            + (f" (build {first['build']})" if first.get("build") else "")
            + ": the next change to the addon's Lua raises the version.")


def _session_checks(sessions, recorder):
    """Checks over the sessions that ended with a logout: actions the client blocked and Lua errors."""
    ended = [s for s in sessions if s.get("ended")]
    if not ended:
        return [("No action blocked by the client", "no data", "no logout recorded yet")]
    blocked = sum(s.get("blocked") or 0 for s in ended)
    first = next((s["blocked_first"] for s in ended if s.get("blocked_first")), None)
    out = [("No action blocked by the client", "pass" if not blocked else "fail",
            f"{blocked} in {len(ended)} sessions" + (f": {fpl_sv.as_list(first)[0]}" if first else ""))]
    errors = sum(s.get("errors") or 0 for s in ended)
    listed = fpl_sv.as_list(recorder.get("errors"))[-3:]
    detail = f"{errors} in {len(ended)} sessions"
    if errors and listed:
        detail += "; latest: " + "; ".join(f"{e.get('where')}: {str(e.get('msg'))[:120]}" for e in listed)
    out.append(("No Lua error in the addon", "pass" if not errors else "fail", detail))
    return out


def worn_checks(sessions):
    """The check of the worn slot reads behind the gear comparisons (ItemEstimate.lua wornSlot): whether every worn item
    had a readable link. "tooltip only" counts slots that looked empty except in the client's own tooltip."""
    def total(rows, key):
        values = (row.get(key) for row in rows)
        return sum(fpl_sv.saved_num(v) or 0 for v in values if isinstance(v, (int, float, str)))

    reads = [s["worn_reads"] for s in sessions if isinstance(s.get("worn_reads"), dict)]
    kinds = {k: total(reads, k) for k in ("item", "empty", "late", "icon", "tooltip", "hidden", "unparsed", "combat", "recovered")}
    missing = kinds["late"] + kinds["icon"] + kinds["tooltip"] + kinds["hidden"] + kinds["unparsed"]
    longest = max((fpl_sv.saved_num(r.get("wait")) or 0 for r in reads if isinstance(r.get("wait"), (int, float, str))),
                  default=0)
    return [("Worn items readable", "no data" if not kinds["item"] + missing else "fail" if total(reads, "open") else "pass",
             f"{missing:.0f} of {kinds['item'] + kinds['empty'] + missing:.0f} slot reads without a usable link "
             f"({kinds['late']:.0f} item ID only, {kinds['icon']:.0f} icon only, {kinds['tooltip']:.0f} tooltip only, "
             f"{kinds['hidden']:.0f} hidden, {kinds['unparsed']:.0f} unparsed; {kinds['combat']:.0f} in combat), "
             f"{kinds['recovered']:.0f} slots read again after at most {longest:.0f} s, {total(reads, 'open'):.0f} still "
             f"unread at logout; {kinds['empty']:.0f} reads found an empty slot")]


def _pull_checks(pulls):
    """Checks over the newest pulls with a self-check record: panel errors, refresh time, highlighted button."""
    failed = [p for p in pulls if p.get("error")]
    out = [("Panel ran every pull without an error", "pass" if not failed else "fail",
            f"{len(failed)} of {len(pulls)} pulls" + (f": {failed[-1]['error']}" if failed else ""))]
    refreshes = sum(p["check"].get("refreshes") or 0 for p in pulls)
    total = sum(p["check"].get("ms") or 0 for p in pulls)
    longest = max(p["check"].get("max_ms") or 0 for p in pulls)
    mean = total / refreshes if refreshes else 0.0
    out.append(("Panel refresh under one frame", "pass" if longest <= FRAME_MS else "fail",
                f"{refreshes} refreshes in {len(pulls)} pulls, mean {mean:.2f} ms, longest {longest:.2f} ms"))
    checked = sum(p["check"].get("glow_checked") or 0 for p in pulls)
    wrong = sum(p["check"].get("glow_wrong") or 0 for p in pulls)
    example = next((p["check"]["wrong"] for p in reversed(pulls) if p["check"].get("wrong")), None)
    out.append(("Highlight on the right button", "no data" if not checked else "pass" if not wrong else "fail",
                f"{wrong} of {checked} checks wrong" + (f"; latest: {example}" if example else "")))
    return out


def seal_check(pulls):
    """How often the panel named Seal of the Crusader before a dungeon pull and how often you opened with it. "no data"
    until a pull has the record (`opener`, from Rotation*.lua): not every table picks Crusader."""
    told = [p["opener"] for p in pulls if isinstance(p.get("opener"), dict)]
    used = sum(o.get("seal") == "Seal of the Crusader" for o in told)
    return ("Crusader advice before dungeon pulls", "pass" if told else "no data",
            f"shown before {len(told)} of {sum(1 for p in pulls if p.get('instance'))} dungeon pulls, "
            f"{used} opened with it" + (f"; latest: {told[-1].get('advice')}" if told else ""))


def cue_checks(db):
    """Checks over the record of what was on screen in each pull (RotationCues.lua). "no data" until a pull has one."""
    cues = db.get("cues") if isinstance(db.get("cues"), dict) else {}
    dungeon, world = ([r for r in fpl_sv.as_list(cues.get(kind)) if isinstance(r, dict)] for kind in ("dungeon", "world"))
    if not dungeon and not world:
        return [("Shown recommendations recorded", "no data", "no pull recorded yet (0.5.158 on)")]
    out = [("Shown recommendations recorded", "pass", f"{len(dungeon)} dungeon and {len(world)} outdoor pulls")]
    bare = [r for r in dungeon if r.get("seal") == "none"]
    # Times are "from to;from to" in seconds from the start of the pull, so a leading minus means before it.
    told = sum(1 for r in bare if isinstance(r.get("cues"), dict)
               and any(k.startswith("next Seal of ") and str(v).startswith("-") for k, v in r["cues"].items() if isinstance(k, str)))
    out.append(("Seal before dungeon pulls", "pass" if dungeon else "no data",
                f"{len(bare)} of {len(dungeon)} dungeon pulls began without a seal; a seal icon had been up before "
                f"{told} of them"))
    asked = [r["holders"] for r in dungeon if isinstance(r.get("holders"), dict)]
    n = {key: sum(v[key] for v in asked if isinstance(v.get(key), (int, float)))
         for key in ("held", "loose", "party", "both", "none", "hidden")}
    # The status can be plain and still name nobody: a client that says "on you" for every enemy says it for the others too.
    seen = n["held"] + n["loose"]
    out.append(("Enemy's holder readable in dungeons",
                "no data" if not seen + n["hidden"] + n["none"]
                else "pass" if n["loose"] and not n["hidden"] and n["both"] <= seen * .1 else "fail",
                f"{n['held']:.0f} on you, {n['loose']:.0f} not on you, {n['party']:.0f} on a party member only, "
                f"{n['both']:.0f} on both, {n['none']:.0f} unanswered, {n['hidden']:.0f} hidden"))
    return out


def recovery_checks(recorder):
    """Checks over the newest pulls' between-pull records (Recovery.lua): whether the client showed the auras, the mana
    ladder, the moving events and the party's auras out of combat. "no data" until a gap is recorded."""
    recs = [p["recovery"] for p in fpl_sv.as_list(recorder.get("pulls"))[-PULLS:]
            if isinstance(p, dict) and isinstance(p.get("recovery"), dict)]
    if not recs:
        return [("Between-pull records", "no data", "no gap recorded yet (0.5.155 on)")]
    # A damaged or older record must not stop the refresh: a counter that isn't a number counts as zero.
    reads = [r["reads"] for r in recs if isinstance(r.get("reads"), dict)]

    def total(key):
        values = (x.get(key) for x in reads)
        return sum(fpl_sv.saved_num(v) or 0 for v in values if isinstance(v, (int, float, str)))

    closed = sum(1 for r in recs if r.get("why") == "pull")
    out = [("Between-pull records", "pass", f"{len(recs)} gaps, {closed} closed by the next pull")]
    plain, hidden = total("aura_plain"), total("aura_hidden")
    out.append(("Your auras readable between pulls", "pass" if plain and not hidden else "fail" if hidden else "no data",
                f"{plain} plain, {hidden} hidden reads"))
    steps = sum(1 for r in recs if isinstance(r.get("mana"), str) and r["mana"])
    bad, checked, hidden = total("ladder_bad"), total("ladder_checked"), total("ladder_hidden")
    out.append(("Mana ladder between pulls", "fail" if bad or (hidden and not steps) else "pass" if steps else "no data",
                f"{steps} gaps with readings, {checked} full checks, {bad} out of order, {hidden} hidden answers"))
    moves = total("move_events")
    out.append(("Moving events between pulls", "pass" if moves else "no data", f"{moves} events"))
    plain, hidden = total("party_plain"), total("party_hidden")
    out.append(("Party auras readable between pulls", "pass" if plain and not hidden else "fail" if hidden else "no data",
                f"{plain} plain, {hidden} hidden reads"))
    out.append(power_updates_check(recs))
    return out


def power_updates_check(recs):
    """Whether UNIT_POWER_FREQUENT reached the addon while you drank: the record's `ticks` are those updates. A
    drink with none means the client didn't send it out of combat (or sent it under another name), so drink timing
    must come from the ladder alone. Updates are any mana change, not necessarily drink ticks."""
    drinks = updates = 0
    for r in recs:
        auras = r.get("auras") if isinstance(r.get("auras"), str) else ""
        if any(len(f) > 2 and f[0] == "0" and f[2] in ("drink", "both") for f in (a.split(" ") for a in auras.split(";"))):
            drinks += 1
            ticks = r.get("ticks") if isinstance(r.get("ticks"), str) else ""
            updates += len([t for t in ticks.split(" ") if t])
    result = "no data" if not drinks else "pass" if updates else "fail"
    return ("Power updates while drinking", result, f"{updates} updates in {drinks} gaps with a drink of yours")


def checks(db, recorder, installed):
    """[(name, "pass" | "fail" | "no data", detail)] for the newest session and the newest pulls."""
    out = []
    sessions = fpl_sv.as_list((db.get("self_checks") or {}).get("sessions"))
    if not sessions:
        return [("Self-check records", "no data", "no login since the self-check was installed (0.5.112)")]
    last = sessions[-1]
    # A build line in the installed .toc means builds can share a version, so the session must have loaded that build.
    build = installed.get("build")
    loaded = addon_label(last.get("version"), last.get("build") if build else None)
    expected = addon_label(installed.get("version"), build)
    out.append(loaded_check("Installed addon loaded", last, "version", installed, loaded, expected,
                            values=(loaded, expected)))
    for key, name in TABLES:
        loaded, expected = last.get(key), installed.get(key)
        if expected is None and loaded is None:
            continue
        out.append(loaded_check(f"{name} loaded", last, key, installed, f"snapshot {loaded}", f"snapshot {expected}"))
    out.append(("Styled panel attached", "pass" if last.get("view") and not last.get("view_error") else "fail",
                last.get("view_error") or ("attached" if last.get("view") else "not attached")))
    out += _session_checks(sessions, recorder)
    out += worn_checks([s for s in sessions if isinstance(s, dict)])
    out += recovery_checks(recorder)
    out += cue_checks(db)
    pulls = [p for p in fpl_sv.as_list(db.get("pulls"))[-PULLS:] if isinstance(p, dict) and p.get("check")]
    if not pulls:
        out.append(("Panel in pulls", "no data", "no pull since the self-check was installed"))
        return out
    return [*out, *_pull_checks(pulls), seal_check(pulls)]


def report(results, loaded=None):
    lines = ["# In-game self-checks", "", "Written by pipeline/self_checks.py from the addon's own records "
             "(SelfCheck.lua). A fail names what the client did differently from the mock. Waiting means the file "
             "was installed after the game last loaded the addon.", ""]
    if loaded:
        lines += [loaded, ""]
    lines += ["| Check | Result | Detail |", "|---|---|---|"]
    lines += [f"| {name} | {result} | {detail} |" for name, result, detail in results]
    return "\n".join(lines) + "\n"


def refresh(sv, addon, out, recorder=None):
    """Write the report for the save sv and the installed addon folder; returns the results. recorder is the save's
    ForeverProtLoggerDB when the caller has read it already."""
    db, installed = rotation_db(sv), installed_state(addon)
    results = checks(db, recorder if recorder is not None else fpl_sv.load_sv(sv), installed)
    sessions = fpl_sv.as_list((db.get("self_checks") or {}).get("sessions"))
    write_atomic(out, report(results, version_loaded(sessions, installed.get("version"))))
    return results
