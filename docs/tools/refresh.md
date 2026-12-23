# Refresh, service and running the reports

The background refresh, the hands-off service and the commands that run each report by hand. The [PC tools index](../pc-tools.md) lists every page.

## Background refresh (`fpl_refresh.py`)

Writes `inputs/auto/<dungeon>_<date>_<time>_performance.md` for the newest successful export. Both addon tables use the latest snapshot and the most recent run that supports gear scores and rotation orders. If the run was recorded at a different level and no reference for those pulls at that level is available, the refresh tries older runs for both tables. If none qualify, it keeps both previous tables. Installed changes appear after the next `/reload`.

After the rotation table, the same export builds the advice table (talent order and consumables), `AdviceData.lua`. The talent order is kept in `inputs\auto\talent-plan.json` and searched again only when `advice_data.py`'s rules say so, so most refreshes spend a few seconds on it. A failed advice step leaves the installed advice table as it is and doesn't hold back the gear scores and rotation orders. An installed addon whose manifest doesn't list `AdviceData.lua` gets the other two tables, and the refresh log says to run `tools\deploy.ps1`.

The tables, the advice and the upgrade plan are for enemies near your level. A run whose median attacker is more than 5 levels below you is passed over for all of them, and the refresh uses the most recent run within 5 levels; the log names each run passed over. After six such runs, or with no nearer run, it uses the newest one and the log says so. The passed-over run still gets its performance report. The addon keeps the last 300 pulls (`/fpl keep`), so a run leaves the save file as later pulls arrive. When no near run is left there, the refresh uses the newest export of one that it kept in `inputs/auto/` at your level, with the worn gear of that export's snapshot, and the log names the file. A kept export from a lower level qualifies while its enemies are within 5 levels of your current level.

Outdoor pulls in one zone with no gap over an hour form a run under the same rule, used only when no dungeon run near your level is in the save file or kept on disk: outdoor enemies hit for less than half as much as dungeon enemies of their level, and the model has no survival or consumable values against them. To the run it builds from, the refresh adds the pulls of the other kept near-level exports of the same kind (dungeon or outdoor) fought at the same character level (`*_pooled.json` in `inputs/auto/`), so each profile by attacker count is measured over all of them. The tables name the newest run's zone, and the per-zone calibrations are that zone's. Pulls fought at another level are not pooled, because the rotation comparison replays a pull with the character of its level. A near run with fewer than 15 measured pulls after pooling is passed over while another near run has more.

Each refresh also rewrites the upgrade plan, `inputs\gear-plan.md`, from the same export with `gear_plan.py --harder 5 1.5` and the list `config\candidates\levels_48_60.yaml`. The plan is a report to read: the addon doesn't load it. The step takes about a minute, and a failure leaves the last plan and holds back nothing else.

```powershell
.venv\Scripts\python pipeline\fpl_refresh.py --watch
```

`--watch` keeps running and refreshes after each save of the SavedVariables, checking every `--interval` seconds (default 15). `--no-deploy` builds the tables without installing them, `--fast` skips the rotation search's second pass, `--check` only says whether the settings can be used, `--no-cache` runs every step instead of reusing stored outputs (below), and `--sv` names another SavedVariables file. `tools\install-refresh-task.ps1` registers the hands-off service below, which runs `--watch`, as a scheduled task at logon, and `-Remove` deletes it.

`tools\deploy.ps1` copies the addon into the game. `-Destination` is the installed addon folder (default: the `_forever_` AddOns folder under Program Files (x86)), and `-ScoreData`, `-RotationData` and `-AdviceData` name the generated tables to install instead of `inputs\ItemScoreData.lua`, `inputs\RotationData.lua` and `inputs\AdviceData.lua`. A table that doesn't exist yet is skipped; the addon then runs on what it ships with.

