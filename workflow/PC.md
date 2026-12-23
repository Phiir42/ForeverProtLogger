# Working on Chris's PCs

Reach the PCs through Remote Control and run the commands yourself. Check which host you are on first: both PCs use the
same paths, and a command started in a laptop shell runs on the laptop. Keep meter readings, logs, review reports and
score comparisons on the PC.

## Desktop execution

Until Chris lifts this preference, Claude and Codex default to the desktop. Full test suites, simulations, log replays,
benchmarks, score comparisons and independent reviews run there. The laptop is for editing, light checks, monitoring
and checks specific to that PC.

- Verify that the desktop has the intended revision and inputs. The review launcher and the score comparison run from
  its main checkout; every other job gets its own worktree and output folder. Leave a comparison's stage unchanged
  until every comparison reading it ends.
- Jobs of different threads may overlap. Start without asking, unless `inputs/desktop-hold.txt` in the main checkout
  names a hold that has not ended. Look at the CPU load and free memory first. Beside another simulation or table build,
  set `FPL_SIM_WORKERS=4` (a judgement; results don't depend on it) and run below normal priority.
- Timing measurements need the desktop to themselves, and so does a migration with the update that proves it. Let the
  running jobs end, write what you are doing and the Eastern date and time it ends in `inputs/desktop-hold.txt`, and
  delete the file afterwards. A hold past its time has lapsed. Never replace another thread's hold before that. A hold
  doesn't pause the PC service or permit a write to a live installation.
- If desktop access, tools or inputs are missing, continue light work and tell Chris what is blocked. Ask before
  running a heavy job on the laptop, and never overlap two there.

## Keep tests away from live files

On 22 December 2026 a rehearsal overwrote three live tables, and a test wrote the live `ServiceHealthData.lua`. In
the rehearsal, the protection was in the new code while the old updater did the writing. So the protection must sit
outside the code, and must hold for old code that the run starts.

- Anything that installs, publishes, rolls back, starts or stops the service, or ends processes by number runs on
  GitHub's Windows machines, which hold no live files.
- Every other test on a PC runs through [protected_run.py](../tools/protected_run.py), started from the main checkout:
  `python C:/CharacterExport/tools/protected_run.py python -m unittest discover -s tests`, in your worktree. Windows
  then refuses writes to every existing folder, for the command and everything it starts. It doesn't stop a test from
  ending live processes. A Codex reviewer's sandbox does the same job, so its tests don't need the tool.
- A disposable checkout, a temporary folder or a guard in the code is not enough by itself.
- Before and after, record the hash of every file in the live folders and compare the full lists. If one changed for
  another reason, name the process that changed it. If you can't, stop and tell Chris.

The PC service runs its few installation tests through the same tool.

## Installation, usage and reviews

- Both PCs follow the `release` branch. Merging to master installs nothing; `git push origin <commit>:release` releases
  a master commit whose `gate` passed. Undo with a revert commit, never by moving `release` back.
- `inputs/auto/last-update.md` names the installed version.
- The service samples usage every 15 minutes. `python tools/usage_meter.py report`, from the main checkout, shows
  account-wide usage, whether a reviewer of each provider may start, and the last day's review launches.
- `python tools/coordinator.py status` prints the PC pause and each provider's `available` and `why`. `pause` and
  `resume` control the PC pause, which is separate from Claude's cloud project.
- The [review launcher](../REVIEW.md#launching-a-review) checks availability itself. A launch record proves only that a
  reviewer was selected; read the report on the pull request.
