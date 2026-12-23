"""Report lines for the event simulator's order comparison of a band (live_encounters.refine) and its checks."""
from model import pull_sim as ps
from pipeline.live_encounters import CONFIRM_RUNS, DEVOTION, LOW_HEALTH, RETRIBUTION


def lines(event):
    """Report lines for one band's order choice: whether the order changed and why, the tie-break on recorded pulls,
    the confirmation, the chosen priority, the removal check table and the consistency checks."""
    c = event["choice"]
    original = "the installed order" if event.get("installed") else "the original order"
    status = f"retained {original}" if c == event["original"] else "changed the order or reserve"
    if event["faults"]:
        status = "kept the original after a failed check"
    yield (f"Finite HP comparison {status}. {event['pulls']} pulls across {event['sessions']} sessions, "
           f"{event['weight']:.1f} weighted, {event['runs']} trials per shape, {event['candidates']} candidates.")
    yield ("Both batches agreed." if event["agree"] else "The batches disagreed before the recorded pull comparison.")
    if event["rejected"]:
        yield "The proposed change failed its removal check. The table checks the original order."
    tiebreak = event.get("tiebreak")
    if tiebreak:
        yield (f"{len(tiebreak['rows'])} orders were tied on the projected shapes; on the {event['pulls']} recorded "
               "pulls (recorded_tiebreak) " + ("a challenger won." if tiebreak["changed"] else "the pick stayed."))
        for r in tiebreak["rows"][1:]:
            yield (", ".join(r["priority"]) + f": survival cost {r['tiebreak_cost']:+.4f} ± "
                   f"{2 * r['tiebreak_cost_se']:.4f}, net TPS {r['tiebreak_gain']:+.2f} ± "
                   f"{2 * r['tiebreak_gain_se']:.2f}"
                   " against the pick.")
    if event["verification"]:
        yield f"Confirmation used all {event['pulls']} qualifying pulls with {CONFIRM_RUNS} independent trials each."
        for label, row in zip(("Original", "Proposed"), event["verification"]):
            yield (f"{label} took {row['taken']:.1f} damage, spent {row['spend']:.0f} mana, and produced "
                   f"{row['threat']:.1f} TPS, {row['value']:.1f} net TPS and {row['dps']:.1f} DPS. "
                   + ", ".join(row["priority"]) + (". Reserve Holy Shield mana." if row["reserve"] else "."))
    yield "Priority with Seal of Fury prepaid"
    yield ", ".join(c["priority"]) + (". Reserve Holy Shield mana." if c["reserve"] else ".")
    yield ""
    yield "| Omitted | Lowest HP | Survival cost | Total taken | Seconds | TPS | Net TPS | DPS | Mana spent |"
    yield "|---|---:|---:|---:|---:|---:|---:|---:|---:|"
    for name, r in [("Original", event["original"]), ("None", c), *event["without"].items()]:
        label = "Both Judgements" if name == ps.JUDGE else name
        low = f"{r['lowest']:.1%}" if r.get("lowest") is not None else "Unknown"
        cost = f"{r['survival']:.4f}" if r.get("survival") is not None else "Unknown"
        yield (f"| {label} | {low} | {cost} | {r['taken']:.1f} | {r['seconds']:.2f} | {r['threat']:.1f} | "
               f"{r['value']:.1f} | {r['dps']:.1f} | {r['spend']:.0f} |")
    yield "Removal check failed for " + ", ".join(event["faults"]) if event["faults"] else "Removal check passed."
    yield from check_lines(event)
    yield ""


def band_lines(band):
    """A cumulative band's event simulator lines for rotation_cumulative.report: its comparison and its checks, or
    none when the event simulator did not check the band."""
    return list(lines(band["event"])) if band.get("event") else []


def typed_note(check):
    """How a check typed its enemies (live_encounters.typed_cases), or nothing for a result saved before it did."""
    if check.get("typed") == "logged":
        return f" (pulls with a logged eligible enemy; {check['eligible']:.0%} of their enemies eligible)"
    if check.get("typed") == "target":
        return (f" (pulls with a logged eligible enemy, your target taken as eligible; {check['eligible']:.0%} of "
                f"their enemies eligible)")
    if check.get("typed") == "assumed":
        return " (no logged eligible enemy: every enemy assumed eligible, an upper bound)"
    return ""


def row_line(label, r):
    """One measured order of a check: damage taken, lowest health and survival cost where known, mana and threat."""
    low = ("" if r.get("lowest") is None else f", lowest health {r['lowest']:.1%}") + (
        "" if r.get("survival") is None else f", survival cost {r['survival']:.3f} of the healer's mana")
    return (f"{label} took {r['taken']:.1f} damage{low}, spent {r['spend']:.0f} mana, and produced "
            f"{r['threat']:.1f} TPS, {r['value']:.1f} net TPS and {r['dps']:.1f} DPS.")


