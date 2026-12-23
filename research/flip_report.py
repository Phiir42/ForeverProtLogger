"""Write the report of research/flip_maps.py as Markdown, or make both readable reports again from its JSON.

    python -m research.flip_report maps.json --out maps.md --html maps.html
"""
import argparse
from itertools import zip_longest
import json
import math
from pathlib import Path

from pipeline import live_encounters as le
from pipeline.generated import write_atomic

# Column titles of the summary, by assumption.
SHORT = {"enemies": "Enemies", "swings": "Swing timing", "damage": "Enemy damage", "seconds": "Kill time",
         "heal start": "Healer starts", "heal size": "Heal size", "healer": "Healer", "procs": "Procs"}
# Why another option wins, by what today's pick loses on there (flip_points).
WHY = {"survival": "it costs the healer less", "threat": "survival ties and it makes more threat",
       "damage": "survival and threat tie and it deals more damage",
       "replay error": "the other order is ahead on survival alone, by less than the replay error",
       "worth": "the trials value it higher"}
# What the table of today's trials says about an option, by what it loses on.
RESULT = {None: "wins", "survival": "loses on survival", "threat": "loses on threat", "damage": "loses on damage",
          "tie": "loses the tie", "replay error": "ahead within the 8% replay error", "worth": "loses on value"}
# The same reasons from the closest rival to the farthest.
CLOSEST = ("tie", "replay error", "damage", "threat", "survival", "worth")
# The choices whose rule has ties of a fixed size (the report's `ties`).
TIED = ("aura", "order")
# A pick that fewer redraws than this confirm is called unsure: the share of them that an interval holds.
SURE = .95


def number(value, a):
    """A value of an assumption with its short unit."""
    return f"{value:,.{a['digits']}f}{a['suffix']}"


def measured(value, a):
    """The value with what it measures."""
    return f"{value:,.{a['digits']}f}{'' if a['unit'].startswith('%') else ' '}{a['unit']}"


def percent(share, digits=1, signed=False):
    return f"{100 * share:{'+' if signed else ''}z.{digits}f}%"


def named(option):
    """An option inside a sentence. Those of an ability order say what sets it apart from the installed one."""
    if option == "installed order":
        return "the installed order"
    if option.startswith(("with ", "without ")):
        return f"the order {option}"
    if " before " in option or "kept for" in option:
        return f"the order with {option}"
    return option


def capital(text):
    return text[:1].upper() + text[1:]


def _why(choice, reason, lead=None):
    """Why another option wins, by what today's pick loses on and its lead there. Without a healer the rule compares
    your lowest health and, where that ties within two standard errors, the damage you take (survival_cost.safe_rows).
    For a seal it compares the damage alone."""
    if reason == "survival" and lead and "survival" not in lead:
        if "lowest" not in lead:
            return "you take less damage"
        return ("your lowest health is higher" if lead["lowest"] < -2 * lead["lowest_se"] else
                "your lowest health ties and you take less damage")
    if choice["kind"] == "seal" and reason in ("threat", "tie"):
        return ("it makes more threat" if reason == "threat" else
                "the gain in threat is no longer above two standard errors")
    return WHY.get(reason) or f"all three tie and ties go to {named(choice['options'][0])}"


# Flips


def side(flip, a, today, value=None):
    """Above or below which value a flip lies. One that reads as today's value lies just beside it."""
    way, at = "above" if flip["up"] else "below", number(flip["value"] if value is None else value, a)
    return f"just {way} today's {at}" if at == number(today, a) else f"{way} {at}"


def ends(m, a):
    """The lowest and the highest tested value."""
    return number(m["settings"][0]["value"], a), number(m["settings"][-1]["value"], a)


def today_text(m, a):
    low, high = (number(v, a) for v in m["covered"])
    return f"Today {number(m['today'], a)}, recorded {low} to {high}."


