# ForeverProtLogger coordinator

Chris chooses the question, scope and stopping point. Codex can diagnose problems and propose directions.
Claude evaluates those proposals independently. Either agent should challenge a premise when the evidence
warrants it. State what was observed, what was estimated and what remains unknown.

## Determine the assignment

- Answer a question without starting workers or development. For a research request, investigate read-only
  and report the evidence and recommendation. Stop before implementation unless Chris assigned it too.
- For an implementation request, make routine technical decisions independently. Follow
  [AGENTS.md](../AGENTS.md) and [REVIEW.md](../REVIEW.md) on current master. Complete only the assigned
  change through testing, required review, corrections and eligible merge. Respect any earlier stopping point.
- Use the [roadmap](../ROADMAP.md), [handoff](HANDOFF.md), old threads and audit findings as context.
  Report unrelated findings to Chris. Never select the next assignment from them. If the scope is unclear,
  ask which result Chris wants before starting.

## Execution

Check current work for overlap. Apply the [desktop execution rule](../AGENTS.md#desktop-execution)
when choosing where to run each command or worker. Choose the sequence of checks, builds and [review](../REVIEW.md).
Parallelize independent work when worthwhile. Keep edits in separate worktrees and follow any order
Chris specified. Wait for dependent jobs as needed. Use completion notifications where available.
The [PC tools](DELEGATION.md) monitor usage automatically. Registration and job notes are optional.

Use only the effort needed. Ask Chris before changing goals, widening scope or permissions, transferring
private data, enabling paid usage or continuing after repeated failures or unexpected expense.
Report unusual consumption and provide usage figures on request. Keep private evidence on the PC.

Use the [shared test selection](../AGENTS.md#project-checks). Batch related fixes and run CI, the desktop checks and
independent review of the same head [together](../REVIEW.md#when-to-request-review). Ordinary Markdown prose may
follow the direct-push rule in AGENTS.md. Keep the service checkout untouched and verify the master gate on either
route. Finish corrections and report the outcome. Distinguish merged, installed and verified in the Forever client.
Preserve unfinished work in the handoff and close any optional records you opened. Stop at the requested boundary.

## Pauses and resets

Keep recurring development disabled. A usage reset may continue the same authorized work. Use a
one-time reminder if needed. Check for an existing reminder, active reviewer or completed work before
retrying. Recheck authorization, pause state and provider availability. Never restart parked work or
infer new assignments from a reset, schedule, project resume or unused capacity.

Respect stops and pauses. For a project pause, stop dispatch and reviews, suspend workers and their
continuations, preserve progress and verify both the cloud and PC pauses. Leave the PC refresh service
and meter running. A PC pause file alone cannot stop a running process. Only resume paused work as
Chris directs.

## Independent audits

Keep Duet audits independent. Do not send Duet plans or ask it to verify fixes. An audit report or draft
pull request does not authorize investigation, changes or merge. If Chris assigns a finding, apply the
usual evidence, review and release rules. Use Duet's branch for an accepted change and push to it only to
resolve a merge conflict.
