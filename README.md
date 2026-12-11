# ForeverProtLogger

A WoW: Forever addon (`/fpl`) and Python companion scripts. Together they feed the Protection Paladin stat-weight model in `model/forever_prot_weights_model.py` from recorded game data instead of screenshots.

The [project vision](docs/project-vision.md) describes the local character simulator, encounter-specific gear scores in item tooltips, and rotation optimization. For work with Codex or Claude Code, see the [shared instructions](AGENTS.md) and [project handoff](workflow/HANDOFF.md).

## Status (0.5.7)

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

Hover a bag item or chat item link. Each row gives the change from the equipped item in **Stamina equivalents**, combining modeled survival and threat. Positive favors the candidate. A ring or trinket uses the best legal replacement slot for each encounter. The header names the worn item it replaces, and a pull size scored from fewer than 3 pulls is grey with its pull count. An amber "Estimate from stats only" line marks a score from the item's stats alone. Hold Shift for the details: the source dungeon and combat level, the slot each encounter replaces, and caveats for item effects or set bonuses outside the calculation. A zero can occur when both items provide benefits the model cannot value.

Hover an equipped item (in the character pane, or a chat link of a worn item) to see "FPL item value / equipped": one row per pull size with what the item is worth, the Stamina equivalents you would lose by taking it off (whole numbers from 10, one decimal below). Below that, "Best upgrade" lists the best scored bag or bank item for the slot per pull size ("+1.2 <name>"), when any beats the worn item. Rings and trinkets use the slot you hover, and a candidate counts for the slot it scored best in. Movement speed counts in every value (time spent moving between mobs is time without swings), and swim speed gets an indented "underwater" line under each pull size, in upgrades and equipped values alike. A weapon's value counts its damage and speed against bare hands (where bare hands would make Seal of Fury's absorbs cover all the modeled damage, that pull size keeps the stats-only value and says "Weapon damage and speed not counted"), and a slaying enchant adds an indented line under each pull size with what it adds against that kind of enemy ("vs beasts (Beastslaying +6)"). Hold Shift for the dungeon and combat level, the item's caveats (for example a shield's block chance and Holy Shield, which its value leaves out, or an effect the model leaves out, named by when it would matter, such as "Mounted, not in combat"), and "No scored upgrade in your saved bags" when nothing beats it. Hold Shift before you hover: pressing it over an open tooltip doesn't redraw it. A score table built before worn values were added shows "FPL upgrade score / equipped" with only the best upgrades.

Items scanned in bags or the bank receive whole-loadout swap scores. A first-seen piece with readable plain stats can display an **Approximate stat comparison** immediately. This uses per-encounter stat weights and includes modeled effects lost by removing the worn armor, such as hit or a known set threshold. New weapons, shields, items with special effects and unknown stat conversions need a saved scan and a score rebuild. If the character, level, equipped variants or talents change, rebuild for the new loadout.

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

### Rotation comparison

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

The addon ships with the orders the model chose for each pull size and fills them from your spellbook in game, so they follow your level, ranks and new abilities with no PC step. To rank them against newer fights, add `--addon-data inputs\RotationData.lua` to the rotation comparison, then run `.\tools\deploy.ps1` and type `/reload` in game. The frame names a new damaging ability the model hasn't ranked yet. A small dark panel shows the next ability with its icon, then the order for the pull size with an icon and the condition for each ability, and the mana notes. The badge at the top right gives the pull size, with a question mark while it is a guess. Drag the panel to move it; `/fpl rotation lock` stops that, `/fpl rotation scale` sizes it and `/fpl rotation reset` puts it back. Out of combat with no enemy targeted it fades to 60%. Out of combat the action bar also glows Righteous Fury, the blessing and the paladin aura the model values most for the pull size when they aren't up; an aura another paladin gives you is skipped. With the PC's `AdviceData.lua` installed, the panel names the next talent of the PC's order ("Talent point: Iron Creed 2/3") out of combat while a point the order expects by your level is unspent, and the prep list in dungeons names the most valuable consumable in your bags for each group with no buff up, or with none in the bags the one the PC's buying order holds. Without that table there is no talent line and the prep list is the built-in elixirs and food. `/fpl rotation talents` and `/fpl rotation prep` turn the two off. The settings page (`/fpl options`) has these and the other on/off settings, and the minimap button opens it with a left-click and shows or hides the panel with a right-click; with EllesmereUI's minimap the button sits in its addon button group. The next-ability mark follows your own casts; if the game hides them in combat, the frame says so and keeps the list. Each pull records which reads the game allowed, and `/fpl rotation reads` shows the last one. The [addon design](docs/addon-design.md#rotation-display-rotationlua) has the details and what still needs an in-game check.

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
| `/fpl rotation` | Show or hide the rotation panel (see [Rotation in game](#rotation-in-game)); `show` and `hide` (or `on` and `off`) set it |
| `/fpl rotation help` | List the rotation commands with their current values |
| `/fpl rotation auto\|boss\|1\|2-4\|5+` | Pick the pull size the panel follows; `auto` (default) counts the enemies on your threat table |
| `/fpl options` | Open the settings page (also `/fpl config`, or Esc > Options > AddOns > ForeverProtLogger) |
| `/fpl minimap [on\|off]` | Show or hide the minimap button |
| `/fpl rotation lock` | Lock or unlock the panel's position |
| `/fpl rotation scale <0.5-2>` | The panel's size |
| `/fpl rotation reset` | Move the panel back to where it started, with width auto |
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