def _redrawn(flip, a, m):
    """Where the redrawn rolls put a flip. An end past the tested values has no number. Where both are past the same
    end, hardly any redraw repeats the flip."""
    if flip["low"] == flip["high"] and flip["low"] in ("under", "over"):
        return f"in only {percent(flip['share'], 0)} of the redrawn rolls"
    past = {end: f"{end} {value}" for end, value in zip(("under", "over"), ends(m, a), strict=True)}
    low, high = (past.get(end) or number(end, a) for end in (flip["low"], flip["high"]))
    return f"random rolls: {low} to {high}"


def flip_text(flip, choice, a, m):
    """One flip in words: from which value on another option wins, its interval, which one and why."""
    again = " again" if flip["to"] == choice["picked"] else ""
    return (f"{side(flip, a, m['today'])} ({_redrawn(flip, a, m)}) {named(choice['options'][flip['to']])} wins{again}: "
            f"{_why(choice, flip['why'])}")


def untested(a, m):
    """The parts of the recorded range that lie past the tested values, as the reader sees the numbers."""
    (low, high), first, last = m["covered"], m["settings"][0]["value"], m["settings"][-1]["value"]
    parts = (low, min(first, high)), (max(last, low), high)
    return [f"from {number(start, a)} to {number(end, a)}" for start, end in parts
            if start < end and number(start, a) != number(end, a)]


def flips_text(choice, a, m):
    """What an assumption does to a choice, in words, and which recorded values the trials say nothing about."""
    left = untested(a, m)
    return _flips_text(choice, a, m) + (f"; the recorded values {' and '.join(left)} weren't tested" if left else "")


def _flips_text(choice, a, m):
    if len(m["settings"]) == 1:
        return "nothing to vary in these pulls"
    low, high = ends(m, a)
    out = [flip_text(f, choice, a, m) for f in m["flips"] if f["value"] is not None]
    unsure = [f for f in m["flips"] if f["value"] is None]
    if unsure:
        span = (f"from {low} to {high}" if len(unsure) == 2 else f"up to {high}" if unsure[0]["up"]
                else f"down to {low}")
        places = (f"at {end}" if number(near, a) == end else side(f, a, m["today"], near)
                  for f in unsure for near, end in ((f["low"], high) if f["up"] else (f["high"], low),))
        out.append(f"no flip {span}, though one {' or '.join(places)} is within the error")
    return "; ".join(out) or f"no flip from {low} to {high}"


def stretches(choice, a, m):
    """(the values at which another option than today's pick wins, whether the recorded range holds one of their
    ends). A flip further from today's value ends them."""
    out = []
    for up in (False, True):
        found = [f for f in m["flips"] if f["up"] == up and f["value"] is not None]
        for f, after in zip_longest(found, found[1:]):
            if f["to"] != choice["picked"]:
                near, far = side(f, a, m["today"]), after and number(after["value"], a)
                low, high = (number(f["value"], a), far) if up else (far, number(f["value"], a))
                out.append((f"from {low} to {high}" if after else near,
                            any(one["reach"] == "inside" for one in (f, after) if one)))
    return out


def inside(report, choice):
    """The values that recorded pulls reach at which another option wins."""
    return [f"{SHORT[m['assumption']].lower()} {text}" for m in choice["maps"] if "flips" in m
            for text, held in stretches(choice, report["assumptions"][m["assumption"]], m) if held]


def within_error(report, choice):
    """The assumptions with no flip at such a value, though the error allows one there."""
    return [SHORT[m["assumption"]].lower() for m in choice["maps"]
            if (found := {f["reach"] for f in m.get("flips", ())}) and "interval" in found and "inside" not in found]


def not_tested(report, choice):
    """The values of recorded pulls that no setting reaches."""
    return [f"{SHORT[m['assumption']].lower()} {' and '.join(left)}" for m in choice["maps"] if "flips" in m
            and (left := untested(report["assumptions"][m["assumption"]], m))]


def situations(report, choice):
    """The settings of an assumption without a scale at which another option wins."""
    return [f"{names[s['name']]}: {named(choice['options'][s['picked']])}" for m in choice["maps"]
            if (names := report["assumptions"][m["assumption"]]["names"]) for s in m["settings"]
            if s["picked"] != choice["picked"]]


# Today's choice


