# Project handoff

Use this file when another agent needs to resume unfinished work. Include the
objective, branch or worktree, commit, and any uncommitted paths. Record what
was checked, what remains open, and the next action. Link to the relevant
diff, issue, or project document. Remove the entry when the work is resolved.
See the [shared instructions](../AGENTS.md) for review and test conventions.

## Current state, 16 December 2026

The PC service fast-forwards `C:\CharacterExport`, runs fast tests and deploys master.
Use separate worktrees for changes. Do not pull or install manually in the service checkout.
Group merges so a table build can finish. Check `inputs/auto/last-update.md` and
`inputs/auto/last-refresh.md` for the installed revision and table generation.

OpenAI Codex implemented and self-reviewed the overnight changes through
`codex/bleed-resist` at `50de6a7` (PR 265, addon 0.5.130). See the
[independent review of 499b3f1](review-499b3f1.md) for findings and responses.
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

See [16 December validation](../docs/validation/2026-12-16.md) for Alcaz, trinkets, Shieldsworn,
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
service task runs this code since 05:01 UTC. The [review 7 report](review-7-2026-12-17.md) (an independent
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

Open, in order:

1. Read the identity probe after Chris plays a dungeon and reloads. No instance read existed at 05:20Z on
   17 December (`workarounds.targets_instance` absent). Steps are in IN_GAME_CHECKS.md, "Mob identity reads in a
   dungeon". Report which of these are plain inside an instance: `class`, `sex`, `power_type`, `power_max`,
   `family`, `boss_mob`, `raid_marker`, the `spells` range and usable answers for Exorcism, Holy Wrath and Turn
   Undead, `where` (map, position, subzone), `events_instance.plate_casts`/`plate_cast_spell`, and
   `events_instance.reach` (0.5.142, Holy Strike range flips).
2. If Exorcism's or Holy Wrath's range or usable answer differs between Undead/Demon and other targets, use it
   in `RotationAdvice.exorcismTarget` as the dungeon fallback in place of `EXORCISM_NPCS`.
3. If map position or subzone is plain, build an offline table that matches position + level + elite + class to
   kinds from the advanced combat log (each unit's x, y and map ID are on every line), and validate the guess on
   replays before any live use.
4. If `reach` flips plainly, gate a Hammer of Wrath cue on "Hammer usable and target out of melee range" (a
   likely fleeing mob). Model fleeing in pull_sim first (3.8% of enemies fled at ≤10% health, humanoids up to
   29%; see docs/parser-validation.md "Cast pushback and fleeing enemies") and keep the cue only if it wins on
   replays.
5. Possible further work: live kill-time from nameplate count drops and `UNIT_DIED`; Hammer of Justice cue from
   plate cast starts; a raid-marker convention (skull = long mob) if `GetRaidTargetIndex` is plain.

Keep in-combat advice display-only. Use no screen reading and no outside programs (Blizzard addon policy).
