"""Draw the report of research/flip_maps.py as one offline HTML page, readable in light and dark mode.

A chart shows how far today's pick is ahead of each rival in survival and in net threat over the tested values of one
assumption. An item's chart has its value in place of survival. The strip under it holds the recorded range, today's
value and the flips. Colors are the first three slots of a palette checked for color-blind readers on both surfaces, so
a chart draws at most three rivals.
"""
from html import escape
import json
import math
from statistics import fmean

from research import flip_report as fr

DRAWN = 3
LETTERS = "ABCDEFGH"
# A chart's places in SVG units. The two panels share the values' axis under the strip, and the flips' values stand
# between the panels and the strip, at least LABEL apart.
WIDTH, HEIGHT = 360, 294
LEFT, RIGHT = 44, 336
PLACES = (26, 128), (150, 216)
LABELS, STRIP, TICKS, UNIT = 233, 244, 266, 285
LABEL = 46

STYLE = """
* {box-sizing:border-box}
:root {color-scheme:light dark; --plane:#f9f9f9; --surface:#ffffff; --ink:#191919; --muted:#666666; --grid:#e7e7e7;
  --axis:#c2c2c2; --tie:#efefef; --range:#b5b5b5; --border:rgba(11,11,11,.12); --s1:#257de0; --s2:#f47230;
  --s3:#00b894}
@media (prefers-color-scheme:dark) {
  :root {--plane:#0b0b0b; --surface:#191919; --ink:#efefef; --muted:#9c9c9c; --grid:#303030; --axis:#474747;
    --tie:#292929; --range:#6b6b6b; --border:rgba(255,255,255,.12); --s1:#338ced; --s2:#e76624; --s3:#00a888}
}
body {margin:0; background:var(--plane); color:var(--ink); font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
main {max-width:1240px; margin:auto; padding:32px 24px 64px}
h1 {font-size:28px; line-height:1.25; font-weight:650; margin:0 0 12px}
h2 {font-size:20px; font-weight:650; margin:0 0 6px}
h3 {font-size:15px; font-weight:650; margin:22px 0 6px}
p {margin:0 0 10px; max-width:88ch}
a {color:inherit; text-underline-offset:3px}
a:focus-visible,summary:focus-visible,svg:focus-visible {outline:2px solid var(--s1); outline-offset:2px}
section {background:var(--surface); border:1px solid var(--border); border-radius:10px; padding:22px 24px;
  margin-top:20px}
.note,figcaption span,.legend {color:var(--muted); font-size:13.5px}
.scroll {overflow-x:auto; margin:12px 0}
table {border-collapse:collapse; font-size:13.5px; font-variant-numeric:tabular-nums}
th,td {padding:7px 14px 7px 0; border-bottom:1px solid var(--grid); text-align:left; vertical-align:top}
th {font-weight:600; color:var(--muted)}
tbody th {color:var(--ink)}
td.n {text-align:right; white-space:nowrap}
thead th.n {text-align:right}
.matrix th {white-space:nowrap}
.matrix th,.matrix td {padding-right:11px}
.matrix td:nth-child(2) {min-width:170px}
.matrix svg {display:block; width:84px; height:12px; margin-bottom:2px}
.matrix span {display:block; color:var(--muted)}
.matrix .inside {color:var(--ink); font-weight:650}
.legend {display:flex; flex-wrap:wrap; gap:6px 20px; margin:16px 0 4px; padding:0; list-style:none}
.legend li {display:flex; align-items:center; gap:7px}
.legend svg {flex:none}
.charts {display:grid; grid-template-columns:repeat(auto-fill,minmax(320px,1fr)); gap:26px 28px; margin-top:14px}
figure {margin:0; display:flex; flex-direction:column}
figcaption {flex:1; margin-bottom:4px}
figcaption b,figcaption span {display:block}
figcaption b {font-weight:600}
.chart {display:block; width:100%; height:auto; touch-action:pan-y}
text {font:11px system-ui,-apple-system,"Segoe UI",sans-serif; fill:var(--muted); font-variant-numeric:tabular-nums;
  paint-order:stroke; stroke:var(--surface); stroke-width:3px; stroke-linejoin:round}
text.strong {fill:var(--ink); font-weight:600}
.a {--c:var(--s1)} .b {--c:var(--s2)} .c {--c:var(--s3)}
.grid {stroke:var(--grid)} .zero {stroke:var(--axis)}
.tie {fill:var(--tie)} .range {fill:var(--range)}
.band {fill:var(--c); opacity:.15}
.line {fill:none; stroke:var(--c); stroke-width:2; stroke-linejoin:round; stroke-linecap:round}
.dot {fill:var(--c); stroke:var(--surface); stroke-width:2}
.span {stroke:var(--ink); stroke-width:1.5} .flip {stroke:var(--muted); stroke-width:1.5; stroke-dasharray:6 4}
.mark {fill:var(--ink); stroke:var(--surface); stroke-width:2}
.maybe {fill:var(--surface); stroke:var(--ink); stroke-width:1.5}
.today {fill:var(--surface); stroke:var(--ink); stroke-width:2}
.cross {stroke:var(--muted); visibility:hidden}
summary {cursor:pointer; font-weight:600; margin-top:18px}
#tip {position:fixed; z-index:2; pointer-events:none; background:var(--surface); color:var(--ink); font-size:13px;
  border:1px solid var(--border); border-radius:8px; box-shadow:0 4px 16px rgba(0,0,0,.18); padding:9px 12px;
  max-width:300px}
#tip b {font-weight:650; color:var(--ink)} #tip div {color:var(--muted)}
#tip i {display:inline-block; width:14px; height:2px; background:var(--c); vertical-align:middle; margin-right:6px}
@media (max-width:640px) {main {padding:18px 12px 40px} section {padding:16px 14px}}
"""

