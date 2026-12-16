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
  in `local VERSION` and the header of `ForeverProtLogger.lua` and in the README
  status line, and gets a changelog heading with that version.
  `tests/test_version.py` checks that they match the TOC; the tests read the
  version from the TOC. A change to the scripts or model alone gets a
  dated changelog heading and keeps the version.