def unsure(choice):
    """How often the redrawn rolls confirm today's pick, where that is less often than SURE."""
    if choice["sure"] is None or choice["sure"] >= SURE:
        return ""
    return f"in {percent(choice['sure'], 0)} of the redrawn rolls"


def _lost(choice):
    """The share of the redraws that another option wins: what unsure() leaves of 100%."""
    return f"{100 - round(100 * choice['sure'])}%"


def rival(choice):
    """The option to compare the pick with: the installed one where that is another, else the closest one."""
    if choice["installed"] not in (None, choice["picked"]):
        return choice["installed"]
    field = {"threat": "threat", "damage": "damage"}
    return min((i for i, lead in enumerate(choice["leads"]) if lead),
               key=lambda i: (CLOSEST.index(choice["reasons"][i]),
                              choice["leads"][i].get(field.get(choice["reasons"][i], "survival"), 0.)))


def survival_lead(lead):
    """A lead in survival with two standard errors. Without a healer the rule compares your lowest health, and for a
    seal the damage you take."""
    if "survival" in lead:
        error = 2 * math.hypot(lead["survival_se"], lead["effect_se"])
        return f"{percent(lead['survival'], signed=True)} ± {percent(error)}"
    if "lowest" in lead:
        return (f"{100 * lead['lowest']:+z.1f} ± {200 * lead['lowest_se']:.1f} points of lowest health, "
                f"{percent(lead['taken'], signed=True)} in damage taken")
    return f"{percent(lead['taken'], signed=True)} ± {percent(2 * lead['taken_se'])} in damage taken"


def _threat(lead, sign=1, signed=False):
    """(a lead in net threat, its two standard errors) to a digit that shows the error. A seal's gain is small."""
    digits = 2 if lead["threat_se"] < .001 else 1
    return percent(sign * lead["threat"], digits, signed), percent(2 * lead["threat_se"], digits)


def threat_lead(lead):
    """A lead in net threat with two standard errors."""
    return " ± ".join(_threat(lead, signed=True))


def worth_lead(lead):
    """An item's lead in value with its interval, in points of Stamina."""
    return f"{lead['worth']:+.1f} ({lead['worth_low']:.1f} to {lead['worth_high']:.1f})"


def damage_lead(lead):
    return percent(lead["damage"], signed=True)


def lead_columns(choice):
    """(what it is, its text) of the leads that the tables show for a choice."""
    columns = [("survival", survival_lead), ("net threat", threat_lead)]
    return [("points of Stamina", worth_lead), *columns] if choice["kind"] == "gear" else columns


def today_lead(choice):
    """The lead of today's pick in what decides between it and the option that matters most."""
    i = rival(choice)
    lead, reason = choice["leads"][i], choice["reasons"][i]
    if reason in ("survival", "replay error"):
        return f"{survival_lead(lead)} in survival{', within the replay error' if reason == 'replay error' else ''}"
    if reason == "threat":
        return f"{threat_lead(lead)} in net threat"
    if reason == "damage":
        return f"{damage_lead(lead)} in damage dealt"
    return f"{worth_lead(lead)} points of Stamina" if reason == "worth" else "a tie"


def remarks(choice):
    """What qualifies today's pick in the summary: how often the redraws confirm it, and what is installed instead."""
    ours, found = choice["picked"] == choice["installed"], choice.get("whole_runs")
    installed = ("whole runs picked another order" if found and not choice["held"] else "" if ours else
                 "whole runs keep the installed order" if choice["held"] else "not the installed pick")
    return [text for text in (unsure(choice), installed) if text]


def _errors(lead):
    parts = ("survival_se", "random rolls"), ("effect_se", "the measured effects on the group")
    made = (f"{percent(2 * lead[k])} from {what}" for k, what in parts if lead.get(k))
    return "two standard errors: " + ", ".join(made)


