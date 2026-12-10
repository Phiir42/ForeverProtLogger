# Project handoff

Use this file when another agent needs to resume unfinished work. Include the
objective, branch or worktree, commit, and any uncommitted paths. Record what
was checked, what remains open, and the next action. Link to the relevant
diff, issue, or project document. Remove the entry when the work is resolved.
See the [shared instructions](../AGENTS.md) for review and test conventions.

## Open work

The 0.4.0 release on local `master` displays encounter gear scores and enables all-zone logging by default. Its model
uses archived combat and SavedVariables to calibrate Holy crit, Righteous Fury
mitigation and the Krol'dok four-piece bonus. The
[changelog](../CHANGELOG.md) lists the changes and the
[archive checks](../docs/parser-validation.md) give the combat log evidence.

- **Slimmed snapshots (Claude Code, next).** The addon keeps whole only the newest 20 snapshots
  (`settings.keep_full_snapshots`), and 15 were stored on 9 December alone. From the 21st, #1 is slimmed, and the
  README's Zul'Farrak recipe changes values with only notes to say why: with #1–#4 slimmed in memory, 13 values
  change, among them `HSTRIKE_BASE`, `MELEE_ACTIVE`, `RET_BASE` and `C_HSTRIKE`, which fall back to the model. The
  exporter names the slimmed snapshots in effect (`f3a9f7c`) but doesn't read their texts back from `DB.texts`.
  Safe to restore from it: spell ID to rank, and an item's tooltip when exactly one archived entry for its item
  string covers the snapshot's id. Not safe: spell tooltips (a spell has several texts as spell power changes, and
  their first and last snapshots can interleave), spell costs (not archived), and anything after `keep_texts`
  pruning. Test: slim #1–#4 in memory, rebuild, and require the Zul'Farrak export to equal today's. Files:
  `scripts/fpl_export.py` (`prepare_pulls`, `spell_ranks`, `tooltip_series`) and its tests.
- **Queued login snapshot (Claude Code).** Pull #1 of 9 December ran from 02:04:51.8 to 02:05:18.5, and login
  snapshot #1 is stamped 02:05:20, after the addon's 2 s deferral for combat. `fpl_export.snapshot_at` takes only a
  snapshot from before a pull's start, so that pull has no weapon, set bonuses or spell ranks, and Holy Strike's base
  leaves out its 3 hits. Accepting a login snapshot taken within the deferral after the pull's end would restore them
  (review of `b2d2fb2..3b7cd22`, export-2; check of `a1b4ac8..be14061`, docs-7).
