# Talents and consumables

The talent order, the Shieldsworn respec price, consumables by value per gold and the in-game advice table. The [PC tools index](../pc-tools.md) lists every page.

## Pricing the Shieldsworn respec (`shieldsworn_respec.py`)

Runs each talent build that reaches Shieldsworn in each fight and reports threat and damage taken per second against your current build.

```powershell
.venv\Scripts\python pipeline\shieldsworn_respec.py --inputs inputs\auto\Zul_Farrak_20261209_0204_snap41.json --keep-pursuit --report inputs\shieldsworn.md
```

`--keep-pursuit` keeps Pursuit of Justice and prices the level 49 to 52 talent points instead of a respec. `--shared-cooldown` is the low case, where the strike's Shield Specialization proc shares the blocks' 3 s cooldown. `--mobs` (default 1 2 4), `--length` and `--start-mana` set the fights, `--report` writes the table, and `--sv` overrides the SavedVariables path.

## Talent order to 60 (`talent_path.py`)

Orders the talent points from the saved build to level 60, one per level. It reads the talent tree from the snapshot (tab, row, rank and rank text of every talent), runs each build through the rotation simulator in each fight, and values it against the saved build in Stamina equivalents: percent reduction in survival cost plus percent threat, over the same for one point of Stamina. The order chosen is the one whose builds are worth most summed over the levels, so a talent that pays at its last rank, or sits in a row that opens later, is weighed against points that pay at once. The report gives the talent for each level, the build's value, its threat and damage taken in each fight, and the next best point.

```powershell
.venv\Scripts\python pipeline\talent_path.py --inputs inputs\auto\Zul_Farrak_20261209_0204_snap49.json --drop "Pursuit of Justice" --jobs 4 --report inputs\talent-path.md
```

`--drop TALENT` adds a second order with that talent's points freed and spent at the current level, to price keeping it. `--to-level` (default 60) ends the order sooner. `--mobs` (default 1 2 4), `--length` and `--start-mana` set the fights (defaults: the export's median pull). `--threat-weight` (default 1) is the percent threat counted per percent reduction in survival cost, `--iron-creed-reduction` sets Iron Creed's damage reduction per rank in percent (default: the rank text's), and `--shared-cooldown` is the low case for Shieldsworn, as in `shieldsworn_respec.py`. `--end-weight` is how many levels the last build counts for when the order is chosen (default: one for each level before it). `--beam` (default 6) is the number of builds extended at each level, `--priorities` (default 12; 0 for all) the number of priorities kept from each probe build for the search, and `--jobs` the number of processes. `--report` writes the table, and `--sv` overrides the SavedVariables path.

Stats, spell ranks and enemies stay the export's at every level; only the talents change. The script's docstring lists what each talent is taken to do; a talent it has no number for is never picked, and the report names those.