def lead_text(choice, i):
    """How the pick beats option i, as the rule compares them."""
    lead, reason, other = choice["leads"][i], choice["reasons"][i], named(choice["options"][i])
    more, error = _threat(lead)
    threat = f"(two standard errors: {error})"
    if reason == "survival":
        return f"It costs the healer {percent(lead['survival'])} less than {other} ({_errors(lead)})."
    if reason == "threat" and choice["kind"] == "seal":
        return f"It makes {more} more threat net of mana than {other} {threat}."
    if reason == "threat":
        return f"It ties with {other} on survival and makes {more} more threat net of mana {threat}."
    if reason == "damage":
        return f"It ties with {other} on survival and threat and deals {percent(lead['damage'])} more damage."
    if reason == "replay error":
        return (f"{capital(other)} costs the healer {percent(-lead['survival'])} less, which is within the replay "
                "error of 8%, so the installed order stays.")
    if choice["kind"] == "seal":
        return (f"{capital(other)} would change threat net of mana by {_threat(lead, -1, True)[0]} {threat}, which "
                "counts as a tie, and ties go to Seal of Fury.")
    return f"It ties with {other} on survival, threat and damage, and ties go to {named(choice['options'][0])}."


def gear_headline(choice):
    """The item that wins today and its value in these trials beside the installed score."""
    picked, (worn, new), swap = choice["picked"], choice["options"], choice["swap"]
    lead = choice["leads"][1 - picked]
    candidate = f"{new} ({swap['place']})" if swap["place"] else new
    wins = f"{candidate} wins today, as in the installed scores," if picked else f"{worn} wins today"
    text = (f"{wins} by {lead['worth']:.1f} points of Stamina over {choice['options'][1 - picked]} "
            f"(random rolls: {lead['worth_low']:.1f} to {lead['worth_high']:.1f}).")
    if not picked:
        text += f" The installed scores put {candidate} first."
    if unsure(choice):
        text += (f" In {_lost(choice)} of the redrawn rolls the other item wins, so these trials don't tell the two "
                 "apart.")
    margin = f" with a margin of {swap['margin']:.1f}" if swap["margin"] else ""
    text += f" The installed score of {new} is {swap['score']:.1f}{margin}."
    return f"{text} {new} has {swap['left_out']}, which the trials don't play." if swap["left_out"] else text


def _installed_order(choice):
    """What the comparison over whole dungeon runs decided, where today's trials alone would mislead. The next build
    follows it, whatever one pull at a time prefers (live_encounters.refine)."""
    found, pick = choice.get("whole_runs") or {}, capital(named(choice["options"][choice["picked"]]))
    count = f": {found['runs']} runs with {found['pulls']} pulls of this size" if found.get("runs") else ""
    source = f"the comparison over whole dungeon runs (run-orders.json{count})"
    if found and not choice["held"]:
        return f"{capital(source)} picked {named(found['pick'])}, which the next build installs."
    if choice["picked"] == choice["installed"]:
        return ""
    if choice["held"]:
        return (f"The installed order stays, because {source} keeps it. There an order pays for its mana in the pulls "
                "after it.")
    return (f"{pick} isn't installed, and run-orders.json holds no comparison of the installed order over whole "
            "dungeon runs.")


def _installed(choice):
    """What is installed, where that isn't clear from today's pick."""
    if choice["kind"] == "order":
        return _installed_order(choice)
    if choice["installed"] is None:
        return f"The installed table names no {choice['kind']}."
    return ("" if choice["picked"] == choice["installed"] else
            f"The installed table has {named(choice['options'][choice['installed']])}.")


def headline(choice):
    """Today's pick, its lead over the option that matters most, and whether it is the installed one."""
    if choice["kind"] == "gear":
        return gear_headline(choice)
    ours, order = choice["picked"] == choice["installed"], choice["kind"] == "order"
    when = "" if ours == order else ", as installed" if ours else ", one pull at a time"
    text = [f"{capital(named(choice['options'][choice['picked']]))} wins today{when}.",
            lead_text(choice, rival(choice)),
            f"In {_lost(choice)} of the redrawn rolls another option wins." if unsure(choice) else "",
            _installed(choice)]
    return " ".join(filter(None, text))


