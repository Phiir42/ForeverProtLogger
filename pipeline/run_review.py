"""The short review of a dungeon run that the addon shows in game: where your health got lowest and what was going
on then, the share of the enemy swings at you that came while Holy Shield was up, your mana over the run, and the
pull sizes on which the advice did better than your casts, with the casts that differed and what the difference was
worth in the replay.

run_predictions.report_run builds it from the run's holdout row (holdout_trials.run_rows), whose pulls carry the
log's values, the replay with your casts and with the advice (each with mean casts per pull) and `play`, the facts
read from the log by pull_play. It writes RunReviewData.lua (the global FPLRunReview) into inputs/, where
tools/deploy.ps1 finds it, and installs it beside the game's save; RunReview.lua in the addon shows it once after
the next /reload or login, and `/fpl review` shows it again. The page draws `series`, `shield`, `mana` and `steps`;
`lines` and `tips` say the same in sentences, for the after-run report and for a page without the newer fields.
"""
from collections import Counter
import datetime as dt
from pathlib import Path
import statistics

from pipeline import advice_trials
from pipeline import pull_bands
from pipeline.generated import table_file, write_atomic

FILE = "RunReviewData.lua"
SHIELD = "Holy Shield"
LOW_MANA = 0.3          # a pull opened below this share of maximum mana is counted; RotationAdvice.lua's SAVE line
                        # is 0.8, and 0.3 is where the 1,236 replays of advice_vs_play drank (a judgement)
MIN_CAST_GAP = 0.5      # casts per pull; smaller differences between the advice and your casts are not named
MAX_TIPS = 3            # ROADMAP.md milestone 1: the three largest differences
DIED = 0.005            # a lowest health share at or under this is a death (the log's last reading can be 1 HP)


# ----- facts read from one recorded pull -----

def pull_play(trace, healer_attacked=None):
    """{swings, shield_swings, mana_start, mana_end, mana_max, healer_attacked} of one recorded pull
    (rotation_observations trace): the enemy melee swings at you, those that came while Holy Shield was on you, your
    mana at the first and last readings of the pull, and whether enemies dealt the healer at least
    healer_observations.HEALER_ATTACKED of your maximum health (the encounter's healer_attacked). Values the trace
    lacks are None."""
    length = trace.get("length")
    up = any(a.get("name") == SHIELD for a in trace.get("carry_in", {}).get("auras", ()))
    changes = sorted((a["t"], a.get("event")) for a in trace.get("aura_events", ()) if a.get("name") == SHIELD)
    swings = sorted(s["t"] for s in trace.get("incoming", ()) if length is None or s["t"] <= length)
    met, i = 0, 0
    for t in swings:
        while i < len(changes) and changes[i][0] <= t:
            up = changes[i][1] != "removed"
            i += 1
        met += up
    readings = [r for r in trace.get("mana_readings", ())
                if r.get("mana") is not None and r.get("mana_max") and (length is None or r["t"] <= length)]
    readings.sort(key=lambda r: r["t"])
    return dict(swings=len(swings), shield_swings=met,
                mana_start=readings[0]["mana"] if readings else None,
                mana_end=readings[-1]["mana"] if readings else None,
                mana_max=readings[-1]["mana_max"] if readings else None, healer_attacked=healer_attacked)


def casts_per_pull(results):
    """{spell: mean casts per simulated run}."""
    counts = Counter(name for r in results for _, name in r.casts)
    return {name: round(c / len(results), 2) for name, c in sorted(counts.items())} if results else {}


# ----- the review -----

def _pct(share):
    return f"{round(100 * share)}%"


def _attackers(n):
    return "1 attacker" if n == 1 else f"{n} attackers"


def _share(pulls, key):
    swings = sum(p["play"]["swings"] for p in pulls if p.get("play"))
    met = sum(p["play"][key] for p in pulls if p.get("play"))
    return met / swings if swings else None


def _what(pull):
    return "a boss" if pull.get("band") == "Single boss" else _attackers(pull.get("mobs") or 0)


def _causes(pull):
    """What the log says about a pull's danger, as clauses: the healer attacked, Holy Shield's share, a low start."""
    why = []
    play = pull.get("play") or {}
    if play.get("healer_attacked"):
        why.append("enemies attacked your healer")
    if play.get("swings"):
        why.append(f"Holy Shield was up for {_pct(play['shield_swings'] / play['swings'])} of the swings at you")
    if play.get("mana_start") is not None and play.get("mana_max") and play["mana_start"] < LOW_MANA * play["mana_max"]:
        why.append(f"you opened it at {_pct(play['mana_start'] / play['mana_max'])} mana")
    return why


