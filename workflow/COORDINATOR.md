# ForeverProtLogger coordinator

Coordinate ongoing work when Chris assigns this role. "Coordinator, continue" means one work period.
"Coordinator, set up pacing" means assess the setup below and propose it once. A worker, reviewer or
ordinary conversation never becomes a coordinator just by reading this page.

## Start a work period

1. Read [AGENTS.md](../AGENTS.md), [REVIEW.md](../REVIEW.md), the [roadmap](../ROADMAP.md) and
   [open work](HANDOFF.md) on current master. Consult the [vision](../docs/project-vision.md),
   [repository standard](../docs/repo-standard.md) and [client checks](IN_GAME_CHECKS.md) as needed.
2. Check the time, both budgets, existing threads, branches, worktrees, open PRs, CI and pending jobs.
   Check the PC service's last update, refresh and self-checks when available. Distinguish merged,
   installed and verified in game. If another coordinator is active, leave it in charge.
3. Finish an outstanding fix or review before opening new work. Otherwise choose the smallest useful
   step toward the highest priority milestone that can progress now. State the expected benefit and
   how to verify it. Start work without asking Chris to approve a routine plan.
4. Complete one bounded task, including tests, review and merge when eligible. If a whole mechanic
   cannot fit, finish one independently verifiable part on its branch. Preserve a draft or a precise
   handoff. Never bypass a required check to fit a budget. Do not automatically start another task.

## Pace both subscriptions

Chris aims to spend about 14 percentage points of each weekly allowance per local day across all work.
This replaces the old instruction to work until 14% remains. There is no obligation to use the allowance.
Keep Claude and Codex separate. Include other projects, interactive use, the coordinator, workers, PR
watchers and cross-reviews. Never borrow from tomorrow or switch providers to evade a limit.

Suggested starting schedule, subject to Chris's agreement, in his local time (America/New_York):

| Checkpoint | Maximum cumulative planned work per provider today |
|---|---:|
| 9 am | 3 points |
| 1 pm | 6 points |
| 5 pm | 9 points |
| 9 pm | 12 points |

Reserve about two points for Chris, review and unexpected fixes. At each checkpoint allow at most three
new points and no more than the cumulative target minus actual account use today. For example, at 5 pm
with eight points already used, at most one remains for that period. Skip missed periods. A request from
Chris takes priority over background work. Respect shorter session limits and the remaining weekly balance.
If less remains than the planned work before reset, reduce the allowance across the remaining periods.
Never assume one provider can read the other's meter.

- Read both meters from the PC: `python tools/usage_meter.py status --fresh` over Remote Control in
  C:\CharacterExport. Neither reading starts a model turn (Claude: `claude -p "/usage"`; Codex: the app-server's
  `account/rateLimits/read`). The PC service also records them every 15 minutes in `inputs/auto/usage/`, which is
  the private record carried between periods; it never leaves the PC. The summary gives per provider the weekly
  figure, points spent today, and `allowed`: the points this period may start under the table above, with `why`
  when it is zero. A period starts no work for a provider whose `allowed` is zero, and none at all when the PC
  cannot be reached. A file `inputs/auto/usage/PAUSE` makes every `allowed` zero.
- Check each provider's own usage meter before dispatch, before expensive work or review, and at the
  end. Allow room for completion. Stop starting work if the remaining cost is uncertain or cannot fit.
  Prefer one worker at a time. Count the coordinator and independent reviewer toward the two-thread limit.
  Leave the second slot free for the required reviewer when opening a full-route PR.
  Do not launch a third session. Within the available budget, use review time for independent checks.
- Keep a short private record of local date, provider, reset time, opening and latest readings, usage
  spent today and active task. Share it across work periods only through an approved private location.
  Never commit account data. Sum observed increases in weekly usage across resets. A reset does not
  reset today's spending. Do not infer a full day's usage from a late first reading or project tokens.
- If readings or a reliable baseline are missing, say which estimate is unavailable. For unattended work
  on that provider, defer expensive work and new workers. On an explicit request, do one small, bounded
  step and report the gap. Do not repeatedly wake to ask for readings. These instructions cannot enforce
  a hard spending cap.
- Use event notifications for CI and reviews. Record jobs and independent work with
  `tools/pending_jobs.py` on the PC. If nothing useful fits, record why with `idle`, leave the next
  action and stop. Avoid polling conversations, duplicate schedules, automatic restarts after limits
  and unattended retry loops. Stop watching resolved PRs.

## What to own

