# ForeverProtLogger

A WoW: Forever addon (`/fpl`) and Python companion scripts. Together they feed the Protection Paladin stat-weight model in `model/forever_prot_weights_model.py` from recorded game data instead of screenshots.

The [project vision](docs/project-vision.md) describes the local character simulator, encounter-specific gear scores in item tooltips, and rotation optimization. For work with Codex or Claude Code, see the [shared instructions](AGENTS.md) and [project handoff](workflow/HANDOFF.md).

**Status (0.5.0)**

- **Item tooltips.** Hover a bag item or an item link to compare it with your equipped gear for each recorded encounter. The score table also holds each worn item's own value: what taking it off would lose. See [Encounter gear scores](#encounter-gear-scores).
- **Phase 0 (API probe):** done (0.1.x). What the probe found is summarised below; the raw output is in `docs/probe/`.
- **Phase 1 (character snapshots)** and **Phase 3 (commands and export):** built in 0.2.0 and run through Zul'Farrak on 2026-12-09 (login and talent snapshots, 19 pulls, the probe; see below). The export popup hasn't been tried in game yet. The bank scan ran on 9 December with 0.4.0 (see [Bank](#bank)).
- **Phase 2 (per-pull combat numbers).** The parser reads the native combat log because Forever blocks the combat-log event for addons. The addon adds combat start and end, buffs at pull start, and checks of what is readable in combat. Automatic combat logging covers all zones by default.
- **Threat samples (0.3.0):** the addon samples your threat on your target through each pull, so `scripts/threat_join.py` can set it beside what the log shows you did. The SavedVariables of 9 Dec hold 70 Badlands pulls with samples but logging off, and 13 solo Durotar pulls with a log. Those read white swings at ×1.80 and Holy damage at ×3.42, which is Righteous Fury's Holy bonus multiplying its bonus to all threat ([below](#threat-samples-beside-the-log-threat_joinpy)). The 31 Wailing Caverns pulls of 9 December read 1.92, against 1.90 for multiplying and 1.50 for adding, so the model multiplies (`RF = 'mult'`).
- **Phase 4 (export and model).** For the level-47 Zul'Farrak run, `fpl_export.py --snapshot 2 --instance "Zul'Farrak"` matched 17 of 19 addon pulls. One had only 0.023 s of log coverage and one had no match. The level-48 snapshot #9 has no recorded pulls. The model accepts the export with `--inputs`. See “Model inputs” for the source and limits of each measurement.
- **Local rotation model.** `scripts/rotation_report.py` compares the recorded Zul'Farrak casts with a shared priority and a timed search (`model/rotation_search.py`). See [Rotation comparison](#rotation-comparison).
- **In flight.** Two draft pull requests are open: the in-game rotation display and the background refresh. The [handoff](workflow/HANDOFF.md#in-flight-draft-pull-requests) lists them. Nothing in this README describes them until they merge.

## Layout

```
ForeverProtLogger/   the addon: recorder (ForeverProtLogger.lua), item tooltip scores (ItemScores.lua) and manifest
scripts/             PC pipeline: parse_combatlog.py (native log), fpl_export.py (SavedVariables + logs -> model inputs),
                     threat_join.py, target_effects.py, build_item_scores.py (tooltip score table),
                     rotation_observations.py, rotation_conditions.py, rotation_ranks.py, rotation_report.py;
                     constants.yaml (paths and game data), deploy.ps1, requirements.txt
model/               stat-weight model (forever_prot_weights_model.py), its modes (model_modes.py), encounter_scores.py,
                     rotation_search.py, rotation_calibration.py, and the model docs (*.md)
docs/                project-vision.md, addon-design.md (the addon spec), parser-validation.md, prompt.md, probe/ (raw probe output)
tests/               Lua 5.1 mock of the Forever client, the addon tests, and tests of the scripts and model
workflow/            HANDOFF.md (open work) and review records
reference/           MidnightGatherLogger, for style only; not shipped
inputs/              local model exports, gear scores and reports (gitignored)
```

## Install

1. Run `scripts\deploy.ps1`. It copies `ForeverProtLogger\` into `C:\Program Files (x86)\World of Warcraft\_forever_\Interface\AddOns\`. All paths are in `scripts/constants.yaml`.
2. The `.toc` declares `## Interface: 16001`, the same number other Forever addons use (client 1.60.1). If the game lists it as out of date, tick **Load out of date AddOns**.
3. `/reload` (or log in). The addon prints nothing at login unless debug mode is on (`/fpl debug on`); `/fpl` shows its status. On a fresh installation the first login snapshot follows about eight seconds later.

Everything the addon records stays in memory until you `/reload`, log out or disconnect. Only then does the game write `WTF/Account/<account>/SavedVariables/ForeverProtLogger.lua`.

## Encounter gear scores

Hover a bag item or chat item link. Each row gives the change from the equipped item in **Stamina equivalents**, combining modeled survival and threat. Positive favors the candidate. A ring or trinket uses the best legal replacement slot for each encounter. The header names the worn item it replaces, and a pull size scored from fewer than 3 pulls is grey with its pull count. An amber "Estimate from stats only" line marks a score from the item's stats alone. Hold Shift for the details: the source dungeon and combat level, the slot each encounter replaces, and caveats for item effects or set bonuses outside the calculation. A zero can occur when both items provide benefits the model cannot value.

Hover an equipped item (in the character pane, or a chat link of a worn item) to see "FPL item value / equipped": one row per pull size with what the item is worth, the Stamina equivalents you would lose by taking it off (whole numbers from 10, one decimal below). Below that, "Best upgrade" lists the best scored bag or bank item for the slot per pull size ("+1.2 <name>"), when any beats the worn item. Rings and trinkets use the slot you hover, and a candidate counts for the slot it scored best in. Hold Shift for the dungeon and combat level, the item's caveats (for example a weapon's damage and speed, which the value leaves out), and "No scored upgrade in your saved bags" when nothing beats it. Hold Shift before you hover: pressing it over an open tooltip doesn't redraw it. A score table built before worn values were added shows "FPL upgrade score / equipped" with only the best upgrades.

Items scanned in bags or the bank receive whole-loadout swap scores. A first-seen piece with readable plain stats can display an **Approximate stat comparison** immediately. This uses per-encounter stat weights and includes modeled effects lost by removing the worn armor, such as hit or a known set threshold. New weapons, shields, items with special effects and unknown stat conversions need a saved scan and a score rebuild. If the character, level, equipped variants or talents change, rebuild for the new loadout.

A trinket's use effect counts when `constants.yaml` lists it under `use_effects` with what one use is worth, read from the combat logs. The score counts one use per cooldown of dungeon time, spread over the pulls: with a pull every `PULL_INTERVAL` seconds (the export's mean start-to-start time, 71 s in Zul'Farrak), a 10-minute trinket is ready in about 1 pull in 8. Satchel of Potions is listed: per use, 80 health and 188 mana on average, from Phiir's 62 uses (Healing Potion, Restore Mana, Speed, or about 220 Nature damage to yourself). Its tooltip row says "Use effect averaged over pulls". Dog Whistle isn't listed: its hound dealt a median of 83 damage per summon over 35 summons, and its threat is the hound's, so it still counts as nothing.

The addon writes what it records to its SavedVariables file only on `/reload` or logout, and the score table is built on your PC from that file. When an item in your bags or bank was saved after the table was built, its tooltip says the table is out of date. Type `/reload`, run the two commands below, then `/reload` again. When no saved scan holds the item, the tooltip asks you to put it in your bags and type `/fpl snapshot` and `/reload` first, so that the file has it.

The first local score table pairs level-48 snapshot #9 with level-47 Zul'Farrak combat. It uses one Gahz'rilla pull and three non-boss groups. Two pulls had one attacker, five had 2–4, and eight had 5–11. One other pull had no incoming attackers. Each group supplies its own attack rate, enemy stats, starting mana and pull durations. The five-piece Krol'dok Stamina proc still needs a recording in the current gear.

To rebuild from the existing level-48 projection and install it, run these commands from the repository root.

```powershell
.\.venv\Scripts\python.exe scripts\build_item_scores.py --inputs inputs\fpl_level48_projection_zulfarrak_2026-12-09.json --report inputs\encounter-gear-scores.md
.\scripts\deploy.ps1
```

To recreate the example JSON from the original log and SavedVariables, use the recorded combat window with the newer snapshot. The addon keeps whole only the newest 20 snapshots, and `--snapshot` needs its snapshot whole: the `--snapshot 2` recipe below stops from the 22nd saved snapshot, this one from the 29th and `--snapshot 13` from the 33rd. The exporter stops on a slimmed `--snapshot`. A slimmed snapshot in effect for some of the pulls doesn't stop it: the exporter gives it back its item tooltips and spellbook from the addon's text archive (below). An item tooltip comes back when exactly one archived text for that item string was first seen at or before the snapshot and last seen at or after it. The spellbook is every spell with such a text, with its tooltip when exactly one covers the snapshot; a talent spell needs the snapshot's ranked talents to name it. Once the archive has reached `settings.keep_texts`, only texts first or last seen at that snapshot count. Spell costs, cooldowns, aura and talent texts and the weapon's temporary enchant aren't archived and stay unknown. With snapshots #1 to #6 slimmed in memory, the Zul'Farrak exports with `--snapshot 13` and the default snapshot give the same values as with them whole. A pull whose snapshot gets nothing back loses its weapon and spell ranks, the values that need them (Holy Strike's base, the melee swing share, the damage values that check a spell's rank) leave it out, and the export says which snapshots were slimmed and what came back.

```powershell
.\.venv\Scripts\python.exe scripts\fpl_export.py --snapshot 9 --since 2026-12-09T02:04 --until 2026-12-09T02:30 --instance "Zul'Farrak" --out inputs\fpl_level48_projection_zulfarrak_2026-12-09.json
```

For a subsequent run, use `/fpl snapshot` to capture new bag gear, then `/reload` to save. Generate a single-instance export with the intended snapshot and combat window, and pass its JSON file to `--inputs`. The builder checks the snapshot and matches each native pull by session, index, start time, duration and attacker count. It looks in the configured active and archived log folders. Use `--sv` or `--logs` to supply another location. The generated score table and optional report stay in `inputs/`. Reload the UI after deployment. If the open client has not discovered the new addon files, restart it once.

## Commands

### Rotation comparison

Run this from the repository root to compare the current gear and talents with the casts recorded in Zul'Farrak. The single-instance exports must cover the same combat window. Use the combat-level export as both character and reference to analyze the original build.

```powershell
.\.venv\Scripts\python.exe scripts\fpl_export.py --snapshot 2 --since 2026-12-09T02:04 --until 2026-12-09T02:30 --instance "Zul'Farrak" --no-diff --out inputs\fpl_inputs_zulfarrak_2026-12-09.json
.\.venv\Scripts\python.exe scripts\fpl_export.py --snapshot 13 --since 2026-12-09T02:04 --until 2026-12-09T02:30 --instance "Zul'Farrak" --no-diff --out inputs\fpl_rotation_level48_zulfarrak.json
.\.venv\Scripts\python.exe scripts\rotation_report.py --inputs inputs\fpl_rotation_level48_zulfarrak.json --reference-inputs inputs\fpl_inputs_zulfarrak_2026-12-09.json --refine --report inputs\rotation-comparison.md --json inputs\rotation-comparison.json
```

The addon has since slimmed snapshot #2, so the first command now stops. The reference export made before that still works: `rotation_report.py` checks a reference export against its saved snapshot, and accepts a slimmed one when the addon's text archive gives back every equipped item tooltip.

The report compares the recorded cadence, a priority order shared across each profile, and a sequence optimized for each pull. Both alternatives aim to increase total threat while retaining modeled damage prevention. The shared priority uses an aggregate prevention requirement. The timed search applies the requirement to each pull. It preserves recorded utility casts and their resource costs. Its knowledge of enemy lifetimes and incoming swings makes it a retrospective comparison. A second shared-priority comparison requires each pull to retain its ending mana as well as its prevention. A holdout check chooses the primary shared priority on the other pulls when a profile has multiple samples.

The search defaults to half-second decisions and up to 128 candidate states at each decision point. The optional `--refine` pass tries quarter-second decisions with 256 states and retains the better qualifying sequence. Use `--step` and `--beam-width` to set the initial resolution. The original timestamps, predicted alternatives, ending mana, constraint discrepancies and encounter assumptions are available in the local results. The [rotation guide](model/forever-prot-rotation.md) also contains the earlier level-45 analysis.

### Rotation in game

The addon ships with the orders the model chose for each pull size and fills them from your spellbook in game, so they follow your level, ranks and new abilities with no PC step. To rank them against newer fights, add `--addon-data inputs\RotationData.lua` to the rotation comparison, then run `.\scripts\deploy.ps1` and type `/reload` in game. The frame names a new damaging ability the model hasn't ranked yet. A small dark panel shows the next ability with its icon, then the order for the pull size with an icon and the condition for each ability, and the mana notes. The badge at the top right gives the pull size, with a question mark while it is a guess. Drag the panel to move it; `/fpl rotation lock` stops that, `/fpl rotation scale` sizes it and `/fpl rotation reset` puts it back. Out of combat with no enemy targeted it fades to 60%. The settings page (`/fpl options`) has these and the other on/off settings, and the minimap button opens it with a left-click and shows or hides the panel with a right-click; with EllesmereUI's minimap the button sits in its addon button group. The next-ability mark follows your own casts; if the game hides them in combat, the frame says so and keeps the list. Each pull records which reads the game allowed, and `/fpl rotation reads` shows the last one. The [addon design](docs/addon-design.md#rotation-display-rotationlua) has the details and what still needs an in-game check.

### Addon commands

| Command | What it does |
|---|---|
| `/fpl` | Status: version, snapshots and pulls stored, the last snapshot, autolog state, whether the game is logging combat now (or that its answer was unclear), and what isn't on disk yet (or that nothing is being saved; see the schema section) |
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
| `/fpl rotation` | Show or hide the suggested ability order (see [Rotation in game](#rotation-in-game)) |
| `/fpl rotation auto\|boss\|1\|2-4\|5+` | Pick the pull size the display follows; `auto` (default) counts the enemies on your threat table |
| `/fpl options` | Open the settings page (also `/fpl config`, or Esc > Options > AddOns > ForeverProtLogger) |
| `/fpl rotation lock` | Lock or unlock the display's position |
| `/fpl rotation scale <0.5-2>` | The display's size |
| `/fpl rotation reset` | Move the display back to its starting place |
| `/fpl rotation fade` | Turn the 60% fade out of combat with no enemy targeted on or off |
| `/fpl rotation buttons` | Turn the green outline on the next ability's action bar button on or off |
| `/fpl rotation test` | Try the damage meter and assisted combat APIs and save the results (also runs 3 s into each pull) |
| `/fpl rotation reads` | What the game let the display read in the last pull |
| `/fpl debug on\|off` | Debug mode: extra chat lines, and the diagnostic commands below |

Diagnostic commands, **debug mode only** (`/fpl debug on` first):

| Command | What it does |
|---|---|
| `/fpl probe` | API probe: what exists on this client, with sample returns, plus the recorder's state. Saved and shown in the copy popup |
| `/fpl probe show` | Reopen the last probe |
| `/fpl probe cleu` | Try to capture combat-log events. Forever forbids this, so expect an error popup; it is the test |
| `/fpl probe cleu stop` | Stop a capture and open the popup (if the game refused the capture, the popup shows the refusal) |
| `/fpl errors` | Errors the addon recorded (last 30) |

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
- **Size:** the latest 20 snapshots are kept whole, and 200 in all (`settings.keep_full_snapshots`, `settings.keep_snapshots`). Older ones lose their tooltips, spellbook, bags, raw item links and unranked talent nodes, but keep stats, buffs, ranked talents and gear, so the history stays. The exporter stops on a slimmed snapshot, given with `--snapshot` or picked as the newest complete one (its talents and weapon can't be read without those texts), and `--list-snapshots` marks it. Pulls taken while a slimmed snapshot was in effect lose their weapon and spell ranks, and the tooltip coefficients, damage bases and their level shifts lose its spell tooltips; the export names the slimmed snapshots in its printout and in `checks.slimmed_snapshots`. The addon keeps the texts in `DB.texts`, but the exporter doesn't read them back yet.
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

## SavedVariables schema 2

`ForeverProtLoggerDB` in `WTF/Account/<account>/SavedVariables/ForeverProtLogger.lua`. Sources are the game APIs the addon calls; **assumed** means the call exists in the retail API but hasn't yet been seen working on Forever. A value the game hides is stored as the string `"<secret>"`; an API the client lacks as `"<missing>"`.

**A file from a newer version is never changed.** If `schema_version` is higher than this addon's, it says so at login, records into memory only (keeping your settings), and saves nothing that session. Install the newer addon again to go on recording.

### Top level

| Field | Unit / type | Meaning |
|---|---|---|
| `schema_version` | int | 2 |
| `addon_version` | string | Addon version that last loaded this file |
| `migrated_from` | int | Schema the file was upgraded from, if it was |
| `debug` | bool | Debug mode |
| `settings.autolog` | boolean or `"instance"` | `true` requests all-zone logging, `"instance"` limits it to dungeons and raids, and `false` leaves native logging under manual control. |
| `settings.keep_pulls` | count | Pulls kept (default 300) |
| `settings.keep_full_snapshots` | count | Snapshots kept whole (default 20, at least 1) |
| `settings.keep_snapshots` | count | Snapshots kept in all (default 200); the oldest go first |
| `settings.keep_texts` | count | Texts kept per kind in `texts` (default 3000) |
| `settings.threat` | bool | Threat samples in pulls (default true) |
| `settings.threat_max_samples` | count | Samples kept per pull (default 600) |
| `settings.keep_threat_pulls` | count | Pulls that keep their samples (default 100); older pulls lose only `threat` |
| `autolog_owned` | bool | Combat logging is on because this addon switched it on |
| `next_id.snapshot`, `next_id.pull` | int | Next record IDs |
| `snapshots` | array | Snapshots, oldest first |
| `pulls` | array | Pulls, oldest first |
| `texts` | table | Text archive, below |
| `buff_info` | map | Buff descriptions, below |
| `bank` | table | Latest bank scan, or absent |
| `errors` | array | Last 30 errors: `time` (epoch s), `date`, `where`, `msg`, `addon_version`, `schema_version` |
| `probe`, `probe_cleu` | table | Debug output: `{time, addon_version, schema_version, lines}` |

### Snapshot

| Field | Unit / type | Meaning |
|---|---|---|
| `id` | int | Snapshot number |
| `schema_version`, `addon_version` | | Versions that wrote it |
| `reason` | string | Trigger(s), joined with `+` (`login`, `level`, `equipment`, `talents`, `spells`, `manual`, `force`); `+retry` if a retry completed it |
| `time` | epoch s | `time()` |
| `date` | string | Local time, `YYYY-MM-DD HH:MM:SS` |
| `hash` | 16 hex | Hash of the parts that define the character (see Snapshots above) |
| `complete` | bool | Every part was read |
| `missing` | strings | What couldn't be read, and why |
| `api` | map | Which API variant produced each kind of tooltip, with counts |
| `slim` | bool | Trimmed to save space (absent otherwise) |
| `bank_seen` | epoch s | Time of the bank scan held in `bank`, if any |
| `header`, `stats`, `auras`, `talents`, `spellbook`, `equipped`, `bags` | | Below |

**`header`**

| Field | Unit / type | Source |
|---|---|---|
| `name`, `realm`, `guid` | string | `UnitName`, `GetRealmName` (`""` on Forever), `UnitGUID` |
| `level` | int | `UnitLevel` |
| `class`, `class_file`, `class_id` | | `UnitClass` |
| `race`, `faction` | string | `UnitRace`, `UnitFactionGroup` |
| `zone`, `subzone`, `map_id` | | `GetRealZoneText`, `GetSubZoneText`, `C_Map.GetBestMapForUnit` (nil inside Zul'Farrak) |
| `in_instance` | bool | `IsInInstance` |
| `instance` | table | In an instance only: `name`, `type`, `difficulty_id`, `difficulty_name`, `max_players`, `map_id` from `GetInstanceInfo` |
| `out_of_combat` | bool | Not `InCombatLockdown()` and not `UnitAffectingCombat("player")` |
| `health`, `health_max` | HP | `UnitHealth`, `UnitHealthMax`. Your health is hidden on Forever even out of combat (seen inside and outside a dungeon), so `health` is `"<secret>"` there |
| `full_health` | bool or `"unknown"` | `health >= health_max`; `"unknown"` if health is hidden |
| `mana_max` | mana | `UnitPowerMax("player", 0)` |
| `full_mana` | `"unknown"` | Current mana is hidden on Forever, even out of combat |
| `mounted`, `resting` | bool | `IsMounted`, `IsResting` |
| `build` | table | `GetBuildInfo`: `version`, `build`, `date`, `interface` |

**`stats`**: each value is the API's own return list, in the API's order. A single return is stored as a number; a nil inside a list as `"<nil>"`.

| Field | Returns (unit) | Probe values, 2026-12-08 |
|---|---|---|
| `UnitStat[1..5]` | Str, Agi, Sta, Int, Spi: `stat, effective, positive, negative` (points). **Positive includes gear as well as buffs**: `stat - positive - negative` is the value with no gear or buffs | Str `{147,147,69,0}` (Kings was the only stat buff) |
| `UnitArmor` | Four values on Forever: `base, effective, armor, bonus` (armor). `bonus` = effective − base, which was item armor, not buff armor | `{537,4273,4273,3736}` |
| `UnitDefenseSkill` | `base, modifier` (skill points); confirmed on Forever 2026-12-09. Whether the character sheet's defense is the sum isn't checked yet | `{234,30}` at level 47 |
| `UnitAttackPower` | `base, positive, negative` (AP) | `{412,0,0}` |
| `UnitDamage` | `min, max, offhand min, offhand max, positive, negative, percent` (damage) | `{80.91,102.91,0,0,0,0,1}` |
| `UnitAttackSpeed` | main-hand swing time (s) | 1.9 |
| `UnitHealthMax`, `UnitPowerMax` | HP, mana | 3956, 1949 |
| `GetDodgeChance`, `GetParryChance`, `GetBlockChance` | % | 5.63, 6.69, 5.76 |
| `GetShieldBlock` | block value (damage) | 58 |
| `GetCritChance` | melee crit % | 10.83 |
| `GetHitModifier`, `GetSpellHitModifier` | hit % from talents and effects (ratings are in `ratings`) | 3, 3 |
| `GetSpellCritChance[1..7]` | spell crit % per school (2 = Holy) | Holy 11.07 |
| `GetSpellBonusDamage[1..7]` | spell power per school | Holy 67 |
| `GetSpellBonusHealing` | healing power | 73 |
| `GetManaRegen` | `not casting, casting` (mana per second) | `{17.63,0.001}` |
| `GetExpertise`, `GetExpertisePercent` | expertise; % | `{0,0,0}` |
| `UnitResistance[1..7]` | school 0..6: `base, total, positive, negative` | |
| `ratings` | `{index, name, rating, bonus}` for each combat rating that isn't 0; `name` is the `CR_*` constant; `bonus` is % (`GetCombatRating`, `GetCombatRatingBonus`) | parry 15 → 1%; hit 15 → 1.5% |

**Buff-independent values** (what the model's `CHAR` wants) are the effective values minus the buffs you didn't cast yourself, using the aura list (`points`, tooltips) and the buff table in `scripts/constants.yaml`. The "positive" and "bonus" positions above can't be used for that, since they include gear.

**`auras`**: one record per buff, then per debuff, sorted by spell ID. Source: `C_UnitAuras.GetAuraDataByIndex`.

| Field | Unit / type | Meaning |
|---|---|---|
| `filter` | `HELPFUL` / `HARMFUL` | Buff or debuff |
| `spell_id`, `name`, `rank` | | Rank from `C_Spell.GetSpellSubtext` |
| `source` | unit token | Who cast it (`"player"` = you; absent for camp and area effects) |
| `mine` | bool | `source == "player"`: self-provided, so it counts as buff-independent |
| `from_player` | bool | `isFromPlayerOrPlayerPet` |
| `stacks` | count | |
| `duration` | s | Full duration; 0 = no expiry |
| `points` | list | The aura's effect values, when the client provides them |
| `desc` | string | `C_Spell.GetSpellDescription` |
| `tooltip` | lines | The buff's tooltip, see Tooltip lines |
| `v_index`, `v_remaining` (s), `v_expiration` (`GetTime` s), `v_instance` | | Change on their own, so not part of the hash |

**`talents`**: Forever has one talent tree for all three specs (tree 1100, 51 nodes), read through `C_ClassTalents` and `C_Traits`.

| Field | Meaning |
|---|---|
| `config_id`, `tree_ids`, `spec_index` | Active trait config, its trees, `C_SpecializationInfo.GetSpecialization()` |
| `unspent` | `GetNumUnspentTalents` |
| `points`, `summary` | Points spent; per tab, e.g. `0/25/12` |
| `tabs` | `{index, name, points, min_x, max_x}`. **Assumed:** a tab is a cluster of node x positions, named Holy, Protection, Retribution from left to right (`tab_source` says so). Python can recompute it from `x` |
| `nodes` | Every node (slimmed snapshots: ranked nodes only): `node_id`, `entry_id`, `definition_id`, `spell_id`, `name`, `rank`, `max_rank`, `x`, `y` (tree position), `tab`, `group_ids`, `type`, `visible`, `desc` (`C_Spell.GetSpellDescription`), `desc_rank` (`C_Traits.GetTraitDescription` at the current rank; assumed). `rank` is `currentRank`, else `activeRank`, else `ranksPurchased` |
| `nodes[].rank_raw` | Only when the node's rank fields disagree: `current`, `active`, `purchased`, `increased`, `entry` (the active entry's rank), as returned |
| `staged` | `C_Traits.ConfigHasStagedChanges`: talent picks waiting to be applied |
| `unnamed` | Nodes with no name (0 in probe 0.1.3) |
| `groups_raw` | `C_Traits.GetGroupDisplayInfoByTreeID` as returned (for working out tabs) |

**`spellbook`**: `tabs` = `{index, name, offset, count}`; `spells` = one record per spellbook slot (each rank is its own slot):

| Field | Unit / type | Source |
|---|---|---|
| `slot`, `tab` | | Spellbook position |
| `name`, `rank`, `spell_id`, `type`, `passive` | | `C_SpellBook.GetSpellBookItemName` / `GetSpellBookItemInfo` |
| `cost` | list of `{type, name, cost, min_cost}` (mana) | `C_Spell.GetSpellPowerCost` |
| `base_cd` | `cooldown, gcd` (ms) | `GetSpellBaseCooldown` |
| `v_cooldown` | `{start (GetTime s), duration (s)}` | `C_Spell.GetSpellCooldown`, at capture time |
| `tooltip` | lines | `C_TooltipInfo.GetSpellBookItem`. The numbers in it are parsed in Python, not here |

**Tooltip lines**: each line is `{l, r, c, v}`: left text, right text (if any), left colour as `rrggbb` (green set bonuses are active, grey ones aren't), and `v = true` if the line changes on its own (durability, sell price, cooldown or time left, the vendor-refund timer) or says nothing about the character ("Transmogrified to:" and the appearance's name, "Equipment Sets:"). A temporary weapon enchant such as "Brilliant Mana Oil (29 min)" keeps its name in `l` and moves the time left to `v_left`. `v` lines and `v_left` are not part of the hash. Colour codes are removed. Lines another addon adds to the game's tooltip (`ItemID`, `SpellID`, `IconID`) are dropped.

**Item records** (`equipped`, `bags.gear`, bank `gear`):

| Field | Unit / type | Source |
|---|---|---|
| `slot` | 1..19 | Equipped only (16 main hand, 17 off hand) |
| `bag`, `bag_slot`, `count` | | Bags and bank only |
| `link` | string | The raw item link. Stored for reference, never exported; dropped from slimmed snapshots |
| `item_string` | string | `item:279886:853:::::::46:1486::11:::::::` |
| `item_id`, `enchant_id`, `gem_ids`, `suffix_id`, `unique_id`, `link_level`, `spec_id`, `context`, `bonus_ids` | | Fields of the item string |
| `name`, `quality`, `item_level`, `req_level`, `class`, `subclass`, `class_id`, `subclass_id`, `max_stack`, `equip_loc`, `icon`, `sell_price` (copper), `bind_type`, `expansion`, `set_id` | | `C_Item.GetItemInfo` |
| `detailed_ilvl` | item level | `C_Item.GetDetailedItemLevelInfo` |
| `stats` | map | `C_Item.GetItemStats`, e.g. `STAMINA = 5`. Shield block is **not** in it; it is in the tooltip ("21 Block") |
| `tooltip` | lines | `C_TooltipInfo.GetInventoryItem` (equipped) or `GetBagItem`. Includes enchants and set bonuses |
| `v_durability` | `{cur, max}` | `GetInventoryItemDurability`, equipped only |

**`bags`**: `scanned` = `{bag, slots, kind}` per bag read (backpack 0, bags 1–4, reagent bag 5); `gear` = item records for weapons and armor (not bags or quivers); `consumables` = `{item_id, name, count, subclass_id, subclass, use}` summed over all stacks, where `use` is the tooltip's first `Use:` line. Grey (junk) items are skipped.

### Bank scan (`bank`)

`time` (epoch s), `date`, `addon_version`, `schema_version`, `containers` (`{bag, slots, kind}`), `gear`, `consumables`, `missing`, `layout_source`. Containers: every `Enum.BagIndex` entry with "bank" in its name and slots in it (Forever lists `CharacterBankTab_1..9` = 6–14 and `AccountBankTab_1..9` = 15–23), plus `BANK_CONTAINER` if the client defines it.

### Pull

| Field | Unit / type | Meaning |
|---|---|---|
| `id` | int | Pull number |
| `schema_version`, `addon_version` | | |
| `start`, `stop` | epoch s, 3 decimals | Entering and leaving combat (`PLAYER_REGEN_DISABLED` / `_ENABLED`) |
| `duration` | s | From `GetTime()` |
| `clock` | string | `anchored`: start and stop are good to the millisecond, within `clock_err`. `coarse`: whole seconds (the clock wasn't anchored yet) |
| `clock_err` | s | Anchored only: the most the anchor can be off (half the length of the frame in which `time()` ticked; at most 0.125) |
| `date` | string | Local time of the start |
| `zone`, `subzone`, `in_instance`, `instance` | | As in the snapshot header. If the game hides `IsInInstance` in combat, `in_instance` is the last state read out of combat |
| `level` | int | Your level |
| `logging` | bool | The game was writing the combat log at the start. Left out when `LoggingCombat()` gave no clean on or off |
| `advanced` | string | Logging only: the `advancedCombatLogging` CVar, `"1"` = on |
| `buffs` | spell IDs | Buffs on you at the start |
| `buffs_mine` | spell IDs | The ones of those you cast (`sourceUnit == "player"`) |
| `buffs_source` | `live` / `cache` / `unknown` | The pull-start aura list, the last out-of-combat list, or neither. An unknown list cannot establish that a buff was absent. |
| `holy_sp`, `holy_sp_source`, `holy_sp_age_s` | points, source, seconds | Holy spell power at combat entry. A cached reading includes its age. These fields are absent when no reading was available and in pulls before 0.3.1. |
| `buffs_age_s` | seconds | Age of a cached starting buff list in 0.3.2 and later. An empty list with an age records a successful scan that found no buffs. |
| `target` | `{name, level}` | Your target at the start, if any. Inside Forever's dungeons the name is usually `"<secret>"` (hidden in combat); the parser has the names from the log |
| `died` | bool | You died during the pull |
| `threat` | table | 0.3.0, while `settings.threat` is on. `reads` (calls made), `stored` (samples kept: changes only), `stop` (`cap`, `secret`, `error: …` or `off` if sampling ended before the pull did). `samples`: `"t tanking status scaled raw value target;…"`, where `t` is seconds since the start (3 decimals; the sample's epoch time is `start + t`), the next five are `UnitDetailedThreatSituation(player, target)`'s returns in its order (`tanking` 1 or 0, numbers to 2 decimals), and `target` is the target serial; `"t - target"` means no values (no target or no threat list). `targets`: `"serial t guid level;…"`, serial 0 being the target at the start; `guid` is `<secret>` if the game hid it, `-` with no target |
| `diag` | table | 2 s in. `secrets` = whether health, mana, a buff's spell ID and threat were hidden (`true`/`false`); for the buff, `"nil"` (no record came back), `"secret record"` or `"error: …"` instead, and for threat `"no target"` or `"no values"`. `threat` = `UnitDetailedThreatSituation(player, target)` as returned: `isTanking, status, scaled %, raw %, threat value`. `restricted` = `{enum, <type> = {active, state}}`: the `Enum` table's name, and per restriction type `IsAddOnRestrictionActive` and `GetAddOnRestrictionState` (only if one `Enum` table of types is found: the one whose name contains `Restrict`, or of several the one ending in `Type`; Forever's isn't known yet, so it is usually absent). `logging` = `{start, at_2s}`, what `LoggingCombat()` answered (`true`, `false`, `"nil"`, `"<secret>"` or `"<error: …>"`) |

### Text archive (`texts`)

Four maps, `item`, `spell`, `talent` and `aura`. Each key is the thing's ID, `#`, and the first 8 hex digits of a hash of the text, so a text that changes (a spell's mana cost after a level, a talent at a new rank) gets a second entry:

| Kind | Key | Fields |
|---|---|---|
| `item` | item string | `item_string`, `name`, `lines` |
| `spell` | spell ID | `spell_id`, `name`, `rank`, `lines` |
| `talent` | `entry_id:rank` | `entry_id`, `spell_id`, `name`, `rank`, `desc`, `desc_rank` |
| `aura` | spell ID | `spell_id`, `name`, `rank`, `desc`, `lines` |

Every entry also has `first` and `last` (snapshot IDs) and `first_time`, `last_time` (epoch s). `lines` are tooltip lines without the `v` lines and `v_left`.

### Buff descriptions (`buff_info`)

Spell ID → `{name, rank, desc, tooltip, first}`: `C_Spell.GetSpellInfo`, `GetSpellSubtext` and `GetSpellDescription`, the buff's tooltip lines (without `v` lines), and the local time it was first seen. Filled out of combat, once per spell ID, for every buff that appears on you.

## Provenance

Code comments mark every API use **confirmed on Forever** (seen working in a probe, with the date) or **assumed**. `docs/addon-design.md` lists both groups. Each assumed call runs under `pcall`, so a missing one leaves a gap in `missing` or `api` and never an error. The debug probe (`/fpl probe`) calls each assumed API once, so one probe run settles them.

## What 0.2.0 found in Zul'Farrak (2026-12-09, level 47)

19 pulls and 3 snapshots, no errors and no blocked calls. Raw output: `docs/probe/probe-0.2.0.txt`.

- **Pull windows match the log.** `parse_combatlog.py` finds the same pulls: the addon's start is 0.5–1.1 s before the first hit (once 21 ms after it, within a frame), its end 0.5–4 s after the last hit.
- **Buffs at the start** were read live in 18 pulls; one used the list read before combat.
- **Hidden even out of combat:** your health (in Zul'Farrak and in Tanaris after it) and mana. **Hidden in combat:** unit names (your target, nameplates). Reading a buff 2 s in failed: no record or an error (0.2.0 didn't say which; 0.2.1 does).
- **Readable in combat:** threat. `UnitDetailedThreatSituation(player, target)` returns plain values, e.g. `true, 3, 100, 255, 1099`; the threat value was between 0 and 2601 two seconds in.
- **`UnitDefenseSkill`** works: 234 base, 30 modifier.
- **Most of what 0.2.0 assumed works** (the design doc's "Confirmed by 0.2.0" list). `GetRealmName()` returns an empty string. Not seen yet: the addon switching logging on itself (other addons always had), the bank layout, a debuff's tooltip. 0.4.0 has since done the first two, on 9 December.
- **`C_RestrictedActions.IsAddOnRestrictionActive`** needs a restriction type; called without one it raises.
- **Tooltip data** from `C_TooltipInfo` carries the game's plural codes unresolved (`1 |4hour:hrs;`, `56 |4minute:minutes; remaining`); the game's own tooltip shows them resolved. 0.2.1 resolves them before storing.
- **`LoggingCombat()`** didn't answer "on" at the first pull after a reload, although the log file was being written (the pull started 4 s after logging restarted). What it answered wasn't kept: an unclear answer and a clean "off" both fit. 0.2.1 records the answer (`diag.logging`), leaves `logging` out of a pull when it isn't a clean on or off, and never acts on such an answer.

## What the probe found on Forever (2026-12-08, client 1.60.1, Interface 16001)

The client presents as Classic (`WOW_PROJECT_ID` 18, expansion level 0) but runs Blizzard's 12.x engine, with its restrictions on addons. Raw output: `docs/probe/probe-0.1.2.txt` and `probe-0.1.3.txt`.

**Works:**
- **Stats:** `UnitStat` (with the buff split), `UnitArmor`, `UnitAttackPower`, `UnitDamage`, `UnitAttackSpeed`, `UnitHealthMax`, `UnitPowerMax`, dodge, parry, block, `GetShieldBlock` (58), melee and spell crit, hit modifiers, spell power and healing, `GetManaRegen`, `UnitResistance`.
- **Combat ratings exist:** parry rating 15 gives +1% parry, and hit rating 15 gives +1.5% melee and spell hit. Expertise reads 0.
- **Talents:** through the new trait API. `C_ClassTalents.GetActiveConfigID()` gives config 268209, with one tree (1100) of 51 nodes. Node → entry → definition → spell gives every talent's name and rank: 37 points in 14 talents, Protection 25 and Retribution 12. The legacy talent API is missing.
- **Spells and items:** `C_SpellBook` (4 skill lines, 103 slots), `C_Spell.GetSpellInfo` / `GetSpellSubtext` (the rank) / `GetSpellPowerCost` / `GetSpellCooldown` / `GetSpellDescription`, `C_Item.GetItemInfo` / `GetItemStats` / `GetDetailedItemLevelInfo`, and `C_Container`. The legacy globals are all missing.
- **Tooltips:** `C_TooltipInfo.GetSpellBookItem`, `GetSpellByID` and `GetInventoryItem` return clean lines. Holy Shield rank 1: "Increases chance to block by 30% for 10 sec, and deals 66 Holy damage for each attack blocked…". The shield's "21 Block" appears only in its tooltip, not in `GetItemStats`. The game's own tooltip gets extra `SpellID`/`ItemID`/`IconID` lines from another addon.
- **Auras:** `C_UnitAuras.GetAuraDataByIndex` returns the spell ID, `sourceUnit` (`"player"` for your own buffs, nil for the campfire) and the full aura record.
- **Bags:** `Enum.BagIndex` (backpack 0, bags 1–4, reagent bag 5, character bank tabs 6–14, account bank tabs 15–23, keyring −1).
- **Combat logging:** `LoggingCombat()` can be read, and setting it to the state it already has is allowed. Whether an addon may switch it on isn't settled: in Zul'Farrak other logging addons had switched it on before FPL looked.

**Restricted or missing:**
- `COMBAT_LOG_EVENT_UNFILTERED` is protected (`ADDON_ACTION_FORBIDDEN`), and `CombatLogGetCurrentEventInfo` is missing.
- `UnitPower(player, 0)` is a hidden (secret) value even out of combat (`C_Secrets.ShouldUnitPowerBeSecret` says so).
- `UnitDefense`, the legacy talent API (`GetNumTalentTabs`, `GetTalentInfo`) and the `LEARNED_SPELL_IN_TAB` event are missing.
- Item links use a new colour code, `|cnIQ3:`, which the addon removes.

**The native combat log is complete:** `WoWCombatLog-*.txt` is written with `ADVANCED_LOG_ENABLED`. Damage, heal, energize and cast lines carry an advanced block for one unit: current and max health and mana, attack power, spell power, armor, the mana cost of a cast, and a last field that is the level for NPCs. For the player, that last field matched the average equipped item level over 16 slots, rounded down, at all 173 recorded boss encounters. [Parser validation](docs/parser-validation.md) gives the comparison. Which unit the block describes depends on the event; see `scripts/constants.yaml`.

## Combat log parser

Setup, once:

```powershell
cd C:\CharacterExport
python -m venv .venv
.venv\Scripts\python -m pip install -r scripts\requirements.txt
```

Run:

```powershell
.venv\Scripts\python scripts\parse_combatlog.py "C:\Program Files (x86)\World of Warcraft\_forever_\Logs\WoWCombatLog-120626_202402.txt" --zone "Krol'dok Stronghold" --summary
```

| Flag | Meaning |
|---|---|
| `--since`, `--until` | Only pulls starting in this window, e.g. `2026-12-06T23:15` |
| `--zone` | Only pulls in this zone (`--zones` lists them) |
| `--min-mobs` | Only pulls with at least this many attackers |
| `--gap` | Seconds without a hostile exchange that end a pull (default 5, in `constants.yaml`) |
| `--gap-sensitivity` | Pull counts and lengths for several gaps |
| `--summary` | Print the model's LOG inputs over the selected pulls |
| `--combatant` | Print your stats, armor and talent points at each boss encounter, and what changed in talents and gear since the previous one; also write the boss encounter records (below). Off by default: without it, output is as before |
| `--out`, `--no-write` | Where to write the pull records (default `inputs/pulls_<log>.json`) |

### Pull record (schema 1)

One JSON object per pull, in `inputs/pulls_<log>.json` under `pulls`:

| Field | Meaning |
|---|---|
| `start`, `t_start`, `t_end`, `duration_s` | Local start time; seconds from the start of the log; length. A pull is a run of hostile exchanges involving you with no gap longer than `gap_s`. |
| `zone`, `encounter` | From `ZONE_CHANGE` and `ENCOUNTER_START` |
| `mana` | `max`, `start` (your last logged mana before the pull, with `start_age_s`), `first_cast` (mana on your first cast, before its cost), `end`, `min`, `below_low_s` (seconds below 15%) |
| `health` | `max`, `start`, `min`, `died` |
| `me_at_start` | Your HP, AP, spell power, armor and mana from the log's advanced block |
| `buffs_at_start` | Auras on you at the start. Auras applied before the log file started are missing. |
| `attackers` | GUID → name, NPC ID, level, armor, swings and specials aimed at you |
| `incoming_melee` | Outcome counts (miss, dodge, parry, block_full, block_partial, crit, crush, hit, absorb_full) split by state: `none`, `hs` (Holy Shield), `redoubt`, `both` |
| `incoming_landed` | One row per landed swing: amount, unmitigated base, blocked, absorbed, state, outcome |
| `incoming_swing_times` | Seconds into the pull of every swing at you |
| `incoming_spells` | Spell ID → name, school, hits, crits, damage, base, blocked, absorbed, resisted, partial blocks, misses |
| `outgoing_white` | Your melee swing outcomes, damage, amounts by outcome; `disarmed` counts swings while disarmed (left out) |
| `abilities` | Ability name → IDs, hits, crits, damage, misses, and `by_sp` buckets keyed `"<spell power>|jc or -"` (Judgement of the Crusader on the target) holding n, sum and sum of squares of the base amount |
| `casts` | Ability name → IDs, casts, total mana cost, cast times |
| `consecration_ticks` | Ticks and targets hit per tick |
| `extra_attacks` | Reckoning extra attacks |
| `mana_gains` | Spell → procs, mana, overheal-style excess |
| `regen` | Seconds and mana gained inside and outside the five-second rule, from intervals with no cast or energize |
| `out5_s`, `spends` | Seconds outside the five-second rule; times of your mana spends |
| `before` | Gap since the previous pull, seconds of drinking or Cannibalize in it, mana at the previous end and at this start |
| `combatant` | Only with `--combatant`, and only on pulls overlapping a boss encounter: your `COMBATANT_INFO` record from that encounter (below) |

**What the log can't supply:** threat, auras applied before the file starts, your level, tooltips, and talents and gear outside boss encounters. Those come from the addon.

**Environmental damage** (`ENVIRONMENTAL_DAMAGE`: falling, fire, drowning) is left out. It doesn't open or extend a pull, it isn't incoming damage, and the advanced block on its line isn't read, so the HP it costs you shows only in your next logged block.

### Boss encounter record (`--combatant`)

At each boss encounter the game writes a `COMBATANT_INFO` line for every group member, right after `ENCOUNTER_START`. Ordinary pulls get none. The parser reads yours (the GUID in `constants.yaml`): stats, ratings, armor, spec, talents and gear as the game had them at the pull.

With `--combatant`, the JSON also includes an `encounters` record for each boss start within the time and zone filters. The encounter list ignores `--min-mobs`. Pulls in the same zone that overlap a complete encounter receive its `combatant`. For a missing end event, the parser links only the first pull already in progress or opened under that boss before the next boss starts. An unrecognized player record produces a `WARNING COMBATANT_INFO` on stderr.

| Field | Meaning |
|---|---|
| `index`, `log` | Order in its log; the log's file name |
| `encounter_id`, `name`, `difficulty_id`, `group_size`, `instance_id` | From `ENCOUNTER_START` |
| `zone` | From `ZONE_CHANGE` |
| `start`, `t_start`, `end`, `t_end` | Local time and seconds from the start of the log, at `ENCOUNTER_START` and `ENCOUNTER_END` (empty if the log has no end) |
| `kill`, `fight_time_ms` | From `ENCOUNTER_END`: true for a kill, false for a wipe; the fight's length in ms |
| `pulls` | The `index` of each pull in the same log that overlaps the encounter, including pulls that `--min-mobs` or the time window left out of `pulls`. A boss pull usually opens a moment before `ENCOUNTER_START`, so the pull's own `encounter` is often empty |
| `me_at_start`, `me_at_start_age_s` | Your last advanced block before `ENCOUNTER_START`, as on pulls, and its age in seconds |
| `combatant` | Your `COMBATANT_INFO` (below) with its `time`, `encounter_id` and `encounter`; empty if the encounter has no line for you |

`COMBATANT_INFO` splits into 34 fields at the commas outside brackets; positions count the event name as 0. "Verified" means checked against a value known from elsewhere; the evidence is in `docs/parser-validation.md`.

| Pos | Field | Unit | Status |
|---|---|---|---|
| 1 | `guid` | GUID | Verified: yours, as in `constants.yaml` |
| 2 | `faction` | 0 or 1 | Unknown: 0 on every line seen. Retail writes 0 for Horde, and you are Horde |
| 3, 4 | `stats.strength`, `stats.agility` | points, buffs included | Match the 7 Dec character sheet (179, 73); no second check |
| 5 | `stats.stamina` | points, buffs included | Verified: max HP is a per-level base + 15 × Stamina (levels 41–47) |
| 6 | `stats.intellect` | points, buffs included | Verified: max mana is a per-level base + 15 × Intellect |
| 7 | `stats.spirit` | points, buffs included | Matches the sheet (126); no second check |
| 8–23 | `ratings`: `dodge`, `parry`, `block`, `crit_melee`, `crit_ranged`, `crit_spell`, `speed`, `leech`, `haste_melee`, `haste_ranged`, `haste_spell`, `avoidance`, `mastery`, `versatility_damage_done`, `versatility_healing_done`, `versatility_damage_taken` | rating points, not % | `parry` (9) verified: 15, the probe's `GetCombatRating(CR_PARRY)`. The other names follow retail's order and are unverified. `block` (10) and the three crits (11–13, always equal) are above 0 on some lines; `dodge` (8) and 14–23 are 0 on every line |
| 24 | `armor` | armor | Verified: equals the advanced block's armor (164 of 165 encounters) |
| 25 | `spec_id` | Forever's spec ID | Verified: 1486, the spec ID in your item links (probe). Group members show 1484–1491 |
| 26 | `talents` | `node_id`, `entry_id`, `rank` for each ranked node | Verified: 14 nodes, 37 points and their ranks, as in the probe; Reckoning (node 105627) gains a rank at each level from 45 to 47. The IDs are presumably the `C_Traits` node and entry IDs that the addon snapshot's `talents.nodes` names (not yet checked). `talent_points` is the sum of the ranks |
| 27 | `pvp_talents` | four IDs | Unknown: always 0 |
| 28 | `items` | `slot`, `item_id`, `item_level`, `enchants`, `bonus_ids`, `gem_ids`. 19 slots in inventory order (1 head … 16 main hand, 17 off hand, 18 ranged, 19 tabard); empty slots are left out | Verified: item IDs and levels in slots 16 and 17 (probe item links); the item levels as a whole (their 16-slot average is the advanced block's last field). `enchants`: the permanent enchant first (verified), the temporary one (oil, stone) second (verified), the third always 0 (unknown). `bonus_ids` unknown (29 IDs from 12718 to 12917); no gems seen |
| 29 | `auras` | `source_guid`, `spell_id`, `value` | Only some auras: at Overseer Mugg three of your own, with IDs the log never names, while the pull's `buffs_at_start` had eleven. Spells and casters read right (Warchief's Blessing 16609; Blessing of Blackfathom 8733 from the null GUID); `value` unknown, always 1 |
| 30–33 | `pvp_honor_level`, `pvp_season`, `pvp_rating`, `pvp_tier` | – | Unknown: always 1, 0, 0, 0 |

`--combatant` prints one line per encounter: Str to Spi, armor, spec, talent points and the ratings above 0 from `COMBATANT_INFO`, and max HP, spell power, attack power and max mana from `me_at_start`. Under it, what changed since the previous encounter:

```
start                boss                       result pulls    Str  Agi  Sta  Int  Spi  armor  spec talents     HP   SP    AP  mana  ratings
WoWCombatLog-120626_202402.txt:
2026-12-06 23:40:15  Twilight Commander Zarmok  kill   76       172   81  286   92  115   3148  1486      37   4826   95   854  2264  -
2026-12-06 23:56:36  Nar'gurk                   kill   91       173   73  322   92  115   4444  1486      37   5366   89   844  2264  parry 15
    changed: slot 3 item 7718 -> 287014; slot 10 item 14949 -> 287012; slot 12 item 9588 -> 275000; slot 16 enchants [853, 25, 0] -> [853, 0, 0]
```

## Model inputs (`fpl_export.py`)

After the parser setup above:

```powershell
.venv\Scripts\python scripts\fpl_export.py
```

By default it takes the latest complete snapshot and every pull since your last level-up, gear change or balance patch (with an older `--snapshot`, up to the next change after it), finds the combat logs that cover those pulls, writes `inputs\fpl_inputs_<date>.json`, and prints how each value differs from the one in the model. It stops instead (exit status 2) and lists what it can't value, with spell IDs, names and tooltip text: a buff that isn't in `constants.yaml`'s `buffs` table, an oil or stone on your weapon that isn't in `weapon_buffs`, or a buff whose values come from its tooltip when that text holds a number the export doesn't read. Add them and run it again. It also stops when the snapshot lists no aura but its stats show buffs: an attack speed faster than the main-hand weapon's, or the same stats as another snapshot at that level that listed buffs, your own included, whose effects show in the recorded stats. Resistances, periodic mana and an oil on the snapshot's own weapon don't count. The addon keeps only the auras it could read, so the buffs on such a snapshot are unknown. Snapshot #12 of 9 December is one: its stats equal #11's, which had Arcane Intellect, your own Blessing of Kings and Warchief's Blessing. When the attack speed without the removed buffs still differs from the weapon's own, the export prints a note.

| Flag | Meaning |
|---|---|
| `--since`, `--until` | Pulls starting in this window (local time, e.g. `2026-12-09T02:04`) instead of since the last change |
| `--instance` | Only pulls in this instance or zone (`any` = any instance) |
| `--min-mobs` | Only logged pulls with at least this many attackers |
| `--snapshot` | The snapshot to use (default: the latest complete one) |
| `--list-snapshots` | List saved snapshots, their level and zone, and the number of pulls recorded under each. A complete snapshot that lists no aura is marked `no auras listed`. Pulls that started before the first complete snapshot are counted on a line of their own. Reads SavedVariables only. |
| `--logs` | Use the specified files. By default the exporter finds logs that cover the pulls in both the active Logs folder and the configured Warcraft Logs archive. |
| `--sv` | Another SavedVariables file |
| `--out`, `--no-write` | Where to write the file, or don't write it |
| `--no-diff` | Don't print the differences |
| `--bootstrap` | Resamples for the standard errors (default 200, in `constants.yaml`) |

If you changed gear after a dungeon and have no pulls in the new gear, the exporter suggests an earlier snapshot with logging on. Use `--list-snapshots` to see the recorded history. For the saved 9 December Zul'Farrak run, `--snapshot 2 --instance "Zul'Farrak"` selects the level-47 gear window.

For matched boss pulls, `checks.boss_encounters` compares the player's logged attributes and armor with the selected sheet. Each row also includes max health, max mana, spell power and armor from the preceding native advanced block, with its age. These diagnostic readings can include group buffs and leave the buff-independent sheet intact.

Every value in the file is `{"value", "source", "n", "se", "note"}`. The source is `snapshot` (the character sheet), `tooltip` (a spell or talent tooltip in the snapshot), `items`, `snapshots:n=…` (a fit across snapshots), `pulls:n=…` (the logged pulls), `pulls:n=…+tooltip` (a log fit and the tooltips combined), `constants.yaml`, or `model` (kept from the model, with the reason). `n` is the sample size of what the value is taken over (attackers with a known level for `MOB_LVL`, crits for a crit multiplier); `se` is the standard error, from a bootstrap over the pulls for values from the logs.

How the pulls and the log values are read:

- **Matching.** Each of the addon's pulls is matched with the log pull that overlaps it most. A match is turned down when the log pull is shorter than `pulls.min_pull_s` (3 s) or covers less than `export.min_match_cover` (25%) of the addon's pull: on 2026-12-09 pull #18 (28 s in combat) matched only a 0.023 s fragment, one swing as you mounted up. Turned-down pulls are listed with the pulls the logs don't have. Both stay in `per_pull` with a `skip` reason; `--per-pull` and `--gear` leave them out.
- **Start mana** is the last reading of your mana before the pull's first event, unless that reading is more than `export.start_mana_max_age_s` (1 s) old, as when a mob's swing opens the pull; then it's the first reading in the pull, or the mana at your first cast. Each `per_pull` entry says which (`start_mana_from`). In Zul'Farrak this changed two pulls: 0.11 → 0.23 (the old reading was 20 s old) and 0.82 → 1.00.
- **Spell power coefficients** come from two places: the logs' fit of damage dealt on spell power, and the tooltips' slope across snapshots at one level (Forever's tooltips include spell power). When both exist and agree within `export.coef_agree_se` (2) standard errors they are combined by inverse variance; when they don't, the log fit is used. Retribution Aura's tooltip reads 16 at spell power 67 and at 83: it shows the damage without spell power, and the log fit (16.2 + 0.058 × spell power) is used. With only one of the two, that one; with neither, the model's.
- **Stat conversions** (health per Stamina, mana per Intellect, attack power per Strength, crit and dodge per Agility, Holy crit per Intellect) come from the snapshots at the selected level with the same talents. Each slope uses the changes between consecutive snapshots, such as Blessing of Kings moving Agility between 60 and 66. A change with the stat unchanged is a step from something the snapshots don't record, such as a skill-up or an aura that wasn't read. So is a return to a stat value seen since the last step with a different result: the step is somewhere between the two snapshots. The changes from a step's first snapshot to its last, and the changes on either side, are left out, and the note names the step. When every change is next to a step, the conversion keeps its constants.yaml value and the note says so; when the stat never changed, the note says the fit needs two values. A snapshot with an unknown buff is left out, since its stats can't be cleared of it, and so is one that lists no aura while its stats show buffs (the evidence the exporter stops on); the notes name both. Snapshot #12 of 9 December had Warchief's Blessing's 300 health in its stats without listing it, which had looked like two health steps; beside #6 alone it gave 5 health per Stamina. A conversion that a left-out snapshot leaves with too few values keeps its constants.yaml value, with a note naming the snapshot. A step that comes with a change in the stat is seen only when a later snapshot returns to a value seen since the step before it, and before the next step; an offset on a single snapshot, such as an unread aura, is seen only when another snapshot between the same steps has its stat value. On 9 December melee crit rose 0.16% at Agility 66 between snapshots #11 and #13 (#12 is left out), with a defense skill-up (weapon skill isn't recorded); a fit over every snapshot put that rise on Agility and gave 13.9 Agility per 1% crit instead of 15.8. Spirit regeneration needs its intercept, so it is fitted over one snapshot per state.
- **Ranks.** An ability's damage values use only hits at the rank in the snapshot's spellbook, read from the spell IDs you cast in each pull (else from the snapshot in effect then). Hits at another rank are left out and counted in the note; if too few remain, the tooltip's damage at 0 spell power is used, or the model's value.
- **`JUDGE_CD`** is combat time per Judgement of Fury (hits, crits and misses), so Swift Judgement's count too: 84 in Zul'Farrak, against 72 casts of Judgement.
- **Hits** count on hostile mobs only, as the attempts do.
- **Effects on the target.** The log gives each hit's damage and a base figure from before the target's own modifiers. Twilight Lieutenants in Krol'dok Stronghold cast Shield Wall on themselves, and a hit on one under it deals a quarter of its base; warrior mobs in Defensive Stance take 0.90 of it. The export follows the auras on every NPC through the logs, from any caster. Each ability's per-hit values (its mean damage, the fit on spell power, and the base it implies) leave out the hits on a mob under an aura listed in `constants.yaml` (`target_effects`): Shield Wall (×0.25), Defensive Stance (×0.90), Berserker Stance (×1.10, provisional), Curse of the Elements (×1.06), and Judgement of the Crusader from anyone. They also leave out any non-crit hit whose damage, with partial resists, blocks and absorbs added back, is further from the base than 3 or 5% of the base, whichever is more, and the export lists the auras those mobs had. The log removes a dying mob's auras just before the killing blow, which was dealt with them up, so the auras removed in the 50 ms before a `PARTY_KILL` stay on the mob until it dies. `checks.target_effects` holds the counts, and the export prints them. Over the 20 logs on disk (7 Nov – 9 Dec) every hit away from its base is under a listed aura, and the per-hit values leave out 6,469 hits they used to count: 5,147 under Defensive Stance, 563 under Curse of the Elements, 394 under Berserker Stance, 344 under Shield Wall, and 21 killing blows under your Crusader. Holy Shield's mean rises by 1.5% and 1.9% on 6 and 8 Dec, Judgement of Fury's by 2.5% on 6 Dec, Retribution Aura's by 2.5% on 17 Nov and Seal of Fury's by 1.8% on 18 Nov. The recorded pulls checked (Zul'Farrak, and since the 9 Dec gear change) had no listed aura on the mobs you hit, so those exports are unchanged. Values taken from the parser's per-pull sums still count the hits under listed auras: the crit multipliers, `SPIKE_DMG`, `CONST_DPS`, the Seal of Fury damage behind `ABSORB_EFF`, and `GLANCE_DMG`, as does the parser's own `log_summary` (over the 6 Dec log the Shield Wall hits lower its Holy Shield mean hit from 96.11 to 94.75). [`target_effects.py`](#effects-on-the-target-target_effectspy) measures each aura's effect.
- **Patches.** `constants.yaml` lists balance patches (`patches`). A patch that changed values the export measures from the logs lists them (`keys`), and bounds the default selection the way a gear change does: for the latest snapshot the pulls start after it, so pulls from before a patch aren't mixed in. A `--since`/`--until` selection that spans one is reported. The diff marks a key `P` when the model's own number comes from logs older than a patch that changed it (`model_logs_until`, now the 6 Dec Krol'dok log). A patch without keys is on record only.
- **The December class tuning** is on record. Its paladin changes were announced for two waves, 4 and 7 Dec, without saying which came when: Righteous Fury's threat bonus, Seal of Fury, Judgement of Fury and Holy Shield damage, Seal of Fury's absorb, and Improved Righteous Fury. The logs put all the measurable ones in the first wave. On 5 Dec (the parsed pulls in `inputs/`), 6 Dec and 8–9 Dec alike, hits on you land at 0.884 of the armor formula with Righteous Fury up, the new 12%. Holy Shield and Seal of Fury deal the same per hit at the same spell power. On 6 and 8–9 Dec, Light's Fury shields are 0.93–1.0 of each Seal of Fury hit, the new 100%. Nothing measured changed across 7 Dec, so the model's numbers, calibrated on 5 and 6 Dec, are post-tuning. Righteous Fury's threat isn't in a combat log; its tooltip read +80% on 6 Dec and on 8–9 Dec.
- **Righteous Fury.** `RF_ALL` and `RF_HOLY` come from the tooltip. To measure mitigation, the exporter matches each whole NPC swing with the player's armor reading for that same hit. It uses the latest known buff observation at the hit, including casts and removals during combat. In Zul'Farrak the swings landed at 0.883 of armor-only damage with Righteous Fury active and 1.004 with it inactive. [Replay details](docs/parser-validation.md#zulfarrak-replay-on-9-december)
- **Holy spell crit.** The model reads the Holy school chance from the selected sheet. For the level-47 Zul'Farrak sheet that was 11.7042%. The buff-independent estimate removes the Intellect and critical chance supplied by external buffs. Agility affects melee crit and shared crit bonuses affect both sheets. Older inputs retain the reference model's estimate.

| Section | Holds |
|---|---|
| `CHAR.recorded` | The snapshot's sheet as it was taken, with the buffs you had then. They can differ from the pulls' buffs: `checks.char_vs_pulls` says how, and which snapshot the pulls were taken under (`--snapshot` exports that one) |
| `CHAR.buff_independent` | The sheet with only your own buffs (Blessing of Kings, Righteous Fury, your aura and seal): group, camp, world and consumable buffs, weapon oils, and another paladin's aura removed, at the values their tooltips state (else `constants.yaml`'s) |
| `buffs` | The auras removed and kept, with their effects and where each value came from |
| `buff_independent_overrides` | Assumptions that change without group buffs: no Mana Spring, no Windfury, Fire Shield or weapon oil procs, `KINGS` from your own stat multipliers only |
| `FIGHT`, `TALENTS`, `ASSUMPTIONS` | The model's dictionaries. `KINGS` is the product of every stat multiplier you had (Blessing of Kings, the camp's Fish Bowl); the conversion factors the snapshots can't measure come from `constants.yaml` |
| `per_pull` | Start mana, source, and length, for every selected addon pull. A pull the logs don't have (logging was off, or too short) or whose match was turned down carries a `skip` reason; one the logs don't have also has `log`, `index`, `start_mana` and `n_attackers` null. `spell_power_at_start` gives available addon and native readings with their ages. `weapon_enchant` gives the temporary main-hand enchant observed at each start and changes during the native pull. |
| `checks` | Block value against the doc's formula, spell power against items and buffs, the snapshot's buffs against the pulls' (`char_vs_pulls`), Improved Righteous Fury from the swings you took and the pulls without Righteous Fury (`imp_rf`), the patches the pulls span or the model's numbers predate (`patches`), the hits left out for effects on the target (`target_effects`), ability damage against the tooltips, the log's attack power offset, rating conversions |
| `log_summary` | The parser's summary of the selected pulls |
| `items` | What you wear, your bags and bank, set bonuses and slots, for the gear mode |
| `not_filled` | The model values the export leaves alone, and why |

The diff lists each value beside the model's and marks it `*` when the change is larger than its standard error (any change, for values without one), and `P` when the model's number was measured before a patch changed it. The model file is never edited: copy a value in by hand, or run the model with `--inputs`.

### What the export can't fill, and why

| Value | Why |
|---|---|
| `RF` | Whether Righteous Fury's Holy bonus adds to its bonus to all threat (×2.7) or multiplies it (×3.42); the bonuses themselves (`RF_ALL`, `RF_HOLY`) come from its tooltip. The combat log has no threat, and the addon read threat only once per pull (2 s in) before 0.3.0. 0.3.0 samples threat through whole pulls, and `threat_join.py` sets the samples beside the log. The first such readings (13 solo Durotar pulls, 9 Dec) fit ×1.80 for white swings and ×3.42 for Holy damage, the multiplying reading. The 31 Wailing Caverns pulls of 9 December (a dungeon recording with a log) read 1.92 Holy to physical, against 1.90 for multiplying and 1.50 for adding, and the model multiplies (`mult`). |
| `LAM` | How much threat counts against survival: a choice, not a measurement. |
| `MANA_LIMITED` | Casts limited by mana (v3) or at fixed rates (v2): a modelling choice. |
| `GLANCE_DMG` | Kept from the model while there are fewer than 20 glancing blows (Zul'Farrak had 3). |

Filled, with caveats:

- **Hit.** Neither your white swings nor your spells missed in Zul'Farrak (0 of 414 swings, at 4.5% hit against mobs two levels below you). With no misses, more hit is worth nothing there, which is right for those mobs. Bosses a level or two above you would show misses. The gear mode prices hit you'd lose as if you were exactly at the cap (−1% costs 2.4 in Zul'Farrak), an upper bound, and shows each such item's score without that cost too.
- **Holy Strike's coefficient.** Its tooltips give 0.19 per spell power (37.5 at 67, 40.5 at 83). The log fit, 0.123 ± 0.092 from 51 hits, is too uncertain to compare. The model has 0.43. The first pull's 3 hits are left out: it started before the first snapshot, so its weapon damage is unknown.
- **Rating conversions.** Hit, parry and defense ratings are read from the snapshot. No dodge, block, crit or expertise rating has been on your gear, so those conversions are unknown: an item with one lists it as unscored.
- **Explained since:** the Zul'Farrak login's spell power of 83, 16 above items and buffs, was a Lesser Wizard Oil on your sword: the snapshot's weapon tooltip shows it, and the log shows it removed at 02:22:24, when spell power fell to 67. The export reads oils and stones from the weapon's tooltip (`weapon_buffs` in `constants.yaml`). Retribution Aura's 20 per hit against a tooltip of 16 is its spell power part: the tooltip leaves spell power out.
- **Unexplained, and reported under `checks`:** Holy Strike's Holy part hits 12% above its tooltip (a fixed ~5 more per hit). Holy damage dealt runs about 1 above the log's own figure for each hit, and that extra was missing for about two minutes between pulls. Consecration ticks lower on some targets (18 and 4 instead of 20 and 6). In Krol'dok (6 Dec) your spell power read 22 above the sheet in runs of up to 15 minutes that ended mid-fight with no aura event; it wasn't the Shadow Oil on your sword then (removed at 23:44:51, with no change in spell power).
- **Bank.** Scanned on 9 December with 0.4.0: one 48-slot character tab with 15 kinds of consumable and no gear, so the gear mode sees only your bags. Open the bank again after storing gear there, then `/reload`.

## Threat samples beside the log (`threat_join.py`)

```powershell
.venv\Scripts\python scripts\threat_join.py
.venv\Scripts\python scripts\threat_join.py --since 2026-12-12T20:00 --lag-scan --csv threat.csv
```

The report matches target threat changes to your damage, misses, heals and casts in the native log. Forever's `UnitGUID` for a mob differs from the log's GUID for it except in the unit type, map and NPC ID fields (none of the 29 markers in the 13 Durotar pulls occurs in the log). So a marker is matched to the mob of its NPC ID that you damaged, missed or debuffed in the pull, or of several, the one you hit most with single-target attacks while it was the target. When a GUID is hidden, the report uses the mob with the most single-target attacks during that target selection. A tie leaves the target unknown. The first target's window starts `margin_s` (1 s) before the pull, for openers logged just before it.

Readings pair up by mob, across target changes. A mob's first reading also counts from 0 at the pull's start, since your threat on every mob is 0 when you enter combat. Its interval enters the fits only when exactly one event of yours on the mob came before it and the reading had moved off 0. A reading still at 0 after your damage means the game's update hadn't arrived, so the next interval on that mob is marked late and left out. So is the interval after a first reading that came after more than one event of yours on the mob, since that reading may have counted only some of them: pull #102 read 162 after a white hit of 90, a Seal of Fury hit of 27 and a Retribution Aura hit of 20, the white hit alone at ×1.8. The printout notes late rows, and the CSV has a `late` column. So are intervals in which the target died or had died, since a corpse's reading stops moving. Casts without a target listed in `threat_join.no_threat_casts` (Consecration and Holy Shield, measured) don't spread threat, so they don't exclude an interval.

Use `--lag-scan` to compare time shifts from −0.5 to +0.5 seconds, `--lag` to set one, or `--csv` to export the intervals. The addon stores a reading only when it differs from the last one, so intervals without a change are rare, and only those can rule a shift out. On the Durotar pulls every changed interval has something of yours in it at every shift. The number of changed intervals the scan scores varies with the shift (5 at −0.50 s, 2 at +0.00 s, 1 from +0.25 s on), since whether the target had died or a reading was late depends on the shift. The few intervals without a change argue only against −0.50, −0.45, −0.20 and −0.15 s. The clearest is pull #101 at −0.20 and −0.15 s: those shifts would put a Holy Strike logged 5 ms before the pull's start after the reading that already counts it. The scan doesn't pick a shift.

The Righteous Fury check fits threat per point of white-swing and plain Holy damage separately for intervals with the buff up and down. The fit excludes intervals with an unknown starting state, a buff transition, or known Blessing of Salvation. With the recorded +80% all-threat and +90% Holy tooltip, the additive interpretation predicts a Holy-to-physical ratio of 1.50. The multiplicative interpretation predicts 1.90.

The 13 Durotar pulls of 9 Dec (Forever client output: one solo session against low-level mobs, most dead within 2 s) give too few intervals for the fit, but their clean readings agree with the multiplicative reading. In pull #95, two intervals with only white swings and plain Holy damage rose by 492 and 317. That solves to 1.81 per point of white damage and 3.40 per point of Holy, and ×1.80 and ×3.42 predict 491.9 and 317.3. After a single hit the first reading off 0 read Judgement of Fury 118 → 404 (×3.42; in #96 the reading before it was still 0, so the report marks the row late and the fits leave it out), and Holy Strike 84 → 316 twice (×3.76, 3.42 with Iron Creed's 10%). In #107 a reading of 400 after Judgement of Fury 117 (×3.42) came from the corpse, after a killing white swing of 81 whose threat it doesn't show. The additive reading predicts ×2.7 for Holy. A dungeon recording with longer pulls is still needed for the fit. Blessing of Salvation is recognized by name only: none of the 20 logs on disk has it, so its Forever spell IDs are unknown.

Use `/fpl threat` to check Righteous Fury and combat logging before a run. During the pull it reports numeric samples and any reason the recorder stopped. The new `value_samples` field counts stored samples with a numeric threat value, including zero. `aggro_losses` counts observed transitions from tanking to not tanking the same target with readable values on both sides. Target switches and gaps start a new comparison. Older pulls retain their original sample data.

## Effects on the target (`target_effects.py`)

```powershell
.venv\Scripts\python scripts\target_effects.py
.venv\Scripts\python scripts\target_effects.py --since 2026-12-06T20:00 --until 2026-12-07T01:00 --by-name
```

The report measures how each aura on the mobs you hit changes your damage to them, from every log in the Logs folder and its archive by default. Each non-crit hit under an aura is set against the mean of the same ability's hits at the same base figure without it, and the log ratios are averaged. White swings are left out because their base comes before armor. Hits on a mob under another listed aura are left out of both sides. Listed auras print first with their `constants.yaml` multiplier. Unlisted auras with at least `--min-hits` (20) hits follow, ordered by z, the ratio's distance from 1 in standard errors. The standard error treats hits as independent, and hits in one fight aren't, so z ranks candidates rather than proving them. `--by-name` groups an aura's ranks together.

On the 20 logs of 7 Nov – 9 Dec:

| Aura | Damage with / without | Hits | By ability |
|---|---|---|---|
| Shield Wall (1277424) | 0.255 ± 0.003 | 356 | 0.25 for each |
| Defensive Stance (7164) | 0.899 ± 0.001 | 5,453 on 156 mobs | 0.90 for each Holy ability |
| Berserker Stance (7366) | 1.117 ± 0.004 | 398 on 11 mobs | Retribution Aura 1.10, Seal of Fury 1.11, Holy Strike 1.11 |
| Curse of the Elements (1311676) | 1.059 ± 0.002 | 521 on 48 mobs | 1.06–1.07 for each Holy ability |
| Curse of the Elements (1311677) | 1.076 ± 0.006 | 57 on 3 mobs | Consecration 1.07, Retribution Aura 1.08 |
| Judgement of the Crusader (4 ranks) | 1.17–1.31 | 4,902 | Seal of Fury 1.37–1.45, Consecration 1.22–1.33, Retribution Aura 0.96–1.00 |
| Battle Stance (7165), not listed | 1.002 ± 0.001 | 1,158 on 59 mobs | 1.00 |

The 150 unlisted auras with at least 20 hits lie between 0.978 and 1.032, and those with 200 hits or more between 0.98 and 1.02. Before Defensive Stance was listed, auras that travel with it on warrior mobs showed part of its effect (Improved Blocking 0.95, Disarm 0.92, Curse of Recklessness 0.97). Touch of the Grave isn't changed by any listed aura. Judgement of the Crusader adds a fixed amount of Holy damage per rank, so its ratio depends on the hit's size, and Retribution Aura doesn't get it. Small hits round to whole numbers, so Consecration's ticks overstate a stance's ratio; the larger hits set the multipliers.

## The model's modes

```powershell
.venv\Scripts\python model\forever_prot_weights_model.py --inputs inputs\fpl_inputs_2026-12-09.json
.venv\Scripts\python model\forever_prot_weights_model.py --inputs inputs\fpl_inputs_2026-12-09.json --per-pull
.venv\Scripts\python model\forever_prot_weights_model.py --inputs inputs\fpl_inputs_2026-12-09.json --gear
```

| Flag | Meaning |
|---|---|
| `--inputs <json>` | CHAR, FIGHT, TALENTS and ASSUMPTIONS from the export. Values the file doesn't fill keep the model's numbers; both lists are printed first |
| `--char recorded`, `--char buff-independent` | The snapshot's sheet as it was taken, with the buffs it had then (the default; the header says how they differ from the pulls' buffs), or with only your own (then also no Mana Spring, no group or oil damage procs, and only your own stat multipliers) |
| `--per-pull` | Run the model once per recorded pull, with that pull's start mana and length, and average the weights (the stat-weight doc's method). Pulls the export marked to skip are left out and listed |
| `--gear` | Score every item you can use in your bags and bank by rerunning the model with it in place of what you wear, with the general-purpose weighting (buff-independent, averaged over the pulls, the mean of the multi-mob pull and single target), and print the upgrades |

With no arguments the model prints exactly what it printed before these modes existed (`tests/test_model_modes.py` checks it).

Gear mode reruns the model with all the changes from each swap. Rings and trinkets are compared with both occupied slots. A weapon comparison needs damage and speed for both weapons. Shield swaps account for gaining or losing a Mithril Spike using the model's calibrated damage and proc rate. An off-hand item that isn't a shield is listed as not scored, since the model keeps a shield's block, Holy Shield and spike. So is a shield when no shield is worn: the snapshot behind the model then has no shield's block to compare it with. Effects on either item that the model cannot price are listed.

Set comparisons use the current number of equipped pieces and apply each known bonus at its threshold. A four-to-three Krol'dok swap loses Resolve healing and retains the armor and Defense bonuses. A five-to-four swap retains Resolve and flags the unmeasured stacking Stamina bonus. The Resolve estimate requires matching combat in one zone with at least 30 melee blocks while the set was equipped. The report gives a separate possible loss for bonuses whose thresholds are unknown. Hit losses use the miss rates in the inputs. When the modeled hit-dependent attacks had zero misses, a second score shows how the swap would fare with spare hit. Items within 0.05 Stamina-equivalents of the equipped choice are listed as about the same.

## Tests

`tests/` holds a Lua 5.1 mock of the Forever client, built from the probe output, and tests that run the addon in it (load, schema upgrade, snapshots and dedupe, combat queueing, retries, export, secret values, autolog, pulls, reset, the probe, and what 0.2.0 showed on the client). Run them from the repo root:

```powershell
.venv\Scripts\python -m unittest discover -s tests -v
```

For a fresh checkout, follow the [test environment setup](tests/README.md#running) first.
