# Independent review

Most changes merge on `gate` and the author's own reading of the diff. That lets some faults through, and they are fixed
afterwards. Three kinds of change get one independent review first, because a mistake there can't be undone or would
quietly bend all later advice:

1. **History.** Code that deletes, replaces, converts or prunes recorded histories, saves or archives, when a mistake
   would lose data that exists nowhere else.
2. **Live files.** A new or changed way of writing to the game folder or of starting, stopping or replacing the PC
   service. An ordinary addon change that the existing service installs is not one.
3. **Foundations.** The objective that chooses advice (what counts as better, and the order or weight of survival, threat
   and damage), or the core rules of the simulator that every result rests on. A new measured value, item, proc, label
   or cue is not one.

If you can't tell whether a change is one of these, ask what the worst mistake would do. If a revert and the next refresh
would repair it, no review is needed.

## Getting one

Ask a fresh agent that hasn't seen your reasoning, preferably of the other kind: Codex (GPT-6.3 Astra, medium effort)
for Claude's work and Claude (Opus 5.6, medium effort) for Codex's. A fresh agent of your own kind is fine when the other
has no included usage left. Give it the pull request, this page and a separate worktree at the pull request's head. Ask
for it once the tests pass and you plan no more edits.

## What the reviewer does

- Look for ways the change can cause one of the failures below. Read the code it calls and the code that reads its
  results. Try the case that worries you: a stop halfway, a missing, damaged or older file, a refused call, the version
  before the change running beside it.
- Run tests on a PC only through [protected_run.py](workflow/PC.md#keep-tests-away-from-live-files). Whatever installs,
  or starts or ends processes, runs on GitHub's Windows machines. Never work around a refused command; say what stays
  unverified.
- Report each failure with file and line, what triggers it and what happens. Anything else is a suggestion and does not
  hold up the merge. Say what you ran and what you could not check. Don't edit the branch.

A failure is one of these:

- recorded data is lost, or a live file is written that shouldn't be;
- the service, the refresh or the installation stops and needs Chris to repair it;
- the game shows wrong advice, or none, where the model, the logs or the [advice rules](docs/advice-rules.md) give another;
- a Lua error, a blocked action or a write to a Blizzard frame;
- private data in a commit.

## Afterwards

Fix the confirmed failures together, each with a test, and post the report and your answers on the pull request. Then
merge on `gate`. Ask for a second look only when a fix changed the risky part itself. If that finds another failure, take
the part out or tell Chris; don't start a third.
