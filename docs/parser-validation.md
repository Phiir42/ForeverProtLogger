# Combat log and simulator validation

<a name="parse_combatlogpy-vs-the-stat-weight-doc-2026-12-08"></a>

This page holds comparisons of a formula or the simulator against the logs that a change still depends on and
that the [facts register](facts.md) does not yet record. Add each new comparison as a dated section at the top,
with its sample and the command that produced it. Once its result is entered in
[config/facts.yaml](../config/facts.yaml), move the section to the [archive](archive/README.md) and list it in the index below.
The register holds the current values; the archived records are the history behind them.

## Consecration in a two-player dungeon, 28 December 2026

**Sample.** The Blackrock Depths visit of 27 December with one Priest: 22 pulls, 16 of them with 2 to 4 enemies, played with
`research/whole_kills.py` (first row) and `research/mana_rules.py`, mana, health and cooldowns carried from pull to pull and enemies
dying from the damage dealt, 20 trials an arm, with Holy Strike at its corrected size. Changes against the installed order, which leaves Consecration out for 2 to 4 enemies:

| Consecration last for 2 to 4 enemies | Survival cost | Fighting time | Threat |
|---|---:|---:|---:|
| Whenever the mana allows it | -4.1 (1.1)% | -2.3 (0.4)% | +12.6 (0.4)% |
| With 50% mana left | -3.1 (0.8)% | -2.2 (0.3)% | +10.7 (0.4)% |
| With 80% mana left | -3.2 (1.0)% | -1.2 (0.4)% | +5.7 (0.4)% |

In five full-group runs, replayed before that correction, the same change had no measurable effect on survival, so that order stays. The addon adds Consecration only in a
dungeon with exactly one other player, a Priest, as nobody has recorded or simulated another partner. One visit is a small sample, and no
fight has been played with this order yet.

## Krol'dok's block heal by zone and what it saves, 26 December 2026

**Size and rate** (logs of 6 to 25 December, 1,045 pulls with four or more pieces). A ready, isolated block healed in 2,932 of
3,027 cases. The normal heal was 44 in every zone that `config/biomes.yaml` lists as a Stronghold or City and 14 to 22 in every other one:

| Zones | Heal | Effective a block | Overheal |
|---|---|---:|---:|
| Krol'dok Stronghold, Zul'Farrak, Alcaz Prison, the Temple of Atal'Hakkar | 44 | 29 to 35 | 2 to 11% |
| Blackfathom Deeps (far below his level) | 44 | 7 | 83% |
| Maraudon | 14 to 22 | 12 | 5% |
| Outdoors | 14 to 22 | 13 | 1 to 13% |
| Wailing Caverns, Ragefire Chasm (far below his level) | 14 to 22 | 7 | 47 to 55% |

The check of the simulator against the logs (`pull_replay.validate`, 200 trials) had left the heal out in the Stronghold, Maraudon, the
Temple and most outdoor zones. In 118 pulls of the Temple, Maraudon and Ragefire Chasm its lowest health missed the log by 4.7 points
on average without the heal and by 4.0 with it, and the mean error went from -2.0 (0.6) to -0.8 (0.6) points. The replays behind the
ability orders and the run review don't include the heal. Putting it into the whole-run order comparison changed none of the four picks.

**Price after a short run.** With fewer than 30 blocks the scores use 28 a block, or 12 where the heal isn't doubled. Near his level the
measured price was 22 to 35. Far below it the typical price is too high until 30 blocks are logged: 29 blocks in Blackfathom healed 3.4 each.

**What it saves** (simulated: 7 carried visits, 312 pulls, today's gear, two sets of 24 trials, standard errors between visits). Per 45
pulls it heals 16,600. The priest heals 10,000 less and spends 0.61 (0.15) of a mana pool less. The lowest health is 2.1 (0.5) points
higher. With hits 1.4 times as hard, 0.65 to 0.89 (0.28) fewer pulls in 100 fall under 35% health. Stamina with the same survival cost:
65 (9) where it heals 44 and 28 in Maraudon at the recorded hits, 48 (7) and 20 at 1.4 times the hits. The logs can't confirm the healer's part:
regressed on 242 pulls, a point healed saves 2.0 times (95%: -0.4 to 5.4) the mana that a point of damage costs.

## Magic damage of trash in projected dungeons, 25 December 2026

A projected creature kept the spells of the recorded enemy it replaces, from dungeons of level 40 to 50. The table compares the projection
with trash in public Warcraft Logs runs of level 50 and higher dungeons: magic damage a second on the tank for each living enemy, direct and
periodic, after resistance, melee swings left out.

| | Before | After | Public logs |
|---|---:|---:|---:|
| Blackrock Depths | 7.7 | 7.8 | 8.2 |
| Blackrock Spire (public: the lower part) | 9.1 | 13.3 | 11.1 |
| Dire Maul | 9.7 | 24.2 | 22.4 |
| Scholomance | 10.1 | 24.2 | 23.0 |
| Stratholme | 9.9 | 19.0 | 18.3 |

**The rule** (`pipeline/trash_magic.py`): one rate per dungeon for creatures with a mana bar in the classic data and one for the others, from 219
runs. One frozen number per dungeon, set on 149 open runs, missed the direct damage of 70 unread runs by 0.105 on the log scale (mark 0.30); the
old projection missed it by 0.81. A rate per creature did better (0.04), but it would put a public table of creatures into the repository.
Classic spell timers were tried first and rejected: casters in Chris's logs cast 3 to 9 times less often.

**What it does to the advice** (his character at level 55 and raised to 60, same orders, healer and dice, two standard errors):

| Attackers | Survival cost at 55 | At 60 | Lowest health at 60 |
|---|---:|---:|---:|
| 1 | +1.9% (0.6) | +10.0% (0.9) | 90.1 to 89.1% |
| 2 to 4 | -0.5% (0.3) | +7.1% (0.6) | 70.1 to 68.1% |
| 5 or more | +3.3% (0.2) | +15.3% (0.5) | 57.2 to 52.6% |
| Boss | +0.4% (0.2) | +1.4% (0.6) | 58.5 to 57.9% |

Devotion Aura stays the choice at both levels, ahead of Retribution by 3.6 to 6.4%. No verdict on an owned item changes. At 55 the main orders and
openings stay; at 60 three orders change between ties. One of them, at 2 to 4 enemies, brings an opening with Seal of Fury that is 0.9% worse
in survival cost and 3% worse in threat than the old plan, because the search settles the order before the opening. Six complete sets at 60
keep their ranking, and each protects about a quarter less: Soulforge 18.0% instead of 23.5%, Lightforge 5.4% instead of 6.8%.

**Limits.** The rates were set on these runs, so the agreement in the first table only shows that the right creatures are drawn. Blackrock Spire
is 20% high. The public tanks have their own resistances. An enemy without a recorded death casts to the end of its pull. Periodic damage is
played as direct hits. The hit size is the dungeon's median hit, and bosses and Blackmaw Hold are unchanged. The scripts are on the desktop in
`inputs/local-comparisons/endgame/mechanics`.

## Who the projected enemies are, 25 December 2026

A dungeon Chris has not run is projected from his recorded pulls with each enemy replaced by one of the dungeon's creatures. This compares the
replacements with 82 public Warcraft Logs runs of the level 50 and higher dungeons, 2 to 25 December, 10 to 15 a dungeon. An enemy counts when
it fought the tank. Scripts and tables are on the desktop in `inputs/local-comparisons/endgame/enemies`; no player or report is named there.

**Two faults hid each other.** The projection had too few ordinary creatures, so its mean hit was 14 to 54% too high in five dungeons, and its
creatures had too little health. The catalog listed no ordinary creature for Dire Maul, Scholomance and Blackmaw Hold, so 41, 31 and 19% of
their enemies were creatures of his old dungeons moved up in level.

**Health follows one law.** Maximum health is the standard elite's of the level times the classic `HealthMultiplier` over 3, whatever the class:
533 of 561 creature and level pairs fit within 0.5%. Of the other 28, 24 are Upper Blackrock Spire's, at exactly 1.5 times the law. The classic
health times 1.30 was too low because classic casters have less health than fighters and Forever's do not, and because the ratio grows with level.

| Trash, projected before and after against the logs | Ordinary share | Mean health | Mean hit before armor |
|---|---:|---:|---:|
| Blackrock Depths | 0.56, 0.72 (0.72) | 6,024, 4,866 (4,523) | 367, 294 (320) |
| Lower Blackrock Spire | 0.13, 0.36 (0.36) | 9,534, 9,128 (9,754) | 485, 454 (401) |
| Dire Maul | 0.42, 0.39 (0.40) | 8,689, 10,388 (11,627) | 516, 582 (594) |
| Scholomance | 0.32, 0.36 (0.37) | 8,081, 9,566 (9,211) | 519, 530 (453) |
| Stratholme | 0.25, 0.39 (0.39) | 9,035, 9,302 (9,352) | 558, 529 (488) |
| Blackmaw Hold | 0.19, 0.48 (0.49) | 8,927, 7,228 (7,418) | 466, 328 (302) |

The logs' values are in parentheses. Their hits are those at the creature's full attack power, because a lowered attack power is the group's doing.

**Confirmed on 70 runs not read before** (61 reports, marks and values fixed first, one look on 25 December, 8:39 AM ET).

| Test | Mark | Result |
|---|---|---|
| Health law, bosses included | 85% of creature and level pairs within 0.5% | 545 of 593 (92%); most misses are Upper Spire creatures at 1.5 times |
| Ordinary share | 5 of 6 dungeons within 0.08 | 5 of 6; Dire Maul has 0.54, not 0.40 |
| The four logged hits | within 10% | 4 of 4 (0% off, Gordok Brute 3% above 1,600) |

Dire Maul's share differs by wing and group, so take its 0.40 as good to about 0.14.

**What it does to the advice** (his character at level 55, and raised to 60; the old enemies against the new ones, same healer and same dice).
The pulls get easier: survival cost falls by 4 to 15% at 55 and by 0 to 8% at 60. No aura changes, and none of 1,206 scores of 402 purchasable
items changes sign outside its margin (rank correlation 0.99). At 55 one owned item's thin Keep, Horns of Eranikus, becomes Sell; at 60 no
verdict changes. The old ability orders were then scored on the new enemies with the same dice:

| Order changed for | Survival cost of the old order against the new | Threat |
|---|---:|---:|
| 2 to 4 enemies, 55 and 60 | 0.0 and 0.0% | 0.0 and 0.0% |
| 5 or more, 55 | +0.6% (error 0.16) | -1.0% |
| 5 or more, 60 | -0.2% (0.1) | +1.5% |
| Boss, 55 | -0.2% (0.4) | 0.0% |
| Boss, 60 | +0.9% (0.2) | -1.8% |

At 60 with 5 or more enemies the search missed the better old order, because it compares only close neighbours of its first result. A refresh keeps
the installed order unless another wins both batches and the confirmation (`live_encounters.incumbent`), so that loss should not reach him.

**Limits.**

- The ordinary share is set to the logged one, so its agreement is no test. Health and hits are not fitted to the dungeon, except the hits of four
  creatures (`LOGGED_HIT`) and Blackmaw Hold's (`LOGGED_TRASH_HIT`), which has no classic damage.
- Melee a second for each living enemy stays 48% too high in Scholomance, 27% in Blackmaw Hold and 18% in Stratholme and Blackrock Depths. The
  logged enemies land 0.23 swings a second in Scholomance and 0.25 in Blackmaw Hold, the projected ones 0.29, because those keep the swing times
  of the recorded enemy and casters stand and cast.
- Dire Maul's health stays 11% low because groups meet more of the North wing's stronger elites than the placements hold. Creature by creature
  it fits.
- Until 26 December the catalog listed no boss for Blackmaw Hold, so its boss pulls held elites. Its seven bosses now share one hit (652 per
  2.0 seconds, 1.54 times its elite trash) and one health (7.1 / 3 of a standard elite), the means over the seven in 18 public runs
  (`LOGGED_BOSS`). Single bosses hit 38% less to 39% more. Their own abilities aren't modelled: the replaced recorded boss's stay.
- Hits are given per 2.0 seconds. A creature that swings faster hits smaller, so block takes more from it than the projection says: a Gordok Brute
  hits for about 1,150 and is projected at 1,600.
- Direct magic from trash was 1.7 to 3.0 times the projection's in these dungeons, also on the unread runs. The section above corrects it.

## What the healer pays for extra damage, 25 December 2026

A test with the dice of enemy swings (24 December) found that the healer's mana answers extra damage 0.49 times as strongly as in
the simulator (0.28 to 0.70). All logs start before noon on 22 December. Scripts are on the desktop in
`inputs/local-comparisons/endgame/healer`; the rows come from `python pipeline/incoming_healing.py --log`.

**Two faults in reading her casts made the simulated healer too dear.** Of 2,724 heals taken for direct heals, 492 were Holy Nova
(228, 4% of maximum health each), Prayer of Healing (141, 9%) or Vampiric Embrace (123, 0.4%). Each small one set a size and a
threshold for the model and was charged a full direct heal, so the model cast 1.2 times her direct heals. Shields and
dispels on the character counted as heals in the logged total, which hid the error: 1.02 of the log before, 1.31 of the same pulls
when only heals are counted, at the price she pays. That price is 0.85 of the logged cost for Lesser Heal, Heal and Greater Heal, read
from the falls of her mana bar ([facts](facts.md), healer.heal_price).

| Replay over log | All 1,065 pulls, before | After | 5 to 22 December, fitted on earlier pulls |
|---|---:|---:|---:|
| Mana for heals on the character | 1.31 | 1.07 | 1.07 |
| Direct heals cast | 1.20 | 1.05 | 1.17 |
| Heals over time cast | 1.01 | 1.01 | 0.67 |
| Effective healing | 0.98 | 0.97 | 0.93 |
| Lowest health read (log 0.687, 0.687, 0.696) | 0.680 | 0.684 | 0.679 |
| Deaths (log 9, 9, 4) | 7.8 | 5.8 | 0.8 |

The last column is the check on pulls the fit had not seen. Its mana agrees partly because too few heals over time offset too many
direct heals: she cast more Renews in December. Deaths come out slightly worse than before.

**The 0.49 itself was partly noise.** On the same 894 pulls, mana against damage taken gives 0.78 (0.74 to 0.83) of the simulator's
slope, and 0.83 without the unaimed heals. The dice give 0.57 (0.30 to 0.84) and 0.59, too wide to tell apart from that. Tried one at a time and
left out, because none closed a third of the gap: a price that follows the size of the heal, a size that follows the
missing health, heals over time by the clock, each session's own prices, and heals broken off when they are no longer needed.

**No advice we tested changes** (level 54 character, snapshot 321, and a projected level 60 character; heals over time at a chance of
0.811, a little above the 0.744 that ships). The healer's mana for a pull falls by 11 to 15% with 2 or more enemies. On two
sets of dice the orders, the reserve, the opening seals and Devotion stay in all four pull sizes. No owned item's verdict and none of 3,340
comparisons turns from upgrade to downgrade or back; scores move by a median 1.9 points of Stamina.
At 60 a safe and a threat set keep their distance (-0.9% against -0.7% survival cost, standard error 1.2).

**Averaged over other healers it isn't a half either.** On public Warcraft Logs dungeon runs with tanks of level 55 to 60, the luck of a swing is its
result against the same tank's other pulls, and the healer model is fitted to each class. One frozen test on 120 locked runs (2 to 24
December, 118 healers, 5,712 pulls) gave 0.81 (0.67 to 0.96) of the simulated slope for heals aimed at the tank; the prediction was 0.8, with
0.5 and 1 excluded. Priests gave 1.10 (0.89 to 1.31), druids 0.35 (0.13 to 0.56). Heals aimed at anyone gave 1.36 (1.09 to 1.63) where 1 was
predicted, and we can't say why. So the healer's mana isn't discounted any further.

The survival cost's two rates were measured with an older healer. On snapshot 321 `seal_comparison.py --rates` gives 1.40 and 0.284
with the old fit and 1.038 and 0.240 with this one, against 1.198 and 0.327 in `survival_cost.py`. They weigh parts of the
objective and changed no choice either, so they stay as they are until Chris decides otherwise.

## How much can be pulled safely, 24 December 2026

Can the risk of a pull be known before it starts, well enough to say how much more to add? No simulator unless a row says so.
Trash fights in dungeons near his level, 7 November to 22 December (before noon): 990 fights, 32 visits, 67 with the lowest health
under 35% or a death, 42 with 8 or more enemies in the first 8 s. Marks were fixed before each result. Ranges are 95% over whole
visits, or over tanks. Scripts, reports and the frozen models are on the desktop in `inputs/local-comparisons/defensible/pulls`.

**What one more enemy costs.** Damage a second inside a fight goes as the enemies on him to the power 0.93 (0.86 to 1.00), and the
share of blocked swings doesn't fall as they become more (power -0.02 to +0.17). Above 7 enemies there are 397 seconds only. In 351
sets of the same first pack with and without extra enemies, each extra one goes with 0.31 health bars more damage (0.24 to 0.37), a
lowest health 7 points lower and 5.8 s more. His health, mana and cooldowns at the start don't differ by pull size. Bigger pulls hold
weaker enemies: health per enemy goes as their number to the power -0.28.

**Three forecasts of a fall under 35%**, each visit forecast from the others. The outside check scored the frozen models once on
public logs of 50 other tanks (2,084 trash pulls, 134 falls, most at level 60), with one new starting level for each model.

| Forecast from | Gain in log score over the number of enemies, his logs | Other tanks |
|---|---:|---:|
| the first wave's total health over the group's usual damage a second | +0.010 (-0.001 to +0.020) | +0.027 (0.016 to 0.039) |
| planned damage by creature | +0.012 (0.002 to 0.021), after a repaired input | the same as the row above, +0.0004 (-0.005 to +0.006) |
| planned damage and his state at the start | +0.005 (-0.005 to +0.015) | not scored |

With t = total maximum health of the first wave / enemy health that the group kills a second, the first row is
1 / (1 + exp(8.7441 - 1.2119 log2 t)): 3% at 20 s, 9% at 40 s, 25% at 80 s. It ranks other tanks' pulls (AUC 0.75 against 0.62 for the
number), but its level doesn't carry over: 100 falls forecast against 134. For 8 or more enemies it forecast 14.9 against 11 there.

**Why it sets no pull size.** One of his 42 pulls of 8 or more ended in his death. Even 42 without one would leave a rate of up to 7%
possible, and 299 are needed to show one under 1%. The other tanks died in 5 of 147. Tanks choose their pulls, so a pull that somebody declined
may be worse than it looks. The simulator on planned pulls has 0.04 of the logged falls under 35%, or 0.31 with late arrivals, where 0.67 to 1.5
was required. Replays of recorded pulls don't have this fault. A comparison of late arrivals with planned enemies failed its check on
made-up fights and was dropped.

## Enemy damage in level 50 and higher dungeons, 24 December 2026

Blizzard's hotfix of 1 December 2026 raised enemy damage in "high-level (50+) dungeons" by 10%. The projection of a
dungeon not yet recorded gave an unmeasured creature its classic melee hit times 1.18, fitted on creatures of level 15 to 48.

| Same creatures in public Warcraft Logs runs, after over before 1 December | Melee hit before armor (95%) |
|---|---:|
| Blackrock Depths | 1.093 (1.085 to 1.104) |
| Sunken Temple | 1.097 (1.091 to 1.103) |
| Maraudon (control) | 1.001 (0.997 to 1.007) |
| Zul'Farrak (control, 3 runs after) | 0.997 (0.989 to 1.003) |

67 runs of 17 November to 22 December, equal creature level, attack power without a debuff. Creature spells rose by 1.087
(1.067 to 1.111) in Blackrock Depths and 1.099 (1.059 to 1.167) in Sunken Temple. Maximum health did not change.

**Classic hits at level 50 and up.** Elite creatures of Blackrock Depths with 20 or more hits (21) hit 1.154 (1.141 to 1.166)
times their classic value before 1 December and 1.227 (1.209 to 1.252) after it. These medians include hits under other
groups' attack power debuffs, so they are a few percent low. 1.18 holds above level 48, and the change goes on top of it.

`boss_spells.damage_tuning` now multiplies by 1.10 the classic hit, a boss's unmeasured spells and what a recorded enemy of a
lower dungeon lends to a creature of these dungeons. A creature measured in Chris's own logs keeps its measured hit, because
all his runs of such dungeons came after the change.

**Effect at level 54.** Two full builds on the same seeds, snapshot 321, inputs from before 22 December. The second
put 10% on all damage of the projected enemies there, slightly more than the code does. The damage of the planning pool rises by 2.7% and the survival cost by 1.6 to 5.4%. No order, opening seal, aura or Wear, Keep or Sell verdict
changes. 3,160 listed item scores move by a median 0.5 Stamina, 90% of them by at most 2.2. Stratholme, Dire Maul and
Scholomance do not count yet at that level.

## Effects of choices tested with the game's dice, 24 December 2026

Pulls in which he chose differently also differ in other ways, so they can't show what a choice does. The rolls of enemy swings
don't depend on his choices. "Luck" is the sum over the melee swings of a pull of the rolled result minus the result expected from
his sheet and buffs, times that enemy's usual hit. The tests were written and frozen on simulated logs, then run once on 894 pulls
near his level (19 visits, all before noon Eastern on 22 December). Intervals are 95%, resampled by visit.

| Response to one health bar of extra enemy damage | Logged over simulated |
|---|---|
| Lowest health | 0.94 (0.65 to 1.23) |
| Healer mana | 0.49 (0.28 to 0.70) |
| Healer mana, level 45 and up (207 pulls) | 0.68 (0.14 to 1.22) |

A later rerun gave 0.54 for healer mana, 0.61 without the heaviest pull and 0.50 to 0.62 without any one visit. Luck does not
predict the healing in the pull before it. Healing received agrees too (0.96), but it must nearly equal the damage in a pull he
survives, so it doesn't test the healer. Afterwards the gap was split: the real healer overheals less after bad luck and the
simulated one more, and the simulated one adds casts of Renew. Most of the gap is cheaper casts in the log, a third of it explained.

With healer mana counted at 0.7 and 0.5 of today, no aura, order, opening seal, verdict on an owned item or sign of 3,304 item
comparisons changes. Threat gains 7 and 13% against Stamina with 2 to 4 enemies. The healer model stays, because the error isn't
shown at his level and no advice depends on it. About 450 more pulls near his level would settle it.

- **Enemies on somebody else.** Their next swing within 3 s was at him after 58% of 305 Holy Strikes that landed and 30% of 27 that were
  avoided (28 points, 8 to 43). Only 8 of the 27 were misses, which alone prove nothing.
- **Comparing his own timing is biased.** In simulated logs, where the truth is known, the moments he pressed Holy Shield make it look
  28% better than it is.
- **Overlap.** From level 45 up his casts match the installed order of 24 December at 50% of the free global cooldowns, but
  throughout only 46 of 542 windows of 10 s and 2 of 207 pulls.
- **A coin at every pull** would need 503 to 3,361 pulls to show the simulated 5.7% less damage of Devotion against Retribution,
  and 236 to 1,580 to show the 7.6% of the advice, followed exactly, against his own casts (80% power).

## Forecasts and replays against the logged pulls, 24 December 2026

Does the simulator predict fights from what was known before them, and would the measured errors change advice? Code
c2e7ec61, logs of 12 November to 22 December 2026 (before noon). No run was held out for today's model: Sunken Temple, the
last one, was used in later fits. The marks were fixed before the results. Ranges are 95% and ± is two standard errors. The
scripts are on the desktop in `inputs/local-comparisons/combat/predict`.

**The character sheet against enemy swings.** 15,492 melee swings from the front in 613 pulls, 9 to 22 December, enemies at
most 2 levels above the character, sheet from the last addon snapshot before the swing.

| | Forecast over logged |
|---|---:|
| Miss, dodge and parry | 1.02 (0.99 to 1.05) |
| Block chance | 1.07 (1.05 to 1.10) |
| Hit after armor, without Iron Creed | 1.01 |
| Points a partial block takes off (58 to 95) | 1.00 |
| Critical hits | 1.00 (0.92 to 1.11) |

Blocks are too many only while Redoubt is up. On 8,533 swings with the facing seen less than 1 s before, Redoubt adds
27.0 ± 1.1 points and Holy Shield 30.5 ± 2.0. At level 52 and above Redoubt adds 27.9 ± 1.7, inside the 27 to 33 that
`block.redoubt` allows, so the value stays at 30.

**A coming run.** 16 runs, 57 groups of 5 or more pulls of one size, each forecast from evidence cut at its start. The mean
absolute log error of the damage taken a second was 0.267 for the planner, 0.272 for the last run's average and 0.330 for
the weighted average of earlier runs. The planner is 2% better than the last run's average (29% better to 37% worse),
and the mark was 10%. In December the simulator itself, given the real pulls and casts, accounted for 0.065. The recorded
pulls in the plan matched the next run, and the projected dungeons brought enemies about 3 levels higher that hit 16% harder.

**Chris's level in old sessions.** `rotation_cumulative.weigh` estimates 47, 50, 50 and 51 for the runs of 14, 15, 16 and 18
December, where the talent points show 49 to 50, 51 to 52, 52 and 53 to 54. With the true level the error is 3% smaller
(18% smaller to 19% larger): 22% smaller in December and 9% larger in November. No order, opening seal, aura or item
verdict changes. The estimate stays.

**One-enemy pulls.** The build's planning pull takes 598 damage and 29 recorded pulls played with the same advice take 325,
against 334 logged. Hits grow by 4.6% for each enemy level, but the damage that gets through grows by about 10%: a block takes
off a fixed number of points, and the character avoids and blocks fewer swings of a higher enemy. The estimated level adds 12% to the planning pull.

**Chris's own casts.** Replayed with the logged enemies, swing times and hit sizes, 444 pulls of 8 runs give 5,227 damage
taken a pull against 5,150 logged with 5 or more enemies, and 2,476 against 2,388 with 2 to 4. Logged healing changed by
0.71 (0.46 to 0.90) of the simulated amount.

This does not show that the advice would lower his damage. Regressing the logged damage on the simulated advice and on the
simulated difference between his casts and the advice gives a slope near 1 whatever the simulator says about the advice,
because the two add up to the replay of his casts: with Holy Shield's bonus halved in the simulator the slope stayed at
0.87. Don't use that regression to judge advice. Seal of Fury's absorb has support in the logs: 1.37 (0.84 to 2.06) of the
modeled size.

**All corrections at once.** With the true level, damage 14% lower, Redoubt at 27 points and the healer's response at 0.71,
no order, opening seal, aura or Wear, Keep or Sell verdict changes, nor with pulls 31% shorter instead of the lower damage.

## Enemies on the party, taunts and Seal of Fury, 24 December 2026

What brings a lost enemy back, what does a mark on it gain, and does Seal of Fury lapse? 49 logs of 7 November to 22
December 2026; "early" is up to 13 December (970 grouped pulls, 22 visits), "recent" is 14 to 18 December (207 pulls, 4
visits). An enemy counts from its first swing at a party member. Pets are left out. The scripts are on the desktop in
`inputs/local-comparisons/combat/threat`.

| One second after an enemy turned to someone else | Healer, early | Healer, recent | Others, early | Others, recent |
|---|---:|---:|---:|---:|
| Moments per visit | 13.0 | 13.8 | 64.7 | 69.2 |
| It stays this much longer if you leave it, median | 4.5 s | 7.1 s | 5.1 s | 4.6 s |
| Damage to the victim in at most 20 s | 148 | 497 | 203 | 361 |
| The same swings on you | 79 | 181 | 125 | 166 |
| It dies within 3 s | 4% | 5% | 13% | 18% |
| You went for it within 5 s | 42% | 15% | 45% | 31% |
| A taunt was possible at once (Judgement ready, Seal of Fury up, within 10 yards) | 19% | 18% | 21% | 19% |

**Attacking them, in the party replay** ([method](../research/docs/party-sim.md)), as the difference from the control of
"Attacking loose enemies" below. Going only for the healer's enemies takes 0.6% (development) and 0.7% (held out) off the
damage to all teammates and adds 0.2% to yours. Going for every loose enemy takes off 3.6% and 3.1% and adds 1.1% and 0.7%.
No plan shows a saving in deaths. Moving only the Judgements shows nothing measurable.

**After the taunt.** In the first 3 s none of 59 taunted enemies hit someone else (early 2 of 491). At 3 to 6 s 9% did early
and 21% recently (8 of 39), and at 6 to 10 s 13% and 38% (10 of 26). Hitting the enemy again within 5 s made no clear difference.

**The client's warning.** Your target's threat status falls to 2 (on you, but someone has more threat) before a loss in 20 of
43 cases, and at least 1 s before it in 9. Of the targets at status 2, 14% are lost within 3 s, against 2.1% at status 3.
Too late and too rarely right for a cue (164 pulls, 9 to 18 December).

**Seal of Fury.** A Judgement does not use it up: it ended within 0.3 s of one in 20 of 2,332 cases. It was renewed before it
ran out in 583 of 1,186 casts early and in 10 of 174 recently. Since the panel arrived it asks for the seal once none is up,
and the seal then stayed away for a median of 4.1 s. The panel now asks 1.5 s before the end (`R.RENEW_FURY`). That
the panel caused the change is likely from its date, 8 to 11 December, and not proven.

| Change to every group order, whole runs in which damage can end a fight (`research/whole_kills.py`, 8 runs, 48 trials) | Survival cost | Net threat |
|---|---:|---:|
| Renewed 1.5 s before it runs out | -0.05 ± 0.05% | -0.06 ± 0.06% |
| Renewed 2 s after it ran out | +0.34 ± 0.22% | -0.34 ± 0.24% |
| Renewed 4.4 s after it ran out | +0.53 ± 0.37% | -0.52 ± 0.46% |
| No Swift Judgement, kept for lost enemies | +0.25 ± 0.23% | -1.87 ± 1.05% |
| Seal of Fury right after Swift Judgement in the order | +0.02 ± 0.14% | -0.24 ± 0.24% |

The errors are two standard errors over the runs. Windows of 3 and 5 s cost threat (24 trials).

## When to use Seal of Wisdom and hold back Consecration, 24 December 2026

**Nothing changes in the addon.** `python -m research.mana_rules` on the desktop: 8 runs of 5 to 19 December, 357 pulls,
snapshot #321, mana carried from pull to pull, enemies that die from damage. The base is what the panel shows in a
dungeon. ± is two standard errors over the dice. A rule had to save 1% of the survival cost, or add 2% threat for no
more cost, in earlier and later runs alike. The marks were fixed before the first run. Round one (`b70aaed5`, 12 trials)
chose the rules for round two (`dc19eff4`, 24 trials on other dice). Both rounds let the enemies of fully logged pulls die
from damage, then every enemy with a logged killing blow; the table shows the first way, and the second agrees.

