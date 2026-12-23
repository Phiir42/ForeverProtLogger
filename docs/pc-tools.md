# PC tools

The Python scripts that read the native combat log and the SavedVariables, and the model modes that use their output. The [README](../README.md) covers install, gear scores and commands.

Each page below describes a group of scripts: what each one reads and writes, its flags, and how to read its report.

## [Recording and export](tools/capture.md)

The mana probe, the combat log parser, the model export and the readers that join addon records to the log.

- [Combat log parser (`parse_combatlog.py`)](tools/capture.md#combat-log-parser-parse_combatlogpy)
- [Model inputs (`fpl_export.py`)](tools/capture.md#model-inputs-fpl_exportpy)
- [Threat samples beside the log (`threat_join.py`)](tools/capture.md#threat-samples-beside-the-log-threat_joinpy)
- [Effects on the target (`target_effects.py`)](tools/capture.md#effects-on-the-target-target_effectspy)
- [The model's modes (`weights_cli.py`)](tools/capture.md#the-models-modes-weights_clipy)
- [In-game self-checks (self_checks.py)](tools/capture.md#in-game-self-checks-self_checkspy)

## [Gear scores and plans](tools/gear.md)

Tooltip scores, unowned items, effect coverage, the upgrade plan and the gear comparisons.

- [Gear scores in tooltips (`build_item_scores.py`)](tools/gear.md#gear-scores-in-tooltips-build_item_scorespy)
- [Items you don't have yet (`prescore_items.py`)](tools/gear.md#items-you-dont-have-yet-prescore_itemspy)
- [Item effect coverage (`effect_coverage.py`)](tools/gear.md#item-effect-coverage-effect_coveragepy)
- [Upgrade plan by dungeon (`gear_plan.py`)](tools/gear.md#upgrade-plan-by-dungeon-gear_planpy)
- [Complete inventory sets](tools/gear.md#complete-inventory-sets)
- [Gear comparison (gear_comparison.py)](tools/gear.md#gear-comparison-gear_comparisonpy)

## [Calibrations, history and enemies](tools/calibration.md)

Fits from the logs, the dungeon history, enemy kinds and health, projected dungeons, healing received and the replays of older pulls.

- [Wisdom calibration (`wisdom_calibration.py`)](tools/calibration.md#wisdom-calibration-wisdom_calibrationpy)
- [Defensive and item effects (`defense_calibration.py`)](tools/calibration.md#defensive-and-item-effects-defense_calibrationpy)
- [Dungeon history (`dungeon_history.py`)](tools/calibration.md#dungeon-history-dungeon_historypy)
- [Enemy kinds (`enemy_profiles.py`)](tools/calibration.md#enemy-kinds-enemy_profilespy)
- [Projected dungeons (`upcoming_dungeons.py`)](tools/calibration.md#projected-dungeons-upcoming_dungeonspy)
- [Boss spells (`boss_spell_scan.py`, `boss_spell_build.py`)](tools/calibration.md#boss-spells-boss_spell_scanpy-boss_spell_buildpy)
- [Attack outcomes by level gap (`level_gap_outcomes.py`)](tools/calibration.md#attack-outcomes-by-level-gap-level_gap_outcomespy)
- [Crit by level gap against the sheet (`level_crit.py`)](tools/calibration.md#crit-by-level-gap-against-the-sheet-level_critpy)
- [Reckoning and Redoubt proc rates (`reckoning_rate.py`, `redoubt_rate.py`)](tools/calibration.md#reckoning-and-redoubt-proc-rates-reckoning_ratepy-redoubt_ratepy)
- [Enemy health audit (enemy_health.py)](tools/calibration.md#enemy-health-audit-enemy_healthpy)
- [Replay exports with the sheet of their day (replay_exports.py)](tools/calibration.md#replay-exports-with-the-sheet-of-their-day-replay_exportspy)
- [Replays of pulls before the addon recorded (log_sheet_replays.py)](tools/calibration.md#replays-of-pulls-before-the-addon-recorded-log_sheet_replayspy)
- [Healing received (incoming_healing.py)](tools/calibration.md#healing-received-incoming_healingpy)

## [Performance and rotation reports](tools/reports.md)

The after-run reports, the rotation comparisons and the simulator studies.

- [Post-dungeon performance (`performance_report.py`)](tools/reports.md#post-dungeon-performance-performance_reportpy)
- [Recorded pulls against other priorities (`rotation_report.py`)](tools/reports.md#recorded-pulls-against-other-priorities-rotation_reportpy)
- [A made-up fight (`rotation_theory.py`)](tools/reports.md#a-made-up-fight-rotation_theorypy)
- [Whole pulls, simulated (`pull_sim_report.py`)](tools/reports.md#whole-pulls-simulated-pull_sim_reportpy)
- [Advice orders over whole runs (`run_orders.py`)](tools/reports.md#advice-orders-over-whole-runs-run_orderspy)
- [Whole runs predicted in advance (`holdout_runs.py`)](tools/reports.md#whole-runs-predicted-in-advance-holdout_runspy)
- [After each dungeon run (`after_run.py`)](tools/reports.md#after-each-dungeon-run-after_runpy)
- [Advisor duration checks](tools/reports.md#advisor-duration-checks)
- [Shared pack comparisons (live_encounters.py)](tools/reports.md#shared-pack-comparisons-live_encounterspy)
- [Replay experiment flags (replay_experiment.py)](tools/reports.md#replay-experiment-flags-replay_experimentpy)
- [Auto objective switch thresholds (switch_thresholds.py)](tools/reports.md#auto-objective-switch-thresholds-switch_thresholdspy)
- [Defensive cooldown thresholds (defensive_thresholds.py)](tools/reports.md#defensive-cooldown-thresholds-defensive_thresholdspy)
- [The advice against your casts (advice_vs_play.py)](tools/reports.md#the-advice-against-your-casts-advice_vs_playpy)
- [Seal of Light, Seal of Justice and Blessing of Sacrifice (`seal_comparison.py`)](tools/reports.md#seal-of-light-seal-of-justice-and-blessing-of-sacrifice-seal_comparisonpy)
- [Banking mana with Seal of Wisdom (wisdom_plan.py)](tools/reports.md#banking-mana-with-seal-of-wisdom-wisdom_planpy)
- [Simulator error by mechanic (sim_errors.py)](tools/reports.md#simulator-error-by-mechanic-sim_errorspy)
- [Shield and mana evidence (shield_audit.py)](tools/reports.md#shield-and-mana-evidence-shield_auditpy)

## Offline dungeon reviews

- [Interactive replay and adaptive mana comparisons](tools/dungeon-replay.md)
- [Planning mana over a whole run](tools/run-planner.md)
- [Party simulation and threat recovery](tools/party-sim.md)
- [Party outcomes across recorded runs](tools/party-validation.md)
- [Simulated fight lengths](tools/dynamic-fights.md)
- [Enemy swings and healer pressure](tools/party-threat.md)
- [When enemies turn to the healer](tools/healer-attacks.md)
- [Choosing a cooldown from earlier visits](tools/reports.md#choosing-a-cooldown-from-earlier-visits-cooldown_timingpy)
- [What would change the installed advice](tools/flip-maps.md)
- [When to spend each long cooldown, simulated](tools/cooldown-planner.md)

## [Talents and consumables](tools/talents.md)

The talent order, consumables by value per gold and the in-game advice table.

- [Talent order to 60 (`talent_path.py`)](tools/talents.md#talent-order-to-60-talent_pathpy)
- [Talent order on the event simulator (`talent_events.py`)](tools/talents.md#talent-order-on-the-event-simulator-talent_eventspy)
- [Talent builds over whole runs (`talent_runs.py`)](tools/talents.md#talent-builds-over-whole-runs-talent_runspy)
- [Consumables by value per gold (`consumables.py`, `auction_prices.py`)](tools/talents.md#consumables-by-value-per-gold-consumablespy-auction_pricespy)
- [Talent order and consumables in game (`advice_data.py`)](tools/talents.md#talent-order-and-consumables-in-game-advice_datapy)

## [Refresh, service and running the reports](tools/refresh.md)

The background refresh, the hands-off service and the commands that run each report by hand.

- [Background refresh (`fpl_refresh.py`)](tools/refresh.md#background-refresh-fpl_refreshpy)
- [Installed versions (`version_service.py`)](tools/refresh.md#installed-versions-version_servicepy)
- [Preparing the service folder (`version_setup.py`)](tools/refresh.md#preparing-the-service-folder-version_setuppy)
- [Service in the checkout (`fpl_service.py`)](tools/refresh.md#service-in-the-checkout-fpl_servicepy)
- [Running the reports](tools/refresh.md#running-the-reports)
