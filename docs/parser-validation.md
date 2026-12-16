# Combat log and simulator validation

<a name="parse_combatlogpy-vs-the-stat-weight-doc-2026-12-08"></a>

The latest comparisons appear first. The [archive index](#archive-index) lists earlier measurements by date.

- [14 December 2026](validation/2026-12-14.md)
- [13 December 2026](validation/2026-12-13.md)
- [12 December 2026](validation/2026-12-12.md)
- [8 to 11 December 2026](validation/2026-12-08-to-11.md)

## Objective plans on the event simulator, 16 December 2026

The 1, 2-4 and 5+ attacker plans (Speed, Sustain, Survival) now come from `live_encounters.event_plans`: each
candidate order plays the band's 24 projected shapes from every recorded pull, 4 runs each with one shared seed, with
the group healer. Maraudon snapshot 216 (level 51, 109, 428 and 357 pulls), full mana, measured per pull:

| Band | Order | Shield reserve | Kill time (s) | Mana spent | Survival cost |
|---|---|---|---:|---:|---:|
| 1 attacker | Holy Shield > Holy Strike > Seal of Fury (band order) | no | 13.3 | 288 | 0.174 +/- 0.006 |
| 1 attacker | ... > Consecration | no | 13.1 | 741 | 0.171 +/- 0.007 |
| 1 attacker | Holy Shield > Seal of Fury | no | 13.4 | 237 | 0.191 +/- 0.006 |
| 2-4 attackers | Holy Shield > Holy Strike > Seal of Fury > Consecration (band order) | no | 30.9 | 1265 | 0.778 +/- 0.016 |
| 2-4 attackers | the same | yes | 30.8 | 1239 | 0.773 +/- 0.015 |
| 2-4 attackers | without Consecration | no | 31.8 | 416 | 0.829 +/- 0.016 |
| 2-4 attackers | without Holy Strike | no | 31.0 | 1287 | 0.807 +/- 0.018 |
| 5+ attackers | Holy Shield > Seal of Fury > Holy Strike > Consecration (band order) | no | 47.8 | 1125 | 1.250 +/- 0.019 |
| 5+ attackers | the same | yes | 47.7 | 1096 | 1.256 +/- 0.021 |
| 5+ attackers | without Consecration | no | 48.2 | 500 | 1.289 +/- 0.018 |
| 5+ attackers | without Holy Strike | no | 47.8 | 1136 | 1.298 +/- 0.021 |

Kill times differ by at most 4% between candidates, inside the 8% decision margin (`TOLERANCE`), so Speed is the
band's order in every band. Sustain drops Consecration on 5+ attackers: 625 less mana for 0.4 s longer, survival
cost within two standard errors of the best (threat 406 against 495 per second). On 2-4 attackers the order without
Consecration costs 0.829, outside the survival tie, so Sustain keeps the band's order. On 1 attacker every
objective is the band's order (Consecration's 453 extra mana gives a tied survival cost).

Against the rate model's plans in the same table: the 1 attacker Sustain spend that sets the in-game reserve fell
from 472 to 288 (the rate model played a generic 12 s fight, the recorded kills last 13.3 s and the band's order has
no Consecration); 5+ Sustain went from Holy Shield > Holy Strike > Seal of Fury > Consecration at 1,842 modeled mana
to the order without Consecration at 500; 5+ Speed and Survival went from Seal of Fury > Holy Strike > Holy Shield >
Consecration to the band's order; 2-4 Speed went from Consecration first to the band's order. Single boss keeps the
rate model's plans.

## Alcaz Prison projection, 15 December 2026

Wowhead's Alcaz Prison zone page now lists its creatures (read 15 December 2026 in the built-in browser): 12 elite
trash kinds, 5 bosses and 3 ordinary pets or quest summons, with spell lists and no levels or health. Seven Humanoid
kinds, three Elementals (the Renegade Conjurer's Servitors), one Beast (Slavering Hound) and one Dragonkin
(Blazeroar); none is Undead or Demon, so `config/creature_types.txt` gains nothing. `config/dungeon_npcs.txt` now
has the 17 elites and Zarla Ober (255707, Blazeroar's first phase, found by name) with judged levels (trash 49 to 51, bosses 49 to 52; the guides give the dungeon 48 to 53 and the
boss drops' item levels run 52 to 55). With no Wowhead health, each creature takes the replaced enemy's health grown
by the level curve's slope.

At level 51 (snapshot 206) the projection has 248 pulls (113 of 5+ attackers, 88 of 2-4, 19 of 1, 28 single boss),
median trash level 50, and shares the projected weight with Sunken Temple, 0.221 per pull each. Run alone at weight
1, the cumulative orders are 2-4: Judgement > Swift Judgement > Holy Shield > Seal of Fury > Consecration > Holy
Strike; 5+: Judgement > Swift Judgement > Holy Shield > Holy Strike > Seal of Fury > Consecration; 1 attacker as 2-4;
single boss: Seal of the Crusader > Judgement > Seal of Fury > Swift Judgement > Holy Shield > Holy Strike. Against
the orders installed from snapshot 206 (recorded pulls plus projected Sunken Temple), only the places of Seal of
Fury and Holy Strike differ on 2-4 and 5+, and 1 attacker gains Consecration. The installed tables blend Alcaz into
the recorded pulls by weight, so they change less than this. Spell damage in the projected pulls still comes from the template
enemies; Alcaz's casters (Truthfinder, Conjurer, Enchantress, Ca'zass, Zarla) are not yet measured.

## Survival cost in the healer's mana, 15 December 2026

The objective puts survival first: your lowest health, the healer's work and the damage the rest of the group takes.
`live_encounters.survival` adds these in one unit, the group healer's mana pool (`incoming_healing.GROUP_HEALER`),
so each part is weighted by what it costs the healer on the same pulls rather than by a chosen weight.

The healer's mana is what `pull_sim` spends for it. The other two parts are converted with rates measured by
`seal_comparison.py --rates` on the level 51 sheet (snapshot 206, installed orders, 10 runs a pull). Damage you take
costs the healer 0.315 of its pool per maximum health on 2-4 attackers and 0.333 on 5+ (pooled 0.327). Starting each
heal at 0.7 of its measured threshold raises your lowest health; one maximum health at the lowest point costs 1.106
and 1.263 of the pool (pooled 1.198). On single enemies the healer casts too little for a slope of its own (1.88 and
0.163 from 18 pulls), so the pooled pack rates apply to every band.

Group damage needs threat for the other members, which the logs do not carry. A member's damage on an enemy is taken
as its threat (a judgement). In 1,381 enemies of the 19 logs the top member dealt 0.635 of the group's damage
weighted by damage (1.000 with one other dealer, 0.526 with four or more); `pull_sim` credits that share of the
recorded party damage to one member. Enemy-seconds above 110% of your threat (`at_risk`) times the enemy's swing per
second give the group's damage. That overstates the logs, because the model moves an enemy the moment a member
passes 110% and counts the swing before armor, block and the member's avoidance:

| Attackers | Logged melee on other members a pull | Grouped pulls | Modeled, installed orders | Pulls | Scale |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 197 | 37 | 263 | 18 | 0.749 |
| 2-4 | 245 | 96 | 1,150 | 96 | 0.213 |
| 5+ | 769 | 121 | 2,942 | 91 | 0.261 |

`GROUP_SCALE` applies the scale by pack size. Rows whose cost is within two standard errors or 2% of the least are
tied, and threat then damage decides among them. The incumbent order, or the order without an added ability, stays
while its cost is within the 8% replay error of the best.

Picks on the level 51 bands, the earlier rule (lowest health within two standard errors, then damage taken within
2%) against the survival cost on the same rows:

| Check | 1 attacker (18 pulls) | 2-4 (96) | 5+ (91) |
| --- | --- | --- | --- |
| Seal | Light opener -> Fury | Light -> Fury | Light -> Fury |
| Aura | Devotion -> Retribution | Devotion -> Retribution | Devotion -> Retribution |
| Hammer of Justice | first -> out | first -> out | out -> out |
| Exorcism (all Undead) | early -> early | none -> none | none -> none |

On single enemies the Light opener cost 0.147 of the pool against Fury's 0.162 (standard errors 0.007 and 0.008),
a tie, and Fury holds 32% more net threat. Devotion cost 0.143 against Retribution's 0.156 (errors 0.005 and 0.006),
also a tie, and Retribution adds 4% damage and 6% net threat. Hammer of Justice first lowered damage taken by 15% but
its cost of 0.143 against 0.154 without is within error, and it gives up 17% net threat.

## Weapon procs from Seal of Fury hits, 15 December 2026

The Maraudon log of 14 December (`WoWCombatLog-121426_214428.txt`) has 756 Fiery Weapon procs (spell 13897: 740
damage events and 16 misses, mean damage 42.4). Chris's own hits in it: 1,929 landed white swings, 130 missed
swings, 250 Holy Strikes, 177 Windfury Totem hits and 1,630 Seal of Fury hits. Sacrificial Sword (1.9 s) is worn in
6 of the 8 boss records, Inventor's Focal Sword (2.2 s) in 2.

| Rolls counted | Rolls | Proc share | Procs a minute at 1.9 s |
|---|---|---|---|
| Swings, Holy Strikes, Windfury hits and Seal of Fury hits | 3,986 | 19.0% | 6.0 |
| Without Seal of Fury hits | 2,356 | 32.1% | 10.1 |

wowsims/forever measured Fiery Weapon at 6 a minute on Forever (EV-0130), which matches only when the seal's hits
roll, so `item_effects.SEAL_ROLLS` = 0.85 (1,630 / 1,929) adds them to a proc's trigger count.

Signet of Expertise against Mark of the Chosen on snapshot 206 (level 51, Maraudon profile): Hammer of Expertise
scores -21.6 as a main hand against Inventor's Focal Sword with Fiery Weapon, so the summon counts 0 and Mark of the
Chosen scores 17.4 above the Signet.

## Seal of Light, Seal of Justice and Blessing of Sacrifice, 15 December 2026

None of the three has been cast in the logs to 15 December, so the simulator models them from their tooltips
(snapshot 206, level 51) and from rates measured elsewhere.

- Seal of Light rank 2 (126 mana): a chance per landed white swing or Holy Strike to heal you for 53. Judgement of
  Light: 40 s on the enemy, refreshed by your hits, a chance per landed hit to heal the attacker for 34. The pair
  has Seal of Wisdom's form, and wowsims/forever measured both pairs at the same rates on Forever (15 procs a
  minute for either seal, 50% on landed melee for either judgement; `tools/database/overrides/spell_overrides.go`).
  The model takes Chris's Wisdom shares (49.3% and 44.8%, "Wisdom mana returns"). The heals take no spell power
  and do not crit. Judgement of Light replaces Judgement of the Crusader or of Wisdom on the enemy.
- Seal of Justice rank 1 (150 mana): a 2 s stun on a melee hit. Wowhead shows the trigger's 100%, not the rate.
  MaNGOS Zero's `spell_proc_event` gives 5 procs a minute (20 for Light and Wisdom, which Forever runs at 15). The
  model takes 5 a minute on the weapon's 1.9 s, 15.8% of landed swings and Holy Strikes, the stun missing as
  often as Hammer of Justice's (5 of 216). A stun stops the enemy's swings and delays its recorded spells as
  Hammer of Justice's does. Judgement of Justice (no fleeing for 10 s) has no effect in replays, whose swing
  times already include any fleeing.
- `pipeline/seal_comparison.py` plays each trash band's installed order on its qualifying recorded pulls with the
  group healer, 4 runs each, with Fury's place taken by the other seal ("light", "justice"), with Seal of Light
  and its Judgement ahead of Fury on each new target ("light opener"), and with Seal of Light only while your
  health is under 50% ("light low"). Level 51 sheet (snapshot 206), dungeon history to 15 December, 205 pulls.

| Band, pulls | Seal | Lowest health | Damage taken | Threat | Damage | Light heals a pull | Stuns a pull |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 attacker, 18 | Fury | 89.5% ± 0.4 | 544 | 389.8/s | 133.8/s | | |
| | Light | 91.1% | +16.9% | -36.6% | -37.4% | 170 | |
| | Light opener | 90.9% | +5.6% | -16.7% | -18.2% | 60 | |
| | Light under 50% | 89.5% | +0.0% | +0.0% | +0.0% | 0 | |
| | Justice | 88.7% | +10.5% | -44.0% | -38.1% | | 0.31 |
| 2-4 attackers, 96 | Fury | 60.9% ± 0.5 | 3,461 | 505.1/s | 169.4/s | | |
| | Light | 63.9% | +10.4% | -16.7% | -21.0% | 637 | |
| | Light opener | 62.6% | +7.3% | -17.5% | -18.7% | 266 | |
| | Light under 50% | 60.9% | +0.9% | -1.5% | -1.8% | 60 | |
| | Justice | 59.9% | +7.0% | -22.5% | -20.1% | | 2.02 |
| 5+ attackers, 91 | Fury | 47.8% ± 0.6 | 7,497 | 497.3/s | 172.7/s | | |
| | Light | 49.5% | +8.4% | -17.1% | -19.9% | 798 | |
| | Light opener | 48.4% | +7.3% | -25.3% | -24.5% | 460 | |
| | Light under 50% | 48.0% | +2.2% | -5.3% | -5.4% | 178 | |
| | Justice | 46.6% | +5.3% | -15.1% | -13.1% | | 4.07 |

Seal of Justice loses on every measure in every band. Its stuns stop about 4 enemy swings a pull at most and do
not make up for Seal of Fury's damage and its absorb (Light's Fury). Seal of Light heals more than Light's Fury
absorbs, so your lowest health rises 1.5 to 3.0 points even though you take 8 to 17% more damage; it gives up 17
to 37% of threat and 20 to 37% of damage because it deals no damage and its Judgement replaces Judgement of Fury.
Switching to it under 50% health comes too late to raise the lowest point. Under the order rule (lowest health
first within two standard errors) full-time Light or the Light opener would replace Fury in every band; the
addon keeps Fury until the owner decides whether gains of this size outweigh the threat (`seal_comparison.py`
is not part of the refresh).

Blessing of Sacrifice rank 3 (72 mana, 30 s, not on yourself) moves 45 of each hit on the target to you. It does
nothing for your own health, so it is measured from the logs instead (`seal_comparison.py --logs`, all 19 logs on
the PC, 254 pulls in which an enemy hit another party member; a 45 cap at every level overstates the earlier
ranks). On the most-hit member of each pull it would have moved 82,374 damage to you, 9.2% more than the 892,510
you took. On John, the group's priest (168 pulls hit, 129 a hit), it would have taken 32.5% of the priest's hit
damage and added 3.7% to yours. In Forever a paladin has one Blessing on each player, so it would replace your
Blessing of Kings on the priest.

## Reconstructed weapon timing, 15 December 2026

In 1,216 log-only replays the template supplied a 2.2 second weapon
regardless of the recorded main hand. Dividing the observed swing interval
by that base gave at least 1% spell haste on 523 pulls. Slot 16 of the
boss combatant records identifies seven weapons. The counts beside
`WEAPON_SECONDS` in `pipeline/log_sheet_replays.py` give the gaps within
30 ms of each nominal speed and of that speed divided by 1.15. For item
17039 the hasted peak is clear but the base speed remains an inference.
Weapon changes between boss records can be missed.

For each known weapon, two or more intervals matching one period and
outnumbering matches for the other take precedence over the group
median. These cutoffs are judgements. The resulting estimate applied
15% haste on 363 pulls. Check it against successive successful spells
in `HASTED_GCD` spaced strictly between 1.2 and 1.6 seconds. This window
selects closely spaced casts and allows some delay after readiness.
The check covers 507 pairs in 355 pulls. The template estimate was
within 50 ms for 155 pairs, the item and group median for 414, and
the item with individual pull timing for 437. Mean absolute timing
error fell from 144.34 to 24.59 ms. The spells did not set swing speed.

| Mean absolute error per pull, 200 trials | Template | By item and group | With individual timing |
|---|---:|---:|---:|
| White swing count | 0.761 | 0.739 | 0.654 |
| White damage | 149.55 | 149.13 | 144.57 |
| Holy Strike damage | 39.75 | 41.62 | 41.60 |
| Total damage dealt | 244.14 | 244.15 | 241.22 |
| Modeled threat | 519.22 | 519.45 | 515.64 |
| Melee damage taken | 144.27 | 144.22 | 143.97 |
| Ending mana, 1,016 comparable pulls | 62.15 | 62.12 | 62.14 |

White swing counts remained 1.11% low. Total white damage bias grew
from +0.20% to +1.06%, despite the smaller average absolute errors.
Holy Strike's weapon normalization still uses estimated attack power.
The log-only replay uses recorded movement and swing timing, so these
results cannot establish predictive accuracy for different equipment.

## Paired priority trials, 15 December 2026

On 66 Maraudon pulls in 11 groups with 30 seeds per order, the median
reported standard error of the selected order's relative threat change
was 1.09 percentage points. Treating the two orders as independent
gave 1.66 points. The paired estimate ranged from 0.21 points for the
28 large packs to 5.88 points for the single Landslide pull.

For each seed sum threat across the group's pulls, using X for the
proposed order and Y for recorded casts. For R = mean(X) / mean(Y), the
delta method estimates the standard error of R − 1 as the sample standard
deviation of X − R × Y divided by mean(Y) and the square root of the seed
count. Identical trials and fixed proportional changes have zero error
under this calculation. One seed or zero reference threat gives no estimate.
This measures simulation noise for a fixed order. It does not estimate
model accuracy or account for selecting an order on the same trials.

## Weapon formula without observed hit sizes, 15 December 2026

The weapon check replays the same casts with the same seeds and the original
main hand, withholding the pull's observed white hit sizes. It uses the
opening attack power when available, or sheet attack power if Crusader
was already active. The normal replay uses the mean raw hit when at least
eight landed. These are mean absolute errors per comparable pull at 100
trials. All 66 Maraudon pulls had a matched weapon and 13 of 17 Zul'Farrak
pulls did.

| Quantity | Maraudon normal | Maraudon formula | Zul'Farrak normal | Zul'Farrak formula |
|---|---:|---:|---:|---:|
| White damage | 169.25 | 182.64 | 74.51 | 136.05 |
| Holy Strike damage | 42.75 | 43.39 | 40.42 | 40.08 |
| Total modeled damage dealt | 323.45 | 335.47 | 159.43 | 212.07 |
| Modeled threat | 827.36 | 850.57 | 507.89 | 583.95 |

In Zul'Farrak, total white damage was 22,603 in the log and 22,777
with the weapon formula. The small total difference conceals substantial
errors on individual pulls. Neither comparison measures the error in the
difference between two sets of gear. Both use recorded enemy defenses,
timing and movement and can use attack power calibration from the same log.

## Attack power by equipped item, 15 December 2026

On the Maraudon log for snapshot 201 the log's attack power exceeded
the sum of the three UnitAttackPower fields by 209 on eight of 11
timestamps for Sacrificial Sword and 300 on five of five for Inventor's
Focal Sword. The whole log's median was 209. These observations do not
establish which item or character property causes the difference.

For each of 66 pulls, exclude its equipment snapshot and any nearby
snapshot whose paired reading could fall in that pull. Compare the
remaining log-wide and per-item medians using the logged attack power at
each landed swing. Expected base damage is the midpoint of the weapon
tooltip range plus corrected attack power times base speed divided by
14. Exclude Seal of the Crusader swings because the seal changes damage
and attack speed.

| Weapon | Pulls | Hits | Mean absolute error with log median | With item median |
|---|---:|---:|---:|---:|
| Sacrificial Sword | 57 | 1,159 | 5.68 | 5.68 |
| Inventor's Focal Sword | 9 | 140 | 15.09 | 8.11 |

The item medians agreed with the repeated offsets in the full sample.
Requiring three distinct matches and a strict majority is a judgement.
This comparison isolates the conversion of logged attack power. It uses
other snapshots in the same log, including later ones. Ordinary replay
already centers longer pulls on observed swing sizes. On 66 pulls at
100 trials each, white damage was unchanged and mean absolute Holy
Strike error fell from 42.83 to 42.75.

## Weapon changes during Maraudon, 15 December 2026

All 66 comparable pulls in snapshot 201 had a matched equipment snapshot.
The Sacrificial Sword was equipped for 57 pulls and the Inventor's Focal
Sword for nine. They have 1.9 and 2.2 second intervals respectively.
All 66 had a haste multiplier of 1. Dividing the first weapon's interval
by the second's base speed incorrectly gave a 1.295 second global cooldown
instead of 1.5 seconds.

At 100 trials per pull, matching the base speed and damage range reduced
mean absolute white damage error from 173.88 to 169.25. Holy Strike bias
fell from −3.09% to +0.38%, but its mean absolute error rose from 39.52
to 42.83. Total damage error rose from 323.19 to 323.46 per pull. Ending
mana and incoming melee damage were unchanged. Eight or more landed
swings still center the damage range on their observed mean. This is
a replay check and does not establish damage prediction accuracy.

## Crusader melee, 15 December 2026

The saved tooltips for Seal of the Crusader ranks 1 through 5 grant 35,
59, 107, 161 and 238 attack power and 40% faster attacks. Snapshot 191
had rank 5 active, 464 base attack power and a 25–47 damage weapon with
a 1.9 second swing. Adding 702 × 1.9 / 14 before dividing by 1.4 predicts
85.908–101.622 damage and 1.357 seconds. The character sheet showed
85.959–101.673 and 1.357 seconds.

Across 35 files, 447 landed swings with Crusader had at least five
nearby hits and five swing intervals outside the seal. The comparison
used the mean raw hit and median interval within 60 seconds, excluding
intervals with parries and correcting for Warchief's Blessing. Mean
absolute error before armor fell from 11.12 without the seal adjustment
to 5.46 with it. Predicted raw damage averaged 1.20 high. The check
uses nearby swings on both sides and cannot isolate equipment changes.

For intervals without a parry, the median time between swings with
Crusader was 0.714 times its local baseline on 277 pairs. Of 150 intervals
when the seal ended, 126 were within 80 ms of the hasted deadline and
two within 80 ms of the unhasted deadline. When the seal started between
swings, 40 of 49 matched the original unhasted deadline and none matched
the faster one. The 80 ms comparison window is a judgement. Parry haste
uses the period already in progress. Its interaction with the seal is
unverified. The comparison covers white swings, not Holy Strike.

