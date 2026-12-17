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
full suite on master ran 2,382 tests with 29 skips on a cloud checkout without game data.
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
