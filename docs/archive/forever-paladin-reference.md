# WoW: Forever mechanics and Protection Paladin reference

> This is a copy taken on 2026-12-11. The research sessions keep the current version in the Claude project files, at `research/forever-paladin-reference.md`, and this copy is updated only when someone syncs it.

Current-state reference for the item-scoring and rotation model in ForeverProtLogger. Consolidated on 2026-12-10 from ten research passes. Game build 1.60.1 (launched 2026-11-04), hotfixes checked through 2026-12-09.

The earlier pass-by-pass version, with superseded values and the reasoning behind each correction, is not in the repository. It is kept in the project files as `research/forever-paladin-reference-history.md`.

**Confidence tags**

| Tag | Meaning |
|---|---|
| [B] | Blizzard patch note or current in-game tooltip (read from Wowhead's tooltip data) |
| [L] | Confirmed from the player's combat logs |
| [G] | Stated by a current guide or simulator, not verified here |
| [C] | Classic-era rule assumed to carry over; no Forever source confirms or contradicts it |
| [?] | Sources conflict, or the value is unverified |

Many third-party sites still show beta or pre-hotfix numbers. Where sources disagreed, this document uses Blizzard notes and tooltips first, then the newest dated source.

---

## 1. What Forever is

World of Warcraft: Forever is a reworked classic-era game. Level cap 60, no level scaling, 9 races, 29 dungeons, 467 talents (119 new, 301 changed). Undead can be Paladins.

Changes that matter to the model:

| Area | Forever behaviour | Tag |
|---|---|---|
| Hit and crit | One hit stat and one crit stat cover melee, ranged and spells. | [B] |
| Bonus healing | Every +healing item also gives spell damage equal to one third of the healing. Seen on real items: +23 healing with +8 damage. | [B] |
| Expertise | New stat. Shown on items as "Reduces chance to be Dodged or Parried by X%". | [B] |
| Weapon skill | Much smaller per item. Racial weapon skill now gives crit. | [B] |
| Spell power weapons | Carry a 25% weapon damage penalty. | [G] |
| Classic items | Many kept their names but changed stats. Several now carry spell power. Classic item data cannot be used for scoring. | [B] |
| Downranking | Ranks far below your level lose spell power scaling and trigger talents less often. No formula published. | [G] |
| Stamina | 15 health per point above the first 20 (hotfix 2026-12-01). | [B] |
| Crits | Every spell can crit, including Consecration. Guides say crits deal 200%, but the player's logs show Consecration crits at ×1.5. Use ×1.5 for Consecration; other spells are not yet measured separately. | [L] for Consecration, [G] otherwise |
| Holy resistance | None exists. Holy damage is not partially resisted, and Spell Penetration does nothing for Paladins. | [G] |
| Judgement | Does not consume the Seal. Judgement debuffs last 40 s and are refreshed by your melee hits. Judgements are ranged attacks and use ranged hit chance, except Judgement of Command, which is melee. | [B] |
| Blessings | Last 1 hour. Blessing of Kings is baseline at level 20. | [B] |
| Biomes | Some items are stronger, or only work, in certain area types (section 9.4). | [B] |
| Enemy damage | +20% outdoors and +10% in level 50+ dungeons since 2026-12-01. | [B] |
| Consumables | Food, bandage and potion healing +25%, drink mana +25% since 2026-12-01. | [B] |

---

## 2. Stats and conversions

### 2.1 Primary stats (Paladin)

| Stat | Effect | Tag |
|---|---|---|
| Stamina | 15 health per point above 20 | [B] |
| Strength | 2 attack power per point. 1 block value per 20 Strength. | [G] |
| Agility | 2 armor per point. 19.8 Agility per 1% melee crit and about 20 per 1% dodge at level 60. Gives no attack power. | [G] |
| Intellect | 15 mana per point above 20. 59.9 Intellect per 1% spell crit at level 60. | [G] |
| Spirit | Mana regeneration (2.3) | [B] |
| Spell power | Scales all Holy damage, which is nearly all tank threat | [G] |

The crit conversions are level 60 values and normally change with level. The addon should read crit, dodge, parry and block from the character sheet.

Blessing of Kings multiplies every attribute by 1.1. Talents multiply further (Divine Strength 2% per rank, Divine Intellect 2% per rank).

### 2.2 Rating per 1%

| Rating | Points per 1% | Tag |
|---|---|---|
| Hit | 10 | [B] Blizzard's character API matched this at levels 10 to 60 |
| Expertise | 10 | [B] same data |
| Crit | 14 | [G] |
| Dodge | 12 | [G] |
| Parry | 15 | [G] |
| Block chance | 5 | [G] |
| Haste | 10 | [G] |

One site states that these do not change with level, and the hit data supports that. Wowhead's item tooltips show percentages (for example "+0.7% hit"), which are these ratings divided through.

### 2.3 Mana regeneration from Spirit [B]

Measured from Blizzard's character API by the wowsims project. The same formula held for every mana class sampled, including Paladins.

- Spirit up to 50: 1.25 × Spirit mana per 5 s.
- Spirit above 50: 31.25 + 0.625 × Spirit mana per 5 s.

This is the rate while not casting. The five-second rule exists in Forever [G]: Spirit regeneration stops for 5 s after you spend mana. Grouping mana spends close together leaves longer windows of regeneration, so the rotation model should account for when mana is spent as well as how much.

### 2.4 Hit and expertise needed

| Enemy level relative to you | Melee hit cap | Spell hit cap | Tag |
|---|---|---|---|
| Same level | 5% | 4% | [G] |
| +1 | 5.5% | 6% | [G] |
| +2 | 6% | 11% | [G] |
| +3 (boss) | 8% | 17% | [G] |

- Precision gives 3% hit to everything. At level 48 in dungeons, where most mobs are 0 to 2 levels above you, only 2 to 3% melee hit is needed from gear.
- Holy Strike and white swings use melee hit. Judgements use ranged hit. Consecration and Holy Shield use spell hit.
- Bosses (+3 levels) have 6.5% dodge and 14% parry. Expertise reduces both at once. Its value halves past 6.5% and is zero past 14%.
- When a mob parries your attack, its next swing comes 40% sooner. Expertise therefore has some defensive value, and haste has a small defensive cost.

### 2.5 Value of offensive stats, in spell power (level 60, single target) [G]

| 1% of this stat | Spell power equivalent |
|---|---|
| Hit, below the melee cap | 21 |
| Expertise, below 6.5% | 15 |
| Crit | 12 |
| Hit, between the melee and spell caps | 9 |
| Expertise, 6.5% to 14% | 7.5 |
| Haste | 7 |

From simulation at level 60: 1 Strength is worth about 0.5 threat per second and 1 Agility about 0.27. Agility is worth about 70% of Strength offensively.

Balanced stat order from the Wowhead guide: Stamina > Spell power > Hit to the melee cap > Defense to 440 > Armor > Expertise to 6.5% > Agility > Block chance > Parry > Dodge > Crit.

---

## 3. Defense

### 3.1 Armor [L] for attackers up to level 48

Damage reduction = armor / (armor + K), with K = 400 + 85 × L for an attacker of level L (L48: 4,480. L50: 4,650. L55: 5,075. L60: 5,500. L63: 5,755.) Classic caps the reduction at 75% [C]; no logged hit is near the cap.

Measured in the player's logs on 2026-12-11 [L]:

- 7,896 whole swings taken from mobs of levels 15 to 41, before Improved Righteous Fury was talented: K is 0.999 ± 0.003 times the formula's.
- 1,915 whole swings taken from mobs of levels 35 to 47 with Righteous Fury up: 1.001 ± 0.001 times, after Improved Righteous Fury's ×0.88.
- White swings dealt at character levels 39, 44, 46 and 48: 1.014 ± 0.013, 1.008 ± 0.003, 1.010 ± 0.002 and 0.998 ± 0.005 times.

Wowhead's gear planner shows 6,294 armor as 52.24% reduction, which is K = 5,754. That is this formula against a level 63 attacker (5,755). The classic branch for level 60 and above (K = 467.5 × L − 22,167.5, 7,285 at 63) does not fit the planner's figure, so the model uses 400 + 85 × L at every level. No attacker above level 48 is in the logs yet. [?] above 48

Armor sources: items, Agility × 2, Toughness (+2% item armor per rank), Devotion Aura (505 at rank 5, level 40; 620 at 50; 735 at 60).

### 3.2 Defense skill and the attack table

These match Wowhead's gear planner output for Forever. [G]

- Base defense is 5 × your level (240 at 48, 300 at 60). A mob's attack skill is 5 × its level.
- Against an equal-level mob the base values are 5% miss and 5% crit.
- Each point of defense above the mob's attack skill adds 0.04% to miss, dodge, parry and block, and removes 0.04% crit. Each level the mob has over you shifts each line by 0.2% against you.
- An enemy outside the front 180 degrees of your facing is never dodged, parried or blocked. It misses as often as one in front. Placed from the positions in the player's 24 logs: 43,668 swings from the front were dodged 6.4%, parried 6.2% and blocked 24.7% of the time, and 6,130 from behind 0.9%, 0.8% and 1.7%, a remainder most frequent just past 90 degrees. [L] From the front, dodge, parry, miss and block match the character sheet with the 0.04% per point above (Zul'Farrak at level 47, Wailing Caverns at level 48). [L]
- 12.3% of the enemy swings in those logs came from behind: 9% to 14% in most dungeons, 18% in Gnomeregan, 19% in Zul'Farrak, 33% in Atal'Byzal, and 8% with a single attacker. In the logs of 5 to 8 December a swing from behind dealt 79.5 damage on average against 67.7 from the front. Keeping enemies in front of you is worth that difference on every swing moved. [L]
- Crit immunity against level 63 bosses needs 440 defense (300 base + 20 Anticipation + 120 from gear). Against a mob of your own level it needs 125 more defense skill than base, so while leveling it is not a realistic target.
- Order of resolution: miss, then dodge or parry, then block, then crit, crushing or normal hit. A blocked attack cannot crit or crush.
- Crushing blows deal +50% and only come from mobs 3 or more levels above you, at 15%. They are removed when miss + dodge + parry + block reach 102.4%.
- Glancing blows on your own white swings: 10% against equal level, 40% against +3. [G]

Example from the planner, with +120 defense at level 60: against a level 63 mob, miss 9.2%, dodge 9.5%, parry 10.0%, block 11.2%, crit 0.8%, crushing 15%, normal hit 44.3%.

### 3.3 Block

- Block value = 1.3 × (shield block value + block value on items) + Strength / 20 − 2, with 2/2 Shield Specialization. This was fitted to exact blocked amounts in the player's logs. [L] Shield Specialization's +15% per rank multiplies the shield and item part only, not the Strength part. Guides give 1.3 × (shield + Strength / 20), which the logs contradict. A block removes that much damage.
- Block value is weak in raids and strong in dungeons, where you take many small hits. [G]
- Blocks also trigger Holy Shield damage, Shield Specialization mana and Reckoning.
- Elementals can bypass the combat table, so their hits may not be blockable. [G]
- Spells are not blocked, except for 6 s after a Holy Strike with Shieldsworn.

---

## 4. Threat

### 4.1 Multipliers

| Source | Threat per point of damage | Tag |
|---|---|---|
| Physical damage with Righteous Fury | 1.8 | [L] measured 1.81 |
| Holy damage with Righteous Fury | 3.42 (1.8 × 1.9) | [L] measured 3.46 |
| Holy Shield damage | a further ×1.2 | [B] tooltip: "20% additional threat" |
| Holy Strike with Iron Creed | a further ×1.1 / 1.2 / 1.3 by rank | [B] tooltip shows 30% at max rank |

Righteous Fury's tooltip: "Increases all threat generated by 80%, and all threat generated by your Holy attacks by an additional 90%. Lasts 30 min." It costs 30% of base mana. The 80% value dates from the 2026-12-07 hotfix (it was 33%). The player's logs showed a Holy-to-physical ratio of 1.92, which confirms that the two bonuses multiply.

