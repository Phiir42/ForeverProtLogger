"""Priority searches and comparisons on grouped pulls and described fights."""
from itertools import permutations
import statistics

from pipeline import recordings
from model import priority_trials
from model import pull_sim as ps
from model.pull_sim import CRUSADER, FURY, GROUND, JUDGE, SHIELD, STRIKE, SWIFT


MODELED = (FURY, CRUSADER, ps.WISDOM, STRIKE, SHIELD, GROUND, JUDGE, SWIFT)


def candidates(spells, single=False):
    """(order, keep Holy Shield's mana before Consecration) for every order of Seal of Fury, Holy Strike, Holy Shield
    and Consecration. Judgement and Swift Judgement come first: they are off the global cooldown. Lower
    Consecration ranks follow Consecration where the spellbook has them, and Seal of the Crusader opens against a
    single enemy."""
    core = [n for n in (FURY, STRIKE, SHIELD, GROUND) if n in spells]
    lower = sorted((n for n, sp in spells.items() if sp.family == GROUND and n != GROUND), reverse=True)
    judgements = [n for n in (JUDGE, SWIFT) if n in spells]
    for order in permutations(core):
        for crusader in ((False, True) if single and CRUSADER in spells else (False,)):
            names = ([CRUSADER] if crusader else []) + judgements + list(order)
            for reserve in ((False, True) if SHIELD in spells and GROUND in spells else (False,)):
                yield tuple(names), reserve
                if lower and GROUND in names:
                    at = names.index(GROUND) + 1
                    yield tuple(names[:at] + lower + names[at:]), reserve


def policy_for(order, reserve, spells, floor=0.0):
    """The Priority for an order. floor is mana every cast must leave; reserve adds Holy Shield's cost to what
    Consecration and Exorcism must leave."""
    keep = {n: floor for n in spells} if floor else {}
    if reserve and SHIELD in spells:
        keep.update({n: floor + spells[SHIELD].cost for n, sp in spells.items()
                     if (sp.family or n) in (GROUND, ps.EXORCISM)})
    return ps.Priority(order, reserve=keep)


def order_text(order):
    return " > ".join(n for n in order if n not in (JUDGE, SWIFT))


def score_runs(runs_by_pull, max_health=None):
    """Totals over pulls of the mean threat, damage taken and ending mana, with the threat's and the damage's
    standard errors. With each pull's maximum health (max_health) and tracked health, also the mean over pulls
    of the lowest health as a share of maximum (lowest) and its standard error; otherwise lowest is None."""
    threat = taken = mana = low = 0.0
    var_threat = var_taken = 0.0
    lows, var_low = [], 0.0
    for k, results in enumerate(runs_by_pull):
        t = ps.run_stats([r.threat for r in results])
        d = ps.run_stats([r.taken["melee"] + r.taken["other"] for r in results])
        threat, taken = threat + t["mean"], taken + d["mean"]
        var_threat, var_taken = var_threat + t["se"] ** 2, var_taken + d["se"] ** 2
        mana += sum(r.mana_end for r in results) / len(results)
        low += sum(r.low_mana for r in results) / len(results)
        if max_health and results[0].health_min is not None:
            h = ps.run_stats([max(0.0, r.health_min) / max_health[k] for r in results])
            lows.append(h["mean"])
            var_low += h["se"] ** 2
    lowest = sum(lows) / len(lows) if lows and len(lows) == len(runs_by_pull) else None
    return dict(threat=threat, taken=taken, mana_end=mana, low_mana=low, threat_se=var_threat ** 0.5,
                taken_se=var_taken ** 0.5, lowest=lowest,
                lowest_se=var_low ** 0.5 / len(lows) if lowest is not None else None)


def _seed_totals(pulls):
    """The same seed runs every pull in a group. Sum those dependent trials before computing error."""
    return [sum(r.threat for r in trial) for trial in zip(*pulls, strict=True)]


def threat_change_se(samples, recorded):
    """Paired delta-method standard error of mean candidate threat / mean recorded threat minus one."""
    candidate = _seed_totals(samples)
    if len(candidate) != len(recorded):
        raise ValueError("Candidate and recorded trials must use the same seeds")
    n = len(recorded)
    if n < 2 or not sum(recorded):
        return None
    ratio = sum(candidate) / sum(recorded)
    residuals = [x - ratio * y for x, y in zip(candidate, recorded)]
    return statistics.stdev(residuals) / (n ** 0.5 * statistics.mean(recorded))


