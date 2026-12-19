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

Check for a pause, active assignments, open interactive reservations and overlapping threads. Check the
report even if `active` is empty. Keep one interactive development task open at a time. Check this manually
because distinct task IDs can coexist. A worker or reviewer stays within the original assignment.

Read each provider's weekly and session use separately. A failed, stale or missing required reading blocks
that provider. Apply the [capacity checks](../REVIEW.md#budget-check) before starting. Never infer capacity
from tokens. The service records readings every 15 minutes without a model turn.

## Reserve and finish

Use a unique lowercase task ID and the HTTPS link to Chris's request. Replace the examples below with
the real request, estimates in weekly percentage points and pull request number. Estimate each provider
that will do work. This example allows two points for Claude and one for Codex review.

```powershell
.\.venv\Scripts\python.exe tools/coordinator.py interactive tooltip-fix --request https://claude.ai/... --claude 2 --codex 1
```

For a full-route pull request by Claude, launch the review on the PC in Git Bash. For a Codex author,
substitute `claude` for `codex`. Light-route changes need only the author's review and a passing gate.

```sh
sh tools/review.sh codex 431 --interactive tooltip-fix
```

Check measured changes against the task budget throughout. The reservation checks capacity at launch.
It cannot stop a running turn. Report gaps or concurrent usage that make attribution uncertain.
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
provider and task. A pause or unknown reading cannot be waived. Keep the private `fpl-coordinator`
directory under the common Git directory off GitHub. Only the designated PC should have its `enabled` marker.