# The page loads nothing from anywhere and sends nothing.
POLICY = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; "
          "form-action 'none'")

SCRIPT = """
const charts = JSON.parse(document.getElementById("data").textContent);
const tip = document.getElementById("tip");
const line = (tag, text, parent = tip) => {
  const made = document.createElement(tag); made.textContent = text; parent.append(made); return made; };
document.querySelectorAll("svg.chart").forEach((svg, n) => {
  const {x, today, what, rows} = charts[n], cross = svg.querySelector(".cross"), width = svg.viewBox.baseVal.width;
  let at = today;
  const hide = () => { tip.hidden = true; cross.style.visibility = "hidden"; };
  const show = i => {
    at = i;
    cross.setAttribute("x1", x[i]); cross.setAttribute("x2", x[i]); cross.style.visibility = "visible";
    tip.replaceChildren();
    line("b", rows[i].value);
    line("div", rows[i].wins);
    for (const [slot, name, first, threat] of rows[i].leads) {
      const row = line("div", "");
      row.className = slot;
      row.append(document.createElement("i"));
      line("b", first, row);
      row.append(" " + what + ", ");
      line("b", threat, row);
      row.append(" net threat" + (name ? " over " + name : ""));
    }
    line("div", rows[i].runs);
    tip.hidden = false;
    const box = svg.getBoundingClientRect(), left = box.left + x[i] / width * box.width;
    const wide = tip.offsetWidth, room = left + 14 + wide < innerWidth;
    tip.style.left = Math.max(4, room ? left + 14 : left - 14 - wide) + "px";
    tip.style.top = Math.max(4, Math.min(box.top + 20, innerHeight - tip.offsetHeight - 8)) + "px";
  };
  svg.addEventListener("pointermove", event => {
    const box = svg.getBoundingClientRect(), px = (event.clientX - box.left) / box.width * width;
    show(x.reduce((best, v, i) => Math.abs(v - px) < Math.abs(x[best] - px) ? i : best, 0));
  });
  svg.addEventListener("pointerleave", hide);
  svg.addEventListener("focus", () => { if (svg.matches(":focus-visible")) show(at); });
  svg.addEventListener("blur", hide);
  svg.addEventListener("keydown", event => {
    const step = {ArrowLeft: -1, ArrowRight: 1}[event.key];
    if (step) { event.preventDefault(); show(Math.max(0, Math.min(x.length - 1, at + step))); }
    if (event.key === "Escape") hide();
  });
});
"""


