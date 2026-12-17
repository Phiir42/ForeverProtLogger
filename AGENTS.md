# Working on ForeverProtLogger

Codex and Claude Code share these instructions. [CLAUDE.md](CLAUDE.md) imports
this file. Use direct, literal prose in documentation, commit messages, and
handoffs. Use the [project vision](docs/project-vision.md) to guide changes to
capture, encounter simulation, gear scoring and rotation analysis.

## Writing

This applies to docs, comments, docstrings, commit messages, PR bodies and text
the addon shows in game.

- Say the thing in literal words. Use no metaphor where a plain phrase exists,
  no openers such as "Note that", no stacked hedges, no marketing adjectives,
  no emoji and no chains of dashes.
- Write a sentence where one does the job. Don't turn it into a list of
  bold-lead bullets.
- Comments explain why, and give units, invariants and game facts. Don't
  narrate what the next line does.
- Describe the code as it is. Leave history ("added in 0.3.0", "Phase 1",
  "after review") to the changelog and git.
- Keep measured evidence in [parser validation](docs/parser-validation.md),
  and keep changelog entries to what changed.

## Evidence

This applies to every rule and constant in the rotation advice, the gear scores and the model.

- Each rule and constant states its source where it is defined: a log measurement with its sample size, a
  tooltip or game file, a formula, or a judgement named as one. A value without a source is a fault to fix,
  and a comment marks it as unmeasured until then.
- The advice follows one objective in this order: survival, then holding threat, then damage. Survival covers
  your lowest health, the healer's work and the damage the rest of the group takes, weighted by what each costs
  the healer on the same pulls (`live_encounters.safe_rows`). A new objective or tie-break needs the owner's
  decision before it changes what the game shows.
- The enemy and the fight a calculation assumes come from all recorded pulls weighted toward the current
  level (`pipeline/rotation_cumulative.py`), never from the newest run or export alone. State the sample.
- Check a formula against the logs before it decides advice, and record the comparison in
  [parser validation](docs/parser-validation.md). When two orders differ by less than that error, they are
  tied, and the tie goes to the documented rule.
- A change to an ability order ships with the report's table of what each ability is worth, and its
  consistency check passes. Show the owner lists in the order the abilities are cast.

## Owner's standing rules

Chris owns the project and plays the character. These rules come from his decisions in the project chat between
10 and 17 December 2026. Ask him before changing one, and ask him only for decisions about gameplay goals.

Workflow:

- Merge your own pull request into `master` after the `gate` check passes and you have reviewed the diff yourself.
  Report what was merged afterwards. Don't post approval requests for merges.
- Don't pull or deploy on the PC by hand. The PC service (`pipeline/fpl_service.py`) installs master after `gate`
  passes on it, and rebuilds the tables. Check `inputs/auto/last-update.md` to see what is installed.
- Run commands on Chris's PC yourself through Remote Control. Don't hand him PowerShell to paste.
- Run at most two agent threads at a time, each on its own branch and files.
- Batch addon releases: collect Lua changes into one version per play session rather than one per pull request,
  so the in-game checks cover a stable build. Read the TOC version on master just before merging a Lua change.
- A refactor must not change results. Compare the outputs of the changed functions, or the generated tables, on
  the same inputs with `PYTHONHASHSEED=0` and `TZ=America/New_York`, and say in the pull request which you ran.
- A change to the model or the simulator reports the [accuracy benchmark](#accuracy-benchmark) table in its pull
  request. A result worse than the benchmark's tolerance fails CI; fix it, or update the baseline in the same
  pull request and say why the new number is correct.
- Work from the [roadmap](ROADMAP.md). Don't spend work on the review score or on rotation differences smaller
  than the measured simulator error.

Advice and scores:

- The objective is weighted, not a strict filter: survival (lowest health with the group healer modeled, then
  the healer's and group's burden), then threat, then damage, with weights justified by data.
- Never blank or withhold a gear score or rotation advice because of a new item, a level up or stale inputs.
  Show the value from the cumulative model and refine it at the next reload, logout or background refresh.
- Gear scores penalise armor of another class's type to avoid taking other players' loot: cloth very heavily,
  leather heavily, mail less. This is a loot rule, not a stat effect.
- Model every item effect, proc and conditional bonus in the Forever item database. For an unknown proc rate use
  the spell's own data (PPM on Wowhead's Forever pages) first, then other simulators, then the family default;
  refine it from the logs and widen the score's margin by the rate's uncertainty.