Improved Righteous Fury gives no threat. It reduces damage taken by 4/8/12% while Righteous Fury is active. [B] At 3/3 the logs show swings landing at 0.882 of the armor formula, and fire, nature and shadow spells at 0.884 to 0.894 of their unmitigated size (1.00 with Righteous Fury down or before the talent), so the 12% covers magic as well as melee. [L]

### 4.2 General rules [C]

- Healing: 0.5 threat per point of effective healing, split across enemies in combat with you.
- Mana gains: 0.5 threat per point, split. Forever made Sanctified Judgement's refund generate no threat. [B]
- A mob switches targets at 110% of the current target's threat in melee range and 130% at range.
- A taunt sets your threat equal to the highest and forces attacks for its duration.

### 4.3 Taunt

Judgement of Fury (Judgement while Seal of Fury is active) is the Paladin taunt. 10 yd range, 3 s forced attack, and it can miss because it is a ranged attack. Swift Judgement (1 min cooldown) provides a second one. During Divine Shield, mobs ignore you but your threat is kept; Judgement of Fury forces 3 s of attacks, or 6 s with Swift Judgement.

When off-tanking, use Seal of Righteousness so that Judgement does not taunt.

### 4.4 The combat log has no threat values

Threat must be read by the addon (UnitDetailedThreatSituation) or estimated from damage with the multipliers above.

The wowlogs tool estimates threat the same way. Its `analysis.py` uses classic coefficients and says so in a comment: Paladin tank Holy damage ×1.9, Holy Shield ×1.2, healing 0.5 threat per point split across engaged mobs, taunt sets threat equal to the top. It has no Forever-specific values, so the player's measured ×1.81 and ×3.46 remain the better numbers. [C]

---

## 5. Spells

Values are current in-game tooltips read from Wowhead's Forever data on 2026-12-10, after the 2026-12-07 hotfix. [B] Wowhead's Forever spell list also contains leftover entries from another game version (Hammer of the Righteous, Divine Storm, "Engrave" spells). Those are not learnable in Forever.

### 5.1 Tanking spells, all ranks

**Seal of Fury** (30 s; with a shield, each hit grants an absorb equal to 100% of its Holy damage; Judgement taunts for 3 s)

| Rank | Level | Mana | Holy per hit | Judgement damage | Spell ID |
|---|---|---|---|---|---|
| 1 | 10 | 40 | 5 | 26–28 | 1311649 |
| 2 | 18 | 60 | 7 | 39–42 | 1311656 |
| 3 | 26 | 90 | 11 | 54–59 | 20163 |
| 4 | 34 | 120 | 16 | 72–78 | 20419 |
| **5** | **42** | **140** | **21** | **92–100** | 20421 |
| 6 | 50 | 170 | 26 | 115–124 | 20422 |
| 7 | 58 | 200 | 29 | 138–149 | 20423 |

Judgement of Fury spell IDs (the damage event in the combat log): rank 3 20183, rank 4 20411, rank 5 20412, rank 6 20413, rank 7 20414.

**Holy Strike** (10 s cooldown, melee range, requires a melee weapon)

| Rank | Level | Mana | Weapon % | Bonus Holy | Spell ID |
|---|---|---|---|---|---|
| 1 | 6 | 5 | 25% | 11–14 | 679 |
| 2 | 12 | 9 | 29% | 15–20 | 678 |
| 3 | 20 | 12 | 32% | 18–22 | 1866 |
| 4 | 28 | 14 | 36% | 23–29 | 680 |
| 5 | 36 | 16 | 39% | 32–40 | 2495 |
| **6** | **44** | **17** | **43%** | **54–67** | 5569 |
| 7 | 52 | 19 | 46% | 74–91 | 10332 |
| 8 | 60 | 20 | 50% | 97–121 | 10333 |

Rank 8 here (97–121) is higher than the 81–105 in the community sim code. Blizzard may have raised it, or the Wowhead value includes level scaling. Ranks 1 to 7 match within 1 point.

The Bonus Holy column is Wowhead's. In game at level 48, rank 6's spellbook tooltip reads 34–41 at 67 spell power and 49–56 at 147: 21–28 at 0 spell power, plus 0.1875 per point. Logged hits fit the in-game figure (section 5.3), not Wowhead's 54–67. [L] Read the bonus from the in-game tooltip.

**Consecration** (8 s cooldown, damage over 8 s)

| Rank | Level | Mana | To every enemy | Extra to the first 4 enemies | Spell ID |
|---|---|---|---|---|---|
| 1 | 20 | 135 | 16 | 32 | 26573 |
| 2 | 30 | 235 | 24 | 56 | 20116 |
| **3** | **40** | **320** | **48** | **88** | 20922 |
| 4 | 50 | 435 | 64 | 160 | 20923 |
| 5 | 60 | 565 | 96 | 216 | 20924 |

Consecration is by far the most expensive button: 320 mana at rank 3 for 136 base damage per target over 8 s.

**Holy Shield** (10 s cooldown, +30% block for 10 s by tooltip, 4 charges, its damage causes 20% additional threat). Measured in the player's logs, Holy Shield adds the tooltip's 30 points of block against enemies in front of you (+32.6 ± 2.6 and +32.4 ± 2.8 on 6 and 8 December; +19.5 ± 3.2 on 5 December is unexplained). Over every swing it reads about 26, because enemies behind you are never blocked (section 3.2). [L]

| Rank | Level | Mana | Holy damage per block | Spell ID |
|---|---|---|---|---|
| **2** | **40** | **150** | **90** | 20927 |
| 3 | 50 | 195 | 125 | 20928 |
| 4 | 60 | 240 | 181 | 1239570 |

**Judgement** (spell 20271): 6% of base mana, 10 yd range, 10 s cooldown, does not consume the Seal.

**Seal of Righteousness.** The tooltip now shows its formula. Rank 6 (level 42, 140 mana): each hit deals between 1328/87 + 0.0765 × SP and 1328/25 + 0.12 × SP Holy damage, where the low end is for the fastest weapons and the high end for the slowest. Judgement 125–135. Rank 7 (level 50, 170 mana) uses 1689 in place of 1328, Judgement 156–168. Rank 8 (level 58, 200 mana) uses 2068, Judgement 187–203. So its spell power coefficient per hit runs from 7.65% to 12% by weapon speed.

### 5.2 Other spells at or near level 48

| Spell | Rank / level | Mana | Effect |
|---|---|---|---|
| Exorcism | R4 / 44 | 235 | 286–320 Holy to Undead or Demon, 30 yd, 15 s cooldown |
| Exorcism | R5 / 52 | 285 | 377–419 |
| Hammer of Wrath | R1 / 44 | 295 | 286–314 Holy, 1 s cast, 6 s cooldown, target at or below 20% health |
| Holy Shock | R3 / 48 | 275 | 248–268 damage or 266–286 healing, 10 s cooldown |
| Holy Wrath | R1 / 50 | 645 | 368–434 to Undead and Demons within 20 yd, 2 s stun, 2 s cast, 1 min cooldown |
| Seal of Wisdom | R2 / 48 | 170 | Chance on hit to restore 71 mana. Judgement: 40 s debuff, attackers have a chance to restore 46 mana. |
| Seal of Light | R2 / 40 | 140 | Chance on hit to heal 53. Judgement: attackers have a chance to heal 34. |
| Devotion Aura | R5 / 40 | 0 | +505 armor to the party |
| Retribution Aura | R4 / 46 | 0 | 16 Holy damage to each attacker |
| Blessing of Wisdom | R4 / 44 | 90 | 30 mana per 5 s for 1 hour |
| Flash of Light | R4 / 42 | 90 | Heals 152–169, 1.5 s cast |
| Holy Light | R7 / 46 | 465 | Heals 873–971, 2.5 s cast |
| Divine Shield | R1 / 34 | 75 | 10 s immunity, −50% damage dealt, 5 min cooldown, Forbearance 1 min |
| Divine Protection | R2 / 18 | 35 | 8 s immunity, cannot attack, 5 min cooldown, Forbearance |
| Blessing of Protection | R3 / 38 | 7% base mana | 10 s physical immunity, 5 min cooldown, Forbearance |
| Hammer of Justice | R3 / 40 | 75 | 5 s stun, 10 yd, 1 min cooldown |
| Lay on Hands | R2 / 30 | all mana | Heals for your max health, restores 250 mana to the target, 20 min cooldown, does not interrupt mana regeneration |
| Blessing of Sacrifice | R1 / 46 | 80 | Transfers 45 damage per hit to you for 30 s |

### 5.3 Spell power coefficients [G]

From the Wowhead guide, in agreement with one other guide and the open-source sim code.

| Ability | Coefficient |
|---|---|
| Holy Strike | Guide: 42.9%. Measured on rank 6: 18.75%, the in-game tooltip's slope (see below). The weapon part counts attack power at a 2.4 s swing. [L] |
| Judgement with a damaging Seal (including Judgement of Fury) | 42.9% |
| Seal of Fury, per hit | 10%, regardless of weapon speed |
| Seal of Righteousness, per hit | 7.65% to 12% by weapon speed (current tooltip) |
| Consecration | 4.2% per tick, 33.6% over 8 ticks |
| Holy Shield | 8% per block |
| Exorcism | 43% |
| Hammer of Wrath | 43% |
| Holy Wrath | 19% |
| Retribution Aura | 6% |

The guide values for Judgement, Seal of Fury and Holy Shield predate the 18% cut of 2026-12-07. Fits to the player's logs give Judgement 0.351, Seal of Fury 0.086 and Holy Shield 0.0625, close to the table values times 0.82. Use the fitted values. [L]

Holy Strike, from 3,406 logged hits (2026-12-11) [L]:

- The whole strike is Holy damage: one damage event per cast, Holy school on every one, and the amount is the same share of the unmitigated figure on targets of 0 to 9,000 armor.
- Damage before the target's modifiers = weapon % × (the weapon's own damage + attack power / 14 × 2.4) + the rank's Holy bonus + coefficient × spell power. The 2.4 s is fixed whatever the weapon's speed: fitted per weapon it is 2.51 ± 0.16 and 2.52 ± 0.16 (2.6 s weapon), 2.06 ± 0.32 (2.4 s), 2.24 ± 0.21 (2.1 s), 2.53 ± 0.17 (2.2 s) and 2.42 ± 0.07 (1.9 s).
- Rank 6's coefficient is the in-game tooltip's 0.1875: the fit is 0.198 ± 0.006 over 67 to 147 spell power. Lower ranks fit lower (rank 3 0.09, rank 4 0.15 to 0.18, rank 5 0.21).
- At level 48 with the 1.9 s Sacrificial Sword (25–47), 575 attack power and 147 spell power the formula gives 110.3, and 49 hits in that state averaged 109.4. On 5 to 8 December (levels 44 to 47) hits ran 2 to 4 below the formula, which a rank bonus that grows with level until 47 would explain. [?]
- It crits for ×2 (13.0% of hits). It uses the melee table: 65 misses, 105 dodges, 82 parries and 78 partly blocked hits in 3,675 casts. No hit was partly resisted.
- Judgement of the Crusader adds 42.9% of its value to a Holy Strike at every rank: +54.4 at 127, +39.4 at 92, +24.9 at 58, +15.4 at 35. That is why the guides give Holy Strike a 42.9% coefficient. The other abilities gain their own coefficient times the debuff's value (at 127: Judgement of Fury +44.4, Seal of Fury +10.2, a Consecration tick +5.0, Holy Shield +8.2). Retribution Aura gains nothing.

Holy Shield and Retribution Aura damage cannot crit: 0 crits in 1,573 and 36,236 hits, where Consecration, Seal of Fury and Holy Strike crit 13% of the time and Judgement of Fury 9.6%. [L]

