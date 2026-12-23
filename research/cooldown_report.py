"""The Markdown report of cooldown_planner.py."""
from collections import Counter

from model.gear_limits import TAKEN_TOLERANCE
from pipeline import run_trials
from pipeline.cooldown_runs import BANDS
from pipeline.live_encounters import TOLERANCE
from research import cooldown_answers as ca, cooldown_spends as cs, cooldown_visits as cv
from research.cooldown_answers import change, percent

ps = cs.ps
# What each way does. The report lists the ways in this order.
WAYS = {
    "habit": "how you play now, with the potions that the log shows",
    "never": "not used",
    "bosses only": "at its cue on boss pulls, or on cooldown there when it has no cue",
    "cue": "the installed emergency cue on every pull. Blessing of Protection has none in game and uses the 15% limit of "
           "`whole_runs.py`",
    "on cooldown": "as soon as it is ready and not mostly wasted",
    "one limit": "at one limit for every pull, the one that earned the most on earlier visits. A cue in the addon holds one",
    "now against later": "when a use now is worth at least the best one expected within the next recharge",
    "fitted": "at the limits that earned the most on earlier visits, by the number of attackers",
    "fitted, boss known": "the same with separate limits for boss pulls",
    "route known": "one limit per pull, planned on this visit with other dice",
    "hindsight": "the uses of each trial that add up to the most, dice included. Each use was valued alone, so several "
                 "together can earn less than their sum, and another way can beat this one",
}
# How the bands of a rule are named in one cell, in the order of its limits.
SHORT = {cs.PACKS: "1 / 2-4 / 5+ attackers", ("any pull",): "any pull", ("boss", "trash"): "boss / trash"}
BOSSES = "boss / trash up to 4 / trash 5+"


def kit_words(doc):
    """{whole kit: what it does}. The cooldowns that a report does not compare keep the habit in the fitted kits."""
    compared = list(doc["cooldowns"])
    rest = [n for n in cs.ORDER if n not in compared and n not in doc["missing"]]
    fitted = f"{_and(compared)} at the fitted limits, the rest as the habit" if rest else "every cooldown at its fitted limits"
    return {
        "habit": "how you play now, with the potions that the log shows",
        "nothing": "no long cooldown at all",
        "every cue": "every installed emergency cue on every pull, the rest as the habit",
        "all fitted": fitted,
        "fitted, no immunity": "the same without Divine Shield, Divine Protection and Blessing of Protection, which turn the "
                               "enemies on the group",
        "all fitted, boss known": f"{fitted}, with separate limits for boss pulls",
    }


def _and(names):
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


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


def captured(ways, way):
    """The share this way saves of what hindsight saves over not using the cooldown. None where hindsight saves
    nothing, and for the kits."""
    best = ways.get("hindsight", {}).get("saved") or 0.0
    if best <= 0 or ways[way]["visits"] != ways["hindsight"]["visits"]:
        return None
    return ways[way]["saved"] / best


def _share(value, places=0):
    return "-" if value is None else percent(value, places)


def _table(head, rows):
    yield "| " + " | ".join(head) + " |"
    yield "|---|" + "---:|" * (len(head) - 1)
    for row in rows:
        yield "| " + " | ".join(row) + " |"
    yield ""


def _uses(row, name=None, on=None):
    """Mean uses per visit of one cooldown, or of all for None, on one kind of pull or all."""
    return sum(n for used, band, n in row["uses"] if name in (None, used) and on in (None, band)) / row["visits"]


def _saved(row):
    return change(row["change"]["survival"], scale=-1)


def _rest(row):
    """The saving without the visit that helps this way the most."""
    return _saved(row["without"]) if row["without"] else "-"


