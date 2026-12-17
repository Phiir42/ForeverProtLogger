# Roadmap

Chris plays a protection paladin in WoW: Forever, levelling through dungeons with a group healer. The addon and the
PC tools exist to make those runs safer and faster: score gear for the situation, suggest the next cast, and prepare
and review each dungeon run. The [project vision](docs/project-vision.md) describes the full scope.

This file lists the current milestones in order. Each has a measure that says when it is done. Work that serves no
milestone waits. Update this file when a milestone is done or Chris changes its order.

## How progress is measured

Measure outcomes in play and the simulator's error against the logs, not the code review score. The numbers come
from the [accuracy benchmark](AGENTS.md#accuracy-benchmark) in CI, the replay and holdout reports in
[parser validation](docs/parser-validation.md), and the after-run report the PC writes for each dungeon run
(`pipeline/after_run.py`).

Two rotation orders that differ by less than the simulator's measured error are tied. Don't spend work separating
them. A refactor that does not change results needs a reason from a milestone below, such as a file that blocks
the next change.

## 1. Plan before the pull, coach after the run

In instances the client hides creature names, IDs and types, so the addon can't tell most mobs apart during a
pull (see [handoff](workflow/HANDOFF.md), "Dungeon mob identification"). Advice that depends on the mob kind moves
out of combat: a per-dungeon card before the run (which mobs live long enough for Crusader and Judgement, which
are Undead or Demon for Exorcism, which flee, which cast) and a report after it.

Done when, for three consecutive dungeon runs without manual steps:

- the dungeon card and the pre-pull seal advice are in game before the first pull;
- the after-run report is written within 15 minutes of the run's last pull and lists the three largest
  differences between Chris's play and the advice, each with its measured cost in health, threat or mana;
- the Ragefire Chasm identity probe has been read, and each signal it found plain is either used or recorded as
  unusable (`workflow/IN_GAME_CHECKS.md`, "Mob identity reads in a dungeon").

Track per run: deaths, lowest health, pulls where a mob left Chris for another player, and mana at the end.

## 2. Predict survival within the healer's margin

Survival comes first in the objective, and it is the least accurate prediction. On 17 December the mean absolute
error of lowest health in replays was 8.28 points on 30 Alcaz Prison pulls and 4.07 on 11 Maraudon pulls. Across
398 replays with the group healer, the logs showed four deaths and the model predicted 1.23. The next investigation
is sustained gaps in the healer's healing on the tank (Alcaz pulls 101 and 102, Maraudon pull 21).

Done when:

- lowest-health mean absolute error is at most 5 points on Alcaz and Maraudon replays and stays within the
  benchmark's tolerance in CI;
- predicted deaths across the healer replays are within a factor of 1.5 of the logged deaths;
- a prediction made before a new run, compared after it, has lowest-health error within 2 points of the
  replay error.

## 3. Prepare for level 60 content

Chris is level 52. The dungeons from here to 60 are mostly first visits, which the simulator predicts from
projections. On 16 December, damage taken on first visits was predicted 26% low on 2-4 attacker pulls and 12% low
on 5+, because projections pick trash uniformly where the real dungeons have mostly elites.

Done when:

- projected dungeons draw their trash from spawn counts, and first-visit damage taken per second is within 15%
  of the log on each attacker band over the next three first visits;
- the gear plan and talent order run to level 60 on the event simulator, refreshed by the PC at each level;
- each dungeon from level 52 to 60 has a prep card before Chris first enters it.

## 4. Keep the advice running unattended

The PC service already installs merged code, rebuilds tables and checks the addon in game. Remaining work:

- the open items in `workflow/HANDOFF.md` about Windows rollback retries, the shared virtual environment and
  Windows PowerShell 5.1 deployment;
- in-game self-checks for each remaining item in `workflow/IN_GAME_CHECKS.md`, so nothing on that list needs a
  manual test.

Done when a week of play passes with no install, table build or self-check failure that needs an agent or Chris.

## Not planned

- Raising the code review score for its own sake.
- Rotation differences smaller than the simulator's measured error.
- A dispel or Cleanse cue (Chris uses EllesmereUI's).
