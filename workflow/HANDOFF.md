# Project handoff

Use this file when another agent needs to resume unfinished work. Include the
objective, branch or worktree, commit, and any uncommitted paths. Record what
was checked, what remains open, and the next action. Link to the relevant
diff, issue, or project document. Remove the entry when the work is resolved.
See the [shared instructions](../AGENTS.md) for review and test conventions.

## Scrolls and elixirs of one stat, 18 December 2026 (PR 405)

Each single-stat scroll sits in its stat's elixir group (`config/consumables.yaml`; facts
`consumable.armor_scroll_with_elixir`, `consumable.stat_scroll_with_elixir`), and `advice_data.regroup` puts kept
groups back into the current config's groups. Open:

- The Strength, Agility and Intellect pairs come from wowsims/forever only; confirm one in game or in a save.
- Scroll of Spirit IV keeps its own group although Elixir of the Sages also gives Spirit (partial overlap).
- The prep list counts a group as up while any of its buffs is on, so a Protection scroll up hides the stronger
  Elixir of Greater Defense until the scroll ends.

## Rate model retirement, 18 December 2026 (draft PR 406)

Claude thread "Retire the rest of the rate model", stopped at 07:10 UTC for the Codex handoff. Branch
`claude/rate-model-rest`, commit `1c52126`, draft [PR 406](https://github.com/Phiir42/ForeverProtLogger/pull/406),
based on master `ccaf091`. Nothing from it is merged or installed. It is the first part of item 1 under "Repository
audit" below; it does not delete the rate model.

What a traced score build on the staged 18 December inputs still sent to the rate model with measurements present
(`model_modes._unmeasured_swaps` and direct `model()` calls): "Use healing per s", "Use healing per pull", Cursed
Murloc Eye, bare-hands weapon sheets, the gear set search (`gear_sets._plan_samples` and `_PlanScorer`), and
`encounter_scores.aura_effects` and `blessing_effects`. No `general=True` call happens in the build. The PR moves
each of these:

- Simulator sheet values (`pull_init`, `pull_sim._advance`, `pull_incoming._absorb`): `ITEM_HEAL` steady gross
  healing applied to missing health (exact however events split the time), `ITEM_ABSORB` absorb banked per second
  and spent on the next discrete hit, `ITEM_POOL` a use effect's healing banked at the pull's start, `CURSED_EYE`
  Shadow damage on each hit in `pull_attacks.EYE_SOURCES` (restored from PR 403's earlier rounds).
- `gear_trials.ITEM_RATES` measures "Use healing per s", "Absorb per s", "Use healing per pull" and "Cursed Murloc
  Eye hit" (per point of damage per hit); `event_weights._as_measured` prices an eye at the profile's
  `MURLOC_SHARE` through `item_lines.eye_damage`, which keeps each profile's share (the PR 403 review failure).
- `item_effects`: proc heals are gross (`heal_efficiency` removed, also in `ItemEstimate.lua`); absorbs, Bloodclot
  Band's bleed resistance and self damage (as a negative absorb) go to "Absorb per s". The steady heal is a
  judgement: a burst proc overheals more than a steady rate does.
- `gear_trials.bare_hands`: one bare-hands change per band (`bare_sheet`, order played without Holy Strike);
  `event_weights.swaps` adds it to a sheet that `model_modes.weapon_char` made with `UNARMED`.
- `gear_trials` now stores, per measured change, `outcomes` (threat per s, damage per s, damage taken per s, mana
  spent per pull: `OUTCOMES`), `outcome_curves`, `weapon_outcomes` and the reference pulls' values (`reference`).
  `event_weights.outcomes` sums them for a change. `gear_sets` (goals: balanced and survival in Stamina
  equivalents, threat and damage in percent, mana left), `aura_effects` and `blessing_effects` read them;
  `score_tables.add_aura_scores` uses each attacker count's band measurement. The measurement key is
  `event-orders-9`. `covered_pulls` is gone from the gear plans and `/fpl gear` (`ItemScores.lua`).

Checked: the new tests in `test_effect_channels`, `test_sim_invariants` and `test_event_weights` pass; the
simulator ones fail without the simulator change. Not checked: no score build, no accuracy benchmark, no review.
The full suite in the cloud container ended with 3 failures and 83 errors; most errors are Lua test modules that
failed to import there (container setup), the rest are tests that still expect the rate model: `test_gear_sets`,
`test_encounter_scores`, `test_cursed_eye`, `test_item_scores`, the blessing and aura rows, and
`test_complexity` (`test_functions_under_limit`).

Next, in order:

1. Update those tests to the simulator behaviour (gear plan goals have no covered pulls; aura and blessing rows
   need `event_weights` with `outcomes`), and add tests for `event_weights.outcomes` (resistance, curve, weapon,
   bare hands, eye) and for `stat_weights` measuring bare hands without Holy Strike.
2. Raise the TOC version (read master's first; `ItemEstimate.lua` and `ItemScores.lua` changed) with a changelog
   heading.
3. Run the before/after build in the cloud: the private release asset `score-inputs-2026-12-18` on the archive
   repository, unpacked to a stage folder, then `python tools/score_compare.py --stage STAGE --out DIR master
   claude/rate-model-rest` (about 10 minutes for both on 4 cores). A trace wrapper that counts rate model calls
   by caller is a quick check that the build makes none with measurements present.
4. Run `python tests/accuracy_benchmark.py`, open the PR for review (`sh tools/review.sh codex 406` is for Claude
   PRs; Codex taking it over asks for a Claude review), and merge on a clean round.
5. Then delete the rate model in its own PR. Its other readers: `model_modes.run`, `general_weights` and
   `_unmeasured_swaps` (the fallback for a band or channel without a measurement: price it from another band's
   measurement, never blank), `weights_cli.py`, `pipeline/consumable_values.py` (`general=True`),
   `seal_planner.gear_table`, `model/rotation_calibration.py` (used by `rotation_character` and `recorded_casts`
   for the rotation table), `talent_path.py`, `stat_steps`, `resist_mean`, `armor_constant`, `block_response`,
   and the `CHAR`, `FIGHT`, `TALENTS` and `ASSUMPTIONS` defaults (also the test fixtures in `test_pull_sim.mobs`).

## Aura change cost, 18 December 2026 (PR 401)

- `live_encounters.swap_seconds` spreads an aura's gain evenly over the pull. Check that against recorded pulls (the
  gain falls as enemies die) before reading the thresholds as measured break-even times.
- `R.auraSplit` lists the event simulator's picks by pull size before a pull without checking whether another
  paladin already runs one of those auras (`R.bestAura` skips those).
- `pull_rules.AURA_GCD` (1.5 s, hasted like other spells) comes from Chris's observation; measure an aura cast's
  global cooldown in the logs.

## Repository audit, 17 December 2026

Claude thread "Audit the repo and walk Chris through it". Merged: PR 383 (auction prices path), 384 (REVIEW.md,
`tools/review.sh`, AGENTS.md trim, Cleanse rule), 385 (`tests/baseline_guard.py`, `tests/test_owner_rules.py`),
386 (service deploy note), 387 (facts register `config/facts.yaml`), 388 (dated research moved to the private
[archive](https://github.com/Phiir42/ForeverProtLogger-archive)). Earlier handoff sections, including the
17 December overnight report, are in the archive's
[handoff to 17 December](https://github.com/Phiir42/ForeverProtLogger-archive/blob/e25cafe23254c7443f4e072ee9e4335727ea0a67/handoff-to-2026-12-17.md).

Open, in order:

1. Finish retiring the rate model (`model/forever_prot_weights_model.py`, Chris's 17 December approval). Rotation
   advice runs on the event simulator, and gear scores price measured stats, the Retribution Aura, main-hand
   curves, Stacking Stamina and the item effect channels in `gear_trials.ITEM_RATES` on it (`event_weights.swaps`).
   The rate model still does this:
   - "Use healing per s" and "Use healing per pull", bare-hands weapon comparisons and a channel whose trial leaves a
     run unfinished or measures no positive Stamina survival cost (`event_weights.swaps` hands them to
     `model_modes._unmeasured_swaps`). Healing mixes proc heals already discounted by `heal_efficiency`
     (`item_effects._heal`), absorbs and self-damage as negative healing; on the simulator proc heals need gross
     amounts applied to missing health, absorbs a pool, and self-damage hits
     (PR 403 review: an absorb pool built from heals at full health hid hits and Retribution Aura);
   - Cursed Murloc Eye: a band-wide simulator measurement loses each profile's Murloc share, which the gear model
     prices per profile (`tests/test_cursed_eye.py`; PR 403 review). On the simulator it needs the share per
     encounter profile, and `combatlog_pulls`' count of hits that can trigger it should name the same attacks;
   - "Use mana per pull" is measured as one 200-mana step (`gear_trials.MANA_STEP`) and priced linearly; near the
     mana cap an item's own amount (Satchel of Potions: 188) would price it exactly (PR 403 review suggestion);
   - the gear set search (`model/gear_sets.py`: threat-only swaps and the Stamina weight);
   - stat weights when an export has no `event_weights` (`model/encounter_scores.py`), consumable values and the
     `--general` weights (`swap_values(general=True)`);
   - the shield calibration baseline (`model/rotation_calibration.py`) and `gear_trials`' rate rows;
   - defaults that other modules read from `ASSUMPTIONS`, `TALENTS` and `FIGHT` (`fpl_sections`, `fpl_build`,
     `pull_replay`, `gear_trials`, `live_encounters`, `rotation_character`).
   Move each to paired event trials with a before and after score table (Chris, 16 December) and an unchanged
   accuracy benchmark; then move the defaults into register-backed config and delete the module. `talent_path.py`
   goes with its talent fights. Steady enemy damage (`Mob.other_dps`, no live
   trial sets it) is still split-dependent: an extra event changes lowest health with a steady healer rate and the
   group exposure count (`tests/test_sim_invariants.py` leaves it out); make `_continuous_damage` and steady
   healing exact before any trial uses it.
2. Stop `Workarounds.lua`'s per-pull reads only once the register lists, from saves, which fields are plain in
   combat and in instances (Chris, 17 December).
3. Add the remaining game constants to the register (about 100 to 150 in all).
4. Repeat-bug audit every two weeks or 50 pull requests, whichever comes first ([REVIEW.md](../REVIEW.md)).

## Verification

- Compare a new run with the prediction made before it (`pipeline/pull_sim_report.py --validate --swing-check
  --weapon-check --inputs EXPORT`). Lowest-health error was 8.28 points on 30 Alcaz pulls and 4.07 on 11 Maraudon
  pulls; examine sustained gaps in tank healing (Alcaz 101 and 102, Maraudon 21: recorded minimum 0 against
  52.9% simulated).
- `tests/test_fpl_refresh_reliability.py`'s restore test failed intermittently with Windows error 5 on
  `os.replace` during rollback. `generated.replace` now retries renames for 3.1 s; check whether it recurs.

## Open items from review 7, 17 December 2026

Claude merged PRs 315 to 329 for reviews 6 and 7. Master `1c5c2a2` (addon 0.5.144) is installed, and the
service task runs this code since 05:01 UTC. The [review 7 report](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/reviews/review-7-2026-12-17.md) (an independent
Claude agent on master `89f59ad`) scored 7.0/10; PRs 328 and 329 fixed its findings 1, 2, 8, 12 and the docs
drift. These items remain open:

- Typing: `check_untyped_defs` is on by default (`pyproject.toml`); the second mypy override still lists the
  modules where it is off. Remove a module from that list when both platforms pass.
- Complexity: radon grade D fell from 157 functions to 50 overnight on 17 December; sixteen remain above 25, each
  with its maximum in `tests/test_complexity.py`, which runs on pull requests.
- The service installs and uninstalls pip packages in the `.venv` that every worktree shares.
- `tools/deploy.ps1` is tested under pwsh 7; the service runs it with Windows PowerShell 5.1.
- A timeout may leave grandchild processes running on Windows (`fpl_service.run` stops the child only).
- `pipeline/healer_observations.py` names other players' GUIDs (game data, kept so the healer fit works).

How installs work now: a pull request needs the `gate` check (Ubuntu Python 3.11 tests, ruff, mypy or luacheck for
the parts changed). After a merge, master runs the Windows and Python 3.13 tests and coverage when Python changed,
and the PC installs only after `gate` passes on master. The service checks every minute. An addon-only update runs
`ADDON_TESTS` (about 30 s); merge to install measured 5 min 10 s for PR 329. Before merging an addon change, read
the TOC version on master: parallel threads took 0.5.138 to 0.5.143 within minutes of each other.

## Dungeon mob identification, 17 December 2026

Claude thread "Advise per mob kind, and Hammer on fleeing mobs". Everything below is merged to master; nothing is
in flight. Addon versions: 0.5.138 (identity probe), 0.5.139 (pre-pull Crusader), 0.5.140 (both seals labelled
by pull size), 0.5.141 (dungeon tips), 0.5.142 (melee-range probe).

Settled facts:

- Inside instances, creature names, GUIDs, IDs and creature types are secret in and out of combat (Blizzard 12.0
  API notes; Maraudon save, 100 of 100 reads). Readable per mob: count, `UnitLevel`, `UnitClassification`.
  `C_DamageMeter` lists enemy IDs and names plain after fights. ID-based boss detection (PR 135) and Exorcism by
  creature ID never fire in dungeons.
- Seal of the Crusader set before the pull, against Seal of Fury (`live_encounters.prepull_check`, level 52,
  16 December history): 1 attacker +655 ± 62 threat-seconds, 2-4 +773 ± 37, 5+ −281 ± 96, pooled +308 ± 47 on 81
  pulls, bosses +1,377 ± 192 on 13. See docs/parser-validation.md, "Seal of the Crusader before the pull".
- TerriblePackWarnings and LittleWigs tell trash apart only by `UnitIsBossMob`, `UnitIsLieutenant`,
  `UnitClassification`, `UnitClass` and cast bars (spell IDs secret). Neither reads names or IDs.

Read on 17 December from the Ragefire Chasm run (docs/parser-validation.md, "Mob identity reads in Ragefire
Chasm"): power type, level, elite and combat state are plain; Exorcism's range answer is plain only on targets it
can hit; boss flag false on bosses; map position and subzone empty; raid markers and enemy cast bars untested.
PR "Exorcism by range answer, mana-bar tips" (0.5.145) uses the Exorcism answer for Exorcism and Holy Wrath and
lists mana-bar kinds on the dungeon card.

Open, in order:

1. Confirm the Exorcism range rule on Undead in a dungeon (Turn Undead's answer should behave the same) and on a
   Demon boss. Taragaman gave nil; his Forever type is unknown.
2. Raid markers and enemy cast bars: set a marker on a mob and pull a caster pack, then read
   `targets_instance[].raid_marker` and `events_instance.plate_casts`.
3. Map position is not readable in instances, so the position-matching plan is dropped.
4. If `reach` flips to false on a mob below 20% health, gate a Hammer of Wrath cue on "Hammer usable and target
   out of melee range" (a likely fleeing mob). pull_sim already models runners at low health
   (`Pull.fleeing_at_low_health`; 3.8% of enemies fled at 10% health or less, humanoids up to 29%, see
   docs/parser-validation.md "Cast pushback and fleeing enemies"); keep the cue only if it wins on replays. No mob fled in Ragefire.
5. Possible further work: live kill-time from nameplate count drops and `UNIT_DIED`; Hammer of Justice cue from
   plate cast starts; a raid-marker convention (skull = long mob) if `GetRaidTargetIndex` is plain.

Keep in-combat advice display-only. Use no screen reading and no outside programs (Blizzard addon policy).
