# ForeverProtLogger coordinator

Coordinate ongoing work when Chris assigns this role. "Coordinator, continue" means one work period.
"Coordinator, set up pacing" means assess the setup below and propose it once. A worker, reviewer or
ordinary conversation never becomes a coordinator just by reading this page.

## Start a work period

1. Read [AGENTS.md](../AGENTS.md), [REVIEW.md](../REVIEW.md), the [roadmap](../ROADMAP.md) and
   [open work](HANDOFF.md) on current master. Consult the [vision](../docs/project-vision.md),
   [repository standard](../docs/repo-standard.md) and [client checks](IN_GAME_CHECKS.md) as needed.
2. Use the [PC delegation guide](DELEGATION.md). Run `python tools/coordinator.py status --fresh` on the
   designated PC. Check the time, both budgets, existing threads, branches, worktrees, open PRs, CI
   and pending jobs. After choosing work, reserve it once with `claim` for Claude or `delegate` for Codex.
   Check the PC service's last update, refresh and self-checks when available. Distinguish merged,
   installed and verified in game. If another coordinator is active, leave it in charge.
3. Finish an outstanding fix or review before opening new work. Otherwise choose the smallest useful
   step toward the highest priority milestone that can progress now. State the expected benefit and
   how to verify it. Start work without asking Chris to approve a routine plan.
4. Complete one bounded task, including tests, review and merge when eligible. If a whole mechanic
   cannot fit, finish one independently verifiable part on its branch. Preserve a draft or a precise
   handoff. Never bypass a required check to fit a budget. Do not automatically start another task.

## A scheduled period

The project's scheduled task starts each period in a fresh thread and points here; change the steps here, not in
the task. Work through them in order and stop at the first that says stop.

1. Overlap: list the project's threads. If another coordinator period is still working, stop.
2. Pause: if Chris said "pause" in the project chat since his last "resume", stop.
3. Budget: start a Remote Control session in C:\CharacterExport and run
   `python tools/coordinator.py checkpoint open`, which takes fresh readings, opens this run's record in the
   period log and prints the status. Inspect `active` first. If `active` names an assignment and `can_close` is
   true, you may spend this checkpoint on closing it: run `python tools/coordinator.py extend <task-id>` with the
   cost of the closing step per provider, within each provider's `closing`, then do only that step. If the PC
   cannot be reached, or `can_start` and `can_close` are both false, add one line with the reason to project
   memory (`/usage-pacing.md`), skip step 4 and go to step 5 without messaging Chris. The 8:52 pm period still
   writes the day's summary in step 5 when nothing may start.
4. Work: follow "Start a work period" above with at most one bounded task whose whole cycle fits each provider's
   `allowed` (see "Pace both subscriptions"). Use [PC delegation](DELEGATION.md) once with a stable task ID
   and both cost estimates. Use `claim` for Claude or `delegate` for Codex, then `finish` after inspection.
   A checkpoint spent on `extend` starts no new task. At most two sessions, this one included.
5. Close: run `python tools/coordinator.py checkpoint close`, adding `--work-left` when a PR watcher, a review
   or a worker from this run is still running. Then report: post only a result, a decision or a broken install.
   The 8:52 pm period ends with the day's summary (see "Check in without blocking routine work") when anything
   changed today, even when `allowed` and `closing` are zero; writing it reads the PC's files and starts no
   development work.

## Pace both subscriptions

The goal is steady, thoughtful, high-quality autonomous development that leaves Chris confident he can use either
subscription whenever he needs it, for his own work, Victoria's work or other projects. There is no obligation to
use the allowance, and no minimum per period or per day. Never start work only to consume allowance. Keep Claude
and Codex separate, each on its own subscription week and reset time. Never borrow ahead or switch providers to
evade a limit, and never assume one provider can read the other's meter. A request from Chris comes first.

Weekly pace is the budget (Chris, 19 December 2026). The pace is 14 points a day of account-wide use over the
provider's own week, so a week used evenly ends near 98%. Plan each week as roughly 70% for autonomous development
(coordination, implementation, reviews and corrections, about 10 points a day), 20% for Chris's interactive use,
Victoria's work and other projects, and 10% for contingency. These shares are planning guides; interactive use
always takes priority. Compare the weekly figure with the pace by now:

| Week against the pace | Mode | Most points a period may start |
|---|---|---:|
| More than 10 points behind | surplus: extra worthwhile development | 4 |
| 5 to 10 points behind | flexible | 3 |
| Within 5 points | normal | 2.5 |
| 5 to 10 points ahead | reduced | 1 |
| More than 10 points ahead | suspended: no discretionary autonomous work | 0 |

A ceiling on the week's total use protects personal capacity: 70 points times the share of the week gone, plus the
personal use seen so far up to 20 times that share, plus, over the last 48 hours only, a growing part of the
personal share nobody used. The contingency's 10 points are never released, so the ceiling ends at 90 or less. A
period never starts new work above the ceiling. With no personal use at all, autonomous work can reach about 45%
after five days and about 76% by the reset. Personal use is not measured directly: it is the week's use less the
autonomous upper bound from the period log, a lower bound that keeps the ceiling conservative. At the 14-point pace
the ceiling is already reached, so autonomous work runs only while the week is below it. A 5-hour window at 80% or
more, or a 5-hour reading that is missing when the plan has that window, stops new work until it resets. A reading
whose weekly reset time has passed starts nothing. Heavy use elsewhere moves the week ahead of the pace and over
the ceiling, which slows or suspends autonomous work by itself on the following periods.

Closing work already started (review fixes, a failing check on an open PR) may use `closing`, up to one point a
period, when new work is restricted, but never the 10-point contingency. Finishing a PR is cheaper than leaving
it half done, and an unattended correction loop is still not allowed. `closing` is zero whenever `allowed` is zero
for a reason other than the pace or the ceiling: a pause, a failed, stale or expired reading, a missing 5-hour
reading or a 5-hour window at 80%, no reading before midnight, or a time outside the checkpoints. `extend` refuses
a closing step above `closing`, a second one in the same checkpoint, and an assignment whose Codex worker is still
running; `can_close` in the status says whether one may start.

The four checkpoints (8:52 am, 12:52 pm, 4:52 pm and 8:52 pm New York time) are chances to work, not quotas. Skip a
missed period. Before substantial work, estimate the whole cycle per provider: implementation, the independent
review and likely corrections. Start it only if that fits the period's allowance for every provider it touches;
otherwise pick a smaller step or do nothing. Prefer thoroughly researched, tested and independently reviewed
improvements that advance the vision and roadmap. Avoid refactoring for its own sake, repeated audits,
speculative changes and work with no measurable benefit.

- Read both meters from the PC: `python tools/coordinator.py status --fresh` (a scheduled run uses
  `checkpoint open`) over Remote Control in
  C:\CharacterExport. Neither reading starts a model turn (Claude: `claude -p "/usage"`; Codex: the app-server's
  `account/rateLimits/read`). The PC service also records them every 15 minutes in `inputs/auto/usage/`, the
  private record carried between periods; it never leaves the PC. Per provider the summary gives the weekly figure,
  the pace (`expected`, `ahead`, `mode`, `ceiling`, `personal_seen`, `hours_to_reset`), points used today
  account-wide, `allowed`, the most this period may start on new work, with `why` when it is zero, and `closing`,
  the most it may spend on closing the active assignment. A period starts no work for a provider
  whose `allowed` is zero, and none at all when the PC cannot be reached. A file `inputs/auto/usage/PAUSE` makes
  every `allowed` zero.
- Reservations record the plan and `finish` records the outcome. Do not also run the manual log commands.
  `python tools/usage_meter.py report` prints weekly pacing and planned against measured points.
- Attribution is approximate. Both meters are account-wide and print whole percents, so one start-to-end pair is
  good to about a point, and a short period may read 0 or 1 whatever it cost. A period's measured points include
  anything else that ran meanwhile (Chris, Victoria, other projects, the Duet audit), so they are an upper bound on
  its own cost. A failed reading at either end makes the period's use unknown, reported as such, never zero.