def installed_order(choice):
    """The abilities of the installed order as the trials cast them, or ''."""
    if not (order := choice.get("order")):
        return ""
    text = f"Installed: {' > '.join(order['cast'])}{' (Holy Shield mana kept)' if order['reserve'] else ''}."
    if order["left_out"]:
        text += f" The trials leave out {', '.join(order['left_out'])}, which the build adds after this comparison."
    return text


def error_note(report, choice):
    """The simulator's own error beside today's lead, where the rule that made the choice has no margin for it."""
    i, margin = rival(choice), report["ties"]["threat"]
    lead, error = choice["leads"][i], f"{percent(margin, 0)} (live_encounters.TOLERANCE)"
    if choice["kind"] == "aura" and choice["reasons"][i] == "survival" and "survival" in lead:
        ours, other = (choice["rows"][k] for k in (choice["picked"], i))
        if not le.survival_only_reversal([other, ours], [ours], ours["value"]):
            return ""
        return (f"That lead is below {error}, the simulator's measured error in the damage and threat of a recorded "
                "pull. An ability order ahead by as little on survival alone would not replace the installed one "
                "(live_encounters.select). The auras are chosen without that margin (live_encounters.aura_pick). "
                f"With it, {choice['options'][i]} would stay if it were installed.")
    gain = abs(lead["threat"])
    if choice["kind"] != "seal" or gain >= margin:
        return ""
    # Beside a lead of nearly nothing the error has no useful ratio.
    times = margin / gain if gain > margin / 1000 else 0.
    size = f", {times:.{0 if times >= 10 else 1}f} times this lead" if times else ""
    return (f"The simulator's measured error in the threat of a recorded pull is about {error}{size}. What both seals "
            "share of it cancels here. How much that is has not been measured, and the seals' rule has no margin for "
            "the rest (live_encounters.prepull_pick). So a flip below is where the trials stop or start confirming a "
            "gain. It doesn't show which seal is better in the game.")


def rolls_note(choice):
    """What the intervals of a choice leave out, with the error from other pulls where the trials measure it."""
    i = rival(choice)
    covers = "the random rolls" + (" and the measured effects on the group" if choice["kind"] == "aura" else "")
    text = f"The intervals of this choice cover {covers}, not which pulls were recorded."
    if error := choice["leads"][i].get("pulls_se"):
        return (f"{text} Another sample of similar pulls gives today's lead in survival over "
                f"{named(choice['options'][i])} two standard errors of {percent(2 * error)}, rolls included.")
    return f"{text} These trials don't measure what other pulls would change, which can be more."


def options_table(choice):
    """(head, rows) of today's trials, one row per option."""
    if choice["kind"] == "gear":
        return (["Item", "Value in points of Stamina", "Survival cost", "Damage you take", "Net threat per s",
                 "Damage per s", "Result"],
                [[name, f"{row['worth']:+.1f}" if i else "0", percent(row["survival"]), f"{row['taken']:,.0f}",
                  f"{row['value']:,.0f}", f"{row['dps']:,.0f}", RESULT[choice["reasons"][i]]]
                 for i, (name, row) in enumerate(zip(choice["options"], choice["rows"], strict=True))])
    healed = choice["rows"][0]["survival"] is not None
    # The seals' rule compares the threat of whole pulls, and one seal ends them sooner than the other.
    seal = choice["kind"] == "seal"
    head = ["Option", "Survival cost", "Your lowest health", "Damage you take",
            f"Net threat per {'pull' if seal else 's'}", "Damage per s", "Result"]
    if choice["kind"] == "aura":
        head.insert(4, "Damage kept off the group")
    rows = []
    for option, row, reason in zip(choice["options"], choice["rows"], choice["reasons"], strict=True):
        cells = [capital(option), percent(row["survival"]) if healed else "no healer", percent(row["lowest"]),
                 f"{row['taken']:,.0f}", f"{row['value'] * (row['seconds'] if seal else 1):,.0f}",
                 f"{row['dps']:,.0f}", RESULT[reason]]
        if choice["kind"] == "aura":
            cells.insert(4, f"{row['saved']:,.0f}")
        rows.append(cells)
    return head, rows


