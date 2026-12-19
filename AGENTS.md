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
- [config/facts.yaml](config/facts.yaml) is the register of current game facts ([table](docs/facts.md)): each
  entry gives its confidence (A to E), evidence, the code that uses it and what would change it. Read it before
  researching a fact. A change to a registered value updates its entry in the same change and regenerates the
  page with `python pipeline/facts.py`; `tests/test_facts.py` fails otherwise. Dated research is history, kept in
  the [archive](docs/archive/README.md). A citation to `archive validation/<date>.md` points to
  `docs/archive/validation/<date>.md`. Use the register for current values.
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
10 and 19 December 2026. Ask before changing a standing rule or gameplay goal. Make routine technical decisions within the assignment.

Workflow:

- Chris chooses the research question, scope and stopping point. Answer questions directly. Investigate
  read-only when asked. Codex may diagnose and suggest directions. Evaluate suggestions independently.
- For an explicit implementation assignment, follow the [coordinator guide](workflow/COORDINATOR.md).
  Complete the assigned change, checks, required review and corrections, merge when eligible, report and stop.
  Keep one interactive assignment open at a time. Use only the work needed to complete it correctly.
  There is no fixed assignment budget or implementation pacing. Monitor and report usage. Apply capacity
  and pacing checks only when launching a reviewer, including fallback. Save progress and consult Chris
  if costs become unexpectedly high, attempts repeatedly fail or the scope must grow. Never enable paid
  usage without explicit permission.
- Keep recurring development disabled. A resume, old assignment, roadmap entry or available budget grants
  no authority to start work. While paused, do not reserve, dispatch, review or resume development.
- Merge your own pull request into `master` after the `gate` check passes, you have reviewed the diff yourself and,
  on the full route (see "Fixing bugs"), the [independent review](REVIEW.md) found no failure left open. Report what
  was merged afterwards. Don't post approval requests for merges.
- Don't pull or deploy on the PC by hand. The PC service (`pipeline/fpl_service.py`) installs master after `gate`
  passes on it, and rebuilds the tables. Check `inputs/auto/last-update.md` to see what is installed.
- Run commands on Chris's PC yourself through Remote Control. Don't hand him PowerShell to paste.
- While waiting on a PC job or review, do only independent work within scope.
  When you start a job on the PC or wait on a review, record it in
  the same step with the task you do meanwhile: `python tools/pending_jobs.py add "<job>" --meanwhile "<task>"`.
  Claude Code's Stop hook (`.claude/settings.json`) refuses to end a turn while a recorded job is open, until you
  mark it `done`, or record with `idle` why nothing independent is left (one stop per reason). Codex has no hook and
  follows the same rule by hand. Chris asked for this on 18 December because threads went quiet during score builds.
- Run at most two agent threads at a time, each on its own branch and files.
- Batch addon releases: collect Lua changes into one version per play session rather than one per pull request,
  so the in-game checks cover a stable build. Read the TOC version on master just before merging a Lua change.
- A refactor must not change results. Compare the outputs of the changed functions, or the generated tables, on
  the same inputs with `PYTHONHASHSEED=0` and `TZ=America/New_York`, and say in the pull request which you ran.
- A change to the model or the simulator reports the [accuracy benchmark](#accuracy-benchmark) table in its pull
  request. A result worse than the benchmark's tolerance fails CI; fix it, or update the baseline in the same
  pull request and say why the new number is correct.
- Use the [roadmap](ROADMAP.md) for context. Report unrelated findings to Chris and stop at the agreed boundary.
  Don't spend work on the review score or on rotation differences smaller
  than the measured simulator error.

Advice and scores:

- The objective is weighted, not a strict filter: survival (lowest health with the group healer modeled, then
  the healer's and group's burden), then threat, then damage, with weights justified by data.
- Never blank or withhold a gear score or rotation advice because of a new item, a level up or stale inputs.
  Show the value from the cumulative model and refine it at the next reload, logout or background refresh.
- Recommend a mana set only if survival and threat stay within the simulator's error margins relative to
  worn gear. Use the conservative limits in `model/gear_limits.py` for both checks.
- Smelting Pants (item 5199) are for smelting only. Keep them out of combat upgrades and sets.
- Gear scores penalise armor of another class's type to avoid taking other players' loot: cloth very heavily,
  leather heavily, mail less. This is a loot rule, not a stat effect.
- Model every item effect, proc and conditional bonus in the Forever item database. For an unknown proc rate use
  the spell's own data (PPM on Wowhead's Forever pages) first, then other simulators, then the family default;
  refine it from the logs and widen the score's margin by the rate's uncertainty.