Across 1,216 historical pulls at 200 trials, mean absolute error in
white swing counts fell from 0.816 to 0.761 per pull. Counts were still
1.91% low. Mean absolute error in white damage fell from 152.07 to
149.55 and in total damage dealt from 246.62 to 244.14. White damage
bias moved from −0.14% to +0.20%. The replay uses the opening or first
cast rank for the whole pull. The separate timed priority search does
not model these melee effects.

## Fully absorbed critical swings, 15 December 2026

In 35 files, all 2,937 enemy swings logged as full absorbs had a fifth
suffix field. It was 1 on 53 swings and nil on 2,884. Of the 2,597 in
replayable pulls, 38 were flagged critical. None of the 38 had a detected
block response. The median absorbed amount divided by the expected hit
after armor was 1.827 for those 38 and 0.911 for the 1,842 unflagged
swings without block evidence. This supports the twofold multiplier.

Across 1,216 historical pulls at 200 trials, the log count rose from
529 to 567 critical hits. Including those hits when estimating defense
from other pulls raised the simulation from 504.9 to 533.0, still 6.0%
low. Mean absolute melee damage error was 144.20 per pull, previously
144.23. Total melee damage bias rose from +0.10% to +0.31%. Ending mana
error averaged 62.17 on 1,016 comparable pulls. The historical fit uses
other pulls in the same log and level.

On 66 Maraudon pulls from snapshot 201 at 100 trials, five additional
critical hits brought the count to 95. Ordinary replay with the saved
sheet still predicted 91. With recorded swing outcomes, mean absolute
melee damage error fell from 164.69 to 158.32 per pull. Crushing blows
and some blocks remain uncertain on full absorbs.

## Effect of party heal timing on self-heals, 15 December 2026

Of 1,216 historical pulls, 57 had a recorded self-heal and 49 of those
also had party heals. Across those 49, the log credited 52,242 effective
health to self-heals. Each comparison used 100 trials with the same seeds.
The fixed party comparison applies gross heals at recorded times and
recomputes overheal at the simulated health of the player.

| Inputs held at recorded values | Effective self-healing | Mean absolute error per pull |
|---|---:|---:|
| Ordinary replay with recorded casts | 33,195 | 488.86 |
| Also enemy swing outcomes | 33,474 | 484.42 |
| Also party heals, with swing outcomes rolled | 46,473 | 151.71 |
| Both enemy swing outcomes and party heals | 51,164 | 53.24 |

The report reproduced the last row on all 49 pulls. On the 52 Maraudon
pulls in snapshot 201 with party heals and comparable minimum health,
mean absolute error in lowest health was 7.74 percentage points in normal
replay, 8.26 with recorded swing outcomes and 3.64 with both controls.
Only two of those pulls had self-heals. Their corresponding errors were
44.93, 20.75 and 0.00 health.

Recorded self-heals often occur because the player was already hurt.
A simulated healer can arrive first and leave little missing health for
that cast. Replaying the party's choices helps isolate the discrepancy.
It cannot predict how the healer would respond to different gear or casts.

## Gear table memory, 15 December 2026

The full gear data rebuilt from level 50 snapshot 201 and its saved
measurements matched the existing table before compression. In three
fresh Lua 5.1 runtimes per version, the retained increase after a full
collection fell from 484.36 to 401.93 KiB. Both versions produced the
same 288 chat lines across five gear objectives, 1,530 lines on 48 item
hovers with and without Shift, and 33 aura choices in the mock. The aura
check chose Retribution in every case. These are mock results and do not
measure client memory or exercise every aura.

## Wisdom with paired recovery, 15 December 2026

Of the 12 exports in the earlier Wisdom comparison, 11 retained a usable
spellbook, including three in the pinned 9 December save. Shen'dralas
snapshot 179 was slimmed. These results cover 152 pulls and 4,800 seconds
of combat with the installed orders and 30 trials per pull. Each export
used a separate range of seeds. Enemies kept their recorded departure
times. The comparison cannot measure a change in time to kill.

All seven tested plans increased mean damage taken, with or without an
extra wait for mana. With no extra waiting, judging Wisdom below 12%
and holding the seal to 57% with one enemy cost 1.5% threat per second
and added 1.2% damage taken. Allowing the hold with more enemies raised
threat per second by 1.2% and damage taken by 3.7%. The other plans
judged at 8%, 20% or 30% with single-enemy holds to 57%, 40% or 50%
respectively, or judged at 10% or 20% without holding.

With extra recovery to the lower of 40% and the recorded opening,
the single-enemy 12% plan saved 6.2 seconds at 5% of maximum mana per
second, or 51.7 seconds at 0.6%. It increased damage taken by 1.4%.
The unrestricted 12% plan saved 29.3 or 243.9 seconds and increased
damage taken by 3.9%. The slow case rescales waiting time only. Both
rates are scenarios from the earlier comparison. These results do
not support changing the live order.

## Mana carried between paired trials, 15 December 2026

Snapshot 201 provided 66 Maraudon pulls, 63 of them following another
pull without a break. In a control run with the same casts on both sides,
comparing to the mean recorded ending across 30 trials changed 1,358 of
1,980 endings by more than 0.001 mana. The mean absolute difference was
85.66 mana and the extra drinking averaged 5.13 seconds per run.
Subtracting the ending from the corresponding trial and using distinct
seeds across pulls gave identical endings and zero extra drinking in
both comparison groups.

Using the installed orders, the Auto report and the Wisdom report's
baseline agreed on 178.14 seconds of modeled extra drinking and 266,067
damage taken per run. This checks consistency. It does not measure how
long a player would drink. The comparison holds enemy lifetimes and
between-pull recovery fixed. A mana surplus or deficit can change the
amount recovered at the cap in a real run.

## Target reads during panel updates, 15 December 2026

In the Lua mock, `tests/measure_scenarios.py` made 300 target existence
checks in a minute in town before sharing the preview reading and 60 after.
In the 60-second three-enemy pull, target GUID calls fell from 604 to 364,
existence checks from 758 to 632 and death checks from 482 to 362.
The comparison loaded the three previous rotation files from `749aeea`
with the same mock and addon version. The saved pull records matched for
this pull and for five short pulls. Allocations in handlers for the
60-second pull stayed at 2,209 KB. The five short pulls ran 129,927
addon lines instead of 128,852. These counts do not measure client CPU
time. Check the panel in game after a target change.

## Redoubt charges identify hidden blocks, 15 December 2026

With a spike response somewhere in the pull, 719 fully absorbed swings
had no other visible block or full absorb on any enemy within 120 ms.
Of the 189 followed by a Redoubt charge loss within 120 ms, all had
independent evidence from a spike or Holy Shield, 126 before the latest
Maraudon session and 63 in it. Another 110 had independent evidence
without a charge loss. Absence of a charge loss cannot rule out a block.
An aura removal alone can be expiration and is excluded.

On 1,216 pulls, 298 more blocks in 141 pulls met the charge test without
a damage response. All were in pulls without a recorded spike. Their
longest delay was 26 ms. Counting them raised the observed total from
12,128 to 12,426 against 12,579.88 simulated blocks in the 200-trial
comparison. Bias fell from +3.73% to +1.24%. Mean absolute error fell
from 2.150 to 2.109 blocks per pull. This corrects the observed count.
The ordinary simulation never reads those charge events to decide a roll.

## Talent triggers on special attacks, 15 December 2026

For each incoming ability, exclude another attack within 60 ms on
either side and require 60 ms of trace after it. Count subsequent aura
applications in that window. Reckoning also counts a new charge.
Redoubt also counts a refresh. Exclude the first 1.5 seconds and any
block less than 1.5 seconds after a Reckoning gain when checking block
triggers. The simulation uses the tooltip lockout after a block gain
only. This sample restriction can exclude some eligible blocks after
critical hits.

Before the last Maraudon session, 47 of 148 isolated special blocks
outside Bladestorm triggered Reckoning. In that session 13 of 26 did.
The existing rank chances predict 44.9 and 9.9. Bladestorm had zero
of 71 despite 21.5 expected if eligible. In 1,216 historical pulls at
200 trials per pull, including eligible special blocks reduced extra
attack bias from −6.09% to −0.27% and mean absolute error from 0.354
to 0.336. Mean absolute modeled threat error fell from 527.46 to 524.01.

The named melee attacks in `pipeline/replay_defense.py` triggered
Redoubt on 148 of 1,281 attempts before Maraudon and 19 of 116 there,
including 33 misses, dodges or parries across the two samples. Bladestorm
had zero of 315. Keep the 10% tooltip chance. Adding these attempts
reduced Redoubt proc bias from −3.81% to −0.23% and mean absolute error
from 1.408 to 1.380. Melee damage bias fell from +0.35% to +0.10%.
Ordinary block bias rose from +2.55% to +3.73%. The name list can miss
new attacks. These checks concern the validation replay only.

## Block responses in historical replay, 15 December 2026

Across 1,216 pulls, 39 began with Redoubt active. The simulator now uses
the remaining duration and charges. A fresh application or refresh without
a charge count uses the talent's five charges. Special attacks already
enter the replay after the logged block reduction. The comparison below
adds only the responses to those blocks.

Of 812 visible special blocks, 166 were Bladestorm. With no competing
block within 120 ms, Bladestorm spent zero Holy Shield charges in 55
cases and zero Redoubt charges in 95. Excluding Bladestorm, every isolated
block with Holy Shield active spent a charge and returned a hit or miss,
86 before the last Maraudon session and 29 there. Of 396 with Redoubt,
367 lost charges and the others showed refreshes. In Maraudon, Shield
Specialization returned mana on 25 of 25 isolated blocks at least three
seconds after the previous return and zero of 28 earlier blocks.
Before that session the counts were 174 of 188 and one of 210.

With a spike equipped and no competing block on the same attacker, 273
melee ability blocks returned a spike. Shoot, Hooked Net, Throw and Boulder
returned none across 39 blocks. The named melee list includes this
session. It needs another run to test unfamiliar attacks.

With 200 trials per pull, the mean absolute errors before and after were
0.219 and 0.180 Holy Shield blocks, 21.41 and 17.74 Holy Shield damage,
11.74 and 9.92 spike damage, 0.716 and 0.669 refunds, and 65.18 and
62.21 ending mana on 1,016 comparable pulls. Ordinary block bias went
from +3.35% to +2.55%. Absolute errors barely changed for ordinary blocks
(2.135 to 2.136) and melee damage (144.24 to 144.22). Reckoning extra
attack error rose from 0.348 to 0.354.

For the second replay only, check for a spike elsewhere in the pull,
a complete 120 ms response window and no other possible block from the
same enemy within 120 ms. A spike followed 2,379 of 2,381 visible blocks
before the last session and 976 of 980 in it. Treating a missing response
as evidence against a block is a judgement. On 66 Maraudon pulls at 100
trials, this excluded blocks on 107 of 109 unexplained absorbs. The
diagnostic predicted 981.0 ordinary blocks against 980 recorded, down
from 1,012.7. Mean absolute spike damage error fell from 12.99 to 6.76.
Melee damage error rose from 155.58 to 164.57. This uses combat outcomes
and does not establish predictive accuracy.

## Priority order equivalence, 15 December 2026

Snapshot 201's 11 Maraudon encounter groups used 96 or 192 orders each,
six initial trials and 30 final trials per pull, starting at seed zero.
Both the unrestricted and ending-mana searches used the same casts outside
the rotation. With matching ability sets and reserves, a different order
needs its own trial only if another ready and affordable spell precedes
a chosen cast. Without a cast, the minimum price that can wake the policy
is independent of order.

The serialized profiles, including all finalist scores, matched byte for
byte. The two searches together ran 60,541 simulated fights instead of
178,206. Process CPU time for the group comparisons fell from 245.1 to
81.5 seconds. This measures the PC on this recording. It does not establish
accuracy against a new pull.

## Complete sets without one copy, 15 December 2026

Two builds for snapshot 201 used the same 11 Maraudon profiles with cumulative
pack enemies and no event corrections. The addon data structures compared equal
with and without the inventory review. All searches enumerated every legal
combination of the modeled candidates. There were 54 comparisons for four
pieces. Excluding Earth Warder's Vest reduced the best ending mana by 39.89
to 256.33 across nine profiles. Excluding Cloak of Hermitic Bliss cost 0.006
to 0.040 mana across four. Those fractions are below the resolution of a
recorded mana reading. These are modeled differences on the same pulls.
They do not measure the effects of actually equipping the sets.

## Mana before post-combat recovery, 15 December 2026

Snapshot 201's Maraudon validation replayed 66 pulls at 100 trials each. Eight native traces
continued more than a second after the final matched addon combat. Seven had a usable mana
reading in that last second. Mean absolute error at the reading was 63.2 mana and fell to
19.6 with Shield Specialization and Wisdom returns held to the log. Pull 56 lacked a fresh
reading. Pull 72 had one at combat exit but none at the end of the full trace.

