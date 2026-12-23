"""What cooldown_planner.py's report says to do with each long cooldown, and how sure that is.

Two ways of playing the same visits are judged twice. The paired error over the visits says whether a difference is real
(run_trials.verdict). The build's own margins say whether it is large enough to change what the game shows: it calls two
orders tied on survival within 2% of the lowest cost (survival_cost.safe_rows) and then on threat and damage within 8%
(live_encounters.select)."""
import math

from model.gear_limits import TAKEN_TOLERANCE
from pipeline import run_trials, survival_cost
from pipeline.live_encounters import TOLERANCE
from research import cooldown_spends as cs

ps = cs.ps
# The ways that an answer can name, the simplest first: the cue as the addon has it, a cue with nothing learned, one
# learned share for every pull, which is what a cue holds (E.RUNGS in Emergency.lua), and one for each number of
# attackers.
SIMPLEST = ("cue", "on cooldown", "one limit", "fitted")
# Each measure's sign for "more is better" and the share of the better value within which the build calls two ways tied.
MARGINS = (("survival", -1, TAKEN_TOLERANCE), ("threat", 1, TOLERANCE), ("dealt", 1, TOLERANCE))
HEALER = ("The healer of this study never dies and never runs out of mana. The 20% cue was chosen on pulls with and "
          "without a healer. Without one it prevented 25.0 deaths per 100 pulls and 40% prevented 20.7 "
          "(docs/archive/validation/2026-12-15.md, "
          '"Defensive cooldowns and self-heals"). So a gain at a higher share here does not settle the cue.')


def _build(both, several):
    """("better", "worse" or "tied", the measure that decided) for `mine` against `base` by the build's margins. A
    difference inside its paired error is a tie too."""
    for measure, sign, margin in MARGINS:
        mean, error = run_trials.paired(both, [1.0], "mine", "base", measure)
        values = [sum(t[measure] for t in both[0]["played"][k]) / len(both[0]["played"][k]) for k in ("mine", "base")]
        best = min(values) if sign < 0 else max(values)
        if several and abs(mean) > max(2 * error, margin * abs(best)):
            return "better" if sign * mean > 0 else "worse", measure
    return "tied", None


def versus(mine, base):
    """One way against another on the visits that both can play. mine, base: the totals of each visit, None where a way
    has no rule. change: {measure: (mean, standard error over the visits)}. share: the saving as a share of base's
    survival cost. better, worse: run_trials.verdict. build: the same by the build's margins. decides: the measure that
    either verdict rests on. One visit has no error and decides nothing."""
    pairs = [(a, b) for a, b in zip(mine, base, strict=True) if a and b]
    both = [dict(played=dict(mine=[a for a, _ in pairs], base=[b for _, b in pairs]))]
    several = len(pairs) > 1

    def change(measure):
        mean, error = run_trials.paired(both, [1.0], "mine", "base", measure)
        return mean, error if several else None
    better, worse = (several and run_trials.verdict(both, [1.0], *order)[0] for order in (("mine", "base"), ("base", "mine")))
    changes = {measure: change(measure) for measure in pairs[0][0]}
    build, measure = _build(both, several)
    cost, error = changes["survival"]
    if measure is None:
        measure = "survival" if error is None or abs(cost) > 2 * error else "threat"
    spent = sum(b["survival"] for _, b in pairs) / len(pairs)
    return dict(visits=len(pairs), change=changes, share=-cost / spent if spent else 0.0, better=better, worse=worse,
                build=build, decides=measure)


def without_best(mine, base, names):
    """versus() without the visit that helps `mine` the most on the measure that decides, with that visit's name. None
    with fewer than two visits."""
    pairs = [(a, b, name) for a, b, name in zip(mine, base, names, strict=False) if a and b]
    if len(pairs) < 2:
        return None
    measure = versus(mine, base)["decides"]
    sign = -1 if measure == "survival" else 1
    best = max(range(len(pairs)), key=lambda i: sign * (pairs[i][0][measure] - pairs[i][1][measure]))
    rest = [pair for i, pair in enumerate(pairs) if i != best]
    return dict(versus([a for a, *_ in rest], [b for _, b, _ in rest]), visit=pairs[best][2])


def pick(totals):
    """The way that an answer names, None to keep the habit. totals: {way: the totals of each visit}.

    The fitted rule has to beat the habit beyond the paired error, and the build's margins must not put it behind the
    habit, as they do when a small saving costs too much threat. Of the ways that pass both, the answer is the simplest
    that no richer one beats by the build's margins. One comparison for each cooldown decides whether anything beats the
    habit, because the best of several ways on the same visits looks better than it is."""
    ways = [way for way in SIMPLEST if way in totals]
    against = {way: versus(totals[way], totals["habit"]) for way in ways}
    real = {way for way, row in against.items() if row["better"] and row["build"] != "worse"}
    if "fitted" not in real:
        return None
    return next(way for i, way in enumerate(ways) if way in real
                and not any(versus(totals[richer], totals[way])["build"] == "better" for richer in ways[i + 1:]))


