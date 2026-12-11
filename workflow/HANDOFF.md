# Project handoff

Use this file when another agent needs to resume unfinished work. Include the
objective, branch or worktree, commit, and any uncommitted paths. Record what
was checked, what remains open, and the next action. Link to the relevant
diff, issue, or project document. Remove the entry when the work is resolved.
See the [shared instructions](../AGENTS.md) for review and test conventions.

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