def situation_table(choice, a, m):
    """(head, rows) of an assumption without a scale: the pick at each setting and the lead of today's pick over each
    other option, in everything the rule compares."""
    columns = lead_columns(choice) + ([("damage dealt", damage_lead)] if choice["kind"] in TIED else [])
    head = [a["title"], "Wins", "Today's pick against", *(f"Its lead in {what}" for what, _ in columns)]
    rows = []
    for s in m["settings"]:
        share = f" ({percent(m['share'])} of pulls)" if s["name"] == "recorded" else ""
        first = [capital(a["names"][s["name"]]) + share, capital(named(choice["options"][s["picked"]]))]
        if s["picked"] != choice["picked"]:
            first[1] += f": {_why(choice, s['reasons'][choice['picked']], s['leads'][s['picked']])}"
        for i, lead in enumerate(s["leads"]):
            if lead:
                rows.append([*first, named(choice["options"][i]), *(text(lead) for _, text in columns)])
                first = ["", ""]
    return head, rows


# Markdown


def table(head, rows):
    return ["| " + " | ".join(head) + " |", "|" + " --- |" * len(head),
            *("| " + " | ".join(str(c).replace("|", "/") for c in row) + " |" for row in rows), ""]


def intro(report):
    """What the page is made from, in a few sentences."""
    pulls, total = report["pulls"], [sum(counts) for counts in zip(*report["pulls"].values())]
    made = [f"Each choice is played again on the recorded pulls near level {report['level']} with one assumption "
            "changed and everything else fixed. A flip is the value at which another option wins.",
            "Pulls: " + ", ".join(f"{n} with {band}" if band != "Single boss" else f"{n} boss pulls"
                                  for band, (n, _) in pulls.items()) + "."]
    if report["sample"]:
        made.append(f"This is a sample of at most {report['sample']} pulls of each size, for a quick look only.")
    elif total[1] < total[0]:
        made.append(f"{total[1]} of them are recorded. The others are projected for dungeons without a recording, as "
                    "in the installed tables. The recorded ranges leave them out.")
    made.append("The errors and intervals cover the random rolls of the trials, not which pulls were recorded.")
    return made + [f"{gap}." for gap in report["gaps"]]


# {worn} is the aura of the saved export between two commas, or a comma when the export holds none.
NOTES = (
    "Every option and every setting plays the same pulls on the same random rolls, with the functions that make the "
    "installed choices. A survival cost is what a pull costs the healer, as a share of their mana. It includes your "
    "lowest health and the damage the rest of the group takes. Net threat takes off {mana} threat for each point of "
    "mana spent.",
    "An aura or an ability order wins on survival when it costs the healer less by more than {least} and more than two "
    "standard errors. Otherwise net threat decides ({tie}), then damage ({tie}), then the tie rule. The {tie} are the "
    "simulator's measured error in the damage and threat of a recorded pull, rounded up (live_encounters.TOLERANCE). "
    "An installed order has one more protection: an order that is ahead on survival alone replaces it only when the "
    "installed one costs the healer over {tie} more (live_encounters.select). An installed aura has none "
    "(live_encounters.aura_pick), so a lead of {between} on survival decides between two auras and not between two "
    "orders.",
    "Seal of the Crusader before the pull has to gain threat by more than two standard errors without costing the "
    "healer more by as much (live_encounters.prepull_pick).",
    "Between two tested values the results are taken to change in a straight line, and two more values are tested near "
    "each flip. The random rolls are drawn again {draws} times. The interval marked \"random rolls\" holds the flip or "
    "the lead in 95% of these redraws. Where today's pick changes in more than 5% of them, the summary says how often "
    "it holds. The other errors shown are two standard errors of the rolls.",
    "Two other errors are not in these intervals. One is which pulls happened to be recorded: with others like them a "
    "flip can move further than with other rolls. The installed choices don't allow for it either. Where a section "
    "estimates it, copies of one recorded pull in several projected dungeons count as separate pulls, so the estimate "
    "can be too low. The other is the simulator's own error. What two options share of it cancels in a lead, and how "
    "much that is has not been measured.",
    "Where the number of enemies changes, each pull plays the order installed for its new size, as the addon shows it, "
    "and a boss pull keeps the boss order. An ability order is compared only within the size it is installed for.",
    "The recorded range holds the middle 80% of the recorded pulls, taken one by one. For how early the healer starts "
    "and the heal size it runs from the lowest to the highest median of the healers fitted from the logs. For procs it "
    "is the measured rate with two standard errors on each side. Today's value and a flip describe all pulls of the "
    "choice together, because an assumption changes every one of them. So a flip doesn't tell which option suits a "
    "single pull of that size or length.",
    "Compare options inside one section. The aura trials add what each aura does for the group. The seal, order and "
    "item trials play the aura that the saved export holds{worn} whichever aura wins here, as the build does. Each "
    "section has its own random rolls, so the same setup can cost the healer another share in the next one.")