# ----- the price of an immunity -----

def break_even(row):
    """What cancels an immunity's saving: (how many times the price charged for the group's damage, in how many uses one
    death of another member at survival_cost.DEATH_COST). None without a saving, a charge or a use more."""
    saved, charged, uses = -row["change"]["survival"][0], row["change"]["turned"][0], row["change"]["uses"][0]
    if min(saved, charged, uses) <= 0:
        return None
    return 1 + saved / charged, survival_cost.DEATH_COST * uses / saved


def _holds(rest, measure):
    """Whether the gain in survival or threat is still beyond the paired error without the visit that helps the most."""
    mean, error = rest["change"][measure]
    return error is not None and (-mean if measure == "survival" else mean) > 2 * error


def doubts(row, windows):
    """Why an immunity's saving is not clear, in words. Empty when it is. More threat does not count, because the group
    pays for the immunity.

    No price covers the death of another member, so the logs must show fewer deaths than would cancel the saving. That
    takes at least as many logged uses as the saving allows for one death (a judgement). windows:
    cooldown_windows.check."""
    out = []
    if row["build"] != "better" or row["decides"] != "survival":
        out.append(f"its survival cost ties with the habit's by the build's margins ({TAKEN_TOLERANCE:.0%} or the error)")
    rest = row["without"]
    if rest and rest["visits"] < 2:
        out.append(f"without {rest['visit']}, which helps it most, one visit is left and gives no error")
    elif not (rest and _holds(rest, "survival")):
        out.append(f"without {rest['visit']}, which helps it most, it is inside the error "
                   f"({change(rest['change']['survival'], scale=-1)})" if rest else "one visit gives no error")
    cancels = break_even(row)
    if cancels and windows["uses"] < cancels[1] * max(1, windows["deaths"]):
        out.append(f"no price covers another member's death, one in {cancels[1]:.0f} uses would cancel the saving, and "
                   f"in the {windows['uses']} uses in a group that the logs show {windows['deaths'] or 'no'} others "
                   "died")
    return out


def by_chance(visits, rules):
    """(The chance that a rule worth nothing still beats the habit beyond the paired error, the chance that at least one
    of `rules` such rules does), for differences over the visits that spread normally and rules that don't depend on
    each other. A rule passes on survival, or on threat where survival ties."""
    freedom = visits - 1
    if freedom < 1:
        return 0.0, 0.0
    # Student's t: the area under its density from 0 to 2 standard errors, by 1,000 steps.
    scale = math.exp(math.lgamma((freedom + 1) / 2) - math.lgamma(freedom / 2)) / math.sqrt(freedom * math.pi)
    inside = sum((1 + ((k + 0.5) / 500) ** 2 / freedom) ** (-(freedom + 1) / 2) for k in range(1000)) / 500
    beyond = 0.5 - scale * inside
    one = beyond + (1 - 2 * beyond) * beyond
    return one, 1 - (1 - one) ** rules


# ----- in words -----

def change(pair, places=2, scale=1.0):
    """A mean change with two standard errors, which one visit lacks."""
    mean, error = pair
    if not mean and not error:
        return "0"
    text = f"{mean * scale:+,.{places}f}"
    return text if error is None else f"{text} ± {2 * error * abs(scale):,.{places}f}"


def percent(value, places=1):
    """A share in percent. Rounded first, and 0.0 added, so that a small negative share does not print as -0%."""
    return f"{round(100 * value, places) + 0.0:.{places}f}%"


def verdict(row):
    """What the paired error says, and whether survival or threat decided it."""
    cost, error = row["change"]["survival"]
    if error is None:
        return "-"
    if not (row["better"] or row["worse"]):
        return "no difference beyond the error"
    if abs(cost) > 2 * error:
        return "better survival" if row["better"] else "worse survival"
    return f"survival tied, {'more' if row['better'] else 'less'} threat"


def shown(row):
    """What the build's margins say."""
    if row["change"]["survival"][1] is None:
        return "-"
    if row["build"] == "tied":
        return "tied"
    if row["decides"] == "survival":
        return f"{row['build']} survival"
    return f"{'more' if row['build'] == 'better' else 'less'} {dict(threat='threat', dealt='damage')[row['decides']]}"


def spend_text(limits, signal):
    """When a rule with a limit for each band of attackers spends, in words."""
    if signal == "attackers":
        limit, = limits
        return ("never" if limit is None else "as soon as it is ready" if limit <= 1 else
                f"when {limit} or more enemies attack you")
    if len(set(limits)) == 1:
        limit = limits[0]
        return ("never" if limit is None else "as soon as it is ready" if limit >= 1 else
                f"when your {signal} is under {limit:.0%}")
    parts = ("not at all" if limit is None else "at once" if limit >= 1 else f"under {limit:.0%}" for limit in limits)
    return f"by your {signal}, " + ", ".join(
        f"{part} with {band}" for part, band in zip(parts, ("one attacker", "2-4", "5 or more"), strict=True))