def rank(cases, single=False, runs=30, seed=0, first_runs=6, keep=10, floors=None, recorded=None):
    """Simulate every candidate order on the cases [(Setup, Encounter, Start, fixed casts)] and return the rows
    sorted by threat. All candidates first get first_runs runs per case; the `keep` with the most threat and the
    `keep` that take the least damage then get `runs`. Every candidate meets the same dice (run k uses seed + k).
    floors gives, per case, mana that every cast must leave."""
    spells = cases[0][0].spells
    floors = floors or [0.0] * len(cases)

    health = [setup.char["HP"] for setup, _, _, _ in cases]

    def play(keys, n, offset):
        return [priority_trials.trials(case, {(o, r): policy_for(o, r, case[0].spells, floor) for o, r in keys},
                                       n, seed + offset) for case, floor in zip(cases, floors)]

    keys = list(candidates(spells, single))
    initial = play(keys, first_runs, 0)
    tried = [(o, r, score_runs([row[o, r] for row in initial], health)) for o, r in keys]
    by_threat = sorted(tried, key=lambda t: -t[2]["threat"])[:keep]
    by_taken = sorted(tried, key=lambda t: t[2]["taken"])[:keep]
    by_low = sorted(tried, key=lambda t: -(t[2]["lowest"] or 0.0))[:keep]
    chosen = {(o, r) for o, r, _ in by_threat + by_taken + by_low}
    extra = play(chosen, runs - first_runs, first_runs) if runs > first_runs else None
    rows = []
    for order, reserve in sorted(chosen):
        key = order, reserve
        samples = [row[key] + extra[i][key] if extra else row[key][:runs] for i, row in enumerate(initial)]
        rows.append(dict(order=order, reserve=reserve, **score_runs(samples, health)))
        if recorded is not None:
            rows[-1]["threat_change_se"] = threat_change_se(samples, recorded)
    rows.sort(key=lambda r: (-r["threat"], r["order"], r["reserve"]))
    return rows, len(tried)


def pick(rows, ceiling=None, close=0.005, floor=None):
    """The pick among ranked rows. Survival comes first: where the rows carry the lowest health (pulls with
    tracked health), only those whose mean lowest health is within two standard errors of the best row's, and of
    `floor` when given (the recorded casts' lowest health), stay; if none reaches the floor, those within two
    standard errors of the best. Damage taken then decides survival among them: of those that take no more
    damage than `ceiling` (two standard errors of slack), the ones within `close` of the most threat tie, and the
    tie goes to the least damage taken. Without a ceiling the limit is 2% above the least damage any remaining
    row takes. If no row is under the ceiling, the one that takes the least damage. Chris's order, 14 December
    2026: lowest health with the healer modeled first, damage taken (the healer's mana) next, then threat, then
    damage."""
    if rows and all(r.get("lowest") is not None for r in rows):
        best = max(rows, key=lambda r: r["lowest"])

        def near(r, level):
            return r["lowest"] >= level - 2 * (r["lowest_se"] ** 2 + best["lowest_se"] ** 2) ** 0.5
        safe = [r for r in rows if near(r, best["lowest"]) and (floor is None or near(r, floor))]
        rows = safe or [r for r in rows if near(r, best["lowest"])]
    if ceiling is None:
        ceiling = min(r["taken"] for r in rows) * 1.02
    allowed = [r for r in rows if r["taken"] <= ceiling + 2 * r["taken_se"]]
    if not allowed:
        return min(rows, key=lambda r: (r["taken"], r["order"], r["reserve"]))
    top = max(r["threat"] for r in allowed)
    return min((r for r in allowed if r["threat"] >= top * (1 - close)),
               key=lambda r: (r["taken"], -r["threat"], r["order"], r["reserve"]))


