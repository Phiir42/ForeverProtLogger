# Project handoff

Use this file when another agent needs to resume unfinished work. Include the
objective, branch or worktree, commit, and any uncommitted paths. Record what
was checked, what remains open, and the next action. Link to the relevant
diff, issue, or project document. Remove the entry when the work is resolved.
See the [shared instructions](../AGENTS.md) for review and test conventions.

## Current state, 16 December 2026

Master through PR 249 (`4b0743b`) is installed on the PC. The service fast-forwards
`C:\CharacterExport`, runs the fast tests and deploys. Use separate worktrees for changes.
Do not pull or install manually in the service checkout. Group merges so a table build can finish.

OpenAI Codex implemented and self-reviewed the overnight simulator and addon changes through PR 249 and
the subsequent library and lint changes through `codex/line-length` at `39491bf`.
The service passed 301 fast tests on the installed revision. The installed Lua, XML and three
generated tables matched the PC copies. The manifest adds the three data files. The isolated
suite ran 2,166 tests with seven local fixture skips. Ruff and Luacheck passed.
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
- Check the bleed classifications in `pipeline/condition_shares.py` against Forever spell data,
  especially Rend Flesh, Muscle Tear, Tendon Rip, Grievous Garrote and Rending Whirl. Summoned
  helpers lack measured damage and healing. Ability modifier values still use two trials per pull.
- The review-4 report cited in the earlier handoff was unavailable in the checkout. The recorded
  gaps were import cycles, command imports, function and file sizes, tooltip closures, Lua globals,
  line length, changelog and handoff. Review the current revision independently.
