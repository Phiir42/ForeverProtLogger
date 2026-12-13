# Project handoff

Use this file when another agent needs to resume unfinished work. Include the
objective, branch or worktree, commit, and any uncommitted paths. Record what
was checked, what remains open, and the next action. Link to the relevant
diff, issue, or project document. Remove the entry when the work is resolved.
See the [shared instructions](../AGENTS.md) for review and test conventions.

## Branch `codex/integration` (PR 80), 13 December 2026

Claude Code committed the uncommitted work from `C:\CharacterExport` (`local/integration` at `8dac714`, 115 files) as `c95882a`, merged master `f4b812c` (PRs 70 to 79) into it and added addon 0.5.60. The suite ran 1,560 tests in a Linux container with 29 skips for missing local recordings and two `test_mock_selftest` failures from LF line endings that also fail on master there. Not run: the tests that need the PC's recordings, and any in-game check of 0.5.60 (see [in-game checks](IN_GAME_CHECKS.md)). `C:\CharacterExport` is unchanged and still holds the same work uncommitted with 0.5.59 installed. Next action: Chris reviews PR 80; then switch that checkout to the branch, run the suite there and deploy.

Open from the merge: `defense_calibration.py` and the other fits were written against a model where every swing could be blocked, and are not re-derived with master's share of swings from behind. The view's prep sort still orders by "in the bags first", which no longer matters because lines with no item in the bags are not shown.

## Live verification and remaining mana differences