Wowhead's abilities guide (2026-11-21) prints the Consecration bonus for the first 4 enemies as "(9.5% of Spell Power) * 8" over 8 s. The game does not do that. In the logs, a rank 3 tick on one of the first four targets is (48 + bonus) / 8, with the tooltip's bonus of 111, 116, 121 and 137 at 67, 83, 99 and 147 spell power: 0.325 per spell power over the 8 ticks, 4.06% per tick. Ticks on later targets stay at 6 (48 / 8) at 67, 83 and 147 spell power. All of Consecration's spell power scaling is in the first-four part. [L]

The guide author also states that a Paladin cannot dodge, parry or block while casting. This is a cost of using Holy Wrath (cast time) and Hammer of Wrath while tanking. [G]

Holy Strike is a melee special attack on the main hand in the sim code. The logs agree: it misses, is dodged, parried and partly blocked (counts above). [L]

### 5.4 Mana cost against damage at level 48

Mana per cast, at the player's ranks: Seal of Fury 140 (every 30 s), Holy Strike 17, Holy Shield 150, Consecration 320, Judgement 6% of base mana, Holy Shock 275, Exorcism 235.

Base Holy damage per mana, before spell power and before the threat multiplier:

| Ability | Base damage | Mana | Damage per mana |
|---|---|---|---|
| Holy Strike R6 | about 60 plus 43% weapon damage | 17 | 3.5 or more |
| Seal of Fury R5 | 21 per swing for 30 s (about 15 swings with a 2.0 s weapon = 315) | 140 | about 2.3, plus an equal absorb |
| Holy Shield R2 | up to 4 × 90 = 360 (×1.2 threat) | 150 | up to 2.4 if all 4 charges are used |
| Consecration R3, 1 target | 136 | 320 | 0.43 |
| Consecration R3, 4 targets | 544 | 320 | 1.7 |
| Exorcism R4 (Undead/Demon) | 303 | 235 | 1.3 |
| Holy Shock R3 | 258 | 275 | 0.94 |

Holy Strike is nearly free and should be used on cooldown. Consecration on a single target costs about 8 times as much mana per point of damage as Holy Strike, so on one target it is only worth casting when mana is not the limit. On 4 targets it is competitive. Holy Shield's value depends on how many of its 4 charges get used in 10 s, which depends on how many mobs hit you and on your block chance.

---

## 6. Talents

### 6.1 Protection tree (17 talents)

| Tier | Talent | Ranks | Effect | Tag |
|---|---|---|---|---|
| 1 | Divine Intellect | 5 | +2% Intellect per rank | [B] |
| 1 | Redoubt | 5 | 10% chance on an incoming melee attack to gain +6% block per rank (30% at 5/5 by tooltip) for 10 s or 5 blocks. The player's logs show it also procs on attacks that were dodged, parried, blocked or missed, not only on damaging hits, and that the gain at 5/5 is the tooltip's 30 points of block against enemies in front of you (+29.0 ± 2.1, +29.7 ± 1.7, +29.8 ± 1.9 in three logs). Over every swing it reads about 26, because enemies behind you are never blocked (section 3.2). | [L] trigger and 30; [B] tooltip |
| 2 | Precision | 3 | +1% hit per rank, spells and attacks | [G] |
| 2 | Guardian's Favor | 2 | Blessing of Protection cooldown −1 min per rank; Blessing of Freedom +3 s per rank | [B] |
| 2 | Sacred Duty | 2 | Divine Shield, Divine Protection and Templar's Bulwark cooldowns −30/60 s; Forbearance −5/10 s | [B] |
| 3 | Templar's Bulwark | 1 | Absorb equal to 100% of max health for 8 s. 5 min cooldown. Applies Forbearance for 1 min. | [B] |
| 3 | Improved Hammer of Justice | 3 | −5 s cooldown per rank | [B] |
| 3 | Shield Specialization | 2 | Block value +15/30%. A block has a 50/100% chance to restore 4% of maximum mana, at most once every 3 s. | [B] |
| 3 | Toughness | 5 | +2% armor from items per rank | [B] |
| 4 | Swift Judgement | 1 | Unleashes the active Seal without consuming it. Separate cooldown from Judgement (1 min). | [B] |
| 4 | Improved Righteous Fury | 3 | −4/8/12% damage taken while Righteous Fury is active | [B] hotfix 2026-12-07 |
| 4 | Anticipation | 5 | +4 defense per rank | [B] |
| 5 | Stoicism | 2 | −10/20% stun and charm duration | [B] |
| 5 | Holy Shield | 1 | Available at level 30. See 5.1. | [B] |
| 5 | Reckoning | 5 | 8% per rank chance after a block, and 20% per rank after taking a non-periodic crit, to store an extra attack (up to 4). From blocks at most once every 1.5 s. The next swing uses all stored attacks, and each one triggers the Seal. | [B] limits; [G] chances |
| 6 | Iron Creed | 3 | Holy Strike threat +10/20/30%. While Righteous Fury is active, Holy Strike also reduces damage taken for 6 s. At rank 1 it is 2%: the rank's own tooltip says so, all 58 whole swings of 60 or more taken under the aura on 2026-12-09 are within rounding of the armor formula × 0.88 × 0.98 (none fits 10% or 15%), and spells taken under it land 1.5% lower. The max-rank tooltip shows 15%; other sites say 6%, which is 2% per rank. Ranks 2 and 3 are not measured. | [B] threat; [L] rank 1; [?] ranks 2 and 3 |
| 7 | Shieldsworn | 1 | Holy Strike cooldown −4 s (to 6 s). Holy Strike strikes with your shield: it triggers active Holy Shield and Shield Specialization without consuming charges or their cooldowns, and lets you block spells for 6 s. | [B] |

Improved Seal of Fury and One-Handed Weapon Specialization were removed before launch. Older calculators still show them.

Consequences:

- With Shieldsworn, each Holy Strike during Holy Shield deals a Holy Shield hit (90 at rank 2) and returns 4% mana. Cast Holy Shield first, then fit two Holy Strikes into each 10 s Holy Shield window.
- With Shieldsworn, Iron Creed's 6 s buff can stay up all the time.
- Shieldsworn matters most against casters, where normal blocks do not happen.

### 6.2 Useful talents in other trees [B]

| Talent | Effect at max rank |
|---|---|
| Benediction (Ret, 5) | −10% mana cost on all instant spells and abilities |
| Sanctified Judgement (Ret, 3) | Judgement returns 60% of the judged Seal's mana cost. With Seal of Fury rank 5 that is 84 mana every Judgement. |
| Conviction (Ret) | +5% crit with all spells and attacks |
| Improved Judgement (Ret, 2) | −1 s Judgement cooldown per rank |
| Holy Conduit (2) | −40% mana cost on Consecration, Holy Wrath, Exorcism and Hammer of Wrath. Consecration rank 3 would cost 192. |
| Sacred Arbiter (Ret, 1) | Holy Strike damage +20%; it refreshes Judgement effects on the target |
| Pursuit of Justice (Ret, 2) | Movement speed |
| Deflection (Ret, 5) | +1% parry per rank |
| Vindication (Ret) | Melee hits can reduce the target's attack power for 30 s |
| Improved Holy Strike (Holy, 2) | −1 s Holy Strike cooldown per rank |
| Divine Strength | +2% Strength per rank |

### 6.3 Builds [G]

| Build | Split | Notes |
|---|---|---|
| Standard (raid) | 0/35/16 | All defensive talents and 5/5 Anticipation |
| Dungeon | 0/32/19 | Drops Anticipation for Vindication and Guardian's Favor. Defense loses value against non-boss mobs. Only slightly better than Standard in dungeons. |
| Shockprot | 23/28/0 | Single-target threat with Holy Shock. Less defensive, tighter on mana. |
| Retprot | 0/21/30 | AoE damage with Champion of the Light |

Wowhead's leveling order (0/32/19): Benediction 10–14, Sanctified Judgement 15–17, Conviction 18–19, Pursuit of Justice 20–21, Redoubt 22–26, Precision 27–29, Guardian's Favor 30–31, Templar's Bulwark 32, Shield Specialization 33–34, Toughness 35–36, Swift Judgement 37, Improved Righteous Fury 38–40, Toughness 41, Holy Shield 42, Reckoning 43–47, Iron Creed 48–50, Sacred Duty 51, Shieldsworn 52, then Improved Judgement, Vindication, Sacred Arbiter.

Under both published leveling orders, a level 48 character does not have Shieldsworn yet. The model should read the player's actual talents from the addon export and can compare them with a build that reaches Shieldsworn earlier.

---

## 7. Rotation and mana

### 7.1 Published priority lists [G]

Wowhead, single target: keep Seal of Fury up > Judgement (off the global cooldown) > Consecration if mana allows > Holy Shock if talented > Holy Shield > Holy Strike > Exorcism on Undead or Demons > Hammer of Wrath when tanking 0 to 1 targets > Holy Wrath on Undead or Demons when not actively tanking.

Wowhead, AoE: Seal of Fury > Judgement > Consecration if mana allows > Holy Wrath > Holy Shield > Holy Shock > Holy Strike > Exorcism > Hammer of Wrath.

Method, single target: Holy Shield on cooldown > Seal of Fury > Holy Shock > Judgement > Holy Strike > Consecration. AoE: Consecration first.

The two guides disagree on where Consecration belongs on a single target. That is expected: the right order depends on mana, target count and how often you are being hit, which is what the model computes per situation.

Other points:

- About 30% of single-target damage comes from auto-attacks with Seal of Fury.
- Consecration deals its main damage to the first 4 enemies only. With more than 4, use Judgement and Holy Strike on the others.
- Judgement and Swift Judgement are off the global cooldown and can be used in the same moment as another spell.
- On a target that will live more than 20 to 30 s, the first Judgement can apply Judgement of the Crusader or Wisdom, then switch to Seal of Fury.
- Holy Wrath has a 2 s cast, during which you cannot dodge or parry.
- Reckoning charges can be stored before a pull by stopping auto-attack.

### 7.2 Mana sources

| Source | Return | Tag |
|---|---|---|
| Sanctified Judgement 3/3 | 60% of the Seal's cost per Judgement: 84 mana with Seal of Fury rank 5, every 10 s | [B] |
| Shield Specialization 2/2 | 4% of maximum mana per block, at most once per 3 s. With 3,000 mana: 120 per block, up to 200 per 5 s. | [B] |
| Seal of Wisdom rank 2 | Chance on hit to restore 71 mana. Judgement of Wisdom: attackers have a chance to restore 46. | [B] |
| Blessing of Wisdom rank 4 | 30 mana per 5 s | [B] |
| Spirit | Section 2.3, subject to the five-second rule | [B] |
| Benediction | −10% on every instant | [B] |
| Holy Conduit | −40% on Consecration | [B] |

Sanctified Judgement gives more on a single target. Shield Specialization gives more on several targets, especially with Holy Shield. [G]

### 7.3 Cooldowns

| Ability | Cooldown | Notes |
|---|---|---|
| Templar's Bulwark | 5 min (4 with Sacred Duty) | Absorb of 100% max health for 8 s. Forbearance. |
| Divine Shield | 5 min | 10 s at rank 1, 12 s at rank 2 (level 50). −50% damage dealt. Clears debuffs. Forbearance. |
| Divine Protection | 5 min | 8 s. Cannot attack. Forbearance. |
| Blessing of Protection | 5 min | 10 s physical immunity on a party member. Forbearance. |
| Lay on Hands | 20 min | Heals for your max health, drains your mana, does not stop mana regeneration. |
| Hammer of Justice | 1 min | 5 s stun at rank 3 |
| Swift Judgement | 1 min | Extra Judgement |

Forbearance lasts 1 min (50 s with Sacred Duty), so at most one of those four per minute.

---

## 8. Gear

Item IDs are in brackets for GetItemInfo. BoE = binds on equip. BoP = binds on pickup. SP = spell damage and healing. Stats are current Wowhead tooltips. [B]

### 8.1 Rules for scoring

