# Working on ForeverProtLogger

Codex and Claude Code share these instructions; [CLAUDE.md](CLAUDE.md) imports this file. Chris owns the project and
plays the character, a Protection Paladin in WoW Forever. The addon records pulls and shows advice. The PC pipeline
simulates the fights and builds the advice and gear scores. The [project vision](docs/project-vision.md) states the goals.

Read the documents that apply to the work in hand, and no others:

| Before you | Read |
|---|---|
| change or explain advice, scores, the model, a game value or `config/` | [advice rules](docs/advice-rules.md) |
| change the addon or its version | [addon rules](docs/addon-rules.md) |
| run anything on Chris's PCs | [PC rules](workflow/PC.md) |
| request or do a review | [REVIEW.md](REVIEW.md) |
| pause, resume, or handle an audit | [coordinator guide](workflow/COORDINATOR.md) |
| resume unfinished work | that work's section of the [handoff](workflow/HANDOFF.md) |
| add, move or generate a file | [repository standard](docs/repo-standard.md) |

## Owner's standing rules

Chris can change any of these; ask before you do. Decide routine technical matters yourself.

- Chris chooses the work and the stopping point. A question gets an answer, and research stays read-only. An
  implementation assignment covers testing, required review, corrections and the merge; then report the result and
  stop. The roadmap, handoff, old threads, a usage reset and spare capacity never assign work.
- Do what was asked, at the size it was asked. If a smaller change or another approach would serve better, say so in a
  sentence before building. Report unrelated findings without pursuing them.
- Judge proposals on the evidence, including those from Codex, Claude or Chris, and say plainly where you disagree.
  Warnings in old notes are things to check.
- Keep recurring development disabled, and never enable paid usage without Chris's permission.
- The repository is public. Logs, saves, `inputs/`, credentials, player names and report codes stay on the PC. Tests
  use the anonymised fixtures in `tests/fixtures/`.
- No test, rehearsal or check may write to the live addon folders, histories, configuration or service state. Something
  outside the code being run must prevent it ([PC rules](workflow/PC.md#keep-tests-away-from-live-files)). Tell Chris
  of any unintended effect at once.
- Only the PC service installs master and rebuilds tables. Don't pull or deploy by hand.
- Heavy work runs on the desktop, not the laptop.

## Scope and stopping

- One pull request fixes one fault or adds one mechanism. When part of a change could merge alone, it gets its own
  pull request, and the fault Chris reported goes first. Past about 1,000 changed lines outside fixtures (a
  judgement), look for the split before asking for review.
- An optional fault found on the way goes in the report, not in the change.
- When a correction causes a new failure, or the same cause fails twice, remove or simplify the part that failed
  instead of guarding it.
- After a second review with confirmed failures, make the change smaller before a third: take out the part that keeps
  failing and merge the rest. If a third review still finds a failure, or the failing part is what Chris asked for,
  stop and tell Chris. Recommend the smallest version that fixes the reported fault, or dropping it. Another round is
  never the default recommendation.
- After a correction, repeat only the checks its edits can affect.

## Reporting

- Lead with the result or the decision needed, in a few plain sentences. Say what was measured, what is a guess and
  what was not checked. Say "merged", "installed" and "seen in game" only for what each one means.
- Give a finishing time only from measured run times, and name what could add to it.
- Before saying that live files are unchanged, compare every file in the live folders, not a chosen list.

## Writing

This applies to docs, comments, commit messages, pull requests and text the addon shows in game.

- Use literal words and full sentences. No metaphors, marketing adjectives, stacked hedges, emoji or chains of dashes.
- Comments explain why and give units, invariants and game facts. Describe the code as it is; history belongs in the
  changelog and git.

## Fixing bugs

- Branch from master in your own worktree and check `git status` and `git worktree list` first. Two agents never edit
  the same files at once.
- A fix starts with a test that fails without it; say in the pull request that it did. Python under `model/` or
  `pipeline/` and Lua under `addon/` need a test change, or a commit line `No-test-change: <reason>`
  (`tests/change_guard.py`).
- Before review, run the [cases the change can reach](REVIEW.md#cases-to-cover) and say in at most three lines what
  they cover and leave out. A one-path change needs only its usual tests.
- A refactor must not change results. Compare outputs on the same inputs with `PYTHONHASHSEED=0` and
  `TZ=America/New_York`, and say which you ran.
- **Light route**, merged on `gate` and your own reading of the diff: docs, tests, CI and tools, and model or pipeline
  changes whose score comparison is byte-identical.
- **Full route**, which adds [independent review](REVIEW.md) and the [score comparison](docs/advice-rules.md#score-comparison):
  advice, scores, addon Lua, PC service behaviour, and anything uncertain. Changes limited to addon Lua, the TOC, tests
  and docs skip the comparison (`tools/changed_parts.py` prints the verdict).
- Merge your own pull request once its checks and review pass on the final head. No further approval is needed.
- Ordinary Markdown prose may go straight to master after the docs tests, by a normal fast-forward push from a separate
  worktree. Rules, workflow, installation instructions, game facts and generated files need a pull request. Never force
  a push.
- Name the implementing agent in the commit body. Put unfinished work in the [handoff](workflow/HANDOFF.md): branch,
  commit, results and next action.

## Project checks

Use Python 3.11 and the [test setup](tests/README.md#running).

| Change | Run |
|---|---|
| Markdown only | `python tools/changed_parts.py --test docs` |
| Addon Lua, its listed tests, Markdown | `python tools/changed_parts.py --test addon`, `luacheck addon`, `python tests/measure_scenarios.py` |
| Anything else, or unsure | `python -m unittest discover -s tests`, `ruff check .`, and mypy for both platforms when Python changed |

Report any skips. Line length and complexity findings are advisory. The changelog says what changed for a user; a change
to scripts or the model alone gets a dated heading. [CI selection](docs/repo-standard.md#linting-and-tests) explains
what GitHub runs.