- Missing or incomplete attribution never raises an allowance. The ceiling credits as personal only use that falls
  outside every window in which autonomous work may have run (`usage_meter.autonomous_windows`): each scheduled
  slot for its first 30 minutes even when the run left no record (an idle checkpoint), each checkpoint from its
  slot's start (the run's own overhead before its first reading), each assignment from its reservation to
  `finish`, and a checkpoint closed with `--work-left` or never closed until the next checkpoint opens (PR
  watchers, late reviews). A window whose reading failed, or whose closing reading is older than three minutes,
  reaches to the next reading the PC service recorded, or to the latest one. Chris's own use inside these windows
  counts as autonomous, which lowers the ceiling; that is the intended direction. Work that runs after a run
  closes without `--work-left` is the one gap left, so close with it whenever anything may still run. Compare the
  windows with Project settings > Usage (tokens by thread, which Chris can open) over the trial, not with single
  periods. Remaining capacity always comes from the meters.
- Check each provider's own usage meter before dispatch, before expensive work or review, and at the
  end. Allow room for completion. Stop starting work if the remaining cost is uncertain or cannot fit.
  Prefer one worker at a time. Count the coordinator and independent reviewer toward the two-thread limit.
  Leave the second slot free for the required reviewer when opening a full-route PR.
  Do not launch a third session. Within the available budget, use review time for independent checks.
- Never commit account data. The meter sums observed increases across resets, so a reset does not reset
  today's figure, and it reports today's use as unknown when no reading exists from before midnight.
- If readings or a reliable baseline are missing, say which estimate is unavailable. For unattended work
  on that provider, defer expensive work and new workers. On an explicit request, do one small, bounded
  step and report the gap. Do not repeatedly wake to ask for readings. These instructions cannot enforce
  a hard spending cap.
- Use event notifications for CI and reviews. Record jobs and independent work with
  `tools/pending_jobs.py` on the PC. If nothing useful fits, record why with `idle`, leave the next
  action and stop. Avoid polling conversations, duplicate schedules, automatic restarts after limits
  and unattended retry loops. Stop watching resolved PRs: an idle watcher wakes and spends on each CI event.
- Start a fresh thread for new work rather than reviving one left idle for hours, which re-reads its whole
  conversation. End a period only after its workers stop. Push work in progress, because a resumed cloud
  sandbox can come back as a fresh clone.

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

## Reviews when a provider is constrained