`--nearby MOVES` (0 to 5) compares builds instead of ordering points, for a level 40 or higher Paladin with Holy Shield. It lists every legal build that spends the whole budget and moves at most that many spent points, varying Toughness, Anticipation, Deflection, Iron Creed, Benediction and Shieldsworn, and runs each in the same fights. For each point budget the report names the build with the most threat and the one that takes the least damage, among builds no worse than the saved one on both. The tree checks are strict here: every purchased talent must sit where the [Paladin tree](https://wowforever.gg/en/talents/paladin/) puts it, and a talent needs the talent its arrow comes from (Holy Shield for Shieldsworn).

The snapshot gives spent and unspent class points and does not identify Legacy perks. `--legacy-points` (0 to the [launch cap of 16](https://worldofwarcraft.blizzard.com/en-us/news/24315821/), the default) is a hypothetical Legacy total. The [Legacy tree](https://wowforever.gg/en/talents/legacy/) requires five ranks of Well Rested before Talented, and each Talented rank starts class points one level earlier, up to 51 points. The report adds one budget per Talented rank that fits; `--legacy-points 0` compares only the points recorded on the character.

```powershell
.venv\Scripts\python pipeline\talent_path.py --inputs inputs\auto\Zul_Farrak_20261209_0204_snap49.json --nearby 2 --jobs 4 --report inputs\talents.md
```

`pipeline/talent_tree.py` holds the tree's layout, the point budgets and the list of nearby builds.

## Talent order on the event simulator (`talent_events.py`)

Both scripts use the event simulator. The described fights use eight paired trials per order. The cumulative planner uses complete recorded and projected pulls in the 1, 2-4 and 5+ attacker bands near your level, with the group healer, each band's installed order from `RotationData.lua` and each pull's level weight. Every build meets the same rolls, so small differences stay readable. A build's value is in the gear scores' unit, Stamina equivalents: the change in survival cost (healer mana, lowest health and the group's damage, as the live order picks use) times the danger scale, plus the percent change in threat net of mana, over one Stamina's survival change, weighted over the bands. A band whose order leaves Holy Strike out also tries it with Holy Strike after Holy Shield, because Shieldsworn and Sacred Arbiter change what Holy Strike is worth. The saved ranks of Shieldsworn, Sacred Arbiter and Sanctified Judgement are applied to every event simulation (`pull_sim_report.with_saved_talents`), so the gear scores and the live orders model them once taken. The docstring lists what each talent does in the simulator.

```powershell
.venv\Scripts\python pipeline\talent_events.py --inputs inputs\auto\Maraudon_20261214_2354_snap206.json --history inputs\auto\dungeon-history.json --rotation inputs\auto\RotationData.lua --drop "Pursuit of Justice" --per-point --jobs 4 --report inputs\talent-events.md
```

`--history` is the dungeon history the rotation tables use and `--rotation` the installed `RotationData.lua` (its band orders; the threat per mana comes from `rotation-comparison.md` beside it). `--runs` (default 6) is the runs per pull and build, `--beam` (default 4) the builds extended at each level, `--threat-weight` (default 1, the gear scores' value) the percent threat counted per percent survival, `--drop TALENT` adds the order with that talent's points freed, `--per-point` adds each open talent's value per point against the saved build with its standard error, `--jobs` the number of processes, `--report` the output file and `--sv` the SavedVariables path. On 358 pulls with `--drop`, `--per-point`, 6 runs and 4 processes it took about 75 minutes. The refresh's search (`advice_data.py`) uses 1 run and a beam of 1: about 4 minutes on 2 processes, with the same order except near-ties.

`--full` offers the talents `talent_path.py` does not price as well (`FULL_TREE`: Vengeance, Eye for an Eye, Spiritual Focus, Reverence, Consecrated Ground, Healing Light, Champion of the Light, Purifying Power, Seal of Command, Holy Shock, Repentance, Divine Precision). Their effects and sources are in `Events.full_tree` and the constants above it; a build that leaves out a saved Protection talent loses its effect the same way (Redoubt, Reckoning, Improved Righteous Fury, Shield Specialization, Sacred Duty, Templar's Bulwark, Holy Shield, Swift Judgement, Precision). `--boss` adds the single boss pulls as a band played with the 1 attacker order. `--spread` plays Vindication spread by tab targeting: white swings and Holy Strike go to an engaged enemy without the debuff while your target has it. Repentance is priced as an upper bound, with every enemy counted as a Humanoid, because the pulls carry no creature types. The pulls are single fights, so talents that act only through cooldowns longer than a pull (Sacred Duty, Guardian's Favor) or through heals the orders never cast (Healing Light, Holy Power, Illumination, Divine Favor) show no value here.

## Talent builds over whole runs (`talent_runs.py`)

Checks talent builds on whole recorded dungeon runs, with mana, cooldowns and Forbearance carried from pull to pull, as `run_orders.py` plays them. `talent_events.py` plays one pull at a time, opening each pull at its recorded mana and pricing mana at the rotation tables' threat per mana; here a talent that returns mana (Sanctified Judgement) shows its value in the pulls after it. Each build is the saved build plus the points `--build` names, with the same talent effects as `talent_events.py`, played on the installed orders with the Auto switch and emergency ladder. A run logged before Shieldsworn was taken plays with Shieldsworn added. The report gives each build's change in survival cost, threat, damage done and taken against the saved build, with two paired standard errors, and the mana its pulls open with.

```powershell
.venv\Scripts\python pipeline\talent_runs.py --template inputs\auto\Alcaz_Prison_20261216_0043_snap268.json --logs "C:\Program Files (x86)\World of Warcraft\_forever_\Logs\WoWCombatLog-121526_194404.txt" --build "Plan at 60=Sanctified Judgement+3,Sacred Arbiter+1,Deflection+4" --build "Toughness instead=Sanctified Judgement+3,Sacred Arbiter+1,Toughness+2,Deflection+2" --report inputs\talent-runs.md
```

`--template` is an export whose snapshot is whole (its saved talents are the base build), `--sv` the SavedVariables matching it, `--history` (default `inputs\auto\dungeon-history.json`) and `--rotation-data` (default `inputs\auto\RotationData.lua`) the history and orders `run_orders.py` reads, `--logs` the combat logs holding the runs, `--build LABEL=TALENT+N,...` one build (repeatable; `TALENT-N` takes points off, and `Stamina+N` adds N Stamina, the gear scores' unit), `--runs` (default 20) the paired trials per run and build, `--level` the level the runs are weighted to (default the template's), `--workers` the logs played at once and `--report` the output file. Two runs with nine builds take about a minute and a half on two processes. The code is in `pipeline/talent_builds.py`; the refresh uses it through `advice_data.py`.

## Item lines that change your abilities (`modifier_events.py`)

Values the item lines that change a paladin ability ("Reduces the cooldown of your Hammer of Justice by 10 sec", "Increases the damage of your Judgement ability by 4%") on the event simulator, with the pulls, orders and scoring of `talent_events.py` plus the single boss pulls. `model/paladin_mods.py` reads each line into one or more modifiers; the script plays each modifier on every pull against the saved build with paired seeds and writes its Stamina equivalents per band to `inputs\auto\ability-modifiers.json`, which the item scores read. A modifier of Seal of the Crusader also plays each order with Seal of the Crusader first, since the installed orders may leave it out. A modifier worth nothing in every band gets a reason in the same file ("your rotation doesn't cast Cleanse"), which the addon's tooltip shows as "No fight value". The refresh runs it after the rotation tables when the file is missing, a day old or from another level (about 3 minutes); the item scores use it from the next build.

```powershell
.venv\Scripts\python pipeline\modifier_events.py --inputs inputs\auto\Maraudon_20261214_2354_snap227.json --history inputs\auto\dungeon-history.json --rotation inputs\auto\RotationData.lua --report inputs\ability-modifiers.md
```

`--history` and `--rotation` are as for `talent_events.py`, `--sv` the SavedVariables path, `--runs` (default 2) the runs per pull and modifier, `--out` the JSON file (default `inputs\auto\ability-modifiers.json`) and `--report` a Markdown table of the values with the standard error of the survival part.

## Consumables by value per gold (`consumables.py`, `auction_prices.py`)

Values every consumable in `config\consumables.yaml` with the stat model on the export's character, in Stamina equivalents while its effect is up, and divides by what keeping it up costs per hour at Auctionator's last scanned prices. The report starts with what to buy in order: each row adds a consumable or puts a better one of the same group in its place, most value per gold per hour first. Elixirs, food, weapon oils, scrolls, potions and armor kits follow in full.

A group holds the consumables that do not stack with each other. Elixirs are grouped by stat, as in Wowhead's Forever stacking guide: one elixir per stat counts, and a school damage elixir such as Elixir of Holy Power is a group of its own beside Greater Arcane Elixir. `class_buffs` in the same file names the stats your group's class buffs already give (Stamina from Power Word: Fortitude); that part of an elixir's or scroll's effect is left out, so a Scroll of Stamina has no value and Elixir of Brute Force counts its Strength only. Food and alcohol keep theirs.

```powershell
.venv\Scripts\python pipeline\consumables.py --inputs inputs\auto\Zul_Farrak_20261209_0204_snap49.json --report inputs\consumables.md
```

`--prices` names the `Auctionator.lua` to read (default: the one beside the SavedVariables file the export names), and `--realm` the realm in its database (default: the one with the most prices). `--level` lists what is usable at another level; the values stay the export's character's. `--config` reads another consumables file, and `--report` writes the tables.

`auction_prices.py AUCTIONATOR_LUA [ITEM_ID ...]` prints the realm, the number of priced items and the listed items' prices. It reads Auctionator's price database in its version 8 format: each realm's strings of CBOR, with the last scan's lowest price per item. Auctionator writes the file when you log out or type `/reload`.

## Talent order and consumables in game (`advice_data.py`)

Writes `AdviceData.lua` (`FPLAdvice`), the table the addon reads for the talent line on the rotation panel and for the consumables in its prep list. The talent part is the order from the saved build, one talent and rank per level: [`talent_events.py`'s](#talent-order-on-the-event-simulator-talent_eventspy) when `--history` (the dungeon history) and `--rotation` (the installed `RotationData.lua`) are given, as the refresh does, otherwise `talent_path.py`'s. A plan kept from the other search is searched again. When a new event search ends on another build than the stored plan, and the saved build is still on that plan, both final builds are played on the newest three near dungeon logs with mana carried between pulls (`talent_builds.plan_check`, 10 trials, about half a minute per log); the stored order stays unless the new build has a lower survival cost by more than two paired standard errors, or the same survival and more threat. The refresh log says which order it kept. The consumable part is `consumables.py`'s table by group, each group's items best first, with the item the buying order holds for the group within a budget.

```powershell
.venv\Scripts\python pipeline\advice_data.py --inputs inputs\auto\Zul_Farrak_20261209_0204_snap49.json --out inputs\AdviceData.lua --plan inputs\auto\talent-plan.json
```

The talent search takes a minute or more, so `--plan` names a file that keeps the order between runs. The order is searched again when the file is missing or another character's, when the saved build is neither the plan's start nor the build after one of its steps, or when the character is three levels past the level the plan was made at. `--replan` searches it whatever the file holds, and `--jobs` (default 2) is the number of processes the search uses. Without `--plan` every run searches. `--kept` names a file that stores the consumable groups of the last run that had values. When the model has no values for an export, because healing covers all the damage of its pulls, the table takes the stored groups for the same character within three levels, and the output line says so.

The table covers foods, weapon oils and consumables with buff IDs the exporter recognizes.
The addon checks Well Fed for food and the main-hand temporary enchant for oils. Sharpening stones
and weightstones depend on weapon type and are omitted. `--budget GOLD` (default 0.5) limits the
buying plan in gold per hour. The [missing consumables list](../user-guide.md#prep-and-talents) distinguishes
budget picks from alternatives. Without prices there are no budget picks. `--prices` and `--realm`
work as in `consumables.py`. Use `--sv` for another SavedVariables file.

The table holds the character's GUID, and the addon ignores another character's. `fpl_refresh.py` runs this script after the rotation orders.
