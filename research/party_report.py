"""Render a private party_validation JSON report as one offline HTML file."""
import argparse
from html import escape
import json
from pathlib import Path

from pipeline.generated import write_atomic


STYLE = """
* {box-sizing:border-box}
:root {color-scheme:dark; --bg:#0f151b; --panel:#171f28; --line:#303b47; --text:#ecf0f4;
  --muted:#afbed0; --gold:#f2c480; --hp:#68d6b2; --mana:#86c4ff}
body {margin:0; background:var(--bg); color:var(--text); font:15px/1.5 "Segoe UI",system-ui,sans-serif;
  font-variant-numeric:tabular-nums}
main {max-width:1440px; margin:auto; padding:32px 4vw}
h1 {font:36px/1.3 Georgia,serif; margin:4px 0 18px}
h2 {font-size:19px; font-weight:600; margin:0}
small {text-transform:uppercase; font-size:12px; font-weight:650; letter-spacing:1.6px; color:var(--gold)}
section,details {border:1px solid var(--line); border-radius:12px; background:var(--panel);
  padding:20px 24px; margin-bottom:18px}
p,span,label,output {font-size:14px; color:var(--muted)}
p {margin:8px 0 0}
.stats {display:grid; grid-template-columns:repeat(4,1fr); gap:16px}
strong,span {display:block}
strong {font-size:26px; color:var(--gold); font-weight:600}
.survival strong {color:#ffac9e}
.row {display:flex; align-items:center; flex-wrap:wrap; gap:14px}
output {margin-left:auto}
select,input {display:block; margin-top:4px; background:#202b36; border:1px solid #48586a;
  color:var(--text); border-radius:6px; font:inherit; padding:8px 12px; width:100%}
label {flex:1 1 168px}
input:focus,select:focus {outline:2px solid var(--gold)}
.scroll {overflow:auto; max-height:69vh; margin-top:14px}
table {width:100%; font-size:14px; border-collapse:separate; border-spacing:0; text-align:right; white-space:nowrap}
th,td {padding:12px 10px; border-bottom:1px solid var(--line)}
th {font-weight:600}
th:first-child {text-align:left; position:sticky; left:0; background:var(--panel); z-index:1}
thead th {position:sticky; top:0; background:#1f2b37; z-index:2; color:var(--muted)}
thead th:first-child {background:#1f2b37; z-index:3}
tbody tr:hover>* {background:#202b36}
td b {color:var(--hp); font-weight:600}
td:nth-child(3n) b {color:var(--mana)}
table span {font-size:12px; font-weight:400}
summary {color:var(--gold); cursor:pointer}
ul {padding-left:20px; color:var(--muted)}
#runs:not(.switch) .alternative,#runs.switch .baseline {display:none}
@media(max-width:780px) {
  main {padding:18px 12px}
  section,details {padding:16px}
  .stats {grid-template-columns:1fr 1fr}
  h1 {font-size:30px}
  th,td {padding:9px 7px}
  th:first-child {max-width:135px; white-space:normal; overflow-wrap:anywhere}
}
"""

SCRIPT = """
const byId = id => document.getElementById(id);
const rows = document.querySelectorAll("#runs tbody tr");
function update() {
  const query = byId("search").value.toLowerCase().trim();
  const kind = byId("scope").value, subset = byId("subset").value;
  let count = 0;
  for (const row of rows) {
    row.hidden = (kind && row.dataset.kind !== kind) || (subset && !row.classList.contains(subset))
      || !row.cells[0].textContent.toLowerCase().includes(query);
    if (!row.hidden) count++;
  }
  byId("count").textContent = count + " of " + rows.length + " runs";
  byId("empty").hidden = count > 0;
  byId("runs").classList.toggle("switch", byId("sample").value === "switch");
}
for (const element of document.querySelectorAll("select,input")) element.addEventListener("input", update);
update();
"""

