# Rules for advice, scores and evidence

Read this before changing or explaining the rotation advice, gear scores, model, simulator or a game value. Chris's
decisions here are standing rules: ask before changing one.

## Evidence

- Each rule and constant states its source where it is defined: a log measurement with its sample size, a
  tooltip or game file, a formula, or a judgement named as one. A value without a source is a fault to fix,
  and a comment marks it as unmeasured until then.
- [config/facts.yaml](../config/facts.yaml) is the register of current game facts ([table](facts.md)): each
  entry gives its confidence (A to E), evidence, the code that uses it and what would change it. Read it before
  researching a fact. A change to a registered value updates its entry in the same change and regenerates the
  page with `python pipeline/facts.py`; `tests/test_facts.py` fails otherwise. Dated research is history, kept in
  the [archive](archive/README.md). A citation to `archive validation/<date>.md` points to
  `docs/archive/validation/<date>.md`. Use the register for current values.
- The advice weighs survival most, then holding threat, then damage
  ([objective](project-vision.md#objective)). Survival covers your lowest health, the healer's work and the
  damage the rest of the group takes, weighted by what each costs the healer on the same pulls
  (`live_encounters.safe_rows`). A new objective or tie-break needs the owner's decision before it changes what the
  game shows, and an [independent review](../REVIEW.md) before it merges.
- The enemy and the fight a calculation assumes come from all recorded pulls weighted toward the current
  level (`pipeline/rotation_cumulative.py`), never from the newest run or export alone. State the sample.
- Every pull you survived in which each enemy died counts in the ordinary estimates, however large it was
  (`kill_records.repair_wins`). A pull you died in never does, because its record stops at your death. It stays in
  the history with `died` set and, under `lost`, the damage, heals, casts and deaths that a study of safety, the healer
  or a cooldown rule needs (Chris, 24 December 2026).
- Check a formula against the logs before it decides advice, and record the comparison in
  [parser validation](parser-validation.md). When two orders differ by less than that error, they are
  tied, and the tie goes to the documented rule.
- A change to an ability order ships with the report's table of what each ability is worth, and its
  consistency check passes. Show the owner lists in the order the abilities are cast.

## Advice and scores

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
  runs ([roadmap](../ROADMAP.md) milestone 3). Gear scores count a long-cooldown use on the share of pulls where a
  rule that knows only the run so far spends it (`model/item_effects.USE_POLICY`, from `pipeline/cooldown_runs.py`).
- On a boss with adds, Seal of the Crusader goes on the boss only, then Judgement, then Seal of Fury.
- Assume Power Word: Fortitude in group advice (Chris groups with a priest).
- Chris keeps Pursuit of Justice for movement. Talent advice may show its cost but doesn't remove it.
- Chris rarely drinks between pulls and recovers mana with Seal and Judgement of Wisdom on single targets. This is
  an observed habit: model it as his play and test it against drinking.
- Treat any other observed habit the same way: a hypothesis to test unless Chris states it as a preference or a
  constraint.

## Sources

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
  [config/facts.yaml](../config/facts.yaml); a wowsims/forever number we have not recounted stays C.

## Changes to the model or simulator

- Report the [accuracy benchmark](#accuracy-benchmark) table in the pull request. A result worse than the tolerance
  fails CI: fix it, or update the baseline in the same pull request and say why the new number is correct.
- Test the invariants before opening the pull request: an unrelated event (an extra wake) changes no result, paired
  trials differ only by the change, a new data format keeps the old rows, and a cached value is rebuilt when its inputs
  change.
- Don't spend work on rotation differences smaller than the measured simulator error.

## Score comparison

`tools/score_compare.py` builds the gear scores for two commits on the same inputs and lists what moved. Run it when a
change to the model, the scoring code or `config/` moves scores and you need to see which, or should leave them alone and
the tests can't show that. A change that should leave them alone must come out byte-identical. Say in the pull request
what moved. It doesn't cover rotation or advice orders.

Run it on the desktop from the main checkout, with the same staged inputs for both commits and a new output folder.
Report only aggregate changes and anonymised examples.

```sh
python tools/score_compare.py --stage inputs/local-comparisons/stage --out inputs/local-comparisons/PR-HEAD BASE HEAD
```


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
