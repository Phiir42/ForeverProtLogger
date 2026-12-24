# Roadmap

Chris chooses each assignment and where it stops. This page records priorities and how to judge progress.
The [vision](docs/project-vision.md) describes the goal. The [advice rules](docs/advice-rules.md) govern what
players see today.

## What comes next

| Priority | Work | Decision at the end |
| --- | --- | --- |
| Current delivery | Make missing seals, emergency potions and useful equipment activations easier to notice. Correct gear comparisons and the missing Maraudon sample. | Which cues reached the player in time, and which recommendations changed? |
| Parallel investigations | Study failed and very large pulls, the value assigned to Stamina and the shortest path to solo advice. | For each, propose one change with its expected effect or explain why to leave it alone. Implementation needs Chris's approval. |
| Next player decisions | Use those results to choose between solo advice, safety improvements and the dungeon preparation panel. | Which recurring decision can we materially improve with the available evidence? |
| Later | Compare safe pull sizes and compositions, encounter-specific sets and alternative builds when requested. | Does knowing more change a choice enough to justify the calculation or interaction? |

Revisit priorities after the current delivery and the three reports. A new risk or a clearly wrong gear verdict
can move ahead of a larger feature. The numbered milestones below give each area a stable reference. The table
above sets the order when several areas are active.

## How progress is measured

Follow a decision from the simulator through the generated table, the cue actually shown and the player's
response to the outcome. Count eligible opportunities, visible prompts, responses and missing observations
separately. Use ordinary sessions and [silent checks](workflow/IN_GAME_CHECKS.md) where possible. A successful
mock test, an installed release and a result observed in the Forever client establish different things.

Compare similar encounters before and after a change. Report the sample, uncertainty and differences in
circumstances. More uses of a prompted ability can demonstrate a behavior change without proving better
survival. Judge speed on comparable progress, including waiting for resources. Check deaths, party harm and
safety reserve separately. Keep the original forecast for each later comparison.

Use the [accuracy benchmark](docs/advice-rules.md#accuracy-benchmark) to catch regressions. Preserve measured
evidence in [parser validation](docs/parser-validation.md). Prioritize errors that change decisions or obscure
danger. A reliable average can hide poor predictions on the hardest pulls.

## 1. Make the next useful action visible

Give a missing seal priority between pulls. Keep the emergency health potion cue on by default and mana potions
optional. Check availability before prompting. Preserve the player's choice about routine consumables.

Record which cues appeared while eligible, with enough context to explain a missed opportunity after the run.
For loose enemies, establish what the client can reveal about the target before proposing a warning. Keep
Cleanse, interrupt, defensive and threat cues distinct from the routine next cast. Compare the cost of acting
now with the value of holding the ability.

**Evidence of success.** For each cue, we can tell whether it appeared in time and what happened next.
Track pulls started without a seal, timely responses when help was available and prompts that persisted after
the need passed. Check cost in the mock and in normal play. Reconsider a cue that adds clutter without helping.

## 2. Establish a credible safety reserve

Study successful, interrupted, failed and very large pulls separately. Account for missing end states and
encounters that ended early. Preserve incomplete fights as evidence of danger without inventing how long they
would have lasted. Compare actual deaths and near misses with model expectations by pull size and healer pressure.

Test ordinary variation and plausible combinations of delayed heals, missed responses, extra attackers and
unavailable cooldowns. Compare the same strategies with and without each disruption. Report how much adversity
each can withstand and where that changes the choice. Keep existing healer calibration measures as diagnostics
for [large pulls and healer attacks](docs/parser-validation.md#the-healer-under-attack-17-december-2026).

**Decision.** Identify which apparent safety differences survive uncertainty. Show the fastest defensible
choice alongside today's advice and the cases where evidence is insufficient. Chris chooses acceptable risk
limits before any new safety rule affects live advice. Pull-size recommendations remain a later possibility.

## 3. Use long cooldowns over whole runs

Make activation advice consistent with gear scores. Start with Chained Essence of Eranikus and other supported
items whose value depends on use. Compare wearing the item, wearing its alternative and feasible swaps. Show
how frequently the active item needs to be used to justify its place.

Compare a policy that knows only the run so far with saving for bosses and with the best possible timing in
hindsight. Carry readiness, health and mana across pulls. Include likely travel and recovery time. Give the
player useful advice for the pull actually taken without requiring a route or an in-combat planning control.

**Evidence of success.** Each supported item has a defensible use assumption, a cue when the client can show
one and a comparison against the passive alternative. Check actual opportunities and uses after release.

## 4. Make gear decisions trustworthy

Correct the named trinket slot and show enchants lost on weapon swaps. Keep the intended set comparison when
spare plate creates more combinations. Restore the omitted Maraudon run and check which decisions move.
Compare complete owned sets against exhaustive results where tractable.

Investigate whether the simulator overvalues Stamina by overlooking missing health at the end of a pull.
Measure free recovery and additional healing before changing the formula. Count changed item verdicts, sets
and safety outcomes. For solo play, identify which encounter data and recovery assumptions are genuinely
different and which parts of the group simulator can be reused.

**Evidence of success.** An unfamiliar drop receives a timely estimate, a named replacement and a clear
indication when the decision is close. Check what was visible during an actual loot opportunity. A proposed
scoring change includes matched examples of changed and unchanged decisions and the uncertainty in each.

## 5. Prepare for unfamiliar dungeons and level 60

Bring gear, blessings, aura, opening sequences and encounter-specific advice into one readable preparation
panel. Support general advice, selection before travel and instance recognition. Give consumables a separate
toggleable checklist. Include a brief lesson from a past loss only when the circumstances make it useful.
Let agents handle build searches, enchants, acquisition plans and detailed post-run analysis on demand.

**Evidence of success.** Before the first pull, the player can identify worthwhile changes and the opening
sequence without searching multiple screens. A dungeon with no personal history still has useful advice.
For later visits compare the original forecast with observed pulls and report what would have changed.
Retain the earlier 15% first-visit damage target as a diagnostic by attacker count. Forecast errors that
change no advice should not delay unrelated improvements.

## 6. Keep useful advice available

Use the existing [release and restore process](workflow/PC.md#release-and-restore). The implementing agent
verifies delivery. The PC service refreshes advice from new saves and encounters independently. Keep heavy
work on the desktop and preserve usable tables when it is unavailable. Protect historical evidence.

**Evidence of success.** New data improves advice without manual jobs or perceptible disruption to any game.
When delivery is slow, distinguish assignment to installation, save to table installation and the wait for a
natural reload. Investigate the measured delay before proposing new infrastructure.

## When to revisit the objective

Keep the [fastest safe clear](docs/project-vision.md#objective) as the design goal. Revisit the live selector
when matched comparisons show a meaningful difference in safety or elapsed time, or a new decision requires it.
Compare group outcomes directly. Do not convert deaths into a time penalty. Keep choices tied within measured
error stable. A change to the objective requires Chris's decision and [independent review](REVIEW.md).

The [research tools](research/README.md) support on-demand comparisons. The [handoff](workflow/HANDOFF.md)
preserves unresolved findings. Neither creates a standing assignment.