def lowest_line(pulls):
    """The sentence on the pull where your health was lowest, or on the deaths."""
    read = [(i, p) for i, p in enumerate(pulls, 1) if p["log_values"].get("lowest") is not None]
    if not read:
        return None
    deaths = [i for i, p in read if p["log_values"]["lowest"] <= DIED]
    i, p = min(read, key=lambda ip: ip[1]["log_values"]["lowest"])
    low = p["log_values"]["lowest"]
    if deaths:
        text = (f"You died on pull {', '.join(map(str, deaths))} of {len(pulls)}"
                if len(deaths) > 1 else f"You died on pull {deaths[0]} of {len(pulls)} ({_what(p)})")
    else:
        text = f"Lowest health {_pct(low)} on pull {i} of {len(pulls)} ({_what(p)})"
    why = _causes(p)
    return text + (": " + ", ".join(why) if why else "") + "."


def series(pulls):
    """One entry per pull for the page's bars: what it was, your lowest health in percent when the log has it, whether
    you died, and what the log says about its danger."""
    out = []
    for p in pulls:
        entry = dict(what=_what(p))
        low = p["log_values"].get("lowest")
        if low is not None:
            entry["low"] = round(100 * low)
            if low <= DIED:
                entry["died"] = True
        why = ", ".join(_causes(p))
        if why:
            entry["why"] = why[0].upper() + why[1:] + "."
        out.append(entry)
    return out


def mana_after(pulls):
    """The median share of your mana left at the end of a pull, or None."""
    left = [p["play"]["mana_end"] / p["play"]["mana_max"] for p in pulls
            if p.get("play") and p["play"].get("mana_max") and p["play"].get("mana_end") is not None]
    return round(statistics.median(left), 3) if left else None


def minutes(pulls):
    """Minutes from the first pull's start to the last pull's end, or None."""
    times = [(dt.datetime.fromisoformat(p["start"]), p.get("seconds") or 0) for p in pulls if p.get("start")]
    if not times:
        return None
    end = max(start + dt.timedelta(seconds=length) for start, length in times)
    return round((end - min(start for start, _ in times)).total_seconds() / 60)


def shield_line(pulls):
    share = _share(pulls, "shield_swings")
    if share is None:
        return None
    packs = [p for p in pulls if p.get("band") == "5+ attackers"]
    pack = _share(packs, "shield_swings") if packs else None
    return (f"Holy Shield was up for {_pct(share)} of the enemy swings at you"
            + (f" ({_pct(pack)} on pulls of 5 or more)" if pack is not None and len(packs) < len(pulls) else "") + ".")


def mana_line(pulls):
    plays = [p["play"] for p in pulls if p.get("play") and p["play"].get("mana_max")]
    if not plays:
        return None
    first, last = plays[0], plays[-1]
    low = [pl for pl in plays if pl["mana_start"] < LOW_MANA * pl["mana_max"]]
    text = (f"Mana {_pct(first['mana_start'] / first['mana_max'])} at the first pull, "
            f"{_pct(last['mana_end'] / last['mana_max'])} after the last")
    if low:
        text += f"; {len(low)} of {len(plays)} pulls opened under {_pct(LOW_MANA)}"
    return text + "."


def _verdict(recorded, advice):
    """(measure, gain) that decides whether the advice did better on a band, by the owner's objective order with
    advice_trials.TOLERANCE, or None. gain is in points of health for lowest, else a share of your value."""
    for key in ("lowest", "taken", "threat"):
        r, a = recorded.get(key), advice.get(key)
        if r is None or a is None:
            continue
        gain = a - r if key == "lowest" else (a - r) / max(abs(r), 1.0)
        if key == "taken":
            gain = -gain
        if abs(gain) >= advice_trials.TOLERANCE[key]:
            return (key, gain) if gain > 0 else None
    return None


def _mean(pulls, way, key):
    values = [p[way][key] for p in pulls if p.get(way) and p[way].get(key) is not None]
    return sum(values) / len(values) if values else None


def _cast_gaps(pulls):
    """[(spell, advice minus your casts per pull)] by size of the difference, at least MIN_CAST_GAP."""
    have = [p for p in pulls if "casts" in (p.get("recorded") or {}) and "casts" in (p.get("advice") or {})]
    if not have:
        return []
    names = {n for p in have for way in ("recorded", "advice") for n in p[way]["casts"]}
    gaps = [(n, sum(p["advice"]["casts"].get(n, 0) - p["recorded"]["casts"].get(n, 0) for p in have) / len(have))
            for n in names]
    return sorted((g for g in gaps if abs(g[1]) >= MIN_CAST_GAP), key=lambda g: (-abs(g[1]), g[0]))


