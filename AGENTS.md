# Working on ForeverProtLogger

Chris owns the project and plays the character, a Protection Paladin in WoW Forever. The addon records pulls and shows
advice. The PC pipeline simulates the fights and builds the advice and gear scores. Codex and Claude Code share this page
([CLAUDE.md](CLAUDE.md) imports it). Read a document below only when it applies to the work in hand.

| Before you | Read |
|---|---|
| change or explain advice, scores, the model, a game value or `config/` | [advice rules](docs/advice-rules.md), [vision](docs/project-vision.md) |
| change the addon or its version | [addon rules](docs/addon-rules.md) |
| run anything on Chris's PCs, release or restore | [PC rules](workflow/PC.md) |
| change something that needs a second reader (below) | [REVIEW.md](REVIEW.md) |
| add, move or generate a file | [repository standard](docs/repo-standard.md) |
| resume unfinished work | its section of the [handoff](workflow/HANDOFF.md) |

## Chris's standing rules

Only Chris changes these. Decide routine technical matters yourself.

- Chris chooses the work and the stopping point. Questions and research are read-only. An assignment to build covers
  testing, corrections, the merge and the release; then report and stop. Roadmaps, old notes, audit reports, a usage
  reset and spare capacity never assign work. After a pause or reset, continue only unfinished work that he authorized.
- Do what was asked, at that size, with the fault he reported first. Say in a sentence if something smaller would serve
  better. Report unrelated findings without pursuing them.
- Judge every proposal on the evidence, whoever made it, and say plainly where you disagree.
- Keep recurring development disabled, and never enable paid usage.
- The repository is public. Logs, saves, `inputs/`, credentials, pairing keys, player names and report codes stay on the PC.
  Never print secrets in command output or agent transcripts.
- No test or rehearsal may write to live addon folders, histories, configuration or service state. Something outside
  the code being run must prevent it ([PC rules](workflow/PC.md#keep-tests-away-from-live-files)). Tell Chris of any
  unintended effect at once.
- Heavy work runs on the desktop or on GitHub, not on the laptop.

## Making a change

1. Work on a branch from master in your own worktree. Two agents never edit the same files at once. One pull request
   fixes one fault or adds one mechanism.
2. A bug fix starts with a test that fails without it. A refactor must not change results.
3. Test what the change can reach. While you work, run the tests of the code you touched; GitHub runs the rest once.
   After a correction, repeat only what it can affect.
4. Read the whole diff, then merge your own pull request when `gate` passes on its final commit. Nobody else has to
   approve it. Only a change that can delete history for good, that writes to live game or service files in a new way,
   or that changes the objective or the foundations of the model first gets one [independent review](REVIEW.md).
5. When a correction causes a new failure, or the same part fails twice, take that part out or make it smaller. If it is
   what Chris asked for, stop and recommend the smallest version that works. Another round is not the default.

Prose in Markdown may go straight to master after `python tools/changed_parts.py --test docs`. Never force a push.

## Getting it into the game

Merging installs nothing. Both PCs follow the `release` branch, and the PC service installs what it finds there. The agent
that built a change releases it when it is worth a `/reload` ([how](workflow/PC.md#release-and-restore)). Nobody deploys
by hand.

## Checks

Use Python 3.11 with `requirements.lock` and `requirements-dev.lock`.

| Change | Run |
|---|---|
| Markdown only | `python tools/changed_parts.py --test docs` |
| Addon Lua | `python tools/changed_parts.py --test addon`, `luacheck addon`, `python tests/measure_scenarios.py` |
| Python | the tests of the changed code, `ruff check .`, `mypy`; the whole suite is `--test full` |
| `research/` | `python -m unittest discover -s research/tests` |

## Reporting and writing

- Lead with the result or the decision needed, in a few plain sentences. Say what was measured, what is a guess and what
  was not checked. "Merged", "installed" and "seen in game" are three different things.
- Give a finishing time only from measured run times.
- In docs, comments, commits and game text, use literal words and full sentences: no metaphors, marketing adjectives,
  stacked hedges, emoji or chains of dashes. Comments explain why and give units and game facts. History belongs in git
  and the changelog, which says what changed for the player.
- Put unfinished work in the [handoff](workflow/HANDOFF.md): branch, results and next action.