- Spell power is threat. Tank gear in Forever carries it on purpose.
- "+X healing" items give X/3 spell damage.
- Weapon speed: Seal of Fury deals a fixed amount per swing, so faster weapons trigger it more often, and its absorb scales the same way. Holy Strike counts attack power at a fixed 2.4 s swing, so a weapon changes it only through its own damage range, not its speed. [L]
- Weapon damage feeds white swings at 1.8 threat per point, reduced by mob armor. The weapon part of Holy Strike is Holy damage: 3.42 threat per point (more with Iron Creed) and no armor. [L] Spell power feeds Holy damage at 3.42.
- Block value is worth more in dungeons than in raids.
- Mob armor only reduces the physical part of your damage. A bug report (unconfirmed by Blizzard) says armor-reduction debuffs barely work on dungeon mobs.
- Procs need expected values. Example: a 15% chance when struck with a 1 min cooldown and a 10 s effect is active about 16% of the time under steady attacks.
- Biome-dependent items need the dungeon's biome (section 9.4).
- Read stats from in-game tooltips, not from websites.

### 8.2 Usable at level 48 now

| Item [ID] | Requires | Effect |
|---|---|---|
| Elixir of Holy Power [21546] | Level 40 | +40 Holy spell damage for 30 min |
| Greater Arcane Elixir [13454] | Level 47 | +35 spell damage for 1 hour. It is a different elixir type from Holy Power, so both can be active. [G] |
| Mystic Thick Armor Kit [252462] | Level 40 | Permanent +5 SP and +32 armor on chest, legs, hands or feet. Four kits: +20 SP, +128 armor. |
| Baked Salmon [13935] / Lobster Stew [13933] | Level 45 | Well Fed: +28 spell damage for 15 min, +5% experience from kills |
| Savory Turtle Stew [250068] | Level 45 | Well Fed: +20 Stamina for 15 min, +5% experience from kills |
| Shadow Oil [3824] / Frost Oil [3829] | Level 24 / 30 | 15% chance on hit to cast Shadowbolt / 10% to cast Frostbolt. Not Holy damage, so 1.8 threat per point. |
| Uther's Strength [11302] | Level 47, BoE | +18 healing / +6 damage. 2% chance when struck in melee to gain a shield absorbing 216 for 15 s. Chance doubled in Wasteland and Haunted areas. |
| Enriched Seal [271903] | Level 48, Theramore Expeditionary Force friendly | +10 Stamina, 5 mana per 5 s, 10 more in Forest and Grassland areas |
| Flurry Axe [871] | Level 42, BoE | One-hand axe, 37–69, speed 1.50, 35.3 DPS. Chance on hit: 1 extra attack. |
| Arbiter's Blade [11784] | Level 48, BoP | See 8.3. |

With elixirs, food and four armor kits, about +123 spell power is available at level 48 before any gear (40 + 35 + 28 + 20).

**Flurry Axe against Arbiter's Blade.** A rough count per 10 s on one target, base values, Seal of Fury rank 5, one Holy Strike and one Judgement:

- Flurry Axe: 6.7 swings × 21 = 140 Holy, plus about 353 white damage.
- Arbiter's Blade: 4.2 swings × 27 = 113 Holy, plus 26 on Holy Strike and 26 on Judgement from its 60 spell power, plus about 233 white damage.

Threat: Flurry Axe about 140 × 3.42 + 353 × 1.8 = 1,114, before its extra attacks. Arbiter's Blade about 165 × 3.42 + 233 × 1.8 = 984. The Axe is ahead on one target mostly through weapon damage. The gap narrows or reverses on several targets, where Consecration and Holy Shield use the spell power. This count ignores hit, crit, mob armor and the Axe's proc rate. [?] The model should decide it with the player's real numbers.

### 8.3 Tank items for levels 45 to 52

| Item [ID] | Slot | Req. level | Stats | Source (drop chance) |
|---|---|---|---|---|
| **Arbiter's Blade** [11784] | Main-hand sword | 48 | 39–73 damage, speed 2.40, 23.3 DPS, +8 Stamina, +5 Intellect, +0.7% hit, **+60 spell damage and healing** | Warder Stilgiss, BRD (24%) |
| Warder's Wristguards [250583] | Plate wrist | 45 | 231 armor, +11 Stamina, +8 Defense, +7 spell power | Blacksmithing 250, binds on pickup |
| Warder's Sabatons [250563] | Plate feet | 47 | 376 armor, +13 Stamina, +9 Defense, +14 spell power | Blacksmithing 260, binds on pickup |
| Warder's Gloves [250553] | Plate hands | 50 | 361 armor, +16 Stamina, +11 Defense, +11 spell power | Blacksmithing 255, binds on pickup |
| Warder's Waistguard [250573] | Plate waist | 50 | 324 armor, +14 Stamina, +10 Defense, +15 spell power | Blacksmithing 270, binds on pickup |
| Iron-Wrought Cuffs [287023] | Plate wrist | 48 | 244 armor, +8 Stamina, +7 Spirit, +8 Defense | Alcaz Prison trash, binds on equip |
| Mark of Captivity [287024] | Neck | 47 | +11 Stamina, +5 Defense, +15 attack power | Alcaz Prison trash, binds on equip |
| Fingerbreaker Stamp [276743] | Trinket | 48 | +6 Defense, +38 Strength while you have a Bleed on you | The Questioner, Alcaz Prison (36%) |
| Girdle of Extracted Answers [276742] | Plate waist | 48 | 313 armor, +12 Strength, +15 Stamina, 20–30 Physical damage on each block | The Questioner (30%) |
| Grips of Control [276733] | Plate hands | 47 | 342 armor, +12 Stamina, +12 Intellect, 5 MP5 | Overseer Wrex (31%) |
| Wrex's Pinky Ring [276734] | Ring | 47 | +11 Agility, +9 Stamina, 9 HP5 | Overseer Wrex (32%) |
| Cloak of the Tidemistress [276737] | Back | 47 | 37 armor, +13 Stamina, +60 armor, +0.5% hit | Tidemistress Ca'zass (33%) |
| Sentimental Locket [276740] | Neck | 49 | +7 Strength, +9 Shadow Resistance, +1% hit | Katerina the Cleaner (33%) |
| Zarla's Snack Pouch [276744] | Trinket | 50 | +13 Nature Resistance, +11 spell power, summons a whelp (15 min cooldown) | Blazeroar (33%) |
| Nightfall Drape [12465] | Back | 48 | 38 armor, +14 Stamina, +9 spell power | Sunken Temple dragons |
| Spritecaster Cape [11623] | Back | 47 | 37 armor, +5 Stamina, +6 Intellect, +6 Spirit, +14 spell power | Houndmaster Grebmar, BRD (25%) |
| Cyclopean Band [11824] | Ring | 49 | +4 Strength, +8 Stamina, +7 Intellect, +4 Spirit, +9 spell power | Ok'thor the Breaker, BRD arena (26%) |
| Darkmoon Ring [19302] | Ring | 50 | +14 Stamina, 14 HP5 | Darkmoon Faire vendor |
| Foreman's Head Protector [22223] | Plate head | 50 | 469 armor, +15 Strength, +14 Stamina, +11 Intellect, +14 spell power | Fineous Darkvire, BRD (21%) |
| Golem Skull Helm [11746] | Plate head | 51 | 477 armor, +18 Strength, +18 Stamina, +8 Defense | Magmus, BRD (19%) |
| Crest of Supremacy [10835] | Shield | 51 | 1930 armor, 35 block, +6 Strength, +6 Agility, +7 Stamina, +7 Intellect, +5 Defense | Shade of Eranikus, Sunken Temple (24%) |
| Fatebound Buckler [279831] | Shield | 48 (quest) | 1898 armor, 34 block, +8 Strength, +5 Agility, +9 Stamina, +12 block value | Horde quest, Alcaz Prison |
| Theramore Defender's Gauntlets [279825] | Plate hands | 48 (quest) | 328 armor, +6 Strength, +9 Stamina, +8 Intellect, +0.5% crit | Alliance quest, Alcaz Prison |
| Hurley's Tankard [18044] | Main-hand mace | 52 | 71–132 damage, speed 2.70, 37.6 DPS, +5 Agility, +12 Stamina, +3 Spirit | Hurley Blackbreath, BRD (21%) |
| Phase Blade [13182] | One-hand sword | 52 | 55–103 damage, speed 2.10, 37.6 DPS, +7 Strength, +12 Stamina | Burning Felguard, Blackrock Spire (36%) |
| Guardian Talisman [1490] | Trinket | none | +9 Stamina, stealth-detection use effect | Quest |
| Dragonscale Breastplate [8367] | Mail chest | 46 | 306 armor, +10 Stamina, +13 all resistances, use: absorb 600 magic damage (5 min cooldown) | Leatherworking, binds on equip |
| Savage Gladiator Helm [11729] / Leggings [11728] | Mail | 52 | Helm: 275 armor, +8 Str, +12 Agi, +26 Stamina. Legs: 296 armor, +12 Str, +18 Agi, +19 Stamina, 6 HP5. | BRD arena (25%) |

The Warder's pieces are bind-on-pickup Blacksmithing crafts, so they only count if the player is a blacksmith. Item level is required level + 5 for blue dungeon items.

### 8.4 Weapons, shields and trinkets for levels 52 to 60

| Item [ID] | Slot | Req. | Stats | Source |
|---|---|---|---|---|
| Sageblade [22383] | Main-hand sword | 59 | 39–73, speed 1.80, 31.1 DPS, +14 Stamina, +6 Intellect, +1% hit, **+94 SP** | Blacksmithing, BoE |
| Hand of Edward the Odd [2243] | One-hand mace | 57 | 33–62, speed 1.60, 29.7 DPS, +13 Intellect, +10 Spirit, **+90 SP**, proc: next spell instant | World drop, BoE |
| Ironfoe [11684] | Main-hand mace | 55 | 73–136, speed 2.40, 43.5 DPS, 6% chance for 2 extra attacks | Emperor Thaurissan, BRD (1.07%) |
| Hammer of the Vesper [18683] | One-hand mace | 56 | 70–131, speed 2.50, 40.2 DPS, +8 Strength, +12 Stamina | Scholomance |
| Scaleguard Scimitar [280022] | One-hand sword | 58 | 63–119, speed 2.20, 41.4 DPS, +8 Stamina, +12 block value, +14 AP | Direhorn Matriarch, Shaper's Terrace (31%) |
| Greenhammer [279261] | One-hand mace | 60 | 76–142, speed 2.30, 47.4 DPS, +8 Agility, +12 Stamina, +1% hit | Blacksmithing, BoE |
| Draconian Deflector [12602] | Shield | 58 | 2,153 armor, 40 block, +7 Stamina, +8 Fire Resistance, +10 Defense | General Drakkisath, UBRS (22.5%) |
| Evergreen Shield [279262] | Shield | 60 | 2,468 armor, 44 block, +16 Stamina, +1% crit, +23 healing / +8 damage | Blacksmithing, BoE |
| Milli's Shield [18535] | Shield | quest | 2,026 armor, 37 block, +7 Stamina, +90 armor, 15 HP5, +15 healing / +5 damage | Quest, Moonglade |
| Force of Will [11810] | Trinket | 55 | +4 Defense. When struck: chance to reduce all damage taken by 51 for 10 s (30 s cooldown) | General Angerforge, BRD (15%) |
| Briarwood Reed [12930] | Trinket | 55 | +15 SP, doubled in Marsh and Swamp areas | Jed Runewatcher, UBRS (34%) |
| Mark of Resolution [17759] | Trinket | quest | −1% chance to be hit by Stun and Fear. Use: absorbs 546–1,014 Physical damage for 10 s (5 min cooldown) | Quest, Western Plaguelands |
| The Lion Horn of Stormwind [14557] | Trinket | 58 | +8 Defense. When struck: 5% chance for +725 armor to the party for 30 s, doubled in Strongholds and Cities | World drop, BoE |
| Defender's Grip Stabilizer [272440] | Trinket | 60 | +13 Defense. Use: +8% block for 15 s, doubled in Strongholds and Cities (6 min cooldown) | 125 Tarnished Undermine Real |

