# Planning mana over a whole run (`run_planner.py`)

Run `research.run_planner` on the desktop from the checkout root.

```powershell
$env:TZ = "America/New_York"; $env:PYTHONHASHSEED = "0"
.venv\Scripts\python -m research.run_planner --out inputs/local-comparisons/run-planner.md --json inputs/local-comparisons/run-planner.json
```

It asks how hard to spend mana in each pull of a dungeon run and whether to drink first. It replays every finished
run of the dungeon history whole, with mana carried from pull to pull as in the
[mana strategies](../../docs/tools/reports.md#mana-strategies-over-whole-runs-mana_strategiespy), and meets every way of playing with
the same dice. Each run has dice of its own. It changes no advice.

It reads the combat logs and, from the folder `--work` names (`inputs/auto` by default), `dungeon-history.json`, the
newest export, `RotationData.lua` and `rotation-comparison.md`, which holds the installed price of mana. The save is
the copy in that folder's `save-copy`, because an export's snapshot is whole only in the save copied with it. Without a
copy it is the game's own from `config/constants.yaml`, and `--save` names another. The simulator reads
`conditions-on-you.json`, `wisdom.json` and, where it exists, `ability-modifiers.json` from the checkout's own
`inputs/auto` whatever `--work` says, so a fresh worktree needs a copy of them.

`--trials` sets the trials of each pull and way of playing, 10 by default. `--dice` sets those of the tables the plans
are chosen from, 8 by default. `--zones` takes comma-separated dungeons. `--last N` replays the newest N runs, which
then learn from one another alone. `--from FILE` prints the report again from a `--json` file and replays nothing.
Work is spread over `FPL_SIM_WORKERS` processes. The report and the JSON name runs by zone and date, so keep both on
the PC.

## What everything is compared with

The baseline is what the rotation panel shows in a dungeon, where the client hides your health, your mana and the
enemies' IDs from the addon. `research/tests/test_panel_rule.py` compares it with the addon's own choice in the mock client.

- It keeps to the Threat order of the enemies fighting you at the moment, or the boss order against a boss alone. The
  switches to Survival and Sustain need your health and the group's threat, which it can't read there.
- It shows the highest rank of Consecration if you can pay for it. If not, it knows only which ranks you can't pay for,
  and shows the highest one whose cost with Holy Shield's is still under the cheapest of those.
- When you can't pay for Holy Shield, or against one enemy for the highest Consecration, it takes your mana for low. It
  then shows Seal of Wisdom and its Judgement, and Seal of Fury again once that Judgement is on your target.

It leaves out Exorcism and Holy Wrath, which the panel adds against undead and demons. No plan here changes them.

The baseline and the panel differ in one known state. While another player has your target and you can't pay for Seal of
Fury, the panel shows no Judgement of another seal, and the baseline casts one that is ready. Played the panel's way on
five runs, no run's survival cost changed beyond its error.

Two older baselines stay as one row each. "Advice with switches the panel can't make" changes to Survival and Sustain
as the addon does where it can read what they need, and casts the highest rank of Consecration or none. "Advice by every
enemy that joins" is what the earlier whole-run studies replayed. It gives a pull the order of all the enemies that
ever join it, which nobody knows when the pull starts.

## The plans

Every plan is the panel's advice with one change. Consecration is the change in most of them. In the last pull of 18
December (level 54, 2,975 mana) it costs 392 mana. Hammer of Wrath costs 360 but needs a target at 20% health or less,
and nothing else in the installed orders costs more than 176.

| Plan | What you cast |
|---|---|
| no Consecration | The panel's advice without Consecration. |
| Sustain rank limit | No rank of Consecration above the installed Sustain plan's. |
| Consecration from 4, 3 or 2 | Consecration last in the order at that many enemies or more, where the installed order has none. |
| no Seal of Wisdom at low mana | The panel's advice without its switch to Seal of Wisdom. |
| hold Seal of Wisdom | Seal and Judgement of Wisdom until the bar is full. |

## How a plan is chosen

Each pull is first played under every plan from eight levels of opening mana. These tables hold the survival cost,
threat and damage of each play and the mana the next recorded pull would then open with. They use dice of their own,
so no plan is scored on the dice that chose it.

A run learns from the runs that ended before it started, weighted by level as the build weighs them. Like the build, it
leaves out runs far below your level and runs in which you were far above the enemies. You know a coming pull only as
one enemy, two to four, five or more, or a boss, counted from those that reach you in the first 5 seconds.
What followed such pulls in the earlier runs stands for what may follow this one. The mana a pull opens with is then
worth the expected survival cost, threat and damage of the rest of the run. The plans and that value depend on each
other and are solved together. A run without earlier runs plays the panel's advice. The table of what you would play
now takes your level from the newest snapshot, which the report names.

The rules of the build decide between plans. `live_encounters.select` compares survival, then threat, then damage and
keeps the panel's advice in a tie. Among tied plans another one replaces it as `live_encounters.recorded_tiebreak`
allows on recorded pulls: with a survival cost lower by more than two standard errors, or one no higher by more than two
and more threat by more than two. The value of the mana a plan leaves takes the place of the build's constant price.

The hindsight plans know every pull still to come and what each plan does in it. Nobody can play them. They show how
much choosing among these plans could gain. A choice made on a few dice picks some plans for their luck. In what the
plans were chosen for, their score on the other dice is therefore a little under the best possible, and their gain on
their own dice is above it.

### Without reading your mana

The client hides your mana from addons, in and out of combat
([probe of 9 December](../../docs/findings.md#zulfarrak-with-020-2026-12-09-level-47)), so the addon can't pick a plan by it.
Two learned ways do without. One learns a plan for each kind of pull, the same at every level of mana, and the other a
single plan for every pull. Both judge a candidate by what playing it through the earlier runs costs in all, so what it
takes from later pulls counts.

A plan that depends on mana could only be shown as a cue that the client draws above or below a share of maximum mana,
as `Emergency.lua` does with your health. Such a cue follows the mana you have at that moment, not what the pull opened
with. "By the mana at each cast" plays the learned plans that way.

## Drinking

You drink the best vendor drink of the pull's level at its tooltip rate. The seconds the log shows you standing still
between two pulls come first and cost no time. They are the stops of 5 seconds or more in one place without a cast of
yours, less every second in which anyone in your group fought. They count as none where the log gives fewer than two
positions. The log's positions are sparse, so a walk that returns to the same place counts as a stop.

Forever's log has no line for drinking. A stop in which your mana rose faster than regeneration and logged gains explain
held a drink. The recorded opening has that mana already, so the seconds it takes at the best drink's rate are counted
apart and only the rest of the stop is free. What you cast between a stop and the pull is not taken off, so a drink that
fills the bar can leave the opening a little too full.

After those seconds the group can wait until the pull opens at a line. Each line is played with the panel's advice and
with the learned plans. "Lines at" a price differ by kind of pull and wait while one more second saves that many healer
pools over the rest of the run. The prices are no weights: the owner has set none between waiting and safety, so the
report shows what each amount of waiting buys. A way of playing that waits is also compared with the fixed lines at the
same number of seconds, mixing the trials of the two lines on either side.

## Reading the report

Survival cost is in healer pools, lower is better, and covers the pulls with a modeled healer. Every difference has two
kinds of verdict.

- "Verdict" asks whether it is real. It is "safer" when the cost is lower by more than two standard errors, and "as
  safe, more threat" when the cost is not higher by more than two and the threat is higher by more than two. The first
  error comes from the trials and says whether the simulator can tell the two ways apart on these runs. The error
  between runs takes the runs as the sample. Its verdict is about the average of runs like these, and a single run can
  go the other way.
- "By the build's margins" asks whether it is large enough to change the installed advice, by the rule that chooses the
  installed orders (`live_encounters.select`). The panel's advice gives way only to a plan that is no less safe, and
  only if it costs over 8% more than that plan in survival, makes over 8% less threat or, with both tied, deals over 8%
  less damage. Survival costs within two standard errors or 2% count as tied. In a tie the installed advice stays,
  however sure the difference is.

"Where the change in survival cost comes from" splits it into the healer's mana, your lowest health, the melee on other
players and deaths. A recorded pull keeps its length, its enemies and their swings at you whatever you cast. More threat
therefore spares you no hit. It shortens the time in which another player's recorded damage passes 110% of your threat
on an enemy, when the model counts that enemy's melee against the other player. It lets the enemy hit you all along, so
it charges you nothing when your threat brings the enemy back. In the logs a swing at you takes 36% of what one at
another player takes (`loose.moved` in [config/facts.yaml](../../config/facts.yaml)). The column "With the hits you'd
take instead" counts that, as the build's comparison of auras does (`pipeline/aura_comparison.py`). The build's choice
of orders doesn't, so the verdicts keep to the plain survival cost.

The logs support the link between threat and melee on others. Over 1,306 pulls, those with more of this modeled time
also have more logged melee on other members. The logs can't show what a plan changes, because you cast Consecration in
nearly every pull with four enemies and the few without it differ in other ways too.

The value of mana is what one more point at a pull's start adds to that pull and the rest of the run.

Pulls keep their recorded length, enemies and healer whatever you cast. More damage ends no pull sooner, and waiting to
drink changes neither the next pull's size nor what your healer has left.
