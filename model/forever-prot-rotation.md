# WoW: Forever Prot Paladin rotation (Phiir, level 45)

Built from the stat-weight model (`claude/forever_prot_weights_model.py`, v3.3), your combat logs (Nov 10 to Dec 5) and your tooltips. 6 Dec 2026; sanity-reviewed the same day.

## Your abilities

| Ability | Mana | Cooldown | GCD? |
|---|---|---|---|
| Judgement | 67 | 8 s | **No.** 95 of 146 casts went off in the same moment as another spell |
| Swift Judgement | 0 | 60 s | Resets Judgement |
| Holy Strike | 17 | 10 s | Yes |
| Holy Shield | 150 in log (tooltip now 135) | 10 s | Yes |
| Consecration | 320 | 8 s | Yes |
| Seal of Fury | 140 | lasts 30 s (confirmed: 907 applications, longest 31.3 s) | Yes |
| Seal of the Crusader (rank 5) | 112 | lasts 30 s; its Judgement lasts 40 s | Yes |
| Exorcism (rank 4) | 212 | 15 s; undead and demons only; 30 yd | Instant |
| Hammer of Wrath (rank 1) | 295 | 6 s; target below 20%; 30 yd | 1 s cast |
| Righteous Fury | 307 | lasts 30 min | — |

- **Mana income:** Shield Specialization refunds 4% of max mana per block, at most once every 3 s (tooltip). That was about 20,000 mana in the log.
- **The GCD isn't the limit.** Everything on cooldown uses about 3.6 of the 6.7 GCDs in every 10 s. Mana is the limit.
- **You start most pulls short of mana.** Median 54% at the first cast; 21 of 45 pulls dropped below 15%.

## Value per cast (model, level 45)

| Ability | Threat, 1 mob | Threat, 3 mobs | Net mana | Threat per mana (1 / 3 mobs) |
|---|---|---|---|---|
| Holy Strike | 301 | 301 | 17 | 17.7 / 17.7 |
| Holy Shield | 592 | 1,280 | 88 / 106 after Shield Spec refunds | 6.7 / 12.1, plus +7% (1 mob) or +4% (3 mobs) time to die |
| Judgement | 304 | 304 | 67 | 4.5, off the GCD, and it taunts |
| Exorcism (undead and demons) | about 930 | about 930 | 212 | 4.4 |
| Hammer of Wrath (below 20%) | about 920 | about 920 | 295 | 3.1 |
| Consecration | 489 | 1,467 (1,956 at 4 mobs) | 320 | 1.5 / 4.6 (6.1 at 4 mobs) |

- Holy Shield's threat includes the Reckoning extra attacks and Shield Spike damage its blocks set off.
- The Consecration figures and the threat tables below use ×2 Consecration crits. The log shows ×1.5, which lowers Consecration by about 5% and the "everything on cooldown" totals by about 1–2%. The priorities don't change.
- Holy Strike's per-cast figure uses the older 0.36 spell power coefficient. The corrected 0.43 adds about 5 threat per cast.
- Exorcism and Hammer of Wrath come from your rank 4 and rank 1 tooltips, assuming ×1.5 spell crits.

## Judgement of the Crusader

**How it behaves:**
- **Tooltip:** increases Holy damage taken by "up to 127" for 40 s, refreshed by your melee hits. One application lasts the whole fight; logged windows ran 4–89 s, ending mostly on the mob's death.
- **It works as +127 spell power against that target.** Each ability gains 127 × its own spell power coefficient. Retribution Aura gains nothing.
- **Judgement of Fury (the taunt) doesn't remove it.** On Dec 5, 9 Judgements of Fury landed while it was up, and none of the 10 removals lined up with one. Your other Judgements do remove it.

| Ability | Bonus per hit (Dec 5, non-crit) | 127 × coefficient |
|---|---|---|
| Seal of Fury | +10.4 (29 → 39) | 11.8 |
| Judgement of Fury | +43.7 (117 → 160) | 45.7 |
| Holy Strike | +54.0 (93 → 147) | 54.6 |
| Consecration tick | +5.3 (21 → 26) | 5.3 |
| Holy Shield | +8.0 (96 → 104) | 7.5 |
| Hammer of Wrath | +52 (336 → 388), one cast each | — |
| Retribution Aura | none (18 → 18) | — |

