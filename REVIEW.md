# Reviewing a pull request

Every pull request into `master` gets one independent review before it merges. The reviewer is a fresh agent of the
other kind, given only the pull request, so it reads the code without the author's reasoning:

| Author | Reviewer |
|---|---|
| Claude | Codex, GPT-6.3 Astra at medium reasoning effort |
| Codex | Claude Code, Opus 5.5 at medium effort |

The author starts the review on Chris's PC through Remote Control, gives the reviewer the prompt below with the pull
request's number, and posts the reviewer's report as a comment on the pull request. The author fixes every failure
the report confirms, or answers it in a reply with the evidence that it is not one, before merging.

## What counts as a failure

A finding is a failure when the change can cause one of these. Everything else is a suggestion, and suggestions do
not hold up a merge.

1. Wrong advice in game: the rotation panel, the prep list or a gear score shows something the model, the logs or a
   rule in [AGENTS.md](AGENTS.md#owners-standing-rules) says is wrong, or shows nothing where it should show a value.
2. A Lua error, a blocked action or taint in combat, or a write to a Blizzard frame.
3. Stale or wrong tables installed: the PC service installs a table built from old inputs, from a commit that failed
   its tests, or that the installed addon cannot read.
4. A result that changes when the pull request says it does not (a refactor), or an accuracy benchmark score that
   gets worse without a reason stated in the pull request.
5. A broken unattended path: the service, the refresh or the deploy stops, loops or needs Chris to fix it by hand.
6. Private data in a commit: game logs, SavedVariables, `inputs/` data, account names or real names. The repository
   is public.

## What the reviewer does

- Read the diff and the code it calls. Run the tests the change touches, `ruff check .` and `luacheck addon` when Lua
  changed. Run the accuracy benchmark (`python tests/accuracy_benchmark.py`) when `model/` or the simulator's inputs
  changed.
- Report each failure with its file and line, the input or situation that triggers it, and what happens. A failure
  with no file and line, or no way to trigger it, is a suggestion.
- List what was run and its result, and what could not be checked (in-game behaviour, the PC's game data).
- Do not edit the branch. The author makes the changes.

## Prompt

```
Review pull request #N of Phiir42/ForeverProtLogger (base master). Read REVIEW.md and AGENTS.md first. Report
failures as REVIEW.md defines them, each with file:line, the triggering input and the effect, then suggestions,
then the checks you ran with their results. Do not change the branch.
```

## Repeat-bug audit

Every two weeks, or after 50 merged pull requests, an agent reads the review comments and reverts of the last 50
pull requests and lists the kinds of bug that came back more than once. Each repeat becomes a test or a CI check, or
a line in this file's failure list when no test can catch it.
