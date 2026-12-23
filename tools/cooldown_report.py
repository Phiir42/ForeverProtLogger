"""The Markdown report of cooldown_planner.py."""
from collections import Counter

from pipeline import run_trials
from pipeline.cooldown_runs import BANDS
from tools import cooldown_spends as cs, cooldown_visits as cv

# What each way does. The report lists the ways in this order.
WAYS = {
    "habit": "how you play now",
    "never": "not used",
    "bosses only": "at its cue on boss pulls, or on cooldown there when it has no cue",
    "cue": "the installed emergency cue on every pull. Blessing of Protection has none in game and uses the 15% limit of "
           "`whole_runs.py`",
    "on cooldown": "as soon as it is ready and not mostly wasted",
    "now against later": "when a use now is worth at least the best one expected within the next recharge",
    "fitted": "at the limits that earned the most on earlier visits, by the number of attackers",
    "fitted, boss known": "the same with separate limits for boss pulls",
    "route known": "one limit per pull, planned on this visit with other dice",
    "hindsight": "the best uses of each trial, dice included",
}
KITS = {
    "habit": "how you play now",
    "nothing": "no long cooldown at all",
    "every cue": "every installed emergency cue on every pull, without the cloud",
    "all fitted": "every cooldown at its fitted limits",
    "fitted, no immunity": "the same without Divine Shield, Divine Protection and Blessing of Protection, which turn the "
                           "enemies on the group",
    "all fitted, boss known": "every cooldown at its fitted limits, with separate limits for boss pulls",
}


# How the bands of a rule are named in one cell, in the order of its limits.
SHORT = {cs.PACKS: "1 / 2-4 / 5+ attackers", ("any pull",): "any pull", ("boss", "trash"): "boss / trash"}
BOSSES = "boss / trash up to 4 / trash 5+"


def limits_text(limits, signal):
    """A rule's limits in one cell, one part for each band, or one for all when they agree."""
    def part(level):
        if level is None:
            return "never"
        if signal == "attackers":
            return f"from {level} attackers" if level > 1 else "at once"
        return "at once" if level >= 1 else f"{level:.0%}"
    parts = [part(level) for level in limits]
    return parts[0] if len(set(parts)) == 1 else " / ".join(parts)


def number(value, places=2):
    return f"{value:+,.{places}f}" if places else f"{value:+,.0f}"


def change(pair, places=2, scale=1.0):
    """A mean change with two standard errors, which one visit lacks."""
    mean, error = pair
    if not mean and not error:
        return "0"
    text = number(mean * scale, places)
    return text if error is None else f"{text} ± {2 * error * abs(scale):,.{places}f}"


def verdict(row, way):
    """What run_trials.verdict found, and whether survival or threat decided it."""
    cost, error = row["change"]["survival"]
    if way == "habit" or error is None:
        return "-"
    if not (row["better"] or row["worse"]):
        return "no difference beyond the error"
    if abs(cost) > 2 * error:
        return "better survival" if row["better"] else "worse survival"
    return f"survival tied, {'more' if row['better'] else 'less'} threat"


def captured(ways, way):
    """The share this way saves of what hindsight saves over not using the cooldown. None where hindsight saves
    nothing, and for the kits."""
    best = ways.get("hindsight", {}).get("saved") or 0.0
    if best <= 0 or ways[way]["visits"] != ways["hindsight"]["visits"]:
        return None
    return ways[way]["saved"] / best


def _share(value, places=0):
    # Rounded first, and 0.0 added, so that a small negative share does not print as -0%.
    return "-" if value is None else f"{round(100 * value, places) + 0.0:.{places}f}%"


def _table(head, rows):
    yield "| " + " | ".join(head) + " |"
    yield "|---|" + "---:|" * (len(head) - 1)
    for row in rows:
        yield "| " + " | ".join(row) + " |"
    yield ""