def check_lines(checks):
    """Report lines for the Hammer of Wrath, Exorcism, Holy Wrath, Hammer of Justice, aura and Turn Undead checks of
    a band's event comparison."""
    hammer = checks.get("hammer")
    if hammer:
        a, b = hammer["without"], hammer["added"]
        change = b["taken"] / a["taken"] - 1 if a["taken"] else 0.0
        verdict = ("It stays out of this order: it raises damage taken past the survival tolerance or its net "
                   "threat gain is within two standard errors of zero." if hammer["rejected"]
                   else "It stays last in this order.")
        yield ""
        yield (f"Hammer of Wrath last in the order, {hammer['pulls']} pulls with {hammer['runs']} paired trials "
               f"each: {b['taken']:.1f} damage taken against {a['taken']:.1f} without it ({change:+.1%}), "
               f"{b['seconds']:.2f} s against {a['seconds']:.2f} s, {b['value']:.1f} against {a['value']:.1f} "
               f"net TPS (paired change {hammer.get('gain', b['value'] - a['value']):+.1f} +/- "
               f"{hammer.get('gain_se', 0.0):.1f}), {b['spend']:.0f} against {a['spend']:.0f} mana. {verdict}")
    exorcism = checks.get("exorcism")
    if exorcism:
        labels: tuple[str, ...] = ("Without Exorcism", "Exorcism early", "Exorcism last")
        yield (f"Exorcism against Undead and Demon enemies, {exorcism['pulls']} pulls with {exorcism['runs']} trials "
               f"each{typed_note(exorcism)}: "
               + ("left out." if exorcism["place"] is None else f"{exorcism['place']}."))
        for label, r in zip(labels, exorcism["rows"]):
            yield (f"{label} took {r['taken']:.1f} damage, spent {r['spend']:.0f} mana, and produced "
                   f"{r['threat']:.1f} TPS, {r['value']:.1f} net TPS and {r['dps']:.1f} DPS.")
    wrath = checks.get("holy_wrath")
    if wrath:
        labels = ("Without Holy Wrath", "Holy Wrath first", "Holy Wrath early", "Holy Wrath last",
                  "Holy Wrath before the pull")
        yield (f"Holy Wrath against Undead and Demon enemies, {wrath['pulls']} pulls with {wrath['runs']} trials "
               f"each{typed_note(wrath)}: " + ("left out" if wrath["place"] is None else wrath["place"])
               + ("; cast before the pull." if wrath.get("before") else "."))
        for label, r in zip(labels, wrath["rows"]):
            yield row_line(label, r)
    justice = checks.get("justice")
    if justice:
        labels = ("Without Hammer of Justice", "Hammer of Justice first", "Hammer of Justice early",
                  "Hammer of Justice last", f"Hammer of Justice under {LOW_HEALTH:.0%} health")
        yield (f"Hammer of Justice on your target, {justice['pulls']} pulls with {justice['runs']} trials each: "
               + ("left out." if justice["place"] is None else f"{justice['place']}."))
        for label, r in zip(labels, justice["rows"]):
            yield row_line(label, r)
    aura = checks.get("aura")
    if aura:
        yield (f"Aura, {aura['pulls']} pulls with {aura['runs']} paired trials each, Devotion Aura adding "
               f"{aura['armor']} armor: {aura['pick']}.")
        for label, r in zip((RETRIBUTION, DEVOTION), aura["rows"]):
            yield row_line(label, r)
        if aura.get("kept"):
            yield "The other aura's lead is within the comparison's error, so the installed aura stays."
        if aura.get("lead") is not None:
            yield (f"Devotion Aura costs the healer {aura['lead']:.1%} less, +/- {2 * aura['lead_se']:.1%} from random "
                   f"rolls and +/- {2 * aura['lead_effect_se']:.1%} from the measured effects on the group (two "
                   f"standard errors). Its armor keeps {aura['saved']:.0f} damage a pull off the others; without that "
                   f"the difference is {aura['lead_alone']:.1%}.")
        if aura.get("swapped"):
            yield row_line(f"{aura['pick']} after changing to it at the first global cooldown", aura["swapped"])
            seconds = aura.get("swap_seconds")
            yield ("Changing to it in combat pays from "
                   + (f"{seconds:g} s of pull left." if seconds is not None
                      else "no pull length: it is never worth a global cooldown."))
    turn = checks.get("turn")
    if turn:
        labels = ("Without Turn Undead", "Turn Undead first", "Turn Undead last",
                  f"Turn Undead under {LOW_HEALTH:.0%} health")
        yield (f"Turn Undead on another Undead enemy, {turn['pulls']} pulls with {turn['runs']} trials "
               f"each{typed_note(turn)}: "
               + ("left out." if turn["place"] is None else f"{turn['place']}."))
        for label, r in zip(labels, turn["rows"]):
            yield row_line(label, r)
