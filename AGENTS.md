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
- The advice weighs survival most, then holding threat, then damage
  ([objective](docs/project-vision.md#objective)). Survival covers your lowest health, the healer's work and the
  damage the rest of the group takes, weighted by what each costs the healer on the same pulls
  (`live_encounters.safe_rows`). A new objective or tie-break needs the owner's decision before it changes what the
  game shows.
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

- Chris chooses the work and stopping point. Answer questions directly and investigate read-only unless he
  assigns implementation. Evaluate proposals independently and explain material disagreements.
- For an [assignment](workflow/COORDINATOR.md), choose how to deliver it through checks, required review,
  corrections and eligible merge. Report the result and stop. Ask before expanding scope or continuing after
  repeated failures or unexpected expense. Report unrelated findings without pursuing them.
- Keep recurring development disabled. Continue authorized work after a usage reset unless paused, stopped
  or superseded. A reset, project resume, old thread or spare capacity never authorizes new work.
  Respect explicit pauses and stops. Never enable paid usage without Chris's permission.
- Use only the effort needed. No assignment budgets, usage reserves, registration or waiting logs are required.
  Usage monitoring is automatic. Report unusual consumption or answer requests for usage figures.
- Use parallel agents when useful. Isolate changes by branch and worktree and avoid overlapping edits.
  Respect requests for serial work. Waiting is fine when progress depends on a result.
- Ordinary prose fixes to Markdown can go directly to master after the docs tests and staged diff review.
  Use a separate branch and worktree based on current master, push the reviewed commit with a normal fast-forward
  push, and verify the master gate. Never force a push or update the service checkout by hand. Use a pull request
  for rules, workflow, installation instructions, game facts, generated files, code and any mixed change.
- Merge your own pull request into `master` after `gate` passes, you review the diff and any required
  [independent review](REVIEW.md) has no unresolved failure. Report what merged without asking for approval.
- Run PC commands yourself through Remote Control. Only the PC service installs master and rebuilds tables.
  Check `inputs/auto/last-update.md` for installation. Do not pull or deploy manually.
- Follow the [desktop execution rule](#desktop-execution) for development, testing and review.
- Batch addon releases: Lua changes join one pending version until the game has loaded it, so the in-game checks
  cover a stable version. Merges don't wait for play. The rule is under "Project checks".
- A refactor must not change results. Compare the outputs of the changed functions, or the generated tables, on
  the same inputs with `PYTHONHASHSEED=0` and `TZ=America/New_York`, and say in the pull request which you ran.
- A change to the model or the simulator reports the [accuracy benchmark](#accuracy-benchmark) table in its pull
  request. A result worse than the benchmark's tolerance fails CI; fix it, or update the baseline in the same
  pull request and say why the new number is correct.
- Use the [roadmap](ROADMAP.md) for context. Report unrelated findings to Chris and stop at the agreed boundary.
  Don't spend work on the review score or on rotation differences smaller
  than the measured simulator error.

Advice and scores:

- The objective is a weighted trade-off, not a strict filter (Chris, 21 December 2026): survival (lowest health with
  the group healer modeled, then the healer's and group's burden) weighs most, then threat, then damage, with weights
  justified by data. `live_encounters.select` approximates it: it keeps the orders tied for the best survival, then
  those tied for the most threat net of mana, then picks on damage. Replacing that with weights is a scoring change
  that Chris has to assign.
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
  runs ([roadmap](ROADMAP.md) milestone 3). Gear scores count a long-cooldown use on the share of pulls where a
  rule that knows only the run so far spends it (`model/item_effects.USE_POLICY`, from `pipeline/cooldown_runs.py`).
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
- The addon prints no automatic chat lines unless `/fpl debug on` is set. The one exception is a line saying that the
  addon failed to start, when its own status display can't show it (`Ev.startFailed` in `Events.lua`).
- Support EllesmereUI action bars and panels.
- Show dispellable effects only on the addon's own frames. `CleanseOverlay.lua` makes its own `AuraContainer`
  frames over the Cleanse button and colours them by dispel type, as EllesmereUI does on its raid frames. Never
  write to, hook or reparent Blizzard's frames, because that taints them.
- Advice in combat is display only: no screen reading and no outside programs (Blizzard addon policy).
- Check in-game behaviour with the addon's silent self-checks (`SelfCheck.lua`, read by `pipeline/self_checks.py`)
  instead of asking Chris to test by hand. Keep the short list of what needs him in
  [in-game checks](workflow/IN_GAME_CHECKS.md).

## Desktop execution

Until Chris lifts this preference, Claude and Codex default to the desktop for as much work as possible.
Keep laptop CPU use low. Use the laptop for editing, light checks, monitoring and checks specific to that PC.

- Before starting a heavy command, verify the host. Use Remote Control to run full test suites, simulations,
  log replays, benchmarks, score comparisons and independent reviews on the desktop. Apply this rule to
  delegated work too. Pairing routes automatic builds only. A command started in a laptop shell runs there.
- Verify the desktop has the intended revision and required inputs. Follow the same review, privacy and
  worktree rules there. Use the desktop's main checkout for the review launcher and score comparison.
- Desktop jobs of different pull requests and threads may overlap. Start yours without asking or waiting for
  another thread, unless `inputs/desktop-hold.txt` in the desktop's main checkout names a hold that has not ended.
  Give each job its own worktree and output folder, and leave a score comparison's stage unchanged until every
  comparison reading it ends. Sharing never permits writing live addon tables, histories or service files.
- Look at the CPU load and free memory first. Beside another simulation or table build, set `FPL_SIM_WORKERS=4`
  (a judgement; results don't depend on it) and run below normal priority. Queue your job only if sharing would
  make the work finish later. Reviews and ordinary tests need no queue.
- Timing measurements, installation rehearsals, and a migration with the update that proves it need the desktop to
  themselves. Let the running jobs end, write what you are doing and the Eastern date and time it ends in
  `inputs/desktop-hold.txt`, and delete the file afterwards. A hold past its time has lapsed. Never replace another
  thread's hold before that. A hold doesn't pause the PC service or permit a write to a live installation.
- If desktop access, tools or inputs are missing, continue light work and tell Chris what is blocked.
  Ask before running a heavy job on the laptop. Never start overlapping heavy jobs there.
  Keep required checks and each PC's automatic installation tests enabled.

## Accuracy benchmark

`tests/accuracy_benchmark.py` scores the simulator on fixed evidence: the replay fixture's Maraudon pulls of
14 December replayed with the casts Chris made, and the same pulls predicted as a first visit from the history
recorded before that session (`tests/fixtures/benchmark/`, written by `tests/make_benchmark_fixture.py`).
The full suite runs `tests/test_accuracy_benchmark.py` against `tests/fixtures/benchmark/baseline.json`.
It fails when a score gets worse by more than its tolerance. The full suite prints the table.
Use its output for the same revision or run `python tests/accuracy_benchmark.py` separately.
Add `--update` to rewrite the baseline when a change is meant to move a score.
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

- Keep each pull request focused and branch from master. Explain the effect in game and its evidence.
  Address confirmed failures. Suggestions do not block merge. Record substantive follow-ups in the handoff.
- Use the light route for docs, tests, CI and tools. Model or pipeline changes qualify only when the staged
  comparison shows byte-identical tables and the change otherwise needs no independent review.
- Use the full route for advice, scores, addon Lua and high-risk changes such as PC service behaviour.
  Obtain independent review and compare scores where required. Run them together as
  [REVIEW.md](REVIEW.md#when-to-request-review) describes. If the route is uncertain, use the full route.
- A full-route pull request whose every changed file is addon Lua, the TOC, a test or documentation skips the score
  build, because the build runs only Python on config and inputs and can't detect a Lua failure (Chris, 19 December
  2026). The allowlist is `score_safe` in `tools/changed_parts.py`, and CI's `changes` job prints the verdict; any
  other file keeps the comparison, and so does any doubt. Independent review, the applicable suite, ruff, luacheck,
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
- Before coding, work out which outcomes the change must bring about or keep, who reads each value or state it touches,
  and which inputs, states or failures can combine. Before requesting review, try to break the change with tests that
  run those cases and check the outcomes ([cases to cover](REVIEW.md#cases-to-cover)). Check other code that answers
  the same question and any comment that admits an assumption. Say in at most three lines of the pull request what the
  cases cover and leave out. Keep this in proportion: a change with one path and no new state needs only its usual
  tests.
- Treat a correction as new code. Name the cause of the failure, test its related cases, what was valid before and the
  consumers of what the correction changes, and run the cases of the earlier corrections with it. Prefer removing the
  faulty decision to adding a guard or another recovery path. Put added scope in its own commit and examine it as new
  work. If the same cause fails again, change the structure that allows it, and ask Chris when that needs more scope.
- CI refuses a pull request that changes Python under `model/` or `pipeline/`, or Lua under `addon/`, without changing
  a file under `tests/`, unless a commit message has a line `No-test-change: <reason>` (`tests/change_guard.py`).
- Ensure comparison evidence covers the final change. Reuse results when later edits cannot affect the
  comparison and explain why. Repeat the comparison if its inputs or behaviour may have changed.

## Review

Use the [review launcher and fallback rules](REVIEW.md) on the PC for each full-route review.
A clean independent review suffices unless later edits materially affect the reviewed behaviour.

When you hand over unfinished work, record the branch, revision, test results and next action in the
[handoff](workflow/HANDOFF.md).

## Project checks

- Use Python 3.11 and the [test setup](tests/README.md#running). Check the entire change against master before
  pushing. On the full route the focused checks come before the push, and the suite may run beside the review.
  Run `python tools/changed_parts.py --test docs` for Markdown alone. For addon changes with only the tests
  listed in `tools/changed_parts.py` and Markdown, run `python tools/changed_parts.py --test addon`.
  Run `python -m unittest discover -s tests` for other changes and whenever uncertain. Report any skips.
- Run `ruff check .` for code, both mypy platforms for Python, and `luacheck addon` and
  `python tests/measure_scenarios.py` for addon changes. Line length and complexity findings are advisory.
  Keep failing tests, the benchmark, score comparisons and independent reviews wherever required above.
- Batch related fixes. Merge once the applicable checks and review pass for the final head. CI verifies the tested
  parents and tree on master before reusing results. The PC service still waits for the master gate and checks each
  installation. Use the manual diagnostics workflow for coverage and Python 3.13 compatibility when changing
  dependencies or investigating a regression. See [CI selection](docs/repo-standard.md#linting-and-tests).
- The [repository standard](docs/repo-standard.md) says where files go and what each document is for.
- Say whether a result comes from the mock client or from the Forever client. The Lua mock accepts calls the client
  refuses in combat (secret values), so an addon change is unverified until a self-check or a save shows it.
- The TOC's `## Version` is the only place the version is written (the addon reads it at load;
  `tests/test_version.py`). A change to the addon's Lua joins the version on master and adds its entries under that
  version's changelog heading, unless the game has already loaded that version; then it raises the version and adds
  the new heading. Just before merging, read master's TOC and the line at the top of `inputs/auto/in-game-checks.md`
  on the PC, which says whether the installed version was loaded in game. A version the line doesn't name has not
  been installed, so it is still pending. A change to the scripts or model alone gets a dated changelog heading and
  keeps the version.
- Each self-check names the build that ran it. `tools/deploy.ps1` writes the commit it installs from into the
  installed TOC as `## X-Build` (with `-modified` when the checkout's addon folder differs from it), and the session
  and pull rows of `SelfCheck.lua` record it with the version. `/fpl status` shows it.
