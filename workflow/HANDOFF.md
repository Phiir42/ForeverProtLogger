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

- **Next dungeon recording.** The saved data checked on 9 December has
  24 pulls from addon 0.2.0, including five outdoor Tanaris pulls with logging off.
  Check `/fpl autolog` and `/fpl threat` before a run with 0.4.0,
  then save the run with `/reload`. With the matching native log, run
  `scripts/threat_join.py --summary-only` to compare the two Righteous Fury
  predictions. Verify the observed target aggro losses and whether the client
  exposes live Holy spell power at pull start. The [README](../README.md)
  describes the fields and the fit.
- **Krol'dok spell power.** In the 6 December log Holy spell power rose from
  67 to 89 after Shadow Oil had expired. The later boss gear records show no
  temporary weapon enchant. The source of the extra 22 points is still unknown.
  Future exports pair the addon's Holy reading with the native log reading.
- **Bank gear.** The current SavedVariables have no bank scan. Open the bank
  once with the addon loaded and save the session before evaluating bank gear.
- **Krol'dok five-piece.** The latest level-48 sheet has five pieces. The Zul'Farrak
  pulls were at level 47 with four pieces. A level-48 run can measure the uptime
  of the stacking Stamina proc and the amount of additional health it supplies.

## In progress: Claude Code

Branch `claude/head-review` in the worktree `C:/CharacterExport-claude`, started from `3b7cd22` on 9 December.
Codex: please leave the files named here to this branch until the entry is removed.

- **Review of `b2d2fb2..3b7cd22`.** Read-only review of the addon 0.4.0, export, parser, model, gear-score and
  rotation changes, and a re-check at `3b7cd22` of the 13 findings from the review of `a917947`. Fixes for findings
  that still reproduce go in small commits on this branch. Files: `scripts/fpl_export.py`, `model/model_modes.py`,
  `scripts/threat_join.py`, their tests.
- **Effects on the target in the log fits.** Twilight Lieutenants (NPC 258104) cast Shield Wall (spell 1277424) on
  themselves. Hits landed on one during it are 0.25 of the same ability's hits on the same mob at the same spell
  power (the 6 December Krol'dok log, and 22:42-22:50 in the 8 December log). The export's log fits leave out only
  hits on a mob under your own Judgement of the Crusader, so an export window with those fights includes them. Plan: track auras on hostile units through the log scan, leave hits on a target under a
  listed damage-changing aura out of the fits, list such auras in `constants.yaml` (`target_effects`), report
  unlisted auras that were up during the fitted hits, and add `scripts/target_effects.py` to measure an aura's effect
  on hits against the same mob. Files: `scripts/fpl_export.py` (log scan and fits), `scripts/constants.yaml`,
  `scripts/target_effects.py`, tests, README.

## Local simulator development

Use the [project vision](../docs/project-vision.md) when extending the current model.

- The nine saved character snapshots include the class talent tree. Identify the source of the separate Legacy point allocation and verify it against the character's UI. All 84 saved player aura rows are helpful. Player debuff capture and a timeline of other players' effects on enemies still need coverage.
- The parser supplies boss and pull records. The model already varies target count and uses per-pull mana and duration. Extend encounter descriptions with verified enemy classification, mechanics and timed interactions so that an elite pack and a boss can be compared explicitly.
- **Tooltip verification.** Version 0.4.0 returns saved swap scores and estimates for eligible new plain gear. The local level-48 cache covers nine bag items and four Zul'Farrak encounter profiles. The Python and Lua paths have been replayed with SavedVariables and native logs. Verify an actual bag hover after reload and a first-seen drop in the next run. [Scoring and regeneration](../README.md#encounter-gear-scores)
- **Rotation.** The [rotation comparison](../README.md#rotation-comparison) reconstructs a timed replay of Zul'Farrak and projects level-48 snapshot #13 onto it. It compares a reusable priority and a separate timed search with all 277 recorded casts across 16 pulls. A subsequent matching native log can test the priorities on a new run. The 70 Badlands pulls in the later SavedVariables had native logging off. The available Durotar log covers a different session. Further measurements should check per-target threat, the effects of changing Righteous Fury, movement and how much mana to retain between pulls.