def _ways_table(ways, labels, name=None):
    head = ["Way", "Survival cost saved", "Of the cost", *(["Of hindsight"] if name else []), "Without its best visit",
            "Lowest health", "Deaths", "Threat", "Damage", "Uses", "More uses", "On bosses", "By the paired error",
            "By the build's margins"]
    rows = []
    for way in labels:
        if way not in ways:
            continue
        row = ways[way]
        by = row["change"]
        rows.append([way, _saved(row), _share(row["share"], 1), *([_share(captured(ways, way))] if name else []), _rest(row),
                     change(by["lowest"], 2, 100), change(by["deaths"]), change(by["threat"], 0), change(by["dealt"], 0),
                     f"{_uses(row, name):.1f}", change(by["uses"], 1), f"{_uses(row, name, 'boss'):.1f}",
                     *(["-", "-"] if way == "habit" else [ca.verdict(row), ca.shown(row)])])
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


def _judged(rules, visits):
    """How a comparison is judged and what chance does to it."""
    one, some = ca.by_chance(visits, rules)
    chance = (f" If none of these {rules} fitted rules were worth anything, about one in {1 / one:.0f} would still "
              "pass it by "
              f"chance, and about {some:.0%} of such reports would find at least one." if one else "")
    return (f"Each way is judged twice. The paired error says whether a difference is real.{chance} The build calls "
            f"two ways tied within {TAKEN_TOLERANCE:.0%} of the lower survival cost and then within {TOLERANCE:.0%} of "
            "the threat and the damage. A real saving inside those margins is too small to change what the game "
            "shows.")


def _answer(doc):
    yield "## Answer"
    yield ""
    fitted = {name: found for name, found in doc["cooldowns"].items() if "fitted" in found["ways"]}
    if not fitted:
        yield "No scored visit has an earlier visit to learn from, so there is no fitted rule."
        yield ""
        return
    if len(doc["visits"]) > 1:
        yield ("What to do with each cooldown, against the habit. When the rule fitted on earlier visits beats the "
               "habit, the answer is the simplest way that does so and that no richer way beats by the build's "
               "margins. The limits are the ones for the next visit, learned from every earlier visit. The saving was "
               "earned with the limits of each visit, learned from the visits before it.")
        yield ""
        yield _judged(len(fitted), min(found["ways"]["fitted"]["visits"] for found in fitted.values()))
        yield ""
        yield from (f"- {ca.advice(name, found, doc['windows'])}" for name, found in fitted.items())
        yield ""
    yield ("The table shows the way that the answer names, or the fitted rule where it names none. A limit of 70% "
           "means to spend while the share it reads is under 70%. Three limits are for 1 / 2-4 / 5+ attackers. Of "
           "hindsight is the share of what the plans in hindsight save over not using the cooldown. That column and "
           "the uses go from the habit's to the rule's.")
    yield ""
    rows = []
    for name, found in fitted.items():
        ways, way = found["ways"], found["answer"] or "fitted"
        row = ways[way]
        rule = found["next"].get(way) or found["rules"].get(way)
        rows.append([name, way, limits_text(rule["limits"], found["signal"]) if rule else "-", _saved(row),
                     _share(row["share"], 1), _rest(row),
                     f"{_share(captured(ways, 'habit'))} to {_share(captured(ways, way))}", change(row["change"]["threat"], 0),
                     f"{_uses(ways['habit'], name):.1f} to {_uses(row, name):.1f}", ca.verdict(row), ca.shown(row)])
    yield from _table(["Cooldown", "Way", "Limits for the next visit", "Survival cost saved", "Of the cost",
                       "Without its best visit", "Of hindsight", "Threat", "Uses", "By the paired error",
                       "By the build's margins"], rows)


def _cues(doc):
    """Lay on Hands' cue at other shares of health against the installed one."""
    if ps.LAY_ON_HANDS in doc["missing"]:
        return
    yield "## Lay on Hands at another share of health"
    yield ""
    yield ("Every installed cue on every pull and the rest as the habit, with Lay on Hands at another share of "
           "health. All but one column compare it with the same cues at the installed 20%. Cooling down is the share "
           f"of the visit in which Lay on Hands was cooling down. {ca.HEALER}")
    yield ""
    rows = []
    for way, row in doc["cues"]["ways"].items():
        by, base = row["change"], way == "every cue"
        rows.append([f"{20 if base else int(way.split()[-1][:-1])}%", _saved(row), _share(row["share"], 1),
                     _saved(doc["kits"]["ways"][way]), "-" if base else _rest(row), change(by["deaths"]),
                     change(by["lowest"], 2, 100), change(by["threat"], 0), f"{_uses(row, ps.LAY_ON_HANDS):.1f}",
                     _share(row["cooling"].get(ps.LAY_ON_HANDS, 0.0)),
                     *(["-", "-"] if base else [ca.verdict(row), ca.shown(row)])])
    yield from _table(["Under", "Survival cost saved", "Of the cost", "Saved against the habit", "Without its best visit",
                       "Deaths", "Lowest health", "Threat", "Uses", "Cooling down", "By the paired error",
                       "By the build's margins"], rows)


