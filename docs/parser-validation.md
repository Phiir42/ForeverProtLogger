# parse_combatlog.py vs the stat-weight doc (2026-12-08)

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

## The advice against your casts, 14 December 2026

`pipeline/advice_vs_play.py` replays the same 1,236 pulls as the switch threshold check (207 addon records, 1,029
log replays, levels 19 to 49) with your recorded casts and with the Auto objective of addon 0.5.80 on the installed
RotationData.lua (level 49 orders; at lower levels the spells the sheet lacks are left out). Same dice for both,
20 trials per pull. The advice is pressed your median wait after each global cooldown, measured per pull (median
0.32 s); pressed at once the results change by under 2 points of threat, so timing explains little of the
difference. A pull counts as helped or hurt by the first of these that moves past its tolerance: lowest health
(2 points), damage taken (2% and 1% of maximum health), threat (2%), damage dealt (2%). Cells are advice minus
your casts per pull, ± two standard errors.

| Group | Pulls | Helped | Hurt | Lowest health | Damage taken | Threat | Mana at end |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| All | 1,236 | 969 | 227 | +0.9 ± 0.1 | -4.5% ± 0.3 | +16.3% ± 1.3 | -226 ± 24 |
| Level 10-29 | 348 | 184 | 146 | +0.2 ± 0.1 | +0.0% ± 0.2 | -4.1% ± 2.5 | -6 ± 19 |
| Level 30-39 | 454 | 425 | 24 | +1.5 ± 0.2 | -5.8% ± 0.4 | +24.7% ± 2.0 | -305 ± 39 |
| Level 40-44 | 125 | 118 | 4 | +1.4 ± 0.3 | -5.2% ± 0.7 | +19.0% ± 2.2 | -439 ± 69 |
| Level 45-49 | 309 | 242 | 53 | +0.7 ± 0.1 | -4.4% ± 0.8 | +13.2% ± 2.0 | -272 ± 60 |
| Level 45-49, 1 attacker | 102 | 53 | 42 | +0.2 ± 0.1 | -8.9% ± 4.5 | +7.1% ± 5.3 | +155 ± 82 |
| Level 45-49, 2-4 attackers | 122 | 112 | 6 | +1.0 ± 0.3 | -7.1% ± 1.7 | +20.3% ± 3.8 | -520 ± 83 |
| Level 45-49, 5+ attackers | 85 | 77 | 5 | +0.8 ± 0.3 | -3.3% ± 0.7 | +10.8% ± 2.1 | -429 ± 94 |

- The difference is mostly Holy Shield. You cast it 0.6 times per pull where you had it, the advice 2.6 (level
  45-49: 2.1 against 3.4), and Swift Judgement 0.5 against 1.0. The advice casts Consecration less on 1 attacker
  (none) and on 5+ (4.1 against 2.8 grouped).
- Levels 10-29 are the only group the advice does not improve: without Holy Shield the level 49 orders drop
  Consecration (2.0 against 0.9 per pull) and lose 4% threat. Those orders are not what the addon would have shown
  at those levels, so this says nothing about current play.
- At level 45-49 the pulls the advice loses are mostly single enemies where you cast Consecration (1.6 per pull
  on the 42 it lost, 0.4 on those it won): your Consecration gave more threat for mana. Over all 102 single-enemy
  pulls the advice still gains 7% threat, takes 9% less damage and keeps 155 more mana.
- The advice spends more mana on packs. Played as whole runs with that mana carried from pull to pull and drinking
  time counted (`--chain`, 13 addon runs), it keeps its gain: threat per elapsed second +7 to +21% on every run
  of 14 pulls or more, damage taken lower on every run, 8 to 37 s more drinking per run, no added deaths.
- Not modeled: the boss profile and dungeon-specific variants (every pull uses its pack size band), the solo
  "mana for the next pull" Sustain switch, and the hidden-mana Seal of Wisdom rule.

No order changes follow from this. Rows and report: project files `advice-work/`.

## Auto objective switch thresholds, 14 December 2026

`pipeline/switch_thresholds.py` replays 1,236 recorded pulls at levels 19 to 49: 207 from addon records
(`replay_exports.py`, 13 runs) and 1,029 from the combat logs of 7 November to 8 December
(`log_sheet_replays.py`, COMBATANT_INFO sheets), with 16 pulls both cover kept as the addon's. Each pull is played
20 times by each policy with the same dice; the orders are the installed RotationData.lua's (snapshot 176, level
49): the profile's priority for Threat and `plans[band]` for Speed, Sustain and Survival. Enemy swing times, other
players' damage and the healer's behaviour come from the recording; 765 pulls had a party member heal you and use
the fitted group healer. Cells below are mean changes per pull against the first row with two standard errors
across pulls. Lowest health is in points of maximum health; time at risk is seconds per pull that another
player's threat on an enemy was above 110% of yours. The full tables are in the project files
(switch-work/report3.md).

Other players' threat is their recorded damage on each enemy (rotation_observations `other_damage`), the
highest player at each moment (`pull_sim_report.rival_curve`), with no class or stance modifier and no healing
threat. It feeds `Result.at_risk` and the policies' party threat readings; it does not change the enemy's health.

Survival below a share of maximum health (all 1,236 pulls; 267 of them fall below 50% under Threat, 73 below 35%):

| Share | Lowest health | Damage taken | Threat | Mana at end | Time at risk |
| --- | ---: | ---: | ---: | ---: | ---: |
| never (mean per pull) | 67.4% | 1,821 | 10,733 | 313 | 14.73 s |
| 20% | +0.00 ± 0.00 | -0.00 ± 0.00% | -0.01 ± 0.01% | -0.1 ± 0.4 | +0.00 ± 0.00 |
| 35% | +0.00 ± 0.00 | -0.01 ± 0.00% | -0.02 ± 0.01% | -0.2 ± 0.6 | +0.00 ± 0.01 |
| 50% | +0.01 ± 0.00 | -0.02 ± 0.01% | -0.06 ± 0.03% | +0.2 ± 1.4 | +0.00 ± 0.02 |
| 65% | +0.02 ± 0.01 | -0.09 ± 0.02% | -0.32 ± 0.11% | +1.0 ± 4.0 | +0.06 ± 0.05 |
| always | +0.16 ± 0.04 | -1.21 ± 0.16% | -6.98 ± 1.21% | +137 ± 31 | +4.51 ± 0.79 |

The objective puts lowest health first and holding threat second. Always playing Survival raises the lowest
health most but adds 4.5 s at risk per pull (31%), and at 65% time at risk rises overall and on packs of 5+
(+0.17 ± 0.14 s). 50% is the highest share that leaves time at risk unchanged; against 35% it raises lowest
health by 0.005 ± 0.004 points and takes 0.35 ± 0.15 less damage per pull. On one attacker no share changes the
lowest health: the Survival plan adds Consecration there, and from 50% up it only spends mana (-8.6 ± 5.1 at
50%). The addon now switches at 50% (`LOW_HEALTH` in RotationAdvice.lua).

Sustain when projected party threat is under a share of yours (the 1,059 pulls with another player's damage or
healing; `R.pressure`'s three-second trend, readings 0.5 to 2 s apart; Build threat held at 95%; one attacker
drops Consecration from Sustain as `choose()` does):

| Share | Lowest health | Damage taken | Threat | Mana at end | Time at risk |
| --- | ---: | ---: | ---: | ---: | ---: |
| never (mean per pull) | 63.7% | 2,078 | 10,576 | 243 | 17.20 s |
| 20% | +0.03 ± 0.02 | -0.05 ± 0.03% | +0.04 ± 0.11% | +10.6 ± 3.3 | -0.00 ± 0.09 |
| 50% | +0.04 ± 0.02 | -0.06 ± 0.04% | -0.01 ± 0.12% | +20.6 ± 4.4 | -0.03 ± 0.11 |
| 80% | +0.04 ± 0.02 | -0.07 ± 0.04% | +0.04 ± 0.14% | +25.9 ± 5.0 | -0.07 ± 0.12 |
| 90% | +0.04 ± 0.02 | -0.08 ± 0.04% | +0.04 ± 0.14% | +27.3 ± 5.2 | -0.07 ± 0.12 |

90% against 80% differs only in mana (+1.4 ± 0.6 per pull) and is otherwise tied, so the documented 80% stays.
On 2-4 attackers Sustain at any share adds 0.16 to 0.19 s at risk (± 0.09) to 9.2 s, and at 80% costs 0.5%
threat while saving 52 mana; on 5+ it changes nothing measurable. Putting low health before urgent party threat changed
nothing (0.00 ± 0.00 points), so urgent threat keeps its place. The 95% Build threat share was not varied.

Speed against Threat when solo, each enemy at its recorded maximum health and dying from your damage (174 solo
pulls; Speed minus Threat):

| Enemy level | Pulls | Seconds | Lowest health | Damage taken | Mana at end |
| --- | ---: | ---: | ---: | ---: | ---: |
| 0-2 below or higher | 10 | -0.84 ± 0.98 | -0.05 ± 0.18 | +0.0 ± 1.1% | -398 ± 233 |
| 3-5 below | 9 | -0.80 ± 1.16 | +0.17 ± 0.25 | -3.0 ± 3.9% | -454 ± 239 |
| 6-7 below | 12 | -0.30 ± 1.27 | +0.04 ± 0.07 | -0.8 ± 1.6% | -501 ± 135 |
| 8-10 below | 3 | +2.89 ± 4.48 | +0.06 ± 0.15 | -1.0 ± 4.0% | -125 ± 210 |
| 11+ below | 140 | -0.33 ± 0.27 | -0.08 ± 0.07 | +1.8 ± 1.2% | -247 ± 55 |

Speed shortens no group of solo pulls by more than a second, spends 125 to 500 more mana, and against enemies
11+ levels below lowers the lowest health and takes 1.8% more damage. Auto no longer switches to Speed solo; the
8-level rule is gone. Only 3 pulls fall at 8-10 levels below and 31 within 7 levels, so the solo comparison at
those gaps rests on few pulls.

Seal of Wisdom with mana hidden (`hiddenManaSeal`). It fires when Consecration (288 mana) or Holy Shield (135)
lacks mana, and needs Seal of Wisdom (153) itself to be affordable, so it acts between 7% and 14% of the 2,075
mana pool. `switch_thresholds.py --wisdom` runs seal_planner's one-enemy comparison (snapshot 176's export,
Fury up) of Wisdom and its Judgement against keeping Fury. At 8% mana, Wisdom minus Fury:

| Seconds left | 4 | 8 | 12 | 16 | 20 | 24 | 28 | 35 | 40 | 50 | 60 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Damage taken | +11.6 | +17.7 | +31.3 | +45.0 | +50.1 | +48.4 | +34.8 | +1.5 | -7.3 | -36.3 | -39.3 |
| Threat | -882 | -933 | -1,029 | -735 | -1,161 | -759 | -663 | -403 | -326 | +320 | +736 |
| Ending mana | +16 | +13 | +54 | +12 | +130 | +3 | +3 | +95 | +4 | -46 | +118 |

Losing Seal of Fury loses its threat and Light's Fury absorbs, which the returned mana repays in damage taken
from 35 to 40 s and in threat from 40 to 50 s. At 10% damage taken crosses zero between 35 and 40 s, at 12%
it stays at +2 to +4 to 60 s. The mana column is not monotonic: the rate model's mean balance between casts
makes single Holy Shield casts appear and disappear. The addon now keeps Fury when the known time to live is
under 40 s (`WISDOM_SECONDS`, was 8 s). With no known time to live the rule still fires.

## Level rules against sessions at levels 19 to 48, 14 December 2026

The rules that change with the enemy's level relative to yours, checked on 1,238 pulls with a COMBATANT_INFO
(level from talent points + 9) in the logs of 7 November to 12 December, levels 19 to 48. Gap is the enemy's level
less yours.

Avoidance (`pull_sim._incoming_table`): the sheet's dodge, parry and block, and the enemies' misses, change by 0.2
points per level of gap (0.04 per point of skill). Fit: share of swings by the pull's swing-weighted gap, with one
intercept per log and level so gear and talents drop out, weighted by swings. Dodge and parry count front swings,
block front swings with no Holy Shield or Redoubt up, misses all swings from enemies that do not dual wield.

| Outcome | Swings | Slope per level of gap | Model |
| --- | ---: | ---: | ---: |
| Dodge | 40,155 | -0.164 +/- 0.066 | -0.2 |
| Parry | 40,155 | -0.148 +/- 0.065 | -0.2 |
| Block, nothing up | 14,461 | -0.298 +/- 0.109 | -0.2 |
| Enemy miss | 38,235 | -0.088 +/- 0.064 | -0.2 |

The four together give -0.150 +/- 0.035 (z +1.4 against the model). Most swings come from gaps of -9 to +1.
By character level the slopes scatter within their errors (dodge -0.25, -0.19 and -0.04 at 19 to 29, 30 to 39
and 41 to 48, each +/- 0.08 to 0.20). The rule stays.

Armor (`armor_constant`, 400 + 85 x the attacker's level): ordinary unblocked hits taken divided by base damage x
`physical_share` at the armor at the start of the pull, single-level pulls. By gap from -7 to +2 the median is
0.996 to 1.022 (120 to 520 hits each). By character level it is 1.00 to 1.02 from 19 to 37 and falls to 0.88 to
0.89 from 44 on, which is Improved Righteous Fury (taken separately in `taken_mult`), not armor. The replays of
"Replays of pulls before the addon recorded" (which apply both) put melee damage taken within -1.9% to +2.4% at
every level band after the crit rule below.

Crushing blows (Classic: 2% per skill point above 15, an enemy 3 or more levels above you, your defense from gear
not counted): from the per-swing log scan (`inputs/auto/enemy-scan.json`), 3 levels above 23 crushes in 191
swings (12.0%, model 15%), 4 above 39 in 195 (20.0%, model 25%), 6 to 9 above 65 in 137 (Shadra and outdoor
enemies on 12 December at level 48; model 45% to 75% before the table fills). At 3 and 4 levels the count is 62
against 77.5 (z -2.0); the formula is kept until bosses 3 levels above give more swings, which levels 50 to 60
will. One or two levels above, none in 3,832 swings. Swings from creatures at or below your level flagged as
crushes in the 12 November log (Shadowfang Keep, 65 swings, every one flagged) are left out; the cause is not known.

Crits taken: see "Enemy crits below character level 40". From level 41 the formula fits by gap.

Not tested here: Agility per crit and per dodge are measured from the snapshots at the current level
(`fpl_fits`, about 15.8 at 48 against Classic's 20 at 60), so advice at each level uses that level's value; the
logs before 9 December have no dodge chance to measure them by level. The scripts are in the PC's
`inputs\claude-level` (not tracked).

## Enemy crits below character level 40, 14 December 2026

Enemy swings at the character, by the character's level at the time (COMBATANT_INFO) and the enemy's level, from
`inputs/auto/enemy-scan.json` (every log from 7 November to 13 December):

| Character level | Enemy level | Swings | Crits | Share |
| --- | --- | ---: | ---: | ---: |
| 19 to 39 | below 40 | 35,823 | 22 | 0.06% |
| 19 to 39 | 40 and up | 637 | 4 | 0.63% |
| 41 to 48 | below 40 | 8,584 | 216 | 2.52% |
| 41 to 48 | 40 and up | 9,898 | 376 | 3.80% |

On 1 December, at level 41 and before the class tuning of 4 December, enemies below 40 crit 173 of 5,213 swings
(3.3%), so the change came with the character's level, not the tuning. The logs hold no swings at level 40; the
model puts 40 with the levels above. From 9 December, at level 48, enemies below 40 crit 1 of 1,808 swings, which
Classic's formula already gives (5 less 0.04 per defense point above 5 x the enemy's level reaches 0 about 24
levels below).

`forever_prot_weights_model.enemy_crit` gives 26 / 36,460 (0.07%) below character level 40 and Classic's formula
from 40; `pull_sim` and the rate model use it, and `log_sheet_replays` fits defense to crits only from level 40.
Replays of the 1,045 pulls of 7 November to 8 December (200 trials, same rows as above):

| Measure | Before | After |
| --- | ---: | ---: |
| Crits taken (log 421) | +275% (z 30.3) | -5.0% (z -1.1) |
| Melee damage taken | +3.6% (z 9.8, mean absolute 194) | +0.4% (z 1.1, 172) |
| Modeled threat | -0.4% | -0.5% |
| Seal of Fury | -0.2% | -1.2% |
| Light's Fury absorbed | +7.5% | +6.9% |

Melee damage taken by character level after the change: 19: -1.9%; 21 to 24: 0.0%; 25 to 29: -1.4%; 30 to 34:
-1.3%; 37 to 39: +2.4%; 41 to 44: +2.2%; 45 to 47: -1.2%. Advice and gear scores at level 49 do not change.

## Replays of pulls before the addon recorded, 14 December 2026

The addon recorded its first pull on 9 December. The combat logs go back to 7 November and hold about 1,000
dungeon pulls with no addon record and no snapshot. `pipeline/log_sheet_replays.py` builds the character sheet
for those pulls from the log. At each boss start the log writes a COMBATANT_INFO line for the character. After
the GUID and faction it holds Strength, Agility, Stamina, Intellect, Spirit, 16 ratings, armor, the
specialization (1486), the talents as (node, entry, rank), and the equipped items as (item ID, item level,
enchants). On 10 snapshots from 9, 11 and 12 December the five stats and armor equal the snapshot's effective
`UnitStat` and `UnitArmor` exactly. The last advanced field on the character's own events is item level, not
character level (43 at level 48); the level is the talent points plus 9. Every event of the character also gives
health, maximum health, attack power, spell power, armor and mana. Logged attack power is 209 above the game's
in all 13 December exports.

Dodge, parry, block, defense, hit, crit, block value, the weapon range and swing time are not in the log. The
script measures them from the other pulls of the same session at the same level, leaving the replayed pull out:
avoidance as the share of front swings less the model's 0.2 points per level, block over swings with no Holy
Shield or Redoubt up, defense as 5 x level plus the gap whose predicted misses (with the dual wield extra) and
crits come closest to the counted ones, crit and hit from white swings. For the results in this section crits
taken entered the defense fit only from enemies of level 40 and up; the section above replaced that rule. Costs are 0.9 of the logged
cost (Benediction 5/5 in every COMBATANT_INFO). Ability damage comes from `ability_formulas` with the ranks a
character of that level has learned, and the tooltips of the 9 December Zul'Farrak run exported on 14 December
(snapshot 2 of the pinned save, `--restored`); the 9 December export written by the older exporter gives mana at
the end 28% low. Spirit regeneration
is min(0.25 x Spirit, 0.125 x Spirit + 6.25), the fit of the December snapshots' `GetManaRegen`. Camp Benefits'
Mana Well gives 29 mana per 5 s at levels 47 to 49 by its tooltip and 20 to 21 in the 24 November log at levels
36 to 39, so the script takes the session's recurring gain inside the five-second rule instead of the tooltip.

Pulls before the class tuning of 4 December get the values the config patches give for that time: Seal of Fury,
Judgement of Fury and Holy Shield damage 1/0.82 of today's, Righteous Fury threat 0.33 for all schools,
Improved Righteous Fury 3% per rank, Light's Fury share 0.435 (median of 1,039 grants on 1 December). Touch of the
Grave deals 5% of maximum health before 8 December (`Setup.grave_damage`).

Check of the method on 92 pulls that have both an addon snapshot and COMBATANT_INFO (Zul'Farrak 9 December,
Wailing Caverns 9 and 11 December, Blackfathom Deeps 11 and 12 December), 200 trials each, simulated minus logged:

| Measure | Sheet of the day | Sheet from the log |
| --- | ---: | ---: |
| Melee damage taken | -0.3% (mean absolute 57 per pull) | -2.5% (81 per pull) |
| Modeled threat | -1.4% | -0.7% |
| Damage dealt | -1.2% | -0.6% |
| Mana at the end | -0.1% | -2.9% |
| Dodges | +11.5% | -1.4% |
| Misses | -8.2% | -5.5% |
| Crits taken | -16.5% | -11.8% |
| Light's Fury absorbed | -4.6% | -2.5% |

The log sheet is as close as the real sheet on threat, damage and avoidance and about 2 points lower on melee
damage taken and mana.

Result: 19 logs (7 November to 8 December) gave 1,045 pulls at levels 19 to 47. The 20 November log gave none,
since no level of that session had the 6 pulls the leave-one-out measurement needs. Over all 1,045 pulls:

| Measure | Simulated minus logged |
| --- | ---: |
| Melee damage taken | +3.6% (z 9.8) |
| Modeled threat | -0.4% |
| Damage dealt | -0.2% |
| Mana at the end | -4.6% |
| Dodges / parries / blocks | -1.7% / -2.1% / +4.4% |
| Misses | +0.5% |
| Crits taken | 1,580 against 421 (+275%) |
| Seal of Fury / Judgement / Holy Strike / Consecration | -0.2% / +4.1% / +4.3% / 0.0% |
| Light's Fury absorbed | +7.5% |
| Retribution Aura / Reckoning | -6.6% / -15.7% |
| Touch of the Grave / shield spike | +7.3% / -12.3% |

By the attackers' level, the crits come apart: enemies below level 40 crit 215 times in the log and 1,364 times in
the simulation (melee damage +4.9%); enemies of 40 and up crit 206 times against 216 (melee -0.4%). The simulator
gives enemies below 40 the same crit chance as enemies of the character's level less the level term, and that is
too high. "Enemy crits below character level 40" above corrects it.

Melee damage taken and threat by character level: 19: +4.4% / -5.7%; 21 to 24: +3.7% / -3.9%; 25 to 29: +3.8% /
+2.4%; 30 to 34: +3.5% / +1.3%; 35 to 39: +6.8% / +1.5% (mana -8.6%); 41 to 44: +3.3% / -2.2%; 45 to 47: -1.1% /
-2.0%. Without the pre-tuning values threat was +1.9% overall and +12 to +22% at levels 21 to 30, Seal of Fury
-13.5%, Judgement -10.2%, Light's Fury +57.6% and Touch of the Grave -12.0%.

One session is off: Dalaran on 18 November (36 pulls, level 33) takes 26.6% less melee damage in the replay, with
150 logged blocks against 321 simulated. Arcane Manaling melee is 56% low there, which suggests swings that cannot
be blocked; this is not explained yet.

## Enemy kinds and the group healer on the older pulls, 14 December 2026

The enemy kind profiles (`enemy_profiles.kind_profiles`, `enemy-kinds.json`) and the group healer
(`incoming_healing.GROUP_HEALER`) were already fitted on every combat log from 7 November, so the 1,045 pulls
that `log_sheet_replays.py` made replayable add no data to either fit. What they add is a test in the whole
simulator at levels 19 to 47. Replays at a6328cc with a fresh export of the 9 December Zul'Farrak run as the
template, 100 trials per pull; the healer is on where the log shows
party heals.

Lowest health, as a share of maximum (`sim_errors.py`, "Lowest health"). The log reads your health only at
spell damage and heals, so its lowest can miss a dip; the simulation checks after every hit. Rank is the mean
share of trials at or under the log's lowest; with a right model and exact readings it is 0.50 and 80% of the
logged values fall inside the trials' 10th to 90th percentile.

| Pulls | Count | Log | Simulated | Mean absolute difference | Inside 10th-90th | Rank |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Older pulls, no healer | 245 | 80.1% | 80.8% | 3.1% | 78% | 0.47 |
| Older pulls, healer, levels 19 to 29 | 173 | 57.8% | 56.4% | 7.2% | 80% | 0.54 |
| Older pulls, healer, levels 30 to 39 | 225 | 54.2% | 53.1% | 8.4% | 76% | 0.52 |
| Older pulls, healer, levels 40 to 47 | 151 | 61.0% | 57.3% | 7.3% | 77% | 0.61 |
| December exports, no healer | 128 | 94.5% | 95.0% | 1.0% | 79% | 0.53 |
| December exports, healer | 19 | 61.8% | 61.7% | 6.9% | 79% | 0.53 |

The healer model holds across levels. At 40 to 47 the simulated lowest is 3.7 points under the log's (rank 0.61,
about 4 standard errors from 0.50), of which the missed dips explain part: without a healer the same readings
sit 1.3 points over the simulation's at those levels. The held-out December check of the healer gave 1.1 points.
That is not enough to fit a separate healer for the higher levels, so `GROUP_HEALER` stays.

Enemy kinds. The replays take each enemy's recorded swings, hit sizes and swing times, so of the kind profile only
the dual wield call enters, and that comes from the sessions other than the one replayed. Of the 2,649 cells the
report tests, the enemy rows with |z| of 3 or more are:

- Dalaran 18 November, arcane enemies (Arcane Manaling, Mana Fiend, Arcane Echo, Seeking Remnant): melee taken
  45% to 66% under the log, the session already listed above as unexplained.
- Dual wielders with few swings elsewhere (Edwin VanCleef 29 misses logged against 6.8, Houndmaster Loksey,
  Interrogator Vishas, Overlord Mugg): when the replayed session is left out, the other sessions do not reach
  `LIKELIHOOD_RATIO`, so the replay treats them as one weapon. Advice uses every session and calls them dual
  wielding.
- Casters (Scarlet Wizard, Scarlet Sorcerer, Twilight Elementalist, Scarlet Abbot): 1 to 3 melee crits each where
  the simulation gives almost none, which the crit rule below level 40 expects to be rare.
- About 20 single cells at |z| 3 to 5 on blocks, parries or melee taken of one kind, in no common direction.

No refit: neither model has a bias the older pulls show beyond what they already measured.

The template export matters for mana but not for these measures: with `inputs\fpl_inputs_zulfarrak_2026-12-09.json`
(written by the old exporter) mana at the end comes out -28.2%, with a fresh export of the same run -4.4%, and the
lowest health and enemy tables are the same with either. The tables above use the fresh export.

## Swings from behind, per pull, 14 December 2026

The parser places each enemy swing in front of you or behind you from the advanced log positions. In the 13
replay exports (207 pulls, 5,000 swings) 26 swings had no position; in the dungeon history (1,146 pulls) 90 of
50,814. The replay and the history pulls already take each recorded swing's own side, so a fallback share
only applies to those swings and to swings the simulation adds past the recorded ones. Before this change that
share was the export's FIGHT BEHIND in replays and in history pulls on packs (the newest export's average over
its pulls), and 8% on one attacker.

Share from behind by enemies in the pull (placed swings): 1 enemy 4.9% of 1,916, 2 to 4 10.1% of 14,384, 5 or more
13.6% of 34,424. By the rotation bands, which count enemies alive on average: 1 attacker 11.5% of 767, 2-4 10.3%
of 11,334, 5+ 14.3% of 29,013, single boss 8.5% of 9,610. A pull's early swings say little about its later ones.
Predicting each pull's second half of swings from its first half, shrunk toward the band's share as if the band
counted k swings:

| k | 40 | 160 | 250 | 400 | 640 | band share alone |
|---|---:|---:|---:|---:|---:|---:|
| Log-likelihood, 25,621 swings | -7,279.9 | -7,117.8 | -7,109.4 | -7,111.2 | -7,117.6 | -7,143.7 |

The share of the same run as the prior instead of the band's gains 7 more (-7,102.1), so it is left out.
`pull_rules.BEHIND_PRIOR_SWINGS` is 250.

Effect. Replay of the 13 exports, 100 runs per pull, before and after: melee damage taken -2.05% both, dodges
+4.44% → +4.48%, blocks +3.59% → +3.60%, threat +0.12% both. History pulls at level 49 (snapshot #176 sheet, 4 runs
per pull) with the installed orders: the simulation swings fewer times than the log (5.0 against 6.3 recorded per
pull on 1 attacker, 28.2 against 30.2 on 2-4, 72.9 against 76.5 on 5+), so the fallback rarely applies. Melee
damage taken moved by -0.07% on 2-4 and +0.04% on 5+, threat by under 0.01%, nothing on 1 attacker. Swings from behind are no
source of the remaining avoidance and crit errors.

## Seal of Fury on killing swings, 14 December 2026

The replays of "Crit against lower-level enemies" below put simulated Seal of Fury damage 3.9% over the log. Per
pull, against the log (snapshot #176, 30 runs per pull), the size of a seal hit agrees and the count does not:

| Session | Seal hits, log | Seal hits, simulated | Mean non-crit hit, log | Simulated | Seal-up swings, log | Simulated |
|---|---:|---:|---:|---:|---:|---:|
| Wailing Caverns, 11 December | 433 | 466.5 | 35.60 | 35.43 | 458 | 466.5 |
| Wailing Caverns, 9 December | 363 | 373.4 | 35.77 | 35.50 | 388 | 373.4 |
| Blackfathom Deeps, 12 December | 258 | 267.3 | 31.64 | 31.46 | 263 | 267.8 |

No seal hit was resisted or missed. In the simulator every swing with the seal up brings a hit; in the log 55
seal-up swings did not. Over six logs of 8 to 12 December, landed white swings with the seal up brought a seal
hit on the same target within 0.15 s 99.3% of the time (1,434 of 1,444 hits, 362 of 363 crits, 74 of 74
glancing), and a swing that killed its target (overkill field 0 or more) brought none: 0 of 53. In those three
sessions 64 of 157 deaths of enemies you hit came from your white swing.

A replayed enemy leaves at its recorded death, so the simulator never saw the killing swing and gave it a seal
hit: 60 simulated seal hits came from swings landing within 0.5 s of an enemy's recorded death. The replay now
marks an enemy whose log death came from your white swing (`Mob.killed_by_swing`), and the last simulated swing
on it within a swing time of its death brings no seal hit. An enemy whose health the simulator tracks already died
on the killing hit before the seal could proc.

`pull_sim_report.py --validate`, 100 runs per pull, before and after:

| Session | Pulls | Seal of Fury bias | Modeled threat bias | Damage dealt bias |
|---|---:|---|---|---|
| Wailing Caverns, 11 December 14:45 | 33 | +5.1% → +0.4% | +1.6% → +0.9% | +1.7% → +1.1% |
| Wailing Caverns, 9 December 20:31 | 25 | +2.9% → -2.2% | -1.8% → -2.6% | -2.6% → -3.2% |
| Blackfathom Deeps, 12 December 15:23 | 14 | +2.9% → +1.9% | -0.5% → -0.7% | -0.5% → -0.6% |
| All three | 72 | +3.9% → -0.2% | 0.0% → -0.6% | -0.3% → -0.8% |

The 9 December session simulates 5.2% fewer white swing damage than the log, and its seal follows the swings.

## Replays with the sheet of their day, 14 December 2026

A replay needs an export, and an export needed a whole snapshot. The addon keeps the newest 20 snapshots whole
and slims the rest, so on 14 December snapshots #1 to #156 of the live save were slimmed. The replays checked so
far used exports made with snapshot #152 (level 49, 13 December) for pulls fought at level 48. Once #152 was
slimmed those exports stopped loading as well: of the 124 pulls they held, only the 17 of the pinned
Zul'Farrak export could still be replayed. Five runs that the addon recorded were never exported at all (The
Hinterlands 12 December 22:22, Badlands, Dustwallow Marsh, Western Plaguelands, Durotar).

A slimmed snapshot keeps its stats, ranked talents, auras and equipped item strings. The addon's text archive
(`DB.texts`, 157 item, 72 aura, 106 talent and spell texts in the 14 December save, not pruned) keeps every version
of every text with the first and last snapshot it was seen in. `fpl_sv.fill_for_replay` gives the snapshot back
what the export reads: item tooltips by item string (where two versions cover the snapshot they differ only by
set lines the client had not loaded, such as "Set:" against "Set: +100 Armor.", so the longer one is taken), aura
texts by spell ID, talent texts by entry and rank, spell tooltips by the version first seen at a snapshot of the
same level, spell power and talents, and spell costs and cooldowns from a whole snapshot's record of the same
spell ID. A spell tooltip with no such version is taken from another spell power, marked, kept out of the tooltip
coefficient fit, and its base damage is computed at the spell power it was read at.

Check of the fill: whole snapshot #160, slimmed in the script the way `Snap.slimOld` does it and filled, exported
the 11 December Blackfathom Deeps pulls with the same values as the whole snapshot in every field but the item
link text and the bag list (2,997 fields). For #166 the tooltip coefficient fits differ, since none of its spell
tooltips has a unique version at its spell power; the character, talents and items are the same.

`pipeline/replay_exports.py` exported 13 runs from the live and the pinned save, each with the newest snapshot
at or before its first pull: 207 pulls, 200 trials each, `sim_errors.py` rows.

| Measure | 124 pulls, sheet #176 | Same 124, sheet of the day | 83 new pulls, sheet of the day |
| --- | ---: | ---: | ---: |
| Melee damage taken | -0.8% (z -0.5) | -0.5% (z -0.3) | -4.1% (z -1.5) |
| Dodges | +11.6% (z +1.8) | +10.0% (z +1.5) | -1.3% (z -0.1) |
| Parries | +9.7% (z +1.6) | +8.0% (z +1.4) | +5.4% (z +0.6) |
| Crits taken | -21.5% (z -2.3) | -19.0% (z -2.0) | -9.0% (z -0.8) |
| Damage dealt | -1.1% (z -1.9) | -1.2% (z -2.1) | +0.3% (z +0.4) |
| Modeled threat | -1.3% (z -2.2) | -1.3% (z -2.4) | +0.1% (z +0.1) |
| Mana at the end | +0.5% (z +0.6) | +0.5% (z +0.6) | -0.8% (z -0.8) |

The sheet of the day changes little against the 13 December sheet: avoidance and crits taken move slightly toward
the log, the rest stays within 0.5 points. The 83 pulls the simulator had not been checked against before
(Hinterlands 55, Badlands 15, Dustwallow Marsh 7, Durotar 5, Western Plaguelands 1) agree as well as the old set.
One group does not: the 5 Durotar pulls (enemies 30 or more levels below) take 92% less melee damage in the
replay than in the log (z -10.7), a few hits on a small sample that the 6+ levels below band (-7.7%, z -1.7)
mostly absorbs. The full report is `sim_errors.py --rows` over the 13 row files.

Not recovered: pulls before 9 December (about 1,000 dungeon pulls in the logs from 7 November on) have no addon
record and no snapshot, and outdoor pulls where the log's pull covers under 25% of the addon's (Stranglethorn
Vale 8 of 10 on 13 December, Western Plaguelands 12 of 13) stay unmatched.
## Crit against lower-level enemies, 14 December 2026

`pipeline/level_crit.py` over the 34 native logs of 7 November to 14 December. The enemy's level is the advanced
block's; yours is the snapshots' (from 9 December) or your COMBATANT_INFO talent points + 9. The sheet is the
snapshot taken up to 6 hours before the attack, with its crit buffs taken off and the buffs on you at the attack
put back (Rallying Cry +10, Blessing of Kings +0.3 by Agility). Crits a block or absorb took whole count.

| Attack | Attacks with a sheet | Crits | Sheet alone | Sheet + 0.04 per skill point | Fit against the sheet, per point |
|---|---:|---:|---:|---:|---:|
| White swing | 3,230 | 592 | 493.0 | 581.3 | 0.051 ± 0.007 |
| Holy Strike (Holy sheet) | 409 | 77 | 64.6 | 76.3 | 0.056 ± 0.020 |
| Seal of Fury (Holy sheet) | 2,400 | 460 | 376.4 | 444.9 | 0.055 ± 0.009 |
| Consecration (Holy sheet) | 5,604 | 846 | 790.6 | 896.7 | 0.026 ± 0.007 |
| Hammer of Wrath (Holy sheet) | 55 | 9 | 9.3 | 11.3 | 0.00 ± 0.05 |

