# Independent review of 499b3f1

A separate read-only OpenAI Codex reviewer assessed the repository at `499b3f1` on
16 December 2026 and rated it 7/10. The reviewed snapshot includes the event
rotation migration and the repository cleanup through the archive and handoff
changes in PR 253. The rating predates the fixes below. It does not rate those fixes.

The reviewer ran Ruff and Luacheck on 26 addon files, 125 focused tests including
the tracked replay fixture, six mock performance scenarios and a ten minute mock
session. The focused tests passed without skips. The reviewer stopped a broader
run when the test helper resolved local game files and used the archived source
for the focused checks. No live Forever client verification was performed.

| Finding | Resolution by the implementing Codex agent |
|---|---|
| A lethal hit left the simulated tank able to act, kill enemies and receive credit for a fast clear in `model/pull_sim.py`. | PR 255 ends the trial on death, excludes a kill and retains a failure duration. |
| A single hit or expertise slope could misprice swaps near caps in the PC weights and `addon/ForeverProtLogger/ItemEstimate.lua`. | PR 256 measures both directions and interpolates the net change. Fractional changes and combinations remain estimates. |
| Routine Fury Judgements selected the least threatened enemy in `model/pull_sim.py` without an instruction to change targets. | PR 257 uses the current target and preserves explicit replay targets. |
| Urgent party threat overrode low health in `addon/ForeverProtLogger/RotationAdvice.lua`. | PR 258 gives a ready Holy Shield priority under half health in Auto and in manual Survival. The live client controls the hidden-health display. |
| The existing dispel layer in `addon/ForeverProtLogger/CleanseOverlay.lua` could retain the wrong spell or action bar location. | PR 262 refreshes the addon holder after spellbook and bar changes outside combat. It does not edit existing slots or action buttons. |

See [the replay and mock results](../validation/2026-12-16.md) and
[client checks](https://github.com/Phiir42/ForeverProtLogger/blob/a1fb04b908439994d9d5d1b66f967a7afb8b357c/workflow/IN_GAME_CHECKS.md). Open questions include full equipment swaps,
timed effects without proc samples, the effect of sampling 24 shapes per band,
and prediction on sessions excluded from fitting. The implementation agent
self-reviewed the changes. The independent reviewer has not scored the revised tree.