| Rule | Round | Survival cost | Threat |
|---|---:|---:|---:|
| Judge Wisdom under 20% mana, any number of enemies | 1 | +1.68 ± 0.47% | -3.1% |
| The same under 70% | 1 | +4.29 ± 0.53% | -10.4% |
| Wisdom on at 12%, kept to 57% (your recorded habit) | 1 | +0.82 ± 0.36% | +1.0% |
| Wisdom as the seal before a pull, by kind of pull | 1 | -0.04 to +0.29%, no gain in any | -0.1 to 0.0% |
| Never Seal of Wisdom | 2 | -0.71 ± 0.21% | +1.3% |
| Wisdom only in boss pulls | 2 | -0.31 ± 0.14% | +1.0% |
| 40% mana left after Consecration, boss order | 2 | -0.41 ± 0.17% | +0.5% |
| 20% mana left after Consecration, 5 or more | 2 | -0.33 ± 0.19% | -0.2% |
| Never Wisdom, and 40% left after Consecration in the boss order | 2 | -1.03 ± 0.25% | +1.4% |
| Every pull opens at 40% mana or more | 2 | -1.08 ± 0.14% | +3.1% |
| Every pull opens full | 1 | -1.89 ± 0.35% | +6.4% |

The last rule without a drink passes the mark only because the simulator leaves out what Judgement of Wisdom gives the
rest of the group. In 12 logs from level 40 up, one judgement returned 129 mana to you and 120 to teammates, 41 of them to the
healer (25 in the 8 runs above). The panel casts Seal of Wisdom 14.8 times a run, so never casting it takes 0.09 to 0.15 of
a healer's mana pool from the healer, against a saving of 0.18 ± 0.05. With 100 mana more or less in every pause the rule
saves 0.88 ± 0.38% and 1.20 ± 0.30%.

**Checks against the logs.** From 15 December, after the constants were fitted, Seal of Wisdom returned mana on 112 of 226 hits (49.6%,
model 49.3%) and its Judgement on 72 of 160 (45.0%, model 44.8%). An enemy judged with Wisdom lived a median 9.4 s more. In
437 pulls, 10 points more opening mana go with 4.6 ± 2.0 more damage a second (95% range), and the same regression on simulated fights
gives 3.5 ± 2.4. Raising the opening on the same dice gives 2.2 ± 0.9, so part of that slope isn't caused by mana.

**Carried openings.** With your recorded casts and gains between pulls fitted on earlier runs only, the carried mana of 305
openings in 7 runs misses the log by 11.7% of maximum. Your previous opening misses by 18.7% and your average by 22.0%. It is
worse than the previous opening in the two runs with most drinks.

## Health of creatures not yet met, 24 December 2026

**What was wrong.** 94 creatures of Scholomance, Dire Maul and Stratholme had no health in `config/dungeon_npcs.txt`. The
projection gave them the health of a recorded enemy moved to their level, so bosses and weak trash came out alike. The
ten-player Upper Blackrock Spire also supplied trash to five-player pulls, and some of its guards counted as bosses
because of their health.

**What the health is.** Each blank now holds the middle of `MinLevelHealth` and `MaxLevelHealth` in the cmangos classic
world database (Full_DB z2815). Wowhead's Forever pages show the same numbers: the median ratio is 1.015, and 294 of 325
creatures with both are within 2.5%. Logged health is 1.30 times the classic value (median of 140 creatures in 12
dungeons, 78 of them within 2% of that ratio). From level 35 up, 41 of 57 are within 2%.

**What a forecast says.** The accuracy benchmark predicts seven Maraudon pulls as if you had never been there. Filling
Maraudon's 28 blanks the same way gives health within 3% of your logs for 25 of 27 creatures. Yet the forecast from
Maraudon's projection got worse: damage dealt 17.6% to 23.8% too high, threat 20.9% to 27.5%, damage taken 13.1% to 30.7%.
The forecast from earlier dungeons got better by 5 to 8 points on each. Part of the loss in damage taken is that
Maraudon's enemies hit for 0.94 of classic, not the 1.18 projected: with 0.94 it is 8.4% (5.4% too low with the old
health). Damage and threat stay about 6 points worse. A change of random draws alone moved these errors by up to 4 points.
So the health is right for each creature, but no forecast has shown that the pulls as a whole are closer to the game.
Maraudon's blanks stay empty, because you have recorded it and its projection serves only this benchmark.

| Projected before, over classic x 1.30 | Median | 10th percentile | 90th percentile |
|---|---:|---:|---:|
| Dire Maul trash | 0.95 | 0.49 | 1.39 |
| Dire Maul bosses | 0.92 | 0.46 | 2.12 |
| Scholomance trash | 1.13 | 0.59 | 1.38 |
| Scholomance bosses | 0.77 | 0.50 | 1.44 |

**What changed in the projection.** A creature placed more than once in its dungeon is trash whatever its health, and the
27 creatures of the Upper Spire are left out. The rest of the Spire is lower in level (median 56, was 58), so Lower
Blackrock Spire now counts from level 54, where the Spire began to count at 56.

**Effect on the advice** (level 54 character and dungeon history of 24 December, measured before and after with the same
seeds, without the recorded logs). No ability order changed for 1, 2-4 or 5 or more attackers or for single bosses, and no
item score changed sign beyond its margin. The six replacement scores moved by 4.3 points at most, against 5 or more
attackers, and the 53 enchants by 2.8 at most (median 0.1 to 0.4). For the same character raised to level 60, measured
with Maraudon's health also filled, the orders are unchanged too. Single stat values at 60 move more, because they depend
on which projected pulls are drawn: a boss or 5+ score from level 56 on is less certain than its printed margin, which
covers only the seeds.

## Drinks between pulls in carried runs, 24 December 2026

A run played with your mana carried takes each opening from the gap before it (`carried_runs.gap_mana`). The combat log
shows no drink, so the mana of a drink was spread over every gap of the run as a steady gain (`fit_outside`). Openings
show which gaps held one. Of 366 gaps in the dungeon runs of 1 to 18 December where neither reading was at maximum mana,
344 opened at most 0.09 of maximum mana above the gap model and 22 between 0.18 and 0.71. Those 22 followed pulls that
ended at 1 to 58% mana. `attach_between` now puts that mana in its own gap.

Opening mana of the carried runs that held a drink, your casts replayed, model minus log (8 to 12 trials):

| Run | Pulls | Drinks | Mean, before | Mean, after | Mean absolute error, before | After |
|---|---:|---:|---:|---:|---:|---:|
| The Drowned City, 1 December | 71 | 3 | -3 | -27 | 187 | 143 |
| Uldaman, 5 December | 45 | 7 | +195 | +96 | 543 | 146 |
| Krol'dok, 6 December | 56 | 5 | -71 | -55 | 268 | 145 |
| Krol'dok, 8 December | 39 | 3 | -222 | -256 | 316 | 264 |
| Maraudon, 14 December | 84 | 3 | -61 | -38 | 168 | 129 |
| Alcaz Prison, 15 December | 36 | 1 | +112 | +154 | 279 | 238 |

The mean moved away from the log in three of the six. The size of the drink is read from the opening that the check
compares with, so the smaller error shows that a steady gain was the wrong shape, not that later runs are predicted
better. Runs without a drink don't change. What remains comes from inside the pulls: over 289 pulls of 11 runs the
replay ends 31 mana lower than the log on average, with a mean absolute error of 106.

**Effect on the advice.** Only the whole-run comparison of ability orders reads this in a build. On the 8 runs it selects
(frozen inputs, 20 trials, the same seeds, 2d952c7e against 70ed316c) all four bands keep the installed order before and
after. The installed orders' survival cost moves by at most 0.2 healer pools of 78 to 116 and their threat by at most
0.2%. The nearest rival, Holy Shield second on bosses, has 0.14 ± 0.06% more threat (0.11 ± 0.06% before) and still fails
on the later half of the runs. Other random draws could turn that tie either way.

## Swings that roll "when struck" procs, 24 December 2026

The simulator and the gear score rolled such a proc on every enemy swing that was not missed, dodged or parried. Mark of
the Chosen's 69 procs of 15 to 19 December, each matched to the event at the same moment while the trinket was ready:

| Event | Ready | Procs | At an equal rate |
|---|---:|---:|---:|
| Swing that did damage (partly blocked and critical ones included) | 2,927 | 60.7 | 2.07% (1.60 to 2.67) |
| Swing blocked in full | 568 | none alone, 1 shared | 11.8 |
| Swing absorbed in full | 562 | none alone, 1 shared | 11.7 |
| Missed, parried or dodged | 1,065 | none alone, 1 shared | 22.1 |

Seven procs had two events equally near and are split between them. An equal rate for full blocks, or for full absorbs, has
a chance under 0.001. The test and its mark were written before the count. In 202 pulls of level 45 and up, 78% of the
swings that reach you do damage: 76% with 5 or more enemies, 81% with one, 84% with 2 to 4 and 83% on bosses. Procs now
roll on those only (`item.struck_procs`). Ogre Dominance answers full blocks too (567 of 593) and keeps its own rule.
Spells gave 3.3 procs where 6.3 were expected, which settles nothing; no rate is given for them.

## Hits that roll weapon procs, 24 December 2026

The averaged gear model counted your white swings, their Seal of Fury hits and Holy Strike, and left out the attacks that
Reckoning adds. In 12 logs of 9 to 22 December (240 minutes of swinging at level 48 and above) 74.9 hits a minute landed: 38.5
white swings, 30.4 Seal of Fury hits and 6.0 Holy Strikes. Reckoning gave 9.0 extra attacks a minute, while 54.2 enemy
swings struck you and 18.4 of them were blocked. The tooltip's chances on those blocks and on 2.0 critical hits, with
1.5 seconds between gains from blocks, give 8.2. For a character of level 54 the model now has 59, 69 and 82 hits a
minute against 1, 3 and 6 attackers, where it had 54 for each.

