# Reviewing a pull request

Every pull request on the full route ([AGENTS.md](AGENTS.md), "Fixing bugs") gets one independent review before it
merges; a light-route change merges on `gate` and the author's own review. The reviewer is a fresh agent of the
other kind, given only the pull request, so it reads the code without the author's reasoning (see "Fallback reviewer"
below when that provider is unavailable):

| Author | Reviewer |
|---|---|
| Claude | Codex, GPT-6.3 Astra at medium reasoning effort |
| Codex | Claude Code, Opus 5.5 at medium effort |

The agent that opens a pull request launches its reviewer as soon as the pull request is open, with
[tools/review.sh](tools/review.sh) on Chris's PC (Git Bash, from `C:\CharacterExport`; a cloud thread runs it
through Remote Control):

```
sh tools/review.sh codex <number>     # Claude's pull request, reviewed by Codex
sh tools/review.sh claude <number>    # Codex's pull request, reviewed by Claude
```

## Fallback reviewer

Cross-provider review is preferred. When the preferred reviewer is unavailable because of subscription pacing, a usage
limit or an outage, a fresh reviewer from the author's own provider may review instead, if that provider's budget
allows it (Chris, 19 December 2026). `tools/coordinator.py status --fresh` decides the budget: a provider whose
`allowed` is zero, or whose reading is missing, is unavailable for this purpose too. The fallback is launched the same
way with the reason:

```
sh tools/review.sh claude <number> --fallback "<reason>"   # Claude's pull request while Codex is unavailable
sh tools/review.sh codex <number> --fallback "<reason>"    # Codex's pull request while Claude is unavailable
```

The fallback reviewer is a new session started by the script: it has no part in the implementation and inherits no
conversation or reasoning from the author, only the pull request, this file and AGENTS.md. It gets the same prompt,
evidence requirements and failure list as a cross-provider review. The posted report's first line names the
reviewer's model and the reason. A fallback review that finds no failure left open satisfies the review requirement,
and no second review is needed when the preferred provider is available again. The coordinator keeps cross-provider
review for a change whose complexity, uncertainty or consequences call for it, and then waits. When neither provider
has the budget, the review waits and other eligible work continues. The fallback never exceeds a provider's budget or
bypasses the pacing checks.

The script checks out the pull request in `$HOME/CharacterExport-files/Reviews/pr-<number>` and posts the report
on the pull request. The report and log stay under `inputs/review/` in the main checkout. A Codex review takes
about 4 minutes (up to 8 in December). Run it in the background.

The script removes its worktree on exit, including failed reviews and handled interruptions. If the folder
remains, check for a running review and save any edits before running `sh tools/review.sh --cleanup <number>`.
It keeps a checkout whose commit changed and refuses to reuse an existing folder.

The author fixes every failure the report confirms, or answers it on the pull request with the evidence that it is not one, before merging.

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
- When an earlier review of the same pull request exists, say for each failure whether a fix made after that review
  caused it. Mark it "Caused by an earlier fix" with the commit. It is a failure of the author's process as well as
  of the code ([AGENTS.md](AGENTS.md#fixing-bugs)), and the repeat-bug audit counts it.
- Check that every failure fixed since an earlier review came with a test that fails without the fix, and that a
  `No-test-change:` reason in a commit message is true.
- List what was run and its result, and what could not be checked (in-game behaviour, the PC's game data).
- Do not edit the branch. The author makes the changes.

## Prompt

`tools/review.sh` writes the prompt: the pull request's base and head commits, read REVIEW.md and AGENTS.md first,
report failures with file:line, trigger and effect, then suggestions, then the checks run and what could not be
checked, and change nothing.

## Repeat-bug audit

Every two weeks, or after 50 merged pull requests, an agent reads the review comments and reverts of the last 50
pull requests and lists the kinds of bug that came back more than once. Each repeat becomes a test or a CI check, or
a line in this file's failure list when no test can catch it.
