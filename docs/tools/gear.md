# Gear scores and plans

Tooltip scores, unowned items, effect coverage, the upgrade plan and the gear comparisons. The [PC tools index](../pc-tools.md) lists every page.

## Gear scores in tooltips (`build_item_scores.py`)

For a named encounter, the PC groups recorded swings by zone, boss and whether adds were
present. The same level weights as the rotation report apply. The share of physical swings
determines how often a block is possible. Damage shares also account for the hit size of each
enemy. Missing schools count as physical. The report gives the sample for encounters with
elemental swings. Resistance values use the Classic formula and have limited validation on
Forever. See [boss gear scores](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#boss-gear-scores-by-swing-school-15-december-2026).

The report's **Before selling gear** table lists bag and bank locations,
the best displayed swap for each saved variant, and which complete sets
use it. It includes tools outside the combat model. Check crafting, travel
and other utility separately. Duplicate locations do not imply that a set
requires every copy. The report uses the saved bank scan, which may be older
than the character snapshot.

**Complete sets without one copy** excludes each piece in a winning set from
all slots, then finds the best remaining tested result for that goal. A ring
in another bag slot can still substitute. The mana comparison keeps the 5%
threat limit. A limited search can miss a better substitute. Each comparison
assumes you keep every other piece.

Builds the table that the item tooltips read: each item's value per encounter profile of one dungeon, against what you wear.

```powershell
.venv\Scripts\python pipeline\build_item_scores.py --inputs inputs\fpl_inputs_zulfarrak.json --report inputs\item-scores.md
```

`--inputs` is a single-zone `fpl_export.py` file. `--out` sets where the table is written (default `inputs\ItemScoreData.lua`), `--report` also writes a readable swap comparison, `--sv` and `--logs` override the export's SavedVariables and log discovery, and `--formulas` takes each ability's damage and hit chances from game formulas instead of the logs. `--history` names the dungeon history (default `inputs\auto\dungeon-history.json`): the 1, 2-4 and 5+ attacker profiles are scored against the enemy level, swing damage, swing rate and number alive of all its pulls near your level, and the report states the sample. The same weighted fight shapes supply starting mana and duration. The script runs the cumulative order through
`pull_sim` to sample damage before each block and the available Light's Fury absorb. It uses those samples
for block damage and Retribution Aura across equipment swaps. The event simulator measures each stat against the cumulative
single-attacker, 2 to 4 attacker, 5 or more attacker and boss encounters. Each step uses 40 paired
runs per shape, the same order and the group healer. The item report lists the sample. The survival
part is the reduction in healer cost relative to the reduction from Stamina. Threat is net of mana.
Resistance uses the profile's school shares and the change in simulated outcomes when swing damage or
other damage falls by 10%. The conversion to resisted share uses the Classic estimate.

The table and swaps use those values for measured stats. Weapon speed, weapon damage, set searches and
other effect channels retain their separate calculations. When a band lacks complete encounters or a
usable Stamina measurement the analytical calculation still supplies scores. `--rate-only` omits event
stat measurements. The harder-enemy scenario uses its own analytical comparison.

`--candidates` also scores a candidate list (the refresh passes `config\candidates\levels_48_60.yaml`) as items in your bags and keeps their rows by Wowhead item id in the table's `catalog`, apart from your own items. Each catalog row is stored as an array in `catalog_fields` order, with its caveat and scenario lists once in `catalog_shared` (`gear_payload.pack_catalog`); the addon unpacks an entry when a tooltip shows it. A tooltip for a listed item you don't carry shows that score; an item outside the list and the table falls back to the addon's estimate from its stats and effect lines.
The export still supplies damage schools and the timing of aura changes. Without the file each profile
uses the export's own pulls.

### Enchants

Items are compared without their enchants, so a score doesn't change with the enchant an item happens to carry and
an enchant you can put on the new item doesn't count against the swap. Each enchant is scored on its own
(`model/enchant_values.py`): one on worn gear by what you would lose by taking it off, any other by what it would
add, in the same Stamina equivalents per profile. The table holds every enchant on your worn, bag and bank items
and the catalogue in `config/enchants.yaml`; the tooltip shows the worn enchant's value, a candidate's own enchant
and its total with the item, and with Shift the best catalogue enchants for the slot. Weapon damage enchants count
on your main hand; a slaying enchant counts only against its creature type, as a separate line.

## Enchant catalogue (`enchant_catalog.py`)

Writes `config/enchants.yaml` from wowsims/forever's item database (MIT licence), which carries Forever's enchant IDs
and stats, plus the effects in `enchant_catalog.EXTRA` read from Wowhead Forever's spell tooltips:

```powershell
.venv\Scripts\python pipeline\enchant_catalog.py --wowsims ..\forever\assets\database\db.json
```

`--wowsims` is the path to `assets/database/db.json`; `--out` sets the file written (default `config\enchants.yaml`).
It keeps one-hand weapon, shield and armor enchants with a stat the model scores or an effect it has a rule for,
and drops an enchant of plain stats that another beats on every slot.

## Items you don't have yet (`prescore_items.py`)

Scores items from a list of their stats against your gear, so you can compare drops before you have them.

```powershell
.venv\Scripts\python pipeline\prescore_items.py --inputs inputs\fpl_inputs_zulfarrak.json --items config\candidates\levels_45_52.yaml --report inputs\prescore.md
```

`--inputs` is a single-dungeon export and `--items` a candidate list from `config\candidates\`. `--report` writes the table to a file as well as printing it, and `--sv` overrides the export's SavedVariables path.

## Item effect coverage (`effect_coverage.py`)

Lists every effect line on your worn, bag and bank items and on candidate lists, and what each counts as:
counted (with where its proc rate comes from), no fight value (with the reason), read by other code, or unread.
An unread line needs a rule in `model/item_effects.py`.

```powershell
.venv\Scripts\python pipeline\effect_coverage.py --inputs inputs\fpl_inputs_zulfarrak.json --items config\candidates\levels_48_60.yaml --report inputs\effect-coverage.md
```

`--inputs` is a model export, `--items` a candidate list (repeat it for several), and `--report` writes the
report to a file as well as printing it. A proc's rate is the tooltip's own number when it gives one. Otherwise
it is your logs' rate once they hold enough procs of a worn item (`defense_calibration.py`, shown in
`defense-validation.md` as `proc_<item id>` rows), else Wowhead Forever's "Proc chance" or "procs per minute",
else wowsims/forever's table in `config/proc_rates.yaml`, and last a default (`item_effects.DEFAULTS`) with a
wide error that widens the gear score's margin.

`--catalog` adds every effect line and set bonus of every wearable item in Forever's game files
(`config/items/forever_items.json.gz`), one row per distinct line, and a count of the no-value lines by reason.
`tests/test_effect_lines.py` fails when any catalog line is unread, so a new rule or reason goes in
`model/item_effect_rules.py`.

## Forever item catalog (`forever_catalog.py`)

Builds `config/items/forever_items.json.gz`, the list of every wearable item in WoW Forever's client data: slot,
armor or weapon type, required and item level, stats in the model's names, weapon damage and speed, stats against a
creature type or in an area type, set, and effect lines as the game prints them, plus each set's bonuses. The source
is wowsims/forever (MIT licence), whose `assets/database` holds Forever's game files read into JSON; the script reads
them at a pinned commit. Combat ratings are turned into percentages at Forever's fixed rates, and numbers that grow
with the player are given at level 60. The refresh reads the catalog for the effect lines of items within 10 levels
of yours (`model/line_values.py`), so the in-game estimate has a value or a reason for each.

```powershell
.venv\Scripts\python pipeline\forever_catalog.py
```

`--commit` reads another wowsims/forever commit, `--source` a local copy of its `assets/database` folder instead
of downloading, and `--out` writes elsewhere. Rebuild it when Forever adds items and wowsims/forever has read them.

## Upgrade plan by dungeon (`gear_plan.py`)

The plan compares sources, lists their upgrades and gives the order of upgrades per slot.
Both candidate tools accept `--history` (default `inputs/auto/dungeon-history.json`).
They use the same level-weighted enemies, simulated blocks and stat corrections as
the tooltip builder where available. The plan averages the change in Stamina equivalents
using each pack profile's cumulative weight and the recorded pull count for other profiles.
The encounter table shows gains above 0.5 Stamina equivalents for items that neither average would list.
Its gains come from the ordinary profiles. Missing comparisons stay unknown and the place totals exclude
these items. Check the required level, set losses and effects the model cannot price before keeping a drop.
The plan shows swaps that change sign between zero and 20 stacks in a separate table. The
harder-enemy calculation changes the enemy and omits corrections fitted to the original
fight. The refresh shares the original measurements and the cumulative rotation search
between processes in its temporary directory. It checks the export and the character's
history with enemy profiles applied before reusing the results. The rotation report
retains the original ability values even when the event simulation chooses another order.
Each score carries its margin (± in the tables), averaged over the profiles with the score's weights. Armor whose
list entry has an `armor_type` other than plate is marked ‡ as loot meant for other classes and stays out of the
place totals and the upgrade order.

```powershell
.venv\Scripts\python pipeline\gear_plan.py --inputs inputs\fpl_inputs_zulfarrak.json --items config\candidates\levels_48_60.yaml --harder 5 1.5 --report inputs\gear-plan.md
```

`--inputs` is a single-dungeon export and `--items` a candidate list whose items name a `place`. `--harder LEVELS HIT_SCALE` adds a second score against enemies that many levels higher whose hits are that many times as large, with ability values from game formulas; `--harder 5 1.5` on a Zul'Farrak export stands for enemies 2 to 3 levels above a level 48 character. `--report` writes the plan to a file as well as printing it, `--quiet` with `--report` prints one summary line instead of the plan, and `--sv` and `--logs` override the export's SavedVariables path and log discovery.

Read the plan with these limits in mind. Every score is for your current level and gear, so an item you can't equip for several levels is scored as if you wore it today. Procs, use effects and the set bonuses of a candidate's own set are not counted and are named in the last column. An item marked † replaces a piece of a set you wear: its score is for the first piece replaced, and a second swap loses further set bonuses that no row shows. Rerun the plan after a new recording or a few levels.

`config\candidates\levels_48_60.yaml` holds 326 items for levels 48 to 60 from eleven dungeons, crafting, vendors and the auction house, read from Wowhead on 2026-12-11. Its header comment says what was left out.

## Complete inventory sets

`model/gear_sets.py` replays each supported land loadout on the encounter's starting mana fractions and
durations. Each slot can keep its worn item. The search excludes hypothetical loot and checks copy and equip
limits on the resulting set. It recomputes set thresholds, weapon speed, enchants and supported effects together.
Unknown effects stay in the caveats. The mana objective maximizes mean ending mana subject to retaining 95%
of equipped threat on average. Balanced uses Stamina equivalents. Survival maximizes mean relative change
in time to death. Damage and threat use mean percentage changes in DPS and TPS.

The generator enumerates up to 16,384 raw combinations and 65,536 combination and sample pairs per encounter.
For larger inventories it retains the equipped set and up to ten leaders per goal as each slot is considered.
This can miss a later set bonus or a swap that resolves an equip restriction. The report and addon label these
searches as limited. Encounter sets without finite survival weights are in `extra_sets` so their other goals
remain available without creating invalid tooltip weights.

## Gear comparison (gear_comparison.py)

Use `--inputs` for the current model export, `--history` for the character's dungeon archive
(default `inputs/auto/dungeon-history.json`) and `--runs` for paired event simulations per fight shape.
Use `--exposure` for a separate paired attack power check on every accepted pull, including spell
damage. It reports the level-weighted duration, sum of enemy lifetimes, incoming swings and damage
taken with the current character and priority. The default comparison uses the same finite HP rosters
as the joint search for event simulation. The rate model keeps fixed durations as a control.
Use `--sample-blocks` to include the simulated block adjustment in the rate calculation.
`--control no-absorb` gives Seal of Fury no Light's Fury absorb in the event simulation and
`--control fixed-length` makes every enemy leave at its recorded time whatever damage it took.
Give `--control` twice for both. The rate columns do not change, so the event columns show how
much of a difference each effect explains. `--healer` adds the group healer to the event simulation and
measures survival by the health missing at each pull's lowest point instead of the melee damage taken; the
item scores use that measure.
The report compares one stat at a time with identical enemy rolls and starting mana fractions.
It isolates melee damage taken. It excludes resistance, set healing and stacking health.

## Joint equipment and rotation comparison (joint_search.py)

Run `pipeline/dungeon_history.py` to refresh the local archive. Supply the current sheet with
`--inputs`, choose `--band` from `1 attacker`, `2-4 attackers`, `5+ attackers` or `Single boss`, and optionally
filter to pulls containing an exact `--enemy` name. The last band includes boss encounters with adds.
Use `--history` to select another archive belonging to the same character. The search requires the
cumulative minimum weight and at least two sessions. A named pack still includes the other attackers.

```powershell
.venv\Scripts\python pipeline\joint_search.py --inputs inputs\current.json --band "2-4 attackers" --enemy "Krol'dok Brute" --bulwark --runs 24
```

`--runs` is the number of simulations per shape and candidate. Repeat with a different nonnegative
`--seed` to check stability. `--bulwark` means the cooldown is available and Forbearance is absent.
It compares saving Bulwark with allowing it at the beginning, middle or end of a median pull. A delayed
cast waits until affordable. The search knows the historical median duration but cannot see upcoming hits.
The character starts with Fury already paid. The search tests the cumulative Fury priorities, including
reserving Holy Shield mana, on the equipped character and each supported individual swap. It lists
unsupported changes. It does not optimize sets, weapons, offhands, other seals or the next pull.

The same enemy rolls and starting mana fractions apply to each candidate. The report shows one example
sequence, the priorities, incoming damage, threat, damage dealt, mana spent, block refunds and ending mana.
Both reports require the recorded hits to account for every enemy death at the logged time and
at least two qualifying sessions. Each enemy starts with its recorded maximum HP. Other players
and pets repeat their recorded hits. The simulated paladin replaces the character's recorded attacks.
When a target dies its remaining attacks stop. The next available target follows the recorded order
of first melee contact. The paladin repeats recorded melee target changes while the new target is alive. Enemies receive their recorded effective heals up to maximum HP while the recipient and
any identified healer are alive. If a target survives longer, external damage continues at its observed effective
rate and previous melee attackers continue at the band cadence. No extra spell hits are invented.
The lowest mean total damage taken per completed pull defines the survival group using the existing 2% tolerance.
With `--rival-tps`, minimize the fraction of enemy time above the melee aggro threshold within that group.
This is a scenario with one rival generating the supplied threat per second on each enemy from contact.
Without that input the comparison uses threat per second. Within 1% of the most threat, prefer more damage.
This experimental report does not change addon priorities or item rankings.

## One item swap on the event simulator (`item_events.py`)

Give `--item-id` and `--old-id` with the effect lines to use the client proc chances when the tooltip has
no chance. The command reports the chance and internal cooldown. It rejects an unsupported line with
the reason. Timed all-school reductions such as Force of Will affect subsequent discrete hits, including
spell damage. The simulator has no hit count for continuous damage.

Scores one item swap on the pulls `talent_events.py` plays (1, 2-4 and 5+ attacker bands and the single boss pulls, group healer, installed orders, paired seeds). The swap's stat changes go onto each pull's sheet through the rate model's `stat_steps`, and the new item's simulated procs (damage, heals, mana and extra attacks on hits, spells, swings at you and blocks) are added to the worn items' procs. Item damage counts as threat. The report gives Stamina equivalents per band and per boss.

```powershell
.venv\Scripts\python pipeline\item_events.py --inputs inputs\auto\Maraudon_20261214_2354_snap227.json --history inputs\auto\dungeon-history.json --rotation inputs\auto\RotationData.lua --stats "Armor=181,Strength=12,Stamina=5,Defense=-7,Spell power=-7" --line "Equip: Deals 20 to 30 Physical damage every time you block." --talent Shieldsworn --runs 24
```

`--stats` is the swap's stat changes by stat_steps name, `--line` an effect line of the new item and `--old-line` one of the item it replaces (both repeatable), `--talent` adds a point to the saved build, `--runs` (default 4) the runs per pull, `--sv` the SavedVariables path and `--report` the Markdown output. 24 runs on 397 pulls take about 2 minutes.
