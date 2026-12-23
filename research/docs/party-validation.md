# Check the party simulation against every run

## research/party_validation.py

Run on the desktop from the checkout whose [party simulation](party-sim.md) you want to check.
Keep the JSON on the PC under an ignored folder. The command leaves the addon and its history alone.

```powershell
C:\CharacterExport\.venv\Scripts\python.exe -m research.party_validation --root C:\CharacterExport --out inputs\local-comparisons\party\validation.json --workers 4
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
requires a simulation. `history_unmatched` counts rows with no match and `history_unpaired` counts
matches without a simulation. `history_missing_runs` counts runs where no history row matched.
`native_only_runs` counts runs with no history rows. History rows without matching logs remain in
the run's `missing_indices`. Check the private `issues` list for absent, empty, unreadable or unsupported
logs and for files that changed during the scan. Repeat after logging stops if any changed.
A missing history, a different character or an unsupported history version leaves the native scans available.

### Reading the comparisons

Each simulated pull has [three trials](party-sim.md#what-would-attacking-loose-enemies-have-changed). The
forecast (`model`) chooses every enemy target and heal by rule. The `replay` follows the log. The switch
(`alternative`) is the replay with your attacks moved to loose enemies.

`party` counts pulls with a second participating player. `paired` counts simulated pulls.
`exclusions` gives one reason per unpaired pull. `verified` counts observed packs with a verified last kill.
`dynamic` counts the verified packs among the simulated pulls. `dynamic_reasons` explains why other paired
pulls used the recorded window. Check the `status` counts for every trial, including wipes and unfinished
fights. `complete` counts dynamic pulls where the replay and the switch both killed every enemy.
`changed` and `changed_complete` count pulls where the switch moved at least one attack in those paired
and complete samples.

| Table | Sample |
| --- | --- |
| `metrics` | The log and the forecast on all paired pulls, including recorded windows and unfinished trials |
| `baseline_metrics` | The log and the forecast on verified packs the forecast cleared |
| `switch_metrics` | The log, the replay and the switch on all paired pulls |
| `complete_metrics` | The log, the replay and the switch on verified packs both trials cleared |
| `diagnostics` | Totals per trial, including blocked attacks, cast conflicts and mana shortfalls |

Each measure gives its own matched sample size `n`. Missing values stay out of that measure. The other
entries are totals on the same sample. Divide by `n` for means. `bias` and `mae` are the mean signed and mean
absolute differences from the log, of the forecast in the first two tables and of the replay in the next two.
Positive bias means overestimation. `delta` is the switch total minus the replay total. The log supplied the
attack opportunities, so these errors measure agreement on the replayed fights. The log cannot verify the
outcome of switching targets. Compare `complete_metrics` alongside all outcomes because doing less damage or
spending less mana can mean a fight ended unfinished.

`seconds` measures time to clear a pack. `kill_seconds` measures time to each matched enemy kill from
the pull start, including individual kills in unfinished fights. `member_low_pct` counts one minimum
per participating player per pull, matched by the anonymous label within that pull. `group_low_pct`
is the lowest percentage among teammates and requires all their minima. Health errors are in percentage
points. Damage and healing use HP. Healer spending, [estimated recovery](party-healer.md) and
remaining mana use mana points.

`death_outcomes` compares the log with the forecast. It counts each player
once per paired pull when both death flags are known. The anonymous label applies only within that pull.
Each run, the dungeon summary and the overall summary give these counts for all players, you (`tank`),
the likely healer and everyone else. The four outcomes sum to the number of comparisons (`n`).

| Outcome | Log | Forecast |
| --- | --- | --- |
| `matched` | Died | Died |
| `false` | Survived | Died |
| `missed` | Died | Survived |
| `neither` | Survived | Survived |

If one player died in the log and a different player died in the forecast, the total death count agrees
but the comparison shows one false death and one missed death.

### Which pulls test the rules?

The rules for enemy targets, swing sizes and mana were chosen on every other log session, in order of time and
starting with the first. The sessions in between are held out. Two parts were fitted on held-out logs too. The
chance that an enemy turns to the healer comes from a [study of all the logs](healer-attacks.md). The forecast's
heal thresholds, heal sizes, cast time and mana share come from [a fit](../../pipeline/healer_observations.py)
whose logs include 20 of the 24 held-out files, so the held-out half does not test the heals independently.
The halves go by position, so a missing early log moves every later session to the other half.

Read a saved report's forecast scores for both halves with the following command. It orders the sessions by the
names of the log files and opens no log. It also accepts a report from an earlier version, so two versions can be
compared on the held-out pulls.

```powershell
python -m research.party_validation --root C:\CharacterExport --halves inputs\local-comparisons\party\validation.json
```

The forecast draws the enemies' targets from chances, and `--halves` scores the report's one set of rolls. Close
fights end differently with another set, so judge deaths by the study below, which averages eight.

## research/party_study.py

Find what causes the forecast's false and missed deaths and what attacking loose enemies would have changed.
The report is Markdown without names, dates or zones. Run it on the desktop.

```powershell
python -m research.party_study --root C:\CharacterExport --workers 4 > inputs\local-comparisons\party\study.md
```

`--root` and `--workers` work as above. `--half` reads the logs of the `development` or the `"held out"`
sessions only. Without it the report gives both halves one after the other.

The first table replays each pull with the enemy targets, the heals, both or neither taken from the log. The
next one counts for each wrong death which of those choices repairs it. A death that only both repair needs a
better rule for targets and for heals. The second section scores the target rule on every swing where it had to
choose, against the enemies' average shares, and compares the damage of enemy swings by the role they hit.

The third section compares plans with the replay. The main plan moves each attack you made at one enemy to a
loose enemy in reach. Another moves your melee swings only. While an enemy in reach is loose, the control moves
your attack to another enemy in reach that is already on you. It moves fewer attacks than the main plan, and none
in the pulls without such an enemy. That protects nobody, so its deaths and mana show how much of a plan's effect
comes from changing a close fight at all. The line below it gives the main plan minus the control, pull by pull.
The last table splits the main plan by the number of enemies, the longest time one enemy stayed on your teammates
and whether one attacked the healer. Each total gives the 95% range over resampled log sessions.

## research/party_report.py

Read a saved validation JSON file and write a private HTML report with `--out`. Open the file locally.
It needs no server or internet access. Keep it with the JSON because it includes session times and zones.

```powershell
python -m research.party_report inputs\local-comparisons\party\validation.json --out inputs\local-comparisons\party\comparison.html
```

The survival section counts recorded and forecast player deaths on all paired pulls across every zone.
It gives the mean absolute error in deaths per pull and in your lowest health in percentage points.
When the JSON includes `death_outcomes`, it also shows the counts by role and the run table lists
false and missed deaths below each run's totals.
The forecast counts a wipe when all players die in a dynamic fight. An unfinished fight ended with enemies
still alive. A fixed window lacks a verified time to clear. A cast conflict means a recorded attack or
utility cast could not start because the healer was busy.

The table starts with every dungeon run, including runs with missing logs. Choose **All zones** to
include the other runs. Filter by zone, date, missing records or outcome. The totals above the table
stay fixed. Deaths in each row count all paired pulls in the run. **Forecast accuracy** compares
recorded and forecast means for time, damage and mana and gives
the mean absolute error. **Attacks on loose enemies** compares the replay and the switch on verified packs
both cleared and shows the mean change per pull. The sample includes pulls where the switch moved no attack.
Group damage excludes you. Each value uses the matched readings for that measure.