The six comparisons with both readings averaged 70.0 absolute error at combat exit and
222.5 at the end of the trace. Most of the difference came from native pull 52. The log
showed 392 mana near the end of addon pull 463 against 382 predicted. After another 13.8
seconds of native events, it showed 1,732 against 765 predicted. This locates the discrepancy
without identifying the source. The [post-combat observations](#recovery-between-addon-pulls-15-december-2026)
describe the unexplained gains.

## Recovery between addon pulls, 15 December 2026

In a scan of the first minute after 275 recorded combats with subsequent events,
three Maraudon gaps showed large recurring mana gains without a matching logged
Cannibalize return. After addon pull 463 the balance rose from 477 to 1,634
over ten seconds. Mana Spring accounts for 40, Spirit for about 210 and two
Mana Well ticks for 58. That leaves about 85 mana per second. The same calculation
after pull 481 gives 85 per second over six seconds. After 524 the balance
rose from 1,176 to 1,830 in six seconds, including 24 Mana Spring and about
122 Spirit, again leaving about 85 per second. An earlier saved Drink tooltip
(1135) lists 83 per second. No application in those gaps confirms the source.

In the mock, combat exit, a retry after a hidden reading and the first Drink
observation stayed separate. Reprocessing the 100 existing probes preserved
all audit results and returned an empty recovery list. The three-enemy mock
ran 383,760 Lua lines and allocated 2,209.0 KB in 60 seconds versus 383,684
and 2,210.0 KB. Ten-minute retained growth was 217.1 KB versus 216.9 KB.
No live exit or drink sample is available yet.

## Event setup without rate calibration, 15 December 2026

On the 103 pulls from 24 November and 84 from 14 December, the log sheet reconstruction with
one fixed-return replay per pull took 5.45 and 5.36 seconds of process CPU. With the additional
rate calibration it took 16.97 and 15.48 seconds. The JSON outputs matched byte for byte for
all 1,216 archived pulls, both the fixed-return diagnostics and the regular 200-trial results.

For level 50 snapshot 201, the 66 replayable Maraudon pulls had identical event setups,
hit tables at level 48, encounters, initial states and cast lists. Preparation took 2.27
seconds of process CPU versus 7.52. A comparison against an earlier encounter export gave
small differences. With the same current enemy data, the four cumulative comparisons and
all their event checks matched exactly, including ability values and consistency results.

## Archived mana income and prices, 15 December 2026

The November logs include continuous passive income as well as periodic Mana Well ticks.
On 23 November, 1,105 seconds of eligible intervals with gains under 10 mana averaged 15.6
mana per five seconds. The earlier method treated the frequent five-mana gains as the well.
The smallest recurring well tick seen separately was 15 on 15 November. The cutoff of 10 is
a judgement. Exclude the last second of the five-second rule because Spirit can return early.
Keep zero gains, exclude capped readings and logged gains, and require five seconds of total
eligible time. Use up to three other pulls on either side at the same level in the same log.
This is a reconstruction with access to later pulls. In a preliminary comparison without
reapplying caps, using two to eight neighbors per side gave 27.4 to 27.8 mean absolute error
with recorded returns, against 30.3 with the whole group.

Across the instant spells in `log_sheet_replays.DISCOUNTED`, 2,796 of 2,819 isolated payments
matched 90% of the listed mana rounded to even at half a point. That price was the mode for
all 62 observed pairs of spell ID and listed price. For example, 11 of 11 Exorcism payments
at 85 were 76 and 224 of 228 Consecration payments at 235 were 212. The 5/5 Benediction
tooltip applies to instant casts. Hammer of Wrath at 295 cost 295 on its isolated payment.
Cleanse at 98 and 101 uses the level 49 and 50 spellbook prices 79 and 82. The one isolated
payment at 101 was 82. Blessing of Wisdom at 45 and 90 cost 33 and 66 in the spellbook
and on one isolated payment each. Different prices for the same simulation name within one
pull keep the sheet estimate. The comparison used adjacent readings at most 100 ms apart,
excluding simultaneous gains.

All 1,216 pulls used the same casts and 200 trials each. Of those, 1,016 had comparable
direct ending mana. The last column fixes Shield Specialization and Wisdom to the recorded
returns to isolate spending and passive income.

| Historical reconstruction | Mean absolute error | Aggregate bias | Mean absolute error with recorded returns |
|---|---:|---:|---:|
| Before | 79.37 | -4.71% | 41.53 |
| Separate continuous income | 65.58 | -0.70% | 23.42 |
| Also use recorded prices | 65.18 | -0.64% | 22.63 |

At levels 35 through 39 (207 pulls), mean absolute error fell from 143.33 to 88.97.
On Maraudon (69 pulls), it rose from 105.61 to 106.18. With recorded returns the
Maraudon error fell from 52.36 to 52.27. No reserve or live price uses this fit.

## Idle action bar reads, 15 December 2026

The town mock requested no highlights for 180 consecutive one-second updates. The initial
scan still reads the buttons, as does a slot change. Without a request the panel can defer
checking for new buttons and changed macros until it needs a highlight. Clearing the last
highlight still hides it.

| Lua mock, 60 seconds | Lines before | Lines after | KB allocated before | KB allocated after |
|---|---:|---:|---:|---:|
| Town, first minute | 74,469 | 41,798 | 244.6 | 219.8 |
| Dungeon, out of combat | 89,964 | 57,269 | 465.3 | 443.1 |
| Three active enemies | 383,717 | 383,684 | 2,220.8 | 2,210.0 |

The next two idle minutes each ran 41,798 lines against 67,264. Ten-minute retained growth
was 216.9 KB against 216.1 KB. The measurements include the mock's API allocations. The client
still needs a check for late-loading bar addons, macro changes and frame time.

## Boss gear scores by swing school, 15 December 2026

Maraudon pull 69 (Noxxion and five adds) had 23 swing attempts, all Nature, and zero blocks.
Of 3,538 damage taken from swings, the event replay predicted 1,087 with physical swings and
3,521 with elemental swings. Expected blocks fell from nine to zero. Pull 61 (Razorlash with
adds) had 32 physical and five Nature attempts. Noxxious Scions accounted for 13.5% of attempts
and 5.4% of expected raw swing damage using the mean raw hit per enemy. The event replay went
from 2,287 damage to 2,549 against 2,577 logged. Each comparison used 200 trials.

The separate gear calculation scales the encounter's typical raw hit by these shares and
assumes independent attack order and facing. Snapshot 201 had 10 Nature resistance. Across
29 damaging Nature swings, two partial resists removed 50 of 5,555 raw damage. Classic's
mean at level 48 is 3.125%, higher than the observed 0.9%. This sample does not establish
the resistance curve. Treat the following resistance estimates as tentative.

| Profile | Armor per point | Block value per point | Nature resistance per point |
|---|---:|---:|---:|
| Noxxion with adds, physical assumption | 0.0468 | 2.9231 | 0 |
| Noxxion with adds, measured schools | 0 | 0 | 0.8655 |
| Razorlash with adds, physical assumption | 0.0329 | 1.6452 | 0.0058 |
| Razorlash with adds, measured schools | 0.0283 | 1.2908 | 0.0978 |

Values are in Stamina equivalents. Both profiles kept the equipped set against all four
saved alternatives. Earth Warder's Vest moved from -47.62 to -17.41 on Noxxion. Each named
profile has one recorded pull. Pack scores use their separate cumulative comparisons.

## Elemental swings, 15 December 2026

The damage school in SWING_DAMAGE identifies 41,871 physical, 557 Arcane, 43 Frost, 29 Nature
and 8 Fire hits on the player in 35 logs. No elemental hit showed a block, compared with 10,260
physical hits. Creatures with elemental swings also had 61 misses, 50 parries and 42 dodges.
None showed a full block. Fully absorbed swings can hide blocks. Raw Arcane hits totaled 27,409
against 27,812 damage plus absorbs, inconsistent with applying the character's armor to those hits.
The model retains general damage reduction and absorbs. It omits partial resists on elemental
swings in the event simulator (three observed).

Every one of the 594 creature IDs with damaging swings had a single school. Using other creatures
of the same ID predicted 598 of 598 elemental hits with such a sample. No elemental ID appeared
in another session. Historical replay uses landed swings of that ID in the same pull, including
for missed attempts. The finite-health planner uses the pooled creature profile. Both assume
physical damage for missing or conflicting schools.

Across 1,216 pulls at 200 trials per pull, 29 results changed. Mean absolute error per pull fell
from 158.11 to 144.24 melee damage, 2.28 to 2.14 blocks, 253.04 to 251.89 damage dealt and
543.69 to 539.84 modeled threat. Aggregate melee bias went from -0.8% to +0.1%. On 1,016 pulls
with end mana the mean absolute error fell from 81.87 to 79.37 but aggregate bias worsened from
-4.3% to -4.7%. These replays use recorded timings, casts and hit sizes.

In Dalaran (36 pulls) mean absolute melee error fell from 448.42 to 76.49, melee bias from
-31.1% to +1.5%, block bias from +114.0% to +5.8% and end mana bias from +43.5% to +15.5%.
The 84 Maraudon pulls improved from 261.10 to 222.35 mean absolute melee error.

At level 50 the four cumulative orders passed their consistency checks. The base priorities,
Hammer choices and aura choices were unchanged. Of 823 complete encounters, 10 of 357 small packs
and 9 of 287 large packs included elemental attackers. For those subsets, 100 paired trials per pull
with the selected base priority and group healer raised weighted mean damage taken from 89 to 407
and 1,756 to 2,568 respectively. None occurred in the two samples of 24 used for average pack
gear corrections. The named encounter rate model is a separate calculation.

## Single-target seal grids by enemy, 15 December 2026

Snapshot 201 at level 50 used 168 ordinary single-target encounters (19 projected) and 161 boss
encounters (28 projected). The cumulative enemy levels were 49 and 50, with raw swings of 257 and
325 every 2.79 and 3.00 seconds respectively. Compared with the Maraudon-only grid, 65 ordinary
and 59 boss choices changed among the 280 samples per enemy. The alternative still needs at least
1% of maximum mana more than Fury at the end of the projection.

At the recorded opening mana and duration of 148 ordinary and 130 boss pulls with usable readings,
testing both Fury states changed three of 556 lookups from Crusader to Fury. All three were bosses.
This counts table choices before eligibility and cooldown checks. No alternative had four agreeing
corners in any of the 234 open rectangles per grid, including the older grid. An exact mana or time
coordinate is therefore necessary for an alternative with this snapshot. This comparison does not
establish an improvement in play. Hidden combat mana, opening seals and the basic orders are unchanged.

In the Lua 5.1 mock the packed and expanded cumulative choices produced identical hints at 2,460
inputs per enemy. Twenty passes took 0.42 seconds of process CPU for either format on ordinary
targets and 0.44 packed versus 0.41 expanded for bosses. Loading both strings retained 0.83 KB
after collection versus 66.23 KB for the single older table in fresh runtimes. The 60-second
three-enemy mock ran 383,717 lines and allocated 2,223.2 KB versus 383,233 lines and 2,220.8 KB.
Ten-minute retained growth was 215.8 KB versus 216.4 KB. Client timings remain unmeasured.

## Seal table lookup in the mock, 15 December 2026

Snapshot 201's 280 seal rows and a reversed copy gave identical choices at 2,460 inputs. The test
covered Fury on and off, 5% to 105% mana and 2.5 to 75 seconds remaining in steps of 2.5 on each axis.
Twenty passes through the mock took 0.39 seconds of process CPU with direct indexing and 1.03 seconds
with the fallback search. The three-enemy scenario uses neither single-target lookup and stayed at
383,233 Lua lines and 2,220.8 KB allocated in 60 seconds. Retained growth over the ten-minute mock
session was 216.4 KB against 215.9 KB previously. No client timings are available.

## Timed search against the prior implementation, 15 December 2026

I ran `performance_report.alternatives` at width 64 on the same 66 prepared Maraudon pulls with
the search at `d377c2a` and the revised search. The serialized results matched for all pulls, including
casts, reserve checks, issues and totals. One paired run took 17.70 and 11.27 seconds of process CPU
time respectively. This measures only the alternative searches, excluding log parsing and report generation.

## Mana probe work in the mock, 15 December 2026

The 60-second three-enemy pull in `tests/measure_scenarios.py` ran 402,955 addon Lua lines with 2,221.7 KB
allocated before simplifying flag and price checks. It ran 383,233 lines with 2,220.8 KB afterwards.
The mana recorder's 121 saved rows and cast times were identical. These counts exclude client CPU time.

## Retribution Aura against enemy abilities, 15 December 2026

The simulator treats direct melee attacks that deal damage as eligible to trigger Retribution Aura.
Physical school alone is insufficient. In the log beginning 14 December at 21:44, none of 29 isolated
Sonic Bursts or 26 Throws drew a response. The corresponding figures for Strike and Trample were 60 of
61 and 13 of 13.

I grouped positive direct spell damage by English ability name and damage school. I required no second
damaging event from the attacker within 100 ms and another aura response outside that window within
five seconds, as evidence that the aura was active. A response was a hit or miss back at that attacker
within 100 ms. The time windows and the cutoff of ten observations with 95% responses are judgements.
In the earlier logs, 15 groups met the cutoff with 1,230 responses in 1,234 events. In the 21:44 log
these groups drew 79 responses on 80 hits. Unclassified abilities drew 41 on 381, including all 21
Sinister Strikes. The replay skips timestamps with multiple incoming spells because the spell damage
at one timestamp is combined. A separate random stream keeps ordinary swing rolls unchanged.

With 200 trials per pull on 1,216 reconstructed pulls, mean absolute aura damage error fell from 46.25
to 34.67 per pull. The total rose from 471,381 to 490,845 against 509,083 recorded. Mean absolute
damage dealt error fell from 257.07 to 253.04 and modeled threat error from 558.38 to 543.69.
Melee damage taken was unchanged. On snapshot 201's 66 Maraudon pulls with 100 trials each, aura
damage bias fell from −4.6% to −2.4%. Total damage bias rose from +0.5% to +0.8%. This comparison
uses recorded attackers and does not change the live aura selection.

## Target GUID reads in the mock, 15 December 2026

In combat with a target, hidden cooldowns, judgement tracking and a seal setup table, 100 direct panel
refreshes called UnitGUID for the target 500 times before sharing the reading and 100 times afterwards.
The mock checked three consecutive refreshes with a readable target, a secret GUID and another readable
target. The hidden read cleared the lifetime sample and the next sample belonged to the new target.
This is a count of API calls. It does not measure the client's frame time.

The standard 60-second three-enemy pull in `tests/measure_scenarios.py` ran 403,678 addon Lua lines
and allocated 2,223.3 KB before sharing target reads. It ran 402,955 lines and allocated 2,221.6 KB
afterwards. Retained growth over the ten-minute mock session was 215.8 KB in both runs. Other scenarios
did not consistently improve. There were no mock errors.

## Affordability through pull 565, 15 December 2026

The save had 100 probes with no failures or caps. Fourteen pulls did not align, ten without casts and
four without reliable matches. Of 3,997 rows, 241 were unaligned, 1,870 near a cast or resource change,
64 had changing readings, 1,381 lacked a reading, 273 had one nearby and 168 had stable readings on both
sides. All sampled spell IDs had confirmed ranks and fixed prices. No usable or shortage flag disagreed
with a bracketed native reading. The table counts rows and distinct pulls separately. Both columns can
contain the same pull.

| Spell ID | Price | Covered rows / pulls | Short rows / pulls | Highest short | Lowest covered |
|---|---:|---:|---:|---:|---:|
| Holy Light 1042 | 275 | 133 / 45 | 13 / 5 | 265 | 288 |
| Holy Light 3472 | 365 | 132 / 44 | 14 / 6 | 288 | 451 |
| Holy Light 10328 | 465 | 130 / 44 | 16 / 6 | 451 | 476 |
| Righteous Fury 25780 | 339 | 132 / 44 | 14 / 6 | 288 | 451 |
| Consecration 26573 | 122 | 144 / 46 | 2 / 2 | 72 | 144 |
| Consecration 20116 | 212 | 138 / 46 | 8 / 5 | 207 | 231 |
| Consecration 20922 | 288 | 133 / 45 | 13 / 5 | 265 | 288 |
| Holy Shield 20927 | 135 | 144 / 46 | 2 / 2 | 72 | 144 |

The nine nearby conflicts came from five samples, all with a target. In each case the readings on opposite
sides crossed the disputed price. Pulls 466, 479, 487, 491 and 512 moved from 251 to 280, 109 to 138,
273 to 290, 192 to 221 and 260 to 311 mana respectively. The exact tick time is unknown. A one-sided
reading cannot settle whether the flag lagged.

For a hypothetical Consecration with 135 mana held for Holy Shield, 146 bracketed samples supported
both rules. Twenty-two lacked a required check. Direct checks exceeded the budget three times. Requiring
a usable spell covering the total never exceeded the budget but chose too low a rank or waited five times.
On the 258 usable nearby samples, direct checks exceeded the budget 12 times. The stricter rule did so
zero times and fell short of the affordable rank ten times. These observations do not measure the effect
of changing priorities on threat, damage taken or time spent drinking. Live advice stays unchanged.

## Replaying Power Word: Shield, 15 December 2026

Across 35 logs the player received 90 applications and one refresh. On all 90 matched removals the
remaining capacity equaled the latest grant less subsequent absorbs from that caster. Six of seven
removals with capacity left occurred after 30 seconds and one after 22. The replay allows 30 seconds,
replaces the pool on refresh and honors earlier removals with capacity left. A removal at zero depends
on the damage rolled, so each trial determines depletion independently.

Grouping absorbs by attacker and millisecond gave 187 pairs of Light's Fury and Power Word: Shield.
Light's Fury appeared first in 183. Power Word: Shield preceded Templar's Bulwark in the only pair
of those spells. The simulation uses that order. Simultaneous hits can share a timestamp, and the
Bulwark order needs more evidence. For spell hits the replay restores the absorbed part of the
incoming hit before applying shields. Melee already starts from raw swings.

Using 100 trials per pull, snapshot 201's 12 shielded Maraudon pulls showed 9,151 damage absorbed
against 9,042 predicted. Mean melee damage bias on these pulls fell from +36.5% to +6.2%. Over all
66 pulls mean absolute melee damage error fell from 383.30 to 303.45. With the known swing outcomes
fixed it fell from 283.02 to 190.35. The 55 usable minimum-health readings differed from the ordinary
simulation by 7.67 percentage points on average.

I checked 73 qualifying pulls in 13 other logs using the character sheets reconstructed by
`log_sheet_replays`, with the same casts and seeds in both runs. The replay absorbed 26,001 damage
against 25,912 logged and predicted 199,218 melee damage taken against 199,818 logged. Omitting the
shields predicted 219,470. Mean absolute melee damage error fell from 361.46 to 211.69 per pull.
These logs also contributed to the shield order and duration measurements. The comparison checks
the replay of known grants, not the likelihood of receiving a shield on a future pull.

## Passive mana on Earth Warder's Vest, 15 December 2026

I compared the item records in snapshot 201's export with a new parse of the same save. The 17 equipped
items, six bag items and one bank item kept the same stats. Earth Warder's Vest was the only change to
the unscored effects. The tooltip shows 6 Mana per 5 sec and the stat token already supplies 6 MP5.
With both sources present the export still reports 6. The mock tooltip also counted the bonus once with
and without the token. Whether the client returns both sources on an unseen item needs a live check.

## Hammer of Wrath after an objective change, 15 December 2026

Snapshot 201's rotation comparison passed the four consistency checks and included the values of the
abilities in cast order. In paired trials the single-attacker profile kept Hammer of Wrath last. It
raised net threat from 349.6 to 361.4 per second on 99 pulls with a 0.4% increase in damage taken.
The other three profiles rejected it. The table gives the effect of adding it last, four trials per pull.

| Profile | Pulls | Damage taken | Net threat per second without | With | Extra mana spent |
|---|---:|---:|---:|---:|---:|
| 2 to 4 attackers | 357 | +1.8% | 465.0 | 460.1 | 115 |
| 5 or more attackers | 287 | +2.6% | 499.4 | 484.2 | 52 |
| Boss | 80 | +1.4% | 351.3 | 350.5 | 56 |

I repeated the pack comparison using the level 50 Survival, Sustain and Speed priority lists, the group
healer, four paired trials per pull, seed 513000 and the report's rounded 2.32 threat per mana. Adding
Hammer of Wrath lowered net threat in all six comparisons and increased mean damage taken by 39 to 112
per pull. This checks the lists without the addon's changing mana or health thresholds.

The mock reproduced the error with two profiles sharing a spellbook. With the corrected selection and
snapshot 201's RotationData, all 20 single-attacker variants ended in Hammer of Wrath. None of the 40
multi-attacker or 36 boss variants included it. The check covered the default, encounter and opening
mana plans. It did not change any PC priority or measure casts on the client.

The 06:50 refresh still put Hammer of Wrath last on the eight named boss profiles and the generic boss
profile. Its boss check ran one seed of four trials per pull and kept the spell at 356.6 against 355.6 net
TPS. Claude Code repeated that check with the same order, pulls and mana value over 30 seed blocks of four
trials per pull. The first block reproduced the refresh exactly.

| Profile | Pulls | Damage taken change | Net TPS change, mean +/- SE | Blocks with a gain | Lowest health |
|---|---:|---:|---:|---:|---:|
| Boss | 80 | +1.15% +/- 0.04 | -1.50 +/- 0.30 | 4 of 30 | -0.32 pp in 30 of 30 |
| 1 attacker | 99 | +0.63% +/- 0.13 | +7.44 +/- 0.48 | 30 of 30 | -0.02 pp |
| 2 to 4 attackers (8 blocks) | 357 | +1.89% | -5.24 +/- 0.32 | 0 of 8 | -0.39 pp |
| 5 or more attackers (8 blocks) | 287 | +2.40% | -15.32 +/- 0.22 | 0 of 8 | -0.80 pp |

The single-seed decision was noise. `hammer_check` in `pipeline/live_encounters.py` now runs
`HAMMER_BLOCKS` = 8 seed blocks and keeps the spell only when the mean paired gain exceeds two standard
errors. With seed 9,000,000 the boss check gave -0.54 +/- 0.68 and rejects it. The single-attacker check
gave +6.69 +/- 1.06 and keeps it. The pack checks were already negative in every block.
`exorcism_check` uses the 8% `TOLERANCE` for its threat margin instead. Applying that margin to Hammer of
Wrath would also remove it from the single-enemy order, which is an objective change for the owner.

## Held-out swings in mixed packs, 15 December 2026

For each enemy with one to three known raw swings, I removed that enemy's swings. I compared the other
enemies' mean raw hit with the mean for the same creature ID and level, requiring three such samples
and at least one other kind in the pack. The sample includes full absorbs with a raw amount. I weighted
absolute errors with the level 50 planning history. On 821 swings in 220 pulls outside Maraudon, error
fell from 46.2 to 13.3 damage. On 132 swings in 29 Maraudon pulls it fell from 58.8 to 11.2.

The replay keeps known raw amounts and prefers the individual enemy's sample with three landed hits.
For sparse enemies it pools known amounts of the same kind and level, including the enemy's own. It still
uses the pack if that pool has fewer than three values. On 66 Maraudon pulls with 100 trials per pull,
seed 0, mean absolute melee error fell from 295.74 to 283.02 with recorded outcomes. With ordinary rolls
it changed from 383.46 to 383.30. This checks missing hit sizes in historical replays only.

## Power Word: Shield in Maraudon, 15 December 2026

In snapshot 201's 66 replayed pulls, SPELL_ABSORBED credited another player's Power Word: Shield with
7,501 melee and 1,650 other damage absorbed on 12 pulls. On those pulls, the log showed 23,866 melee
damage taken and 100 trials per pull predicted 32,923. On the other 54 pulls the log showed 169,546
and the simulation predicted 169,523. Aggregate agreement can hide errors in individual pulls.

With 3,390 enemy swing outcomes fixed and 109 full absorbs still subject to a block roll, the replay
predicted 32,256 and 175,880 melee damage in the two groups. The shield explains part of the discrepancy.
The recorded amounts depend on the actual attacks and the shield remaining at each hit. They cannot tell
us how much a different character would absorb. The new attribution left every existing replay field unchanged.

## Recorded mana returns in Maraudon, 15 December 2026

With snapshot 201, the ordinary replay rolled Shield Specialization, Seal of Wisdom and Judgement of Wisdom.
Across 55 direct ending balances, the sum of absolute errors was 9.1% of the 58,270 mana observed. Replaying
all three sources at their recorded times and net amounts reduced that error to 1,708 mana (2.9%). Pull 52
accounted for 1,010 of the 1,708. See the [Mana Well check](#mana-well-before-camp-expiration-15-december-2026).
The fixed replay tests spending and passive income. Gear and rotation comparisons still roll the returns.

## Mana Well before camp expiration, 15 December 2026

Maraudon snapshots 188 to 190 show Mana Well restoring 29 mana every five seconds. Snapshot 201 lacks Camp
Benefits. Among 55 pulls with direct ending mana, 30 started with Camp Benefits. In 29 of those 30 pulls,
155 uncapped increases of 29 occurred within five seconds of spending mana, with no intervening logged gain
or payment. The other 25 pulls started without Camp Benefits and had no such increases.

With 100 trials per pull and seed 0, the simulator replayed 66 pulls on the recorded sheet. Using the
regeneration snapshot's aura list changed only the 30 qualifying ending balances. On all 55 pairs, mean
absolute error fell from 159.5 to 96.2 mana and total bias from −10.1% to −0.4%. On packs of five or more
attackers bias fell from −18.6% to −3.3%. These are results on the run used to identify the missing buff.

Pull 52 still ended 967 mana above the prediction. Its last addon combat window ended around 43 seconds.
The native trace continued through 56.4 seconds with periodic damage, Renew and Mana Spring. Five successive
two-second increases of 220 to 249 mana exceed the logged gains and normal regeneration. The cause is unknown.

## Precombat buff reads in the mock, 15 December 2026

With an enemy targeted, the rotation display mock fired 100 player UNIT_AURA events and refreshed the panel
after each one. With six readable buffs, calls to GetAuraDataByIndex fell from 1,400 to 700, including the
end of each list. The seal check and buff reminders shared one list per refresh. This measures API calls in
the mock. Client CPU time and memory use remain unmeasured.

## Active Devotion Aura in the comparison, 15 December 2026

Blackfathom Deeps snapshot 95 had 4,548 armor with Retribution. Snapshots 96 through 98 had the same equipped
links and 5,053 armor with rank 5 Devotion. The difference equals the active aura's 505 armor. These are three
saves from one switch. The comparison requires a measured armor bonus and a usable Retribution rank when
Devotion is active.

For a controlled replay, I compared level 50 snapshot 201 with a copy carrying Devotion and 505 more armor.
Both used the same level-weighted history, group healer, seed 90000 and four trials per pull. The fixed test
order was Judgement, Swift Judgement, Holy Shield, Holy Strike, Seal of Fury, Consecration without reserve.
The two starting sheets gave identical results for both candidates in every band. Mean damage taken with
Retribution and Devotion was 378.77 and 358.26 on 99 single pulls, 2,351.31 and 2,262.38 on 357 pulls of
2 to 4 attackers, and 5,077.43 and 4,909.15 on 287 larger pulls. This checks the simulation's handling of
the starting aura. It does not measure the benefit of switching in game.

## Resistance auras and Satchel of Potions, 15 December 2026

Incoming damage by school, from the 35 combat logs (enemy SWING, SPELL, SPELL_PERIODIC and RANGE damage on you,
by the zone in force). Shares of all damage taken in the zones near level 49:

| Zone | Melee | Nature | Physical spells | Shadow | Frost | Fire | Arcane |
|---|---|---|---|---|---|---|---|
| Maraudon | 69% | 22.8% | 6.3% | 1.4% | 0.1% | | 0.2% |
| The Drowned City | 67% | 2.9% | 21.3% | 5.1% | 3.9% | 0.1% | |
| Krol'dok Stronghold | 65% | 2.5% | 28.8% | 0.5% | | 2.3% | 0.6% |
| Uldaman | 81% | 3.8% | 6.2% | 0.5% | | 8.5% | |
| Zul'Farrak | 87% | | 5.3% | 0.5% | 1.3% | 6.0% | |

Paladins have no Nature Resistance Aura, so Maraudon's nature damage stays. The largest share a Shadow, Frost or
Fire Resistance Aura could act on is Uldaman's 8.5% fire. Even if the aura removed 15% of that school's damage, it
would lower damage taken by about 1.3%, against 4 to 6% for Devotion Aura ("Devotion Aura and Retribution Aura"),
so the event simulator's aura check compares Devotion and Retribution only. The rate model's encounter scores
give the resistance auras +0.00 on every Maraudon encounter.

Satchel of Potions (trinket, 10 minute cooldown): 88 uses. Matching each use to the effects on you logged at the
same millisecond, 25 restored 456 to 575 mana ("Restore Mana"), 13 healed 366 to 1,022 ("Healing Potion"), 13
applied "Speed", 12 dealt 150 to 200 Fire damage to you, 25 showed no effect, and one showed both mana and
Consecration. Per use that is about 140 mana and 90 health against 25 health of damage. An earlier count that
looked one second after the use matched the heals to the potion's own spell and missed them.

## Devotion Aura and Retribution Aura, 15 December 2026

The event simulator played every qualifying recorded pull of each trash band with the group healer, once with
Retribution Aura (the sheet as recorded) and once with Devotion Aura, which turns Retribution's damage off and adds
the learned rank's 505 armor ("Gives 505 additional armor", level 49 spellbook). The order was the live one:
Judgement, Swift Judgement, Holy Shield, Holy Strike, Seal of Fury, Consecration. Pulls are weighted toward level 49
as in `rotation_cumulative`. The first two columns come from a driver with two seeds of 4 trials (8 trials per pull);
the third is `live_encounters.aura_check` itself with 4 trials and another seed, on the export of 15 December 00:00.

| Band | Pulls | Damage taken, 8 trials | Damage taken, aura_check | Lowest health | Threat per second |
|---|---|---|---|---|---|
| 1 attacker | 95 / 99 | -5.7% | -5.8% (334.7 to 315.3) | +0.3 to +0.4 points | -3.3% |
| 2-4 attackers | 343 / 347 | -4.3% | -4.2% (1,970 to 1,887) | +0.7 points | -6.2% |
| 5+ attackers | 273 / 277 | -4.0% | -4.1% (4,558 to 4,373) | +0.5 to +0.9 points | -8.8% |

Lowest health rose with Devotion in every band, inside two standard errors, so the survival filter keeps both
auras. Damage taken then falls by more than the 2% survival tolerance (`TAKEN_TOLERANCE`), so Devotion is picked in
all three bands before threat is compared. Retribution would win only where damage taken differs by less than 2%.

Both comparisons leave out the rest of the party. Devotion's armor also reaches them, which lowers the healer's
load. Retribution's damage from enemies hitting them is not yours: the logs credit it to the party member who was
hit, so it adds neither threat nor damage to your pull.

With the same driver, Blessing of Might instead of Blessing of Kings (83 attack power against 10% of the five stats,
Fortitude on) lowered lowest health by 0.4 to 1.5 points across the bands, so Kings stays.

## Crit buffs that end within a run, 15 December 2026

The 14 to 15 December Maraudon run was exported with snapshot 188, taken at
23:54 with Rallying Cry up (melee crit 20.5%). Only 2 of its 41 pulls
started with the buff in the addon's opening record; snapshot 189 at 00:20
shows melee crit 10.7%. The replay kept the snapshot's crit for every pull
because the rule above only adds the buff's crit. In the log, melee crit
fell from 17.7% before midnight to 14.0% after, Seal of Fury crit from
17.4% to 11.9%, and Holy Strike crit from 21.6% to 12.0%.

`pull_sim_report.recorded_crit` now also takes a buff's crit points off
the recorded sheet's CRIT and HOLY_CRIT when the export lists the buff
among the snapshot's removed buffs with a crit effect and every addon
record of the pull's opening buffs lacks it. Attack power and spell power
already came from each pull's own readings.

`sim_errors.py` over 225 replayable pulls from 16 runs (13 from the live
save, 3 from the pinned 9 December save), 200 trials per pull:

| Group | Measure | Before | After |
| --- | --- | ---: | ---: |
| Maraudon, 15 December, 28 pulls | Damage dealt | +6.0% (z +5.8) | +1.1% (z +1.2) |
| Maraudon, 15 December | Modeled threat | +5.9% (z +6.3) | +1.4% (z +1.6) |
| Maraudon, 15 December | White swing damage | +9.9% (z +3.9) | +0.2% |
| Maraudon, 15 December | Seal of Fury | +14.6% (z +5.2) | +5.2% |
| All 225 pulls | Damage dealt | +0.5% | -0.5% |
| All 225 pulls | Modeled threat | +0.3% | -0.7% |
| All 225 pulls | Melee damage taken | -0.8% | -0.6% |

Cells with |z| of 3 or more went from 44 to 34 of 974 (2.6 expected by
chance). The largest that remain: Retribution Aura -3.5% over all pulls
and -10.3% against enemies six or more levels below; Reckoning attacks
+11.6%; Highvale Ranger and Gelihast misses; Shen'dralas ending mana -7.1%.
Lowest health with a healer is 3.8 points low (47 pulls, rank 0.62).

The Maraudon exports also needed Stoneskin (spell 10404, "Reduces
Physical damage taken by 22"), Resting and Welcoming Campfire in
constants.yaml. Stoneskin's flat cut per hit is in the logged hit sizes the
replays use; no sheet stat changes.

## Crusader opener and enemy lifetimes, 15 December 2026

The addon opens a single elite enemy with Seal of the Crusader when that enemy's lifetime in the rotation table
is 15 s or more (`R.canCrusade`). The event simulator checked the line on the 99 qualifying single-attacker pulls
(level 49 weighting, group healer, 16 paired trials each): Seal of the Crusader already up at the pull, then
Judgement and Seal of Fury ahead of the usual order, against the usual order with Seal of Fury.

| Fight length with Fury | Pulls | Damage taken | Threat | Damage | Lowest health |
|---|---|---|---|---|---|
| under 8 s | 44 | +15.6% | -7.0% | -7.0% | -0.25 points |
| 8 to 12 s | 31 | +9.5% | +0.7% | 0.0% | -0.12 points |
| 12 to 15 s | 8 | +7.7% | +0.8% | +0.4% | 0.00 points |
| 15 to 20 s | 10 | -1.4% | +9.4% | +7.5% | +0.50 points |
| 20 s or more | 6 | -2.6% | +8.1% | +6.5% | +0.63 points |

A second seed with 8 trials gave the same signs in every row. Below 15 s the opener raises damage taken past the
2% survival tolerance; from 15 s it takes no more damage and adds 8 to 9% threat. The 15 s line stands.

The lifetimes it reads were wrong for single enemies. They were the median life by name over all pulls, and most
kills are in packs, where the group's damage is split: on the 60 names killed both alone and in packs, the median
life alone was 0.546 of the median life in packs (weighted median of the per-name ratios). Unscaled, 367 of 439
names in the table were at 15 s or more, and the pack lifetime put only 20 of those 60 names on the same side of
15 s as their kills alone. `rotation_cumulative.lifetimes` now uses the kills alone where there are any and the
pack lifetime times 0.546 otherwise (45 of 60 on the right side); 154 of 465 names are now at 15 s or more.

1,118 of the 1,400 enemies with no death record have a single killing blow (overkill field 0 or more). On the
3,807 enemies with both, the killing blow came a median 0.017 s before the death (10th to 90th percentile 0.033 to
0.001 s), so a missing death now takes the killing blow's time. A killing blow up to 1 s after the pull's recorded
end counts: the two Primordial Behemoths killed alone died 0.15 and 0.43 s after it.

On the same 99 pulls, opening with Crusader where the old table said 15 s or more chose it on 84 pulls: damage
taken -0.5%, threat +4.2%, damage +2.9% against never. The new table chooses it on 28: damage taken -1.4%,
threat +5.1%, damage +4.0%. Choosing by each pull's actual length gives -1.5% and +5.0%, so the new table is
near the best any lifetime rule can do here. These pulls are also in the lifetime sample.

Primordial Behemoth: killed alone in 17.1 and 16.9 s, in packs in 20 to 39 s; its table lifetime is now 16.9 s,
so a lone Behemoth still opens with Crusader. Krol'dok Brute drops from 24.9 s to 10.8 s (one kill alone) and
opens with Seal of Fury.

## Banking mana with Seal of Wisdom, 15 December 2026

Your own use, from the 18 combat logs in the Logs folder (`habit.py`, project files `wisdom-work/`): 41 Seal of
Wisdom casts, 32 of them in combat. In combat you cast it at a median 12% of maximum mana (10th to 90th percentile
8% to 46%), with one enemy attacking on 10 of the 32 and two or more on 18. The next seal was Seal of Fury on 37 of
the 41, at a median 57% (25th to 75th percentile 14% to 90%), a median 26 s later. You never drank in these logs:
the out-of-combat refills faster than 40 mana per second (47 of them, about 100 mana per second, mostly 4 to 10 s)
come from Cannibalize (172 of its mana returns in the 6 and 8 December logs). You drink when you renew a food buff
or the healer drinks, which costs no extra time.

`pipeline/wisdom_plan.py` plays each of the 12 addon-recorded runs (180 pulls, 16 paired trials) in order with the
addon's Auto advice and with each Wisdom plan around it, carrying mana from pull to pull. With `--reserve 0` no pull
waits for mana: a pull opens at whatever the plan left, as you play. Differences against the advice without
Wisdom, summed over the runs (pull time stays at its recorded length, 5,120 s):

| Plan | Threat/s | Damage taken | Lowest health (points) | Wisdom mana | Mana at the end |
| --- | ---: | ---: | ---: | ---: | ---: |
| Judge Wisdom under 8%, hold the seal to 57% with one enemy | -0.6% | +0.5% ± 0.2 | -0.07 | 8,923 | +2.3 |
| Judge Wisdom under 12%, hold to 57% with one enemy | -1.6% | +1.3% ± 0.4 | -0.08 | 23,394 | +4.4 |
| Judge Wisdom under 12%, keep the seal with one enemy | -1.7% | +1.3% ± 0.4 | -0.08 | 23,482 | +4.8 |
| Judge Wisdom under 20%, hold to 40% with one enemy | -1.8% | +1.3% ± 0.6 | -0.24 | 29,129 | +5.4 |
| Judge Wisdom under 30%, then Seal of Fury | -2.4% | +0.8% ± 0.4 | -0.26 | 30,315 | +0.6 |
| Judge Wisdom under 30%, hold to 50% with one enemy | -3.1% | +1.5% ± 0.5 | -0.31 | 36,749 | +7.4 |
| Judge Wisdom under 12%, hold to 57%, any number of enemies (your habit) | +0.3% | +4.2% ± 0.4 | -0.70 | 43,359 | +6.5 |
| Judge Wisdom under 30%, hold to 50%, any number of enemies | +0.3% | +6.6% ± 0.7 | -1.01 | 74,182 | +11.8 |

No plan changed deaths. Every plan costs damage taken, and those on one enemy also cost threat, in proportion to
how much Wisdom they use; the hold level barely matters because a one-enemy pull ends before mana climbs far. With
drinking counted instead (`--reserve 0.4 --rate 0.006`, waiting at spirit regen up to 40%), the same plans saved
75 to 480 s of waiting over the runs, which is where the earlier case for banking came from. Since you don't wait
for mana, the replays favour the addon's existing rule: Seal of Wisdom and its Judgement only when Holy Shield
lacks mana.

With enemies dying from damage (`--finite`, `pull_sim_report.finite_encounter`), a pull where you deal less damage
lasts longer and its enemies keep swinging. Checked first with your recorded casts: 166 pulls replayed in 5,129 s
against 5,101 s recorded (mean absolute difference 0.6 s a pull). Over the same 12 runs (166 pulls in this run of
replay_exports; two Maraudon runs were skipped for buffs missing from constants.yaml), against the advice without
Wisdom (5,124 s of pulls):

| Plan | Time (s) | Threat/s | Damage taken | Lowest health (points) | Deaths |
| --- | ---: | ---: | ---: | ---: | ---: |
| Judge Wisdom under 10% | -0.1 ± 7.4 | -1.0% | +1.2% ± 0.4 | -0.28 | 0 |
| Judge Wisdom under 30% | +8.5 ± 8.7 | -2.7% | +1.4% ± 0.3 | -0.17 | 0 |
| Judge Wisdom under 8%, hold to 57% with one enemy | +5.1 ± 5.3 | -0.7% | +0.8% ± 0.2 | -0.17 | 0 |
| Judge Wisdom under 12%, hold to 57% with one enemy | +6.5 ± 7.3 | -1.6% | +1.5% ± 0.5 | -0.29 | 0 |
| Judge Wisdom under 30%, hold to 50% with one enemy | +9.8 ± 8.2 | -2.6% | +1.5% ± 0.4 | -0.29 | 0 |
| Judge Wisdom under 12%, hold to 57%, any number of enemies | -19.4 ± 7.0 | +0.9% | +3.5% ± 0.5 | -0.91 | 0 |
| Judge Wisdom under 30%, hold to 50%, any number of enemies | -28.5 ± 8.4 | +1.4% | +5.4% ± 0.4 | -0.89 | 0 |
| Judge Wisdom under 50%, hold to 70%, any number of enemies | -33.2 ± 9.9 | +0.3% | +7.6% ± 0.6 | -1.27 | +0.06 |

Every plan still raises damage taken. Holding the seal on packs finishes the runs up to 33 s (0.6%) sooner with a
little more threat, at 3.5 to 7.6% more damage taken and a lower lowest health; the plans limited to one enemy take
longer. Under the objective order (damage taken first) the rule without banking stays ahead.

An in-combat mana estimate was checked against the same logs (`estimate_check.py`, 537 pulls, 34,997 of your mana
readings in combat). Starting from the last reading before the pull, less the cost of each of your casts, plus
spirit regen outside the five-second rule and the expected Wisdom returns, it reads a mean 18.8 points of maximum
low (absolute error 19.5): Shield Specialization on blocks, Mana Spring, Blessing of Wisdom and others' Judgement of
Wisdom return mana the addon cannot see in combat. The "not enough mana" flags of spells with known costs bring it
to 14.0 points low, but they only bound mana under the largest cost (about 400). A cue on a mana share therefore
needs the client's own percentage (UnitPowerPercent on a step curve, as the emergency cues use for health), not an
estimate.

## Cleanse and Purify, 15 December 2026

`pipeline/debuff_scan.py` read every combat log from 7 November to 14 December (35 files) for debuffs that creatures
put on you and on players in your group, and for the dispels that ended them. The log gives no dispel type, so each
effect's type comes from who removed it: Dispel Magic (Magic), Cure or Abolish Poison (Poison), Cure or Abolish
Disease (Disease), Remove Curse (Curse); Purify and Cleanse narrow it to Poison or Disease, or Poison, Disease or
Magic. You cast Purify 180 times and Cleanse 56 times in those logs, 40 of the Cleanse casts from 6 December on.

Most removable effects deal no damage: Thunderclap (Krol'dok Centurion, Magic, 33 times on you since 6 December),
Noxious Catalyst (Disease, 23), Putrid Breath (Disease, 14), Hex (Magic, 10), Slowing Poison (12), Entangling Roots
(Magic, 38, 24 damage over 6 s). The damaging ones on you since 6 December, from applications that ran their course:

| Effect | Source | Type | On you | Damage | Ticks | Seconds |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| Poison (13298) | Putridus Trickster, Maraudon | Poison | 28 | 249 | 4.5, every 3 s | 13.6 |
| Corruption (21068) | Corruptor, Maraudon | Magic | 12 | 275 | 6.6, every 3 s | 19.9 |
| Immolate (20787) | Twilight Warlock, Krol'dok | Magic | 19 | 163 | 4.7, every 3 s | 15.0 |
| Poison Bolt (21067) | Poison Sprite, Maraudon | Poison | 12 | 86 | 2.2, every 5 s | 12.0 |
| Poison (744) | Highland Spider and others | Poison | 11 | 77 | 3.3 | 7.3 |
| Larva Goo (21069) | Vile Larva, Maraudon | Poison | 42 | 19 | 2.6 | 1.7 |

`pipeline/cleanse_comparison.py` (export of snapshot 189, sheet level 49, level-weighted history, 24 sampled fights
per pack size, 20 paired trials each) lays each effect on you 5 s into the fight and plays it with the band's order
and with Cleanse (79 mana) put first 0.5 s after the effect lands. Change in damage taken per fight (negative: Cleanse
saves more than its global cooldown costs), and the threat per second it costs:

| Effect | 1 attacker | 2-4 attackers | 5+ attackers |
| --- | ---: | ---: | ---: |
| Poison (13298) | -68 | -224 | -241 |
| Corruption | -42 | -222 | -257 |
| Immolate | -32 | -138 | -153 |
| Poison Bolt | -22 | -73 | -81 |
| Poison (744) | -29 | -66 | -71 |
| Larva Goo | -4 | -8 | -8 |
| Threat per second | -1.4 to -1.7 | -5.2 to -5.5 | -9.5 to -9.7 |
| Mana | -60 | -33 | -15 |

The global cooldown added no damage taken in any pack size: the delayed order loses threat, not mitigation. On one
attacker many sampled fights end before the cast (0.6 casts per fight). Under the objective (damage taken first)
Cleanse goes in front of the order whenever a damaging effect it removes is on you; Larva Goo and Entangling Roots
are ties inside the simulator's error. Effects that slow your attacks or movement are not simulated.

In game the client hides auras in combat. Dispel.lua gives the "HARMFUL|RAID" filter (debuffs you can dispel) to an
AuraContainer, which draws the effect's icon itself; the addon cannot see which effect it is, so the cue shows for
slows too and the icon tells them apart. Whether Forever's client has AuraContainer is unchecked
(workflow/IN_GAME_CHECKS.md, 0.5.86).

## Wisdom mana returns, 15 December 2026

The 35 logs of 7 November to 14 December, character Phiir-Gravesworn. `wisdom_calibration.py` counts isolated
opportunities (no other candidate attack within 80 ms) and the returns that follow them within 80 ms.

| Effect | Opportunity | Trials | With a return | Rate |
|---|---|---:|---:|---:|
| Seal of Wisdom | Landed white swing | 463 | 225 | 48.6% |
| Seal of Wisdom | Landed Holy Strike | 64 | 35 | 54.7% |
| Judgement of Wisdom | Landed white swing on the judged enemy | 602 | 269 | 44.7% |
| Judgement of Wisdom | Landed Holy Strike on it | 83 | 35 | 42.2% |
| Judgement of Wisdom | Consecration cast, one judged enemy | 54 | 27 | 50.0% |
| Judgement of Wisdom | Judgement of Fury on it | 62 | 41 | 66.1% (57 returns) |

The logs cannot tell a flat chance from a 15 per minute rule for the seal: 149 of 288 swings (51.7%) with a
2.2 s sword (item 10823, median swing gap 2.2 s on 24 November; the rule gives 55.0%) and 20 of 43 (46.5%) with the
1.9 s one (47.5%). At 1.9 s the two differ by 2 points. `pull_rules` pools the seal's
opportunities (260 of 527) and the judged enemy's swings, Holy Strikes and Consecration casts (331 of 739), and keeps
Judgement of Fury apart. Every return in the logs (961) gave the rank's tooltip amount: Seal 50 (rank 1) or 71
(rank 3), Judgement 33 or 46; 4 were partly lost at full mana. Another paladin's rank 1 Judgement of Wisdom also
returned mana to you while yours was rank 3 (Badlands, 9 December).

Debuff: 787 refreshes of your Judgement of Wisdom, 697 under 0.1 s after one of your landed swings or Holy Strikes
on that enemy, 56 at a Judgement and 34 otherwise; 6 ran out at 40 s. No enemy carried your Judgement of Wisdom
and Judgement of the Crusader at once (122 Wisdom and 256 Crusader applications).

`pull_sim` rolls these returns on its own random stream, so a run without Wisdom is unchanged. Recorded replays
drop your logged Seal of Wisdom returns and the Judgement of Wisdom returns that came while yours was on an enemy,
carry a Judgement of Wisdom that was on an enemy when the pull opened, and send your white swings to the enemy your
recorded swings went to. On the 19 replayable pulls with Wisdom (12 replay exports, 40 trials each) the simulator
returned 6,494 mana from the seal against 6,035 logged (z +0.9) and 7,747 from the Judgement against 8,602 (z
-1.9). Over all 180 replayable pulls (60 trials) the mean absolute error of modeled threat per pull went from 596 to
580 and of Seal of Fury damage from 50.4 to 47.0; mana at the end went from 59.7 to 65.3 (the logged returns are
now random draws) and its total bias from +0.6% to +1.0% (z +1.0 and +1.3).

Between pulls (dungeon history, 1,189 pulls): pulls open at a median 76% of maximum mana (10% open under 27%), the
gap from one pull's end to the next pull is a median 19 s (10% under 7 s, 10% over 76 s), mana rises 12.6 per
second over it (median of 852 gaps that did not reach full), and the previous pull ends at a median 43%. The logs
hold no Drink or Food aura on you in the 35 files, so recorded runs keep their pace without drinking and start the
next pull lower instead.

## Defensive cooldowns and self-heals, 15 December 2026

Every combat log from 7 November to 14 December (35 files, 1,542 pulls) was scanned for your casts of Templar's
Bulwark, Lay on Hands, Divine Protection, Divine Shield, Blessing of Protection, Holy Light and Flash of Light, the
Forbearance they apply, and the swings at you around them. Spell values are the tooltips of snapshot 179 (level 49).

| Spell | Casts in the logs | What the logs show |
| --- | ---: | --- |
| Templar's Bulwark | 109 | Median health before the cast about 70%. Enemies keep swinging: 1,653 swings during its windows against 1,522 in as long before them. |
| Lay on Hands | 17 (15 on yourself) | Cast at 6 to 42% health. The heal equals maximum health exactly; 2 of 15 critted for x1.5. Mana after the cast was 250, the tooltip's "restores 250 of their mana". No Forbearance. |
| Divine Protection | 4 | Lasts 8.0 s. Cast at 3, 7 and 50% health. |
| Divine Shield | 4 | Lasts about 10 s; 16 swings logged IMMUNE in one shield. |
| Blessing of Protection | 14 (8 on yourself) | Mostly out of combat, often cancelled after 1.3 to 3 s. |
| Holy Light | 69 landed (20 on yourself), 43 failed | 19 failed casts were interrupted and 10 lacked mana. Rank 7: 465 mana, 2.2 s, 973 to 1,072. |
| Flash of Light | 6 | Rank 4: 90 mana, 1.3 s, 217 to 236. |

Forbearance followed all 126 casts of Bulwark, Divine Protection, Divine Shield and Blessing of Protection on
yourself and lasted 50 s; Lay on Hands, Holy Light and Flash of Light never applied it. Under Divine Protection,
Divine Shield and Blessing of Protection enemies stop attacking you: 18 swings at you during those windows against
174 in windows as long just before them. Ten pulls ended in your death; several came after Lay on Hands was spent,
and one (Hinterlands, one attacker) had nothing used.

The simulator models these spells as the tooltips and the logs above give them (`pull_rules.IMMUNITY`,
`FORBEARANCE_SPELLS`, `Spell.heal`, `Spell.lay_on_hands`). Heals crit x1.5 on the Holy spell crit chance and give
half of their effective healing as threat, split over the enemies engaged with you (`HEAL_CRIT`, `HEAL_THREAT`, the
Classic rule; not measured here). Holy Light and Flash of Light are cast on yourself, need you to stand still and
are pushed back by hits as Hammer of Wrath is. Under Divine Protection, Divine Shield and Blessing of Protection the
enemies' attacks at you stop; their attacks on the group, which the logs show, are outside the simulator.

`pipeline/defensive_thresholds.py` replayed 1,231 recorded pulls (12 addon exports and 19 combat logs, 20 trials per
pull and rule) with the installed Threat order and one rule in front of it: cast the spell while health is under
the share, 0.5 s after health first falls under it (`pull_sim.Emergency`, `REACTION`, a judgement). The recorded
casts of these spells and their heals were taken out and each spell starts ready. Pulls where a party member healed
you were also played with the healer gone. Changes are per pull against the order alone, with two standard errors.

| Rule | As recorded: deaths /100 | Lowest health | Damage taken | Uses /100 | Healer gone: deaths /100 | Uses /100 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Order alone | 0.58 | 66.6 | 1,908 | | 37.4 | |
| Bulwark 30% | -0.24 | +0.19 | -1.6% | 3.9 | -7.2 ± 1.4 | 46.9 |
| Bulwark 50% | -0.16 ± 0.16 | +0.73 ± 0.11 | -5.8% ± 0.8 | 16.0 | -9.4 ± 1.7 | 63.2 |
| Bulwark 70% | -0.13 | +2.31 | -15.6% | 50 | -9.4 ± 1.7 | 81.9 |
| Lay on Hands 10% | -0.18 | | | 0.6 | -25.3 ± 2.8 | 39.5 |
| Lay on Hands 20% | -0.39 ± 0.23 | +0.12 ± 0.04 | 0 | 2.1 | -25.0 ± 2.9 | 47.7 |
| Lay on Hands 30% | -0.38 | | | 5.4 | -22.9 ± 2.7 | 55.1 |
| Lay on Hands 40% | -0.33 | | | 11.5 | -20.7 ± 2.6 | 62.2 |
| Divine Shield 30% | -0.37 ± 0.27 | +0.22 ± 0.06 | -2.0% ± 0.6 | 4.1 | -10.3 ± 1.7 | 50.4 |
| Divine Protection 30% | -0.36 | | | | -8.2 ± 1.5 | 53.9 |
| Blessing of Protection 30% | -0.27 | | | | -8.0 ± 1.5 | 50.6 |
| Holy Light 50% | +0.07 ± 0.09 | -0.04 ± 0.05 | +1.1% ± 0.4 | 8.3 | -7.7 ± 1.6 | 50.5 |
| Flash of Light 70% | | | | 140 | -9.4 ± 1.8 | 394 |
| Bulwark 50%, Lay on Hands 20% | -0.49 ± 0.28 | +0.83 ± 0.12 | -5.8% ± 0.8 | 17.6 | -29.7 ± 3.1 | 99.3 |

With the healer, deaths are rare and every rule's change in deaths is within two standard errors of the others;
Bulwark is the rule that raises lowest health and cuts damage taken, and more so the higher its share, at a use
rate the 4 minute cooldown limits (16 per 100 pulls at 50%, 50 at 70%). Lay on Hands at 20% prevents the most
deaths in both scenes; at 30% and 40% it spends its 20 minute cooldown on pulls the healer would have saved. Holy
Light with a healer present raises damage taken (its 2.2 s cast holds your swings and abilities) and does not raise
lowest health; Flash of Light costs 7% of threat at 70%. The level 40 and above subset agrees.
Solo pulls in the recordings were rarely dangerous, so the healer-gone scene stands in for them.

The addon's emergency cues (`Emergency.lua`, 0.5.84) follow this: Bulwark at 50%, Lay on Hands at 20%, Divine Shield
at 30% only while Lay on Hands is cooling down (it pulls the enemies off you onto the group), and Holy Light at 50%
only out of a group with Bulwark and Lay on Hands cooling down. Divine Protection, Blessing of Protection and Flash
of Light get no cue. Limits: the simulator keeps a dead tank acting, so threat after a death counts; log replays
below level 40 use the level 47 template's spellbook.

## Hammer of Justice and Turn Undead, 15 December 2026

Every combat log from 7 November to 14 December (35 files) was scanned for your Hammer of Justice and Turn Undead
casts and for every creature's casts, spell hits and swings at you.

Hammer of Justice: 225 casts. 9 met an immune target (Verdan, Atrexis, Thalnos twice, Doan, Herod, Gahz'rilla and
two named enemies), 4 missed and 1 was reflected. From level 40 on, 49 stuns ran until removed rather than until the
target died: 39 lasted the rank's full 5 s and 10 lasted 2.5 s, which the logs do not explain. A stunned enemy never
swung (211 stuns) and swung a median 0.15 s after release (122 stuns, quartiles 0.05 and 0.40 s). 109 casts landed
while the target was casting: 106 of those casts never finished, and the enemy began its next cast a median 0.8 s
after release (114 stuns). Spells made up 20.5% of the 2.49 million damage enemies did to you; spells with a cast
time of a second or more, the ones a stun can stop, made up 6.4%.

`pull_sim` now applies a stun to recorded enemies as well as generated ones: the stunned enemy's later recorded
swings, spell hits at you and heals it casts move later by the time the stun held it, so it acts again on release
and keeps its logged gaps. A replayed cast on an enemy whose stun is in the log changes nothing. The live check replaces
your recorded casts but keeps the enemies' recorded swings, which already hold the gaps of your own past stuns, so the
order without Hammer of Justice keeps some of their benefit and the comparison understates the stun slightly. The stun misses 5 of
216 times and lasts half its time 10 of 49 times.

`live_encounters.justice_check` runs after each pack band's order is chosen and plays every qualifying pull, 4 trials
each, with the healer and cast pushback, with the band's order without Hammer of Justice, with it first, before the
first of Holy Strike, Consecration, Hammer of Wrath and Exorcism ("early"), last, and first but only under 50% health.
Level 49, snapshot 179 sheet, rank 3 (68 mana, 60 s cooldown, 5 s):

| Attackers | Pulls | Hammer of Justice | Damage taken | Lowest health | Mana spent | Threat/s | Net threat/s |
|---|---:|---|---:|---:|---:|---:|---:|
| 1 | 85 | none | 144.0 | 97.1% | 228 | 360.8 | 318.4 |
| 1 | 85 | first | 118.4 | 97.7% | 320 | 328.1 | 269.9 |
| 1 | 85 | early | 123.3 | 97.7% | 324 | 331.6 | 272.8 |
| 1 | 85 | last | 135.6 | 97.4% | 316 | 344.8 | 286.6 |
| 1 | 85 | under 50% | 144.0 | 97.1% | 228 | 360.8 | 318.4 |
| 2 to 4 | 356 | none | 1,945.9 | 75.0% | 1,188 | 490.8 | 405.6 |
| 2 to 4 | 356 | first | 1,881.3 | 75.4% | 1,214 | 471.2 | 384.6 |
| 2 to 4 | 356 | early | 1,890.1 | 75.6% | 1,205 | 473.9 | 387.8 |
| 2 to 4 | 356 | last | 1,900.0 | 75.6% | 1,216 | 478.3 | 391.5 |
| 2 to 4 | 356 | under 50% | 1,942.4 | 75.1% | 1,190 | 490.1 | 404.8 |
| 5 or more | 292 | none | 4,534.2 | 59.1% | 1,364 | 519.1 | 459.6 |
| 5 or more | 292 | first | 4,466.2 | 58.9% | 1,368 | 502.5 | 443.1 |
| 5 or more | 292 | early | 4,483.3 | 59.2% | 1,376 | 506.0 | 446.2 |
| 5 or more | 292 | last | 4,470.4 | 59.2% | 1,373 | 507.5 | 447.8 |
| 5 or more | 292 | under 50% | 4,516.3 | 59.1% | 1,366 | 516.9 | 457.4 |

Lowest health differs by less than two standard errors (0.2 to 0.4 points) in every band. On one attacker the stun
takes 18% off damage taken, past the 8% replay error, so it goes in first, at a cost of 15% of net threat. On packs it
takes 1.5% to 3.3% off damage taken, inside the error, and costs 3.6% to 5.2% of net threat, so it stays out. Held for
health under 50% it is cast in few pulls and changes nothing measurable: with the healer modeled your health rarely
falls that far on recorded trash.

An upper bound for timing it as an interrupt: cast only when your target's next recorded spell hit at you is due within
3 s, which the addon cannot see. On 2 to 4 attackers that took 1,907.9 damage (-2.0%) for 394.6 net threat/s
(-2.7%); on 5 or more 4,468.2 (-1.5%) for 450.9 (-1.9%); on one attacker 139.8 (-2.9%) for 311.1. It saves a little
more damage per threat lost than casting on cooldown, but in no band does it clear the replay error.

Turn Undead: 2 casts in the logs (12 November, Shadowfang Keep), fears of 7.6 s and 10.0 s. Rank 2's tooltip: 50
mana, 1.3 s cast, 30 s cooldown, flee for up to 15 s, damage may end it, one target at a time. `pull_sim` turns the
hardest hitting Undead enemy other than your target and ends the fear at the next recorded hit on it from anyone
else; your own Judgement and Consecration skip it. `live_encounters.turn_check` plays every qualifying pull with all
enemies typed Undead. On packs the group hit the turned enemy again a median 1.4 s later (116 fears on 120 pulls), so
the fear removed little and the cast, during which nothing is avoided, cost more: damage taken +2.8% on 2 to 4
attackers and +4.5% on 5 or more, net threat -9% and -7.5%. On one attacker there is no other enemy to turn. If the
fear instead always ran its full 15 s, 2 to 4 attackers took 10.4% less damage for 17% less net threat and 5 or more
2.8% less for 11.5% less. The logs cannot place Forever's break rule between those bounds; it stays out until more
casts show how often group damage ends the fear.

## Exorcism's place in the live orders, 15 December 2026

`live_encounters.exorcism_check` runs in the PC refresh after each pack band's order is chosen. It plays every
qualifying pull of the band with all enemies typed Undead, 4 paired trials each, with the band's order without
Exorcism, with Exorcism before the first of Holy Strike, Consecration and Hammer of Wrath ("early") and with it
last. The healer is modeled and cast pushback applies. Level 49, snapshot 176 sheet, rank 4 tooltip:

| Attackers | Pulls | Exorcism | Damage taken | Mana spent | Threat/s | Net threat/s | Damage/s |
|---|---:|---|---:|---:|---:|---:|---:|
| 1 | 81 | none | 120.7 | 231 | 354.4 | 311.9 | 122.4 |
| 1 | 81 | early | 116.1 | 454 | 488.5 | 394.3 | 163.2 |
| 1 | 81 | last | 116.0 | 457 | 490.7 | 396.2 | 163.5 |
| 2 to 4 | 260 | none | 1,413.6 | 1,195 | 498.0 | 410.9 | 162.9 |
| 2 to 4 | 260 | early | 1,429.0 | 1,295 | 522.1 | 427.7 | 170.4 |
| 2 to 4 | 260 | last | 1,431.8 | 1,306 | 524.7 | 429.2 | 171.0 |
| 5 or more | 196 | none | 3,419.4 | 1,355 | 519.1 | 461.4 | 170.0 |
| 5 or more | 196 | early | 3,449.3 | 1,412 | 514.7 | 455.1 | 168.9 |
| 5 or more | 196 | last | 3,444.1 | 1,406 | 516.0 | 456.6 | 169.3 |

On one attacker Exorcism adds 26% net threat and takes no more damage, so it goes in. Early and last are tied
inside the 8% margin, and the tie goes to the first row whose damage is within the margin of the most, early. On 2 to 4 attackers it adds 4%
net threat for 1.1% more damage taken, inside the margin, so it stays out. On 5 or more it lowers threat.

The same check now runs on the single boss order, on 59 complete boss pulls. The boss order is the timed
search's (Seal of the Crusader, Judgement, Seal of Fury, Swift Judgement, Holy Shield, Holy Strike):

| Exorcism | Damage taken | Mana spent | Threat/s | Net threat/s | Damage/s |
|---|---:|---:|---:|---:|---:|
| none | 2,546.9 | 953 | 348.2 | 297.3 | 117.5 |
| early | 2,552.1 | 1,212 | 392.7 | 326.5 | 131.3 |
| last | 2,543.3 | 1,210 | 394.4 | 328.3 | 131.6 |

Exorcism adds 9.8% net threat with the same damage taken, past the 8% margin, so boss profiles get it early.
Hammer of Wrath last on the same 59 pulls raised damage taken 3.6% (2,635.3 against 2,544.5) for 0.4% more net
threat, so it leaves the boss order.

The save of 14 December 22:34 (addon 0.5.80) recorded the target's type in six outdoor pulls: two Demons (Lesser
Infernal), four Humanoids, a Giant and an Undead. One pull holds three Humanoid GUIDs read after target changes
during the fight, so `UnitCreatureType` was plain in combat outdoors. No dungeon pull has a type yet.

## Cast pushback and fleeing enemies, 15 December 2026

The scan covered the native logs of 7 November to 14 December. It found 71
successful casts of Hammer of Wrath, 65 of Holy Light, 5 of Flash of Light and
2 of Turn Undead. Holy Light was interrupted 16 times and Hammer 8 times. The
simulator does not model interrupts. With no damage taken during the cast, the
time from cast start to success differed from the hasted cast time by -0.117 s
for Hammer, -0.097 s for Flash of Light and +0.006 s for Holy Light.

32 successful casts took 1 to 11 damaging hits. The rule that fits them sets
the cast back 1.0, 0.8, 0.6, 0.4 and then 0.2 s for each later hit, and never
by more than the time already cast. The mean absolute error of the predicted
end was 0.089 s. Other rules gave larger errors: 1.0 s per hit 0.35 s, 0.5 s
per hit 0.38 s, and 1.0 s then 0.5 s 0.28 s. Hits fully absorbed by Light's
Fury or Holy Shield (8 casts) and avoided swings (4 casts) did not delay a
cast. `pull_rules.PUSHBACK` holds the values. `pull_sim` applies them to
casts it chooses. A replayed cast starts at its recorded start and already
contains its recorded pushback, so replay results do not change.

The forward simulations of history pulls at level 49 used 4 runs, the
snapshot 176 sheet and the band's live order with Hammer of Wrath added. "Hammers" is
successful casts per pull, "Lost"
is Hammer casts per pull whose target died before the cast ended. "Hits" is
damaging hits per pull taken while casting.

| Attackers | Hammer | Pushback | Damage taken | Threat/s | Hammers | Lost | Hits |
|---|---|---|---:|---:|---:|---:|---:|
| 1 | none | either | 111.61 | 350.66 | 0 | 0 | 0 |
| 1 | last | no | 113.70 | 391.35 | 0.66 | 0 | 0.21 |
| 1 | last | yes | 113.70 | 387.09 | 0.62 | 0 | 0.21 |
| 1 | after Judgements | yes | 110.32 | 391.68 | 0.71 | 0 | 0.21 |
| 2 to 4 | none | either | 1,399.44 | 500.61 | 0 | 0 | 0 |
| 2 to 4 | last | no | 1,425.25 | 505.13 | 0.67 | 0.10 | 0.71 |
| 2 to 4 | last | yes | 1,435.76 | 502.53 | 0.61 | 0.18 | 0.97 |
| 5 or more | none | either | 3,392.02 | 517.35 | 0 | 0 | 0 |
| 5 or more | last | no | 3,465.08 | 505.11 | 0.83 | 0.14 | 1.43 |
| 5 or more | last | yes | 3,493.74 | 504.38 | 0.72 | 0.28 | 2.62 |

Pushback makes Hammer of Wrath worse on packs, where it already stayed out of
the order. On one attacker the threat gain of about 11% is unchanged, and the
differences in damage taken are inside the noise of 110 damage per pull.

Fleeing was measured from the position fields of the native logs. Of 4,385
enemies that reached 25% health while attacking the character and had
positions, 165 (3.8%) fled: they moved at least 12 yards away, and 8 yards
farther than at 25% health, with no swing at the character in the 2 s before.
Humanoids flee: Redridge Prisoner 10 of 35, Saltscale Muckdweller 8 of 28,
Vilebranch Scalper 6 of 21, Shadowhide Bully 5 of 21, Saltseer Murderer 7 of 30
and Scarlet Soldier 7 of 33. Other Scarlet units fled 4 to 8% of the time. Most
undead, oozes, beasts and elementals fled 0 times in 20 to 108. Skeleton (3 of
47) and Cleft Scorpid (2 of 24) give the detector's false positive rate, which
includes knockbacks. Enemies started fleeing at a median of 0 to 10% health,
3 to 8 s after reaching 25%.

Replays and history-based forward simulations use the recorded swing times,
so a fleeing enemy stops swinging there as it did in the log. The simulator
has no flee rule for swings it generates past the recorded ones or for
projected dungeons. With about 4% of enemies fleeing, and those at under 10%
health, the effect on Hammer of Wrath's value is small.

## Maraudon against its projection, 15 December 2026

Chris ran Maraudon on 14-15 December at levels 49 and 50 with a group (log `WoWCombatLog-121426_214428.txt`, instance
pulls 23:46 to 01:10 local, 8 bosses killed). It was the first at-level dungeon recorded since the projection of
unrecorded dungeons (`upcoming_dungeons.py`) was built, so it is a held-out test of that method: the projection was
rebuilt with the Maraudon rows removed from the history and the Maraudon session removed from the kind profiles.

Recorded instance pulls against the held-out projection, by attacker band (per pull: enemies, mean enemy swing
before armor, median enemy health, ordinary share, melee and spell damage taken per second):

| Band | Recorded pulls | Enemies | Swing | Health | Ordinary | Melee/s | Spell/s | Projected: enemies, swing, health, ordinary, melee/s, spell/s |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| 1 attacker | 5 | 1.0 | 423 | 14,228 | 0 | 35.6 | 29.0 | 1.0, 216, 6,804, 0.12, 35.1, 12.9 |
| 2-4 attackers | 26 | 3.2 | 312 | 7,485 | 0.08 | 106.1 | 65.0 | 3.4, 283, 7,215, 0.03, 92.2, 60.5 |
| 5+ attackers | 33 | 9.6 | 185 | 2,681 | 0.52 | 114.9 | 75.5 | 7.3, 249, 6,750, 0.14, 127.7, 82.5 |
| Single boss | 8 | 3.5 | 284 | 6,822 | 0.43 | 92.2 | 51.5 | 4.9, 286, 6,645, 0.18, 99.7, 65.2 |

Damage taken per second came within 13% of the recorded values in every band, and the spell share of damage
(Maraudon 0.38 to 0.45, mostly Nature from vines, slimes and Princess Theradras's Dust Field) within 4% on 2-4 and 5+.
By enemy class, elites were 270 against 288 swing and 6,914 against 7,205 health; bosses 445 against 514 and 18,437
against 20,362. The miss was the share of ordinary enemies: 0.12 projected against 0.43 recorded (0.52 in 5+ pulls:
Vile Larva, Theradrim Shardling, Deep Borer, Corruptor, Poison Sprite). The catalog lists only the ordinary creatures
whose Wowhead pages show 1,000 health or more: 2 for Maraudon against 18 elite trash kinds, a target of 0.13, and
`mix()` converted template adds into elites to reach it. The 5+ projection therefore had fewer, larger enemies
(7.3 at 6,750 health against 9.6 at 2,681).

Change: the listed share is a floor. When the templates' own ordinary share is at or above the catalog's target,
`mix()` converts nothing. Held out by dungeon (ordinary share per band, projected against recorded):

| Held out | Band | Recorded | Before | After |
|---|---|---:|---:|---:|
| Maraudon | 2-4 | 0.08 | 0.03 | 0.10 |
| Maraudon | 5+ | 0.52 | 0.14 | 0.33 |
| Maraudon | Single boss | 0.60 | 0.21 | 0.41 |
| Zul'Farrak | 5+ | 0.36 | 0.41 | 0.41 |
| Uldaman | 5+ | 0.61 | 0.59 | 0.59 |

Zul'Farrak and Uldaman, whose catalog targets are above their templates' share, are unchanged. Across the recorded
at-level dungeons the ordinary share of 5+ pulls runs from 0.11 (Krol'dok Stronghold) to 0.63 (Uldaman) and of 2-4
pulls from 0.03 to 0.46, so no single value fits every dungeon. Ordinary enemies hit 0.34 to 0.86 of an elite at the
same level (median 0.6) and have 0.25 to 0.40 of its health; bosses hit 1.3 to 2.1 times an elite and have 1.7 to
3.3 times its health. At level 50 Sunken Temple's projected 5+ pulls go from 0.26 to 0.40 ordinary.

Open: spell damage per second is projected from the template enemies, whatever creature replaces them. Held out,
Maraudon came within 10%, but Zul'Farrak's projection had 2.5 to 3.3 times its recorded spell damage and Uldaman's
1.9 to 3.7 times, because the templates now include Maraudon's Nature casters. A creature's own spells are known
only once it has been fought. Ordinary catalog creatures that replace low-level template adds hit 1.4 times their
recorded size (136 against 97) because the replaced add's hit is grown from its own level.

### Replays

`sim_errors.py` over the 71 instance pulls found in the log (exports per sheet: snapshots 185, 186, 188, 189 and 192
around the level-up and two item changes; 200 trials per pull):

| Measure | Difference | z |
|---|---:|---:|
| Melee damage taken | +2.8% | +2.1 |
| Blocks | +10.8% | +4.3 |
| Dodges | -1.0% | -0.2 |
| Parries | +5.8% | +0.9 |
| Enemy misses | +4.5% | +0.7 |
| Damage dealt | +0.2% | +0.3 |
| Modeled threat | +0.2% | +0.3 |
| Mana at the end | -0.3% | -0.2 |

Lowest health, 56 pulls with a healer: log 69.7%, simulated 63.6% (the log reads health only at spell damage and
heals). Cells with |z| of 3 or more (17 of 434, 1.2 expected): blocks against enemies 6 or more levels below
(+35%, z +6.0, mostly the level-49 pulls against Corruptors, Poison Sprites and Vile Larvae) and the shield spikes that
follow them (+20%); Retribution Aura -4.1% (-10% against enemies 6+ below, as in the 12-15 kit check); Seal of Fury
+5.3% on 5+ pulls; Consecration +1.4% to +2.6%. The export's own fit of Redoubt's extra block from the front over the
whole run is 0.248 +/- 0.016 (1,395 swings) against the tooltip's 0.30 that the model uses; Holy Shield's is 0.280
+/- 0.026. Not changed here: earlier runs fit 0.30 to 0.32 for Redoubt, and the block excess sits with the
lower-level enemies.

### Bosses

From the log (encounter start to end; swing is the mean before armor of landed non-crit swings at Chris):

| Boss | Fight | Health | Swing (n) | Damage to Chris besides melee | Notes |
|---|---:|---:|---:|---|---|
| Lord Vyletongue | 21.8 s | 19,402 | 382 (5) | Multi-Shot 359 | Blink 2, Smoke Bomb; Putridus Shadowstalker adds Hamstring |
| Razorlash | 13.3 s | 17,427 | 331 (6) | Puncture 425, Cleave 174 | |
| Noxxion | 23.3 s | 18,767 | 391 (9) | Uppercut 256 | summons 5 Noxxion's Spawn (997 health, swing 102) |
| Celebras the Cursed | 20.2 s | 22,232 | 431 (2) | none | Wrath casts; Corrupt Force of Nature adds |
| Landslide | 25.4 s | 20,362 | 564 (7) | Trample 203 (2,062 on the group) | summons 4 Theradrim Shardling (2,495 health) |
| Tinkerer Gizlock | 18.5 s | 23,271 | 550 (2) | Goblin Dragon Gun 761, Bomb 143, Shoot 235 | Fire, ranged |
| Princess Theradras | 43.7 s | 30,400 | 636 (18) | Dust Field 1,075 (5,891 on the group) | Nature; Thrash, Boulder, Repulsive Gaze |
| Rotgrip | 21.0 s | 20,362 | 824 (9) | Puncture 587 | with Thessala Hydra (14,228 health, swing 415) |

Landslide's Fist of Stone did not drop; Chris's new items were Noxxion's Shackles (wrist) and Inventor's Focal Sword.
Seal of Wisdom returned mana 88 times and Judgement of Wisdom 77 times in the run.

### In-game reads (FPLRotationDB of the run, addon 0.5.84 to 0.5.85)

- `UnitCreatureType("target")` read secret in combat in all 15 kept pull records inside Maraudon; outside the
  instance in the same evening it was plain. Addon 0.5.92 falls back on the creature ID (`config/creature_types.txt`).
- The Cleanse cue's AuraContainer was built (`workarounds.dispel.container = "built"`), so Forever has it.
- Boss flags: Landslide, Tinkerer Gizlock, Princess Theradras and Rotgrip were recorded as boss pulls; Gizlock and
  Theradras under the "Single boss" profile. The records keep the last 20 pulls, so the earlier bosses are not there.
- Righteous Fury stayed up the whole run (refreshed 4 times, never removed).
- 7 of 56 pulls went under half health (lowest 19%, 00:04 local); Chris cast Templar's Bulwark 8 times and no Lay on
  Hands. The 20 kept records all ran on the Threat objective; none of them dipped under half health.
- Casts in the instance: Judgement 250, Holy Strike 179, Holy Shield 179, Consecration 165, Seal of Fury 103, Swift
  Judgement 57, Hammer of Justice 28, Cleanse 19, Seal of Wisdom 15, Seal of the Crusader 12, Exorcism 3, Hammer of
  Wrath 1.

## Whole runs predicted before they were played, 15 December 2026

`pipeline/holdout_runs.py` predicts each recorded dungeon run from the evidence that existed before it: the dungeon
history's earlier sessions, enemy kind profiles fit on earlier logs only, and projections of unrecorded dungeons
rebuilt from those sessions. Eight at-level runs from five logs were tested: Atal'Byzal and The Drowned City
(1 December, level 41), Uldaman (5 and 6 December, 44 and 45), Krol'dok Stronghold (6 and 8 December, 46),
Zul'Farrak (8 December, 47) and Maraudon (14 December, 50). Six of the eight were first visits. Every prediction and
the run's own pulls were played by `pull_sim` with the sheet of the run's first pull, the installed advice
(`switch_thresholds.Auto` over RotationData.lua) and the group healer, 40 runs per fight shape with paired seeds.
Each comparison of a prediction with the run's own pulls holds the simulator and the advice fixed, so it measures
only what not having seen the run costs. The run's own pulls played again with other seeds give the noise floor.

Three predictions were made for each run. "Every" is the planner as it was: 24 shapes per pull-size band sampled
from all weighted pulls, each carrying its own enemies. "Level" draws the shapes from the pulls within
`LEVEL_GAP` (5) levels of the nearest, as `rotation_cumulative.summarize` now does. "Dungeon" uses the run's own
dungeon: its earlier pulls when it had been run, its catalog projection when not.

Error against the run's own pulls (mean error / mean absolute error, weighted by the run's pulls, bands with 5 or
more own pulls; lowest health in points of maximum health, the rest relative):

| Source | Band | Runs | Pull length | Threat/s | Dealt/s | Taken/s | Lowest health | Mana spent |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Every | 2-4 | 5 | -1.5 / 6.0% | -0.4 / 4.6% | +0.4 / 3.9% | -43.6 / 43.6% | +11.9 / 11.9 | -2.6 / 14.5% |
| Every | 5+ | 5 | +4.9 / 16.3% | -0.6 / 3.7% | +0.4 / 3.0% | -39.9 / 39.9% | +11.7 / 11.7 | +15.5 / 27.8% |
| Level | 2-4 | 5 | +3.3 / 7.3% | +1.7 / 6.1% | +1.4 / 4.7% | -9.2 / 23.0% | +2.6 / 6.9 | +1.4 / 17.3% |
| Level | 5+ | 5 | +1.7 / 22.7% | -1.3 / 2.5% | -1.0 / 2.1% | -19.0 / 19.0% | +3.9 / 4.8 | +13.0 / 38.9% |
| Dungeon | 2-4 | 3 | -0.3 / 10.2% | -1.5 / 8.9% | -1.4 / 7.2% | -14.5 / 14.5% | +3.8 / 4.4 | +9.1 / 11.9% |
| Dungeon | 5+ | 3 | +16.3 / 25.1% | -0.8 / 3.8% | -0.8 / 3.2% | -5.0 / 5.8% | -2.9 / 5.5 | +28.8 / 28.8% |
| Other seeds | 2-4 | 5 | -0.2 / 0.2% | +0.5 / 0.5% | +0.6 / 0.6% | +0.4 / 0.4% | -0.5 / 0.5 | +0.0 / 0.6% |
| Other seeds | 5+ | 5 | -0.0 / 0.1% | +0.3 / 0.3% | +0.3 / 0.3% | +0.1 / 0.3% | -0.1 / 0.2 | +0.1 / 0.3% |

Single-enemy and boss bands had one or two runs with 5 own pulls; their errors were larger (level, single boss:
taken -30%, lowest health +7.2 points, pull length +22%).

The old planner predicted 40 to 44% less damage taken than the runs had, and lowest health 12 points too high,
with threat and damage dealt within 5%. Its shapes carried the enemies of every weighted pull, and pulls far below
the character's level kept a large share of the weight: at Maraudon (level 50), runs of Wailing Caverns, Blackfathom
Deeps and other low dungeons held about 38% of it. Change: `summarize` samples shapes that carry their own enemies
from the near levels only (`near_levels`). Damage taken came to -9% (2-4) and -19% (5+) mean error. The remaining
shortfall is on first visits, where the nearest pulls are up to five levels below the run. At Maraudon damage taken
per second went from -39% to -16% (2-4) and from -37% to -20% (5+); its dungeon projection came within -7% and +1%.

Against the log the advice spends more mana and makes more threat than the casts Chris made (`advice_vs_play.py`),
so the threat and mana columns of the report's log table compare two ways of playing, not prediction error. The
simulator's own error against the logs, played with the casts made, is in `sim_errors.py` and the replay sections.

Order picks. On the same shapes each band ranked its Threat order's variants (`live_encounters.variants`) and its
Sustain and Survival orders by lowest health, then damage taken, then threat (tolerances 2 points and 2%). Agreement
with the pick made on the run's own pulls, in runs:

| Band | Every | Level | Dungeon | Own pulls, other seeds |
|---|---:|---:|---:|---:|
| 5+ | 7 of 7 | 7 of 7 | 4 of 4 | 7 of 7 |
| 2-4 | 1 of 8 | 2 of 8 | 0 of 5 | 5 of 8 |
| Single boss | 3 of 7 | 2 of 7 | 1 of 4 | 6 of 7 |
| 1 attacker | 0 of 4 | 0 of 4 | - | 1 of 4 |

The 2-4 and single-enemy picks change between two seed sets of the same pulls, so the candidates there differ by
less than the simulator's noise. The difference between a candidate and the Threat order, predicted minus own
pulls (RMS over 85 candidate-band pairs, seed noise of 1.4%, 2.4% and 0.34 points removed): threat 3.3%, damage
taken 3.3%, lowest health 0.58 points. Change: a band keeps the order the installed table already shows unless the
comparison finds a better one on both of its trial batches (`live_encounters.incumbent`). The comparison's own
tolerance, 8%, is above twice the measured 3.3%.

Stat values. Each band also measured nine stat steps (5 times `stat_steps`) for survival by lowest health, by
damage taken and for threat. Gear scores are in Stamina equivalents, so the measure is each stat's value divided by
Stamina's in the same band and run. Error of that ratio, predicted (level) minus own pulls, RMS over 26 band
samples with the seed noise removed, relative to the RMS of the own-pull value:

| Stat | By lowest health | By damage taken |
|---|---:|---:|
| Armor | 0.71 | 0.76 |
| Block value | 0.45 | 0.48 |
| Defense | 0.53 | 0.65 |
| Dodge (1%) | 0.41 | 0.54 |
| Intellect | 0.86 | 0.81 |
| Attack power | inside noise | 0.61 |
| Strength | inside noise | 0.48 |
| Hit (1%) | inside noise | 0.88 |

Rank correlation of the nine stats with their order on the run's own pulls was 0.85 to 1.0 on 2-4 and 5+ pulls and
0.4 to 0.75 on single enemies. Change: each gear score carries a margin, the root sum of squares of each changed
stat's points times its weight times the error above (`encounter_scores.WEIGHT_ERROR`; 0.7 for stats not
measured, a judgement). A score no larger than its margin shows grey with the margin in the tooltip (addon
0.5.105). On the Maraudon bags of snapshot 201 (rate model only) every scored swap was larger than its margin: the
four candidates lost 15 to 72 Stamina equivalents with margins of 1 to 35.

After each dungeon run `pipeline/after_run.py` repeats this comparison for the new run (forecast and level
predictions only, 20 runs per shape) and measures the stat errors again over every run it has rows for, the eight
above included. On these eight runs its `weight_errors` gives the table above to two decimals. Maraudon played again
on 15 December with the code of that day (PR 155's level shift in the planner): planner damage taken per second
+8% (2-4) and +17% (5+) against the run's own pulls, lowest health -3 and -8 points; the dungeon forecast -7% and
+1%, -0 and -5 points; other seeds within 0.6%.

## First visits at level and the healer's Prayer of Mending, 15 December 2026

### The log's health readings

The character's health in a combat log is known after nearly every hit. A melee swing is logged twice: the
SWING_DAMAGE line's advanced block describes the attacker, and the SWING_DAMAGE_LANDED line's describes the
character. Spell damage, heals and energize lines on the character carry its block too. On the Maraudon log of 14
December, health carried from one reading to the next by the logged damage and net healing matched the reading on
the 3,337 landed swings with a mean difference of 0.28% of maximum health (median 0).
`rotation_observations` reads all of these, so the log's lowest health per pull is not missing dips. The simulator's
lowest health is below the log's because the modeled healer heals less than the real one, not because of how the log
is read.

### Prayer of Mending

The modeled healer (`incoming_healing.GROUP_HEALER`, fit on the logs of 7 November to 13 December) replayed against
the log's own damage gave lowest health 2.3 points below the log on 308 December pulls, and 5.3 points below at
Maraudon. In Maraudon the healer (the same priest as every December log) began casting Prayer of Mending after 32 of
the run's 79 pulls with her: 164 heals on Phiir in the remaining 47, none before. Each heals 5.8% of Phiir's maximum
health (10th to 90th percentile 5.6 to 8.6%, 11% overheal) 0.03 s after the hit that takes the charge (0.017 to
0.043 s). The direct heals' fit counted these as small direct heals.

`pull_sim.Healer` now has a Prayer of Mending charge (`mend`, `mend_first`, `mend_gap`): it is on you a drawn time
after your first hit, heals on the next hit, and the next charge is on you a drawn time after that heal.
`incoming_healing.mending_samples` measures them from the pulls after the healer's first use, leaving those heals out
of the direct heals' sizes and thresholds, and `fit_mend_wait` stretches the waits (pulls with no charge and the
last charge of a pull cut the measured waits short) until the replays heal as often as the log (factor 1.06).

Replayed against the log's own damage, fit on alternate pulls after the first use and checked on the others (means
per pull):

| Pulls | Healer | Lowest health after any hit, log / model | Effective healing on you, log / model | Prayer of Mending heals, log / model |
|---|---|---:|---:|---:|
| Odd (23) | without | 75.1% / 68.8% | 2,467 / 1,952 | 3.5 / 0 |
| Odd (23) | with | 75.1% / 73.7% | 2,467 / 2,235 | 3.5 / 3.2 |
| Even (24) | without | 75.4% / 70.3% | 2,937 / 2,514 | 3.6 / 0 |
| Even (24) | with | 75.4% / 75.4% | 2,937 / 2,809 | 3.6 / 4.0 |

`GROUP_HEALER` keeps its direct heals and heals over time and adds the charge fit on all 47 pulls. Replays of pulls
before `MENDING_SINCE` use the healer without it (`healer_on`); the planner uses it, since the healer now casts it.
Its mana is not counted, because one cast heals up to five party members. Heals over time are still cast at half the
log's rate in these pulls (0.38 against 0.94 per pull), which is open.

### Enemies of lower-level pulls lifted to the current level

The planner's fight shapes come from pulls within `LEVEL_GAP` levels of the nearest recorded ones. On a first visit
those pulls were recorded up to five levels below the character, and their enemies hit as enemies of that level.
`rotation_cumulative.weigh` now gives each recorded row `level_shift`, the character's level now less its level when
the session was recorded, and `pull_shape` plays such a pull's enemies `level_shift` levels higher (`lifted`): their
level raised, and melee and spell hits grown by `HIT_PER_LEVEL` = 4.6% per level (the pooled level curve of
`enemy_profiles`, 0.04637 per level in the log, 36 logs). Their health and the group's hits on them stay, so they
die when they did in the log. `MOB_RAW_HIT` for the rate model is grown the same way. Projected dungeons are not
lifted: their enemies already have the dungeon's levels.

`holdout_runs.py` on the same 8 runs as above (20 runs per shape, the inputs of 15 December), the level prediction
against the run's own pulls, mean error / mean absolute error weighted by the run's pulls:

| Band | Runs | Damage taken per second, before | After | Lowest health, before | After |
|---|---:|---:|---:|---:|---:|
| 2-4 | 5 | -9.9 / 22.9% | +1.4 / 17.1% | +2.6 / 7.0 | +0.1 / 6.5 |
| 5+ | 5 | -19.1 / 19.1% | -3.8 / 11.4% | +4.0 / 4.9 | +0.6 / 6.1 |
| 1 attacker | 1 | -34.3% | -8.4% | +2.3 | +0.4 |
| Single boss | 2 | -29.6 / 29.6% | -19.7 / 19.7% | +7.4 / 10.0 | +4.5 / 10.7 |

Maraudon, level 50: damage taken per second -16.1% to +3.2% (2-4), -20.0% to +16.6% (5+), -24.4% to -7.8% (single
boss), -34.3% to -8.4% (1 attacker). Per run the first visits of 1 to 6 December moved toward the log, while
Zul'Farrak (8 December), already over-predicted by 44 to 68%, went to 55 to 84% over. Pull length, threat and damage
dealt moved by less than 1.5%. The "every" column of the report (shapes from every weighted pull) is lifted too and
no longer reproduces the planner before 15 December.

With the healer change, Maraudon's replays with the casts Chris made came closer to the log's lowest health: 68.3% to
72.9% against 73.4% (2-4), 58.8% to 61.2% against 65.6% (5+), 67.0% to 70.9% against 75.5% (single boss). The rest of
the gap is in the run's first 32 pulls, before Prayer of Mending, and in the heals over time.

## The healer's Renew rate, 15 December 2026

The same priest healed 907 of the 912 pulls with a party healer in the logs of 7 November to 15 December. Her Renews
on the character per pull rose over that time while her direct heals fell (log values; damage taken in multiples of
maximum health):

| Pulls | Count | Renews per pull | Direct heals per pull | Damage taken per pull | Renews per maximum health taken |
|---|---:|---:|---:|---:|---:|
| Before 1 December | 588 | 0.74 | 3.17 | 1.13 | 0.65 |
| 1 to 13 December | 247 | 1.06 | 2.39 | 0.90 | 1.18 |
| Maraudon, before Prayer of Mending | 31 | 1.68 | 2.58 | 0.87 | 1.92 |
| Maraudon, with Prayer of Mending | 46 | 0.93 | 1.04 | 0.61 | 1.54 |

The missing health when she casts Renew did not change (deciles 7 to 29% before 1 December, 5 to 29% in Maraudon),
nor did the time of the first Renew after the first hit (median 10.4 and 10.7 s). The change is in how often she
casts it when the threshold is reached, which is `Healer.hot_chance`. Fitted on each group alone: 0.348 before
1 December, 0.566 on 1 to 13 December, 0.871 and 0.934 in Maraudon before and with Prayer of Mending. A rule that
lets a passed-over Renew be reconsidered after any heal instead of the next direct heal did not close the gap (0.72
of 1.23 in Maraudon at a chance that matched the earlier pulls), so the structure was kept and the chance is fitted
on recent pulls.

Each of four later runs was predicted from the pulls before it with hot_chance fitted on a window of the newest
pulls, then replayed (Renews per pull, log / model):

| Run | Pulls | Log | All earlier | Newest 80 | Newest 120 | Newest 160 | Newest 240 | Newest 320 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 December | 78 | 1.24 | 0.67 | 0.36 | 0.36 | 0.40 | 0.36 | 0.40 |
| 6 December | 60 | 0.87 | 0.71 | 1.04 | 0.96 | 0.85 | 0.67 | 0.56 |
| 8 December | 37 | 1.43 | 0.75 | 0.90 | 1.04 | 1.02 | 0.88 | 0.74 |
| Maraudon | 77 | 1.23 | 0.54 | 0.73 | 0.71 | 0.70 | 0.73 | 0.63 |
| Mean absolute error | | | 0.53 | 0.52 | 0.47 | 0.45 | 0.53 | 0.62 |

Change: `hot_chance` is fitted on the newest 160 pulls (7 to 15 December), 0.682 in place of 0.408. Replays of the
752 earlier pulls use 0.393, fitted on them (`healer_on`). Replayed against the log's own damage (40 runs a pull;
lowest health after any hit and healer mana as shares, log / model):

| Pulls | Count | Renews, before | After | Lowest health, before | After | Healer mana, before | After |
|---|---:|---:|---:|---:|---:|---:|---:|
| Before 7 December | 752 | 0.81 / 0.83 | 0.81 / 0.80 | 57.3 / 56.2 | 57.3 / 56.1 | 34.4 / 36.8 | 34.4 / 36.7 |
| 7 to 13 December | 83 | 1.05 / 0.78 | 1.05 / 1.33 | 61.5 / 61.3 | 61.5 / 63.1 | 30.0 / 27.2 | 30.0 / 28.9 |
| Maraudon, before Prayer of Mending | 31 | 1.68 / 0.73 | 1.68 / 1.23 | 65.4 / 60.4 | 65.4 / 62.1 | 32.1 / 26.3 | 32.1 / 27.5 |
| Maraudon, with Prayer of Mending | 46 | 0.94 / 0.39 | 0.94 / 0.66 | 75.2 / 74.6 | 75.2 / 75.5 | 15.0 / 14.0 | 15.0 / 14.8 |

Over the newest 160 pulls the model casts 1.12 Renews a pull against the log's 1.14 (0.73 before), and the mean
error of lowest health went from -1.3 to +0.3 points. The run-to-run spread of the habit is large: the newest 160
pulls predicted single runs within 0.02 to 0.84 Renews a pull.

## Health cue thresholds under the survival cost, 15 December 2026

The emergency cue shares (`Emergency.lua`) and the Auto objective's switch shares (`RotationAdvice.lua`) were
measured on 14 December before the healer's Prayer of Mending and Renew rate were modeled and before advice was
ranked by one survival cost in the healer's mana (`live_encounters.survival_costs`). Both scripts now report that
cost per pull for pulls with the healer, as percent of the healer's mana pool.

Replays: the 281 grouped dungeon pulls of the combat logs with COMBATANT_INFO from 1 December to 15 December
(1, 5, 6 and 8 December and Maraudon; character levels 41 to 50), each log's own sheet and the level 51 spellbook
of snapshot 206, the installed RotationData.lua of 15 December, the healer of `healer_on`, 20 trials per pull and
rule (`log_sheet_replays`). Other logs of the period have no COMBATANT_INFO or no grouped pulls.

`defensive_thresholds.py`, with the healer, change per pull against the order alone (± two standard errors; survival
cost in points of the healer's pool, lowest health in points, damage taken and threat in percent):

| Rule | Survival cost | Lowest health | Damage taken | Threat | Uses /100 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Bulwark 30% | -0.77 ± 0.24 | +0.27 ± 0.11 | -1.4 ± 0.7 | -0.18 ± 0.06 | 4.7 |
| Bulwark 50% | -3.62 ± 0.60 | +1.11 ± 0.20 | -5.5 ± 1.2 | -0.89 ± 0.17 | 20.7 |
| Bulwark 70% | -9.33 ± 0.90 | +3.21 ± 0.30 | -15.8 ± 1.8 | -2.65 ± 0.33 | 67.3 |
| Bulwark 90% | -12.45 ± 0.76 | +4.81 ± 0.37 | -19.0 ± 1.5 | -3.46 ± 0.33 | 96.5 |

Each replayed pull starts with Bulwark ready, so a high share looks better than it plays: Bulwark has a 4 minute
cooldown and a dungeon pull comes about every minute. `chained()` carries each spell's cooldown between the pulls of
a log in time order (a pull that finds it cooling down plays as the order alone):

| Rule | Survival cost | Lowest health | Deaths /100 | Damage taken | Threat |
| --- | ---: | ---: | ---: | ---: | ---: |
| Bulwark 30% | -0.66 | +0.24 | -0.28 | -1.2 | -0.16 |
| Bulwark 50% | -2.16 | +0.69 | -0.20 | -3.4 | -0.57 |
| Bulwark 60% | -2.94 | +1.01 | -0.12 | -4.8 | -0.81 |
| Bulwark 70% | -3.27 | +1.10 | -0.03 | -5.5 | -0.90 |
| Bulwark 80% | -3.24 | +1.09 | +0.01 | -5.3 | -0.89 |
| Bulwark 90% | -3.24 | +1.27 | +0.02 | -4.9 | -0.86 |
| Bulwark 100% | -3.07 | +1.29 | +0.00 | -4.6 | -0.81 |
| Lay on Hands 20% | -0.37 | +0.10 | -0.20 | 0.0 | +0.44 |
| Lay on Hands 40% | -1.18 | +0.37 | -0.11 | 0.0 | +0.80 |
| Divine Shield 30% | -0.72 | +0.25 | -0.35 | -1.5 | -0.59 |
| Holy Light 50% | -0.20 | -0.05 | +0.07 | +0.8 | -0.65 |

Survival cost is least from 70% to 90%; 70% is the lowest share at that level. With the healer gone, Bulwark at 50%
and 70% prevent the same deaths (-11.7 ± 3.1 and -11.0 ± 3.0 per 100 pulls). Deaths with the healer differ by less
than their error (± 0.4 per 100). Change: the Bulwark cue moves from 50% to 70% of maximum health. Lay on Hands
stays at 20%: it is chosen on deaths with the healer gone, which the healer model does not change, and with the
healer its 20 minute cooldown spent at 40% buys 0.8 points of survival cost. Divine Shield 30% (only while Lay on
Hands cools down) and Holy Light 50% (solo) stay.

`switch_thresholds.py` on the same 281 pulls. Switching to Survival under a health share, change per pull against
never switching: at 50% survival cost -0.06 ± 0.05 and threat +0.21 ± 0.06%; at 65% -0.19 ± 0.08 and +0.65 ± 0.13%;
always Survival -0.54 ± 0.21 and +2.7 ± 0.5%. The gain comes only from pulls of 5 or more enemies (2-4 and 1 enemy:
no change beyond the error), where the installed Threat order (Judgement, Swift Judgement, Holy Shield, Seal of Fury,
Consecration) has no Holy Strike and the Survival order has it. The switch share is not what decides this, so
`LOW_HEALTH` stays at 50%; the 5+ Threat order is a question for the order picker. Sustain under a share of your
threat: 0.8 against 0.9, survival cost -0.32 ± 0.18 and -0.34 ± 0.18, so 80% stays. Low health against urgent party
threat: no difference.

Tie rule (owner's decision, 15 December 2026): orders tied on the projected shapes are compared again on the band's
recorded pulls with paired seeds (`live_encounters.recorded_tiebreak`), and a difference beyond two paired standard
errors decides. The 8% margin stays for changes the projection finds on its own.

## Talent order on the event simulator, 15 December 2026

`talent_events.py --runs 6 --jobs 4 --drop "Pursuit of Justice" --per-point` on snapshot 206 (level 51, 0/30/12),
the 1 attacker (28 pulls), 2-4 (170) and 5+ (160) bands with the group healer and the installed orders. Sanctified
Judgement's ranks come from Wowhead /forever spell 1311074: 33, 66 and 100% chance to return 20, 40 and 60% of the
judged seal's cost. Shieldsworn's spell blocking is not modeled.

Order: 52 Shieldsworn (+91.7 Stamina equivalents; survival +15.1, +10.4 and +14.5 and threat +34%, +24% and +23%
on the three bands, Holy Strike enters the 5+ order), 53-55 Sanctified Judgement, 56 Sacred Arbiter, 57-60
Deflection, +140.0 at 60. The formula search on the same export had Deflection at 53-55. Value per point against
the saved build (paired standard error of the survival cost 0.2-1.9%): Deflection 2.64, Toughness 2.47,
Anticipation 1.61, Improved Seals 3.88 (row closed), Divine Strength 0.91, Divine Intellect 0.60, Vindication 0.37,
Improved Hammer of Justice 0.00 (pulls end before its cooldown matters). Without Pursuit of Justice the build at 60 is
worth 6.2 more (Deflection 5/5 and Toughness 4/5). The refresh's settings (1 run, beam 1) give the same order to 59
and Anticipation in place of Deflection at 60, a tie within the error.

## Every talent and the guide builds on the event simulator, 15 December 2026

`talent_events.py --full --boss` on snapshot 206 (level 51, 0/30/12): the 1 attacker (28 pulls), 2-4 (170), 5+
(160) and single boss (39, 1 attacker order) bands with the group healer. Builds at 51 points, 8 runs per pull,
against the saved build in Stamina equivalents: Standard 0/35/16 +158.2, saved build with the search's order
(Shieldsworn, Sanctified Judgement 3, Sacred Arbiter, Deflection 4) +156.5, Dungeon 0/32/19 +152.8 (+154.0 with
Vindication spread), Wowhead's leveling build 0/32/19 +148.2, Shockprot 23/28/0 +55.8, Retprot 0/21/30 +52.0,
Offensive off-tank 23/0/28 -31.3 (3 runs). Differences between builds agree within 2.6 across the two halves of the
runs. Value per point added to the saved build (3 runs): Shieldsworn 102.3, Sanctified Judgement 11.9, Vengeance
10.8, Reverence 9.7, Sacred Arbiter 8.4, Consecrated Ground 7.8, Holy Shock 5.4 (51 on 1 attacker), Champion of the
Light 5.0, Improved Seals 4.0, Deflection 2.6, Toughness 2.1, Anticipation 1.7, Vindication 1.3 (1.2 spread; 2.4 on
the boss band), Eye for an Eye 0.8. Seal of Command, Repentance (counting every enemy as a Humanoid) and the talents
that act only through heals or cooldowns longer than one pull come out at 0. Removing a saved talent: Holy Shield
-70.6, Shield Specialization -65.5, Redoubt -49.7, Reckoning -32.7, Improved Righteous Fury -30.1. The search with
every talent offered (4 runs, beam 2) gives the same order to 60 as the search above.

## Archive index

### 14 December 2026

- <a name="the-advice-against-your-casts-14-december-2026"></a>[The advice against your casts, 14 December 2026](validation/2026-12-14.md#the-advice-against-your-casts-14-december-2026)
- <a name="auto-objective-switch-thresholds-14-december-2026"></a>[Auto objective switch thresholds, 14 December 2026](validation/2026-12-14.md#auto-objective-switch-thresholds-14-december-2026)
- <a name="level-rules-against-sessions-at-levels-19-to-48-14-december-2026"></a>[Level rules against sessions at levels 19 to 48, 14 December 2026](validation/2026-12-14.md#level-rules-against-sessions-at-levels-19-to-48-14-december-2026)
- <a name="enemy-crits-below-character-level-40-14-december-2026"></a>[Enemy crits below character level 40, 14 December 2026](validation/2026-12-14.md#enemy-crits-below-character-level-40-14-december-2026)
- <a name="replays-of-pulls-before-the-addon-recorded-14-december-2026"></a>[Replays of pulls before the addon recorded, 14 December 2026](validation/2026-12-14.md#replays-of-pulls-before-the-addon-recorded-14-december-2026)
- <a name="enemy-kinds-and-the-group-healer-on-the-older-pulls-14-december-2026"></a>[Enemy kinds and the group healer on the older pulls, 14 December 2026](validation/2026-12-14.md#enemy-kinds-and-the-group-healer-on-the-older-pulls-14-december-2026)
- <a name="swings-from-behind-per-pull-14-december-2026"></a>[Swings from behind, per pull, 14 December 2026](validation/2026-12-14.md#swings-from-behind-per-pull-14-december-2026)
- <a name="seal-of-fury-on-killing-swings-14-december-2026"></a>[Seal of Fury on killing swings, 14 December 2026](validation/2026-12-14.md#seal-of-fury-on-killing-swings-14-december-2026)
- <a name="replays-with-the-sheet-of-their-day-14-december-2026"></a>[Replays with the sheet of their day, 14 December 2026](validation/2026-12-14.md#replays-with-the-sheet-of-their-day-14-december-2026)
- <a name="crit-against-lower-level-enemies-14-december-2026"></a>[Crit against lower-level enemies, 14 December 2026](validation/2026-12-14.md#crit-against-lower-level-enemies-14-december-2026)
- <a name="projected-dungeons-14-december-2026"></a>[Projected dungeons, 14 December 2026](validation/2026-12-14.md#projected-dungeons-14-december-2026)
- <a name="touch-of-the-graves-heal-by-enemy-level-14-december-2026"></a>[Touch of the Grave's heal by enemy level, 14 December 2026](validation/2026-12-14.md#touch-of-the-graves-heal-by-enemy-level-14-december-2026)
- <a name="critical-strike-under-rallying-cry-14-december-2026"></a>[Critical strike under Rallying Cry, 14 December 2026](validation/2026-12-14.md#critical-strike-under-rallying-cry-14-december-2026)
- <a name="mana-on-death-and-lay-on-hands-14-december-2026"></a>[Mana on death and Lay on Hands, 14 December 2026](validation/2026-12-14.md#mana-on-death-and-lay-on-hands-14-december-2026)
- <a name="repeated-gear-checks-14-december-2026"></a>[Repeated gear checks, 14 December 2026](validation/2026-12-14.md#repeated-gear-checks-14-december-2026)
- <a name="full-absorbs-and-effects-after-enemy-death-14-december-2026"></a>[Full absorbs and effects after enemy death, 14 December 2026](validation/2026-12-14.md#full-absorbs-and-effects-after-enemy-death-14-december-2026)
- <a name="iron-creed-by-saved-rank-14-december-2026"></a>[Iron Creed by saved rank, 14 December 2026](validation/2026-12-14.md#iron-creed-by-saved-rank-14-december-2026)
- <a name="exorcism-14-december-2026"></a>[Exorcism, 14 December 2026](validation/2026-12-14.md#exorcism-14-december-2026)
- <a name="creature-type-coverage-14-december-2026"></a>[Creature type coverage, 14 December 2026](validation/2026-12-14.md#creature-type-coverage-14-december-2026)
- <a name="hammer-of-justice-14-december-2026"></a>[Hammer of Justice, 14 December 2026](validation/2026-12-14.md#hammer-of-justice-14-december-2026)
- <a name="rotation-panel-work-14-december-2026"></a>[Rotation panel work, 14 December 2026](validation/2026-12-14.md#rotation-panel-work-14-december-2026)
- <a name="large-pack-priority-14-december-2026"></a>[Large pack priority, 14 December 2026](validation/2026-12-14.md#large-pack-priority-14-december-2026)
- <a name="stamina-when-replacing-the-fifth-set-piece-14-december-2026"></a>[Stamina when replacing the fifth set piece, 14 December 2026](validation/2026-12-14.md#stamina-when-replacing-the-fifth-set-piece-14-december-2026)
- <a name="ogre-dominance-triggers-14-december-2026"></a>[Ogre Dominance triggers, 14 December 2026](validation/2026-12-14.md#ogre-dominance-triggers-14-december-2026)
- <a name="kroldok-resolve-cooldown-14-december-2026"></a>[Krol'dok Resolve cooldown, 14 December 2026](validation/2026-12-14.md#kroldok-resolve-cooldown-14-december-2026)
- <a name="delayed-defender-armor-readings-14-december-2026"></a>[Delayed defender armor readings, 14 December 2026](validation/2026-12-14.md#delayed-defender-armor-readings-14-december-2026)
- <a name="separating-enemy-attack-outcomes-from-mitigation-14-december-2026"></a>[Separating enemy attack outcomes from mitigation, 14 December 2026](validation/2026-12-14.md#separating-enemy-attack-outcomes-from-mitigation-14-december-2026)
- <a name="incoming-spells-that-open-a-pull-14-december-2026"></a>[Incoming spells that open a pull, 14 December 2026](validation/2026-12-14.md#incoming-spells-that-open-a-pull-14-december-2026)
- <a name="maximum-health-during-recorded-pulls-14-december-2026"></a>[Maximum health during recorded pulls, 14 December 2026](validation/2026-12-14.md#maximum-health-during-recorded-pulls-14-december-2026)
- <a name="recorded-self-healing-14-december-2026"></a>[Recorded self-healing, 14 December 2026](validation/2026-12-14.md#recorded-self-healing-14-december-2026)
- <a name="block-response-attribution-14-december-2026"></a>[Block response attribution, 14 December 2026](validation/2026-12-14.md#block-response-attribution-14-december-2026)
- <a name="direct-ending-mana-readings-14-december-2026"></a>[Direct ending mana readings, 14 December 2026](validation/2026-12-14.md#direct-ending-mana-readings-14-december-2026)
- <a name="righteous-fury-removal-during-a-pull-14-december-2026"></a>[Righteous Fury removal during a pull, 14 December 2026](validation/2026-12-14.md#righteous-fury-removal-during-a-pull-14-december-2026)
- <a name="spirit-regeneration-timing-14-december-2026"></a>[Spirit regeneration timing, 14 December 2026](validation/2026-12-14.md#spirit-regeneration-timing-14-december-2026)
- <a name="gear-and-pack-orders-on-lowest-health-14-december-2026"></a>[Gear and pack orders on lowest health, 14 December 2026](validation/2026-12-14.md#gear-and-pack-orders-on-lowest-health-14-december-2026)
- <a name="lowest-health-first-in-the-order-picks-14-december-2026"></a>[Lowest health first in the order picks, 14 December 2026](validation/2026-12-14.md#lowest-health-first-in-the-order-picks-14-december-2026)
- <a name="healing-received-from-the-group-14-december-2026"></a>[Healing received from the group, 14 December 2026](validation/2026-12-14.md#healing-received-from-the-group-14-december-2026)
  - <a name="the-healer-in-the-simulator"></a>[The healer in the simulator](validation/2026-12-14.md#the-healer-in-the-simulator)
- <a name="survival-scaled-by-the-danger-of-the-enemies-14-december-2026"></a>[Survival scaled by the danger of the enemies, 14 December 2026](validation/2026-12-14.md#survival-scaled-by-the-danger-of-the-enemies-14-december-2026)
- <a name="enemy-kinds-by-npc-id-14-december-2026"></a>[Enemy kinds by NPC ID, 14 December 2026](validation/2026-12-14.md#enemy-kinds-by-npc-id-14-december-2026)
  - <a name="hit-size-and-swing-speed-differ-by-kind"></a>[Hit size and swing speed differ by kind](validation/2026-12-14.md#hit-size-and-swing-speed-differ-by-kind)
  - <a name="misses-and-crits-by-kind"></a>[Misses and crits by kind](validation/2026-12-14.md#misses-and-crits-by-kind)
  - <a name="in-the-simulator"></a>[In the simulator](validation/2026-12-14.md#in-the-simulator)

### 13 December 2026

- <a name="rotation-panel-cost-in-the-lua-mock-13-december-2026"></a>[Rotation panel cost in the Lua mock, 13 December 2026](validation/2026-12-13.md#rotation-panel-cost-in-the-lua-mock-13-december-2026)
- <a name="enemy-miss-rates-in-held-out-sessions-13-december-2026"></a>[Enemy miss rates in held-out sessions, 13 December 2026](validation/2026-12-13.md#enemy-miss-rates-in-held-out-sessions-13-december-2026)
- <a name="time-below-the-cheapest-paid-spell-cost-13-december-2026"></a>[Time below the cheapest paid spell cost, 13 December 2026](validation/2026-12-13.md#time-below-the-cheapest-paid-spell-cost-13-december-2026)
- <a name="spell-ids-after-snapshot-trimming-13-december-2026"></a>[Spell IDs after snapshot trimming, 13 December 2026](validation/2026-12-13.md#spell-ids-after-snapshot-trimming-13-december-2026)
- <a name="pack-gear-scores-from-the-event-simulation-13-december-2026"></a>[Pack gear scores from the event simulation, 13 December 2026](validation/2026-12-13.md#pack-gear-scores-from-the-event-simulation-13-december-2026)
- <a name="survival-measured-as-log-time-to-die-or-as-health-lost-13-december-2026"></a>[Survival measured as log time to die or as health lost, 13 December 2026](validation/2026-12-13.md#survival-measured-as-log-time-to-die-or-as-health-lost-13-december-2026)
- <a name="why-the-rate-model-and-the-event-simulation-value-stats-differently-13-december-2026"></a>[Why the rate model and the event simulation value stats differently, 13 December 2026](validation/2026-12-13.md#why-the-rate-model-and-the-event-simulation-value-stats-differently-13-december-2026)
  - <a name="stability-across-seeds"></a>[Stability across seeds](validation/2026-12-13.md#stability-across-seeds)
- <a name="simulator-error-by-mechanic-and-group-13-december-2026"></a>[Simulator error by mechanic and group, 13 December 2026](validation/2026-12-13.md#simulator-error-by-mechanic-and-group-13-december-2026)
  - <a name="dual-wielding-enemies"></a>[Dual wielding enemies](validation/2026-12-13.md#dual-wielding-enemies)
- <a name="touch-of-the-grave-and-hammer-of-wrath-13-december-2026"></a>[Touch of the Grave and Hammer of Wrath, 13 December 2026](validation/2026-12-13.md#touch-of-the-grave-and-hammer-of-wrath-13-december-2026)
  - <a name="touch-of-the-grave"></a>[Touch of the Grave](validation/2026-12-13.md#touch-of-the-grave)
  - <a name="hammer-of-wrath"></a>[Hammer of Wrath](validation/2026-12-13.md#hammer-of-wrath)
  - <a name="recorded-pulls-with-both-effects-generated"></a>[Recorded pulls with both effects generated](validation/2026-12-13.md#recorded-pulls-with-both-effects-generated)
  - <a name="where-hammer-of-wrath-belongs-in-the-order"></a>[Where Hammer of Wrath belongs in the order](validation/2026-12-13.md#where-hammer-of-wrath-belongs-in-the-order)
- <a name="damage-and-death-timing-by-cause-13-december-2026"></a>[Damage and death timing by cause, 13 December 2026](validation/2026-12-13.md#damage-and-death-timing-by-cause-13-december-2026)
  - <a name="all-dungeon-records"></a>[All dungeon records](validation/2026-12-13.md#all-dungeon-records)
  - <a name="recorded-character-and-casts"></a>[Recorded character and casts](validation/2026-12-13.md#recorded-character-and-casts)
  - <a name="extreme-armor-and-a-second-dungeon"></a>[Extreme armor and a second dungeon](validation/2026-12-13.md#extreme-armor-and-a-second-dungeon)
  - <a name="live-pack-table-checks"></a>[Live pack table checks](validation/2026-12-13.md#live-pack-table-checks)
- <a name="enemy-health-and-kill-timing-13-december-2026"></a>[Enemy health and kill timing, 13 December 2026](validation/2026-12-13.md#enemy-health-and-kill-timing-13-december-2026)
  - <a name="recorded-events"></a>[Recorded events](validation/2026-12-13.md#recorded-events)
  - <a name="generated-player-damage"></a>[Generated player damage](validation/2026-12-13.md#generated-player-damage)
  - <a name="paired-gear-and-priority-trials"></a>[Paired gear and priority trials](validation/2026-12-13.md#paired-gear-and-priority-trials)
  - <a name="gear-and-cast-priorities-together"></a>[Gear and cast priorities together](validation/2026-12-13.md#gear-and-cast-priorities-together)
- <a name="shield-events-mana-and-joint-search-13-december-2026"></a>[Shield events, mana and joint search, 13 December 2026](validation/2026-12-13.md#shield-events-mana-and-joint-search-13-december-2026)
  - <a name="shield-accounting"></a>[Shield accounting](validation/2026-12-13.md#shield-accounting)
  - <a name="replay-against-observed-damage"></a>[Replay against observed damage](validation/2026-12-13.md#replay-against-observed-damage)
  - <a name="mana-evidence"></a>[Mana evidence](validation/2026-12-13.md#mana-evidence)
  - <a name="joint-comparison"></a>[Joint comparison](validation/2026-12-13.md#joint-comparison)
- <a name="gear-and-replay-checks-13-december-2026"></a>[Gear and replay checks, 13 December 2026](validation/2026-12-13.md#gear-and-replay-checks-13-december-2026)
  - <a name="item-stat-changes"></a>[Item stat changes](validation/2026-12-13.md#item-stat-changes)
  - <a name="crusader-and-melee-damage"></a>[Crusader and melee damage](validation/2026-12-13.md#crusader-and-melee-damage)
- <a name="ability-values-and-fight-conditions-behind-the-ability-orders-13-december-2026"></a>[Ability values and fight conditions behind the ability orders, 13 December 2026](validation/2026-12-13.md#ability-values-and-fight-conditions-behind-the-ability-orders-13-december-2026)
- <a name="the-two-fight-engines-against-the-logs-and-the-report-sections-on-the-pull-simulator-13-december-2026"></a>[The two fight engines against the logs, and the report sections on the pull simulator, 13 December 2026](validation/2026-12-13.md#the-two-fight-engines-against-the-logs-and-the-report-sections-on-the-pull-simulator-13-december-2026)
- <a name="talent-tools-compared-before-talent_optimizerpy-was-removed-13-december-2026"></a>[Talent tools compared before talent_optimizer.py was removed, 13 December 2026](validation/2026-12-13.md#talent-tools-compared-before-talent_optimizerpy-was-removed-13-december-2026)
- <a name="mana-thresholds-and-swift-judgement-13-december-2026"></a>[Mana thresholds and Swift Judgement, 13 December 2026](validation/2026-12-13.md#mana-thresholds-and-swift-judgement-13-december-2026)

### 12 December 2026

- <a name="selected-target-aggro-losses-12-december-2026"></a>[Selected target aggro losses, 12 December 2026](validation/2026-12-12.md#selected-target-aggro-losses-12-december-2026)
- <a name="threat-changes-between-samples-12-december-2026"></a>[Threat changes between samples, 12 December 2026](validation/2026-12-12.md#threat-changes-between-samples-12-december-2026)
- <a name="threat-recovery-with-hidden-amounts-12-december-2026"></a>[Threat recovery with hidden amounts, 12 December 2026](validation/2026-12-12.md#threat-recovery-with-hidden-amounts-12-december-2026)
- <a name="wisdom-hold-through-a-health-reset-12-december-2026"></a>[Wisdom hold through a health reset, 12 December 2026](validation/2026-12-12.md#wisdom-hold-through-a-health-reset-12-december-2026)
- <a name="wisdom-returns-near-the-mana-cap-12-december-2026"></a>[Wisdom returns near the mana cap, 12 December 2026](validation/2026-12-12.md#wisdom-returns-near-the-mana-cap-12-december-2026)
- <a name="consecration-first-tick-coverage-12-december-2026"></a>[Consecration first-tick coverage, 12 December 2026](validation/2026-12-12.md#consecration-first-tick-coverage-12-december-2026)
- <a name="consecration-and-multiple-judgements-of-wisdom-12-december-2026"></a>[Consecration and multiple Judgements of Wisdom, 12 December 2026](validation/2026-12-12.md#consecration-and-multiple-judgements-of-wisdom-12-december-2026)
- <a name="consecration-rank-on-paired-hints-12-december-2026"></a>[Consecration rank on paired hints, 12 December 2026](validation/2026-12-12.md#consecration-rank-on-paired-hints-12-december-2026)
- <a name="mana-for-adjacent-judgements-12-december-2026"></a>[Mana for adjacent Judgements, 12 December 2026](validation/2026-12-12.md#mana-for-adjacent-judgements-12-december-2026)
- <a name="holy-shield-reserve-after-reload-12-december-2026"></a>[Holy Shield reserve after reload, 12 December 2026](validation/2026-12-12.md#holy-shield-reserve-after-reload-12-december-2026)
- <a name="recovery-timing-across-a-full-schedule-12-december-2026"></a>[Recovery timing across a full schedule, 12 December 2026](validation/2026-12-12.md#recovery-timing-across-a-full-schedule-12-december-2026)
- <a name="mana-gap-before-holy-shield-12-december-2026"></a>[Mana gap before Holy Shield, 12 December 2026](validation/2026-12-12.md#mana-gap-before-holy-shield-12-december-2026)
- <a name="discounts-at-aura-interval-boundaries-12-december-2026"></a>[Discounts at aura interval boundaries, 12 December 2026](validation/2026-12-12.md#discounts-at-aura-interval-boundaries-12-december-2026)
- <a name="mana-and-duration-of-aura-intervals-12-december-2026"></a>[Mana and duration of aura intervals, 12 December 2026](validation/2026-12-12.md#mana-and-duration-of-aura-intervals-12-december-2026)
- <a name="trash-aura-scores-by-attacker-count-12-december-2026"></a>[Trash aura scores by attacker count, 12 December 2026](validation/2026-12-12.md#trash-aura-scores-by-attacker-count-12-december-2026)
- <a name="consecration-macro-border-12-december-2026"></a>[Consecration macro border, 12 December 2026](validation/2026-12-12.md#consecration-macro-border-12-december-2026)
- <a name="trash-attacker-overlap-12-december-2026"></a>[Trash attacker overlap, 12 December 2026](validation/2026-12-12.md#trash-attacker-overlap-12-december-2026)
- <a name="overlapping-attackers-12-december-2026"></a>[Overlapping attackers, 12 December 2026](validation/2026-12-12.md#overlapping-attackers-12-december-2026)
- <a name="combat-aura-selection-with-adds-12-december-2026"></a>[Combat aura selection with adds, 12 December 2026](validation/2026-12-12.md#combat-aura-selection-with-adds-12-december-2026)
- <a name="gear-scores-for-boss-pulls-with-adds-12-december-2026"></a>[Gear scores for boss pulls with adds, 12 December 2026](validation/2026-12-12.md#gear-scores-for-boss-pulls-with-adds-12-december-2026)
- <a name="single-boss-timing-samples-12-december-2026"></a>[Single-boss timing samples, 12 December 2026](validation/2026-12-12.md#single-boss-timing-samples-12-december-2026)
- <a name="remaining-attackers-after-a-boss-12-december-2026"></a>[Remaining attackers after a boss, 12 December 2026](validation/2026-12-12.md#remaining-attackers-after-a-boss-12-december-2026)
- <a name="instance-changes-and-named-bosses-12-december-2026"></a>[Instance changes and named bosses, 12 December 2026](validation/2026-12-12.md#instance-changes-and-named-bosses-12-december-2026)
- <a name="selecting-priorities-with-input-delays-12-december-2026"></a>[Selecting priorities with input delays, 12 December 2026](validation/2026-12-12.md#selecting-priorities-with-input-delays-12-december-2026)
- <a name="priority-cast-spacing-12-december-2026"></a>[Priority cast spacing, 12 December 2026](validation/2026-12-12.md#priority-cast-spacing-12-december-2026)
- <a name="native-cast-spacing-12-december-2026"></a>[Native cast spacing, 12 December 2026](validation/2026-12-12.md#native-cast-spacing-12-december-2026)
- <a name="paired-cast-observations-12-december-2026"></a>[Paired cast observations, 12 December 2026](validation/2026-12-12.md#paired-cast-observations-12-december-2026)
- <a name="paired-spell-priority-12-december-2026"></a>[Paired spell priority, 12 December 2026](validation/2026-12-12.md#paired-spell-priority-12-december-2026)
- <a name="paid-pairs-with-hidden-mana-12-december-2026"></a>[Paid pairs with hidden mana, 12 December 2026](validation/2026-12-12.md#paid-pairs-with-hidden-mana-12-december-2026)
- <a name="consecration-after-learning-a-rank-12-december-2026"></a>[Consecration after learning a rank, 12 December 2026](validation/2026-12-12.md#consecration-after-learning-a-rank-12-december-2026)
- <a name="consecration-shortcut-conflicts-12-december-2026"></a>[Consecration shortcut conflicts, 12 December 2026](validation/2026-12-12.md#consecration-shortcut-conflicts-12-december-2026)
- <a name="periodic-spirit-recovery-12-december-2026"></a>[Periodic spirit recovery, 12 December 2026](validation/2026-12-12.md#periodic-spirit-recovery-12-december-2026)
- <a name="mana-after-paid-casts-12-december-2026"></a>[Mana after paid casts, 12 December 2026](validation/2026-12-12.md#mana-after-paid-casts-12-december-2026)
- <a name="mana-readings-at-paid-casts-12-december-2026"></a>[Mana readings at paid casts, 12 December 2026](validation/2026-12-12.md#mana-readings-at-paid-casts-12-december-2026)
- <a name="recovery-around-five-seconds-12-december-2026"></a>[Recovery around five seconds, 12 December 2026](validation/2026-12-12.md#recovery-around-five-seconds-12-december-2026)
- <a name="timed-holy-shield-reserve-12-december-2026"></a>[Timed Holy Shield reserve, 12 December 2026](validation/2026-12-12.md#timed-holy-shield-reserve-12-december-2026)
- <a name="party-threat-forecasts-12-december-2026"></a>[Party threat forecasts, 12 December 2026](validation/2026-12-12.md#party-threat-forecasts-12-december-2026)
- <a name="consecration-hint-comparisons-12-december-2026"></a>[Consecration hint comparisons, 12 December 2026](validation/2026-12-12.md#consecration-hint-comparisons-12-december-2026)
- <a name="sustain-reserve-12-december-2026"></a>[Sustain reserve, 12 December 2026](validation/2026-12-12.md#sustain-reserve-12-december-2026)
- <a name="opening-mana-forecasts-12-december-2026"></a>[Opening mana forecasts, 12 December 2026](validation/2026-12-12.md#opening-mana-forecasts-12-december-2026)
- <a name="starting-mana-for-objectives-12-december-2026"></a>[Starting mana for objectives, 12 December 2026](validation/2026-12-12.md#starting-mana-for-objectives-12-december-2026)
- <a name="objective-plan-duration-12-december-2026"></a>[Objective plan duration, 12 December 2026](validation/2026-12-12.md#objective-plan-duration-12-december-2026)
- <a name="consecration-rank-changes-12-december-2026"></a>[Consecration rank changes, 12 December 2026](validation/2026-12-12.md#consecration-rank-changes-12-december-2026)
- <a name="alternative-iron-creed-timing-12-december-2026"></a>[Alternative Iron Creed timing, 12 December 2026](validation/2026-12-12.md#alternative-iron-creed-timing-12-december-2026)
- <a name="iron-creed-damage-by-attacker-12-december-2026"></a>[Iron Creed damage by attacker, 12 December 2026](validation/2026-12-12.md#iron-creed-damage-by-attacker-12-december-2026)
- <a name="iron-creed-timing-12-december-2026"></a>[Iron Creed timing, 12 December 2026](validation/2026-12-12.md#iron-creed-timing-12-december-2026)
- <a name="inspiration-armor-12-december-2026"></a>[Inspiration armor, 12 December 2026](validation/2026-12-12.md#inspiration-armor-12-december-2026)
- <a name="macro-hints-and-temporary-buffs-12-december-2026"></a>[Macro hints and temporary buffs, 12 December 2026](validation/2026-12-12.md#macro-hints-and-temporary-buffs-12-december-2026)
- <a name="well-fed-experience-bonus-12-december-2026"></a>[Well Fed experience bonus, 12 December 2026](validation/2026-12-12.md#well-fed-experience-bonus-12-december-2026)
- <a name="paying-for-a-missing-blessing-12-december-2026"></a>[Paying for a missing blessing, 12 December 2026](validation/2026-12-12.md#paying-for-a-missing-blessing-12-december-2026)
- <a name="blessing-comparisons-12-december-2026"></a>[Blessing comparisons, 12 December 2026](validation/2026-12-12.md#blessing-comparisons-12-december-2026)
- <a name="macro-spell-ids-12-december-2026"></a>[Macro spell IDs, 12 December 2026](validation/2026-12-12.md#macro-spell-ids-12-december-2026)
- <a name="spirit-recovery-sensitivity-12-december-2026"></a>[Spirit recovery sensitivity, 12 December 2026](validation/2026-12-12.md#spirit-recovery-sensitivity-12-december-2026)
- <a name="spell-affordability-and-expired-buffs-12-december-2026"></a>[Spell affordability and expired buffs, 12 December 2026](validation/2026-12-12.md#spell-affordability-and-expired-buffs-12-december-2026)
- <a name="action-binding-checks-12-december-2026"></a>[Action binding checks, 12 December 2026](validation/2026-12-12.md#action-binding-checks-12-december-2026)
- <a name="recovery-after-payment-12-december-2026"></a>[Recovery after payment, 12 December 2026](validation/2026-12-12.md#recovery-after-payment-12-december-2026)
- <a name="regeneration-between-payments-12-december-2026"></a>[Regeneration between payments, 12 December 2026](validation/2026-12-12.md#regeneration-between-payments-12-december-2026)
- <a name="holy-shield-exhaustion-and-refund-timing-12-december-2026"></a>[Holy Shield exhaustion and refund timing, 12 December 2026](validation/2026-12-12.md#holy-shield-exhaustion-and-refund-timing-12-december-2026)
- <a name="consecration-rank-comparisons-12-december-2026"></a>[Consecration rank comparisons, 12 December 2026](validation/2026-12-12.md#consecration-rank-comparisons-12-december-2026)
- <a name="holy-shield-reserve-checks-12-december-2026"></a>[Holy Shield reserve checks, 12 December 2026](validation/2026-12-12.md#holy-shield-reserve-checks-12-december-2026)
- <a name="pull-recap-and-macro-diagnostics-12-december-2026"></a>[Pull recap and macro diagnostics, 12 December 2026](validation/2026-12-12.md#pull-recap-and-macro-diagnostics-12-december-2026)
- <a name="stacking-stamina-and-timed-search-12-december-2026"></a>[Stacking Stamina and timed search, 12 December 2026](validation/2026-12-12.md#stacking-stamina-and-timed-search-12-december-2026)
- <a name="consecration-macro-button-12-december-2026"></a>[Consecration macro button, 12 December 2026](validation/2026-12-12.md#consecration-macro-button-12-december-2026)
- <a name="hammer-of-wrath-by-pull-haste-12-december-2026"></a>[Hammer of Wrath by pull haste, 12 December 2026](validation/2026-12-12.md#hammer-of-wrath-by-pull-haste-12-december-2026)
- <a name="combined-replay-and-opener-checks-12-december-2026"></a>[Combined replay and opener checks, 12 December 2026](validation/2026-12-12.md#combined-replay-and-opener-checks-12-december-2026)
- <a name="priority-timing-and-target-identity-12-december-2026"></a>[Priority timing and target identity, 12 December 2026](validation/2026-12-12.md#priority-timing-and-target-identity-12-december-2026)
- <a name="geilhast-encounter-times-12-december-2026"></a>[Geilhast encounter times, 12 December 2026](validation/2026-12-12.md#geilhast-encounter-times-12-december-2026)
- <a name="opening-mana-estimates-12-december-2026"></a>[Opening mana estimates, 12 December 2026](validation/2026-12-12.md#opening-mana-estimates-12-december-2026)
- <a name="consecration-ranks-12-december-2026"></a>[Consecration ranks, 12 December 2026](validation/2026-12-12.md#consecration-ranks-12-december-2026)
- <a name="aura-comparisons-12-december-2026"></a>[Aura comparisons, 12 December 2026](validation/2026-12-12.md#aura-comparisons-12-december-2026)
- <a name="mana-at-spell-completion-12-december-2026"></a>[Mana at spell completion, 12 December 2026](validation/2026-12-12.md#mana-at-spell-completion-12-december-2026)
- <a name="archive-and-dungeon-alternatives-12-december-2026"></a>[Archive and dungeon alternatives, 12 December 2026](validation/2026-12-12.md#archive-and-dungeon-alternatives-12-december-2026)
- <a name="consecutive-pulls-and-prediction-error-12-december-2026"></a>[Consecutive pulls and prediction error, 12 December 2026](validation/2026-12-12.md#consecutive-pulls-and-prediction-error-12-december-2026)
- <a name="adaptive-rotation-simulation-12-december-2026"></a>[Adaptive rotation simulation, 12 December 2026](validation/2026-12-12.md#adaptive-rotation-simulation-12-december-2026)
- <a name="defensive-effects-and-mana-audit-12-december-2026"></a>[Defensive effects and mana audit, 12 December 2026](validation/2026-12-12.md#defensive-effects-and-mana-audit-12-december-2026)
- <a name="advisor-duration-matches-12-december-2026"></a>[Advisor duration matches, 12 December 2026](validation/2026-12-12.md#advisor-duration-matches-12-december-2026)

### 8 to 11 December 2026

- <a name="wisdom-prediction-check-11-december-2026"></a>[Wisdom prediction check, 11 December 2026](validation/2026-12-08-to-11.md#wisdom-prediction-check-11-december-2026)
- <a name="original-comparison"></a>[Original comparison](validation/2026-12-08-to-11.md#original-comparison)
- <a name="counts-that-dont-depend-on-pull-boundaries"></a>[Counts that don't depend on pull boundaries](validation/2026-12-08-to-11.md#counts-that-dont-depend-on-pull-boundaries)
- <a name="numbers-with-two-possible-definitions"></a>[Numbers with two possible definitions](validation/2026-12-08-to-11.md#numbers-with-two-possible-definitions)
- <a name="pull-level-numbers-depend-on-the-5-s-gap"></a>[Pull-level numbers (depend on the 5 s gap)](validation/2026-12-08-to-11.md#pull-level-numbers-depend-on-the-5-s-gap)
- <a name="spell-power-fits-non-crit-hits-base-amount-judgement-of-the-crusader-excluded"></a>[Spell-power fits (non-crit hits, base amount, Judgement of the Crusader excluded)](validation/2026-12-08-to-11.md#spell-power-fits-non-crit-hits-base-amount-judgement-of-the-crusader-excluded)
- <a name="found-while-validating"></a>[Found while validating](validation/2026-12-08-to-11.md#found-while-validating)
- <a name="movement-in-pulls-2026-12-10"></a>[Movement in pulls (2026-12-10)](validation/2026-12-08-to-11.md#movement-in-pulls-2026-12-10)
- <a name="kroldok-battlegears-stacking-stamina-2026-12-10"></a>[Krol'dok Battlegear's stacking Stamina (2026-12-10)](validation/2026-12-08-to-11.md#kroldok-battlegears-stacking-stamina-2026-12-10)
- <a name="combatant_info-at-boss-encounters-2026-12-09"></a>[COMBATANT_INFO at boss encounters (2026-12-09)](validation/2026-12-08-to-11.md#combatant_info-at-boss-encounters-2026-12-09)
  - <a name="checked-against-known-values"></a>[Checked against known values](validation/2026-12-08-to-11.md#checked-against-known-values)
  - <a name="hp-and-mana-bases-by-level"></a>[HP and mana bases by level](validation/2026-12-08-to-11.md#hp-and-mana-bases-by-level)
  - <a name="not-verified"></a>[Not verified](validation/2026-12-08-to-11.md#not-verified)
  - <a name="default-output-unchanged"></a>[Default output unchanged](validation/2026-12-08-to-11.md#default-output-unchanged)
  - <a name="found-while-checking"></a>[Found while checking](validation/2026-12-08-to-11.md#found-while-checking)
- <a name="environmental_damage-2026-12-09"></a>[ENVIRONMENTAL_DAMAGE (2026-12-09)](validation/2026-12-08-to-11.md#environmental_damage-2026-12-09)
- <a name="december-tuning-in-the-archived-logs"></a>[December tuning in the archived logs](validation/2026-12-08-to-11.md#december-tuning-in-the-archived-logs)
- <a name="zulfarrak-replay-on-9-december"></a>[Zul'Farrak replay on 9 December](validation/2026-12-08-to-11.md#zulfarrak-replay-on-9-december)
- <a name="rotation-replay-of-the-9-december-zulfarrak-log"></a>[Rotation replay of the 9 December Zul'Farrak log](validation/2026-12-08-to-11.md#rotation-replay-of-the-9-december-zulfarrak-log)
- <a name="redoubt-procs-on-every-swing-2026-12-10"></a>[Redoubt procs on every swing (2026-12-10)](validation/2026-12-08-to-11.md#redoubt-procs-on-every-swing-2026-12-10)
- <a name="resisted-magic-damage-2026-12-10"></a>[Resisted magic damage (2026-12-10)](validation/2026-12-08-to-11.md#resisted-magic-damage-2026-12-10)
- <a name="reckoning-proc-chances-2026-12-10"></a>[Reckoning proc chances (2026-12-10)](validation/2026-12-08-to-11.md#reckoning-proc-chances-2026-12-10)
- <a name="open-model-values-measured-from-the-logs-2026-12-11"></a>[Open model values measured from the logs (2026-12-11)](validation/2026-12-08-to-11.md#open-model-values-measured-from-the-logs-2026-12-11)
  - <a name="armor-constant"></a>[Armor constant](validation/2026-12-08-to-11.md#armor-constant)
  - <a name="holy-strike"></a>[Holy Strike](validation/2026-12-08-to-11.md#holy-strike)
  - <a name="judgement-of-the-crusader-per-ability"></a>[Judgement of the Crusader, per ability](validation/2026-12-08-to-11.md#judgement-of-the-crusader-per-ability)
  - <a name="iron-creed-and-improved-righteous-fury"></a>[Iron Creed and Improved Righteous Fury](validation/2026-12-08-to-11.md#iron-creed-and-improved-righteous-fury)
  - <a name="crits-consecration-and-healing-items"></a>[Crits, Consecration and healing items](validation/2026-12-08-to-11.md#crits-consecration-and-healing-items)
  - <a name="not-in-the-logs"></a>[Not in the logs](validation/2026-12-08-to-11.md#not-in-the-logs)
- <a name="pull-simulator-against-the-logs-2026-12-11"></a>[Pull simulator against the logs (2026-12-11)](validation/2026-12-08-to-11.md#pull-simulator-against-the-logs-2026-12-11)
  - <a name="rules-measured-for-the-simulator"></a>[Rules measured for the simulator](validation/2026-12-08-to-11.md#rules-measured-for-the-simulator)
  - <a name="zulfarrak"></a>[Zul'Farrak](validation/2026-12-08-to-11.md#zulfarrak)
  - <a name="wailing-caverns"></a>[Wailing Caverns](validation/2026-12-08-to-11.md#wailing-caverns)
  - <a name="open"></a>[Open](validation/2026-12-08-to-11.md#open)
- <a name="blocks-hidden-by-a-full-absorb-2026-12-11"></a>[Blocks hidden by a full absorb (2026-12-11)](validation/2026-12-08-to-11.md#blocks-hidden-by-a-full-absorb-2026-12-11)
- <a name="enemy-swings-from-behind-2026-12-11"></a>[Enemy swings from behind (2026-12-11)](validation/2026-12-08-to-11.md#enemy-swings-from-behind-2026-12-11)
  - <a name="share-of-the-swings-from-behind"></a>[Share of the swings from behind](validation/2026-12-08-to-11.md#share-of-the-swings-from-behind)
  - <a name="block-bonuses-against-attackers-in-front"></a>[Block bonuses against attackers in front](validation/2026-12-08-to-11.md#block-bonuses-against-attackers-in-front)
  - <a name="dodge-parry-and-miss-against-the-character-sheet"></a>[Dodge, parry and miss against the character sheet](validation/2026-12-08-to-11.md#dodge-parry-and-miss-against-the-character-sheet)
  - <a name="effect-on-the-stat-weights"></a>[Effect on the stat weights](validation/2026-12-08-to-11.md#effect-on-the-stat-weights)
- <a name="zulfarrak-rotation-groups-2026-12-13"></a>[Zul'Farrak rotation groups (2026-12-13)](validation/2026-12-08-to-11.md#zulfarrak-rotation-groups-2026-12-13)
- <a name="creatures-with-the-neutral-reaction-bit-2026-12-11"></a>[Creatures with the neutral reaction bit (2026-12-11)](validation/2026-12-08-to-11.md#creatures-with-the-neutral-reaction-bit-2026-12-11)
- <a name="warchiefs-blessing-and-the-global-cooldown-2026-12-11"></a>[Warchief's Blessing and the global cooldown (2026-12-11)](validation/2026-12-08-to-11.md#warchiefs-blessing-and-the-global-cooldown-2026-12-11)
  - <a name="offline-replay-trial"></a>[Offline replay trial](validation/2026-12-08-to-11.md#offline-replay-trial)
- <a name="wailing-caverns-mana-accounting-2026-12-11"></a>[Wailing Caverns mana accounting (2026-12-11)](validation/2026-12-08-to-11.md#wailing-caverns-mana-accounting-2026-12-11)
  - <a name="passive-regeneration"></a>[Passive regeneration](validation/2026-12-08-to-11.md#passive-regeneration)
  - <a name="shield-specialization"></a>[Shield Specialization](validation/2026-12-08-to-11.md#shield-specialization)
  - <a name="timing-still-to-resolve"></a>[Timing still to resolve](validation/2026-12-08-to-11.md#timing-still-to-resolve)
- <a name="pull-effect-timelines-2026-12-11"></a>[Pull effect timelines (2026-12-11)](validation/2026-12-08-to-11.md#pull-effect-timelines-2026-12-11)