**Worth:** about +51 to +58 threat per second on the judged mob (+63 on the main target of a 3-mob pull).

**Cost:** about 375 threat and 252 mana, once per target. That's the Judgement of Fury it replaces (304 threat) plus about 2 s without Seal of Fury (71 threat), and 112 mana for Seal of the Crusader plus 140 for Seal of Fury.

**When it pays off:**
- **Single target:** after about 13–15 s, counting the Consecrations the mana could have bought. Use it on any fight longer than that. It adds about 17–20% single-target threat.
- **AoE trash:** after about 25 s, and only on one mob. The same mana spent on Consecration helps every mob, so skip it on normal trash packs. Use it on a pack's long-lived elite or a caster you'll be holding for a while.

**Opener for a boss or long elite:**
1. **Before the pull:** Seal of the Crusader (its 112 mana comes out of combat, before you drink to full), Righteous Fury, Retribution Aura, Blessing of Kings.
2. **Pull with Judgement**, which applies Judgement of the Crusader.
3. **Seal of Fury** right away.
4. **Swift Judgement**, then Judgement of Fury, to get the taunt and damage immediately.
5. **Holy Shield, Holy Strike**, then the single-target rotation below.

## AoE (3+ mobs)

**Before the pull:** Seal of Fury, Righteous Fury, Retribution Aura, Blessing of Kings. Use the Crusader opener only on a long-lived elite in the pack.

**Pull:**
1. Judge the most dangerous mob as it runs in (ranged, off the GCD, taunts).
2. Consecration once they're stacked on you.
3. Holy Shield.
4. Holy Strike.

**Then, when more than one is ready, cast in this order:**
1. **Consecration**
2. **Holy Shield**
3. **Holy Strike**
4. **Seal of Fury refresh**
- **Judgement** whenever it's off cooldown, woven between GCDs. Use it on whichever mob is least secure, since it taunts.
- **Swift Judgement** for an instant second Judgement on a loose mob, otherwise on cooldown.
- **Exorcism (undead or demon packs)** to grab a loose mob: instant, ranged, about 930 threat at once, three times a Judgement. Consecration stays ahead of it for holding the whole pack.

**Mana:**
- **From full mana**, the full rotation lasts about 42 s (43 s at 4 mobs); your pulls averaged 37 s.
- **Starting at 60%** (your average), you can afford Consecration on about two-thirds of its cooldowns. Spend it at the start of the pull, when threat is lowest, and skip later casts once mobs are secure.
- **When short, give up Consecration first.** Never drop Holy Strike or Holy Shield.
- **Drinking to full before big pulls** lets you afford every Consecration and raises threat about 11% over starting at 60% (10% on single targets).

| 3 mobs | Threat/s | Damage taken/s | Mana lasts from full |
|---|---|---|---|
| Your Dec 5 usage | 393 | 124.9 | 107 s |
| **Everything on cooldown** | **589 (+50%)** | 122.3 | 42 s |
| Consecration every other cooldown | 497 (+26%) | 122.3 | 68 s |
| No Consecration | 405 | 122.3 | 183 s |

## Single target

**Open with Judgement of the Crusader** (see above) on anything that lives longer than about 15 s.

**Cast in this order when more than one is ready:**
1. **Holy Shield**
2. **Holy Strike**
3. **Seal of Fury refresh**
- **Judgement** on cooldown, off the GCD. Judgement of Fury doesn't remove the Crusader debuff.
- **Swift Judgement** on cooldown.
- **Exorcism** on its 15 s cooldown against undead or demons. At 4.4 threat per mana it's as efficient as Judgement and three times better than Consecration here. The Crusader debuff should add about +55 per cast if it scales like Holy Strike.
- **Consecration** only with spare mana. At 60% starting mana that's about half its cooldowns in a 37 s fight, and none in a 90 s boss fight, where even Judgement gets cut to about 60%.
- **Hammer of Wrath:** see below.