class Scale:
    """A straight-line map from values to places. held() keeps a place inside the axis."""

    def __init__(self, values, places):
        (self.low, self.high), (self.start, self.end) = values, places

    def __call__(self, value):
        span = (self.high - self.low) or 1.
        return self.start + (value - self.low) / span * (self.end - self.start)

    def held(self, value):
        return self(min(self.high, max(self.low, value)))


def ticks(low, high, count):
    """Round values inside an axis, at least two, a step of 1, 2, 2.5 or 5 times a power of ten apart."""
    for n in range(count, 40):
        raw = (high - low) / n
        power = 10 ** math.floor(math.log10(raw))
        step = next(s * power for s in (1, 2, 2.5, 5, 10) if s * power >= raw * (1 - 1e-9))
        first = math.ceil(low / step - 1e-9)
        made = [(first + i) * step for i in range(int(high / step + 1e-9) - first + 1)]
        if len(made) >= 2:
            return made
    return [low, high]


def tick_text(value, made):
    step = made[1] - made[0]
    digits = next(d for d in range(7) if abs(round(step, d) - step) < 1e-9 * max(1., step))
    return f"{value:,.{digits}f}"


def _f(value):
    return f"{value:.1f}"


def _line(name, x1, y1, x2, y2):
    return f'<line class="{name}" x1="{_f(x1)}" y1="{_f(y1)}" x2="{_f(x2)}" y2="{_f(y2)}"/>'


def _text(x, y, text, anchor="middle", name=""):
    kind = f" class={name}" if name else ""
    return f'<text x="{_f(x)}" y="{_f(y)}" text-anchor="{anchor}"{kind}>{escape(text)}</text>'


def _diamond(x, y, r, name):
    corners = "L".join(f"{_f(px)} {_f(py)}" for px, py in ((x, y - r), (x + r, y), (x, y + r), (x - r, y)))
    return f'<path class="{name}" d="M{corners}Z"/>'


# What a chart holds


def panels(choice):
    """(field of a lead, title, what one is shown as, unit) of a chart's two panels."""
    first = ("worth", "Lead in points of Stamina", 1, "") if choice["kind"] == "gear" else (
        "survival", "Lead in survival", 100, "%")
    return first, ("threat", "Lead in net threat", 100, "%")


def bounds(lead, part):
    """The ends of a lead's error band: two standard errors, or the interval of an item's value."""
    if part == "worth":
        return lead["worth_low"], lead["worth_high"]
    error = 2 * (math.hypot(lead["survival_se"], lead["effect_se"]) if part == "survival" else lead[f"{part}_se"])
    return lead[part] - error, lead[part] + error


def drawn(choice):
    """{option: its slot} of the rivals the charts show: the DRAWN closest ones, in the order of the options."""
    rivals = [i for i, lead in enumerate(choice["leads"]) if lead]
    near = sorted(rivals, key=lambda i: (fr.CLOSEST.index(choice["reasons"][i]),
                                         choice["leads"][i].get("survival", 0.)))
    return {i: "abc"[n] for n, i in enumerate(sorted(near[:DRAWN]))}


def scaled(choice):
    """The maps of a choice whose assumption has a scale with something to draw."""
    return [m for m in choice["maps"] if "flips" in m]


def _span(choice, part, rivals):
    """The axis of a panel, the same in every chart of a choice: every lead with its error, and 0."""
    found = [0.]
    for m in scaled(choice):
        for s in m["settings"]:
            for i in rivals:
                lead = s["leads"][i]
                if lead and part in lead:
                    found += bounds(lead, part)
    low, high = min(found), max(found)
    room = .06 * (high - low) or .01
    return low - room, high + room