A refresh copies the save to `inputs\auto\save-copy\` when it starts and builds every table from that copy, so a save the game writes during the build (one every few minutes while playing; a build takes about 10) does not stop it. The tables install when the build ends, and the watcher then builds again from the newer save. The copy stays after the build: the exports name it as their save, so a script run by hand on a kept export reads the save that export came from.

The refresh also keeps every snapshot it reads in `inputs\auto\save-copy\snapshot-archive.json.xz` (`pipeline/snapshot_archive.py`; about 70 KB for 200 snapshots). The addon keeps only its newest snapshots, and any script that reads a save with the archive beside it (`fpl_sv.load_sv`) gets the older ones from the archive, whole even where the addon had slimmed them.

The performance report runs beside the gear scores, and the upgrade plan beside the rotation, as separate processes: neither reads the other's output. With two free cores a build takes the time of the export, gear scores, rotation and advice steps: on a 4-core test machine with the 16 December save, 15.5 minutes against 22 one after another.

Steps whose inputs are unchanged are reused (`pipeline\step_cache.py`). The export, performance report, gear scores, rotation and upgrade plan run through `step_trace.py`, which records every file the script reads (its Python modules included), every folder it lists, every path it only checks and every file it writes. After a successful run the written files are kept in `inputs\auto\step-cache\`. The next run of the same script with the same arguments checks each recorded input; when all match, the kept files are written back and the log says `reused: nothing it reads changed`. A new save, log, export, calibration file or changed module runs the step again. Kept outputs are the files the script wrote, so the tables are byte-identical to a fresh run. A script that starts a process or opens a network connection is not kept. The newest 6 entries per script are kept. On the same test machine a build with nothing changed took 1.3 minutes (the calibrations), and one after a change to `rotation_report.py` alone 8.5 minutes: the export, gear scores and upgrade plan were reused, the rotation and performance report (which imports it) ran.

While no save waits to be built, the watcher also writes the report of each finished dungeon run (`after_run.py`
above) to `inputs\auto\after-run.md`.

After three failed refresh attempts the watcher waits for a new save. To retry the same save after correcting an error, restart the watcher. It remembers successful refreshes and saves without usable runs across restarts.

## Installed versions (`version_service.py`)

The scheduled task from `tools\install-refresh-task.ps1` runs the PC service hidden from Windows logon, at below normal priority. The service runs from an installed version of the code and not from this checkout. Everything replaceable is in `%USERPROFILE%\CharacterExport-files\service`:

| Path | Content |
|---|---|
| `versions\0007-1a2b3c4d5e6f\code` | a clone at one commit; `.data-home` in it names the folder with `inputs\` and `config\local.yaml` |
| `versions\0007-1a2b3c4d5e6f\marks` | one small file for each thing that happened to the version: `ready`, `start-1` to `start-3`, `confirmed`, `proven`, `rejected`, `resting`, `removed` |
| `env\<key>-1` | a Python environment, shared by the versions with the same `requirements.lock` and Python |
| `launcher\<hash>\pipeline\service_launcher.py` | the script the task runs |
| `repo.git`, `settings.json` | the service's own copy of the repository; the data folder, repository and branch |
| `next` | the settings and the record that the installer puts in place when it starts a new service |

The recordings, histories, tables and logs stay in the checkout's `inputs\`.

Every minute the running version fetches the branch. A new commit waits until every check named in `.github\required-checks.txt`, in the installed commit or the new one, has finished with success on GitHub and no other check failed. The service then clones the commit into a new version folder, finds or makes its environment and runs the installation tests that the new commit's `install_tests.py` chooses for the changed files. The tests get copies of the few recordings they read. The watcher and the game's tables are not touched meanwhile. When the tests fail, the version is marked `rejected` and its commit is not tried again. When something else fails (the network, a locked file, a test run that ended without a result or was stopped after 15 minutes), the service tries again with a new folder after 5 minutes and, after every third failure, after 4 hours. An installation that was cut short leaves a folder without a `ready` mark, which nothing uses.

An environment is never changed after its last installation step. Its folder name comes from `requirements.lock`, the full Python version and the platform. One that is unfinished, made for another Python or damaged (a file differs from the hash that pip recorded for it) is left alone and another folder is filled. When git finds a damaged file in `repo.git`, or a lock file that an ended git command left there, the service deletes that folder and fetches the branch again.

When a version is ready, the service asks the watcher to start no new build (`inputs\auto\update-waiting`), waits for the running one to end, stops the watcher and exits. The launcher starts the newest version. That version takes `inputs\auto\service.lock` and tries `inputs\auto\watcher.lock`, which a service and a watcher hold until they end. It ends a process that still holds one, and doesn't start when the lock stays held, because only a free lock shows that the process is gone. The processes that a service or a watcher starts end with it (a Windows job object). The version then checks that its files equal its commit, and runs `fpl_refresh.py --check`, which reads the settings and writes nothing. It then starts the watcher it will use, which can't publish yet and so builds nothing, and waits until that has completed three passes of its loop (`inputs\auto\watcher-pulse`), which takes 30 to 75 s. Only then does the version get its `confirmed` mark and, while no build runs, write its name to `inputs\auto\publisher`. Tables, the addon, histories and paired files are written only by the version named there, so a version that was rejected or not confirmed changes nothing, and a build left over from another version stops before it writes. When its watcher has run for 10 minutes while the version published, the version gets its `proven` mark, the game's status says that the update is installed, and the checkout may advance to its commit. While a version is named there, a table build started by hand in this checkout stops with a message instead of writing beside the service. Run the script from the named version's `code` folder, or let the service do it. Scripts that write a report to a path you give, and builds in another folder with its own `inputs\`, work as before.

The right to publish is checked again for each file at the moment it is replaced or deleted, under a lock that every change of the owner also takes (`inputs\auto\publish.lock`, `pipeline\ownership.py`; `deploy.ps1` takes the same lock). A build, report or addon copy that began before a handover therefore writes nothing after it. The lock is held for the change of one file, or of one group of files that belong together. A process that holds it and hangs is ended by the service that takes over.

A version that fails three starts before it is confirmed gives way to the previous confirmed version and gets one more try every 4 hours. A confirmed version that is not proven yet rests for 4 hours when its watcher stops with an error once, a proven one when that happens three times in a row, each within 10 minutes of the watcher's start. So does a confirmed version whose service fails three times in a row. A watcher that finishes no pass of its loop for 10 minutes, while no build runs, is stopped and counts as failed. The previous version then runs and puts its own addon back. When no other version may run, the service goes on starting its watcher instead, because the fault probably lies outside the versions. When every confirmed version rests because its service fails, the launcher writes `inputs\auto\service-problem.md` and starts them again in turn, the one that has rested longest first ([When no version runs](#when-no-version-runs)). It starts nothing else. The previous version passes the same trial before it publishes again. A start that gives no sign for 10 minutes is ended. The service keeps the code of the running version, of the newest earlier proven version and of newer ones that may still start.

An installation writes outside `inputs\` only where its record says (`inputs\auto\installation.json`, written by the installer; `pipeline\destinations.py`). The record names the addon folder, the service folder and, for a trial, the folder that everything must lie in. Each process checks the path it resolved itself just before it writes: the service before `deploy.ps1`, the watcher at its start and before it installs tables, the after-run report, the health table and the paired exchange. `deploy.ps1` checks its destination again. A version without a readable record, a path that differs from the record or leaves a trial's folder, and a path in the game or paired folder of the PC's real installation (the one in `%USERPROFILE%\CharacterExport-files\service`) reached from another data folder are refused. The record also holds the `paths` section of `config\local.yaml`, and the installation, the checkout's scripts included, uses that one. After moving the game to another folder in `config\local.yaml`, run the installer again: until a version has been set up with the new paths, the installation goes on with the old ones.

The PC belongs either to the installed versions or to the checkout's own service. Only the installer returns it to the checkout (`-Rollback`, `-Remove` or a move that failed): it writes a new number into `inputs\auto\versions-stopped`, once before and once after it changes the task. While that file exists, no version starts or publishes. The launcher that the task starts takes the PC back by deleting `inputs\auto\publisher` and `versions-stopped`, but only while the file says what it said when that launcher began. A launcher left over from before a `-Rollback` therefore can't take the PC. Both sides hold `publish.lock` for this. The checkout's service ends when a version owns the PC.

The installer changes nothing while the present service or its watcher can't be ended, or when Windows doesn't say whether the task exists or a process runs. The new settings and the new record wait in `next` in the service folder and take effect just before the new service starts; when it doesn't come up, the old ones return with the earlier task. When a command of the task scheduler is refused, the installer puts the earlier task back and starts it, with three attempts, or starts whichever task is registered; it says so when no service runs. When the first installation on a PC fails, a task that was registered stays and goes on trying, and without one the new settings are removed again. A move and a `-Rollback` both require that the checkout's commit passed its GitHub checks, `-Rollback` also that the checkout has no local changes and that its service loads. Windows drops the start of a task while the program that it stopped is still ending, so the installer starts the task again until Windows lists it as running. A launcher starts nothing before the one before it has ended.

### When no version runs

The addon and the tables stay in the game as they are and no longer refresh. The minimap button turns red at the next login or `/reload` once the last heartbeat is more than 30 minutes old, and `inputs\auto\service-problem.md` says what the last start printed and what to do. The launcher goes on trying, also when it can't read a file that it needs, so a fault that passes needs no repair, and a version that starts deletes the file. When there is no `service-problem.md`, `launcher.log` in the service folder names the file. Windows does not start the launcher again before the next logon when it was ended from outside. To repair it by hand:

1. Run `tools\install-refresh-task.ps1` in the checkout. It makes a new version from the checkout's commit, with a new copy of the code and every installation test, and starts it. The addon and the tables are not touched before that version works. A damaged `settings.json` or `installation.json` is renamed to `<name>.damaged` and written again.
2. When it says that the checkout's commit can't be used, bring the checkout to a commit that passed its checks (`git pull --ff-only`) and run it again.
3. When the new version doesn't start either, run `tools\install-refresh-task.ps1 -Rollback`. The checkout's own service then runs, and `tools\install-refresh-task.ps1` moves the PC to versions again later.

The checkout's own service doesn't know which commits failed as versions. Return with `-Rollback` while the failed commit is still the newest on the branch, and it installs that commit again. It goes back only when an install or a test fails, not when the watcher stops later.

After a version is proven, the service brings this checkout to the same commit with `git merge --ff-only`, and installs its `requirements.lock` into its `.venv` when that changed. It leaves the checkout alone when tracked files have local changes, git is at work in it, it has its own commits or it is not on a branch that follows the service's branch, and says so once in `service.log`. The service doesn't depend on this checkout's code or `.venv`.

`version_service.py <service folder> --check` says whether a version could run now. Events go to `inputs\auto\service.log`, the watcher's output to `inputs\auto\watcher.log`, the latest update attempt to `inputs\auto\last-update.md`, and the launcher's choices to `launcher.log` in the service folder.

## Preparing the service folder (`version_setup.py`)

`install-refresh-task.ps1` runs `version_setup.py --home <checkout> --base <service folder>` before it changes the task. It writes the launcher and the planned settings (`next`), and makes a version from the checkout's commit with every installation test when no version may run, when the one that may fails its `--check`, or when `service-problem.md` says that none works. `--no-update` (`install-refresh-task.ps1 -NoUpdate`) makes a service that installs no new commits. It stops when the commit's required GitHub checks did not pass or GitHub gives no answer. Setup uses the checkout's local configuration to find logs for the installation tests. Automatic updates use the installed paths. Setup leaves the scheduled task alone. `--may-return` only says whether the checkout's service may run again: its commit passed, and the settings let it write into the game. When damaged settings or an unreadable installation record prevent the tests from identifying the live folders, setup saves a copy with the suffix `.damaged` before replacing the file. `--within <folder>` (`install-refresh-task.ps1 -Within`) sets up a trial, whose checkout, service folder, game folder and paired folder must all lie in that folder; the installer then also needs its own `-Name`, `-Repo` and `-ServiceDir`. The game folder of a trial is set in its checkout's `config\local.yaml`.

## Kept copies of the recorded histories (`history_recover.py`)

The recorded histories (`history_files.py` lists them with their format numbers) can hold sessions whose combat logs no longer exist. Every version and the checkout's own service use the same files, so an update, a move or a `-Rollback` changes none of them. A script never replaces a history that newer code wrote or that it can't read at the moment; it stops instead. Before a script replaces a history with one that lacks some of its entries or has another format, or replaces a damaged one, it saves the old file in `inputs\auto\history-kept`, and `inputs\auto\last-refresh.md` says so. These copies are never changed or deleted. A new format gets a new file name, so a version that the PC returns to goes on with its own file.

Nothing takes entries back from the copies by itself. `history_recover.py` does it when you run it, with the code of the version that publishes:

```powershell
$service = "$env:USERPROFILE\CharacterExport-files\service"
$version = Join-Path $service "versions\$(Get-Content C:\CharacterExport\inputs\auto\publisher)"
$python = Join-Path $service "env\$(Get-Content $version\marks\ready)\Scripts\python.exe"
& $python "$version\code\pipeline\history_recover.py"
& $python "$version\code\pipeline\history_recover.py" --add COPY
```

For [paired builds](../paired-builds.md), run these commands on the PC you play on.
If the task still runs the checkout's service, use `.venv\Scripts\python pipeline\history_recover.py` in the checkout.
The first call lists the entries each copy can add. In the second call, replace `COPY` with a name from that list.
Recovery saves the current file first and keeps its entries when two values disagree. It lists entries the
readers cannot use and leaves them in the copy. It refuses a changed copy, another character or format, a
running local build or a checkout that no longer publishes. When a paired builder is still working, the
player requests a new build after recovery and ignores any reply based on the earlier history. The player
keeps its own copy before accepting a shorter history. Each PC records its latest copy of each history in
`inputs\auto\history-notices` before replacement. Its refresh report reads those notices again after a
restart or a failed installation. The builder and player keep separate copies. A returned history that
matches the player's file needs no replacement. If a returned history has an unsupported format or the
player already has a newer format, the player reports the skipped file and still installs the tables.

A damaged snapshot or text archive (`snapshot-archive.json.xz` and `text-archive.json.xz` in `inputs\auto\save-copy`) stops the refresh, because a new one would hold only what the save still has. Rename the damaged file; the next refresh begins a new archive from the save, and `--add` puts the entries of a kept copy back when there is one.

## Service in the checkout (`fpl_service.py`)

A PC whose task was not moved to installed versions still runs this service. It updates the checkout itself.

The task runs `pipeline\fpl_service.py`. It keeps `fpl_refresh.py --watch` running and starts it again if it stops; a watcher that stops within a minute of its start waits 1, 2, 4 and up to 30 minutes before the next start.

Every minute the service fetches the checkout's upstream branch. When the branch has new commits that fast-forward the checkout, the tracked files have no local changes, and every check named in `.github\required-checks.txt`, in the installed commit or the new one, has finished with success on GitHub with no other check failed (read from the GitHub API, first without a login and, when the repository is private, with `FPL_GITHUB_TOKEN` or the credential git uses for github.com, and with the certificate checked by the operating system's verifier through `truststore`, which on Windows fetches a trusted root the PC has not installed yet; while a check is missing, runs, fails or can't be read the service waits and says why in `service.log`), it takes them, installs `requirements.lock` with `--require-hashes` if it or either range file changed, and runs the installation tests selected by `fpl_service.tests_for`. Documentation, CI and tests get deployment, load order, table format and required check tests. Addon changes run the addon mock tests. Pairing and service changes run service and exchange tests. Listed after-run scripts run the report tests. Possible score inputs, dependency changes and unknown paths keep the full local checks including a score build on the PC's recordings. If the install or a test fails it moves the checkout back, removes the packages the install added and installs the checkout's own `requirements.lock` again with `--require-hashes`. When the tests failed it doesn't try that commit again; the next new commit is tried. When the fast-forward or the install failed, or the test run hit its time limit, the cause may be outside the commit, so it tries the same commit again 5 minutes later, up to 3 times in all, before it waits for a newer one. It then compares the installed addon with the checkout's files and runs `tools\deploy.ps1` when one differs; a deploy that fails is tried again at each check and written to `service.log` once until its message changes. The fetch runs before the service takes the checkout lock, so it never delays a build. When the update changed the table code (`pipeline\`, `model\` or `config\`, or the requirements) it restarts the watcher on the new code; the watcher's saved state names the code it built the tables with, so a new table revision rebuilds them from the current save. [Paired builds](../paired-builds.md) can run just the reports when only report scripts changed. Other updates (the addon, docs, tests, tools) leave the watcher and its tables alone. All of this also happens while the game runs: the client reads the addon's files, its `.toc` and any new file included, at each `/reload`, so the next `/reload` loads the update. A running build is never stopped for an update. An update outside the table code goes in beside it. One that changes the table code waits: the service writes `inputs\auto\update-waiting` (ignored after 10 minutes, so a stopped service can't block builds), the watcher starts no new build while it is there, and the update goes in within 30 s of the build's end; the watcher then rebuilds on the new code. The task's process only supervises: it runs the service as a child process (`fpl_service.py --child`) and starts it again at once when an update changed the service's own code (`SERVICE_CODE`: `fpl_service.py`, `build_revision.py`, `child_process.py`, `checkout_lock.py`, `table_install.py`, `game_paths.py`, `generated.py`, `service_health.py`, `_paths.py`), or after a minute when it stopped for another reason. The child ends any service and watcher an earlier supervisor left running (`service.pid`, `watcher.pid`), so stopping and starting the task needs no clean-up. A `deploy.ps1` that reports success while the installed addon still differs counts as a failed deploy. Renames of generated files are tried again for up to 3 s when Windows refuses them with an access or sharing error (`generated.replace`), which covers a table rollback while a virus scanner or the game has the file open.

`--no-update` keeps the watcher running and leaves the code and the installed addon alone. Events go to `inputs\auto\service.log`, the watcher's own output to `inputs\auto\watcher.log`, and the latest update attempt, with the tail of any failed test run, to `inputs\auto\last-update.md`. A fetch that needs a password fails instead of waiting for one, so git must have stored credentials for the remote.

Every 15 minutes the service runs `tools\usage_meter.py record` without a model turn. It writes private
Claude and Codex readings to `inputs\auto\usage\readings.jsonl` and `today.json`. The PC pause file
`inputs\auto\usage\PAUSE` blocks review launches; the refresh service and the meter keep running.
See [PC usage checks](../../workflow/PC.md#installation-usage-and-reviews) for the report and the pause commands. A reading that fails is recorded with its error and the next one is tried 15 minutes later.

The game is told how the PC is doing through `ServiceHealthData.lua` (`FPLServiceHealth`, `pipeline/service_health.py`), which `deploy.ps1` lists in the installed `.toc` and the client reads at each `/reload`. The service records each kept or rejected update, each deploy, a checkout blocked for an hour by something that won't pass by itself (local changes, a failing fetch), and every 10 minutes a heartbeat with the time of a save the tables still haven't been built from after an hour. The watcher records each build that installs tables and each save whose retries ran out. When any of these is a failure, or the heartbeat at login is more than 30 minutes old, the minimap button turns red and its tooltip and `/fpl status` say what failed and when. Nothing prints in chat, and the addon keeps using the tables it has.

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
.\tools\install-refresh-task.ps1 -Rollback                     # the task from before the installed versions
.\tools\install-refresh-task.ps1 -Remove
```

On an existing task the installer changes only the action. It first makes and tests a version while the present service
goes on, then waits for a running build, stops the old service and starts the new one. When the new service is not
confirmed and running within `-WaitSeconds` (700), the previous task is put back and started. The task from before the
installed versions stays in `previous-task.xml` in the service folder. Run the installer again after a change to
`pipeline\service_launcher.py` or `version_marks.py`: the service doesn't replace its launcher.

The game writes the save file only on `/reload` or logout, so a refresh follows those, and its result shows on the
next `/reload`. The service runs its own [installed version](#installed-versions-version_servicepy) of the scripts and keeps this checkout at the same commit.

The simulator trials of the score build and the rotation comparison (`live_encounters.measure`) run on a pool of worker processes (`pipeline/sim_pool.py`), one fewer than the CPUs and at most 8. Set `FPL_SIM_WORKERS` to change the number; `FPL_SIM_WORKERS=1` runs them in the build's own process. The results are the same for any number of workers.