def _immunities(doc):
    """The price of the damage that an immunity turns on the group, its check against the logs and what cancels the
    saving."""
    found = {name: doc["cooldowns"][name] for name in doc["cooldowns"] if name in ps.IMMUNITY
             and "fitted" in doc["cooldowns"][name]["ways"]}
    if not found:
        return
    seen = doc["windows"]
    yield "## What an immunity costs the group"
    yield ""
    yield ("Under an immunity your enemies turn on the group. The survival cost here charges what the group takes: "
           f"{cs.PER_SWING:.0%} of the damage before armor of each swing kept off you (config/facts.yaml, loose.moved) "
           f"and {cs.TURNED_OTHER:.0%} of the other damage kept off you. Blessing of Protection stops swings only.")
    if seen["uses"]:
        yield (f"The logs of these visits and the ones before them show {seen['uses']} "
               f"use{'s' if seen['uses'] != 1 else ''} in a fight, {seen['first']} to {seen['last']}, "
               f"{seen['seconds']:.0f} seconds together. That price comes to {seen['charged']:,.0f} damage for them, "
               f"and the enemies dealt the group {seen['logged']:,.0f} more than in as many seconds before. "
               f"{seen['deaths'] or 'No'} other member{'s' if seen['deaths'] != 1 else ''} died in "
               f"{seen['with_deaths'] or 'any'} of them.")
    yield ("The price leaves out the death of another member and the heals that you lose while the enemies attack the "
           "healer. The last two columns give how many times the price would cancel the saving, and in how many uses "
           f"one death at {cs.survival_cost.DEATH_COST:g} pools would.")
    yield ""
    rows = []
    for name, one in found.items():
        way = one["answer"] or "fitted"
        row = one["ways"][way]
        cancels = ca.break_even(row)
        rows.append([name, way, _saved(row), change(row["change"]["turned"]),
                     *(change(row["change"][f"turned {n}"]) for n in ("1", "2-4", "5+")),
                     *((f"{cancels[0]:.1f}", f"{cancels[1]:.0f}") if cancels else ("-", "-"))])
    yield from _table(["Cooldown", "Way", "Survival cost saved", "Charged for the group", "With 1 enemy", "With 2-4",
                       "With 5+", "Times the price", "Uses per death"], rows)


def _sample(doc, kinds):
    pulls = sum(v["pulls"] for v in doc["visits"])
    n = len(doc["visits"])
    yield (f"{n} recorded visit{'s' if n > 1 else ''} near level {doc['level']} with a healer, {pulls} pulls, "
           f"{kinds['boss']} of them on bosses. Each is played {doc['trials']} times with each rule on the same dice. "
           f"Rules learn from the visits that ended before (up to {run_trials.MAX_LEVELS_BELOW} levels lower), "
           "weighted by level. Survival cost is in pools of the group healer's mana. Every ± is two standard errors "
           "over the visits, so it leaves out the simulator's own error.")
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
    yield ("The same carried replay with the casts you made, against what the logs show. Lowest health is the mean "
           "over the pulls whose log gives it or shows your death, with the mean absolute error of a pull. The last "
           "columns count pulls that fell under each share of maximum health and your deaths, simulated and logged.")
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
        yield (f"Templar's Bulwark absorbed {total['bulwark']:,.0f} in the replay and {total['bulwark_log']:,.0f} in "
               "the logs.")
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