### 8.5 Armor, jewelry and sets for levels 50 to 60

| Item [ID] | Slot | Req. | Stats | Source |
|---|---|---|---|---|
| **Stockade Pauldrons** [14552] | Plate shoulder | 50 | 472 armor, +20 Stamina, +10 Defense, +12 SP | World drop, BoE |
| Naglering [11669] | Ring | 54 | +10 Stamina, +60 armor, +5 Defense, 3 Arcane damage to attackers | Golem Lord Argelmach, BRD |
| Chains of the Lich [23125] | Neck | 55 | +22 SP | Balzaphon (Wowhead lists this source, not Balnazzar) (28%) |
| Stalwart Helm [250599] | Plate head | 56 | 565 armor, +12 Strength, +2% hit, +38 SP | Blacksmithing, BoE |
| Enriched Thorium Helm [250597] | Plate head | 58 | 534 armor, +21 Stamina, +8 Defense, +23 SP | Blacksmithing, BoP |
| Redoubt Cloak [18495] | Back | 58 | 45 armor, +15 Stamina, +7 Defense | Dire Maul tribute |
| Regal Direhorn Drape [280045] | Back | 58 | 45 armor, +11 Stamina, +12 SP, +18 AP | Shaper's Terrace (32%) |
| Arcanoweave Cloak [272411] | Back | 60 | 46 armor, +8 Intellect, +1% hit, +16 SP | 75 Tarnished Undermine Real |
| Ring of Awareness [272409] | Ring | 60 | +8 Strength, +10 Stamina, +9 Defense | 75 Tarnished Undermine Real |
| Horn of Ve'han [275736] | Neck | quest | +10 Stamina, +5 Defense, +1.3% hit | Quest "Work Well Done" |
| Libram of Fervor [23203] | Libram | 60 | Seal of the Crusader +48 AP, Judgement of the Crusader +33 Holy damage taken | World drop, BoE |

**Deathbone Guardian** (Scholomance, requires 56, all BoP plate with Stamina, Intellect and heavy Defense):
Chestplate [14624] 637 armor, +16 Sta, +11 Int, +17 Defense. Legguards [14623] 557 armor, +20 Sta, +14 Int, +13 Defense. Gauntlets [14622] 398 armor, +14 Sta, +11 Int, +10 Defense. Sabatons [14621] 438 armor, +11 Sta, +14 Int, +10 Defense. Girdle [14620] 358 armor, +15 Sta, +11 Int, +9 Defense.
Set bonuses: (2) +3 Defense. (3) 15% chance when struck to gain +70 SP for 10 s, 1 min cooldown. (4) +5 all resistances. (5) −2% chance for your attacks to be dodged or parried. The five pieces alone give 59 Defense plus 3 from the set.

**Soulforge Armor** (Paladin dungeon set 0.5, quest chain, all BoP plate):
Faceguard [226989] 556 armor, +33 Sta, +18 Int, +4 Def, +13 SP. Pauldrons [226987] 507 armor, +18 Sta, +12 Int, +5 Def, +1% block, +9 SP. Chestguards [226992] 684 armor, +29 Sta, +18 Int, +5 Def, −1.2% dodged or parried, +14 SP. Wristguards [226985] 296 armor, +16 Sta, +8 Int, +3 Def, +6 SP. Handguards [226990] 393 armor, +15 Sta, +11 Int, +5 Def, +0.8% parry, +12 SP. Waistguard [226986] 380 armor, +18 Sta, +13 Int, +3 Def, +12 SP. Legguards [226988] 601 armor, +24 Sta, +16 Int, +9 Def, +14 block value, +16 SP. Sabatons [226991] 470 armor, +26 Sta, +12 Int, +3 Def, +8 SP.
Set bonuses: (2) +8 all resistances. (3) 8 MP5. (4) chance on melee auto-attack and spell cast to gain +65 SP for 10 s. (5) 7% chance when hit by a harmful spell to silence the caster for 3 s (1 min cooldown). (6) +23 SP.

Elixir of the Phalanx [250329]: requires level 55, +400 max health and +500 armor for 30 min.

### 8.6 Upgrade order by level (names and sources)

From wowhandbook.com's per-level list. [G] Use the tables above for stats.

| Level | Slot | Item | Source |
|---|---|---|---|
| 45 | Wrist | Warder's Wristguards | Blacksmithing 250 (crafter only) |
| 46 | Chest | Dragonscale Breastplate | Leatherworking 250 |
| 47 | Back | Spritecaster Cape | Houndmaster Grebmar, BRD |
| 47 | Feet | Warder's Sabatons | Blacksmithing 260 (crafter only) |
| 47 | Trinket | Guardian Talisman | Quest, Into the Temple of Atal'Hakkar |
| 48 | Weapon | Arbiter's Blade | Warder Stilgiss, BRD |
| 48 | Back | Nightfall Drape | Dreamscythe, Sunken Temple |
| 48 | Legs | Supple Scorpid Leggings | Leatherworking 260 |
| 48 | Ring | Wrex's Pinky Ring | Overseer Wrex, Alcaz Prison |
| 48 | Trinket | Fingerbreaker Stamp | The Questioner, Alcaz Prison |
| 49 | Ring | Cyclopean Band | Ring of Law, BRD |
| 50 | Head | Foreman's Head Protector | Fineous Darkvire, BRD |
| 50 | Hands / Waist | Warder's Gloves / Warder's Waistguard | Blacksmithing 255 / 270 (crafter only) |
| 50 | Ring | Darkmoon Ring | Vendor, Darkmoon Faire |
| 50 | Trinket | Zarla's Snack Pouch | Blazeroar, Alcaz Prison |
| 51 | Off hand | Crest of Supremacy | Shade of Eranikus, Sunken Temple |
| 51 | Head | Golem Skull Helm | Magmus, BRD |
| 52 | Weapon | Hurley's Tankard | Guzzler, BRD |
| 52 | Head / Legs | Savage Gladiator Helm / Leggings | Ring of Law, BRD |
| 52 | Trinket | Arena Grand Master | Quest, Stranglethorn Vale |
| 53 | Weapon | Phase Blade | Burning Felguard, Blackrock Spire |
| 55 | Weapon | Ironfoe | Emperor Dagran Thaurissan, BRD |
| 55 | Neck | Chains of the Lich | Balnazzar, Stratholme |
| 55 | Rings | Ring of Demonic Potency / Ezra's Seal of Authenticity | Alzzin (Dire Maul) / Ezra Grimm (Stratholme) |
| 56 | Head / Legs | Stalwart Helm / Champion's Legplates | Blacksmithing 320 |
| 56 | Trinket | Briarwood Reed | Jed Runewatcher, Blackrock Spire |
| 57 | Weapon | Hammer of the Vesper | Instructor Malicia, Scholomance |
| 57 | Off hand | Milli's Shield | Quest, Shards of the Felvine |
| 57 | Chest | Breastplate of the Chromatic Flight | Quest, Western Plaguelands |
| 57 | Trinket | Mark of Resolution | Quest, Alas Andorhal |
| 58 | Weapon / Back | Scaleguard Scimitar / Regal Direhorn Drape | Direhorn Matriarch, Shaper's Terrace |

Level 60 best-in-slot notes from Wowhead: weapons Sageblade, Hand of Edward the Odd, Flurry Axe. Shields The Immovable Object (Stormpike exalted), Draconian Deflector, Blackskull Shield. Trinkets The Lion Horn of Stormwind and Defender's Grip Stabilizer (defensive), Adaptive Combat Assistant (offensive). Several items cost Tarnished Undermine Real, a currency.

---

## 9. Dungeons

### 9.1 Level ranges, enemy types

Ranges are community guidance. Mob levels marked [C] are classic values and unverified for Forever. Wowhead does not list mob levels for the new dungeons, so those must come from logs. Creature type matters because Exorcism and Holy Wrath only hit Undead and Demons.

| Dungeon | Guide range | Approx. mob levels [C] | Main enemy types | Notes |
|---|---|---|---|---|
| Krol'dok Stronghold (new) | 40–45 | not published | Ogres | Riverglades. 5 bosses. |
| Uldaman | 41–51 | 40–47 | Troggs, dwarves, earth constructs | |
| Zul'Farrak | 44–54 | bosses 45–48 [G] | Trolls, some undead | See 9.3. |
| Maraudon | 45–52 (Wowhead) | bosses 48–51 [G] | Elementals, plants, satyrs (demon type) on the purple side | See 9.3. |
| **Alcaz Prison (new)** | **48–53** | not published | Defias humans, naga | Dustwallow Marsh. 5 bosses. See 9.2. |
| Sunken Temple | 50–60 | 47–55 | Trolls, dragonkin, undead | |
| Blackrock Depths | 52–60 | 48–59 | Dark Iron dwarves, fire elementals | Long dungeon, many packs. |
| Dire Maul East | 54–60 | 54–60 | Satyrs and demons | |
| Lower Blackrock Spire | 55–60 | 55–60 (some 62) | Orcs, ogres, spiders | |
| Blackmaw Hold (new) | 55–60 | not published | Furbolgs, corrupted wildlife | Azshara. 7 bosses, several routes. |
| Dire Maul West and North | 56–60 | 56–61 | Highborne, ogres, demons | |
| Scholomance | 58–60 | 58–62 | Undead | Strong for Exorcism and Holy Wrath. |
| The Shaper's Terrace (new) | 58–60 | not published | Titan constructs, Un'Goro wildlife | 11 bosses. |
| Stratholme Live and Undead | 58–60 | 58–62 | Scarlet humans / undead | The Undead side favours Exorcism and Holy Wrath. |
| Upper Blackrock Spire | 59–60 | 58–62 | Orcs, dragonkin | 10-player. Health and damage raised 2026-11-17. |

### 9.2 Alcaz Prison (levels 48 to 53)

All trash and four of the five bosses are Humanoid. There are three elemental Servitor mobs, and Blazeroar is Dragonkin. Nothing is Undead or Demon, so Exorcism and Holy Wrath cannot be used. Boss items drop at about 30 to 36%.

Trash:

| Mob | Abilities | Tank note |
|---|---|---|
| Strashaz Enchantress | Polymorph on random players, Frostbolt Volley (party-wide frost) | Interrupt or dispel. |
| Strashaz Soldier | Berserker Charge on anyone 8 yards or more away | Keep the party stacked on the mob. |
| Alcaz Chaplain | Heals itself and allies | Kill first or crowd-control. |
| Alcaz Jailer | Cleave | Face away from the party. |
| Defias Truthfinder | Shadow Word: Pain, Mind Flay (shadow) | Cleanse removes both. |
| Renegade Conjurer | Arcane Missiles, Fireball, Frostbolt; comes with an Arcane Servitor | Pull with line of sight. Packs can have 4 to 5 mobs. |

Bosses:

