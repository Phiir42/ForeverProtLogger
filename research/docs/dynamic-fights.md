# Fight length with your casts and Auto

Run `research.dynamic_fights` on the desktop from the checkout root. Choose the session and zone of a saved
disagreement report. This example uses the last file by name.

```powershell
$run = Get-ChildItem inputs/auto/disagreements/20*.json | Sort-Object Name | Select-Object -Last 1
$info = Get-Content -Raw $run.FullName | ConvertFrom-Json
.venv\Scripts\python -m research.dynamic_fights $info.session $info.zone --runs 20 --out inputs/fights.md --json inputs/fights.json
```

The command reads the same native log, save, dungeon history, export and current rotation table as the
[disagreement study](dungeon-replay.md#try-a-cheaper-cast-when-mana-runs-out). Use `--work` to choose another
folder for the history, enemy profiles, export and rotation table. The default is `inputs/auto`.
`--runs` sets paired trials per pull, 20 by default. Omit `--out` to print the report. Omit `--json` to skip the
data file. Keep both files on the PC. The study leaves the installed advice and the after-run verdicts unchanged.

## What ends a fight

The combat window ends at your last hostile exchange. Another player can kill an enemy later. Dungeon history
keeps hits and heals on tracked enemies for up to the configured pull gap after that exchange, stopping before
the next selected pull. The study accepts this extra history only for the same character and session, matching
the zone, pull number, start, duration, enemy index, creature ID, first contact, maximum health and earlier
damage and healing.

Every tracked enemy must have a stable maximum health and one final killing blow. The study starts at maximum
health and checks that the recorded damage and healing reproduce each killing time. It uses the
[enemy health check](../../docs/tools/calibration.md#enemy-health-audit-enemy_healthpy) for damage rounding, healing and overkill.
One incomplete or inconsistent enemy excludes the pull. A missing final hit leaves the kill time unknown.

In the trials the simulator generates your damage. The others' hits land on their recorded targets at their
recorded times, including the full amount of the killing hit. An enemy that survives that hit continues to
take the others' mean effective damage per second on it, excluding overkill. Nobody redirects unused party
damage to a different enemy. A recorded enemy heal can land only if the target lives and its identified
healer has not died.

Each enemy stops attacking when it dies. This also removes later ticks assigned to it, even if the effect
could persist in game. An enemy that swung at you and lives longer keeps swinging after its logged kill at
the speed and frequency measured for its kind or the pooled sample in `enemy-kinds.json`. Without profiles
the replay uses the simulator's default two seconds per swing with no missed turns, an assumption. The study
adds no new enemy spells. It keeps Retribution Aura responses to isolated melee abilities that deal damage.

## Reading the comparison

The two trials use the same character, opening resources, healer, movement, enemy roster and seed. One replays
your casts. The other uses Auto with the installed orders for the starting enemy count. Auto waits until your
first recorded cast or swing and allows the run's median reaction delay after the global cooldown. The delay
is zero when no pull gives a measurement. When you only took hits, Auto can act from the start. Utility
casts outside the orders stay at their logged times. Auto chooses Hammer of Wrath when usable, so it
does not also get a copy at the recorded time. An unaffordable recorded cast waits while the next
press allows, then skips. Neither trial starts a cast after the combat window. Swings, casts already in
progress, active effects, mana recovery and modeled healing can continue. Each pull starts independently.

The report counts player deaths and unfinished fights over all attempted trials. The simulator stops at
the later of 300 seconds and four times the last logged kill, a safety limit from `enemy_lifetimes.limit_for`.
The means include only pairs where both plans kill every tracked enemy and the player survives. Excluding
the harder trials can make a plan with more deaths look faster. Check the counts before interpreting the
times. Each comparable pull contributes once to the run means. The last-kill error compares the mean time
with your casts against the logged kill on those same pulls. It measures replay error on this selection.

The JSON has one row per replayable pull. `window_s` is the combat window and `logged_s` is the last recorded
killing blow. `enemies` gives maximum health and kill times in pull seconds by zero-based target slot.
`recorded` and `alternative` give per-plan estimates. `effect` subtracts your replay from the alternative.
`noise` gives twice the standard error across paired differences and excludes model error. A missing estimate
is null. `lowest` is a fraction of maximum health, `enemy_seconds` sums time alive since arrival over the
enemies, and `swings` counts their melee attempts on you.
