# Share work between Claude and Codex

Use the [assignment rules](COORDINATOR.md). Only the designated Windows PC and its linked worktrees share
the ledger. Run these PowerShell commands from the main checkout through Remote Control when working from
the cloud. If the connection is missing, leave the task pending. Keep the ledger and account data private.

## Check before development

```powershell
.\.venv\Scripts\python.exe tools/coordinator.py status --fresh
.\.venv\Scripts\python.exe tools/usage_meter.py report
.\.venv\Scripts\python.exe tools/pending_jobs.py list
```

Check the pause, both ledgers (`active` and `interactive`), pending jobs and overlapping threads.
The PC allows one open interactive assignment. A pause blocks registration and review.
Monitor both providers and report usage gaps. Missing readings, session limits and weekly pacing
affect reviewer selection at launch. They do not set an implementation budget. Never enable paid
usage without Chris's explicit permission.

## Reserve and finish

Use a unique lowercase task ID and the HTTPS link to Chris's request or the local Codex thread link
(`codex://threads/<uuid>`). Register the assignment before development. No cost estimate is required.

```powershell
.\.venv\Scripts\python.exe tools/coordinator.py interactive tooltip-fix --request https://claude.ai/...
```

For a full-route pull request by Claude, launch the review on the PC in Git Bash. For a Codex author,
substitute `claude` for `codex`. Light-route changes need only the author's review and a passing gate.

```sh
sh tools/review.sh codex 431 --interactive tooltip-fix
```

Monitor usage and report gaps or concurrent use that make attribution uncertain. Stop and consult
Chris if costs become unexpectedly high, attempts repeatedly fail or the scope must grow.
When all work has stopped, close the reservation and verify the report.

```powershell
.\.venv\Scripts\python.exe tools/coordinator.py interactive-finish tooltip-fix done
.\.venv\Scripts\python.exe tools/usage_meter.py report
```

Use `cancelled` for a stopped, unfinished assignment and record the remaining work in the
[handoff](HANDOFF.md). Never reuse a closed ID. After a crash, inspect the process and worktree before
closing a reservation. Preserve partial changes. Never delete the ledger to clear a lock.

## Controls

The PC commands `pause` and `resume` in `tools/coordinator.py` control `inputs/auto/usage/PAUSE`.
Neither changes the cloud project or its schedule. Keep recurring development disabled.
The old checkpoint, claim, delegate and extend commands and the meter's `allowed` and `closing` values
belong to scheduled work. Do not use them for interactive tasks. A positive reading never grants permission.

Only record an [exception](../REVIEW.md#budget-check) that Chris explicitly authorized for one check,
provider and task. A pause or unknown reviewer reading cannot be waived. Keep the private `fpl-coordinator`
directory under the common Git directory off GitHub. Only the designated PC should have its `enabled` marker.