CONTROLS = """
<div class="row"><h2>Run comparison</h2><output id="count" aria-live="polite"></output></div>
<div class="row">
<label>Runs<select id="scope"><option value="dungeon">Dungeons</option><option value="">All zones</option>
<option value="other">Other or unknown zones</option></select></label>
<label>Compare<select id="sample"><option value="model">Forecast accuracy</option>
<option value="switch">Attacks on loose enemies</option></select></label>
<label>Show<select id="subset"><option value="">All results</option>
<option value="gap">Missing history matches</option><option value="none">No paired pulls</option>
<option value="clear">Both cleared</option><option value="changed">Switched and cleared</option></select></label>
<label>Find a run<input id="search" type="search" placeholder="Zone or date"></label>
</div>
<div id="runs">
<p class="baseline">Time, damage and mana show the <b>log / forecast</b> means and the forecast's mean absolute error.
Time uses verified packs the forecast cleared. Damage and mana use all paired pulls with readings.</p>
<p class="alternative">Time, damage and mana show the <b>log / replay / switch</b> means on verified packs the replay
and the switch both cleared. Change is the switch mean minus the replay mean. This sample includes pulls where the
switch moved no attack.</p>
<p>History counts matched records out of saved pulls. Paired counts simulated pulls out of native pulls.
Deaths always show <b>log / forecast</b> totals across all paired pulls in the run.
Dynamic counts verified paired packs. Cleared counts packs the replay and the switch both cleared. Each measure has
its own sample size (n). A blank dash means no comparison.</p>
<div class="scroll" tabindex="0" role="region" aria-label="Run results">
<table><thead><tr><th>Zone and session</th><th>History</th><th>Paired</th><th>Deaths<span>Log / forecast</span></th>
<th>Dynamic</th><th>Cleared</th>
<th>Time (s)</th><th>Group damage (HP)</th><th>Healer mana spent</th></tr></thead><tbody>
"""


def _text(value):
    return escape(str(value))


def _metric(run, field, switch):
    # Time on a wipe is not a kill time.
    source = "complete_metrics" if switch else ("baseline_metrics" if field == "seconds" else "metrics")
    value = run.get(source, {}).get(field, {})
    n = value.get("n")
    style = "alternative" if switch else "baseline"
    fields = ("observed", "replay", "alternative") if switch else ("observed", "model")
    # Files saved before the replay was a trial of its own have nothing to compare the switch with.
    if not n or (switch and not run.get("complete")) or not value.keys() >= set(fields):
        return f'<td class="{style}">—</td>'
    digits = 2 if field == "seconds" else 1
    means = " / ".join(f"{value[key] / n:,.{digits}f}" for key in fields)
    error = f"Change {value['delta'] / n:+,.{digits}f}" if switch else f"Error {value['mae']:,.{digits}f}"
    return f'<td class="{style}">{means}<span><b>{error}</b> · n {_text(n)}</span></td>'


def _ratio(run, part, total):
    return f"{_text(run.get(part, 0))} / {_text(run[total])}" if run.get(total) else "—"


def _row(run):
    kind = "dungeon" if run.get("dungeon") else "other"
    flags = dict(gap=run.get("history_matched", 0) < run.get("history_rows", 0), none=not run.get("paired"),
                 clear=run.get("complete"), changed=run.get("changed_complete"))
    classes = " ".join(k for k, v in flags.items() if v)
    zone = _text(run.get("zone") or "Unknown zone")
    session = _text(run.get("session", "")).replace("T", " ", 1)
    history = _ratio(run, "history_matched", "history_rows")
    paired = _ratio(run, "paired", "pulls")
    deaths = run.get("metrics", {}).get("deaths", {})
    totals = f"{_text(deaths['observed'])} / {_text(deaths['model'])}" if deaths.get("n") else "—"
    outcomes = run.get("death_outcomes", {}).get("all", {})
    if outcomes.get("n"):
        totals += f"<span>{_text(outcomes['false'])} false · {_text(outcomes['missed'])} missed</span>"
    cells = "".join(_metric(run, field, switch) for switch in (False, True)
                    for field in ("seconds", "group_damage", "healer_spent"))
    return (f'<tr class="{classes}" data-kind="{kind}"><th scope="row">{zone}<span>{session}</span></th>'
            f'<td>{history}</td><td>{paired}</td><td>{totals}</td><td>{_text(run.get("dynamic", 0))}</td>'
            f'<td>{_text(run.get("complete", 0))}</td>{cells}</tr>')


def _counts(title, items):
    if not items:
        return ""
    entries = "".join(f"<li>{_text(key)} ({_text(n)})</li>" for key, n in items.items())
    return f"<h3>{title}</h3><ul>{entries}</ul>"


def _count(n, label):
    return f"{_text(n)} {label}" + ("" if n == 1 else "s")


def _death_table(outcomes):
    if not outcomes.get("all", {}).get("n"):
        return ""
    rows = []
    roles = (("all", "All players"), ("tank", "You"), ("healer", "Likely healer"), ("other", "Other players"))
    columns = ("matched", "false", "missed", "neither", "n")
    for role, name in roles:
        cells = "".join(f"<td>{_text(outcomes[role][key])}</td>" for key in columns)
        rows.append(f'<tr><th scope="row">{name}</th>{cells}</tr>')
    return f"""<p>Each comparison checks the same player in one pull. A false death appears only in the forecast.
A missed death appears only in the log.</p>
<div class="scroll" tabindex="0" role="region" aria-label="Deaths by role">
<table><thead><tr><th>Role</th><th>Matched deaths</th><th>False deaths</th><th>Missed deaths</th>
<th>No death in either</th><th>Comparisons</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>"""