def _uses(row, name=None, on=None):
    """Mean uses per visit of one cooldown, or of all for None, on one kind of pull or all."""
    return sum(n for used, band, n in row["uses"] if name in (None, used) and on in (None, band)) / row["visits"]


def _ways_table(ways, labels, name=None):
    head = ["Way", "Survival cost saved", *(["Of hindsight"] if name else []), "Lowest health", "Deaths", "Threat",
            "Damage", "Uses", "More uses", "On bosses", "Against the habit"]
    rows = []
    for way in labels:
        if way not in ways:
            continue
        row = ways[way]
        by = row["change"]
        share = captured(ways, way)
        rows.append([way, change(by["survival"], scale=-1), *([_share(share)] if name else []),
                     change(by["lowest"], 2, 100), change(by["deaths"]), change(by["threat"], 0), change(by["dealt"], 0),
                     f"{_uses(row, name):.1f}", change(by["uses"], 1), f"{_uses(row, name, 'boss'):.1f}",
                     verdict(row, way)])
    return _table(head, rows)


def _by_kind(ways, labels, kinds, name):
    """Uses per pull by the bands of item_effects.USE_POLICY."""
    head = ["Uses per pull", *(f"{b} ({kinds.get(b, 0)} pulls)" for b in BANDS)]
    rows = []
    for way in labels:
        if way in ways:
            row = ways[way]
            uses = Counter()
            for used, band, n in row["uses"]:
                uses[band] += n * (used == name)
            rows.append([way, *(f"{uses[b] / kinds[b]:.3f}" if kinds.get(b) else "-" for b in BANDS)])
    return _table(head, rows)


def spend_text(limits, signal):
    """When a rule with a limit for each band of attackers spends, in words."""
    if signal == "attackers":
        limit, = limits
        return "never" if limit is None else f"when {limit} or more enemies attack you"
    if len(set(limits)) == 1:
        limit = limits[0]
        return ("never" if limit is None else "as soon as it is ready" if limit >= 1 else
                f"when your {signal} is under {limit:.0%}")
    parts = ("not at all" if limit is None else "at once" if limit >= 1 else f"under {limit:.0%}" for limit in limits)
    return f"by your {signal}, " + ", ".join(
        f"{part} with {band}" for part, band in zip(parts, ("one attacker", "2-4", "5 or more"), strict=True))


def advice(name, found):
    """One cooldown in plain words. The rule fitted on earlier visits decides. The best of the other ways on the same
    visits looks better than it is, so a way that beat the habit is only named."""
    ways = found["ways"]
    row = ways["fitted"]
    saved = f"{change(row['change']['survival'], scale=-1)} pools a visit"
    threat = f"threat {change(row['change']['threat'], 0)}"
    found_out = {"better survival": "saved survival cost", "worse survival": "cost survival",
                 "survival tied, more threat": "was as safe as the habit and made more threat",
                 "survival tied, less threat": "was as safe as the habit and lost threat"}.get(
                     verdict(row, "fitted"), "changed nothing beyond the error")
    if row["better"]:
        how = spend_text(found["next"]["fitted"]["limits"], found["signal"])
        return f"{name}: spend it {how}. The fitted rule {found_out} ({saved}, {threat})."
    text = f"{name}: keep the habit. The fitted rule {found_out} ({saved}, {threat})."
    others = [way for way in WAYS if way not in ("habit", "never", "fitted", "route known", "hindsight")
              and way in ways and ways[way]["better"]]
    if others:
        named = ", ".join(f'"{way}"' for way in others)
        text += f" On the same visits {named} beat the habit, but picked afterwards, so test that on new visits first."
    return text


