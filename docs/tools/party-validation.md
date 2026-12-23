# Check the party simulation against every run

## tools/party_validation.py

Run on the desktop from the checkout whose [party simulation](party-sim.md) you want to check.
Keep the JSON on the PC under an ignored folder. The command leaves the addon and its history alone.

```powershell
C:\CharacterExport\.venv\Scripts\python.exe -m tools.party_validation --root C:\CharacterExport --out inputs\local-comparisons\party\validation.json --workers 4
```

`--root` selects the checkout with `config/local.yaml` and `inputs/auto/dungeon-history.json`. It defaults to
the checkout containing the tool. The tool reads the tracked constants from its own checkout. `--workers`
sets how many logs to read at once. It defaults to [the simulator's worker count](../../pipeline/sim_pool.py).
`--out` names the private report, including session dates, zones, gaps and results by run. Standard output
contains only the aggregates under `coverage`, `overall` and `dungeon`.

### Which runs counted?

The tool scans the configured current and archive folders for Forever log names, including copies with
the `Archive-` prefix. It reads both copies because either may be incomplete. For the configured character
it counts each native pull start time once across all files, keeping the longest window. Ties prefer
a paired result, then a known zone, then the first copy in current and archive order. The start is local
time to the millisecond. A copy with a changed start can count separately.

A run is one zone in one log session. Leaving and returning in the same session counts once. `overall`
includes every native window, even without a zone or another player. `dungeon` includes zones named
by this character's dungeon history or the [dungeon catalog and game aliases](../../pipeline/upcoming_dungeons.py).
Other named zones count under `outside_dungeon` and pulls without a zone under `unknown_zone`.
Both stay in `overall`. A zero-pull history session still counts in `history_sessions`.

Read `coverage` first. It counts input files, duplicate pulls, sessions, runs and missing records.
`history_matched` requires the same session, zone, native pull index and start. `history_paired` also
requires both estimates. `history_unmatched` counts rows with no match and `history_unpaired` counts
matches without both estimates. `history_missing_runs` counts runs where no history row matched.
`native_only_runs` counts runs with no history rows. History rows without matching logs remain in
the run's `missing_indices`. Check the private `issues` list for absent, empty, unreadable or unsupported
logs and for files that changed during the scan. Repeat after logging stops if any changed.
A missing history, a different character or an unsupported history version leaves the native scans available.

### Reading the comparisons

`party` counts pulls with a second participating player. `paired` counts pulls with both estimates.
`exclusions` gives one reason per unpaired pull. `verified` counts observed packs with a verified last kill.
`dynamic` counts the verified packs with both estimates. `dynamic_reasons` explains why other paired
pulls used the recorded window. Check the `status` counts for both estimates, including wipes and unfinished
fights. `complete` counts dynamic pulls where both estimates killed every enemy.
`changed` and `changed_complete` count pulls where you switched at least one melee swing in those paired
and complete samples.

| Table | Sample |
| --- | --- |
| `metrics` | All paired pulls, including recorded windows and unfinished estimates |
| `baseline_metrics` | Verified packs cleared by the model, regardless of the alternative's outcome |
| `complete_metrics` | Verified packs cleared by both estimates |
| `diagnostics` | Model and alternative totals, including blocked attacks, cast conflicts and mana shortfalls |

Each measure gives its own matched sample size `n`. Missing values stay out of that measure. `observed`,
`model` and `alternative` are totals on the same sample. Divide by `n` for means. `bias` and `mae` are
the mean signed and mean absolute differences between the model and the log. Positive bias means
overestimation. `delta` is the alternative total minus the model total. The log supplied the attack
opportunities, so these errors measure agreement on the replayed fights. The log cannot verify the outcome
of switching targets. Compare `complete_metrics` alongside all outcomes because doing less damage or
spending less mana can mean a fight ended unfinished.

`seconds` measures time to clear a pack. `kill_seconds` measures time to each matched enemy kill from
the pull start, including individual kills in unfinished fights. `member_low_pct` counts one minimum
per participating player per pull, matched by the anonymous label within that pull. `group_low_pct`
is the lowest percentage among teammates and requires all their minima. Health errors are in percentage
points. Damage and healing use HP. Healer spending, [estimated recovery](party-healer.md) and
remaining mana use mana points.

`death_outcomes` compares the log with the model without the tank's extra target switches. It counts each player
once per paired pull when both death flags are known. The anonymous label applies only within that pull.
Each run, the dungeon summary and the overall summary give these counts for all players, you (`tank`),
the likely healer and everyone else. The four outcomes sum to the number of comparisons (`n`).

| Outcome | Log | Model |
| --- | --- | --- |
| `matched` | Died | Died |
| `false` | Survived | Died |
| `missed` | Died | Survived |
| `neither` | Survived | Survived |

If one player died in the log and a different player died in the model, the total death count agrees
but the comparison shows one false death and one missed death.

## tools/party_report.py

Read a saved validation JSON file and write a private HTML report with `--out`. Open the file locally.
It needs no server or internet access. Keep it with the JSON because it includes session times and zones.

```powershell
python -m tools.party_report inputs\local-comparisons\party\validation.json --out inputs\local-comparisons\party\comparison.html
```

The survival section counts recorded and modeled player deaths on all paired pulls across every zone.
It gives the mean absolute error in deaths per pull and in your lowest health in percentage points.
When the JSON includes `death_outcomes`, it also shows the counts by role and the run table lists
false and missed deaths below each run's totals.
The model counts a wipe when all players die in a dynamic fight. An unfinished fight ended with enemies
still alive. A fixed window lacks a verified time to clear. A cast conflict means a recorded attack or
utility cast could not start because the healer was busy.

The table starts with every dungeon run, including runs with missing logs. Choose **All zones** to
include the other runs. Filter by zone, date, missing records or outcome. The totals above the table
stay fixed. Deaths in each row count all paired pulls in the run. **Replay accuracy** compares
recorded and modeled means for time, damage and mana and gives
the mean absolute error. **Melee target change** compares both estimates on verified packs they both
cleared and shows the mean change per pull. The switch estimate includes pulls with no change of target.
Group damage excludes you. Each value uses the matched readings for that measure.