| 1 mob | Threat/s | Damage taken/s | Mana lasts from full |
|---|---|---|---|
| Your Dec 5 usage | 218 | 37.9 | 207 s |
| **On cooldown, no Consecration** | **276 (+27%)** | 36.4 | 111 s |
| Everything on cooldown | 337 (+55%) | 36.4 | 37 s |
| + Judgement of the Crusader | +51 to +58 (+17–20%) | 36.4 | 252 mana less |

## Hammer of Wrath

Rank 1: 308–337 Holy, 295 mana, 1 s cast, 6 s cooldown, below 20% health. You've used it twice (Dec 5): 336 damage on a 2,676 HP mob, killing it, and 388 on a boss with the Crusader debuff up.

- **For threat it's poor.** By the time a target is below 20%, it's about to die and threat no longer matters. At 3.1 threat per mana, 295 mana is nearly a whole Consecration you'd want in the next pull.
- **Use it for:**
  - **Runners:** mobs fleeing at low health, before they bring friends. It's ranged.
  - **Boss execute** when you'll have mana left over at the end.
  - **Damage** when the group is short on it.
- **Skip it** on normal trash while you're mana-limited.

## Aura: Retribution

Your Devotion Aura is rank 5: +505 armor to the party within 30 yards. You have no points in Improved Devotion Aura. Retribution Aura is 10.4% of your threat in 3-mob pulls and 5.9% on single targets. It only procs from hits on you, and the Crusader debuff doesn't boost it.

| Devotion (505) instead of Retribution | Survival | Threat | Net (equal weight) |
|---|---|---|---|
| 3-mob trash pull | +5.7% | −10.4% | **−4.6%** |
| Single target (boss) | +6.4% | −5.9% | +0.5% |

- **Trash:** Retribution. Devotion would only win if you counted threat at less than 0.55× survival.
- **Bosses:** a tie. Devotion wins only if you value survival a little more than threat, by the narrowest margin. Use Devotion when you're the one dying, Retribution when DPS are pulling threat.
- **Not modeled:** Devotion's armor for the rest of your party. It matters when mobs hit them (AoE, loose adds), and it saves your healer some mana.

## Blessing on yourself: Kings

Kings beats Blessing of Wisdom by about 7.5% net, even though you're mana-limited. Kings is worth about 9% survival; Wisdom's estimated 30 MP5 (rank 4 plus the now-baseline 20%) gives back only about 1.6% threat.

## Other abilities in your logs (not rotation buttons)

- **Hammer of Justice** (77 casts, 50 mana): stun and interrupt for casters and runners.
- **Templar's Bulwark** (57 casts, about a 4-minute cooldown): absorb equal to your max health for 8 s. Your emergency button, ahead of Divine Shield and Lay on Hands.
- **Purify and Cleanse:** utility, not part of the threat or mana model.
- **Holy Light** (365 mana): expensive. Each cast costs more than one Consecration, so let your healer heal you.
- **Seal of Wisdom / Judgement of Wisdom:** small in your logs (400 and 66 mana). Not worth giving up Seal of Fury or the Crusader debuff for.
- **Seal of Righteousness:** replaced by Seal of Fury for tanking.

## The biggest change

Cast Holy Shield on cooldown. On Dec 5 you cast it once per 23 s. Holy Shield is your second-best threat per mana and partly refunds itself through Shield Specialization.

## Assumptions and limits

- Mana income counts Shield Specialization and MP5. A shaman's Mana Spring adds about 2 mana/s; Spirit doesn't work in combat.
- Mana spent outside the rotation (Holy Light, Cleanse, Blessings) isn't counted, so real pulls run out a little sooner.
- Holy Shield and Redoubt use the measured block bonuses (+20% and +24%), not the +30% tooltips.
- The model counts Judgement's threat but not the value of its taunt.
- The aura and blessing comparisons average over your 45 logged pulls and count survival and threat equally.
- Threat per second assumes a steady fight with no movement.
