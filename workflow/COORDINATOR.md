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

## Schedule and pause

Keep the Claude project task **Coordinator work period** disabled. Do not create replacement schedules,
open checkpoints, schedule summaries, restart threads automatically or retry after a usage reset.
A scheduled wake, an old instruction to continue or spare capacity grants no permission to work.

The cloud project pause, the PC pause and the task switch are separate. On pause, stop dispatch and reviews,
stop watchers and workers, preserve unfinished changes and check outstanding jobs and reservations.
Set the PC pause and pause the cloud project. Verify each control separately. The PC pause file alone
cannot stop a running process. Leave the [PC refresh service](../docs/tools/refresh.md) and meter intact.

Resume only when Chris requests it. Lift only the pauses he specifies. Resuming alone leaves the schedule
disabled and authorizes no assignment. Only an explicit change of policy from Chris can restore recurring work.

## Execute one assignment

1. Check the [PC ledger and usage](DELEGATION.md), project threads, branches, worktrees, open pull requests
   and pending jobs for overlap. While paused, do not reserve, dispatch, review or resume development.
2. Register the assignment without a point estimate. Use only the effort needed for correct completion.
   Monitor usage throughout and report measured changes and gaps. Implementation, testing and corrections
   have no fixed budget or pacing threshold. Apply the [capacity checks](../REVIEW.md#budget-check) at each
   review launch, including fallback. If work becomes unexpectedly expensive, repeatedly fails or needs
   wider scope, save progress and ask Chris before continuing.
3. Count the coordinator, workers and reviewers toward the two-agent limit. Keep a slot for required review.
   Use the same task ID for every review. Follow the [fallback rules](../REVIEW.md#fallback-reviewer).
   Keep cross-provider review for high-risk changes, including changes to gameplay objectives or the PC service.
4. Record PC jobs and reviews with `tools/pending_jobs.py`. While waiting, do only independent checks within
   scope. Record why with `idle` if none remain. Use event notifications and stop watchers when finished.
5. Stop workers, reconcile pending jobs and close the reservation. Report the result, checks, measured usage
   where available and remaining uncertainty. Distinguish merged, installed and verified in the Forever client.
   Record unfinished work in the handoff with its branch, revision, checks and next action. Stop there.

Ask before changing gameplay goals, expanding permissions, transferring private data or enabling paid usage.
Keep score comparisons, credentials, logs and SavedVariables on the PC.

## Independent audits

Keep Duet audits independent. Do not send Duet plans or ask it to verify fixes. An audit report or draft
pull request does not authorize investigation, changes or merge. If Chris assigns a finding, apply the
usual evidence, review and release rules. Use Duet's branch for an accepted change and push to it only to
resolve a merge conflict.
