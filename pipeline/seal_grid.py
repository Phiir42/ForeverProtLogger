"""The seal grid contract shared by the event simulator and RotationAdvice.lua."""
from itertools import product


LIVE_BANDS = tuple(range(10, 101, 10))
LIVE_SECONDS = tuple(range(5, 71, 5))
LIVE_MANA_MARGIN = .01  # Fraction of maximum mana the alternative must retain above Fury.


def encode(plan):
    """One ASCII character per choice in RotationAdvice.lua's Fury, mana, seconds order."""
    rows = plan["live_rows"]
    keys = [(r["up"], r["percent"], r["seconds"]) for r in rows]
    if keys != list(product((False, True), LIVE_BANDS, LIVE_SECONDS)):
        raise ValueError("Seal choices must cover the ordered mana and duration grid")
    codes = {"Fury": "F", "Crusader": "C", "Wisdom": "W", "Hold": "H", "Late": "L"}
    return "".join(codes[r["best"]] if r["stable"] else "F" for r in rows)


def history_report(plans):
    lines = ["", "## In-game seal choices by enemy", "",
             "The event simulator uses one level-weighted enemy and the group healer at each duration. "
             "Counts include projected encounters. The single-run comparison above is diagnostic only. "
             "A missing band has no in-combat seal table. Between sampled values all surrounding choices must agree.",
             "", "F means Fury, C Crusader, W Wisdom, H Hold and L Late. A change from Fury must keep at least "
             "1% more of maximum mana and win again on independent seeds. Wisdom must also win at half returns."]
    for label, plan in plans.items():
        codes = iter(encode(plan))
        lines += ["", f"### {label} ({plan['pulls']} encounters)", "",
                  "| Fury active | Mana | " + " | ".join(f"{s}s" for s in LIVE_SECONDS) + " |",
                  "|---|---|" + "---|" * len(LIVE_SECONDS)]
        for up, pct in product(("No", "Yes"), LIVE_BANDS):
            lines.append(f"| {up} | {pct}% | " + " | ".join(next(codes) for _ in LIVE_SECONDS) + " |")
    return "\n".join(lines) + "\n"