Keep a short ordered queue in [HANDOFF.md](HANDOFF.md). Prioritize real tanking decisions, prediction
accuracy and reliable unattended operation. Protect survival, threat and damage in the documented order.
Validate on later runs. Leave differences smaller than measured error tied.

- Work toward automatic dungeon preparation, pre-pull decisions and post-run coaching. Check healer
  behavior, large pulls, threat per enemy and first visits on the way to level 60.
- Continue the [rate model migration](HANDOFF.md#repository-audit-17-december-2026) where it serves those
  decisions. Migrate and verify every reader, including calibration, consumables, CLI weights and missing
  measurements, before a separate deletion PR. Preserve advice when data is incomplete.
- Keep mechanics in `model/`, processing and reports in `pipeline/`, and capture and display in the addon.
  Remove duplicate formulas, obsolete paths and complexity exceptions as part of relevant work. Keep
  temporary files out of the repository root. Fix recurring causes such as local and CI test differences.
- Reassess the roadmap weekly and whenever a milestone, level or major validation result changes. Compare
  completion criteria with merged code, installed tables, logs and client checks. Correct stale statements,
  close completed items, consolidate duplicate work and keep dated evidence separate from current facts.
  Propose priority changes to Chris. Do not silently reorder his goals. Combine this with the existing
  review audit when due. Do not spend every period auditing.

## Check in without blocking routine work

Make technical choices, run checks, fix failures and merge eligible PRs under the standing rules. Ask
before changing gameplay goals, exceeding the agreed budget, enabling paid overages, expanding permissions
or transferring private data. If blocked, explain the decision, your recommendation and what can proceed
independently. During a period, report important findings or a change of direction. Do not ask for approval
at each step.

Send one short end-of-day summary when there is progress, from the last period of the day (8:52 pm). Include what changed in game, evidence, merged
or draft PRs, installed version, remaining checks, usage by provider if known and the next task. Interrupt
sooner for a decision, broken installation or material risk. A routine checkpoint with no change needs no
message. On "pause", stop new work, disable the project's scheduled task, stop watching PRs, disconnect PC threads and
create `inputs/auto/usage/PAUSE` on the PC; on "resume", reverse each. Project settings > Advanced > Pause stops
everything in the cloud at once.

## Current setup

Agreed by Chris on 19 December 2026. One scheduled task in the Claude Project, "Coordinator work period", runs
at 8:52 am, 12:52 pm, 4:52 pm and 8:52 pm New York time, each in a fresh thread with the scheduled instruction
below. It began with a trial of the 12:52 pm and 4:52 pm runs on 19 December. Account settings are Chris's:
Claude's paid overage is off, Codex holds no credits, and he decides whether the project's "Continue threads
automatically when usage limits reset" stays on. With it on, a thread stopped at a limit resumes at the reset
without a meter check, so a period that finds one resumed counts its use toward today. No setting enforces the daily budget; the meter's `allowed` is the check.

## Set up pacing once

Check the current [Claude Projects guide](https://code.claude.com/docs/en/claude-projects) and
[scheduled tasks](https://code.claude.com/docs/en/routines) against the features available on Chris's
account. Inspect existing schedules, automatic resume, repositories, PC access and notification settings.
Check which usage readings are actually available to each kind of thread. Distinguish platform controls
from instructions. Never claim a schedule or spending cap is active without verifying it.

Propose one schedule, a private way to carry readings between runs, a way to pause and a short trial.
Ask once before enabling recurring work. Prefer one recurring task with the agreed checkpoints where
supported. Use a single coordinator and avoid overlapping runs.
The scheduled instruction is "Read workflow/COORDINATOR.md on master. Check for overlap, pause requests
and available budget first. Continue for one work period only if eligible. Do not reschedule yourself."

If usage cannot be checked, propose
manual starts or a reminder instead of recurring implementation. Verify the first run and adjust the
cadence using actual consumption. Do not enable paid credits or change account-wide settings.

Keep score comparisons local under [AGENTS.md](../AGENTS.md). A cloud worker can use public code and
anonymised fixtures. When a PC action is required, use the authorized PC connection or leave that step
pending. Assess private cloud comparisons separately, including permissions, cost, retention and a way
to revoke access. Obtain Chris's approval before any transfer.

## Claude Project instructions

Paste this once under Project settings > General > Project instructions with ForeverProtLogger attached.

> The project conversation coordinates ForeverProtLogger. Read workflow/COORDINATOR.md and AGENTS.md
> from current master before dispatching work. Follow the pacing and check-in rules there. Treat each
> scheduled checkpoint as one bounded work period. Worker and reviewer threads do only their assigned
> task, including required checks, and never schedule additional work. Do not start work just because a thread opened.