def _answer(doc):
    yield "## Answer"
    yield ""
    yield ("The fitted rule of each cooldown against the habit, per visit. It reads only what the addon can turn into a cue "
           "in combat. A limit of 70% means to spend while the share it reads is under 70%. Three limits are for 1 / 2-4 / "
           "5+ attackers. Cost is the saving as a share of the habit's survival cost. Of hindsight is the share of what "
           "the best uses in hindsight save over not using the cooldown. That column and the uses go from the habit's to "
           "the rule's.")
    yield ""
    rows = []
    for name, found in doc["cooldowns"].items():
        ways = found["ways"]
        if "fitted" not in ways:
            continue
        row, share = ways["fitted"], captured(ways, "fitted")
        saved = -row["change"]["survival"][0]
        cost = sum(v["survival"] for v in ways["habit"]["by_visit"] if v) / ways["habit"]["visits"]
        rule = (found["next"].get("fitted") or {})
        rows.append([name, found["signal"], limits_text(rule["limits"], found["signal"]) if rule else "-",
                     change(row["change"]["survival"], scale=-1), _share(saved / cost if cost else None, 1),
                     f"{_share(captured(ways, 'habit'))} to {_share(share)}", change(row["change"]["threat"], 0),
                     f"{_uses(ways['habit'], name):.1f} to {_uses(row, name):.1f}", verdict(row, "fitted")])
    if not rows:
        yield "No scored visit has an earlier visit to learn from, so there is no fitted rule."
        yield ""
        return
    if len(doc["visits"]) > 1:
        yield from (f"- {advice(name, found)}" for name, found in doc["cooldowns"].items() if "fitted" in found["ways"])
        yield ""
    yield from _table(["Cooldown", "Reads", "Limits for the next visit", "Survival cost saved", "Cost", "Of hindsight",
                       "Threat", "Uses", "Fitted rule against the habit"], rows)


def _sample(doc, kinds):
    pulls = sum(v["pulls"] for v in doc["visits"])
    n = len(doc["visits"])
    yield (f"{n} recorded visit{'s' if n > 1 else ''} near level {doc['level']} with a healer, {pulls} pulls, "
           f"{kinds['boss']} of them on bosses. Each is played {doc['trials']} times with each rule on the same dice. "
           f"Rules learn from the visits that ended before (up to {run_trials.MAX_LEVELS_BELOW} levels lower), weighted by "
           "level. Survival cost is in pools of the group healer's mana. Every ± is two standard errors over the visits, so "
           "it leaves out the simulator's own error.")
    yield ""
    if n == 1:
        yield "One visit gives no error over visits, so there is no verdict."
        yield ""
    first = [v["name"] for v in doc["visits"] if not v["earlier"]]
    if first:
        yield (f"No earlier visit to learn from: {', '.join(first)}. The fitted rules leave "
               f"{'it' if len(first) == 1 else 'them'} out.")
        yield ""
    if doc.get("snapshot"):
        yield (f"Your level, cooldowns and potions are those of snapshot #{doc['snapshot']['id']} "
               f"({doc['snapshot']['date']}).")
        yield ""
    if doc["missing"]:
        yield f"That snapshot does not show {', '.join(doc['missing'])}, so the report leaves it out."
        yield ""


def _accuracy(doc):
    yield "## The replay against the logs"
    yield ""
    yield ("The same carried replay with the casts you made, against what the logs show. Lowest health is the mean over the "
           "pulls whose log gives it, with the mean absolute error of a pull. The last columns count pulls that fell under "
           "each share of maximum health, simulated and logged.")
    yield ""
    total = Counter()
    rows = []
    for visit, got in zip(doc["visits"], doc["accuracy"], strict=True):
        total.update(got)
        rows.append([visit["name"], *_accuracy_row(got)])
    rows.append(["All", *_accuracy_row(total)])
    yield from _table(["Visit", "Pulls", "Damage taken", "Lowest health, simulated", "Logged", "Error a pull",
                       *(f"Under {s:.0%}" for s in cv.CROSSED), "Deaths", "Opening mana", "Error"], rows)
    if total.get("bulwark_log"):
        yield (f"Templar's Bulwark absorbed {total['bulwark']:,.0f} in the replay and {total['bulwark_log']:,.0f} in the "
               "logs.")
        yield ""