def tied(part, margin):
    """The least and the largest lead that a rule's margin ties. The rules take it from the better option, the one with
    the lower cost or the higher threat, and a lead is a share of the rival's value."""
    return -margin, margin / (1 + margin if part == "survival" else 1 - margin)


def _panel(choice, m, rivals, x, panel, place, tie):
    """One panel: the lead over each rival with its error band, on the shared axis of the choice."""
    part, title, unit, suffix = panel
    low, high = _span(choice, part, rivals)
    y = Scale((low, high), (place[1], place[0]))
    out = []
    if tie:
        bottom, top = (y.held(end) for end in tied(part, tie))
        out.append(f'<rect class="tie" x="{LEFT}" y="{_f(top)}" width="{RIGHT - LEFT}" height="{_f(bottom - top)}"/>')
    made = ticks(unit * low, unit * high, 4)
    for t in made:
        out += [_line("zero" if abs(t) < 1e-9 else "grid", LEFT, y(t / unit), RIGHT, y(t / unit)),
                _text(LEFT - 6, y(t / unit) + 4, tick_text(t, made) + suffix, "end")]
    ends: list[tuple[float, str]] = []
    for i, slot in rivals.items():
        points = [(x(s["value"]), s["leads"][i]) for s in m["settings"] if s["leads"][i] and part in s["leads"][i]]
        lower, upper = ([(px, y(bounds(lead, part)[end])) for px, lead in points] for end in (0, 1))
        edge = "L".join(f"{_f(px)} {_f(py)}" for px, py in [*upper, *lower[::-1]])
        path = "L".join(f"{_f(px)} {_f(y(lead[part]))}" for px, lead in points)
        out += [f'<path class="band {slot}" d="M{edge}Z"/>', f'<path class="line {slot}" d="M{path}"/>']
        out += [f'<circle class="dot {slot}" cx="{_f(px)}" cy="{_f(y(lead[part]))}" r="4"/>' for px, lead in points]
        ends.append((y(points[-1][1][part]), slot))
    if len(rivals) > 1:
        ends.sort()
        out += [_text(RIGHT + 14, at + 4, slot.upper(), "middle", "strong")
                for at, (_, slot) in zip(apart([at for at, _ in ends], 12, place), ends, strict=True)]
    return [*out, _text(LEFT, place[0] - 7, title, "start")]


def apart(places, gap, limits):
    """The places of labels in their order, moved until each two are `gap` apart and all lie within the limits. Labels
    that are too close stand in a row around the mean of their places."""
    def middle(group):
        half = (len(group) - 1) / 2 * gap
        return min(limits[1] - half, max(limits[0] + half, fmean(group)))

    def close(a, b):
        return middle(b) - middle(a) < (len(a) + len(b)) / 2 * gap
    groups: list[list[float]] = []
    for place in places:
        groups.append([place])
        while len(groups) > 1 and close(*groups[-2:]):
            groups[-2:] = [groups[-2] + groups[-1]]
    return [middle(g) + (k - (len(g) - 1) / 2) * gap for g in groups for k in range(len(g))]


def axis(m):
    """The ends of a chart's horizontal axis: it holds every tested value and the recorded range."""
    values = [s["value"] for s in m["settings"]]
    return min(values[0], m["covered"][0]), max(values[-1], m["covered"][1])


def _strip(m, x, y, flips, r=5.5):
    """The recorded range, today's value and the flips with their intervals on one line. An interval that goes past the
    tested values ends at the last of them. A flip that hardly any redraw repeats has none."""
    low, high = map(x, m["covered"])
    tested = dict(under=m["settings"][0]["value"], over=m["settings"][-1]["value"])
    out = [_line("zero", x.start, y, x.end, y),
           f'<rect class="range" x="{_f(low)}" y="{_f(y - 3)}" width="{_f(max(3., high - low))}" height="6" rx="3"/>']
    for f in flips:
        if f["low"] != f["high"]:
            out.append(_line("span", *(at for end in (f["low"], f["high"]) for at in (x(tested.get(end, end)), y))))
    out.append(f'<circle class="today" cx="{_f(x(m["today"]))}" cy="{_f(y)}" r="{_f(r - 1.5)}"/>')
    return out + [_diamond(x(f["value"]), y, r, "mark" if f["reach"] == "inside" else "maybe")
                  for f in flips]


