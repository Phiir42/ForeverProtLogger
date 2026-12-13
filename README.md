# ForeverProtLogger

A WoW: Forever addon (`/fpl`) and Python companion scripts. Together they feed the Protection Paladin stat-weight model in `model/forever_prot_weights_model.py` from recorded game data instead of screenshots.

The [project vision](docs/project-vision.md) describes the local character simulator, encounter-specific gear scores in item tooltips, and rotation optimization. For work with Codex or Claude Code, see the [shared instructions](AGENTS.md) and [project handoff](workflow/HANDOFF.md).

## Status (0.5.60)

The watcher updates [prediction accuracy](inputs/auto/accuracy.md) and [enemy profiles](inputs/auto/enemy-profiles.md) locally. Open **Dungeon alternatives** in a performance report to compare gear, talents and rotations across a recorded run. The [PC tools guide](docs/pc-tools.md#dungeon-history-dungeon_historypy) explains the evidence and assumptions.

The background refresh updates [Wisdom calibration](docs/pc-tools.md#wisdom-calibration-wisdom_calibrationpy) after a save. Open `inputs/auto/wisdom-validation.md` for predicted and observed returns. The dungeon, rotation and gear reports include **Gear and Wisdom**, which compares single-item swaps at the same starting mana percentage and duration.

Open `inputs/auto/defense-validation.md` for defensive talent and item measurements. Each [dungeon report](docs/pc-tools.md#post-dungeon-performance-performance_reportpy) includes a mana audit for same-level replays and simulated survival, mana and threat outcomes for each encounter profile with starting mana data.

Read **Adaptive rotation** for one fight and **Consecutive pulls** for a series of fights. The latter carries mana between pulls and compares extra drinking with continuing immediately after the recorded gap. **Prediction accuracy** separates historical estimates from forecasts scored during play.

Use `/fpl rotation` to see the next spell. With a current rotation table, the advisor can show a cheaper Consecration rank, reserve mana for Holy Shield and switch seals. The time estimate is for the current target. **Save mana**, **Build threat** and **Recover threat** require readable party data. The panel only recommends actions. Its new combat readings still need verification on Forever.

Item tooltips compare a bag item or an item link with your equipped gear for each recorded encounter. The score table also holds each worn item's own value, which is what taking it off would lose. See [Encounter gear scores](#encounter-gear-scores).

The API probe ran on the Forever client with 0.1.x. Its findings are summarised below, and the raw output is in `docs/probe/`. Character snapshots, the commands and the export were built in 0.2.0 and ran through Zul'Farrak on 2026-12-09: login and talent snapshots, 19 pulls and the probe. The export popup has not been tried in game. The bank scan ran on 9 December with 0.4.0 (see [Bank](#bank)).

Forever blocks the combat-log event for addons, so the per-pull combat numbers come from the native combat log, which `pipeline/parse_combatlog.py` reads. The addon adds combat start and end, the buffs at pull start, and checks of what the game lets it read in combat. Automatic combat logging covers all zones by default.

Since 0.3.0 the addon samples your threat on your target through each pull, so `pipeline/threat_join.py` can set it beside what the log shows you did. The SavedVariables of 9 Dec hold 70 Badlands pulls with samples but logging off, and 13 solo Durotar pulls with a log. Those read white swings at ×1.80 and Holy damage at ×3.42, which is Righteous Fury's Holy bonus multiplying its bonus to all threat ([threat samples](docs/pc-tools.md#threat-samples-beside-the-log-threat_joinpy)). The 31 Wailing Caverns pulls of 9 December read 1.92, against 1.90 for multiplying and 1.50 for adding, so the model multiplies (`RF = 'mult'`).

For the level-47 Zul'Farrak run, `fpl_export.py --snapshot 2 --instance "Zul'Farrak"` matched 17 of 19 addon pulls. One had only 0.023 s of log coverage and one had no match. The level-48 snapshot #9 has no recorded pulls. The model accepts the export with `--inputs`. [Model inputs](docs/pc-tools.md#model-inputs-fpl_exportpy) gives the source and limits of each measurement.

`pipeline/rotation_report.py` compares the recorded Zul'Farrak casts with a shared priority and a timed search (`model/rotation_search.py`); see [Rotation comparison](#rotation-comparison). In game, the addon shows the priority for the pull size and marks the next ability ([Rotation in game](#rotation-in-game)). A scheduled task can rebuild the gear scores and the rotation orders after each save ([Background refresh](#background-refresh)).

## Layout

```
addon/ForeverProtLogger/
                     the addon: recorder (ForeverProtLogger.lua, Tooltips.lua, Events.lua, Snapshots.lua, Pulls.lua,
                     Autolog.lua, Probe.lua, Commands.lua), item tooltip scores (ItemScores.lua), the rotation
                     list (Rotation.lua) and its panel (RotationFrame.lua), settings page (Options.lua), minimap button
                     (Launcher.lua), key bindings (Bindings.xml) and manifest
pipeline/            PC pipeline: parse_combatlog.py (native log), fpl_export.py (SavedVariables + logs -> model inputs;
                     its parts are fpl_common, fpl_sv, fpl_logs, fpl_items, fpl_buffs, fpl_char, fpl_fits,
                     fpl_logvalues and fpl_sections), threat_join.py, target_effects.py, build_item_scores.py (tooltip score table),
                     prescore_items.py (items not yet owned), gear_plan.py (upgrade plan by dungeon),
                     rotation_observations.py, rotation_conditions.py, rotation_ranks.py, rotation_report.py,
                     rotation_theory.py, pull_sim_report.py, shieldsworn_respec.py,
                     talent_path.py (talent order to 60), consumables.py and auction_prices.py (consumables by
                     value per gold), advice_data.py (both as a table for the addon), fpl_refresh.py (background
                     rebuild), level_gap_outcomes.py, reckoning_rate.py, redoubt_rate.py; requirements.txt
config/              constants.yaml (paths and game data), consumables.yaml (consumable effects),
                     candidates/ (item lists for prescore_items.py and gear_plan.py)
tools/               deploy.ps1, install-refresh-task.ps1
model/               stat-weight model (forever_prot_weights_model.py), its modes (model_modes.py), encounter_scores.py,
                     ability_formulas.py, rotation_search.py, rotation_calibration.py, pull_sim.py (whole-pull simulator)
docs/                project-vision.md, addon-design.md (the addon spec), pc-tools.md, savedvariables-schema.md, findings.md,
                     parser-validation.md, prompt.md, probe/ (raw probe output),
                     model/ (the model docs), reference/ (the paladin research copy, and MidnightGatherLogger for style only; not shipped)
tests/               Lua 5.1 mock of the Forever client, the addon tests, and tests of the scripts and model
workflow/            HANDOFF.md (open work), IN_GAME_CHECKS.md, TEXT_CHANGES.md and review records
.github/workflows/   tests.yml: the test suite on each push and pull request
inputs/              local model exports, gear scores and reports (gitignored)
```

## Install

1. Run `tools\deploy.ps1`. It copies `addon\ForeverProtLogger\` into `C:\Program Files (x86)\World of Warcraft\_forever_\Interface\AddOns\`. All paths are in `config/constants.yaml`.
2. The `.toc` declares `## Interface: 16001`, the same number other Forever addons use (client 1.60.1). If the game lists it as out of date, tick **Load out of date AddOns**.
3. `/reload` (or log in). The addon prints nothing at login unless debug mode is on (`/fpl debug on`); `/fpl` shows its status. On a fresh installation the first login snapshot follows about eight seconds later.

Everything the addon records stays in memory until you `/reload`, log out or disconnect. Only then does the game write `WTF/Account/<account>/SavedVariables/ForeverProtLogger.lua`.

## Encounter gear scores

Cursed Murloc Eye estimates 2 Shadow damage per landed melee swing, Holy Strike, Judgement of Fury or Consecration tick per target. It uses 8 damage against the [Blindlight tribe](https://warcraft.wiki.gg/wiki/Blindlight_tribe) in Blackfathom Deeps (NPCs 4818–4820 and 6243) and enemies with Murloc in their name. The score uses the share of eligible hits on those targets in each profile. Unrecognized enemies receive the base damage. The estimate assumes no cooldown, resistance, critical bonus or extra triggers from seals, retaliation or other procs. Trigger eligibility still needs an equipped combat log.

Use `/fpl gear` out of combat to see the balanced gear changes for each recorded encounter. To focus on one fight, try `/fpl gear damage ghamoo-ra` or `/fpl gear mana 2-4`. The goal can be `balanced`, `survival`, `damage`, `threat` or `mana`. The encounter is optional. Use its name or `1`, `2-4` or `5+`. The addon lists swaps from the equipped set and their saved bag or bank locations. Check the tradeoffs before changing equipment. The addon never equips items.

The PC compares complete sets on land. It checks distinct item copies, equip limits and set thresholds across all changed slots. Very large inventories use a limited search, marked in the output. Mana selects the most ending mana among sets with at least 95% of your equipped threat on average. Damage, threat and mana can still be compared when healing and absorbs cover incoming damage. Survival and balanced scoring require finite modeled time to death.

The command and the **Best gear sets** section of the generated report show the mean change in Stamina equivalents, time to death and threat over each encounter's pulls. The combined Stamina score determines the winner. The search uses land movement and the same shield and weapon requirements as the tooltips. It skips combinations without a finite time to death. Check the saved inventory before changing gear. The command lists all changes together and stops showing the old comparison once your equipment changes.

A boss name includes all recorded variants. For example, `/fpl gear damage geilhast` compares the available fights and `/fpl gear damage geilhast with adds` selects only kills with multiple attackers. Other pulls include incomplete encounters and mismatched pull and kill times. Automatic single-boss buff advice uses only the plain boss entry. When adds join, the rotation follows the pack size. Aura advice uses the current enemy count if the log shows that count while the boss was alive, with at least two seconds and two incoming swings observed.

Hover a bag item or chat item link. Each row gives the change from the equipped item in **Stamina equivalents**, combining modeled survival and threat. Positive favors the candidate. A ring or trinket uses the best legal replacement slot for each encounter. The header names the worn item it replaces, and a pull size scored from fewer than 3 pulls is grey with its pull count. An amber "Estimate from stats only" line marks a score from the item's stats alone. Hold Shift for the details: the source dungeon and combat level, the slot each encounter replaces, and caveats for item effects or set bonuses outside the calculation. A zero can occur when both items provide benefits the model cannot value.

Hover an equipped item (in the character pane, or a chat link of a worn item) to see "FPL item value / equipped": one row per pull size with what the item is worth, the Stamina equivalents you would lose by taking it off (whole numbers from 10, one decimal below). Below that, "Best upgrade" lists the best scored bag or bank item for the slot per pull size ("+1.2 <name>"), when any beats the worn item. Rings and trinkets use the slot you hover, and a candidate counts for the slot it scored best in. Movement speed counts in every value (time spent moving between mobs is time without swings), and swim speed gets an indented "underwater" line under each pull size, in upgrades and equipped values alike. A weapon's value counts its damage and speed against bare hands (where bare hands would make Seal of Fury's absorbs cover all the modeled damage, that pull size keeps the stats-only value and says "Weapon damage and speed not counted"), and a slaying enchant adds an indented line under each pull size with what it adds against that kind of enemy ("vs beasts (Beastslaying +6)"). Hold Shift for the dungeon and combat level, the item's caveats (for example a shield's block chance and Holy Shield, which its value leaves out, or an effect the model leaves out, named by when it would matter, such as "Mounted, not in combat"), and "No scored upgrade in your saved bags" when nothing beats it. Hold Shift before you hover: pressing it over an open tooltip doesn't redraw it. A score table built before worn values were added shows "FPL upgrade score / equipped" with only the best upgrades.

Hover loot, a vendor item or a chat link to compare it before you own it. FPL reads the displayed variant from the game and applies the latest encounter weights. It flags omitted effects and requirements in amber. Hold Shift before hovering for the full list. A piece with no readable modeled stats or recognized effect gets no numeric estimate. Cursed Murloc Eye and Satchel of Potions have separate previews when their effect text matches.

Weapon estimates use the change in damage per second and swing speed when both weapons have readable values. Two-handed items replace both hand slots. The estimate omits changes to shield mechanics. New set bonuses and unique group limits need a full check. Items scanned in bags or the bank receive whole-loadout swap scores when supported. If the character, level, equipped variants or talents change, rebuild for the new loadout.

A trinket's use effect counts when `constants.yaml` lists it under `use_effects` with what one use is worth, read from the combat logs. The score counts one use per cooldown of dungeon time, spread over the pulls: with a pull every `PULL_INTERVAL` seconds (the export's mean start-to-start time, 71 s in Zul'Farrak), a 10-minute trinket is ready in about 1 pull in 8. Satchel of Potions is listed: per use, 80 health and 188 mana on average, from Phiir's 62 uses (Healing Potion, Restore Mana, Speed, or about 220 Nature damage to yourself). Its tooltip row says "Use effect averaged over pulls". Dog Whistle isn't listed: its hound dealt a median of 83 damage per summon over 35 summons, and its threat is the hound's, so it still counts as nothing.

The addon writes what it records to its SavedVariables file only on `/reload` or logout, and the score table is built on your PC from that file. When an item in your bags or bank was saved after the table was built, its tooltip says the table is out of date. Type `/reload`, run the two commands below, then `/reload` again. When no saved scan holds the item, the tooltip asks you to put it in your bags and type `/fpl snapshot` and `/reload` first, so that the file has it.

The first local score table pairs level-48 snapshot #9 with level-47 Zul'Farrak combat. It uses one Gahz'rilla pull and three non-boss groups. Two pulls had one attacker, five had 2–4, and eight had 5–11. One other pull had no incoming attackers. Each group supplies its own attack rate, enemy stats, starting mana and pull durations. The five-piece Krol'dok Stamina proc still needs a recording in the current gear.

To rebuild from the existing level-48 projection and install it, run these commands from the repository root.

```powershell
.\.venv\Scripts\python.exe pipeline\build_item_scores.py --inputs inputs\fpl_level48_projection_zulfarrak_2026-12-09.json --report inputs\encounter-gear-scores.md
.\tools\deploy.ps1
```

To recreate the example JSON from the original log and SavedVariables, use the recorded combat window with the newer snapshot. The addon keeps whole only the newest 20 snapshots, and `--snapshot` needs its snapshot whole: the `--snapshot 2` recipe below stops from the 22nd saved snapshot, this one from the 29th and `--snapshot 13` from the 33rd. The exporter stops on a slimmed `--snapshot`. A slimmed snapshot in effect for some of the pulls doesn't stop it: the exporter gives it back its item tooltips and spellbook from the addon's text archive (below). An item tooltip comes back when exactly one archived text for that item string was first seen at or before the snapshot and last seen at or after it. The spellbook is every spell with such a text, with its tooltip when exactly one covers the snapshot; a talent spell needs the snapshot's ranked talents to name it. Once the archive has reached `settings.keep_texts`, only texts first or last seen at that snapshot count. Spell costs, cooldowns, aura and talent texts and the weapon's temporary enchant aren't archived and stay unknown. With snapshots #1 to #6 slimmed in memory, the Zul'Farrak exports with `--snapshot 13` and the default snapshot give the same values as with them whole. A pull whose snapshot gets nothing back loses its weapon and spell ranks, the values that need them (Holy Strike's base, the melee swing share, the damage values that check a spell's rank) leave it out, and the export says which snapshots were slimmed and what came back.

```powershell
.\.venv\Scripts\python.exe pipeline\fpl_export.py --snapshot 9 --since 2026-12-09T02:04 --until 2026-12-09T02:30 --instance "Zul'Farrak" --out inputs\fpl_level48_projection_zulfarrak_2026-12-09.json
```

For a subsequent run, use `/fpl snapshot` to capture new bag gear, then `/reload` to save. Generate a single-instance export with the intended snapshot and combat window, and pass its JSON file to `--inputs`. The builder checks the snapshot and matches each native pull by session, index, start time, duration and attacker count. It looks in the configured active and archived log folders. Use `--sv` or `--logs` to supply another location. The generated score table and optional report stay in `inputs/`. Reload the UI after deployment. If the open client has not discovered the new addon files, restart it once.

## Commands

### Post-dungeon performance

The background refresh writes `inputs/auto/<dungeon>_<date>_<time>_performance.md` for the newest run it can export. Its filename is in `inputs/auto/last-refresh.md`. The report still runs when the gear model cannot score the dungeon or the rotation search cannot find one priority for every pull.

To review a single dungeon export separately, run the following from the repository root with your export path.

```powershell
.\.venv\Scripts\python.exe pipeline\performance_report.py --inputs inputs\auto\Blackfathom_Deeps_20261211_1609_snap79.json
```

Open `inputs/dungeon-performance.md` or choose a path with `--out`. The report accepts the rotation comparison's `--sv`, `--logs` and `--reference-inputs` options. Supply a reference for the same pulls at the recorded level when projecting a different level.

In **Mana for the next pull**, compare threat and mana saved by keeping at least the replay's ending mana. Both searches preserve modeled damage prevention. The cast review shows the sequence to use when saving mana changes the recommendation.

**Single-target seal decisions** compares Fury, Crusader and Wisdom by starting mana and time remaining. Expand the tables for threat, ending mana and damage. The rotation panel uses the PC table when it can read one enemy's falling health, your mana and tanking status. It keeps the ordinary priority when those readings are unavailable. Run the rotation export with `--addon-data` or let the background refresh generate the table.

To compare talent changes on the same pulls, run the [talent optimizer](docs/pc-tools.md#talent-comparison-talent_optimizerpy).

```powershell
.\.venv\Scripts\python.exe pipeline\talent_optimizer.py --inputs inputs\auto\Blackfathom_Deeps_20261211_1609_snap79.json
```

Open `inputs/talents.md` for threat and defense recommendations. The report separates your saved point budget from hypothetical Legacy allocations. Use `--legacy-points 0` to compare only the points recorded on your character.

The first table uses combat log damage, mana readings and casts. The addon records changes in your current target's threat readings. The tanking fraction counts usable readings, so it cannot tell you how long you held threat across the pack.

The Effects section lists debuffs on you and effects other players or pets placed on enemies you fought. Expand a pull to see casters, targets, spell IDs, known ranks, timing, stack changes and overlapping hits. The summary counts effect records, so refreshing an effect does not add a second record. The native log labels some beneficial spells as debuffs. Missing events can leave the start or end uncertain. See [pull records](docs/pc-tools.md#pull-record-schema-1) for the exported fields.

The second table compares two simulations on the selected snapshot. The timed search knows when the pull ends and can spend more mana. Check ending mana and the cast changes before trying a sequence. An asterisk marks a replay that conflicts with the modeled global cooldown. These comparisons are excluded from the total threat change. The cast review explains missing comparisons and the report lists excluded export records.

### Rotation comparison

When the export records a 1.15 haste multiplier at pull start, replay and search use a 1.304 s global cooldown after Consecration, Holy Shield, Seal of Fury, Seal of the Crusader, Righteous Fury and Blessing of Kings. The model assumes that haste lasts for the pull and applies it to any remaining global cooldown from a cast just before combat. Holy Strike keeps its 1.5 s global cooldown. Individual spell cooldowns and the saved cast time of Hammer of Wrath stay unchanged. See the [timing measurements](docs/parser-validation.md#warchiefs-blessing-and-the-global-cooldown-2026-12-11) for the sample sizes and mana limitations.

Run this from the repository root to compare the current gear and talents with the casts recorded in Zul'Farrak. The single-instance exports must cover the same combat window. Use the combat-level export as both character and reference to analyze the original build.

```powershell
.\.venv\Scripts\python.exe pipeline\fpl_export.py --snapshot 2 --since 2026-12-09T02:04 --until 2026-12-09T02:30 --instance "Zul'Farrak" --no-diff --out inputs\fpl_inputs_zulfarrak_2026-12-09.json
.\.venv\Scripts\python.exe pipeline\fpl_export.py --snapshot 13 --since 2026-12-09T02:04 --until 2026-12-09T02:30 --instance "Zul'Farrak" --no-diff --out inputs\fpl_rotation_level48_zulfarrak.json
.\.venv\Scripts\python.exe pipeline\rotation_report.py --inputs inputs\fpl_rotation_level48_zulfarrak.json --reference-inputs inputs\fpl_inputs_zulfarrak_2026-12-09.json --refine --report inputs\rotation-comparison.md --json inputs\rotation-comparison.json
```

The addon has since slimmed snapshot #2, so the first command now stops. The reference export made before that still works: `rotation_report.py` checks a reference export against its saved snapshot, and accepts a slimmed one when the addon's text archive gives back every equipped item tooltip.

The report compares the recorded cadence, a priority order shared across each profile, and a sequence optimized for each pull. Both alternatives aim to increase total threat while retaining modeled damage prevention. The shared priority uses an aggregate prevention requirement. The timed search applies the requirement to each pull. It preserves recorded utility casts and their resource costs. Its knowledge of enemy lifetimes and incoming swings makes it a retrospective comparison. A second shared-priority comparison requires each pull to retain its ending mana as well as its prevention. A holdout check chooses the primary shared priority on the other pulls when a profile has multiple samples.

The search defaults to half-second decisions and up to 128 candidate states at each decision point. The optional `--refine` pass tries quarter-second decisions with 256 states and retains the better qualifying sequence. Use `--step` and `--beam-width` to set the initial resolution. The original timestamps, predicted alternatives, ending mana, constraint discrepancies and encounter assumptions are available in the local results. The [rotation guide](docs/model/forever-prot-rotation.md) also contains the earlier level-45 analysis.

### Rotation from game formulas

`pipeline/rotation_theory.py` finds the best priority for a fight you describe instead of one you recorded: enemy level, number of enemies, pull length and starting mana. It takes the character, spellbook and talents from an export, and each ability's damage from game formulas in [`model/ability_formulas.py`](model/ability_formulas.py): the rank's tooltip less its spell power coefficient times the spell power it was read at, plus the coefficient times your spell power, 43% of weapon damage for Holy Strike (the weapon's own damage plus attack power over a 2.4 s swing, whatever the weapon's speed), a Classic hit table from the level difference, armor on white swings, crits, and a multiplying Righteous Fury (x1.8, then x1.9 on Holy). It also tries each lower Consecration rank in place of the highest one, with no downrank penalty.

```powershell
.\.venv\Scripts\python.exe pipeline\rotation_theory.py --inputs inputs\auto\Wailing_Caverns_20261209_2031_snap41.json --mob-level 20 --mobs 1 2 3 5 --report inputs\rotation-theory.md
.\.venv\Scripts\python.exe pipeline\rotation_theory.py --check inputs\auto\Wailing_Caverns_20261209_2031_snap41.json inputs\auto\Zul_Farrak_20261209_0204_snap41.json
```

`--length` and `--start-mana` set the pull (default: the export's median pull), `--mob-armor` the armor (default: the export's, or an estimate from the mob level), `--recorded` uses the sheet with its buffs, and `--set SP=120 AP=500 MOB_RAW_HIT=500` changes character and enemy values (a different AP moves the weapon's damage). `--check` compares the formula values with each export's log values and runs the search with both. `rotation_report.py --formulas` uses the same formula values for the recorded pulls. `build_item_scores.py --formulas` scores gear with them, for each encounter's enemy level.

The search also reports damage taken per second for each order and the order that takes least. `--min-prevention 0.9` picks the highest-threat order that prevents at least 90% of the most damage any order prevents (Holy Shield's blocks, mostly). `--shieldsworn` reruns each fight with Forever's Shieldsworn talent: Holy Strike every 6 s instead of 10, and each landed strike deals one Holy Shield hit while Holy Shield is up and procs Shield Specialization, neither spending a charge. Its spell blocking is not modeled. `pipeline/shieldsworn_respec.py --inputs <export>` prices the respec: Shieldsworn needs 30 Protection points, so a 27/12 build moves Pursuit of Justice and two more Retribution points into Shieldsworn and three of Iron Creed, Toughness and Anticipation, and each build is simulated in each fight. In `rotation_theory.py`, `--set LEVEL=30 SP=20 ...` describes another character: each ability's rank, damage and mana cost follow the level, and abilities it can't have yet are left out (talents by their row: Swift Judgement 25, Holy Shield 30, Shieldsworn 40). Seal of the Crusader is left out below the export's level (its ranks aren't parsed). Give its other stats, and the enemies' swings, with `--set`; passive talents stay the export's, and the report says so.

`pipeline/talent_path.py --inputs <export>` orders the talent points from the saved build to level 60 with the same simulator: one point per level, each build valued against today's in Stamina equivalents, and the order chosen by the sum over the levels. `--drop "Pursuit of Justice"` adds the order with that talent's points freed, to show what keeping it costs. `pipeline/consumables.py --inputs <export>` values the consumables in [`config/consumables.yaml`](config/consumables.yaml) with the stat model and ranks them by value per gold per hour, at the prices of your last Auctionator scan. [PC tools](docs/pc-tools.md#talent-order-to-60-talent_pathpy) has the options of both. `pipeline/advice_data.py` writes the order and the consumables by group as `AdviceData.lua` for the addon ([Rotation in game](#rotation-in-game)).

Two values no tooltip shows come from the logs: Retribution Aura gains 0.056 per spell power (its tooltip shows none), and Judgement crits 6.6 points below the sheet's crit. Judgement of the Crusader adds 42.9% of its value to a Holy Strike and each other ability's spell power coefficient times its value; the measurements are in [parser validation](docs/parser-validation.md#open-model-values-measured-from-the-logs-2026-12-11).

Enemies dodge and parry about half as often as in Classic: 0.51 and 0.64 of the Classic chance, measured on 1,976 attacks against enemies 1–9 levels below you. `pipeline/level_gap_outcomes.py <logs>` tabulates dodge, parry, miss, glancing and crit by level gap. It takes your level from the addon's pull records and the enemy's from the advanced log block.

### Whole pulls, simulated

`model/pull_sim.py` plays a pull event by event: every enemy swing, your swings and casts, Consecration ticks, Holy Shield charges, Redoubt, Reckoning, Light's Fury absorbs and mana, each rolled from the hit tables, with threat kept per enemy. `pipeline/pull_sim_report.py` runs it from an export in three ways:

```powershell
.\.venv\Scripts\python.exe pipeline\pull_sim_report.py --inputs inputs\fpl_inputs_zulfarrak_2026-12-09.json --validate --report inputs\pull-sim-validation.md
.\.venv\Scripts\python.exe pipeline\pull_sim_report.py --inputs inputs\fpl_inputs_zulfarrak_2026-12-09.json --advise --report inputs\pull-sim-advice.md
.\.venv\Scripts\python.exe pipeline\pull_sim_report.py --inputs inputs\fpl_inputs_zulfarrak_2026-12-09.json --mob-level 50 --mobs 1 3 5
```

`--validate` replays each recorded pull with your casts and compares it with the log: on the 17 Zul'Farrak pulls of 9 December the simulated threat is 1.4% above the log's in total and 4.0% off for a typical pull, and melee damage taken 3.0% below and 11.2% off. `--advise` plays the same pulls with every priority order and picks one per encounter group. With neither flag it ranks the orders on pulls you describe, at any character level. [Pull simulator](docs/model/pull-simulator.md) has the rules, the accuracy and the limits. The background refresh still builds the in-game orders with `rotation_report.py`.

### Rotation in game

The addon ships with the orders the model chose for each pull size and fills them from your spellbook in game, so they follow your level, ranks and new abilities with no PC step. To rank them against newer fights, add `--addon-data inputs\RotationData.lua` to the rotation comparison, then run `.\tools\deploy.ps1` and type `/reload` in game. The frame names a new damaging ability the model hasn't ranked yet. A small dark panel shows the next ability with its icon, then the order for the pull size with an icon and the condition for each ability, and the mana notes. The badge shows Single trash, Single boss, 2-4 mobs or 5+ mobs. Auto mode follows the current count and marks unknown counts explicitly. A named boss requires a matching encounter ID, creature ID or name. The generator models any missing pull sizes from your character export. Drag the panel to move it; `/fpl rotation lock` stops that, `/fpl rotation scale` sizes it and `/fpl rotation reset` puts it back. Out of combat with no enemy targeted it fades to 60%. Out of combat the action bar also glows Righteous Fury, the blessing and the paladin aura the model values most for the pull size when they aren't up; an aura another paladin gives you is skipped. With a living enemy targeted out of combat, the next ability's button glows too. In a pull, a grey note says what set the list and the objective ("3 attackers   Threat: default"), and in a party a red note names an enemy that attacks a party member while you are not tanking it, with the Judgement to taunt it; the note needs the client to show the tanking flag on nameplates, which is unchecked in dungeons. With the PC's `AdviceData.lua` installed, the panel names the next talent of the PC's order ("Talent point: Iron Creed 2/3") out of combat while a point the order expects by your level is unspent, and the prep list takes its consumables from the PC's advice: for each group with no buff up it names the most valuable one in your bags. Without that table there is no talent line and the prep list is the built-in elixirs and food. `/fpl rotation talents` and `/fpl rotation prep` turn the two off. The settings page (`/fpl options`) has these and the other on/off settings, and the minimap button opens it with a left-click and shows or hides the panel with a right-click; with EllesmereUI's minimap the button sits in its addon button group. The next-ability mark follows your own casts; if the game hides them in combat, the frame says so and keeps the list. Each pull records which reads the game allowed, and `/fpl rotation reads` shows the last one. The [addon design](docs/addon-design.md#rotation-display-rotationlua) has the details and what still needs an in-game check.

Before a pull in a dungeon or raid, Prep shows carried elixirs, food and armor kits that still apply. The section disappears when there is nothing to use or combat starts. All reminders are visible by default. Drag the unlocked panel's bottom-right corner up or down to change how many reminders you see. With fewer than two reminders, vertical dragging changes the number of rotation rows instead. Drag sideways to adjust width.

### Before the pull

With pull size on Auto, target a living hostile boss to preview its opening seal. The simulator compares Crusader and Fury at different mana levels one global cooldown before contact. It accounts for the cost saved by keeping an active Fury. When mana is hidden, the panel keeps an existing Fury or Crusader and otherwise uses the full-mana choice. Once the recommended seal is active, the panel suggests Judgement on pull. The addon never casts for you.

With Seal of Fury active, a plus sign between two abilities means you can press the two highlighted buttons together. The panel can pair either Judgement with Holy Strike, Holy Shield or Consecration. When mana is hidden, both spells must be usable. Two paid spells can appear together only when full-rank Consecration is usable and its verified cost covers both spells and any Consecration reserve.

The recommended aura glows on the stance bar and on regular action buttons holding the learned rank. A separate aura reminder stays in combat until your aura changes. If the client hides your buffs, the addon checks the stance bar, the last readable auras and successful aura casts.

The following macro button glows for all three Consecration ranks. SHIFT and CTRL appear over the button for ranks 1 and 2 when the client exposes the macro text. The panel repeats the modifier when the visible macros agree. The normal press casts the highest learned rank. Leave the modified key combinations unbound elsewhere.

```text
#showtooltip
/cast [mod:shift] Consecration(Rank 1); [mod:ctrl] Consecration(Rank 2); Consecration
```

If the macro is on 1, check Shift+1 and Ctrl+1 in Keybindings. Action Page 1 and Pet Action Button 1 can take priority over the macro. Keep 1 bound and clear or reassign the conflicting shortcuts. Try holding Shift while clicking the button to test the macro independently of the keyboard shortcut.

Leave the final Consecration without a rank number to follow new ranks. An explicit final rank keeps casting that rank. If the panel recommends full rank and only an older fixed rank is available on the macro, it reminds you to remove the final rank number. A missing lower rank gets a separate message. `/fpl rotation check 1` lists the recognized macro slots and rank assignments and flags a normal press below your highest learned rank.

If a number-row key points to the glowing macro and its modified shortcut selects another action, the panel suggests Shift-click or Ctrl-click. This requires readable active bindings to a main action button or a named left-click button. The addon leaves your bindings unchanged.

After combat, `/fpl rotation reads` lists the last pull's readable Consecration casts with the most recent rank hint, modifier and button match. A hint expires after half a second. For paired hints the addon counts second casts within 500 ms and later casts up to one second separately. The PC accuracy report shows the profile, first cast and delay to the other spell after a save. It counts either order and checks ranks separately.

Run `/fpl rotation check 1` to see the active bindings for 1, Shift+1 and Ctrl+1. Substitute another letter or number to check that key. The command also shows the configured binding when an override changes it. An unbound modifier combination can reach the macro. “Unavailable” means the addon could not read the binding. This check never changes bindings.

### Rotation objectives

Speed, Sustain and Survival use the median duration of at least two successful policy simulations for the same encounter or attacker band at your level. The addon selects those plans in the matching zone with a reliable count. Outside it, with adds on a boss, or without enough samples, it uses the generic plans. Threat keeps the shared priority selected from replay.

The encounter plans simulate 25%, 50%, 75% and full opening mana. The addon selects the nearest starting percentage once per pull. If mana is hidden at combat start, it can use a reading from the last 1.25 seconds before combat unless you cast in between. Without either reading it keeps the full-mana plan. Live affordability checks still apply.

For a missing or expiring blessing, Speed chooses the highest modeled damage, Threat chooses the most threat and Sustain chooses the most ending mana. The addon checks the encounter and learned ranks first. Auto and Survival use the balanced stat weights. If the comparison is incomplete, the addon uses matching weights when available, then Kings, Might and Wisdom in that order.

When your blessing is missing, the comparison deducts each spell's mana cost from the same starting balance. This requires every choice to be affordable on every sampled pull. Otherwise, or for an expiring blessing, the addon uses the comparison starting already buffed at the same mana percentage.

Sustain compares learned Consecration ranks and skipping the cast. It chooses the lowest modeled mana spend among tested orders that retain at least 90% of the fastest order's modeled ability damage. With readable mana it protects the larger of the next trash pull's budget and the cost of Holy Shield due within five seconds when choosing Consecration. If that constraint rules out the damage target, it chooses the highest damage under the constraint. Other spells can still spend the reserve.

Keep the lower ranks on your bars if you want their buttons to light up. When mana is hidden, the addon uses the plan calculated without the trash reserve. It drops below the planned rank only when the client reports insufficient mana and confirms a cheaper rank is usable.

For auras, Auto and Sustain use the balanced encounter score. Speed favors damage, Threat favors threat and Survival favors damage prevented after absorbs and healing. These comparisons use your learned ranks in the matching zone. If no aura scores positively and you have no aura active, the panel suggests Retribution or Devotion, skipping auras another paladin supplies. See [learned aura effects](inputs/auto/encounter-gear-scores.md) for the numbers.

Choose an objective in `/fpl options` or use `/fpl rotation objective auto`. Auto prioritizes a threatened loss of aggro, then health below 35%. With a reliable count it can conserve mana when party threat is low or a solo pull would leave too little for one modeled trash pull. It favors damage against solo enemies at least eight levels below you. Other cases use the threat order. Replace `auto` with `speed`, `sustain`, `threat` or `survival` to choose manually. Urgent party threat still takes priority.

The panel previews up to two currently ready follow-ups assuming your highlighted casts succeed. Cooldowns count down from observed casts. A kill count beside the estimate means the time comes from local history. Mana and party threat estimates require readable client values. The party percentage compares the highest party member with you on your current target. Equal threat can occur before an enemy changes targets. A question mark on a pack or "count uncertain" means some enemies could only be estimated.

### Checking the advisor

After a save, open [prediction accuracy](inputs/auto/accuracy.md) to compare the last 20 duration forecasts with recorded fights. If a pull grows, the opening and revised forecasts are scored separately against the same fight. The report shows which pulls can train a correction. Missing client readings stay unknown. The offline mana comparison uses the recorded starting mana and the expected spend saved at the start of the fight.

The watcher tests duration corrections against later log sessions for the same character, level, dungeon and profile. A correction is limited to 25% in either direction. It needs at least eight test pulls across two later sessions and a 10% reduction in mean absolute error. A new table takes effect on the next UI reload.

### Background refresh

`pipeline\fpl_refresh.py` rebuilds the gear scores, the rotation orders and the advice table (talent order and
consumables) from the latest save and copies the three tables (`ItemScoreData.lua`, `RotationData.lua`,
`AdviceData.lua`) into the installed addon, so `/reload` in game loads them. It takes
the latest snapshot (current gear, talents and level) and the most recent dungeon run with combat logging, and falls
back to an older run when the score builder can't use one (a dungeon far below your level gives "attack table
overflow"). It installs nothing when the gear scores can't be built or when the tables are unchanged, and a failed
rotation or advice step leaves that table as it was; each run's steps are in `inputs\auto\last-refresh.md`. It
doesn't install the addon's own code: run `deploy.ps1` for that, once after an addon update that adds a table.

```powershell
.\.venv\Scripts\python.exe pipeline\fpl_refresh.py            # once
.\.venv\Scripts\python.exe pipeline\fpl_refresh.py --watch    # after every save (/reload or logout)
.\tools\install-refresh-task.ps1                               # --watch at every Windows logon, hidden
.\tools\install-refresh-task.ps1 -Remove
```

The game writes the save file only on `/reload` or logout, so a refresh follows those, and its result shows on the
next `/reload`. The scripts run from this checkout, so keep it on a branch that has the model changes you want.

### Addon commands

| Command | What it does |
|---|---|
| `/fpl` | Status: version, snapshots and pulls stored, the last snapshot, autolog state, whether the game is logging combat now (or that its answer was unclear), and what isn't on disk yet (or that nothing is being saved; see the schema section) |
| `/fpl status` | The same as `/fpl` |
| `/fpl help` | List commands |
| `/fpl snapshot` | Take a snapshot now. If nothing changed since the last one, it says so and stores nothing |
| `/fpl snapshot force` | Store it even if nothing changed (reason `force`) |
| `/fpl pulls [n]` | One line for each of the last `n` pulls (default 5) |
| `/fpl keep <n>` | Keep the last `n` pulls (default 300); older ones are dropped at once |
| `/fpl export` | Copy popup with the latest snapshot as JSON |
| `/fpl export brief` | The same without tooltips, descriptions and the spellbook |
| `/fpl export pulls` | Copy popup with the stored pulls as JSON (without the threat samples, which only the SavedVariables file has) |
| `/fpl reset [snapshots\|pulls\|all]` | Delete recorded data after a Yes/No dialog: `snapshots` with the text archive, `pulls` with the buff descriptions, or `all` (the default), which also deletes the bank scan, probe output and error log. Settings stay, and snapshot and pull numbers keep counting up |
| `/fpl autolog [on\|instance\|off]` | `on` enables all-zone logging (default), `instance` limits it to dungeons and raids, and `off` disables automatic control. Omit the argument to see the current setting and native logging state. |
| `/fpl threat [on\|off]` | Toggle sampling or check the current or last sampled pull. Out of combat, also shows Righteous Fury and combat logging now. |
| `/fpl gear` | Compare full sets by goal and optional encounter |
| `/fpl rotation` | Show or hide the rotation panel (see [Rotation in game](#rotation-in-game)); `show` and `hide` (or `on` and `off`) set it |
| `/fpl rotation help` | List the rotation commands with their current values |
| `/fpl rotation auto\|boss\|1\|2-4\|5+` | Pick the pull size the panel follows; `auto` (default) counts the enemies on your threat table |
| `/fpl options` | Open the settings page (also `/fpl config`, or Esc > Options > AddOns > ForeverProtLogger) |
| `/fpl minimap [on\|off]` | Show or hide the minimap button |
| `/fpl rotation lock` | Lock or unlock the panel's position |
| `/fpl rotation scale <0.5-2>` | The panel's size |
| `/fpl rotation prep` | Toggle reminders for items in your bags |
| `/fpl rotation reset` | Restore the starting position, automatic width and all prep rows |
| `/fpl rotation width <n\|auto>` | The panel's smallest width; longer text still widens it |
| `/fpl rotation fade` | Turn the 60% fade out of combat with no enemy targeted on or off |
| `/fpl rotation eui` | Use EllesmereUI's accent colour and font (off by default) |
| `/fpl rotation compact` | Hide the conditions and notes |
| `/fpl rotation prep` | Turn the list of missing elixirs, food and armor kits in dungeons on or off |
| `/fpl rotation talents` | Turn the line with the next planned talent on or off |
| `/fpl rotation rows <3-8>` | How many abilities the list shows (default 8) |
| `/fpl rotation buttons` | Turn the glow on the next ability's action bar buttons on or off |
| `/fpl rotation check` | What the action bar glow can see, saved for the PC |
| `/fpl rotation test` | Try the damage meter and assisted combat APIs and save the results (also runs 3 s into each pull) |
| `/fpl rotation reads` | What the game let the panel read in the last pull |
| `/fpl debug on\|off` | Debug mode: extra chat lines, and the diagnostic commands below |

Diagnostic commands, **debug mode only** (`/fpl debug on` first):

| Command | What it does |
|---|---|
| `/fpl probe` | API probe: what exists on this client, with sample returns, plus the recorder's state. Saved and shown in the copy popup |
| `/fpl probe show` | Reopen the last probe |
| `/fpl probe cleu` | Try to capture combat-log events. Forever forbids this, so expect an error popup; it is the test |
| `/fpl probe cleu stop` | Stop a capture and open the popup (if the game refused the capture, the popup shows the refusal) |
| `/fpl errors` | The last 10 of the errors the addon recorded (it keeps up to 30) |

In the popup, click the text, press Ctrl+A, then Ctrl+C. Esc closes it. Export text is plain JSON with no `|` characters: links are left out, colour codes are removed, and any remaining `|` is written as `\u007c`. Probe text shows every `|` doubled (`||`) instead, so codes stay visible.

## What the addon records

### Snapshots

A snapshot is the character as the game shows it: sheet stats, buffs, talents, spellbook with tooltips, equipped items with tooltips, and the gear and consumables in your bags.

| When | Delay | `reason` |
|---|---|---|
| Login or `/reload` | 8 s after the loading screen | `login` |
| Level up | 3 s | `level` |
| Gear change | 2 s after the last change | `equipment` |
| Talent change | 2 s | `talents` |
| New spell or rank learned | 3 s | `spells` |
| `/fpl snapshot` | none | `manual` |
| `/fpl snapshot force` | none | `force` |

- Automatic triggers share one timer, so a level-up that also brings talent points gives one snapshot with reason `level+talents`.
- **Never in combat.** A trigger during combat waits until 2 s after combat ends. A retry that falls in combat waits too, and still replaces the snapshot it belongs to. A pull under way counts as combat even if the game's combat check says otherwise.
- **No duplicates.** A snapshot identical to the latest one is not stored. "Identical" ignores what changes by itself: time, buff time left, cooldowns, durability, sell prices, the vendor-refund timer, a weapon oil's or stone's time left, and consumable counts. It also ignores tooltip lines that say nothing about the character: the transmog appearance and equipment-manager sets. A changed buff, stat, talent, spell or item does count.
- **Incomplete data is retried.** If the game hasn't loaded an item's data yet, the snapshot is stored with `complete = false`, and the capture is retried every 3 s, up to 3 times. Each retry replaces it in place. A later snapshot that is identical but complete replaces it too.
- **Talent picks not yet applied** in the talent window are noted under `missing`, so such a snapshot is marked incomplete; the ranks are the applied ones. So is a spellbook the game wouldn't let the addon read whole (a skill line or slot unreadable).
- **Size:** the latest 20 snapshots are kept whole, and 200 in all (`settings.keep_full_snapshots`, `settings.keep_snapshots`). Older ones lose their tooltips, spellbook, bags, raw item links and unranked talent nodes, but keep stats, buffs, ranked talents and gear, so the history stays. The exporter stops on a slimmed snapshot, given with `--snapshot` or picked as the newest complete one (its talents and weapon can't be read without those texts), and `--list-snapshots` marks it. Pulls taken while a slimmed snapshot was in effect lose their weapon and spell ranks, and the tooltip coefficients, damage bases and their level shifts lose its spell tooltips; the export names the slimmed snapshots in its printout and in `checks.slimmed_snapshots`. A large section (spellbook, talents, gear, bags) equal to the next snapshot's is stored once, in the newer snapshot, with `{same_as = id}` in the older one; the exporter fills it back in when it reads the file.
- **No text is lost.** Every distinct item and spell tooltip, talent description and buff text is also kept once in a text archive (`texts`), with the first and last snapshot that had it. Slimming a snapshot doesn't touch the archive, and the exporter reads a slimmed snapshot's item tooltips and spellbook back from it. It holds up to 3000 texts of each kind (`settings.keep_texts`); past that, the texts seen longest ago go first.

### Pull windows

A pull runs from entering combat to leaving it. The addon stores its start and end (epoch seconds with milliseconds, lined up with the combat log's clock), zone, your level, the buffs on you at the start and which of them you cast, your target, whether you died, and whether the game was logging. Pulls hold spell IDs only: the first time a buff is seen out of combat, its name, rank, description and tooltip go into `buff_info`. Two seconds into each pull it also records which values are hidden in combat (health, mana, buffs, threat), so later versions know what they can sample. The last 300 pulls are kept. Half a second after the pull ends it also keeps the built-in damage meter's totals (`meter`: damage done and taken, healing, absorbs, with your own share), as a fallback for fights without a combat log. Nothing is printed per pull. In debug mode (`/fpl debug on`), leaving an instance prints how many pulls were recorded there and how many since login aren't on disk yet; outside it the addon only prints answers to commands, errors and warnings.

### Threat samples

During each pull the addon reads your threat on your target (`UnitDetailedThreatSituation`: tanking, status, scaled %, raw %, threat value) whenever the game says a threat list changed, at most every 0.1 s, and at least once a second. It keeps a reading only when it differs from the last one kept, and marks each target change with the mob's GUID and level. Every value is checked first: if the game hides one, or the call fails, sampling stops for that pull and the pull says why (`stop`). A pull keeps at most 600 readings. Samples stay on the last 100 pulls; older pulls keep everything else. `/fpl threat off` turns it off.

### Bank

Opening the bank records the gear and consumables in it, 1 s after the bank opens and again when its contents change. Which containers are the bank on Forever is still assumed (see `layout_source`). The scan kept from 9 December (0.4.0, 13:48:36) found one 48-slot tab, `CharacterBankTab_1` (bag 6), holding 15 kinds of consumable (35 items) and no gear; an earlier scan that day was overwritten, since the addon keeps only the latest. Account bank tabs haven't been seen.

### Automatic combat logging

With automatic logging enabled, the addon checks the native logger after entering the world and on zone changes. Two clear off readings three seconds apart trigger a start attempt. The addon reads the result back and reports a refusal. An unclear reading before the start attempt schedules a delayed check. A change requested during combat waits for combat to end. Logging already started by another addon or by `/combatlog` stays under its existing control.

The all-zone setting keeps recording across dungeon entrances and exits. If a pull starts with logging off, the addon records that gap and rechecks after combat. `/fpl autolog instance` selects dungeon and raid logging and stops a log that FPL owns when you leave. `/fpl autolog off` persists across reloads and leaves an active recording under your control. Advanced Combat Logging in **System → Network** supplies the detailed native records used by the parser.

## Reference

- [PC tools](docs/pc-tools.md): the combat log parser, the model inputs export, `threat_join.py`, `target_effects.py` and the model's modes.
- [SavedVariables schema](docs/savedvariables-schema.md): every field the addon saves, and how API calls are marked confirmed or assumed.
- [What the Forever client showed](docs/findings.md): the API probe and the first dungeon run.
- [Paladin reference](docs/reference/forever-paladin-reference.md): game mechanics, spells, talents, gear and dungeons collected from guides and patch notes, each value tagged with its source. It is a dated copy.
- [Addon design](docs/addon-design.md), [parser validation](docs/parser-validation.md) and the [project vision](docs/project-vision.md).

## Tests

`tests/` holds a Lua 5.1 mock of the Forever client, built from the probe output, and tests that run the addon in it (load, schema upgrade, snapshots and dedupe, combat queueing, retries, export, secret values, autolog, pulls, reset, the probe, and what 0.2.0 showed on the client). Run them from the repo root:

```powershell
.venv\Scripts\python -m unittest discover -s tests -v
```

For a fresh checkout, follow the [test environment setup](tests/README.md#running) first.
