# Working on Chris's PCs

Reach the PCs through Remote Control and run the commands yourself. Check which host you are on first: both PCs use the
same paths, and a command started in a laptop shell runs on the laptop. Keep logs, saves and score comparisons on the PC.

## Release and restore

Merging installs nothing. The checkout on each PC follows the `release` branch. Its service installs a new commit there
once `gate` has passed on it and the short install check passes on the PC; the game loads it at the next `/reload`.

- **Release:** `git push origin <commit>:release`, with a commit on master whose `gate` passed.
- **Undo a release:** merge a revert on master and release that. Never move `release` backwards, because the PCs then
  stop updating.
- **Put the last working addon back at once:** `.venv\Scripts\python tools\restore_addon.py` in `C:\CharacterExport`,
  then `/reload`. The service leaves the addon and tables alone until the same command with `--resume`
  ([details](../docs/tools/refresh.md#restoring-a-working-addon-restore_addonpy)).
- **Pause:** `.venv\Scripts\python tools\pause_builds.py --pause` stops the service and its builds on that PC until
  `--resume`, also after a restart ([details](../docs/tools/refresh.md#pausing-the-builds-pause_buildspy)). A paused PC
  installs no release. If Chris paused it, only he resumes it.
- **Check it:** `inputs/auto/last-update.md` names the installed version, and the line at the top of
  `inputs/auto/in-game-checks.md` says whether the game has loaded it.

## Keep tests away from live files

On 22 December 2026 a rehearsal overwrote three live tables, and a test wrote the live `ServiceHealthData.lua`. In
the rehearsal, the protection was in the new code while the old updater did the writing. So the protection must sit
outside the code, and must hold for old code that the run starts.

- Anything that installs, publishes, rolls back, starts or stops the service, or ends processes by number runs on
  GitHub's Windows machines, which hold no live files.
- Every other test on a PC runs through [protected_run.py](../tools/protected_run.py), started from the main checkout:
  `python C:/CharacterExport/tools/protected_run.py python tools/changed_parts.py --test full`, in your worktree.
  Windows then refuses writes to every existing folder, for the command and everything it starts. It doesn't stop a
  test from ending live processes. Codex's own sandbox does the same job.
- A disposable checkout, a temporary folder or a guard in the code is not enough by itself.
- After work that could have reached the live folders, compare the hash of every file in them with a list made before,
  not a chosen few. If one changed for another reason, name the process that changed it. If you can't, tell Chris.

The PC service runs its short install check through the same tool.

## Where work runs

Until Chris lifts this, simulations, log replays, score comparisons and full test suites run on the desktop or on GitHub.
The laptop is for editing, light checks and checks specific to that PC. If the desktop can't be reached, continue with
light work and tell Chris what is blocked; ask before running a heavy job on the laptop.

- Each job gets its own worktree and output folder. Check that the desktop has the intended revision and inputs.
- Read the combat logs where they are. If a study needs its own copy, delete the copy when the study ends. Don't point a
  study at a folder in `inputs/paired/build`: the service deletes those ([why](../docs/paired-builds.md#switching-pcs)).
- Jobs may overlap. Look at the CPU load first. Beside another simulation or table build, set `FPL_SIM_WORKERS=4` (a
  judgement; results don't depend on it) and run below normal priority.
- To have the desktop alone for a timing measurement, write what you are doing and when it ends (Eastern time) in
  `inputs/desktop-hold.txt`, and delete the file afterwards. Respect another thread's hold until that time. A hold
  doesn't pause the PC service.