def _about(name, found, doc):
    """The cooldown, how it was played and how often the logs show it."""
    stock = f", {found['stock']} carried" if found["stock"] is not None else ""
    lasts = f", {found['seconds']:g} seconds long" if found["seconds"] else ""
    yield f"{found['cooldown'] / 60:g} minutes from use to use{lasts}{stock}."
    if found["world"] == "fights":
        n, pulls = sum(v["fights"] for v in doc["visits"]), sum(v["pulls"] for v in doc["visits"])
        lasted = (sum(v["seconds"] for v in found["ways"]["habit"]["by_visit"]) / sum(v["seconds"] for v in doc["visits"]))
        yield (f"Played with enemies that die from damage on the {n} of {pulls} pulls whose log shows every death. On "
               f"the others extra damage ends nothing sooner. With the habit the pulls last {lasted:.0%} of their time "
               "in the logs.")
    logged = Counter(band for v in doc["visits"] for used, band in v["logged_uses"] if used == name)
    uses, visits = sum(logged.values()), len(doc["visits"])
    if name in (cs.HEALING_POTION, cs.MANA_POTION):
        yield (f"You drank {uses} potion{'s' if uses != 1 else ''} of this kind in the pulls of these visits, "
               f"{uses / visits:.1f} a visit and {logged['boss']} on bosses. The habit drinks one at the same seconds.")
        if satchel := sum(v["satchel"] for v in doc["visits"]):
            yield (f"What you got from {satchel} uses of the Satchel of Potions stays in every way. That trinket has "
                   "its own cooldown.")
    elif name != cs.CLOUD:
        yield f"The logs of these visits show {uses} use{'s' if uses != 1 else ''}, {logged['boss']} on bosses."
    if name == ps.PROTECTION:
        yield ("On yourself it replaces your own Blessing of Kings (20 of 20 casts in the logs), which this leaves "
               "out.")


def _cooldown(name, found, doc, kinds):
    ways = found["ways"]
    yield f"## {name}"
    yield ""
    yield " ".join(_about(name, found, doc))
    yield ""
    yield from _ways_table(ways, WAYS, name)
    yield from _by_kind(ways, [w for w in WAYS if w not in ("never", "route known", "hindsight")], kinds, name)
    learned = [w for w in WAYS if any(w in row for row in (*found["limits"], found["next"]))]
    if learned:
        rows = [[label, *(limits_text(row[w]["limits"], found["signal"]) if w in row else "-" for w in learned)]
                for label, row in (*zip((v["name"] for v in doc["visits"]), found["limits"], strict=True),
                                   ("The next visit", found["next"]))]
        named = {w: next(row[w]["bands"] for row in (*found["limits"], found["next"]) if w in row) for w in learned}
        yield from _table([f"Limits on {found['signal']}",
                           *(w if w == "one limit" else f"{w} ({SHORT.get(tuple(named[w]), BOSSES)})" for w in learned)], rows)
    added = [a for a in found["added"] if a is not None]
    planned = found["added_hindsight"]
    text = ("Added up from single uses on the same dice, the plans in hindsight save "
            f"{sum(planned) / len(planned):.2f} pools a visit over not using it. Played in full they save "
            f"{ways['hindsight']['saved']:.2f}.")
    if added:
        text += (f" The fitted rules add up to {sum(added) / len(added):.2f} and save {ways['fitted']['saved']:.2f}.")
    yield text
    yield ""


def report(doc):
    kinds = Counter()
    for visit in doc["visits"]:
        kinds.update(visit["kinds"])
    kits = kit_words(doc)
    lines = ["# When to spend each long cooldown", "", *_sample(doc, kinds), *_answer(doc), *_cues(doc), *_immunities(doc)]
    lines += ["## Whole kits", "", *(f"- {kit}: {what}" for kit, what in kits.items() if kit in doc["kits"]["ways"]), ""]
    lines += _ways_table(doc["kits"]["ways"], kits)
    lines += _accuracy(doc)
    lines += ["## The ways compared", "", *(f"- {way}: {what}" for way, what in WAYS.items()), ""]
    for name, found in doc["cooldowns"].items():
        lines += _cooldown(name, found, doc, kinds)
    return "\n".join(lines).rstrip() + "\n"