- Saving long cooldowns for bosses is Chris's habit, not a constraint: choose cooldown and trinket use over whole
  runs ([roadmap](ROADMAP.md) milestone 3). Until that replaces it, boss profiles count a use effect as ready on
  the share of boss pulls `model/item_effects.BOSS_READY` gives.
- On a boss with adds, Seal of the Crusader goes on the boss only, then Judgement, then Seal of Fury.
- Assume Power Word: Fortitude in group advice (Chris groups with a priest).
- Chris keeps Pursuit of Justice for movement. Talent advice may show its cost but doesn't remove it.
- Chris rarely drinks between pulls and recovers mana with Seal and Judgement of Wisdom on single targets. This is
  an observed habit: model it as his play and test it against drinking.
- Treat any other observed habit the same way: a hypothesis to test unless Chris states it as a preference or a
  constraint.

Sources:

- Use only Forever sources for game values: Wowhead's `/forever` tooltips and database, the Forever client,
  Chris's own combat logs and SavedVariables, wowsims/forever's evidence files and game data, and public Warcraft
  Logs Forever reports counted by our own scripts (Chris, 19 December 2026). Retail and classic wikis are not
  sources for Forever values.
- External sources inform game mechanics only: rates, cooldowns, coefficients, damage ranges and enemy values.
  Chris's cumulative encounter history, group, healer and gameplay preferences stay the basis of his advice; for a
  dungeon he hasn't visited, external evidence may shape the first-visit projection until his own pulls replace it.
- Keep Warcraft Logs research on the PC: authenticated requests run there through Remote Control with the retail
  analyzer's credentials, which are never printed, committed or sent to cloud sessions, and a study stops at 40% of
  the shared hourly allowance. Report codes, character names and raw events stay off GitHub; the repository records
  aggregate counts with players, reports, dates and build range.
- Say whether a count replicates a published selection (wowsims/forever's own reports) or validates on reports it
  never used; only the second is independent. Choose players by their equipment, not by whether the effect fired,
  and keep players with no procs. A Warcraft Logs count reaches confidence B under the rule in
  [config/facts.yaml](config/facts.yaml); a wowsims/forever number we have not recounted stays C.

Addon:

- Keep the addon's CPU and memory use as low as the features allow, and measure changes with
  `tests/measure_scenarios.py`.
- The addon prints nothing to chat unless `/fpl debug on` is set.
- Support EllesmereUI action bars and panels.
- Show dispellable effects only on the addon's own frames. `CleanseOverlay.lua` makes its own `AuraContainer`
  frames over the Cleanse button and colours them by dispel type, as EllesmereUI does on its raid frames. Never
  write to, hook or reparent Blizzard's frames: the earlier cue (`Dispel.lua`) wrote to them and tainted them.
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

- Check `git status --short --branch` and `git worktree list` before editing, and read the
  [handoff](workflow/HANDOFF.md) for unfinished work. Two agents never edit the same files at once.
- Before committing, inspect `git diff --cached` and name the implementing agent in the commit body.
- Keep local game logs, SavedVariables and generated `inputs/` data out of commits and review packets: the repository
  is public. Tests use the anonymised fixtures under `tests/fixtures/`.

## Fixing bugs

In December five model pull requests took 18 review rounds and 15 to 122 minutes from opening to merge, and most
repeated rounds found bugs that the previous fix had introduced. A review itself takes about 4 minutes; the time went
into waiting and repeated fixes. The targets are one or two review rounds, a review that starts within a minute of
the pull request opening, and small changes merged within 15 minutes.

- Launch the review as soon as the pull request opens. Never hold it back for a timing or score build: those run
  beside the review or later.
- Only failures block a merge. Fix a suggestion in the same pull request only when it takes minutes and needs no new
  mechanic; otherwise record it in the [handoff](workflow/HANDOFF.md). After a round with no failure, merge without
  another review.
- One complete mechanic per pull request, branched from master. Don't start a pull request on top of one still in
  review.
- Say in the pull request what it changes in game: which advice, score or display, and on what evidence. Work that
  changes nothing in game takes the light route below or waits behind work that does.
- Pick the route by what the change can affect. Light route: docs, tests, CI, tools, and model or pipeline changes
  whose generated tables come out byte-identical on the staged inputs; these merge on `gate` and your own review of
  the diff, with no independent review and no score build. Full route: a change to the advice, a score or the addon's
  Lua gets the independent review and one before/after score build. A Python change under `model/` or `pipeline/`
  takes the light route only when the before/after build shows identical tables; say so in the pull request.
- A full-route pull request whose every changed file is addon Lua, the TOC, a test or documentation skips the score
  build, because the build runs only Python on config and inputs and can't detect a Lua failure (Chris, 19 December
  2026). The allowlist is `score_safe` in `tools/changed_parts.py`, and CI's `changes` job prints the verdict; any
  other file keeps the comparison, and so does any doubt. Independent review, the full suite, ruff, luacheck,
  `tests/measure_scenarios.py` and the applicable in-game self-checks still apply. Lua that changes live advice,
  score display or combat cues ships with a regression test that runs the changed behaviour (`tests/change_guard.py`
  refuses Lua without a test change). Lua that changes what the addon records is checked against the pipeline's
  readers (`test_addon_records.py`, `test_fpl_export.py`, the self-check tests); the verdict names those files.