def _effects(recorded, advice):
    """The replay's differences, advice minus your casts, that round to something: lowest health in points, damage
    taken and threat in percent."""
    out = []
    for key in ("lowest", "taken", "threat"):
        r, a = recorded[key], advice[key]
        if r is None or a is None:
            continue
        if key == "lowest" and round(100 * (a - r)):
            out.append(f"lowest health {round(100 * (a - r)):+d} pts")
        elif key != "lowest" and r and round(100 * (a / r - 1)):
            out.append(f"{'damage taken' if key == 'taken' else 'threat'} {a / r - 1:+.0%}")
    return out


def moves(pulls):
    """Up to MAX_TIPS changes, one per pull size where the replay with the advice did better than your casts, lowest
    health gains first, then damage taken, then threat: {where, casts, effects}."""
    found = []
    for band in pull_bands.BANDS:
        group = [p for p in pulls if p.get("band") == band and p.get("recorded") and p.get("advice")]
        if not group:
            continue
        recorded = {k: _mean(group, "recorded", k) for k in ("lowest", "taken", "threat")}
        advice = {k: _mean(group, "advice", k) for k in ("lowest", "taken", "threat")}
        decided = _verdict(recorded, advice)
        if not decided:
            continue
        name = "boss pulls" if band == "Single boss" else f"{band[:-1]} pulls" if band.endswith("attackers") \
            else "single enemies"
        order = (("lowest", "taken", "threat").index(decided[0]), -decided[1], band)
        found.append((order, dict(where=f"{name} ({len(group)})", casts=_cast_gaps(group)[:2],
                                  effects=_effects(recorded, advice))))
    return [move for _, move in sorted(found, key=lambda f: f[0])[:MAX_TIPS]]


def _casts(gaps):
    return " and ".join(f"{n} {abs(g):.1f} {'more' if g > 0 else 'fewer'}" for n, g in gaps)


def tip(move):
    """The sentence of one change."""
    do = f"cast {_casts(move['casts'])} per pull" if move["casts"] else "follow the panel's order"
    effects = ": in the replay, " + ", ".join(move["effects"]) if move["effects"] else ""
    return f"On {move['where']}, {do}{effects}."


def tips(pulls):
    return [tip(move) for move in moves(pulls)]


def step(move):
    """One change in the parts the page shows: the spell for its icon, a heading, where it applies and the replay's
    result."""
    where = move["where"][0].upper() + move["where"][1:]
    if not move["casts"]:
        out = dict(title="Follow the panel's order", where=where)
    else:
        spell, gap = move["casts"][0]
        out = dict(spell=spell, title=f"Cast {spell} {'more' if gap > 0 else 'less'} often", where=where)
    out["text"] = " ".join(([f"Per pull: {_casts(move['casts'])}."] if move["casts"] else [])
                           + (["In the replay: " + ", ".join(move["effects"]) + "."] if move["effects"] else []))
    return out


# ----- the review table -----

def review(row):
    """The review table of one run's holdout row."""
    pulls = sorted(row["pulls"], key=lambda p: p.get("start") or "")
    first = min((p["start"] for p in pulls if p.get("start")), default=row["session"])
    when = dt.datetime.fromisoformat(first)
    lines = [line for line in (lowest_line(pulls), shield_line(pulls), mana_line(pulls)) if line]
    deaths = sum(1 for p in pulls if p["log_values"].get("lowest") is not None and p["log_values"]["lowest"] <= DIED)
    changes = moves(pulls)
    found = [tip(move) for move in changes]
    if not found and any(p.get("advice") for p in pulls):
        found = ["Your casts did as well as the advice in the replay on every pull size."]
    table = dict(id=f"{row['session']} {row['zone']}", zone=row["zone"],
                 date=f"{when.day} {when:%B}", level=row["level"], pulls=len(pulls), deaths=deaths,
                 lines=lines, tips=found, series=series(pulls), steps=[step(move) for move in changes])
    # Shares and minutes the log can't give stay out, and the page leaves their block out.
    share = _share(pulls, "shield_swings")
    extra = dict(minutes=minutes(pulls), shield=None if share is None else round(share, 3), mana=mana_after(pulls))
    table.update((key, value) for key, value in extra.items() if value is not None)
    return table


def markdown(table):
    """The review as it reads in game, for the after-run report."""
    deaths = f", {table['deaths']} {'death' if table['deaths'] == 1 else 'deaths'}" if table["deaths"] else ""
    head = f"{table['zone']}, {table['date']}: {table['pulls']} pulls, level {table['level']}{deaths}."
    out = ["## In game", "", head, ""]
    out += [f"- {line}" for line in table["lines"]]
    if table["tips"]:
        out += ["", "Next time:", ""] + [f"- {t}" for t in table["tips"]]
    return out + [""]


def write(table, inputs: Path):
    """Write RunReviewData.lua into inputs/ (tools/deploy.ps1's source). Returns its path."""
    path = inputs / FILE
    write_atomic(path, table_file("FPLRunReview", "pipeline/run_review.py", table))
    return path
