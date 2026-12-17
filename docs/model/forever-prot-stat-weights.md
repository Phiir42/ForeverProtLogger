# WoW: Forever Prot Paladin stat weights (Phiir)

The tables below use the December reference character and pulls described in each section. For a different gear set or level, export the matching snapshot and run `python model/forever_prot_weights_model.py --inputs <export.json> --per-pull` from the repository root. Use `--gear` to compare the items in that snapshot's bags and the saved bank scan. See the [export and model instructions](../tools/capture.md#model-inputs-fpl_exportpy).

## General-purpose weights (use these for gear decisions)

Buff-independent: only what you provide yourself (Blessing of Kings, Righteous Fury, your aura and seal). No Fortitude, Divine Spirit, Blood Pact, camp buffs or other group buffs. The character is the 7 Dec sheet with those buffs removed (3,955 HP, 1,951 mana, 4,273 armor, 147 Str, 63 Agi, 71 Int, 91 Spi, 67 spell power, 0 MP5). Fight values from the Krol'dok log; mana states from all 93 logged pulls (5 Dec and 6 Dec). The general weight is the average of the 5-mob pull and single-target weights, with threat and survival counted equally.

| Stat | **General weight** | 5-mob pull | Single target | Range across buffs and fights |
|---|---|---|---|---|
| Stamina | **1.00** | 1.00 | 1.00 | 1.00–1.00 |
| Intellect | **0.58** | 0.82 | 0.35 | 0.34–0.82 |
| Defense | **0.54** | 0.50 | 0.57 | 0.50–0.78 |
| Spell power | **0.50** | 0.45 | 0.56 | 0.45–0.74 |
| MP5 | **0.34** | 0.46 | 0.21 | 0.21–0.46 |
| Agility | **0.28** | 0.26 | 0.29 | 0.26–0.40 |
| Strength | **0.22** | 0.19 | 0.25 | 0.19–0.33 |
| Attack power | **0.07** | 0.06 | 0.08 | 0.06–0.11 |
| Armor (item) | **0.032** | 0.031 | 0.034 | 0.031–0.045 |
| Spirit | **0.019** | 0.026 | 0.012 | 0.012–0.026 |
| Hit (per 1%; melee capped) | **0.45** | 0.47 | 0.43 | 0.43–0.75 |
| Expertise (per 1%) | **2.52** | 1.95 | 3.08 | 1.95–4.37 |
| Crit (per 1%) | **1.20** | 1.07 | 1.33 | 1.07–1.85 |
| Spell crit (per 1%) | **0.66** | 0.72 | 0.60 | 0.60–1.02 |
| Dodge or Parry (per 1%) | **2.65** | 2.58 | 2.71 | 2.58–3.67 |
| Block chance (per 1%) | **3.11** | 2.76 | 3.46 | 2.76–4.70 |
| Block value (any "+X block value" item) | **1.55** | 1.51 | 1.59 | 1.51–2.30 |

- Order is stable across buffs: Stamina, then Intellect ≈ Defense ≈ spell power (0.50–0.58), then MP5, Agility, Strength. Group buffs raise your health, which makes every other stat worth 20–40% more relative to Stamina, but they don't reorder the list.
- Intellect depends most on the fight: 0.82 in 5-mob pulls (mana buys multi-target Consecration), 0.35 on single targets.
- Survival only: Stamina 1, Defense 0.54, Agility 0.23, armor 0.03, dodge 2.95 per 1%, block value 1.55, block chance 1.57 per 1%. With threat counted double: Intellect 1.17, spell power 0.90, MP5 0.67, Defense 0.53.

Gear decisions under the general weights, as of the 2026-12-08 baseline import: Twilight Barrier +27 over Heart of Agamaggan; Zarmok's Signet +15 over Nogg's Gold Ring; Bloodmaster's Ring +4 over Seafire Band; Krol'dok helmet (with 3-piece Defense) +3 over Icemetal Barbute; Krol'dok pauldrons +6 over Herod's Shoulder; Dusty Mail Boots +5 over Field Plate Boots. Krol'dok gauntlets alone are 3 behind Bloodforged Gauntlets but carry the 3-piece +5 Defense (2.7), so they roughly tie. Every decision holds at both ends of the range.

## Fully buffed Krol'dok weights (v3.10, level 46, 7 Dec 2026)