- Boss profiles count trinket use effects as ready; Chris saves long cooldowns for bosses.
- On a boss with adds, Seal of the Crusader goes on the boss only, then Judgement, then Seal of Fury.
- Assume Power Word: Fortitude in group advice (Chris groups with a priest).
- Chris keeps Pursuit of Justice for movement. Talent advice may show its cost but doesn't remove it.
- Chris rarely drinks between pulls. He recovers mana with Seal and Judgement of Wisdom on single targets.

Sources:

- Use only Forever sources for game values: Wowhead's `/forever` tooltips and database, the Forever client, and
  Chris's own combat logs and SavedVariables. Retail and classic wikis are not sources for Forever values.

Addon:

- Keep the addon's CPU and memory use as low as the features allow, and measure changes with
  `tests/measure_scenarios.py`.
- The addon prints nothing to chat unless `/fpl debug on` is set.
- Support EllesmereUI action bars and panels.
- Don't add a dispel or Cleanse cue. Chris uses EllesmereUI's dispel colouring; the earlier cue tainted
  Blizzard's `AuraContainer` frames. Never write to Blizzard aura frames.
- Advice in combat is display only: no screen reading and no outside programs (Blizzard addon policy).
- Check in-game behaviour with the addon's silent self-checks (`SelfCheck.lua`, read by `pipeline/self_checks.py`)
  instead of asking Chris to test by hand. Keep the short list of what needs him in
  [in-game checks](workflow/IN_GAME_CHECKS.md).

## Accuracy benchmark

`tests/accuracy_benchmark.py` scores the simulator on fixed evidence: the replay fixture's Maraudon pulls of
14 December replayed with the casts Chris made, and the same pulls predicted as a first visit from the history
recorded before that session (`tests/fixtures/benchmark/`, written by `tests/make_benchmark_fixture.py`).
`tests/test_accuracy_benchmark.py` compares the scores with `tests/fixtures/benchmark/baseline.json` on every pull
request and fails when one gets worse by more than its tolerance. Run `python tests/accuracy_benchmark.py` to print
the table (about 20 s), and add `--update` to rewrite the baseline when a change is meant to move a score.
A score that gets worse in the baseline needs a reason in its `worse_because` table, added in the same change; CI
checks it (`tests/baseline_guard.py`).
Threat and damage dealt against the log include the difference between the advice and Chris's play; damage taken
and lowest health are the survival scores.

## Starting or resuming work

- Check `git status --short --branch`, `git rev-parse --short HEAD`, and
  `git worktree list` before editing. Read the [handoff](workflow/HANDOFF.md)
  for unfinished work and confirm its revision against your checkout.
- When agents edit in parallel, use separate branches and worktrees and agree
  on which files or behavior each agent owns. Preserve other agents' edits.
- Before committing, stage the paths you changed and inspect
  `git diff --cached`. Identify the implementing agent in the commit body.

## Review and handoff

Either agent can implement a change or review the other's work. Give an
independent reviewer the intended behavior, scope, base and head commits, and
checks already run. For uncommitted work, identify the base commit and share
the exact changes, including relevant new files. Review that version. Report
findings with file locations, checks run, and any remaining verification.
Record who performed the review and which findings were addressed.

When transferring unfinished work, record the branch, revision, relevant
files, test results, and next action in the [handoff](workflow/HANDOFF.md).
Link to an existing record when it already contains the details. Use tracked
fixtures for examples and keep local game logs, SavedVariables, and generated
`inputs/` data out of commits and review packets.

## Project checks

- The [repository standard](docs/repo-standard.md) says where files go, what each
  document is for, and what stays out of commits. Run `ruff check .` and
  `luacheck addon` before pushing; CI runs both.
- The [README](README.md) gives the layout and install steps, the
  [user guide](docs/user-guide.md) the addon in game, and [PC tools](docs/pc-tools.md)
  the scripts. The [addon design](docs/addon-design.md) describes the
  Lua 5.1 client restrictions and SavedVariables compatibility.
  [docs/prompt.md](docs/prompt.md) is the original project brief.
- Follow the [test setup](tests/README.md#running) in a fresh worktree. From
  the repository root, run `.\.venv\Scripts\python.exe -m unittest discover -s tests`
  for changes to the addon, scripts, or model. Report any skips.
- Distinguish mock results from observations on the Forever client. Use the
  [client probes](docs/probe/) for API behavior and the
  [parser validation](docs/parser-validation.md) for comparisons with recorded
  combat data. Identify assumptions that still need an in-game check.
- [deploy.ps1](tools/deploy.ps1) copies the addon into the installed game.
  Use it when the task calls for deployment.
- A change to the addon's Lua raises the version in the TOC's `## Version`,
  the only place it is written (the addon reads it at load), and gets a
  changelog heading with that version. `tests/test_version.py` checks that no
  other file writes it. A change to the scripts or model alone gets a dated
  changelog heading and keeps the version.
