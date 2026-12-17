# Project handoff

Use this file when another agent needs to resume unfinished work. Include the
objective, branch or worktree, commit, and any uncommitted paths. Record what
was checked, what remains open, and the next action. Link to the relevant
diff, issue, or project document. Remove the entry when the work is resolved.
See the [shared instructions](../AGENTS.md) for review and test conventions.

## Overnight report, 17 December 2026

OpenAI Codex implemented and self-reviewed these pull requests against master. Each passed the pull request
gate before merge. The base of this report on `codex/replay-types` was `13cf29d`.
At 05:54 Eastern the PC service installed master a96cfd9 (#371) after 370 fast tests. The installed TOC
reads 0.5.144. The latest table refresh reported level 52, snapshot 275. The last client save still
showed 0.5.138 and snapshot 272. Leave later installations to the service.
Weekly usage remaining was 28% when work stopped.

### Merged pull requests

| PR | Change |
|---|---|
| #332 | Stop generated swings for six fleeing enemy types at or below 10% health. |
| #333 | Report variation, bias and outliers in lowest-health replays. |
| #334 | Check unannotated bodies by default and list the modules still excluded. |
| #335 | Split six functions in the pull simulator. |
| #336 | Declare shared simulator state for mypy. |
| #337 | Check healer state and observations and separate healer decisions. |
| #338 | Check item, enchant, spell and proc calculations. |
| #339 | Separate tooltip triggers, effects and proc rates. |
| #340 | Separate gear plan, swap and encounter scoring calculations. |
| #341 | Separate stat changes and gear comparison results. |
| #342 | Declare log event fields and check mana, debuff and proc reports. |
| #343 | Check event timelines and separate aura, swing and timer calculations. |
| #344 | Compare additional openings inferred from landed swings and audit healer deaths. |
| #345 | Check saved run, snapshot and refresh records. |
| #346 | Check score tables and separate armor kit, blessing and attacker calculations. |
| #347 | Fix the historical test fixture and correct the Eastern-time validation results. |
| #348 | Check rotation inputs and separate profile and formula comparisons. |
| #349 | Separate saved pull selection, spell lookup and equipment comparisons. |
| #350 | Check item and aura parsers and separate effect checks. |
| #351 | Check mana payments and separate recovery comparisons. |
| #352 | Check combat log records and separate regeneration, spell ranks and enchants. |
| #353 | Check combat summaries and separate equipment and aura records. |
| #354 | Check stat conversions and separate tooltip and Spirit calculations. |
| #355 | Check export inputs and separate bootstrap errors and comparison flags. |
| #356 | Separate replay targets, fixed casts and shield matching. |
| #357 | Separate swing outcomes, errors and shield reports in replay validation. |
| #358 | Check run predictions and separate stat changes and report rows. |
| #359 | Check talent builds and separate spell discounts from other talent effects. |
| #360 | Check threat samples and separate player events, reading lag and aura state. |
| #361 | Separate Consecration and paired mana returns in Wisdom calibration. |
| #362 | Check defensive observations and separate shields and critical strike estimates. |
| #363 | Separate the Iron Creed timing comparison in performance reports. |
| #364 | Check lifetime and projection records and separate health corrections and scaling. |
| #365 | Separate health events, history refresh and cumulative sampling. |
| #366 | Separate player level selection and landed hits in enemy profiles. |
| #367 | Separate boss cast and melee samples and identify spells absent from logs. |
| #368 | Separate aura, worn-item and location summaries in gear reports. |
| #369 | Check catalog and auction data and separate prices and item effects. |
| #370 | Lower the Radon limit to 25 and cap the 19 existing exceptions. |
| #371 | Check item modifiers and condition shares and separate mana payment checks. |
| #372 | Separate gear controls, stat weights and omitted-spell comparisons. |
| #373 | Check replay inputs, split health and cast diagnostics and record the timing results. |

### Results and next checks

[Validation](../docs/parser-validation.md) gives samples and methods. No new live cue or change to scoring priorities.

- The 16 December 23:23 save lacked the Ragefire Chasm instance self-check. Chris should reload, target several enemies
  in Ragefire, fight in melee and at range including a runner if possible, then reload to save. Inspect
  `FPLRotationDB.workarounds.targets_instance` and the flee probe before testing position matches or changing
  Exorcism, Holy Wrath or Hammer of Wrath. Use only confirmed plain signals.
- Across 27 pulls with 90 eligible enemies, Hammer on runners had negative mean net threat changes in all three bands.
  The small-pack result was within two standard errors of zero. Only small packs gained when the model
  assumed all runners immediately leave melee range. None of the six types appeared near level 52.
- Lowest-health mean absolute error stayed at 8.28 points on 30 Alcaz pulls and 4.07 on 11 Maraudon pulls.
  Correcting Windows time selection changed the Alcaz measurement from 8.35. A shorter healer lookback gave
  8.47 and 4.01. In 398 fixed-damage replays, the logs showed four deaths and the model predicted 1.23.
  Examine sustained interruptions in tank healing, especially Alcaz 101 and 102 and Maraudon 21.
  The extra check on Maraudon 21 showed a zero recorded minimum against 52.9% simulated.
- With perfect death times in 496 packs, mean absolute error for time left on the last enemy was 6.82 seconds
  using elapsed time per kill and 2.41 using the earlier median final interval. Recaps lack timed plate changes.
  UNIT_DIED includes players. A live benefit remains untested.

Radon grade D fell from 157 to 50. Sixteen functions remain above 25 including the inner simulation loop.
Mypy checks unannotated bodies in 180 of 199 modules, with 20 requiring full signatures. Both mypy
platform targets passed. Forcing all bodies on Linux with mypy 2.5.0 leaves 91 errors in 18 files,
down from 1,248. Check the remaining Priority callback signatures separately. Preserve behavior when
resuming forecast checks in pipeline/forecast_accuracy.py.

Refactors compared each changed function call against the corresponding master tree across the full suite
with PYTHONHASHSEED=0 and TZ=America/New_York. The last comparison ran 2,403 tests on each side with seven
local fixture skips. Thirty supplemental tests ran with historical saves and native Windows Eastern time.
The two level-52 replay reports matched. Ruff and Luacheck passed. No independent review or live client
test was performed. Per-PR checks are in the pull request descriptions.

The restore test in `tests/test_fpl_refresh_reliability.py` failed intermittently on both master and a
branch. Full reruns passed. An isolated reproduction showed Windows error 5 on `os.replace` during rollback
despite matching file identity, size and time. The temporary addon kept the new table. Check transient
access failures in `table_install.publish` separately, including backup retention and concurrent updates.
No failed live rollback was observed. This was not changed in the refactors. Since 0.5.147 (PR for ROADMAP milestone 4) every rename of a
generated file, the rollback's included, is tried again for up to 3.1 s on PermissionError (`generated.replace`).

## Earlier handoff, 16 December 2026

The PC service fast-forwards `C:\CharacterExport`, runs fast tests and deploys master.
Use separate worktrees for changes. Do not pull or install manually in the service checkout.
Group merges so a table build can finish. Check `inputs/auto/last-update.md` and
`inputs/auto/last-refresh.md` for the installed revision and table generation.

OpenAI Codex implemented and self-reviewed the overnight changes through
`codex/bleed-resist` at `50de6a7` (PR 265, addon 0.5.130). See the
[independent review of 499b3f1](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/reviews/review-499b3f1.md) for findings and responses.
The isolated suite ran 2,181 tests with seven local fixture skips. Ruff and Luacheck passed. On 17 December the
full suite on master ran 2,416 tests with 28 skips on a cloud checkout without game data.
The 06:24 build on master `b99e40b` installed snapshot 255 at level 52 with a six-second
Holy Strike cooldown. Verify later builds against the PC logs and next saved client session.
Master `e0cefd1` passed 301 service tests and installed addon 0.5.130 at 06:44.
The next model change on `codex/fiery-replay` compares matching damage sources,
reads worn Fiery Weapon and restores the cooldown on short Force of Will tooltips.
The historical simulation on `codex/alcaz-resolve` (base `1ca5ed4`) includes the
four-piece set heal in Alcaz and the recorded Mortal Strike windows. Check the new
build after the service finishes its current refresh.
The PC archive held 200 snapshots before PR 219 merged. The addon keeps 30.

See [16 December validation](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-16.md) for Alcaz, trinkets, Shieldsworn,
event comparisons and panel cost. The two clears share one recording. The level 52 build uses
snapshot 255. The event simulator supplies live priorities, seals, boss openers and measured
stat weights. `model/cast_replay.py` checks fixed schedules. The analytical gear model still
supplies some effect and weapon values, set comparisons and fallback weights.

## Next verification

- Check the next saved client session against [in-game checks](IN_GAME_CHECKS.md). Validate the
  panel with EllesmereUI, the tooltip comparison after a swap, the trainer and rank display, and
  the existing Cleanse button layer. Never write to Blizzard aura frames.
- Compare a new run with the prediction made before it. Use `pipeline/pull_sim_report.py --validate
  --swing-check --weapon-check --inputs EXPORT` for replay diagnostics. Keep observed outcomes
  out of predictive comparisons. Investigate the remaining mana discrepancies, absorbs, healer
  timing, behind attacks, threat during target changes, rank 4 Exorcism and Ogre Dominance.
- Verify the bank scan, missing auction prices, Glimmering Mithril Insignia and an isolated Jewel
  swap when available. Treat small differences between gear sets or talents as uncertain.
- Check new bleed IDs against Forever spell records. Test Bloodclot Band's assumed prevention
  rate if worn. Summoned helpers lack measured damage and healing. Ability modifier values
  still use two trials per pull.
- A validation excluding the Alcaz session has no prior evidence for its three dual wielders.
  Check the next run against their native off-hand flags. Verify that Wrex keeps encounter
  3403 and NPC 255391 even if no common order retains every utility cast.
- The review-4 report cited in the earlier handoff was unavailable in the checkout. The recorded
  gaps were import cycles, command imports, function and file sizes, tooltip closures, Lua globals,
  line length, changelog and handoff. The independent review predates PRs 254 through 265.

## Open items from review 7, 17 December 2026

Claude merged PRs 315 to 329 for reviews 6 and 7. Master `1c5c2a2` (addon 0.5.144) is installed, and the
service task runs this code since 05:01 UTC. The [review 7 report](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/reviews/review-7-2026-12-17.md) (an independent
Claude agent on master `89f59ad`) scored 7.0/10; PRs 328 and 329 fixed its findings 1, 2, 8, 12 and the docs
drift. These items remain open:

- Typing: `check_untyped_defs` is off; turning it on reports about 1,230 errors. 241 of 2,551 functions are
  annotated. Add modules to the strict list in `pyproject.toml` as they are typed, refresh path first.
- `model/pull_sim.py` builds `Pull` from mixins (`pull_attacks.py`, `pull_incoming.py`, `pull_events.py`) that
  share attributes on `self` without declaring them (about 650 `attr-defined` errors). Declare them on a base
  class or protocol.
- Complexity: 157 functions are radon grade D (21-30). `tests/test_complexity.py` now runs on pull requests.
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
   out of melee range" (a likely fleeing mob). Model fleeing in pull_sim first (3.8% of enemies fled at ≤10%
   health, humanoids up to 29%; see docs/parser-validation.md "Cast pushback and fleeing enemies") and keep the
   cue only if it wins on replays. No mob fled in Ragefire.
5. Possible further work: live kill-time from nameplate count drops and `UNIT_DIED`; Hammer of Justice cue from
   plate cast starts; a raid-marker convention (skull = long mob) if `GetRaidTargetIndex` is plain.

Keep in-combat advice display-only. Use no screen reading and no outside programs (Blizzard addon policy).
