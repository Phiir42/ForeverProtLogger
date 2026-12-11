# parse_combatlog.py vs the stat-weight doc (2026-12-08)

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
- 9 encounters overlap no pull: seven Kresh kills and two Relic Guardian kills during which no hostile exchange involved you. Their `pulls` is empty; their `combatant` is still read.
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

The comparison assumes Righteous Fury for both candidate and recorded cast schedules. Native aura changes and the addon's buffs show that it expired on pull #50 and was recast on #57. Measured threat on each enemy and the optimal taunt target still need matched threat samples. [Rotation workflow](../README.md#rotation-comparison)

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

## Blocks hidden by a full absorb (2026-12-11)

When Light's Fury absorbs all that is left of a blocked swing, the log writes `SWING_MISSED` with `ABSORB` and no
blocked amount. The shield spike and Holy Shield still answer the block, and Shield Specialization still refunds
mana. The pull simulator's reading of the 8 Dec Zul'Farrak log: 17 of the 39 swings absorbed in full had a Mithril
Shield Spike hit on the attacker within 0.12 s, which makes 227 blocks where the log shows 210, and 16 of 109 Shield
Specialization refunds had no block shown.

The parser counts such a swing as `block_absorbed`: a spike on the attacker within `pulls.spike_after_block_s`
(0.12 s) after a swing absorbed in full. One spike answers one block. A block the log shows, or a blocked special,
from the same attacker takes the spike first. The block rates by Holy Shield and Redoubt state, `blocks` and
`SPIKE_PER_BLOCK` include these blocks. Without a shield spike nothing marks them, and the swings stay
`absorb_full`. The Krol'dok Resolve healing per block keeps the blocks the log shows, because its heals are
paired with those.

The counts above are from the Forever client's log. The parser's rule is tested on made-up lines in the log's
layout and has not been run on the logs yet. The model's built-in `HS_BLOCK`, `REDOUBT` and `SPIKE_PER_BLOCK`
were pooled from the blocks the log shows.
