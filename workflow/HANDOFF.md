# Project handoff

Use this file when another agent needs to resume unfinished work. Include the
objective, branch or worktree, commit, and any uncommitted paths. Record what
was checked, what remains open, and the next action. Link to the relevant
diff, issue, or project document. Remove the entry when the work is resolved.
See the [shared instructions](../AGENTS.md) for review and test conventions.

## Branch `codex/integration` (PR 80), 13 December 2026

### 0.5.67 mana observations for Claude

Resume in `C:\CharacterExport` on `codex/integration`. Codex implemented
and deployed 0.5.67 in the commit titled `Record mana affordability for combat log validation`
with parent `5bc6f85`. Review that commit with `git show :/Record.mana.affordability`,
including `pipeline/mana_probe.py`, `tests/test_mana_probe.py` and
`docs/model/hidden-mana.md`.

Chris wants to validate mana affordability before using it to change Wisdom,
Judgement, Consecration or Sustain recommendations. The recorder in
`addon/ForeverProtLogger/Pulls.lua` runs independently of the panel.
It records 12 exact spell IDs, both availability flags and price, plus
player cast times, in [pull.mana_probe](../docs/savedvariables-schema.md#mana-affordability).
No new signal affects live recommendations. The [research](../docs/model/hidden-mana.md)
and [retrospective comparison](../docs/parser-validation.md#mana-thresholds-and-swift-judgement-13-december-2026)
explain the budgets. The comparison assumed ideal flags.

After Chris's next session and save, run
`.\.venv\Scripts\python.exe pipeline\mana_probe.py > inputs\mana-probe.json`.
If no probes exist, check the installed version, completed pulls and most
recent logout or reload. See [PC tools](../docs/pc-tools.md#mana-affordability-mana_probepy)
for inputs, alignment and exclusions. Examine caps, failed or unaligned
pulls, missing prices and unconfirmed ranks first. For Holy Light 1042,
3472 and 10328 and Righteous Fury 25780 compare covered and shortage
observations separately. Inspect conflicts by target, cast timing and
discounts. Keep nearby readings separate from bracketed ones. A false
shortage flag alone cannot establish affordability. Record results in
`docs/parser-validation.md` and keep raw files local. The next decision
is which thresholds, if any, support the reserve checks in
`RotationAdvice.lua`. Verify again after rank or cost changes.

Codex self-reviewed the changes and verified the installed manifest and
24 file hashes. Ruff and Luacheck passed. The full suite ran 1,587 tests
with one skip because the pinned save has a slimmed snapshot 2. The
Zul'Farrak comparison passed separately with the intact 9 December backup.
All four mana tests passed. A mock pull survived a SavedVariables round
trip. The configured save predates the probes. No independent review or
live 0.5.67 observations yet.

### Prior work on [PR 80](https://github.com/Phiir42/ForeverProtLogger/pull/80)

Codex implemented and self-reviewed two commits on Claude's `7ef9138`.
Review `7ef9138..64f49a7` before merging. Commit `5bc6f85` updated the handoff.

- `6b7dcc1` synchronizes the rotation badge and attacker count, simplifies `pipeline/mana_audit.py`
  and fixes the recorded Zul'Farrak test expectations for [pull 57](../docs/parser-validation.md#zulfarrak-rotation-groups-2026-12-13).
- `64f49a7` implements Chris's requested behavior in `RotationBuffs.lua`, `RotationPanel.lua` and
  `Options.lua`. Show carried prep items out of combat everywhere, including solo outdoors.
  Keep missing items in Options. Mithril Head Trout works with the existing advice table.
  See [prep and talents](../docs/user-guide.md#prep-and-talents) and `tests/test_prep_inventory.py`.

Before 0.5.67, Codex deployed 0.5.66 and verified the installed manifest and 24 files. The Lua mock showed seven
trout with the installed advice table. The full suite ran 1,583 tests with one skip because the pinned
save lacks a complete snapshot #2. The skipped rotation comparison passed separately with the intact
9 December backup. Ruff and Luacheck passed. No live client check or independent review yet.

After Chris reloads the UI, verify the [0.5.66 checks](IN_GAME_CHECKS.md) in the Forever client,
including the solo reminders, active buff suppression and the missing-items popup above Settings.

The defense calibration and related fits still need to account for the share of incoming swings
from behind. See [open work](#open-work).

## Checks named by builds 0.5.14 to 0.5.59

Codex built these on 11 and 12 December; the work is committed on `codex/integration` and the [changelog](../CHANGELOG.md) describes each build. Each line is the check its build asked for, newest first. None is recorded as done. A line without a version belongs to a script or model change between builds.

- 0.5.59: Check `/fpl threat` after the next party pull. Evidence: [selected target aggro losses](../docs/parser-validation.md#selected-target-aggro-losses-12-december-2026).
- 0.5.58: Check the first live party reads after reload. Evidence: [threat changes between samples](../docs/parser-validation.md#threat-changes-between-samples-12-december-2026).
- 0.5.57: Check tanking flag availability during live party combat. Evidence: [threat recovery with hidden amounts](../docs/parser-validation.md#threat-recovery-with-hidden-amounts-12-december-2026).
- 0.5.56: Check live hold behavior when mana, threat and target identity are readable. Evidence: [Wisdom hold after healing](../docs/parser-validation.md#wisdom-hold-through-a-health-reset-12-december-2026).
- Compare discrete returns near the cap when native overflow becomes available. Evidence: [Wisdom overflow](../docs/parser-validation.md#wisdom-returns-near-the-mana-cap-12-december-2026).
- Check gross versus usable Wisdom returns near the mana cap before changing the seal planner. Evidence: [first-tick report](../docs/parser-validation.md#consecration-first-tick-coverage-12-december-2026).
- Check first damage ticks for evidence that judged enemies were actually inside Consecration. Evidence: [multi-target Wisdom report](../docs/parser-validation.md#consecration-and-multiple-judgements-of-wisdom-12-december-2026).
- 0.5.55: Check the first live paired Consecration after reload for the original and latest ranks. Evidence: [paired rank diagnostics](../docs/parser-validation.md#consecration-rank-on-paired-hints-12-december-2026).
- Compare the next low-mana pairs against actual addon hints before changing live pairing rules. Evidence: [mana for adjacent Judgements](../docs/parser-validation.md#mana-for-adjacent-judgements-12-december-2026).
- 0.5.54: Check live rank advice when cooldown fields are hidden after a reload. Evidence: [Holy Shield reserve after reload](../docs/parser-validation.md#holy-shield-reserve-after-reload-12-december-2026).
- Compare errors and later failures on the next independent run before changing live timing. Evidence: [recovery timing across a full schedule](../docs/parser-validation.md#recovery-timing-across-a-full-schedule-12-december-2026).
- Check whether the next independent recording also shows excess recovery in long intervals before changing the replay. Evidence: [mana gap before Holy Shield](../docs/parser-validation.md#mana-gap-before-holy-shield-12-december-2026).
- Compare Holy Shield payments on another recording with more than one isolated sample. Evidence: [confirmed discounts](../docs/parser-validation.md#discounts-at-aura-interval-boundaries-12-december-2026).
- 0.5.53: Check the next at-level pack with balanced scores and confirm recent cast payments against player readings. Evidence: [mana and duration of aura intervals](../docs/parser-validation.md#mana-and-duration-of-aura-intervals-12-december-2026).
- 0.5.53: Check the next at-level pack for aura changes and compare the recorded count with the native timeline. Evidence: [trash aura scores](../docs/parser-validation.md#trash-aura-scores-by-attacker-count-12-december-2026).
- 0.5.52: Check the green border on button 1 after the next client reload. Evidence: [Consecration macro border](../docs/parser-validation.md#consecration-macro-border-12-december-2026).
- Check the estimate on the next large trash pull, especially any attackers with only one recorded event. Evidence: [trash attacker overlap](../docs/parser-validation.md#trash-attacker-overlap-12-december-2026).
- 0.5.51: Check the measured aura scores against new boss fights with adds. Evidence: [overlapping attackers](../docs/parser-validation.md#overlapping-attackers-12-december-2026).
- 0.5.50: Check the next live named boss pull with multiple attackers for the aura source. Evidence: [combat aura selection with adds](../docs/parser-validation.md#combat-aura-selection-with-adds-12-december-2026).
- 0.5.49: Compare the recommendations after more multi-attacker kills. Evidence: [gear scores with adds](../docs/parser-validation.md#gear-scores-for-boss-pulls-with-adds-12-december-2026).
- Compare future boss-only forecasts after reload. Evidence: [single-boss timing](../docs/parser-validation.md#single-boss-timing-samples-12-december-2026).
- 0.5.48: Check live encounter end events and remaining counts. Evidence: [remaining attackers](../docs/parser-validation.md#remaining-attackers-after-a-boss-12-december-2026).
- 0.5.47: Confirm profile selection after the next live instance transfer. Evidence: [instance changes](../docs/parser-validation.md#instance-changes-and-named-bosses-12-december-2026).
- Check the results on an independent run before recommending a revised order. Evidence: [order selection at delayed inputs](../docs/parser-validation.md#selecting-priorities-with-input-delays-12-december-2026).
- Check whether alternative spell orders improve results at measured input delays before changing the installed priority. Evidence: [priority cast spacing](../docs/parser-validation.md#priority-cast-spacing-12-december-2026).
- 0.5.46: Check later paired cast records against the next dungeon log. Evidence: [native cast spacing](../docs/parser-validation.md#native-cast-spacing-12-december-2026).
- 0.5.45: Check the next saved pair records against native cast times. Evidence: [paired cast observations](../docs/parser-validation.md#paired-cast-observations-12-december-2026).
- 0.5.44: Compare the next live paired recommendations with the active profile. Evidence: [paired spell priority](../docs/parser-validation.md#paired-spell-priority-12-december-2026).
- 0.5.43: Check the next live pull for readable cost and usability fields. Evidence: [paid pairs with hidden mana](../docs/parser-validation.md#paid-pairs-with-hidden-mana-12-december-2026).
- 0.5.42: Check actual rank advice after learning Rank 4. Evidence: [new rank checks](../docs/parser-validation.md#consecration-after-learning-a-rank-12-december-2026).
- 0.5.41: Check the panel after a client reload if a number-row shortcut is intercepted. Evidence: [shortcut conflicts](../docs/parser-validation.md#consecration-shortcut-conflicts-12-december-2026).
- Compare the next independent run before adopting periodic recovery. Evidence: [periodic spirit recovery](../docs/parser-validation.md#periodic-spirit-recovery-12-december-2026).
- Test whether a model with periodic mana updates predicts the observed payment balances across runs before changing rotation decisions. Evidence: [mana after paid casts](../docs/parser-validation.md#mana-after-paid-casts-12-december-2026).
- Check whether the excess at payment persists into the first later reading using spells with validated costs. Evidence: [mana readings at paid casts](../docs/parser-validation.md#mana-readings-at-paid-casts-12-december-2026).
- Compare the final step into paid casts with intermediate samples across the four runs before changing spirit recovery. Evidence: [recovery around five seconds](../docs/parser-validation.md#recovery-around-five-seconds-12-december-2026).
- Check the selected run in `last-refresh.md` after a level change.
- Check `last-refresh.md` after the next real save failure.
- 0.5.40: Check later live forecasts before changing aggro decisions. Evidence: [party threat forecasts](../docs/parser-validation.md#party-threat-forecasts-12-december-2026).
- 0.5.39: Check actual casts in the next saved diagnostics. Evidence: [Consecration hint comparisons](../docs/parser-validation.md#consecration-hint-comparisons-12-december-2026).
- Compare the simulation's mixed ranks with future live casts.
- 0.5.37: Check the first eligible partial-mana forecast against native balances when available. Evidence: [opening mana forecasts](../docs/parser-validation.md#opening-mana-forecasts-12-december-2026).
- 0.5.36: Check `reads.opening_mana` and the resulting spend estimate on future dungeon pulls. Evidence: [starting mana for objectives](../docs/parser-validation.md#starting-mana-for-objectives-12-december-2026).
- 0.5.35: Compare live mana spending on a later run. Evidence: [objective plan duration](../docs/parser-validation.md#objective-plan-duration-12-december-2026).
- 0.5.34: Check the live diagnostic on the next rank change. Evidence: [Consecration rank changes](../docs/parser-validation.md#consecration-rank-changes-12-december-2026).
- Check damage coverage on a higher-damage session before revising the talent optimizer's uptime estimate. Evidence: [Iron Creed timing](../docs/parser-validation.md#iron-creed-timing-12-december-2026).
- Check the percentage estimate at a different armor baseline when recorded. Evidence: [Inspiration armor](../docs/parser-validation.md#inspiration-armor-12-december-2026).
- 0.5.33: Check the panel hint in combat and compare armor on another matched pair with Inspiration. Evidence: [macro hints and temporary buffs](../docs/parser-validation.md#macro-hints-and-temporary-buffs-12-december-2026).
- 0.5.31: Confirm live pre-pull recommendations when a blessing is missing or near expiration. Evidence: [blessing comparisons](../docs/parser-validation.md#blessing-comparisons-12-december-2026).
- 0.5.30: Confirm the live highlight after reload. Evidence: [macro spell IDs](../docs/parser-validation.md#macro-spell-ids-12-december-2026).
- Check the 0.15 s scenario on the next independent run before changing live recommendations. Evidence: [spirit recovery sensitivity](../docs/parser-validation.md#spirit-recovery-sensitivity-12-december-2026).
- Check the remaining Holy Shield shortfall against another run before changing regeneration timing. Evidence: [spell affordability and expired buffs](../docs/parser-validation.md#spell-affordability-and-expired-buffs-12-december-2026).
- 0.5.28: After reload, `/fpl rotation check 1` shows active and configured key actions. Evidence: [action binding checks](../docs/parser-validation.md#action-binding-checks-12-december-2026).
- 0.5.26: Check the next save for `reads.ground_reserve` alongside `reads.ground_macro`. Evidence: [Holy Shield reserve rule](../docs/parser-validation.md#holy-shield-reserve-checks-12-december-2026).
- 0.5.25: After the next save with 0.5.25 loaded, check `inputs/auto/accuracy.md` for the last count and macro indicators. Evidence: [recap diagnostics](../docs/parser-validation.md#pull-recap-and-macro-diagnostics-12-december-2026).
- 0.5.24: After reload, check whether the client exposes the macro text and shows SHIFT and CTRL on the player's action bar. Evidence: [Consecration macro checks](../docs/parser-validation.md#consecration-macro-button-12-december-2026).
- After a player reload and a new pull, check the saved addon version, `usable_mana`, `stance_forms`, enemy count, opener and aura changes.
- Check the next mixed-haste run with an intact snapshot for changes in the selected execute window. Evidence: [Hammer timings](../docs/parser-validation.md#hammer-of-wrath-by-pull-haste-12-december-2026).
- Check the next isolated Gelihast pull for the history indicator after reload. Evidence: [Geilhast encounter times](../docs/parser-validation.md#geilhast-encounter-times-12-december-2026).
- 0.5.20: After the player reloads, check for `duration.planSpend` from `Rotation.lua` and objective errors in `inputs/auto/accuracy.md`. Evidence: [opening mana estimates](../docs/parser-validation.md#opening-mana-estimates-12-december-2026).
- 0.5.19: Check the next client save for rank-specific spell IDs and combat mana visibility after reload. Evidence: [Consecration ranks](../docs/parser-validation.md#consecration-ranks-12-december-2026).
- Check the next dungeon save for readings on the new build.
- 0.5.16: Check the empty aura reminder and stance highlight on the client after reload.
- The client still needs to confirm this during Hammer of Wrath and confirm that the aura highlight persists until switching. Check the next save for current cast, channel and aura visibility before changing fallback behavior.
- 0.5.14: After the client reloads, check the opening profiles, revised forecasts and offline mana comparisons in `inputs/auto/accuracy.md`. Evidence: [advisor duration matches](../docs/parser-validation.md#advisor-duration-matches-12-december-2026).
- After a party run on this build, inspect the saved rotation reads and the live advisor section of the accuracy report for target health, party threat and power coverage. Compare the timing of the first regeneration samples after five seconds with `pipeline/mana_audit.py` before changing the spirit model in `model/rotation_search.py`.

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
6. The group's healer is in the simulator (`Encounter.healer`, fitted as `incoming_healing.GROUP_HEALER`). Chris
   chose lowest health first for survival (14 December). `pull_sim_report.pick` follows it (`--advise` and the
   performance report's sections), and so do the gear event corrections (`gear_comparison.event_corrections`)
   and the pack orders `live_encounters` installs. The rate model (`rotation_report.py`, `rotation_cumulative`,
   the 1-attacker and boss item scores, `joint_search.py`) still ranks survival by damage taken, since it has
   no health over time. The 5+ attacker correction is skipped while that band's order has a fault.
   The held-out check runs 14% low on healer mana and Renew casts (the December healer used Renew more often).
   Self-heals other than Touch of the Grave (Lay on Hands, potions, Krol'dok Resolve) are replayed from the log
   in the healer check but not modeled.
7. Not modeled: Exorcism damage, Touch of the Grave's heal in the survival objective and its threat, the
   level rule behind that heal, enemy spell damage in a described pull, resists, Windfury
   Totem (a replay repeats its logged attacks). Krol'dok and Badlands have no export with a matching log.
   The rate model and `encounter_scores.py` do not know dual wielding enemies; the simulator does.
   `sim_errors.py` still lists Sandfury Shadowhunter crits and Consecration on one attacker
   ([parser validation](../docs/parser-validation.md#simulator-error-by-mechanic-and-group-13-december-2026)).
8. The model's built-in `HS_BLOCK` and `REDOUBT` are the tooltips' 0.30 and `SPIKE_PER_BLOCK` is pooled with
   hidden blocks; `BEHIND` and `SPIKE_PER_BLOCK` were counted without neutral attackers.

## Rotation display (Claude Code)

On `master`: `addon/ForeverProtLogger/Rotation.lua` with its own SavedVariables `FPLRotationDB`; `rotation_report.py --addon-data`; `deploy.ps1` installs `inputs/RotationData.lua`. Mock tests in `tests/test_rotation_display.py`. Next: after a dungeon run and `/reload`, read `FPLRotationDB.pulls[].reads` to see which in-combat reads Forever allows, and adjust the fallbacks in the [design](../docs/addon-design.md#rotation-display-rotationlua).

## Local simulator development

Use the [project vision](../docs/project-vision.md) when extending the current model.

- The 15 saved character snapshots include the class talent tree. Identify the source of the separate Legacy point allocation and verify it against the character's UI. All 114 saved player aura rows are helpful; snapshot #12 lists none, probably because its aura reads failed. Player debuff capture and a timeline of other players' effects on enemies still need coverage.
- The parser supplies boss and pull records. The model already varies target count and uses per-pull mana and duration. Extend encounter descriptions with verified enemy classification, mechanics and timed interactions so that an elite pack and a boss can be compared explicitly.
- **Tooltip verification.** Version 0.4.0 returns saved swap scores and estimates for eligible new plain gear. The local level-48 cache covers nine bag items and four Zul'Farrak encounter profiles. The Python and Lua paths have been replayed with SavedVariables and native logs. Verify an actual bag hover after reload and a first-seen drop in the next run. [Scoring and regeneration](../docs/user-guide.md#encounter-gear-scores)
- **Rotation.** The [rotation comparison](../docs/pc-tools.md#rotation-comparison) reconstructs a timed replay of Zul'Farrak and projects level-48 snapshot #13 onto it. It compares a reusable priority and a separate timed search with all 277 recorded casts across 16 pulls. A subsequent matching native log can test the priorities on a new run. The 70 Badlands pulls in the later SavedVariables had native logging off. The available Durotar log covers a different session. Further measurements should check per-target threat, the effects of changing Righteous Fury, movement and how much mana to retain between pulls.