End of day on `local/integration` at `8dac714` with uncommitted changes. Codex installed 0.5.59, verified all 17 files and left the refresh watcher running. The full suite ran 1,415 tests with two skips for missing Zul'Farrak recordings. See [selected target aggro losses](../docs/parser-validation.md#selected-target-aggro-losses-12-december-2026) for `Pulls.lua`, `pipeline/performance_report.py`, `tests/test_addon.py` and `tests/test_performance_report.py`. No client reload was issued. Check `/fpl threat` after the next party pull. Autonomous development stopped at the user's request.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.58, verified 17 files and confirmed the restarted watcher refreshed recent diagnostics without requiring forecast matches. The suite ran 1,413 tests with two skips for missing Zul'Farrak data. See [threat changes between samples](../docs/parser-validation.md#threat-changes-between-samples-12-december-2026) for `Rotation.lua`, `pipeline/forecast_accuracy.py`, `tests/test_target_gating.py` and `tests/test_dungeon_history.py`. Check the first live party reads after reload.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.57, verified the 17 files and confirmed the watcher was running. The suite ran 1,411 tests with two skips for missing Zul'Farrak data. See [threat recovery with hidden amounts](../docs/parser-validation.md#threat-recovery-with-hidden-amounts-12-december-2026) for `Rotation.lua`, `tests/test_target_gating.py` and `tests/test_seal_boundaries.py`. Check tanking flag availability during live party combat.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.56, verified the 17 files and confirmed the watcher was running. The suite ran 1,407 tests with two skips for missing Zul'Farrak data. See [Wisdom hold after healing](../docs/parser-validation.md#wisdom-hold-through-a-health-reset-12-december-2026) for `Rotation.lua` and `tests/test_seal_boundaries.py`. Check live hold behavior when mana, threat and target identity are readable.

On `local/integration` at `8dac714` with uncommitted changes, Codex updated `model/procs.py`, `model/rotation_search.py`, `pipeline/seal_planner.py`, `tests/test_procs.py` and `tests/test_seal_eligibility.py` for [Wisdom overflow](../docs/parser-validation.md#wisdom-returns-near-the-mana-cap-12-december-2026). The suite ran 1,403 tests with two skips for missing Zul'Farrak data. Full refresh succeeded and both reports and installed tables matched. Compare discrete returns near the cap when native overflow becomes available.

On `local/integration` at `8dac714` with uncommitted changes, Codex updated `pipeline/wisdom_calibration.py`, `tests/test_wisdom_clusters.py` and `tests/test_cluster_cache.py`. The suite ran 1,400 tests with two skips for missing Zul'Farrak data. The restarted watcher reproduced the staged [first-tick report](../docs/parser-validation.md#consecration-first-tick-coverage-12-december-2026). Check gross versus usable Wisdom returns near the mana cap before changing the seal planner.

On `local/integration` at `8dac714` with uncommitted changes, Codex updated `pipeline/wisdom_calibration.py`, `tests/test_wisdom_clusters.py` and `tests/test_cluster_cache.py`. The suite ran 1,399 tests with two skips for missing Zul'Farrak data. The restarted watcher produced a byte-identical copy of the staged [multi-target Wisdom report](../docs/parser-validation.md#consecration-and-multiple-judgements-of-wisdom-12-december-2026). Check first damage ticks for evidence that judged enemies were actually inside Consecration.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.55, verified all 17 files and confirmed the restarted watcher refreshed the accuracy report. The suite ran 1,397 tests with two skips for missing Zul'Farrak data. See [paired rank diagnostics](../docs/parser-validation.md#consecration-rank-on-paired-hints-12-december-2026) for `Rotation.lua`, `pipeline/forecast_accuracy.py`, `tests/test_rotation_display.py` and `tests/test_dungeon_history.py`. Check the first live paired Consecration after reload for the original and latest ranks.

On `local/integration` at `8dac714` with uncommitted changes, Codex updated `pipeline/mana_audit.py` and `tests/test_mana_audit.py` and regenerated the dated snapshot 118 report. The suite ran 1,395 tests with two skips for missing Zul'Farrak data. See [mana for adjacent Judgements](../docs/parser-validation.md#mana-for-adjacent-judgements-12-december-2026). Compare the next low-mana pairs against actual addon hints before changing live pairing rules.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.54, verified all 17 files and confirmed the watcher was running. The suite ran 1,393 tests with two skips for missing Zul'Farrak data. See [Holy Shield reserve after reload](../docs/parser-validation.md#holy-shield-reserve-after-reload-12-december-2026) for `Rotation.lua` and `tests/test_rotation_display.py`. Check live rank advice when cooldown fields are hidden after a reload.

On `local/integration` at `8dac714` with uncommitted changes, Codex updated `pipeline/mana_audit.py` and `tests/test_mana_audit.py` and regenerated the dated snapshot 118 report. The suite ran 1,392 tests with two skips for missing Zul'Farrak data. See [recovery timing across a full schedule](../docs/parser-validation.md#recovery-timing-across-a-full-schedule-12-december-2026). Compare errors and later failures on the next independent run before changing live timing.

On `local/integration` at `8dac714` with uncommitted changes, Codex updated `pipeline/mana_audit.py` and `tests/test_mana_audit.py` and regenerated the dated snapshot 118 performance report. The suite ran 1,391 tests with two skips for missing Zul'Farrak data. See [mana gap before Holy Shield](../docs/parser-validation.md#mana-gap-before-holy-shield-12-december-2026). Check whether the next independent recording also shows excess recovery in long intervals before changing the replay.

On `local/integration` at `8dac714` with uncommitted changes, Codex updated `pipeline/build_item_scores.py` and `tests/test_build_item_scores.py` for [confirmed discounts](../docs/parser-validation.md#discounts-at-aura-interval-boundaries-12-december-2026). The suite ran 1,389 tests with two skips for missing Zul'Farrak data. The regenerated snapshot 118 report and installed scores were unchanged. Compare Holy Shield payments on another recording with more than one isolated sample.

On `local/integration` at `8dac714` with uncommitted changes, Codex updated `pipeline/build_item_scores.py` and `tests/test_build_item_scores.py` for [mana and duration of aura intervals](../docs/parser-validation.md#mana-and-duration-of-aura-intervals-12-december-2026). Both local reports were refreshed. The installed 0.5.53 scores still match snapshot 118. The suite ran 1,388 tests with two skips for missing Zul'Farrak data. Check the next at-level pack with balanced scores and confirm recent cast payments against player readings.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.53, verified 17 files, synchronized the local scores and confirmed the watcher was running. The suite ran 1,386 tests with two skips for missing Zul'Farrak data. See [trash aura scores](../docs/parser-validation.md#trash-aura-scores-by-attacker-count-12-december-2026) for `pipeline/build_item_scores.py`, `Rotation.lua`, `tests/test_build_item_scores.py` and `tests/test_rotation_display.py`. Check the next at-level pack for aura changes and compare the recorded count with the native timeline.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.52, verified all 17 files and confirmed the refresh task was running. The suite ran 1,385 tests with two skips for missing Zul'Farrak data. See [Consecration macro border](../docs/parser-validation.md#consecration-macro-border-12-december-2026) for `Rotation.lua` and `tests/test_bar_freshness.py`. Check the green border on button 1 after the next client reload.

On `local/integration` at `8dac714` with uncommitted changes, Codex updated `pipeline/build_item_scores.py` and `tests/test_build_item_scores.py` for [trash attacker overlap](../docs/parser-validation.md#trash-attacker-overlap-12-december-2026). The suite ran 1,384 tests with two skips for missing Zul'Farrak data. Both local gear reports were refreshed. Snapshot 118 scores match the installed tables and the watcher is running. Check the estimate on the next large trash pull, especially any attackers with only one recorded event.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.51 with snapshot 118 and verified the 17 files and matching local scores. The suite ran 1,383 tests with two skips for missing Zul'Farrak data. See [overlapping attackers](../docs/parser-validation.md#overlapping-attackers-12-december-2026) for `pipeline/build_item_scores.py`, `Rotation.lua` and their tests. Check the measured aura scores against new boss fights with adds.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.50 with snapshot 118 and verified all 17 files. The suite ran 1,381 tests with two skips for missing Zul'Farrak data. See [combat aura selection with adds](../docs/parser-validation.md#combat-aura-selection-with-adds-12-december-2026) for `Rotation.lua` and `tests/test_rotation_display.py`. Check the next live named boss pull with multiple attackers for the aura source.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.49 with snapshot 118, verified 17 files and published the matching local reports. The suite ran 1,380 tests with two skips for missing Zul'Farrak data. See [gear scores with adds](../docs/parser-validation.md#gear-scores-for-boss-pulls-with-adds-12-december-2026) for `pipeline/build_item_scores.py`, `ItemScores.lua` and the build and score pipeline tests. Compare the recommendations after more multi-attacker kills.

On `local/integration` at `8dac714` with uncommitted changes, Codex refreshed snapshot 118, verified the installed tables and restarted the watcher. The suite ran 1,379 tests with two skips for missing Zul'Farrak data. See [single-boss timing](../docs/parser-validation.md#single-boss-timing-samples-12-december-2026) for `pipeline/fpl_logs.py`, `rotation_report.py`, `forecast_accuracy.py`, `dungeon_history.py` and the rotation report and dungeon history tests. Compare future boss-only forecasts after reload. Addon code remains 0.5.48.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.48 with snapshot 118, verified 17 files and restarted the idle watcher. The suite ran 1,378 tests with two skips for missing Zul'Farrak data. See [remaining attackers](../docs/parser-validation.md#remaining-attackers-after-a-boss-12-december-2026) for `Rotation.lua`, `pipeline/forecast_accuracy.py` and the rotation attacker and dungeon history tests. Check live encounter end events and remaining counts.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.47 with snapshot 118 and verified all 17 files. The suite ran 1,375 tests with two skips for missing Zul'Farrak data. See [instance changes](../docs/parser-validation.md#instance-changes-and-named-bosses-12-december-2026) for `Rotation.lua`, `tests/test_rotation_display.py` and `tests/test_consumable_scoring.py`. Confirm profile selection after the next live instance transfer.

On `local/integration` at `8dac714` with uncommitted changes, Codex updated `pipeline/rotation_report.py`, `tests/test_rotation_report.py` and the snapshot 118 comparison. The suite ran 1,372 tests with two skips for missing Zul'Farrak data. The generated rotation table matched the installed copy. See [order selection at delayed inputs](../docs/parser-validation.md#selecting-priorities-with-input-delays-12-december-2026). Check the results on an independent run before recommending a revised order.

On `local/integration` at `8dac714` with uncommitted changes, Codex updated `model/rotation_search.py`, `pipeline/rotation_report.py`, their tests and the snapshot 118 rotation comparison. The suite ran 1,371 tests with two skips for missing Zul'Farrak data. See [priority cast spacing](../docs/parser-validation.md#priority-cast-spacing-12-december-2026). Check whether alternative spell orders improve results at measured input delays before changing the installed priority.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.46 with snapshot 118, verified all 17 files, updated the BFD performance report and restarted the idle watcher. The suite ran 1,368 tests with two skips for missing Zul'Farrak data. See [native cast spacing](../docs/parser-validation.md#native-cast-spacing-12-december-2026) for `Rotation.lua`, `pipeline/forecast_accuracy.py`, `pipeline/performance_report.py` and corresponding tests. Check later paired cast records against the next dungeon log.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.45 with snapshot 118, verified all 17 files and restarted the idle watcher. The suite ran 1,367 tests with two skips for missing Zul'Farrak data. See [paired cast observations](../docs/parser-validation.md#paired-cast-observations-12-december-2026) for `Rotation.lua`, `pipeline/forecast_accuracy.py` and the rotation display and dungeon history tests. Check the next saved pair records against native cast times.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.44 with snapshot 118 and verified all 17 files. The suite ran 1,364 tests with two skips for missing Zul'Farrak data. See [paired spell priority](../docs/parser-validation.md#paired-spell-priority-12-december-2026) for `Rotation.lua` and `tests/test_rotation_display.py`. Compare the next live paired recommendations with the active profile.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.43 with snapshot 118 and verified all 17 files. The suite ran 1,363 tests with two skips for missing Zul'Farrak data. See [paid pairs with hidden mana](../docs/parser-validation.md#paid-pairs-with-hidden-mana-12-december-2026) for `Rotation.lua` and `tests/test_rotation_display.py`. Check the next live pull for readable cost and usability fields.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.42 with snapshot 118 and verified all 17 files. The suite ran 1,361 tests with two skips for missing Zul'Farrak data. See [new rank checks](../docs/parser-validation.md#consecration-after-learning-a-rank-12-december-2026) for `Rotation.lua`, `RotationFrame.lua` and the bar freshness, rotation display and frame tests. Check actual rank advice after learning Rank 4.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.41 with snapshot 118 and verified all 17 files. The suite ran 1,360 tests with two skips for missing Zul'Farrak data. See [shortcut conflicts](../docs/parser-validation.md#consecration-shortcut-conflicts-12-december-2026) for `Rotation.lua`, `RotationFrame.lua` and `tests/test_rotation_frame.py`. Check the panel after a client reload if a number-row shortcut is intercepted.

On `local/integration` at `8dac714` with uncommitted changes, Codex updated `model/rotation_search.py`, `pipeline/rotation_report.py`, `pipeline/mana_audit.py`, their tests and the BFD report. The suite ran 1,360 tests with two skips for missing Zul'Farrak data. None of the 75 historical pulls had a zero carry-in payment timestamp. See [periodic spirit recovery](../docs/parser-validation.md#periodic-spirit-recovery-12-december-2026). Compare the next independent run before adopting periodic recovery.

On `local/integration` at `8dac714` with uncommitted changes, Codex updated `pipeline/mana_audit.py`, `tests/test_mana_audit.py` and the local BFD report. The suite ran 1,357 tests with two skips for missing Zul'Farrak data. See [mana after paid casts](../docs/parser-validation.md#mana-after-paid-casts-12-december-2026). Test whether a model with periodic mana updates predicts the observed payment balances across runs before changing rotation decisions.

On `local/integration` at `8dac714` with uncommitted changes, Codex updated `pipeline/mana_audit.py`, `tests/test_mana_audit.py` and the BFD performance report. The suite ran 1,355 tests with two skips for missing Zul'Farrak data. See [mana readings at paid casts](../docs/parser-validation.md#mana-readings-at-paid-casts-12-december-2026). Check whether the excess at payment persists into the first later reading using spells with validated costs.

On `local/integration` at `8dac714` with uncommitted changes, Codex updated `pipeline/mana_audit.py`, `tests/test_mana_audit.py` and the local BFD report. The suite ran 1,353 tests with two skips for missing Zul'Farrak data. See [recovery around five seconds](../docs/parser-validation.md#recovery-around-five-seconds-12-december-2026). Compare the final step into paid casts with intermediate samples across the four runs before changing spirit recovery.

On `local/integration` at `8dac714` with uncommitted changes, Codex updated `pipeline/mana_audit.py` and `tests/test_mana_audit.py` and regenerated the BFD performance report under the refresh lock. The suite ran 1,351 tests with two skips for missing Zul'Farrak data. See [timed Holy Shield reserve](../docs/parser-validation.md#timed-holy-shield-reserve-12-december-2026). Trace the extra recovery on pull 8 between 55.924 and 64.074 seconds before changing mana forecasts.

On `local/integration` at `8dac714` with uncommitted changes, Codex updated `pipeline/fpl_refresh.py`, `tests/test_fpl_refresh_reliability.py` and `docs/pc-tools.md` to publish both addon tables from the same run and restarted the idle watcher. The suite ran 1,349 tests with two skips for missing Zul'Farrak data. Both installed tables matched both local copies for BFD snapshot 118. The missing-reference fallback was simulated. Check the selected run in `last-refresh.md` after a level change.

On `local/integration` at `8dac714` with uncommitted changes, Codex updated `pipeline/fpl_refresh.py`, `tests/test_fpl_refresh.py` and `docs/pc-tools.md` and restarted the idle watcher. The suite ran 1,347 tests with two skips for missing Zul'Farrak data. The restart test simulated exhausted retries and recovery. Check `last-refresh.md` after the next real save failure. The addon remains at 0.5.40.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.40 with snapshot 118, verified all 17 files and restarted the idle watcher. The suite ran 1,346 tests with two skips for missing Zul'Farrak data. See [party threat forecasts](../docs/parser-validation.md#party-threat-forecasts-12-december-2026) for `Rotation.lua`, `pipeline/forecast_accuracy.py`, `pipeline/dungeon_history.py` and the rotation display and dungeon history tests. Check later live forecasts before changing aggro decisions.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.39 with snapshot 118, verified all 17 files and restarted the idle watcher. The suite ran 1,344 tests with two skips for missing Zul'Farrak data. See [Consecration hint comparisons](../docs/parser-validation.md#consecration-hint-comparisons-12-december-2026) for `Rotation.lua`, `pipeline/forecast_accuracy.py`, `tests/test_rotation_display.py` and `tests/test_dungeon_history.py`. Check actual casts in the next saved diagnostics.

On `local/integration` at `8dac714` with uncommitted changes, Codex updated the snapshot 118 rotation comparison using `pipeline/rotation_report.py` and `tests/test_rank_limits.py`. The suite ran 1,342 tests with two skips for missing Zul'Farrak data. Only the Consecration section was appended. The generated rotation table matched the installed file byte for byte. Compare the simulation's mixed ranks with future live casts.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.38 with snapshot 118 and verified all 17 files. The suite ran 1,341 tests with two skips for missing Zul'Farrak data. See [Sustain reserve](../docs/parser-validation.md#sustain-reserve-12-december-2026) for `pipeline/rotation_report.py`, `Rotation.lua`, `tests/test_rank_limits.py` and `tests/test_rotation_frame.py`. Validate the readable-mana plan against future live opening forecasts.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.37 with snapshot 118, verified 17 files and restarted the idle watcher. The suite ran 1,339 tests with two missing Zul'Farrak inputs skipped. See [opening mana forecasts](../docs/parser-validation.md#opening-mana-forecasts-12-december-2026) for `Rotation.lua`, `pipeline/forecast_accuracy.py`, `tests/test_rotation_frame.py` and `tests/test_dungeon_history.py`. Check the first eligible partial-mana forecast against native balances when available.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.36 with snapshot 118 and verified all 17 files. The suite ran 1,338 tests with two skips for missing Zul'Farrak data. See [starting mana for objectives](../docs/parser-validation.md#starting-mana-for-objectives-12-december-2026) for `pipeline/rotation_report.py`, `Rotation.lua`, `tests/test_rank_limits.py` and `tests/test_rotation_frame.py`. Check `reads.opening_mana` and the resulting spend estimate on future dungeon pulls.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.35 with snapshot 118 and verified all 17 files. The suite ran 1,336 tests with two skips for missing Zul'Farrak data. See [objective plan duration](../docs/parser-validation.md#objective-plan-duration-12-december-2026) for `pipeline/rotation_report.py`, `Rotation.lua`, `tests/test_rank_limits.py` and `tests/test_rotation_frame.py`. The staged mock selected Ghamoo-ra's 39.4335 s Sustain plan with rank 2 Consecration. Compare live mana spending on a later run.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.34 with snapshot 118 and verified all 17 files. The suite ran 1,334 tests with two skips for missing Zul'Farrak data. See [Consecration rank changes](../docs/parser-validation.md#consecration-rank-changes-12-december-2026) for `Rotation.lua` and `tests/test_bar_freshness.py`. Check the live diagnostic on the next rank change.

On `local/integration` at `8dac714` with uncommitted changes, Codex verified the melee and alternate timing comparisons in the snapshot 118 report. The suite ran 1,333 tests with two skips for missing Zul'Farrak data. See [alternative Iron Creed timing](../docs/parser-validation.md#alternative-iron-creed-timing-12-december-2026) for `pipeline/rotation_observations.py`, `pipeline/performance_report.py` and their tests. Evaluate the effect on a higher-damage run before changing the search.

On `local/integration` at `8dac714` with uncommitted changes, Codex verified that only the Iron Creed section changed in the snapshot 118 performance report. The suite ran 1,330 tests with two skips for missing Zul'Farrak inputs. See [Iron Creed timing](../docs/parser-validation.md#iron-creed-timing-12-december-2026) for `pipeline/rotation_observations.py`, `pipeline/performance_report.py` and `tests/test_performance_report.py`. Check damage coverage on a higher-damage session before revising the talent optimizer's uptime estimate.

On `local/integration` at `8dac714` with uncommitted changes, Codex verified the snapshot 117 armor correction using earlier snapshots alone and all available snapshots. See [Inspiration armor](../docs/parser-validation.md#inspiration-armor-12-december-2026) for `pipeline/fpl_char.py`, `pipeline/fpl_export.py` and `tests/test_fpl_export.py`. The suite ran 1,328 tests with two skips for unavailable Zul'Farrak inputs. Check the percentage estimate at a different armor baseline when recorded.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.33 with snapshot 118 and verified all 17 files. The suite ran 1,327 tests with two skips for unavailable Zul'Farrak inputs. See [macro hints and temporary buffs](../docs/parser-validation.md#macro-hints-and-temporary-buffs-12-december-2026) for `Rotation.lua`, `RotationFrame.lua` and `config/constants.yaml`. Check the panel hint in combat and compare armor on another matched pair with Inspiration.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.32 with snapshot 116 and verified all 17 files. The suite ran 1,325 tests with two skips for unavailable Zul'Farrak data. See [Well Fed and blessing costs](../docs/parser-validation.md#well-fed-experience-bonus-12-december-2026) for `pipeline/fpl_buffs.py`, `model/encounter_scores.py`, `pipeline/build_item_scores.py` and `Rotation.lua`. The staged mock chose Wisdom for Sustain on all four recorded profiles with no blessing active. The live log shows rank 2 Consecration at 18:46:16 but cannot verify the button glow or binding.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.31 with snapshot 115 and verified all 17 files. The suite ran 1,323 tests with two skips for missing Zul'Farrak inputs. See [blessing comparisons](../docs/parser-validation.md#blessing-comparisons-12-december-2026) for `model/encounter_scores.py`, `pipeline/build_item_scores.py` and `Rotation.lua`. The staged mock using saved blessing ranks matched the table on all four recorded profiles. Confirm live pre-pull recommendations when a blessing is missing or near expiration.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.30 with snapshot 115 and verified all 17 files. The suite ran 1,320 tests with two skips for missing Zul'Farrak inputs. See [macro spell IDs](../docs/parser-validation.md#macro-spell-ids-12-december-2026) for `Rotation.lua` and `tests/test_bar_freshness.py`. Confirm the live highlight after reload. If it fails, `/fpl rotation check 1` now reports the macro subtype, index and recognized ranks for the sampled button.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.29 and verified all 17 files. The suite ran 1,318 tests with two skips for missing Zul'Farrak inputs. `Rotation.lua` and `tests/test_rotation_display.py` restrict blessing weights to the matching encounter, character, level and recorded zone. The mock using snapshot 114 used modeled weights for Geilhast and the built-in order on the other five profiles. Live modifier casting remains unverified.

On `local/integration` at `8dac714`, uncommitted `pipeline/mana_audit.py` and `tests/test_mana_audit.py` compare extra spirit recovery against native readings. Codex verified that only the recovery section changed in the snapshot 114 report. The suite ran 1,317 tests with two skips for missing Zul'Farrak inputs. Check the 0.15 s scenario on the next independent run before changing live recommendations. See [spirit recovery sensitivity](../docs/parser-validation.md#spirit-recovery-sensitivity-12-december-2026).

On `local/integration` at `8dac714` with uncommitted changes, Codex refreshed snapshot 114 and verified all 17 installed files. The suite ran 1,315 tests with two skips for unavailable Zul'Farrak data. See [spell affordability and expired buffs](../docs/parser-validation.md#spell-affordability-and-expired-buffs-12-december-2026) for `pipeline/mana_audit.py` and `pipeline/rotation_conditions.py`. Check the remaining Holy Shield shortfall against another run before changing regeneration timing. Both modifier bindings are cleared in the saved cache. The saved button check predates the macro, so confirm the current slot and active overrides with `/fpl rotation check 1`.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.28 with snapshot 112 and verified all 17 files. The suite ran 1,311 tests with two skips for missing Zul'Farrak data. `Rotation.lua` and `tests/test_page_glow.py` cover the read-only binding check. See [action binding checks](../docs/parser-validation.md#action-binding-checks-12-december-2026). After reload, `/fpl rotation check 1` shows active and configured key actions. No binding changes were made.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.27 and verified all 17 files. The suite ran 1,309 tests with two missing Zul'Farrak inputs skipped. `Rotation.lua` separates default orders from observed counts and recognizes an explicit highest rank on the Consecration macro. The staged mock showed SHIFT, CTRL and the normal glow. Live key bindings for Shift+1 and Ctrl+1 still need confirmation. No bindings were changed.

On `local/integration` at `8dac714` with uncommitted changes, Codex refreshed snapshot 110 after updating `rotation_conditions.py`, `rotation_report.py` and `mana_audit.py`. The suite ran 1,303 tests with two skips for unavailable Zul'Farrak data. See [regeneration between payments](../docs/parser-validation.md#regeneration-between-payments-12-december-2026). Validate the positive residuals on another session before adjusting regeneration timing. Pull 8 still fails the Holy Shield payment check.

On `local/integration` at `8dac714` with uncommitted changes, Codex refreshed snapshot 110, installed 0.5.26 and verified all 17 files. The suite ran 1,294 tests with two unavailable Zul'Farrak inputs skipped. `model/rotation_search.py`, `pipeline/rotation_report.py` and `Rotation.lua` share the [Holy Shield reserve rule](../docs/parser-validation.md#holy-shield-reserve-checks-12-december-2026). Check the next save for `reads.ground_reserve` alongside `reads.ground_macro`. A shortage can exclude a rank without guaranteeing the reserve for a cheaper one.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.25, verified 17 files and restarted the watcher. The suite ran 1,291 tests with two skips for unavailable Zul'Farrak data. `Rotation.lua` and `pipeline/forecast_accuracy.py` distinguish the peak and last attacker counts. See [recap diagnostics](../docs/parser-validation.md#pull-recap-and-macro-diagnostics-12-december-2026). After the next save with 0.5.25 loaded, check `inputs/auto/accuracy.md` for the last count and macro indicators. Older pulls lack these fields.

The same checkout contains the [Stamina and timed search fixes](../docs/parser-validation.md#stacking-stamina-and-timed-search-12-december-2026) in `pipeline/fpl_buffs.py`, `pipeline/rotation_report.py` and `model/rotation_search.py`. Snapshot 107 was re-exported and checked after the scoring failure. The watcher refreshed both installed tables with snapshot 108.

On `local/integration` at `8dac714` with uncommitted changes, Codex installed 0.5.24 and verified all 17 files. The watcher remains running. The full suite ran 1,286 tests with two unavailable Zul'Farrak inputs skipped. See [Consecration macro checks](../docs/parser-validation.md#consecration-macro-button-12-december-2026). Changes cover `Rotation.lua`, version files and the bar freshness and rotation display tests. After reload, check whether the client exposes the macro text and shows SHIFT and CTRL on the player's action bar.

On `local/integration` at `8dac714` with uncommitted changes, Codex integrated 14 worker handoffs and deployed 0.5.23. All 17 files matched the staged package before the watcher restarted. The full suite ran 1,281 tests with two skips for missing Zul'Farrak inputs. `git diff --check` passed. The branch and isolated worktrees remain uncommitted.

Codex rotation review reproduced an existing Fury opener reverting to Crusader on contact. `Rotation.lua` now keeps the latest preview separately from a newly cast seal. Model review confirmed per-pull haste and identified a Hammer cooldown carry error fixed in `pipeline/rotation_observations.py`. Independent watcher review verified 64 rollback combinations in `pipeline/fpl_refresh.py`. See [combined replay and opener checks](../docs/parser-validation.md#combined-replay-and-opener-checks-12-december-2026) and the 0.5.23 changelog for scope. The earlier 0.5.21 and 0.5.22 deployments are superseded.

The restarted watcher completed a refined refresh at 17:37:27 on snapshot 106. Both installed data files matched the new output and all 15 other files matched the package. The installed files passed the Ghamoo-ra and Gelihast opener and aura checks in the mock.

After a player reload and a new pull, check the saved addon version, `usable_mana`, `stance_forms`, enemy count, opener and aura changes. The client can hide mana.

On the same branch and base, Codex updated Hammer timing in `pipeline/rotation_observations.py` and `pipeline/rotation_report.py`. The 13 focused tests in `tests/test_cast_timing.py` and `tests/test_hammer_carry.py` passed. See [Hammer timings](../docs/parser-validation.md#hammer-of-wrath-by-pull-haste-12-december-2026). Check the next mixed-haste run with an intact snapshot for changes in the selected execute window.

On `local/integration` at `8dac714` with uncommitted changes, Codex refreshed the 0.5.20 table for NPC 6243 and restarted the watcher. See [Geilhast encounter times](../docs/parser-validation.md#geilhast-encounter-times-12-december-2026). `pipeline/fpl_logs.py` supplies the encounter names to `dungeon_history.py` and `rotation_report.py`. The suite ran 878 tests with two skips for missing Zul'Farrak inputs. Check the next isolated Gelihast pull for the history indicator after reload.

On `local/integration` at `8dac714` with uncommitted changes, Codex deployed 0.5.20, matched all 17 files and restarted the watcher to load `pipeline/forecast_accuracy.py`. The suite ran 877 tests with two skips for unavailable Zul'Farrak inputs. See [opening mana estimates](../docs/parser-validation.md#opening-mana-estimates-12-december-2026) for the packaged mock. After the player reloads, check for `duration.planSpend` from `Rotation.lua` and objective errors in `inputs/auto/accuracy.md`. These are forecasts of recommendations and cannot establish that the player followed them.

On `local/integration` at `8dac714` with uncommitted changes, Codex deployed 0.5.19 and verified all 17 files, preserving the installed 0.5.18 gear scores. The watcher was running. See [Consecration ranks](../docs/parser-validation.md#consecration-ranks-12-december-2026) for the model and mock results. Changes cover `pipeline/rotation_report.py`, `Rotation.lua`, `RotationFrame.lua` and their tests. The suite ran 875 tests with two skips for missing Zul'Farrak inputs. Check the next client save for rank-specific spell IDs and combat mana visibility after reload.

On `local/integration` at `8dac714` with uncommitted changes, Codex deployed 0.5.17 and verified 17 files against the package built with snapshot 100. See [aura comparisons](../docs/parser-validation.md#aura-comparisons-12-december-2026). The packaged mock exercised both BFD bosses with all five objectives, immediate target and pull, hidden combat buffs and a successful switch. Live stance highlights and the new objective choices still need verification. Relevant files are `model/encounter_scores.py`, `pipeline/build_item_scores.py` and `addon/ForeverProtLogger/Rotation.lua`.

The refresh task republished `inputs/auto/accuracy.md` with 20 account-wide combat diagnostics and six character duration forecasts. The latest outdoor sample has plain cast and channel checks, hidden combat buffs and secret current mana and target health. The diagnostics in `pipeline/forecast_accuracy.py` and `pipeline/dungeon_history.py` do not add training samples. Check the next dungeon save for readings on the new build.

The final suite ran 866 tests with two skips for unavailable Zul'Farrak inputs. A prior run overlapped a separate rating conversion edit in `pipeline/build_item_scores.py`. The rerun passed the local projection test and a separate snapshot 100 rebuild reproduced the reported aura effects.

### Empty aura fallback

On `local/integration` at `8dac714` with uncommitted changes, the player confirmed casting pauses rotation highlights on 0.5.15. Snapshot 98 had both Retribution and Devotion but no exported aura scores. Codex deployed 0.5.16 and verified 17 files. The suite ran 861 tests with two skips for unavailable Zul'Farrak inputs. The packaged mock recommended Retribution out of combat and on Ghamoo-ra, and Devotion when Retribution was unavailable. Check the empty aura reminder and stance highlight on the client after reload.

### Cast timing and mana

On `local/integration` at `8dac714` with uncommitted changes, Codex deployed 0.5.15 and verified 17 installed files against the package for snapshot 97. The watcher rebuilt all 26 sessions and published combat reading counts to `inputs/auto/accuracy.md`. See [spell completion and haste](../docs/parser-validation.md#mana-at-spell-completion-12-december-2026). The two remaining Blackfathom Deeps shortfalls on native pull 7 are separate from the cooldown issue. Snapshot 73 has lost its full spellbook in the current save, so no new Wailing Caverns replay result is available.

The mock verifies that `Rotation.lua` and `RotationFrame.lua` pause rotation highlights while a cast is readable. The client still needs to confirm this during Hammer of Wrath and confirm that the aura highlight persists until switching. Check the next save for current cast, channel and aura visibility before changing fallback behavior. The refreshed model uses `model/rotation_search.py`, `pipeline/pull_chain.py`, `pipeline/encounter_trials.py`, `pipeline/dungeon_trials.py`, `pipeline/rotation_observations.py` and `pipeline/seal_planner.py`. The report checks are in `pipeline/mana_audit.py`, `pipeline/performance_report.py`, `pipeline/forecast_accuracy.py` and `pipeline/dungeon_history.py`.

The full suite ran 859 tests with two skips for unavailable Zul'Farrak data. The refined profile generator reproduced the installed rotation table after the Wisdom correction. The next check requires live client observations.

### Previous advisor build

On `local/integration` at `8dac714` with uncommitted changes, Codex deployed 0.5.14, verified all 17 installed files and restarted the refresh task. The suite ran 852 tests with two skips for unavailable Zul'Farrak inputs. See [advisor duration matches](../docs/parser-validation.md#advisor-duration-matches-12-december-2026) for the six earlier live observations. After the client reloads, check the opening profiles, revised forecasts and offline mana comparisons in `inputs/auto/accuracy.md`. The new readings and aura highlights still need verification on the Forever client.

### Earlier baseline

On `local/integration` at `8dac714` with uncommitted changes, Codex deployed 0.5.9 and verified the installed files against the local package. The suite ran 828 tests with two skips for missing Zul'Farrak data. The watcher runs `pipeline/dungeon_history.py` through `pipeline/fpl_refresh.py`. The performance report uses `pipeline/dungeon_trials.py`. See [archive and dungeon alternatives](../docs/parser-validation.md#archive-and-dungeon-alternatives-12-december-2026) for simulation results and the three unresolved Wailing Caverns balances.

The client was closed during deployment. After a party run on this build, inspect the saved rotation reads and the live advisor section of the accuracy report for target health, party threat and power coverage. Compare the timing of the first regeneration samples after five seconds with `pipeline/mana_audit.py` before changing the spirit model in `model/rotation_search.py`. The remaining replay failures are native pulls 7, 23 and 34. No live advisor accuracy is established yet.

## In flight: draft pull requests

Checked 2026-12-10 against `origin/master`. Both target `master`, and the session that opened each one merges it.

| PR | Branch | What it does |
|---|---|---|
| 31 | `claude/aura-glow` | Aura recommendations in the out-of-combat glow |
| 46 | `visual-polish-5` | Prep reminders in the rotation panel |

A branch started before the folder move merges `origin/master` and follows the renames: `ForeverProtLogger/` is now
`addon/ForeverProtLogger/`, `scripts/` is `pipeline/`, `config/` (constants and candidate lists) or `tools/`
(`deploy.ps1`, `install-refresh-task.ps1`), and the model docs are in `docs/model/`.

## Open work

The 0.5.0 release on `master` displays encounter gear scores and the rotation panel, and enables all-zone logging by default. Its model
uses archived combat and SavedVariables to calibrate Holy crit, Righteous Fury
mitigation and the Krol'dok four-piece bonus. The
[changelog](../CHANGELOG.md) lists the changes and the
[archive checks](../docs/parser-validation.md) give the combat log evidence.

- **Swings from behind (Claude Code, branch `claude/swings-from-behind`, 11 Dec).** An enemy outside your front
  180 degrees is never dodged, parried or blocked
  ([evidence](../docs/parser-validation.md#enemy-swings-from-behind-2026-12-11)). The parser places each swing
  (`incoming_arc`), the export writes `FIGHT.BEHIND` and takes the block bonuses from the talent tooltips, the
  model and `pull_sim.py` take the share from behind out of dodge, parry and block, and the built-in `HS_BLOCK`,
  `REDOUBT` (0.30) and `SPIKE_PER_BLOCK` (1.11) are pooled again. Self-reviewed by Claude Code; no Codex review.
  Checked: the parser on the 24 archived logs, run in a scratch copy on the PC; the suite on Linux. Not run: an
  export, `build_item_scores.py` or `pull_sim_report.py --validate` on the PC's data with this branch. The next
  refresh writes exports of schema 2; until then the model ignores a stored export's block fits
  (`model_modes.all_swing_fit`). Open:
  1. `pull_sim_report.py` gives every recorded pull the export's one `BEHIND`. Each pull's own share is in its
     `incoming_arc`; the simulator's validation tables predate the rule.
  2. Holy Shield alone on 5 December adds 19.5 +/- 3.2 points from the front, 3 standard errors under 30. Not
     explained.
  3. White swing crit against enemies far below your level: 27.5% of 444 in Wailing Caverns against 20.5% on
     the sheet; Classic's 0.04% per skill point gives 26.1%. The rate model keeps the sheet's crit.
  4. A direct in-game check of the rule is in [IN_GAME_CHECKS.md](IN_GAME_CHECKS.md), "Measurements that need
     play".
- **Talent order and consumables (Claude Code, branch `claude/talent-consumable-advice`, 11 Dec).**
  `pipeline/talent_path.py`, `pipeline/consumables.py`, `pipeline/auction_prices.py` and `config/consumables.yaml`;
  [PC tools](../docs/pc-tools.md#talent-order-to-60-talent_pathpy) has the options. Run on snapshot #49 with the 9
  December Zul'Farrak export: Iron Creed at 49 and 50, Toughness at 51, Shieldsworn at 52, Sanctified Judgement at
  53 to 55, Sacred Arbiter at 56, Deflection at 57 to 60. Open: (1) `rotation_theory.rules_for` does not apply a
  saved Shieldsworn (the spellbook's Holy Strike cooldown is the base one); `talent_path.build_rules` applies it
  itself, and `rotation_report.py` will need the same once the talent is taken at 52. (2) Assumed, not measured:
  Iron Creed's damage reduction at ranks 2 and 3 (2% per rank, the figure measured for rank 1;
  `--iron-creed-reduction 5` is the other reading), Sanctified Judgement's second rank (interpolated), Vindication
  (rough), and that Swift Judgement returns no mana. (3) The
  prerequisite arrows between talents are not saved, so a talent that needs another first is not checked.
  (4) Whether Elixir of Holy Power and Greater Arcane Elixir stack, and whether a scroll stacks with a party
  member's buff of the same stat, are untested in game; the consumable groups follow Wowhead's elixir types.
  (5) In the addon since 0.5.7 (branch `claude/talent-consumable-addon`): `pipeline/advice_data.py` writes
  `AdviceData.lua`, `fpl_refresh.py` builds and installs it, the panel names the next planned talent while a point
  is unspent, and the prep list takes its consumables from the table. The installed addon needs `tools\deploy.ps1`
  and a game restart once to load the table. Mock-tested only; the
  [in-game checks](IN_GAME_CHECKS.md) list what to look at. Left out: weapon oils and stones (no confirmed read of
  the main hand's temporary enchant in the addon, and the export stops on an oil that isn't in `weapon_buffs`),
  and Elixir of the Mongoose and Elixir of the Grizzly (the buff table has no melee-only crit key, so the export
  stops on their buffs). The consumables' buff spell IDs are Wowhead's; none is confirmed in game yet.
- **Visual polish (Claude Code), branch `visual-polish`, worktree `C:\CharacterExport-visual`, PR 12 (merged to master
  on 10 Dec).**
  Merged into `local/integration` after each reviewed change (the deploy branch; not pushed). Adds the styled rotation
  panel (`RotationFrame.lua`: width that follows its text, resize grip, lock, scale, reset, fade, compact mode, row
  count), the compact tooltip score lines with Shift details, the equipped-item tooltip (the worn item's value per
  pull size and the best bag or bank upgrade), the settings page (`Options.lua`, `/fpl options`), the minimap
  launcher (`Launcher.lua`) and key bindings (`Bindings.xml`). Two Codex reviews (gpt-6.2-sol); findings and fixes are
  in the commit messages. All of it is mock-tested only: [IN_GAME_CHECKS.md](IN_GAME_CHECKS.md) lists what needs a
  look in game. The later rounds are in the changelog under "Visual polish 2" and "Visual polish 3", and PR 46 is open.
- **Rotation from game formulas (Claude Code, branch `claude/formula-sim`, PR 11, merged to master
  after PR 9 on 10 Dec; two Codex reviews).**
  `model/ability_formulas.py` and `pipeline/rotation_theory.py`; `rotation_report.py --formulas` is opt-in, so the
  background refresh still uses the log values; `build_item_scores.py --formulas` is opt-in too. Two terms no
  tooltip shows are fitted to the logs (`LOG_CALIBRATION`): Retribution Aura +0.056 per spell power, Judgement
  crit 6.6 points below the sheet. Holy Strike's third term is gone: its weapon part counts attack power over a
  2.4 s swing (`HSTRIKE_NORM_SPEED`), which accounts for it. Open: (1) why those two exist (a hidden
  coefficient, a Forever change). Hypothesis: Judgement ignores Conviction: its offset (-6.6 +/- 1.4) brackets
  Conviction's 6%, and Zul'Farrak's sheet 10.83 less 6 is the logged 4.8; (2) enemy dodge and parry are the Classic chance times 0.51 and 0.64, measured on 1,976 attacks 1-9 levels below
  (`pipeline/level_gap_outcomes.py`); above your level they are unmeasured, and the logs' few glancing blows below
  your level (1-4% at 5-7 below) are left out; Judgement miss fits the 9 December logs but not Krol'dok's 5.2%;
  (3) the coordinator measured Consecration's coefficient as 0.042, the tooltip slope is 0.0406; (4) Retribution
  Aura's rank levels (16, 26, 36, 46, 56) come from leveling guides. Switching `rotation_report.py` to formulas by
  default changes one Wailing Caverns in-game order (1 attacker: Consecration moves ahead of Seal of Fury).
  (5) `--shieldsworn` follows the talent's text in the saved talents (snapshot #41: rank 0 of 1); its spell blocking
  isn't modeled (`shieldsworn_respec.py` prices the point cost; it assumes 5 points per talent row and Iron
  Creed's damage reduction at 2% per rank, measured for rank 1), and whether a missed strike still procs is unknown; check in game whether the strike's Shield Specialization
  refund ignores the blocks' 3 s cooldown (modeled: it does; `--shared-cooldown` is the low case). (6) Another
  level: `--set LEVEL=30` gives that level's ranks, costs and abilities (`ability_formulas.LEARNED_LEVELS`,
  talents by row); stats, passive talents and enemy swings stay the export's unless set; Seal of the Crusader is
  left out below the export's level. Judgement's cost is the export's at every level. (7) Codex review of PR 11
  (gpt-6.2-sol, 10 Dec): fixed spare hit lost in formula gear scoring, hit table probabilities above 100%, the
  shared-cooldown refund counted per landed strike, `--set AP` not moving weapon damage, enemy keys in `--set`
  ignored, no Holy Shield learned, Retribution Aura below level 16, Crusader on the Shieldsworn echo, Iron Creed
  uptime past the pull's end, `--min-prevention` range. Kept: `threat_only=True` in the calibration (outputs
  byte-identical; it only stops a survival error in fights where it doesn't matter). Open: `rotation_report.py
  --formulas` still prices lower Consecration ranks from the logs (`rotation_ranks.consecration_ranks`).
- **Slimmed snapshots.** Merged (PR 3, with the rotation check in PR 7):
  `restore_slimmed` gives slimmed snapshots their item tooltips and spellbook back from `DB.texts`. This goes beyond
  the "safe" list recorded here before: spell tooltips come back too, under the same exactly-one-covering-text rule,
  because the Zul'Farrak exports depend on #1 and #2's spell tooltips (with #1–#4 slimmed and nothing restored, 13
  values of the `--snapshot 9` export changed, most through the tooltip coefficients). On the 9 December data every text attributed to #2–#4 matched the snapshot's own (309
  spells, 51 items), and the exports with #1–#6 slimmed give the same values; the CHANGELOG has the checks. Still
  inferred, not recorded: a slimmed snapshot's spellbook membership (a talent spell is kept only if its ranked
  talents name it). Unknown after slimming: spell costs, cooldowns, aura and talent texts, and the weapon's temporary
  enchant. The local-data tests read a pinned SavedVariables copy and skip on slimmed snapshots (PR 6). One still
  fails on the live data: `RealUnreadAuras.test_snapshot_12_stops` expects two reasons for stopping on #12 and gets one.
- **Queued login snapshot (Claude Code).** Pull #1 of 9 December ran from 02:04:51.8 to 02:05:18.5, and login
  snapshot #1 is stamped 02:05:20, after the addon's 2 s deferral for combat. `fpl_export.snapshot_at` takes only a
  snapshot from before a pull's start, so that pull has no weapon or set bonuses and no rank for the spells it didn't
  cast (Holy Shield, Retribution Aura). Holy Strike's base leaves out its 3 hits, Retribution Aura's base its 6, and
  the melee swing share the whole pull. Accepting a login snapshot taken within the deferral after the pull's end
  would restore them
  (review of `b2d2fb2..3b7cd22`, export-2; check of `a1b4ac8..be14061`, docs-7).
- **Next dungeon recording.** The SavedVariables of 9 December hold 24 pulls from 0.2.0, 70 Badlands pulls from
  0.3.0 with threat samples but logging off, and 13 solo Durotar pulls from 0.4.0 with a matching log. On the
  Durotar pulls `pipeline/threat_join.py` reads white swings at ×1.80 and Holy damage at ×3.42 from a few clean
  intervals (the multiplying Righteous Fury reading), but its fit needs longer pulls. Check `/fpl autolog` and
  `/fpl threat` before a dungeon run, then save the run with `/reload`. With the matching native log,
  run `pipeline/threat_join.py --summary-only` to compare the two Righteous Fury predictions. Verify the observed target
  aggro losses and whether the client exposes live Holy spell power at the start of an instance pull (the 13 Durotar
  pulls read it live outdoors). Also cast on one mob while another is engaged and compare the engaged mob's
  readings: `threat_join.py` counts such a cast as threat spread over every mob and leaves the interval out, which
  hasn't been checked in game. [PC tools](../docs/pc-tools.md#threat-samples-beside-the-log-threat_joinpy) describes the
  fields and the fit.
- **Krol'dok spell power.** In the 6 December log Holy spell power rose from
  67 to 89 after Shadow Oil had expired. The later boss gear records show no
  temporary weapon enchant. The source of the extra 22 points is still unknown.
  Future exports pair the addon's Holy reading with the native log reading.
- **Bank gear.** The bank scan kept from 9 December (13:48:36, 0.4.0) found one tab (`CharacterBankTab_1`, bag 6,
  48 slots), 15 kinds of consumable (35 items) and no gear. Open the bank again after storing gear there, then `/reload`.
- **Krol'dok five-piece.** The latest level-48 sheet has five pieces. The Zul'Farrak
  pulls were at level 47 with four pieces. A level-48 run can measure the uptime
  of the stacking Stamina proc and the amount of additional health it supplies.
- **Values that still count hits under listed auras.** `parse_combatlog.py` sums every hit, so its per-ability
  summaries (`log_summary`) count hits on mobs under the auras listed in `constants.yaml` (`target_effects`):
  Twilight Lieutenants under Shield Wall in Krol'dok take a quarter of the base, and warrior mobs in Defensive
  Stance in the November logs take 0.90 of it. Over the 6 December log the Shield Wall hits lower Holy Shield's mean
  hit from 96.11 to 94.75, Retribution Aura's from 17.18 to 16.87 and Seal of Fury's from 28.91 to 28.44. The
  exporter's per-hit values (each ability's mean and spell power fit) leave them out (`target_effects` in
  `constants.yaml`, `fpl_export.TargetAuras`). The export values it takes from the parser's per-pull sums don't: the
  crit multipliers, `SPIKE_DMG` (the parser's Mithril Shield Spike mean hit; the exporter's own spike hits rise 2.3%
  on the 6 December log without them), `CONST_DPS`, the Seal of Fury damage behind `ABSORB_EFF`, and `GLANCE_DMG`.
  No addon pull so far was in such a fight. The parser could use the same list; Claude Code left
  `parse_combatlog.py` to Codex.
- **The model's log-fit defaults.** `SOF_BASE`, `JOF_BASE`, `CONS_TICK`, `HSHIELD_DMG`, `RET_BASE` and
  `SPIKE_DMG` came with the baseline model files (`0335fe1`) as fits to the 6 December Krol'dok log. The repository
  doesn't record whether those fits used the damage dealt or the log's base figure. Over that log the exporter's
  per-hit means rise 1.4–2.5% when the hits under listed auras are left out; the base figures don't include those
  auras. A refit of that log without those hits would settle it.
- **Provisional target effects.** Berserker Stance (×1.10) rests on 11 Caverndeep Reavers in the 18 November log,
  and Curse of the Elements 1311677 (×1.08) on 3 mobs in the 6 December log; 1311676 measures 1.06 on 48 mobs. Both
  are listed, so their hits are left out whatever the multiplier. Run `pipeline/target_effects.py` on later logs
  with such mobs, or a warlock in the group, to firm up the values.
- **Righteous Fury: settled, multiply.** The 31 Wailing Caverns pulls of 9 December (0.4.0, threat samples and a
  matching log) read Holy threat per damage at 1.92 x physical (`threat_join.py --summary-only`), against 1.90 for
  `RF='mult'` and 1.50 for `'add'`. Claude Code switched the model to `mult` (PR 5, merged).
- **Threat sample timing.** The addon stores a reading only when it differs from the last one (`Threat.read`), so
  `threat_join.py` can't tell when an update arrived, and its time-shift scan rarely rules a shift out. Recording the
  time of the last unchanged read before each stored change would bound it. That is a Lua change, left to Codex.
- **Salvation spell IDs.** `threat_join.py` recognizes Blessing of Salvation at a pull's start by name only. None of
  the 20 logs on disk has it, so a pull that starts with it before `buff_info` has its name reads as Righteous Fury
  up or down. Add its IDs to `constants.yaml`, like `righteous_fury_spell_id`, from the first log that has it.
- **Snapshots that list no aura (Claude Code).** The exporter knows such a snapshot's buffs weren't read only from
  an attack speed faster than the weapon's or another snapshot with the same stats. #13 (your own Kings,
  Retribution Aura and Righteous Fury) with its list emptied exports as buff-free (`KINGS` 1.0, `RET` False); only
  the printed comparison with the pulls shows Kings and Retribution Aura in 5 of 5 pulls. Options: stop on any
  complete snapshot that lists no helpful aura (every snapshot read so far lists tracking and Retribution Aura), or
  take the selected pulls' starting auras as evidence. Fixing `Snap.auras` (below) removes the cause.
- **Conversion steps (Claude Code).** A return is compared only with stat values seen since the last step, so an
  offset after a lasting step, at a value from before it, isn't seen. Shifting the remembered values by each step
  was tried and dropped; the [check record](review-a1b4ac8-be14061.md#verification) gives the trade-off. Revisit
  with snapshots from a leveling session with several skill-ups.
- **Findings for Codex.** Claude Code's [review of `b2d2fb2..3b7cd22`](review-b2d2fb2-3b7cd22.md#open-codexs-files)
  lists 11 open findings in Codex's files, with evidence and suggested fixes: the approximate tooltip score's price
  of lost Intellect (medium), the level-47 replay's mana record (medium), six more in the rotation scripts and
  guide, two in `ItemScores.lua` and the design doc, and failed aura reads in `Snap.auras`, which left snapshot
  #12's aura list empty. The exporter now stops on such a snapshot and leaves it out of the conversion fits.
  The [check of `a1b4ac8..be14061`](review-a1b4ac8-be14061.md#verification) adds one in the buff table:
  `constants.yaml` gives Blessing of Wisdom an `mp5` effect, but the logs show its mana as
  `SPELL_PERIODIC_ENERGIZE` every 5 s (5,735 ticks on the character in the archived logs), like Mana Spring, which
  `GetManaRegen` leaves out (#1 and #2 record MP5 0.0 under it). If Wisdom is left out too, your own Wisdom on one
  snapshot stops another with the same stats, and `buff_independent` subtracts its mp5 (another paladin's rank 4
  added to #15 gives MP5 −30). Give Wisdom's rows a periodic effect like Mana Spring's `mana_per_s`, after a
  snapshot taken under Wisdom confirms it.

## Pull simulator (Claude Code)

`model/pull_sim.py`, `pipeline/pull_sim_report.py`, `tests/test_pull_sim.py` and
[the model doc](../docs/model/pull-simulator.md) are on `master` (PR 74). No Lua change. Self-reviewed by Claude
Code; no Codex review. The comparison with the logs is in
[parser validation](../docs/parser-validation.md#pull-simulator-against-the-logs-2026-12-11).

Branch `claude/neutral-attackers` from `0d25031` makes the parser take creatures with the neutral reaction bit
for enemies ([evidence](../docs/parser-validation.md#creatures-with-the-neutral-reaction-bit-2026-12-11)). On the
PC after it merges:

- Exports in `inputs/` written before it carry no `selection.pull_rules`. Their attacker counts and lengths are
  read from the log when a script pairs them again, but `FIGHT`, `HS_BLOCK`, `REDOUBT` and `log_summary` in them
  stay as written, without the Scarabs: a fresh Zul'Farrak export has `N_MOBS` 5 and `MOB_SPEED` 4.19 where the
  stored ones have 4 and 3.69. The refresh exports each run again, so only files kept by hand are affected.
- The level 47 character of `fpl_inputs_zulfarrak_2026-12-09.json` (snapshot #2) cannot be exported again, since
  the pinned SavedVariables hold that snapshot slimmed. Snapshots #3 and #4 are level 47 and whole there.
- The three tests that read local data were run against a copy of the PC's `inputs/`, pinned SavedVariables and
  logs: `test_pull_sim` passes, `test_score_pipeline` passes with the new group sizes (4 pulls with 2-4
  attackers, 9 with 5 or more), `test_rotation_report`'s comparison skips because snapshot #2 is slimmed.
- The refresh steps were run by hand on both dungeon runs with the staged data: export, `build_item_scores.py`
  and `rotation_report.py` finish for Wailing Caverns and for Zul'Farrak.

Open, in the order they matter for the rotation advice:

1. The background refresh (`fpl_refresh.py`) still builds `RotationData.lua` with `rotation_report.py`.
   `pull_sim_report.py --advise --addon-data` writes the same format. Before switching, replay a second at-level
   dungeon with `--validate` and compare the two scripts' picks on it.
2. Enemy dodges and parries are below the sheet plus the level term in both replayed runs (Zul'Farrak 43 dodges
   and 53 parries in 888 swings against 63 and 66 simulated). That comparison predates the rule for swings from
   behind (`Encounter.behind_share`); it has not been run again with it.
3. `rotation_search.optimize` ranks its beam by threat and keeps no state for the mana of a later fixed cast. In
   Zul'Farrak pull 57 every kept state had spent the mana the recorded Cleanse needs; the search now returns the
   fixed casts alone there. `run_priority` reserves that mana and the beam could do the same.
4. The global cooldown is 1.30 s under 15% haste in the Wailing Caverns log. The simulator shortens it with
   haste. `rotation_search.py` and the rate model use 1.5 s.
5. White swing crits take Classic's level term in the simulator's formula table and not in the rate model.
6. Not modeled: Hammer of Wrath and Exorcism damage, enemy spell damage in a described pull, resists, Windfury
   Totem (a replay repeats its logged attacks). Krol'dok and Badlands have no export with a matching log.
7. The model's built-in `HS_BLOCK` and `REDOUBT` are the tooltips' 0.30 and `SPIKE_PER_BLOCK` is pooled with
   hidden blocks; `BEHIND` and `SPIKE_PER_BLOCK` were counted without neutral attackers.

## Follow-up: splitting the largest files

`pipeline/fpl_export.py` is split by its section banners. Each function and table moved unchanged:

| Banners | Module |
|---|---|
| Shared names (paths, `Stop`, `V`, `rnd`, `load_constants`) | `fpl_common.py` |
| SavedVariables, with `lua_array_value`, `unit_stat` and `helpful_auras` | `fpl_sv.py` |
| Combat logs | `fpl_logs.py` |
| Snapshot: talents, spellbook; Items | `fpl_items.py` |
| Buffs | `fpl_buffs.py` |
| CHAR; Block value check | `fpl_char.py` |
| Conversion factors; Tooltip damage values | `fpl_fits.py` |
| Values from the combat logs, with `pull_buff_ids` | `fpl_logvalues.py` |
| Sections | `fpl_sections.py` |
| Model and diff; Main (`build`, `main`) | `fpl_export.py` |

The four helpers named with a module were defined in a later section than code that used them; they moved to the
module that uses them first, so no module imports a later one. `fpl_export.py` re-exports every name the modules
define, so `fe.<name>` works as before. A `mock.patch.object(fe, ...)` reaches only lookups in `fpl_export.py`
itself: the tests patch `load_sv` and `load_constants`, which `build` and `main` call there. A new test that
patches a name used inside one of the modules has to patch that module.

`addon/ForeverProtLogger/ForeverProtLogger.lua` is split the same way (0.5.4) into eight files the `.toc` loads in
banner order: `ForeverProtLogger.lua`, `Tooltips.lua`, `Events.lua`, `Snapshots.lua`, `Pulls.lua`, `Autolog.lua`,
`Probe.lua` and `Commands.lua`. Shared state goes through `ns.core` (see "Platform rules" in
[addon design](../docs/addon-design.md)). A test that loads an explicit file list takes the recorder's files from
`harness.CORE_FILES`.

## Rotation display (Claude Code)

On `master`: `addon/ForeverProtLogger/Rotation.lua` with its own SavedVariables `FPLRotationDB`; `rotation_report.py --addon-data`; `deploy.ps1` installs `inputs/RotationData.lua`. Mock tests in `tests/test_rotation_display.py`. Next: after a dungeon run and `/reload`, read `FPLRotationDB.pulls[].reads` to see which in-combat reads Forever allows, and adjust the fallbacks in the [design](../docs/addon-design.md#rotation-display-rotationlua).

## Notes for Codex

- `addon/ForeverProtLogger/ItemScores.lua` was changed by Claude Code at the user's request (PR 1, merged as 0.4.1,
  `claude/tooltip-stale-bags`): a bag or bank item missing from the score table now says whether the table is out of
  date or the item isn't saved yet, from the addon's own snapshots and bank scan.

## Local simulator development

Use the [project vision](../docs/project-vision.md) when extending the current model.

- The 15 saved character snapshots include the class talent tree. Identify the source of the separate Legacy point allocation and verify it against the character's UI. All 114 saved player aura rows are helpful; snapshot #12 lists none, probably because its aura reads failed. Player debuff capture and a timeline of other players' effects on enemies still need coverage.
- The parser supplies boss and pull records. The model already varies target count and uses per-pull mana and duration. Extend encounter descriptions with verified enemy classification, mechanics and timed interactions so that an elite pack and a boss can be compared explicitly.
- **Tooltip verification.** Version 0.4.0 returns saved swap scores and estimates for eligible new plain gear. The local level-48 cache covers nine bag items and four Zul'Farrak encounter profiles. The Python and Lua paths have been replayed with SavedVariables and native logs. Verify an actual bag hover after reload and a first-seen drop in the next run. [Scoring and regeneration](../README.md#encounter-gear-scores)
- **Rotation.** The [rotation comparison](../README.md#rotation-comparison) reconstructs a timed replay of Zul'Farrak and projects level-48 snapshot #13 onto it. It compares a reusable priority and a separate timed search with all 277 recorded casts across 16 pulls. A subsequent matching native log can test the priorities on a new run. The 70 Badlands pulls in the later SavedVariables had native logging off. The available Durotar log covers a different session. Further measurements should check per-target threat, the effects of changing Righteous Fury, movement and how much mana to retain between pulls.
