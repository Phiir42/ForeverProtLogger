# Reviewing a pull request

Every pull request on the full route ([AGENTS.md](AGENTS.md), "Fixing bugs") gets one independent review before it
merges; a light-route change merges on `gate` and the author's own review. The reviewer is a fresh agent of the
other kind, given only the pull request, so it reads the code without the author's reasoning (see "Fallback reviewer"
below when that provider is unavailable):

| Author | Reviewer |
|---|---|
| Claude | Codex, GPT-6.3 Astra at medium reasoning effort |
| Codex | Claude Code, Opus 5.6 at medium effort |

## Launching a review

Run [tools/review.sh](tools/review.sh) in Git Bash on the PC from the main checkout.
Cloud threads use Remote Control. Choose when to request review so the reviewer sees a meaningful
change and the final evidence covers what will merge.

```sh
sh tools/review.sh codex <number>    # Claude's pull request
sh tools/review.sh claude <number>   # Codex's pull request
```

The launcher checks the PC pause and refreshes the requested provider's subscription readings.
It needs a successful reading at most 30 minutes old in the current week and remaining included usage
in the weekly and any applicable five-hour window. No reserve, estimated cost or task registration
applies. A refused check exits with code 3 before starting a reviewer. Never enable paid usage without
Chris's permission.

## Fallback reviewer

Require the other provider with `--no-fallback` for high-risk changes including gameplay objectives
and the PC service, or whenever Chris specifies the reviewer. Otherwise, if the preferred provider
is unavailable the launcher can choose a fresh reviewer from the author's provider after checking
its availability. For an outage the check cannot see, name the fallback provider and use
`--fallback "<reason>"`. The report identifies the model and reason.

A fallback reviewer works independently with the same evidence and failure criteria. A passing
fallback needs no additional review just because availability changes. If no eligible provider can
run, wait for availability. After a reset, continue only the [authorized work](workflow/COORDINATOR.md).
Check for an existing review before launching again.

The script checks out the pull request in `$HOME/CharacterExport-files/Reviews/pr-<number>` and posts the report
on the pull request. The report and log stay under `inputs/review/` in the main checkout. A Codex review takes
about 4 minutes (up to 8 in December). Run it in the background.

The script removes its worktree on exit, including failed reviews and handled interruptions. If the folder
remains, check for a running review and save any edits before running `sh tools/review.sh --cleanup <number>`.
It keeps a checkout whose commit changed and refuses to reuse an existing folder.

The author fixes every failure the report confirms, or answers it on the pull request with the evidence that it is not one, before merging.

Batch confirmed fixes and their regression tests before pushing. A clean review is sufficient. Leave optional
suggestions out of the correction cycle unless they are worth the additional verification. Compare the reviewed
commit with the final head before merging. If an edit changes behaviour materially, including cache validity,
parsing or timer lifetime, get independent review of that change and its effects. For edits that cannot affect
the verdict, explain why the existing evidence still applies. Always check the final diff and applicable gate.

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

## Selecting review checks

The author runs the applicable project suite before pushing. Independently exercise the changed behaviour and
its callers. For a follow-up, read the full diff and earlier findings, then concentrate on the intervening edits,
their consumers and interactions with earlier fixes. For unattended readers, try missing, malformed and older
records through the refresh path, including damaged cache entries. Expand coverage when uncertain. A full suite
already runs the accuracy benchmark and prints the table. Use the standalone command when the required benchmark
has not run on this revision in your review.

Windows Codex can run ordinary tests in its workspace sandbox. Git for Windows starts MSYS even for a local
clone. The sandbox can deny creation of its named objects. For a broad review there, run both commands from
the same checkout with the launcher's Python. The first runs inside the sandbox. Inspect the Git
integration classes and their dependencies before requesting normal command approval for just the second command.

```sh
python .github/windows_tests.py --sandbox
python -m unittest tests.test_fpl_service.Update tests.test_review_script.ReviewScript tests.test_version_faults.Faults tests.test_versions.Install tests.test_version_service.Checkout
```

For focused checks involving one of these classes, request approval only for the needed targets. Never grant standing
access or disable the sandbox. Report both results for a split run. A failed command, a missing Git or shell,
or a skip of a required integration class leaves verification incomplete. Report BLOCKED if you cannot complete
a required check. The regular developer and CI suite still discovers every test.

## Prompt

`tools/review.sh` writes the prompt: the pull request's base and head commits, read REVIEW.md and AGENTS.md first,
report failures with file:line, trigger and effect, then suggestions, then the checks run and what could not be
checked, and change nothing.

## Repeat-bug audit

When Chris requests an audit, the reviewer reads the review comments and reverts of the last 50
pull requests and lists the kinds of bug that came back more than once. For each repeat, propose a test or a CI check, or
a line in this file's failure list when no test can catch it. Implement only the changes Chris assigns.
