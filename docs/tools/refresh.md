# Refresh, service and running the reports

The background refresh, the hands-off service and the commands that run each report by hand. The [PC tools index](../pc-tools.md) lists every page.

## Background refresh (`fpl_refresh.py`)

Writes `inputs/auto/<dungeon>_<date>_<time>_performance.md` for the newest successful export. Both addon tables use the latest snapshot and the most recent run that supports gear scores and rotation orders. If the run was recorded at a different level and no reference for those pulls at that level is available, the refresh tries older runs for both tables. If none qualify, it keeps both previous tables. Installed changes appear after the next `/reload`.

After the rotation table, the same export builds the advice table (talent order and consumables), `AdviceData.lua`. The talent order is kept in `inputs\auto\talent-plan.json` and searched again only when `advice_data.py`'s rules say so, so most refreshes spend a few seconds on it. A failed advice step leaves the installed advice table as it is and doesn't hold back the gear scores and rotation orders. An installed addon whose manifest doesn't list `AdviceData.lua` gets the other two tables, and the refresh log says to run `tools\deploy.ps1`.

The tables, the advice and the upgrade plan are for enemies near your level. A run whose median attacker is more than 5 levels below you is passed over for all of them, and the refresh uses the most recent run within 5 levels; the log names each run passed over. After six such runs, or with no nearer run, it uses the newest one and the log says so. A dungeon visited by two players or fewer, by the party the addon recorded, is passed over too, and its pulls stay out of the ability orders, gear scores and talent order (`rotation_cumulative.full_groups`), because the advice is for a full group. The passed-over run still gets its performance report. The addon keeps the last 300 pulls (`/fpl keep`), so a run leaves the save file as later pulls arrive. When no near run is left there, the refresh uses the newest export of one that it kept in `inputs/auto/` at your level, with the worn gear of that export's snapshot, and the log names the file. A kept export from a lower level qualifies while its enemies are within 5 levels of your current level. When no dungeon run is within 5 levels, the newest one within 10 (`LOWER_GAP`) comes before any outdoor run, because outdoor enemies hit about as hard as dungeon enemies 10 levels lower and outdoor pulls have no bosses.

Outdoor pulls in one zone with no gap over an hour form a run under the same rule, used only when no dungeon run near your level is in the save file or kept on disk and none in the save file is within 10 levels: outdoor enemies hit for less than half as much as dungeon enemies of their level, and the model has no survival or consumable values against them. To the run it builds from, the refresh adds the pulls of the other kept near-level exports of the same kind (dungeon or outdoor) fought at the same character level (`*_pooled.json` in `inputs/auto/`), so each profile by attacker count is measured over all of them. The tables name the newest run's zone, and the per-zone calibrations are that zone's. Pulls fought at another level are not pooled, because the rotation comparison replays a pull with the character of its level. A near run with fewer than 15 measured pulls after pooling is passed over while another near run has more.

Each refresh also rewrites the upgrade plan, `inputs\gear-plan.md`, from the same export with `gear_plan.py --harder 5 1.5` and the list `config\candidates\levels_48_60.yaml`. The plan is a report to read: the addon doesn't load it. The step takes about a minute, and a failure leaves the last plan and holds back nothing else.

```powershell
.venv\Scripts\python pipeline\fpl_refresh.py --watch
```

`--watch` keeps running and refreshes after each save of the SavedVariables, checking every `--interval` seconds (default 15). `--no-deploy` builds the tables without installing them, `--fast` skips the rotation search's second pass, `--no-cache` runs every step instead of reusing stored outputs (below), and `--sv` names another SavedVariables file. `tools\install-refresh-task.ps1` registers the hands-off service below, which runs `--watch`, as a scheduled task at logon, and `-Remove` deletes it. Both first end the running service, and both refuse while a build or an update runs.

