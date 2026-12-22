"""Replay a single disagreement without changing the others in the same pattern."""
from pipeline import play_disagreements as pd
from pipeline import run_mana as rm
from tools import adaptive_disagreements as ad


def match(instances, choice, second):
    # The saved disagreement format rounds seconds to two decimals. Collisions are ambiguous.
    found = [i for i in instances if (i.yours, i.advice, round(i.t, 2)) == (choice["yours"], choice["advice"], second)]
    return found[0] if len(found) == 1 else None


def impacts(played, control, cases, start):
    """Show the selected pull even on a tie. A later row needs a changed opening or measured outcome."""
    rows = []
    for i in sorted({start, *rm.touched(played, control)}):
        a, b = [r[i] for r in played], [r[i] for r in control]
        diffs = ad.changes([p.measures for p in a], [p.measures for p in b])
        result = ad.estimate(diffs)
        for field in ("open", "mana_end"):
            left = [dict(value=p.open if field == "open" else p.measures[field]) for p in a]
            right = [dict(value=p.open if field == "open" else p.measures[field]) for p in b]
            change, noise = rm.paired(left, right, "value")
            result["effect"][field], result["noise"][field] = change, noise
        rows.append(dict(index=cases[i].index, **result))
    return rows


def single_casts(case, orders, reaction, pull):
    tm = pd.timing(case)
    queries = pd.shadow_queries(case, pd.advice_policy(orders, case), tm, reaction)
    instances = pd.cast_disagreements(case, queries, tm) + pd.idle_disagreements(case, queries, tm, reaction)
    for moment in pull["moments"]:
        inst = match(instances, pull["choices"][moment["choice"]], moment["t"])
        if inst is not None:
            casts, used = pd.apply_counted(case.casts, [inst], tm, case.encounter.max_seconds)
            if used:
                yield moment, casts


def branch(data, number, runs):
    from pipeline import run_predictions
    pulls = data["pulls"]
    selected = [i for i, p in enumerate(pulls) if p["index"] == number]
    if len(selected) != 1 or not pulls[selected[0]]["moments"]:
        raise ValueError("Choose one log pull number with recorded decisions.")
    i = selected[0]
    pairs, orders, between = ad.load_cases(data["session"], data["zone"], run_predictions.WORK, runs)
    cases = [case for case, _ in pairs]
    if [case.when for case in cases] != [p["start"] for p in pulls]:
        raise ValueError("The available log and report cover different pulls.")
    edits = list(single_casts(cases[i], orders, pd.run_reaction(cases), pulls[i]))
    if not edits:
        raise ValueError("No decision in that pull matched the current advice and cast times.")
    chain = rm.Chain(cases, rm.links(cases, between))
    base = ad.replay(chain, orders)
    for moment, casts in edits:
        alt = ad.replay(chain, orders, {i: casts}, base)
        moment["branch"] = impacts(alt.rows, base.rows, cases, i)
    data.update(branchPull=number, branchTrials=chain.trials)