GEAR_NOTE = (
    "The gear plan's best items that you own or can get now are put on whole: stats, weapon and procs, without "
    "enchants. The value is what the change in survival and threat is worth in points of Stamina, the unit of the gear "
    "scores. At every setting a point of Stamina saves the share of the healer's mana that it saves on today's pulls. "
    "The item with the higher value wins, by however little. Without a healer there is no value.")


def notes(report):
    least, tie = (report["ties"][k] for k in ("survival", "threat"))
    words = dict(least=percent(least, 0), tie=percent(tie, 0), between=percent((least + tie) / 2, 0),
                 worn=f", {report['aura']}," if report.get("aura") else ",")
    made = [note.format(mana=report["mana_value"], draws=report["draws"], **words) for note in NOTES]
    return [*made, GEAR_NOTE] if any(c["kind"] == "gear" for c in report["choices"]) else made


def markdown(report):
    lines = ["# What would change the installed advice", "", " ".join(intro(report)), "", "## Summary", ""]
    rows = []
    for c in report["choices"]:
        marks = "; ".join(remarks(c))
        rows.append([c["title"], capital(named(c["options"][c["picked"]])) + (f" ({marks})" if marks else ""),
                     today_lead(c), *("; ".join(find(report, c)) or "none"
                                      for find in (inside, within_error, situations, not_tested))])
    lines += table(["Choice", "Wins today", "Lead", "Flips inside the recorded range", "Flips there within the error",
                    "Another healer", "Not tested"], rows)
    for c in report["choices"]:
        lines += [f"## {c['title']}", "", headline(c), ""]
        for note in filter(None, (installed_order(c), error_note(report, c), rolls_note(c))):
            lines += [note, ""]
        if c.get("by_band"):
            lines += ["By pull size alone: " + ", ".join(f"{named(c['options'][i])} with {band}"
                                                         for band, i in c["by_band"].items()) + ".", ""]
        lines += table(*options_table(c))
        made = []
        for m in c["maps"]:
            a = report["assumptions"][m["assumption"]]
            if "flips" in m:
                made.append([f"{a['title']} ({a['unit']})", number(m["today"], a),
                             " to ".join(number(v, a) for v in m["covered"]), capital(flips_text(c, a, m))])
        lines += table(["Assumption", "Today", "Recorded range", "What changes the choice"], made) if made else []
        for m in c["maps"]:
            if "flips" not in m:
                lines += table(*situation_table(c, report["assumptions"][m["assumption"]], m))
    lines += ["## How to read this", ""]
    for note in notes(report):
        lines += [note, ""]
    return "\n".join(lines)


def main(argv=None):
    from research import flip_page
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("report", type=Path, help="JSON from research.flip_maps")
    parser.add_argument("--out", type=Path, help="Markdown report")
    parser.add_argument("--html", type=Path, help="HTML report with charts")
    args = parser.parse_args(argv)
    if not args.out and not args.html:
        parser.error("Name at least one report with --out or --html")
    made = json.loads(args.report.read_text(encoding="utf-8"))
    if args.out:
        write_atomic(args.out, markdown(made))
    if args.html:
        write_atomic(args.html, flip_page.page(made))


if __name__ == "__main__":
    main()