`tools\deploy.ps1` copies the addon into the game. `-Destination` is the installed addon folder (default: the `_forever_` AddOns folder under Program Files (x86)), and `-ScoreData`, `-RotationData` and `-AdviceData` name the generated tables to install instead of `inputs\ItemScoreData.lua`, `inputs\RotationData.lua` and `inputs\AdviceData.lua`. A table that doesn't exist yet is skipped; the addon then runs on what it ships with.

A refresh copies the save to `inputs\auto\save-copy\` when it starts and builds every table from that copy, so a save the game writes during the build (one every few minutes while playing; a build takes about 10) does not stop it. The tables install when the build ends, and the watcher then builds again from the newer save. The copy stays after the build: the exports name it as their save, so a script run by hand on a kept export reads the save that export came from.

The refresh also keeps every snapshot it reads in `inputs\auto\save-copy\snapshot-archive.json.xz` (`pipeline/snapshot_archive.py`; about 70 KB for 200 snapshots). The addon keeps only its newest snapshots, and any script that reads a save with the archive beside it (`fpl_sv.load_sv`) gets the older ones from the archive, whole even where the addon had slimmed them.

The performance report runs beside the gear scores, and the upgrade plan beside the rotation, as separate processes: neither reads the other's output. With two free cores a build takes the time of the export, gear scores, rotation and advice steps: on a 4-core test machine with the 16 December save, 15.5 minutes against 22 one after another.

Steps whose inputs are unchanged are reused (`pipeline\step_cache.py`). The export, performance report, gear scores, rotation and upgrade plan run through `step_trace.py`, which records every file the script reads (its Python modules included), every folder it lists, every path it only checks and every file it writes. After a successful run the written files are kept in `inputs\auto\step-cache\`. The next run of the same script with the same arguments checks each recorded input; when all match, the kept files are written back and the log says `reused: nothing it reads changed`. A new save, log, export, calibration file or changed module runs the step again. Kept outputs are the files the script wrote, so the tables are byte-identical to a fresh run. A script that starts a process or opens a network connection is not kept. The newest 6 entries per script are kept. On the same test machine a build with nothing changed took 1.3 minutes (the calibrations), and one after a change to `rotation_report.py` alone 8.5 minutes: the export, gear scores and upgrade plan were reused, the rotation and performance report (which imports it) ran.

While no save waits to be built, the watcher also writes the report of each finished dungeon run (`after_run.py`
above) to `inputs\auto\after-run.md`.

After three failed refresh attempts the watcher waits for a new save. To retry the same save after correcting an error, restart the watcher. It remembers successful refreshes and saves without usable runs across restarts.

## Kept copies of the recorded histories (`history_recover.py`)

The recorded histories (`history_files.py` lists them with their format numbers) can hold sessions whose combat logs no longer exist. An update changes none of them. A script never replaces a history that newer code wrote or that it can't read at the moment; it stops instead. Before a script replaces a history with one that lacks some of its entries or has another format, or replaces a damaged one, it saves the old file in `inputs\auto\history-kept`, and `inputs\auto\last-refresh.md` says so. These copies are never changed or deleted. A new format gets a new file name, so a version that the PC returns to goes on with its own file.

Nothing takes entries back from the copies by itself. `history_recover.py` does it when you run it in the checkout, for
[paired builds](../paired-builds.md) on the PC you play on:

```powershell
.venv\Scripts\python pipeline\history_recover.py
.venv\Scripts\python pipeline\history_recover.py --add COPY
```

The first call lists the entries each copy can add. In the second call, replace `COPY` with a name from that list.
Recovery saves the current file first and keeps its entries when two values disagree. It lists entries the
readers cannot use and leaves them in the copy. It refuses a changed copy, another character or format, or a
running local build. When a paired builder is still working, the
player requests a new build after recovery and ignores any reply based on the earlier history. The player
keeps its own copy before accepting a shorter history. Each PC records its latest copy of each history in
`inputs\auto\history-notices` before replacement. Its refresh report reads those notices again after a
restart or a failed installation. The builder and player keep separate copies. A returned history that
matches the player's file needs no replacement. If a returned history has an unsupported format or the
player already has a newer format, the player reports the skipped file and still installs the tables.

A damaged snapshot or text archive (`snapshot-archive.json.xz` and `text-archive.json.xz` in `inputs\auto\save-copy`) stops the refresh, because a new one would hold only what the save still has. Rename the damaged file; the next refresh begins a new archive from the save, and `--add` puts the entries of a kept copy back when there is one.

## The PC service (`fpl_service.py`)

The task runs `pipeline\fpl_service.py`. It keeps `fpl_refresh.py --watch` running and starts it again if it stops; a watcher that stops within a minute of its start waits 1, 2, 4 and up to 30 minutes before the next start.

Every minute the service fetches the checkout's upstream branch, which is `release` on both PCs. Merging to master installs nothing. To release a commit whose `gate` passed on master, run `git push origin <commit>:release`; the push is refused unless it moves `release` forward. To undo a release, merge a revert and release that, because the service never moves the checkout back to an older commit. When the branch has new commits that fast-forward the checkout, the tracked files have no local changes, and every check named in `.github\required-checks.txt`, in the installed commit or the new one, has finished with success on GitHub with no other check failed (read from the GitHub API, first without a login and, when the repository is private, with `FPL_GITHUB_TOKEN` or the credential git uses for github.com, and with the certificate checked by the operating system's verifier through `truststore`, which on Windows fetches a trusted root the PC has not installed yet; while a check is missing, runs, fails or can't be read the service waits and says why in `service.log`), it takes them, installs `requirements.lock` with `--require-hashes` if it or either range file changed, and runs the new commit's `pipeline\install_tests.py`. GitHub has already run the whole suite, so these few tests cover only what differs between PCs: the Python environment, PowerShell and `deploy.ps1`, a score build from this PC's own save and the addon's load with its tables. If the install or a test fails it moves the checkout back, removes the packages the install added and installs the checkout's own `requirements.lock` again with `--require-hashes`. When the tests failed it doesn't try that commit again; the next new commit is tried. When the fast-forward or the install failed, or the test run hit its time limit, the cause may be outside the commit, so it tries the same commit again 5 minutes later, up to 3 times in all, before it waits for a newer one. It then compares the installed addon with the checkout's files and runs `tools\deploy.ps1` when one differs; a deploy that fails is tried again at each check and written to `service.log` once until its message changes. The fetch runs before the service takes the checkout lock, so it never delays a build. When the update changed the table code (`pipeline\`, `model\` or `config\`, or the requirements) it restarts the watcher on the new code; the watcher's saved state names the code it built the tables with, so a new table revision rebuilds them from the current save. [Paired builds](../paired-builds.md) can run just the reports when only report scripts changed. Other updates (the addon, docs, tests, tools) leave the watcher and its tables alone. All of this also happens while the game runs: the client reads the addon's files, its `.toc` and any new file included, at each `/reload`, so the next `/reload` loads the update. A running build is never stopped for an update. An update outside the table code goes in beside it. One that changes the table code waits: the service writes `inputs\auto\update-waiting` (ignored after 10 minutes, so a stopped service can't block builds), the watcher starts no new build while it is there, and the update goes in within 30 s of the build's end; the watcher then rebuilds on the new code. The task's process only supervises: it runs the service as a child process (`fpl_service.py --child`) and starts it again at once when an update changed the service's own code (`SERVICE_CODE`: `fpl_service.py`, `build_revision.py`, `child_process.py`, `checkout_lock.py`, `table_install.py`, `game_paths.py`, `generated.py`, `service_health.py`, `_paths.py`), or after a minute when it stopped for another reason. The child ends any service and watcher an earlier supervisor left running (`service.pid`, `watcher.pid`), so stopping and starting the task needs no clean-up. A `deploy.ps1` that reports success while the installed addon still differs counts as a failed deploy. Renames of generated files are tried again for up to 3 s when Windows refuses them with an access or sharing error (`generated.replace`), which covers a table rollback while a virus scanner or the game has the file open.

`--no-update` keeps the watcher running and leaves the code and the installed addon alone. `--stop` ends the running service and its watcher, and does nothing while a build or an update runs. Events go to `inputs\auto\service.log`, the watcher's own output to `inputs\auto\watcher.log`, and the latest update attempt, with the tail of any failed test run, to `inputs\auto\last-update.md`. A fetch that needs a password fails instead of waiting for one, so git must have stored credentials for the remote.

The game is told how the PC is doing through `ServiceHealthData.lua` (`FPLServiceHealth`, `pipeline/service_health.py`), which `deploy.ps1` lists in the installed `.toc` and the client reads at each `/reload`. The service records each kept or rejected update, each deploy, a checkout blocked for an hour by something that won't pass by itself (local changes, a failing fetch), and every 10 minutes a heartbeat with the time of a save the tables still haven't been built from after an hour. The watcher records each build that installs tables and each save whose retries ran out. When any of these is a failure, or the heartbeat at login is more than 30 minutes old, the minimap button turns red and its tooltip and `/fpl status` say what failed and when. Nothing prints in chat, and the addon keeps using the tables it has.

## Pausing the builds (`pause_builds.py`)

`tools\pause_builds.py` stops everything the service does on this PC until you start it again: the watcher, a build that
runs now, new tables and updates. No Python of the service stays in memory, and a restart of the PC doesn't end the pause.
The installed addon and tables stay as they are.

```powershell
.venv\Scripts\python tools\pause_builds.py            # a window that says whether the builds are on, and offers to change it
.venv\Scripts\python tools\pause_builds.py --pause
.venv\Scripts\python tools\pause_builds.py --resume
```

The pause is the file `inputs\auto\paused`. The service looks for it every 30 s, between updates, so an update that is being
installed finishes first, and so does a copy of tables into the game or of the save into the archive. At logon the task
starts, sees the file and ends. A build that was stopped starts again after
`--resume` and reuses the steps it had finished.

The addon keeps your newest 30 character snapshots in its save, and the PC archives them during a refresh. On the PC you play
on, don't leave the builds paused through more than about 20 changes of gear, talents or level, or the oldest are lost.

Each PC has its own pause. While the builder of [paired builds](../paired-builds.md) is paused, the other PC keeps the tables
it has and its game reports an hour later that they are older than the save. To build on that PC meanwhile, run
`tools\pair_build.py local` there.

## Restoring a working addon (`restore_addon.py`)

Before each update that changes the addon or how its tables are built, the service copies the installed addon with its
tables to `inputs\auto\kept-addons`, under the name of the commit they came from. It keeps the newest five. When an update
or its advice misbehaves, run this in the checkout and type `/reload`:

```powershell
.venv\Scripts\python tools\restore_addon.py
```

It puts back the newest copy that differs from what is installed. Running it again goes one copy further back. `--list` shows the copies and `--copy NAME` picks one. The file
`inputs\auto\addon-hold` then keeps the service and new builds from changing the installed addon. Saves and histories stay
as they are, and builds go on. After the fix is released, `--resume` installs the current addon and tables and ends the hold.

## Running the reports

Commands for the reports named above, with what to read in each.

### Post-dungeon performance

The background refresh writes `inputs/auto/<dungeon>_<date>_<time>_performance.md` for the newest run it can export. Its filename is in `inputs/auto/last-refresh.md`. The report still runs when the gear model cannot score the dungeon or the rotation search cannot find one priority for every pull.

To review a single dungeon export separately, run the following from the repository root with your export path.

```powershell
.\.venv\Scripts\python.exe pipeline\performance_report.py --inputs inputs\auto\Blackfathom_Deeps_20261211_1609_snap79.json
```

Open `inputs/dungeon-performance.md` or choose a path with `--out`. The report accepts the rotation comparison's `--sv`, `--logs` and `--reference-inputs` options. Supply a reference for the same pulls at the recorded level when projecting a different level.

In **Mana for the next pull**, compare threat and mana saved by keeping at least the replay's ending mana. Both searches preserve modeled damage prevention. The cast review shows the sequence to use when saving mana changes the recommendation.

**Single-target seal decisions** compares Fury, Crusader and Wisdom by starting mana and time remaining. Expand the tables for threat, ending mana and damage. The rotation panel uses the PC table when it can read one enemy's falling health, your mana and tanking status. It keeps the ordinary priority when those readings are unavailable. Run the rotation export with `--addon-data` or let the background refresh generate the table.

To compare talent changes near your build, run [`talent_path.py --nearby`](talents.md#talent-order-to-60-talent_pathpy).

```powershell
.\.venv\Scripts\python.exe pipeline\talent_path.py --inputs inputs\auto\Blackfathom_Deeps_20261211_1609_snap79.json --nearby 2 --report inputs\talents.md
```

Open `inputs/talents.md` for threat and defense picks. The report separates your saved point budget from hypothetical Legacy allocations. Use `--legacy-points 0` to compare only the points recorded on your character.

The first table uses combat log damage, mana readings and casts. The addon records changes in your current target's threat readings. The tanking fraction counts usable readings, so it cannot tell you how long you held threat across the pack.

The Effects section lists debuffs on you and effects other players or pets placed on enemies you fought. Expand a pull to see casters, targets, spell IDs, known ranks, timing, stack changes and overlapping hits. The summary counts effect records, so refreshing an effect does not add a second record. The native log labels some beneficial spells as debuffs. Missing events can leave the start or end uncertain. See [pull records](capture.md#pull-record-schema-1) for the exported fields.

The second table compares two simulations on the selected snapshot. The event comparison can spend more mana than the recorded casts. Check ending mana and the cast changes before trying a sequence. An asterisk marks a replay that conflicts with the modeled global cooldown. These comparisons are excluded from the total threat change. The cast review explains missing comparisons and the report lists excluded export records.

### Rotation comparison

When the export records a 1.15 haste multiplier at pull start, replay and search use a 1.304 s global cooldown after Consecration, Holy Shield, Seal of Fury, Seal of the Crusader, Righteous Fury and Blessing of Kings. The model assumes that haste lasts for the pull and applies it to any remaining global cooldown from a cast just before combat. Holy Strike keeps its 1.5 s global cooldown. Individual spell cooldowns and the saved cast time of Hammer of Wrath stay unchanged. See the [timing measurements](../archive/validation/2026-12-08-to-11.md#warchiefs-blessing-and-the-global-cooldown-2026-12-11) for the sample sizes and mana limitations.

Run this from the repository root to compare the current gear and talents with the casts recorded in Zul'Farrak. The single-instance exports must cover the same combat window. Use the combat-level export as both character and reference to analyze the original build.

```powershell
.\.venv\Scripts\python.exe pipeline\fpl_export.py --snapshot 2 --since 2026-12-09T02:04 --until 2026-12-09T02:30 --instance "Zul'Farrak" --no-diff --out inputs\fpl_inputs_zulfarrak_2026-12-09.json
.\.venv\Scripts\python.exe pipeline\fpl_export.py --snapshot 13 --since 2026-12-09T02:04 --until 2026-12-09T02:30 --instance "Zul'Farrak" --no-diff --out inputs\fpl_rotation_level48_zulfarrak.json
.\.venv\Scripts\python.exe pipeline\rotation_report.py --inputs inputs\fpl_rotation_level48_zulfarrak.json --reference-inputs inputs\fpl_inputs_zulfarrak_2026-12-09.json --refine --report inputs\rotation-comparison.md --json inputs\rotation-comparison.json
```

The addon has since slimmed snapshot #2, so the first command now stops. The reference export made before that still works: `rotation_report.py` checks a reference export against its saved snapshot, and accepts a slimmed one when the addon's text archive gives back every equipped item tooltip.

The [rotation report](reports.md#recorded-pulls-against-other-priorities-rotation_reportpy) runs eight
paired event trials per order and sixteen with `--refine`. It compares the recorded sequence, the shared order,
an order fitted to each pull, a shared order preserving ending mana, and a held-out comparison. It keeps
utility casts and their costs. The rule checks survival before threat and damage. These comparisons use
the recorded encounters. The addon uses cumulative orders.

### Rotation from game formulas

`pipeline/rotation_theory.py` finds the best priority for a fight you describe instead of one you recorded: enemy level, number of enemies, pull length and starting mana. It takes the character, spellbook and talents from an export, and each ability's damage from game formulas in [`model/ability_formulas.py`](../../model/ability_formulas.py): the rank's tooltip less its spell power coefficient times the spell power it was read at, plus the coefficient times your spell power, 43% of weapon damage for Holy Strike (the weapon's own damage plus attack power over a 2.4 s swing, whatever the weapon's speed), a Classic hit table from the level difference, armor on white swings, crits, and a multiplying Righteous Fury (x1.8, then x1.9 on Holy). It also tries each lower Consecration rank in place of the highest one, with no downrank penalty.

```powershell
.\.venv\Scripts\python.exe pipeline\rotation_theory.py --inputs inputs\auto\Wailing_Caverns_20261209_2031_snap41.json --mob-level 20 --mobs 1 2 3 5 --report inputs\rotation-theory.md
.\.venv\Scripts\python.exe pipeline\rotation_theory.py --check inputs\auto\Wailing_Caverns_20261209_2031_snap41.json inputs\auto\Zul_Farrak_20261209_0204_snap41.json
```

`--length` and `--start-mana` set the pull (default: the export's median pull), `--mob-armor` the armor (default: the export's, or an estimate from the mob level), `--recorded` uses the sheet with its buffs, and `--set SP=120 AP=500 MOB_RAW_HIT=500` changes character and enemy values (a different AP moves the weapon's damage). `--check` compares the formula values with each export's log values and runs the search with both. `rotation_report.py --formulas` uses the same formula values for the recorded pulls. `build_item_scores.py --formulas` scores gear with them, for each encounter's enemy level.

The event comparison reports cast times for the first trial and average outcomes over sixteen trials.
`--min-prevention 0.9` requires 90% of the best reduction in incoming damage compared with an idle rotation.
`--boss` includes Crusader opener trials on one boss. `--shieldsworn` adds the talent when the character
can learn it. Recorded enemies can supply direct spells to block. A described fight supplies only swings.

`pipeline/talent_path.py --inputs <export>` orders the talent points from the saved build to level 60 with the same simulator: one point per level, each build valued against today's in Stamina equivalents, and the order chosen by the sum over the levels. `--drop "Pursuit of Justice"` adds the order with that talent's points freed, to show what keeping it costs. `pipeline/consumables.py --inputs <export>` values the consumables in [`config/consumables.yaml`](../../config/consumables.yaml) with the stat model and ranks them by value per gold per hour, at the prices of your last Auctionator scan. [PC tools](talents.md#talent-order-to-60-talent_pathpy) has the options of both. `pipeline/advice_data.py` writes the order and the consumables by group as `AdviceData.lua` for the addon ([Rotation in game](../user-guide.md#rotation-in-game)).

Two values no tooltip shows come from the logs: Retribution Aura gains 0.056 per spell power (its tooltip shows none), and Judgement crits 6.6 points below the sheet's crit. Judgement of the Crusader adds 42.9% of its value to a Holy Strike and each other ability's spell power coefficient times its value; the measurements are in [parser validation](../archive/validation/2026-12-08-to-11.md#open-model-values-measured-from-the-logs-2026-12-11).

Enemies dodge and parry about half as often as in Classic: 0.51 and 0.64 of the Classic chance, measured on 1,976 attacks against enemies 1–9 levels below you. `pipeline/level_gap_outcomes.py <logs>` tabulates dodge, parry, miss, glancing and crit by level gap. It takes your level from the addon's pull records and the enemy's from the advanced log block.

### Whole pulls, simulated

`model/pull_sim.py` plays a pull event by event: every enemy swing, your swings and casts, Consecration ticks, Holy Shield charges, Redoubt, Reckoning, Light's Fury absorbs and mana, each rolled from the hit tables, with threat kept per enemy. `pipeline/pull_sim_report.py` runs it from an export in three ways:

```powershell
.\.venv\Scripts\python.exe pipeline\pull_sim_report.py --inputs inputs\fpl_inputs_zulfarrak_2026-12-09.json --validate --report inputs\pull-sim-validation.md
.\.venv\Scripts\python.exe pipeline\pull_sim_report.py --inputs inputs\fpl_inputs_zulfarrak_2026-12-09.json --advise --report inputs\pull-sim-advice.md
.\.venv\Scripts\python.exe pipeline\pull_sim_report.py --inputs inputs\fpl_inputs_zulfarrak_2026-12-09.json --mob-level 50 --mobs 1 3 5
```

`--validate` replays each recorded pull with your casts and compares it with the log: on the 17 Zul'Farrak pulls of 9 December the simulated threat is 1.4% above the log's in total and 4.0% off for a typical pull, and melee damage taken 3.0% below and 11.2% off. `--advise` plays the same pulls with every priority order and picks one per encounter group. With neither flag it ranks the orders on pulls you describe, at any character level. [Pull simulator](../model/pull-simulator.md) has the rules, the accuracy and the limits. The background refresh still builds the in-game orders with `rotation_report.py`.

### Running the background refresh

`pipeline\fpl_refresh.py` rebuilds the gear scores, the rotation orders and the advice table (talent order and
consumables) from the latest save and copies the three tables (`ItemScoreData.lua`, `RotationData.lua`,
`AdviceData.lua`) into the installed addon, so `/reload` in game loads them. It takes
the latest snapshot (current gear, talents and level) and the most recent dungeon run with combat logging, and falls
back to an older run when the score builder can't use one (a dungeon far below your level gives "attack table
overflow"). The export and the score builder mark such a run by exiting with status 3
(`model/run_rejected.py`); any other failure stops the refresh. It installs nothing when the gear scores can't be built or when the tables are unchanged, and a failed
rotation or advice step leaves that table as it was; each run's steps are in `inputs\auto\last-refresh.md`. It
doesn't install the addon's own code: run `deploy.ps1` for that, once after an addon update that adds a table.

```powershell
.\.venv\Scripts\python.exe pipeline\fpl_refresh.py            # once
.\.venv\Scripts\python.exe pipeline\fpl_refresh.py --watch    # after every save (/reload or logout)
.\tools\install-refresh-task.ps1                               # service at every Windows logon, hidden
.\tools\install-refresh-task.ps1 -Remove
```

Running the installer again replaces the task and restarts it on this checkout's code. `-NoUpdate` makes a service that
installs no new commits.

The game writes the save file only on `/reload` or logout, so a refresh follows those, and its result shows on the
next `/reload`. The service runs the scripts of this checkout.

The simulator trials of the score build and the rotation comparison (`live_encounters.measure`) run on a pool of worker processes (`pipeline/sim_pool.py`), one fewer than the CPUs and at most 8. Set `FPL_SIM_WORKERS` to change the number; `FPL_SIM_WORKERS=1` runs them in the build's own process. The results are the same for any number of workers.

Each step of a build is stopped after 15 minutes. On a PC that needs longer, set a number of whole minutes in the untracked `config/local.yaml`, for example `compute: {step_minutes: 60}`, and restart the watcher. Without the setting the limit stays at 15 minutes.