- **Overseer Wrex:** Mortal Strike is a strong instant hit on the tank and reduces healing by 50% for 5 s. Battle Shout buffs him and nearby allies. Pulling him before clearing the three cell rooms brings all their mobs.
- **The Questioner:** Rend (bleed) and Drain Life. Drain Life can be dispelled by a Paladin. Kill this boss last, after the rest of the dungeon. Rend is the Bleed that turns on Fingerbreaker Stamp's +38 Strength.
- **Katerina the Cleaner:** Deadly Poison goes on the main threat target and should be cleansed quickly. Grievous Garrote hits a random player and keeps draining them until healed above 90%.
- **Zarla Ober / Blazeroar:** the hardest fight for the tank. Phase 2 has Flame Breath (very high fire damage on the tank), Thrash (several auto-attacks at once), constant Searing Scales fire damage, and an AoE Fear on everyone except the tank. Save a defensive cooldown (Templar's Bulwark) and a healing potion for phase 2.

Damage profile for scoring Alcaz Prison gear: a large share of incoming damage is magic (frost, fire, arcane, shadow), which armor and block do not reduce. Stamina, Fire Resistance Aura on the last boss, and Cleanse matter more here than in a melee-heavy dungeon. Physical damage comes from Jailers, Soldiers, Wrex, Katerina and Blazeroar's Thrash.

### 9.3 Maraudon, Blackrock Depths, Sunken Temple and Zul'Farrak

Maraudon [G] (Wowhead dungeon guide, 2026-11-18). Biome: Marsh and Swamp. Recommended level 45 to 52.

| Boss | Level | Abilities | Notes for the tank |
|---|---|---|---|
| Lord Vyletongue (purple side) | 49 | Auto Shot, Multi-Shot, Smoke Bomb, Blink | Ranged physical. Stack the party on him so he cannot shoot. Two stealthed Putridus Shadowstalker guards. Satyrs are Demons, so Exorcism and Holy Wrath work on this side. |
| Noxxion (orange side) | 48 | Toxic Volley (party-wide nature), Uppercut (knockback) | Splits into small copies, then reforms. Consecration is useful on the copies. |
| Razorlash | 48 | Cleave, Puncture (10 s bleed) | Optional. Face away from the party. |
| Meshlok the Harvester (rare) | 48 | War Stomp, Earth Shock, Strike | |
| Celebras the Cursed | 49 | Wrath (interruptible), Entangling Roots, Twisted Tranquility, summons non-elite treants | |
| Landslide | 50 | Trample, Knock Away, summons Theradrim Shardlings | Tank with your back to a wall. |
| Princess Theradras | 51 | Dust Field (knockback and damage), Repulsive Gaze (party fear), Boulder | Hardest fight. Paladins have no fear protection. |
| Rotgrip | 50 | Puncture (bleed), Fatal Bite | High physical damage on the tank. |
| Tinkerer Gizlock | 50 | Goblin Dragon Gun (frontal fire), Shoot, Bomb | Face away; party stacks in melee. |

Trash: Deeprot Stomper (War Stomp), Deeprot Tangler (Entangling Roots), stealthed Putridus Shadowstalker patrols, Thessala Hydra (knockback), Subterranean Diemetradon (linked groups, AoE silence), Theradrim Guardian (splits into Shardlings), Primordial Behemoth (hard-hitting giants, later in pairs), non-elite Poison Sprites and Vile Larva in packs.

Damage profile: mostly physical (behemoths, Rotgrip, Razorlash, Landslide), with nature damage from Noxxion and Celebras. Armor and block are worth more here than in Alcaz Prison. The bleeds from Razorlash and Rotgrip turn on Fingerbreaker Stamp's Strength bonus.

Quest reward: Mark of the Chosen [17774], trinket, item level 48, from The Pariah's Instructions. 2% chance when struck to gain +21 all stats for 1 min, 2 min cooldown. Wowhead lists it as a pre-raid option for Paladin tanks. Against several mobs the proc should be up for close to half the fight.

Blackrock Depths boss levels [G]:

| Boss | Level | Tank notes |
|---|---|---|
| Lord Roccor | 51 | High armor. |
| High Interrogator Gerstahn | 52 | Mana Burn (interrupt), Psychic Scream. |
| Houndmaster Grebmar | 52 | Two hound packs. |
| Pyromancer Loregrain | 52 | Fire damage, totem. |
| Ring of Law champions | 53–56 | Two beast waves, then one random champion. |
| Ribbly Screwspigot | 53 | |
| Fineous Darkvire | 54 | Heals himself (interrupt). |
| Bael'Gar | 54 | Fire, spawns adds. |
| Lord Incendius | 55 | Knockback (Mighty Blow), fire, curse. |
| Hurley Blackbreath, Phalanx, Plugger Spazzring | 55 | |
| Warder Stilgiss | 56 | Frost caster, with Verek. |
| General Angerforge | 57 | Adds at low health. |
| Golem Lord Argelmach | 57 | Golem adds, Chain Lightning. |
| Ambassador Flamelash | 57 | Stream of fire spirit adds. |
| Magmus | 57 | Fire. |
| Princess Moira Bronzebeard | 58 | Healer. |
| Emperor Dagran Thaurissan | 59 | Avatar of Flame. |

At level 48 to 52, anything level 51 or higher in Blackrock Depths is 3 or more levels above you and can land crushing blows. Many bosses deal fire damage.

Blackrock Depths abilities named in Wowhead's Forever guide (2026-11-18) [G]: Gerstahn also casts Shadow Word: Pain and Shadow Shield. Lord Roccor: Earth Shock, Flame Shock. Grebmar: Bloodlust, Demoralizing Shout, Pummel. Fineous Darkvire: Holy Light (interrupt), Holy Strike, Kick, Seal of Reckoning, and hits hard. Loregrain: Scorching Totem, Molten Blast, Flame Shock, Fire Ward. Bael'Gar: Magma Splash (face away) and spawns adds. Lord Incendius: Curse of the Elemental Lord, Fiery Burst, Fire Storm, Mighty Blow. Warder Stilgiss: Frostbolt, Frost Nova. General Angerforge: Sunder Armor. Argelmach: Chain Lightning, Lightning Shield, Shock. Phalanx: Thunderclap, Mighty Blow, Fireball Volley. Magmus: Fiery Burst, War Stomp. Thaurissan: Hand of Thaurissan, Avatar of Flame. Moira: heals, Mind Blast, Shadow Word: Pain, Smite.

Ring of the Law random champions: Gorosh the Dervish (Whirlwind, Mortal Strike, Bloodlust), Grizzle (Ground Tremor, Enrage), Eviscerator (Shadow Bolt Volley, Vicious Rend, Anti-Magic Shield), Ok'thor the Breaker (Polymorph, Arcane Explosion, Arcane Bolt, Slow), Anub'shiah (Shadow Bolt, Curse of Tongues, Curse of Weakness, Enveloping Web), Hedrum the Creeper (Baneful Poison, Paralyzing Poison, Web Explosion). Cleanse removes the poisons, Polymorph and the magic debuffs; it does not remove curses.

Blackrock Depths damage profile: mixed. Fire damage is frequent (Loregrain, Bael'Gar, Incendius, Flamelash, Magmus, Thaurissan, fire elementals), so Fire Resistance Aura has value and armor is worth less on those fights. Dwarf trash and Darkvire, Angerforge and the arena melee champions are physical. Rings from the Moira quests: Thrall's Resolve [12544] (+6 Str, +7 Sta, +150 armor, Horde) and Magni's Will [12548] (+7 Str, +8 Sta, 1% crit, Alliance).

Sunken Temple (Temple of Atal'Hakkar) [G], Wowhead guide. Recommended level 50 to 60 by community guides; quest "at level" is 51.

| Boss | Level | Abilities | Notes for the tank |
|---|---|---|---|
| Atal'alarion | 50 | Sweeping Slam, AoE knock-up | High health, hits hard, clears threat. Tank near a wall. |
| Six Atal'ai Defenders | 50–52 | Loro: Shield Spike. Gasher: dual wield. Mijan: healing ward. Zolo: Chain Lightning, skeleton totem. Zul'Lor: Frailty. Hukku: Shadow Bolt, summons demons | Each on its own balcony. Hukku's summons are Demons. |
| Jammal'an the Prophet | 54 | Hex of Jammal'an (turns a player hostile), Healing Wave, Flamestrike | |
| Ogom the Wretched | 53 | Shadow Bolt, Shadow Word: Pain, Curse of Weakness | Kill first. |
| Weaver, Dreamscythe, Hazzas, Morphaz | not given | Acid Breath (frontal), Wing Flap (knockback) | Back to a wall, face away from the party. |
| Shade of Eranikus | 55 | War Stomp, Deep Slumber (sleeps the top-threat target), Thrash, Acid Breath | Long fight. Deep Slumber on the tank means the second player on threat gets attacked. |
| Avatar of Hakkar | 48 | Cause Insanity (mind control), Curse of Tongues, Lash | Needs the Egg of Hakkar quest item to summon. |

Trash: living and undead Atal'ai trolls (the undead ones allow Exorcism and Holy Wrath), dragonkin packs, Atal'ai Deathwalkers that cast Fear and leave ghosts that chase one player. Mobs flee at low health, so Judgement of Justice or a stun helps.

Sunken Temple damage profile: mostly physical from trolls and dragonkin, with nature breath from the drakes and shadow from casters. At 48 the bosses at 53 to 55 are 5 or more levels above you: crushing blows and many misses. This dungeon is better left until about 51.

Sunken Temple items [B]: Atal'alarion's Tusk Ring [10798], plate waist, requires 46: 302 armor, +18 Str, +8 Sta, 8 health per 5 s. Avenguard Helm [10749], plate head, quest The God Hakkar: 461 armor, +9 Agi, +25 Sta, +10 Spi. Guardian Talisman [1490] trinket: +9 Sta.

Zul'Farrak [G], Wowhead guide (updated 2026-12-09). Recommended level 44 to 54.

| Boss | Level | Abilities | Notes for the tank |
|---|---|---|---|
| Antu'sul | 48 | Earthgrab Totem, Healing Ward, Healing Wave, summons basilisk adds | Interrupt heals; Consecration for the adds. |
| Theka the Martyr | 46 | Fevered Plague (disease, Cleanse), immune to physical and shadow below 30% for 30 s | Holy damage still works during the immunity. |
| Witch Doctor Zum'rah | 46 | Shadow Bolt, Shadow Bolt Volley, Healing Wave, Ward of Zum'rah, raises zombies | Zombies are Undead. |
| Nekrum Gutchewer and Shadowpriest Sezz'ziz | 46, 47 | Heal, Renew, Psychic Scream, Shadow Bolt | End of the stairs event, which is many waves of non-elite and elite trolls. |
| Sergeant Bly | 45 | Revenge, Shield Bash | With Oro Eyegouge (AoE) and Murta Grimgut (healer). |
| Hydromancer Velratha | 46 | Healing Wave, casts | Pull alone. |
| Chief Ukorz Sandscalp and Ruuzlu | 48, 46 | Wide Slash, Cleave, Berserker Stance | Face away from the party. |
| Zerillis (rare) | 45 | Frost Shot, Net, Shoot | |
| Gahz'rilla | 46 | Freeze Solid, Gahz'rilla Slam (knock-up), Icicle | Back to a wall. |

Trash: Sandfury Shadowhunters cast Hex. A hexed tank loses all threat, and Hex is a magic effect, so another player must dispel it; a Paladin can Cleanse it from others but not while hexed.

Zul'Farrak damage profile: mostly physical trolls, with shadow from the casters. Bosses are level 45 to 48, so at 48 there are no crushing blows and the hit requirement is the lowest of the dungeons in range. The stairs event favors Consecration and Holy Shield.

Comparison for a level 48 tank: Zul'Farrak (bosses 45–48) and Maraudon (48–51) are at level. Alcaz Prison is in range but magic-heavy. Sunken Temple (50–55) and Blackrock Depths (51–59) are above level.

### 9.4 Biomes

Some items are stronger, or only work, in certain biomes. A zone or dungeon can belong to several biomes.

| Dungeon | Biomes |
|---|---|
| **Alcaz Prison** | Stronghold or City |
| Blackrock Depths, Blackrock Spire | Stronghold or City |
| The Temple of Atal'Hakkar (Sunken Temple) | Marsh and Swamp; Stronghold or City |
| Maraudon | Marsh and Swamp |
| Zul'Farrak | Wasteland; Stronghold or City |
| Stratholme | Wasteland; Stronghold or City |
| Scholomance | Haunted; Stronghold or City |
| Dire Maul | Forest and Grassland; Stronghold or City |
| Blackmaw Hold | Forest and Grassland; Stronghold or City |
| The Shaper's Terrace | Forest and Grassland; Marsh and Swamp |
| Krol'dok Stronghold | Forest and Grassland; Stronghold or City |
| Uldaman | Stronghold or City |

Most dungeons are "Stronghold or City". Alcaz Prison is not Marsh and Swamp, so Briarwood Reed does not double there. It does double in Sunken Temple, Maraudon and Shaper's Terrace.

Biome items relevant to a Protection Paladin:

| Item | Base effect | Biome bonus |
|---|---|---|
| The Lion Horn of Stormwind | 5% chance when struck: +725 armor to the party for 30 s | Chance doubled in Stronghold or City, which is most dungeons |
| Defender's Grip Stabilizer | Use: +8% block for 15 s | Doubled in Stronghold or City |
| Uther's Strength (level 47 trinket) | Chance when struck in melee to gain a damage-absorbing holy shield | Chance doubled in Wasteland (Zul'Farrak, Stratholme) |
| Sanctified Orb (Paladin only) | Restores mana | Doubled in Wasteland |
| Jewel of the Guard Captain, Cleansed Vilebranch Icon (item level 51 trinkets) | Spell power | Tripled in Forest and Grassland (Dire Maul, Blackmaw Hold, Shaper's Terrace, Krol'dok) |
| Briarwood Reed | +15 spell power | Doubled in Marsh and Swamp |
| Darkmoon Card: Heroism | Sometimes heals when you deal melee damage | Twice as often in Stronghold or City |

A Blizzard developer has said the biome and creature-subtype systems exist so that the best gear differs per fight. That supports scoring items per dungeon and situation.

---

## 10. Consumables and enchants

Limits: one food, one flask, one weapon buff, and one of each elixir type. Juju Power overrides Elixir of Greater Strength. The crit from Elixir of the Grizzly and Elixir of the Mongoose does not stack.

| Type | Best | Alternatives |
|---|---|---|
| Food, Stamina | Clam Linguine, Savory Turtle Stew | Undermine Clam Chowder, Spider Sausage |
| Food, spell power | Lobster Stew, Baked Salmon | Spotted Yellowtail |
| Weapon buff | Frost Oil, Shadow Oil | Wizard Oil |
| Flask | Flask of the Titans (health), Flask of Supreme Power (spell power), Flask of Chromatic Resistance | Flask of Natural Precision |
| Elixir, spell power | Greater Arcane Elixir | Arcane Elixir |
| Elixir, Holy power | Elixir of Holy Power | |
| Elixir, health and armor | Elixir of the Phalanx | Elixir of Greater Fortitude, Elixir of Greater Defense |
| Elixir, Strength / Agility / AP | Juju Power / Elixir of the Mongoose / Juju Might | Greater Strength, Greater Agility, Winterfall Firewater |
| Elixir, mana | Greater Mageblood Elixir | Elixir of Wicked Regeneration |
| Other | Gift of Arthas, Elixir of Minor Force, Dragonbreath Chili (scales with spell power), Rumsey Rum Black Label | |
| Potions (shared 2 min cooldown) | Greater Stoneshield, Major Mana, Major Spellblasting, Major Healing, protection potions | |
| Mana recovery (separate 2 min cooldown) | Dark Rune, Demonic Rune, Tea with Sugar, Night Dragon's Breath | |

**Leveling picks for levels 40 to 60:** Mystic Thick and Mystic Rugged Armor Kits (spell power plus armor, on chest, legs, hands or feet), Enchant Chest – Superior Stamina, Enchant Boots – Greater Stamina, Enchant Shield – Greater Stamina, Superior Spellblasting Potion, Major Healing Potion, Elixir of Holy Power, Greater Arcane Elixir, Mageblood Elixir, Elixir of Greater Fortitude, Frost Oil or Shadow Oil, Baked Salmon.

**New Forever items:**

- Mystic Armor Kits: Medium (level 15) +2 spell power and +16 armor; Heavy (level 30) +4 spell power and +24 armor; Thick and Rugged continue the series. Usable on four slots, so up to four kits at once.
- Enchant Weapon – Revelation (Enchanting 140): non-crits can give your next spell +100% crit chance. Hotfixed 2026-12-08 so it no longer procs from the first cast of Holy Shock.
- Enchant Weapon – Recovery (Enchanting 140): when your attack is parried or dodged, heal for 5% of max health, 10 s internal cooldown.
- Fiery Blaze Enchantment for AoE, Enchant Gloves – Holy Power, Enchant Necklace – Spell Power, Enchant Bracer – Greater Spellpower.

Tooltip values read from Wowhead [B]: Flask of the Titans +1,200 health for 2 hours (level 50). Elixir of the Phalanx +400 health and +500 armor (level 55). Elixir of Greater Fortitude +400 health (level 55). Juju Power +30 Strength. Mystic Rugged Armor Kit +6 SP and +40 armor (level 50).

Enchants named in the Wowhead guide: head and legs Lesser Arcanum of Voracity (defensive) or Arcanum of Focus (offensive). Shoulders Chromatic Mantle of the Dawn. Neck Deflection (+5 Defense) or Spell Power. Cloak Agility. Chest Major Stamina or Mystic Rugged Armor Kit. Wrists Superior Deflection or Greater Spellpower. Hands Holy Power. Feet Greater Stamina. Weapon Agility (defensive), Crusader (offensive), Fiery Blaze (AoE). Shield Greater Stamina or Thorium Shield Spike. Bracer Lesser Deflection and Necklace Deflection give +5 Defense since the 2026-12-09 fix.

### 10.1 Exact tooltips for consumables usable at level 48 [B]

Read from Wowhead's Forever tooltip data on 2026-12-10. "Use" text is verbatim.

| Item | Item ID | Req. level | Use text | Duration | Buff spell ID and buff text |
|---|---|---|---|---|---|
| Greater Arcane Elixir | 13454 | 47 | "Increases spell damage by up to 35 for 1 hour. (3 Sec Cooldown)" | 1 hour | 17539 "Greater Arcane Elixir": "Magical damage dealt by spells and abilities is increased by up to 35." |
| Elixir of Holy Power | 21546 | 40 | "Increases spell Holy damage by up to 40 for 30 min. (3 Sec Cooldown)" | 30 min | 1310077 "Holy Power": "Holy damage dealt by spells and abilities is increased by up to 40." |
| Baked Salmon | 13935 | 45 | "Restores 2585 health over 30 sec. Must remain seated while eating. If you spend at least 10 sec eating, you will become well fed and gain 28 Spell Damage for 15 min. Additionally, experience gained from kills is increased by 5%." | 15 min | Use spell 1249516 "Nutritious Food". Buff 1249520 "Well Fed": "Your Spell Damage is increased by 1." (Wowhead shows the unscaled value; in game it should read 28.) |
| Lobster Stew | 13933 | 45 | Identical to Baked Salmon | 15 min | Same spells as Baked Salmon (1249516, 1249520) |
| Mystic Thick Armor Kit | 252462 | 40 | "Permanently increase the Spell Power value by 5 and armor value by 32 of an item worn on the chest, legs, hands, or feet. Only usable on items level 25 and above." | Permanent | Use spell 1254767. Enchant ID **8489**, enchant name "Spell Power +5 and Armor +32". |

Notes:

- The Mystic Thick Armor Kit's in-game line should be "Enchanted: Spell Power +5 and Armor +32". The enchant name and ID are from Wowhead's spell effect ("Enchant Item: Spell Power +5 and Armor +32 (8489)"); the "Enchanted:" prefix is the client's standard format and was not read from the game. [?] The ID is the enchant field in an item link (`item:<itemID>:8489:...`).
- Baked Salmon and Lobster Stew give the same Well Fed buff, so they do not stack with each other. Food lasts 15 min in Forever, not 30.
- Greater Arcane Elixir (all spell damage) and Elixir of Holy Power (Holy only) have different buff spells. Whether Forever lets both be active at once was not confirmed. [?]
- An older spell 16889 "Greater Arcane Elixir" (+35 for 30 min) also exists in the data. The item uses 17539.
- Recipes: Greater Arcane Elixir = 3 Dreamfoil, 1 Mountain Silversage, Crystal Vial. Elixir of Holy Power = 3 Fire Oil, 3 Firebloom, Crystal Vial. Baked Salmon = Raw Whitescale Salmon, Soothing Spices. Lobster Stew = Darkclaw Lobster, Refreshing Spring Water. Mystic Thick Armor Kit = Thick Armor Kit, 2 Vision Dust, 2 Mana Potion.

---

## 11. Combat log format

Source: github.com/nintynick/wowlogs, a public Python tool that parses WoW Forever advanced combat logs. These positions are how that parser reads the file, not an official spec. They are worth checking against one of the player's own log lines before the logger relies on them.

**Line shape:** `<timestamp> <EVENT>,<field>,...`. Timestamp format: `12/6/2026 22:45:13.084-6` (month/day/year, time with milliseconds, then a timezone offset). Split on the first space after the time, then parse the rest as CSV. Index 0 is the event name. A last line with no newline is still being written and should be skipped.

**Common fields:** source GUID, name, flags at 1, 2, 3. Destination GUID, name, flags at 5, 6, 7. Flag bits: 0x7 = mine, party or raid; 0x400 player; 0x800 NPC; 0x1000 pet; 0x2000 guardian; 0x60 hostile or neutral.

**Damage events:**

| Field | SWING_DAMAGE | Spell `_DAMAGE` |
|---|---|---|
| Spell ID / name | none | 9 / 10 |
| Amount | 28 | 31 |
| Overkill | 30 | 33 |
| School | 31 | 34 |
| Resisted | 32 | 35 |
| Blocked | 33 | 36 |
| Absorbed | 34 | 37 |
| Critical ("1") | 35 | 38 |
| Glancing | 36 | 39 |
| Crushing | 37 | 40 |

**Misses:** SWING_MISSED has the miss type at 9 and amount at 11. SPELL_MISSED has spell ID 9, name 10, miss type 12, amount 14.

**Heals:** spell ID 9, name 10, amount 31, overheal 33, crit 35.

**Advanced block** (unit state at the time of the event) starts at index 9 for swings and 12 for spell events: unit GUID, owner GUID, current HP (+2), max HP (+3), power type (+10), current power (+11), max power (+12). At least 19 fields long.

**Other events:** ENCOUNTER_START (ID at 1, name at 2), ENCOUNTER_END (index 5 = "1" for a kill), UNIT_DIED, SPELL_SUMMON (owner at 1, pet at 5), SPELL_CAST_SUCCESS, `_ENERGIZE`, `_DRAIN`, `_LEECH`, DAMAGE_SHIELD, DAMAGE_SPLIT, and a `_DAMAGE_LANDED` variant.

**COMBATANT_INFO** (written at encounter start): GUID at 1, Strength 3, Agility 4, Stamina 5, Intellect 6, Spirit 7, armor 24. Gear follows as `(itemID, itemLevel, (enchants...), ...)` in 19 slots ordered Head, Neck, Shoulder, Shirt, Chest, Waist, Legs, Feet, Wrist, Hands, Ring 1, Ring 2, Trinket 1, Trinket 2, Back, Main hand, Off hand, Ranged, Tabard.

**Limits the tool's README states:** the log is written in batches, events are only logged within range, gear is only recorded at boss pull start, boss yells are not logged, and **the combat log contains no threat values**. Threat has to come from the addon (UnitDetailedThreatSituation) or be estimated from damage.

What the log gives the model directly: the Resisted, Blocked, Absorbed, Critical, Glancing and Crushing columns answer questions 2, 8, 10 and 11 in section 12 without any extra addon work. The mana fields in the advanced block answer question 9.

The tank and threat analysis code in the same repository (`analysis.py`) could not be read: the fetch service's shared limit for GitHub was reached on three attempts.

---

## 12. Open questions the logs can answer

Numbers are kept from earlier versions of this table, so answered questions leave gaps.

| # | Question | How |
|---|---|---|
| 3 | Mob levels in Alcaz Prison and other new dungeons | UnitLevel from the addon, or the level field of the log's advanced block. |
| 4 | Iron Creed's damage reduction at ranks 2 and 3 (rank 1 is 2%) | Take the ranks and play with combat logging on. The exporter reports the reduction from the swings taken under the aura (`checks.imp_rf.with_iron_creed`). |
| 5 | Spell power coefficients of ranks not yet learned, and any downranking penalty | Regress damage per spell on spell power across gear changes. |
| 6 | Rating conversions for crit, dodge, parry and block at level 48 | Character sheet percentages against item ratings. |
| 7 | Flurry Axe proc rate. No log has a swing with the axe. | Equip it and auto-attack with combat logging on for about 200 landed swings. Count SPELL_EXTRA_ATTACKS from the axe per landed white swing. |
| 8 | Share of physical against magic damage taken per dungeon and boss | School field on damage-taken events. This sets how much armor and block are worth against Stamina per dungeon. |
| 9 | Does Spirit regeneration follow 2.3 with the five-second rule in combat? | Power fields in the advanced log block. |
| 10 | Seal of Fury absorb amounts | Absorbed column against Seal damage. |
| 11 | Glancing and crushing rates against higher-level mobs | Glancing and crushing columns. |
| 15 | Does an item that lists only healing still give a third as spell damage? Every healing item worn so far lists both numbers. | Out of combat, read a spell tooltip's damage, equip the healing-only item, read it again. |
| 17 | Armor formula against attackers above level 48, and at 60 and above | The same comparison as question 1, once such mobs are in a log. |
| 18 | Does Holy Strike's rank bonus grow with level after the rank is learned? | Spellbook tooltip at the level a new rank is learned and each level after it, at a known spell power. |

Answered on 2026-12-11 from 24 logs (7 November to 10 December):

- 1: the armor formula is the classic 400 + 85 × level for attackers of levels 15 to 48 (section 3.1).
- 2: Holy Strike can miss, be dodged, parried and partly blocked (section 5.3).
- 4, rank 1: Iron Creed reduces damage taken by 2% (section 6.1).
- 12: Consecration's spell power scaling is all in the first-four bonus, 4.06% per tick; ticks on later targets do not scale (section 5.3).
- 13: the weapon part of Holy Strike is Holy and ignores armor (section 5.3).
- 14: Holy Shield and Retribution Aura damage cannot crit (section 5.3).
- 15, in part: on items that list "healing by up to X and damage by up to Y", the Y is counted. The log's spell power of 67 on 8 December is the sword's 48 plus 7, 9 and 3 from three items, the 3 being the damage part of a "+9 healing, +3 damage" item.
- 16: Holy Strike's spell power coefficient on rank 6 is the tooltip's 0.1875. The 0.43 seen with Judgement of the Crusader is the debuff's own 42.9% on Holy Strike (section 5.3).
- Improved Righteous Fury's 12% also reduces magic damage (section 4.1).
- Enemies behind you are never dodged, parried or blocked, and Holy Shield and Redoubt each add the tooltip's 30 points of block against enemies in front (sections 3.2, 5.1 and 6.1). The earlier 24 and 23.5 were rates over every swing, without the blocks that a full absorb hides from the log. There is no block bug to report.
- A blocked melee special (Strike, Cleave, Mortal Strike) draws a Mithril Shield Spike hit as a blocked swing does; a blocked ranged attack (Shoot, Hooked Net) does not.

Already answered from the player's logs before that: the Righteous Fury multipliers (section 4.1), Consecration crit ×1.5, the block value formula, and Redoubt's trigger (section 3.3 and the talent table). The fitted coefficients for Judgement (0.351), Seal of Fury (0.086) and Holy Shield (0.0625) equal the guide values in 5.3 times 0.82, which is the December 7 cut.

---

## 13. Hotfix log

| Date | Change |
|---|---|
| 2026-12-09 | Bracer Lesser Deflection and Necklace Deflection enchants now give +5 Defense (were +2). Stratholme boss fixes. World buffs apply in all capital cities, not in starting zones. No tank or threat changes. |
| 2026-12-08 | Revelation enchant no longer procs on the first cast of Holy Shock. Healthstones and several absorbs +25%. |
| 2026-12-07 | Righteous Fury all-threat bonus 80% (was 33%). Seal of Fury, Judgement of Fury and Holy Shield damage −18%. Seal of Fury absorb 100% of its damage (was 50%). Improved Righteous Fury 4/8/12% (was 3/6/9%). Druid tank threat multipliers reduced. |
| 2026-12-01 | Stamina 15 health per point (was 10). Enemy damage +10% in level 50+ dungeons and +20% outdoors. Food, bandage and potion healing +25%. Drink mana +25%. |
| 2026-11-25 | Judgements refresh from attacks below 20 s. Exorcism can crit. |
| 2026-11-17 | Soulforge Armor gives spell power instead of Strength. Upper Blackrock Spire enemy health and damage raised. |
| 2026-11-13 | Judgement of Command counts as melee. |
| 2026-11-11 | All other Judgements are ranged attacks. |
| 2026-11-09 | Experience from dungeon kills +50%. |

Blizzard has said it plans no large tuning before raids open, apart from bugs and outliers, with a larger pass afterwards. Hotfixes after 2026-12-09 have not been checked.

---

## 14. Sources that could not be read

- Reddit: blocked in the desktop browser pane by a safety restriction.
- Blizzard's own hotfix pages returned no article text to the fetcher. The notes were read from Wowhead, Icy Veins and forum copies.

---

## Sources

- Blizzard 2026-12-07 hotfix, quoted by Wowhead: https://www.wowhead.com/forever/news/off-screen-talents-fixed-class-tuning-now-live-wow-forever-hotfixes-for-december-384134
- Hotfix log: https://metammo.com/wow-forever/hotfixes
- Paladin deep dive (Wowhead): https://www.wowhead.com/news=383440/paladin-class-deep-dive-in-wow-forever
- Paladin changes: https://www.warcrafttavern.com/forever/news/all-changes-to-paladins-in-wow-forever/
- Paladin changes: https://foreverchanges.pro/class/paladin
- Protection beta analysis: https://seramate.com/forever/news/2026/10/21/forever-protection-paladin-beta-state-62d3fa87
- Protection talents: https://theforeverera.com/en/classes/paladin/protection/
- Protection talents: https://metammo.com/wow-forever/classes/paladin/protection
- Paladin overview: https://mobalytics.gg/wow-forever/guides/paladin-class-overview
- Seal of Fury: https://warcraft.wiki.gg/wiki/Seal_of_Fury
- Improved Seal of Fury removal: https://www.dtgre.com/2026/11/wow-forever-improved-seal-of-fury-missing.html
- Spells by level: https://wowforever.one/classes/paladin/spells/
- Spells by level: https://theforeverera.com/en/spells/paladin/levels/
- Rotation (Method): https://www.method.gg/wow-forever/class-guides/protection-paladin/rotation-and-playstyle
- Rotation and overview (Icy Veins): https://www.icy-veins.com/wow-forever/protection-paladin-tank-pve-rotation-cooldowns-abilities and https://www.icy-veins.com/wow-forever/protection-paladin-tank-pve-guide
- Stat caps: https://conquestcapped.com/guides/wow-forever/wow-forever-protection-paladin-stat-priority/
- Stats: https://foreverdb.net/stats/warrior
- Stats: https://www.stillsixty.com/guides/stats-and-attributes
- Stats: https://senseos.gg/guides/wow-forever/stats-explained/
- Crit: https://rankedboost.com/world-of-warcraft/forever/stats/crit/
- Combat rules: https://rankedboost.com/world-of-warcraft/forever/stats/combat-rules/
- Stat priority: https://www.neverff.com/wow-forever/stats
- BlizzCon stat changes: https://outputlag.com/news/world-of-warcraft-forever-unifies-hit-and-crit-stats-and-gives-healing-gear-bonus-damage/
- Pre-launch tuning: https://pcgamer.com/games/world-of-warcraft/wow-forevers-massive-pre-launch-balance-patch-breaks-from-the-chains-classic-power-increasing-the-health-of-higher-level-creatures-to-compensate
- Changes vs classic: https://theforeverera.com/en/changes/
- Changes vs classic: https://www.foreverwisp.com/guides/wow-forever-vs-classic-differences
- Blizzard 2026-12-09 hotfixes: https://classicwowforever.com/blue-tracker/wow-forever-hotfixes-december-9-2026/ and https://us.forums.blizzard.com/en/wow/t/wow-forever-hotfixes-december-9-2026/2403040/22
- Blizzard 2026-12-01 hotfixes (Icy Veins): https://www.icy-veins.com/wow-forever/news/big-hp-buffs-for-everyone-enemy-damage-increased-class-fixes-wow-forever-hotfixes-december-1st/
- Tank threat tuning (Wowhead): https://www.wowhead.com/forever/news/rogues-buffs-and-tank-threat-changes-upcoming-class-tuning-before-wow-forever-384100
- New dungeons (Blizzard): https://news.blizzard.com/en-us/article/24301455/explore-the-new-dungeons-of-world-of-warcraft-forever
- Dungeons by level: https://wowforeverguides.com/dungeons/by-level and https://metammo.com/wow-forever/dungeons
- Alcaz Prison guide: https://www.icy-veins.com/wow-forever/alcaz-prison-guide
- Dungeon armor bug: https://kami-labs.fr/en/wow-forever/fracasser-armure-donjon-wow-forever/
- Armor modifiers: https://rankedboost.com/world-of-warcraft/forever/stats/armor/
- BiS by level: https://wowhandbook.com/bis/paladin/protection/
- Talent builds: https://topbuilds.gg/wow-forever/paladin/protection/ , https://conquestcapped.com/guides/wow-forever/wow-forever-protection-paladin-guide/ , https://mobalytics.gg/wow-forever/classes/protection-paladin-leveling-guide-subtle
- Consumables: https://www.icy-veins.com/wow-forever/protection-paladin-tank-pve-consumables-consumables
- Holy Strike ranks (2026-12-09 build): https://foreverdiff.com/spells/holy-strike/
- Open-source sim, Holy Strike code: https://github.com/gunba/wow-forever-sim/blob/forever/sim/paladin/holy_strike.go
- wowsims Forever, Spirit regen and hit data: https://github.com/wowsims/forever/issues/1215
- Stat conversions from wowsims: https://swingtimer.com/wow-forever/attack-power-per-strength/
- Protection sim results: https://sixtysim.com/guides/paladin/protection/
- Protection stats and builds: https://wowforever.be/classes/paladin/protection/
- Alcaz Prison loot: https://timesaver.gg/tools/wow-forever/dungeon-loot/alcaz-prison and https://foreverdb.net/item/276743
- Blackrock Depths: https://wowforeverguides.com/dungeons/blackrock-depths
- Sunken Temple: https://mobalytics.gg/wow-forever/profile/phaseshifter/dungeons/sunken-temple-dungeon-guide-bosses-loot-and-quests
- Wowhead Forever paladin spells and tooltips (read through the desktop browser): https://www.wowhead.com/forever/spells/abilities/paladin and https://www.wowhead.com/forever/spell=25780/righteous-fury
- Wowhead Forever: Alcaz Prison zone https://www.wowhead.com/forever/zone=16620/alcaz-prison , talents https://www.wowhead.com/forever/spells/talents/paladin , item tooltips by ID
- Wowhead Protection Paladin guide (Riyani): https://www.wowhead.com/forever/guide/classes/paladin/protection/bis-gear , https://www.wowhead.com/forever/guide/classes/paladin/protection/stat-priority-pve-tank , https://www.wowhead.com/forever/guide/classes/paladin/protection/tank-leveling-tips
- Wowhead guide, rotation and consumables: https://www.wowhead.com/forever/guide/classes/paladin/protection/rotation-cooldowns-pve-tank , https://www.wowhead.com/forever/guide/classes/paladin/protection/enchants-consumables-pve-tank
- Combat log parser: https://github.com/nintynick/wowlogs
- Wowhead: talent builds https://www.wowhead.com/forever/guide/classes/paladin/protection/talent-builds-pve-tank , Alcaz Prison guide https://www.wowhead.com/forever/guide/alcaz-prison-dungeon-overview-location-rewards , biomes https://www.wowhead.com/forever/guide/biomes-overview-guide
