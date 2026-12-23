# What would change the installed advice

## tools/flip_maps.py

This report shows how far each assumption behind the installed advice can move before the advice changes.
It covers the aura and the ability order of each pull size, the seal before a trash pull, the seal before
a boss, and the best item of three slots against the one you wear. Run it on the desktop. With every pull it
is estimated to take 17 to 30 minutes on eight workers.

```powershell
C:\CharacterExport\.venv\Scripts\python.exe -m tools.flip_maps --inputs C:\CharacterExport\inputs\auto --workers 8 --html inputs\local-comparisons\flip-maps\maps.html --out inputs\local-comparisons\flip-maps\maps.md --json inputs\local-comparisons\flip-maps\maps.json
```

`--inputs` names the folder with the newest character export, `dungeon-history.json`, `RotationData.lua`,
`ItemScoreData.lua`, `rotation-comparison.md` and `save-copy`. The tool only reads it and refuses to write a
report there. Without `ItemScoreData.lua` the report leaves the items out and says so. Name at least one of
`--html`, `--out` for Markdown and `--json`. The reports hold totals and means without player, enemy or log
names. Nothing reads them to choose gear or casts in game.

`--sample 10` plays at most 10 pulls of each size for a quick look and says so in the report. A sample says
little about items, whose lead is small beside the error of a few pulls. `--choices` takes any of `aura`,
`seal`, `order` and `gear`. `--assumptions` takes the keys in the table below. `--export` uses
another export than the newest and `--mana-value` another threat per point of mana than the one in
`rotation-comparison.md`. `--workers` defaults to [the simulator's worker count](../../pipeline/sim_pool.py)
and doesn't change the results.

### Reading the report

The summary shows every choice against every assumption. A flip is the value at which another option wins. The
gray bar is the recorded range, the circle is today's value and a diamond is a flip. A filled diamond lies
inside the recorded range, so pulls like that happen in your dungeons. The lists under the table name the
choices with such a flip and those where only the error of the trials allows one. Where today's pick itself
changes in more than 5% of the [redraws of that error](#how-a-flip-is-found), the table says how often it holds.
Its flips mean little then.

Each choice then has its trials on today's pulls and one chart per assumption. A chart shows how far today's
pick is ahead of a rival in survival and in net threat. The shaded band around a line is two standard errors.
Inside the gray zone around zero the options tie. All charts of a choice have the same axes, so their
slopes compare. Point at a chart or move through it with the arrow keys to read the values.
**All tested values** holds the same numbers as a table.

When today's pick differs from the installed one, the report says so. For an ability order this can happen
because [whole runs](reports.md#advice-orders-over-whole-runs-run_orderspy) carry mana from pull to pull, and the
comparison over them has the last word.

An item's lead is in points of Stamina, the unit of the gear scores, with a 95% interval as its band. Any value
above zero beats the worn item, as in the gear plan, so these charts have no gray zone.

### What each assumption changes

Everything else stays as recorded. Each change starts from the pulls the build plays.

| Key | Setting | Tested |
| --- | --- | --- |
| `enemies` | Every pull has more or fewer enemies. An added one is a copy of one in the pull and the group kills both at the same time. A removed one takes its hits with it. The boss and the last enemy to die stay. | 4 fewer to 4 more |
| `swings` | Each enemy swings less often for as much more, or more often for less. Its damage per second stays. | 0.4 to 2.5 times the time between swings |
| `damage` | Every swing, spell and other hit of the enemies is larger or smaller. | 0.4 to 2.5 times |
| `seconds` | The enemies have more or less health. The group's damage per second and the enemies' hits per second stay. | 0.4 to 2.5 times the health |
| `heal start` | The healer waits until more or less of your health is missing. | 0.4 to 1.6 times, at most her longest recorded wait |
| `heal size` | Her heals are larger or smaller for the same mana. | 0.4 to 2.5 times |
| `healer` | Enemies attack the healer in every pull or never, or there is no healer. | the three settings |
| `procs` | Worn procs with a measured rate go off more or less often. A chance from a tooltip stays. | never to 4 times |

Without a healer a point of Stamina has no measured worth, so the items have no such setting. `procs` moves the
procs you wear today. Those of a new item keep their rate.

The recorded range holds the middle 80% of the recorded pulls by the weight the build gives them. For how early
the healer starts and her heal size it runs over the medians of the
[healers fitted from the logs](../../pipeline/healer_observations.py), and for procs over two standard errors of the
rate. The build also plays pulls projected for dungeons without a recording. They count in the trials and in
today's value and not in the range.

### How a flip is found

The functions that make the installed choices play every setting: `aura_check`, `prepull_check` and `select` with
the rivals from `variants` in [live_encounters.py](../../pipeline/live_encounters.py). With nothing changed they
repeat the build's own trials. Every option and every setting plays the same pulls on the same random rolls, so
most of the luck cancels in their differences.

Between two tested values the results are taken to change in a straight line. The tool finds where the pick changes
on that line, tests that value and repeats this once. The 95% interval comes from drawing the error of the
trials again 200 times and finding the change each time. A pick that already changes in some of the draws at today's
value says so beside its lead.

### How items are compared

The installed scores name the best item for each slot among those in your bags, your bank and the
[candidate list](../../config/candidates/levels_48_60.yaml) of the gear plan. An item counts when you have the
level to wear it and the [gear plan](../../pipeline/gear_plan.py) counts its place as open to you. The three slots
with the largest scores are tested. A score adds up what each stat and effect is worth. Here the whole item is put
on in place of the worn one, as [item_events.py](../../pipeline/item_events.py) does it, and a weapon brings its
damage and speed. `Scorer` in [talent_history.py](../../pipeline/talent_history.py) turns the trials into points of
Stamina.

What a point of Stamina saves is measured on today's pulls and kept as the same share of the survival cost at
every setting. In harder pulls it can lie within the error of the trials, and a value divided by it says nothing.

An item is left out, by name and with the reason, when the simulator has no rule for one of its effects or stats,
when it changes how many pieces of a worn set you have, or when the installed score compares it with another worn
item than the export shows. The next slot takes its place. Resistances aren't played, and the report names a
change in them.

### What it leaves out

One assumption moves at a time. Two that move together can change a choice sooner. The intervals cover the random
rolls and, for an aura, the measured effects on the group. They leave out errors of the simulator itself. The aura
and the seal are compared with the installed ability order, and an order only with its closest rivals. No setting
searches all orders again. The mana a pull leaves for the next one is outside these trials.

## tools/flip_report.py

Write the readable reports again from the JSON, without playing any trial.

```powershell
python -m tools.flip_report inputs\local-comparisons\flip-maps\maps.json --html inputs\local-comparisons\flip-maps\maps.html --out inputs\local-comparisons\flip-maps\maps.md
```
