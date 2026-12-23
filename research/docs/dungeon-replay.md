# Dungeon replay

Run these commands on the desktop from the checkout root. Keep the HTML, reports and JSON files on the PC under
`inputs/`. Nothing reads them to choose gear or casts in game.

## Open a recorded run

```powershell
.venv\Scripts\python -m research.dungeon_replay
```

Open `inputs/auto/replay.html` locally. The command reads the last file by session and zone in
`inputs/auto/disagreements/`. To choose a run, give its JSON path. Use `--out` to save a separate HTML file.
With `--trace` the tool also scans the native log for health and mana readings, successful casts, damage to you,
healing on you less overheal and absorbed healing, and enemy deaths in each window. A death can belong to a
nearby fight. Pull lengths in the saved report are rounded to tenths of a second.

Choose a pull by its log number. The percentage beside each pull is your lowest recorded health. Use the gold
marks, arrows or decision list to choose a disagreement. Drag the slider or press Play to follow the readings.
The clock can move independently of the selected comparison. Without a trace the blue dots show the mana
readings at disagreements. There is no continuous health record in the disagreement file.

The table compares your casts in the log, a replay of those casts and a replay that changes every matching
decision in this pull. Choose one of the complete advice options to change the entire pull. Log threat is an
estimate from your damage. The alternative and change columns use the same replay as their baseline.
The recorded outcome cannot tell us what another choice would have done.

The comparison across the run changes the same pattern in every pull of the same band where it occurred.
One row starts each pull at its logged mana. The other carries the mana difference through later pulls.
The verdict comes from the saved report. Uncertainty is twice the standard error over paired trials.
It covers variation in the rolls and leaves out model error.

## Change one decision

Give `--branch-pull` the pull number shown in the viewer. For example, to explore pull 55 in the latest run,
use `.venv\Scripts\python -m research.dungeon_replay --branch-pull 55 --runs 20`. Run this on the desktop.
Each matching decision gets its own whole-run comparison. The tool matches both actions and the time to a
hundredth of a second. It leaves out ambiguous matches and choices that the current advice no longer makes.
The table for one decision shows the change on that pull and each later pull whose opening or outcome changed.
Both trials allow the same cheaper casts described below. The saved pattern comparison stays separate.

## Compare party outcomes and fight lengths

```powershell
.venv\Scripts\python -m research.dungeon_replay --party --dynamic --trace --runs 20 --out inputs/party-replay.html
```

Use either study on its own or combine them. They answer separate questions. The filter above the pull list
can select fights with recorded swings at your teammates or pulls where both plans killed every enemy.
Each option appears only when at least one pull qualifies.

`--party` matches the pull number and start in the native log. The [party simulation](party-sim.md) shows a
forecast by rule, a replay that follows the log and a switch that moves your attacks to enemies on your
teammates. Compare the switch with the replay. Each trial can end at a different time. Open the party kill
times to see which enemies lived longer. The healer table shows mana use and rejected casts. Choose Log,
Forecast, Replay or Switch above the member table to see who took damage and received healing. A dash marks a
missing health reading. The party comparison needs no other flag to vary the fight length. The filter
**Both party plans clear** selects pulls that finish in the replay and the switch. A fixed window means the
log did not verify every enemy death.

`--dynamic` uses the same local inputs as a single decision replay. The [fight length study](dynamic-fights.md)
compares your casts with Auto from your first action using your median reaction over the run.
With `--branch-pull`, selecting a matched decision on that pull instead changes only that decision.
The panel states which comparison it uses. It counts deaths and unfinished trials before estimating changes
on pairs where both sides killed the pack. Expand **Kill times by enemy** to see which ones died sooner.
The end time can move, but the replay starts no new casts after
the recorded exchange. These results do not change the saved verdict, the mana carried to later pulls or
the party simulation.

## Try a cheaper cast when mana runs out

Use the session and zone from the run's disagreement file, including the exact spelling of the zone.

```powershell
$run = Get-ChildItem inputs/auto/disagreements/20*.json | Sort-Object Name | Select-Object -Last 1
$info = Get-Content -Raw $run.FullName | ConvertFrom-Json
.venv\Scripts\python -m research.adaptive_disagreements $info.session $info.zone --advice "Seal of Fury" --runs 20 --out inputs/adaptive.md --json inputs/adaptive.json
.venv\Scripts\python -m research.dungeon_replay $run.FullName --trace --adaptive inputs/adaptive.json
```

Omit `--advice` to study every pattern. The study uses the current character export, history and rotation table
in `inputs/auto` or the directory given by `--work`. It also needs the local combat log and save. Omit `--out`
to print the report. Omit `--json` if you only want Markdown.

The fixed replay waits for mana and then skips a cast it cannot pay for. The adaptive replay checks whether
a cheaper instant in the installed order fits the same timer without blocking a later press. It uses the
recorded future to check cooldowns. Each rule plays your casts and the changed pattern on the same rolls.
The difference between the two effects measures how much the fallback matters. Pull lengths stay fixed and
neither rule adds drinks.

The viewer checks the session, zone and ordered pull starts. It shows the separate study only on patterns
matching the band, action pair, kind, pull count and number of decisions. An updated rotation can change the
moments even when the counts agree. Read the study's own paired comparison separately from the saved verdict.