def group_advice(matched, prepared, runs=30, seed=0):
    """(zone, {group: profile}) for prepared_pulls()' pulls: each encounter group's recorded pulls played with
    every priority order, and the pick."""
    by_pair = {(row["saved"]["log"], row["saved"]["index"]): row for row in prepared}
    zone, groups = recordings.encounter_groups(matched)
    profiles = {}
    for name, group in groups:
        rows = [by_pair[s["log"], s["index"]] for s, _ in group]
        rows = [r for r in rows if "skipped" not in r]
        if not rows:
            continue
        cases, recorded = [], []
        for r in rows:
            cases.append((r["setup"], r["encounter"], r["start"], fixed_casts(r)))
            recorded.append(ps.simulate(r["setup"], r["encounter"], r["start"], casts=r["casts"], runs=runs,
                                        seed=seed))
        actual = score_runs(recorded, [setup.char["HP"] for setup, _, _, _ in cases])
        single = all(len(enc.mobs) == 1 for _, enc, _, _ in cases)
        totals = _seed_totals(recorded)
        ranked, tested = rank(cases, single=single, runs=runs, seed=seed, recorded=totals)
        best = pick(ranked, ceiling=actual["taken"], floor=actual["lowest"])
        # The same search where every cast must leave the mana your recorded casts ended the pull with
        floors = [sum(r.mana_end for r in results) / len(results) for results in recorded]
        matched_rows, _ = rank(cases, single=single, runs=runs, seed=seed, floors=floors, recorded=totals)
        profiles[name] = dict(priority=list(best["order"]), reserve=best["reserve"], best=best, recorded=actual,
                              ranked=ranked, tested=tested, pulls=[r["saved"]["index"] for r in rows],
                              floors={(r["saved"]["log"], r["saved"]["index"]): f for r, f in zip(rows, floors)},
                              mana_matched=pick(matched_rows, ceiling=actual["taken"], floor=actual["lowest"]),
                              seconds=sum(r["trace"]["length"] for r in rows))
    return zone, profiles


def fixed_casts(row):
    """A prepared pull's casts outside the rotation, which keep their recorded times whatever the order."""
    spells = row["setup"].spells
    return [c for c in row["casts"] if c[1] not in MODELED and (spells[c[1]].family or c[1]) != GROUND]


def _against(value, base):
    """value against base as a signed percent, or "-" for a base of 0 (a group whose recorded casts took no
    damage in the simulation)."""
    return f"{value / base - 1:+.1%}" if base else "-"


def _taken_text(row, actual):
    if actual["taken"]:
        return f"damage taken {_against(row['taken'], actual['taken'])}"
    return f"damage taken {row['taken']:.0f} against 0 recorded"


def _row_cells(r, base, seconds):
    return (f"{r['threat'] / seconds:.1f} | {_against(r['threat'], base['threat'])} | {r['taken'] / seconds:.1f} | "
            f"{_against(r['taken'], base['taken'])} | {r['mana_end']:.0f} | {r['low_mana'] / seconds:.0%}")


def advice_lines(result):
    values = "ability_formulas.py" if result["formulas"] else "the export's log values"
    lines = [f"# Priority orders from the pull simulator: {result['zone']}", "",
             f"Snapshot #{result['snapshot']}, level {result['level']:g}. Each recorded pull is played "
             f"{result['runs']} "
             f"times per order with the enemies, their swings, your movement and your mana as recorded; only your "
             f"casts change. Ability damage from {values}. Judgement and Swift Judgement are cast between global "
             "cooldowns whenever they are ready. The pick keeps your lowest health within two standard errors of the "
             "best order's and of your recorded casts' (survival first), takes no more damage than your recorded "
             "casts do in the same simulation; among such orders, those within 0.5% of the most modeled threat tie "
             "and the tie goes to the least damage taken. A simulated order casts in the instant an "
             "ability is ready and spends "
             "mana down to nothing, so read its gain over your casts as an upper limit. The mana-matched line is "
             "the same search where every cast must leave the mana your recorded casts ended that pull with.", "",
             "The +/- figure is one standard error of the relative threat change, pairing the two orders "
             "by simulation seed across all pulls in the group. It measures random simulation variation only. "
             "It excludes model error, variation between runs of the dungeon and uncertainty from "
             "selecting the order.", ""]
    for name, p in result["profiles"].items():
        lines += profile_lines(name, p)
    return lines