def _measured(m):
    """The flips that the measured rows show. The others are only within the error, which the caption says."""
    return [f for f in m["flips"] if f["value"] is not None]


def chart(report, choice, m, rivals):
    a = report["assumptions"][m["assumption"]]
    x = Scale(axis(m), (LEFT + 8, RIGHT - 8))
    ties = report["ties"] if choice["kind"] in fr.TIED else {}
    found = _measured(m)
    places = [x(f["value"]) for f in found]
    body = [*(_line("flip", place, PLACES[0][0], place, LABELS - 11) for place in places),
            *(line for panel, place in zip(panels(choice), PLACES, strict=True)
              for line in _panel(choice, m, rivals, x, panel, place, ties.get(panel[0]))),
            *(_text(at, LABELS, fr.number(f["value"], a), "middle", "strong")
              for at, f in zip(apart(places, LABEL, (LEFT + LABEL / 2, RIGHT)), found, strict=True)),
            *_strip(m, x, STRIP, found)]
    made = ticks(*axis(m), 5)
    body += [_text(x(t), TICKS, tick_text(t, made)) for t in made]
    body += [_text((LEFT + RIGHT) / 2, UNIT, a["unit"]), _line("cross", LEFT, PLACES[0][0], LEFT, STRIP)]
    words = f"{choice['title']}. {a['title']}: {fr.flips_text(choice, a, m)}. The values are in the table below."
    return (f'<svg class="chart" viewBox="0 0 {WIDTH} {HEIGHT}" role="img" tabindex="0" aria-label="{escape(words)}">'
            f'{"".join(body)}</svg>')


def readout(report, choice, m, rivals):
    """What the tooltip says at each tested value."""
    a = report["assumptions"][m["assumption"]]
    values = [s["value"] for s in m["settings"]]
    x = Scale(axis(m), (LEFT + 8, RIGHT - 8))
    several = len(rivals) > 1
    what, text = fr.lead_columns(choice)[0]
    return dict(x=[round(x(v), 1) for v in values], today=values.index(m["today"]), what=what, rows=[dict(
        value=fr.measured(s["value"], a),
        wins=f"{fr.capital(fr.named(choice['options'][s['picked']]))} wins",
        leads=[[slot, fr.named(choice["options"][i]) if several else "", text(s["leads"][i]),
                fr.threat_lead(s["leads"][i])] for i, slot in rivals.items() if s["leads"][i]],
        runs=f"{s['runs']} runs a pull") for s in m["settings"]])


# Tables


def _table(head, rows, numbers=(), name=""):
    """An HTML table from plain text. numbers holds the columns to align right."""
    def cell(tag, i, text):
        right = " class=n" if i in numbers else ""
        return f"<{tag}{right}>{escape(str(text))}</{tag}>"
    return (f'<div class="scroll"><table{f" class={name}" if name else ""}><thead><tr>'
            f'{"".join(cell("th", i, t) for i, t in enumerate(head))}</tr></thead><tbody>'
            + "".join("<tr>" + "".join(cell("td" if i else "th", i, t) for i, t in enumerate(row)) + "</tr>"
                      for row in rows) + "</tbody></table></div>")