def _survival(overall):
    metrics = overall.get("metrics", {})
    deaths, low = metrics.get("deaths", {}), metrics.get("tank_low_pct", {})
    if not deaths.get("n"):
        return ""
    health = (f"<div><strong>{low['mae']:.2f}</strong>Mean absolute error in your lowest health "
              f"in percentage points ({_count(low['n'], 'pull')})</div>" if low.get("n") else "")
    status = overall.get("status", {}).get("model", {})
    limits = ""
    if status:
        limits = (f"<p>The forecast had {_count(status.get('wipe', 0), 'wipe')} (no players left alive), "
                  f"{_count(status.get('unfinished', 0), 'unfinished fight')} (enemies still alive at the end) "
                  f"and {_count(status.get('window', 0), 'fixed window')} (no verified time to clear).</p>")
    conflicts = overall.get("diagnostics", {}).get("healer_cast_conflicts", {})
    if conflicts.get("n"):
        limits += (f"<p>The forecast had {_count(conflicts['model'], 'cast conflict')} "
                   f"across {_count(conflicts['n'], 'pull')} "
                   "with a simulated healer. It skipped a recorded attack or utility cast each time the healer "
                   "was already casting or waiting for the global cooldown.</p>")
    return f"""<section class="survival">
<h2>Player survival across all zones · {_count(deaths['n'], 'paired pull')}</h2>
<div class="stats"><div><strong>{_text(deaths['observed'])}</strong>Recorded deaths</div>
<div><strong>{_text(deaths['model'])}</strong>Forecast deaths</div>
<div><strong>{deaths['mae']:.3f}</strong>Mean absolute error in deaths per pull</div>{health}</div>
{_death_table(overall.get("death_outcomes", {}))}{limits}</section>"""


def render(report):
    coverage, dungeon = report["coverage"], report["dungeon"]
    cards = (("Paired pulls", "paired"), ("Dynamic fights", "dynamic"), ("Both cleared", "complete"),
             ("Switched and cleared", "changed_complete"))
    stats = "".join(f'<div><strong>{_text(dungeon.get(key, 0))}</strong>{title}</div>' for title, key in cards)
    history = _ratio(coverage, "history_matched", "history_rows")
    gaps = _counts("Input issues", coverage.get("issues"))
    gaps += _counts("Dungeon pulls without estimates", dungeon.get("exclusions"))
    gaps += _counts("Dungeon pulls using the recorded window", dungeon.get("dynamic_reasons"))
    rows = "".join(_row(r) for r in report["runs"])
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline';
style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Party simulation | ForeverProtLogger</title><style>{STYLE}</style></head>
<body><main><small>ForeverProtLogger</small><h1>Party simulation</h1>
{_survival(report.get("overall", {}))}
<section><h2>All dungeon pulls</h2><div class="stats">{stats}</div>
<p>Across all zones, {_text(coverage.get("files", 0))} log files yielded
{_text(coverage.get("native_runs", 0))} runs after removing {_text(coverage.get("duplicate_pulls", 0))} duplicate pulls.
Dungeon history ({_text(coverage.get("history", "unknown"))}) matched {history} records.</p></section>
<section>{CONTROLS}{rows}</tbody></table></div>
<p id="empty" hidden>No runs match these filters.</p></div></section>
<details><summary>Coverage and limits</summary>
<p>One run groups every pull in a zone during one log session. The filters affect the table only.
Runs with missing logs have no estimates. A changed start time can make a copy count twice.</p>
<p>Group damage excludes you. The forecast chooses every enemy target and heal by rule. The replay follows the log.
The switch follows it too, except that your attacks go to enemies in reach that are on a teammate. The log
cannot show what a different target would have caused. Leaving out unfinished fights can hide losses. Check how
many dynamic fights the replay and the switch cleared before interpreting a change.</p>
{gaps}</details></main><script>{SCRIPT}</script></body></html>
"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("validation", type=Path, help="local JSON from research.party_validation")
    parser.add_argument("--out", type=Path, required=True, help="private HTML file")
    args = parser.parse_args(argv)
    if args.out.resolve() == args.validation.resolve():
        parser.error("Use a separate file for the report.")
    write_atomic(args.out, render(json.loads(args.validation.read_text(encoding="utf-8"))))


if __name__ == "__main__":
    main()
