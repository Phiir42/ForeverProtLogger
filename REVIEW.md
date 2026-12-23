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
Cloud threads use Remote Control.

```sh
sh tools/review.sh codex <number>    # Claude's pull request
sh tools/review.sh claude <number>   # Codex's pull request
```

The launcher checks the PC pause and refreshes the requested provider's subscription readings.
It needs a successful reading at most 30 minutes old in the current week and remaining included usage
in the weekly and any applicable five-hour window. No reserve, estimated cost or task registration
applies. A refused check exits with code 3 before starting a reviewer.

## When to request review

Request review as soon as the pushed commit is one you would merge if every remaining check passed. The new and changed
tests, the tests of the code that reads the changed values, your [cases to cover](#cases-to-cover) and the linters
pass, you have read the whole diff, and no edit is planned. If a result still has to settle a choice in the change,
such as a constant, the route or a new benchmark baseline, get that result first. A change to the PC service is
rehearsed first, as "Cases to cover" says. Check that the change is
[one fault or one mechanism](AGENTS.md#scope-and-stopping).

Start the remaining checks on that commit at the same time as the review: the full suite with the accuracy benchmark,
the score comparison and CI. Don't wait for one to start another, and don't push while they run. The
[desktop rule](workflow/PC.md#desktop-execution) says when desktop jobs can share the PC.

If the review or a check finds a failure that needs an edit, stop your own checks whose results the edit will
invalidate and let the review finish, so that one correction covers everything found. Renew on the new commit each check
and review that the edit could affect. Every required result must hold for the commit that merges.

## Fallback reviewer

Require the other provider with `--no-fallback` for high-risk changes including gameplay objectives
and the PC service, or whenever Chris specifies the reviewer. Otherwise, if the preferred provider
is unavailable the launcher can choose a fresh reviewer from the author's provider after checking
its availability. For an outage the check cannot see, name the fallback provider and use
`--fallback "<reason>"`. The report identifies the model and reason.

A fallback reviewer works independently with the same evidence and failure criteria. A passing
fallback needs no additional review just because availability changes. If no eligible provider can
run, wait for availability. Check for an existing review before launching again.

The script checks out the pull request in `$HOME/CharacterExport-files/Reviews/pr-<number>` and posts the report
on the pull request. The report and log stay under `inputs/review/` in the main checkout. A Codex review takes
about 4 minutes (up to 8 in December). Run it in the background.

The script removes its worktree on exit, including failed reviews and handled interruptions. If the folder
remains, check for a running review and save any edits before running `sh tools/review.sh --cleanup <number>`.
It keeps a checkout whose commit changed and refuses to reuse an existing folder.

The author fixes every failure the report confirms, or answers it on the pull request with the evidence that it is not one, before merging.

Batch confirmed fixes and their regression tests before pushing. After a second review with confirmed failures, make the
change smaller before a third, as [scope and stopping](AGENTS.md#scope-and-stopping) says.

A clean review is sufficient. After one, leave
optional suggestions for a later change and reopen the pull request only for a confirmed failure. Compare the reviewed
commit with the final head before merging. If an edit changes behaviour materially, including cache validity,
parsing or timer lifetime, get independent review of that change and its effects. For edits that cannot affect
the verdict, explain why the existing evidence still applies. Always check the final diff and applicable gate.

## What counts as a failure

A finding is a failure when the change can cause one of these. Everything else is a suggestion, and suggestions do
not hold up a merge.

1. Wrong advice in game: the rotation panel, the prep list or a gear score shows something the model, the logs or a
   rule in the [advice rules](docs/advice-rules.md) says is wrong, or shows nothing where it should show a value.
2. A Lua error, a blocked action or taint in combat, or a write to a Blizzard frame.
3. Stale or wrong tables installed: the PC service installs a table built from old inputs, from a commit that failed
   its tests, or that the installed addon cannot read.
4. A result that changes when the pull request says it does not (a refactor), or an accuracy benchmark score that
   gets worse without a reason stated in the pull request.
5. A broken unattended path: the service, the refresh or the deploy stops, loops or needs Chris to fix it by hand.
6. A test or check that can write to the live addon folders, histories, configuration or service state.
7. Private data in a commit: game logs, SavedVariables, `inputs/` data, account names or real names. The repository
   is public.

## What the reviewer does

- Read the diff and the code it calls. Run the tests the change touches, `ruff check .` and `luacheck addon` when Lua
  changed. Run the accuracy benchmark (`python tests/accuracy_benchmark.py`) when `model/` or the simulator's inputs
  changed.
- List the changed behaviours and their readers before testing them. After confirming a failure, try the same cause on
  related operations, inputs and readers, then finish the list. Group failures by cause and name any listed behaviour
  you did not test.
- Follow up every test or probe result that differs from what you expected. Report it as a failure or a suggestion, or
  explain it in one line.
- Report each failure with its file and line, the input or situation that triggers it, and what happens. A failure
  with no file and line, or no way to trigger it, is a suggestion.
- When an earlier review of the same pull request exists, name for each failure the earliest revision that the
  evidence supports, and say whether you ran the trigger there or read the code. Then give one origin:
  "Present in the first revision", "Incomplete correction" (name the earlier failure), "Caused by an earlier fix" (name
  the commit), "Came with added scope" (name the commit), "On master already" or "Uncertain". Use "Uncertain" rather
  than a long search. The repeat-bug audit counts these.
- Check that each test added for a failure since the last review fails without its fix, and that a `No-test-change:`
  reason in a commit message is true. Tests an earlier review checked this way only need to pass.
- List what was run and its result, and what could not be checked (in-game behaviour, the PC's game data).
- Do not edit the branch. The author makes the changes.

## Cases to cover

The author picks from these before requesting review and the reviewer uses them to look for gaps. Take the cases the
change can reach, and combine two only where they can affect each other.

- **Addon:** each answer the game can give (present, late, partial, missing, secret) with each arrangement of the
  slots, bars or units involved. Follow the result to every place that shows or saves it, including the PC's readers.
- **Model and scoring:** paired trials with and without the change; zero, cap and boundary values; each profile or
  level band it touches. Python and Lua agree, caches rebuild and unrelated results stay identical.
- **Unattended installation and recovery:** each read, inspection, write, replacement, deletion and process exit
  failing once and failing every time; a stop between steps; records that are missing, cut short, `null`, `[]`, wrongly
  typed, not UTF-8 or in an older format. When the owner of shared results changes, let the previous owner go on or
  start late, up to its last write. Run the tests beside an installed version as well as in a clean checkout.

Check the outcome, not only that no error appears: one service runs, the next ordinary update installs, and every
history entry is still there. A refresh that goes on after losing history has failed.

A change that rejects, removes, replaces or stops something also needs the opposite cases: valid input that it must
still accept, data that it must keep, and a process that survives and acts later. A check of a file must agree with the
code that reads it. A question that got no answer, such as a refused process listing, is unknown and never success. A
fallback or recovery route meets the same conditions as the normal route, such as the passed `gate` and the right to
publish. A setup that fails leaves the working installation able to go on.

Before requesting review of a change to how the PC service starts, stops, installs or hands over, rehearse the changed
steps with a disposable checkout, data folder and scheduled task on GitHub's Windows machines, as the
[PC rules](workflow/PC.md#keep-tests-away-from-live-files) say. The stand-ins in the tests don't show what Windows does
with real tasks and processes.

## Selecting review checks

The author runs the applicable project suite on the same commit, possibly while you review. Independently exercise
the changed behaviour and its callers. For a follow-up, read the full diff and earlier findings, then concentrate on
the intervening edits, their consumers and interactions with earlier fixes. For unattended readers, try missing,
malformed and older records through the refresh path, including damaged cache entries. Expand coverage when
uncertain. A full suite already runs the accuracy benchmark and prints the table. Use the standalone command when
the required benchmark has not run on this revision in your review.

Windows Codex can run ordinary tests in its workspace sandbox. Git for Windows starts MSYS even for a local
clone. The sandbox can deny creation of its named objects. For a broad review there, run both commands from
the same checkout with the launcher's Python. The first runs inside the sandbox. Inspect the two integration
classes and their dependencies before requesting normal command approval for just the second command.
On Chris's desktop, use the result of GitHub's Windows job on the same commit for the second command until he decides
whether that approval stays ([handoff](workflow/HANDOFF.md#reviewer-tests-outside-the-sandbox-23-december-2026)).

```sh
python .github/windows_tests.py --sandbox
python -m unittest tests.test_fpl_service.Update tests.test_review_script.ReviewScript
```

For focused checks involving either class, request approval only for the needed targets. Never grant standing
access or disable the sandbox. Report both results for a split run. A failed command, a missing Git or shell,
or a skip of a required integration class leaves verification incomplete. Report BLOCKED if you cannot complete
a required check. The regular developer and CI suite still discovers every test.

## Checks the environment blocks

A sandbox can refuse clones, shells, links or process control. Do not work around a refusal or ask for wider access.
The one-command approval described above is part of the policy, and a refused approval is final for that review.

- Give the exact command, the error and the behaviour that stays unverified. Show with a separate probe that the
  environment causes the failure. A test failure without that evidence is an unexpected result to follow up.
- Use the refusal as a case: read what the changed code does when the same call is refused on the PC. Code that takes
  a refused call for success is a failure.
- Finish everything else, then report BLOCKED with the failures found.

A BLOCKED review is not a clean review. The author runs each blocked command on the reviewed commit where it can run: a
disposable checkout on the desktop within the [PC rules](workflow/PC.md#keep-tests-away-from-live-files), or GitHub's Windows job when it ran those tests on that commit. Post the command,
commit, place, counts and skips on the pull request. Every blocked test must run and pass there before merging. A skip
leaves it blocked, and a failure counts like one the review reported. Passing tests settle only what they cover. Behaviour that the
reviewer could not judge, and that no such run covers, still needs independent review.

## Prompt

`tools/review.sh` writes the prompt: the pull request's base and head commits, read REVIEW.md and AGENTS.md first,
list the changed behaviours first, look for related cases after each failure, follow up unexpected results, report
failures with file:line, trigger, effect and origin, then suggestions, then the checks run and what could not be
checked, and change nothing.

## Repeat-bug audit

When Chris requests an audit, the reviewer reads the review comments and reverts of the last 50
pull requests and lists the kinds of bug that came back more than once. For each repeat, propose a test or a CI check, or
a line in this file's failure list when no test can catch it. Implement only the changes Chris assigns.