def settings_table(report, choice):
    """Every tested value of every assumption with the lead over every rival."""
    rivals = [i for i, lead in enumerate(choice["leads"]) if lead]
    head, columns = ["Assumption", "Value", "Wins"], [*fr.lead_columns(choice), ("damage dealt", fr.damage_lead)]
    for i in rivals:
        over = "" if len(rivals) == 1 else f" over {fr.named(choice['options'][i])}"
        head += [f"{fr.capital(what)}{over}" for what, _ in columns]
    rows = []
    for m in choice["maps"]:
        a = report["assumptions"][m["assumption"]]
        for s in m["settings"]:
            row = [fr.SHORT[m["assumption"]], a["names"][s["name"]] if a["names"] else fr.number(s["value"], a),
                   fr.capital(fr.named(choice["options"][s["picked"]]))]
            for i in rivals:
                lead = s["leads"][i]
                row += [text(lead) for _, text in columns]
            rows.append([*row, s["runs"], "" if s["sure"] is None else fr.percent(s["sure"], 0)])
    head += ["Runs a pull", "Redrawn rolls with this winner"]
    return _table(head, rows, (1, *range(3, len(head))))


def matrix(report):
    """The summary: a strip for every choice and assumption, and the flips in words."""
    keys = list(report["assumptions"])
    out = ['<div class="scroll"><table class="matrix"><thead><tr><th>Choice</th><th>Wins today</th>',
           *(f"<th>{escape(fr.SHORT[k])}</th>" for k in keys), "</tr></thead><tbody>"]
    for n, c in enumerate(report["choices"]):
        pick = escape(fr.capital(fr.named(c["options"][c["picked"]])))
        pick += "".join(f"<span>{escape(text)}</span>" for text in (fr.today_lead(c), *fr.remarks(c)))
        out.append(f'<tr><th><a href="#c{n}">{escape(c["title"])}</a></th><td>{pick}</td>')
        maps = {m["assumption"]: m for m in c["maps"]}
        out += [f"<td>{_matrix_cell(report, c, maps[k])}</td>" for k in keys]
        out.append("</tr>")
    return "".join([*out, "</tbody></table></div>"])


def _matrix_cell(report, choice, m):
    a = report["assumptions"][m["assumption"]]
    if "flips" not in m:
        return "".join(f"<span>{escape(fr.capital(t))}</span>" for t in fr.situations(report, choice)) or (
            "<span>no flip</span>")
    left = "".join(f"<span>{escape(text)} not tested</span>" for text in fr.untested(a, m))
    if len(m["settings"]) == 1:
        return f"<span>nothing to vary</span>{left}"
    x = Scale(axis(m), (6, 106))
    words = "".join(f'<span{" class=inside" if held else ""}>{escape(text)}</span>'
                    for text, held in fr.stretches(choice, a, m))
    return (f'<svg viewBox="0 0 112 16" aria-hidden="true">{"".join(_strip(m, x, 8, _measured(m), 5))}</svg>'
            f'{words or "<span>no flip</span>"}{left}')


# The page


def _legend(report, choice, rivals):
    """The rivals' line keys and the marks every chart uses."""
    def key(body, words, width=26):
        return (f'<li><svg width="{width}" height="14" viewBox="0 0 {width} 14" aria-hidden="true">{body}</svg>'
                f'{escape(words)}</li>')
    pick, several = fr.named(choice["options"][choice["picked"]]), len(rivals) > 1
    out = [key(f'<rect class="band {slot}" x="0" y="1" width="26" height="12"/>'
               f'<path class="line {slot}" d="M1 7L25 7"/>',
               f"{slot.upper() + ': ' if several else ''}lead of {pick} over {fr.named(choice['options'][i])}")
           for i, slot in rivals.items()]
    if choice["kind"] in fr.TIED:
        # live_encounters.survival_only_reversal lies outside the zone that is drawn.
        margin = fr.percent(report["ties"]["threat"], 0)
        more = f", and the installed order stays up to {margin} behind on survival alone"
        out.append(key('<rect class="tie" x="0" y="1" width="26" height="12"/>',
                       f"counts as a tie{more if choice['kind'] == 'order' else ''}"))
    out += [key('<rect class="range" x="0" y="4" width="26" height="6" rx="3"/>', "recorded range"),
            key('<circle class="today" cx="7" cy="7" r="4"/>', "today", 14),
            key(_line("span", 0, 7, 26, 7) + _diamond(13, 7, 5.5, "mark"), "flip, with the random rolls' interval"),
            key(_diamond(7, 7, 5, "maybe"), "flip outside the recorded range", 14)]
    left = [fr.named(choice["options"][i]) for i, lead in enumerate(choice["leads"]) if lead and i not in rivals]
    if left:
        out.append(f"<li>In the table only: {escape(', '.join(left))}</li>")
    return f'<ul class="legend">{"".join(out)}</ul>'


