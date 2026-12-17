# Rotation advice when Forever hides mana

Research proposal, 13 December 2026. The [client observations](../findings.md#mana-and-spell-usability-13-december-2026)
confirm that spell usability can remain readable. The [log comparison](https://github.com/Phiir42/ForeverProtLogger-archive/blob/cea6df0f90a0b5247c1f8c04c1054d65c964694d/validation/2026-12-13.md#mana-thresholds-and-swift-judgement-13-december-2026)
tests the potential benefit of additional checks. A passive recorder in the addon collected the evidence (0.5.67 to 0.5.121; removed once the comparison below was
done). The live rotation does not use these extra checks.

The [comparison through pull 565](https://github.com/Phiir42/ForeverProtLogger-archive/blob/cea6df0f90a0b5247c1f8c04c1054d65c964694d/validation/2026-12-15.md#affordability-through-pull-565-15-december-2026)
has stable balances on both sides of the price checks. The stricter rule protected the reserve in the
sample but also skipped affordable ranks. Test the cost of those skips on separate sessions before
changing advice.

## What to change first

Use a few learned spells to test the cost of the **whole next sequence**.
The player never needs to cast these test spells or put them on a bar.
In [RotationAdvice.lua](../../addon/ForeverProtLogger/RotationAdvice.lua),
`coveredPair` already uses full Consecration to cover cheaper casts.
`groundChoice` rejects some combinations when a more expensive spell
lacks mana. It can still spend the reserve when full Consecration is
usable. `hiddenManaSeal` waits for a shortage on Holy Shield or, against
one attacker, full Consecration. It checks the seal separately from
Judgement. Waiting for Holy Shield to fail below 135 is too late to start
a 153-mana seal at those prices.

Snapshot 135 has Holy Light 1042, 3472 and 10328 at 275, 365 and 465.
Test these first. They give three affordable amounts near the budgets
the rotation needs. Use exact learned IDs and refresh prices after a
level, talent, equipment, spellbook or cost modifier change. Prices
below are examples for this character.

| Action | Cost | With 135 kept for Holy Shield | Sufficient readable check with reserve |
|---|---:|---:|---|
| Consecration 1 | 122 | 257 | Holy Light 275 |
| Consecration 2 | 212 | 347 | Holy Light 365 |
| Consecration 3 | 288 | 423 | Holy Light 465 |
| Wisdom, Swift Judgement | 153 | 288 | Consecration 288 |
| Wisdom, regular Judgement | 220 | 355 | Holy Light 365 |
| Wisdom, Swift, Fury | 279 | 414 | Holy Light 465 |
| Wisdom, regular Judgement, Fury | 346 | 481 | No suitable check found |

For example, if 365 is usable and 465 lacks mana, the player has
365–464 under the stated assumptions. Rank 2 leaves the reserve.
Rank 3 might also fit. Wisdom with regular Judgement and the reserve
fits if the player stays in Wisdom. Returning to Fury as well cannot fit.
Recheck the chosen action itself, including cooldown, range and target.
Where the plan requires a larger reserve, use the existing reserve rule.
Subtract any already paid part of a sequence and count pending casts once.

## Which results to trust

The Forever branch of Blizzard's generated [spell API](https://raw.githubusercontent.com/Gethe/wow-ui-source/forever/Interface/AddOns/Blizzard_APIDocumentationGenerated/SpellDocumentation.lua)
defines two results from `C_Spell.IsSpellUsable`. Treat them independently
after checking secrecy and type. A successful API call alone proves nothing.

| Usable | Insufficient power | Evidence for a validated, single mana cost C |
|---|---|---|
| true | false | Mana is at least C |
| false or unavailable | true | Mana is below C |
| false | false | No bound. Another requirement can fail first. |
| true | true | Discard the inconsistent sample |
| Any other combination | | No bound |

Read the highest covered cost L and the lowest explicit shortage U within
one update. Start at zero and an open upper end. Reject L ≥ U and resample.
A budget B fits if B ≤ L, fails if B ≥ U, and is uncertain otherwise.
When the reserve is required, choose the highest permitted covered rank
or wait. A failed heal check unrelated to mana should never suppress a
usable attack by itself. If no validated probes work, retain direct spell
checks and show that reserve coverage is unknown.

Reuse the fixed-price guards in `fixedManaPrice`. Verify the learned rank,
one mana entry, no channel cost, no conditional aura and agreement between
current cost, minimum and expected price. Check temporary discounts against
actual payments. A free heal can give false confidence. A discount on the
probed spell is especially dangerous if the planned spells stay full price.
If a price is only known to lie in a range, a positive result proves at
most the minimum price as a lower bound. A shortage gives the maximum
price as an exclusive upper bound. Budget planned actions at their maximum.

Try the smallest validated check covering the pending budget, then cheaper
checks only if needed. Coalesce player power events into one refresh.
Invalidate on casts, changes in target or applicable prices and combat
transitions. A same-frame cast success can precede payment. Suppress reuse
of the old budget until refreshed, including off-global Judgements.

## Deciding when Wisdom is worth casting

1. Preserve urgent threat recovery, required Holy Shield and existing
   target-specific Judgement tracking. Avoid replacing a useful Judgement
   on an enemy about to die. Recheck after a target change or missed cast.
2. Compare keeping Fury, holding Wisdom for melee returns, judging Wisdom
   and staying in it, and judging then returning to Fury. Both Judgements
   leave the seal active on Forever. If Wisdom is already active, its
   cost is zero for this decision. If the target already has Wisdom,
   assess melee returns separately from the benefit of judging it again.
3. When normal Judgement would spend the reserve, consider ready Swift
   Judgement. Its independent 60-second cooldown has a threat cost if a
   loose enemy soon needs Fury. In the 288–354 range Swift can establish
   Wisdom and keep Shield where normal Judgement cannot. If neither
   fits, consider holding the seal without judging or postponing it.
4. Test lower Wisdom 20166 at 122 when 20356 at 153 is unavailable.
   Its tooltip offers 50 per seal return and 33 per judged return versus
   71 and 46. The cheaper seal saves 31 up front. Two full seal returns
   or three full judged returns at equal proc counts outweigh that saving.
   Verify proc rates, existing debuff strength and refresh behavior first.
5. Use the simulator to compare sequences over the plausible mana and
   remaining-time ranges. Count landed melee opportunities, eligible
   spells on the judged target, time out of range, capped gains, lost
   Fury damage and threat, and time to the next pull. Compare incremental
   gains against staying in Fury, including casts each plan avoids.
   Do not assume a random mana return will fund the next cast.
   Require the existing threat and prevention criteria under reduced
   return rates. For packs, distinguish time left on the judged target
   from time left in the pull.

Use all overlapping simulation rows, including interior rows. Never round
the midpoint to a single mana percentage. If covered rows agree, use
their choice. Outside the simulated range or with conflicting choices,
show the affordable conservative option and retain the current seal
unless there is evidence to switch. Keep the existing planner's rank limit.

## Earlier warnings and alternative signals

The highest candidate heal only covers about 22% of 2,075. At 465 and
above, spell checks alone cannot distinguish nearly empty from full.
In particular, a 30% warning needs a different method.

- **Display a decision directly.** Extend the existing `/fpl rotation marker`
  experiment in [Workarounds.lua](../../addon/ForeverProtLogger/Workarounds.lua).
  With a verified current maximum, build step color curves at each budget
  divided by maximum mana. Give each fixed rank icon a visible interval
  and use the client to tint it via `UnitPowerPercent`. This could display
  the precise affordable rank, even between probes. A separate Sustain
  indicator can use a simulated percentage threshold. Only use a single
  cutoff where the simulator actually shows one transition. Test equality,
  rounding and cap changes. If the maximum is uncertain, use percentage
  guidance only. Lua cannot use the rendered color to choose a button,
  glow or forecast. Keep any independent advice consistent with the labels.
- **Forecast depletion.** Run a small set of possible balances from a
  fresh readable opening sample or the entire plausible interval.
  Deduct identified casts. Vary passive regeneration, time since the last
  spend, block refunds and Wisdom returns using recorded distributions.
  Remove scenarios incompatible with fresh checks. Restart on conflicts.
  Report risk of missing the next Shield or next-pull reserve separately
  from verified affordability. Never assume a full start after drinking.
  For example, a shortage at 465 means the player cannot currently
  cover full Consecration, regular Judgement and Shield (490), even if
  all three are individually usable. This is a reason to consider
  downranking before the next spend. It does not predict a future shortage
  if mana arrives before Shield is due.
  Compare a simpler rule that switches to Sustain when even the optimistic
  budget fails to cover the next scheduled casts. Avoid repeated switches
  by requiring fresh evidence of recovery before resuming optional spending.
- **Manual choice.** If the player can see a low-mana indicator, a manual
  Sustain selection can ask the planner to conserve early. Continue checking
  each spell and make the selection easy to clear after recovery.
- **Independent API checks.** Compare exact ranks through
  [C_SpellBook.IsSpellBookItemUsable](https://raw.githubusercontent.com/Gethe/wow-ui-source/forever/Interface/AddOns/Blizzard_APIDocumentationGenerated/SpellBookDocumentation.lua)
  and [C_ActionBar.IsUsableAction](https://raw.githubusercontent.com/Gethe/wow-ui-source/forever/Interface/AddOns/Blizzard_APIDocumentationGenerated/ActionBarFrameDocumentation.lua).
  Use only a verified direct spell slot on the current page. Macros and
  modifier substitutions can refer to another rank. These interfaces may
  share the same underlying check. Agreement does not prove accuracy.
  Righteous Fury 25780 at 332 could narrow an upper bound if recasting
  while buffed behaves consistently. Redemption at 984 has combat and
  target restrictions. Hammer of Wrath has an execute condition. Neither
  is a reliable general probe without independent evidence.
- **Weak signals.** The [unit API](https://raw.githubusercontent.com/Gethe/wow-ui-source/forever/Interface/AddOns/Blizzard_APIDocumentationGenerated/UnitDocumentation.lua)
  applies power restrictions to missing power and percent. Maximum power
  has a separate restriction. Power updates identify the unit and resource,
  with no magnitude or sign. Event counts cannot establish gains or full
  mana. Spell cast counts typically concern reagents. A readable out-of-mana
  error is late and may be ambiguous. Use it for diagnostics only.
  Keep native logs for offline checks. Blizzard describes the distinction
  between [displaying combat data and making decisions from it](https://worldofwarcraft.blizzard.com/en-us/news/24246290)
  for Midnight. The Forever source and client tests determine applicability.

## How to validate before changing advice

Record proposed choices alongside current advice without changing the
panel. Keep a bounded history of timestamp, build, spell ID, both plain
flags or their unavailable states, actual cost fields, reserve, active
seal, target context and proposed rank. Record changes and cast boundaries
instead of every frame. The current pull summaries cannot test this.

Test all three heals while targeting an enemy, a friendly unit, self and
nothing. Cross each price in both directions during and outside the global
cooldown, while moving, silenced, casting and after a discount. Confirm
lower ranks resolve independently. Never cast a heal just to measure mana.
Check the visual marker separately against the player's displayed value.

Align timestamps using known player casts. Compare against player-owned
native mana readings, excluding ambiguous ordering, intervening spends,
gains, cap changes and delayed payments. Report unmatched samples and
timing sensitivity. Investigate every lower bound above observed mana
or upper bound at or below it. Disable the affected check until explained.
On separate sessions report coverage by mana range, unnecessary skips,
reserve failures, completed Wisdom sequences, threat losses and drinking
time. Include low balances where no spell succeeded. Test the forecast
against direct checks alone before using it for automatic decisions.