A period launches reviews only with `sh tools/review.sh <agent> <number> --autonomous <task-id>`, and the
reservation for the task includes each provider's review cost ([REVIEW.md](../REVIEW.md#budget-check)). The launcher
refuses a review outside the checkpoints, beyond the reservation or into the contingency. When the preferred
reviewer's provider fails the check and the author's provider passes it, the launcher starts the fallback review
([REVIEW.md](../REVIEW.md#fallback-reviewer)). Pass `--no-fallback` to keep cross-provider review, and wait, for a
change whose complexity, uncertainty or consequences call for it, for example a change to the model's mechanics, the
objective or the unattended service, or one that an earlier review found failures in. When neither provider can
afford the review, record it in [HANDOFF.md](HANDOFF.md) and continue other eligible work.

## Autonomous and interactive work

Autonomous work is what a scheduled period or its workers start; it keeps to the checkpoints, the pace and the
ceiling. Interactive work is a task Chris asked for in his own words, including its implementation, tests,
independent review and corrections (Chris, 19 December 2026). A thread doing interactive work reserves it with
`tools/coordinator.py interactive <task-id> --request <link to his message> --claude N --codex N`, launches its
reviews with `--interactive <task-id>` and closes it with `interactive-finish`. It needs only capacity: no pause, a
valid reading, the 5-hour window below 80% and the week at or below 90% after the estimate. An unrelated improvement
found on the way goes to this queue as autonomous work. A scheduled period never uses `interactive`, `--interactive`
or `except`. The interactive record keeps its plan and measured points apart from the periods, and the meter counts
interactive use outside the autonomous windows as Chris's personal share. The end-of-day summary lists interactive
tasks and review launches from `tools/usage_meter.py report`.

Chris may authorize an exception to one check for one provider and one task: `tools/coordinator.py except
<contingency|session|checkpoint|reservation> --provider <p> --key <task-id> --authorized <link>`. It lasts until the
task finishes and lifts no other check. A pause and an unknown reading take no exception.

## Duet audits

Chris set this up on 19 December 2026. Claude Duet audits master once a day, independently, on its own allowance,
which is separate from the two subscriptions above and runs through early January. Its purpose is to find what
the normal development process missed, so it stays independent. Don't send it plans, conclusions or context about
work in progress, don't ask it to check our fixes, and don't repeat its audits: a period never spends allowance
auditing an area Duet covers. Its reports arrive as draft pull requests whose body begins "Daily audit of master".

- At the start of a period, check for a Duet pull request or finding that the coordinator has not yet handled. Rank
  each finding against the [roadmap](../ROADMAP.md) and the owner's rules beside the other open work. Record a
  finding that waits in [HANDOFF.md](HANDOFF.md), and drop one that is wrong with a one-line reason on its pull
  request.
- The coordinator owns any resulting work: the independent review that the route requires, batching Lua changes
  into the next addon release, and the merge. Merge Duet's own branch when its change is correct, rather than
  copying the change; push to that branch only to resolve a merge conflict. Implementation, reviews and corrections
  count against the pacing above; Duet's own audit does not.
- A finding that conflicts with an owner's rule, or needs a gameplay decision, goes to Chris with a recommendation.

## Check in without blocking routine work

Make technical choices, run checks, fix failures and merge eligible PRs under the standing rules. Ask
before changing gameplay goals, exceeding the agreed budget, enabling paid overages, expanding permissions
or transferring private data. If blocked, explain the decision, your recommendation and what can proceed
independently. During a period, report important findings or a change of direction. Do not ask for approval
at each step.

Send one short end-of-day summary when there is progress, from the last period of the day (8:52 pm). End it with
the weekly pacing lines from `tools/usage_meter.py report`: per provider the share used, ahead of or behind the
pace, the ceiling, time to the reset, planned against measured points for today's periods (unknown where a reading
failed), and any proposed adjustment. Reading the meters and writing the report costs no new-work budget, so the
8:52 pm period writes it even when `allowed` is zero. On a day with no work and no change it posts nothing, and the
next summary covers the gap. Include what changed in game, evidence, merged
or draft PRs, installed version, remaining checks, usage by provider if known and the next task. Interrupt
sooner for a decision, broken installation or material risk. A routine checkpoint with no change needs no
message. On "pause", stop new work, disable the project's scheduled task, stop watching PRs, disconnect PC threads and
create `inputs/auto/usage/PAUSE` on the PC; on "resume", reverse each. Project settings > Advanced > Pause stops
everything in the cloud at once.

## Current setup

Agreed by Chris on 19 December 2026. One scheduled task in the Claude Project, "Coordinator work period", runs
at 8:52 am, 12:52 pm, 4:52 pm and 8:52 pm New York time, each in a fresh thread with the scheduled instruction
below and a pointer to "A scheduled period". A scheduled task that starts fresh threads cannot be edited from a
thread: to change its times, create a replacement and delete the old one, or edit it on claude.ai. It began with a trial of the 12:52 pm and 4:52 pm runs on 19 December. Account settings are Chris's:
Claude's paid overage is off, Codex holds no credits, and the project's "Continue threads automatically when
usage limits reset" is off, so a thread stopped at a limit waits for a period or for Chris to resume it. No setting enforces the daily budget; the meter's `allowed` is the check.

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
and available budget on the designated PC first. Continue for one work period only if eligible.
Do not reschedule yourself."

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
> from current master before dispatching work. Use workflow/DELEGATION.md on the connected PC for
> account readings and a single shared task reservation. Follow the pacing and check-in rules there. Treat each
> scheduled checkpoint as one bounded work period. Worker and reviewer threads do only their assigned
> task, including required checks, and never schedule additional work. Do not start work just because a thread opened.