**Effect on the advice** (snapshot 321, both tables built in full on the desktop, together with the critical hits of
Shieldsworn's Holy Shield hit). No ability order, aura or verdict on an owned item changed. 10 of 280 boss seal cells and 1
of 40 sets did, and none of the 3,160 item scores with a margin moved by more than it. Crusader gained 2.3 (1 attacker), 3.7 (2-4), 7.5 (5+)
and 5.2 points (bosses), and Fiery Weapon 2.4, 2.3, 4.9 and 3.0. Shieldsworn's crits alone raise simulated
threat by 0.87 ± 0.03% (1 attacker), 0.55 ± 0.01% (2-4), 0.28 ± 0.02% (5+) and 0.40 ± 0.02% (bosses), over 10 fresh sets
of seeds. Weapons without a proc fell by about 2 to 3 points for 5+ attackers and bosses, which is not explained; one
build's draw of random numbers can do that.

## Pulls that go wrong, 24 December 2026

`research/adversity.py` at 6cf3a72b (snapshot 321, near-level pulls, 8 trials each) plays recorded pulls with trouble and
compares the installed advice with the other aura, other orders, more of one stat and other cue shares on the same dice.
± is two standard errors over pulls.

| Trouble | Deaths per 100, 5+ attackers | Without the cues | Deaths per 100, single boss |
|---|---:|---:|---:|
| none | 0.15 | +0.5 ± 0.5 | 0.0 |
| healer dead from a random moment | 3.2 | +17.6 ± 7.0 | 2.4 |
| healer away for 8 s | 0.1 | +1.7 ± 1.3 | 0.0 |
| hits 35% harder | 0.7 | +3.0 ± 2.2 | 0.0 |
| half as many enemies again | 1.2 | +5.5 ± 3.3 | 0.1 |
| more enemies, 20% harder hits, healer away for 8 s, Bulwark spent | 7.7 | +15.8 ± 5.9 | 3.4 |

With four attackers or fewer, only the last trouble kills more than 0.2 in 100 (1.4 with 2-4 attackers). No aura or order
beats the installed one under any trouble with 5 or more attackers or a boss (with 2-4, "Consecration last" leads in all ten, as
it does without trouble, but whole runs keep the installed order). Per step tested, 30 Stamina and 30 block value
lower the survival cost most under all ten. Enemies have to hit about twice as hard before deaths reach 2 in 100 (5+: 2.2,
boss: 4.3), and from there Stamina helps most (at 2.5 times and 5+: -3.6 ± 2.4 deaths).

What the logs show (948 healed near-level pulls, 7 November to 22 December 2026, 8 deaths): the healer died in 4 and was
silenced or controlled in 28. Enemies took 60% of the healer's health or more in 12, and you died in 5 of those against 3
of the other 936. All three deaths in pulls of 12 or more enemies were among them (3 of 6 against 0 of 44). That is an
association on few pulls, and [attacking loose enemies](#attacking-loose-enemies) saved no one measurably in the party replay.
Since the Bulwark cue came at 70% health on 15 December, you pressed it in 16 of 18 pulls that called for it, after a median
1.5 s. Before any cue it was 67 of 216, after 7.5 s.

## The Lay on Hands cue over whole visits, 24 December 2026

`research/emergency_visits.py` at 76d5c403 plays the 8 near-level visits (357 pulls) with every installed cue, cooldowns
carried, cues answered after 1.5 s, and plays each of the 205 pulls with 5 or more enemies or a boss again with trouble.
48 trials in two sets of dice, changes in deaths per 100 pulls against the cue at 20% health, ± two standard errors over the 8
visits. The row for 30% is the second set alone (32 trials).

| Cue under | Healer dead | Adds, 20% harder hits, healer away for 8 s | Lay on Hands ready |
|---|---:|---:|---:|
| 25% | +0.12 ± 0.07 | -1.07 ± 0.98 | 91 to 93% |
| 30% | +1.22 ± 1.03 | -1.38 ± 1.41 | 80% |

Without trouble deaths don't change. With an answer after 0.5 s, 25% gains nothing (-0.17 ± 0.18 and +0.29 ± 0.35 with the
healer dead). The gain is small, rests mostly on one visit and depends on a reaction time measured on Bulwark, so the cue
stays at 20%. A pull played alone, with Lay on Hands always ready, wrongly favors 40%.

## Emergency cues that follow the pull, 24 December 2026

`python -m research.emergency_visits --kits` on the visits of the section above, every one of the 205 big pulls also played with five troubles
(healer dead, hits 35% harder, half as many enemies again, those with harder hits and the healer away for 8 s, and twice as many
enemies with the healer away). 13 changed cues were screened with 8 trials. The best was then played again on new dice (32 trials, 9b796be5),
with the pass marks written down before: fewer deaths beyond two standard errors over the 8 visits in one of the last two troubles, no
other trouble worse, at most 0.2% more cost, and the same sign when you answer after 0.5 and 3 s. Changes in deaths per 100 pulls:

| Lay on Hands under | You press after | Healer dead | Harder hits, more enemies, healer away | Twice the enemies, healer away | All five |
|---|---:|---:|---:|---:|---:|
| 30% with 8+ enemies, else 20% | 0.5 s | +0.39 ± 0.72 | -0.01 ± 0.32 | +0.16 ± 0.36 | +0.11 ± 0.23 |
| | 1.5 s | +0.18 ± 0.32 | -1.59 ± 1.25 | -1.78 ± 1.40 | -0.85 ± 0.80 |
| | 3 s | -0.44 ± 0.59 | -1.16 ± 1.03 | -1.90 ± 1.32 | -0.92 ± 0.93 |
| 25% always | 0.5 s | +0.48 ± 0.41 | -0.11 ± 0.16 | +0.01 ± 0.17 | +0.08 ± 0.09 |
| | 1.5 s | +0.17 ± 0.13 | -1.03 ± 1.03 | -1.12 ± 1.02 | -0.56 ± 0.64 |
| | 3 s | -1.38 ± 1.12 | -0.91 ± 0.89 | -1.08 ± 0.81 | -0.85 ± 0.80 |

Neither passes, because nothing is gained at 0.5 s. One visit holds two thirds of the deaths and half of the saving. Your median answer to
the Bulwark cue is 1.4 s (17 presses). **How fast you answer matters more than the share:** with today's cues the five troubles end in 1.65
deaths per 100 pulls after 0.5 s, 2.86 after 1.5 s and 4.82 after 3 s.

Templar's Bulwark under 50% has fewer deaths in the screening (-0.57 ± 0.28 over pulls) and costs 0.61 ± 0.28 pools of the healer's
mana a visit (2.2%), so it fails. Under 85% has no fewer deaths. The healing potion under 40 or 50% with 8 or more enemies (32 trials,
0629ebd1) changes nothing: -0.03 ± 0.06 and -0.02 ± 0.04 over the five troubles.

**Against the logs**, 948 healed near-level pulls to 22 December, 33 of them bad (lowest health under 20% or a death), health as it was
logged, a press 1.4 s after the cue, a cooldown of 20 minutes. This says when a press would come and not what follows.

| Lay on Hands under | Presses | Bad pulls with a press by the lowest point | Bad pulls in which it is still cooling | Presses in pulls never under 20% |
|---|---:|---:|---:|---:|
| 20% | 10 | 7 | 3 | 0 |
| 25% | 19 | 10 | 6 | 3 |
| 30% with 8+ enemies | 13 | 8 | 4 | 2 |
| 30% | 22 | 12 | 8 | 5 |

The first three press before the same 3 of the 8 deaths, 30% before 2. In 7 bad pulls your own Lay on Hands landed within a second after
the lowest point, so the log can't show whether the 20% cue would have held long enough there.

## The Lay on Hands cue at your answer time, 25 December 2026

The study above asked for a gain at every answer time from 0.5 s. You have answered no cue that fast: the Templar's Bulwark cue took
you a median 1.4 s (17 presses to 22 December, none within 0.5 s) and 1.5 s (10 in the Sunken Temple on 24 December). Your answer to the
Lay on Hands cue is still unmeasured. So the rules were played again with 32 trials on new dice (`--seed 300000000`, base 9e227e02,
snapshot 321, the same 8 visits). The mark, written down before: fewer deaths over the five troubles beyond two standard errors at
1.5 s, the same sign at 1.0 and 2.0 s (16 trials), no trouble clearly worse, and at most 0.2% more healer mana. Deaths per 100 pulls:

| Lay on Hands under | All five, 1.5 s | Change at 1.0 s | Change at 1.5 s | Change at 2.0 s | Healer mana a visit | Uses a visit |
|---|---:|---:|---:|---:|---:|---:|
| 20% | 2.73 | | | | | 0.12 |
| 25% | 2.23 | -0.20 ± 0.15 | -0.51 ± 0.44 | -0.67 ± 0.63 | -0.16 ± 0.16% | 0.20 |
| 30% with 8+ enemies, else 20% | 2.05 | -0.19 ± 0.12 | -0.70 ± 0.58 | -0.96 ± 0.85 | -0.14 ± 0.24% | 0.22 |
| 30% with 8+ enemies, else 25% | 1.98 | -0.20 ± 0.13 | -0.76 ± 0.67 | -1.09 ± 0.95 | -0.22 ± 0.24% | 0.27 |
| 30% while neither Bulwark nor a potion can be used | 2.14 | -0.18 ± 0.14 | -0.61 ± 0.55 | -0.88 ± 0.92 | -0.23 ± 0.23% | 0.28 |
| 30% | 2.25 | +0.19 ± 0.18 | -0.48 ± 0.67 | -0.97 ± 1.11 | -0.23 ± 0.21% | 0.56 |

All but the last pass. The last also has 1.04 ± 0.76 more deaths once the healer is dead. One visit holds over half of the saving; without
it the best rule saves 0.43 ± 0.19. Answering Lay on Hands after 0.7 s with today's cue saves 0.84 ± 0.75, as much as any of these.
These are the visits of the study above, so the new dice don't make the sample of dungeons larger. Chris chose 25% on 25 December. The addon,
the whole-run simulator and the table builds use it since then.

**Against the logs** (the same 948 pulls, 33 bad), with a press 1.5 s after the cue plus the rest of a global cooldown, which Lay on
Hands takes, and only if health is still under the share then:

| Lay on Hands under | Presses | Bad pulls with a press by the lowest point | Bad pulls in which it is still cooling | Presses in pulls never under 20% |
|---|---:|---:|---:|---:|
| 20% | 9 | 6 | 3 | 0 |
| 25% | 17 | 10 | 5 | 1 |
| 30% with 8+ enemies, else 25% | 17 | 9 | 6 | 2 |
| 30% | 20 | 9 | 8 | 4 |

Each is pressed before 3 of the 8 deaths, 30% before 2. A cue by the speed of the fall, which the client's hidden health rules out,
would be in time in 5. Around a fall under 20% you lose 10% of your health a second, and a direct heal lands within 1.5 s in half of them.

## Warning of a bad pull, 24 December 2026

The same 948 pulls. Rules were chosen on the 787 pulls before 14 December (28 bad) and read once on the 161 later ones (5 bad, 3 of them
deaths). The mark to pass was half of the bad pulls warned with one warning in four right. No rule passes.

| Sign | Bad pulls warned in time / pulls warned, before 14 December | From 14 December | Median time before health falls under 35% |
|---|---:|---:|---:|
| 12 or more enemies on you at once | 0 / 7 | 2 / 7 | |
| 6 or more at once | 15 / 170 | 4 / 68 | 13.8 s |
| a teammate has died | 2 / 5 | 0 / 2 | 2.0 s |
| 3 or more hits on the healer in a second (hidden in the game) | 4 / 17 | 2 / 5 | 10.8 s |

The number of enemies on you at once ranks pulls fairly well (AUC 0.73 before, 0.81 after), but 3.5% of pulls are bad, so nearly
every warning is false. Your health and mana, the healer's mana, enemy level and spent cooldowns at the start rank them hardly better than chance.

From the last fall under 30% to the lowest point takes a median 2.2 s in bad pulls. In the worst 1.5 s of a bad pull you lose 26 to 28% of
your health. In the 8 deaths a healing potion was carried and usable in 6 at the last fall under 30%, and Lay on Hands in 2.
Silence or a stun held a press that another button could have replaced in 2 bad pulls, too few to change a cue.

## Waits for a heal, 24 December 2026

`research/healer_waits.py` at 953e7c27, 908 pulls healed by the usual healer, recorded damage, 40 runs a pull. The simulated
healer keeps one drawn threshold until its next direct heal. Under 60% health it leaves 8 s or more without a heal in 74.1
pulls, and the logs show 39. The other ways start heals at a rate per second for each share of missing health, fitted on the same
pulls. The continuous ranked probability score (CRPS) of lowest health is lower for a better forecast.

| Healer | CRPS less the installed one's | Pulls under 20%, logged 28 | Deaths, logged 6 | Waits of 8 s, logged 39 |
|---|---:|---:|---:|---:|
| installed | | 42.0 | 7.4 | 74.1 |
| rate per second | +0.05 ± 0.23 | 47.5 | 23.4 | 29.4 |
| rate, with chained heals | -0.02 ± 0.21 | 48.4 | 24.7 | 35.6 |
| the same with more regular waits (shape 2) | -0.01 ± 0.22 | 39.9 | 21.5 | 17.2 |

Fitted before 1 December, the rates predict the 332 later pulls better (-0.37 ± 0.20), but over all pulls none does, and all
predict three times the deaths. The healer model stays. On the 36 pulls of 18 December, which it was not fitted on, its bias in
lowest health is -0.2 points and 78% of the logged values lie in its 5th to 95th percentile.

## Enemy armor by level, 24 December 2026

**What was wrong.** An enemy whose armor no log gives took 50.4 a level less 217, a line through values at levels 20 and 41.
Armor rises much faster from level 36 to 45, so the line was too low above 41: 2,303 at level 50, where most creatures
have 3,018. Enemies you have met carry their logged armor. The line therefore only reached the enemies of
dungeons not yet recorded and the averaged gear model.

| Enemy level | Creatures | Quartiles in the logs | Most common | Line before | Now |
|---:|---:|---:|---:|---:|---:|
| 42 | 18 | 2,262 to 2,262 | 2,262 | 1,900 | 2,148 |
| 45 | 26 | 2,221 to 2,742 | 2,742 | 2,051 | 2,577 |
| 48 | 22 | 2,354 to 2,907 | 2,907 | 2,202 | 2,732 |
| 50 | 14 | 2,444 to 3,018 | 3,018 | 2,303 | 2,836 |
| 55 | 166 | 2,666 to 3,292 | 3,292 | 2,555 | 3,094 |
| 60 | 62 | 3,566 to 3,566 | 3,566 | 2,807 | 3,352 |

The rows to level 50 come from the dungeon history, those at 55 and 60 from all 49 logs to 22 December, mostly outdoors. At
your level 54 a weapon hit on a level 56 enemy keeps 61.3% of its damage, where the line gave 65.7%.

**Effect on the advice** (snapshot 321, both tables built in full on the desktop). No ability order, aura, seal cell or verdict
changed. Projected threat fell by 0.2 to 0.3% and the survival cost rose by 0.0 to 1.5%. On 40 fresh sets of seeds the
threat value of weapon damage fell by 1.2 ± 0.3% for 2-4 attackers and 1.2 ± 0.8% for 5+ (one standard error). It is small
partly because recorded enemies keep their logged armor. On the seven benchmark pulls, predicted from Maraudon's projection as
if you had never been there, the error in damage dealt fell from 19.5% to 17.6% and in threat from 22.1% to 20.9%.

## The price of mana, 26 December 2026

Chris asked whether the scores value mana regeneration enough. Only runs before 12:00 on 22 December and the outdoor fights of 25
December were used. Unless a line says otherwise, ± is two standard errors over the 8 dungeon visits.

**Mana in a fight.** Replayed with the logged casts, 352 dungeon fights end 1.2 points of the bar (0.6 to 1.8) below the log.
Mana withheld a ready ability for 7.9% of the logged and 8.7% of the replayed time (`research.mana_use`, `research.mana_replay`).
An enemy's Mana Burn is missing from replays: about 730 mana in 3 of 23 fights of 25 December and once in 336 dungeon fights.

**A mana left at the end of a pull** counts as the slope between one pull's ending and the next opening (0.54, 1,059 pairs)
times what Consecration returns on 2-4 enemies: 2.20 threat, and no survival. `research.mana_worth runs` gives 200 mana to whole
runs of 357 pulls with the installed advice and sees what the rest of the run gains:

| Mean opening | Threat for a mana left | Survival cost, thousandths of a healer pool |
|---|---:|---:|
| 57%, as the runs play out | 3.33 ± 1.15 | -0.036 ± 0.011 |
| 70%, as logged (a constant gift at every opening) | 2.01 ± 0.76 | -0.020 ± 0.010 |
| 79% | 1.17 ± 0.71 | -0.012 ± 0.008 |

So 2.20 fits the openings of the logs. The survival part is real and not counted. Tables built with a price of 0, 2.20 and 3.95
hold the same orders, auras, blessings, verdicts on owned items, best sets and trinket pairs. At 3.95 Exorcism leaves the order for
a single Undead or Demon, and some enchant picks change, all inside their margins.

**Regeneration in the pause.** `gear_trials.rested` credits it even after the bar has filled. On 260 logged pauses that is 88 mana an
opening for 20 mana per 5 s where the pause itself gives 63, 92 against 66 for 40 Spirit, and 38 against 77 for 40 Intellect
(`research.mana_worth gaps`). Stopping at a full bar gives 68, 70 and 81. It was tried and left out, because it takes the scores
no nearer to whole runs. Share of the threat value of the carried run that each way counts (`research.mana_income`, 354 pulls):

| | One pull | The scores | Until the bar is full |
|---|---:|---:|---:|
| 40 Spirit | 9 ± 4% | 82 ± 27% | 70 ± 18% |
| 20 mana per 5 s | 57 ± 6% | 83 ± 10% | 79 ± 8% |
| 40 Intellect | 71 ± 8% | 79 ± 7% | 86 ± 8% |

The overcount in the pause stands in for part of what one pull at a time can't show. Without it Intellect would gain 15 ± 9 points on
the other two. In the tables only a tie between two enchants would change.

## Mana restored between pulls, 24 December 2026

The gear scores play recorded pulls one at a time. Every trial opened at the recorded mana whatever the sheet, so Spirit,
mana per 5 s and Intellect earned nothing for the time between pulls. `gear_trials.rested` now opens a trial with what
the change in regeneration restores in the seconds since the pull before (`rotation_cumulative.mark_rests`). Spirit
counts outside the five-second rule. A pull that opened at full mana opens at the new maximum.

`python -m research.mana_income --last 8 --trials 24 --zones ...` at 5bd997dd (snapshot 321) checked it on the last eight
runs of Uldaman, Krol'dok Stronghold, Zul'Farrak, Maraudon, Alcaz Prison and the Temple of Atal'Hakkar, 354 pulls with a
mean gap of 29.5 s, played with the installed advice. "One pull" is the old way, "rested" the new one, and "carried" a
whole run in which each pull opens with what the last one left. ± is two standard errors over the dice. Value adds 2.25
threat for each mana left at the end of a pull, as the scores do, to the first two.

| Change | Threat, one pull | rested | carried | Survival cost, one pull | rested | carried | Share of the carried value, one pull | rested |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 40 Spirit | +0.11 ± 0.04% | +0.81 ± 0.06% | +1.63 ± 0.11% | -0.02 ± 0.12% | -0.10 ± 0.17% | -0.42 ± 0.16% | 9% | 86% |
| 20 mana per 5 s | +1.59 ± 0.07% | +2.15 ± 0.07% | +4.08 ± 0.11% | -0.44 ± 0.22% | -0.34 ± 0.21% | -1.01 ± 0.23% | 60% | 87% |
| 40 Intellect | +2.35 ± 0.08% | +2.44 ± 0.08% | +5.09 ± 0.13% | -0.43 ± 0.19% | -0.45 ± 0.19% | -0.90 ± 0.19% | 73% | 81% |

Both builds of snapshot 321 (ace60a44 and 71c46a8f, same inputs): only the weights of these three stats and what is priced
from them moved. In Stamina equivalents a point:

| Fight | Spirit | Mana per 5 s | Intellect |
|---|---:|---:|---:|
| 1 attacker | 0.05 to 0.48 | 0.63 to 1.62 | 0.85 to 1.33 |
| 2-4 attackers | 0.01 to 0.06 | 0.21 to 0.31 | 0.54 to 0.55 |
| 5+ attackers | 0.00 to 0.27 | 0.92 to 1.23 | 1.12 to 1.16 |
| Bosses | -0.02 to 0.17 | 0.66 to 0.96 | 0.60 to 0.76 |

No verdict on an owned item, set, consumable, aura or cast order changed. Of 3,176 item and fight pairs, 70 changed sign,
all inside their margin. For the Threat and Speed goals on 5+ attackers, Blessing of Wisdom passed Kings.

The three now fall short of the carried run by about the same share, so they are weighed fairly against each other. They
stay 13 to 19% low in threat, and their survival saving, about 1% of the cost for a step this large, is still counted at
a third to a half. The carried runs themselves rest on the gap model, which the logs check
(`carried_runs.gap_check`), and on advice that is followed at every cast.

## Cannibalize between pulls, 24 December 2026

`python -m research.cannibalize` on 49 logs that end before 22 December, 12:00 ET. The corpses that count are Undead and
Humanoid by the classic creature types.

- 134 casts, 114 of them between two pulls of a dungeon visit. 90 gave all five ticks: 35% of maximum mana and 35% of
  maximum health (a median 886 of 1,475 healing was overhealing). The first tick comes after 2 s, the last after 10 s. The
  shortest time between two casts was 120.0 s. 17 more casts failed for want of a corpse.
- A cast 4 s after every pull that ended under 65% of maximum mana, with the spell ready and an edible corpse within 10
  yards, would have added about 3 casts a run on the eight runs above. Carried through the runs that is +0.89 ± 0.08%
  threat and -0.19 ± 0.07% survival cost. With a line of 80% it is +0.98% and -0.20%.
- In six visits, 49 gaps with a cast lasted 13.7 s longer (95% interval 6.5 to 20.4) than 53 like gaps without one. You
  may have cast when the group was going to wait anyway, so this is an upper bound for the delay.

No cue was built: the gain is inside the margins by which the build changes advice, and it can cost the group time.
## Your attacks by enemy level, 24 December 2026

**What was wrong.** The hit table took enemy dodge and parry as 0.51 and 0.64 of Classic's chance at every level, which
was fitted only on enemies 1 to 9 levels below you. It let Judgement miss as a melee attack, and it capped glancing blows
at 40% of swings with one share of damage for every level.

**Sample.** The combat logs of 9 to 22 December 2026 that have a saved snapshot, at your levels 48 to 54. Your level, hit and
crit come from the snapshot, the enemy's level from its advanced log block. White swings:

| Enemy level less yours | Swings | Dodged: log, before, now | Parried: log, before, now | Glancing: log, before, now |
|---|---:|---:|---:|---:|
| -7 to -5 | 1,497 | 1.7%, 2.0%, 2.2% | 2.3%, 2.5%, 1.8% | 0%, 0%, 0% |
| -4 and -3 | 2,906 | 3.5%, 2.2%, 3.2% | 3.1%, 2.7%, 2.7% | 0%, 0%, 0% |
| -2 and -1 | 1,854 | 3.7%, 2.4%, 4.2% | 3.1%, 3.0%, 3.5% | 1.2%, 0%, 0.2% |
| 0 | 577 | 6.8%, 2.5%, 5.0% | 4.3%, 3.2%, 4.1% | 12.5%, 10.0%, 12.0% |
| +1 and +2 | 618 | 6.0%, 2.9%, 5.7% | 5.3%, 3.6%, 4.6% | 27.5%, 23.4%, 27.4% |
| +3 and +4 | 237 | 3.8%, 4.5%, 6.7% | 12.2%, 5.7%, 15.3% | 50.6%, 40.0%, 51.5% |
| +5 to +9 | 209 | 9.6%, 8.8%, 8.8% | 30.1%, 11.1%, 27.9% | 48.8%, 40.0%, 50.5% |

Holy Strike agrees (1,520 strikes, never glancing). Glancing blows dealt 0.96, 0.92, 0.73, 0.59 and 0.37 of an ordinary hit
on the same enemy at 0 to 4 levels above; the model had 0.84 or the log's mean for every level.

**Judgement** missed 11 of 64 enemies 3 and 4 levels above. The spell table expects 10.8 and the melee table 2.8.

**Effect on the advice** (snapshot 321, both tables built in full on the desktop). Every ability order, aura and verdict on an
owned item stayed. Projected threat fell by 1.3% (1 attacker), 1.8% (2-4), 1.4% (5+) and 2.3% (bosses), and the survival
cost rose by 0.5 to 1.3%. The mana-saving plan for 5+ attackers now uses Consecration Rank 3, a choice at the edge of its
2% allowance. Of 3,160 item scores 12 moved by more than their margin. The scores for 5+ attackers shrank by about 17%
between the two builds, by the draw of random numbers alone. On 40 fresh sets of seeds the value of armor changed by a factor of
1.01 ± 0.03, defense 1.03 ± 0.04, block value 1.00 ± 0.02 and absorbs 1.00 ± 0.02 (one standard error). One build's draw
moves such a value by 14 to 36%, and all values together. On the seven benchmark pulls the
bias in damage dealt went from -0.4% to 0.0%, while the typical error in lowest health went from 5.2 to 5.4 points.

**Limits.** Every enemy 3 or more levels above you was met outdoors. No dungeon boss of that level is in the logs, so the
values for the bosses of Blackrock Depths and for raids are an extension. Exorcism, Holy Wrath, Holy Shock, Hammer of
Wrath and Touch of the Grave use Judgement's chance without evidence of their own at those levels. Judgement's lower crit
chance varies more between days than chance allows and is unchanged.

## Blessings for the party, 24 December 2026

The logs of 8 grouped runs from 5 to 19 December (340 fights, 231 minutes of fighting) hold every member's health and
mana. Kings covered 87% of the healer's fighting time and 80 to 100% of each kind of damage dealer's.

**The healer.** The logged mana was replayed with another blessing: Kings' Intellect and Spirit off, and 30 or 36 mana every
5 seconds on. "Carried" keeps the difference from fight to fight with the logged casts and recovery, which favors
Wisdom. "Fight only" opens every fight at the logged share of maximum, which ignores what Wisdom gives between fights.
Fights out of 334 (the 3 wipes left out) in which the healer fell under a share of the 3,891 mana without a blessing:

| Blessing | Carried, under 30% / 20% / 10% | Fight only, under 30% / 20% / 10% |
|---|---:|---:|
| Kings | 54 / 40 / 25 | 50 / 35 / 22 |
| Wisdom rank 4 (30 mana) | 46 / 26 / 13 | 51 / 36 / 23 |
| Wisdom rank 5 (36 mana) | 44 / 23 / 8 | 50 / 33 / 19 |

The last fight-only row doesn't take Kings' Spirit away. In most easy fights Kings left the healer a little more mana.
The healer never fell to a health at or below what Kings adds (0 of 334 fights), and in the 3 wipes that much more health
was worth under a second to the healer. The two replays bracket the gain: from no difference to about half as many fights in
which the healer runs dry. The true value lies between them, because Wisdom also works between fights. Most fights are one priest's. Where an arm reaches 0 the replay still lets the cast happen, which flatters Kings.

**Damage dealers.** The same replay, fights under 10% mana with Kings and then Wisdom rank 4:

| Class (fights) | Carried | Fight only | Lowest health within what Kings adds |
|---|---:|---:|---:|
| Hunters (237) | 43, 13 | 30, 23 | 0 |
| Shamans (215) | 22, 0 | 22, 19 | 0 |
| Warlock (56) | 33, 11 | 33, 32 | 2 |
| Shadow priest (32) | 4, 0 | 2, 2 | 0 |
| Rogues (405) | | | 0 |

Might's tooltip says melee attack power. When rank 5 ended on a rogue, white hits fell by 10.0 ± 4.2 of 88, close to the
tooltip's 83 attack power. Kings adds a rogue about 50 attack power and 1% crit, so Might rank 6 is an estimated 3% ahead in
the rogue's own damage, or 0.7% of the group's. That is not measured.

**You, and what group damage is worth** (`python -m research.blessings`, snapshot 321, level 54, history to 19 December,
survival cost against Kings, ± two standard errors of the rolls):

| Pulls | Might | Wisdom | 5% more group damage | 10% more |
|---|---:|---:|---:|---:|
| 1 attacker (50) | +8.6 ± 1.9% | +10.1 ± 2.2% | -3.2 ± 1.7% | -3.8 ± 1.7% |
| 2-4 attackers (154) | +4.6 ± 1.7% | +5.0 ± 1.7% | -0.8 ± 0.1% | -2.0 ± 0.1% |
| 5+ attackers (225) | +5.8 ± 1.1% | +5.5 ± 1.3% | -1.2 ± 0.2% | -2.5 ± 0.3% |
| Single boss (58) | +3.8 ± 1.7% | +3.5 ± 1.7% | -1.2 ± 0.2% | -3.0 ± 0.4% |

5% more group damage ends the pull 1.0 to 2.5% sooner. Over the 3 recorded runs with your own Kings on (165 pulls, mana
carried), Wisdom rank 4 gave 3.5% more threat and cost 4.7% more survival than Kings. Might gave 0.4% and cost 6.1%.

## Wins that the kill check rejected, 24 December 2026

The pull library plays a recorded pull only when each enemy has one killing blow, the last hit on it, that the replay
of its health reproduces. Of 1,173 pulls within the level range (28 logs to 18 December), 438 failed, and you survived
428 of those. One faulty enemy rejects the pull, so large pulls were lost most often: 35% of the wins with 5 to 7
enemies and 77% with 16 or more. In 338 of the 428 the log shows that every enemy died.

**Causes.** In 60 of the 338 pulls the killing blow only lacks its mark. When a hit takes exactly the health that is
left, the log usually marks it -1 like any other hit (58 of 82 such hits). In 173 the recorded damage does not add up to
a death at the recorded time, 34 have both faults, and 71 have others, mostly several killing marks on one enemy. The
history also lacked many deaths, because a pull ends at your last exchange and the reader ignored deaths in the five
seconds after it: 333 of the 369 enemies without a recorded death died there.

**The repair** (`kill_records.repaired`). The enemy dies at its last hit before the recorded death, and its health is
the damage it took until then. An enemy that took less than half of its logged health is not
repaired, because most of its fight was probably an earlier pull: 43 of the repairs were like that, and in 18 of them an
enemy of the same name had been left alive less than two minutes before. The death record follows the killing blow by a median 0.02 seconds and at most 0.41
(1,622 enemies), so hits up to 0.5 seconds after it count. Hiding the killing blow of one enemy in 60 clean pulls changed
the simulated damage taken by +1.3% ± 0.4%. Clean enemies are unchanged. A pull you died in is never repaired: cutting
the same pulls off as at a death changed damage taken by -15.6% ± 3.0%.

**Before and after** (snapshot 321, private copies on the desktop, both tables built in full):

| Attackers | Pulls near the level | Count before | Count after | Played before (recorded + projected) | Played after |
|---|---:|---:|---:|---:|---:|
| 1 | 163 | 96 | 141 | 15 + 29 | 18 + 32 |
| 2-4 | 435 | 312 | 411 | 50 + 98 | 53 + 101 |
| 5+ | 420 | 252 | 374 | 54 + 108 | 80 + 145 |
| Boss | 155 | 75 | 107 | 15 + 27 | 23 + 35 |
| 12 or more enemies (in any row above) | 60 | 17 | 46 | 14 | 42 |

No ability order, aura, or verdict on an owned item changed. For 5+ attackers the plan's kill time went from 38.1 to
42.0 seconds and its survival cost from 0.830 to 0.866; for bosses the survival cost went from 0.908 to 0.856. The one
seal picked over all pull sizes became a tie in threat (-0.6 ± 24.4 a pull for Crusader), while the picks for each size
stayed: Crusader for 1 to 4 attackers and bosses, Fury for 5 or more.

**Limit.** Item scores for 5+ attackers moved by a median 5.0 points, and 99 of all 3,160 scores moved by more than their
own margin. The gear simulation draws 24 pulls for each size, and the two builds share only 2 of the 24 for 5+. Between
two versions of the repair whose pools were almost equal (221 and 225 pulls), 113 scores moved by more than their margin.
So the margins don't cover which pulls are drawn, and these score changes are not evidence for or against an item.

## Why Seal of the Crusader was rarely shown, and how often the aura advice changes, 23 December 2026

**What the client hides.** Across 92 saved pulls of 15 to 22 December (13 in a dungeon, all in Alcaz Prison), current
mana was hidden in every one. Your health and the target's were hidden in all 77 pulls that recorded them. So the seal
choice by mana and time left (`sealOrder`), the end-of-pull mana estimate, the time left on a target and the automatic
change to Survival have not acted in a recorded pull. The rule that takes Seal of Wisdom when a spell reports too little
mana acted in 5 of the 92, and the panel covers Survival by drawing Holy Shield through the client's own health curve.

**Crusader in combat** is left out on purpose: cast there it
[lost threat](archive/validation/2026-12-17.md#seal-of-the-crusader-before-the-pull-17-december-2026) on single targets
that lived under 15 seconds, and between 15 and 20 seconds it was level with Seal of Fury within the error.

**Crusader before a pull** has been in every table built since 18 December (35 builds). The newest one, for level 54:

| Pulls | Crusader's gain over Fury, threat a pull net of mana (standard error) | Seal |
|---|---:|---|
| 1 attacker | +348 (44) | Crusader |
| 2-4 attackers | +679 (17) | Crusader |
| 5+ attackers | -461 (36) | Fury |
| Boss | +874 (89) | Crusader |

The panel named it only with an enemy targeted, and never said that bosses take it: the boss flag was false on all 30
targets read in Sunken Temple on 19 December, so a dungeon boss gets the trash line. In the combat logs from 17 December
on, 17 of the 34 dungeon trash pulls with 1 to 4 attackers began with Seal of Fury up and 10 with Crusader. The panel now
shows the seal for each pull size, bosses included, between dungeon pulls with or without a target. Whether it was seen
before a pull is recorded for the self-check. No save yet holds a dungeon pull made with this advice loaded.

**The aura** advice has already settled. On 16 December, before a change in combat had to pay for its global cooldown,
you cast an aura 27 times during 43 Alcaz Prison pulls. Since that rule none of the builds found any change worth making
in combat, so under Auto the panel suggests none. Before a pull your running aura stays while any trash size picks it.
Applied to the 35 builds, that rule asks for one change at most, to Devotion Aura on 22 December, when all sizes moved
to it. The 11 builds after that are identical. Devotion's lead in survival cost is now 4.0% to 6.3%.

The "Aura by pull size" line still showed every change of pick. Over the 31 kept builds that have a report, that was one
for 1 attacker, none for 2-4, four for 5+ and three for bosses, and three of them came from the same character snapshot.
The leads for 5+ (5.2%) and bosses (4.0%) have errors near 2%, with ties below about 2%, so later pulls could change
them again. Since 23 December a pull size keeps the aura of the installed table unless the comparison is sure of the
other one (`aura_comparison.keep_installed`). A lead past the tie and its error still changes the advice, and each pull
size is decided on its own. Replayed over those builds, the rule cuts the 8 changes to 2: none for 5+ and one for
bosses. It ends on the same picks as the newest table. Three of the changes it stops are inferred, because only the
newest table's report prints its errors.

## When to spend each long cooldown, 22 December 2026

[`python -m research.cooldown_planner`](../research/docs/cooldown-planner.md) at 5607a17 on the desktop: 8 visits near level 54 with a
healer, 357 pulls, 49 of them on bosses, 16 trials of each rule on the same dice, snapshot #321, `TZ=America/New_York`,
`PYTHONHASHSEED=0`, 2,013 s with 4 workers. The report's sentences come from d9070fc, which changes no number. Each rule
is learned from the visits that ended before. Changes are against the habit, ± two standard errors over the visits.

| Cooldown | Rule | Saved a visit (pools) | Of the cost | Threat a visit | Uses a visit, habit to rule |
|---|---|---:|---:|---:|---:|
| Templar's Bulwark | fitted | +0.14 ± 0.26 | 0.5% | -744 ± 2,505 | 8.8 to 10.5 |
| Lay on Hands | cue at 20% on every pull | +0.18 ± 0.08 | 0.6% | +3,036 ± 1,512 | 0.2 to 0.5 |
| Divine Shield | cue at 30% on every pull | +0.06 ± 0.05 | 0.2% | -2,194 ± 1,277 | 0.0 to 0.5 |
| Divine Protection | one limit | +0.17 ± 0.12 | 0.6% | -6,469 ± 4,819 | 0.0 to 2.1 |
| Blessing of Protection on yourself | fitted | +0.01 ± 0.03 | 0.0% | -430 ± 339 | 0.0 to 0.2 |
| Superior Healing Potion | on cooldown | +0.46 ± 0.11 | 1.7% | +375 ± 776 | 0.2 to 5.0 |
| Superior Mana Potion | on cooldown | +0.20 ± 0.09 | 0.7% | +30,011 ± 4,260 | 0.2 to 5.0 |
| Chained Essence of Eranikus | on cooldown | +0.05 ± 0.05 | 0.2% | +10,736 ± 5,095 | 3.4 to 5.4 |

Each row is the way that the report names: the simplest one that no richer way beats, or the fitted rule. No single
cooldown passes the 2% of the survival cost or the 8% of threat by which the build changes advice, so no advice changes.

| Whole kit | Saved a visit (pools) | Of the cost | Without its best visit | Threat a visit | Uses a visit |
|---|---:|---:|---:|---:|---:|
| habit | 0 | | | 0 | 12.9 |
| no long cooldown | -1.69 ± 0.94 | -6.1% | -1.86 ± 1.00 | -6,607 ± 4,939 | 0.0 |
| every installed cue on every pull | +0.18 ± 0.08 | 0.6% | +0.15 ± 0.08 | +2,838 ± 1,579 | 13.3 |
| all fitted | +1.11 ± 0.51 | 4.0% | +1.00 ± 0.53 | +39,597 ± 13,226 | 28.4 |
| all fitted but the immunities | +0.98 ± 0.51 | 3.5% | +0.87 ± 0.53 | +58,040 ± 15,137 | 24.8 |

Together the fitted rules pass the 2%, also without the immunities. Most of the added uses are potions. The fitted rules
drink 3.6 healing and 4.5 mana potions a visit more than the habit when tried alone. What a potion costs you is not
weighed.

The replay of your own casts took 2.4% more damage than the logs and its lowest health was 1.9 points lower (68.3%
against 70.2%, 6.0 points of mean absolute error a pull). It had 1.5 deaths against 3 logged. Templar's Bulwark absorbed
85,231 against 89,324. An immunity's price for the group's damage came to 24,368 against 26,835 logged over 8 uses. In
one of those uses 4 other members died, which has no price, so an immunity keeps the habit.

### When to prompt for a potion, 24 December 2026

The same planner on the desktop with a fixed share for each potion: 8 visits, 357 pulls, 8 trials, snapshot #321. Changes
are against the habit (4 potions over these visits), ± two standard errors over the visits. Five of each are carried.

| Healing potion under | Saved a visit (pools) | Deaths a visit | Potions a visit |
|---|---:|---:|---:|
| 20% health | +0.16 ± 0.13 | -0.06 ± 0.07 | 0.5 |
| 30% | +0.23 ± 0.20 | -0.05 ± 0.07 | 1.3 |
| 40% | +0.44 ± 0.26 | -0.06 ± 0.07 | 2.4 |
| 50% | +0.60 ± 0.28 | -0.06 ± 0.07 | 3.5 |
| 60% | +0.53 ± 0.18 | -0.03 ± 0.06 | 4.1 |

Each potion saves the most at 20%. The cue (`ItemCues.lua`) uses 30%, a judgement: it is still for emergencies, it comes
before Lay on Hands at 20%, and it leaves more time to press than the simulator's half second. A mana potion saves 0.22
to 0.24 pools and adds 28,000 to 32,000 threat at every share from 20 to 60%, and drinks all five each time, so that cue
is off by default. No score, set or order counts a potion.

### When the Essence cue comes, 24 December 2026

Attacker count rules replayed on the 16 visits and 369 pulls behind `item_effects.USE_POLICY`. An enemy counts from its
first hit on you. Ticks are those of the cloud of Chained Essence of Eranikus.

| Rule | Uses | Ticks | Uses a boss pull | Uses a pull of 5+ |
|---|---:|---:|---:|---:|
| the scores' policy | 44 | 1,395 | 0.184 | 0.196 |
| 5 enemies for 2 s, or 5 s into a boss pull (the cue) | 44 | 1,216 | 0.237 | 0.176 |
| 5 enemies for 2 s | 33 | 1,153 | 0.039 | 0.203 |
| 4 enemies for 2 s, or 5 s into a boss pull | 46 | 1,125 | 0.224 | 0.155 |
| on cooldown | 50 | 699 | 0.118 | 0.176 |

### Hits of one Essence use, 24 December 2026

A study of simulated runs had put a use at 31 hits on pulls of 5 or more and 26 on bosses, against the 40 that the gear
scores count on 5 or more. That simulation let a tick hit at most 4 enemies. `research/cloud_hits.py` places the cloud in the
recorded fights instead (enemies within 6 yd of the spot, until they die). A hit is one tick on one enemy. "Counted" is 10
times the mean number of enemies on you, rounded and at most 4, as the scores count a profile. A use at the cue in every
pull that shows it, the cooldown ignored:

| Pulls | 16 visits (29 logs, 6 to 19 December): hits | counted | 43 visits (46 logs to 22 December): hits | counted | Hits with 4 a tick at most |
|---|---:|---:|---:|---:|---:|
| 5 or more | 38.2 (105 pulls) | 40 | 39.1 (311 pulls) | 40 | 28.9 |
| all bosses | 15.7 (71 pulls) | 15.9 | 16.0 (204 pulls) | 16.1 | 14.5 |

With the cooldown respected, a use lands 41.0 ± 4.7 hits on 5 or more (75 uses) and 18.3 ± 4.7 on bosses (64 uses).
So the count stays as it is. Single bosses scatter widely around it, with one or two pulls each. Two things stay open:
whether a tick has a limit on enemies, because the 3 logged uses neither show nor rule one out, and the moment you
press. On the 16 visits this script finds the cue's 44 uses with 1,308 hits, and the table above says 1,216. That table's
script looked once a second, which probably explains the difference (not checked).

### A trinket for the time that another one cools, 24 December 2026

8 dungeon visits near level 54, 357 pulls, 24 trials of each rule on the same dice, snapshot #321, on the desktop. All
rules wear Mark of the Chosen. The other slot holds Chained Essence of Eranikus, Jewel of the Guard Captain, or both in
turn: the Jewel once the pull with the use is over, and the Essence again when 60 s of its cooldown are left. SIMULATED
on recorded pulls; changes of the exchange against each other way, ± two standard errors over the visits:

| Against | Survival cost | Threat |
|---|---:|---:|
| Mark and Essence all run | -0.43% ± 0.20 | +1.1% ± 0.7 |
| Mark and Jewel all run | -0.43% ± 0.22 | +2.3% ± 1.0 |
| the best pair of each pull size, changed before the pull | -0.5% ± 0.3 | +1.0% ± 0.8 |

That is about 2 to 3 Stamina for 8 exchanges a run. Going back at 30, 60 or 120 s makes no difference. With other
cooldowns on the Essence's use, the Jewel is on for this share of the combat time:

| Cooldown | 90 s | 180 s | 300 s | 600 s | 900 s | 1,800 s |
|---|---:|---:|---:|---:|---:|---:|
| Share | 20% | 46% | 61% | 78% | 85% | 91% |

The exchange pays from about 10 minutes, is unclear at 5, and does not pay at 3 or less. `model/run_trinkets.py` uses the
shares from 10 minutes up. The player confirmed in game that a trinket's cooldown runs while it is not worn. That a use
waits 30 s after equipping and that no trinket can be changed in combat come from addon pages and a wiki, not from a
check in game.

## Plans for spending mana over whole runs, 22 December 2026

[`python -m research.run_planner`](../research/docs/run-planner.md) at 37ed8fc on the desktop: 32 runs with 1,306 pulls, 894 of them
with a modeled healer, 10 trials and 8 dice a table, snapshot #321, `TZ=America/New_York`, `PYTHONHASHSEED=0`, 1,159 s
with 4 workers. Each run plays plans learned from the runs that ended before it. Changes are against what the rotation
panel shows in a dungeon (781.5 healer pools over all runs), ± two standard errors over the trials.

| Way of playing | Survival cost (pools) | Threat | Seconds waited a run | By the build's margins |
|---|---:|---:|---:|---|
| your casts | +24.01 ± 2.42 | -9.2 ± 0.2% | 0 | less safe |
| whole run known, least survival cost | -4.45 ± 2.00 | +2.8 ± 0.2% | 0 | tie |
| whole run known, the owner's rule | -5.75 ± 1.37 | +6.0 ± 0.1% | 0 | tie |
| learned plans | -1.48 ± 1.65 | +2.3 ± 0.1% | 0 | tie |
| one learned plan per kind of pull, whatever your mana | -1.29 ± 1.19 | +1.4 ± 0.1% | 0 | tie |
| one learned plan for every pull, whatever your mana | -1.95 ± 1.21 | +1.2 ± 0.1% | 0 | tie |
| panel's advice, drinking while still | -1.73 ± 0.54 | +1.2 ± 0.1% | 0 | tie |
| panel's advice, waiting to 40% of maximum mana | -5.05 ± 0.85 | +3.1 ± 0.1% | 25 | tie |
| panel's advice, waiting to 100% | -6.96 ± 1.01 | +5.7 ± 0.1% | 129 | tie |
| learned plans, drinking while still | -4.44 ± 1.22 | +4.6 ± 0.1% | 0 | tie |
| learned plans, waiting to 40% | -9.50 ± 1.74 | +7.9 ± 0.1% | 46 | tie |
| learned plans, waiting to 60% | -10.52 ± 1.54 | +11.1 ± 0.1% | 107 | passes, on threat |
| learned plans, waiting to 100% | -13.69 ± 1.51 | +15.3 ± 0.2% | 224 | passes, on threat |

No way of playing that makes nobody wait clears the margins by which the build changes the installed advice, 2% of the
survival cost and 8% of threat. Knowing every pull in advance doesn't either, and saves 0.7% of the survival cost. No
advice changes. The learned plans made more threat in 24 of 32 runs and were safer in 12.

Drinking helps more than any plan. The logs show you standing still, while nobody in the group fought, for 4,105 of the
45,643 seconds between pulls. Drinking through those seconds costs no time. With the same seconds of waiting, the learned
plans were 2.1 to 3.8 pools safer than the panel's advice with lines up to 60% and made 3.4 to 5.6% more threat, which
is inside the margins.

With deaths left out, the learned plans change the survival cost by -2.28 ± 0.90 pools. All of that saving is less melee
on other players (-2.96 ± 0.26), which the logs can't confirm that a plan changes. With each hit you take back charged
at the 36% of `loose.moved` and deaths counted, the plans change the cost by -0.41 ± 1.63.

The [mana strategies of 21 December](#mana-strategies-over-whole-runs-21-december-2026) replayed advice that switches to
Survival and Sustain by your health and the group's threat, which the panel can't read in a dungeon, and assumed a drink
rate. Compare no row of one table with a row of the other.

## Threat and attacks on the healer, 22 December 2026

Does a pull get safer when you hold threat better, because enemies stay off the healer? By too little to model. The
simulator keeps drawing attacks on the healer from the number of enemies alone.

`python -m research.healer_attacks --workers 4` ([method](../research/docs/healer-attacks.md)) at `f1404f9` read 49 logs of 7 November
to 22 December 2026: 1,309 dungeon pulls with the group's healer in 28 runs. Enemies that were not on the healer turned
to the healer 408 times. Five logs helped to choose the rules; the other 44 are unseen. Intervals draw whole runs.

### What makes an enemy turn

The healer's threat over that of the enemy's current target predicts a turn better than the number of enemies does.
The table gives how much lower its log loss is.

| Comparison | All runs, each predicted without itself | 44 unseen logs |
|---|---|---|
| Against pack size, each swing | 641.9 (435.8 to 857.3), 27 of 28 runs | 441.0 (268.4 to 624.8), 19 of 20 runs |
| Against the simulator's chance by pack size, each pull | 72.5 (30.8 to 119.1) | 53.5 (22.6 to 86.8) |
| The same from heals on you alone, each pull | 5.2 (-44.6 to 52.3) | 13.3 (-43.0 to 59.5) |

The logarithm of the odds is -4.305 (standard error 0.173), plus 0.959 (0.211) for an enemy's first swing, plus 1.430
(0.117) times the logarithm of the ratio. The last row is all the simulator could use today, because its healer deals
no damage and heals nobody else.

After your Judgement of Fury reached an enemy on another member, 633 of its 647 next swings were at you (97.8%, 96.8%
to 98.8%). After other damage of yours it was 917 of 5,231 (17.5%), and without a hit 15 of 1,375 (1.1%).

### What the attacks cost

Enemies on the healer dealt 29.9 of your health bars, 0.023 a pull. Area spells dealt 24.4, spells of enemies on
someone else 8.6 and spells before an enemy's first swing 7.4. With one enemy on the healer you got 0.93 (0.68 to
1.27) of the expected heals, with two 0.41 (0.15 to 0.85). Two or more were on the healer in 65 pulls, for 269 s. The
healer died in 4 pulls, in 3 of them before you did, and you died in 10. In 3 of those 10 the pull counts as attacked
and enemies on the healer did half or more of the damage to the healer.

### What more threat is worth

Each recorded swing was decided again by the threat rule with your threat multiplied by a factor, and the change was
priced with the rates of `pipeline/survival_cost.py`. A swing that stays off the healer lands on you, and that damage
is charged at the same rate (an enemy's swing deals the healer 2.04 times what it deals you). So the savings are net of
it. What such a swing does to your lowest health is left out. When enemies join, swing and die, everyone's damage and
healing, and the other members' threat stay as recorded. The last two columns are changes in the survival cost.

| Attackers | Survival cost a pull, healer pools | 10% more threat | No enemy on the healer |
|---|---:|---:|---:|
| 1 | 0.264 | -0.03% (-0.04% to -0.01%) | -0.90% (-1.67% to -0.16%) |
| 2-4 | 0.632 | -0.05% (-0.10% to -0.01%) | -0.66% (-1.24% to -0.09%) |
| 5-12 | 1.039 | -0.11% (-0.27% to -0.02%) | -1.50% (-3.64% to +0.02%) |
| 13+ | 1.609 | -0.23% (-0.47% to -0.04%) | -8.43% (-17.75% to -1.30%) |
| All | 0.698 | -0.09% (-0.17% to -0.03%) | -1.69% (-3.14% to -0.41%) |

10% more threat avoids 15.7 (10.8 to 21.2) of the 408 turns and saves 0.09% (0.03% to 0.17%), or 0.12% (0.06% to 0.21%)
before the damage that you then take. The condition for a link in the simulator, set before these numbers existed, was
a saving of 2% in some pull size with an interval above zero. It isn't met. The last column isn't the most that threat
could save, because the single-target spells of enemies whose last swing was not at the healer (16.02 health bars) stay
as recorded. 209 of the turns were by enemies you had not hit yet, which a multiple of your threat can't change. The
healer's part stays under 2% in every pull size down to 70% of your threat. Other members take enemies from you before
that.

### The constants for an attacked healer

These logs agree with [`healer.attacked`](facts.md): 6 of 939 attacked pulls below 13 attackers (0.64%, simulator
0.62%) and 6 of 44 from 13 (14%, simulator 17%). With 40% or more of your health missing, a heal on you followed 0.57
(0.33 to 0.81) times as often in attacked pulls as in the others (simulator 0.51).

## Boss advice and cooldown plans from the Sunken Temple forecast, 22 December 2026

The first-visit forecast of the temple read damage taken 63% to 116% too high by pull size
([forecast against the run](#sunken-temple-first-visit-forecast-against-the-run-19-december-2026)). On 19 December
its packs gave the same gear verdicts, sets and ability orders as the run's own pulls, apart from Consecration at low
opening mana on 5+ attackers. This comparison covers bosses and long cooldowns. No installed decision depends on the
error.

### Bosses

The forecast's 23 boss pulls and the run's own 7 went through the order search with its aura, seal and utility checks
(`live_encounters.rotation_orders`) and the gear weights (`gear_trials.stat_weights`, 40 runs), each side at full
weight. In the game the rest of the history dilutes them. The sheets are the one from before the run (level 53) and
the current one (level 54), at 9179f8c with TZ=America/New_York and PYTHONHASHSEED=0. Two of the run's 7 boss pulls
replay exactly. An enemy whose death doesn't replay took its logged damage as its health (4 enemies in the run, 42 in
the forecast), and an enemy with no logged damage was left out (3 and 1).

| Decision | Forecast's bosses | Run's bosses |
|---|---|---|
| Ability order, both levels | Judgement, Seal of Fury, Swift Judgement, Consecration, Holy Shield, Holy Strike, with Holy Shield's mana kept | same |
| Aura, both levels | Devotion | Devotion |
| Hammer of Wrath, Hammer of Justice, Exorcism, Holy Wrath, Turn Undead | left out | left out |
| Seeds of 4 that open with Seal of the Crusader, level 53 | 1 | 2 |
| Seeds of 4 that open with Seal of the Crusader, level 54 | 3 | 0 |
| Damage taken per second, level 53 | 133 | 96 |

The opening seal is the only pick that differs, and it changes between seeds of the same side. Crusader's mean gain
over Fury is 64 to 168 threat a pull, 0.2% to 0.8% of a boss pull's threat.

At level 53 the best item is the same in 95 of 105 slots over 7 boss profiles, from two seeds a side. The other picks
cost 0.5 to 5.4 points on the run's weights against margins of 8.8 to 26.8, and two seeds of the same side already
change 8 or 9 picks. At level 54, from one seed a side, 74 of 75 are the same and the other costs 12.3 points against
a margin of 30.7. None of the 2,772 and 1,985 scores changes sign beyond its margin on both sides.

### Long cooldowns

No installed cooldown decision reads a projected pull: `USE_POLICY` comes from 16 logged visits, and
the timing study of that day learned from earlier logged visits. The table shows the run's outcome if the thresholds of
`cooldown_runs.fit` had come from the forecast's three projected runs instead of the 13 logged visits before it. The
pulls were converted from history rows with every enemy in reach, so only the two columns compare.

| Use | Damage avoided, logged visits | Damage avoided, forecast | Damage dealt, logged visits | Damage dealt, forecast |
|---|---:|---:|---:|---:|
| Defensive, 10 min | 2,219 | 1,340 | - | - |
| Defensive, 5 min | 3,666 | 2,135 | - | - |
| Area, 10 min | 2,779 | 1,202 | 35,840 | 21,280 |
| Area, 5 min | 4,654 | 4,676 | 65,380 | 58,520 |
| Area, 30 min | 842 | 842 | 13,020 | 13,020 |

So thresholds fitted on projected pulls would do worse on this run. It is one visit: the 879 points between the 10 min
defensive plans are inside the spread of one visit (973, from
[the study's 16](#long-cooldowns-over-whole-runs-19-december-2026)).

### What causes the error

These sizes come from the recorded enemies without a simulation: landed hits times the share this run let through
(0.29), plus spell damage, per second. For the temple they give +120%, +71% and +28% on 2-4 attackers, 5+ and bosses,
where the simulator gave +116%, +81% and +33%.

The mix of elite melee, casters and ordinary enemies is the largest cause. With the run's own mix, 2-4 attackers fall
from +120% to +48%. No other first visit supports a correction, because their small pulls held 0.0 to 0.8 ordinary
enemies against the temple's 1.3.

Caster swing rates are wrong in both directions. A projected enemy keeps the swing times of the logged enemy whose
place it takes, so 147 casters swung like melee enemies and 33 melee enemies swung like casters. Correcting both with
rates measured before each visit doesn't help on the whole:

| First visit | 2-4 attackers | 5+ attackers | Boss |
|---|---|---|---|
| Uldaman | -23% to -25% | +17% to +17% | -14% to -15% |
| Zul'Farrak (4, 9 and 1 pulls) | +2% to -7% | +18% to +10% | +25% to +18% |
| Maraudon | -10% to -7% | +5% to +8% | +2% to +5% |
| Alcaz Prison | +4% to -7% | -20% to -28% | -31% to -35% |
| Sunken Temple | +120% to +107% | +71% to +59% | +28% to +25% |

Alcaz Prison gets worse because its casters' spells hit much harder than those of the logged enemies.

Two faults are in the generated tables. Nightmare Scalebane and Jammal'an read 624 a swing, twice the temple's other
elites, and Scalebane's 87 landed hits give 0.64 of that. The temple's generated swing times run from 1,183 to
1,258 ms, so a classic time of exactly 1,200 would pass the whole-tenth test of `dungeon_spawn_build.measured_speed`;
the classic dump was not read, so that is an inference. Correcting these hits alone gives +104%, +63% and +24%. The
catalog also holds 9 of the temple's names under a second, Forever-only ID with no listed health. The game used the
classic ID every time (88 enemies). The only other such pair is Blackrock Depths' Fireguard Destroyer, whose second ID
makes up 34 of the 1,156 enemies in the forecast of 22 December.

## Party replay rules against the log, 22 December 2026

The [party simulation](../research/docs/party-sim.md) at `82f7c5a` replaces several rules of `831f9c7`. They were chosen on the
development half of the logs, every other session in order of time and 25 of the 49 files. It holds 936 pulls that
support a replay, in 14 sessions, with 10 recorded deaths. The held-out half holds 646 pulls in 11 sessions, with 12
recorded deaths. Two parts were fitted on held-out logs too. The chance that an enemy turns to the healer comes from
the [healer attack study](../research/docs/healer-attacks.md) of all 49 files. The forecast's heal thresholds, sizes, cast time
and mana share come from a fit whose logs include 20 of the 24 held-out files, so the held-out half does not test the
heals independently.

### Forecast before and after

Both versions ran on the same pulls. The new one averages eight sets of rolls. Errors are mean absolute differences of
one set from the log.

| | Development, `831f9c7` | Development, new | Held out, `831f9c7` | Held out, new |
|---|---:|---:|---:|---:|
| Deaths in the forecast, 10 and 12 recorded | 15 | 10.2 | 18 | 23.1 |
| Same player died | 7 | 4.2 | 7 | 7.0 |
| False deaths | 8 | 6.0 | 11 | 16.1 |
| Missed deaths | 3 | 5.8 | 5 | 5.0 |
| Squared error of each player's chance of death | 11.0 | 9.4 | 16.0 | 18.3 |
| Time to clear in seconds, 694 and 487 clears | 2.28 | 0.87 | 2.01 | 1.08 |
| Kill time of an enemy in seconds, 2,454 and 1,849 kills | 1.37 | 0.48 | 1.46 | 0.72 |
| Tank's lowest health in points | 5.40 | 4.42 | 6.34 | 5.97 |
| Healer's lowest health in points | 3.62 | 3.89 | 4.15 | 3.86 |
| Lowest teammate in points | 5.10 | 4.11 | 6.12 | 6.20 |
| Damage to the tank in HP | 174 | 114 | 249 | 170 |
| Damage to others in HP | 154 | 193 | 211 | 269 |
| Damage to others in HP, mean of the eight sets | 154 | 168 | 211 | 241 |
| Healer mana spent, 491 and 488 pulls | 376 | 291 | 340 | 295 |
| Healer casts skipped | 1,394 | 1,047 | 1,308 | 989 |

The goal was at most 1.5 times the recorded deaths on the held-out half. The forecast has 1.9 times as many, so the goal
is not met. Neither version is a useful forecast of who dies, and the new one is no better. Over both halves the
squared errors are 27.0 and 27.7, and saying that nobody dies scores 22. The change has a 95% range over resampled
sessions of -7.5 to +3.5 on the development half and -2.4 to +7.5 on the held-out half.

The time to clear, the kill times, the tank's lowest health, the damage to the tank and the healer's mana came closer to
the log on both halves. The damage to others moved further from it on both, even when the eight sets are averaged.

With the log's targets and heals the replay has all 22 deaths and one false death, which is on the held-out half. It
gives all 2,475 verified kill times of the development half exactly.

### What the wrong deaths come from

Each entry gives the deaths of the same player, the false ones and the missed ones.

| Taken from the log | Development | Held out |
|---|---:|---:|
| Nothing | 4.2 / 6.0 / 5.8 | 7.0 / 16.1 / 5.0 |
| Enemy targets | 4.0 / 3.5 / 6.0 | 10.0 / 13.0 / 2.0 |
| Heals | 7.1 / 13.6 / 2.9 | 11.0 / 20.8 / 1.0 |
| Both | 10.0 / 0.0 / 0.0 | 12.0 / 1.0 / 0.0 |

Taking the heals from the log repairs 9.3 of the 16.1 false deaths on the held-out half. On the development half it
repairs 1.6 of the 6.0 false and 3.2 of the 5.8 missed deaths. It also causes new false deaths while the rules still
choose the targets. A suggestion for the next step is to measure how healers choose their heals.

The next table puts one earlier rule back at a time on the development half.

| Rule put back | Same player | False | Missed |
|---|---:|---:|---:|
| None | 4.2 | 6.0 | 5.8 |
| Mana gains are a lower bound | 6.2 | 10.0 | 3.8 |
| The highest threat always takes the swing | 5.0 | 7.0 | 5.0 |
| A swing at a different player keeps its damage | 3.6 | 3.4 | 6.4 |
| Judgement of Fury does not taunt | 4.2 | 6.6 | 5.8 |
| An instant cast blocks the healer for 1.5 s | 4.2 | 5.9 | 5.8 |
| Only logged hits and heals change health | 4.4 | 5.9 | 5.6 |
| All of them | 7.0 | 7.0 | 3.0 |

The earlier replay matched more of these deaths because its healer ran out of mana that the recorded healer had. The
forecast's healer starts a heal the moment a need reaches the threshold. In 1,830 such moments the recorded healers
made another cast first in 909, and otherwise began the heal after a median 1.10 s. With heals starting at the rates
measured over 12,329 free seconds the forecast had 38.7 false deaths, so it does not use them. Ten deaths cannot
choose between rules, and none was chosen by them.

### Whom an enemy attacks

This section and the next use the development half. Enemies turned away from the tank 855 times. When the highest
threat always took the swing, the replay had 1,843 turns. Threat here is one point per HP of damage and half a point
per effective HP healed, times the tank's own multipliers.

| Teammate's threat over the tank's | Chances | Turns |
|---|---:|---:|
| Below 1 | 67,746 | 177 |
| 1 to 1.1 | 990 | 66 |
| 1.1 to 1.3 | 652 | 117 |
| 1.3 to 2 | 547 | 281 |
| 2 or more | 174 | 144 |

A chance is one swing and one teammate other than the healer. With 20 added to both threats, the log odds of a
turn are -2.3 + 3.2 times the logarithm of the ratio when the enemy is on the tank. When it is on a teammate
they are -3.4 + 1.1 times the logarithm (614 turns in 12,018 chances), and 1.9 higher for the tank after damage
since the enemy's last swing. That term lowers the log loss from 2,075 to 1,728. For a turn to the healer they are
-4.305 + 1.430 times the logarithm, with a log loss of 462. A fit on these logs alone gave -4.00 and 1.67 with 466.
The fits on these logs predicted each log without itself.

After a Judgement of Fury landed, the next swing was at the tank in 331 of 339 cases when the enemy had been on a
teammate and in 1,567 of 1,575 when it had been on the tank. After only a melee hit it was 254 of 833.

The next table compares the turns that the rule expects with the log over every swing where it had to choose.

| Turn | Development, log | Expected | Held out, log | Expected |
|---|---:|---:|---:|---:|
| From the tank to the healer | 70 | 51 | 76 | 63 |
| From the tank to another teammate | 785 | 754 | 590 | 770 |
| From a teammate to the tank | 802 | 769 | 690 | 608 |
| Between teammates | 160 | 114 | 94 | 47 |

### Damage, mana and health

The same enemy kind dealt the tank 0.36 times the healer's damage per attempt (95% range 0.28 to 0.47, 465 attempts,
101 kinds) and 0.53 times that of other teammates (0.42 to 0.69, 4,253 attempts, 272 kinds). Misses count as zero.
A swing at another player than in the log is scaled by the inverse, 2.8 and 1.9. The held-out half has 2.5 and 2.0.

The recorded casts ended 151 mana below the last reading on average when gains were a lower bound. A gain is now the
change in balance plus the prices in between, and they end on the last reading in 485 of 491 pulls. The other six
contain a loss: a mana drain in two, the healer's death in two and at most 7 mana in two. The next cast began within
the assumed 1.5 s after 783 of 1,933 instant casts. The healers gave 1,123 of 1,257 direct heals to the player with the
highest projected fraction missing.

Of 144,158 health readings 9,878 differed by at least 1 HP from the last one plus the logged hits and heals. The
largest group was 214 clean Life Taps with a median cost of 14.5% of maximum health.

Of 11,107 tank swings 99% landed within 8.0 yards, and of 2,937 Judgements of Fury 95% within 10.2. Of the hits that
follow a swing within 0.1 s, 69% (Touch of the Grave) to 100% (Seal of Righteousness) landed on the enemy it hit.

Damage that lands after its source died in the trial is lost. In the replay that is 1,121 hits and 2.3% of the damage
the party took in the log.

### Attacking loose enemies

The switch moves the tank's attacks to a loose enemy in reach and is compared with the replay that follows the log. The
control moves attacks to another enemy in reach that is already on the tank. On the development half it moves 924
attacks against 1,363, and none in 108 of the 336 pulls that the switch changes. The ranges are 95% over resampled
sessions.

| Plan | Teammates saved / lost | Tank saved / lost | Damage to others in HP | Damage to the tank in HP | Healer mana |
|---|---:|---:|---:|---:|---:|
| Development, switch | 0.9 / 1.9 | 2.4 / 0.8 | -21,621 (-2.8%), -37,546 to -5,601 | +4,216 (+0.3%), -4,360 to +12,021 | -7,842 (-0.9%), -13,239 to -2,825 |
| Development, control | 0.0 / 3.0 | 1.5 / 1.2 | +6,329 (+0.8%), -7,338 to +26,233 | -13,345 (-0.8%), -27,432 to -3,808 | -5,446 (-0.6%), -10,278 to -1,560 |
| Development, switch minus control | 0.9 / -1.1 | 0.9 / -0.5 | -27,950 (-3.6%), -42,250 to -14,585 | +17,561 (+1.1%), +6,513 to +29,001 | -2,396 (-0.3%), -5,337 to +134 |
| Held out, switch | 0.5 / 6.5 | 1.5 / 2.4 | -11,250 (-1.5%), -30,480 to +5,611 | -5,536 (-0.3%), -20,321 to +6,886 | -13,272 (-1.5%), -24,123 to -4,072 |
| Held out, control | 0.0 / 6.8 | 2.0 / 2.5 | +11,505 (+1.5%), -2,182 to +28,081 | -16,896 (-1.0%), -31,893 to -4,891 | -7,176 (-0.8%), -14,851 to -594 |
| Held out, switch minus control | 0.5 / -0.2 | -0.5 / -0.1 | -22,755 (-3.1%), -39,278 to -9,107 | +11,360 (+0.7%), +4,364 to +19,694 | -6,095 (-0.7%), -10,022 to -2,270 |

The switch shows no saving in deaths. On the held-out half it saves 0.5 teammates and loses 6.5, and the control loses
6.8, so any departure from the recorded fight costs some. Compared with the control the switch moves damage from
teammates to the tank on both halves. Part of its mana saving also appears with the control.

## Party deaths by player, 22 December 2026

The [all-run comparison](../research/docs/party-validation.md) checks the same player in the same pull. A false
death is a player who died only in the model. A missed death is a player who died only in the log.
The comparison counts each player once per pull, even if several players die together.

The desktop ran the replay at `9179f8c` and the corrected replay on the same frozen inputs.
The 49 files contained 2,198 distinct pulls and matched all 1,358 dungeon history rows.

```powershell
python -m research.party_validation --root $root --workers 4 --out inputs\local-comparisons\party\validation.json
python -m research.party_report inputs\local-comparisons\party\validation.json --out inputs\local-comparisons\party\comparison.html
```

### Where deaths diverged

Of 45 modeled and 21 recorded deaths, 11 agreed. The 34 false and 10 missed deaths occurred in
26 pulls. Across 6,549 player appearances, the tank had 15 false and four missed deaths, the
likely healer seven and three, and other players 12 and three.

In local diagnostic replays, replacing the healer's actions with the recorded ones reduced false
deaths to 12. Using the recorded enemy melee targets alone left 33. Omitting extra swings after
recorded kills left 22. These controls overlap. Unlimited healer mana left only four false deaths
but missed 14 of the 21 recorded deaths.

### What changed the estimates

The healer lacked the usual direct heal's mana at 26 of the 34 false deaths. A cast can hide
a gain between mana readings. Of 342 isolated payments within 0.1 seconds, 53 differed from the
listed price. A discount can resemble a gain. The [recovery estimate](../research/docs/party-healer.md)
therefore uses evidence for the same spell ID and listed cost in that pull. All 24 direct heals
cast below 10% mana cost less than the fitted direct heal. The model can repeat a cheaper
cast already observed in the pull with its own size and duration.

Removing continued attacks eliminated twelve false deaths. In six of the eight affected pulls,
a blocked healer attack delayed the first kill. In the other two a player died before attacking.
Of 21 enemies that survived their recorded killing blow and hit those players, 19 received
no more melee attacks while other enemies still took damage. Both estimates give those enemies
priority for existing melee swings. The tank can still switch to regain threat.

The desktop varied these rules on the same pulls. The rows for cheaper heals alone and
melee alone both start with the maximum health correction.

| Rules in the replay | Matched deaths | False deaths | Missed deaths |
|---|---:|---:|---:|
| Original replay | 11 | 34 | 10 |
| Estimate mana gains hidden by a payment | 11 | 26 | 10 |
| Also preserve health percentage when maximum health changes | 12 | 27 | 9 |
| Health correction and cheaper heals | 12 | 22 | 9 |
| Health correction and melee on surviving enemies | 12 | 17 | 9 |
| Health correction and both changes | 12 | 14 | 9 |
| Include environmental hits and self-damage | 12 | 19 | 9 |
| Also account for Dark Sacrifice and delayed passive heals | 13 | 20 | 8 |

The intermediate replay with 14 false deaths omitted 78 environmental hits and 1,722 self-hits.
The environmental overkill field was zero even on a fatal hit. Of 58 hits with a prior comparable
health reading, 54 agreed with the loss capped at that reading. Keeping these hits gives the
healer the actual injuries to respond to. Omitting them understates the work.

Each of 219 Dark Sacrifice ticks followed a successful cast by that player with the same spell ID.
One tick shared its timestamp with a hit. The median loss on the other 218 ticks was 8.96% of prior health.
The replay uses the measured losses where the health readings support them. Allowing mana from
a rejected cast gave the healer a benefit it had not paid for. The [healer schedule](../research/docs/party-healer.md)
links both effects to the cast.

All 18 Touch of the Grave self-hits had an equal effective heal 7 to 17 milliseconds later.
Of 1,389 healer hits on enemies, 1,379 had a unique heal with the same spell ID within 25 milliseconds.
Matching only at the hit timestamp paired 156 heals. Just 27 matched the damage in effective HP.
The 25 ms limit is a judgement based on those timings.

### Same players and pulls

Both replays compared 1,582 pulls, including 1,249 in dungeons. Of the 1,358 dungeon history rows,
1,164 supported both trials. A matched history row can lack the health or combat evidence needed
for a paired result. Across the 94 session and zone combinations the corrected model counted
33 deaths against 21 recorded.

| Player | Matched | False | Missed |
|---|---:|---:|---:|
| Tank | 7 | 9 | 3 |
| Likely healer | 2 | 4 | 2 |
| Other players | 4 | 7 | 3 |
| Total | 13 | 20 | 8 |

The replay kept all 11 original matches, caught one more tank death and one more healer death,
and removed 16 false deaths in ten pulls. Two new false tank deaths came from melee swings.
Either substitution below corrected one. The other persisted with both. The number of player
outcomes that differed fell from 44 in 26 pulls to 28 in 18 pulls.

The 20 false deaths spanned 11 pulls, all in dungeons. In 16 cases there was a modeled healer.
In 12 of those cases the healer lacked mana for the usual direct heal and had no affordable
earlier rank. Five deaths followed the healer's death, three were the healer's own death and
four occurred with a living healer free to cast.

| Same pulls with recorded actions substituted | Matched deaths | False deaths | Missed deaths |
|---|---:|---:|---:|
| Healer actions | 17 | 13 | 4 |
| Enemy melee targets | 14 | 14 | 7 |
| Both | 19 | 4 | 2 |

The two misses with both substitutions were tank deaths. Even the recorded actions leave
uncertainty about health between readings. The controls use information from the same log.
They measure the effect of each assumption on these replays and cannot establish accuracy
on future runs or the outcome of a different tank decision.

The modeled enemies made 2,681 extra swings, down from 6,586. Opening mana plus gains equaled
spending plus remaining mana on all 979 pulls with a simulated healer under both plans.
Mean absolute errors fell on the same pulls. The common damage comparison includes environmental
hits and self-damage in the observed total for both replays. The original report excluded both.

| Measure | Original | Corrected |
|---|---:|---:|
| Tank minimum health in percentage points | 5.965 | 5.784 |
| Damage to other players in HP against common observations | 250.60 | 177.06 |
| Damage to other players in HP as reported by each version | 210.48 | 177.06 |
| Healer spending in mana | 379.34 | 357.86 |
| Duration in seconds on 1,182 common clears | 2.1655 | 2.0312 |

## Party healer mana and time to clear, 22 December 2026

The [party replay](../research/docs/party-sim.md) uses the healer's mana at a successful cast as the balance
before payment. In the original 1,358 dungeon history windows, 910 had one player other than the
tank who led effective healing on the tank without a tie. The healer had 16,074 successful casts
with readable mana and cost. Of these, 6,599 showed a positive cost.

The local audit (`python -B extract.py`, then `python -B timing.py`) took the preceding and following
readings for that healer in log order within one second of the success, including timestamp ties.
It required the same mana cap and excluded other paid or unknown casts, resource changes, deaths,
log resets and time reversals. Of 157 qualifying casts, 85 had the same mana before and at success
and lost exactly the listed cost at the next reading. None showed that drop before success.
The other 72 did not resolve the order. Requiring strictly earlier and later readings on events
other than casts (`python -B strict2.py`) left 76 cases, 27 with payment after the reading and none
with payment before. These scripts and their inputs stay on the PC.

The [all-run comparison](../research/docs/party-validation.md) used the same frozen logs and history for
both target choices. Run this on the desktop with the corresponding input root.

```powershell
python -m research.party_validation --root $root --workers 4 --out inputs\local-comparisons\party\validation.json
```

The 49 files yielded 2,198 distinct pulls in 94 groups by session and zone. All 1,358 dungeon
history rows matched their original pulls. Of those, 1,164 supported both estimates, 170 lacked
a second identified player and 24 lacked opening health. Another 85 paired dungeon pulls and
333 paired pulls outside dungeons brought the total to 1,582. In 1,187 pairs the opening health,
damage and healing reproduced every enemy's recorded kill time. The other 395 used fixed windows.

| Sample | Pulls | Recorded mean | Model mean | Model mean absolute error |
|---|---:|---:|---:|---:|
| Time in seconds on model clears | 1,182 | 30.712 | 32.878 | 2.165 |
| Time in seconds on dungeon model clears | 900 | 33.370 | 34.952 | 1.582 |
| Damage to other players in HP on all pairs | 1,582 | 935.0 | 1,047.1 | 210.5 |
| Damage to other players in HP on dungeon pairs | 1,249 | 1,091.2 | 1,226.1 | 236.1 |
| Healer mana spent on all pairs with a modeled healer | 979 | 1,784 | 1,576 | 379 |
| Healer mana spent in dungeons | 902 | 1,693 | 1,480 | 370 |
| Visible healer mana gains on all pairs with a modeled healer | 979 | 729 | 704 | 25 |

Across the 979 pulls with a modeled healer, the model skipped 2,679 recorded casts while busy
and 50 for insufficient mana. Switching targets gave 2,716 and 51 respectively. These counts
compare the two simulated schedules. They do not indicate errors by the player.
For both choices on all 979 pulls, opening mana plus applied gains equaled
spending plus remaining mana. Neither balance left the range from zero to the opening cap.
Recorded spending uses estimates from successful casts. Spending between readings can hide gains.
With recovery disabled and all else equal the model gave 164 player deaths. Counting visible gains reduced
this to 45 against 21 recorded. In dungeons the corresponding counts were 153, 43 and 20.
Of 1,187 dynamic fights, the model wiped on three and left two unfinished. Switching targets
gave 46 deaths, four wipes and seven unfinished fights.

Both plans cleared 1,176 packs, including 895 dungeon packs. In those dungeon packs switching
melee targets reduced modeled damage to other players from 1,124 to 1,050 HP per pull and
increased mean time from 34.731 to 35.449 seconds. Recorded means were 1,003.7 HP and
33.156 seconds. The modeled saving of 74 HP was smaller than the model's 212.2 HP mean
absolute error. These replays reuse recorded attacks and visible mana gains. They cannot
establish what would have happened with other targets or justify a change to live advice.

## Death markers in the party replay, 22 December 2026

The ten pulls in the anonymised Maraudon fixture contain eight `UNIT_DIED` events for one player across
seven pulls. The player had positive health before and after each event, then cast spells and dealt damage
in the same pull. The lowest reading was 62.7%. No player had a killing hit, a zero health reading or a
resurrection. Counting the first marker for each player in each pull would give seven deaths.

The party report counts a player death on a killing hit or when a marker and zero health agree. A marker
alone produces a warning. The trailing flag was 1 on all eight events. This sample cannot establish what
that flag means or how often the rule misses deaths with incomplete readings.

To reproduce the pull counts, decompress `tests/fixtures/replay/WoWCombatLog-121426_214428.txt.gz` into
`inputs/replay.txt` and run `python -m research.party_sim --details --guid Player-0001-00000001 inputs/replay.txt`.
The event check used `pipeline.combatlog_lines.iter_events` on the same file and matched each marker to the
player's advanced health readings and successful casts within the native pull window.

## What an aura does for the rest of the group, and extra trials near a tie, 22 December 2026

What was measured. The aura check (`pipeline/aura_comparison.py`) adds four effects to the simulated pulls and stops
adding trials once a difference is clear. The group's values come from 356 pulls with other players in 7 dungeon runs,
5 to 19 December, counted by a script kept off the repository because it reads the raw logs.

The others' physical damage before armor, in melee hits of the pull's mean enemy (standard errors from drawing whole
runs again), and what 620 armor would have kept off them:

| Enemies | Pulls | Players | Pets | Saved a pull | Players and pets since 14 December | Saved |
|---|---:|---:|---:|---:|---:|---:|
| 1 | 25 | 0.47 +/- 0.11 | 0.17 +/- 0.07 | 11 +/- 3 | 0.45, 0.21 | 12 |
| 2 to 4 | 112 | 4.01 +/- 0.65 | 0.63 +/- 0.14 | 87 +/- 10 | 2.87, 0.72 | 76 |
| 5 or more | 169 | 14.32 +/- 3.90 | 2.03 +/- 0.34 | 240 +/- 66 | 8.58, 1.85 | 153 |
| Boss | 50 | 5.10 +/- 1.86 | 0.74 +/- 0.28 | 157 +/- 50 | 3.42, 0.95 | 134 |

An enemy's swing took 60.1 +/- 1.7% of its hit before armor from another player and 24.5 +/- 1.7% from Chris, avoided
swings included (58.0% and 21.1% since 14 December).

Enemies' direct physical abilities on Chris in the same pulls, before his 6,638 armor and in the same hits, and what
620 armor would have kept off him. They fell by half or more, so the comparison uses the later values and takes the
distance to the whole sample as their error:

| Enemies | Abilities | Saved a pull | Abilities since 14 December | Saved |
|---|---:|---:|---:|---:|
| 1 | 0.15 +/- 0.15 | 0.9 +/- 0.6 | 0.03 | 0.2 |
| 2 to 4 | 3.33 +/- 1.16 | 20 +/- 6 | 1.32 | 9 |
| 5 or more | 7.79 +/- 2.65 | 36 +/- 12 | 3.13 | 15 |
| Boss | 2.12 +/- 1.00 | 18 +/- 7 | 1.10 | 12 |

Devotion Aura's survival cost below Retribution Aura's on the planned level 54 character of snapshot 314 (5,597 health,
620 armor), 160 paired trials a pull, with one standard error from the rolls and one from the measured effects. "None
of the four" uses 40 trials:

| Enemies | Pulls | Lead | Rolls | Effects | Without its armor on the others | None of the four | Net threat | Damage |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 36 | 8.1% | 0.2 | 0.3 | 7.2% | 6.4% | -3.4% | -3.0% |
| 2 to 4 | 123 | 6.4% | 0.1 | 0.6 | 5.1% | 4.3% | -6.9% | -6.2% |
| 5 or more | 142 | 5.1% | 0.1 | 1.2 | 3.7% | 3.2% | -9.2% | -7.9% |
| Boss | 39 | 4.3% | 0.2 | 0.5 | 3.4% | 2.5% | -6.4% | -5.4% |

The tie boundary is 2% or two standard errors of the effects, whichever is larger. The check picked Devotion in 40 of 40
repeats with other rolls in every row, at 4 trials a pull in 139 of the 160 and once at the limit of 64. The repeats say nothing about the effects' own
error. A saving of nothing on the others would still leave every row past 2%. Not modeled: deaths of other members (all
3 to 5 in these runs came in one pull, too few for a rate), and the group's changed targeting under another aura.

Whether stopping early favors an answer. Made-up differences with a known true lead, 400 comparisons each, with the
roll error of the boss pulls (39 pulls, 1.25% of the cost at 4 trials). "Fixed" plays 64 trials a pull every time:

| True lead | -2% | 0% | 1% | 1.5% | 2% | 2.5% | 3% | 4% | 6% |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Devotion with extra trials as needed | 0% | 0.2% | 0.5% | 8.0% | 51.5% | 95.2% | 99.5% | 100% | 100% |
| Devotion with fixed trials | 0% | 0% | 0% | 5.8% | 49.8% | 95.2% | 99.8% | 100% | 100% |
| Mean trials a pull | 58 | 18 | 37 | 52 | 57 | 50 | 31 | 11 | 4 |

The largest difference is 2.3 points of 400 comparisons, next to the boundary. With 4 pulls the two agree within 0.3
points. `tests/test_aura_comparison.py` repeats a smaller version.

## Sampling errors of a build and the Stamina measurement, 22 December 2026

What was measured. `pipeline/sampling_errors.py` recalculates a build's stat values without one block of runs or one
fight shape at a time. The checks below ask whether its errors match the spread of real repeated builds, whether it
leaves the tables unchanged, and what more precision would change. Level 54 means the planned character of
snapshot 314 (5,597 health); level 51 is the public fixture.

The errors against real repeats. On level 51 the ratio of the estimated error to the actual spread over 5 seed sets has
a median of 0.93 for single stat values. Leaving the shared Stamina measurement out, as if every stat value were
independent, changes an item score's error by a factor of 0.47 to 1.44 (10th to 90th percentile of 389 listed items
at level 54, median 0.90), so the shared measurement can both widen and cancel a score's error.

Unchanged tables. On the same level 54 inputs, master 48a354e and 75bb638 wrote byte-identical item scores, stat
measurements, rotation table and rotation report, and so did builds with and without the diagnostics.

Cost of the diagnostics on the desktop, 8 workers, two builds each, alternating: 176.7 s without and 186.3 s with. The two
builds without differ by 10.6 s, so the 9.6 s is not separable from noise. The main process uses 16 MB more in both pairs
(374 MB against 358 MB). The file is 174 KB.

The Stamina measurement at level 54, from 24 blocks of 960 runs in each band, before and after the planned character's
Kings and Fortitude (#480). The spread is one standard deviation between blocks; with 24 blocks it is itself
known to about 15%, so the changes between the two characters are within noise.

| | 1 attacker | 2-4 attackers | 5+ attackers | Single boss |
|---|---:|---:|---:|---:|
| Deaths per 960 runs, before and after | 0, 0 | 0.1, 0 | 4.7, 1.9 | 8.3, 3.4 |
| Spread, before and after | 7.7%, 10.8% | 12.9%, 8.8% | 17.9%, 19.3% | 20.0%, 17.6% |
| Share of the variance from deaths, after | 0 | 0 | 50% | 68% |
| Spread after, deaths left out | 10.8% | 8.8% | 13.7% | 13.0% |
| Spread after, four times the runs | 4.4% | 5.4% | 10.6% | 7.5% |

Death share means the covariance of the death term with the whole value, so it can include what deaths share with lowest
health. Level 51 has almost no deaths on the planned character and does not show this. Smoothing the death
rate over the existing runs leaves 16% on 5+ attackers and single bosses.

What an exact Stamina value would change at level 54. Eight builds with different seeds, each compared with the mean of
the eight, which includes the build itself, so the counts are probably somewhat low:

| Wrong per build | Now | Near-exact Stamina |
|---|---:|---:|
| Owned verdicts (6), best survival, threat and mana sets (24) | 0 | 0 |
| Best damage set (8 profiles) | 0.9 | 0.9 |
| Mana set eligibility (40) | 0.1 | 0.1 |
| Sign of an owned item's score (16) | 0.2 | 0.2 |
| Owned item beyond its margin (16) | 0.8 | 0.4 |
| Sign on the upgrade list (395) | 20.2 | 16.5 |

The aura choice at 4 runs a pull. Devotion's survival cost is 6.2%, 4.6%, 3.2% and 2.9% below Retribution's (1
attacker, 2-4, 5+, boss; 36, 123, 142 and 39 pulls, 160 runs each). The shipped rule keeps an aura whose
cost is within two standard errors, taken as if the two auras did not share random rolls. At 4 runs a pull that picks
Devotion in 0, 35, 26 and 0 of 40 repeats; at 40 runs a pull it picks Devotion in all 4 repeats of every band. The
effect of either aura on the rest of the group is not simulated.

Ways to estimate the stored stat errors (`weight-errors.json`), on 12 dungeon runs with 40 groups of pulls, 19 of them
with 5 or more pulls. The estimate leaves one run out, and coverage is the share of that run's groups with 5 or more
pulls that fall within one error; 68% is the target if errors are normal. One group moves a share by 5 points. Errors in
brackets are the middle 95% when whole runs are drawn again. The measure is lowest health.

| | Current | At least 5 pulls | Weight by pulls, up to 10 |
|---|---:|---:|---:|
| Armor | 0.64 (0.21-0.77), 95% | 0.30 (0.18-0.40), 58% | 0.42 (0.22-0.55), 79% |
| Block value | 0.40 (0.21-0.55), 84% | 0.26 (0.10-0.43), 58% | 0.31 (0.20-0.45), 63% |
| Defense | 0.47 (0.18-0.56), 89% | 0.34 (0.20-0.40), 74% | 0.34 (0.19-0.44), 74% |
| Dodge | 0.33 (0-0.43), 58% | 0.17 (0-0.37), 26% | 0.21 (0-0.36), 37% |
| Hit | 1.14 (0-2.60), 79% | 1.45 (0-1.54), 79% | 1.29 (0-1.57), 79% |

No estimator is best for every stat. A minimum of 5 pulls leaves 2 groups with 1 attacker and 3 on single bosses. In
groups below 5 pulls the prediction is lower than the run's own value for Armor, Block value, Defense and Dodge
(22-28% lower against at most 3% in larger groups), so leaving them out also removes a consistent difference, not only noise.
For Strength and Attack power the current estimate is 0 on one of the two measures, because a change of seed moves
the values more than the prediction misses them.

## The planned character's Kings and Fortitude, 22 December 2026

Fault. Scores and advice used the snapshot with only your own buffs. A snapshot saved without your Blessing of Kings
gave about 9% lower primary stats than the same character saved with it, and Fortitude, which advice assumes, was
never added. In Sunken Temple (level 54) the median logged maximum health was 6,377 against 4,682 planned.

Rule. `CHAR.planned` (`pipeline/planned_sheet.py`) has your own Kings on, the priest's Fortitude at the rank your pulls
recorded, and no other group, camp, food, elixir, world or proc buff. Primary stats are rounded down after the
multiplier, as the client shows them. `CHAR.recorded` and `CHAR.buff_independent` are unchanged, and replays, history
and solo studies read only those.

Check against logged pulls. The benchmark's 8 Maraudon pulls of 14 December, played by the planned character from
snapshot 216, which was saved without Kings or Fortitude (`tests/accuracy_benchmark.py`, 20 trials per shape):

| Planned minus logged | Before | After |
|---|---:|---:|
| Maximum health | -28.6% | -6.7% |
| Lowest health | -7.8 points | -1.8 points |
| Damage taken per second | -0.9% | -1.9% |
| Threat per second | -18.6% | -15.3% |
| Damage dealt per second | -15.1% | -11.2% |

The pulls also had Divine Spirit, camp, food, elixirs and Ogre Dominance, which the planned character leaves out on
purpose, so it stays below them. The snapshot is level 51 and the pulls were level 50. Eight pulls are few, and all have
5 or more attackers; the other bands have no such check here.

Why damage taken moves away from the log while health moves toward it. Nine seed sets of 20 trials, changing one group
of stats at a time (percent change from the sheet named, two standard errors):

| Change | Damage taken | Threat | Lowest health against the log |
|---|---:|---:|---:|
| Old sheet | 0 | 0 | -8.3 points |
| Old sheet + planned health | -0.1 +/- 0.2 | +0.8 +/- 0.2 | -3.1 |
| Old sheet + Kings' Agility (armor, dodge, crit) | -0.4 +/- 0.1 | +0.0 +/- 0.1 | -8.1 |
| Old sheet + Kings' Strength (block value, attack power) | -0.5 +/- 0.1 | +0.8 +/- 0.1 | -8.2 |
| Planned sheet | -1.1 +/- 0.3 | +3.7 +/- 0.6 | -2.9 |

The extra health does not change damage taken. Kings' Agility and Strength lower it by about 1%, as they should. The old
sheet was close to the log because two errors offset each other: with the log's own character the simulator takes 8%
less damage than the log on these pulls (the benchmark's "own pulls" row had it before this change), and the old sheet
lacked avoidance and block. The 8% is a separate error of the simulated incoming damage on these pulls.

The threat and damage gaps are not left over from this change. On the planned sheet the pulls' spell power (185 against
76) adds 14% threat and 10% damage, and their mana, Spirit and 29 mana per 5 s add 10% and 8%; both come mostly from
buffs the planned character leaves out. With the log's own character, threat and damage read 24% and 22% above the log,
because the trial plays the advised order and not the recorded casts, whose replay is within 1%.

Effect on advice at level 54. Item scores, the rotation report and a fresh talent search were built for snapshots 314
(saved with Kings) and 310 (without) on master and on this change, with three seed sets each (12 builds). The two
snapshots have the same gear and talents. On master their item scores differed by 2.4 on average and by up to 33.6;
now by at most 0.73, from the 0.01 rounding of recorded weapon damage, and all 328 choices compared agree in every
seed set.
Snapshot 314, mean of the seed sets, master and then this change:

| Band | Lowest health | Survival cost |
|---|---|---|
| 1 attacker | 90.6%, 92.1% | 0.137, 0.114 |
| 2-4 attackers | 71.8%, 75.3% | 0.500, 0.418 |
| 5+ attackers | 58.7%, 63.3% | 0.929, 0.767 |
| Single boss | 53.1%, 57.6% | 1.147, 0.954 |

The ability order of every band, the pre-pull seal, the six owned verdicts and the mana sets' eligibility did not change
in any way that held across the seeds. One owned trinket's score on one boss fell inside its margin (7.5 +/- 5.7 to
6.6 +/- 7.8). Of 1,761 candidate scores, 20 changed sign in every seed set; changing only the seed changes the sign of
160 to 188. Best sets, the talent order after level 55, the aura for 5+ attackers and the seal thresholds vary with the
seed on both versions, so three seed sets cannot show a small effect on them.

Unchanged. On the fixture the export without its new keys, the replays on the recorded and buff-independent sheets, the
per-pull residuals and the report's comparison on recorded pulls are byte-identical to master 724d0f5.

## Heal size when a candidate changes maximum health, 22 December 2026

Fault. The group healer's heals are shares of maximum health. `live_encounters.healed` gave the healer no reference,
so a trial with 10 more Stamina also got heals about 3.5% larger. That trial is the unit every measured gear score is
divided by. The held-out stat steps, talent builds, the Wisdom gear table and the replay's health override had the
same fault. `gear_trials.compare` and the carried Ogre Dominance stacks already kept the worn size.

Rule. Heals are sized for the worn sheet's maximum health (`pull_healer.sized_for`). When she heals follows the share
missing of the candidate's own health. Touch of the Grave, Lay on Hands and Templar's Bulwark still follow the
candidate's health, and so does the party damage term of the survival cost, which this change leaves as it was.

What the logs show. The fixed size is an assumption the logs support without proving it. Within one log, healer, spell
and rank, with maximum health varying by 5% or more, direct heals without crits grew as maximum health to the power
0.19 +/- 0.09 (2,311 heals, 48 logs, 7 November to 20 December): 0.19 +/- 0.10 up to 13 December and 0.21 +/- 0.03 on
257 heals of 4 later logs, too few logs for that error to be trusted. Heal over time ticks gave 0.15 +/- 0.12, Prayer
of Mending -0.02 +/- 0.03 (360 heals) and missing health when the heal lands 0.77 +/- 0.37. A heal that scaled with
your health would give 1. The variation comes from buffs, not gear swaps, so a small growth stays possible.

Calibration. Over the main healer's logs the median direct heal went from 300 health at 979 maximum health (level 20)
to 1,759 at 6,137 (level 48), and its share stayed between 0.22 and 0.36, because her level and spell ranks rose with
your health. The model's median direct heal is 0.284 of maximum health and its Renew 0.145; the casts of 16 to 19
December gave 0.274 (32 heals) and 0.147. Prayer of Mending reads 0.0605 against 0.082. The export's sheet has less
health (4,682) than those pulls (about 6,100), so in health points the planned heals are about 25% smaller than the
logged ones. That difference existed before and is unchanged; no recent pull was near 4,682 to test it.

Effect on Stamina's value, snapshot 314 (level 54, five seed sets of 40 runs on 24 pull shapes), growing heals over
fixed heals, 95% range over pulls: 1 attacker 1.08 (1.03 to 1.14), 2-4 attackers 1.36 (1.27 to 1.44), 5+ attackers
1.66 (1.48 to 1.86), single boss 1.67 (1.48 to 1.94). No band fell to zero or lost its measurement. 34,560 runs with
unchanged health were identical in every result field.

Step size. 60 measurements of 40 runs per step with fixed heals, percent difference from the 10-point step (two
standard errors) and the spread of one measurement:

| Band | 10 | 20 | 30 | 40 |
|---|---|---|---|---|
| 1 attacker | spread 7.4% | -1.4 +/- 1.6, 5.4% | -2.5 +/- 1.9, 4.2% | -4.2 +/- 1.9, 3.9% |
| 2-4 attackers | spread 12.1% | +0.1 +/- 2.2, 7.6% | -0.5 +/- 2.6, 6.2% | -2.0 +/- 2.7, 5.1% |
| 5+ attackers | spread 21.1% | -5.7 +/- 4.5, 14.3% | -8.3 +/- 4.5, 10.4% | -9.7 +/- 4.9, 7.4% |
| Single boss | spread 19.3% | -1.8 +/- 3.8, 12.7% | -3.9 +/- 4.3, 10.0% | -6.9 +/- 4.2, 8.6% |

A larger step is steadier but reads Stamina low, by a different amount in each band. An error in the unit raises every
other stat's score by the same share on every build, so the step stays at 10. Four times the runs at step 10 had about
the error of step 30 without the bias (15 estimates a band); that is not adopted here.

Whole runs, 24 December 2026. Recorded pulls had the same fault until then: a study that gave them other gear left the
healer without a reference. `simulation_residuals.ReplayCase` now holds the recorded size. On 24 pull shapes with five or more
attackers (level 51 fixture sheet, 24 seed sets of 20 runs), 20 Stamina saved 3.7 +/- 0.2% of the survival cost with fixed
heals and 5.9 +/- 0.2% with growing heals. The check with a known answer: with growing heals and without absorbs, 6.1% more
maximum health gave the same healer mana (0.3139 against 0.3140 pools) and the same lowest health (60.92%) as 5.8% less
damage of every kind, which is what a heal that scales with your health implies.

Runs for 5 or more attackers (24 December, snapshot 324). 32 seed sets of 40 runs gave Stamina values of 0.102 to 0.256
with a spread of 17%. For 5,533 pairs of listed items of the same slot, the score difference from one set was 4.5
Stamina off the mean of all sets (root mean square), and the better item was wrong in 2.5% of pairs. Taking Stamina's
value from 4 to 16 sets left 3.3 and the same 2.5%, because every item is divided by the same number. Two sets for every
stat left 2.3 and 1.6%, so this band now plays 80 runs. The wrong pairs were near ties: the mean loss was 0.04 Stamina a
pair before and 0.02 after. Only Stamina, Defense, armor, Strength, dodge, block value and spell power were measured.

Stat error margins. The errors behind `weight-errors.json` were recomputed on its 12 runs with growing and with fixed
heals. Resampling the runs, every stat's change includes zero, and other seeds move most stats by more (Dodge 0.77
against 0.45, Attack power 0.30 against 0.19). The stored errors stay. How far they depend on the seeds is a separate
weakness of the method.

The accuracy benchmark is unchanged in every score, because it never changes maximum health; it can't detect this
fault. `tests/test_candidate_health.py` covers it.

## Recovery records, paired delivery and drink attribution, 21 December 2026

Three faults in the first recovery release (master 1442105), each shown on that revision before the fix. A paired
build left the player PC without `recovery.md` and `recovery.json`: neither file was in the paired transfer or
acceptance lists, so the paired test's player folder raised `FileNotFoundError` on `recovery.md`. The addon's gap
records lived only in the save's last 300 pulls: `recovery.addon_gaps` gave one record with the pull present and none
after removing it. Drinking took the whole positive rest of a gap whenever a drink aura was seen: a 2 s drink in a
synthetic gap with 1,180 unexplained mana gave drinking 1,180; and a gap whose aura reads were hidden gave drinking
0, the same as a gap without a drink.

The archive (`pipeline/recovery_archive.py`) keeps each pull's `recovery` record with its character, level, zone,
date, addon and schema version, keyed by character and pull start, in `recovery-archive.json.xz` beside the save
copy. A record closed by the next pull or a cap replaces one still `open`, and a later end time replaces an earlier;
otherwise the stored copy stays. Pulls that had left the save before the archive was first written are not
recoverable from any copy.

Drink attribution (`pipeline/recovery_drinks.py`) is an estimate from three readings, none a direct drink amount.
A ladder step-up at time t to a cost c says your mana was under c at the previous check p and at least c at t.
For the first and last step-up inside one drink (costs c0 and c1), the rise over (p0, t1] is more than c1 - c0 and
the rise over (t0, p1] is less than it, however far either reading overshot its cost. The low bound takes out
regeneration from `GetManaRegen` outside the five-second rule (counting a spend just before the span) and logged
gains over (p0, t1] and divides by that span; the high bound does the same over (t0, p1]. The central rate uses
c1 - c0 over (t0, t1], which reads low when the first step-up overshot. A record with any hidden or out-of-order
ladder answer gives no rate, since its check times are then not readings of known mana. A drink with fewer than two step-ups takes the median rate
of the same spell at the same level, or stays unmeasured, and attributed mana never exceeds the gap's unexplained
rise. Direct: aura spell, start, length, end and why it ended; ladder rungs and check times; power update times.
Estimated: drink mana and rate, regeneration. Unavailable: current mana, drink mana as such, and whether a power
update is a drink tick. The rate for Moonberry Juice (1135) and the 29-tick reading of its aura text (2,394 / 29 =
82.6, text 83 a second) stay unmeasured until saves from the current addon version carry drink records; no Forever save has one yet.
Tests: `tests/test_recovery.py`, `tests/test_recovery_archive.py`, `tests/test_paired_build.py` (mock data).

## Recovery between pulls, 21 December 2026

Sources. The Forever combat log writes no Drink or Food aura and no drink or food mana for anyone: none in 46 logs
(7 November to 19 December), and none for spell IDs 1135, 1127, 1129 or 1249521 or those names in the 31 laptop logs
of 6 to 20 December, also not in the seconds of 12 December 18:20:23-24 when the addon first saw Drink 1135 and Food
1127 while the log wrote other auras. Regeneration, Mana Well and Warchief's Blessing are not logged either. The client
does show these auras to an addon out of combat with plain start, duration and amount: the SavedVariables'
`buff_info` holds Drink 1135 ("Restores 2,394 mana over 30 sec", aura text "Restores 83 mana per second"), Food 1127
(1,054 health over 27 s, 40 a second), Food 1129 (1,673 over 30 s, 58 a second) and Well Fed 1249521 (Fishing +18,
eaten at full health on 13 December). `buff_info` keeps each aura's first sighting only, and the 429 saved pulls with
start buffs (ids 1 to 132 and 751 to 1,050; 133 to 750 survive in no copy) show no Drink or Food at a pull's start, so
the addon's history can't say how often you drank. Bag counts in 265 snapshots give an upper bound: Moonberry Juice
went 6 to 4 between 16 and 18 December and one Morning Glory Dew came and went on 16 December, so at most two or three
drinks in those five days (purchases and sales look the same). Your current mana and health are secret to addons out
of combat too (probe of 9 December); `UnitPowerMax` and `GetManaRegen` are plain.

The 12 December drink in the log. The pull ended at 18:20:16; your readings were 81, 12 and 90 mana between 18:20:20
and 18:20:24.7 and 2,033 of 2,033 at the next event, 18:21:20.2. The drink began about 7 s after combat and filled the
bar within 55.5 s; nothing in between was logged.

Gaps in the logs. `pipeline/recovery_report.py` at 330391e on the desktop, without `TZ` (Windows Python with
`TZ=America/New_York` shifts the log's local times by five hours), 46 logs, 13.9 s: 1,270 dungeon gaps in 27 logs,
1,265 with your mana at both edges. A gap is the time between two combat windows of at least 3 s in one visit to an
instance, at most 1,800 s, with no hostile exchange inside; the outside-instance zone that shares a dungeon's name
(difficulty 0) is excluded, which is why Maraudon of 14 December has 70 gaps here against 83 in the dungeon history.
Gap length median 16.9 s (quartiles 9.6 and 33.9). Your mana at a pull's end median 45% (20 and 71), at the next
pull's start 72% (48 and 92); 165 starts under 30%, 75 full before their first cast.

Your mana in a gap splits into logged gains (median 24), cast costs (120: seals, Blessings, the next pull's first
cast before its first exchange), regeneration from the snapshot's `GetManaRegen` outside the five-second rule (273) and
the rest (-2), median net +191. Over the 1,190 gaps that don't end at full mana the rest is a median 0.1 mana a second
(deciles -9.2 and 9.4, minimum -24.1, maximum 100.2), so the model explains the typical gap; before cast costs were
counted the median was -9.8. 17 of the 1,190 rise more than 30 a second above the model; the five largest are Temple of
Atal'Hakkar on 19 December (15.9 s at 100.2 a second and 5.9 s at 85.9) and Krol'dok on 6 and 8 December (20.9 to 24.7
s at 65.5 to 69.5). A Moonberry Juice gives 79.8 a second, so the two fastest need something besides one drink.

Position readings put you standing still a median 27% of a gap (quartiles 15% and 42%, 1,270 gaps). This counts time
between two readings less than 0.5 apart in the log's position units, so moving between readings that agree counts as standing. The
drinking study's 16% came from a calculation on the same positions that the repository doesn't keep; the difference is
not explained.

The healer, taken as the party member who healed you most in that visit, has mana at both edges in 909 of 1,143 gaps.
Over the 631 where the later reading isn't full before its cast, the healer gained a median 23.2 mana a second, with
logged gains taken out and cast costs added back between the two readings only (deciles 0.7 and 50.8, minimum -380.1,
maximum 168.8); 232 exceed 30 a second and 91 of 909 exceed 50, the report's judgement line for an inferred drink. These are inferred drinks: a healer's regeneration rate and auras are unknown.

Correction, 24 December 2026: the counts above read a cast's mana as the mana left after paying for it. The log shows the
mana before payment: at the cast's own reading the median drop is 0.00 of its cost, and at the next reading 0.90 (two logs).
So an opening that was read from your own cast came out one cast too high, 136 of 1,328 openings. `recovery.py` now reads
it before payment. The counts were not repeated.

The addon records from `Recovery.lua` (mock client only; no Forever save has one yet): your and the party's Drink,
Food and Well Fed auras with start, length, amount, end and why it ended (finished, moved, stopped, combat, left the
world, cap, death); moving and standing time from the moving events; power update times while you drink; and the
mana ladder, the highest cost among your spells' ranks you could pay each time it changed, as a lower bound on mana.

## Drinking over whole runs at Forever's drink rates, 21 December 2026

Drink rates are the Wowhead Forever tooltips (facts `mana.drink_rates`): the best vendor drink gives 117.5 mana a
second from level 45 (Morning Glory Dew), and Moonberry Juice, the only drink in the newest nine addon snapshots,
79.8. The 5% of maximum a second assumed before is about 1.9 times Moonberry Juice at level 55 (2,975 mana). The
Forever combat log records no drink aura and no drink mana for anyone (46 logs), so drinking can't be read from it;
three failed Drink casts and a few gaps whose readings rise 40 to 60 mana a second while standing suggest occasional
drinking. Cannibalize gave 66,000 mana between pulls in 20 runs (120 casts, at least 120 s apart) and stays a logged
change in every chain.

Gaps between pulls within a run (1,274 replayable): median 19 s, quartiles 10 and 39 s; after bosses median 43 s.
The sparse position readings show standing still a median 16% of a gap, so the share of a gap spent drinking at no
cost in time was played at 0, 20%, 50% and 100%.

`mana_strategies.py --set drinking` at 55da77b on the desktop: 32 runs, 1,306 pulls, 10 trials a pull,
`TZ=America/New_York`, `PYTHONHASHSEED=0`, 713 s (vendor) and 709 s (carried). Against the installed advice without
drinking, summed over the runs, ± two standard errors. Survival in healer pools (26 runs with a modeled healer;
lower is better). Waiting is the time added beyond the gap, over all 32 runs.

| Drink to | Survival | Threat | Damage taken | Threat per second, 20% / 50% / 100% of gap | Waiting (s), 20% / 50% / 100% | Waiting with Moonberry Juice, 20% |
|---|---:|---:|---:|---:|---:|---:|
| 10% | -1.9 ± 0.8 | +0.8% | -5,133 ± 1,708 | +0.8 / +1.5 / +2.4% | 27 / 0 / 0 | 36 |
| 20% | -3.0 ± 0.9 | +1.7% | -5,066 ± 2,900 | +1.3 / +2.6 / +3.9% | 195 / 29 / 0 | 242 |
| 30% | -4.9 ± 0.9 | +2.9% | -5,010 ± 3,660 | +1.8 / +3.5 / +5.1% | 496 / 141 / 12 | 599 |
| 40% | -6.9 ± 1.0 | +4.1% | -8,160 ± 3,949 | +2.1 / +4.1 / +5.7% | 892 / 352 / 66 | 1,060 |
| 60% | -9.3 ± 1.0 | +6.3% | -13,980 ± 3,655 | +2.6 / +4.8 / +6.6% | 1,762 / 914 / 313 | 2,061 |
| 100% | -11.8 ± 1.1 | +8.9% | -19,201 ± 3,452 | +0.6 / +3.6 / +6.1% | 3,999 / 2,485 / 1,271 | 4,654 |

Survival, threat and damage taken are for 20% of the gap; drinking through all of it instead improves survival by
a further 2.3 to 3.9 pools at lines up to 40% and 1.2 at 60%, and the drink's speed changes only the time. Every line of 30% or more
removes every opening under 30% of maximum. Survival improves with every higher line. Threat per second of the run's
time is highest at the 60% line for every share of the gap from 20% up and falls at 100%; with none of the gap
spent drinking it stays within +0.3% up to 40%. The 60% line costs about 55 s a run with the vendor drink and 64 s
with Moonberry Juice if a fifth of each gap is spent drinking. Pull lengths stay as recorded, the healer's own
drinking is not modeled, and survival covers only the runs with a modeled healer.

## Pack threat units, 21 December 2026

On the desktop, `python pipeline/threat_join.py --summary-only` fitted 1.400 ± 0.147 threat per physical damage
over 148 intervals and 3.579 ± 0.238 per Holy damage. These target readings support points as the unit of the
fifth return from `UnitDetailedThreatSituation`. The pack recorder saves that same return. No pack records
were present among the 300 saved pulls. The comparison has synthetic coverage only. The fit checks scale
and does not replace the Righteous Fury measurements in the facts register.

## Mana strategies over whole runs, 21 December 2026

`pipeline/mana_strategies.py` at 2ba288a on the laptop: 32 runs, 1,306 pulls, 10 trials a pull, `TZ=America/New_York`,
`PYTHONHASHSEED=0`, 692 s. Each strategy plays every run with mana carried and anchored to the log's openings (the
advice after your reaction on the pulls where you did something), paired against the installed advice and summed over
the runs, ± two standard errors. Survival is in healer pools (lower is better) and shows nothing for the six runs
without a modeled healer. Pull lengths stay as recorded, so more damage doesn't shorten a pull, and drinking at 5% of
maximum mana a second is an assumption: the combat log records no drinking for anyone.

| Strategy | Survival | Lowest health | Damage taken | Threat | Threat per second | Drinking (s) | Openings under 30% | Runs safer | Runs more threat |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Your casts | +19.20 ± 2.28 | -0.74 ± 0.08 pts | +113,873 ± 5,695 | -9.5% | -9.6% | 0 | -412 | 6 | 1 |
| Your casts, drinking to 40% | +18.93 ± 2.31 | -0.73 ± 0.08 pts | +113,310 ± 5,719 | -9.3% | -10.3% | +480 | -563 | 6 | 1 |
| Advice, drinking to 20% | -3.94 ± 1.26 | +0.07 ± 0.05 pts | -6,720 ± 3,126 | +2.4% | +0.5% | +880 | -6 | 21 | 32 |
| Advice, drinking to 40% | -9.95 ± 1.40 | +0.10 ± 0.05 pts | -17,476 ± 3,622 | +6.7% | +0.8% | +2,845 | -563 | 25 | 32 |
| Advice, drinking to 60% | -14.14 ± 1.48 | +0.16 ± 0.05 pts | -27,889 ± 3,273 | +10.8% | +0.5% | +4,978 | -563 | 26 | 32 |
| No mana reserves | +1.33 ± 1.09 | -0.03 ± 0.03 pts | +2,642 ± 2,203 | -0.3% | -0.3% | 0 | +7 | 6 | 4 |
| Keep 20% for Holy Shield | -1.75 ± 1.63 | +0.04 ± 0.05 pts | -20,963 ± 3,706 | -1.4% | -1.3% | 0 | -272 | 14 | 10 |
| Keep 40% for Holy Shield | +0.61 ± 1.55 | -0.01 ± 0.06 pts | -15,940 ± 3,937 | -3.7% | -3.7% | 0 | -521 | 12 | 5 |
| Wisdom under 20% | +9.26 ± 1.77 | -0.21 ± 0.05 pts | +30,902 ± 4,104 | -4.9% | -5.0% | 0 | -12 | 2 | 1 |
| Wisdom under 30%, hold to 50% | +14.97 ± 2.04 | -0.57 ± 0.06 pts | +89,618 ± 3,822 | -0.1% | -0.0% | 0 | -216 | 1 | 16 |
| Wisdom under 50%, hold to 70% | +19.44 ± 2.14 | -0.77 ± 0.07 pts | +114,045 ± 3,835 | -1.2% | -1.1% | 0 | -373 | 1 | 11 |

No strategy without drinking beats the installed advice on survival beyond its error. Seal and Judgement of Wisdom cost
survival at every threshold, as the single-export plans of 15 December did. Removing the reserves changes nothing
beyond the error. Keeping 20% for Holy Shield takes less damage but its survival change is inside the error and it
loses 1.4% threat, so it ties with the installed rule. Drinking gains survival and threat in proportion to the time it
adds (about 28 s a run at 20%, 89 s at 40%, 156 s at 60%), and threat per second of the run's time stays level.

## Mana inside a pull against the log, 21 December 2026

`pipeline/mana_error.py` replays each pull of the 32 recorded runs with your casts and only what the mana pays for,
from its recorded opening to the last mana reading the log confirms (the reading `forecast_accuracy.ending_mana`
accepts), and splits the difference in mana there into costs, Shield Specialization, Wisdom, other modeled returns
(talents and items), gains copied from the log, regeneration and what the bar's limits took. Laptop, 10 trials,
`TZ=America/New_York`, `PYTHONHASHSEED=0`, 239 s. Mana is the replay less the log, mean per pull (mean absolute).

The first version showed costs +127 a pull against regeneration -106, cancelling. The log lists a spell's native cost
before Benediction and Holy Conduit, so the model's discounted costs looked low against it. Measured from the drops
of mana at each cast that no other change shares (`mana_order.untied_costs`; the exact median per spell and native
cost with at least two drops, else the spell's ratio, else the run's), the costs part is +11 and regeneration +9,
and no spell's cost is off by 3% or more where it has three drops or more. Three faults were found and fixed:

- Sanctified Judgement was counted twice. Its returns were copied from the log as recorded gains while the replay
  also rolled them (+45 a pull in Sunken Temple). They are now left out of the copied gains when the replay rolls
  them (`replay_mana._modeled_gains`).
- The talent's rank came from the newest talent record before the pull, which can be taken after you changed
  talents: in Sunken Temple the log's returns show rank 2 from pull 15 while the record says so only from pull 41.
  The rank is now the higher of the record and the rank the run's logged returns imply (a return of 20% of a known
  seal's cost per rank, `replay_mana.sanctified_rank`), and Swift Judgement also rolls the return (101 returns at
  rank 2 against 120 Judgements and 26 Swift Judgements, 69%, against the talent's 66%). Rolled returns in the run
  are now 6,333 mana against 6,357 logged; the run's row went from -73 (122) to -24 (109).
- A seal the model gives no effect, such as Seal of Righteousness, didn't count as a seal, so every Judgement after
  it was skipped for having none (139 in Wailing Caverns of 7 November). It now counts for the Judgement and for a
  pull that opens under it; that run's row went from +65 to +1 (7), and "no active seal" left the replay's issues.

| Runs | Pulls (of replayable) | Ending difference | Costs | Shield Specialization | Wisdom | Other modeled | Copied from the log | Regeneration | Limits |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| All 32 | 1,302 (1,306) | -3 (65) | +9 (11) | -12 (57) | -3 (7) | -18 (19) | +12 (13) | +8 (27) | 0 |
| 1 attacker | 182 | -9 (26) | +0 (1) | -8 (16) | -1 (1) | +0 (2) | -0 (0) | -0 (15) | 0 |
| 2-4 attackers | 448 | -6 (53) | +3 (4) | -8 (43) | -1 (6) | -3 (3) | +2 (2) | +2 (18) | 0 |
| 5+ attackers | 424 | -7 (87) | +22 (22) | -22 (81) | -4 (10) | -38 (40) | +24 (26) | +11 (40) | 0 |
| Single boss | 248 | +15 (80) | +6 (13) | -4 (70) | -3 (10) | -24 (25) | +17 (19) | +22 (33) | 0 |

The ending mana is unbiased within a pull. The largest absolute part is Shield Specialization (57 a pull), whose
returns depend on which swings are blocked; the replay blocks about 8% more swings than the log but returns 3% less
mana, 22 a pull short on 5+ attackers, likely its 3 s internal cooldown against the timing of the blocks (not
checked). "Other modeled" and "copied from the log" cancel: Lay on Hands drains all your mana, which the ledger
records as a logged change while the model's own spend of it counts as a return. Regeneration is +22 a pull on
single bosses and unexplained.

Over whole runs (`whole_run_mana.py`, same commit, 448 s) 11 of 32 rows changed against PR 460, all within or near
their error: Sunken Temple's advice over your casts went from +8.6% to +7.9% threat and -0.49 to -0.42 healer pools.
Wailing Caverns of 7 November, now with its Judgements, carries -112 mana (112) from the log's openings on the
replay's own mana, against -33 (64) before. Before the fix the replay cast 92 of its 151 Judgements and spent 32.7
mana a pull on them against the log's 53.7, about 1,239 less over the run, which hid that drift; it now spends the
log's 53.7 and each pull ends +1 (7) from the log, so the drift comes from between the pulls (the gap model or the
carried chain), not measured yet. The anchored comparisons don't use that carry.

## Your casts against the advice in Sunken Temple, 20 December 2026

Run on the PC from the 18 December Sunken Temple log (65 pulls, levels 53 and 54, grouped with a healer) with
`pipeline/play_disagreements.py` at PR 456's head, 20 trials a replay, `TZ=America/New_York`, `PYTHONHASHSEED=0`
(`after_run.py --disagreements 2026-12-18T19:39:52 "The Temple of Atal'Hakkar"`, 26 s). The after-run report's tip
"cast Holy Shield 0.7 more per pull on single enemies: threat +48%" is the band's mean advice threat over the mean
threat of your casts' replay. The table splits it.

| Single enemies (11 pulls) | Threat, advice against your casts' replay |
|---|---:|
| All 11 pulls, advice pressed at once (the after-run figure) | +48% |
| Without the 3 pulls you never acted in (5 s windows with no cast, swing or hit by you) | +43% |
| Advice delayed by your median reaction (0.12 s) | +36% |
| Advice not before your first action | +36% |

Pulls 73 and 74 (Morphaz) and 77 (Shade of Eranikus) are the three without action: the advice casts about 730 threat
and spends about 480 mana each at a target that never reached you. On the 8 real single-enemy pulls your casts'
replay reads threat 11% under the log (median; 0.73 to 1.49 a pull), 4 of the 8 opened under 30% mana (you used
Seal of Wisdom there), and the per-pull replay charges no mana to later pulls. The advice also casts more of
everything: Holy Strike +4.9, Judgement +5 and Seal of Fury +4 over the band. None of the single-enemy targets has a
death event in the log, so their lifetimes are taken from the last event that names them.

| Pull size | Pulls (no action) | At once | After reaction | From first action | Taken, after reaction | Mana left a pull |
|---|---|---:|---:|---:|---:|---:|
| 2-4 attackers | 13 (0) | +5% | +2% | +2% | -12% | +85 |
| 1 attacker | 11 (3) | +48% | +36% | +36% | -15% | -10 |
| 5+ attackers | 34 (0) | +17% | +15% | +15% | -7% | -681 |
| Single boss | 7 (0) | +8% | +6% | +5% | -7% | +331 |

Your casts' replay against the log on the same casts (replay / log): Holy Shield 0.99, Consecration 1.03, Holy
Strike 1.00, Seal of Fury 1.00, blocks 1.03, Retribution Aura 1.18, Hammer of Wrath 1.16.

The tips "Consecration less, Holy Shield more" on 2-4 attacker and boss pulls don't hold up decision by decision:
Consecration in place of Holy Shield is equivalent within tolerance and trial noise in 5+ (30 moments), 2-4 (5) and
boss pulls (3); dropping Consecration with nothing in its place loses 15% (2-4) and 11% (boss) threat and keeps
1,952 and 2,606 mana, which would have lifted later pulls you opened under 30% (5 of them for the 2-4 pattern). The
largest disagreements are all on 5+ attacker pulls (effects summed over the pattern's pulls, same dice):

| Pattern | Moments (pulls) | Threat | Taken | Mana left | Verdict |
|---|---|---:|---:|---:|---|
| Seal of Fury where you cast nothing | 56 (14) | +5% (noise ±1,644) | -4% | -11,447 | simulator error: 1.7 of your later casts a pull left without mana |
| Holy Shield where you cast nothing | 52 (30) | +2% (±2,930) | -1% | -2,533 | missing information: opens 9 later pulls under 30% |
| Seal of Fury where you cast Holy Strike | 28 (16) | +4% (±2,040) | -4% | -8,063 | simulator error: 1.3 later casts a pull left without mana |

Over the 65 patterns: 28 equivalent, 17 simulator error, 13 missing information, 4 cannot conclude, 3 likely
improvement (Holy Shield in place of Holy Strike on 2-4 attacker and boss pulls, Holy Strike in an unused moment on
boss pulls; each 3 to 7 moments, +3 to +4% threat). That replay cast recorded casts whether or not the mana was there,
so a change that spends mana early overstated its gain.

### The same run with only the casts the mana pays for, 21 December 2026

Run on the laptop from the same log and inputs, PR 458 (d8e036c) against master (eda31e5), 20 trials a replay,
`TZ=America/New_York`, `PYTHONHASHSEED=0`, 82 s against 49 s. A cast short of mana now waits for it, looked at every
0.25 s, until your next press on the same cooldown would have to move, and is skipped after that
(`pull_sim.afford_casts`). In the replay of your own casts 0.95 of 859 casts are skipped and 0.75 delayed on average,
where the game let you cast them. Damage ratios against the log moved by 0.007 at most.

| Pattern (5+ attackers) | Moments (pulls) | Threat | Taken | Lowest health | Your casts skipped | Verdict |
|---|---|---:|---:|---:|---:|---|
| Seal of Fury where you cast nothing | 56 (14) | +5.1% → +2.0% | -4.4% → -3.7% | +0.85 → +0.68 pts | 14.9 | simulator error → missing information: 16 later pulls under 30% mana, 9 with none |
| Seal of Fury where you cast Holy Strike | 28 (16) | +3.7% → +0.9% | -3.9% → -3.1% | +0.76 → +0.57 pts | 7.9 | simulator error → missing information: 13 later pulls under 30%, 7 with none |
| Seal of Fury where you cast Consecration | 15 (11) | +2.3% → +0.6% | -2.8% | +0.68 → +0.69 pts | 3.0 | simulator error → missing information: 8 later pulls under 30%, 2 with none |
| Holy Shield where you cast nothing | 52 (30) | +2.4% → +2.7% | -1.3% | +0.28 pts | 0.5 | missing information (12 later pulls under 30%) |

Over 64 patterns (65 before; a one-pull pattern no longer occurs): simulator error 17 → 10, missing information
13 → 19, equivalent 28 → 29, cannot conclude 4 → 3, likely improvement 3 (unchanged). The Seal of Fury patterns keep
most of their survival gain and lose most of their threat gain once the mana limits them, and what decides them now is
the mana they take from later pulls, which a replay of one pull doesn't price. A pattern's skipped and delayed counts
are its replay's less your casts' replay, so a change that spares a wait shows a negative count.

### The same run with the mana carried through the whole run, 21 December 2026

Run on the laptop from the same log and inputs, PR (c4b5a49, repeated at dbf0a8e with every figure below unchanged)
against master (d47e1ce), 20 trials a replay, `TZ=America/New_York`, `PYTHONHASHSEED=0`, 201 to 221 s against 82 s
(`pipeline/run_mana.py`). Each pattern is replayed over
all 65 pulls in order, each pull opening at its recorded mana plus the mana difference the change carries through the
regeneration and your logged mana changes between pulls. The replay of a Judgement whose seal the mana delayed or
skipped now waits for a seal: 1.10 of your 859 casts are skipped and 0.85 delayed (0.95 and 0.75 before).

The carry is anchored to the log's openings because the replay's own mana drifts. Carried absolutely, your casts open
the 64 later pulls +124 mana from the log's readings on average, 266 absolute (maximum mana 2,973); the gap model alone,
from the log's ending mana of the pull before, misses by -1.5 and 34. On the 32 recorded runs (10 trials) the absolute
carry misses by 30 to 505 mana absolute and the gap model by 5 to 229, so the drift comes from the mana inside the pulls,
which the anchored difference cancels where both chains share it.

| Pattern (5+ attackers) | Moments (pulls) | Threat, its pulls | Threat, whole run (pulls changed) | Taken, whole run | Your later casts unpaid | Verdict |
|---|---|---:|---:|---:|---:|---|
| Seal of Fury where you cast nothing | 56 (14) | +2.0% | -5.6% (45) | -0.8% | 44.0 | better as you played (was missing information) |
| Seal of Fury where you cast Holy Strike | 28 (16) | +0.9% | -4.8% (42) | -1.2% | 32.0 | better as you played (was missing information) |
| Seal of Fury where you cast Consecration | 15 (11) | +0.6% | -2.4% (45) | -0.9% | 19.0 | better as you played (was missing information) |

Over 65 patterns: equivalent 31 to 57, missing information 19 to 0, simulator error 9 to 3, better as you played 4
(the three above and Seal of Fury in an unused moment on 2 boss pulls), cannot conclude 3 to 1, likely improvement 3
to 0. A pattern changes only its own moments and replays the rest of your casts as recorded, so a later cast short of
mana is skipped rather than replaced by a cheaper one: "better as you played" says adding those seals and changing
nothing else would have cost threat, not that the seal is the wrong spell.

The advice as a whole over the run (after your reaction, anchored, 20 trials; ± two standard errors):

| Measure | Your casts | No drinking | Drinking up to 40% at 5% a second |
|---|---:|---:|---:|
| Threat | 1,527,685 | +136,456 ± 10,192 (+8.9%) | +230,743 ± 9,269 (+15.1%) |
| Damage taken | 139,215 | -10,109 ± 571 (-7.3%) | -10,737 ± 604 (-7.7%) |
| Survival cost (healer pools, lower is better) | 16.23 | -0.62 ± 0.23 | -0.96 ± 0.21 |
| Lowest health, mean per pull | 83.5% | +1.1 pts ± 0.2 | +1.1 pts ± 0.1 |
| Drinking (s), run time 1,829 s | 0 | 0 | +120 ± 5 |
| Pulls opened under 30% mana | 7.0 | +27.8 | 0 |
| Pulls opened empty | 0.0 | +4.7 | 0 |

The advice wins over the whole run on every measure even though it opens far more pulls short of mana, because its
priority picks what the mana pays for in each pull. With drinking its threat per second of run time is 897, against 835
for your casts without drinking (+7.4%) and 830 with it. On the 32 recorded runs without drinking, the advice's threat is higher in 31 (+1.6% to +29.5%, Wailing
Caverns of 7 November +82.8% at level 20, and Wailing Caverns of 10 November -1.7%), damage taken lower or level in
every run but three (each within +1.3%), and survival cost lower or level within its error in every run but Ruins of
Lordaeron (+0.55 ± 0.15) and Wailing Caverns of 10 November (+0.16 ± 0.10). Pull lengths stay as recorded, so damage
dealt does not shorten a pull, and the drinking rate is an assumption: the combat log records no drinking for anyone.

## Item tooltips without their spell text, 20 December 2026

Read on the PC from the save copy, `snapshot-archive.json.xz` (snapshots 50 to 310: 81 whole, 180 slimmed) and
`text-archive.json.xz` (item texts from snapshot 1), with the repository's readers. On some snapshots every set bonus
line of the worn set reads a bare "Set:" (colour and position kept, header and piece names present), and Equip, Use
and Chance on hit lines that quote a spell are missing; lines built from the item's stats are present. Spellbook
tooltips were not affected (122 spells compared on three blank and complete pairs).

| Sample | Snapshots | With bare set lines | Note |
|---|---:|---:|---|
| Whole snapshots 230 to 310 | 81 | 10 | all 10 logins: 10 of 26 logins, 0 of 55 talent, equipment, level or spell snapshots |
| All archived snapshots | 261 | 16 | 34 logins certainly complete; blank: 124, 128, 177, 202, 207, 217, 256, 267, 269, 276, 281, 283, 291, 293, 295, 310 |
| Slimmed logins 50 to 214 | 46 | unknown | the archived text covering them can't be told apart |
| Worn items with a short effect line | | 17 | the 16 above and login 144 (Signet of Expertise) |
| Table builds since 16 December | 9 | 3 | snapshots 276, 293 and 310 |

The blank text first appears at snapshot 10 and spans addon 0.5.60 to 0.5.150 (12 to 19 December). Twelve items have
a shortened archived text, seven of them worn (Girdle of Extracted Answers, Jewel of the Guard Captain, Mark of the
Chosen, Chained Essence of Eranikus, Satchel of Potions, Signet of Expertise, Cloak of Hermitic Bliss). Krol'dok
Battlegear is the only set worn in the recorded snapshots. Snapshot 281 was blank and 282, taken 12 s later, complete,
which fits a client cache that fills within seconds of the first login; the save does not record game restarts, so
this is an estimate. On snapshot 310 the item reader gave 0 active Krol'dok bonuses and no effect on the three items
above; on 309, 33 minutes earlier, 4 active bonuses and 1 effect on each.

## Holy Wrath before and after the pull, 19 December 2026

Run `python -m research.holy_wrath_casts --guid <your GUID> <log>` on the log of the Sunken Temple run of 19 December
(level 52 to 53, 9 completed casts, one more interrupted by movement). A cast counts as before the pull when nothing
damaged you or took damage from you in the 6 s before it began.

| Cast | Before the pull | Hits on you | Length | Predicted | Enemies hit | Damage | Crits |
|---|---|---:|---:|---:|---:|---:|---:|
| 1 | no | 5 | 3.33 s | 3.30 s | 2 | 868 | 0 |
| 2 | no | 6 | 3.51 s | 3.50 s | 4 | 2005 | 1 |
| 3 | yes | 0 | 1.75 s | 1.75 s | 3 | 1269 | 0 |
| 4 | no | 7 | 4.88 s | 4.89 s | 1 | 430 | 0 |
| 5 | yes | 0 | 1.75 s | 1.75 s | 5 | 2252 | 0 |
| 6 | yes | 0 | 1.75 s | 1.75 s | 4 | 1779 | 0 |
| 7 | no | 5 | 3.26 s | 3.27 s | 2 | 1030 | 1 |
| 8 | no | 7 | 3.68 s | 3.22 s | 4 | 1903 | 1 |
| 9 | no | 10 | 4.36 s | 3.89 s | 5 | 2104 | 0 |

The unpushed cast took 1.75 s, the 2 s base cast with the haste of that session. The pushback rule
(`pull_rules.PUSHBACK`) predicts the 6 pushed casts with a mean absolute error of 0.16 s; it is short by 0.46 s on
casts 8 and 9. Cast after the enemies reached you, Holy Wrath took 3.84 s on average (2.1 s of pushback), landed 40
damaging hits on you during the casts and hit 3.0 enemies for 1,390 damage. Cast before the pull it took 1.75 s, no
hit landed during it, and it hit 4.0 enemies for 1,767 damage. None of the 30 hits missed and 3 crit at 1.5 times.
Three samples before the pull are too few to measure the difference in enemies hit; the simulator's check
(`live_encounters.holy_wrath_check`, its "before the pull" row) plays it on the recorded pulls instead.

## Long cooldowns over whole runs, 19 December 2026

`pipeline/cooldown_runs.py` read the 26 combat logs of 1 to 19 December 2026 on the PC: 16 dungeon visits (a new
instance ID starts a new visit), 369 pulls, 76 of them with a boss, 1,224,089 damage taken by Chris. For each 2 s
step of every pull it works out what one use would have done in the recorded fight, and what the use looked worth
from what Chris could see at that second. The policies spend a use whenever it is ready and their rule says so; the
estimate policy's two thresholds (trash, boss) are fitted on the other 15 visits each time (leave one visit out).
Hindsight is the best plan for each visit knowing every pull to come. Survival is damage Chris would not have taken,
estimated from how much sooner each enemy dies; threat equals damage for a Nature effect. Changes against the boss
habit carry two standard errors over visits.

Cloud reach, against the 3 logged uses of Chained Essence of Eranikus by a group member in the Sunken Temple run
(19 ticks): enemies whose centre was within 6 yd of the cast spot at a tick's second predict 20 ticks, 19 of them
logged, with no hit enemy missed. 5 yd predicts 13 and 7 yd 22. The script uses 6 yd. The in-the-moment estimate of
a use's damage (enemies within reach now, each living its health over its recent fall in health a second) has mean
2,470 against 2,233 realized over 6,331 steps, correlation 0.62.

Chained Essence of Eranikus (140 Nature every 2 s for 20 s, 10 min cooldown, 6 yd):

| Policy | Uses | On bosses | On trash | Damage and threat | vs boss | Survival | vs boss | Survival, share of hindsight |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| boss (the habit) | 31 | 31 | 0 | 69,580 | - | 7,693 | - | 17% |
| cooldown | 49 | 9 | 40 | 97,020 | +27,440 ± 39,829 | 8,768 | +1,074 ± 10,562 | 20% |
| estimate | 44 | 14 | 30 | 195,300 | +125,720 ± 91,418 | 17,427 | +9,733 ± 13,363 | 39% |
| hindsight | 42 | 9 | 33 | 261,800 | +192,220 ± 122,432 | 44,787 | +37,094 ± 20,815 | 100% |

The fitted thresholds were the same on 14 of 16 folds: on trash, use it when the estimate reaches 5,600 (four
enemies in reach that look to live the full 20 s); on a boss pull, from 560 (the boss in reach for 4 ticks). That
policy made 0.10 uses per trash pull and 0.18 per boss pull at 4,439 damage a use, against the 4 targets the gear
model assumes (5,600). It dealt 2.8 times the habit's damage, outside two standard errors. Its survival gain,
9,733, is 0.8% of the damage taken and inside the error. The same shapes on other cooldowns and kinds:

| Shape | Habit survival | Estimate survival, vs habit | Estimate damage, vs habit | Hindsight survival |
|---|---:|---:|---:|---:|
| cloud, 5 min cooldown | 12,620 | +18,671 ± 18,415 | +203,700 ± 154,186 | 68,792 |
| cloud, 30 min cooldown | 6,669 | -3,168 ± 7,075 | +8,540 ± 29,075 | 31,013 |
| single target 140 every 2 s, 10 min | 2,361 | +1,994 ± 2,271 | +6,160 ± 9,113 | 18,377 |
| 20% less damage taken for 20 s, 10 min | 8,055 | +8,243 ± 7,782 | - | 31,717 |

The estimate policy's uses per pull by band (pulls: 76 boss, 51 of one attacker, 94 of 2-4, 148 of 5+), which
`model/item_effects.USE_POLICY` holds:

| Shape | Boss | 1 | 2-4 | 5+ |
|---|---:|---:|---:|---:|
| area, 5 min | 0.329 | 0 | 0.011 | 0.297 |
| area, 10 min | 0.184 | 0 | 0.011 | 0.196 |
| area, 30 min | 0.158 | 0 | 0 | 0.014 |
| target, 5 min | 0.224 | 0.118 | 0.202 | 0.284 |
| target, 10 min | 0.132 | 0.039 | 0.128 | 0.169 |
| target, 30 min | 0.079 | 0 | 0.064 | 0.068 |
| defensive, 5 min | 0.105 | 0 | 0.117 | 0.230 |
| defensive, 10 min | 0.026 | 0 | 0.053 | 0.155 |
| defensive, 30 min | 0.013 | 0 | 0.011 | 0.074 |

What this says: for an area use on a 5 or 10 minute cooldown, saving it for bosses loses most of its damage and
threat, because bosses are single targets and the big trash packs stand on Chris; the gain in survival is too
small to measure on 16 visits. On a 30 minute cooldown the habit and the estimate policy tie. A defensive use is
worth more on the heavy trash pulls than on bosses (inside the error on its own). Every in-the-moment policy stays
well below hindsight: the large packs that come later cannot be seen. Against the estimate policy, hindsight dealt
1.34 times the damage (261,800 against 195,300) and 2.57 times the survival estimate (44,787 against 17,427) for the
cloud at 10 min; the two ratios measure different things and are reported apart. The survival estimate leaves out
the group reaching the next enemy sooner, and Troll creatures (twice the cloud's damage) are counted at the base.

The optimizer score above (damage Chris would not have taken, plus 0.001 times damage dealt) leaves out parts of
the owner's survival cost (`pipeline/survival_cost.survival_costs`). Rerun on 29 logs to 19 December (the same 16
visits; 3 newer logs had no dungeon visit of 8 pulls or more), `cooldown_runs.agreement` values every step also on
the full cost in shares of the healer's mana pool: TAKEN_RATE (0.327) times the damage Chris and, from each enemy
dying sooner at its recent rate on other players, the rest of the group would not have taken, over his maximum
health, plus LOWEST_RATE (1.198) times how much his lowest health share in the pull rises when those hits don't land
(the healer assumed to heal as recorded; deaths left out), with damage weighted as before. Over the steps with value
the two scores rank uses alike (Spearman 0.92 for the cloud, 0.83 single target, 0.90 defensive). The plans, valued
on the full cost (pools over the 16 visits; change against the habit with two standard errors over visits):

| Shape | Habit | Estimate, optimizer score | Estimate fitted on full cost | Hindsight, optimizer score | Hindsight, full cost |
|---|---:|---:|---:|---:|---:|
| cloud, 10 min | 1.87 | +1.04 ± 3.07 | +0.47 ± 2.80 | +6.20 ± 3.38 | +7.06 ± 3.66 |
| cloud, 5 min | 3.43 | +2.14 ± 3.60 | +0.83 ± 4.58 | +9.65 ± 5.01 | +10.17 ± 5.26 |
| cloud, 30 min | 1.73 | -1.17 ± 2.31 | -1.24 ± 2.29 | +4.22 ± 2.69 | +4.75 ± 2.73 |
| target, 10 min | 0.70 | +0.13 ± 0.48 | +0.05 ± 0.44 | +2.44 ± 1.18 | +3.47 ± 1.53 |
| defensive, 10 min | 2.05 | +0.47 ± 1.13 | +1.57 ± 1.46 | +4.74 ± 2.91 | +5.45 ± 3.34 |
| defensive, 5 min | 3.69 | +0.77 ± 2.39 | +1.53 ± 2.49 | +6.61 ± 4.71 | +8.23 ± 5.58 |

On the full cost the optimizer's hindsight plan reaches 75% to 96% of the full cost's own hindsight, and for damage
uses the estimate thresholds fitted on either score give nearly the same uses per pull (area 10 min, boss/5+: 0.184
and 0.196 against 0.197 and 0.162; target 10 min: 0.132 to 0.169 against 0.117 to 0.169). Defensive uses differ: fitted on
the full cost the 10 min defensive use goes on 0.184 of boss pulls instead of 0.026, because the lowest-health part
weighs a boss's heavy hits more, and the 5 min rows fall on single attackers too (0.176). No in-the-moment policy
fitted on the optimizer score beats the habit on the full cost outside two standard errors for any shape; fitted on
the full cost, only the 10 min defensive use does, narrowly (+1.57 ± 1.46), and hindsight does everywhere. So the uses per
pull in `USE_POLICY` stand as preliminary: the damage and threat gain of spending area uses on large packs is
measured, the survival gain over the habit is not, and the defensive rows depend on which survival score is used.
Command (on the PC, logs stay there):

```powershell
.\.venv\Scripts\python.exe pipeline\cooldown_runs.py "C:\Program Files (x86)\World of Warcraft\_forever_\Logs\WoWCombatLog-*.txt" --out inputs\local-comparisons\cooldown-runs\report.md
```

## Sunken Temple first-visit forecast against the run, 19 December 2026

The run is the combat log of 18 December 19:39 local time (the temple from 00:34 to 01:28 on 19 December, 65 pulls at
levels 53 and 54, 42 replayable). The forecast is `pipeline/run_predictions.analyse` at 20 runs per shape, which cuts
the dungeon history, enemy kinds, boss spells and catalog measurements at the run's session. The game names the
instance "The Temple of Atal'Hakkar" and the catalog "Sunken Temple", so the zone was renamed in copies of the log and
history for this check; without that the report has no forecast column. TZ=America/New_York, PYTHONHASHSEED=0.
Errors are against the run's own pulls played by the same simulator and advice (Run); lowest health in points.

| Pull size (own pulls) | Measure | Log | Run | Forecast at 145ae2e (prep sheet) | Forecast at e08a49d |
|---|---|---:|---:|---:|---:|
| 2-4 (13) | Damage taken/s | 43.7 | 41.5 | 79.1 (+91%) | 89.5 (+116%) |
| 2-4 (13) | Lowest health | 92% | 92% | 81% (-11) | 80% (-12) |
| 2-4 (13) | Threat/s | 796 | 864 | 882 (+2%) | 883 (+2%) |
| 5+ (22) | Damage taken/s | 79.9 | 71.1 | 116 (+63%) | 129 (+81%) |
| 5+ (22) | Lowest health | 82% | 82% | 69% (-14) | 67% (-16) |
| 5+ (22) | Threat/s | 910 | 1,154 | 1,093 (-5%) | 1,093 (-5%) |
| 1 (5) | Damage taken/s | 37.3 | 21.0 | 33.0 (+57%) | 33.0 (+57%) |
| Single boss (2) | Damage taken/s | 96.8 | 87.5 | - | 116 (+33%) |

Two seed sets of the run's pulls differ by 2.2%. The planner missed by the same amount (+112% on 2-4, +107% on 5+).
The rosters carry the error before simulation: recorded damage per second in the projected 2-4 pulls is 93.6 against
the run's 43.7. Projected 2-4 pulls hold 1.9 elite melee, 1.0 elite caster and 0.2 ordinary enemies per pull, the
run's 0.5, 1.4 and 1.2; the overall ordinary share is close (0.37 projected, 0.41 logged without summoned enemies).
Mana users (config/dungeon_mana.txt) swing every 3 to 4 s in the projection and every 5 to 100 s in the log, where
they cast instead; each did 38 damage per second projected against 14 logged in 2-4 pulls. Summoned and event enemies
with no classic placements (Slime Maggot, Oozeling, Hakkari Minion, Atal'ai Deathwalker's Spirit and others) were 94
of the run's 371 non-boss enemies. Projected melee per swing was within 15% of the log for 12 of 16 trash kinds;
Nightmare Scalebane and Jammal'an read 737 against 407 and 467 (odd generated swing time), Atal'alarion 437 against
1,132 and the Shade of Eranikus 449 against 837. The game used only classic creature IDs; the catalog's duplicates
224242 to 224260 were drawn 140 times. Pre-run inputs: the PC's inputs/cloud-stage/st52.

## Dragon's Call's whelp against EV-0021, 19 December 2026

Run `python -m research.whelp_check`. It plays 2,000 summons that each last their full 15 s against a level 57 enemy
with 3,000 armor that cannot die. The log column is wowsims/forever's EV-0021 (a level 57 warrior's log of
12 November 2026, its 16 clean full summons). The last column plays the same summons with every spell slot cast,
which is wowsims' timing (first spit uniform 0 to 1.8 s, waits uniform 0.2 to 3.5 s).

| A full summon | EV-0021 log | This simulator | Every slot cast (wowsims' timing) |
|---|---:|---:|---:|
| Acid Spits | 2.31 | 2.31 | 2.84 |
| Swings | 2.94 | 3.16 | 2.05 |
| Damage | 665 | 713 | 796 |

Their pull request 958 reported the whelp's damage about 20% over the log after a level adjustment. The level was
fixed later (pull request 1250: the whelp is level 57 at every owner level, and its swings glance by target level),
but the spell timing was not run again. That timing alone gives 2.84 spits a full summon against the log's 2.31,
and spits are about 87% of the damage, so it still reads about 20% high (796 against 665). The logged waits and
first-spit times match the timing, so the missing half spit a summon is idle time the log does not explain. This
simulator casts 0.81 of the slots and lets the whelp swing in the rest (model/guardians.py), a fit to 16 summons.
Its damage is 7% over the log here; the log's enemy armor is not recorded, so the armor of 3,000 is a guess.

## Aura cast timing and damage over a pull, 18 December 2026

Run `python -m research.aura_timing --level 52` with the PC's dungeon history, native logs and save.

In 43 logs, 114 aura casts had a subsequent successful cast of a spell on the global cooldown in the same
file. The gap includes player delay. For a haste estimate I matched the nearest of 300 saved pull starts within
30 seconds, a judgment about buff duration. I used the 30 ms tolerance from `recorded_encounters.weapon_timing`.

| Warchief's Blessing at pull start | Matches | Shortest gap | Expected | Within 30 ms |
|---|---:|---:|---:|---:|
| Absent | 17 | 1.484 s | 1.500 s | 8 |
| Present | 40 | 1.284 s | 1.304 s | 12 |

With a 10-second window, 1 of 6 and 5 of 19 respectively were within tolerance. Neither group had a gap more
than 30 ms short. This supports the current 1.5 seconds divided by haste. Buff state at cast time is uncertain.

For each pull with Retribution Aura hits, I summed the logged damage less overkill, weighted by
`rotation_cumulative.weigh` at level 52. The columns give the share of damage still to come at each point.

| Attackers | Pulls | Hits | After 25% | After 50% | After 75% |
|---|---:|---:|---:|---:|---:|
| 1 | 134 | 536 | 71.41% | 53.42% | 29.32% |
| 2–4 | 376 | 8,766 | 71.34% | 43.03% | 17.33% |
| 5+ | 359 | 23,916 | 73.84% | 44.98% | 16.50% |
| Boss | 129 | 4,184 | 73.84% | 42.89% | 21.59% |
| All | 998 | 37,402 | 73.35% | 44.44% | 17.26% |

The even spread in `live_encounters.swap_seconds` predicts 25% left in the last quarter. It overestimates
late Retribution damage in packs. These observations include aura changes and time out of range. They cannot
measure Devotion's survival benefit or isolate the cost of a delayed swap. The threshold remains an estimate.

## Archive index

### 17 December 2026

- <a name="classic-melee-damage-17-december-2026"></a>[Classic melee damage, 17 December 2026](archive/validation/2026-12-17.md#classic-melee-damage-17-december-2026)
- <a name="mana-bars-from-the-classic-unit-class-17-december-2026"></a>[Mana bars from the classic unit class, 17 December 2026](archive/validation/2026-12-17.md#mana-bars-from-the-classic-unit-class-17-december-2026)
- <a name="spawn-counts-in-projected-dungeons-17-december-2026"></a>[Spawn counts in projected dungeons, 17 December 2026](archive/validation/2026-12-17.md#spawn-counts-in-projected-dungeons-17-december-2026)
- <a name="the-healer-under-attack-17-december-2026"></a>[The healer under attack, 17 December 2026](archive/validation/2026-12-17.md#the-healer-under-attack-17-december-2026)
- <a name="healer-replays-by-pull-size-and-attacks-on-the-healer-17-december-2026"></a>[Healer replays by pull size and attacks on the healer, 17 December 2026](archive/validation/2026-12-17.md#healer-replays-by-pull-size-and-attacks-on-the-healer-17-december-2026)
- <a name="mob-identity-reads-in-ragefire-chasm-17-december-2026"></a>[Mob identity reads in Ragefire Chasm, 17 December 2026](archive/validation/2026-12-17.md#mob-identity-reads-in-ragefire-chasm-17-december-2026)
- <a name="inferring-a-full-opening-from-the-first-swing-17-december-2026"></a>[Inferring a full opening from the first swing, 17 December 2026](archive/validation/2026-12-17.md#inferring-a-full-opening-from-the-first-swing-17-december-2026)
- <a name="deaths-in-healer-replays-17-december-2026"></a>[Deaths in healer replays, 17 December 2026](archive/validation/2026-12-17.md#deaths-in-healer-replays-17-december-2026)
- <a name="time-left-after-a-pack-drops-to-one-enemy-17-december-2026"></a>[Time left after a pack drops to one enemy, 17 December 2026](archive/validation/2026-12-17.md#time-left-after-a-pack-drops-to-one-enemy-17-december-2026)
- <a name="how-much-lowest-health-varies-within-a-pull-17-december-2026"></a>[How much lowest health varies within a pull, 17 December 2026](archive/validation/2026-12-17.md#how-much-lowest-health-varies-within-a-pull-17-december-2026)
- <a name="hammer-of-wrath-during-flight-17-december-2026"></a>[Hammer of Wrath during flight, 17 December 2026](archive/validation/2026-12-17.md#hammer-of-wrath-during-flight-17-december-2026)
- <a name="seal-of-the-crusader-before-the-pull-17-december-2026"></a>[Seal of the Crusader before the pull, 17 December 2026](archive/validation/2026-12-17.md#seal-of-the-crusader-before-the-pull-17-december-2026)

### 16 December 2026

- <a name="boss-order-on-the-event-simulator-16-december-2026"></a>[Boss order on the event simulator, 16 December 2026](archive/validation/2026-12-16.md#boss-order-on-the-event-simulator-16-december-2026)
- <a name="holy-wrath-16-december-2026"></a>[Holy Wrath, 16 December 2026](archive/validation/2026-12-16.md#holy-wrath-16-december-2026)
- <a name="single-boss-plans-on-the-event-simulator-16-december-2026"></a>[Single boss plans on the event simulator, 16 December 2026](archive/validation/2026-12-16.md#single-boss-plans-on-the-event-simulator-16-december-2026)
- <a name="objective-plans-on-the-event-simulator-16-december-2026"></a>[Objective plans on the event simulator, 16 December 2026](archive/validation/2026-12-16.md#objective-plans-on-the-event-simulator-16-december-2026)

### 15 December 2026

- <a name="alcaz-prison-projection-15-december-2026"></a>[Alcaz Prison projection, 15 December 2026](archive/validation/2026-12-15.md#alcaz-prison-projection-15-december-2026)
- <a name="survival-cost-in-the-healers-mana-15-december-2026"></a>[Survival cost in the healer's mana, 15 December 2026](archive/validation/2026-12-15.md#survival-cost-in-the-healers-mana-15-december-2026)
- <a name="weapon-procs-from-seal-of-fury-hits-15-december-2026"></a>[Weapon procs from Seal of Fury hits, 15 December 2026](archive/validation/2026-12-15.md#weapon-procs-from-seal-of-fury-hits-15-december-2026)
- <a name="seal-of-light-seal-of-justice-and-blessing-of-sacrifice-15-december-2026"></a>[Seal of Light, Seal of Justice and Blessing of Sacrifice, 15 December 2026](archive/validation/2026-12-15.md#seal-of-light-seal-of-justice-and-blessing-of-sacrifice-15-december-2026)
- <a name="reconstructed-weapon-timing-15-december-2026"></a>[Reconstructed weapon timing, 15 December 2026](archive/validation/2026-12-15.md#reconstructed-weapon-timing-15-december-2026)
- <a name="paired-priority-trials-15-december-2026"></a>[Paired priority trials, 15 December 2026](archive/validation/2026-12-15.md#paired-priority-trials-15-december-2026)
- <a name="weapon-formula-without-observed-hit-sizes-15-december-2026"></a>[Weapon formula without observed hit sizes, 15 December 2026](archive/validation/2026-12-15.md#weapon-formula-without-observed-hit-sizes-15-december-2026)
- <a name="attack-power-by-equipped-item-15-december-2026"></a>[Attack power by equipped item, 15 December 2026](archive/validation/2026-12-15.md#attack-power-by-equipped-item-15-december-2026)
- <a name="weapon-changes-during-maraudon-15-december-2026"></a>[Weapon changes during Maraudon, 15 December 2026](archive/validation/2026-12-15.md#weapon-changes-during-maraudon-15-december-2026)
- <a name="crusader-melee-15-december-2026"></a>[Crusader melee, 15 December 2026](archive/validation/2026-12-15.md#crusader-melee-15-december-2026)
- <a name="fully-absorbed-critical-swings-15-december-2026"></a>[Fully absorbed critical swings, 15 December 2026](archive/validation/2026-12-15.md#fully-absorbed-critical-swings-15-december-2026)
- <a name="effect-of-party-heal-timing-on-self-heals-15-december-2026"></a>[Effect of party heal timing on self-heals, 15 December 2026](archive/validation/2026-12-15.md#effect-of-party-heal-timing-on-self-heals-15-december-2026)
- <a name="gear-table-memory-15-december-2026"></a>[Gear table memory, 15 December 2026](archive/validation/2026-12-15.md#gear-table-memory-15-december-2026)
- <a name="wisdom-with-paired-recovery-15-december-2026"></a>[Wisdom with paired recovery, 15 December 2026](archive/validation/2026-12-15.md#wisdom-with-paired-recovery-15-december-2026)
- <a name="mana-carried-between-paired-trials-15-december-2026"></a>[Mana carried between paired trials, 15 December 2026](archive/validation/2026-12-15.md#mana-carried-between-paired-trials-15-december-2026)
- <a name="target-reads-during-panel-updates-15-december-2026"></a>[Target reads during panel updates, 15 December 2026](archive/validation/2026-12-15.md#target-reads-during-panel-updates-15-december-2026)
- <a name="redoubt-charges-identify-hidden-blocks-15-december-2026"></a>[Redoubt charges identify hidden blocks, 15 December 2026](archive/validation/2026-12-15.md#redoubt-charges-identify-hidden-blocks-15-december-2026)
- <a name="talent-triggers-on-special-attacks-15-december-2026"></a>[Talent triggers on special attacks, 15 December 2026](archive/validation/2026-12-15.md#talent-triggers-on-special-attacks-15-december-2026)
- <a name="block-responses-in-historical-replay-15-december-2026"></a>[Block responses in historical replay, 15 December 2026](archive/validation/2026-12-15.md#block-responses-in-historical-replay-15-december-2026)
- <a name="priority-order-equivalence-15-december-2026"></a>[Priority order equivalence, 15 December 2026](archive/validation/2026-12-15.md#priority-order-equivalence-15-december-2026)
- <a name="complete-sets-without-one-copy-15-december-2026"></a>[Complete sets without one copy, 15 December 2026](archive/validation/2026-12-15.md#complete-sets-without-one-copy-15-december-2026)
- <a name="mana-before-post-combat-recovery-15-december-2026"></a>[Mana before post-combat recovery, 15 December 2026](archive/validation/2026-12-15.md#mana-before-post-combat-recovery-15-december-2026)
- <a name="recovery-between-addon-pulls-15-december-2026"></a>[Recovery between addon pulls, 15 December 2026](archive/validation/2026-12-15.md#recovery-between-addon-pulls-15-december-2026)
- <a name="event-setup-without-rate-calibration-15-december-2026"></a>[Event setup without rate calibration, 15 December 2026](archive/validation/2026-12-15.md#event-setup-without-rate-calibration-15-december-2026)
- <a name="archived-mana-income-and-prices-15-december-2026"></a>[Archived mana income and prices, 15 December 2026](archive/validation/2026-12-15.md#archived-mana-income-and-prices-15-december-2026)
- <a name="idle-action-bar-reads-15-december-2026"></a>[Idle action bar reads, 15 December 2026](archive/validation/2026-12-15.md#idle-action-bar-reads-15-december-2026)
- <a name="boss-gear-scores-by-swing-school-15-december-2026"></a>[Boss gear scores by swing school, 15 December 2026](archive/validation/2026-12-15.md#boss-gear-scores-by-swing-school-15-december-2026)
- <a name="elemental-swings-15-december-2026"></a>[Elemental swings, 15 December 2026](archive/validation/2026-12-15.md#elemental-swings-15-december-2026)
- <a name="single-target-seal-grids-by-enemy-15-december-2026"></a>[Single-target seal grids by enemy, 15 December 2026](archive/validation/2026-12-15.md#single-target-seal-grids-by-enemy-15-december-2026)
- <a name="seal-table-lookup-in-the-mock-15-december-2026"></a>[Seal table lookup in the mock, 15 December 2026](archive/validation/2026-12-15.md#seal-table-lookup-in-the-mock-15-december-2026)
- <a name="timed-search-against-the-prior-implementation-15-december-2026"></a>[Timed search against the prior implementation, 15 December 2026](archive/validation/2026-12-15.md#timed-search-against-the-prior-implementation-15-december-2026)
- <a name="mana-probe-work-in-the-mock-15-december-2026"></a>[Mana probe work in the mock, 15 December 2026](archive/validation/2026-12-15.md#mana-probe-work-in-the-mock-15-december-2026)
- <a name="retribution-aura-against-enemy-abilities-15-december-2026"></a>[Retribution Aura against enemy abilities, 15 December 2026](archive/validation/2026-12-15.md#retribution-aura-against-enemy-abilities-15-december-2026)
- <a name="target-guid-reads-in-the-mock-15-december-2026"></a>[Target GUID reads in the mock, 15 December 2026](archive/validation/2026-12-15.md#target-guid-reads-in-the-mock-15-december-2026)
- <a name="affordability-through-pull-565-15-december-2026"></a>[Affordability through pull 565, 15 December 2026](archive/validation/2026-12-15.md#affordability-through-pull-565-15-december-2026)
- <a name="replaying-power-word-shield-15-december-2026"></a>[Replaying Power Word: Shield, 15 December 2026](archive/validation/2026-12-15.md#replaying-power-word-shield-15-december-2026)
- <a name="passive-mana-on-earth-warders-vest-15-december-2026"></a>[Passive mana on Earth Warder's Vest, 15 December 2026](archive/validation/2026-12-15.md#passive-mana-on-earth-warders-vest-15-december-2026)
- <a name="hammer-of-wrath-after-an-objective-change-15-december-2026"></a>[Hammer of Wrath after an objective change, 15 December 2026](archive/validation/2026-12-15.md#hammer-of-wrath-after-an-objective-change-15-december-2026)
- <a name="held-out-swings-in-mixed-packs-15-december-2026"></a>[Held-out swings in mixed packs, 15 December 2026](archive/validation/2026-12-15.md#held-out-swings-in-mixed-packs-15-december-2026)
- <a name="power-word-shield-in-maraudon-15-december-2026"></a>[Power Word: Shield in Maraudon, 15 December 2026](archive/validation/2026-12-15.md#power-word-shield-in-maraudon-15-december-2026)
- <a name="recorded-mana-returns-in-maraudon-15-december-2026"></a>[Recorded mana returns in Maraudon, 15 December 2026](archive/validation/2026-12-15.md#recorded-mana-returns-in-maraudon-15-december-2026)
- <a name="mana-well-before-camp-expiration-15-december-2026"></a>[Mana Well before camp expiration, 15 December 2026](archive/validation/2026-12-15.md#mana-well-before-camp-expiration-15-december-2026)
- <a name="precombat-buff-reads-in-the-mock-15-december-2026"></a>[Precombat buff reads in the mock, 15 December 2026](archive/validation/2026-12-15.md#precombat-buff-reads-in-the-mock-15-december-2026)
- <a name="active-devotion-aura-in-the-comparison-15-december-2026"></a>[Active Devotion Aura in the comparison, 15 December 2026](archive/validation/2026-12-15.md#active-devotion-aura-in-the-comparison-15-december-2026)
- <a name="resistance-auras-and-satchel-of-potions-15-december-2026"></a>[Resistance auras and Satchel of Potions, 15 December 2026](archive/validation/2026-12-15.md#resistance-auras-and-satchel-of-potions-15-december-2026)
- <a name="devotion-aura-and-retribution-aura-15-december-2026"></a>[Devotion Aura and Retribution Aura, 15 December 2026](archive/validation/2026-12-15.md#devotion-aura-and-retribution-aura-15-december-2026)
- <a name="crit-buffs-that-end-within-a-run-15-december-2026"></a>[Crit buffs that end within a run, 15 December 2026](archive/validation/2026-12-15.md#crit-buffs-that-end-within-a-run-15-december-2026)
- <a name="crusader-opener-and-enemy-lifetimes-15-december-2026"></a>[Crusader opener and enemy lifetimes, 15 December 2026](archive/validation/2026-12-15.md#crusader-opener-and-enemy-lifetimes-15-december-2026)
- <a name="banking-mana-with-seal-of-wisdom-15-december-2026"></a>[Banking mana with Seal of Wisdom, 15 December 2026](archive/validation/2026-12-15.md#banking-mana-with-seal-of-wisdom-15-december-2026)
- <a name="cleanse-and-purify-15-december-2026"></a>[Cleanse and Purify, 15 December 2026](archive/validation/2026-12-15.md#cleanse-and-purify-15-december-2026)
- <a name="wisdom-mana-returns-15-december-2026"></a>[Wisdom mana returns, 15 December 2026](archive/validation/2026-12-15.md#wisdom-mana-returns-15-december-2026)
- <a name="defensive-cooldowns-and-self-heals-15-december-2026"></a>[Defensive cooldowns and self-heals, 15 December 2026](archive/validation/2026-12-15.md#defensive-cooldowns-and-self-heals-15-december-2026)
- <a name="hammer-of-justice-and-turn-undead-15-december-2026"></a>[Hammer of Justice and Turn Undead, 15 December 2026](archive/validation/2026-12-15.md#hammer-of-justice-and-turn-undead-15-december-2026)
- <a name="exorcisms-place-in-the-live-orders-15-december-2026"></a>[Exorcism's place in the live orders, 15 December 2026](archive/validation/2026-12-15.md#exorcisms-place-in-the-live-orders-15-december-2026)
- <a name="cast-pushback-and-fleeing-enemies-15-december-2026"></a>[Cast pushback and fleeing enemies, 15 December 2026](archive/validation/2026-12-15.md#cast-pushback-and-fleeing-enemies-15-december-2026)
- <a name="maraudon-against-its-projection-15-december-2026"></a>[Maraudon against its projection, 15 December 2026](archive/validation/2026-12-15.md#maraudon-against-its-projection-15-december-2026)
- <a name="whole-runs-predicted-before-they-were-played-15-december-2026"></a>[Whole runs predicted before they were played, 15 December 2026](archive/validation/2026-12-15.md#whole-runs-predicted-before-they-were-played-15-december-2026)
- <a name="first-visits-at-level-and-the-healers-prayer-of-mending-15-december-2026"></a>[First visits at level and the healer's Prayer of Mending, 15 December 2026](archive/validation/2026-12-15.md#first-visits-at-level-and-the-healers-prayer-of-mending-15-december-2026)
- <a name="the-healers-renew-rate-15-december-2026"></a>[The healer's Renew rate, 15 December 2026](archive/validation/2026-12-15.md#the-healers-renew-rate-15-december-2026)
- <a name="health-cue-thresholds-under-the-survival-cost-15-december-2026"></a>[Health cue thresholds under the survival cost, 15 December 2026](archive/validation/2026-12-15.md#health-cue-thresholds-under-the-survival-cost-15-december-2026)
- <a name="talent-order-on-the-event-simulator-15-december-2026"></a>[Talent order on the event simulator, 15 December 2026](archive/validation/2026-12-15.md#talent-order-on-the-event-simulator-15-december-2026)
- <a name="every-talent-and-the-guide-builds-on-the-event-simulator-15-december-2026"></a>[Every talent and the guide builds on the event simulator, 15 December 2026](archive/validation/2026-12-15.md#every-talent-and-the-guide-builds-on-the-event-simulator-15-december-2026)

### 14 December 2026

- <a name="the-advice-against-your-casts-14-december-2026"></a>[The advice against your casts, 14 December 2026](archive/validation/2026-12-14.md#the-advice-against-your-casts-14-december-2026)
- <a name="auto-objective-switch-thresholds-14-december-2026"></a>[Auto objective switch thresholds, 14 December 2026](archive/validation/2026-12-14.md#auto-objective-switch-thresholds-14-december-2026)
- <a name="level-rules-against-sessions-at-levels-19-to-48-14-december-2026"></a>[Level rules against sessions at levels 19 to 48, 14 December 2026](archive/validation/2026-12-14.md#level-rules-against-sessions-at-levels-19-to-48-14-december-2026)
- <a name="enemy-crits-below-character-level-40-14-december-2026"></a>[Enemy crits below character level 40, 14 December 2026](archive/validation/2026-12-14.md#enemy-crits-below-character-level-40-14-december-2026)
- <a name="replays-of-pulls-before-the-addon-recorded-14-december-2026"></a>[Replays of pulls before the addon recorded, 14 December 2026](archive/validation/2026-12-14.md#replays-of-pulls-before-the-addon-recorded-14-december-2026)
- <a name="enemy-kinds-and-the-group-healer-on-the-older-pulls-14-december-2026"></a>[Enemy kinds and the group healer on the older pulls, 14 December 2026](archive/validation/2026-12-14.md#enemy-kinds-and-the-group-healer-on-the-older-pulls-14-december-2026)
- <a name="swings-from-behind-per-pull-14-december-2026"></a>[Swings from behind, per pull, 14 December 2026](archive/validation/2026-12-14.md#swings-from-behind-per-pull-14-december-2026)
- <a name="seal-of-fury-on-killing-swings-14-december-2026"></a>[Seal of Fury on killing swings, 14 December 2026](archive/validation/2026-12-14.md#seal-of-fury-on-killing-swings-14-december-2026)
- <a name="replays-with-the-sheet-of-their-day-14-december-2026"></a>[Replays with the sheet of their day, 14 December 2026](archive/validation/2026-12-14.md#replays-with-the-sheet-of-their-day-14-december-2026)
- <a name="crit-against-lower-level-enemies-14-december-2026"></a>[Crit against lower-level enemies, 14 December 2026](archive/validation/2026-12-14.md#crit-against-lower-level-enemies-14-december-2026)
- <a name="projected-dungeons-14-december-2026"></a>[Projected dungeons, 14 December 2026](archive/validation/2026-12-14.md#projected-dungeons-14-december-2026)
- <a name="touch-of-the-graves-heal-by-enemy-level-14-december-2026"></a>[Touch of the Grave's heal by enemy level, 14 December 2026](archive/validation/2026-12-14.md#touch-of-the-graves-heal-by-enemy-level-14-december-2026)
- <a name="critical-strike-under-rallying-cry-14-december-2026"></a>[Critical strike under Rallying Cry, 14 December 2026](archive/validation/2026-12-14.md#critical-strike-under-rallying-cry-14-december-2026)
- <a name="mana-on-death-and-lay-on-hands-14-december-2026"></a>[Mana on death and Lay on Hands, 14 December 2026](archive/validation/2026-12-14.md#mana-on-death-and-lay-on-hands-14-december-2026)
- <a name="repeated-gear-checks-14-december-2026"></a>[Repeated gear checks, 14 December 2026](archive/validation/2026-12-14.md#repeated-gear-checks-14-december-2026)
- <a name="full-absorbs-and-effects-after-enemy-death-14-december-2026"></a>[Full absorbs and effects after enemy death, 14 December 2026](archive/validation/2026-12-14.md#full-absorbs-and-effects-after-enemy-death-14-december-2026)
- <a name="iron-creed-by-saved-rank-14-december-2026"></a>[Iron Creed by saved rank, 14 December 2026](archive/validation/2026-12-14.md#iron-creed-by-saved-rank-14-december-2026)
- <a name="exorcism-14-december-2026"></a>[Exorcism, 14 December 2026](archive/validation/2026-12-14.md#exorcism-14-december-2026)
- <a name="creature-type-coverage-14-december-2026"></a>[Creature type coverage, 14 December 2026](archive/validation/2026-12-14.md#creature-type-coverage-14-december-2026)
- <a name="hammer-of-justice-14-december-2026"></a>[Hammer of Justice, 14 December 2026](archive/validation/2026-12-14.md#hammer-of-justice-14-december-2026)
- <a name="rotation-panel-work-14-december-2026"></a>[Rotation panel work, 14 December 2026](archive/validation/2026-12-14.md#rotation-panel-work-14-december-2026)
- <a name="large-pack-priority-14-december-2026"></a>[Large pack priority, 14 December 2026](archive/validation/2026-12-14.md#large-pack-priority-14-december-2026)
- <a name="stamina-when-replacing-the-fifth-set-piece-14-december-2026"></a>[Stamina when replacing the fifth set piece, 14 December 2026](archive/validation/2026-12-14.md#stamina-when-replacing-the-fifth-set-piece-14-december-2026)
- <a name="ogre-dominance-triggers-14-december-2026"></a>[Ogre Dominance triggers, 14 December 2026](archive/validation/2026-12-14.md#ogre-dominance-triggers-14-december-2026)
- <a name="kroldok-resolve-cooldown-14-december-2026"></a>[Krol'dok Resolve cooldown, 14 December 2026](archive/validation/2026-12-14.md#kroldok-resolve-cooldown-14-december-2026)
- <a name="delayed-defender-armor-readings-14-december-2026"></a>[Delayed defender armor readings, 14 December 2026](archive/validation/2026-12-14.md#delayed-defender-armor-readings-14-december-2026)
- <a name="separating-enemy-attack-outcomes-from-mitigation-14-december-2026"></a>[Separating enemy attack outcomes from mitigation, 14 December 2026](archive/validation/2026-12-14.md#separating-enemy-attack-outcomes-from-mitigation-14-december-2026)
- <a name="incoming-spells-that-open-a-pull-14-december-2026"></a>[Incoming spells that open a pull, 14 December 2026](archive/validation/2026-12-14.md#incoming-spells-that-open-a-pull-14-december-2026)
- <a name="maximum-health-during-recorded-pulls-14-december-2026"></a>[Maximum health during recorded pulls, 14 December 2026](archive/validation/2026-12-14.md#maximum-health-during-recorded-pulls-14-december-2026)
- <a name="recorded-self-healing-14-december-2026"></a>[Recorded self-healing, 14 December 2026](archive/validation/2026-12-14.md#recorded-self-healing-14-december-2026)
- <a name="block-response-attribution-14-december-2026"></a>[Block response attribution, 14 December 2026](archive/validation/2026-12-14.md#block-response-attribution-14-december-2026)
- <a name="direct-ending-mana-readings-14-december-2026"></a>[Direct ending mana readings, 14 December 2026](archive/validation/2026-12-14.md#direct-ending-mana-readings-14-december-2026)
- <a name="righteous-fury-removal-during-a-pull-14-december-2026"></a>[Righteous Fury removal during a pull, 14 December 2026](archive/validation/2026-12-14.md#righteous-fury-removal-during-a-pull-14-december-2026)
- <a name="spirit-regeneration-timing-14-december-2026"></a>[Spirit regeneration timing, 14 December 2026](archive/validation/2026-12-14.md#spirit-regeneration-timing-14-december-2026)
- <a name="gear-and-pack-orders-on-lowest-health-14-december-2026"></a>[Gear and pack orders on lowest health, 14 December 2026](archive/validation/2026-12-14.md#gear-and-pack-orders-on-lowest-health-14-december-2026)
- <a name="lowest-health-first-in-the-order-picks-14-december-2026"></a>[Lowest health first in the order picks, 14 December 2026](archive/validation/2026-12-14.md#lowest-health-first-in-the-order-picks-14-december-2026)
- <a name="healing-received-from-the-group-14-december-2026"></a>[Healing received from the group, 14 December 2026](archive/validation/2026-12-14.md#healing-received-from-the-group-14-december-2026)
  - <a name="the-healer-in-the-simulator"></a>[The healer in the simulator](archive/validation/2026-12-14.md#the-healer-in-the-simulator)
- <a name="survival-scaled-by-the-danger-of-the-enemies-14-december-2026"></a>[Survival scaled by the danger of the enemies, 14 December 2026](archive/validation/2026-12-14.md#survival-scaled-by-the-danger-of-the-enemies-14-december-2026)
- <a name="enemy-kinds-by-npc-id-14-december-2026"></a>[Enemy kinds by NPC ID, 14 December 2026](archive/validation/2026-12-14.md#enemy-kinds-by-npc-id-14-december-2026)
  - <a name="hit-size-and-swing-speed-differ-by-kind"></a>[Hit size and swing speed differ by kind](archive/validation/2026-12-14.md#hit-size-and-swing-speed-differ-by-kind)
  - <a name="misses-and-crits-by-kind"></a>[Misses and crits by kind](archive/validation/2026-12-14.md#misses-and-crits-by-kind)
  - <a name="in-the-simulator"></a>[In the simulator](archive/validation/2026-12-14.md#in-the-simulator)

### 13 December 2026

- <a name="rotation-panel-cost-in-the-lua-mock-13-december-2026"></a>[Rotation panel cost in the Lua mock, 13 December 2026](archive/validation/2026-12-13.md#rotation-panel-cost-in-the-lua-mock-13-december-2026)
- <a name="enemy-miss-rates-in-held-out-sessions-13-december-2026"></a>[Enemy miss rates in held-out sessions, 13 December 2026](archive/validation/2026-12-13.md#enemy-miss-rates-in-held-out-sessions-13-december-2026)
- <a name="time-below-the-cheapest-paid-spell-cost-13-december-2026"></a>[Time below the cheapest paid spell cost, 13 December 2026](archive/validation/2026-12-13.md#time-below-the-cheapest-paid-spell-cost-13-december-2026)
- <a name="spell-ids-after-snapshot-trimming-13-december-2026"></a>[Spell IDs after snapshot trimming, 13 December 2026](archive/validation/2026-12-13.md#spell-ids-after-snapshot-trimming-13-december-2026)
- <a name="pack-gear-scores-from-the-event-simulation-13-december-2026"></a>[Pack gear scores from the event simulation, 13 December 2026](archive/validation/2026-12-13.md#pack-gear-scores-from-the-event-simulation-13-december-2026)
- <a name="survival-measured-as-log-time-to-die-or-as-health-lost-13-december-2026"></a>[Survival measured as log time to die or as health lost, 13 December 2026](archive/validation/2026-12-13.md#survival-measured-as-log-time-to-die-or-as-health-lost-13-december-2026)
- <a name="why-the-rate-model-and-the-event-simulation-value-stats-differently-13-december-2026"></a>[Why the rate model and the event simulation value stats differently, 13 December 2026](archive/validation/2026-12-13.md#why-the-rate-model-and-the-event-simulation-value-stats-differently-13-december-2026)
  - <a name="stability-across-seeds"></a>[Stability across seeds](archive/validation/2026-12-13.md#stability-across-seeds)
- <a name="simulator-error-by-mechanic-and-group-13-december-2026"></a>[Simulator error by mechanic and group, 13 December 2026](archive/validation/2026-12-13.md#simulator-error-by-mechanic-and-group-13-december-2026)
  - <a name="dual-wielding-enemies"></a>[Dual wielding enemies](archive/validation/2026-12-13.md#dual-wielding-enemies)
- <a name="touch-of-the-grave-and-hammer-of-wrath-13-december-2026"></a>[Touch of the Grave and Hammer of Wrath, 13 December 2026](archive/validation/2026-12-13.md#touch-of-the-grave-and-hammer-of-wrath-13-december-2026)
  - <a name="touch-of-the-grave"></a>[Touch of the Grave](archive/validation/2026-12-13.md#touch-of-the-grave)
  - <a name="hammer-of-wrath"></a>[Hammer of Wrath](archive/validation/2026-12-13.md#hammer-of-wrath)
  - <a name="recorded-pulls-with-both-effects-generated"></a>[Recorded pulls with both effects generated](archive/validation/2026-12-13.md#recorded-pulls-with-both-effects-generated)
  - <a name="where-hammer-of-wrath-belongs-in-the-order"></a>[Where Hammer of Wrath belongs in the order](archive/validation/2026-12-13.md#where-hammer-of-wrath-belongs-in-the-order)
- <a name="damage-and-death-timing-by-cause-13-december-2026"></a>[Damage and death timing by cause, 13 December 2026](archive/validation/2026-12-13.md#damage-and-death-timing-by-cause-13-december-2026)
  - <a name="all-dungeon-records"></a>[All dungeon records](archive/validation/2026-12-13.md#all-dungeon-records)
  - <a name="recorded-character-and-casts"></a>[Recorded character and casts](archive/validation/2026-12-13.md#recorded-character-and-casts)
  - <a name="extreme-armor-and-a-second-dungeon"></a>[Extreme armor and a second dungeon](archive/validation/2026-12-13.md#extreme-armor-and-a-second-dungeon)
  - <a name="live-pack-table-checks"></a>[Live pack table checks](archive/validation/2026-12-13.md#live-pack-table-checks)
- <a name="enemy-health-and-kill-timing-13-december-2026"></a>[Enemy health and kill timing, 13 December 2026](archive/validation/2026-12-13.md#enemy-health-and-kill-timing-13-december-2026)
  - <a name="recorded-events"></a>[Recorded events](archive/validation/2026-12-13.md#recorded-events)
  - <a name="generated-player-damage"></a>[Generated player damage](archive/validation/2026-12-13.md#generated-player-damage)
  - <a name="paired-gear-and-priority-trials"></a>[Paired gear and priority trials](archive/validation/2026-12-13.md#paired-gear-and-priority-trials)
  - <a name="gear-and-cast-priorities-together"></a>[Gear and cast priorities together](archive/validation/2026-12-13.md#gear-and-cast-priorities-together)
- <a name="shield-events-mana-and-joint-search-13-december-2026"></a>[Shield events, mana and joint search, 13 December 2026](archive/validation/2026-12-13.md#shield-events-mana-and-joint-search-13-december-2026)
  - <a name="shield-accounting"></a>[Shield accounting](archive/validation/2026-12-13.md#shield-accounting)
  - <a name="replay-against-observed-damage"></a>[Replay against observed damage](archive/validation/2026-12-13.md#replay-against-observed-damage)
  - <a name="mana-evidence"></a>[Mana evidence](archive/validation/2026-12-13.md#mana-evidence)
  - <a name="joint-comparison"></a>[Joint comparison](archive/validation/2026-12-13.md#joint-comparison)
- <a name="gear-and-replay-checks-13-december-2026"></a>[Gear and replay checks, 13 December 2026](archive/validation/2026-12-13.md#gear-and-replay-checks-13-december-2026)
  - <a name="item-stat-changes"></a>[Item stat changes](archive/validation/2026-12-13.md#item-stat-changes)
  - <a name="crusader-and-melee-damage"></a>[Crusader and melee damage](archive/validation/2026-12-13.md#crusader-and-melee-damage)
- <a name="ability-values-and-fight-conditions-behind-the-ability-orders-13-december-2026"></a>[Ability values and fight conditions behind the ability orders, 13 December 2026](archive/validation/2026-12-13.md#ability-values-and-fight-conditions-behind-the-ability-orders-13-december-2026)
- <a name="the-two-fight-engines-against-the-logs-and-the-report-sections-on-the-pull-simulator-13-december-2026"></a>[The two fight engines against the logs, and the report sections on the pull simulator, 13 December 2026](archive/validation/2026-12-13.md#the-two-fight-engines-against-the-logs-and-the-report-sections-on-the-pull-simulator-13-december-2026)
- <a name="talent-tools-compared-before-talent_optimizerpy-was-removed-13-december-2026"></a>[Talent tools compared before talent_optimizer.py was removed, 13 December 2026](archive/validation/2026-12-13.md#talent-tools-compared-before-talent_optimizerpy-was-removed-13-december-2026)
- <a name="mana-thresholds-and-swift-judgement-13-december-2026"></a>[Mana thresholds and Swift Judgement, 13 December 2026](archive/validation/2026-12-13.md#mana-thresholds-and-swift-judgement-13-december-2026)

### 12 December 2026

- <a name="selected-target-aggro-losses-12-december-2026"></a>[Selected target aggro losses, 12 December 2026](archive/validation/2026-12-12.md#selected-target-aggro-losses-12-december-2026)
- <a name="threat-changes-between-samples-12-december-2026"></a>[Threat changes between samples, 12 December 2026](archive/validation/2026-12-12.md#threat-changes-between-samples-12-december-2026)
- <a name="threat-recovery-with-hidden-amounts-12-december-2026"></a>[Threat recovery with hidden amounts, 12 December 2026](archive/validation/2026-12-12.md#threat-recovery-with-hidden-amounts-12-december-2026)
- <a name="wisdom-hold-through-a-health-reset-12-december-2026"></a>[Wisdom hold through a health reset, 12 December 2026](archive/validation/2026-12-12.md#wisdom-hold-through-a-health-reset-12-december-2026)
- <a name="wisdom-returns-near-the-mana-cap-12-december-2026"></a>[Wisdom returns near the mana cap, 12 December 2026](archive/validation/2026-12-12.md#wisdom-returns-near-the-mana-cap-12-december-2026)
- <a name="consecration-first-tick-coverage-12-december-2026"></a>[Consecration first-tick coverage, 12 December 2026](archive/validation/2026-12-12.md#consecration-first-tick-coverage-12-december-2026)
- <a name="consecration-and-multiple-judgements-of-wisdom-12-december-2026"></a>[Consecration and multiple Judgements of Wisdom, 12 December 2026](archive/validation/2026-12-12.md#consecration-and-multiple-judgements-of-wisdom-12-december-2026)
- <a name="consecration-rank-on-paired-hints-12-december-2026"></a>[Consecration rank on paired hints, 12 December 2026](archive/validation/2026-12-12.md#consecration-rank-on-paired-hints-12-december-2026)
- <a name="mana-for-adjacent-judgements-12-december-2026"></a>[Mana for adjacent Judgements, 12 December 2026](archive/validation/2026-12-12.md#mana-for-adjacent-judgements-12-december-2026)
- <a name="holy-shield-reserve-after-reload-12-december-2026"></a>[Holy Shield reserve after reload, 12 December 2026](archive/validation/2026-12-12.md#holy-shield-reserve-after-reload-12-december-2026)
- <a name="recovery-timing-across-a-full-schedule-12-december-2026"></a>[Recovery timing across a full schedule, 12 December 2026](archive/validation/2026-12-12.md#recovery-timing-across-a-full-schedule-12-december-2026)
- <a name="mana-gap-before-holy-shield-12-december-2026"></a>[Mana gap before Holy Shield, 12 December 2026](archive/validation/2026-12-12.md#mana-gap-before-holy-shield-12-december-2026)
- <a name="discounts-at-aura-interval-boundaries-12-december-2026"></a>[Discounts at aura interval boundaries, 12 December 2026](archive/validation/2026-12-12.md#discounts-at-aura-interval-boundaries-12-december-2026)
- <a name="mana-and-duration-of-aura-intervals-12-december-2026"></a>[Mana and duration of aura intervals, 12 December 2026](archive/validation/2026-12-12.md#mana-and-duration-of-aura-intervals-12-december-2026)
- <a name="trash-aura-scores-by-attacker-count-12-december-2026"></a>[Trash aura scores by attacker count, 12 December 2026](archive/validation/2026-12-12.md#trash-aura-scores-by-attacker-count-12-december-2026)
- <a name="consecration-macro-border-12-december-2026"></a>[Consecration macro border, 12 December 2026](archive/validation/2026-12-12.md#consecration-macro-border-12-december-2026)
- <a name="trash-attacker-overlap-12-december-2026"></a>[Trash attacker overlap, 12 December 2026](archive/validation/2026-12-12.md#trash-attacker-overlap-12-december-2026)
- <a name="overlapping-attackers-12-december-2026"></a>[Overlapping attackers, 12 December 2026](archive/validation/2026-12-12.md#overlapping-attackers-12-december-2026)
- <a name="combat-aura-selection-with-adds-12-december-2026"></a>[Combat aura selection with adds, 12 December 2026](archive/validation/2026-12-12.md#combat-aura-selection-with-adds-12-december-2026)
- <a name="gear-scores-for-boss-pulls-with-adds-12-december-2026"></a>[Gear scores for boss pulls with adds, 12 December 2026](archive/validation/2026-12-12.md#gear-scores-for-boss-pulls-with-adds-12-december-2026)
- <a name="single-boss-timing-samples-12-december-2026"></a>[Single-boss timing samples, 12 December 2026](archive/validation/2026-12-12.md#single-boss-timing-samples-12-december-2026)
- <a name="remaining-attackers-after-a-boss-12-december-2026"></a>[Remaining attackers after a boss, 12 December 2026](archive/validation/2026-12-12.md#remaining-attackers-after-a-boss-12-december-2026)
- <a name="instance-changes-and-named-bosses-12-december-2026"></a>[Instance changes and named bosses, 12 December 2026](archive/validation/2026-12-12.md#instance-changes-and-named-bosses-12-december-2026)
- <a name="selecting-priorities-with-input-delays-12-december-2026"></a>[Selecting priorities with input delays, 12 December 2026](archive/validation/2026-12-12.md#selecting-priorities-with-input-delays-12-december-2026)
- <a name="priority-cast-spacing-12-december-2026"></a>[Priority cast spacing, 12 December 2026](archive/validation/2026-12-12.md#priority-cast-spacing-12-december-2026)
- <a name="native-cast-spacing-12-december-2026"></a>[Native cast spacing, 12 December 2026](archive/validation/2026-12-12.md#native-cast-spacing-12-december-2026)
- <a name="paired-cast-observations-12-december-2026"></a>[Paired cast observations, 12 December 2026](archive/validation/2026-12-12.md#paired-cast-observations-12-december-2026)
- <a name="paired-spell-priority-12-december-2026"></a>[Paired spell priority, 12 December 2026](archive/validation/2026-12-12.md#paired-spell-priority-12-december-2026)
- <a name="paid-pairs-with-hidden-mana-12-december-2026"></a>[Paid pairs with hidden mana, 12 December 2026](archive/validation/2026-12-12.md#paid-pairs-with-hidden-mana-12-december-2026)
- <a name="consecration-after-learning-a-rank-12-december-2026"></a>[Consecration after learning a rank, 12 December 2026](archive/validation/2026-12-12.md#consecration-after-learning-a-rank-12-december-2026)
- <a name="consecration-shortcut-conflicts-12-december-2026"></a>[Consecration shortcut conflicts, 12 December 2026](archive/validation/2026-12-12.md#consecration-shortcut-conflicts-12-december-2026)
- <a name="periodic-spirit-recovery-12-december-2026"></a>[Periodic spirit recovery, 12 December 2026](archive/validation/2026-12-12.md#periodic-spirit-recovery-12-december-2026)
- <a name="mana-after-paid-casts-12-december-2026"></a>[Mana after paid casts, 12 December 2026](archive/validation/2026-12-12.md#mana-after-paid-casts-12-december-2026)
- <a name="mana-readings-at-paid-casts-12-december-2026"></a>[Mana readings at paid casts, 12 December 2026](archive/validation/2026-12-12.md#mana-readings-at-paid-casts-12-december-2026)
- <a name="recovery-around-five-seconds-12-december-2026"></a>[Recovery around five seconds, 12 December 2026](archive/validation/2026-12-12.md#recovery-around-five-seconds-12-december-2026)
- <a name="timed-holy-shield-reserve-12-december-2026"></a>[Timed Holy Shield reserve, 12 December 2026](archive/validation/2026-12-12.md#timed-holy-shield-reserve-12-december-2026)
- <a name="party-threat-forecasts-12-december-2026"></a>[Party threat forecasts, 12 December 2026](archive/validation/2026-12-12.md#party-threat-forecasts-12-december-2026)
- <a name="consecration-hint-comparisons-12-december-2026"></a>[Consecration hint comparisons, 12 December 2026](archive/validation/2026-12-12.md#consecration-hint-comparisons-12-december-2026)
- <a name="sustain-reserve-12-december-2026"></a>[Sustain reserve, 12 December 2026](archive/validation/2026-12-12.md#sustain-reserve-12-december-2026)
- <a name="opening-mana-forecasts-12-december-2026"></a>[Opening mana forecasts, 12 December 2026](archive/validation/2026-12-12.md#opening-mana-forecasts-12-december-2026)
- <a name="starting-mana-for-objectives-12-december-2026"></a>[Starting mana for objectives, 12 December 2026](archive/validation/2026-12-12.md#starting-mana-for-objectives-12-december-2026)
- <a name="objective-plan-duration-12-december-2026"></a>[Objective plan duration, 12 December 2026](archive/validation/2026-12-12.md#objective-plan-duration-12-december-2026)
- <a name="consecration-rank-changes-12-december-2026"></a>[Consecration rank changes, 12 December 2026](archive/validation/2026-12-12.md#consecration-rank-changes-12-december-2026)
- <a name="alternative-iron-creed-timing-12-december-2026"></a>[Alternative Iron Creed timing, 12 December 2026](archive/validation/2026-12-12.md#alternative-iron-creed-timing-12-december-2026)
- <a name="iron-creed-damage-by-attacker-12-december-2026"></a>[Iron Creed damage by attacker, 12 December 2026](archive/validation/2026-12-12.md#iron-creed-damage-by-attacker-12-december-2026)
- <a name="iron-creed-timing-12-december-2026"></a>[Iron Creed timing, 12 December 2026](archive/validation/2026-12-12.md#iron-creed-timing-12-december-2026)
- <a name="inspiration-armor-12-december-2026"></a>[Inspiration armor, 12 December 2026](archive/validation/2026-12-12.md#inspiration-armor-12-december-2026)
- <a name="macro-hints-and-temporary-buffs-12-december-2026"></a>[Macro hints and temporary buffs, 12 December 2026](archive/validation/2026-12-12.md#macro-hints-and-temporary-buffs-12-december-2026)
- <a name="well-fed-experience-bonus-12-december-2026"></a>[Well Fed experience bonus, 12 December 2026](archive/validation/2026-12-12.md#well-fed-experience-bonus-12-december-2026)
- <a name="paying-for-a-missing-blessing-12-december-2026"></a>[Paying for a missing blessing, 12 December 2026](archive/validation/2026-12-12.md#paying-for-a-missing-blessing-12-december-2026)
- <a name="blessing-comparisons-12-december-2026"></a>[Blessing comparisons, 12 December 2026](archive/validation/2026-12-12.md#blessing-comparisons-12-december-2026)
- <a name="macro-spell-ids-12-december-2026"></a>[Macro spell IDs, 12 December 2026](archive/validation/2026-12-12.md#macro-spell-ids-12-december-2026)
- <a name="spirit-recovery-sensitivity-12-december-2026"></a>[Spirit recovery sensitivity, 12 December 2026](archive/validation/2026-12-12.md#spirit-recovery-sensitivity-12-december-2026)
- <a name="spell-affordability-and-expired-buffs-12-december-2026"></a>[Spell affordability and expired buffs, 12 December 2026](archive/validation/2026-12-12.md#spell-affordability-and-expired-buffs-12-december-2026)
- <a name="action-binding-checks-12-december-2026"></a>[Action binding checks, 12 December 2026](archive/validation/2026-12-12.md#action-binding-checks-12-december-2026)
- <a name="recovery-after-payment-12-december-2026"></a>[Recovery after payment, 12 December 2026](archive/validation/2026-12-12.md#recovery-after-payment-12-december-2026)
- <a name="regeneration-between-payments-12-december-2026"></a>[Regeneration between payments, 12 December 2026](archive/validation/2026-12-12.md#regeneration-between-payments-12-december-2026)
- <a name="holy-shield-exhaustion-and-refund-timing-12-december-2026"></a>[Holy Shield exhaustion and refund timing, 12 December 2026](archive/validation/2026-12-12.md#holy-shield-exhaustion-and-refund-timing-12-december-2026)
- <a name="consecration-rank-comparisons-12-december-2026"></a>[Consecration rank comparisons, 12 December 2026](archive/validation/2026-12-12.md#consecration-rank-comparisons-12-december-2026)
- <a name="holy-shield-reserve-checks-12-december-2026"></a>[Holy Shield reserve checks, 12 December 2026](archive/validation/2026-12-12.md#holy-shield-reserve-checks-12-december-2026)
- <a name="pull-recap-and-macro-diagnostics-12-december-2026"></a>[Pull recap and macro diagnostics, 12 December 2026](archive/validation/2026-12-12.md#pull-recap-and-macro-diagnostics-12-december-2026)
- <a name="stacking-stamina-and-timed-search-12-december-2026"></a>[Stacking Stamina and timed search, 12 December 2026](archive/validation/2026-12-12.md#stacking-stamina-and-timed-search-12-december-2026)
- <a name="consecration-macro-button-12-december-2026"></a>[Consecration macro button, 12 December 2026](archive/validation/2026-12-12.md#consecration-macro-button-12-december-2026)
- <a name="hammer-of-wrath-by-pull-haste-12-december-2026"></a>[Hammer of Wrath by pull haste, 12 December 2026](archive/validation/2026-12-12.md#hammer-of-wrath-by-pull-haste-12-december-2026)
- <a name="combined-replay-and-opener-checks-12-december-2026"></a>[Combined replay and opener checks, 12 December 2026](archive/validation/2026-12-12.md#combined-replay-and-opener-checks-12-december-2026)
- <a name="priority-timing-and-target-identity-12-december-2026"></a>[Priority timing and target identity, 12 December 2026](archive/validation/2026-12-12.md#priority-timing-and-target-identity-12-december-2026)
- <a name="geilhast-encounter-times-12-december-2026"></a>[Geilhast encounter times, 12 December 2026](archive/validation/2026-12-12.md#geilhast-encounter-times-12-december-2026)
- <a name="opening-mana-estimates-12-december-2026"></a>[Opening mana estimates, 12 December 2026](archive/validation/2026-12-12.md#opening-mana-estimates-12-december-2026)
- <a name="consecration-ranks-12-december-2026"></a>[Consecration ranks, 12 December 2026](archive/validation/2026-12-12.md#consecration-ranks-12-december-2026)
- <a name="aura-comparisons-12-december-2026"></a>[Aura comparisons, 12 December 2026](archive/validation/2026-12-12.md#aura-comparisons-12-december-2026)
- <a name="mana-at-spell-completion-12-december-2026"></a>[Mana at spell completion, 12 December 2026](archive/validation/2026-12-12.md#mana-at-spell-completion-12-december-2026)
- <a name="archive-and-dungeon-alternatives-12-december-2026"></a>[Archive and dungeon alternatives, 12 December 2026](archive/validation/2026-12-12.md#archive-and-dungeon-alternatives-12-december-2026)
- <a name="consecutive-pulls-and-prediction-error-12-december-2026"></a>[Consecutive pulls and prediction error, 12 December 2026](archive/validation/2026-12-12.md#consecutive-pulls-and-prediction-error-12-december-2026)
- <a name="adaptive-rotation-simulation-12-december-2026"></a>[Adaptive rotation simulation, 12 December 2026](archive/validation/2026-12-12.md#adaptive-rotation-simulation-12-december-2026)
- <a name="defensive-effects-and-mana-audit-12-december-2026"></a>[Defensive effects and mana audit, 12 December 2026](archive/validation/2026-12-12.md#defensive-effects-and-mana-audit-12-december-2026)
- <a name="advisor-duration-matches-12-december-2026"></a>[Advisor duration matches, 12 December 2026](archive/validation/2026-12-12.md#advisor-duration-matches-12-december-2026)

### 8 to 11 December 2026

- <a name="wisdom-prediction-check-11-december-2026"></a>[Wisdom prediction check, 11 December 2026](archive/validation/2026-12-08-to-11.md#wisdom-prediction-check-11-december-2026)
- <a name="original-comparison"></a>[Original comparison](archive/validation/2026-12-08-to-11.md#original-comparison)
- <a name="counts-that-dont-depend-on-pull-boundaries"></a>[Counts that don't depend on pull boundaries](archive/validation/2026-12-08-to-11.md#counts-that-dont-depend-on-pull-boundaries)
- <a name="numbers-with-two-possible-definitions"></a>[Numbers with two possible definitions](archive/validation/2026-12-08-to-11.md#numbers-with-two-possible-definitions)
- <a name="pull-level-numbers-depend-on-the-5-s-gap"></a>[Pull-level numbers (depend on the 5 s gap)](archive/validation/2026-12-08-to-11.md#pull-level-numbers-depend-on-the-5-s-gap)
- <a name="spell-power-fits-non-crit-hits-base-amount-judgement-of-the-crusader-excluded"></a>[Spell-power fits (non-crit hits, base amount, Judgement of the Crusader excluded)](archive/validation/2026-12-08-to-11.md#spell-power-fits-non-crit-hits-base-amount-judgement-of-the-crusader-excluded)
- <a name="found-while-validating"></a>[Found while validating](archive/validation/2026-12-08-to-11.md#found-while-validating)
- <a name="movement-in-pulls-2026-12-10"></a>[Movement in pulls (2026-12-10)](archive/validation/2026-12-08-to-11.md#movement-in-pulls-2026-12-10)
- <a name="kroldok-battlegears-stacking-stamina-2026-12-10"></a>[Krol'dok Battlegear's stacking Stamina (2026-12-10)](archive/validation/2026-12-08-to-11.md#kroldok-battlegears-stacking-stamina-2026-12-10)
- <a name="combatant_info-at-boss-encounters-2026-12-09"></a>[COMBATANT_INFO at boss encounters (2026-12-09)](archive/validation/2026-12-08-to-11.md#combatant_info-at-boss-encounters-2026-12-09)
  - <a name="checked-against-known-values"></a>[Checked against known values](archive/validation/2026-12-08-to-11.md#checked-against-known-values)
  - <a name="hp-and-mana-bases-by-level"></a>[HP and mana bases by level](archive/validation/2026-12-08-to-11.md#hp-and-mana-bases-by-level)
  - <a name="not-verified"></a>[Not verified](archive/validation/2026-12-08-to-11.md#not-verified)
  - <a name="default-output-unchanged"></a>[Default output unchanged](archive/validation/2026-12-08-to-11.md#default-output-unchanged)
  - <a name="found-while-checking"></a>[Found while checking](archive/validation/2026-12-08-to-11.md#found-while-checking)
- <a name="environmental_damage-2026-12-09"></a>[ENVIRONMENTAL_DAMAGE (2026-12-09)](archive/validation/2026-12-08-to-11.md#environmental_damage-2026-12-09)
- <a name="december-tuning-in-the-archived-logs"></a>[December tuning in the archived logs](archive/validation/2026-12-08-to-11.md#december-tuning-in-the-archived-logs)
- <a name="zulfarrak-replay-on-9-december"></a>[Zul'Farrak replay on 9 December](archive/validation/2026-12-08-to-11.md#zulfarrak-replay-on-9-december)
- <a name="rotation-replay-of-the-9-december-zulfarrak-log"></a>[Rotation replay of the 9 December Zul'Farrak log](archive/validation/2026-12-08-to-11.md#rotation-replay-of-the-9-december-zulfarrak-log)
- <a name="redoubt-procs-on-every-swing-2026-12-10"></a>[Redoubt procs on every swing (2026-12-10)](archive/validation/2026-12-08-to-11.md#redoubt-procs-on-every-swing-2026-12-10)
- <a name="resisted-magic-damage-2026-12-10"></a>[Resisted magic damage (2026-12-10)](archive/validation/2026-12-08-to-11.md#resisted-magic-damage-2026-12-10)
- <a name="reckoning-proc-chances-2026-12-10"></a>[Reckoning proc chances (2026-12-10)](archive/validation/2026-12-08-to-11.md#reckoning-proc-chances-2026-12-10)
- <a name="open-model-values-measured-from-the-logs-2026-12-11"></a>[Open model values measured from the logs (2026-12-11)](archive/validation/2026-12-08-to-11.md#open-model-values-measured-from-the-logs-2026-12-11)
  - <a name="armor-constant"></a>[Armor constant](archive/validation/2026-12-08-to-11.md#armor-constant)
  - <a name="holy-strike"></a>[Holy Strike](archive/validation/2026-12-08-to-11.md#holy-strike)
  - <a name="judgement-of-the-crusader-per-ability"></a>[Judgement of the Crusader, per ability](archive/validation/2026-12-08-to-11.md#judgement-of-the-crusader-per-ability)
  - <a name="iron-creed-and-improved-righteous-fury"></a>[Iron Creed and Improved Righteous Fury](archive/validation/2026-12-08-to-11.md#iron-creed-and-improved-righteous-fury)
  - <a name="crits-consecration-and-healing-items"></a>[Crits, Consecration and healing items](archive/validation/2026-12-08-to-11.md#crits-consecration-and-healing-items)
  - <a name="not-in-the-logs"></a>[Not in the logs](archive/validation/2026-12-08-to-11.md#not-in-the-logs)
- <a name="pull-simulator-against-the-logs-2026-12-11"></a>[Pull simulator against the logs (2026-12-11)](archive/validation/2026-12-08-to-11.md#pull-simulator-against-the-logs-2026-12-11)
  - <a name="rules-measured-for-the-simulator"></a>[Rules measured for the simulator](archive/validation/2026-12-08-to-11.md#rules-measured-for-the-simulator)
  - <a name="zulfarrak"></a>[Zul'Farrak](archive/validation/2026-12-08-to-11.md#zulfarrak)
  - <a name="wailing-caverns"></a>[Wailing Caverns](archive/validation/2026-12-08-to-11.md#wailing-caverns)
  - <a name="open"></a>[Open](archive/validation/2026-12-08-to-11.md#open)
- <a name="blocks-hidden-by-a-full-absorb-2026-12-11"></a>[Blocks hidden by a full absorb (2026-12-11)](archive/validation/2026-12-08-to-11.md#blocks-hidden-by-a-full-absorb-2026-12-11)
- <a name="enemy-swings-from-behind-2026-12-11"></a>[Enemy swings from behind (2026-12-11)](archive/validation/2026-12-08-to-11.md#enemy-swings-from-behind-2026-12-11)
  - <a name="share-of-the-swings-from-behind"></a>[Share of the swings from behind](archive/validation/2026-12-08-to-11.md#share-of-the-swings-from-behind)
  - <a name="block-bonuses-against-attackers-in-front"></a>[Block bonuses against attackers in front](archive/validation/2026-12-08-to-11.md#block-bonuses-against-attackers-in-front)
  - <a name="dodge-parry-and-miss-against-the-character-sheet"></a>[Dodge, parry and miss against the character sheet](archive/validation/2026-12-08-to-11.md#dodge-parry-and-miss-against-the-character-sheet)
  - <a name="effect-on-the-stat-weights"></a>[Effect on the stat weights](archive/validation/2026-12-08-to-11.md#effect-on-the-stat-weights)
- <a name="zulfarrak-rotation-groups-2026-12-13"></a>[Zul'Farrak rotation groups (2026-12-13)](archive/validation/2026-12-08-to-11.md#zulfarrak-rotation-groups-2026-12-13)
- <a name="creatures-with-the-neutral-reaction-bit-2026-12-11"></a>[Creatures with the neutral reaction bit (2026-12-11)](archive/validation/2026-12-08-to-11.md#creatures-with-the-neutral-reaction-bit-2026-12-11)
- <a name="warchiefs-blessing-and-the-global-cooldown-2026-12-11"></a>[Warchief's Blessing and the global cooldown (2026-12-11)](archive/validation/2026-12-08-to-11.md#warchiefs-blessing-and-the-global-cooldown-2026-12-11)
  - <a name="offline-replay-trial"></a>[Offline replay trial](archive/validation/2026-12-08-to-11.md#offline-replay-trial)
- <a name="wailing-caverns-mana-accounting-2026-12-11"></a>[Wailing Caverns mana accounting (2026-12-11)](archive/validation/2026-12-08-to-11.md#wailing-caverns-mana-accounting-2026-12-11)
  - <a name="passive-regeneration"></a>[Passive regeneration](archive/validation/2026-12-08-to-11.md#passive-regeneration)
  - <a name="shield-specialization"></a>[Shield Specialization](archive/validation/2026-12-08-to-11.md#shield-specialization)
  - <a name="timing-still-to-resolve"></a>[Timing still to resolve](archive/validation/2026-12-08-to-11.md#timing-still-to-resolve)
- <a name="pull-effect-timelines-2026-12-11"></a>[Pull effect timelines (2026-12-11)](archive/validation/2026-12-08-to-11.md#pull-effect-timelines-2026-12-11)
