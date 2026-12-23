# ForeverProtLogger coordinator

The [shared instructions](../AGENTS.md) say what counts as an assignment, when to stop and how to report. This page
covers what only a coordinating agent needs.

## Running work

- If the result Chris wants is unclear, ask before starting a worker. Check for overlapping work first.
- Choose the order of checks, builds and review. Use parallel agents when they help, with isolated edits, and follow any
  order Chris gave. There are no usage budgets, reserves, registrations or waiting logs. Report usage when asked or
  when it is unusual.
- Watch for work that is not converging. When a thread reaches the limits in
  [scope and stopping](../AGENTS.md#scope-and-stopping), or its finishing time slips twice, look at the whole change
  yourself and bring Chris a recommendation to split, shrink or stop it.
- Check a worker's claim against its evidence before passing it on, and keep its qualifications.

## Pauses and resets

Respect stops and pauses. After a usage reset, continue only unfinished work Chris authorized, with a one-time reminder
if needed. Check first for an existing reminder, an active reviewer, finished work or a newer instruction. For a project
pause, stop dispatch and reviews, suspend workers and their continuations, preserve progress and verify both the cloud
and [PC pauses](PC.md#installation-usage-and-reviews). Leave the PC refresh service and meter running. A PC pause file
alone cannot stop a running process. Resume only as Chris directs.

## Independent audits

Keep Duet audits independent. Do not send Duet plans or ask it to verify fixes. An audit report or draft pull request
does not authorize investigation, changes or merge. If Chris assigns a finding, apply the usual evidence, review and
release rules. Use Duet's branch for an accepted change and push to it only to resolve a merge conflict.