def profile_lines(name, p, heading="##"):
    """One encounter group of group_advice(): the pick, the table of orders and the mana-matched pick."""
    best, actual, seconds = p["best"], p["recorded"], p["seconds"]

    def threat_text(row):
        if not actual["threat"]:
            return f"threat {row['threat']:.0f} against 0 recorded"
        se = row.get("threat_change_se")
        error = f" (+/- {se:.1%})" if se is not None else ""
        return f"threat {_against(row['threat'], actual['threat'])}{error}"

    count = f"{len(p['pulls'])} pull" + ("" if len(p["pulls"]) == 1 else "s")
    health = actual.get("lowest") is not None

    def cells(r):
        return _row_cells(r, actual, seconds) + (f" | {r['lowest']:.0%}" if health else "")
    lines = [f"{heading} {name} ({count}, {seconds:.0f} s)", "",
             f"Pick: **{order_text(best['order'])}**"
             + (", keeping Holy Shield's mana before Consecration." if best["reserve"] else "."),
             f"Against your recorded casts: {threat_text(best)}, {_taken_text(best, actual)}, "
             + (f"lowest health {best['lowest']:.0%} ({actual['lowest']:.0%} recorded), " if health else "")
             + f"{best['mana_end'] / len(p['pulls']):.0f} mana left per pull "
             f"({actual['mana_end'] / len(p['pulls']):.0f} recorded).", "",
             "| Order | Threat per second | vs recorded | Damage taken per second | vs recorded | "
             "Mana left, all pulls | Time below cheapest paid GCD spell cost |"
             + (" Lowest health |" if health else ""),
             "|---|---:|---:|---:|---:|---:|---:|" + ("---:|" if health else ""),
             f"| Your recorded casts | {cells(actual)} |"]
    for r in p["ranked"][:6]:
        mark = " (pick)" if r is best else ""
        keep = ", Holy Shield mana kept" if r["reserve"] else ""
        lines.append(f"| {order_text(r['order'])}{keep}{mark} | {cells(r)} |")
    if best not in p["ranked"][:6]:
        keep = ", Holy Shield mana kept" if best["reserve"] else ""
        lines.append(f"| {order_text(best['order'])}{keep} (pick) | {cells(best)} |")
    m = p["mana_matched"]
    lines += ["", f"Mana-matched: {order_text(m['order'])}"
              + (", Holy Shield mana kept" if m["reserve"] else "")
              + f": {threat_text(m)}, {_taken_text(m, actual)}, "
              f"{m['mana_end'] / len(p['pulls']):.0f} mana left per pull.",
              f"{p['tested']} orders tested."
              + (" Lowest health is the mean over pulls of each pull's lowest, as a share of maximum, with the "
                 "group's healer modeled on pulls where a party member healed you." if health else ""), ""]
    return lines


def description_lines(result):
    f = result["fight"]
    values = "ability_formulas.py" if result["formulas"] else "the export's log values"
    lines = [f"# Simulated pulls, level {result['level']:g} against level {f['MOB_LVL']:g} enemies", "",
             f"Snapshot #{result['snapshot']}. Enemies: armor {f['MOB_ARMOR']:.0f}, swings of {f['MOB_RAW_HIT']:g} "
             f"every {f['MOB_SPEED']:g} s each. Pull length {result['length']:g} s, starting mana "
             f"{result['start_mana']:.0%}, {result['runs']} runs per order. Ability damage from {values}. The "
             "enemies die one after another over the second half of the pull. The pick is the order with the most "
             "threat among those within 2% of the least damage taken.", ""]
    if result["level"] != result["export_level"]:
        lines += [f"The export's character is level {result['export_level']:g}. Ranks, their costs and the abilities "
                  f"learned follow level {result['level']:g}; every other stat is the export's unless set.", ""]
    seconds = result["length"]
    for mobs, size in result["sizes"].items():
        best = size["best"]
        lines += [f"## {mobs} {'enemy' if mobs == 1 else 'enemies'}", "",
                  f"Pick: **{order_text(best['order'])}**"
                  + (", keeping Holy Shield's mana before Consecration." if best["reserve"] else "."), "",
                  "| Order | Threat per second | vs pick | Damage taken per second | vs pick | Mana left | "
                  "Time out of mana |", "|---|---:|---:|---:|---:|---:|---:|"]
        shown = size["ranked"][:6] + ([best] if best not in size["ranked"][:6] else [])
        for r in shown:
            keep = ", Holy Shield mana kept" if r["reserve"] else ""
            lines.append(f"| {order_text(r['order'])}{keep}{' (pick)' if r is best else ''} | "
                         f"{_row_cells(r, best, seconds)} |")
        lines += ["", f"{size['tested']} orders tested. One standard error of the pick's threat: "
                  f"{best['threat_se'] / best['threat']:.1%}.", ""]
    return lines