def _section(report, n, choice, data):
    rivals = drawn(choice)
    out = [f'<section id="c{n}"><h2>{escape(choice["title"])}</h2><p>{escape(fr.headline(choice))}</p>']
    out += [f'<p class="note">{escape(note)}</p>'
            for note in (fr.installed_order(choice), fr.error_note(report, choice), fr.rolls_note(choice)) if note]
    if choice.get("by_band"):
        out.append('<p class="note">By pull size alone: ' + escape(", ".join(
            f"{fr.named(choice['options'][i])} with {band}" for band, i in choice["by_band"].items())) + ".</p>")
    head, rows = fr.options_table(choice)
    out += [_table(head, rows, range(1, len(head) - 1)), _legend(report, choice, rivals),
            '<div class="charts">']
    for m in scaled(choice):
        a = report["assumptions"][m["assumption"]]
        text = fr.capital(fr.flips_text(choice, a, m))
        out.append(f'<figure><figcaption><b>{escape(a["title"])}</b><span>{escape(text)}.</span>'
                   f'<span>{escape(fr.today_text(m, a))}</span></figcaption>')
        if len(m["settings"]) > 1:
            out.append(chart(report, choice, m, rivals))
            data.append(readout(report, choice, m, rivals))
        out.append("</figure>")
    out.append("</div>")
    for m in choice["maps"]:
        if "flips" not in m:
            out.append(_table(*fr.situation_table(choice, report["assumptions"][m["assumption"]], m)))
    out.append(f"<details><summary>All tested values</summary>{settings_table(report, choice)}</details></section>")
    return "".join(out)


def _reached(report):
    """The choices that change at values recorded pulls reach, those where only the error allows that, and the recorded
    values that no setting reaches."""
    def item(n, choice, made):
        held = f" (today's pick holds {fr.unsure(choice)})" if fr.unsure(choice) else ""
        return f'<li><a href="#c{n}">{escape(choice["title"])}</a>{held}: {escape(", ".join(made))}</li>'
    out = []
    for find, words in ((fr.inside, "Flips inside the recorded range"),
                        (fr.within_error, "No flip there, but one is within the error"),
                        (fr.not_tested, "Recorded values without trials")):
        found = [item(n, c, made) for n, c in enumerate(report["choices"]) if (made := find(report, c))]
        out.append(f"<h3>{words}</h3>" + (f"<ul>{''.join(found)}</ul>" if found else "<p>None.</p>"))
    return "".join(out)


def page(report):
    data: list[dict] = []
    sections = "".join(_section(report, n, c, data) for n, c in enumerate(report["choices"]))
    # A "<" inside the data can't end the script element.
    held = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    intro = "".join(f"<p>{escape(text)}</p>" for text in fr.intro(report))
    notes = "".join(f"<p>{escape(text)}</p>" for text in fr.notes(report))
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="{POLICY}">
<title>What would change the installed advice</title><style>{STYLE}</style></head><body><main>
<h1>What would change the installed advice</h1>{intro}
<section><h2>Summary</h2>{matrix(report)}{_reached(report)}</section>
{sections}
<section><h2>How to read this</h2>{notes}</section>
</main><div id="tip" role="status" hidden></div>
<script type="application/json" id="data">{held}</script><script>{SCRIPT}</script></body></html>
"""