def _accuracy_row(got):
    lows, openings = got.get("lows"), got.get("openings")

    def mean(key, count, form, scale=1):
        return format(got.get(key, 0) * scale / count, form) if count else "-"
    return [f"{got['pulls']}", f"{got['taken'] / got['taken_log'] - 1:+.1%}" if got["taken_log"] else "-",
            mean("low", lows, ".1%"), mean("low_log", lows, ".1%"), mean("low_off", lows, ".1f", 100),
            *(f"{got.get(f'sim<{s}', 0):.1f} / {got.get(f'log<{s}', 0)}" for s in cv.CROSSED),
            f"{got['deaths']:.2f} / {got.get('deaths_log', 0)}", mean("opening", openings, "+.0f"),
            mean("opening_off", openings, ".0f")]


def _cooldown(name, found, doc, kinds):
    ways = found["ways"]
    stock = f", {found['stock']} carried" if found["stock"] is not None else ""
    yield f"## {name}"
    yield ""
    line = f"{found['cooldown'] / 60:g} minutes from use to use{stock}."
    if found["world"] == "fights":
        n, pulls = sum(v["fights"] for v in doc["visits"]), sum(v["pulls"] for v in doc["visits"])
        lasted = sum(v["seconds"] for v in ways["habit"]["by_visit"]) / sum(v["seconds"] for v in doc["visits"])
        line += (f" Played with enemies that die from damage on the {n} of {pulls} pulls whose log shows every death. On "
                 f"the others extra damage ends nothing sooner. With the habit the pulls last {lasted:.0%} of their time "
                 "in the logs.")
    logged = Counter(band for v in doc["visits"] for used, band in v["logged_uses"] if used == name)
    if name not in (cs.HEALING_POTION, cs.MANA_POTION, cs.CLOUD):
        line += (f" The logs of these visits show {sum(logged.values())} use{'s' if sum(logged.values()) != 1 else ''}, "
                 f"{logged['boss']} on bosses.")
    yield line
    yield ""
    yield from _ways_table(ways, WAYS, name)
    yield from _by_kind(ways, [w for w in WAYS if w not in ("never", "route known", "hindsight")], kinds, name)
    learned = [w for w in WAYS if any(w in row for row in (*found["limits"], found["next"]))]
    if learned:
        rows = [[label, *(limits_text(row[w]["limits"], found["signal"]) if w in row else "-" for w in learned)]
                for label, row in (*zip((v["name"] for v in doc["visits"]), found["limits"], strict=True),
                                   ("The next visit", found["next"]))]
        named = {w: next(row[w]["bands"] for row in (*found["limits"], found["next"]) if w in row) for w in learned}
        yield from _table([f"Limits on {found['signal']}", *(f"{w} ({SHORT.get(tuple(named[w]), BOSSES)})"
                                                             for w in learned)], rows)
    added = [a for a in found["added"] if a is not None]
    if added:
        yield (f"Added up from single uses on the same dice, the fitted rules save {sum(added) / len(added):.2f} pools a "
               f"visit over not using it. Played in full they save {ways['fitted']['saved']:.2f}.")
        yield ""


def report(doc):
    kinds = Counter()
    for visit in doc["visits"]:
        kinds.update(visit["kinds"])
    lines = ["# When to spend each long cooldown", "", *_sample(doc, kinds), *_answer(doc)]
    lines += ["## Whole kits", ""]
    lines += [f"- {kit}: {what}" for kit, what in KITS.items()]
    lines += ["", *_ways_table(doc["kits"]["ways"], KITS)]
    lines += _accuracy(doc)
    lines += ["## The ways compared", "", *(f"- {way}: {what}" for way, what in WAYS.items()), ""]
    for name, found in doc["cooldowns"].items():
        lines += _cooldown(name, found, doc, kinds)
    return "\n".join(lines).rstrip() + "\n"