What v3.10 assumes:
- Gear as of the end of Krol'dok Stronghold (6 Dec): Twilight Barrier, Zarmok's Plated Signet, Krol'dok Warplate helmet, pauldrons and gauntlets (3-piece), Bloodmaster's Ring. Stats from the 7 Dec character sheet (Kings, Fortitude, Divine Spirit and camp buff: Enchanted Lute, Sharpening Wheel +20 Str, Mana Well 29 MP5), with the in-dungeon health (5,411 with a warlock's Blood Pact) and spell power (89; the sheet shows 67, so +22 came from a buff in the dungeon).
- Fight values from the 6 Dec Krol'dok log: level-41 mobs, about 5 attackers per pull, 0.90 swings/s landing on you, 242 median pre-mitigation swing, specials and spells adding 34 damage per swing.
- Weights are averaged over your 48 Krol'dok pulls (median start 89% mana, median 46 s).
- Talents 0/24/12 with Reckoning 4/5, Retribution Aura rank 4.

| Stat | Krol'dok pull (5 mobs) | Single target | Survival only | Threat counted double |
|---|---|---|---|---|
| Stamina | 1.00 | 1.00 | 1.00 | 1.00 |
| **Intellect** | **0.79** | 0.37 | 0.00 | 1.57 |
| Spell power | 0.60 | 0.74 | 0.10 | 1.10 |
| Defense | 0.72 | 0.78 | 0.72 | 0.72 |
| **MP5** | **0.46** | 0.22 | 0.00 | 0.93 |
| Agility | 0.37 | 0.40 | 0.30 | 0.44 |
| Strength | 0.24 | 0.33 | 0.09 | 0.39 |
| Attack power | 0.07 | 0.11 | 0.00 | 0.14 |
| Armor (item) | 0.042 | 0.045 | 0.042 | 0.042 |
| Spirit | 0.026 | 0.012 | 0.000 | 0.052 |
| Hit (per 1%, melee already capped) | 0.75 | 0.64 | 0.00 | 1.50 |
| Expertise (per 1%) | 2.64 | 4.37 | 0.69 | 4.59 |
| Crit (per 1%) | 1.52 | 1.85 | 0.00 | 3.03 |
| Spell crit (per 1%) | 1.02 | 0.85 | 0.00 | 2.05 |
| Dodge or Parry (per 1%) | 3.64 | 3.67 | 3.95 | 3.32 |
| Block chance (per 1%) | 3.72 | 4.69 | 2.03 | 5.41 |
| **Block value** (any "+X block value" item, ×1.3 included) | **2.16** | 2.30 | 2.16 | 2.16 |

How mana stats work:
- Intellect adds 15 max mana per point and 1% spell crit per 54 points (Icy Veins, Warcraft Tavern). Shield Specialization refunds 4% of max mana per block (tooltip), so Intellect also grows every refund.
- Intellect's value is all-or-nothing within a pull. It's worth about 1.0 when you run short (0.98 in a 37 s pull started at 60%) and about 0 when you finish with mana to spare. That happened in 44% of your logged pulls; with in-combat Spirit regen added, the average is 0.46. Spell crit contributes only about 0.013 of it.
- Spirit regenerates mana in combat too, but only outside the five-second rule: 5 s after you last spent mana. Your 5 Dec log shows exactly 0 regen within 5 s of spending (1,220 intervals) and 18.8 mana/s after, which fits Classic's Spi/5 + 15 per 2 s tick. You were outside the rule 15.8% of pull time, mostly when out of mana, so Spirit is worth about 0.025 per point. It also shortens drinking between pulls, which the model doesn't value.
- Spell crit affects Seal of Fury, Holy Strike and Consecration. For an exported character, the model starts from the measured Holy school crit chance. Intellect changes that chance, Agility changes melee crit, and a shared crit bonus changes both. The historical reference tables above used the earlier estimated spell crit.

Mana stats depend on how much mana you start the pull with (3-mob pull unless noted):

| Situation | Intellect | MP5 | Consecration funded |
|---|---|---|---|
| Full mana | 0.02 | 0.00 | 100%, with mana left over |
| **Your 45 logged pulls, averaged** | **0.54** | **0.31** | varies |
| 37 s pull at 60% | 0.98 | 0.48 | about two-thirds of cooldowns |
| 90 s single-target boss | about 1.0 | about 1.0 | none, and Judgement about 60% |

Your pulls started at a median of 54% mana, and 21 of 45 dropped below 15%. Starting pulls fuller raises threat about 11% and makes Intellect matter less.

Caps:
- Hit: worth about 1.57 per 1% only for the first 1.6% (your remaining melee misses). After that only Judgement still misses, and hit drops to about 0.25 per 1%.
- Expertise: assumes 1% removes 1% of mob dodge and 1% of parry, like TBC; Forever's conversion is unpublished, and your sheet shows no expertise line. Mobs dodged 2.6% and parried 4.1% of your swings.

## Item scores (v3.7, level 46; not rescored for v3.9)

| Item | 3-mob pull | Single target | Survival only | Threat double |
|---|---|---|---|---|
| Revelosh's Armguards of the Physician (115 armor, 9 Sta, 5 Int, 3 SP) | **17.4** | **17.7** | **13.4** | **21.5** |
| Berserker Shackles (+5 Str enchant) | 9.5 | 11.8 | 8.0 | 11.0 |
| Rockshard Pauldrons | 14.9 | 17.9 | 8.6 | 21.2 |
| Herod's Shoulder | **23.0** | **24.4** | **22.2** | **23.9** |

- Wrists: Revelosh's Armguards win at every threat weighting; the Shackles never catch up.
- Shoulders: Rockshard ties Herod's only if threat counts 2.6× (pulls) or 2.3× (single target) as much as survival.

## Tooltips checked (6 Dec)

| Tooltip | What it settles |
|---|---|
| Character sheet, Block | Block chance 5.64%, **block value 37**. |
| Heart of Agamaggan (shield) | 757 armor, **17 block**, +7 Sta, +5 spell damage / +15 healing, Mithril Spike 16–20. |
| Dragon's Blood Necklace | +12 Sta, **+8 block value of your shield**. |
| Shield Specialization 2/2 | "Damage absorbed by your shield" +30%; blocks restore 4% of max mana, once per 3 s. Matches the log (84 mana per proc). |
| Strength (129) | +258 AP and +6 block value (129 / 20), not counting talents. |
| Reckoning 3/5 | 24% after a block, 60% after a non-periodic crit, stores up to 4. The 1.5 s lockout applies to blocks only. |
| Righteous Fury | All threat +80%, Holy threat "an additional 90%" (they multiply: ×3.42 Holy, measured on 9 Dec). Costs 307 mana, lasts 30 min. Same on 8–9 Dec; the model takes both as inputs (`RF_ALL`, `RF_HOLY`). |
| Seal of the Crusader rank 5 | 112 mana. Its Judgement lasts 40 s, refreshes on melee hits, and increases Holy damage taken by "up to 127", which works as +127 spell power against that target. |
| Exorcism rank 4 | 308–343 Holy, 212 mana, instant, 15 s cooldown, 30 yd, undead and demons only. |
| Hammer of Wrath rank 1 | 308–337 Holy, 295 mana, 1 s cast, 6 s cooldown, 30 yd, below 20% health. |
| Devotion Aura rank 5 | +505 armor to the party within 30 yd. |
| Holy Shield rank 2 / Redoubt 5/5 | Both add 30% block against enemies in front of you. An enemy behind you is never dodged, parried or blocked, so over every swing the logs show less ([parser validation](https://github.com/Phiir42/ForeverProtLogger-archive/blob/cea6df0f90a0b5247c1f8c04c1054d65c964694d/validation/2026-12-08-to-11.md#enemy-swings-from-behind-2026-12-11)). |

## Block value: how it adds up

Formula that fits: shield block × 1.3 + necklace + Strength / 20.

| Formula | Sheet now (Str 129) | 5 Dec log (Str 155) |
|---|---|---|
| **17 × 1.3 + 8 + Str/20** | **36.6** (sheet 37) | **37.9** (log 38) |
| (17 + 8) × 1.3 + Str/20 | 39.0 | 40.2 |
| (17 + 8 + Str/20) × 1.3 | 40.9 | 42.6 |
| 17 + 8 + Str/20, no talent | 31.4 | 32.8 |

- Only the first formula fits both readings: Shield Specialization multiplies only the shield's own block value. The necklace's "+8 block value of your shield" and Strength add on top, unmultiplied.
- Blocks remove the full block value. Improved Righteous Fury's 12% cut applies to the hit first, then the block subtracts its full value. The log's 38 per block matches the sheet's 37 with no 0.88 factor.

## Krol'dok Stronghold log (6 Dec 2026, 23:15–00:23)

- Mana Well was on: 6.6 mana/s regenerated even while casting (29 MP5 = 5.8/s) and 25.2/s after 5 s without spending (Spirit 20.1 + Mana Well 5.8).
- Mana: pulls started at a median 89% (5 Dec: 54%); 11 of 48 dipped below 15% (5 Dec: 21 of 45). Cannibalize restored 13,500 mana and Shield Specialization 30,400. Outside the five-second rule 10% of pull time.
- Mana still limits threat in 5-mob pulls. You cast Consecration on 57% of its cooldowns. With 5 targets, Consecration gives more threat per mana than Judgement, so extra mana buys a lot: Intellect is worth about 0.8 and MP5 0.46 in these pulls (with Mana Well counted). The model even prefers Consecration over Judgement when mana is short in 5-mob pulls.
- Mobs: median level 41, 5 attackers per pull, 0.90 swings/s on you, median pre-mitigation swing 242. A third of damage taken came from specials (Bladestorm, Strike, Cleave, Mortal Strike), which are physical and blockable (212 of 668 were partly blocked).
- Incoming attack table: miss 6.5%, dodge 6.5%, parry 4.7%, crit 3.0%, no crushing blows.
- Block value, exact integers: 37 before the dungeon (Heart of Agamaggan + necklace), 45 with Twilight Barrier, 59 after Zarmok's Plated Signet. The Signet's +11 added 14 at unchanged attack power, so Shield Specialization multiplies "+X block value" items too. Best fit for all logs and the sheet: block value = 1.3 × (shield block + item block value) + Strength/20 − 2. Whether the necklace is multiplied is inferred from that fit, not tested directly.
- Block rates: base 5.9%; Redoubt +21.3% ± 1.7; Holy Shield +28.7% ± 3.0 (matches the tooltip, unlike 5 Dec's +19.4%); both +44.2%.
- Your white swings: 0 misses in 527 swings at 4.5% hit (melee hit capped); dodged 1.7%, parried 4.0%.
- Retribution Aura: 16–18 per hit all night, which is rank 3 at your spell power (rank 4 was trained after the dungeon).
- No Mithril Shield Spike hits: Twilight Barrier has no spike.

## What the combat logs confirmed

5 Dec, Uldaman, level 44, unless noted.

- Armor formula: 654 ordinary hits on you came through at 0.884 × the Classic formula, armor / (armor + 400 + 85 × mob level). That ratio is constant from level-35 to level-47 mobs, and the leftover 0.88 is Improved Righteous Fury's 12%. Your white hits on mobs also match the formula (actual/predicted 1.006).
- Defense: the incoming attack table matches the Classic defense formula against level-43 mobs: miss 6.3% vs 5.9% predicted, dodge 5.9% vs 6.4%, parry 5.9% vs 5.9%, crit 3.7% vs 4.1%.
- Blocks stop 38 damage each (median of 431 partial blocks on 5 Dec, and 1,097 on 1 Dec).
  - The logged blocked amount is the actual damage prevented: a blocked hit plus its blocked amount equals an unblocked hit from the same mob type, within 0–6% across 9 mob types.
  - This matches the character sheet's block value (see "Block value: how it adds up").
- Retribution Aura: 1,453 of 1,529 procs were from hits on you. Mobs landed 143 swings on party members, and none produced Ret Aura damage for you.
- Crits by ability:

  | Ability | Crit size | Crit rate in log |
  |---|---|---|
  | White swings | ×2 | 13.0% (non-glancing) |
  | Seal of Fury | ×2 | 14.0% (fits melee crit + Int / 54) |
  | Holy Strike | ×2 | 16.2% |
  | Judgement | ×2 | 4.9% (low; unexplained) |
  | Consecration | ×1.5 | 12.1% |
  | Holy Shield, Ret Aura | never crit | — |

- Mana costs and cooldowns:

  | Ability | Mana | Cooldown |
  |---|---|---|
  | Judgement | 67 | 8 s, off the GCD |
  | Swift Judgement | 0 | 60 s |
  | Holy Strike | 17 | 10 s |
  | Consecration | 320 | 8 s |
  | Holy Shield | 150 in log, 135 rank 2 tooltip | 10 s |
  | Seal of Fury | 140 | 30 s (907 applications, longest 31.3 s) |

- Mana sources: Shield Specialization returned about 20,000 mana in the log. A shaman's Mana Spring added about 2/s.
- Block bonuses are below the tooltips. The model uses the measured values (+19.8% and +24.1%; a later re-parse of the same log gives +19.4% and +23.7%, within the error).

  | Log | Mob level (median) | Redoubt | Holy Shield |
  |---|---|---|---|
  | 10 Nov | 19 | +19.3% ± 1.4 | not talented |
  | 18 Nov | 30 | +23.7% ± 1.2 | not talented |
  | 24 Nov | 37 | +26.3% ± 1.0 | not talented |
  | 1 Dec | 37 | +25.3% ± 1.2 | +30.5% ± 4.2 |
  | 5 Dec | 43 | +23.7% ± 1.9 | +19.4% ± 2.2 |

  Ruled out:
  - Fully absorbed swings hiding blocks: +18% and +21% even counting all of them.
  - Diminishing returns when stacked: both up gave slightly more than the sum.

  The cause, found on 11 December: these rates run over every swing, and an enemy behind you is never blocked. Over the swings from the front, with the blocks a full absorb hides counted, both bonuses are 30 points ([parser validation](https://github.com/Phiir42/ForeverProtLogger-archive/blob/cea6df0f90a0b5247c1f8c04c1054d65c964694d/validation/2026-12-08-to-11.md#enemy-swings-from-behind-2026-12-11)).
  - Scaling with level.
  - Buff windows outlasting the buff.
  - Unblockable mobs.
  - A two-roll table: 0 of 256 crits and 0 of 27 crushes were blocked.

  A bug report has been drafted.
- Spell power scaling:
  - Seal of Fury: 20.8 + 0.093 × SP.
  - Judgement of Fury: 86.5 + 0.36 × SP (± 0.09).
  - Holy Shield: 90.6 + 0.059 × SP (± 0.009).
  - Retribution Aura: 12.4 + 0.056 × SP.
  - Consecration: 17.6 + 0.037 × SP per tick (Crusader bonus implies 0.042); extra targets past four take about 6.
  - Holy Strike: the tables here used 0.43 per SP, taken from the Crusader bonus (+54 = 0.43 × 127). Measured since: 0.1875 per SP (rank 6's tooltip slope) with the weapon part's attack power over a 2.4 s swing; the +54 is the debuff's own 42.9% on Holy Strike ([parser validation](https://github.com/Phiir42/ForeverProtLogger-archive/blob/cea6df0f90a0b5247c1f8c04c1054d65c964694d/validation/2026-12-08-to-11.md#holy-strike)).
  - Tooltips include spell power.
- The 4 Dec cut reduced coefficients for Seal of Fury, Judgement of Fury and Holy Shield. 0.429 × 0.82 = 0.35 and 0.08 × 0.82 = 0.066, matching the Judgement and Holy Shield fits. Consecration (0.042) kept its Classic value.
- Judgement of the Crusader: acts as +127 spell power against the judged target, except on Holy Strike (+42.9% of the 127), and doesn't affect Retribution Aura. Judgement of Fury doesn't remove it. Details are in the [rotation guide](forever-prot-rotation.md#judgement-of-the-crusader).
- Your white swings: 1.6% miss (with 3% hit), 2.6% dodged, 4.1% parried, 9.3% glancing at 84% damage, about 30% lost to mob armor.
- Judgement misses 5.2% even with 3% hit (Precision covers melee only).
- Pull size: about 2.5 mobs on average (1.27 incoming swings per second). Median unmitigated hit 164.
- Seal of Fury absorb: 8.8 per second, about 56% of seal damage.
- The December class tuning (announced for 4 and 7 Dec: Righteous Fury all threat 80%, was 33%; Seal of Fury, Judgement of Fury and Holy Shield damage about −18%; Seal of Fury's absorb 100% of its damage, was 50%; Improved Righteous Fury 12%, was 9%) was already live in the 5 Dec log, so every number here is post-tuning. Hits on you land at 0.884 of the armor formula with Righteous Fury up on 5, 6 and 8–9 Dec. Holy Shield and Seal of Fury per hit match at the same spell power on 5 and 6 Dec, and are within 2% on 8–9 Dec. Light's Fury shields are 0.93–1.0 of each seal hit on 6 and 8–9 Dec. Nothing measured changed across 7 Dec.
- Other damage sources: Mithril Shield Spike (18 per block), Touch of the Grave (9.4 DPS) and Windfury Totem (6.5 DPS).

Model vs log (v2 calibration check, level 44 sheet, your 5 Dec cast rates; damage per combat second):

| Source | Model | Log |
|---|---|---|
| Total | 166.4 | 158.7 |
| White | 40.3 | 38.7 |
| Consecration | 32.4 | 32.1 |
| Ret Aura | 18.2 | 16.5 |
| Seal | 17.0 | 15.7 |
| Holy Shield | 15.4 | 13.6 |
| Judgement | 10.9 | 12.7 |
| Holy Strike | 8.7 | 7.1 |

## Inputs used

Level 46 sheet (7 Dec, Kings, Fortitude, Divine Spirit, camp buff with Mana Well and Sharpening Wheel): 4,796 HP (5,411 in Krol'dok with Blood Pact), 2,099 mana, 4,504 armor, 249 Defense, 6.3% dodge, 6.7% parry, 6% block (5.9% in the log), 179 Str, 73 Agi, 284 Sta, 81 Int, 126 Spi, 476 AP, 67 spell damage (89 in Krol'dok), 4.5% hit, 11.5% crit, 29 MP5 (Mana Well). Sacrificial Sword 89–112 on the sheet. Block value 59: 1.3 × (Twilight Barrier 21 + necklace 8 + Signet 11) + 179/20 − 2. The full gear list is not in this repository.

Talents in the model:
- Holy Shield rank 2.
- Redoubt 5/5.
- Toughness 3/5.
- Reckoning 4/5 from v3.6 (32% / 80%, assumed linear).
- Shield Specialization 2/2 (×1.3 on the shield's own block value).
- Improved Righteous Fury 3/3: −12% damage, applied before the block.
- Precision 3/3.
- Not modeled: Swift Judgement's mana saving.

The logs settled on 9 Dec that Righteous Fury's bonuses multiply: Holy threat ×1.8 × 1.9 = ×3.42. The threat samples beside the log in 31 Wailing Caverns pulls give white swings 1.805 ± 0.029 and Holy damage 3.463 ± 0.060 threat per damage with Righteous Fury up, a Holy-to-physical ratio of 1.92: multiplying predicts 1.90, adding 1.50. With it down both read 1.00. Before 9 Dec the model added them (×2.7).

Boss records also identify the rank of Improved Righteous Fury during older runs. At rank three with Righteous Fury active, the median damage from ordinary swings was 91.35% of the armor-only prediction on 1 December (52 swings) and 88.32% on 5 December (8 swings). This supports using different mitigation values across those runs. [Archive comparison](https://github.com/Phiir42/ForeverProtLogger-archive/blob/cea6df0f90a0b5247c1f8c04c1054d65c964694d/validation/2026-12-08-to-11.md#december-tuning-in-the-archived-logs)

Still assumed:
- 15% of incoming damage is magic.
- 1% spell crit per 54 Intellect.
- The expertise conversion.
- Fight values come from the level-44 Uldaman log.
- The character sheet's 35% block with Holy Shield up is the rate against enemies in front of you. The log's +20% over every swing includes the swings from behind, which are never blocked.
- Mana spent outside the rotation is ignored: Holy Light, Cleanse, Blessings, Hammer of Justice. In the log that was about 1,800 mana of Holy Light and 1,400 of Cleanse. This understates Intellect slightly.

## Method

- Survival: % change in time to die = ln(HP) − ln(net damage taken per second). Incoming swings are simulated so that Holy Shield charges (on cooldown), Redoubt and Reckoning interact. Expected damage per swing is exact for each state; only the state path is sampled, with fixed random numbers. One-roll attack table; `TWO_ROLL=True` tests the alternative.
- Threat over a pull: passive threat (white swings with Reckoning, seal procs, Holy Shield, Ret Aura, Shield Spike, Touch of the Grave, Windfury), plus Holy Strike, Judgement and Consecration funded in order of threat per mana within the pull's mana (`MANA_LIMITED=True`, `T_PULL`, `START_MANA`).
- Weight: (% survival + λ × % threat) per point, divided by the same for 1 Stamina. λ = 1 by default.
- Averaging: the model is run once per logged pull (its starting mana and length), and the weights are averaged.

## Open questions

- Closed on 11 December: Holy Shield and Redoubt give their +30% against enemies in front of you. The bug report drafted on 6 December does not apply.
- Whether Forever has expertise on gear, and its conversion.
- A level-45 combat log to recalibrate mob levels, hit sizes, block rates and mana.
- Judgement's low crit rate (4.9%).
- Spirit's value between pulls: less time drinking. Not a threat or survival effect, so it isn't scored.

## Takeaways (v3.10)

- In Krol'dok pulls, Stamina is best per point, then Intellect (0.79), Defense (0.72), spell power (0.60) and MP5 (0.46). Block value is worth 2.15 per point, so "+X block value" items are excellent.
- Intellect is worth about 1 when you start pulls low on mana and about 0 when you start them full. Drinking up before pulls is the bigger lever.
- Melee hit is capped at 4.5%; more hit only helps spells, about 0.7 per 1%.
- Block on a shield is worth 1.3× flat block value from other gear.
- Spirit works in combat outside the five-second rule, but is worth only about 0.025 per point.
- Revelosh's Armguards beat the Berserker Shackles clearly; Herod's Shoulder beats Rockshard Pauldrons.

## Change log

- v1, 6 Dec 2026: first version, built from the level 44 sheet, the 1 Dec and 4 Dec hotfixes, and Retribution Aura rank 3 values.
- v1.1, 6 Dec 2026: confirmed Improved Retribution Aura was removed in Forever. Weights unchanged.
- v2, 6 Dec 2026: added Redoubt, Reckoning 3/5, Toughness 3/5, Shield Specialization and Improved Righteous Fury with a block simulation. Calibrated every ability value, miss rate, cast rate and fight input to the 5 Dec log. Confirmed the armor and defense formulas and Ret Aura behavior. Added mob armor, glancing, Shield Spike, Touch of the Grave and Windfury. Added weights for expertise, crit, dodge, parry, block and block value. Item picks unchanged.
- v2.1, 6 Dec 2026: moved to the level 45 sheet and Holy Shield rank 2. Wrongly added Kings on top of a sheet that already had it (HP 4,928 instead of 4,526); fixed in v3.2.
- v2.2, 6 Dec 2026: researched the low block bonuses (no matching bug report; ruled out diminishing returns, level scaling, buff-window errors, unblockable mobs and a two-roll table). Added the `TWO_ROLL` option. Weights unchanged.
- v3, 6 Dec 2026: added mana as a constraint and Intellect, Spirit, MP5 and spell crit as stats. Mana costs, cooldowns, crit sizes and starting mana come from the 5 Dec log. Judgement is off the GCD; Consecration crits ×1.5; Holy Shield on cooldown is the assumed rotation.
- v3.1, 6 Dec 2026 (sanity review): Intellect and MP5 averaged over the 45 actual pulls (Intellect 0.51, not 1.03, in pulls). Fixed spell crit to count all Intellect. Confirmed Seal of Fury lasts 30 s.
- v3.2, 6 Dec 2026: Kings confirmed already on the level-45 sheet (HP 4,526); a lower health pool makes Stamina relatively more valuable, so the other weights fell about 8% relative to it (v3.1's note had the direction backwards). Revelosh's Armguards now include their +5 Intellect. All weights averaged over the 45 logged pulls.
- v3.3, 6 Dec 2026 (tooltips): Reckoning's 1.5 s lockout now applies to blocks only. Holy Strike coefficient 0.36 → 0.43, from the Crusader bonus. Confirmed Shield Specialization's 4%, Reckoning's 24%/60% and Righteous Fury's wording. Weights moved 0.01 or less.
- v3.4, 6 Dec 2026 (block value): blocks stop 38 damage each in the logs. Calibrated with an "effective shield block" of 25.5 divided through Improved Righteous Fury; v3.5 replaced this with the actual formula. Block chance 1.48 → 1.74, Defense 0.39 → 0.41.
- v3.5, 6 Dec 2026 (sheet block value 37, necklace, shield):
  - Extra block value found: Dragon's Blood Necklace, +8.
  - Shield Specialization multiplies only the shield's own 17 block; it doesn't multiply the necklace or Strength. This is the only formula that fits both the sheet (37) and the 5 Dec log (38).
  - Improved Righteous Fury applies before the block, so blocks remove the full block value. v3.4 had wrongly applied the 0.88 to the block too.
  - Weights: flat block value 1.40 → 1.22, with shield block 1.59; Strength 0.22 → 0.21. Block chance (1.74) and Defense (0.41) unchanged. Item picks unchanged.
- v3.6, 6 Dec 2026 (level 46, Reckoning 4/5): Reckoning set to 32% after a block and 80% after a crit, assumed linear from the 3/5 tooltip. Extra attacks 0.143 → 0.185 per second in pulls, threat +1.9%. Block chance 1.74 → 1.83, dodge/parry 2.23 → 2.29, expertise 2.04 → 2.11; every other weight moved 0.01 or less.
- v3.7, 6 Dec 2026 (level 46 sheet): new sheet with Bloodmaster's Ring and all usual buffs, including the camp buff (+211 armor, +9 attributes). Higher health makes Stamina relatively less valuable, so most weights rose 5–10% relative to it; dodge/parry 2.29 → 2.70, block chance 1.83 → 2.06, Defense 0.41 → 0.47. Item picks unchanged. Fight values still come from the level-44 Uldaman log.
- v3.8, 7 Dec 2026 (Spirit in combat): the 5 Dec log shows Spirit regen works in combat outside the five-second rule (0 mana/s within 5 s of spending, 18.8 mana/s after; 15.8% of pull time outside the rule). Added as `OUT5_FRAC`. Spirit 0 → 0.025; extra baseline mana lowers Intellect 0.52 → 0.46 and MP5 0.31 → 0.28. Krol'dok Warplate Helmet over Icemetal Barbute widened to +4.2. v3.0–3.7 wrongly said Spirit does nothing during a pull.
- v3.9, 7 Dec 2026 (Krol'dok log): calibrated to the 6 Dec Krol'dok Stronghold log and gear (see that section). Block value formula changed to 1.3 × (shield + all block-value items) + Strength/20 − 2; the v3.5 fit (talent on the shield only) was wrong. Holy Shield pooled to +24%, Redoubt +23.5%. Melee hit capped. Retribution Aura rank 4. Weights rose relative to Stamina because health rose to 5,411 and damage taken is lower; Intellect 0.46 → 0.99 because 5-mob pulls make Consecration the best use of mana. Character values partly estimated pending a new sheet.
- v3.10, 7 Dec 2026 (new sheet): stats from the 7 Dec sheet; still level 46 (v3.9 said 47). Camp buff includes Mana Well (29 MP5, confirmed in the log) and Sharpening Wheel (+20 Str), which confirms the block value formula (58.95 vs 59 measured). Five-second-rule time 10.2% in Krol'dok. Intellect 0.99 → 0.79, MP5 0.56 → 0.46; other weights moved 0.03 or less. Icemetal Barbute alone now scores 32.6 vs the Krol'dok helmet's 31.5, but the helmet's 3-piece +5 Defense (3.6) keeps it ahead.
- v3.11, 7 Dec 2026 (general-purpose weights): added buff-independent weights (self-buffs only, both nights' mana states, average of 5-mob pulls and single target) as the weights for gear decisions. Fully buffed weights kept below for reference.
- v3.12, 9 Dec 2026 (class tuning check): Righteous Fury's +80% and +90% are now inputs (`RF_ALL`, `RF_HOLY`); numbers and weights unchanged. The 4 and 7 Dec tuning was checked against the logs: everything measurable was live by 5 Dec (see "What the combat logs confirmed"). Had Righteous Fury still been at 33%, threat would be 19% lower, but no weight would move by more than 0.06 (expertise per 1%; Intellect 0.03).
- v3.13, 11 Dec 2026 (swings from behind): `FIGHT.BEHIND` (0.14) is the share of the enemies' swings that come from outside your front 180 degrees; those are never dodged, parried or blocked. Holy Shield and Redoubt are back at the tooltips' +30%, which holds against enemies in front. The single-target scenario uses a share of 0.08. In the default output's 3-mob pull Dodge and Parry go from 4.20 to 3.47 per 1%, Block chance from 4.09 to 3.13 and Defense from 0.78 to 0.67. `SPIKE_PER_BLOCK` is 1.11 with the hidden blocks counted (1.21 over the blocks the log shows). The tables above are from the versions named in their headings and have not been run again.