def _figures(row):
    return (f"({change(row['change']['survival'], scale=-1)} pools a visit, {percent(row['share'])} of the cost, "
            f"threat {change(row['change']['threat'], 0)})")


def _result(row):
    found = {"better survival": "saved survival cost against the habit", "worse survival": "cost survival against the habit",
             "survival tied, more threat": "was as safe as the habit and made more threat",
             "survival tied, less threat": "was as safe as the habit and lost threat"}.get(
                 verdict(row), "changed nothing beyond the error")
    return f"{found} {_figures(row)}"


def _rest(row):
    """The saving, or the threat where that decided, without the visit that helps the most."""
    rest = row["without"]
    if not rest:
        return ""
    measure = "survival" if row["decides"] == "survival" else "threat"
    if measure == "survival":
        text = f"it saves {change(rest['change']['survival'], scale=-1)}"
    else:
        text = f"it makes {change(rest['change']['threat'], 0)} threat"
    if rest["visits"] < 2:
        return f" Without {rest['visit']}, which helps it most, {text}. One visit gives no error."
    return f" Without {rest['visit']}, which helps it most, {text}{'' if _holds(rest, measure) else ', which is inside the error'}."


def _richer(ways, way):
    """The richer way that saved the most beyond the answer. The build calls the two tied, or it would be the answer."""
    rows = {other: versus(ways[other]["by_visit"], ways[way]["by_visit"]) for other in SIMPLEST[SIMPLEST.index(way) + 1:]
            if other in ways}
    rows = {other: row for other, row in rows.items() if row["better"] and row["decides"] == "survival"}
    if not rows:
        return ""
    best = min(rows, key=lambda other: rows[other]["change"]["survival"][0])
    return (f' "{best}" saved {change(rows[best]["change"]["survival"], scale=-1)} more than that '
            f"({percent(rows[best]['share'])} of the cost), which the build calls a tie.")


def _learned(found, way):
    """The limits that earned the saving, which differ from the ones for the next visit."""
    if way == "fitted":
        return " Each visit was played with the limits learned before it, which are listed below."
    if way != "one limit":
        return ""
    used = {row[way]["limits"][0] for row in found["limits"] if way in row}
    levels = ["never" if level is None else "at once" if level >= 1 else f"{level:.0%}"
              for level in sorted(used, key=lambda level: -1 if level is None else level)]
    span = levels[0] if len(levels) == 1 else f"from {levels[0]} to {levels[-1]}"
    return f" Each visit was played with the limit learned before it, {span}."


def advice(name, found, windows):
    """One cooldown in plain words. found: its part of the planner's document, with the `answer` that pick() chose.
    windows: cooldown_windows.check. An immunity keeps the habit while doubts() has a reason."""
    ways, way = found["ways"], found["answer"]
    note = f" {HEALER}" if name == ps.LAY_ON_HANDS else ""
    if not way:
        others = [w for w in ways if w not in ("habit", "never", "fitted", "route known", "hindsight") and ways[w]["better"]]
        named = ", ".join(f'"{w}"' for w in others)
        fitted = ways["fitted"]
        if fitted["change"]["survival"][1] is None:
            return (f"{name}: keep the habit. Only one visit had an earlier one to learn from, so the fitted rule has "
                    f"no error {_figures(fitted)}.{note}")
        behind = (" The build's margins put it behind the habit on "
                  f"{dict(dealt='damage').get(fitted['decides'], 'threat')}."
                  if fitted["better"] and fitted["build"] == "worse" else "")
        return (f"{name}: keep the habit. The fitted rule {_result(fitted)}.{behind}"
                + (f" On the same visits {named} beat the habit, but picked afterwards, so test that on new visits "
                   "first."
                   if others else "") + note)
    row = ways[way]
    cancels = break_even(row) if name in ps.IMMUNITY else None
    price = (f" The saving is gone at {cancels[0]:.1f} times the price charged for the group's damage." if cancels else "")
    if name in ps.IMMUNITY and (why := doubts(row, windows)):
        return (f'{name}: keep the habit. The simplest rule that no richer one beats ("{way}") {_result(row)}, but not '
                f"clearly: {'; '.join(why)}.{price}{_richer(ways, way)}")
    how = spend_text((found["next"].get(way) or found["rules"].get(way))["limits"], found["signal"])
    text = f"{name}: spend it {how}." if row["build"] == "better" else \
        f"{name}: spending it {how} is a little better than the habit."
    text += f' That rule ("{way}") {_result(row)}.'
    if row["build"] != "better":
        margin = (f"{TAKEN_TOLERANCE:.0%} of the cost" if row["decides"] == "survival" else f"{TOLERANCE:.0%} of the threat")
        text += (f" That is real, but the build calls two ways tied within {margin}, so it is too small to change what "
                 "the game shows.")
    return text + _rest(row) + _learned(found, way) + _richer(ways, way) + price + note