- **Next dungeon recording.** The SavedVariables of 9 December hold 24 pulls from 0.2.0, 70 Badlands pulls from
  0.3.0 with threat samples but logging off, and 13 solo Durotar pulls from 0.4.0 with a matching log. On the
  Durotar pulls `scripts/threat_join.py` reads white swings at ×1.80 and Holy damage at ×3.42 from a few clean
  intervals (the multiplying Righteous Fury reading), but its fit needs longer pulls. Check `/fpl autolog` and
  `/fpl threat` before a dungeon run with 0.4.0, then save the run with `/reload`. With the matching native log,
  run `scripts/threat_join.py --summary-only` to compare the two Righteous Fury predictions. Verify the observed target
  aggro losses and whether the client exposes live Holy spell power at the start of an instance pull (the 13 Durotar
  pulls read it live outdoors). The [README](../README.md#threat-samples-beside-the-log-threat_joinpy) describes the
  fields and the fit.
- **Krol'dok spell power.** In the 6 December log Holy spell power rose from
  67 to 89 after Shadow Oil had expired. The later boss gear records show no
  temporary weapon enchant. The source of the extra 22 points is still unknown.
  Future exports pair the addon's Holy reading with the native log reading.
- **Bank gear.** The bank was scanned on 9 December at 13:48 with 0.4.0: one tab (`CharacterBankTab_1`, bag 6,
  48 slots), 15 consumable stacks and no gear. Open the bank again after storing gear there, then `/reload`.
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
  are listed, so their hits are left out whatever the multiplier. Run `scripts/target_effects.py` on later logs
  with such mobs, or a warlock in the group, to firm up the values.
- **Righteous Fury: add or multiply.** If a dungeon recording's fit agrees with the Durotar readings, switching `RF`
  to `mult` changes `ASSUMPTIONS` in `model/forever_prot_weights_model.py` (also read by
  `model/rotation_calibration.py` through `scripts/rotation_report.py`), every threat score and the generated `ItemScoreData.lua`. The Righteous Fury
  row of `model/forever-prot-stat-weights.md` ("read as additive") would follow. Claude Code left the model's choice
  to the user and Codex.
- **Threat sample timing.** The addon stores a reading only when it differs from the last one (`Threat.read`), so
  `threat_join.py` can't tell when an update arrived, and its time-shift scan rarely rules a shift out. Recording the
  time of the last unchanged read before each stored change would bound it. That is a Lua change, left to Codex.
- **Salvation spell IDs.** `threat_join.py` recognizes Blessing of Salvation at a pull's start by name only. None of
  the 20 logs on disk has it, so a pull that starts with it before `buff_info` has its name reads as Righteous Fury
  up or down. Add its IDs to `constants.yaml`, like `righteous_fury_spell_id`, from the first log that has it.
- **Findings for Codex.** Claude Code's [review of `b2d2fb2..3b7cd22`](review-b2d2fb2-3b7cd22.md#open-codexs-files)
  lists 12 open findings in Codex's files, with evidence and suggested fixes: the approximate tooltip score's price
  of lost Intellect (medium), the level-47 replay's mana record (medium), six more in the rotation scripts and
  guide, three in `ItemScores.lua` and the design doc, and failed aura reads in `Snap.auras`, which left snapshot
  #12's aura list empty. The exporter now stops on such a snapshot.

## In progress: Claude Code

Branch `claude/head-review` in the worktree `C:/CharacterExport-claude`, started from `3b7cd22` on 9 December.
Codex: please leave the files named here to this branch until the entry is removed.

- **Review of `b2d2fb2..3b7cd22`.** Review of the addon 0.4.0, export, parser, model, gear-score and rotation
  changes, and a re-check at `3b7cd22` of the 13 findings from the review of `a917947`. The
  [review record](review-b2d2fb2-3b7cd22.md) lists the findings, the commits on this branch that address them, and
  the open ones in Codex's files. Next: an independent check of `a1b4ac8..claude/head-review`, then a fast-forward of
  `master` and removal of this entry. Files: `scripts/fpl_export.py`, `model/model_modes.py`,
  `scripts/threat_join.py`, their tests, and the `threat_join` and `target_effects` blocks of `scripts/constants.yaml`.
  Documentation of these changes goes in `README.md`, `CHANGELOG.md` and `docs/addon-design.md`.

## Local simulator development

Use the [project vision](../docs/project-vision.md) when extending the current model.

- The 15 saved character snapshots include the class talent tree. Identify the source of the separate Legacy point allocation and verify it against the character's UI. All 114 saved player aura rows are helpful; snapshot #12 lists none, probably because its aura reads failed. Player debuff capture and a timeline of other players' effects on enemies still need coverage.
- The parser supplies boss and pull records. The model already varies target count and uses per-pull mana and duration. Extend encounter descriptions with verified enemy classification, mechanics and timed interactions so that an elite pack and a boss can be compared explicitly.
- **Tooltip verification.** Version 0.4.0 returns saved swap scores and estimates for eligible new plain gear. The local level-48 cache covers nine bag items and four Zul'Farrak encounter profiles. The Python and Lua paths have been replayed with SavedVariables and native logs. Verify an actual bag hover after reload and a first-seen drop in the next run. [Scoring and regeneration](../README.md#encounter-gear-scores)
- **Rotation.** The [rotation comparison](../README.md#rotation-comparison) reconstructs a timed replay of Zul'Farrak and projects level-48 snapshot #13 onto it. It compares a reusable priority and a separate timed search with all 277 recorded casts across 16 pulls. A subsequent matching native log can test the priorities on a new run. The 70 Badlands pulls in the later SavedVariables had native logging off. The available Durotar log covers a different session. Further measurements should check per-target threat, the effects of changing Righteous Fury, movement and how much mana to retain between pulls.
