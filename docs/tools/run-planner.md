# Planning mana over a whole run (`run_planner.py`)

Run `tools.run_planner` on the desktop from the checkout root.

```powershell
$env:TZ = "America/New_York"; $env:PYTHONHASHSEED = "0"
.venv\Scripts\python -m tools.run_planner --out inputs/local-comparisons/run-planner.md --json inputs/local-comparisons/run-planner.json
```

It asks how hard to spend mana in each pull of a dungeon run and whether to drink first. It replays every finished
run of the dungeon history whole, with mana carried from pull to pull as in the
[mana strategies](reports.md#mana-strategies-over-whole-runs-mana_strategiespy), and meets every way of playing with
the same dice. It changes no advice.

It reads the combat logs and the save named in `config/constants.yaml`. `--save` names another save. `--work` is the
folder of `dungeon-history.json`, the newest export, `RotationData.lua` and `rotation-comparison.md`, which holds the
installed price of mana. The default is `inputs/auto`. The simulator reads `conditions-on-you.json`, `wisdom.json` and,
where it exists, `ability-modifiers.json` from the checkout's own `inputs/auto` whatever `--work` says, so a fresh
worktree needs a copy of them.

`--trials` sets the trials of each pull and way of playing, 10 by default. `--dice` sets those of the tables the plans
are chosen from, 8 by default. `--zones` takes comma-separated dungeons. `--last N` replays the newest N runs, which
then learn from one another alone. `--from FILE` prints the report again from a `--json` file and replays nothing.
Work is spread over `FPL_SIM_WORKERS` processes. The report and the JSON name runs by zone and date, so keep both on
the PC.

## The plans

Every plan but one is the installed advice with one change. Consecration is the change in most of them. In the last pull
of 18 December (level 54, 2,975 mana) it costs 392 mana. Hammer of Wrath costs 360 but needs a target at 20% health or
less, and nothing else in the installed orders costs more than 176.

| Plan | What you cast |
|---|---|
| advice | The installed orders for every enemy that joins before the pull ends, as the earlier whole-run studies replayed them. Nobody knows that number when the pull starts, so it is a comparison and no choice. |
| advice by enemies now | The installed orders for the enemies fighting you at the moment, as the addon shows them. |
| no Consecration | The same without Consecration. |
| cheaper Consecration when short | The highest rank you can pay for in Consecration's place. |
| Sustain rank limit | No rank of Consecration above the installed Sustain plan's. |
| Consecration from 4, 3 or 2 | Consecration last in the order at that many enemies or more. |
| hold Seal of Wisdom | Seal and Judgement of Wisdom until the bar is full. |

## How a plan is chosen

Each pull is first played under every plan from eight levels of opening mana. These tables hold the survival cost,
threat and damage of each play and the mana the next recorded pull would then open with. They use dice of their own,
so no plan is scored on the dice that chose it.

A run learns from the runs that ended before it started, weighted by level as the build weighs them. You know a coming
pull only as one enemy, two to four, five or more, or a boss, counted from those that reach you in the first 5 seconds.
What followed such pulls in the earlier runs stands for what may follow this one. The mana a pull opens with is then
worth the expected survival cost, threat and damage of the rest of the run. The plans and that value depend on each
other and are solved together. A run without earlier runs plays the advice by enemies now.

The rules of the build decide between plans. `live_encounters.select` compares survival, then threat, then damage and
keeps the advice in a tie. Among tied plans another one replaces it as `live_encounters.recorded_tiebreak` allows on
recorded pulls: with a survival cost lower by more than two standard errors, or one no higher by more than two and more
threat by more than two. The value of the mana a plan leaves takes the place of the build's constant price.

The hindsight plans know every pull still to come and what each plan does in it. Nobody can play them. They show how
much choosing among these plans could gain. A choice made on a few dice picks some plans for their luck. In what the
plans were chosen for, their score on the other dice is therefore a little under the best possible, and their gain on
their own dice is above it.

A plan is chosen once, from the mana the pull opens with. "By the mana at each cast" asks the learned plans again at
every cast. That is the form a cue could take in the game. The client hides your current mana from addons, in and out of
combat ([probe of 9 December](../findings.md#zulfarrak-with-020-2026-12-09-level-47)), so the addon can't pick a plan by
it. It can have the client draw a cue only above or below a share of maximum mana, as `Emergency.lua` does with your
health, and such a cue follows the mana you have at that moment.

## Drinking

You drink the best vendor drink of the pull's level at its tooltip rate. The seconds the log shows you standing still
between two pulls come first and cost no time. They are the stops of 5 seconds or more in one place without a cast of
yours, and count as none where the log gives fewer than two positions or a short fight fell into the gap. The log's
positions are sparse, so a walk that returns to the same place counts as a stop.

After those seconds the group can wait until the pull opens at a line. Each line is played with the advice by enemies
now and with the learned plans. "Lines at" a price differ by kind of pull and wait while one more second saves that many
healer pools over the rest of the run. The prices are no weights: the owner has set none between waiting and safety, so
the report shows what each amount of waiting buys. A way of playing that waits is also compared with the fixed lines at
the same number of seconds, mixing the trials of the two lines on either side.

## Reading the report

Survival cost is in healer pools, lower is better, and covers the pulls with a modeled healer. A verdict is "safer" when
the cost is lower by more than two standard errors, and "as safe, more threat" when it is not higher by more than two
and the threat is higher by more than two. The first error comes from the trials and the verdict beside it says whether
the simulator can tell the two ways apart on these runs. The error between runs takes the runs as the sample, and its
verdict says whether the difference should hold for the next run. The value of mana is what one more point at a pull's
start adds to that pull and the rest of the run.

Pulls keep their recorded length, enemies and healer whatever you cast. More damage ends no pull sooner, and waiting to
drink changes neither the next pull's size nor what your healer has left.