- Run before/after score comparisons locally on the PC with `tools/score_compare.py` and the same staged
  inputs for both commits. Keep the stage and output under the ignored `inputs/local-comparisons/` folder.
  Keep logs, saves, generated tables and private comparisons off GitHub and out of cloud sessions.
  Report only aggregate changes and anonymised examples on pull requests. Run from the main checkout with
  `python tools/score_compare.py --stage inputs/local-comparisons/stage --out inputs/local-comparisons/PR-HEAD BASE HEAD`
  using the exact base and head revisions and a separate output folder for each comparison.
- Write the test first. A bug fix starts with a test that fails on the current code; say in the commit or pull
  request that it fails without the fix. This includes every failure a review reports.
- A change to a simulator, scoring or data-format mechanic ships with tests of its invariants before the pull request
  opens: unrelated events (an extra wake) leave every result unchanged; paired trials with and without the change
  differ only by it; a new data format keeps the rows the old one had; a value that a cache stores is rebuilt when
  its inputs change.
- Before pushing a fix, list every reader of each field or function the fix changes and check each one, and look for
  the same kind of bug in the rest of the mechanic, not only the reported case.
- When a part of a pull request keeps failing review, take it out into its own pull request instead of patching it
  again.
- CI refuses a pull request that changes Python under `model/` or `pipeline/`, or Lua under `addon/`, without changing
  a file under `tests/`, unless a commit message has a line `No-test-change: <reason>` (`tests/change_guard.py`).
- Run the before/after score build once per pull request, on the head the review passed.

## Review

Every full-route pull request gets an independent review before it merges, by the rules in [REVIEW.md](REVIEW.md):
Codex (GPT-6.3 Astra, medium effort) reviews Claude's pull requests and Claude (Opus 5.5, medium effort) reviews
Codex's.
For a full-route pull request, the author immediately runs
`sh tools/review.sh <codex|claude> <number> --interactive <task>` on the PC under the assigned task ID.
The launcher checks capacity and can select a fresh reviewer from the author's provider.
See the [budget checks](REVIEW.md#budget-check) and [fallback rules](REVIEW.md#fallback-reviewer).

When you hand over unfinished work, record the branch, revision, test results and next action in the
[handoff](workflow/HANDOFF.md).

## Project checks

- Run `ruff check .` and `luacheck addon` before pushing, and the whole suite
  (`.\.venv\Scripts\python.exe -m unittest discover -s tests`, [setup](tests/README.md#running)) for changes to the
  addon, scripts or model. Report any skips. CI runs all three.
- The [repository standard](docs/repo-standard.md) says where files go and what each document is for.
- Say whether a result comes from the mock client or from the Forever client. The Lua mock accepts calls the client
  refuses in combat (secret values), so an addon change is unverified until a self-check or a save shows it.
- A change to the addon's Lua raises the version in the TOC's `## Version`, the only place it is written (the addon
  reads it at load; `tests/test_version.py`), and gets a changelog heading with that version. A change to the scripts
  or model alone gets a dated changelog heading and keeps the version.