White swings by gap (your level minus the enemy's), all logs and the part with a sheet:

| Gap | Attacks | Crit % | With a sheet | Crits | Sheet | Sheet + rule |
|---|---:|---:|---:|---:|---:|---:|
| enemy higher | 2,199 | 10.1 ± 0.6 | 218 | 22 | 28.0 | 27.1 |
| 0 | 2,132 | 11.8 ± 0.7 | 167 | 22 | 18.7 | 18.7 |
| 1–2 | 4,229 | 12.2 ± 0.5 | 616 | 59 | 68.2 | 70.2 |
| 3–5 | 6,485 | 12.9 ± 0.4 | 425 | 55 | 49.9 | 52.7 |
| 6–10 | 4,290 | 13.9 ± 0.5 | 230 | 43 | 42.0 | 45.3 |
| 11–20 | 1,519 | 15.4 ± 0.9 | 74 | 14 | 8.3 | 9.9 |
| 21+ | 1,544 | 24.9 ± 1.1 | 1,500 | 377 | 278.0 | 357.5 |

The 21+ rows hold three sessions at level 48 against Wailing Caverns and Blackfathom Deeps (gap 23 to 27). The one
without Rallying Cry, 12 December 15:22, gives 55 crits in 351 swings against 38.5 from the sheet and 54.9 with
the rule, so the excess is not the buff. Within each log (no sheet needed, the 22,398 swings with your level
known), the slope is 0.074 ± 0.026 per point on enemies at or below your level and 0.107 ± 0.020 with higher enemies
included; enemies above you take more crit off than the rule's 0.04 per point (22 crits where it gives 27.1).

Rule kept: Classic's 0.04% per point of skill difference (`pull_rules.LEVEL_CRIT_PER_POINT`), 5 points a level.
`pull_sim` already added it to white swings; it now adds it to Holy Strike and Seal of Fury hits too, which
had the sheet's Holy crit alone. Melee and Holy sheet crit differ by under 0.2 points on these snapshots, so the
data do not tell which one Holy Strike and the seal roll on; `pull_sim` keeps the Holy one. Consecration is left
on the sheet: the fit against the sheet is between 0 and 0.04, and within each log it is 0.006 ± 0.010 over 81,045
ticks. Judgement keeps its own term (`JUDGE_CRIT`). The rate model in `forever_prot_weights_model.py` has one hit
table per export and no enemy level, so it is unchanged.

Replay with `pull_sim_report.py --validate` (snapshot #176, 100 runs per pull), before and after:

| Session | Pulls | Modeled threat bias | Damage dealt bias | Seal of Fury bias | Holy Strike bias |
|---|---:|---|---|---|---|
| Wailing Caverns, 9 December 20:31 | 25 | -3.1% → -1.8% | -3.5% → -2.6% | -2.0% → +2.9% | +3.0% → +7.8% |
| Wailing Caverns, 11 December 14:45 | 33 | +0.4% → +1.6% | +0.8% → +1.7% | +0.3% → +5.1% | -6.5% → -1.9% |
| Blackfathom Deeps, 12 December 15:23 | 14 | -1.4% → -0.5% | -1.2% → -0.5% | -1.3% → +2.9% | -11.6% → -7.3% |
| All three | 72 | -1.1% → 0.0% | -1.5% → -0.3% | -0.9% → +3.9% | -3.8% → +0.9% |

The seal's damage is now 3.9% over the log while its crit count is near the rule's (306 crits at gap 21+ against
284): the remaining seal excess comes from the number or size of seal hits, which this change does not touch.
Typical error per pull is unchanged within 0.5 points.

Hammer of Wrath's crit is twice the damage (8 of 68 casts, all at 2.0, section "Touch of the Grave and Hammer of
Wrath" below). `rotation_calibration.py`'s execute multiplier used 1.5 and now uses 2.

## Projected dungeons, 14 December 2026

`pipeline/upcoming_dungeons.py` builds pulls for the dungeons of levels 46 to 60 that the history has no pulls
from: Maraudon, Sunken Temple, Blackrock Depths, Blackmaw Hold, Blackrock Spire, Dire Maul, Stratholme and
Scholomance. Creatures come from Wowhead's WoW Forever zone pages, read on 14 December 2026
(`config/dungeon_npcs.txt`, 390 elite creatures of level 40 to 63 in 10 zones, and 57 ordinary creatures with 1,000
health or more in 7 of them). Alcaz Prison and The Shaper's
Terrace list no creatures there, so they have no projection. The 164 pulls from the 5 to 13 December sessions
(Uldaman, Krol'dok Stronghold, Zul'Farrak; median enemy 41 to 45) are the templates.

Health: for the 29 creatures that have both a recorded health (`enemy-kinds.json`) and a Wowhead health, recorded
over Wowhead has median 1.30. Casters differ most: Sandfury Witch Doctor 6,951 against 4,434 (1.57), Stonevault
Brawler 6,951 against 5,346 (1.30). Forever appears to give an elite of a level one health whatever its class.
The level curve fit on all kinds with health gives dungeon elites about two thirds of their recorded health, because
outdoor enemies are in the fit, so a creature with neither value takes the replaced enemy's health grown by the
curve's slope (1.9% per level).

Held out by dungeon, with the dungeon's own creatures removed from the kind profiles and the ratio refit without
them (Uldaman: ratio 1.43 on 8 creatures; Zul'Farrak: 1.30 on 21):

| Held out | Creatures with recorded health | Median error | Mean absolute error |
|---|---:|---:|---:|
| Uldaman | 21 | +10.2% | 11.3% |
| Zul'Farrak | 8 | -8.4% | 10.6% |

Projected against recorded pulls of the held-out dungeon, by attacker band (mean pull length, median swing before
armor of each pull, mean health per enemy):

| Held out | Band | Recorded pulls | Length | Swing | Health | Projected pulls | Length | Swing | Health |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Uldaman | 2-4 | 15 | 38.6 s | 236 | 5,351 | 44 | 32.0 s | 272 | 7,280 |
| Uldaman | 5+ | 24 | 42.7 s | 154 | 3,577 | 53 | 55.0 s | 258 | 7,060 |
| Zul'Farrak | 2-4 | 5 | 38.4 s | 259 | 5,859 | 54 | 33.2 s | 277 | 6,224 |
| Zul'Farrak | 5+ | 9 | 58.0 s | 246 | 4,795 | 68 | 50.2 s | 246 | 6,319 |

The table above is the projection with elites only. Pull lengths come from the templates and fall within 25% of
the held-out dungeon's. Uldaman's 5+ pulls were mostly ordinary Earthen and Shadowforge adds (3,577 health on
average, 79 of the 110 enemies with a known class ordinary). The 1.7 times larger median swing there came from the
templates' mix of enemies more than from the elite catalog: Krol'dok Stronghold's template enemies are 0.12 ordinary
and Zul'Farrak's 0.32, against Uldaman's 0.50, and each template enemy kept its own hit.

Ordinary creatures. Ordinary kinds hit for 0.88 of the level curve (median of the 3 ordinary kinds with 10 or more
landed hits) against 1.37 for elites (13 kinds), so an ordinary enemy hits 0.64 times as hard as an elite of its
level (`ORDINARY_HIT`). Recorded ordinary kinds of level 42 to 45 have 2,676 to 2,882 health against 6,951 for
elites (`ORDINARY_HP` 0.40). An enemy the catalog does not list counts as ordinary under 0.6 of an elite's health at
its level (`NORMAL_SHARE`; recorded ordinary kinds have 0.23 to 0.41, elites 0.89 or more). In the logs a dungeon's
share of ordinary enemies is larger than its share of ordinary listed kinds: Zul'Farrak 0.32 against 0.25,
Uldaman 0.50 against 0.375. `KIND_TO_PULL` 1.3 is that ratio from two dungeons. Ordinary adds gather in large
packs: Uldaman 0.61 of the enemies in 5+ pulls against 0.16 in 2-4, Zul'Farrak 0.36 against 0.21.

Each projection now keeps a template enemy's class, ordinary or elite, and then converts enemies between the
classes until the dungeon's ordinary share is its listed share times 1.3. The conversion multiplies each band's
odds of an ordinary enemy by one factor, which keeps large packs richer in adds. A converted enemy's template hit
and health are multiplied by 0.64 and 0.40 or divided by them. Held out as above (pack hit is the mean over pulls
of the sum of the enemies' swings before armor):

| Held out | Band | Recorded: pack hit, swing, health, ordinary | Elites only | With ordinary creatures |
|---|---|---|---|---|
| Uldaman | 2-4 | 688, 236, 5,351, 0.16 | 798, 272, 7,280, 0 | 734, 257, 5,866, 0.27 |
| Uldaman | 5+ | 1,130, 154, 3,577, 0.61 | 1,462, 258, 7,060, 0 | 1,242, 209, 4,724, 0.52 |
| Zul'Farrak | 2-4 | 764, 259, 5,859, 0.21 | 844, 277, 6,224, 0 | 815, 267, 5,804, 0.14 |
| Zul'Farrak | 5+ | 1,364, 246, 4,795, 0.36 | 1,496, 246, 6,319, 0 | 1,426, 233, 4,756, 0.40 |

Pack hit on Uldaman's 5+ pulls falls from 1.29 to 1.10 times the recorded value and health per enemy from 1.97 to
1.32 times; the other rows end within 7% on pack hit and 10% on health. The median swing stays high on Uldaman's 5+
pulls because the projected share of ordinary enemies, 0.52, is below the recorded 0.61, and the median of a pack
then still falls on an elite.

Where the catalog lists no ordinary creature for a dungeon (Dire Maul, Scholomance, Blackmaw Hold), an ordinary
template enemy keeps its name, hit and health, moved to the dungeon's level, and no enemy is converted. Maraudon
lists 2 ordinary creatures against 27 elite, so its projection turns many template adds into elites.

Each enemy's recorded hits by you stay; the rest of the group's hits are multiplied so the larger health still runs
out at the logged kill (`party_factor`). An enemy the log shows only you hitting keeps its recorded health. Of the
130 template pulls with every death recorded, 114 replay their kills exactly; the projections keep 113 or 114 per
dungeon. With every hit scaled with health instead, yours included, 7 of 650 projected pack pulls at level 49 could
not be finished in the simulator's 300 s limit; with the rule above, none.

Effect at level 49 (snapshot 174, Stranglethorn pooled export), Maraudon and Sunken Temple in range at 0.22 and 0.17
per pull against 0.78 for the recorded December pulls, with elites only:

| Band | Swing before armor, recorded only | With projections | Order, recorded only | With projections |
|---|---:|---:|---|---|
| 1 attacker | 147 | 235 | Holy Shield > Holy Strike > Seal of Fury | unchanged |
| 2-4 attackers | 244 | 262 | Holy Shield > Seal of Fury > Consecration > Holy Strike | same, Holy Shield's mana kept before Consecration |
| 5+ attackers | 155 | 244 | Seal of Fury > Holy Shield > Holy Strike > Consecration, reserve | Holy Shield > Seal of Fury > Holy Strike > Consecration, reserve |
| Single boss | 216 | 298 | Crusader opener, Holy Shield > Holy Strike | adds Consecration last, with the reserve |

Both Judgements open every order. Hammer of Wrath stays out of both pack orders in both runs. In the gear plan,
shields lose 9 to 14 Stamina equivalents (Intricately Runed Shield 35 to 21, Fatebound Buckler 26 to 17), since a
fixed block amount takes a smaller share of larger hits, and hit and attack power items gain up to 4. At level 55
the projected enemy is level 54 with a 391 swing on 2-4 attackers, against level 52 and 244 from recorded pulls
moved up by level only.

With ordinary creatures the level 49 band swings are 235 on 1 attacker, 261 on 2-4, 244 on 5+ and 288 on a single
boss, and all four orders stay as in the table.

## Touch of the Grave's heal by enemy level, 14 December 2026

The heal is 5% of maximum health outdoors. In a dungeon it is 5% x (B / L) ** 1.72, L the drained enemy's
level and B the dungeon's lowest enemy level, never more than 5%. Heals since 8 December that were not killing
blows, mean of heal / 5% of maximum health by level:

| Log | B | Level: logged share (heals) |
|---|---|---|
| Wailing Caverns, 9 Dec | 17 | 17: 0.996 (1), 19: 0.825 (2), 20: 0.749 (9), 21: 0.697 (21) |
| Wailing Caverns and Blackfathom Deeps, 11 Dec | 17, 22 | 17: 0.998, 18: 0.909, 19: 0.825, 20: 0.749, 21: 0.697, 23: 0.927, 25: 0.802, 26: 0.748 |
| Blackfathom Deeps, 12 Dec | 22 | 22: 1.001, 23: 0.925, 24: 0.862, 25: 0.803, 26: 0.750 |
| Zul'Farrak, 13 Dec | 42 | 42: 0.996, 45: 0.889 |
| Outdoors, 12 and 13 Dec (5 logs) | none | 0.997 to 1.002 at levels 37 to 55 (164 heals) |

The exponent from each level's mean is 1.67 to 1.78. With 1.72 the formula gives 20,336 health on the 113
dungeon heals against 20,312 logged (0.7 per heal mean absolute error), and 35,596 on 133 outdoor heals against
35,560. The 8 December log (Twilight and Krol'dok enemies, 124 heals) is left out: its zones are mixed and its
shares (0.84 to 1.09) don't follow one base. Why the game scales the heal this way is not known.

The simulator uses each dungeon's lowest enemy level from the dungeon history (`rotation_cumulative.zone_bases`)
and counts the heal in the health it tracks, so it enters lowest health, the first survival measure. The rate
model counts `GRAVE_HEAL_EFF` = 0.026 of maximum health per drain (0.05 x 0.88 average share x 0.60 not
overhealing, from 395 heals), at one drain per 15 s plus the wait for a 20% roll on landed attacks: about 6.2
health per second on the model's default sheet.

## Critical strike under Rallying Cry, 14 December 2026

Rallying Cry (spell 22888) adds ten critical strike points by its Forever
tooltip. The exported sheet is read out of combat, so pulls fought under
the buff had replayed with the unbuffed crit chance. In the seven unpooled
snapshot 174 exports, 65 of 107 pulls had the buff both in the snapshot
taken before the pull (melee crit 20.8% to 21.0%) and in every matched
addon record of the pull's opening buffs. The other 42 pulls had neither,
with melee crit 8.1% to 11.5%. No pull had one reading without the other.
`pull_sim_report.py` now replays the snapshot's melee and Holy crit only
when both readings show the buff and the snapshot is from the same session.

With that replay, 200 trials per pull over the same 107 pulls changed the
total errors as follows: damage dealt from -5.7% to -1.7%, modeled threat
from -5.3% to -1.7%, melee damage taken from -2.5% to -2.8%, and ending
mana stayed at +0.9%. The threat comparison still applies multipliers to
logged damage and does not establish actual threat in game.

## Mana on death and Lay on Hands, 14 December 2026

In Stranglethorn Vale pull 60, at 3.027 seconds, the player had zero
mana on the Lay on Hands heal, 250 on its energize and 250 on its cast
success. The rank 2 tooltip (2800) says it drains the caster and restores
250 to the recipient without interrupting regeneration. Replaying the
drain first reproduces the immediate balance on this self-heal. The
model uses only recorded grants to the player. On the same pull,
Knockdown showed 427 mana at 21.823 seconds. Four milliseconds later
the player had zero health and zero mana. Treating the latter as an
ordinary payment had produced a 261 mana error. The comparison excludes
the death reading. It does not substitute the earlier reading.

Across the seven unpooled snapshot 174 exports, 83 of 107 pulls had
direct ending mana comparisons after this exclusion. The simulator
predicted 0.9% more ending mana in total on 200 trials per pull.
`sim_errors.py` found four individual differences with no variation
across trials, one each in Holy Shield, Retribution Aura, white swing
count and ending mana. Two pulls were against higher-level enemies,
15 against enemies zero to two levels below, ten against enemies three
to five levels below and 80 against enemies at least six levels below.
The model underestimated total damage dealt by 5.7% and modeled threat
by 5.3%. The threat comparison applies multipliers to logged damage.
It does not establish actual threat in game.

## Repeated gear checks, 14 December 2026

I warmed the score table with one equipment event and two seconds of
idle time, then ran five five-second mock pulls two seconds apart with
unchanged gear and talents. Across the five pulls, handler allocations
fell from 1,433 to 928 KB. The gear timer allocated 505 KB before and
less than 1 KB after. The number of Lua lines executed in ItemScores
fell from 6,645 to 1,430. A separate instrumented run including the
initial check saw 357 talent node reads before and 102 after. The 145
equipment link reads were unchanged.

The full `tests/measure_scenarios.py --top 10` run gave 387,647 addon
lines and 2,113 KB for one 60-second three-enemy pull, which includes
an instance change and a required talent scan. After ten simulated
minutes the retained increase was 196 KB, including saved pull records.
Mock allocations include Lua implementations of client calls. The
measurements do not establish live frame time or memory use.

## Full absorbs and effects after enemy death, 14 December 2026

In the [107-pull replay](#separating-enemy-attack-outcomes-from-mitigation-14-december-2026)
all 254 uncertain swings across 60 pulls were full absorbs without a
matched block response. These swings had connected. In the diagnostic
replay each uniform roll now covers only the range left after misses,
dodges and parries. A block can still precede an absorb. The model does
not condition the remaining outcomes on the absorb amount.

With the [recorded Iron Creed ranks](#iron-creed-by-saved-rank-14-december-2026)
and the same 200 trials per pull, diagnostic melee damage rose from
38,071 to 38,264 against 38,732 logged. Mean absolute error fell from 13.45
to 13.00 HP per pull. Mean effective self-healing error rose from 38.22
to 38.50 HP on two pulls. Mean error in average Ogre Dominance stacks
fell from 0.087 to 0.019. The normal roll still gave 52.03 HP melee error.

Two Blackfathom Deeps pulls continued after the last modeled enemy left.
Leech Poison ticked twice in the last 5.356 seconds of pull 49 on 11
December and once in the last 0.845 seconds of pull 7 on 12 December.
Playing until the recorded end brought diagnostic stack-seconds from
150.112 to 192.960 against 192.915 logged and from 1,220.854 to 1,237.754
against 1,237.604. Across all 107 pulls the mean absolute error in
average stacks fell to 0.007. With recorded refunds, ending mana moved
from 475 to 503 against 518 and from 577 to 595 against 575. Minimum
health on pull 49 moved from 99.17% to 98.47% against 99.21%. Absorb
timing and the age of the final readings still matter. Projected fights
continue to end when the last enemy dies.

## Iron Creed by saved rank, 14 December 2026

Snapshot 127 at 23:38:28 on 12 December first shows rank 2. Snapshot 174
gives 20% more Holy Strike threat and 4% less damage for six seconds with
Righteous Fury. After the first rank 2 snapshot, native logs recorded 76
applications and 76 removals of aura 1311033. I grouped normal unblocked,
unabsorbed landed swings by native file, enemy NPC ID and defender armor.
For each group I compared mean damage divided by base damage while the
aura was present with the same ratio while absent.

Eleven groups had at least two swings in each state (112 with the aura,
269 without). The unweighted mean reduction was 4.11%. Requiring eight
per state left six groups with 97 and 244 swings and a mean of 4.01%.
The sample cuts are judgements. Other modifiers and enemy levels can
still differ. Neither sample measures rank 3 or the threat multiplier.

The [107-pull replay](#separating-enemy-attack-outcomes-from-mitigation-14-december-2026)
used rank 1 on 77 pulls and rank 2 on 30, from the latest complete snapshot
in the preceding six hours. With 200 trials from seed zero, total melee
damage moved from 37,703 to 37,764 against 38,732 recorded. Mean absolute
error went from 52.24 to 52.03 HP and from 13.50 to 13.45 HP with known
swing outcomes fixed. On 71 comparable pulls the minimum health error
rose from 1.002 to 1.003 percentage points. Both the simulated and the
log-derived threat use the historical multiplier. Live advice and gear
scores continue to use the selected character.

## Exorcism, 14 December 2026

In 33 native logs the character completed 54 casts of rank 1, ten of rank 2
and 25 of rank 3. There were 87 damage events. The two critical hits did
357 and 351 damage against bases of 238 and 234. Rank 4 had a failed cast
and no success. At level 49 the rank 4 tooltip (10312) showed 294 to 329
Holy damage at 19 Holy power (six full snapshots), 314 to 349 at 67 (five)
and 349 to 384 at 147 (nine). The instant spell coefficient 1.5 / 3.5
predicts each endpoint within one point when starting at 67. Snapshot 174
shows 212 mana, a 1.5 s global cooldown and a 15 s cooldown.

`exorcism_comparison.py` used 40 paired trials from seed 400,000 for
each complete dungeon pull with reproducible enemy death times. It assumes
every focus is eligible and in range, uses Judgement's miss rate and normal
Holy threat, and holds the other players' damage events fixed. The healer is
simulated. Each row shows the level-weighted means with the usual order
and with Exorcism last. The PC report also tests inserting it before the
first Holy Strike or Consecration. On large packs both Exorcism and
Consecration leave mana for Holy Shield.

| Attackers | Pulls | Sessions | Weight | Exorcism | Damage taken | Lowest HP | Seconds | Threat/s | Damage/s | Ending mana |
|---|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|
| 1 | 81 | 12 | 5.80 | Skip | 108.4 | 97.83% | 12.17 | 356.7 | 123.6 | 1,158.2 |
| 1 | 81 | 12 | 5.80 | Last | 103.5 | 97.92% | 10.82 | 489.1 | 163.3 | 931.9 |
| 2 to 4 | 260 | 15 | 56.80 | Skip | 1,407.8 | 80.25% | 30.76 | 498.9 | 163.4 | 255.8 |
| 2 to 4 | 260 | 15 | 56.80 | Last | 1,417.9 | 80.22% | 30.62 | 527.7 | 172.1 | 142.0 |
| 5 or more | 196 | 14 | 56.01 | Skip | 3,409.6 | 64.56% | 52.86 | 516.7 | 169.3 | 134.9 |
| 5 or more | 196 | 14 | 56.01 | Last | 3,432.8 | 64.45% | 53.20 | 513.7 | 168.5 | 85.7 |

The single-target threat gain needs an independent check on actual rank 4
casts against eligible targets. The differences in damage taken are inside
the eight percent replay margin. No live order changes.

## Creature type coverage, 14 December 2026

Of 599 target records in the saved threat traces through snapshot 174, 410 supplied
a creature GUID, three hid the GUID, 184 had no target and two showed a player or pet.
This checks only the join key. The Lua mock can record different types for individual
instances of the same NPC while threat sampling is off. The Forever client still needs
to confirm whether the type is readable in combat. The export accepts only unambiguous
types for attacker GUIDs in the matched native pull. A name or NPC ID alone cannot
establish eligibility for Exorcism or an enchant.

## Hammer of Justice, 14 December 2026

Across 33 native logs the character completed 225 casts of Hammer of Justice (28 of
spell 853, 129 of 5588 and 68 of 5589). I paired each cast with the application and
removal of the player's debuff on that target within 16 seconds. The identically named
self-buff is a separate event. Of 211 matched windows, 137 ended within 100 ms of the
expected 3, 4 or 5 seconds, 45 ended within 100 ms of death and 29 ended at other
times. Among the 66 current-rank windows, 38 met the full duration check and 18 ended
at death. A miss and an immunity accounted for the other two casts at that rank.

No target swung strictly between application and removal. The player made 270 white
attacks during those windows, seven misses and no dodges or parries. Outside the windows,
within 13 seconds before and 16 seconds after the cast, 28 of 946 white attacks were
dodged and 23 were parried. Three enemy spell successes occurred during the stuns.
The simulator leaves spell damage unchanged. It assumes the same avoidance rule for
Holy Strike as for white swings.

On the 143 targets that swung again within the observation window, the median delay
from removal to the next swing was 126 ms. Of these, 96 swung within 250 ms. For 31
windows with two swings on each side and intervals within 150 ms of each other (0.9
to 4 seconds before the stun, last swing within one interval plus 150 ms), the mean
absolute error for an immediate attack was 488 ms. Resuming the remaining swing timer
gave 881 ms and restarting it gave 1,586 ms. These sample cuts are judgements to reduce
movement and target changes. The model releases an overdue attack immediately and
leaves a later deadline alone. A replay already has the recorded swing times.

Snapshot 174 shows a five-second stun, 68 mana, a 1.5-second global cooldown and
ten-yard range. I ran `stun_comparison.py` with 200 paired trials on each of 24
level-weighted fight samples per band, starting at seed 400,000. The samples
use the average number of enemies alive, held constant over the pull. Each cell
below is mean melee damage taken. The first two timed columns assume a full stun.
The last two assume a miss or immunity.

| Attackers | Pulls | Weight | Skip | First | After Holy Shield | Failed first | Failed after shield |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | 138 | 13.04 | 185.6 | 118.2 | 132.3 | 194.0 | 187.3 |
| 2–4 | 377 | 77.71 | 1,705.1 | 1,627.8 | 1,626.9 | 1,715.7 | 1,706.2 |
| 5+ | 328 | 91.29 | 2,913.0 | 2,875.3 | 2,878.3 | 2,925.4 | 2,921.1 |

Waiting for Holy Shield allowed a cast in 91.6%, 99.7% and 100% of trials respectively.
Against one attacker, a successful opening stun reduced modeled threat per second from
362.3 to 322.4 and ending mana from 1,241 to 1,132. This omits any innate stun threat,
interrupt value, changing enemy lifetimes and the opportunity cost of having the cooldown
unavailable later. The timing differences on packs are below replay error. The comparison
does not set live priorities.

## Rotation panel work, 14 December 2026

I ran `tests/measure_scenarios.py --top 10` with 0.5.74 and 0.5.75. Over the
60-second three-enemy pull, the addon's executed Lua lines fell from 407,386
to 387,658 and handler allocations from 2,201.8 to 2,113.4 KB. Idle in town
for 60 seconds took 77,157 and 73,857 lines and allocated 287.1 and 242.1 KB
respectively. Wrapping the mock APIs separately counted 1,421 and 1,185 combat
cooldown queries and 180 and 60 idle queries. Both runs queried spell costs
1,452 times in combat and made 243 panel refreshes. The ten-minute session
retained 195.4 and 195.7 KB after collection, including the mock and saved
observations. Neither run reported a mock error. This does not measure frame
time, API costs or memory retention in the Forever client.

## Large pack priority, 14 December 2026

Snapshot 174 at level 49 used 968 level-weighted pulls from 33 logs. Of these, 328
had at least five attackers (weight 91.29). All 68 cumulative orders used the same
24 sampled fights. Adding Holy Strike back to a tied order put Consecration ahead of
Holy Shield. Removing Consecration then reduced incoming damage from 75.253 to
73.536 per second (2.28%), contradicting the 2% survival rule. The report flagged
the order but the addon table still used it.

Checking both optional removals before accepting a longer order gives Judgement,
Swift Judgement, Seal of Fury, Holy Shield, Holy Strike, Consecration. Reserve mana
for Holy Shield before Consecration. The cumulative comparison gives 74.856 damage
per second with the full order and 73.536 without Consecration (1.76% lower). All
four cumulative checks passed. The other three cumulative orders stayed the same.

The event simulation admitted 196 qualifying pulls from 14 sessions, weight 56.01.
The comparison used a separate rebuild of the dungeon history without the optional
enemy kind profiles. A full refresh with those profiles also passed both checks
and kept the same priority. It sampled 29,236 blocks for the large pack gear scores.
On 24 sampled encounters with a group healer, two batches of four trials agreed on
the order and the removal check passed. The Judgement row removes both Judgements.
Damage taken and net mana spent are per pull. Minimum health is the mean of each
trial's lowest health as a percentage of maximum.

| Ability removed | Minimum health | Damage taken | Threat/s | Mana spent |
|---|---:|---:|---:|---:|
| None | 62.69% | 3,930 | 535.11 | 1,222 |
| Judgement and Swift Judgement | 62.78% | 3,889 | 518.87 | 1,068 |
| Seal of Fury | 62.06% | 4,035 | 525.03 | 1,119 |
| Holy Shield | 60.33% | 4,354 | 473.87 | 1,166 |
| Holy Strike | 61.97% | 3,988 | 522.88 | 1,209 |
| Consecration | 62.34% | 3,967 | 442.47 | 487 |

I compared both orders on all 196 qualifying pulls with 40 paired trials per pull
starting at seed 200,000. The previous priority was Judgement, Swift Judgement,
Seal of Fury, Consecration, Holy Shield, Holy Strike. Both kept the Holy Shield
reserve. When included, Hammer of Wrath came last.

| Order | Hammer | Minimum health | Damage taken | Threat/s | Mana spent |
|---|---|---:|---:|---:|---:|
| Previous | Yes | 63.90% | 3,500 | 505.41 | 1,421 |
| Previous | No | 64.42% | 3,421 | 516.41 | 1,370 |
| Revised | Yes | 63.97% | 3,487 | 505.84 | 1,410 |
| Revised | No | 64.43% | 3,407 | 517.35 | 1,355 |

Without Hammer, the 0.43% reduction in damage taken from reordering alone is
below replay error. The removal check resolves the tie. Adding Hammer to the revised
order raised damage taken by 2.35% and lowered threat, consistent with the four-trial
Hammer check. These estimates use simulated decisions on recorded encounters. The
player did not play all four alternatives.

## Stamina when replacing the fifth set piece, 14 December 2026

I checked whether the [three-second rule](#ogre-dominance-triggers-14-december-2026) could
also estimate opening stacks. The history held 1,146 dungeon pulls. For each pull I used
recorded physical contacts and the preceding pull's final trigger within 30 seconds in the
same zone and log. A pull without contact broke the chain. Of 89 pulls with five pieces
in the preceding complete snapshot, 85 had exactly the predicted starting count. Mean
absolute error in average stacks per pull was 2.320 with the 0.23 per second rule, 1.792
with physical contacts from a zero start and 0.245 with carryover.

Only one of those 89 pulls qualified for the level 49 cumulative enemy sample. The main
score therefore keeps its existing estimate. The separate totals at zero and 20 stacks
show the sensitivity to the tooltip limits. The log includes both states, including a
24.125-second pull at 20 throughout in The Hinterlands. These totals do not predict how
often either occurs. In snapshot 174's 2–4 attacker profile, Smelting Pants against Krol'dok
Warplate Legplates scored −36.82 and −68.84 respectively in the full refresh. Neither
case values crafting time.

## Ogre Dominance triggers, 14 December 2026

The five-piece tooltip gives one Stamina per stack for 30 seconds, up to 20. Across 33 logs,
I counted isolated incoming hits with the same equipment and timing checks as for Resolve.
A gain of aura 1324308 often had a second refresh record at the same time (810 adjacent
pairs) or 1 ms later (4 pairs). A refresh within 60 ms of a gain counts once. At the cap
a refresh alone can restart the timer.

| Session | Physical hits ready after 3 s | Of those, fully blocked or absorbed | Hits less than 3 s after a trigger |
|---|---:|---:|---:|
| 9 December | 106/107 | 68/69 | 0/102 |
| 11 December | 214/217 | 128/129 | 0/252 |
| 12 December | 101/101 | 63/63 | 2/138 |

These fractions count a gain or refresh within 60 ms. The two early matches were at
2,992 and 2,993 ms. The older positive damage test counted 161 gains on 372 trials. It
excluded prevented attacks and included periodic and magical damage. None of 28 isolated
Nature spell hits or 16 periodic Nature hits after at least three seconds triggered the aura.
Five of five direct physical spell hits did. Other schools and specials need more data.

In the [107-pull comparison](#separating-enemy-attack-outcomes-from-mitigation-14-december-2026),
31 pulls started with stacks. I integrated the number of stacks over the 3,308 seconds of
combat. The log showed 611 gains and 21,143 stack-seconds. Starting from zero and gaining
0.23 per second to the cap predicted 17,074 stack-seconds. Starting with the recorded aura,
rolling melee outcomes and keeping recorded direct physical specials predicted 606 gains
and 21,026 stack-seconds. Mean absolute error in average stacks per pull fell from 2.138 to
0.366. Fixing known melee outcomes gave 20,812 stack-seconds and 0.087 mean absolute error.
This checks trigger timing on the same logs used to infer the rule. It does not test a
prediction of the opening stacks. The health comparison still uses measured maximum health.

## Krol'dok Resolve cooldown, 14 December 2026

Across 33 native logs, 637 visible blocks had a record of four or more set pieces within
the preceding 30 minutes and no other incoming attack within 60 ms. I matched the player's
own heal (1324296) within 60 ms. For cooldowns, each heal used the latest unused block or
possible absorbed block within that interval, including attacks excluded from trials.
An unmatched heal started the cooldown at its own timestamp.

Of 508 trials at least one second after a trigger or with no prior trigger, 505 healed.
None of 129 earlier blocks healed. On 8, 9 and 11 December, 990, 1,000 and 1,010 ms
predicted 7, 3 and 6 trials incorrectly out of 517. All three cutoffs predicted all
120 trials on 12 December correctly. That session supports a cooldown but cannot distinguish
these values. Of 1,392 heals, 1,372 followed a possible block within 60 ms and 864 shared
its timestamp. The replay applies the heal immediately after damage and recomputes overheal.

In Blackfathom Deeps and Zul'Farrak all 290 noncritical heals restored 44 gross HP and all
42 critical heals restored 66. The 788 heals in Wailing Caverns, The Hinterlands and
Stranglethorn Vale fit the tooltip range of 14 to 22 HP and a 1.5 critical multiplier.
The uniform integer roll and use of sheet spell crit remain assumptions. Amounts varied
in Krol'dok Stronghold. The replay omits it and other uncalibrated zones.

In the [107-pull comparison](#separating-enemy-attack-outcomes-from-mitigation-14-december-2026),
106 pulls had a measured zone and a preceding complete snapshot with the set. Normal replays
predicted 602.6 heals for 15,733 gross and 6,676 effective HP against 595 heals for 15,688
gross and 6,765 effective HP. These totals include pulls without reliable starting health.
Mean absolute error in minimum health fell from 1.064 to 1.002 percentage points across the
71 comparable pulls. It rose from 1.668 to 1.845 in The Hinterlands and from 0.449 to
0.531 in the second Blackfathom run. This comparison reuses logs that informed the amounts.
It does not establish the benefit of replacing the set. Live weights stay unchanged.

## Delayed defender armor readings, 14 December 2026

Across 33 native logs, 39,488 hostile melee damage events targeted the player. A timing scan
matched landed copies to the most recent unmatched swing with the same attacker and damage
fields. Of 38,500 player-owned matches within 25 ms, 33,204 were simultaneous and 1,915 came
1 ms later. The 25 ms limit is a judgement that includes common frame delays and excludes
matches near 100 ms. Two repeated signatures occurred within 100 ms before a match. The
replay requires uniqueness in both directions and a later line in native order. Only the armor
reading can extend past the last exchange for this match.

Against Gammerita on pull 24 of the 12 December 23:52 session the copies at 12.037 and
16.008 s were 1 ms late. Both showed 2,600 armor after Pierce Armor. With the nine outcomes
fixed, mean simulated melee damage rose from 1,111 to 1,184 against 1,199 logged. Across
the [107-pull comparison](#separating-enemy-attack-outcomes-from-mitigation-14-december-2026)
using the same 200 seeds, mean absolute error fell from 52.81 to 52.24 HP for normal replays
and 13.96 to 13.50 HP with recorded outcomes. Aggregate normal damage moved from 37,706
to 37,703 against 38,732 logged, so total bias did not improve.

## Separating enemy attack outcomes from mitigation, 14 December 2026

I ran `pull_sim_report.py` validation with `--swing-check` on the seven unpooled snapshot 174
exports. Each of 107 pulls had 200 trials per case from seed 0. Dungeon history came from the
33 native logs with the export's sessions held out. Both cases used recorded casts and attack
times. The second fixed 2,389 enemy melee outcomes and rolled 254 uncertain ones. It used
the same number of random draws per swing. Block amounts, armor, absorbs, cooldowns and
proc results were still simulated.

| Measure | Pulls | Log | Normal | Fixed outcomes | Mean absolute error, normal | Mean absolute error, fixed |
|---|---:|---:|---:|---:|---:|---:|
| Melee damage taken | 107 | 38,732 | 37,706.3 | 38,022.5 | 52.81 | 13.96 |
| Effective healing from recorded self-heals | 2 | 3,489 | 3,697.8 | 3,413.4 | 182.33 | 37.81 |

In Stranglethorn Vale pull 60, reproducing the first swing's miss brought the effective
Lay on Hands heal to 3,403, exactly the amount logged. In Wailing Caverns pull 25 the potion
still healed 10.38 on average against 86 recorded. The check cannot score the hit table or
isolate individual mitigation effects.

On pull 24 of the 12 December 23:52 session the ninth swing landed at exactly 16.007 s,
the pull duration. The end event had run first, leaving 1,007 simulated melee damage against
1,199 logged even with recorded outcomes. Queuing recorded attacks before the end event
raised the mean to 1,111. Six pulls changed in the second replay. Across all 107, mean
absolute error fell from 54.10 to 52.81 HP in normal replays and from 16.11 to 13.96 HP
with recorded outcomes. The swings at 12.036 and 16.007 s on pull 24 lacked matched defender
armor records after Pierce Armor, so mitigation still warrants a separate check.

## Incoming spells that open a pull, 14 December 2026

Across 33 logs, 4,154 damaging enemy spell events had a player reading within the preceding
0.5 s at the same maximum, no intervening damage or heal, and a new player reading above
zero and below full. The previous health minus the damage matched the new reading exactly
on 2,900 of 2,924 direct spells, 744 of 773 periodic events and 457 of 457 damage shield events.
Only one new reading equaled the previous reading.

In the seven unpooled snapshot 174 exports only Stranglethorn Vale pull 60 needed correction.
Earth Shock dealt 662 and showed 1,109 HP. The replay must start at 1,771 to apply that damage
once. The next reading, Lay on Hands, filled 3,403 of 4,512 HP, confirming 1,109 before the heal.
With observed health increases and 500 trials from seed 0, 499 trials in each case ended in death.
Their mean death time moved from 20.629 to 21.673 s (logged 21.829 s). Effective healing moved
from 4,110 to 3,696 on average. The first enemy swing at 2.425 s missed in the log and can land
in the simulation. These figures use one pull and cannot establish death prediction accuracy.

## Maximum health during recorded pulls, 14 December 2026

The [Stamina conversion](#combatant_info-at-boss-encounters-2026-12-09) predicts 15 HP per
point. Across 33 logs I found 321 pairs of consecutive player readings at most a second apart
with an Ogre Dominance gain between them, a 15 or 30 HP increase in maximum health and no
intervening recorded damage, healing or death. Both readings were above zero and below full.
I compared three rules on 9 and 11 December (96 pairs) and checked them on 12 and 13 December
(225 pairs). Mean absolute error in HP and count within 1 HP were as follows.

| Rule | First 96 | Later 225 |
|---|---:|---:|
| Unchanged current HP | 10.60 (31) | 10.67 (66) |
| Add the full increase | 5.96 (56) | 5.80 (117) |
| Preserve health percentage | 5.22 (65) | 4.49 (159) |

The replay uses the percentage rule at the first reading of each increase. It assumes a change
of the measured size follows that rule even without an observed aura. The log does not resolve
the exact time between readings. Healer decisions use the new maximum but the simulated healer's
spell sizes stay based on the initial sheet.

I compared the same 200 trials per case from seed 0 with recorded casts and per-pull Spirit on
the seven unpooled snapshot 174 exports. Of 107 pulls, 29 lacked a recent opening reading and
seven had an unconfirmed maximum or a change outside the measured sizes. The remaining 71 had
426 changes. Mean absolute differences from the lowest sampled health percentage, in percentage
points, were as follows. The log can miss a minimum between readings.

| Zone | Pulls | Export HP | Opening HP | Opening HP and changes |
|---|---:|---:|---:|---:|
| Blackfathom Deeps | 11 | 0.412 | 0.422 | 0.433 |
| Stranglethorn Vale | 1 | 0 | 0 | 0 |
| The Hinterlands | 20 | 2.363 | 1.831 | 1.775 |
| Wailing Caverns | 39 | 1.116 | 1.010 | 0.995 |
| All | 71 | 1.343 | 1.136 | 1.114 |

Most of the improvement came from the opening sheet. In Wailing Caverns pull 25 on 11 December,
the potion still healed 8 HP effectively on average against 86 logged. In Stranglethorn Vale
pull 60, mean time to death rose from 18.984 to 21.006 s against 21.829 s logged. These runs
use fewer seeds than the separate self-heal check. Neither comparison validates gear rankings.

## Recorded self-healing, 14 December 2026

In the 33 native logs the player healed himself with Lay on Hands 15 times (39,567 gross,
10,125 overheal). The logs also show Holy Light, Flash of Light, Cannibalize, Healing Potion,
Wildvine Potion, Lesser Healthstone and Trail Snack. Replays use each observed gross amount
at its logged time. Passive Touch of the Grave and Krol'dok Resolve events are excluded from
this input because they depend on the attacks and gear being simulated.

Two of the 107 pulls from the seven unpooled snapshot 174 exports had one of these self-heals.
I replayed both with recorded casts, 500 trials starting at seed 0. In Stranglethorn Vale pull 60
Lay on Hands at 3.027 s healed 6,768 gross and 3,403 effectively. The character died at 21.829 s.
Replaying the heal moved mean simulated death time from 6.024 to 18.681 s. All trials still
ended in death. Mean effective healing was 3,611. In Wailing Caverns on 11 December, pull 25,
a potion healed 683 gross and 86 effectively at 28.611 s. Simulated effective healing averaged
9.83. No trial ended in death. The simulated sheet had 4,407 maximum health against 4,512
and 4,704 logged respectively.

These trials test the health deficit when an observed heal lands. They do not predict which
heal to cast, whether a different rotation could afford it, healing threat or the gross amount
on a different sheet. Same-time hits and heals can differ in order from the log.

## Block response attribution, 14 December 2026

The 33 native logs contained 54,981 incoming player swings including 2,610 full absorbs. Searching
120 ms in either direction for a Holy Shield or Mithril Shield Spike response marked 393 absorbs as
blocks. Requiring a later response in native line order from the same attacker within 120 ms and
giving visible blocks priority left 388. The [spike measurement](#blocks-hidden-by-a-full-absorb-2026-12-11)
supports that window for the spike. Using it for Holy Shield is a judgement. Both effects can answer
the same swing. Each response is used once.

In three rejected cases the spike answered a visible block 9 ms after it, 91 to 100 ms before
the absorbed swing. Another spike followed a visible block in the same millisecond. In the fifth
case a blocked Trample 43 ms after the absorb preceded both responses by 16 ms. The 107 pulls
from the seven unpooled snapshot 174 exports gave identical whole-pull and summed per-enemy
counts in every pull, 787 blocks including three inferred from full absorbs.

## Direct ending mana readings, 14 December 2026

I checked the final mana readings in the seven unpooled snapshot 174 exports. Of 107 replayable
pulls, 84 ended with a reading in the last second after the last recorded mana change and cost,
with the expected mana cap. In 21 the last reading was on a paid cast before payment.
Two more readings were 1.123 and 1.242 seconds before the end. The simulator and forecast
reports agreed on all 107 inclusions and exclusions.

With recorded casts and net Shield Specialization returns, per-pull Spirit and seed 0, the sum of
absolute ending mana errors divided by summed observed mana was 1.29% on the 84 direct readings.
Including the two older readings and subtracting estimated spell costs from the other 21 had
given 1.25% across 107 pulls. The one-second limit is a judgement shared with forecast validation.
Regeneration after the last reading can still contribute error. All pulls still count for other measures.

## Righteous Fury removal during a pull, 14 December 2026

Among the 107 pulls in the seven unpooled snapshot 174 exports, one had a Righteous Fury
application or removal during combat. In Wailing Caverns on 9 December, pull 16 lasted 38.612 s
and lost the aura at 1.237 s. Across 500 trials from seed 0 with recorded casts and swing times,
the mean melee damage taken over the pull changed from 425.54 with the starting aura held
throughout to 553.25 with the recorded removal. The log shows 557 damage across 11 incoming
swing events. This is one comparison on a later character sheet.

Applying the aura at each hit changed estimated threat from 14,505 to 5,681 for recorded
damage and from 14,345 to 5,841 for simulated damage. The native log does not measure threat.
The comparison does not independently verify the multipliers, the order of simultaneous aura
and hit events, reapplication, or the assumption that losing Righteous Fury cancels Iron Creed.

## Rotation panel cost in the Lua mock, 13 December 2026

I ran the 60 s three-enemy pull from `tests/measure_scenarios.py` with four party members
and counted calls on 0.5.72 and 0.5.73. Player threat reads on nameplates fell from 726 to 363
and party size reads from 603 to 482. Both runs finished without mock errors. In the unmodified
three-enemy scenario, handler allocation fell from 2,220.8 to 2,204.1 KB. Executed addon lines
rose from 407,266 to 407,386. Retained memory growth over the ten-minute scenario was 195.5
and 196.0 KB respectively, including the mock and saved data. These checks measure neither
frame time nor memory use on the Forever client.

## Enemy miss rates in held-out sessions, 13 December 2026

I rebuilt dungeon history from 33 native logs (1,146 pulls). The previous local cache had no swing
outcome counts. For each of the seven unpooled snapshot 174 exports I excluded every session named
by its unskipped pulls, including archived copies. Of 107 replayable pulls, 15 contained a creature
classified as dual wielding by the [miss likelihood test](#dual-wielding-enemies) on other sessions.
Each of the affected exports had 22 other sessions with swing counts. I replayed the 15 pulls
500 times per case from seed 0 with recorded casts and the per-pull Spirit estimate.

| Measure across 15 pulls | Log | One weapon for all | Dual wielders from other sessions |
|---|---:|---:|---:|
| Enemy misses | 114 | 84.81 | 130.40 |
| Mean absolute miss count error per pull | | 2.72 | 2.37 |
| Melee damage taken | 1,289 | 1,278.53 | 1,114.49 |
| Mean absolute melee damage error per pull | | 22.43 | 17.23 |

The dual wield rule reduced absolute errors per pull but overpredicted misses. Total damage was
13.5% low compared with 0.8% low under the one-weapon assumption. Errors of opposite signs
cancel in the total. These replays use snapshot 174 for older fights, so sheet differences can
also affect avoidance and mitigation. This comparison changes validation only.

## Time below the cheapest paid spell cost, 13 December 2026

I replayed all 107 pulls from the seven unpooled snapshot 174 exports with recorded casts,
recorded Shield Specialization returns, Spirit from the pull's sheet where available and seed 0.
Counting a whole interval only if mana was still low at its end gave 36.10 s across the pulls.
Counting until regeneration covered the cheapest paid spell on the global cooldown gave 40.33 s.
One pull each in Blackfathom Deeps, Stranglethorn Vale and the Hinterlands changed.
This compares two measurements of the same simulated balances. Native readings are too sparse
to establish exact recovery times. The statistic does not determine the order pick.

## Spell IDs after snapshot trimming, 13 December 2026

The save through pull 404 contained 35 mana probes with 876 rows. No probe failed or reached a cap.
Of 26 unaligned pulls, 25 recorded no casts and one had no reliable match. Of the 400 aligned rows,
134 were near a change, six had changing readings, 231 lacked readings and 29 had a nearby reading.
None had stable readings on both sides. Eleven nearby samples had observed ranks and covered all four
costs (Holy Light 1042, 3472, 10328 and Righteous Fury 25780). For the 645 rows whose original
spellbooks had been trimmed, archive inference reproduced the earlier 18 nearby comparisons for each
of those spells, including 0, 2, 5 and 1 shortages respectively. Neither group showed conflicts.
These are the same historical shortages, so they add no independent evidence for changing reserves.

Each of the 20 whole books in this save would take 587 bytes as comma-separated IDs before field
overhead. The Lua mock verified that trimming shared books retains the same IDs. A live save after
trimming is still needed to verify the new field.

## Spirit regeneration timing, 14 December 2026

Source: the character's mana readings in the advanced block of every line where he is the unit described
(his casts, energizes, heals and spell damage on him, swings by and at him) in the 33 logs of 7 November to
13 December 2026. A window runs from one paid cast to the next; logged energizes (Shield Specialization,
Blessing of Wisdom, Mana Spring, Cannibalize, potions) are subtracted, gains at one timestamp are applied
before the readings at that timestamp, and windows that reach the cap, overflow or include drinking are left
out. Eight logs (15, 23, 24 and 29 November, 1, 6 and 8 December) show gains of 20 to 30 mana every 5 s inside
the five-second rule with no energize line (Rayleigh concentration 0.37 to 0.98 at a 5 s period, none at 2 to
4 s), an unlogged periodic effect; they are left out, which leaves 25 logs.

Regeneration is continuous. Readings refresh at irregular moments, at least every 2 s: after 5.3 s, gaps between
readings show a gain in 43% of 0 to 0.2 s gaps (median 10 mana), 58% of 0.5 to 1 s gaps, 92% of 1.5 to 2 s gaps
and 99% of 2 to 3 s gaps. A fixed 2 s tick would put a gain in 5%, 38%, 88% and every one of those gaps, each of
about 38 mana. Each gain is the rate times the time since the previous gain (120 consecutive gains bracketed to
0.3 s): 0.14 of a second's rate for gains under 0.25 s apart, 0.57 at 0.5 to 0.75 s, 1.28 at 1 to 1.25 s.

The five-second rule ends at 5.0 s after the cast's success. Short brackets (0.4 s or less) with a gain over
3 mana: 3 of 197 between 4.0 and 5.0 s, 31 of 113 between 5.0 and 5.6 s. The first gain after 5.0 s is larger
than the time since 5.0 s allows: over 98 windows its size divided by the window's later rate is 0.84 times its
time minus 3.61 s, and its time minus that quotient has median 4.5 to 4.8 s. Fitting gain = rate x (time - 5 + L)
to 983 bracketed gains after 5.0 s in 305 windows, each window with its own rate:

| L (s) | 0 | 0.2 | 0.3 | 0.4 | 0.5 | 0.6 | 0.8 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Mean squared error (mana²) | 86.6 | 78.4 | 76.8 | 76.4 | 77.2 | 79.0 | 85.2 |

Fitted on the 264 windows of the November logs alone, L = 0.35 s; on the December windows (held out) that gives
154.0 against 171.9 at L = 0 (December's own best, 0.40 s, gives 153.5). `model/pull_sim.py` credits
SPIRIT_LEAD = 0.40 s of Spirit at the moment the rule ends and continuous Spirit after it.

The rate is the character sheet's. In 23 windows without Divine Spirit the fitted rate was 0.988 of the nearest
earlier snapshot's GetManaRegen total (median 19.92 against 20.63; mean difference -0.15 ± 0.47 mana per second).

Replays of 123 recorded pulls (`pull_sim.Pull` with the recorded casts and recorded Shield Specialization
returns; Zul'Farrak 9 December on the snapshot 2 sheet, Wailing Caverns 9 and 11 December, Blackfathom Deeps 11
and 12 December, The Hinterlands 12 December and Stranglethorn Vale 13 December on snapshot 152) compared the
simulated mana before each of 1,360 paid casts with the log's reading at that cast:

| Spirit rate | L (s) | Mean error | Mean absolute error | Median absolute error | Casts short of mana |
|---|---:|---:|---:|---:|---:|
| Sheet of the export | 0 | -19.2 | 19.6 | 7.7 | 27 |
| Sheet of the export | 0.4 | -13.4 | 14.3 | 4.9 | 13 |
| Snapshot before the pull | 0 | -13.5 | 14.7 | 6.4 | 23 |
| Snapshot before the pull | 0.4 | -7.1 | 9.7 | 3.7 | 11 |
| Snapshot before the pull | 0.6 | -3.8 | 9.5 | 4.0 | 6 |

Zul'Farrak keeps its snapshot 2 sheet, taken during that run, in every row.

L = 0.4 lowers the error on every run. L = 0.6 lowers the mean error further and the absolute error by only
0.2 (it rises on Zul'Farrak and The Hinterlands), and it would absorb drift that is not Spirit timing: between paid casts less than 5 s apart the simulation's
error changes by -0.23 to -0.47 mana per second on the Blackfathom Deeps and Wailing Caverns runs and by +0.35
and +0.83 on Zul'Farrak and The Hinterlands (costs, MP5 or unlogged gains).
`pull_sim_report.py --validate` and `sim_errors.py` now take each pull's Spirit rate from the snapshot taken
before it (`regen_sheet`: the newest with a readable GetManaRegen up to 6 hours earlier, else the nearest in
time). With 20 runs per pull, the ending mana error with recorded Shield Specialization returns, export sheet
against the day's snapshot: Blackfathom Deeps 12 December 1.8% to 0.9% (14 pulls), Wailing Caverns 11 December
1.2% to 0.8% (33), The Hinterlands 3.0% to 0.8% (27), Wailing Caverns 9 December 1.4% to 1.2% (25), Blackfathom
Deeps 11 December 3.4% to 2.8% (5), Zul'Farrak 2.9% unchanged (17, already on its own snapshot 2 sheet),
Stranglethorn Vale 10.1% to 15.0% (2 pulls, one with Divine Shield and Lay on Hands). 122 of the 123 pulls had a
snapshot in the 6 hours before; one Zul'Farrak pull used the nearest. The advice (`--advise`) keeps the export's
sheet so it describes the current character: its output on Blackfathom Deeps 12 December and Zul'Farrak was
byte-identical before and after.

Casts with a cast time pay at success, and mana rose during two Hammer of Wrath casts that crossed 5 s
("Wailing Caverns mana accounting" below), so the rule starts at success as the simulator already does.

## Gear and pack orders on lowest health, 14 December 2026

Claude Code. The healer reacts to the share of your health that is missing, and its heal is a fixed amount.
Inside one log, with one healer and one spell, your maximum health varies by about 6% (buffs). Over 2,295 direct
heals in 39 such groups, missing health at the heal's landing grows as maximum health to the power 0.82 +/- 0.14,
and the heal amount as 0.09 +/- 0.06 (log-log slopes within groups). So `pull_sim.Healer.reference_hp` keeps the
heal amounts at the base sheet's health when a stat changes yours, and the thresholds stay shares of yours.

In 33 logs, pulls of 2 or more attackers outside the open world had a party healer in 699 of 850; without
Wailing Caverns (run 28 levels above it) 673 of 738. The gear corrections and `live_encounters` play every pack
pull with `incoming_healing.GROUP_HEALER`.

Survival in `gear_comparison.compare(..., healer=...)` is 100 x the change in log(HP / health missing at the
pull's lowest point), summed over pulls. Without healing that missing health is the damage taken, so the unit
is the one the rate model adds the correction to before the danger scale. Level 49 sheet (snapshot 168), 2-4
attackers (24 shapes, 40 paired runs each), event survival per step and the correction per point; the healer
columns are the mean and spread of 5 seed sets:

| Stat | Step | Rate | Event, damage taken | Event, lowest health | Correction before | Correction now (sd) |
|---|---:|---:|---:|---:|---:|---:|
| Stamina | 10 | +3.68 | +3.67 | +2.94 | -0.001 | -0.073 (0.012) |
| Armor | 100 | +1.66 | +1.98 | +1.66 | +0.003 | +0.000 (0.001) |
| Defense | 5 | +1.72 | +1.89 | +1.65 | +0.033 | -0.013 (0.032) |
| Dodge (1%) | 4 | +7.43 | +7.51 | +6.39 | +0.020 | -0.260 (0.061) |
| Parry (1%) | 4 | +7.43 | +7.55 | +6.53 | +0.029 | -0.226 (0.075) |
| Block (1%) | 4 | +4.25 | +4.34 | +4.17 | +0.022 | -0.021 (0.063) |
| Block value | 10 | +5.69 | +7.83 | +6.44 | +0.214 | +0.075 (0.026) |
| Agility | 10 | +1.56 | +1.71 | +1.48 | +0.015 | -0.008 (0.008) |
| Strength | 10 | +0.26 | +0.47 | +0.41 | +0.022 | +0.016 (0.012) |
| Spell power | 10 | +0.40 | +0.99 | +0.79 | +0.059 | +0.039 (0.013) |
| Crit (1%) | 4 | +0.44 | +1.04 | +0.89 | +0.151 | +0.111 (0.039) |
| Intellect | 10 | +0.03 | +0.62 | +0.66 | +0.060 | +0.064 (0.029) |
| Expertise (1%) | 4 | +0.65 | +0.87 | +0.68 | +0.055 | +0.007 (0.068) |

With the healer every defensive stat is worth less survival, Stamina most (by a fifth): the healer waits for the
same share missing, so more health mostly buys a larger gap before the next heal. Per Stamina, dodge is worth
2.17 survival with the healer against 2.05 on damage taken. Threat columns are unchanged.

Item scores, 2-4 attacker column (`build_item_scores.py` on the refresh's export, Stamina equivalents), before ->
after: Krol'dok Warplate Chest 51.4 -> 56.4, Legplates 49.9 -> 53.5, Helmet 35.3 -> 37.1, Warder's Belt 26.8 ->
30.0, Bloodmaster's Ring 19.3 -> 22.1, Sacrificial Sword 83.2 -> 104.1, Satchel of Potions 14.5 -> 19.1. Items
with threat or offensive stats gain most, since each Stamina equivalent is now less survival. The 1 attacker and
5+ attacker columns are unchanged (no correction on 1 attacker; the 5+ order has a fault, so it gets none).

Pack orders (`live_encounters`, level 49 history): the picks on 1 attacker and 2-4 attackers are unchanged. On
2-4 attackers the picked order's mean lowest health is 77.9% +/- 0.5; without Holy Shield 75.5%, without Holy
Strike 77.5%, without Consecration 77.7%, without Judgement or Seal of Fury 77.8%. Hammer of Wrath stays out
(damage taken). On 1 attacker the lowest health is 97.6% and moves by under 0.8 points between orders.

## Lowest health first in the order picks, 14 December 2026

`pull_sim_report.py --advise` (30 runs per order) with the health of every recorded pull tracked and the fitted
healer on pulls where a party member healed the character, before and after the pick ranks lowest health first.
Zul'Farrak 9 December (snapshot 21 sheet, 16 pulls, healer present): all four picks are unchanged. On the 5+
attacker group every order shown keeps 52% lowest health against 51% for the recorded casts; on 2-4 attackers 62%
against 61%. Blackfathom Deeps 12 December (snapshot 168, 14 pulls, no healer, enemies 29 levels below): all
four picks unchanged, lowest health 97% to 99%. The ability orders move lowest health by less than its noise,
so on these runs the survival step leaves the choice to damage taken and threat as before.

## Healing received from the group, 14 December 2026

`pipeline/incoming_healing.py` over the 33 logs of 7 November to 13 December 2026: 1,473 pulls with damage or
healing on the character, 848 of them with a party member healing him, in 20 logs. The healer is the party member
who healed the character most in the pull; nearly all are priests. A pull's heals run to the next pull or 15 s
after its last exchange.

Effective healing on the character, overheal in brackets: healer Heal 929,155 (5.9%), Greater Heal 553,499
(2.4%), Renew 260,639 (7.9%), Lesser Heal 62,626 (1.6%), Prayer of Healing 36,264, Holy Nova 23,725; own Touch of
the Grave 226,403 (22.1%), Cannibalize 40,802 (63.4%), Krol'dok Resolve 29,542 (26.0%), Lay on Hands 29,442
(25.6%), Healing Potion 14,836 (16.5%), Holy Light 10,319.

| Pulls with a healer | Pulls | Damage taken | Healer on you | before the fight ends | Other healing | Healing on you per healer mana | Healer's healing that is on you |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1 attacker | 98 | 108,446 | 75.8% | 58.1% | 10.0% | 1.03 | 60.7% |
| 2-4 attackers | 368 | 623,363 | 80.1% | 70.9% | 13.3% | 1.18 | 70.6% |
| 5+ attackers | 382 | 1,597,327 | 81.0% | 77.2% | 14.0% | 1.32 | 68.8% |

Healer mana here counts all its casts, damage spells included. Lowest health read in the pull, median: with a
healer 72%, 63% and 54% by the three sizes; without one 96%, 91% and 83%.

The healer's decisions. A direct heal is matched to its caster's last start of the same spell up to 4.5 s
before it lands (2,236 of 2,427). Casts take 2.5 s (Heal 2.2 to 2.9 s, 10th to 90th percentile, Greater Heal
2.50 to 2.52). A heal is 30% of the character's maximum health at the median (Lesser Heal 18%, Greater Heal 26%,
Heal 33%); the session medians stayed between 20% and 37% from level 20 to 48 in the 17 sessions with 10 or more
heals. Health missing at the cast start, median: Heal 33%, Greater Heal 34%, Lesser Heal 25%; when a heal lands:
37.5%. Only 12 casts started with under 10% missing. Renew: 699 casts on the character, median 11.5% missing at the
cast, 5 ticks 3.000 s apart, 14.5% of maximum health in all. 6% of the healer's heal cast starts have no cast
success (stopped or interrupted).

The character's health. A melee swing's advanced block describes the attacker, so the log reads the character's
health only at spell damage and heals. Between readings `health_at` carries it by the logged damage and healing.
The lowest reading in a pull is about 4 points above the lowest health after any hit.

### The healer in the simulator

`pull_sim.Healer`: a direct heal starts when the expected missing share reaches a threshold drawn from its fitted
distribution, and Renew goes on when the missing share reaches another drawn threshold and none is running, on a
fitted share of the chances (the count of Renews then matches the log). Each run of the check replays a pull's
recorded damage and the heals from anyone else, with the healer modeled, and reads its health at the moments the
log does.

Thresholds compared on the pulls before 1 December (fitted on them and replayed on the 588 with a healer, 60 runs
each), bias per pull of the replay against the log:

| Threshold from | Lookback | Healing incl. overheal | Lowest health read | Healer mana, points of pool | Direct heals |
|---|---:|---:|---:|---:|---:|
| missing at cast start | 0 s | -78 | -2.7 | -1.4 | -0.31 |
| missing at cast start | 3 s | -95 | -3.3 | -1.6 | -0.34 |
| missing when heals land | 0 s | -210 | -6.5 | -3.7 | -0.54 |
| missing when heals land | 1.5 s | +99 | +0.2 | +1.8 | -0.01 |
| missing when heals land | 3 s | +35 | -0.8 | +0.6 | -0.12 |
| missing when heals land | 6 s | -18 | -1.8 | -0.3 | -0.21 |

The lookback projects the damage of the last that many seconds over the cast. The threshold from the missing health
when heals land, with 3 s, is the default (a judgement among these). Two other rules were tried with the sparse
health readings above and dropped: a threshold scaled by the size of the next heal (lowest health 10 to 14 points
low) and stopping a cast that would overheal (no better once Renew's count was fitted).

Held out: fitted on the pulls before 1 December, replayed on the 247 later pulls with a healer (200 runs each),
the most recent sessions at the character's highest levels.

| Pulls | Measure | Log | Model | Mean abs. error per pull | Log inside middle 80% of runs |
|---|---|---:|---:|---:|---:|
| all (247) | Healing on you, overheal left out | 777,822 | 712,192 | 510 | 78% |
| all (247) | Healing on you | 808,658 | 818,097 | 550 | 90% |
| all (247) | Lowest health read, % of maximum | 64.8 | 63.7 | 6.2 | 85% |
| all (247) | Lowest health after any hit, % of maximum | 60.5 | 59.3 | 6.3 | 85% |
| all (247) | Healer mana, % of pool | 29.9 | 25.8 | 7.8 | 70% |
| all (247) | Direct heals cast | 591 | 519 | 0.8 | 83% |
| all (247) | Renews cast | 262 | 158 | 0.7 | 89% |
| 1 attacker (12) | Lowest health read | 67.6 | 69.3 | 2.9 | 92% |
| 2-4 attackers (93) | Lowest health read | 70.2 | 69.8 | 4.9 | 83% |
| 5+ attackers (142) | Lowest health read | 61.0 | 59.3 | 7.3 | 86% |
| 2-4 attackers (93) | Healer mana, % of pool | 20.4 | 15.0 | 6.9 | 69% |
| 5+ attackers (142) | Healer mana, % of pool | 36.5 | 32.5 | 8.3 | 72% |

Lowest health is within 2 points in every size, and the log falls inside the middle 80% of the runs 85% of the
time, so the simulated spread is about right. Healer mana is 14% low and Renew 40% low: the December healers cast
Renew on the character 1.06 times per pull against 0.74 in the earlier pulls. The replay expects health to reach 0 in 1.0
of the 247 pulls; it did in none. `GROUP_HEALER` is the same fit on all 1,531 pulls (Renew chance 0.41).

## Pack gear scores from the event simulation, 13 December 2026

`build_item_scores.py` now corrects the rate model's survival and threat value of each stat on the
2-4 and 5+ attacker profiles by the difference the event simulation measures. For each stat,
`gear_comparison.event_corrections` runs the band's searched order on the recorded shapes from the
dungeon history (40 paired runs per shape, one shared random stream per pair) and on the rate model
with sampled blocks, both at a step of 4 points for stats counted in percent. The difference per
point is added to that stat's survival value, and the threat difference as a percentage. The rate
model's own value, its block response and everything else in the profile are unchanged.
`--rate-only` turns the corrections off.

Step size. At a step of 1 point, the 2-4 attacker dodge correction ranged from +0.04 to +0.47 over
five seed sets. At 4 points it ranged from +0.22 to +0.31, block from +0.31 to +0.51 and defense from
+0.06 to +0.11; spell power (about +0.10) and block value (about -0.29) moved less than 0.02.

Corrections on the snapshot 152 sheet (survival per point):

| Stat | 2-4 attackers | 5+ attackers |
|---|---|---|
| Defense | +0.029 | +0.048 |
| Spell power | +0.097 | +0.082 |
| Crit | +0.292 | |
| Dodge | +0.051 | +0.335 |
| Parry | +0.086 | +0.442 |
| Block chance | +0.065 | +0.305 |
| Block value | +0.298 | +0.235 |
| Intellect | +0.036 | +0.128 |
| MP5 | | +0.182 |

Item scores, 2-4 attacker column, Blackfathom Deeps export with the snapshot 152 sheet (this export has
no 5+ profile), rate then corrected: Helmet 35.91 to 42.96, Necklace 29.36 to 36.00, Chest 59.16 to
67.88, Bloodmaster's Ring 15.63 to 18.49, Zarmok's Signet 33.95 to 42.81, Sacrificial Sword 76.32 to
88.20, Twilight Barrier 131.95 to 168.26. Blessing of Might survival 12.30 to 13.97, Blessing of Wisdom
9.39 to 7.13. Devotion Aura's learned effect on the 2-4 attacker profile went from +0.00 to -0.55 threat per second.
The armor threat correction is -0.00024% per point (2-4) and -0.00008% (5+), which over the aura's
armor comes to about -0.2% of threat. Armor changes no roll in the paired runs, so this is run noise,
well under the seed spread of the measured stats, and it does not change which aura scores best
(Retribution Aura +23.65 threat per second).

## Survival scaled by the danger of the enemies, 14 December 2026

`SURVIVAL_MEASURE = "health"` lowers survival's weight on any pull that costs little health, including
one that is safe only because the gear mitigates it, so better mitigation would make mitigation look
less useful. `"danger"` scales instead by the damage the enemies would do before armor, avoidance, block
and absorbs (swings per second times the raw hit, plus magic damage), times pull length, over maximum
health, at most 1. Mitigation then gets full survival credit on a pull against strong enemies and less
only against weak ones. Healing is not counted on either side. Chris chose this as the default on
14 December 2026.

Same enemies and sheet as the next section (level 49, 4,077 health). Values are log / health / danger:

| Profile | Health scale | Danger scale | Dodge | Spell power | Strength | Intellect |
|---|---|---|---|---|---|---|
| 1 attacker | 0.033 | 0.248 | 8.45 / -1.89 / 7.29 | 0.82 / 21.69 / 3.16 | 0.51 / 7.68 / 1.31 | 0.07 / 1.60 / 0.23 |
| 2-4 attackers | 0.296 | 0.933 | 4.90 / 4.31 / 4.87 | 0.63 / 2.30 / 0.71 | 0.28 / 0.75 / 0.30 | 0.32 / 1.07 / 0.34 |
| 5+ attackers | 0.524 | 1.000 | 5.67 / 5.09 / 5.67 | 0.64 / 1.32 / 0.64 | 0.33 / 0.50 / 0.33 | 0.70 / 1.32 / 0.70 |

Defense, armor and block value keep their values in Stamina equivalents under every measure, because
Stamina is scaled the same way. Under "danger" only the one attacker profile changes much: its
enemies would do a quarter of the character's health over a pull with no mitigation at all.

## Survival measured as log time to die or as health lost, 13 December 2026

The rate model scores survival as 100 times the change in log(health / net damage per second). That
counts a 1% cut in damage taken the same on a pull where 2% of health is lost as on one where 60% is
lost. `SURVIVAL_MEASURE = "health"` in `forever_prot_weights_model.py` scales each survival value by
the share of health a pull costs (net damage per second times pull length over maximum health, at
most 1), so safe pulls count less. Chris chose `"danger"` (next section) on 14 December 2026.

Rate model, enemies from the dungeon history at level 49, 4,077 health:

| Profile | Pulls | Damage through per pull | Scale |
|---|---|---|---|
| 1 attacker | 138 | 135 | 0.033 |
| 2-4 attackers | 377 | 1,206 | 0.296 |
| 5+ attackers | 328 | 2,164 | 0.524 |

Stat values (survival plus threat), log then health: 1 attacker Dodge 8.45 to -1.89, Spell power
0.82 to 21.69, Strength 0.51 to 7.68, Intellect 0.07 to 1.60. 2-4 attackers Dodge 4.90 to 4.31, Spell
power 0.63 to 2.30, Strength 0.28 to 0.75, Intellect 0.32 to 1.07, block value 3.17 both. 5+ attackers
Spell power 0.64 to 1.32, Intellect 0.70 to 1.32. Under `"health"` the one attacker profile is decided by threat. Dodge goes negative there because
its threat term in the rate model is negative and `"log"` hides that behind a larger survival term.
The likely cause, not checked: a dodge can take the place of a block, which loses that block's Holy
Shield damage and Reckoning chance.

## Why the rate model and the event simulation value stats differently, 13 December 2026

`gear_comparison.py` at 6dfd5b0 plus this change, level 49 sheet of snapshot 152, the cumulative
orders, melee damage only. Survival is 100 x the change in log(health / melee damage taken in a
completed pull). 1 attacker: 81 pulls, 300 paired runs per shape. 2-4 attackers: 260 pulls, 100
runs. 5+ attackers: 196 pulls, 64 runs. The control columns remove one thing from the event
simulation with `--control`: `no-absorb` gives Seal of Fury no Light's Fury absorb, `fixed-length`
makes every enemy leave at its recorded time whatever damage it took.

Survival for the added amount, 2-4 attackers:

| Added | Rate | Event | No absorb | Fixed length | Both |
| --- | ---: | ---: | ---: | ---: | ---: |
| 5 Defense | +1.49 | +1.93 | +1.64 | +1.95 | +1.65 |
| 100 Armor | +1.84 | +2.11 | +1.68 | +2.11 | +1.68 |
| 10 Spell power | +0.25 | +1.28 | +0.28 | +0.96 | +0.00 |
| 20 Attack power | +0.00 | +0.20 | +0.20 | +0.00 | +0.00 |
| 10 Strength | +0.40 | +0.53 | +0.49 | +0.33 | +0.29 |
| 10 Agility | +1.34 | +1.65 | +1.40 | +1.61 | +1.39 |
| 1 Expertise | +0.16 | +0.62 | +0.21 | +0.36 | +0.00 |
| 1 Crit | +0.07 | +0.36 | +0.12 | +0.24 | +0.00 |
| 1 Dodge | +1.57 | +1.92 | +1.67 | +1.96 | +1.70 |
| 1 Parry | +1.57 | +1.90 | +1.67 | +1.92 | +1.70 |
| 1 Block | +0.73 | +1.25 | +1.04 | +1.13 | +0.97 |
| 10 Block value | +11.01 | +8.12 | +7.35 | +8.20 | +7.33 |
| 10 Intellect | +0.01 | +0.60 | +0.45 | +0.38 | +0.34 |
| 5 MP5 | +0.00 | +0.23 | +0.16 | +0.15 | +0.15 |

The same columns for the other two bands (rate, event, no absorb, fixed length, both):

| Added | 1 attacker | 5+ attackers |
| --- | --- | --- |
| 5 Defense | +1.41, +1.90, +1.67, +1.90, +1.72 | +1.50, +1.91, +1.65, +1.90, +1.66 |
| 100 Armor | +1.65, +2.55, +1.67, +2.58, +1.67 | +1.84, +1.91, +1.60, +1.91, +1.59 |
| 10 Spell power | +0.28, +1.90, +0.16, +1.91, +0.00 | +0.18, +1.02, +0.31, +0.73, +0.00 |
| 1 Expertise | +0.18, +0.72, +0.02, +0.77, +0.00 | +0.12, +0.38, +0.18, +0.26, +0.00 |
| 1 Dodge | +1.53, +2.03, +1.95, +1.97, +1.97 | +1.58, +1.86, +1.70, +1.97, +1.75 |
| 1 Block | +0.71, +1.22, +1.21, +1.30, +1.36 | +0.78, +1.20, +1.04, +1.22, +1.04 |
| 10 Block value | +8.14, +11.91, +7.19, +11.52, +6.77 | +11.41, +5.76, +5.22, +5.74, +5.18 |
| 10 Intellect | +0.02, +0.41, +0.31, +0.74, +0.45 | +0.01, +1.60, +1.19, +1.19, +0.77 |
| 5 MP5 | +0.00, +0.01, +0.01, +0.03, +0.01 | +0.00, +0.74, +0.56, +0.49, +0.36 |

What the columns show:

1. Spell power, Expertise, Crit and Attack power reduce damage taken in the event simulation and
   almost not in the rate model. With both controls on their survival value is 0.00 in every band.
   The larger part is Light's Fury, 88% of each Seal of Fury hit as an absorb: 10 Spell power is
   worth +1.28 on 2-4 attackers and +0.28 without the absorb. The rest is the shorter fight:
   +0.96 with fixed length against +1.28.
2. Armor, Dodge, Parry and Defense are worth 4% to 55% more in the event simulation with the
   absorb on, and within 0.45 of the rate model with it off. The absorb is an amount per
   Seal of Fury hit and does not shrink when fewer swings land, so each swing avoided comes off
   the damage that gets through. The rate model scales the absorbed amount with the damage.
3. Block value is worth less on packs than the rate model says (8.12 against 11.01 on 2-4, 5.76
   against 11.41 on 5+) with or without the absorb. The rate model subtracts the block value
   from one average swing; in the event simulation a share of swings is smaller than the block
   value, so added block value stops nothing more on them. On one attacker the event value is
   higher (11.91 against 8.14) for the reason in 2: 7.19 without the absorb.
4. Intellect and MP5 reduce damage taken on packs in the event simulation (+1.60 and +0.74 on
   5+ attackers) and not in the rate model. With both controls on, +0.77 and +0.36 remain: more
   mana buys more Holy Shield casts.
5. Threat per second agrees within 0.4 points for every stat but one. 10 Block value costs 0.55%
   of threat on packs in the event simulation and nothing in the rate model: a swing stopped whole
   draws no Retribution Aura hit.

The event simulation holds the mechanics in 1 to 4 and the rate model cannot without becoming
an event simulation. Pack gear scores should come from the event simulation. That change is
not made here.

### Stability across seeds

An enemy swing's roll is now laid out with avoidance from the bottom, block from the top and the
crit window below a fixed point, with ordinary hits on both sides (`Pull._mob_swing`,
`TABLE_ANCHOR`). Every chance is unchanged. A sheet with one more point of dodge or block then
differs from the base sheet, on the same seed, only in swings that were ordinary hits. Before,
a point of dodge moved the block and crit windows and changed unrelated swings in both sheets.

One attacker, four seed sets of 240, 260, 280 and 320 runs per shape, event survival:

| Added | Before: mean, spread | After: mean, spread |
| --- | ---: | ---: |
| 1 Dodge | +2.29, 0.44 | +2.03, 0.14 |
| 5 Defense | +2.16, 0.38 | +2.12, 0.22 |
| 1 Block | +1.72, 0.51 | +1.68, 0.28 |
| 100 Armor | +2.54, 0.02 | +2.54, 0.01 |
| 10 Block value | +11.63, 0.27 | +11.70, 0.11 |

Spread is the standard deviation of the four values. One attacker is the noisiest band: about
110 damage gets through in a mean pull, so a few unblocked hits move the ratio. Block and Defense
on one attacker need more than 300 runs per shape before the second digit means anything.

## Simulator error by mechanic and group, 13 December 2026

`pipeline/sim_errors.py` replays every recorded pull of an export with its recorded casts, swing
times, hit sizes and facing, and compares each measure with the log. The log's value is one draw.
Over a group of pulls, z is the simulated total less the logged total, in standard deviations of
the simulated total. Sample: the 38 pulls that have both a combat log and the addon's record with
a readable character sheet (Zul'Farrak 9 December 17, Blackfathom Deeps 12 December 14 and
11 December 5, Stranglethorn Vale 13 December 2), 500 trials each. Pulls from before the addon
recorded the sheet cannot be replayed. The Blackfathom Deeps run of 11 December is replayed on the
sheet of snapshot 152, saved two days later, so its damage dealt (-10%) is not evidence about
the simulator.

| All 38 pulls | Before | After |
| --- | ---: | ---: |
| Melee damage taken | +7.8% (z +3.1) | +1.2% (z +0.5) |
| Mana at the end | +6.8% (z +3.0) | -1.5% (z -0.7) |
| Enemy misses, 176 logged | -31.7% (z -5.4) | -25.0% (z -4.1) |
| Blocks, dodges, parries, crits taken | within z 1.6 | within z 1.5 |
| Damage dealt | -1.1% (z -1.3) | -1.3% (z -1.5) |
| Cells with z of 3 or more, of 334 tested | 23 | 16 |

Three causes, each a rule the replay lacked:

1. Immunity. In the Stranglethorn Vale pull of 13 December the character cast Divine Shield and 14
   of 29 enemy swings are logged as IMMUNE. The replay rolled them as ordinary swings and took 8,645
   damage against 4,129 logged. A swing logged IMMUNE or EVADE is now left out of the replay.
2. Lay on Hands drains all mana (tooltip). The same pull ended at 0 mana against 2,075 simulated.
3. Dual wielding enemies. Gelihast missed 66 of 241 swings (27%) against 26 simulated.

### Dual wielding enemies

From the 50,810 enemy swings at the character that rolled on the hit table in the 32 logs
(dungeon pulls, 443 creature kinds):

| Creature kinds | Swings | Misses | Rate |
| --- | ---: | ---: | ---: |
| The 10 the rule calls dual wielding | 3,800 | 974 | 25.6% |
| All others | 47,010 | 3,001 | 6.4% |

The ten are Druid of the Fang (174 of 636), Scarlet Myrmidon (395 of 1,548), Scarlet Monk (219 of
931), Gelihast (70 of 273), Lord Pythas (38 of 124), Edwin VanCleef (29 of 116), Houndmaster
Loksey (14 of 48), Overlord Mugg (14 of 48), Interrogator Vishas (11 of 43) and Overlord Ramtusk
(10 of 33). Among the 146 kinds with 100 or more swings (every logged swing, outdoors included)
the miss rates fall in two groups: six kinds at 23.5% to 30.6%, one at 17.8% of 101 (Eastsea
Raider), 139 at 14% or less. The six also land two sizes of hit (standard deviation 0.33 to 0.49
of the mean against 0.08 to 0.12 for most others) and Gelihast, Scarlet Myrmidon and Edwin VanCleef
swing less than 0.9 s apart most of the time. The difference of 19.2 points is Classic's dual wield
penalty of 19, which `pull_sim.DUAL_WIELD_MISS` uses.

`pipeline/enemy_profiles.py` calls a creature kind dual wielding when its recorded misses are 100
times likelier at the one-weapon rate plus 19 points than at the one-weapon rate, and one weapon
when the reverse holds. The threshold of 100 is a judgement. A kind with too few swings stays
undecided and is simulated with one weapon.

Held out: each of the 32 sessions was classified from the other 31, and the misses counted in the
session left out.

| Called from the other sessions | Swings in the session left out | Misses | Rate |
| --- | ---: | ---: | ---: |
| Dual wielding | 3,383 | 855 | 25.3% +/- 0.8% |
| One weapon | 21,029 | 1,383 | 6.6% +/- 0.2% |
| Undecided | 26,398 | 1,737 | 6.6% +/- 0.2% |

The rule predicts 6.6% + 19 = 25.6% for the first row. In the replay above, Gelihast in the run of
12 December stays undecided, because the other sessions hold 97 of his swings with 17 misses, so
that run keeps its error (80 misses logged, 44.7 simulated). The run of 11 December, classified
from the others, moves from -39% to +15% (z +0.8).

Still open after these changes: Sandfury Shadowhunter crits (11 logged, 4.6 simulated, z -3.1),
Consecration on one attacker (-3.2%, z -3.5) and dodges in Zul'Farrak (+17%, z +1.1, not
significant).

## Enemy kinds by NPC ID, 14 December 2026

`pipeline/enemy_profiles.py` reads every creature's swings and damaging spells aimed at the character
straight from the 33 current and archived combat logs of 7 November to 13 December (31 hold the
character; 4,973 enemies of 546 kinds, 54,913 swings that rolled on the hit table). Your level at each
swing is the talent points of your latest `COMBATANT_INFO` line plus 9.

### Hit size and swing speed differ by kind

Over 38,711 landed swings that were not crits or crushes, the swing before armor grows 4.6% per
enemy level (log fit, e^(3.156 + 0.0450 x level)). At the same level the kinds differ: among the 230
kinds with 30 or more landed swings the ratio to that curve runs from 0.57 at the 10th percentile to
1.48 at the 90th. Of the 309 kinds with 20 or more swing gaps, 259 swing every 2.0 s +/- 0.15 s. The
rest are the dual wielders (0.6 to 1.0 s between swings, both hands counted), beasts at 1.2 to 1.6 s
(Scarlet Tracking Hound 1.50, Slavering Worg 1.21, Broodling 1.50) and slow hitters at 2.7 to 3.5 s
(Scarlet Guardsman 2.81, Withered Reaver 2.80, Verdan the Everliving 3.51). Of the 322 kinds with a
minute or more of contact, 144 hit you with no spell and 147 deal 1 or more damage per second by spells
(Stone Keeper, Arcanist Doan and Amnennar the Coldbringer about 49; Twilight Grunt 14 and Krol'dok
Brute 17, both physical).

A kind's hit is the curve times its ratio, shrunk toward the pooled value by tau2 / (tau2 + within / n)
(tau 0.46 between kinds). Its swing rate at you counts the pooled rate as 20 s of contact and its
spell damage per second the pooled value as 60 s; both weights are judgements. Each session was then
predicted from the others:

| Held out by session | Level curve | Kind profile |
| --- | ---: | ---: |
| Unit's mean hit, all 38,711 hits | 32.3% | 20.8% |
| The 53% of hits from kinds seen in another session | 28.2% | 6.3% |
| Unit's swings at you per second of contact (149,071 s) | 43.0% | 37.7% |

Errors are mean absolute errors relative to the logged value (hit) or the mean rate.

### Misses and crits by kind

The kinds' misses and crits beyond the dual wield rule were tested the same way: a per-kind miss offset
and a per-kind crit factor, each shrunk by its between-kind spread, against the formula with the dual
wield rule alone. Held out by session the log likelihood changed by +2.0 for misses (54,913 swings)
and -3.2 for crits (18,450 swings from level 40), so the simulator keeps the formula and the dual wield
rule. Sandfury Shadowhunter's 14 crits in 192 swings against 7.4 expected is z +2.5, the largest of 48
kinds with 3 or more expected crits; one such kind in 48 is expected by chance.

Enemies almost never crit while the character was below level 40: 26 crits in 36,463 swings (0.07%)
in the logs of 7 to 29 November, levels 19 to 39. From level 41 (1 December on) they crit on 589 of
18,450 swings (3.19%), against 524 from Classic's formula with defense at 5 x level + 30 (the sheet's
275 at level 49) and 591 at 5 x level + 20. The logs cannot tell whether the change came with level 40
or with the December tuning.

### In the simulator

The watcher writes `inputs/auto/enemy-kinds.json` and `enemy-kinds.md`. `rotation_cumulative.history_sessions`
marks each recorded enemy with its kind's hit at that enemy's level, seconds between swings and share
of swings aimed at you, and `enemy_health.encounter` uses them for the swings it generates past the
recorded ones (a kill slower than the log's) and for the hit size of an enemy with no landed swing.
Recorded swings, recorded hit sizes and the pooled enemy of `rotation_cumulative.summarize`
(`MOB_RAW_HIT`, `MOB_SPEED`) are unchanged, so the danger scale of the survival measure is unchanged.

Event corrections of the 2-4 attacker profile on the snapshot 167 export (40 paired runs per shape,
survival in ln time to die per point), before and after the kind profiles:

| Stat | Before | After |
| --- | ---: | ---: |
| Spell power | +0.056 | +0.062 |
| Strength | +0.016 | +0.021 |
| Dodge (1%) | +0.014 | +0.008 |
| Parry (1%) | +0.022 | +0.031 |
| Block (1%) | +0.009 | +0.020 |
| Block value | +0.208 | +0.213 |
| MP5 | +0.018 | +0.033 |

Every other stat moved by 0.005 or less. The searched priority orders of all four bands are the same.
The 5+ attacker band has no complete roster, so it takes no event correction either way.

## Touch of the Grave and Hammer of Wrath, 13 December 2026

Measured from every event of the character in the 32 native logs of 7 November to 13 December
(17 archived, 15 current), read directly from the log lines.

### Touch of the Grave

The racial is passive spell 1260189, whose tooltip gives spells and attacks a 20% chance to
drain. The drain is spell 1260198: Shadow damage of 4% and a heal of 5% of maximum health.
The logs hold 2,247 drains that hit, 112 that did not (81 immune, 21 missed, 8 reflected,
2 absorbed) and 2,247 heals.

| Rule | Evidence |
|---|---|
| 15 s between drains | The shortest of 2,330 gaps is 14.99 s. 685 gaps are between 15 and 20 s. Eight gaps under 0.02 s are reflected drains, logged once as reflected and once as the damage to the character. |
| 20% for each attack | Count instants with a landed white swing, Holy Strike, Judgement, Exorcism or Hammer of Wrath, 15 s or more after the previous drain, killing blows left out. 2,312 of 11,754 drew a drain: 19.7% +/- 0.4%. The 17 logs to 5 December give 19.7% (1,718 of 8,726) and the 15 since give 19.6% (594 of 3,028). Counted per landed hit the rate is 18.2%, and the number of hits until the next drain is geometric: 18.0%, 14.8%, 12.7%, 10.4% on the first four against 18.2%, 14.9%, 12.2%, 10.0%. |
| What rolls | White swings, Holy Strike and Judgement of Fury and of Righteousness each drew drains on 16% to 22% of ready instants, Exorcism on 5 of 29 and Hammer of Wrath on 3 of 20. With every drain assigned to the attack before it, Retribution Aura (9,190 events), Consecration ticks (6,596), the shield spike, Holy Shield, dodged, parried and missed swings drew none. A swing's seal damage adds no second roll: a swing with its seal hit drew 18.5% (889 of 4,818). Since 6 December a swing that landed with Reckoning's extra attacks drew 22.5% (86 of 383), one roll and not one per attack. |
| Damage | Before the target's modifiers it is 3.94% to 4.01% of maximum health on the 299 paired hits since 8 December and 4.9% to 5.0% on the 969 before (the 5% became 4% between the logs of 6 and 8 December). It never crit (0 of 2,247) and does not move with attack power or spell power: 133 at 780 attack power and 17 spell power, 142 at 611 and 49, both 5% of health. |
| Heal | 5% of maximum health against enemies of the zone's lowest level and less against higher ones: 1.00, 0.91, 0.83, 0.75, 0.70 of it at levels 17 to 21 in Wailing Caverns, 1.00 to 0.75 at 22 to 26 in Blackfathom Deeps, 1.00, 0.96, 0.92, 0.89 at 40 to 43 against the Twilight and Krol'dok enemies of 8 December, and 1.00 outdoors at levels 46 to 55 on 12 and 13 December. A killing drain heals in proportion to the damage that was left to deal. Since 8 December the 395 heals came to 88% of 5% of health, and 40% of that was overhealing. The level rule is not explained. |

The simulator rolls 20% once for each swing (Reckoning's attacks included), Holy Strike,
Judgement that dealt damage and Hammer of Wrath, from 15 s after the last drain, on its own
random stream. It deals 4% of the sheet's health and records the 5% heal separately. The
heal does not enter the survival objective, and its threat is not modeled. The drain's threat
takes Righteous Fury's all-damage multiplier, which is an assumption for a Shadow spell.
A setup that rolls the drain leaves out `CONST_DPS`, whose buff-independent value is this
spell's average.

### Hammer of Wrath

Rank 1 (spell 24275) was cast 68 times. All 68 hit, 8 crit and 36 killed their target, with
6,592 of the 27,416 displayed damage past the target's remaining health.

| Rule | Evidence |
|---|---|
| Damage | The tooltip's 286 to 314 plus 3/7 of spell power. Before the target's modifiers: 312 to 340 on the 40 casts at 67 to 99 spell power (315 to 343 by the rule at 67) and a median of 360 on the 28 casts at 147 to 162 (363 by the rule at 147). Spell power is the reading on the white swing before the cast. A crit is twice the damage on all 8. |
| Health limit | The most health a target had before a hit was 19.1%. |
| Cast | 1.00 s without haste and 0.875 s at 15% (the earlier section on pull haste). The global cooldown starts with the cast. Cost and cooldown start at success. |
| No avoidance while casting | 53 enemy swings arrived during a Hammer of Wrath cast: 40 hit, 12 were absorbed whole and 1 missed. None was dodged, parried or blocked. Of all 54,863 swings 5.8% were dodged, 5.7% parried and 21.6% blocked. The same holds for the 10 swings during Holy Light. |
| Swing timer | After 41 casts between two white swings, the next swing came 1.64 s or more after the success in 38 cases, the swing time, and the gap across the cast had a median of 3.93 s against 1.66 s before it. The swing timer starts again when the cast ends. |

The simulator casts it only on your current target at or below 20% health, because the addon
reads the spell's usable flag for that target. A cast whose target dies first costs nothing,
which is assumed from Classic.

### Recorded pulls with both effects generated

`enemy_health.py --inputs ... --runs 300` replays the recorded casts three ways: both
effects left out as before, both generated by the simulator, and the logged hits supplied.
The first and third rows repeat the earlier comparison exactly.

| Zul'Farrak, 9 December, 12 complete pulls, 61 enemies | Damage taken | Kill time error | Last kill error | Bias |
|---|---:|---:|---:|---:|
| Observed | 41,771 | | | |
| Left out | 40,922 | 1.54 s | 0.90 s | +1.16 s |
| Generated | 40,730 | 1.49 s | 0.59 s | +0.88 s |
| Logged hits supplied | 40,681 | 1.48 s | 0.65 s | |

| Blackfathom Deeps, 12 December, 14 pulls, 20 enemies | Damage taken | Kill time error | Last kill error | Bias |
|---|---:|---:|---:|---:|
| Observed | 1,963 | | | |
| Left out | 2,275 | 7.74 s | 7.59 s | +7.74 s |
| Generated | 1,885 | 2.16 s | 1.68 s | +1.02 s |
| Logged hits supplied | 1,796 | 1.88 s | 1.70 s | |

The simulated drains numbered 22.9 against 22 logged in Zul'Farrak (4,419 damage against
4,249) and 28.3 against 27 in Blackfathom Deeps (4,870 against 5,150). The 14 replayed
Hammers dealt 4,590 against a displayed 5,586, which includes damage past the target's
health. Modeled threat error in Zul'Farrak fell from 6.36% to 4.2%. The Blackfathom Deeps
comparison still uses a level 49 sheet for a level 48 run. Zul'Farrak had no Hammer cast.
The proc chance was measured on all logs, these two runs included, so the proc count here
is a consistency check. The two halves of the logs give the same chance separately.

### Where Hammer of Wrath belongs in the order

Level 49 sheet of snapshot 152, every qualifying pull of the dungeon history, the band's
order with Hammer of Wrath added last against the same order without it, paired seeds.

| Pack | Pulls x trials | Damage taken | Pull length | TPS | Mana | Casts per pull |
|---|---:|---:|---:|---:|---:|---:|
| One | 81 x 24 | +0.1% +/- 0.7% | -0.29 s +/- 0.06 | 400.6 to 426.4 | +89 | 0.43 |
| Two to four | 260 x 6 | +2.1% +/- 0.4% | +0.11 s +/- 0.03 | 489.0 to 492.5 | +91 | 0.69 |
| Five or more | 196 x 4 | +2.2% +/- 0.2% | +0.40 s +/- 0.06 | 501.8 to 489.9 | +53 | 0.73 |

Against one attacker the cast ends the pull sooner and survival does not change. In packs
the second without dodge, parry and block and the delayed swing cost more than the hit
returns: damage taken rises, the pull is no shorter and threat net of mana falls. The
rotation table keeps Hammer of Wrath last where the paired check finds no rise in damage
taken past the 2% tolerance and more threat net of mana, and leaves it out otherwise
(`live_encounters.hammer_check`).

Touch of the Grave on the same pulls, against the same sheet without it: 0.93, 1.62 and
2.61 drains per pull, pulls 0.53 s, 0.34 s and 0.54 s shorter and damage taken 2.6%, 0.9%
and 0.7% lower (8, 3 and 2 trials per pull).

## Damage and death timing by cause, 13 December 2026

### All dungeon records

The archive contained 1,146 dungeon pulls in 23 of 32 sessions. Of 50,814 incoming swings,
44,516 were from the front, 6,208 from behind and 90 had no usable position.
The parser uses the nearest positions within the configured age and the sign of the dot
product between the player's facing and the direction to the attacker. The front had
10,982 blocks (24.7%), 2,894 dodges and 2,844 parries. Behind had 104 blocks (1.7%), 56
dodges and 50 parries. Position readings can be stale. Use the observed direction for each
attempt and the profile probability only for missing positions or later simulated swings.
No observed hit or block decision is forced on a candidate.

For enemies with usable HP and a final kill, 48,258 damage batches removed 50,024 more
HP than displayed. Compare two consecutive HP readings when only one side dealt damage,
there was no intervening heal, every hit was nonlethal and the difference was positive
and no greater than one point per hit. Only assign the measured difference. Mixed batches,
missing readings and larger discrepancies remain unexplained. The test preserves full
killing blow amounts and never fits starting HP to the final damage total.

Of 4,494 deaths, the correction recovered 454 exact times and lost 14 previous matches.
There were 4,221 exact, 55 early and 218 unreached deaths. Whole pulls reproducing every
death increased from 559 to 726 of 890 complete pulls. At level 49, 596 of 968 eligible pulls
reproduced every death. These checks use recorded player hits, so they measure accounting
accuracy. The following tests generate the player's damage.

### Recorded character and casts

The 9 December Zul'Farrak export with the intact backup had 12 complete pulls and 61 enemies
in 17 matched pulls. The comparison uses 300 trials per pull and identical seeds. Observed
damage was 41,771. Each row retains the changes above it. The first row already includes
the HP correction. The old archive without that correction predicted 39,240.

| Simulation inputs | Total damage error | Mean absolute damage error per pull |
|---|---:|---:|
| Average facing, armor and hit size, first switches only | −2,578 | 324 |
| Recorded direction | −1,143 | 242 |
| Recorded defender armor where available | −969 | 255 |
| Individual enemy base hits where available | −1,005 | 254 |
| Later melee target switches | −849 | 241 |

Facing explains most of the aggregate improvement. On pull 49, 32 of 55 swings came from
behind versus the previous 14% assumption. Armor improved the aggregate but worsened the
average absolute error. The final simulation predicted 40,922 damage (2.0% low). Mean
absolute error divided by mean observed damage was 6.93%. The equivalent error in modeled
threat was 6.36%. Threat here uses the game's modeled multipliers, without independent
evidence of aggro changes. On the fixed-lifetime control across all 17 pulls, melee damage
was 57,232 against 57,039 with 7.5% typical error per pull.

Mean absolute enemy death-time error fell from 1.76 to 1.54 seconds and last-kill error from
1.59 to 0.90 seconds. Mean signed error increased from +0.80 to +1.16 seconds. Replaying
the logged Touch of the Grave and Hammer of Wrath hits separately reduced the absolute
errors to 1.48 and 0.65 seconds but predicted 40,681 damage. This conditional test supplies
damage from the log and cannot validate a future proc or execute. Those spells accounted
for 266,574 and 17,896 displayed damage respectively across all recorded dungeon pulls.

### Extreme armor and a second dungeon

Seven Ghamoo-ra records had 1,037,000 armor. The uncapped formula left a simulated enemy
alive after 300 seconds. Across three sessions, 145 normal unblocked white hits with no
absorption or resistance dealt 25.08% of base in total. All 145 were within one point of
base divided by four. The two Vault Warder records above 10,000 armor had no qualifying
white hits. Cap armor reduction at 75% for attacks in either direction.

The 12 December Blackfathom Deeps export had 14 complete pulls and 20 enemies. Only a
later level 49 sheet was available for the comparison with the level 48 run. Across 300
trials per pull the simulation predicted 2,275 damage against 1,963 observed, with 7.74
seconds mean absolute death-time error. Supplying the two omitted abilities reduced that
error to 1.88 seconds and predicted 1,796 damage. This is a sensitivity test using a different
sheet. It does not establish accuracy for low-level solo encounters.

### Live pack table checks

The builders start with the cumulative formula order. They compare total damage per completed
pull before modeled threat per second, priced for mana spent, then damage per second.
The existing 2% maximum survival trade still applies. As a judgement use an 8% decision
margin for reversing a choice on survival alone, then for distinguishing net threat and damage
rates. This rounds up the 7.5% melee error and the 6.93% and 6.36% errors above. It is not
a confidence bound. The Blackfathom projection cannot validate this margin on a different
character. Require agreement across two sets of four paired trials per shape, at least two
sessions and the cumulative minimum weight. A change must also beat the incumbent across
every qualifying pull, weighted by level, with 40 fresh paired trials per pull.

The level 49 snapshot 152 build used the following samples. The first stage samples 24
durations per group. The gear builder samples blocks over 40 trials per shape using the
accepted priority. The block samples include the Light's Fury pool at each block. Incoming
spells compete for the same pool. The model still evaluates marginal gear stats with the
rate formula, so a disagreement over a stat is not resolved by the block sample alone.

| Pack | Eligible | Exact | Sessions | Weighted | Simulated blocks |
|---|---:|---:|---:|---:|---:|
| One | 138 | 81 | 12 | 5.80 | 1,893 |
| Two to four | 377 | 260 | 15 | 56.80 | 9,610 |
| Five or more | 328 | 196 | 14 | 56.01 | 29,672 |

Both sample batches proposed adding Consecration on a single attacker. The independent
comparison across 81 pulls rejected that change. Net TPS subtracts the cumulative mana
price (2.21 threat per mana here) times net mana spent per second.

| Single attacker with Fury prepaid | Damage taken | Mana spent | TPS | Net TPS | DPS |
|---|---:|---:|---:|---:|---:|
| Judgement, Swift Judgement, Holy Shield, Holy Strike, refresh Fury | 116.9 | 258 | 327.1 | 282.5 | 108.3 |
| Same priority followed by Consecration | 115.8 | 660 | 378.6 | 258.8 | 123.5 |

The survival difference was under 1%. The extra 402 mana reduced net threat by 8.4%.
A separate set of 40 trials per pull with a different seed range gave 283.7 versus 258.8
net TPS. Both larger packs retained their original order and reserve. All four cumulative
checks and the three finite HP removal checks passed. The generated rotation table for
snapshot 152 matched the installed table byte for byte. The boss band retains the formula
order. The new table builders have not been verified in game.

## Enemy health and kill timing, 13 December 2026

### Recorded events

`pipeline/enemy_health.py` checked 32 distinct current and archived log sessions, 23 with dungeon
pulls. The 1,146 pulls contained 4,901 enemy records. Of those, 17 lacked a stable positive maximum
HP, 363 lacked a final killing blow and 27 had multiple killing blows. For the remaining 4,494,
772 kills came after the character's last exchange. Continue collecting damage and healing on known
targets for at most the configured five-second gap, stopping at the next selected pull.

Advanced damage suffix field 0 is the hit, field 2 is excess damage, negative on a nonlethal hit.
Count SWING_DAMAGE once and ignore its LANDED copy. For SPELL_HEAL and SPELL_PERIODIC_HEAL,
subtract field 2 (overheal) from field 0. The archive contained 583 positive heals on 230 targets.
With healing, total effective damage less healing equalled maximum HP on 3,276 kills, up from
3,162 without healing. It was within 5% on 4,290. Use maximum HP as the starting estimate.
Some enemies enter damaged or have missing events. A pull boundary supplies no evidence of a kill.

The simulator schedules death when cumulative external damage reaches maximum HP less player
damage plus effective healing. It revises that time after each player hit and heal. A direct
chronological sum agreed with the scheduler on all 4,494 timelines. Recorded damage reached
the threshold at the observed kill on 3,781, earlier on 38 and never on 675. Only 559 of 890
complete pulls reproduced every death, up from 515 without healing. This is an accounting check
using actual hits, not a forecast. Multiplying only player hits by 1.10 as a sensitivity test on
the 3,819 timelines reaching the threshold moved 2,329 deaths earlier by 1,968 enemy seconds
in total. There were 620 recorded swings strictly between the two kill times.

### Generated player damage

`enemy_health.py --inputs` with the 9 December Zul'Farrak export, intact SavedVariables and
`--runs 300` used the character at the time. It retained the recorded casts, party hits,
movement windows and incoming attack schedules. Of 17 matched pulls, 12 had complete records
for 61 enemies. Include all 12 here even though only four reproduced every death from logged hits.
Compare each enemy's mean simulated death time with its observed kill.

| Model | Mean signed error (s) | Mean absolute error (s) | Last kill absolute error per pull (s) | Damage taken | Mean absolute damage error per pull |
|---|---:|---:|---:|---:|---:|
| No heals or switches before a kill | +1.86 | 5.25 | 1.09 | 37,983 | 400 |
| Effective heals and first melee target switches | +0.80 | 1.76 | 1.59 | 39,240 | 323 |

Observed damage was 41,771. The revised simulation underestimated it by 6.1%. The first model
left Lava Spout Totems and Greater Healing Wards alive while the player attacked other targets.
Replay each first white attack target change when the target is alive. Cancel heals from a dead
identified source and cap each heal at maximum HP. The changes reduced individual timing errors
but increased the last-kill error. These comparisons still use recorded party behavior and cannot
establish accuracy for a different group or predict which target a party would attack next.

### Paired gear and priority trials

For level 49, 968 pulls met the cumulative level and duration criteria. Use only the 458 where
every kill time was reproduced, with at least two sessions per selection. Using the level 49
sword and shield sheet (snapshot 152), `gear_comparison.py --exposure --runs 40` compared
every such pull at the cumulative priority with identical starting mana fractions and random
seeds. The second column of each pair adds the rate model's 20 attack power step. These are
level-weighted simulations including non-melee hits, not observed item effects.

| Group | Accepted / eligible | Sessions | Weighted pulls | Seconds | Swings | Total damage taken per pull |
|---|---:|---:|---:|---:|---:|---:|
| One attacker | 65 / 138 | 12 | 5.05 | 12.723 / 12.656 | 5.381 / 5.358 | 134.098 / 133.851 |
| Two to four | 211 / 377 | 15 | 48.24 | 30.920 / 30.873 | 26.995 / 26.956 | 1,577.807 / 1,576.739 |
| Five or more | 135 / 328 | 14 | 41.72 | 55.661 / 55.560 | 75.795 / 75.668 | 4,035.617 / 4,031.719 |
| Boss band | 47 / 125 | 13 | 13.65 | 42.407 / 42.348 | 35.919 / 35.858 | 2,898.499 / 2,894.688 |

The default melee comparison with `--sample-blocks --runs 40` uses 24 duration samples per
band. The table gives 100 times the change in log(HP / total melee damage) for the rate model
and the finite HP simulation. It excludes spell damage taken, set healing and stacking HP.
The rate control uses a fixed duration and average enemy count, so the differences include
roster, timing, mana and block effects as well as the effect of earlier kills.

| Item stat | Added | One | Two to four | Five or more | Boss band |
|---|---:|---:|---:|---:|---:|
| Stamina | 10 | +3.613 / +3.613 | +3.613 / +3.613 | +3.613 / +3.613 | +3.613 / +3.613 |
| Defense | 5 | +1.504 / +1.876 | +1.505 / +1.640 | +1.498 / +1.640 | +1.389 / +1.551 |
| Armor | 100 | +1.724 / +2.238 | +1.804 / +1.952 | +1.756 / +1.800 | +1.690 / +1.661 |
| Spell power | 10 | +0.456 / +1.524 | +0.323 / +1.014 | +0.259 / +0.782 | +0.293 / +0.461 |
| Attack power | 20 | +0.000 / +0.093 | +0.000 / +0.134 | +0.000 / +0.124 | +0.000 / +0.192 |
| Strength | 10 | +0.314 / +0.414 | +0.366 / +0.419 | +0.347 / +0.358 | +0.291 / +0.391 |
| Agility | 10 | +1.341 / +0.905 | +1.353 / +1.502 | +1.324 / +1.427 | +1.255 / +1.335 |
| Hit (1%) | 1 | +0.148 / +0.000 | +0.000 / +0.000 | +0.000 / +0.000 | +0.000 / +0.000 |
| Expertise (1%) | 1 | +0.297 / +0.810 | +0.205 / +0.592 | +0.164 / +0.352 | +0.186 / +0.245 |
| Crit (1%) | 1 | +0.124 / +0.152 | +0.088 / +0.289 | +0.070 / +0.241 | +0.080 / +0.162 |
| Dodge (1%) | 1 | +1.638 / +2.393 | +1.605 / +1.512 | +1.599 / +1.742 | +1.497 / +1.522 |
| Parry (1%) | 1 | +1.638 / +2.428 | +1.605 / +1.571 | +1.599 / +1.801 | +1.497 / +1.519 |
| Block (1%) | 1 | +0.891 / +1.992 | +0.752 / +0.715 | +0.781 / +1.164 | +0.641 / +0.817 |
| Block value | 10 | +8.385 / +8.643 | +9.255 / +6.948 | +8.719 / +5.705 | +7.510 / +4.999 |
| Intellect | 10 | +0.025 / +0.033 | +0.018 / +0.858 | +0.014 / +1.102 | +0.016 / +1.083 |
| Spirit | 10 | +0.000 / +0.000 | +0.000 / +0.064 | +0.000 / +0.090 | +0.000 / +0.045 |
| MP5 | 5 | +0.000 / +0.000 | +0.000 / +0.294 | +0.000 / +0.436 | +0.000 / +0.599 |
| Spell crit (1%) | 1 | +0.124 / +0.143 | +0.088 / +0.258 | +0.070 / +0.179 | +0.080 / +0.139 |

The attack power gains are below the 2% comparison tolerance. Neither this sheet nor the
historical replay establishes new live weights. Keep the additive addon scores and order unchanged.

### Gear and cast priorities together

In two sessions 20 of 22 two-to-four attacker pulls containing Krol'dok Brute qualified
(12.13 weighted). The offline search compared 544 combinations on 24 samples with 10 paired
trials each, Bulwark ready, no rival specified. With seeds 0 and 100000 it selected the equipped
gear (1,626 and 1,634 damage) over Smelting Pants (1,726 and 1,730), and allowed Bulwark from
11.8 seconds. The two searches disagreed on the order of lower priority abilities. The optional
spell removal check passed on both. Without Bulwark available, the separate 136-combination
search at seed 0 selected the equipped gear at 2,256 damage.

The seed 0 example starts with Seal of Fury paid, then Judgement, Swift Judgement, Holy Shield,
Holy Strike, Consecration, Judgement, Holy Shield, Consecration and Templar's Bulwark.
Each omission below keeps the remaining priorities. Omitting Seal of Fury tests only its refresh.

| Omitted | Taken | Seconds | Swings | TPS | DPS |
|---|---:|---:|---:|---:|---:|
| None | 1626.0 | 34.36 | 23.5 | 440.83 | 139.74 |
| Judgement | 1630.2 | 34.88 | 23.8 | 407.94 | 130.17 |
| Swift Judgement | 1639.3 | 34.49 | 23.6 | 427.79 | 135.97 |
| Holy Shield | 1850.6 | 35.14 | 24.0 | 367.29 | 120.15 |
| Holy Strike | 1668.6 | 34.63 | 23.7 | 414.48 | 133.69 |
| Consecration | 1632.7 | 35.65 | 24.2 | 334.33 | 108.25 |
| Templar's Bulwark | 2246.3 | 34.14 | 23.4 | 458.25 | 144.66 |
| Seal of Fury | 1642.1 | 34.51 | 23.6 | 435.35 | 137.97 |

Removing Consecration prolonged the pull by about 1.3 seconds at both seeds. Its small effect
on total damage taken changed sign between searches. Shorter fights can also change shield
uptime and mana refunds. A shorter fight alone does not prove a survival gain.

## Shield events, mana and joint search, 13 December 2026

### Shield accounting

`pipeline/shield_audit.py` read 32 unique current and archived logs from 7 November through 13 December.
The parser rejected zero lines. On incoming damage, the absorber's GUID starts at index 9 for melee
and 12 for spells in the zero-based event row. Its spell name and amount are five and seven fields later.
The shield's aura row gives the granted or remaining pool. Subtract each attributed absorption from the
latest grant and compare the remainder with the removal row. Reset at native session boundaries.

- Templar's Bulwark (1311015) granted the caster's maximum HP on 109 of 109 casts. The pool balanced
  on all 109 removals. One depleted and all 108 with a balance ended within 0.2 seconds of 8 seconds.
  It absorbed 84,110 melee and 23,256 other damage. The shortest cast interval was 239.992 seconds.
  Snapshot 152 gives a 300 second base cooldown and no global cooldown. Sacred Duty rank 2 removes
  60 seconds of cooldown and 10 seconds of Forbearance. The adjusted tooltip reads 4 minutes,
  50 seconds of Forbearance and 99 mana.
- Light's Fury (1310927) had 17,494 grants. All 13,140 removals with a tracked pool balanced when
  a refresh replaced the pool. Of 499 nonempty removals, 493 were within 0.2 seconds of 10 seconds.
  It absorbed 156,570 melee and 30,846 other damage. In 282 pairs of one row for each shield at the
  same time from the same attacker and attack type, Light's Fury came first in every pair.
  Timestamps do not uniquely identify simultaneous attacks.
- The Seal of Fury tooltip gives a shield equal to 100% of damage with a shield equipped. Pair each
  grant with the most recent unused landed seal hit within 100 ms. That window is a judgement.
  From the 5 December tuning onward, damage-weighted grants were 99.9% of damage in The Hinterlands
  (935 pairs), 94.8% in Krol'dok Stronghold (2,192), 90.6% in Zul'Farrak (396), 83.8% in Uldaman
  (869), 79.4% in Blackfathom Deeps (353) and 73.3% in Wailing Caverns (815).
  Against level 21 targets in Wailing Caverns they were 69.1% on both 9 and 11 December
  (223 and 230 pairs). The exact scaling formula is unknown.

Replays use earlier pulls of the same zone and target level, falling back to the tooltip. The cumulative
comparison weights both grant and damage totals by character level after the tuning date. Among 968
eligible historical pulls the 1, 2-4, 5+ and boss samples contained 28, 907, 1,848 and 410 current-rule
pairs. The resulting shares were 90.6%, 93.2%, 92.4% and 85.6%. Do not apply those shares to the older
half-strength seal. A pre-tuning replay has no calibrated share.

### Replay against observed damage

Zul'Farrak, intact level 47 snapshot 2, 17 pulls, 300 runs each. The log supplies non-melee damage after
mitigation with both shield amounts restored, at the hit time. Melee outcomes remain simulated. The
recorded cast supplies maximum HP for Bulwark. The starting Righteous Fury state stays fixed during
each pull, even though it changed in two pulls.

| Measure | Observed | Simulated | Bias | Absolute error across pulls | Simulated variation |
|---|---:|---:|---:|---:|---:|
| Melee taken | 57,039 | 55,217 | -3.2% | 8.3% | 7.7% |
| Melee on three Bulwark pulls | 19,151 | 19,324 | +0.9% | 2.5% | 6.4% |
| Melee on remaining 14 | 37,888 | 35,893 | -5.3% | 11.3% | 8.3% |
| Light's Fury, all schools | 6,288 | 6,497 | +3.3% | 9.4% | 8.7% |
| Bulwark, all schools | 3,166 | 2,816 | -11.1% | 11.1% | 14.0% |
| Shield Specialization refunds | 109 | 111 | +1.4% | 10.6% | 14.5% |
| Ending mana | 8,809 | 8,800 | -0.1% | 10.0% | 13.4% |

With the tooltip alone, melee error was 8.9% and Light's Fury bias +12.6%. The earlier baseline below
used only melee absorbs without Bulwark. The ending mana reference now deducts the effective spell cost
where a final player cast has a matching rule. More blocks than observed (262 against 244) and dodges
(54 against 43) remain sources of error.

### Mana evidence

All 4,451 Shield Specialization energizes with readable caps returned 4% of maximum mana within one
point including overflow. None of 4,375 within-session intervals was shorter than 2.95 seconds.
The tooltip's three-second cooldown and the measured four percent determine the expected return before
capping. Do not count overflow as usable mana. For 38 Bulwark casts followed within 250 ms by a lower
reading at the same cap without an intervening energize, the drop was 90% of the native cost rounded
to two decimals. This supports the 99 mana spellbook cost against 110 native. The window can include
passive regeneration. Use rank costs from the spellbook where available.

Replacing rolled block refunds with recorded net gains brought the Zul'Farrak ending mana error to 4.5%.
That check holds timing, caps and overflow effects of the original refunds fixed. A separate projection
of the 11 December Wailing Caverns run used the current level 49 sheet on 33 level 48 pulls, 100 runs
each. Ending mana error was 6.7% with rolled refunds and 1.5% with recorded returns. Light's Fury was
3.5% low in total and melee damage 3.9% low with 31.5% absolute error. The original snapshot 73 is
slimmed, so the projection cannot verify costs on that original sheet.

The save contained 27 affordability probes, none capped or failed. Twenty-two pulls did not align.
Of 645 sample rows, 414 were unaligned, 130 lacked readings, 80 were near a change, three were
changing and 18 had a nearby balance. Holy Light ranks 1042, 3472 and 10328 had 18/0, 16/2 and
13/5 covered/short readings respectively. Righteous Fury 25780 had 17/1. There were no conflicts.
These are nearby readings. They do not establish the hidden mana balance or justify new live reserve rules.

### Joint comparison

Krol'dok Brute, 2-4 attackers. The level 49 comparison included 22 pulls in two sessions with weight
13.3, 390 paired seal grants and 24 fight shapes. Each shape used 12 paired runs for each of 544
combinations. The candidates were two loadouts, 68 Fury priorities and four Bulwark choices including
holding it. The character began with Fury already paid. No rival threat rate was assumed. The search
compared the equipped items with Smelting Pants. The cloak's movement speed and resistances could not
be scored by this comparison.

| Scenario | Incoming damage/s | Threat/s | Damage/s | Mean block refund | Mean end mana |
|---|---:|---:|---:|---:|---:|
| Bulwark available, seed 0 | 56.08 | 483.98 | 155.40 | 473.4 | 131.4 |
| Bulwark available, seed 100000 | 56.25 | 485.35 | 155.75 | 475.0 | 135.1 |
| Bulwark unavailable, seed 0 | 76.67 | 505.74 | 161.94 | 452.7 | 108.5 |

Both seeds selected the equipped gear with Holy Shield mana reserved and Bulwark eligible from 12.9 s.
That time is the start of an eight-second window centered on the historical median duration.
It is one of three tested times. It does not establish when to spend a four-minute cooldown across pulls.
The order after Holy Shield varied. In the seed 0 example the first casts were Judgement, Swift
Judgement, Holy Shield, Consecration and Holy Strike. These are offline results. No live order changed.

## Gear and replay checks, 13 December 2026

Snapshot 152 at level 49. The archive held 32 sessions. The cumulative filter kept 968 pulls.
The pack bands had 138, 377 and 328 pulls (weights 13.0, 77.7 and 91.3).
The boss band had 125 (weight 26.5), including 66 with adds, 36 with different pull and kill boundaries
and one without a confirmed kill. Only 22 were clean single-boss kills. Of six boss pulls at enemy level
44 or higher, only one Overseer Mugg kill met that definition. Rejoining the 9 December backup's pulls to
the current sheet after matching snapshot dates and hashes scored 17 Zul'Farrak pulls at median enemy level
45. Gahz'rilla's kill and pull ended apart. Its gear comparison stays separate from clean boss estimates.

### Item stat changes

Each cell gives the unadjusted rate estimate / event simulation for 100 times the change in log(HP / melee
damage per second). Higher means longer survival. Each band used 24 equally weighted shapes from the history.
Each stat used 200 runs per shape with common seeds across swaps. The rate model allocates casts by mana
and the event model follows the cumulative order. Both keep the average living count for the full shape.
The comparison excludes non-melee damage, stacking health and set healing. A value here is a model
comparison, not a measured effect of equipping an item.

| Added | 1 attacker | 2-4 attackers | 5+ attackers | Boss encounters |
|---|---:|---:|---:|---:|
| 10 Stamina | +3.613 / +3.613 | +3.613 / +3.613 | +3.613 / +3.613 | +3.613 / +3.613 |
| 5 Defense | +2.899 / +3.185 | +1.441 / +1.563 | +1.752 / +1.801 | +1.452 / +1.591 |
| 100 Armor | +3.217 / +2.096 | +1.803 / +1.854 | +2.141 / +1.992 | +1.833 / +1.942 |
| 10 Spell power | +1.300 / +1.311 | +0.325 / +0.500 | +0.392 / +0.470 | +0.356 / +0.476 |
| 20 Attack power | +0.000 / +0.000 | +0.000 / +0.000 | +0.000 / +0.000 | +0.000 / +0.000 |
| 10 Strength | +1.121 / +0.310 | +0.354 / +0.345 | +0.582 / +0.456 | +0.381 / +0.377 |
| 10 Agility | +2.430 / +2.355 | +1.303 / +1.387 | +1.551 / +1.443 | +1.303 / +1.371 |
| 1 Hit (1%) | +0.000 / +0.000 | +0.000 / +0.000 | +0.000 / +0.000 | +0.011 / +0.004 |
| 1 Expertise (1%) | +0.824 / +1.037 | +0.207 / +0.449 | +0.249 / +0.349 | +0.227 / +0.412 |
| 1 Crit (1%) | +0.352 / +0.329 | +0.088 / +0.127 | +0.107 / +0.132 | +0.097 / +0.181 |
| 1 Dodge (1%) | +2.947 / +3.031 | +1.540 / +1.565 | +1.827 / +1.861 | +1.550 / +1.634 |
| 1 Parry (1%) | +2.947 / +3.039 | +1.540 / +1.585 | +1.827 / +1.848 | +1.550 / +1.652 |
| 1 Block (1%) | +2.650 / +2.840 | +0.697 / +0.854 | +1.115 / +1.241 | +0.756 / +0.882 |
| 10 Block value | +15.638 / +4.486 | +9.648 / +9.284 | +12.268 / +7.821 | +10.399 / +9.842 |
| 10 Intellect | +0.072 / +0.219 | +0.018 / +0.045 | +0.022 / +0.962 | +0.020 / +0.128 |
| 10 Spirit | +0.000 / +0.021 | +0.000 / +0.030 | +0.000 / +0.128 | +0.000 / +0.003 |
| 5 MP5 | +0.000 / +0.044 | +0.000 / +0.159 | +0.000 / +0.620 | +0.000 / +0.043 |
| 1 Spell crit (1%) | +0.352 / +0.329 | +0.088 / +0.127 | +0.107 / +0.132 | +0.097 / +0.181 |

The rate model subtracted block value from one fixed swing. In the event simulation a weak swing can
already be fully blocked or absorbed. Retribution Aura requires damage left after both, as measured
on 663 damaging and 211 fully stopped swings below. Gear scoring samples the amount before block and
the available Light's Fury pool from the event simulation. At each armor and block value it averages
the positive remainder and counts the share above zero. It adds back the baseline absorbed amount
because the rate model already deducts seal absorption. This holds the pool fixed per swing. A full
replay also changes how much of that pool reaches the next swing.

The pack calculation sampled 40 runs per shape (2,604 / 9,763 / 26,411 blocks). Adding 10 block value
then gave 3.23 / 9.31 / 6.17 survival points and -0.78% / -0.39% / -2.65% threat. The 200-run event
comparison gave 4.49 / 9.28 / 7.82 and -0.73% / -0.37% / -2.81%. The block approximation still
underestimates survival in the first and last bands. A repeated 20-run event comparison gave
4.33 / 9.33 / 7.87. Do not extrapolate the correction to a boss from these packs.

Mana remains unresolved. In the boss band 10 Intellect gave +2.35% threat by rate and +0.24% by events.
The difference depends on cast timing and which spells the budget buys. The two models also disagree
on Spirit and MP5. Check against the mana probes before changing the spending rules.

### Crusader and melee damage

The archive supplied 3,226 recorded lifetimes for 356 names. Of those names 299 met the 15 second
threshold from the single-target threat comparison below. The client separately checks classification.
The level-weighted median includes time spent alive while the group attacks another enemy. Missing
deaths are excluded. The estimate can be based on one kill and does not measure remaining health.

With the intact 9 December snapshot 2, 300 replays of each Zul'Farrak pull gave the following results.
Variation is the mean absolute distance of each simulated outcome from the mean of all the other runs
of that pull, summed across pulls and divided by total logged damage. It estimates the spread expected
even if the model were correct. It cannot be subtracted from absolute error to estimate bias.

| Pulls | Logged melee | Simulated | Bias | Absolute error | Variation |
|---|---:|---:|---:|---:|---:|
| All 17 | 57,039 | 57,689 | +1.1% | 12.2% | 7.9% |
| 3 with Templar's Bulwark | 19,151 | 21,784 | +13.7% | 13.7% | 7.0% |
| 14 without it | 37,888 | 35,905 | -5.2% | 11.4% | 8.3% |

This baseline omitted Bulwark and used aggregate absorbs on swing lines. Opposite errors partly cancel
in the total. Without Bulwark, Light's Fury absorbed 3,927 simulated against 4,496 logged. Over all
17 pulls the simulator produced 262 blocks against 244 and 54 dodges against 43. These discrepancies
do not justify scaling all incoming damage by a constant.

## Ability values and fight conditions behind the ability orders, 13 December 2026

Level 49, 67 spell power, 429 attack power. Counts are from all 31 combat logs (1,530 pulls) unless a line
says otherwise.

Spell miss. The formulas give Consecration and Holy Shield 34.5% miss against an enemy 5 levels above. The
newest export at the time (two Stranglethorn Vale pulls against level 54 elites) supplied that enemy, and every
order built from it undervalued both spells by about a third. In the dungeon logs near the character's level
Consecration missed 0 to 3% (3 of 4,666 in Krol'dok Stronghold, 13 of 2,384 in Uldaman, 0 of 3,611 on
8 December) and Holy Shield missed 5 of about 2,000 hits. The one log with 10% Consecration misses (508 of
5,044) is Blackfathom Deeps and Shadowfang Keep on 12 November.

Formula against log per hit at 67 spell power, 73 pulls from 12 and 13 December: Judgement of Fury 125 by
formula against 131 logged with crits and misses (5% low); Consecration 20.9 per tick against 18.6 (12% high);
Holy Shield 112.8 per block against 95.1 over 290 hits (19% high).

Swings aimed at the tank in Zul'Farrak, Krol'dok Stronghold, Uldaman, The Drowned City and Atal'Byzal: 0.45 per
second from 1 attacker (17 pulls), 0.88 from 2-4 (93 pulls), 1.41 from 5+ (125 pulls), 0.84 on boss pulls (12).
Enemies are alive for 81% of a 2-4 pull and 67% of a 5+ pull on average, so each living enemy swings every 2.2,
2.7 and 2.9 s. Median swing before armor: about 250 in Zul'Farrak (enemy level 45, character 47), 240 in
Krol'dok Stronghold, 115 in The Drowned City. Share of swings from behind: 0.07, 0.10 and 0.15.

Mana carried between pulls: over 904 consecutive pulls the next pull's starting mana rises 0.53 for each unit
left at the end of the one before (0.89 when the gap is under 20 s, 0.42 at 20 to 45 s, 0.20 at 45 to 90 s,
0 beyond).

Threat per mana with enemies 2 levels below, 250 per swing and those swing rates, from dropping one ability
out of the full rotation over 48 recorded fight shapes per band at full mana (1 attacker / 2-4 / 5+ / boss
pulls): both Judgements 8.1 / 7.0 / 4.4 / 6.7; Holy Shield 8.2 / 28 / 34 / 17.5, and 59 to 71% of all prevented
damage; Consecration 1.5 / 4.3 / 6.8 / 1.65; Consecration rank 1 in place of rank 3 saves mana at
1.5 / 4.4 / 6.7 / 1.65, the same rate, and rank 2 is worse than both. Reordering the same abilities moves threat
by under 1% in every band. The Crusader opener changes single-target threat by -1% in fights under 8 s, +6% at
8 to 15 s and +13 to 16% from 15 s, for 115 to 145 mana.

Casting less at low mana. Spirit regeneration outside the 5 s after a cast is 17.4 mana per second. Starting
at 15% and 30% mana on 5+ attackers, Holy Shield with rank 3 Consecration alone gave 445 and 487 threat per
second against 416 and 461 for casting everything, with more prevention and about half the mana spent. On 2-4
attackers it gave 322 and 365 against 357 and 400. Holy Shield alone gained mana in both bands (191 and 536 per
pull) at 282 and 362 threat per second. A rank 1 Consecration fallback at those mana levels lost 3 to 10% threat
and up to 37% of prevention.

Not measured: the player's level in logs before the first addon snapshot (estimated from enemy levels),
Hammer of Wrath's value, and how much threat is enough to hold a target against a party.

Holy Strike on 5+ attackers and the damage-taken limit. Model result, 5+ band of the refresh at 640d361 (328
pulls, weight 91, 24 fight shapes, 68 orders). The least-damage order takes 73.99 per second. Judgement, Swift
Judgement, Holy Shield, Seal of Fury, Consecration takes 75.34 (+1.8%) for 498.8 threat per second. The same
order with Holy Strike after Holy Shield takes 75.78 (+2.4%) for 516.5 threat per second: 0.6% more damage for
3.5% more threat. The difference comes from pulls that start low on mana (4 of the 24 shapes start under 30%),
where a 15 mana Holy Strike sometimes delays a 135 mana Holy Shield. With every shape started at full mana the
order with Holy Strike takes less damage than the one without (74.61 against 74.83). The pull simulator's melee
damage taken is 12.3% off per pull against Zul'Farrak, so 0.6% between two orders is a tie. Only spells with a
readable shortage can hold mana for Holy Shield in game, because mana is hidden in a dungeon; in the model,
allowing Holy Strike and Judgement only while Holy Shield is affordable changed damage taken by 0.3 to 0.7% and
threat by 0.4 to 2% on the four bands (staged history, snapshot 147), which is also inside the error, so the
addon is unchanged.

## The two fight engines against the logs, and the report sections on the pull simulator, 13 December 2026

Both engines replayed recorded pulls with the recorded casts. Mean error of modeled threat per pull against
the log:

| Run | Pulls | `model/pull_sim.py` | `encounter_trials.py` |
|---|---:|---:|---:|
| Zul'Farrak, snapshot 123 | 9 | 3.5% | 8.3% (21.1% counting its simulated deaths; it has no healer) |
| Blackfathom Deeps, snapshot 129 | 13 | 7.1% | 13.9% |
| Wailing Caverns, snapshot 129 | 33 | 8.4% | 22.5% |

Ending mana was off by 49 to 96 per pull in the pull simulator and by 238 to 367 in `encounter_trials.py`.
`encounter_trials.py`, `dungeon_trials.py` and `adaptive_rotation.py` were removed on this evidence.

"Dungeon alternatives" from `pull_alternatives.py`, 30 runs per plan:

| Run | Plan | Combat threat/s | Elapsed threat/s | vs recorded | Extra drinking (s) |
|---|---|---:|---:|---:|---:|
| Zul'Farrak, 9 pulls, 1 stretch | Your recorded casts | 431.1 | 271.9 | - | 0.0 |
| | Group picks | 431.1 | 270.8 | -1.0 ± 1.9 | 2.9 |
| | Mana-matched picks | 439.4 | 277.1 | +5.2 ± 2.3 | 0.0 |
| Wailing Caverns, 33 pulls, 6 stretches | Your recorded casts | 399.1 | 111.6 | - | 0.0 |
| | Group picks | 465.3 | 128.6 | +17.0 ± 1.1 | 39.7 |
| | Mana-matched picks | 413.5 | 115.6 | +4.0 ± 0.7 | 0.0 |

In Zul'Farrak (level 47 enemies at level 48) the groups' picks gain 4% to 23% threat pull by pull when each
pull opens at its recorded mana, and nothing once the mana they spend is carried to the next pull. In Wailing
Caverns (level 20 enemies) mana is not the limit and the gain stays.

## Talent tools compared before talent_optimizer.py was removed, 13 December 2026

`talent_optimizer.py` (recorded pulls, six talents) and `talent_path.py --nearby 2`
(fights of 1, 2 and 4 enemies at the export's median pull) ranked the same 626
builds on the Zul'Farrak export (snapshot 123, level 48, 0/27/12) and the same
690 builds on the Blackfathom Deeps and Wailing Caverns exports (snapshot 129,
level 49, 0/28/12). Both spend the first extra point on Iron Creed and take
Shieldsworn at the first budget that reaches it (three extra points). Shieldsworn's
threat gain per second: Zul'Farrak +160 in the optimizer against +148 here,
Blackfathom Deeps +99 against +89, Wailing Caverns +115 against +79 to +80.
The Zul'Farrak threat picks are the same at four of five budgets. The picks
differ in the filler points (Toughness, Anticipation, Deflection), which are
worth under 1 damage per second in either tool, and in Wailing Caverns'
defense picks at 43 to 45 points, where this tool finds a build without
Shieldsworn that takes 0.2 damage per second less. The saved build takes
0.55 damage per second there, so that pick rests on little damage.

With the prerequisite check and item-armor Toughness (4,172 of the armor), the
order of points to 60 on the Zul'Farrak export is unchanged and each build's
value moves by at most 0.3 Stamina.

## Mana thresholds and Swift Judgement, 13 December 2026

The [proposed mana checks](model/hidden-mana.md) use level 49 snapshot 135
prices. I tested how much information the thresholds would provide if every
spell reported affordability correctly. I used the five native files starting
on 12 December at 15:22:09, 17:09:02, 23:00:29, 23:19:48 and 23:52:15 local
time. They contributed 201, 406, 130, 297 and 181 observations respectively.

Using `parse_combatlog.iter_events`, keep SPELL_CAST_SUCCESS within a saved
pull's start and stop times inclusive. Match both source and advanced block
owner to the player, require mana type 0 at index 10 and read current mana at
index 11 (zero-based). Include spell IDs 20922, 20116, 26573, 20927, 20356,
20421, 20271, 5569, 20307 and 1310994. Count each event once, including
simultaneous casts. Use the balance on the event without subtracting the cast.
These are samples of possible balances, not reconstructed decision times.
The native cost field for 20922 was 320 on all 176 events. The exercise
uses a fixed 288 for that rank from the snapshot, regardless of historical
discounts, level or gear.

For each balance, choose the highest Consecration rank leaving 135 for Holy
Shield, or skip. Ignore timing, targets and plan limits. The exact answer
changes at 257, 347 and 423. The existing unrestricted hidden-mana rule
with ideal usability takes Rank 3 at 288 or above, Rank 1 at 212–287 and
skips below 212. The other rows use the highest affordable probe cost as
the available budget, starting with 122, 135, 153, 212 and 288 plus the
Holy Light costs shown. Zero is the default if none are affordable.

| Rule | Same as exact budget | Would spend the reserve | Lower rank or skipped unnecessarily |
|---|---:|---:|---:|
| Existing unrestricted rule | 1,132 | 83 | 0 |
| Require coverage, add 465 | 1,155 | 0 | 60 |
| Add 365 and 465 | 1,185 | 0 | 30 |
| Add 275, 365 and 465 | 1,190 | 0 | 25 |

Of 209 balances below 465, the three extra checks matched 184. They
skipped ten casts at 257–274, selected Rank 1 four times at 347–364 and
Rank 2 eleven times at 423–464. Zero reserve violations follow from the
assumed lower bound. This does not validate the API or measure the effect
on threat. Successful casts underrepresent times when nothing was affordable.

Of 136 balances below 288, 62 were below 153, 42 were 153–219 and 32
were 220–287. In pull 353, the native balances at Wisdom, Judgement and
Holy Strike were 239, 157 and 90. The recorded sequence does not show
which suggestion was displayed or guarantee a return between spells.

I also checked all 13 local native files for this player's SPELL_AURA_APPLIED
of Judgement of Wisdom within 0.5 s either side of Swift Judgement success.
Six applications matched the same target, one for 20186 and five for 20354.
Four had the same timestamp, one followed by 12 ms and one by 16 ms.
Each had exactly one player Judgement success of either kind within 0.5 s
of application, Swift 1310994 with native cost zero. This establishes examples
of application, without estimating its success rate.

## Selected target aggro losses, 12 December 2026

Replaying all 100 retained threat records over their full sample ranges
reproduced the stored counts of 1,941 numeric readings and two tanking
losses. Both were in Dustwallow Marsh. Pull 236 had 1,407 threat at
39.788 and 41.681 seconds. Pull 242 had zero at both 0 and 12.112 seconds
and is classified as uncertain. Snapshot 118's dungeon windows had no
same-target losses. The staged 0.5.59 mock showed one positive and one
uncertain loss during combat and after leaving combat. The readings
bound the time of each flag change without identifying its cause.

## Threat changes between samples, 12 December 2026

The 100 retained threat histories contained 1,941 numeric player threat
samples. These histories stop on restricted fields and do not establish
whether the party tanking flags were readable independently.

The staged 0.5.58 mock used snapshot 118's exported spell rules and
the Wisdom hold setup. With one simulated party member, the addon
recommended Holy Strike in Save mana mode at nine seconds. After a
threat situation event, the next decision at 9.1 seconds recommended
Seal of Fury in Recover threat mode. The player's tanking flag was false,
the party member's was true and the player threat amount was hidden.
The accuracy report counted one pull using both flags. An unchanged
tanking notification preserved the earlier trend sample in a separate
test. The decision times were supplied by the mock. Client notification
timing and flag availability remain unverified.

## Threat recovery with hidden amounts, 12 December 2026

The staged 0.5.57 Lua mock used the snapshot 118 Hold scenario and
exported spell rules below. After Wisdom and Judgement, it recommended
Holy Strike. On a new target, both numerical threat values were hidden.
The player tanking flag was false. With the second party member's flag
true the recommendation changed to Seal of Fury with Recover threat.
False, missing and hidden party flags produced no recovery warning.
No ratio or lead forecast was generated from the hidden values.

Tests also covered zero player threat, missing or hidden player flags,
an unaccepted hold when the target changes or the panel closes, and
replacement by Seal of Light. The client has yet to confirm whether
both flags remain readable when the numeric values are hidden.

## Wisdom hold through a health reset, 12 December 2026

The staged 0.5.56 Lua mock used snapshot 118's generated seal grid and
spell rules. The mock's default spell IDs differ from the character's,
so the test explicitly supplied the exported Fury, Wisdom and Judgement
rules. A drop from 6,200 to 6,000 target health over two seconds gave
60 seconds remaining. At 50% starting mana without Fury, the live grid
recommended Hold. After Wisdom and Judgement the mock had 780 of 2,000
mana. It recommended Holy Strike through a heal to 6,100 and a subsequent
drop to 5,900. At 1,000 mana it recommended Fury. After the debuff
expired, another 60-second estimate on the same GUID did not repeat
Wisdom. Separate tests cover target changes, stale suggestions, threat
recovery and the five-second exit.

The hold requires a readable target GUID and a Wisdom cast within half
a second of the suggestion. After a health reset, the addon can use
the last remaining-time estimate for up to three seconds. The test
assumed readable mana and threat. Client behavior remains unverified.

## Wisdom returns near the mana cap, 12 December 2026

The 27 native sessions contained 240 Seal of Wisdom returns for 12,168
mana and 429 Judgement of Wisdom returns for 15,691 mana, restricted
to player-sourced energizes on the player. No overflow was reported.
These readings cannot validate the cap behavior directly.

With 20 mana missing after a cast, a 50% chance of returning 40 mana
gives an expected gross return of 20 and an expected retained return of
10. For Holy Strike the model shares one landing roll and assumes
independent Seal and Judgement returns on a hit. Direct enumeration of
the four outcomes matched 11,616 combinations of probabilities, landing
rates, return scales and remaining mana space. Judgement of Fury uses
the adjacent integer return counts around its fitted mean.

The simulator tracks one mean balance between casts. It does not carry
the complete distribution of balances into the next cast. Melee income
is continuous, with other income credited first when measuring how
much Wisdom mana fits. All 80 snapshot 118 seal scenarios were unchanged.
The equipped 60-second Wisdom gear comparison returned and retained
1,410 mana at 50% starting mana and ended with 82 mana.

## Consecration first-tick coverage, 12 December 2026

All 21 isolated multi-target casts from the Wisdom comparison damaged
every judged enemy 900 to 1,100 ms after cast success. One cast also
had damage at 28 ms. The timing window excludes that earlier event,
which could be the previous cast's final tick. Target matching uses the
player's spell events and distinct enemy GUIDs with Judgement of Wisdom
active at cast time. The cache stores counts without enemy identifiers.

Of the 49 single-judged casts, 44 damaged the judged enemy and 22 of
these had a return. Two casts had a miss on that enemy, including one
with a return. Three lacked a matching tick and had no return. The
80 ms return window precedes tick observation, so filtering for damage
would discard a recorded return. Tick evidence cannot establish enemy
position at cast time. The original training counts are unchanged.

Fresh extraction and backfilling the previous cache gave identical
session records for all 27 available logs.

## Consecration and multiple Judgements of Wisdom, 12 December 2026

Four of 27 native log sessions contained 21 isolated Consecration casts
with multiple active Judgements of Wisdom. Six casts had more than one
return. The comparison assumes one independent roll per judged enemy,
with each probability fitted from earlier sessions using single-target
Consecration observations. The cast and the following 80 ms include the
return timestamps. Another candidate within 80 ms on either side excludes
the cast.

| Judged enemies | Casts | Predicted casts with returns | Observed | Predicted returns | Observed |
|---:|---:|---:|---:|---:|---:|
| 2 | 16 | 11.8 | 13 | 15.5 | 16 |
| 3 | 3 | 2.6 | 3 | 4.3 | 6 |
| 4 | 2 | 1.8 | 2 | 3.6 | 4 |

Active debuffs do not establish range or the cause of each energize.
The live seal plan remains single-target. Both a fresh scan and a cache
backfill preserved all 60 grouped training rows. These extra casts only
contribute to the separate comparison in `wisdom-validation.md`.

## Consecration rank on paired hints, 12 December 2026

The staged 0.5.55 mock loaded snapshot 118 and supplied a paired
Judgement and Rank 1 Consecration hint with SHIFT. Judgement succeeded
first. The test changed the next hint to Rank 2 and supplied a Rank 2
success 250 ms later. Both `/fpl rotation reads` and the accuracy report
retained Rank 1 for the original pair and Rank 2 for the later hint and
cast. The spell ID comparison against the original pair was false.
The reverse-order test recorded a matching Consecration cast first.
The client has yet to record this comparison. A reported modifier
identifies the suggestion, not a physical key press.

## Mana for adjacent Judgements, 12 December 2026

Blackfathom Deeps snapshot 118 contained 17 adjacent Judgement or Swift
Judgement casts within half a second of Holy Strike, Holy Shield or
Consecration. Two followed the first replay failure on pull 8. For the
other 15 pairs, both the native and replay balances before the first
cast covered both payments and the timed reserve. Four pairs required
353 mana for Judgement and Consecration plus 135 for Holy Shield. The
lowest recorded margin among those four was 534 mana. The fifth
Consecration pair used free Swift Judgement with Holy Shield more than
five seconds away.

The check uses matched, adjacent instant casts in native order and counts
each cast once. It excludes gains between the two payments. It measures
the budget for the recorded sequence without inferring simultaneous key
presses, active highlights, hidden mana availability or a sustain plan's
additional reserve.

## Holy Shield reserve after reload, 12 December 2026

The staged 0.5.54 Lua mock used the snapshot 118 spell prices, button 1
and an empty Holy Shield cast history. With 360 mana, eight seconds left
on Holy Shield allowed full Consecration. Five seconds left selected
Rank 2 with CTRL. At 260 mana with Holy Shield ready the macro showed
SHIFT for Rank 1. When mana was hidden, the plan limited casts to Rank 1
and Rank 2 reported insufficient mana, the mock chose Holy Shield.
Rank 1 plus Holy Shield costs 257, above the 212 cost of Rank 2.

Two staged sweeps covered 0 through 499 mana, cooldowns of 0, 5, 5.001
and 8 seconds and three rank limits (full, 2, 1). The 6,000 readable
cases matched the highest affordable permitted rank after the reserve.
In 6,000 hidden cases the mock exposed only spell usability. No chosen
rank plus reserve reached the price of a rank that reported insufficient
mana. This cannot guarantee the reserve when no such shortage is visible.
The sweeps checked the button's shown state and modifier. They do not
verify the client display or availability of cooldown fields in combat.

## Recovery timing across a full schedule, 12 December 2026

The performance report replays a recorded schedule when the first issue
is an instant cast the native balance covered but replay could not pay.
The comparisons preserve measured cast durations, gain ordering and the
original cast times. The error calculation uses only matched balances
through the first issue across all scenarios. Each scenario also shows
its own first issue, including failures after the original shortfall.

On Blackfathom Deeps snapshot 118, pull 8, the same 27 prepayment
balances through Holy Shield at 64.859 seconds gave the following results.

| Recovery | Mean absolute error (mana) | Mana before Holy Shield | First issue |
|---|---:|---:|---|
| Continuous | 13.14 | 104.8 | Holy Shield |
| 0.5 s | 5.61 | 127.4 | Holy Shield |
| 1 s | 4.92 | 136.7 | Holy Strike at 66.534 seconds |
| 2 s | 9.39 | 173.9 | None |

The logged balance was 152 mana. A successful replay alone does not
establish the recovery schedule. The live planner still uses continuous
recovery.

## Mana gap before Holy Shield, 12 December 2026

All 13 isolated Holy Shield payments with spell ID 20927 and native
cost 150 showed a drop of 135. Snapshots 55, 73, 79 and 118 contributed
4, 6, 2 and 1 observations respectively. The earlier three runs provide
corroboration without changing the single-recording discount rule.

On snapshot 118 performance pull 8, at 64.859 seconds the player had
152 mana before Holy Shield and replay had 104.8. Four uncapped payment
intervals longer than five seconds added 49.3 to the native minus replay
gap. Twenty shorter intervals accounted for -2.1. The gap was already
47.8 before Judgement at 64.074 seconds. The largest increase was 21.0
between Holy Strike at 55.924 and Judgement, including a logged return
of 87 mana. This measures where balances diverged. It cannot distinguish
regeneration timing from unlogged gains or errors in earlier costs.

The report uses changes in the gap at paired payment boundaries up to
the affected cast. Opening differences, duplicate payment timestamps and
intervals lacking comparable readings remain in the other column.

## Discounts at aura interval boundaries, 12 December 2026

Snapshot 118 yielded 24 isolated payment samples using
`mana_order.untied_costs`. The reading after a cast must arrive within
100 ms with the same mana pool and no intervening cast or logged gain.
For a given recording, spell ID and native cost, the spellbook cost must
match at least two samples and a strict majority of them.

| Spell | Native | Measured | Samples |
|---|---:|---:|---:|
| Judgement | 72 | 65 | 8 |
| Consecration | 320 | 288 | 5 |
| Seal of Fury | 140 | 126 | 4 |
| Holy Strike | 17 | 15 | 4 |
| Seal of the Crusader | 125 | 112 | 2 |
| Holy Shield | 150 | 135 | 1 |

Holding out each pull in turn, the other pulls supported 21 corrected
costs. All 21 matched the withheld drops. Summed absolute error across
the 24 samples fell from 321 to 41 mana. The remaining three used native
costs. This checks the payment estimate on isolated samples within one
recording. It does not measure regeneration between readings.

Using the full recording, three interval starts followed Judgement.
Each estimated balance rose by seven mana. Geilhast's two-attacker
interval started at 67.7% and the two intervals on trash pull 12 at
91.7% and 67.0%. The generated scores and report remained byte-identical.

## Mana and duration of aura intervals, 12 December 2026

In Blackfathom Deeps snapshot 118, two trash attackers were active for
27.324, 0.492 and 15.426 seconds across two pulls. Their estimated starting
mana percentages were 80.5%, 91.4% and 66.7%. The shortest interval
contributed 1.14% of the two-attacker time. Geilhast's two- and
three-attacker intervals started at an estimated 67.3% and 71.9% mana,
compared with 99.5% at pull start. The score table was byte-identical
after recalculation. This sample had no balanced trash scores because
healing and absorbs covered incoming damage.

With the tracked `tests/test_encounter_scores.py` inputs, two attackers and
one incoming swing per second, a one-second interval at 90% starting mana
valued Retribution Aura at 32.66 Stamina equivalents. A 39-second interval
at 10% gave 44.79. Equal weighting produced 38.72. Weighting by elapsed
time gave 44.48, matching the independent weighted mean.

The last player mana sample at or before the interval start is usable for
one second. If the latest reading was a cast before the boundary, the
estimate subtracts its native cost. Discounts and gains between readings
can change actual mana. A missing cost or stale sample uses pull-opening
mana. Each attacker count still uses a pooled swing rate and damage mix.

## Trash aura scores by attacker count, 12 December 2026

The staged 0.5.53 mock loaded Blackfathom Deeps snapshot 118. During a
single pull the 2-4 rotation stayed active while the number of attackers
dropped from four to three to two. Speed mode used the group estimate
for four (Retribution Aura +11.09 DPS), then +20.37 DPS for three
(13 swings in 8.377 seconds) and +12.75 DPS for two (42 swings in
43.242 seconds). The estimates use the group's damage mix and the
opening mana of each pull. They assume contact through death or last
contact. Survival mode found no positive reduction in net damage on this
trash sample. The separate Geilhast mock still selected Devotion Aura
at three and two attackers in Survival mode. Live switching remains
unverified.

## Consecration macro border, 12 December 2026

The staged 0.5.52 package loaded snapshot 118 in the Lua mock. Button 1
reported a macro with spell ID 20922. The border was shown for full rank,
SHIFT (26573), CTRL (20116) and full rank again. Stopping the animation
left the border shown. Clearing the recommendation hid its parent frame.
A separate test replaced the macro with Holy Shield and checked that the
button could still glow without the macro border. The mock checks frame
state. The border's appearance on the Forever client remains unverified.

0.5.60 removed the border. The macro button gets the regular highlight alone.

## Trash attacker overlap, 12 December 2026

In Wailing Caverns snapshot 73, pull 36, the first Deviate Shambler died
at 15.278 seconds. The next first appeared at 16.289 seconds. This pull
had two distinct attackers and a peak of one active attacker.

The gear model divides total attacker seconds by total pull seconds across
the group. The following replays cover the 2-4 attacker group. Adjusting
the swing interval preserved the combined incoming swing rate in each case.

| Snapshot | Mean active | Peak | Seconds with multiple attackers | Old count | New count | Swings/s |
|---|---:|---:|---:|---:|---:|---:|
| 55 | 1.99 | 4 | 5.295 / 11.526 | 4 | 2 | 0.521 |
| 73 | 1.48 | 4 | 28.743 / 84.906 | 3 | 1 | 0.777 |
| 79 | 1.36 | 2 | 8.825 / 24.690 | 2 | 1 | 0.648 |
| 118 | 1.77 | 3 | 51.619 / 78.134 | 2 | 2 | 0.845 |

Activity starts at first contact and ends at death or last contact. This
estimates overlap without measuring distance or continuous engagement.
Missing or zero-length intervals leave the whole group on the distinct
count estimate. Snapshot 118 produced byte-identical gear score data.
The live rotation still chooses its profile from combat observations.

## Overlapping attackers, 12 December 2026

The snapshot 118 Geilhast pull included four distinct attackers. One
Muckdweller first appeared at 72.234 seconds, after the kill at 28.345.
The rounded time-weighted count was two. The combined incoming swing
rate was preserved when changing the full-pull model from four attackers
to two. At equal starting mana percentage the revised model estimated
+6.99 damage/s for Might and +6.69 for Wisdom, with +13.64 and +22.86
threat/s respectively. These replace the four-attacker estimates below.

The staged 0.5.51 mock used the two-attacker interval (3.0 seconds, five
swings) and three-attacker interval (15.308 seconds, 34 swings) for Survival.
Devotion Aura prevented an estimated 0.70 and 1.03 damage/s respectively.
Four attackers used the normal pack fallback. The intervals assume enemies
remain active between first contact and death or last contact. They do not
measure proximity or prove continuous melee range. The timed Consecration
replay already uses individual engagement intervals.

## Combat aura selection with adds, 12 December 2026

The staged 0.5.50 mock used snapshot 118 scores with a simulated Geilhast
encounter and three adds. The 2–4 rotation stayed active. Survival selected
Devotion Aura, with 0.24 modeled damage prevented per second. Speed used
Retribution Aura at +11.75 modeled damage per second. When the attacker
count fell to three, Speed returned to the generic pack score of +11.09.
The boss-specific values come from one four-attacker pull. Live switching
and the actual damage difference remain unverified.

## Gear scores for boss pulls with adds, 12 December 2026

Snapshot 118 originally modeled Geilhast with two attackers over four
pulls. Splitting that group produced three single-boss pulls with a median
duration of 26.1 seconds and one four-attacker pull lasting 101.3 seconds.
At the same starting mana percentage, the model estimated +7.35 damage/s
for Might and +1.17 for Wisdom on the three kills. On the longer pull it
estimated +6.92 for Might and +13.37 for Wisdom. One pull cannot establish
a general rule for boss fights with adds. Absorbs and healing covered the
single-boss group's modeled incoming damage, so it has no survival weights.

The 0.5.49 staged mock returned both variants for `/fpl gear damage geilhast`
and only the longer pull for `/fpl gear damage geilhast with adds`. Both
damage sets retained the equipped gear.

## Single-boss timing samples, 12 December 2026

Across Wailing Caverns snapshots 55 and 73 and Blackfathom Deeps snapshots
79 and 118, 28 of 55 boss pulls had a single attacker and ended within
half a second of a confirmed kill. Another 23 had multiple attackers and
four single-attacker pulls ended more than half a second from the kill.
The half-second allowance matches the addon's count interval. It is a
selection rule, not a measured server delay.

Snapshot 118 native pull 7 ran for 101.30 seconds, including 72.96 seconds
after Geilhast died. The full replay keeps all four Geilhast pulls.
With the three single-boss samples, the median duration changed from
27.76 to 26.08 seconds and the shared priority's median net mana spend
changed from 1,339.79 to 1,102.46. The objective simulations are separate.
At full starting mana the shorter duration raised modeled Speed spending
from 1,265 to 1,292 and Sustain from 767 to 794. The generated data changed
only for Geilhast.

## Remaining attackers after a boss, 12 December 2026

The 0.5.48 staged mock enabled the optional encounter events and loaded
snapshot 118. The profile changed from Ghamoo-ra to two to four attackers
and then one attacker. Reading the mock save through the PC report gave
`1 attacker after Ghamoo-ra`, peak two, final one. The encounter events
and the timing of the remaining threat readings still need a client check.

## Instance changes and named bosses, 12 December 2026

The 0.5.47 staged mock used snapshot 118 with the same Ghamoo-ra target
name and creature ID through two simulated transfers. Before and during
combat it selected Ghamoo-ra in Blackfathom Deeps, Single boss in Wailing
Caverns and Ghamoo-ra on return. Separate tests covered a hidden instance
name after entering the world, a player with a boss name, and inventory
counts without weights from the other dungeon. No live transfer was tested.

## Selecting priorities with input delays, 12 December 2026

Snapshot 118 yielded 576 orders and reserve combinations per profile.
With each pull excluded in turn, both orders were selected on the other
pulls and tested at the same gap. Combat calibration remained shared.
All 14 comparisons had legal schedules at each gap.

| Profile | Held-out threat at 250 ms | Held-out threat at 500 ms | Prevention targets met at 500 ms, baseline → reordered | Median ending mana change at 500 ms |
|---|---:|---:|---:|---:|
| Geilhast | +1.9% | +2.0% | 4 → 3 | +0.3 |
| Ghamoo-ra | +1.2% | −1.1% | 4 → 4 | +58.5 |
| Single trash | 0.0% | −7.0% | 3 → 4 | +147.5 |
| Two to four attackers | 0.0% | 0.0% | 2 → 2 | 0.0 |

At 500 ms the single trash order gained 1.6% threat when selected and
evaluated on the same four pulls. The held-out loss argues against adopting
that order for threat. Check another run before changing the live order.

## Priority cast spacing, 12 December 2026

The snapshot 118 rotation comparison repeated the selected shared priority
on 14 Blackfathom Deeps pulls. With 500 ms between priority starts, threat
changed by −0.3% on Geilhast, −1.0% on Ghamoo-ra, −4.3% on single trash
and −0.2% on two to four attackers. Single trash lost two casts with a
median gain of 32.5 ending mana. Geilhast lost 16.2 modeled prevention.
All four profiles still met the recorded total prevention target at 250
and 500 ms. The generated rotation table matched the installed table.
The gaps are scenarios. Recorded cast spacing includes deliberate waits
and cooldowns and cannot directly measure input delay.

## Native cast spacing, 12 December 2026

Across 75 pulls from Wailing Caverns snapshots 55 and 73 and Blackfathom
Deeps snapshots 79 and 118, the native logs contained 282 adjacent intervals
between Judgement and Holy Shield, Holy Strike or Consecration in either
order. Of these, 48 were at most 500 ms and 44 were 501 to 1,000 ms.
Swift Judgement had 68 intervals, with 22 and 24 in the respective ranges.
All 228 intervals between the three global cooldown abilities exceeded
one second. The shortest was 1,282 ms. These are adjacent intervals,
so two can share one cast. The logs predate paired cast diagnostics.

The staged 0.5.46 mock saved a 750 ms delay between Holy Shield and
Judgement. The PC accuracy report classified it as a later cast. The
client still needs to confirm the timing of actual paired recommendations.

## Paired cast observations, 12 December 2026

The 0.5.45 staged mock displayed Judgement plus Holy Shield on a synthetic
profile with snapshot 118 prices. Holy Shield succeeded first. Judgement
followed 125 ms later after a display refresh. The mock wrote SavedVariables
and the PC reader recovered the profile, order and 125 ms interval. The
timing measures client success events. It cannot establish keypress timing
or whether missing events indicate failed casts. No live pair was measured.

## Paired spell priority, 12 December 2026

In the 0.5.44 staged mock, the snapshot 118 order for five or more attackers
kept Judgement alone when mana was hidden and Consecration came before Holy
Shield. The two-to-four order paired Judgement with Holy Shield. The Geilhast
order held the global cooldown for a usable Hammer of Wrath and paired Holy
Shield when Hammer was unavailable. These tests supplied the exported spell
rules, including Swift Judgement off the global cooldown, and simulated
usability. They do not verify live combat restrictions.

## Paid pairs with hidden mana, 12 December 2026

The 0.5.43 staged mock used snapshot 118 spell IDs and prices in place of
the mock's default spellbook. With hidden mana and simulated usable spells,
Consecration at 288 covered Judgement at 65 plus either Holy Shield at 135
or Holy Strike at 15. It could not cover Judgement plus itself. A separate
test with Rank 1 at 122 and Holy Shield due required 322 mana of coverage
in either order. Hidden fields, a price mismatch or a missing explicit
mana flag prevented the paid pair. The mock supplies fixed cost fields and
usability flags. Check for `pair_mana=covered` in a live pull before treating
this as confirmed client behavior.

## Consecration after learning a rank, 12 December 2026

The 0.5.42 staged mock used snapshot 118 and an explicit Rank 3 macro.
The normal press matched Rank 3. After simulating a learned Rank 4 without
an updated cost, the panel state flagged the fixed Rank 3 ending. Removing
the rank number restored the match. With a Rank 2 limit and a 135 mana
shield reserve, a separate mock selected Rank 2 at 500 mana, Rank 1 at 260
and skipped Consecration at 200. No live rank change was observed.

## Consecration shortcut conflicts, 12 December 2026

The 0.5.41 staged mock mapped 1 to a named left-click button and detected
Shift+1 bound to Action Page 1 and Ctrl+1 to Pet Action Button 1. The panel
test used a main bar button and changed bindings during a paired Judgement
and Consecration recommendation. Both conflicts produced a click hint.
An unbound combination, a left click on the same button and unreadable
bindings retained the normal modifier hint. The mock cannot establish
which bindings the live client exposes in combat or whether a click casts.

## Periodic spirit recovery, 12 December 2026

The replay option `spirit_period` credits one period of spirit immediately
after the five-second delay and repeats at that interval. An opening with
no remaining delay uses continuous recovery until a payment establishes
the next start. This scenario assumes each payment resets the timing.
The standard replay, search and live recommendations use continuous recovery.

Each cell is mean absolute error in mana on uncapped intervals longer
than five seconds. Selecting the lowest pooled error on the other three
runs chose 0.5 seconds in every case. That reduced error in two held-out
runs and increased it in two. These historical runs also informed the
choice of scenarios. They are not independent prospective tests.

| Run | Intervals | Continuous | 0.5 s | 1 s | 2 s |
|---|---:|---:|---:|---:|---:|
| Wailing Caverns, 9 December | 32 | 8.52 | 6.27 | 7.30 | 15.94 |
| Wailing Caverns, 11 December | 21 | 6.10 | 6.41 | 8.79 | 15.60 |
| Blackfathom Deeps, 11 December | 5 | 3.53 | 4.82 | 6.13 | 16.60 |
| Blackfathom Deeps, 12 December | 16 | 7.98 | 3.87 | 5.86 | 15.13 |

At 64.859 seconds on BFD pull 8, the four scenarios predicted 104.80,
127.36, 136.67 and 173.92 mana before Holy Shield. The log showed 152.
The one-second scenario covered the 135 cost but missed the next Holy
Strike by 10 mana. The two-second scenario covered both but had the
largest interval errors in every run.

## Mana after paid casts, 12 December 2026

Of the 32 pairs after five seconds below, 26 had an uncapped later reading
and a comparison cast in the same pull. The comparison uses the same spell
ID, logged cost and mana cap after a gap of at most five seconds between
payments. The first later reading must be within five seconds. Each drop
includes an adjustment for logged returns and passive regeneration.

Mean excess mana over the final span was +7.32 at payment and +7.52 at the
first later reading using the median comparison debit. All 12 differences
of at least +5 mana were still at least +5 at the next reading. Nine had
two or more comparison casts. This assumes the effective cost stayed
constant. A stale reading before payment could also produce this pattern.

On 12 December BFD pull 8, Judgement at 94.254 seconds showed +21.52 mana
at payment and +21.65 after 0.025 seconds. The earlier Judgement at 64.074
showed +0.61 and −0.58 over the final span and follow-up. Most of the excess
in that earlier window had already appeared around five seconds.

## Mana readings at paid casts, 12 December 2026

The four runs below use the same windows as the recovery check. Each pair
requires two distinct sample times before the next paid cast, on the same
side of five seconds as that cast. The earlier span ends at the last sample
before the cast. The final span ends at its prepayment reading. Both spans
exclude logged gains. Differences are observed minus predicted mana.

| Run | Pairs after 5 s | Mean earlier difference | Mean final difference | Positive final differences |
|---|---:|---:|---:|---:|
| Wailing Caverns, 9 December | 12 | +2.67 | +10.20 | 11 |
| Wailing Caverns, 11 December | 11 | +2.03 | +11.28 | 8 |
| Blackfathom Deeps, 11 December | 2 | +8.08 | +0.20 | 2 |
| Blackfathom Deeps, 12 December | 7 | +1.07 | +7.76 | 6 |

Across 32 pairs after five seconds, the earlier span averaged +2.44 mana
over 4.320 seconds and the final span averaged +9.41 over 0.596 seconds.
Across 392 pairs within five seconds, the corresponding differences were
−0.23 over 1.296 seconds and +0.21 over 0.535 seconds. A constant extra
rate alone would predict a larger gain over the longer span. The logs
do not show whether paid casts update a stale reading or trigger recovery.
Keep the current rate until those possibilities can be distinguished.

## Recovery around five seconds, 12 December 2026

The four level 48 runs below include 74 uncapped intervals measured after
payment without estimating a spell cost. The middle interval starts at the
last reading at or before five seconds and ends at the first reading after
five seconds. The final interval ends just before the next paid cast. Only
48 had a separate final interval. Values are mean observed minus predicted
mana after subtracting logged returns.

| Run | Intervals | Before | Middle | After | Positive final intervals |
|---|---:|---:|---:|---:|---:|
| Wailing Caverns, 9 December | 32 | −0.90 | +2.33 | +10.94 | 20/20 |
| Wailing Caverns, 11 December | 21 | −1.51 | −2.09 | +11.92 | 13/14 |
| Blackfathom Deeps, 11 December | 5 | −0.53 | +0.57 | +5.80 | 3/3 |
| Blackfathom Deeps, 12 December | 16 | −0.22 | +2.14 | +8.81 | 11/11 |

On 12 December BFD pull 8, Holy Strike at 55.924 seconds was followed by
a reading of 33 mana at 56.491. Mana rose from 40 at 59.811 to 71 at
61.311, yielding +20.79 mana in the middle interval. The final interval
added +1.01 after subtracting the 87 from Shield Specialization at 63.328.
The total was +22.16 including +0.36 before the middle interval. In other
intervals the middle difference was sometimes negative. Check the timing
of cast and noncast samples before attributing the difference to spirit.

## Timed Holy Shield reserve, 12 December 2026

The snapshot 118 Blackfathom Deeps report compared 39 recorded Consecration
payments before the first replay issue in each pull. Holy Shield was ready
or due within five seconds on 29. Releasing the reserve on the other ten
did not raise the affordable rank at the recorded balances. The replay and
native balances yielded the same rank on all 39 under this rule. This check
ignores profile limits and other reserves. It does not validate uncast spells.
On pull 8 at 64.859 seconds, the replay still showed 104.8 mana before Holy
Shield while the native balance was 152 and the modeled cost was 135.

## Party threat forecasts, 12 December 2026

All ten retained threat warnings through snapshot 118 predicted smaller
leads than observed. Mean error was −1,029.3 client threat units. The warning
ignores a growing lead by design. Those samples lack the starting lead and
signed trend needed for a paired comparison.

With simulated party readings and a constant target, the staged 0.5.40
addon saved 110 for the warning, 110 for the initial lead, 140 for the
signed trend and 360 for the observation three seconds later. No live
comparison of all three estimates was available.

## Consecration hint comparisons, 12 December 2026

The staged 0.5.39 mock on snapshot 118 used a forced rank 2 recommendation
and a simulated spell 20116 success. The pull recap reported CTRL, a matched
button and rank 2 cast. A separate paired-cast test recorded a full-rank
success against a rank 1 hint. The PC reader distinguished false, absent
and true comparisons in synthetic SavedVariables. No live cast comparison
was present through snapshot 118.

## Sustain reserve, 12 December 2026

At snapshot 118, the single-attacker 12-second simulation budgeted about 368
mana for the next pull. With that reserve on Consecration, the four measured
BFD profiles at four starting balances each retained at least 90% of their
corresponding Speed damage. A synthetic 125-mana case with a 50-mana reserve
reached only 144 of 208 damage and selected rank 1. These are modeled outcomes.
The rank limit alone cannot identify which rank the player can pay for.

## Opening mana forecasts, 12 December 2026

The staged 0.5.37 mock on snapshot 118 selected the 50% Sustain plan for
Ghamoo-ra. At the same forecast duration it saved 418.9 mana spent for that
plan and 1,189.2 for the full-mana plan. These are paired predictions only.
The live records through snapshot 118 predate this comparison.

## Starting mana for objectives, 12 December 2026

At snapshot 118's 2,033 mana capacity and 39.067 seconds for the 2–4 band,
the three-enemy Sustain simulations omitted Consecration at 25%, limited
it to rank 1 at 50% and rank 2 at 75%, and allowed full rank at 100%.
All four simulations retained at least 90% of the damage of the corresponding
Speed plan. These are model results for one character and duration. Actual
opening mana availability and cast choices still require in-game validation.

## Objective plan duration, 12 December 2026

For each native session, compare the observed pull length with the median
from the latest earlier session containing the same zone and encounter or
attacker band. Require at least two observations in that earlier session.
The fixed alternatives were 12 seconds for one attacker, 20 for two to four,
25 for five or more and 45 for named bosses. Across 279 eligible later
pulls in eight zones, mean absolute error was 12.39 seconds with the previous
median and 20.72 seconds with the fixed lengths. In Blackfathom Deeps the
ten eligible pulls averaged 15.32 and 17.16 seconds respectively.

This historical check uses native pull groups across levels. It tests the
duration estimate alone. The live generator also requires matching levels
and excludes failed policy simulations. The comparison cannot establish
damage gains or mana savings from the new orders.

## Consecration rank changes, 12 December 2026

The staged 0.5.34 mock on snapshot 118 reported slot 1 with normal rank 3,
CTRL rank 2 and SHIFT rank 1. Simulating rank 4 as the highest learned spell
while retaining the previous export kept all three highlights and withheld
the rank 4 highlight. The diagnostic flagged the explicit fallback. A separate
test with all four ranks exported verified that removing the explicit fallback
rank enabled the normal rank 4 highlight. The tests did not press keys in game.

## Alternative Iron Creed timing, 12 December 2026

The snapshot 118 Blackfathom Deeps report had 30 eligible physical swings
across eight pulls with comparable schedules. The alternative covered three
more swings on pull 9 and five more on pull 10. No eligible swing lost coverage.
At 2% the estimated reductions were 1.38 and 2.60 damage respectively. Pull 8
was excluded because the recorded replay could not pay for Holy Shield.
These estimates hold the incoming hits fixed and do not include changes in
blocking, absorption, healing or enemy survival.

## Iron Creed damage by attacker, 12 December 2026

Six native sessions had Iron Creed applications. For pulls meeting the parser
duration and attacker filters with readable windows and at least one application
or carry-in, the six-second timing check disagreed with the log on 497 damage.
That hit from Shadra landed 6.038 seconds after Holy Strike at the same
timestamp as the removal, earlier in event order.

Ten groups had at least two eligible swings in each state. The largest group
was Shadra in the Hinterlands at 4,548 armor. The mean damage-to-base ratio
on 10 crushing swings during Iron Creed was 1.977% below the ratio on 11
without it. At 5,660 armor, two swings during the buff and four without gave
1.961%. This supports the rank 1 tooltip on this opponent. The BFD sample
against a Blindlight Muckdweller had only two normal hits per state and gave
1.328%. Estimates ranged from 0.310% to 2.768% across the ten groups.
This comparison cannot isolate every other modifier or establish higher ranks.

## Iron Creed timing, 12 December 2026

In the 15:23 Blackfathom Deeps export, 13 of 14 pulls contained Holy Strike.
Each of 36 successful casts had one Iron Creed application within 1 ms.
The 31 applications with an observed removal lasted 5.991 to 6.020 seconds
with a 6.006 second median. The other five were active at pull end.

Across those 13 pulls the buff covered 196.912 of 490.028 seconds (40.2%),
but only 355 of 1,919 recorded incoming damage (18.5%). Six seconds after
each strike covered the same damage as the logged aura intervals. These
observations support the timing assumption for this run. They do not verify
damage reduction per rank or justify using time coverage as damage coverage.

## Inspiration armor, 12 December 2026

In the native session starting at 17:09, all four observed applications of
Inspiration with readings before and after the buff changed armor from 4,548
to 5,660 and back. Re-exporting snapshot 117 with only earlier snapshots
available selected snapshot 116 and recovered 4,548 armor. Including later
snapshots selected 118 with the same result. Only the generation time and
buff-independent armor entry differed from the percentage-based export.
All four applications used the same baseline, so they do not establish the
formula for other equipment.

## Macro hints and temporary buffs, 12 December 2026

The saved 18:51:44 pull using rotation snapshot 115 recorded a full-rank macro
highlight. This verifies macro recognition on the client. It does not establish
that the overlay was visible. The 0.5.33 mock switched the panel hint from
SHIFT to CTRL on a bar edit and cleared it when the macro disappeared.

Snapshots 117 and 118 captured Iron Creed spell 1311033. The aura and rank 1
talent text both report 2% damage reduction for six seconds. The rank-specific
threat multiplier is 1.1. Neither establishes the maximum rank's mitigation.
Snapshot 117 also had Windfury Totem rank 3 and Inspiration. Both exports
completed for the same 14 pulls. Dividing 5,660 armor by 1.25 yielded 4,528.
With identical equipped links and Agility, snapshot 118 without Inspiration
recorded 4,548. The percentage adjustment remains approximate by 20 armor in
this comparison. The installed snapshot 118 did not require this adjustment.

## Well Fed experience bonus, 12 December 2026

The snapshot 116 tooltip for spell 1249519 reported 20 attack power and 5%
experience from kills. The watcher exported 444 attack power as recorded and
424 after removing the food. A synthetic tooltip with an additional unknown
numeric bonus still stopped the export.

## Paying for a missing blessing, 12 December 2026

Snapshot 115 recorded costs of 70 mana for Kings, 62 for Might and 66 for Wisdom.
For the four single trash pulls in Blackfathom Deeps, the model predicted 912.32
ending mana with Wisdom, 823.56 with Kings and 815.56 with Might when casting
immediately before the pull. The comparison starts with the same absolute mana
and assumes extra capacity from Kings grants no immediate mana. It applies the
recorded average fraction of time outside the five-second rule and assumes the
global cooldown has cleared. Neither assumption measures exact pre-pull timing.
At equal starting mana percentages after buffing, Kings instead led Wisdom by
2.85 mana. These are estimates from the encounter model.

## Blessing comparisons, 12 December 2026

The Blackfathom Deeps model compared snapshot 110 with Kings active and 115 without
a blessing on the same 14 pulls. Both favored Might for damage against single trash,
packs and Geilhast, and Wisdom for damage against Ghamoo-ra. On snapshot 115 the
estimated changes from no blessing on Ghamoo-ra were +1.62 damage per second with
Wisdom, +0.99 with Kings and +0.57 with Might. These are model estimates. The
comparison assumes each pull starts after buffing at the same mana percentage.
It neither measures the cost of changing blessings between pulls nor predicts
the effect on other party members.

## Macro spell IDs, 12 December 2026

With a simulated macro action returning spell ID 20922 and subtype `spell`,
the 0.5.29 mock showed no glow for any of the three ranks. The 0.5.30 mock
resolved the action text to a separate macro index and showed SHIFT, CTRL and
the normal glow for ranks 1, 2 and 3 respectively. The macro used an explicit
rank 3 fallback. The tests also cover item macros and hidden action text.
The current live slot response and visible highlight still need confirmation.

## Spirit recovery sensitivity, 12 December 2026

The four level 48 runs below are the same ones used to choose these scenarios.
Each column gives mean absolute error in mana between native readings over five
seconds after payment. Each adjustment adds the indicated duration times the
pull's spirit rate once per interval. It leaves the five-second delay intact.

| Run | Intervals | No adjustment | 0.15 s | 0.35 s | 0.45 s |
|---|---:|---:|---:|---:|---:|
| Wailing Caverns, 9 December | 32 | 8.52 | 6.69 | 5.58 | 5.40 |
| Wailing Caverns, 11 December | 21 | 6.10 | 5.57 | 6.09 | 6.96 |
| Blackfathom Deeps, 11 December | 5 | 3.53 | 3.17 | 3.94 | 4.65 |
| Blackfathom Deeps, 12 December | 16 | 7.98 | 5.32 | 3.53 | 3.65 |

The 0.15 s scenario reduced error in 58 of 74 intervals. In a separate offline
replay of snapshot 114, applying the adjustment whenever recovery resumed
reduced mean absolute error across 212 cast balances through the first issue
in each pull from 3.41 to 2.32 mana. At 0.35 s the error was 1.49 mana but
pull 8 still had only 130.88 mana before Holy Shield. At 0.45 s the balance
reached 138.33, enough to pay, but two earlier runs had higher interval errors.
Check new sessions before applying any adjustment to the model.

## Spell affordability and expired buffs, 12 December 2026

Snapshot 114 no longer had Warchief's Blessing. All 14 matched Blackfathom Deeps
pulls had spell 16609 at the start in a party instance. The saved tooltip gave
10 mana per five seconds. Restoring that income raised the number of warning-free
replays from 11 to 13. The latest character sheet itself remains unbuffed.

For both snapshots 112 and 114 after correction, 180 of 181 comparable paid instant
casts agreed on mana eligibility. At 64.859 seconds in report pull 8, native mana
was 152 and replay mana was 104.8 against a Holy Shield cost of 135. Later samples
in that replay are excluded from eligibility checks. Reserving 135 mana yielded
the same highest affordable rank on all 39 comparable Consecrations. These checks
use recorded successes and cannot measure how often an unattempted spell was affordable.

## Action binding checks, 12 December 2026

In the staged 0.5.28 mock, `/fpl rotation check 1` displayed the configured
ACTIONBUTTON1 alongside a simulated EllesmereUI click override. Shift+1 and
Ctrl+1 resolved to separate page and pet commands. Other tests distinguished
an empty binding from hidden fields and API errors. These were simulated
commands. The actual live bindings remain unverified.

## Recovery after payment, 12 December 2026

This check uses native balances after the first payment, so it can compare earlier
runs even when the saved spellbook was slimmed. Positive differences count intervals
where recovery exceeded the prediction from the pull snapshot's regeneration rates.

| Export | Up to 5 s, intervals | Mean absolute error in mana | Over 5 s, positive / total | Mean absolute error in mana |
|---|---:|---:|---:|---:|
| Wailing Caverns, 9 December, 20:31 | 162 | 0.70 | 30 / 32 | 8.52 |
| Wailing Caverns, 11 December, 14:45 | 212 | 1.04 | 17 / 21 | 6.10 |
| Blackfathom Deeps, 11 December, 16:09 | 51 | 0.58 | 4 / 5 | 3.53 |
| Blackfathom Deeps, 12 December, 15:23 | 147 | 0.54 | 16 / 16 | 7.99 |

The level 47 Zul'Farrak run on 9 December had 7.16 mana mean absolute error even
within five seconds, including repeated gains of 29. It is excluded from the level
48 comparison. These checks do not identify a precise server tick or establish that
the five-second rule ends early.

## Regeneration between payments, 12 December 2026

Snapshot 110 recorded Divine Spirit and 20.625 mana per second of extra income outside
the five-second rule. The snapshots linked to the 14 Blackfathom Deeps pulls were 81,
84, 85, 89 and 95. They recorded 17.875 to 18.625 extra mana per second. Using these
readings reduced mean absolute error across 221 cast balances from 5.35 to 3.77 mana.
Mean native minus simulated balance changed from −1.44 to +3.55. The largest absolute
error increased from 35.19 to 47.77 mana. This comparison uses the same dungeon run.

In 163 comparable payment intervals of five seconds or less, the mean absolute difference
between residual and predicted recovery was 0.4 mana. All 16 longer intervals had positive
differences averaging 7.4 mana. They do not establish whether the difference comes from
tick timing, resource readings, costs or another effect. No fitted correction is applied.

## Holy Shield exhaustion and refund timing, 12 December 2026

In Blackfathom Deeps snapshot 110, report pull 9 recorded a Holy Shield application at
5.198 seconds, a drop to one charge at 7.724 and removal at 8.016. Expected charges
persisted longer and generated extra modeled refunds. Suppressing these extra returns
after early removal for matching casts reduced the largest gap from 76.8 to 34.0 mana.
This rule affects extra mana only. It does not replace simulated block damage or threat.

On the same 221 comparable balances across 14 pulls, mean absolute error fell from
6.76 to 5.35 mana. This is an in-sample comparison. Report pull 8's largest gap rose
from 16.4 to 35.2 mana. At 64.859 seconds the replay lacked 17.6 mana for Holy Shield.
The native sequence had enough mana. The timing of spirit regeneration remains unresolved.

## Consecration rank comparisons, 12 December 2026

The Blackfathom Deeps report for snapshot 110 counted 39 native Consecration successes,
all spell 20922 (Rank 3). Eleven pulls had a final cast eligible for both lower ranks.
In report pull 3, the final cast had 2.7 seconds remaining. Rank 2 preserved 76 more
ending mana for 48.3 less modeled threat. Rank 1 preserved 166 for 76.0 less threat.
The cast times, enemy lifetimes and other actions stayed fixed. The generated report
matched the existing report outside the added section.

## Holy Shield reserve checks, 12 December 2026

With 100 mana, a 45-mana shield and Consecration costs of 90, 55 and 30, both the
model and the mock selected Rank 2 when the shield was due in exactly five seconds.
At 5.001 seconds both selected full rank. A priority that reserved shield mana
throughout the pull selected Rank 2 even with nine seconds remaining.

With hidden mana, a shortage at 288 and a 135-mana reserve excluded the 212-mana
rank in the mock. The 122-mana rank stayed eligible when the client marked it usable.
A shortage at 212 also excluded that rank with the same reserve. Snapshots 109 and
110 recorded addon 0.5.24 and cannot verify this behavior.

## Pull recap and macro diagnostics, 12 December 2026

The 20 account-wide diagnostics retained at snapshot 108 all returned restricted current mana.
Eight included stance and spell affordability checks. All eight had readable forms, and two
recorded both sufficient and insufficient mana flags across individual checks. The other 12
lacked these fields. This does not establish the balance available for two simultaneous casts.

The 0.5.25 mock kept a peak count of two and a last count of one when the final nameplate
disappeared before combat ended. The staged package with snapshot 108 recorded SHIFT, CTRL
and full-rank glow requests on one recognized macro. These records identify the requested
highlight, without proving the user saw the overlay or pressed the key.

## Stacking Stamina and timed search, 12 December 2026

Snapshot 107 recorded 16 stacks of Ogre Dominance and a Stamina bonus of 16 on its tooltip.
Counting 256 Stamina instead caused the export to estimate 381 HP without external buffs.
A gear combination then produced negative HP. Applying the tooltip total once gave 4,341 HP,
and the gear comparison completed for three items. Snapshot 108 recorded addon 0.5.23.

On snapshot 106, the shared Ghamoo-ra priority averaged 436.2 modeled TPS. The timed search
initially returned 429.7. On pulls 6 and 14 a floating-point difference below 0.0000000001
excluded the shared priority from consideration. Comparing every tested priority using the
search's prevention tolerance gave 448.6 modeled TPS on Ghamoo-ra. All 14 Blackfathom Deeps
pulls met their separate prevention requirements. These are simulated results on recorded
encounters, not measured changes in player threat.

## Consecration macro button, 12 December 2026

With snapshot 106 data, the 0.5.24 package mock highlighted the same macro
button for spell IDs 26573 and 20116 with SHIFT and CTRL respectively.
The highest rank lit without a modifier label. The mock exposed the macro
body and returned no current spell ID. A combat test lit the macro beside
Judgement, retained it after Judgement and cleared it after Consecration.
Macro text visibility and the appearance of the overlay still need a client check.

## Hammer of Wrath by pull haste, 12 December 2026

The Wailing Caverns export for snapshot 73 has six matched Hammer starts and successes
without haste. The median duration was 1.004 seconds, ranging from 1.000 to 1.016.
At 15 percent haste, nine matched casts had a median of 0.875 seconds and a range
of 0.858 to 1.279. Blackfathom Deeps snapshot 106 had 13 matched hasted casts
with a median of 0.875 seconds and a range of 0.866 to 1.400. One more success
had no matched start. These measurements use the native events and exported pull
states. The slimmed snapshot 73 cannot support a full character replay.

The simulator uses 1.00 and 0.87 seconds for those two states when the saved tooltip
matches either duration. It keeps the tooltip for other or unknown states. A measured
start takes precedence in recorded replay, including delayed casts. Inferring a start
just before a pull assumes haste was unchanged at the pull boundary.

## Combined replay and opener checks, 12 December 2026

The 0.5.23 build used snapshot 106 and 14 matched Blackfathom Deeps pulls covering 510.9 seconds.
The mock carried an active Fury through a Ghamoo-ra pull at 50 percent mana. Before the pull,
raising mana to 55 percent changed the choice to Crusader in a controlled test with different
adjacent recommendations. A successful Crusader cast followed by hidden mana retained Judgement
on contact. These transitions have not been verified on the live client.

After the 17:37 refresh, the mock loaded the installed addon and both generated tables.
With no aura active it suggested Retribution Aura for Ghamoo-ra and Devotion Aura for Gelihast.
Both reminders persisted through the opening Judgement recommendation. With aura reads hidden,
the reminder cleared after a successful cast of the learned rank (10300 and 1032 respectively).
Neither case raised a mock error.

All 14 pulls had a 1.15 attack speed multiplier. Independent checks found that a 1.9-second weapon
interval became 1.652 seconds, and affected global cooldowns fell from 1.5 to 1.304 seconds.
The fitted rate of extra attacks did not change. The test did not cover an unbuffed Hammer of Wrath
alternative using a hasted tooltip.

Backfilling Wisdom pair diagnostics across 27 sessions preserved 981 isolated observations.
Of 24 close melee pairs, eight had Seal of Wisdom and 18 had Judgement of Wisdom. Two had both.
Five double returns had distinct timestamps. This does not establish independent rolls.
Snapshot 106 also showed Stoicism in tab 2 at (5020, 4530) with two ranks.

## Priority timing and target identity, 12 December 2026

Snapshot 105 records addon 0.5.21 loaded. The earlier outdoor pull at 17:08:45 returned plain cast and channel readings and restricted mana, health and combat buffs. No new dungeon evidence confirms the opener.

The 0.5.22 mock counted two distinct attackers when the selected enemy's threat was hidden but its victim was the player. A duplicate nameplate and party target counted once. With hidden identities the mock flagged uncertainty. The action display read seven cooldowns for seven spells and showed the same remaining time it used for eligibility.

A synthetic 30-second priority with a 1.3-second global cooldown produced 24 casts instead of 20. An independent comparison on snapshot 100 matched all 160 hasted and unhasted seal choices and stability flags. In a separate randomized replay, 1,431 valid schedules matched their simulated mana and threat within 0.000001. These tests concern deterministic priorities. The bounded search still uses a grid.

Across 650 held-out Wisdom opportunities in nine sessions, the prior's Brier score was 0.2502 and the fitted estimate's was 0.2529. Lower scores indicate smaller errors. The data do not establish a benefit from changing the prior. Of 48 landed Fury Judgements, 18 produced no return, 17 produced one and 13 produced two. The count of successes and the number of returns per success remain separate.

## Geilhast encounter times, 12 December 2026

Replaying 1,134 pulls with 4,743 enemy records recovered four isolated Gelihast lifetimes from successful Geilhast encounter ends. No other lifetime changed. The 13 November kill ended 0.71 seconds after the pull, outside the 0.1-second allowance. The 101.3-second pull on 12 December retained the unit death at about 28 seconds and did not count as an isolated kill.

The snapshot 100 table changed only for NPC 6243. The four qualifying kills give a median lifetime of 25.70 seconds. The packaged mock read four kills on targeting Gelihast and entering combat. Live display remains unverified.

## Opening mana estimates, 12 December 2026

In the packaged snapshot 100 Ghamoo-ra mock, six isolated kills supplied a median lifetime of 34.54 seconds. With 1,700 starting mana, the first two readings projected 733 remaining on Sustain and 307 on Speed. Repeating the mock with restricted mana produced no displayed balance. Both runs saved an opening Sustain cost of 970.18 mana and a profile estimate of 2,007.92. These forecasts have no paired client observations yet. A separate test with a known historical mana fraction checks that the two objective rates stay distinct.

## Consecration ranks, 12 December 2026

With Blackfathom Deeps snapshot 100, the 12-second single-attacker simulation estimates 1,230 ability damage for 370 mana with Sustain and 1,346 for 652 mana with Speed. Sustain selects Rank 1 for one attacker and the generic single boss, and full rank for both pack sizes. These are simulated casts. The packaged Lua mock resolved Rank 1 to spell 26573. A separate action bar test paired that rank with Judgement while leaving the full-rank button dark. The Forever client still needs to confirm rank-specific action IDs and the insufficient-mana flag in combat.

## Aura comparisons, 12 December 2026

The snapshot 98 Geilhast model failed to calculate finite survival time for the hypothetical +90 Nature resistance swap. The character had no Nature Resistance Aura. Scoring the remaining ranks separately preserved the learned +505 Devotion Aura and Retribution Aura comparisons. The snapshot 100 Blackfathom Deeps report estimates 0.40 less net damage per second with Devotion against Geilhast and 16.20 more damage and 55.40 more threat per second with Retribution. Against Ghamoo-ra healing and absorbs already cover the modeled incoming damage. Retribution still contributes an estimated 6.83 damage and 23.36 threat per second. These are player-only model differences from no aura.

## Mana at spell completion, 12 December 2026

Six retained forecasts matched pull diagnostics by start, snapshot and duration rounded to tenths. All six recorded hidden opening mana, current mana and target health for seal selection. All six recorded readable successful cast IDs and both hidden and readable nameplate threat results. None recorded the current cast or channel checks introduced in 0.5.15. Readable status means the client allowed the call, including a call returning no active cast.

Across 26 local log sessions, I paired consecutive global cooldown successes in each native pull using the snapshot 97 spellbook and excluded cast-time successors. After Seal of Wisdom, four of nine intervals with Warchief's Blessing recorded at pull start were below 1.475 seconds (1.300, 1.301, 1.330 and 1.399). None of the other 23 were below 1.475 seconds. The observed intervals support using the same 1.5 / 1.15 seconds as Seal of Fury with this buff. Pull-start buff presence does not prove continuous uptime.

In the 15:23 Blackfathom Deeps export for snapshot 97, seven of 14 matched pulls ended with a mana reading on a paid cast. Three were Hammer of Wrath. These readings precede payment. The historical comparison had four usable ending mana predictions with a mean absolute error of 352.6 mana. Across 26 log sessions, 932 of 1,134 pulls had both boundary readings after filtering. The historical dashboard had 69 Blackfathom Deeps predictions with mean absolute error 268.1 mana. These samples cover different fights and do not establish a change in forecast accuracy.

Charging Hammer of Wrath at success reduced the gap at 25.965 seconds on native pull 3 from 19.8 to 8.2 mana. On native pull 7 (report row 8), the gap grew from 9.3 mana at 55.924 seconds to 31.9 mana at 64.074 seconds. Replay was still 14.4 mana short for Holy Shield and 11.6 short for Holy Strike. Applying the Seal of Wisdom correction resolved the global cooldown conflict at 81.003 seconds. That pull remains excluded from consecutive schedules. The server regeneration interval is unresolved.

Carrying the remaining five-second delay between scheduled pulls changed modeled extra drinking from 5.8 to 5.3 seconds for report rows 1 through 7 and from 6.4 to 6.1 seconds for rows 9 through 11. Rows 13 and 14 required no extra drinking in either simulation. The comparison holds fight lengths fixed and assumes drinking restores 5% of maximum mana per second.

## Archive and dungeon alternatives, 12 December 2026

The local archive yielded 1,119 eligible pulls across 16 zones and 428 zone and NPC combinations. Verdan had 17 observations with 15 matched deaths or boss kills and a median contact-to-kill duration of 39.9 seconds. The Wailing Caverns historical baseline had 203 duration comparisons with mean absolute error 12.2 seconds, 154 ending mana comparisons with mean absolute error 242.2 mana and 45 target threat rate comparisons with mean absolute error 189.0 API units per second. No paired live forecasts were available.

In Wailing Caverns snapshot 73, native pulls 6, 7, 13 and 23 started with Warchief's Blessing. The saved tooltip states 10 mana every five seconds. The buff-independent sheet removed 10 MP5. Snapshot 65 for native pull 34 had no such buff. On pulls 13 and 34, the server recorded a Holy Shield refund after the simulated fractional charges were exhausted. Restoring the buff where observed and retaining matching shield refunds cleared pulls 6 and 13. The three remaining differences are below.

| Native pull | Spell | Replay balance at start | Cost | Native balance at success |
|---:|---|---:|---:|---:|
| 7 | Hammer of Wrath | 258.5 | 295 | 306 |
| 23 | Judgement | 53.3 | 65 | 69 |
| 34 | Judgement | 63.8 | 65 | 89 |

Hammer of Wrath completed 0.87 seconds after the modeled start. Pull 7 accumulated gaps of 19.9 and 25.7 mana around two returns to spirit regeneration. On pull 23 the gap increased from 0.4 mana before Consecration at 17.301 seconds to 16.5 before Judgement at 25.759 seconds, with Hammer of Wrath completing at 22.700 seconds. On pull 34 the last 5.247-second interval between payments added 12.4 mana to the gap. The events do not distinguish tick timing from other unlogged income. These pulls remain excluded from clean recorded schedule comparisons.

In 512 paired simulations per setup for Wailing Caverns snapshot 73, 31 matched pulls formed six continuous sequences. Holding Wisdom on eligible single targets saved 2.68 ± 0.14 seconds of extra drinking against Retry Fury and changed threat per elapsed second by −2.82 ± 0.06. This uses a 40% starting reserve between consecutive pulls. The intervals quantify Monte Carlo noise. These results do not measure actual clear time.

## Consecutive pulls and prediction error, 12 December 2026

The replay search found five eligible sequences in Wailing Caverns snapshot 73 and one in Blackfathom Deeps snapshot 79. The five Blackfathom pulls gave 140.0 threat per elapsed second without extra drinking and 141.1 with 9.3 additional seconds at the assumed recovery rate. These are simulated schedules with fixed combat durations.

The Wailing Caverns historical median baseline had 23 later pulls with earlier observations in the same profile. Mean absolute errors were 12.6 seconds for duration and 520.3 mana for ending balance. Signed errors were −3.7 seconds and −6.3 mana. The small average mana bias conceals large individual errors. Blackfathom had only two comparisons. No live advisor forecast pairs were present. The Lua harness tests rank selection, target changes, confirmed deaths, partial party data and scoring at combat end. Live API availability remains unverified.

## Adaptive rotation simulation, 12 December 2026

Using Wailing Caverns snapshot 73 and Blackfathom Deeps snapshot 79, the report compared three adaptive Fury plans on 11 encounter profiles and three additional Wisdom plans on four single-target profiles. Each plan ran 2,000 trials with seed 7301. These are simulated outcomes using historical encounter inputs. The logs do not establish how those alternative rotations would have performed in game.

At Verdan's median 10% starting mana and 36.4 seconds, opening with Wisdom, judging it and returning to Fury averaged 282.1 TPS against 224.9 for fixed Fury. The paired difference was +57.2 ± 1.3 TPS. At Ghamoo-ra's 92% start and 31.6 seconds the same strategy averaged 327.3 against 352.8 TPS. On Lady Anacondra the downrank plan gained 18.3 TPS over fixed Fury and ended with 42 mana on average against 202. Retrying Fury alone gained 16.0 TPS, so the full difference cannot be attributed to lower ranks.

## Defensive effects and mana audit, 12 December 2026

Across 25 local log sessions, rank-two Shield Specialization matched 2,123 of 2,175 isolated eligible blocks within 60 ms. All 3,063 measured gross refunds were within one mana of 4% of the last observed maximum. A missing timing match alone cannot establish a failed proc.

Rank-five Reckoning matched 156/419 eligible blocks and 28/29 critical hits. Rank-five Redoubt matched 2,492/24,965 swings. With the required Krol'dok pieces recorded, Resolve matched 385/498 blocks and Stamina gains matched 123/271 damaging attacks. Talent and equipment evidence expires 30 minutes after the player's combatant record. These are retrospective timing matches.

Shadow Oil coverage included 584 landed swings and Holy Strikes, 56 Shadow Bolt outcomes and 6,930 damage. Bolt travel time prevents exact attribution. Of 69 Satchel of Potions uses, 68 had a single outcome within 100 ms. These averaged 65.9 net health and 191.8 gross mana per outcome.

Wailing Caverns snapshot 73 had five failed mana replays. Report pulls 6, 7, 9, 17 and 25 first fell short by 9.3, 2.2, 15.7, 16.0 and 43.1 mana respectively. The same pulls gained 56, 40, 93, 81 and 0 mana across sampled quiet intervals inside the five-second rule. Those totals include intervals after the first failure and cannot establish its cause. The replay assigned zero passive mana inside that window. No new regeneration rate was fitted.

## Wisdom prediction check, 11 December 2026

Running `pipeline/wisdom_calibration.py` on the local archive found 941 effect and trigger trials across 25 log sessions. A swing with both effects active supplies two trials. For each session the model used only earlier sessions' outcomes. This is a retrospective check. The trigger definitions were developed using this archive.

| Effect | Trigger | Trials | Predicted successes | Observed successes |
|---|---|---:|---:|---:|
| Seal | Melee | 330 | 170.2 | 168 |
| Seal | Holy Strike | 50 | 26.8 | 29 |
| Judgement | Melee | 415 | 201.7 | 191 |
| Judgement | Holy Strike | 58 | 28.6 | 29 |
| Judgement | Judgement of Fury | 43 | 22.0 | 25 |
| Judgement | Consecration cast | 45 | 21.4 | 21 |

The 25 successful Fury judgements coincided with 36 returns. Some returns occurred in pairs within 80 ms of one hit. The data support separate estimates of success probability and returns per success. They do not establish multiple independent rolls. The current rank of Seal had only nine isolated melee trials. Weapon 279886 had a recorded 1.9-second base speed. No saved speed was available for the older weapon 10823. The archive cannot reliably distinguish a flat probability from a weapon-speed rule. See [calibration and limits](pc-tools.md#wisdom-calibration-wisdom_calibrationpy).

## Original comparison

The parser was run on the two logs the doc was calibrated on, and compared with the numbers in `docs/model/forever-prot-stat-weights.md`. The doc's own parsing rules are unknown, so where the two disagree, both numbers are shown.

Commands:

```powershell
.venv\Scripts\python pipeline\parse_combatlog.py "<Logs>\WoWCombatLog-120626_202402.txt" --zone "Krol'dok Stronghold" --since 2026-12-06T23:15 --until 2026-12-07T00:23 --summary --gap-sensitivity
.venv\Scripts\python pipeline\parse_combatlog.py "<Logs>\WoWCombatLog-120526_232353.txt" --summary --gap-sensitivity
```

Pulls use a 5 s gap: a pull ends 5 s after the last hostile exchange involving you. The log has no enter/leave-combat events, so this rule is my choice, not a measurement.

## Counts that don't depend on pull boundaries

| Quantity | Log | Doc | Parser |
|---|---|---|---|
| Incoming miss / dodge / parry / crit | Krol'dok | 6.5 / 6.5 / 4.7 / 3.0% | 6.50 / 6.50 / 4.75 / 2.96% |
| Crushing blows | Krol'dok | none | none |
| Base block rate | Krol'dok | 5.9% | 5.94 ± 1.0% |
| Redoubt bonus | Krol'dok | +21.3 ± 1.7 | +21.5 ± 1.8 |
| Holy Shield bonus | Krol'dok | +28.7 ± 3.0 | +28.3 ± 3.0 |
| Both up | Krol'dok | +44.2 | +44.5 ± 2.6 |
| Specials partly blocked | Krol'dok | 212 | 212 (of 497 physical, non-periodic hits; the doc says "of 668") |
| Shield Specialization mana | Krol'dok | 30,400 | 30,403 (342 procs, 88.9 each) |
| Median attacker level | Krol'dok | 41 | 41 |
| Median pre-mitigation swing | Krol'dok | 242 | 243 (all landed swings); 237 (plain hits only) |
| Non-swing damage per incoming swing | Krol'dok | 34 | 36.5 (landed + absorbed) |
| White swings: misses | Krol'dok | 0 of 527 | 0 of 1,179 (count differs; see below) |
| White dodge / parry | Krol'dok | 1.7 / 4.0% | 1.27 / 2.71% |
| Incoming miss / dodge / parry / crit | Dec 5 | 6.3 / 5.9 / 5.9 / 3.7% | 6.34 / 5.85 / 5.90 / 3.69% |
| Partial blocks, median blocked | Dec 5 | 431, 38 | 431, 38 |
| Mithril Shield Spike procs | Dec 5 | 576 | 576 |
| Retribution Aura procs | Dec 5 | 1,529 (1,453 from hits on you) | 1,515 hits + 14 misses |
| Shield Specialization | Dec 5 | ~20,000, 84.4 per proc | 19,995, 84.4 per proc |
| White miss / dodge / parry / glancing | Dec 5 | 1.6 / 2.6 / 4.1 / 9.3% | 1.61 / 2.64 / 4.14 / 9.31% |
| Glancing damage vs a normal hit | Dec 5 | 84% | 79% (mean glance / mean hit) |
| Crit rates: seal / Holy Strike / Judgement / Consecration | Dec 5 | 14.0 / 16.2 / 4.9 / 12.1% | 14.0 / 15.7 / 4.9 / 12.1% |
| Miss rates: Judgement / Consecration / Holy Shield / Ret Aura | Dec 5 | 5.2 / 0.5 / 1.3 / 0.9% | 5.2 / 0.5 / 1.3 / 0.9% |
| Consecration crit size | Dec 5 | ×1.5 | ×1.50 |
| Redoubt / Holy Shield bonus | Dec 5 | +23.7 ± 1.9 / +19.4 ± 2.2 | +22.1 ± 1.8 / +16.6 ± 2.8 |

## Numbers with two possible definitions

| Quantity | Log | Doc | Parser | Note |
|---|---|---|---|---|
| Swings per second on you | Dec 5 | 1.27 | **1.278** all swings; 1.047 landed | The doc counts every swing, avoided ones included. |
| Swings per second on you | Krol'dok | 0.90 | 0.98 all; 0.81 landed | Same definition; the difference is the combat time (pull boundaries). |
| Median unmitigated swing | Dec 5 | 164 | 174 all landed; 170 hits only | The log's own baseAmount. The doc may have inferred it through the armor formula. |
| Glancing damage | Dec 5 | 84% | 79% | Mean glancing damage over mean normal-hit damage. |

## Pull-level numbers (depend on the 5 s gap)

| Quantity | Log | Doc | Parser |
|---|---|---|---|
| Pulls | Dec 5 | 45 | 47 (61 at a 3 s gap, 39 at 8 s, 35 at 12 s) |
| Pulls | Krol'dok | 48 | 58 (73 at 3 s, 53 at 8 s, 45 at 12 s) |
| Pull length | Dec 5 | 37 s average | 33.9 s mean, 30.5 s median |
| Pull length | Krol'dok | 46 s median | 37.5 s median, 39.2 s mean |
| Mana at the first cast | Dec 5 | median 54%, mean 60% | median 57.7%, mean 56.3% |
| Mana at pull start | Krol'dok | median 89% | median 83.6% |
| Pulls dipping below 15% | Dec 5 / Krol'dok | 21 of 45 / 11 of 48 | 23 of 47 / 17 of 58 |
| Time outside the five-second rule (`OUT5_FRAC`) | Dec 5 / Krol'dok | 15.8% / 10.2% | 22.4% / 11.2% |
| Regen inside the rule | Dec 5 / Krol'dok | 0 / 6.6 mana/s | 0.33 / 6.52 mana/s |
| Regen outside the rule | Dec 5 / Krol'dok | 18.8 / 25.2 mana/s | 21.4 / 33.1 mana/s |
| Consecration share of cooldowns | Krol'dok | 57% | 54% |
| Attackers per pull | Krol'dok | 5 | 4.26 mean, 4.5 median |

## Spell-power fits (non-crit hits, base amount, Judgement of the Crusader excluded)

| Ability | Doc | Dec 5 | Krol'dok |
|---|---|---|---|
| Seal of Fury | 20.8 + 0.093 × SP | 23.7 + 0.045 (± 0.003) | 20.4 + 0.081 (± 0.001) |
| Judgement of Fury | 86.5 + 0.36 (± 0.09) | 88.6 + 0.303 (± 0.022) | 88.7 + 0.365 (± 0.017) |
| Holy Shield | 90.6 + 0.059 (± 0.009) | 89.5 + 0.064 (± 0.005) | 88.1 + 0.082 (± 0.001), rank 2 |
| Retribution Aura | 12.4 + 0.056 | 12.0 + 0.054 (± 0.001) | 13.2 + 0.041, rank 3 → 4 |
| Consecration tick | 17.6 + 0.037 | 12.8 + 0.048 | not usable (ticks past 4 targets mixed in) |
| Holy Strike | 0.43 per SP (measured since: 0.1875, [below](#holy-strike)) | not usable | not usable |

SP takes only 2–4 distinct values per log (group buffs), so these fits are only as good as that spread. Two fits need more work before the export script uses them:
- Holy Strike also scales with weapon damage, so a fit against SP alone is incomplete. The fit with the weapon part is under [Holy Strike](#holy-strike).
- Consecration ticks need to be limited to casts that hit at most 4 targets.

## Found while validating

- Disarm: mobs' Disarm (6713) makes your white swings unarmed, with a fixed raw amount of 58–68 and 2–8 damage. These swings had been counted as glancing blows. The parser now leaves them out and counts them separately.
- No glancing blows in Krol'dok: against level-41 mobs at level 46 there are none; Dec 5 had 9.3% against level-43 mobs.
- Krol'dok white swing count: 1,179 against the doc's 527, which may have been a single target or a shorter window. Miss and dodge rates agree in shape.

## Movement in pulls (2026-12-10)

The advanced combat log gives a unit's position (x, y, map, facing) after its GUID. Phiir's own position comes from the events where he is that unit (a mob's swing at him, for example), about every 0.5 s in a pull. Pairs of samples less than 2 s apart inside a pull (hits between Phiir and a creature with gaps under 6 s, pulls of at least 5 s) count as moving when the distance over the time is above 1.5 yards a second:

| Log | Pulls | Pull time covered | Moving | Distance |
|---|---:|---:|---:|---:|
| `WoWCombatLog-120926_202136.txt` | 26 | 651 s | 67 s (10.3%) | 289 yd |
| `WoWCombatLog-120926_223019.txt` | 15 | 327 s | 12 s (3.7%) | 39 yd |

Together 79 s of 978 s, 8.1% (`MOVE_FRAC`). The model takes the time to move as MOVE_FRAC × MOVE_PCT / (MOVE_PCT + change), where MOVE_PCT is your speed from worn items (100 with none), and gives the rest to melee swings; at 100, so a 25% slower run takes melee time from 87% of the pull to 84.3% and a 25% faster one raises it to 88.6%.

## Krol'dok Battlegear's stacking Stamina (2026-12-10)

The 5-piece bonus says "Taking damage has a high chance to increase your Stamina by 1 for 30 sec, stacking up to 20 times" (buff Ogre Dominance, 1324308). Both 9 December logs with the full set (`WoWCombatLog-120926_202136.txt` and `-120926_223019.txt`) hold 161 stack gains (`SPELL_AURA_APPLIED` and `_APPLIED_DOSE`) in 699 s of pulls (40 pulls, runs of hits on you with gaps under 6 s), 0.23 stacks a second. The time-weighted mean was 3.7 and 3.8 stacks; the highest was 13, in a 51 s pull. The model starts each pull at 0 stacks and adds 0.23 a second up to 20: the average over a pull of T seconds is 0.23 T / 2 while 0.23 T is at most 20, and 20 − 200 / (0.23 T) after that. It doesn't count stacks carried from one pull into the next.

## COMBATANT_INFO at boss encounters (2026-12-09)

`--combatant` reads your `COMBATANT_INFO` line at each boss encounter. Its layout (README, "Boss encounter record") was checked on all 19 logs, 7 Nov to 9 Dec:

```powershell
.venv\Scripts\python pipeline\parse_combatlog.py "<Logs>\WoWCombatLog-120626_202402.txt" --zone "Krol'dok Stronghold" --combatant --no-write
```

- All 605 `COMBATANT_INFO` lines (35 players; 173 of them yours) split into the same 34 fields, and the parser refuses none. Every line follows `ENCOUNTER_START`, one per group member.
- These checks cover 18 of the 19 logs: the 23 Nov log stopped the parser then (see below). They hold 165 boss encounters, and every one has your line.
- Levels below are your talent points + 9, which assumes every point is spent; the probe's level 46 on 8 Dec agrees. Just after a level-up the count can lag: on 10 Nov two of three encounters whose points say level 24 have level 25's mana base (272, not 245). The level 44–47 table below has one base per level, so the count held there.

### Checked against known values

| Field (position) | Known value | Result |
|---|---|---|
| Stamina (5) | Max HP in the advanced block last logged before `ENCOUNTER_START` | A per-level base + 15 × Stamina at every encounter at levels 44–47 (table below). The 7 Dec sheet fits as well: HP 4796 = 536 + 15 × 284 |
| Intellect (6) | Max mana, the same way | A per-level base + 15 × Intellect at every encounter at levels 44–47, and below wherever Intellect varied within a level (level 39: 53 encounters, Intellect 68–86, base 680 at all). The 7 Dec sheet: mana 2099 = 884 + 15 × 81 |
| Strength, Agility, Spirit (3, 4, 7) | 7 Dec sheet: 179, 73, 126 | Overseer Mugg, 7 Dec 00:12: 179, 73, 126. No second check |
| Armor (24) | The advanced block's armor | Equal at 164 of 165 encounters. At Ragglesnout (25 Nov) the block was 4.5 s old and read 1271; the next one, 0.3 s after the line, read 2751 like `COMBATANT_INFO` |
| Spec (25) | Probe: 1486 in your item links | 1486 on all 173 of your lines |
| Parry rating (9) | Probe, 8 Dec: `GetCombatRating(CR_PARRY)` 15 | 15 from Nar'gurk (6 Dec 23:56) on, when the Krol'dok gear went on; 0 before |
| Talents (26) | Probe, 8 Dec, level 46: 14 ranked nodes, 37 points, ranks 5,5,4,3,3,3,3,2,2,2,2,1,1,1, Reckoning the only talent at rank 4 | The same at level 46. Node 105627 (Reckoning) is at rank 3 at level 45 (36 points), 4 at 46 (37) and 5 at 47 (38) |
| Item level (28) | The advanced block's last field | Equal at all 165 encounters to the item levels averaged over 16 slots (shirt, ranged and tabard left out; your ranged slot is always empty) and rounded down. Probe: Sacrificial Sword 42 and Twilight Barrier 46, as logged |
| Permanent enchant (28, first of three) | Probe links `item:279886:853` and `item:275051:463`; `ENCHANT_APPLIED` "Strength +7" on gloves 287012 at 23:50:15 (6 Dec) | 853 and 463; 927 on 287012 from Nar'gurk (23:56) on |
| Temporary enchant (28, second) | `ENCHANT_REMOVED` Shadow Oil from sword 279886 at 23:44:51 (6 Dec) | 25 at Grox (23:19) and Zarmok (23:40); 0 at Nar'gurk (23:56) |
| Slot order (28) | Inventory slots | Slot 4 holds the shirt (item level 1), 16 the sword, 17 the shield |

### HP and mana bases by level

| Level | Encounters | Stamina | Intellect | Max HP − 15 × Stamina | Max mana − 15 × Intellect |
|---|---|---|---|---|---|
| 44 (5 Dec) | 8 | 246–262 | 81–101 | 467 | 830 |
| 45 (6 Dec, Revelosh) | 1 | 268 | 88 | 506 | 857 |
| 46 (6–8 Dec) | 8 | 286–326 | 81–126 | 536 | 884 |
| 47 (8–9 Dec) | 3 | 287 | 85–103 | 577 | 896 |

Each base is the same at every encounter of its level while Stamina and Intellect vary, so the 15 per point is measured, not assumed. At level 41 (1 Dec) HP also takes 15 per Stamina, but at levels 38 and 39 it takes 10 (bases 384 and 417). Warchief's Blessing adds a flat 300 HP that `COMBATANT_INFO`'s Stamina doesn't include: at level 41, 676 with it and 376 without. The model's 15 HP per Stamina holds at level 46.

### Not verified

| Field (position) | What the 605 lines show |
|---|---|
| Faction (2) | 0 on every line. Retail writes 0 for Horde, and you are Horde (Warchief's Blessing) |
| Dodge rating (8), positions 14–23 | 0 on every line. Dodge from Agility and Defense is not a rating, so 0 fits |
| Block rating (10), crit ratings (11–13) | Above 0 on 42 and 97 lines (18 Nov: block 10, crit 7 in all three). The three crits are always equal. Nothing known to check them against; the names follow retail's order |
| PvP talents (27), positions 30–33 | (0,0,0,0) and 1, 0, 0, 0 on every line |
| Third enchant value (28) | 0 on all 1,932 enchanted items |
| Bonus IDs, gems (28) | 29 bonus IDs from 12718 to 12917, on 725 items; meaning unknown. No gems |
| Aura `value` (29) | 1 on all 1,509 entries. The list holds only some auras: three of yours at Overseer Mugg, with IDs the log never names, while the pull's `buffs_at_start` had eleven |

### Default output unchanged

Without `--combatant`, the JSON file (all but `generated`), stdout and stderr match the previous parser's on the 5, 6 and 8 Dec logs (`--zones --summary`), and on the 6 Dec log with filters (`--zone "Krol'dok Stronghold" --since 2026-12-06T23:15 --until 2026-12-07T00:23 --min-mobs 2 --summary --gap-sensitivity --zones`). The unit tests (`tests/test_parse_combatlog.py`) use real lines from these logs.

### Found while checking

- The pull's `encounter` field misses most boss pulls. It is set when a pull opens, and a boss pull usually opens a moment before `ENCOUNTER_START` (at Zarmok, on a Judgement 2 ms before). Of the 173 pull links in the encounter records, the pull's own `encounter` names the boss on 80, is empty on 92 and names another boss on 1. The encounter records link pulls by overlap instead. The pull field is unchanged, so default output stays the same.
- 9 encounters overlap no pull: seven Kresh kills and two Relic Guardian kills during which no hostile exchange involved you. Their `pulls` is empty; their `combatant` is still read. Kresh carries the neutral reaction bit, which the parser did not take for an enemy at the time of this count ([below](#creatures-with-the-neutral-reaction-bit-2026-12-11)); the count has not been taken again.
- The 23 Nov log stopped the parser at an `ENVIRONMENTAL_DAMAGE` line (23:40:09). The fix is described under "ENVIRONMENTAL_DAMAGE" below. Read since, that log adds 8 boss encounters, each with your line. That makes 173 encounters in the 19 logs, one for each of your 173 lines; the checks above cover the other 165.
- The advanced block's last field is your average equipped item level, rounded down (above), not your level: 39 at levels 44–45, 40–41 at 46.

## ENVIRONMENTAL_DAMAGE (2026-12-09)

All 137 `ENVIRONMENTAL_DAMAGE` lines in the 19 logs have the same 39 fields, in this order:
- the 8 base fields;
- the 19-field advanced block, for the damaged unit;
- the type: `Falling` (94 lines), `Fire` (25) or `Drowning` (18);
- the 10-field damage suffix. The amount equals the base amount on every line; the school is 1 for falling and drowning, 4 for fire.

The parser read the type first, so it took each block one field late. On 135 lines the shifted block began with the null owner GUID, and nothing used it. The other 2 are fire damage to your companion pet, Mini Diablo (23 Nov, 23:40:09 and 23:40:46). There the shifted block began with your GUID, as the pet's owner, so the parser read it as your own block and stopped at `Fire`, the field it took for your level.

The parser now reads the block and the type where they are. Environmental damage is still left out ([pull record](pc-tools.md#pull-record-schema-1)): it doesn't open or extend a pull, it isn't incoming damage, and its block isn't read into your HP and mana, or into a unit's level and armor. 40 of the lines are damage to you; the HP lost shows in your next logged block.

- Default output unchanged: on all 18 logs the parser read before, the JSON (all but `generated`), stdout and stderr match the previous parser's, with `--zones --summary`. These include the 5, 6 and 8 Dec logs, which hold 3, 32 and 4 of these lines (7 of them damage to you, all on 6 Dec), so the check covers the choice above.
- The 23 Nov log now reads without warnings: 74 pulls, 30 in Scarlet Monastery and 44 in Razorfen Downs. In all eight boss encounters, the armor and the mean equipped item level rounded down agree with the last advanced block before the encounter. The highest age of any of those blocks was 14.772 s.
- `tests/test_parse_combatlog.py` checks the layout and the choice on the pet's line and yours at 23:40:09.

## December tuning in the archived logs

Improved Righteous Fury was rank three in each boss record used here (talent node 105634, entry 130358, matched to the SavedVariables talent tree). Only swings during a logged active self-cast Righteous Fury aura (25780) count. Each NPC's `SWING_DAMAGE` was paired with the player's `SWING_DAMAGE_LANDED` at the same timestamp, matching source, target and damage fields. The comparison excludes crits, glances, crushes, blocks, resists, absorbs, and swings with base damage below 40.

For each swing, divide the damage taken by the log's base damage after applying armor. The denominator is `base × (1 − armor / (armor + 400 + 85 × attacker level))`. The NPC block supplies its level and the player block supplies armor at that swing.

| Local event date | Eligible swings | Median observed / armor-only damage |
|---|---:|---:|
| 1 Dec | 52 | 0.9135 |
| 5 Dec | 8 | 0.8832 |
| 6 Dec | 12 | 0.8848 |
| 7 Dec, after midnight in the 6 Dec log | 12 | 0.8828 |
| 8 Dec | 9 | 0.8800 |

At the same talent rank, these readings put the change from about 9% to about 12% mitigation between the 1 and 5 December runs. The 8 December result also agrees with 12%.

Fresh Light's Fury shield amounts were paired with unique Seal of Fury hits within 50 ms, excluding crits and mitigated hits. The median shield amount divided by hit damage rose from 0.435 on 1 December (1,039 pairs) to 0.857 on 5 December (193 pairs). These are shield grants, not the amount subsequently absorbed. The damage spell IDs for Seal of Fury, Judgement of Fury, and Holy Shield changed between those runs. The archive does not isolate a same-rank damage reduction across that interval.

## Zul'Farrak replay on 9 December

Snapshot 2 at level 47 has 17 matched combat-log pulls. Use `pipeline/fpl_export.py --snapshot 2 --instance "Zul'Farrak"` to reproduce the comparisons.

| Measurement | Recorded result | Use in the model |
|---|---|---|
| Righteous Fury mitigation | Damage divided by armor-only damage averaged 0.8830 on 165 whole swings with the aura active and 1.0036 on 75 without it. The player lost the aura during pull 10 and regained it during pull 17. | Each included swing has the player's armor, the NPC's level, and a buff observation at or before the hit. |
| Holy critical strike chance | The sheet read 11.7042%. Seal of Fury crit on 44 of 376 landed hits and Consecration on 157 of 1,301. | The export uses the character sheet for the spell crit baseline. Judgement retains its separately observed crit rate. |
| Consecration beyond four targets | The 180 lower-damage noncritical ticks averaged 5.461 damage. The rank-three tooltip gave 6. | Use the measured secondary tick when at least 30 qualifying ticks are available. |
| Krol'dok Resolve | 169 self-heals from spell 1324296 totaled 7,964 raw healing, 132 overheal and 7,832 effective healing. Of these, 139 heals totaling 6,490 effective health followed a melee block within 50 ms. | The 16 pulls with a confirmed four-piece snapshot recorded 210 melee blocks. The resulting 30.905 effective health per block is specific to this Zul'Farrak sample. The model applies it to survival while the four-piece bonus is equipped. |
| Lesser Wizard Oil | The addon saw oil on the Sacrificial Sword in snapshots 1 and 2. The native log recorded its removal at 02:22:24.317. At the native pull starts, 14 had the oil, two had no tracked enchant, and the first had no preceding weapon snapshot. | Pulls retain the enchant observations and the native spell-power reading. The later snapshot does not establish the oil on the first pull. |

The set tooltip specifies different healing in Strongholds and Cities. A different zone or different overheal can give a different effective amount per block. The level-48 five-piece snapshot was taken after this run. Its Stamina proc uptime still needs combat with five pieces equipped.

## Rotation replay of the 9 December Zul'Farrak log

The native event stream contains 277 successful player casts in the 16 pulls used for the four encounter profiles. These totals include utility and item use. Gahz'rilla accounts for 17 casts, the two non-boss single-attacker pulls for 10, the five 2–4 attacker pulls for 81, and the eight larger pulls for 169. The model preserves the timestamps of fixed actions such as Cleanse and Hammer of Justice.

The native cast cost field lists 320 mana for Consecration. Twelve clean before-and-after mana pairs showed a 288-mana deduction. All nine clean Holy Shield pairs showed 135, all thirteen Holy Strike pairs showed 15, all eighteen Judgement pairs showed 64, and all six Seal of Fury pairs showed 126. These match combat-level snapshot #2. Current costs come from the selected snapshot.

Native casts and aura events resolve the four-charge limit on Holy Shield, separate Judgement cooldowns, and the seal or cooldown already active when a pull started. The Gahz'rilla pull began with Seal of Wisdom. One seal proc returned 50 mana and 17 Judgement of Wisdom procs returned 33 each. The Mana Well camp buff supplied 29 mana per five seconds on the earlier pulls. The model applies observed incapacitates from Hex, Petrify and Freeze Solid. Across those windows the player made no white attacks and blocked none of the 15 recorded incoming swings.

The comparison assumes Righteous Fury for both candidate and recorded cast schedules. Native aura changes and the addon's buffs show that it expired on pull #50 and was recast on #57. Measured threat on each enemy and the optimal taunt target still need matched threat samples. [Rotation workflow](pc-tools.md#rotation-comparison)

## Redoubt procs on every swing (2026-12-10)

`pipeline/redoubt_rate.py` credits each Redoubt aura applied or refreshed on Phiir to the attack that reached him within
0.06 s before it. It counts only isolated attacks, with no other attack within 0.06 s on either side: in a pack a
proc after two attacks at once can't be credited to one of them. That leaves out 182 procs and the attacks around
them. Over the logs of 6, 8 and 9 Dec:

| Attack | Count | Redoubt procs |
|---|---:|---:|
| Swing that hit | 2,047 | 10.7% +/- 0.7 |
| Swing partly blocked | 1,064 | 10.2% +/- 0.9 |
| Swing missed | 366 | 12.3% +/- 1.7 |
| Swing dodged | 301 | 8.6% +/- 1.6 |
| Swing parried | 295 | 11.2% +/- 1.8 |
| Swing blocked in full | 267 | 9.4% +/- 1.8 |
| Swing absorbed in full | 394 | 10.7% +/- 1.6 |
| Swing crit | 130 | 9.2% +/- 2.5 |
| Physical special that hit | 447 | 7.6% +/- 1.3 |
| Magic spell that hit | 254 | 0.0% |

Every melee swing has the 10% chance, also the ones you avoid; the tooltip says "damaging melee hit". Magic spells
don't proc it. The simulator rolled Redoubt only on swings that landed; `TALENTS.REDOUBT_ANY_SWING` (default True)
now rolls it on every swing. Blocked physical specials also use a Redoubt charge (78 of 665 charges used in the
8 Dec log), which the simulator doesn't model: it has no specials.

## Resisted magic damage (2026-12-10)

Phiir's resistances in snapshot #49: Fire 7, Nature 7, Frost, Shadow and Arcane 0. The share of hostile magic damage
he resisted (partial resists, as a share of landed + resisted + absorbed), by log:

| Log | Fire hits | Nature hits | Shadow hits | Arcane hits |
|---|---:|---:|---:|---:|
| 6 Dec | 2.7% (n 25) | 2.7% (71) | 6.1% (63) | 5.7% (8) |
| 8 Dec | 0.3% (24) | 4.3% (48) | 8.2% (7) | 7.6% (6) |
| 9 Dec, Wailing Caverns | | 4.6% (26) | | |
| 9 Dec, late | 14.5% (37) | | | |

Shadow and Arcane, with no resistance at all, were resisted 6-8% of the time on average, so Forever's resists have
a base share that doesn't come from gear (classic gave mobs' targets a level-based resistance; whether Forever does
is unknown). The samples are too small to fit the slope per point of resistance. The model's term (PR 16) is
relative: it scales the logged damage, which already includes this base share, by the change in the average
resisted, using classic's 0.75 x R / (5 x attacker level) per point. That slope still needs a check: the same
spells taken with and without a resistance item, about 100 hits each.

## Reckoning proc chances (2026-12-10)

`pipeline/reckoning_rate.py` credits each Reckoning aura applied to Phiir to a block or non-periodic crit he took
within 0.06 s before it (procs land 10 to 50 ms after the hit). A crit is preferred when both are there, and each
hit is credited once. The script leaves out blocks in the 1.5 s lockout after a block proc, and counts procs after a
fully absorbed non-crit hit apart. The talent rank comes from the log's COMBATANT_INFO lines (written at boss pulls).
Stretches before the first one or across a rank change count as "?".

| Rank | Blocks | Per block | Tooltip | Crits | Per crit | Tooltip |
|---|---:|---:|---:|---:|---:|---:|
| 4 (6 and 8 Dec) | 1,013 | 25.5% +/- 1.4 | 32% if linear | 95 | 82.1% +/- 3.9 | 80% |
| 5 (8 and 9 Dec) | 373 | 40.8% +/- 2.5 | 40% | 47 | 91.5% +/- 4.1 | 100% |
| ? | 483 | 24.0% +/- 1.9 | | 55 | 80.0% +/- 5.4 | |

Rank 5 matches its tooltip for blocks (40%). The crit rate is 91.5%, two standard errors below 100%; a few of those
crits may be ones the tooltip excludes. Rank 4 procs on 25.5% of blocks, not the 32% the old model assumed
(`RECK_BLOCK=0.32`, "linear from the 3/5 tooltip"). Its tooltip was never saved, so the rank-4 chance may be
lower than a straight line. The model reads both chances from the current tooltip, which is rank 5, so the model's
output does not change.

## Open model values measured from the logs (2026-12-11)

All 24 logs on disk (7 November to 10 December, levels 19 to 48), every event with Phiir as source or target. A
damage event carries the amount dealt and a base figure from before armor, crits and the target's own modifiers;
the advanced block gives the attacker's level on `SWING_DAMAGE` and the target's armor on the paired
`SWING_DAMAGE_LANDED` and on spell damage. Amounts run 0.3 to 0.8 above base x factor (the base is a floored whole
number), so each fit has a free rounding offset. One-off scripts made these; the method of each is given so it can
be redone. Tags: Forever client output throughout, no mock.

### Armor constant

Reduction = armor / (armor + K). The fit scales the Classic K = 400 + 85 x attacker level.

| Swings | Attacker levels | n | K against the formula |
|---|---|---:|---:|
| Taken, 7-23 Nov (no Improved Righteous Fury), base 60 or more | 15-41 | 7,896 | 0.999 +/- 0.003 |
| Taken, 5-9 Dec, Righteous Fury up (x0.88) | 35-47 | 1,915 | 1.001 +/- 0.001 |
| Dealt (white, crits fitted with the plain hits) at level 39 | 39 | | 1.014 +/- 0.013 |
| Dealt at level 44 | 44 | | 1.008 +/- 0.003 |
| Dealt at level 46 | 46 | | 1.010 +/- 0.002 |
| Dealt at level 48 | 48 | | 0.998 +/- 0.005 |

By mob-level band the first row runs 0.994 to 1.022. The in-game talent planner shows 6,294 armor as 52.24%
against a level 63 attacker, which is K = 5,754; 400 + 85 x 63 is 5,755. The Classic branch for level 60 and
above (467.5 x level - 22,167.5) gives 7,285 there. `armor_constant()` is 400 + 85 x level at every level. No
attacker above 48 is logged.

### Holy Strike

3,406 damage events in 3,675 casts, one event per cast.

- School: Holy on every event. Amount / base has a median of 1.011 in each band of target armor from 0-500 to
  4,000-9,000, so armor does not reduce any part of it.
- Outcomes: 65 misses, 105 dodges, 82 parries, 8 immune, 5 absorbed; 78 hits partly blocked; no partial resist.
  Crits 12.98% of hits at x2.03.
- Weapon part. Within one weapon the base rises with the mean white swing (which rises with attack power at the
  weapon's speed). If the strike took attack power at the weapon's speed the slope would be the tooltip's weapon
  share; at a fixed 2.4 s it is the share x 2.4 / weapon speed. Fitted swing time per weapon:

  | Weapon speed | Rank (weapon share) | Fitted swing time |
  |---|---|---:|
  | 2.6 s | 3 (32%) | 2.51 +/- 0.16 |
  | 2.6 s | 4 (36%) | 2.52 +/- 0.16 |
  | 2.4 s | 4 | 2.06 +/- 0.32 |
  | 2.1 s | 5 (39%) | 2.24 +/- 0.21 |
  | 2.2 s | 5 | 2.53 +/- 0.17 |
  | 1.9 s | 6 (43%) | 2.42 +/- 0.07 |

  Rank 6 (5-9 Dec, 668 hits): base = 17.48 (+/- 1.52) + 0.548 (+/- 0.017) x white mean + 0.197 (+/- 0.006) x spell
  power; 0.43 x 2.4 / 1.9 is 0.543. Residual rms: 3.62 with the 2.4 s swing, 3.80 with the old extra 0.054 per
  spell power, 3.82 with the tooltip alone. The extra spell power term fitted beside the 2.4 s swing is 0.0095 +/-
  0.0064.
- Spell power: rank 6's tooltip reads 34-41, 37-44, 40-47 and 49-56 at 67, 83, 99 and 147 spell power: 24.94 +
  0.1875 x spell power. Lower ranks' fitted slopes: rank 3 0.093, rank 4 0.149 to 0.176, rank 5 0.209.
- Level of agreement: on 9 Dec (level 48, white mean 114.0, so 575 attack power, 147 spell power) 0.43 x (36 +
  575 / 14 x 2.4) + 24.94 + 0.1875 x 147 = 110.3 against a mean base of 109.35 on 49 hits. The formula is above
  the mean base by 2.8 on 5 Dec (level 44), 3.8 on 6 Dec (45-46) and 2.3 on 8 Dec (46-47). The floored base
  explains about 1. The rest would fit a rank bonus that grows with level until 47 (the tooltip is the same at 47
  and 48); no tooltip from 44 to 46 was saved.

### Judgement of the Crusader, per ability

Amount less base on hits under the debuff, against hits without it:

| Ability | Debuff value | Gain per hit | Gain / value | Spell power coefficient |
|---|---:|---:|---:|---:|
| Holy Strike | 127 | +54.35 (n 49) | 0.428 | 0.1875 |
| Holy Strike | 92 | +39.35 (n 165) | 0.428 | |
| Holy Strike | 58 | +24.9 (n 68) | 0.429 | |
| Holy Strike | 35 | +15.4 (n 24) | 0.440 | |
| Judgement of Fury | 127 | +44.4 | 0.350 | 0.3513 |
| Seal of Fury | 127 | +10.2 | 0.080 | 0.0862 |
| Consecration tick | 127 | +5.0 | 0.039 | 0.0406 |
| Holy Shield | 127 | +8.2 | 0.064 | 0.0625 |
| Retribution Aura | 127 | 0 | 0 | 0.056 fitted |

Holy Strike's weapon share changes with rank (32% to 43%) and the gain stays at 42.9% of the value, so the gain
is 3/7 of the debuff and not the weapon share. The model's `C_HSTRIKE_TARGET` is 3/7; the other abilities take
their spell power coefficient.

### Iron Creed and Improved Righteous Fury

Iron Creed 1/3 on 9 Dec (aura 1311033 on Phiir for 6 s after a Holy Strike). Whole swings taken, as a share of
the armor formula: 0.8645 with the aura up (n 66), 0.8820 with Righteous Fury alone (n 79): 2.0% less. Per hit,
base x armor factor x 0.88 x (1 - r) is within rounding of the logged amount (a window about 2 wide, since the
base is a floored whole number) for 58 of the 58 swings with a base of 60 or more at r = 2%, for 53 at 1%, 35 at
3%, 23 at 5% and none at 10% or 15%. Spells taken under the aura land at 0.871 to 0.875 of base against 0.884 to
0.887 without it (n 21). The rank's tooltip says 2%; the tooltip saved at another time says 15% at the last
rank. Ranks 2 and 3 are not logged. The export's Improved Righteous Fury check used to count the swings under
the aura with the rest, which read 13.5% for the 12% talent; it now compares them apart.

Improved Righteous Fury 3/3 on magic: fire, nature and shadow spells taken on 5-9 Dec land at 0.884 to 0.894 of
base with Righteous Fury up and 1.00 with it down (n 163, 103, 156 and 75 by group); 1.000 on 7-23 Nov, before
the talent. The 12% covers every school, so the model applying it to the logged magic damage once is right.

### Crits, Consecration and healing items

- Holy Shield: 0 crits in 1,573 hits. Retribution Aura: 0 in 36,236. Mithril Shield Spike: 0 in 2,947. In the
  same logs Consecration crits 13.3%, Seal of Fury 13.4%, Judgement of Fury 9.6%.
- Consecration rank 3 (spell 1280347): a tick on one of the first four targets has a base of 19, 20, 21 and 23
  at 67, 83, 99 and 147 spell power, the floor of (48 + bonus) / 8 with the tooltip's bonus of 111, 116, 121 and
  137 (0.325 per spell power, 0.0406 per tick). A tick beyond four targets is 6 at 67, 83 and 147 spell power.
  A few ticks read 17, 18 or 4; those are not explained.
- Healing items: the three worn or carried list their own damage part ("healing done by up to 9 and damage done
  by up to 3", 45 and 15, 10 and 3), and the log's spell power of 67 is 48 + 7 + 9 + 3 with the 9-and-3 item on.
  An item that lists only healing has not been seen.

### Not in the logs

Flurry Axe: no swing with it and no proc from it in any log; all 880 `SPELL_EXTRA_ATTACKS` are Reckoning.
[workflow/IN_GAME_CHECKS.md](../workflow/IN_GAME_CHECKS.md) lists the play that would measure it, Iron Creed's
later ranks and a healing-only item.

## Pull simulator against the logs (2026-12-11)

`pipeline/pull_sim_report.py --validate --runs 300` on two exports with their logs: Zul'Farrak of 9 December
(snapshot #2, level 47, 17 pulls, 96 enemies of levels 44 to 47, 743 s) and Wailing Caverns of 9 December
(snapshot #55, level 48, 25 pulls, 52 enemies of levels 17 to 21, 684 s). Ability damage from
`ability_formulas.py`. The two tables count creatures with the neutral reaction bit as attackers
([below](#creatures-with-the-neutral-reaction-bit-2026-12-11)); the rules above them were counted before that,
on the attackers with the hostile bit. The log side is Forever client output; the other side is simulation.
[Pull simulator](model/pull-simulator.md) describes what a replay takes from the log and what it rolls.

### Rules measured for the simulator

Counted on the incoming swings and your damage events of those 42 pulls, pairing events on the same enemy within
0.12 s.

- Mithril Shield Spike answers every block: 343 of 343 blocks the log shows (210 partial in Zul'Farrak, 116 full
  and 17 partial in Wailing Caverns). It answers nothing else, with one exception that is a block: 17 of the 39
  Zul'Farrak swings logged as `SWING_MISSED ABSORB` have a spike, and 9 of those a Holy Shield hit as well. A block
  whose remainder Light's Fury absorbs whole is logged as absorbed. Zul'Farrak therefore has 227 blocks, not 210;
  the export's `SPIKE_PER_BLOCK` of 1.081 is 227 / 210. In Wailing Caverns none of the 56 absorbed swings has a
  spike: the block value there is above the whole swing, so a blocked swing is logged as blocked.
- Shield Specialization refunds on those hidden blocks too: 17 of the 109 Zul'Farrak refunds have no block line
  within 0.12 s (2 of 80 in Wailing Caverns). The shortest time between two refunds is 3.01 s.
- The export's `HS_BLOCK` and `REDOUBT` count the blocks the log shows, so the hidden ones pull them down:
  0.197 and 0.200 for Zul'Farrak, against the model's pooled 0.24 and 0.235. With the export's values the
  simulator gives 213 blocks against the log's 227, with the pooled ones 233.
- Retribution Aura answers every swing that deals damage to you: 663 of 663 (hits, crits, partial blocks, part
  absorbed). It answers none of the 211 swings a block (116) or an absorb (95) took whole, and no miss, dodge or
  parry.
- This replay assumed Light's Fury holds 88% of the Seal of Fury hit that made it (24 to 25 for hits of 27 to 28, 49 to 51 for
  crits), a new seal hit replaces what is left, and the aura lasts 10.0 s unused.
- Windfury Totem's attacks each bring a Seal of Fury hit: 39 of 45 in Zul'Farrak.
- Your white swings in Zul'Farrak, 397 gaps between consecutive swings: 207 at the weapon's 1.9 s (within 0.07 s
  below and 0.2 s above), 25 shorter (a parry by the enemy took time off), 106 at 0 s (Reckoning's stored
  attacks land with the swing that releases them) and 59 longer (no melee).
- White swings crit more against lower levels: 27.5% of 444 in Wailing Caverns with 20.5% on the sheet. Classic's
  0.04% per point of skill difference gives 26.1%. Zul'Farrak: 9.7% of 414 with 11.5% on the sheet (11.9% with
  the level term).
- Hit sizes at one spell power: Seal of Fury 26 to 29, Judgement of Fury 117 to 127, Mithril Shield Spike 15 to
  20, Holy Shield 94 to 96, Retribution Aura 20 to 21. The simulator spreads the first three by 5%, 4% and 14%
  either way.
- Every modeled spell costs 90% of the log's cost field (288 of 320, 64 of 71, 126 of 140, 135 of 150). A replay
  charges a cast outside the model its cost field times that share.
- The camp Mana Well arrives as 29 mana every 5 s. The "recorded" sheet's MP5 of 29 is that same buff, so a
  replay adds the pull's camp value to the sheet's MP5 without buffs.
- A pull's attack power at its start can differ from the swings in it (a proc, a totem, a reading from before a
  change). A replay takes the weapon's damage from the pull's own white swings before armor when it has 8 or
  more, and otherwise from the sheet moved by the log's attack power less the export's offset.

### Zul'Farrak

| Measure | Log, all pulls | Simulated | Bias | Typical error per pull | Pulls inside the 5-95% range |
|---|---:|---:|---:|---:|---:|
| Modeled threat | 258,913 | 261,385 | +1.0% | 3.6% | 88% of 17 |
| Damage dealt | 112,630 | 114,741 | +1.9% | 3.9% | 94% of 17 |
| White swings | 27,977 | 29,282 | +4.7% | 6.9% | 94% of 17 |
| Seal of Fury | 11,833 | 12,149 | +2.7% | 6.2% | 94% of 17 |
| Judgement | 10,664 | 10,764 | +0.9% | 5.9% | 82% of 17 |
| Holy Strike | 5,787 | 5,872 | +1.5% | 12.8% | 88% of 17 |
| Consecration | 26,066 | 25,833 | -0.9% | 3.3% | 94% of 17 |
| Holy Shield | 12,226 | 12,330 | +0.9% | 11.8% | 59% of 17 |
| Retribution Aura | 13,794 | 14,027 | +1.7% | 11.6% | 65% of 17 |
| Shield spike | 4,283 | 4,484 | +4.7% | 17.3% | 88% of 17 |
| Melee damage taken | 57,039 | 56,286 | -1.3% | 12.3% | 82% of 17 |
| Your white swings | 429 | 431 | +0.4% | 3.0% | 100% of 17 |
| Reckoning attacks | 110 | 112 | +1.7% | 11.3% | 100% of 17 |
| Blocks | 244 | 256 | +5.0% | 17.3% | 88% of 17 |
| Enemy misses | 68 | 58 | -14.4% | 33.2% | 94% of 17 |
| Dodges | 43 | 63 | +47.1% | 75.0% | 88% of 17 |
| Parries | 53 | 66 | +24.1% | 35.1% | 100% of 17 |
| Crits taken | 34 | 30 | -10.3% | 47.0% | 100% of 17 |
| Redoubt procs | 89 | 88 | -0.9% | 26.5% | 100% of 17 |
| Holy Shield blocks | 128 | 130 | +1.5% | 12.5% | 88% of 17 |
| Absorbed by Light's Fury | 4,496 | 3,894 | -13.4% | 19.8% | 86% of 14 |
| Shield Specialization refunds | 109 | 110 | +1.0% | 10.6% | 100% of 17 |
| Mana at the end | 8,793 | 8,775 | -0.2% | 10.3% | 94% of 17 |

Modeled threat is each source's damage times its Righteous Fury multiplier; the log has no threat values. The
typical error is the sum over pulls of the distance between the simulated mean and the log, as a share of the
log's total. A pull's logged value should be inside the simulated 5-95% range about 90% of the time. Holy Shield's
59% says its damage per pull varies more in the log than in the simulation. White swings are 4.7% high in damage
with the count of swings 0.4% high. The absorb comparison leaves out the
three pulls with Templar's Bulwark. The later shield audit uses separate SPELL_ABSORBED rows.

### Wailing Caverns

| Measure | Log, all pulls | Simulated | Bias | Typical error per pull | Pulls inside the 5-95% range |
|---|---:|---:|---:|---:|---:|
| Modeled threat | 298,219 | 284,320 | -4.7% | 6.8% | 84% of 25 |
| Damage dealt | 129,348 | 122,411 | -5.4% | 7.1% | 84% of 25 |
| White swings | 56,395 | 52,975 | -6.1% | 10.9% | 84% of 25 |
| Seal of Fury | 16,525 | 16,276 | -1.5% | 8.1% | 88% of 25 |
| Judgement | 18,253 | 17,326 | -5.1% | 13.9% | 84% of 25 |
| Holy Strike | 10,720 | 10,837 | +1.1% | 13.7% | 84% of 25 |
| Consecration | 13,993 | 13,761 | -1.7% | 3.3% | 84% of 25 |
| Holy Shield | 9,794 | 8,294 | -15.3% | 23.5% | 76% of 25 |
| Retribution Aura | 1,190 | 888 | -25.4% | 36.7% | 72% of 25 |
| Shield spike | 2,478 | 2,054 | -17.1% | 25.5% | 76% of 25 |
| Melee damage taken | 1,874 | 1,505 | -19.7% | 24.1% | 88% of 25 |
| Your white swings | 468 | 445 | -4.8% | 8.0% | 80% of 25 |
| Blocks | 140 | 117 | -16.2% | 24.7% | 92% of 25 |
| Enemy misses | 41 | 41 | -0.9% | 59.0% | 96% of 25 |
| Dodges | 31 | 38 | +23.5% | 69.4% | 100% of 25 |
| Parries | 41 | 45 | +8.9% | 42.9% | 100% of 25 |
| Shield Specialization refunds | 84 | 69 | -18.1% | 28.3% | 88% of 25 |
| Mana at the end | 26,721 | 24,064 | -9.9% | 10.3% | 48% of 25 |

This run is 28 levels below the character and under world buffs, so it tests the rules far outside the levels
they were measured at. Two things in it are not modeled:

- In pulls 15 and 29 the time between white swings is about 1.2 s instead of the sheet's 1.65 s (20 of 25 and 22
  of 24 gaps; 27 swings each against 20 simulated). Eight pulls start with an attack power 175 above the others.
  The effect behind either is not identified.
- Blocks are 16% short: the enemies' swings are blocked 40% of the time, where the sheet's 6.2% plus 5.6 for the
  level gap, Holy Shield and Redoubt give 34%.

The global cooldown is 1.30 s under Warchief's Blessing's 15% haste: 32 pairs of consecutive casts on the global
cooldown are 1.28 to 1.36 s apart, and 1.5 / 1.15 is 1.30. In Zul'Farrak, without haste, the 46 pairs less than
1.7 s apart are all 1.48 s or more apart. The simulator shortens the global cooldown by the share haste shortens
the swing time. A replay casts at the recorded times either way. At 1.5 s it reported 46 of this run's casts per
replay as made during the global cooldown, and with the rule none. The effect that shortens the swing to about
1.2 s in pulls 15 and 29 leaves the global cooldown at 1.30 s there, and the export's swing time for a pull holds
only the haste of buffs in `constants.yaml`, so the simulator does not shorten the global cooldown for it.

The damage taken in this run is 3 a second.

### Open

- Enemies dodge less than the sheet plus the level term in both runs: 43 dodges in the 888 Zul'Farrak swings
  against 63 simulated, 31 in the 354 Wailing Caverns swings against 38. Parries are low in Zul'Farrak only (53
  against 66). Counted before the neutral rule, the Zul'Farrak dodge share by attacker count was 6.9% (1
  attacker, 87 swings), 4.0% (2-3, 302), 4.6% (4-5, 284) and 6.2% (6 or more, 129). Which attackers stood behind
  you is measured [below](#enemy-swings-from-behind-2026-12-11): 19% of the Zul'Farrak swings came from behind,
  where nothing is dodged or parried, and from the front the rates match the sheet. The tables above were
  simulated without that rule.
- Light's Fury absorbs 13% more in the Zul'Farrak log than simulated, where the simulated pool is 88% of the
  latest seal hit.
- Krol'dok and Badlands sessions have no export with a matching log and are not replayed.

## Blocks hidden by a full absorb (2026-12-11)

The parser counts a swing logged as `SWING_MISSED ABSORB` as `block_absorbed` when a Mithril Shield Spike hit
lands on the attacker within `pulls.spike_after_block_s` (0.12 s) after it. This is the rule measured above for the
simulator: the spike answers every block the log shows (343 of 343), and beyond those only 17 of the 39
Zul'Farrak swings logged as absorbed in full. One spike answers one block, and a block the log shows from the same
attacker takes the spike first. A blocked melee special draws a spike and a blocked ranged attack does not: in
the December logs the spike follows 123 of 123 blocked Strikes, 84 of 84 Cleaves, 18 of 18 Mortal
Strikes and 5 of 5 other melee specials, 0 of 15 blocked Shoots, 0 of 7 Hooked Nets and 0 of 1 Boulder, and 12 of
166 blocked Bladestorm hits. The parser lets a blocked special take a spike, so that its spike is not read as a
hidden block. The block rates by Holy Shield and Redoubt state, `blocks`
and `SPIKE_PER_BLOCK` include the hidden blocks. Without a shield spike nothing marks them, and the swings stay
`absorb_full`. The Krol'dok Resolve healing per block keeps the blocks the log shows, because its heals are
paired with those.

Run on the log of 8 December (`WoWCombatLog-120826_223605.txt`, 59 pulls: 40 in Krol'dok Stronghold, 19 in
Zul'Farrak), the parser counts 17 `block_absorbed` and 22 `absorb_full` in Zul'Farrak, the simulator's 17 of 39,
and 97 and 77 in Krol'dok. The spike line always follows the absorbed swing at a later timestamp: by 0.016 to
0.026 s in Zul'Farrak and 0.009 to 0.038 s in Krol'dok (n 97). The nearest spike that is not matched comes 0.456 s
after an absorbed swing. With the hidden blocks counted, Holy Shield and Redoubt still add about 26 points of
block each over every swing, against the 30 of their tooltips. [The next section](#enemy-swings-from-behind-2026-12-11)
has the cause. The model's built-in `SPIKE_PER_BLOCK` is pooled with the hidden blocks: 2,759 spike hits on 2,481
blocked swings in the logs of 5, 6 and 8 December (1.04, 1.13 and 1.14 by log) give 1.11, where the 476 blocks the
5 December log shows gave 1.21. The part above 1 is the blocked melee specials.

## Enemy swings from behind (2026-12-11)

An enemy that stands outside the front 180 degrees of your facing is never dodged, parried or blocked. Against the
enemies in front of you Holy Shield and Redoubt add the 30 points of block their tooltips state. All of this is
Forever client output read from the archived logs; none of it is a mock result.

Every line with an advanced block gives its unit's position and facing (fields 14, 15 and 17: x, y, and the
facing in radians). The bearing from you to an attacker is atan2(dy, dx) less your facing. That reading was
checked on your own white swings, which need the target in front of you: over 1,489 of them the target is within
90 degrees of your facing in 99.4%, with a mean bearing of 0.3 degrees.

The parser places each swing at you from each unit's advanced block nearest in time, before or after the swing,
when both are within `pulls.position_max_age_s` (3 s). Over the 24 logs of 7 November to 10 December (22 have
pulls) it places 49,798 of 49,930 swings. The counts in this section were taken before creatures with the
neutral reaction bit counted as attackers ([below](#creatures-with-the-neutral-reaction-bit-2026-12-11)), which
adds 84 swings in Zul'Farrak and 23 elsewhere in the logs of 6 to 10 December:

| Where the attacker stood | Swings | Missed | Dodged | Parried | Blocked |
|---|---:|---:|---:|---:|---:|
| In front, within 90 degrees of your facing | 43,668 | 7.70% | 6.39% | 6.20% | 24.69% |
| Behind | 6,130 | 6.74% | 0.93% (57) | 0.78% (48) | 1.66% (102) |

By bearing, from an analysis script that takes each unit's nearest position at any distance in time and counts
creatures with the neutral bit as well (50,494 swings):

| Degrees from your facing | Swings | Missed | Dodged | Parried | Blocked |
|---|---:|---:|---:|---:|---:|
| 0 to 30 | 28,559 | 7.93% | 6.47% | 6.36% | 24.61% |
| 30 to 60 | 11,264 | 7.29% | 6.53% | 6.22% | 25.09% |
| 60 to 90 | 4,422 | 7.46% | 5.90% | 5.81% | 23.52% |
| 90 to 105 | 1,418 | 7.55% | 1.41% | 1.48% | 4.02% |
| 105 to 120 | 1,090 | 6.24% | 1.38% | 0.64% | 1.93% |
| 120 to 150 | 1,735 | 6.74% | 0.58% | 0.75% | 0.92% |
| 150 to 180 | 2,006 | 6.68% | 0.65% | 0.65% | 0.50% |

The three rates step down at 90 degrees and misses do not. The dodges, parries and blocks that remain behind you
are most frequent just past 90 degrees. Reading them as swings from the front placed with a position from before
you turned is an interpretation; the logs cannot separate that from a small real chance.

The limit of 3 s matters for the rates. A miss, dodge or parry line has no advanced block, so the attacker's
position at an avoided swing comes from another of its lines, usually its previous or next landed swing. With a
limit of 1 s the parser leaves 1,998 swings unplaced (4.0%), and 81% of those are misses, dodges and parries. The
placed swings then show 5.54% dodged and 5.50% parried from the front, and block bonuses one to two points
higher than below. With 3 s, 132 swings stay unplaced.

### Share of the swings from behind

12.3% of the placed swings over all logs. By log it is 9.6% to 16.0% for the 15 logs with 1,000 swings or more.
The three logs the model's defaults come from have 13.6% +/- 0.8 (5 December), 13.9% +/- 0.6 (6 December) and
13.7% +/- 0.7 (8 December). By zone, for zones with 500 swings or more:

| Zone | Swings | From behind |
|---|---:|---:|
| Shadowfang Keep | 4,090 | 8.8% |
| Blackfathom Deeps | 1,667 | 9.2% |
| Scarlet Monastery | 7,908 | 9.3% |
| Ruins of Lordaeron | 2,533 | 9.6% |
| The Deadmines | 2,280 | 9.7% |
| Excavation Site: Wetlands | 2,165 | 11.5% |
| Wailing Caverns | 3,125 | 11.7% |
| The Drowned City | 4,737 | 12.1% |
| Uldaman | 2,305 | 12.7% |
| Krol'dok Stronghold | 4,148 | 12.8% |
| Razorfen Downs | 4,710 | 13.2% |
| Razorfen Kraul | 2,099 | 14.2% |
| Dalaran | 1,480 | 16.8% |
| Gnomeregan | 4,206 | 17.7% |
| Riverglades | 669 | 18.2% |
| Zul'Farrak | 804 | 19.4% |
| Atal'Byzal | 582 | 32.5% |

By the number of different attackers within 3 s of the swing (analysis script): 7.8% with one attacker, 12.5%
with two, 12.0% with three or four, 14.5% with five to seven and 12.6% with eight or more. A swing from behind
costs more: in the logs of 5 to 8 December the mean damage of a swing, avoided ones counted as 0 and the absorbed
part included, is 67.7 from the front (7,079 swings) and 79.5 from behind (1,148).

### Block bonuses against attackers in front

Block rate with nothing up, and the points each buff state adds to it, over the swings from the front with the
hidden blocks counted:

| Log | Nothing up | Redoubt | Holy Shield | Both |
|---|---:|---:|---:|---:|
| 5 December | 8.0% (n 499) | +29.0 +/- 2.1 (n 767) | +19.5 +/- 3.2 (n 222) | +53.1 +/- 3.2 (n 265) |
| 6 December | 7.1% (n 701) | +29.7 +/- 1.7 (n 1,178) | +32.6 +/- 2.6 (n 408) | +60.5 +/- 2.1 (n 606) |
| 8 December | 7.0% (n 528) | +29.8 +/- 1.9 (n 924) | +32.4 +/- 2.8 (n 376) | +55.0 +/- 2.4 (n 524) |

Over every swing the same three logs give +25.6, +25.6 and +26.7 for Redoubt and +18.2, +29.2 and +28.5 for Holy
Shield. The talent texts saved on 9 and 10 December read "increase your chance to block by 30%" (Redoubt rank 5)
and "Increases chance to block by 30%" (Holy Shield), and the character sheet shows 36.12% block with Holy Shield
up against 6.12% without. The model's `HS_BLOCK` and `REDOUBT` are 0.30 again and `FIGHT.BEHIND` (0.14) takes the
swings from behind out of dodge, parry and block. The old 0.24 and 0.235 were fits over every swing without the
hidden blocks.

Two things in the table are not explained. Holy Shield alone on 5 December is 3 standard errors under 30. Both
buffs together are under 60 in two of the three logs; an aura's last charge is logged 8 to 20 ms after the block
that used it, so a second swing in the same moment is counted under a buff that is already spent, which lowers
this column by an amount not measured.

### Dodge, parry and miss against the character sheet

The simulator's two runs showed fewer dodges and parries than the sheet. From the front the rates match it.
Zul'Farrak in the 8 December log (level 47 against levels 44 to 47): 648 swings from the front with 7.10% +/- 1.01
missed, 5.86% +/- 0.92 dodged, 7.10% +/- 1.01 parried and 6.16% +/- 1.99 blocked with nothing up (n 146). The
sheet of 9 December has 6.0 to 6.7% dodge, 7.05 to 7.09% parry and 6.1 to 6.2% block. The 156 swings from behind
have one dodge and one parry, and over all 804 swings the rates are 4.85% dodged and 5.85% parried. Wailing
Caverns on 9 December (level 48 against levels 17 to 21): 309 swings from the front with 12.30% +/- 1.87 missed,
9.06% +/- 1.63 dodged, 13.27% +/- 1.93 parried and 17.95% +/- 4.35 blocked with nothing up (n 78), where the sheet
with Classic's 0.04% per point of skill difference gives 11.7%, 11.6%, 12.65% and 11.7%. Each Wailing Caverns
rate is within 1.6 standard errors of that, and the Zul'Farrak dodge rate is 1.4 under the 7.1% the simulator
uses (the sheet with its level term).

### Effect on the stat weights

The default output with `BEHIND` 0.14 and both bonuses at 0.30, against 0 and the old 0.24 and 0.235, for the
3-mob pull: Dodge and Parry 4.20 to 3.47 per 1%, Block 4.09 to 3.13 per 1%, Defense 0.78 to 0.67, Agility 0.42 to
0.37, Block value 2.27 to 2.31. The single-target scenario takes a share of 0.08 (7.8% of the 4,890 swings taken
with one attacker): Dodge and Parry 6.92 to 6.64, Block 5.84 to 5.56, Block value 3.10 to 3.52, Spell power 1.58
to 1.61.

## Zul'Farrak rotation groups (2026-12-13)

The 9 December replay includes two Scarabs that attacked during pull 57. Counting them moves the pull
from three attackers to five. Its two Consecration casts bring the total for packs of five or more to 37.
The replay covers one Gahz'rilla pull, two single attackers, four packs of two to four and nine packs of
five or more. See the [neutral creature counts](#creatures-with-the-neutral-reaction-bit-2026-12-11).

## Creatures with the neutral reaction bit (2026-12-11)

A creature whose unit flags carry the neutral reaction bit (0x20) keeps that bit while it fights. The parser
took only the hostile bit (0x40) for an enemy, so these creatures were in no pull: not among the attackers, not
in `incoming_melee`, and your damage to them was not counted. Counted on `SWING_DAMAGE` and `SWING_MISSED`
lines aimed at you in the seven logs of 6 to 10 December:

| Log | Creature, flags | Swings at you |
|---|---|---:|
| 8 December, Zul'Farrak | Scarab, 0xa28 and 0x10a28 (9 GUIDs) | 84: 45 hits, 16 absorbed in full, 7 blocked in full, 6 misses, 4 dodges, 6 parries |
| 9 December, Wailing Caverns | Kresh, 0x10a28 | 19 |
| 9 December, Wailing Caverns | Deviate Guardian, 0xa28 | 2 |
| 6 December, Uldaman | Stonevault Oracle, 0xa28 | 2 |

Your damage events on creatures with the neutral bit: 221 on the 9 Scarabs, 104 on Kresh, 1 on a Snake that never
attacked. One spell hit on you comes from a creature with the friendly bit (a Krol'dok Shaman with flags 0x1112,
6 December) and stays out.

With the neutral bit accepted (`parse_combatlog.is_hostile_npc`), the 8 December log parses as follows.
Krol'dok Stronghold is unchanged (40 pulls, 1,934 swings, 194 attackers). Zul'Farrak keeps its 19 pulls and their
start times, and goes from 804 to 888 swings, 77 to 86 attackers and 739 to 743 s; 81 of the 84 Scarab swings were
inside a pull's time before, and 3 extend pulls 43 and 51. Pulls 43, 48, 49, 50, 51, 52 and 57 gain 6, 8, 12, 7,
6, 15 and 30 swings. Fully absorbed swings in Zul'Farrak go from 39 to 55, of which 23 have the shield spike
(`block_absorbed`), up from 17. The 9 December log goes from 29 to 31 pulls: a Kresh fight of 8 s and two swings
of a Deviate Guardian are pulls now, and two pulls that had a Deviate Crocolisk as their one attacker also have
Kresh and start earlier (by 4.5 s and 0.3 s).

In the simulator's Zul'Farrak replay the Scarabs' swings use Holy Shield charges, proc Redoubt and Reckoning and
give Shield Specialization refunds. With them counted on both sides, Redoubt procs are 89 in the log against 88
simulated (80 before), refunds 109 against 110 (104), Holy Shield's damage is 0.9% high (5.5%), mana at the end
0.2% low (5.0%), melee damage taken 1.3% low (3.0%) and modeled threat 1.0% high (1.4%).

A Zul'Farrak export written before the change (`fpl_inputs_zulfarrak_2026-12-09.json`) pairs with the log again:
`match_recordings` reads the attacker count and length of its 17 pulls from the log, and the encounter groups
become 1 boss pull, 2 with one attacker, 4 with 2-4 and 9 with 5 or more (5 and 8 before: pull 57 has 3 trolls and
2 Scarabs). The stored Wailing Caverns export does not pair, because two of its pulls start at another time, and
was exported again for the table above. `rotation_report.py` on a fresh Zul'Farrak export found no legal schedule
for pull 57 in its timed search and stopped; the search now returns the fixed casts alone for such a pull.

## Warchief's Blessing and the global cooldown (2026-12-11)

The saved tooltip for Warchief's Blessing (16609) gives 15% haste to spells and attacks and excludes raid instances.
Snapshots 64 and 67 show the same 1.500 s base global cooldown for Consecration, Holy Shield, Seal of Fury and
Holy Strike, both without and with the buff. The observed intervals support 1.500 / 1.15 = 1.304 s after the
first three spells. Keep 1.500 s after Holy Strike until there is evidence of a shorter interval.

I matched four local exports to their native logs with `build_item_scores.match_recordings` and read the player's
casts with `rotation_observations.extract_timelines`. The December 9 Zul'Farrak 02:04 export (snapshot 49)
and Wailing Caverns 20:31 export (55), plus December 11 Wailing Caverns (73) and Blackfathom Deeps (79),
gave 78 pulls. The export's pull-start haste multiplier was 1.15 on 47, 1 on 30 and unknown on one.
The configured haste buff was 16609. Pull-start observations cannot establish continuous uptime.

Within each pull I kept spells with a positive base global cooldown in snapshot 79, paired consecutive
successes and excluded pairs involving a cast time. The table groups by the spell that started the cooldown.
An early cast precedes 1.475 s, using the replay's 25 ms tolerance.

| First spell | No haste, pairs | Minimum (s) | 15% haste, pairs | Minimum (s) | Early with haste |
|---|---:|---:|---:|---:|---:|
| Consecration | 63 | 1.484 | 67 | 1.282 | 29 |
| Holy Shield | 61 | 1.483 | 77 | 1.294 | 36 |
| Seal of Fury | 33 | 1.483 | 35 | 1.291 | 25 |
| Holy Strike | 77 | 1.485 | 92 | 1.492 | 0 |

None of the 234 unbuffed pairs in the table were early. All 90 early buffed pairs fit 1.304 s within tolerance.
Holy Strike was the second spell in 38 of those 90 pairs. The sample supports applying haste by the preceding
spell. Player delays mean a minimum observed gap alone cannot prove the client's precise cooldown.

Keep individual ability cooldowns separate. With haste, the shortest repeat intervals were 7.991 s for
Consecration (39 pairs), 9.983 s for Holy Shield (52), 9.988 s for Holy Strike (75) and 7.990 s for Judgement (101).
Hammer of Wrath already shows a cast time of 0.87 s in snapshot 67 and 1.00 s in 64. Its base global cooldown
is 1.00 s in both. On December 11 the median native start-to-success time was 0.875 s with haste (14 casts)
and 1.004 s without (6). Prefer the logged start when available. Applying haste again to the hasted tooltip
would shorten it twice.

### Offline replay trial

Using the December 11 exports, I changed only the replay in memory. After constructing the rank actions, I used
1.500 / 1.15 s for Consecration (all ranks), Holy Shield and Seal of Fury on pulls with multiplier 1.15.
This reduced 54 global cooldown warnings to four. Two more disappeared with the same adjustment to Righteous
Fury and Blessing of Kings (one early pair each at 1.316 and 1.317 s). The last two came from Seal of the
Crusader before Blackfathom #43 and Wailing Caverns #13. The intervals to Seal of Fury were 1.371 and 1.310 s.
Recomputing the remaining cooldown from those pre-pull casts removed both warnings. Evidence for these
three additional spells is limited. The trial kept the original ability cooldowns, cast times and tolerance.

| December 11 run | Original global cooldown warnings | Trial warnings | Pulls without any replay issue, original | Trial |
|---|---:|---:|---:|---:|
| Blackfathom Deeps | 20 | 0 | 0/5 | 5/5 |
| Wailing Caverns | 34 | 0 | 17/31 | 26/31 |

The trial found a shared priority meeting the prevention requirement for each Blackfathom profile at width 128
and a 0.5 s step. Wailing Caverns native pulls 6, 7, 13, 23 and 34 still had ten mana shortfalls in total.
These are in-sample replay checks. Verify the proposed timings on new buffed and unbuffed pulls before treating
them as measured client rules. The implemented timing rules reproduced the warning counts above.

## Wailing Caverns mana accounting (2026-12-11)

I replayed the December 11 14:45 Wailing Caverns export with snapshot 73. All 31 pulls used the same projected
sheet and the recorded starting resources. The five pulls below had ten mana shortfalls after correcting haste.
The numbers are individual cast deficits in mana, in time order. The simulator clamps mana at zero after
an unaffordable cast, so the deficits are not independent measurements.

| Native pull | Recorded replay | Restore Warchief's Blessing mana | Also use full recorded block refunds |
|---|---|---|---|
| 6 | 9.3 | None | None |
| 7 | 2.2, 99.0 | 36.5 | 36.5 |
| 13 | 15.7, 82.9 | 3.4 | None |
| 23 | 16.0, 2.5, 65.0, 37.9 | 11.7 | 11.7 |
| 34 | 43.1 | 43.1 | 1.2 |

### Passive regeneration

Snapshot 73 records 10 MP5. The buff-independent sheet subtracts all 10. The rotation model starts with
that sheet's passive rate and adds the camp rate, which was zero here. It omits the 2 mana/s from Warchief's
Blessing. All 18 pulls at 1.15 haste had aura 16609 in the addon's starting buffs. All 13 at 1.00 lacked it.
The casting rate from GetManaRegen changed from 0.001 mana/s in snapshot 66 to 2.001 in 67.

For a native check, I used consecutive in-combat player power readings within five seconds of a recorded spend.
I excluded zero-length intervals, cap changes, either endpoint at full mana, intervals starting with a player cast
and intervals with a logged mana gain. The buffed group gained 523 mana across 386 intervals (233.407 s).
The unbuffed group gained zero across 307 intervals (202.349 s). Sampling and regeneration timing affect
these short intervals. The 2 mana/s trial uses the tooltip and character sheet. On pulls 13 and 23 the measured
mana budget remaining after known costs, gains, camp and estimated Spirit was 115.9 and 199.5 mana.
The buff predicts 116.2 and 203.5 over the respective sample spans.

To reproduce the middle column, add 2 to each buffed pull's base_mana_per_second and replay the same actions
with the same fight inputs. This cleared six of ten shortfalls. A production change should check the recorded
aura and avoid counting it twice if the sheet already includes it.

### Shield Specialization

For the last column I replaced the expected Shield Specialization returns with their logged amounts at their
recorded times, disabled extra simulated refunds and kept the same casts. This is a diagnostic for the recorded
sequence only. A different sequence could change the block opportunities.

At 12.796 s on pull 13, the replay credited 39.32 of 84 mana. At 6.288 s on pull 34, it credited 42.08 of 84.
The native Holy Shield charge count fell from three to two and from two to one, respectively. The simulator
had already spent its expected charges and discounted both refunds. Pull 34 was unbuffed. Even after restoring
the refund, the last Judgement was 1.2 mana short. The native readings rose from 207 at 60.406 s to 224 at
61.373 s, just after five seconds from Holy Strike at 56.126 s.

### Timing still to resolve

- On pull 7 the first Judgement at 1.992 s had 182 mana in the log and 162.1 in the buff trial. Between 18.192
  and 21.966 s mana rose from 376 to 529, including one 46-mana Judgement of Wisdom return. This leaves
  107 mana over 3.774 s. Crediting all recorded Wisdom returns without seal checks did not remove the deficit.
  The last reading of 306 is at Hammer of Wrath success, before its 295-mana deduction.
- On pull 23 Consecration at 17.301 s put the five-second boundary at 22.301 s. The replay spent Hammer of
  Wrath's mana at its modeled start (21.830 s). Native start and success were at 21.825 and 22.700 s. Mana rose from 536 at 21.116 s
  to 555 at success, without a logged gain. Resetting the five-second timer at cast start can miss regeneration
  during the cast. The exact timing of server regeneration remains uncertain.

Of 20 Hammer of Wrath successes in the two December 11 exports, two native casts crossed five seconds
since the previous mana spend. The other was Wailing Caverns pull 18. The last spend was at 16.504 s,
the cast ran from 21.147 to 22.022 s and mana rose from 912 at 20.788 s to 924 at success without a logged
gain. The next sample at 22.146 s showed 629, exactly 295 lower. Both examples support testing payment at
completion. They do not establish the server tick schedule. No mana assumptions changed in the production model.

## Pull effect timelines (2026-12-11)

I regenerated the model exports and performance reports from the native logs. Counts are effect records.
A refresh or stack change on the same target from the same caster stays in the same record.

| Run | Matched pulls | Player debuffs | External enemy effects |
|---|---:|---:|---:|
| December 9 Zul'Farrak, 02:04 | 17 | 44 | 442 |
| December 11 Wailing Caverns, 14:45 | 31 | 0 | 0 |
| December 11 Blackfathom Deeps, 16:09 | 5 | 5 | 0 |

Zul'Farrak had 19 effects carried into pulls, 171 refreshes and 65 applied-dose events. The report used snapshot
79 with the level 47 reference export for snapshot 2. Sixteen pulls had a rotation comparison. The remaining
pull had no encounter profile and still contributed observations.

In Blackfathom Deeps the log marked three Net applications, one Leech Poison application and a Blessing of
Blackfathom refresh as DEBUFF. That label alone does not establish harm. For both December 11 runs, removing
the new effects field left the per-pull records identical to the previous exports. No live client check was run.

## Advisor duration matches, 12 December 2026

The snapshot 97 refresh matched six earlier live duration predictions to distinct Blackfathom Deeps pulls.
Mean absolute error was 21.0 seconds. The largest miss was a 26.1-second prediction for a 101.0-second
Geilhast pull with four recorded targets. Two other Geilhast pulls lasted 29.6 and 26.0 seconds. The two
multi-enemy trash pulls lasted 43.8 and 35.4 seconds against forecasts of 17.7 seconds each. Ghamoo-ra
lasted 35.5 seconds against 31.6 predicted. No opening profiles or spend estimates were saved in these rows.
They support error reporting only. The correction and revised forecast checks use synthetic observations.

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
