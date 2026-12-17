# Combat log and simulator validation

<a name="parse_combatlogpy-vs-the-stat-weight-doc-2026-12-08"></a>

The latest comparisons appear first. The [archive index](#archive-index) lists earlier measurements by date.

- [16 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-16.md)
- [15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md)
- [14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md)
- [13 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md)
- [12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md)
- [8 to 11 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md)

## Classic melee damage, 17 December 2026

Source: the cmangos classic world database (classic-db `Full_DB/ClassicDB_1_12_1_z2815.sql.gz`), table
`creature_template`: mean of `MinMeleeDmg` and `MaxMeleeDmg` times `DamageMultiplier`, a swing. Compared with each
creature's median logged melee hit before armor (`raw`) in Chris's dungeon history of 7 November to 17 December 2026,
creatures with 3 or more logged pulls. Logged over classic hit, median and mean absolute deviation of the log ratio:

| Classic entry | Creatures | Levels | Logged over classic | Mean abs. log deviation |
|---|---:|---|---:|---:|
| Damage multiplier above 1 | 164 | 13 to 46 | 1.18 | 0.06 |
| Damage multiplier 1, swing time a whole number of tenths of a second | 55 | 17 to 48 | 1.17 | 0.26 |
| Damage multiplier 1, other swing times (1,325 to 1,710 ms) | 5 | 20 to 40 | 0.65 | 0.55 |

The ratio is the same in every level band (1.18 at 15 to 30, 30 to 40, 40 to 45 and 45 to 48) and for elite and
ordinary creatures; Uldaman's 14 elites give 1.20 with a deviation of 0.08 and Zul'Farrak's 4 give 1.19. The second
row is mostly Maraudon, whose classic entries repeat one damage range over many creatures (Celebrian Dryad at 45 and
Primordial Behemoth at 48 both 269 to 346); it is unbiased but spread. The five creatures of the third row swung every
2.0 s in the logs against their classic 1.3 to 1.7 s, so their entries are generated, not measured. Every Sunken
Temple creature but 11 of 51 has such a swing time (1,183 to 1,258 ms), so most of Sunken Temple keeps the template
hits. Bosses: 1.20 (27 under level 30, deviation 0.05), 1.16 (16 at 30 to 39, 0.08), 1.24 (23 at 40 and up, 0.18), against
0.23 for the dungeon trash hit times the classic ratio at 40 and up ("Boss melee", 16 December). Of the 8 creatures with
20 or more landed swings whose classic swing time is not a whole number of tenths, 7 swung every 2.0 to 2.3 s in the
logs (the Vilebranch trolls of the Hinterlands, 1,258 ms in the classic data, among them).

`upcoming_dungeons` now gives a projected creature that the enemy profiles have not measured its classic damage per
2.0 s swing times `CLASSIC_HIT` (1.18), when its classic swing time is a whole number of tenths
(`dungeon_spawn_build.measured_speed`; `melee` lines of `config/dungeon_spawns.txt`). Before, it took the hit of the
recorded enemy it replaced, grown by level, so every unmeasured creature of a dungeon hit like the template's mix.

Bosses of Forever's own dungeons over their dungeon's median elite trash hit (trash classed by health,
`non_elite`): Krol'dok Stronghold 2.11, 1.45, 1.81; The Drowned City 2.37, 2.45, 2.13, 1.82; Atal'Byzal 2.10; Alcaz
Prison 2.06, 2.43, 1.58, 3.08, 2.93. Median 2.1 (`FOREVER_BOSS_RATIO`), 2.10 over the 8 recorded before Alcaz Prison.
Before, such a boss kept the template boss's hit grown by level (Alcaz Prison held out: 424 to 608 against 466 to 906
logged; now 700).

Ordinary share of Forever's own dungeons (bosses left out): Alcaz Prison 0.00 (191 enemies), Atal'Byzal 0.00 (40),
Krol'dok Stronghold 0.13 (454), The Drowned City 0.31 (412), pooled 0.17 (`FOREVER_ORDINARY`). The projection of a
dungeon without classic placements aims at that share; before it kept the templates' 0.40. Template enemies from
classic dungeons outside the catalog (Scarlet Monastery, Razorfen Downs) are classed by their classic rank (`rank`
lines, every creature placed in a classic five-player dungeon) before the health rule.

Held-out first visits (`pipeline/holdout_trials.run_rows`, dungeon source only, advice only, 20 runs per shape,
template export Alcaz Prison snapshot 280, the installed RotationData.lua of 17 December, `TZ=America/New_York`,
`PYTHONHASHSEED=0`). Damage taken per second of the dungeon prediction against the log, before and after:

| Run | 2-4 attackers | 5+ attackers | Single boss |
|---|---|---|---|
| Uldaman, 5 December (9, 16, 5 own pulls) | -40.2% / -24.9% | -1.0% / +32.3% | -24.6% / -22.8% |
| Zul'Farrak, 8 December (1, 1, 1) | -20.7% / -31.6% | +24.6% / +13.6% | +79.6% / +47.8% |
| Maraudon, 14 December (25, 21, 3) | -25.5% / -15.2% | -5.6% / +3.2% | -1.3% / -7.9% |
| Alcaz Prison, 15 December (8, 10, 7) | -3.0% / -2.6% | -19.7% / -16.3% | -34.5% / -26.8% |

Over the bands with 5 or more own pulls, weighted by them: 2-4 attackers -24.4% to -14.9%, 5+ -7.0% (mean absolute
7.0%) to +9.0% (15.9%), single bosses -30.4% to -25.1%. Against the run's own pulls played with the same advice: 2-4
-19.9% to -9.5%, 5+ -9.6% to +5.7%, single bosses -31.2% to -26.0%. Classic hits alone moved 2-4 to -14.9% and 5+ to
+8.3%; the Forever share took Alcaz Prison's 5+ from -19.7% to -16.3%; the Forever boss ratio its bosses from -34.5% to
-26.8%.

Uldaman's 5+ pulls go from -1% to +32%. Before, two errors cancelled there: the templates of 5 December came from
dungeons 4 to 8 levels lower (Scarlet Monastery, Razorfen Downs, The Drowned City) and their hits grown by level ran
low, while the projection drew only from the catalog, which leaves out creatures under level 40: 52% of Uldaman's
classic placements are not in it (Cleft Scorpids, Stonevault Oracles and Rockchewers at 35 to 39), so the projected
packs are made of the dungeon's hardest creatures. Sunken Temple has 24% of its placements outside the catalog, 22 of
those 24 points Slime Maggots (ordinary, 45 to 46); Maraudon 28%; Blackrock Depths 32%, mostly Anvilrage Reservists.
The remaining single-boss error is the boss pulls' adds: Alcaz Prison's boss pulls had 4.8 adds alive 2.6 enemy
seconds a second against the projection's 3.6 and 1.9 (Overseer Wrex's waves of 17), which no catalog gives.

The accuracy benchmark's first-visit leg (the fixture's 7 Maraudon pulls of 5 or more attackers) moved from +3.1% to
+12.7% in damage taken. Its pulls take 8% less a second than the run's 21 pulls of that band (101 against 110 per
second), so the same prediction that moved from -5.6% to +3.2% on all 21 moved from +3.1% to +12.7% on the 7; the
baseline was updated.

## Mana bars from the classic unit class, 17 December 2026

Source: the cmangos classic world database (classic-db `Full_DB/ClassicDB_1_12_1_z2815.sql.gz`), table
`creature_template`, column `UnitClass`; and the power type of every logged enemy kind in Chris's
`inputs/auto/enemy-kinds.json` (12-17 16:24 local, the advanced log field read by `enemy_observations`).

A classic creature of unit class 2 (paladin) or 8 (mage) has a mana bar and one of class 1 (warrior) or 4 (rogue) has
none. Of the 485 logged kinds with a power type and a classic template, all 485 agree with that rule (mana on 0 and
class 2 or 8, or no mana on 1 and class 1 or 4); the 62 of them in the dungeon catalog agree too. So
`config/dungeon_mana.txt` (written by `pipeline/dungeon_mana_build.py`) lists the catalog creatures with a mana bar,
and the dungeon tips use it for enemies without a kind profile, which covers every projected dungeon. Sunken Temple
gets 21 such creatures, among them Atal'ai Witch Doctor, Atal'ai High Priest, Atal'ai Deathwalker, Nightmare Wyrmkin
and Hakkari Frostwing.

## Spawn counts in projected dungeons, 17 December 2026

Source: the cmangos classic world database (classic-db `Full_DB/ClassicDB_1_12_1_z2815.sql.gz`), tables
`creature`, `creature_spawn_entry`, `spawn_group_spawn`, `spawn_group_entry` and `creature_template`, read by
`pipeline/dungeon_spawn_build.py` into `config/dungeon_spawns.txt`. Compared with Chris's dungeon history of
7 November to 17 December 2026 (`inputs/auto/dungeon-history.json`, 42 sessions).

Which creature is pulled. Mean log-likelihood per pulled catalog creature (elite trash and listed ordinary
creatures) of the recorded enemies under an equal draw and under a draw by placements (half a placement added to
each creature):

| Dungeon | Catalog enemies pulled | Equal draw | By placements |
|---|---:|---:|---:|
| Zul'Farrak | 65 | -2.94 | -1.58 |
| Uldaman | 143 | -2.77 | -2.42 |
| Maraudon | 389 | -3.00 | -3.36 |

Maraudon is worse by placements because of Theradrim Shardlings (63 pulled, summoned by Theradrim Guardians, never
placed) and Spewed Larva; the projection draws template adds from placed ordinary creatures, so a summoned add
becomes a Deep Borer.

Share of ordinary enemies. The share of ordinary creatures among a dungeon's placements, critters and creatures
below the first quartile of its elites' lowest levels less 3 left out (`dungeon_spawn_build.ordinary_share`),
against the ordinary share of the enemies Chris pulled there (by the creatures' classic rank, bosses left out):

| Dungeon | Placements | Pulled | Enemies pulled |
|---|---:|---:|---:|
| Zul'Farrak | 0.26 | 0.33 | 98 |
| Uldaman | 0.51 | 0.51 | 297 |
| Maraudon | 0.45 | 0.45 | 554 |
| Scarlet Monastery | 0.13 | 0.11 | 530 |
| Razorfen Downs | 0.43 | 0.54 | 498 |
| Gnomeregan | 0.40 | 0.46 | 447 |
| The Deadmines | 0.38 | 0.40 | 182 |
| Razorfen Kraul | 0.01 | 0.08 | 205 |
| Blackfathom Deeps | 0.00 | 0.10 | 213 |

The catalog rule it replaces (listed ordinary kinds times 1.3, never below the templates' share) gave Maraudon 0.13
and so kept the templates' mix.

How the share is spread over pull sizes. Left out one dungeon at a time, with the pooled band shares of the other
eight as templates and the dungeon's own pulled share as the target, the mean error of the 2-4 and 5+ band shares
(weighted by enemies) was 0.038 for `mix`'s common odds factor, 0.083 for converting only in 5+ pulls, and 0.108 to
0.19 for band shares read from spawn packs (placements within 10 to 20 yards joined into packs). `mix` keeps the odds
factor. Its largest miss is Maraudon's 2-4 pulls: 0.22 predicted against 0.07 pulled.

Held-out first visits (`pipeline/holdout_runs.py`, 20 runs per pull, template export Alcaz Prison snapshot 280,
the installed RotationData.lua of 17 December, `TZ=America/New_York`, `PYTHONHASHSEED=0`). Damage taken per second
of the dungeon prediction against the log, before and after:

| Run | 2-4 attackers | 5+ attackers | Single boss |
|---|---|---|---|
| Uldaman, 5 December (11, 24, 8 log pulls) | -42% / -40% | -7% / -1% | -25% / -25% |
| Zul'Farrak, 8 December (4, 9, 1 log pulls) | -22% / -21% | +23% / +24% | +69% / +62% |
| Maraudon, 14 December (29, 36, 8 log pulls) | -18% / -26% | +1% / -5% | -23% / -25% |

Over the runs with 5 or more replayable pulls in a band (the report's summary, which counts Krol'dok Stronghold's
second visit in the 2-4 and 5+ rows through its earlier pulls), the dungeon prediction against the log moved from
-21.2% to -24.9% on 2-4 pulls, from -2.0% (mean absolute 2.5%) to -2.7% (2.7%) on 5+ and from -25.3% to -24.6% on
single bosses; against the run's own pulls played with the same advice, from -14.4% to -18.6% on 2-4 and from a mean
absolute 6.4% to 5.7% on 5+. The accuracy benchmark's Maraudon first-visit leg moved from +10.0% to +3.1% in damage
taken and from -7.3 to -5.7 points in lowest health.

Uldaman's 2-4 error comes from the templates: before 5 December no catalog creature had a measured health, so
`non_elite` treated every template enemy as elite and ordinary-sized hits took elite places (projected 2-4 hit
before armor 161 against 243 in the log). With elites measured in later dungeons that no longer happens.

## The healer under attack, 17 December 2026

Measured on the scanned rows of 7 November to 17 December 2026 (`pipeline/incoming_healing.py` rows with
`party_hits`). A pull counts as attacked when enemies dealt the healer at least 0.6 of your maximum
health during the fight (`HEALER_ATTACKED`).

How often: 7 of 41 healed pulls of 13 or more attackers, 6 of 961 smaller ones
(`ATTACKED_CHANCE` = 0.17 from 13 enemies, 0.0062 below).

What it changes: in every half second with your missing health at 40% or more, the healer started a heal
on you within the next second in 0.092 of 642 samples on the 12 attacked pulls healed by one healer,
against 0.180 of 6,918 samples on the others, a ratio of 0.51 (`ATTACKED_SHARE`). Before 14 December the
ratio was 0.54 (9 pulls), after it 0.31 (3 pulls). The lower rate held through the whole pull, not only
in the seconds after a hit on the healer, so the model applies it to the whole pull: each direct heal the
healer decides on reaches you with chance 0.51, and otherwise it casts elsewhere for the same time.

Healer replay with the recorded attacks (same command and runs as the next section):

| Pulls | Lowest health, log | Model | Model minus log | Mean abs. error | Log inside 5th to 95th | Deaths, log | Deaths, model |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1 attacker (103) | 76.1 | 76.7 | +0.6 | 4.6 | 88% | 2 | 0.9 |
| 2-4 attackers (430) | 73.0 | 72.4 | -0.5 | 6.1 | 88% | 1 | 0.4 |
| 5+ attackers (469) | 61.4 | 60.0 | -1.3 | 8.1 | 92% | 6 | 6.3 |
| 13+ attackers (41) | 49.1 | 51.1 | +2.0 | 12.6 | 95% | 3 | 1.5 |
| healer attacked (13) | 27.2 | 22.6 | -4.6 | 23.4 | 92% | 5 | 3.7 |
| healer not attacked (989) | 68.4 | 67.6 | -0.7 | 6.7 | 90% | 4 | 4.0 |
| all (1002) | 67.9 | 67.1 | -0.8 | 6.9 | 90% | 9 | 7.7 |

Expected deaths rise from 4.2 to 7.7 against 9 logged, inside the 1.5x target, and the 13+ attacker
bias falls from +5.0 to +2.0 points. Pulls without an attack are unchanged.

Held out (share and chance fitted on pulls before 14 December, 0.54; healer replay of the later pulls with
the recorded attacks): Alcaz Prison 6.33 to 5.94 points mean absolute error, Maraudon of 16 December 8.59
to 7.93.

Full replay (`pull_sim_report.py --validate`, snapshot 275, 150 runs, TZ America/New_York, attacks read from
the log's trace): Alcaz Prison 7.96 to 6.95 points (bias +2.61 to +1.60); pulls 101 and 102, at 2.6% and
3.4% in the log, are now inside the simulated 5th to 95th percentiles (were 20% to 53% and 16% to 64%).
Maraudon of 16 December stays at 3.63 on its 13 compared pulls; its pull 21, at 0 in the log and left out
of the comparison for lack of an opening reading, moves from a simulated mean of 52.7% (5th percentile
34.2%) to 42.3% (17.5%). The accuracy benchmark moved by at most 0.06 points.

When no recording says whether the healer was attacked (first visits, advice and gear runs), each run
draws it from `ATTACKED_CHANCE` by the number of enemies.

## Healer replays by pull size and attacks on the healer, 17 December 2026

`pipeline/incoming_healing.py --report rows/*.json --calibration --since 2026-11-01` over the 41 logs of
7 November to 17 December 2026: 1,002 pulls with a group healer, recorded damage on you and heals from
anyone but the healer fixed, the healer modeled by `healer_on` (the shipped fit), 200 runs per pull.
Lowest health is read at the log's readings. Damage on the healer is the enemy damage on that player
during the fight, as a share of your maximum health.

| Pulls | Lowest health, log | Model | Model minus log | Mean abs. error | Log inside 5th to 95th | Deaths, log | Deaths, model |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1 attacker (103) | 76.1 | 76.8 | +0.6 | 4.7 | 88% | 2 | 0.9 |
| 2-4 attackers (430) | 73.0 | 72.4 | -0.5 | 6.1 | 88% | 1 | 0.4 |
| 5+ attackers (469) | 61.4 | 60.7 | -0.7 | 8.0 | 91% | 6 | 2.9 |
| 13+ attackers (41) | 49.1 | 54.1 | +5.0 | 13.6 | 88% | 3 | 0.3 |
| healer attacked (13) | 27.2 | 46.3 | +19.1 | 19.8 | 69% | 5 | 0.2 |
| healer not attacked (989) | 68.4 | 67.6 | -0.7 | 6.7 | 90% | 4 | 4.0 |
| all (1002) | 67.9 | 67.4 | -0.5 | 6.8 | 90% | 9 | 4.2 |

The replay is calibrated except where enemies attacked the healer. In those 13 pulls the healer
healed herself and others for stretches of 10 to 20 seconds and cast few or no heals on you (Maraudon
of 16 December pull 21: 762 on you and 6,140 on others while she took 7,121; Alcaz Prison 101 and 102:
3,550 and 3,390 taken). Five of the nine logged deaths came from them. The 0.6 cut is a bin edge:
the bins below it (0, under 0.1, 0.1 to 0.3, 0.3 to 0.6) had 4 deaths against 4.2 expected and mean
differences from -1.0 to +0.5 points.

Mean absolute error near 6.8 points matches the model's own spread: one recorded pull is one draw of
the healer's timing. Three changes each moved it by less than 0.3 points and were left out.

- A pause after each direct heal, drawn from an exponential distribution. With missing health of 45%
  or more when a heal landed, the log's next heal came a median 3.7 s later (75th percentile 6.1 s,
  167 December pulls) against 2.5 s in the model; a 2 s mean pause matched that and removed the
  +14 point bias on pulls taking 4% of your health per second or more. Over all 1,002 pulls it raised
  expected deaths from 4.2 to 20.0 against 9 logged. In the full replay (`pull_sim_report.py
  --validate`, snapshot 275, 150 runs, TZ America/New_York) Alcaz Prison went from 7.96 to 9.04 points
  and Maraudon of 16 December stayed at 3.63.
- Narrowing the healer's threshold quantiles toward their median by 0.7 or 0.5: no change in error,
  and the log fell outside the 5th to 95th percentiles more often.
- Capping the threshold at its 95th, 90th, 85th or 80th percentile: error within 0.1 points.
- Holding new heals on you while the healer took damage in the last 3 to 10 s, using the recorded
  hits on her: either too weak on the 13 attacked pulls or it added deaths to the others (8 s and
  5% of your health: 14.8 expected against 4 on the pulls where she was not attacked).

The full replays on this setup give 7.96 points on 31 Alcaz Prison pulls and 3.63 on 13 Maraudon pulls of
16 December (Windows Eastern time gave 8.28 and 4.07 on 30 and 11 pulls).

## Mob identity reads in Ragefire Chasm, 17 December 2026

Source: Chris's save after a Ragefire Chasm run at level 52 on addon 0.5.144 (`workarounds.targets_instance`, 30
out-of-combat target reads, and `combat_instance` and `events_instance` for the last pull), matched by time to the
combat log `WoWCombatLog-121726_093733.txt`. Each read was matched to the mob Chris hit next.

| Read | Inside the instance | Use |
| --- | --- | --- |
| `UnitLevel`, `UnitClassification`, `UnitAffectingCombat` | plain, 30 of 30 | already used |
| `UnitPowerType` | plain, 30 of 30 | dungeon tips list the mana-bar kinds |
| `C_Spell.IsSpellInRange(Exorcism)` | plain true/false on 3 of 3 Voidwalker Minion reads (Demon), nil on the other 27 | Exorcism and Holy Wrath fallback |
| `C_Spell.IsSpellInRange(Turn Undead)` | nil on all 30 (no Undead in the dungeon) | none until an Undead read |
| `C_Spell.IsSpellInRange(Hammer of Wrath)` | plain on 7 reads, nil on 23 | none |
| `UnitIsBossMob`, `UnitIsLieutenant` | plain, false on all reads including both bosses | not a boss flag here |
| `UnitCreatureFamily` | nil on 27, secret on the 3 Voidwalker Minions | none |
| name, GUID, creature type, class, sex, max health, max power | secret | none |
| `C_Map.GetBestMapForUnit`, `UnitPosition`, `GetSubZoneText` | nil, nil, empty | position matching cannot run live |
| `GetRaidTargetIndex` | nil; no markers were set | untested |
| `UnitCastingInfo`, `UNIT_SPELLCAST_START` on plates | nil, 0; the last pull had no enemy casts | untested |
| Holy Strike range in combat (`events_instance.reach`) | plain, flipped 8 times in a 35 s pull | fleeing cue still needs a fleeing mob |
| `C_Spell.IsSpellUsable(Hammer of Wrath)` in combat | plain, flipped true at 23, 26 and 30 s | target below 20% is readable |

Power types agree with the log's advanced fields (index 10: 0 mana, 1 rage) for every kind: mana on Searing Blade
Cultist (9 units), Ragefire Shaman (6), Searing Blade Warlock (2) and Jergosh; rage on Ragefire Trogg (10), Searing
Blade Enforcer (9), Earthborer (9), Molten Elemental (2), Voidwalker Minion and Taragaman.

Exorcism's range answer is nil for a target the spell cannot hit. On 3 of the 27 nil reads Hammer of Wrath, also a
30 yard spell, answered plainly, so distance does not explain the nil. Taragaman the Hungerer is a Demon in Classic,
but his Exorcism answer was nil and Wowhead's Forever page lists no type; he died in 7 s and was not hit by Exorcism
or Holy Wrath, so the log cannot settle it. A wrong nil leaves Exorcism out, the same as before this change.

## Inferring a full opening from the first swing, 17 December 2026

A stale pre-pull reading excludes a pull from the main lowest-health comparison. For a separate check, match
the first hostile swing at time zero with the first player health reading on its landed copy. Require the
same source and damage suffix within 25 ms (LANDED_DELAY_MS), no other intervening hit or heal, no killing
blow, and positive damage plus remaining HP exactly equal to maximum HP.

Across 41 local logs, 129 opening swings had a matched copy, a feasible reconstructed opening and a known
opening at most one second old. Of 75 inferred full starts, 74 matched exactly and one differed by 9 of
2,762 HP. Across all 129, three differed by at least one percentage point. Only use full starts in this check.

Snapshot 275 historical builds, modeled healer, recorded casts and timings, 150 trials per pull from seed zero.
These are the four extra checks outside the main sample. A native death with a killing hit counts as zero
even when the landed copy falls just after the last hostile event.

| Pull | Opening HP | Lowest recorded | Mean simulated |
|---|---:|---:|---:|
| Alcaz Prison 79 | 5,722 | 64.0% | 69.9% |
| Maraudon 18 | 5,842 | 89.4% | 89.6% |
| Maraudon 19 | 5,842 | 83.0% | 80.6% |
| Maraudon 21 | 5,842 | 0.0% | 52.9% |

The previous reading on Maraudon 21 was 32.326 seconds old. The first swing dealt 42 and its landed copy
showed 5,800 of 5,842 HP. The separate check exposes a large error missing from the main sample.
It changes neither the original comparison nor any recommendation.

## Deaths in healer replays, 17 December 2026

Use the seven logs and 398 pulls below with 200 trials per pull. Fit on earlier logs only. Keep incoming
damage and other sources of healing fixed. Use the row index in each log times 200 as the first seed.
The matched readings occur after damage with a health reading and after heals from anyone except the modeled
healer. Most white swings have no reading on the damage line. The separate landed copy can show a lower value.

| Outcome | Logged pulls | Sum of replay probabilities |
|---|---:|---:|
| Matched minimum below 50% | 53 | 60.2 |
| Matched minimum below 25% | 9 | 8.5 |
| Health reached zero, including between readings | 4 | 1.23 |

The four pulls with zero health in the native parser also reached zero in the reconstruction after hits.
The Drowned City 71 reached zero in 147 of 200 trials, Alcaz 101 and 102 in four each and Maraudon 21 in
none. These few deaths do not support a universal correction. In Maraudon 21 the lowest matched reading
was about 4%, against a simulated mean of 56%. A swing at 36.555 s had 65 overkill. Its landed copy showed
zero health and UNIT_DIED followed at 36.593 s. By the lowest matched reading the healer had restored 6,140
health to others and 762 to the tank.

The healer restored more health to others than to the tank by the first matched minimum in 102 pulls.
Those include three of the 12 pulls where the model overestimated the minimum by more than 20 points.
An experimental replay delayed new healer decisions during logged mana-costing casts away from the tank,
except Prayer of Mending. Use the last matching cast start within CAST_MATCH_S through success, or one
healer global cooldown from success when no start matched. Leave casts in progress alone. This used
information unavailable to a prediction. It raised matched mean absolute error from 6.53 to 6.59 points,
and the expected count reaching zero from 1.23 to 1.41. Keep the current decisions. The remaining question
is when a healer stops casting on the tank for longer than a single cast.

## Time left after a pack drops to one enemy, 17 December 2026

The save written on 16 December at 23:23 local time held 16 dungeon recaps. All 16 reported plain plates,
an uncertain attacker count and secret mana. Only the peak and last counts were saved. The instance probe
counted five UNIT_DIED events in 38 seconds and identified the first as a player. An event alone cannot
establish an enemy death. A plate disappearing can also mean that the enemy went out of sight.

To test timing with perfect death observations, use the recorded deaths or killing blows in the level 52
history (rotation_cumulative.weigh and death_time). Keep trash packs with at least two enemies, all death
times known by one second after the recorded end, and all arrivals by the second-to-last death. Of 546
such packs, 496 had at least 20 earlier examples in the same band from earlier sessions. The minimum of 20
is a sample-size judgement. At the second-to-last death predict seconds until the last death. Absolute
errors are level weighted. Counts of errors around five seconds are unweighted.

| Estimate | 2 to 4 attackers (259) | 5 or more (237) | All (496) | Wrong side of 5 s |
|---|---:|---:|---:|---:|
| Earlier median duration minus elapsed time, at least zero | 5.24 | 9.74 | 7.76 | 254 |
| Earlier median time between the last two deaths | 2.74 | 2.15 | 2.41 | 178 |
| Elapsed time divided by deaths so far | 9.10 | 5.03 | 6.82 | 278 |

No last enemy lasted 40 seconds after the preceding death. This is the threshold for holding off Wisdom when
mana is hidden. Earlier packs' median time was more accurate than the kill rate, but real count changes could
not be replayed and the test measured no gain in survival or threat. Leave the live orders unchanged.

## How much lowest health varies within a pull, 17 December 2026

Snapshot 275 exports, Windows Eastern time. Leave TZ unset on this Windows host for log measurements.
Setting TZ to America/New_York under Windows Python 3.11 shifted local conversions by five hours and
changed the selected block snapshot on 13 of 36 Alcaz pulls. For refactor comparisons keep the same TZ
on both sides. These historical replays use recorded casts, enemy timings, opening health,
maximum health changes and a modeled healer. They do not predict an unseen pull. Only pulls with a modeled
healer and a comparable opening reading count. For each of 150 trials per pull (seeds 0 to 149), compare its
lowest health with the mean of the other 149. This estimates the typical absolute difference if a recorded
outcome followed the simulated distribution. It cannot establish how much error is unavoidable.

| Run | Pulls | Mean absolute error | Simulated variation | Mean prediction minus log | Below 5th / above 95th |
|---|---:|---:|---:|---:|---:|
| Alcaz Prison | 30 | 8.28 | 6.92 | +2.43 | 3 / 0 |
| Maraudon, 16 December | 11 | 4.07 | 5.52 | -2.02 | 0 / 0 |

All health differences are percentage points. Alcaz pulls 102, 101 and 109 were 40.5, 36.8 and 28.2 points
below their simulated means. Those three account for 42% of total absolute error. See the
[healer interruptions and mana use](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-16.md#the-healers-recent-heals).

A separate check used recorded damage and outside heals on 398 pulls from the seven December logs with
at least ten healed pulls. Each fit used only earlier logs, with 40 trials per pull. Shortening the healer's
damage lookback from three seconds to two with the other parameters fixed reduced mean absolute error at
matched readings from 6.59 to 6.48 points. Using the reconstructed minimum after hits gave 6.79 and 6.62.
In the full replays above the shorter lookback raised Alcaz error to 8.47 and reduced Maraudon error to 4.01.
It increased the mean fraction of healer mana spent in both runs. Keep three seconds. The validation report
does not change the survival score.

## Hammer of Wrath during flight, 17 December 2026

The simulator samples the six named rates in [the position study](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#cast-pushback-and-fleeing-enemies-15-december-2026)
once per enemy and trial. It skips generated swings at 10% health or less until healed above that threshold.
Recorded swing times already include flight. Bosses, unknown kinds and fixed departures are excluded.

None of the six kinds appeared in the nearest-level sample. The wider history had 27 complete reproducible
pulls with 90 matching enemies. These are simulated escapes, not individually confirmed runners. Snapshot 275,
level 52, recorded party damage, level weights, modeled healer, installed orders without Hammer versus Hammer
last only on a fleeing focus, 2.09 threat per unspent mana. Each of 12 paired blocks used 20 trials per pull,
starting at seed 8,000,000 with stride 2,000. Errors are standard errors across blocks.

| Pulls | Change in lowest health (points) | Net TPS change | Net TPS change if melee lost |
|---|---:|---:|---:|
| 10 with 2 to 4 attackers | -0.007 ± 0.002 | -0.25 ± 0.23 | +1.81 ± 0.32 |
| 15 with 5 or more | -0.100 ± 0.021 | -3.79 ± 0.27 | -2.52 ± 0.31 |
| 2 with a boss and adds | -0.109 ± 0.041 | -2.57 ± 0.53 | -2.49 ± 0.61 |

The last column assumes every fleeing target escapes white attacks and Holy Strike immediately. Only the
small packs gained net threat under that assumption. The actual time out of reach and the availability of
a plain range signal still need a dungeon save. No live change.

## Seal of the Crusader before the pull, 17 December 2026

During the 16 December Maraudon run the panel never showed Seal of the Crusader. Three things kept it out. Inside
a dungeon `R.canCrusade` looked up the target's lifetime by name, which the game hides there (every target GUID
and name in the run's 18 pull records was secret; only party members read plain). The in-combat seal plan needs
a time-to-death estimate from the target's health, which is secret in combat everywhere. And the order search
only tried Crusader cast in combat, at the cost of a global cooldown and the reseal of Fury.

`live_encounters.prepull_check` plays each band's installed order on its qualifying pulls twice: starting with
Seal of Fury up, and starting with Seal of the Crusader up, so the first Judgement puts Crusader's debuff on the
target and the order seals Fury again in combat. Eight seed blocks of four runs each, threat net of mana at 2.14
threat per mana (0.53 carried times Consecration's return on 2-4 attackers), Maraudon export at snapshot 272
(level 52), history of 16 December:

| Band | Pulls | Net threat per pull | Survival cost change |
|---|---|---|---|
| 1 attacker | 10 | +655 +/- 62 | -0.004 +/- 0.002 |
| 2-4 attackers | 37 | +773 +/- 37 | -0.013 +/- 0.004 |
| 5+ attackers | 34 | -281 +/- 96 | -0.004 +/- 0.004 |
| Pooled trash (`prepull_pick`) | 81 | +308 +/- 47 | -0.008 +/- 0.001 |
| Single boss | 13 | +1,377 +/- 192 | -0.051 +/- 0.010 |

Split at the median pull date (15 December 00:48), both halves pick Crusader for trash: +266 +/- 63 on 40 pulls
and +321 +/- 74 on 41. The same Crusader cast in combat instead (the order search's opener) loses on single
targets at every lifetime: -673 net threat per pull below 10 s, -585 at 10-15 s and -138 +/- 140 at 15-20 s on 91
single pulls of all levels; sealed before the pull those bins were -90, +57 and +314 +/- 95.

The addon cannot know a dungeon pull's size before it starts, so `prepull_pick` pools the trash bands by their
pull weights and RotationData's `prepull_seal` names Crusader only when the pooled gain is more than two standard
errors above zero and the survival cost does not rise by more than two. The boss band's check alone sets the boss
profile's opening seal (`rotation_data.event_opening`). The simulator does not charge either seal's cost before
the pull, so the panel keeps an active Fury rather than paying for a second seal (144 mana, about 310 threat at
the price above, more than the pooled trash gain).

## Boss order on the event simulator, 16 December 2026

By the owner's decision of 16 December, `live_encounters.refine` compares the Single boss order on the event
simulator as it does the pack sizes' orders, with one added candidate: the timed search's order without Seal of the
Crusader, played with Seal of Fury precast. Maraudon snapshot 216 (level 51): 98 boss pulls across 17 sessions,
21.1 weighted, 8 trials per shape in each of two batches.

The first run dropped Seal of the Crusader, which the owner questioned: an earlier check found the opener pays on
an enemy that lives 15 s or more. The cause was the simulator's rule, which reopened Crusader on every target
without its Judgement. 56% of the boss pulls by weight have adds (3.4 enemies on average), and there it cast
Crusader 3.7 times a pull, with a Seal of Fury after each. Split by pull, against the order without Crusader:

| Boss pulls | Crusader rule | Threat per second | Without Crusader | Extra mana |
|---|---|---:|---:|---:|
| Boss alone (weight 4.3, 27.7 s) | once | 366.4 | 318.1 | 210 |
| With adds (weight 5.5, 52 s) | on every target | 327.5 | 391.9 | 512 |
| With adds | once a pull | 382.6 | 391.9 | 195 |

The simulator now follows the owner's rule: Seal of the Crusader once a pull and only on the boss, judged there,
then Seal of Fury; on an add the seal changes to Fury without a Judgement of the Crusader
(`pull_rules.Priority.wants`, `Pull.crusader_target`). With it the comparison keeps the Crusader order in both
batches. Its removal table:

| Omitted | Damage taken | Seconds | Threat per second | Net threat per second | Mana spent |
|---|---:|---:|---:|---:|---:|
| None | 5448 | 40.27 | 380.8 | 336.5 | 746 |
| Seal of the Crusader | 5458 | 40.40 | 368.2 | 335.6 | 551 |
| Both Judgements | 5768 | 41.64 | 278.8 | 265.6 | 230 |
| Seal of Fury | 5863 | 41.62 | 287.4 | 276.2 | 196 |
| Holy Shield | 5916 | 41.72 | 272.9 | 253.2 | 343 |
| Holy Strike | 5632 | 40.69 | 329.5 | 290.5 | 664 |

Crusader adds 3.4% threat per second for 195 mana, so net of mana the two are tied, and the tie keeps the
incumbent. The checks that the pack sizes already ran now run on the boss order too: Hammer of Wrath leaves it
(paired net threat change -8.9 +/- 0.6 per second), Exorcism stays out (+6% net threat, within the 8% tolerance),
Hammer of Justice and Turn Undead stay out, and the aura is Retribution Aura (survival cost 1.015 against Devotion
Aura's 1.004, within the tolerance, with 14% more net threat). The Speed and Survival plans open with Crusader
(737 mana, 40.2 s, survival cost 0.984); Sustain drops it (535 mana, 40.3 s, 1.016). The pack sizes' orders and
plans are unchanged.

A check in `live_encounters.select` was also corrected. It kept the incumbent order whenever the incumbent missed
the safe rows by less than the survival tolerance, even when the incumbent was also more than the tolerance behind
on net threat. It now keeps the incumbent only when its net threat is within the tolerance of the best
(`survival_only_reversal`). On this snapshot no pack band changed.

## Holy Wrath, 16 December 2026

Holy Wrath rank 1 (spell 2812) is modeled from its WoW Forever spell data, since no cast is logged yet: 368 to 434
Holy damage plus 0.19 of spell power to every engaged Undead and Demon enemy, a 2 s stun on each, 2 s cast, 1 min
cooldown, 645 mana before talents. Its miss and crit follow Exorcism (Judgement's spell miss, 1.5 times on the
spell crit chance) and the stun follows Hammer of Justice's miss rate. As with Hammer of Wrath, nothing is dodged,
parried or blocked during the cast, hits set it back, and the cost and cooldown start at the end of the cast.

`live_encounters.holy_wrath_check` tries it first, early (before the first of Holy Strike, Consecration, Hammer of
Wrath and Exorcism) and last in each band's installed order, with every enemy typed Undead, Exorcism kept where its
own check put it, and the exorcism_choice rule (8% margin). Maraudon snapshot 217 (level 51, 76 Holy power, cost
taken as 580 for the 10% discount the saved Consecration rank 3 shows), 4 trials per pull with the group healer,
two seed blocks:

| Band | Pulls | Without: net TPS, taken | Best place | Its net TPS, taken | Verdict |
|---|---:|---|---|---|---|
| 1 attacker | 28 | 393 to 413, 637 to 641 | last | 357 to 371 (-9%), 635 to 641 | out |
| 2-4 attackers | 168 | 410 to 412, 3,700 to 3,732 | last | 439 to 440 (+7%), 3,753 to 3,779 (+1.3%) | out (under 8%) |
| 5+ attackers | 161 | 457 to 461, 7,774 to 7,776 | early | 478 (+4%), 7,888 to 7,927 (+1.7%) | out (under 8%) |

It casts about once per pull (60 s cooldown against 31 s and 48 s pulls) for 940 and 1,255 damage on 2-4 and 5+
pulls, against 1,220 mana spent per pull without it. The 2 s without avoidance cancels most of what the stun saves:
last on 5+ pulls raises damage taken by 4.6%, because it then comes at low health in long pulls. With these margins
the refresh leaves it out of every band. The first saved tooltip (snapshot 221) shows the full 645 mana (the 10%
discount is for instants only) and 393 to 460 damage; at that cost the gains are smaller still (2-4 last +6% net TPS,
5+ early +4%). The tooltip's cast time is hasted (1.7 s under Warchief's Blessing), so the model keeps the 2 s base
(HOLY_WRATH_CAST) and applies the sheet's haste itself; it enters when a later sheet (more Holy power, rank 2 at level 60) or logged
casts move it past the margin. The addon then adds it against Undead and Demon targets as it does Exorcism.

## Single boss plans on the event simulator, 16 December 2026

The Single boss Speed, Sustain and Survival plans now come from `live_encounters.event_plans` as the pack sizes'
do. Maraudon snapshot 216 (level 51): 98 boss pulls as 24 shapes, 4 runs each with the group healer, full mana,
measured per pull. The band's order is the timed search's boss order.

| Order | Shield reserve | Kill time (s) | Mana spent | Survival cost | Threat per second |
|---|---|---:|---:|---:|---:|
| Seal of the Crusader > Seal of Fury > Holy Shield > Holy Strike (band order) | no | 40.9 | 921 | 1.021 +/- 0.020 | 339 |
| Holy Shield > Seal of the Crusader > Seal of Fury > Holy Strike | no | 40.9 | 916 | 1.041 +/- 0.020 | 340 |
| band order > Consecration | no | 40.5 | 1339 | 1.012 +/- 0.017 | 382 |
| band order > Consecration | yes | 40.5 | 1310 | 1.008 +/- 0.017 | 383 |
| band order without Holy Strike | no | 41.3 | 876 | 1.083 +/- 0.021 | 293 |
| Seal of Fury > Consecration > Holy Strike > Holy Shield (old rate-model Speed and Sustain) | no | 39.9 | 1293 | 0.978 +/- 0.019 | 416 |
| the same | yes | 39.9 | 1259 | 0.967 +/- 0.022 | 421 |
| Seal of Fury > Holy Shield > Holy Strike > Consecration (old rate-model Survival) | no | 39.9 | 1250 | 1.006 +/- 0.016 | 420 |

Every kill time is within the 8% margin of the fastest, and every survival cost is within two standard errors of
the band order's, so all three objectives keep the band order: Speed, Sustain and Survival each spend 921 mana in
40.9 s, against the rate model's 1,979, 1,675 and 1,805 mana over its generic 33.5 s fight. The rows for the two
rate-model orders come from a separate run of the same cases and seed with those orders added
(`event_plans` includes them as candidates). Boss openings at 25, 50 and 75% mana were unchanged: no boss has two
replayed pulls at level 51, so `encounter_durations` lists none.

The Seal of Fury > Consecration order shows 23% more threat per second than the band order on the same pulls (421
against 339) with a survival cost that is not higher. The band order is the Threat objective's order and comes from
the timed search (`rotation_cumulative`), which the event simulator does not yet check for the boss band
(`live_encounters.refine` checks only Hammer of Wrath and Exorcism there).

A trial of the pack bands' order comparison (`live_encounters.compare`) on the same 98 boss pulls, with one added
variant that drops Seal of the Crusader, kept the boss order because its two batches of 8 trials per shape chose
different winners. Its removal table, on the same seed:

| Omitted | Damage taken | Seconds | Threat per second | Net threat per second | Mana spent |
|---|---:|---:|---:|---:|---:|
| None | 5602 | 40.84 | 340.9 | 287.0 | 922 |
| Seal of the Crusader | 5458 | 40.40 | 368.2 | 335.6 | 551 |
| Holy Strike | 5764 | 41.23 | 294.0 | 243.0 | 880 |
| Holy Shield | 5968 | 42.03 | 257.9 | 221.0 | 650 |

Opening with Seal of the Crusader costs 371 mana per boss pull and lowers threat on the event simulator, while the
timed search keeps it. The game still shows the timed search's boss order; which model decides the boss opener is
open in the [handoff](../workflow/HANDOFF.md).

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

## Archive index

### 15 December 2026

- <a name="alcaz-prison-projection-15-december-2026"></a>[Alcaz Prison projection, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#alcaz-prison-projection-15-december-2026)
- <a name="survival-cost-in-the-healers-mana-15-december-2026"></a>[Survival cost in the healer's mana, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#survival-cost-in-the-healers-mana-15-december-2026)
- <a name="weapon-procs-from-seal-of-fury-hits-15-december-2026"></a>[Weapon procs from Seal of Fury hits, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#weapon-procs-from-seal-of-fury-hits-15-december-2026)
- <a name="seal-of-light-seal-of-justice-and-blessing-of-sacrifice-15-december-2026"></a>[Seal of Light, Seal of Justice and Blessing of Sacrifice, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#seal-of-light-seal-of-justice-and-blessing-of-sacrifice-15-december-2026)
- <a name="reconstructed-weapon-timing-15-december-2026"></a>[Reconstructed weapon timing, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#reconstructed-weapon-timing-15-december-2026)
- <a name="paired-priority-trials-15-december-2026"></a>[Paired priority trials, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#paired-priority-trials-15-december-2026)
- <a name="weapon-formula-without-observed-hit-sizes-15-december-2026"></a>[Weapon formula without observed hit sizes, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#weapon-formula-without-observed-hit-sizes-15-december-2026)
- <a name="attack-power-by-equipped-item-15-december-2026"></a>[Attack power by equipped item, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#attack-power-by-equipped-item-15-december-2026)
- <a name="weapon-changes-during-maraudon-15-december-2026"></a>[Weapon changes during Maraudon, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#weapon-changes-during-maraudon-15-december-2026)
- <a name="crusader-melee-15-december-2026"></a>[Crusader melee, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#crusader-melee-15-december-2026)
- <a name="fully-absorbed-critical-swings-15-december-2026"></a>[Fully absorbed critical swings, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#fully-absorbed-critical-swings-15-december-2026)
- <a name="effect-of-party-heal-timing-on-self-heals-15-december-2026"></a>[Effect of party heal timing on self-heals, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#effect-of-party-heal-timing-on-self-heals-15-december-2026)
- <a name="gear-table-memory-15-december-2026"></a>[Gear table memory, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#gear-table-memory-15-december-2026)
- <a name="wisdom-with-paired-recovery-15-december-2026"></a>[Wisdom with paired recovery, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#wisdom-with-paired-recovery-15-december-2026)
- <a name="mana-carried-between-paired-trials-15-december-2026"></a>[Mana carried between paired trials, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#mana-carried-between-paired-trials-15-december-2026)
- <a name="target-reads-during-panel-updates-15-december-2026"></a>[Target reads during panel updates, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#target-reads-during-panel-updates-15-december-2026)
- <a name="redoubt-charges-identify-hidden-blocks-15-december-2026"></a>[Redoubt charges identify hidden blocks, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#redoubt-charges-identify-hidden-blocks-15-december-2026)
- <a name="talent-triggers-on-special-attacks-15-december-2026"></a>[Talent triggers on special attacks, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#talent-triggers-on-special-attacks-15-december-2026)
- <a name="block-responses-in-historical-replay-15-december-2026"></a>[Block responses in historical replay, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#block-responses-in-historical-replay-15-december-2026)
- <a name="priority-order-equivalence-15-december-2026"></a>[Priority order equivalence, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#priority-order-equivalence-15-december-2026)
- <a name="complete-sets-without-one-copy-15-december-2026"></a>[Complete sets without one copy, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#complete-sets-without-one-copy-15-december-2026)
- <a name="mana-before-post-combat-recovery-15-december-2026"></a>[Mana before post-combat recovery, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#mana-before-post-combat-recovery-15-december-2026)
- <a name="recovery-between-addon-pulls-15-december-2026"></a>[Recovery between addon pulls, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#recovery-between-addon-pulls-15-december-2026)
- <a name="event-setup-without-rate-calibration-15-december-2026"></a>[Event setup without rate calibration, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#event-setup-without-rate-calibration-15-december-2026)
- <a name="archived-mana-income-and-prices-15-december-2026"></a>[Archived mana income and prices, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#archived-mana-income-and-prices-15-december-2026)
- <a name="idle-action-bar-reads-15-december-2026"></a>[Idle action bar reads, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#idle-action-bar-reads-15-december-2026)
- <a name="boss-gear-scores-by-swing-school-15-december-2026"></a>[Boss gear scores by swing school, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#boss-gear-scores-by-swing-school-15-december-2026)
- <a name="elemental-swings-15-december-2026"></a>[Elemental swings, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#elemental-swings-15-december-2026)
- <a name="single-target-seal-grids-by-enemy-15-december-2026"></a>[Single-target seal grids by enemy, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#single-target-seal-grids-by-enemy-15-december-2026)
- <a name="seal-table-lookup-in-the-mock-15-december-2026"></a>[Seal table lookup in the mock, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#seal-table-lookup-in-the-mock-15-december-2026)
- <a name="timed-search-against-the-prior-implementation-15-december-2026"></a>[Timed search against the prior implementation, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#timed-search-against-the-prior-implementation-15-december-2026)
- <a name="mana-probe-work-in-the-mock-15-december-2026"></a>[Mana probe work in the mock, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#mana-probe-work-in-the-mock-15-december-2026)
- <a name="retribution-aura-against-enemy-abilities-15-december-2026"></a>[Retribution Aura against enemy abilities, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#retribution-aura-against-enemy-abilities-15-december-2026)
- <a name="target-guid-reads-in-the-mock-15-december-2026"></a>[Target GUID reads in the mock, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#target-guid-reads-in-the-mock-15-december-2026)
- <a name="affordability-through-pull-565-15-december-2026"></a>[Affordability through pull 565, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#affordability-through-pull-565-15-december-2026)
- <a name="replaying-power-word-shield-15-december-2026"></a>[Replaying Power Word: Shield, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#replaying-power-word-shield-15-december-2026)
- <a name="passive-mana-on-earth-warders-vest-15-december-2026"></a>[Passive mana on Earth Warder's Vest, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#passive-mana-on-earth-warders-vest-15-december-2026)
- <a name="hammer-of-wrath-after-an-objective-change-15-december-2026"></a>[Hammer of Wrath after an objective change, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#hammer-of-wrath-after-an-objective-change-15-december-2026)
- <a name="held-out-swings-in-mixed-packs-15-december-2026"></a>[Held-out swings in mixed packs, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#held-out-swings-in-mixed-packs-15-december-2026)
- <a name="power-word-shield-in-maraudon-15-december-2026"></a>[Power Word: Shield in Maraudon, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#power-word-shield-in-maraudon-15-december-2026)
- <a name="recorded-mana-returns-in-maraudon-15-december-2026"></a>[Recorded mana returns in Maraudon, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#recorded-mana-returns-in-maraudon-15-december-2026)
- <a name="mana-well-before-camp-expiration-15-december-2026"></a>[Mana Well before camp expiration, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#mana-well-before-camp-expiration-15-december-2026)
- <a name="precombat-buff-reads-in-the-mock-15-december-2026"></a>[Precombat buff reads in the mock, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#precombat-buff-reads-in-the-mock-15-december-2026)
- <a name="active-devotion-aura-in-the-comparison-15-december-2026"></a>[Active Devotion Aura in the comparison, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#active-devotion-aura-in-the-comparison-15-december-2026)
- <a name="resistance-auras-and-satchel-of-potions-15-december-2026"></a>[Resistance auras and Satchel of Potions, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#resistance-auras-and-satchel-of-potions-15-december-2026)
- <a name="devotion-aura-and-retribution-aura-15-december-2026"></a>[Devotion Aura and Retribution Aura, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#devotion-aura-and-retribution-aura-15-december-2026)
- <a name="crit-buffs-that-end-within-a-run-15-december-2026"></a>[Crit buffs that end within a run, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#crit-buffs-that-end-within-a-run-15-december-2026)
- <a name="crusader-opener-and-enemy-lifetimes-15-december-2026"></a>[Crusader opener and enemy lifetimes, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#crusader-opener-and-enemy-lifetimes-15-december-2026)
- <a name="banking-mana-with-seal-of-wisdom-15-december-2026"></a>[Banking mana with Seal of Wisdom, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#banking-mana-with-seal-of-wisdom-15-december-2026)
- <a name="cleanse-and-purify-15-december-2026"></a>[Cleanse and Purify, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#cleanse-and-purify-15-december-2026)
- <a name="wisdom-mana-returns-15-december-2026"></a>[Wisdom mana returns, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#wisdom-mana-returns-15-december-2026)
- <a name="defensive-cooldowns-and-self-heals-15-december-2026"></a>[Defensive cooldowns and self-heals, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#defensive-cooldowns-and-self-heals-15-december-2026)
- <a name="hammer-of-justice-and-turn-undead-15-december-2026"></a>[Hammer of Justice and Turn Undead, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#hammer-of-justice-and-turn-undead-15-december-2026)
- <a name="exorcisms-place-in-the-live-orders-15-december-2026"></a>[Exorcism's place in the live orders, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#exorcisms-place-in-the-live-orders-15-december-2026)
- <a name="cast-pushback-and-fleeing-enemies-15-december-2026"></a>[Cast pushback and fleeing enemies, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#cast-pushback-and-fleeing-enemies-15-december-2026)
- <a name="maraudon-against-its-projection-15-december-2026"></a>[Maraudon against its projection, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#maraudon-against-its-projection-15-december-2026)
- <a name="whole-runs-predicted-before-they-were-played-15-december-2026"></a>[Whole runs predicted before they were played, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#whole-runs-predicted-before-they-were-played-15-december-2026)
- <a name="first-visits-at-level-and-the-healers-prayer-of-mending-15-december-2026"></a>[First visits at level and the healer's Prayer of Mending, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#first-visits-at-level-and-the-healers-prayer-of-mending-15-december-2026)
- <a name="the-healers-renew-rate-15-december-2026"></a>[The healer's Renew rate, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#the-healers-renew-rate-15-december-2026)
- <a name="health-cue-thresholds-under-the-survival-cost-15-december-2026"></a>[Health cue thresholds under the survival cost, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#health-cue-thresholds-under-the-survival-cost-15-december-2026)
- <a name="talent-order-on-the-event-simulator-15-december-2026"></a>[Talent order on the event simulator, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#talent-order-on-the-event-simulator-15-december-2026)
- <a name="every-talent-and-the-guide-builds-on-the-event-simulator-15-december-2026"></a>[Every talent and the guide builds on the event simulator, 15 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-15.md#every-talent-and-the-guide-builds-on-the-event-simulator-15-december-2026)

### 14 December 2026

- <a name="the-advice-against-your-casts-14-december-2026"></a>[The advice against your casts, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#the-advice-against-your-casts-14-december-2026)
- <a name="auto-objective-switch-thresholds-14-december-2026"></a>[Auto objective switch thresholds, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#auto-objective-switch-thresholds-14-december-2026)
- <a name="level-rules-against-sessions-at-levels-19-to-48-14-december-2026"></a>[Level rules against sessions at levels 19 to 48, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#level-rules-against-sessions-at-levels-19-to-48-14-december-2026)
- <a name="enemy-crits-below-character-level-40-14-december-2026"></a>[Enemy crits below character level 40, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#enemy-crits-below-character-level-40-14-december-2026)
- <a name="replays-of-pulls-before-the-addon-recorded-14-december-2026"></a>[Replays of pulls before the addon recorded, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#replays-of-pulls-before-the-addon-recorded-14-december-2026)
- <a name="enemy-kinds-and-the-group-healer-on-the-older-pulls-14-december-2026"></a>[Enemy kinds and the group healer on the older pulls, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#enemy-kinds-and-the-group-healer-on-the-older-pulls-14-december-2026)
- <a name="swings-from-behind-per-pull-14-december-2026"></a>[Swings from behind, per pull, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#swings-from-behind-per-pull-14-december-2026)
- <a name="seal-of-fury-on-killing-swings-14-december-2026"></a>[Seal of Fury on killing swings, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#seal-of-fury-on-killing-swings-14-december-2026)
- <a name="replays-with-the-sheet-of-their-day-14-december-2026"></a>[Replays with the sheet of their day, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#replays-with-the-sheet-of-their-day-14-december-2026)
- <a name="crit-against-lower-level-enemies-14-december-2026"></a>[Crit against lower-level enemies, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#crit-against-lower-level-enemies-14-december-2026)
- <a name="projected-dungeons-14-december-2026"></a>[Projected dungeons, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#projected-dungeons-14-december-2026)
- <a name="touch-of-the-graves-heal-by-enemy-level-14-december-2026"></a>[Touch of the Grave's heal by enemy level, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#touch-of-the-graves-heal-by-enemy-level-14-december-2026)
- <a name="critical-strike-under-rallying-cry-14-december-2026"></a>[Critical strike under Rallying Cry, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#critical-strike-under-rallying-cry-14-december-2026)
- <a name="mana-on-death-and-lay-on-hands-14-december-2026"></a>[Mana on death and Lay on Hands, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#mana-on-death-and-lay-on-hands-14-december-2026)
- <a name="repeated-gear-checks-14-december-2026"></a>[Repeated gear checks, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#repeated-gear-checks-14-december-2026)
- <a name="full-absorbs-and-effects-after-enemy-death-14-december-2026"></a>[Full absorbs and effects after enemy death, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#full-absorbs-and-effects-after-enemy-death-14-december-2026)
- <a name="iron-creed-by-saved-rank-14-december-2026"></a>[Iron Creed by saved rank, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#iron-creed-by-saved-rank-14-december-2026)
- <a name="exorcism-14-december-2026"></a>[Exorcism, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#exorcism-14-december-2026)
- <a name="creature-type-coverage-14-december-2026"></a>[Creature type coverage, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#creature-type-coverage-14-december-2026)
- <a name="hammer-of-justice-14-december-2026"></a>[Hammer of Justice, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#hammer-of-justice-14-december-2026)
- <a name="rotation-panel-work-14-december-2026"></a>[Rotation panel work, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#rotation-panel-work-14-december-2026)
- <a name="large-pack-priority-14-december-2026"></a>[Large pack priority, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#large-pack-priority-14-december-2026)
- <a name="stamina-when-replacing-the-fifth-set-piece-14-december-2026"></a>[Stamina when replacing the fifth set piece, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#stamina-when-replacing-the-fifth-set-piece-14-december-2026)
- <a name="ogre-dominance-triggers-14-december-2026"></a>[Ogre Dominance triggers, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#ogre-dominance-triggers-14-december-2026)
- <a name="kroldok-resolve-cooldown-14-december-2026"></a>[Krol'dok Resolve cooldown, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#kroldok-resolve-cooldown-14-december-2026)
- <a name="delayed-defender-armor-readings-14-december-2026"></a>[Delayed defender armor readings, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#delayed-defender-armor-readings-14-december-2026)
- <a name="separating-enemy-attack-outcomes-from-mitigation-14-december-2026"></a>[Separating enemy attack outcomes from mitigation, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#separating-enemy-attack-outcomes-from-mitigation-14-december-2026)
- <a name="incoming-spells-that-open-a-pull-14-december-2026"></a>[Incoming spells that open a pull, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#incoming-spells-that-open-a-pull-14-december-2026)
- <a name="maximum-health-during-recorded-pulls-14-december-2026"></a>[Maximum health during recorded pulls, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#maximum-health-during-recorded-pulls-14-december-2026)
- <a name="recorded-self-healing-14-december-2026"></a>[Recorded self-healing, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#recorded-self-healing-14-december-2026)
- <a name="block-response-attribution-14-december-2026"></a>[Block response attribution, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#block-response-attribution-14-december-2026)
- <a name="direct-ending-mana-readings-14-december-2026"></a>[Direct ending mana readings, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#direct-ending-mana-readings-14-december-2026)
- <a name="righteous-fury-removal-during-a-pull-14-december-2026"></a>[Righteous Fury removal during a pull, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#righteous-fury-removal-during-a-pull-14-december-2026)
- <a name="spirit-regeneration-timing-14-december-2026"></a>[Spirit regeneration timing, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#spirit-regeneration-timing-14-december-2026)
- <a name="gear-and-pack-orders-on-lowest-health-14-december-2026"></a>[Gear and pack orders on lowest health, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#gear-and-pack-orders-on-lowest-health-14-december-2026)
- <a name="lowest-health-first-in-the-order-picks-14-december-2026"></a>[Lowest health first in the order picks, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#lowest-health-first-in-the-order-picks-14-december-2026)
- <a name="healing-received-from-the-group-14-december-2026"></a>[Healing received from the group, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#healing-received-from-the-group-14-december-2026)
  - <a name="the-healer-in-the-simulator"></a>[The healer in the simulator](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#the-healer-in-the-simulator)
- <a name="survival-scaled-by-the-danger-of-the-enemies-14-december-2026"></a>[Survival scaled by the danger of the enemies, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#survival-scaled-by-the-danger-of-the-enemies-14-december-2026)
- <a name="enemy-kinds-by-npc-id-14-december-2026"></a>[Enemy kinds by NPC ID, 14 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#enemy-kinds-by-npc-id-14-december-2026)
  - <a name="hit-size-and-swing-speed-differ-by-kind"></a>[Hit size and swing speed differ by kind](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#hit-size-and-swing-speed-differ-by-kind)
  - <a name="misses-and-crits-by-kind"></a>[Misses and crits by kind](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#misses-and-crits-by-kind)
  - <a name="in-the-simulator"></a>[In the simulator](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-14.md#in-the-simulator)

### 13 December 2026

- <a name="rotation-panel-cost-in-the-lua-mock-13-december-2026"></a>[Rotation panel cost in the Lua mock, 13 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#rotation-panel-cost-in-the-lua-mock-13-december-2026)
- <a name="enemy-miss-rates-in-held-out-sessions-13-december-2026"></a>[Enemy miss rates in held-out sessions, 13 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#enemy-miss-rates-in-held-out-sessions-13-december-2026)
- <a name="time-below-the-cheapest-paid-spell-cost-13-december-2026"></a>[Time below the cheapest paid spell cost, 13 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#time-below-the-cheapest-paid-spell-cost-13-december-2026)
- <a name="spell-ids-after-snapshot-trimming-13-december-2026"></a>[Spell IDs after snapshot trimming, 13 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#spell-ids-after-snapshot-trimming-13-december-2026)
- <a name="pack-gear-scores-from-the-event-simulation-13-december-2026"></a>[Pack gear scores from the event simulation, 13 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#pack-gear-scores-from-the-event-simulation-13-december-2026)
- <a name="survival-measured-as-log-time-to-die-or-as-health-lost-13-december-2026"></a>[Survival measured as log time to die or as health lost, 13 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#survival-measured-as-log-time-to-die-or-as-health-lost-13-december-2026)
- <a name="why-the-rate-model-and-the-event-simulation-value-stats-differently-13-december-2026"></a>[Why the rate model and the event simulation value stats differently, 13 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#why-the-rate-model-and-the-event-simulation-value-stats-differently-13-december-2026)
  - <a name="stability-across-seeds"></a>[Stability across seeds](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#stability-across-seeds)
- <a name="simulator-error-by-mechanic-and-group-13-december-2026"></a>[Simulator error by mechanic and group, 13 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#simulator-error-by-mechanic-and-group-13-december-2026)
  - <a name="dual-wielding-enemies"></a>[Dual wielding enemies](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#dual-wielding-enemies)
- <a name="touch-of-the-grave-and-hammer-of-wrath-13-december-2026"></a>[Touch of the Grave and Hammer of Wrath, 13 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#touch-of-the-grave-and-hammer-of-wrath-13-december-2026)
  - <a name="touch-of-the-grave"></a>[Touch of the Grave](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#touch-of-the-grave)
  - <a name="hammer-of-wrath"></a>[Hammer of Wrath](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#hammer-of-wrath)
  - <a name="recorded-pulls-with-both-effects-generated"></a>[Recorded pulls with both effects generated](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#recorded-pulls-with-both-effects-generated)
  - <a name="where-hammer-of-wrath-belongs-in-the-order"></a>[Where Hammer of Wrath belongs in the order](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#where-hammer-of-wrath-belongs-in-the-order)
- <a name="damage-and-death-timing-by-cause-13-december-2026"></a>[Damage and death timing by cause, 13 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#damage-and-death-timing-by-cause-13-december-2026)
  - <a name="all-dungeon-records"></a>[All dungeon records](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#all-dungeon-records)
  - <a name="recorded-character-and-casts"></a>[Recorded character and casts](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#recorded-character-and-casts)
  - <a name="extreme-armor-and-a-second-dungeon"></a>[Extreme armor and a second dungeon](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#extreme-armor-and-a-second-dungeon)
  - <a name="live-pack-table-checks"></a>[Live pack table checks](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#live-pack-table-checks)
- <a name="enemy-health-and-kill-timing-13-december-2026"></a>[Enemy health and kill timing, 13 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#enemy-health-and-kill-timing-13-december-2026)
  - <a name="recorded-events"></a>[Recorded events](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#recorded-events)
  - <a name="generated-player-damage"></a>[Generated player damage](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#generated-player-damage)
  - <a name="paired-gear-and-priority-trials"></a>[Paired gear and priority trials](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#paired-gear-and-priority-trials)
  - <a name="gear-and-cast-priorities-together"></a>[Gear and cast priorities together](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#gear-and-cast-priorities-together)
- <a name="shield-events-mana-and-joint-search-13-december-2026"></a>[Shield events, mana and joint search, 13 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#shield-events-mana-and-joint-search-13-december-2026)
  - <a name="shield-accounting"></a>[Shield accounting](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#shield-accounting)
  - <a name="replay-against-observed-damage"></a>[Replay against observed damage](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#replay-against-observed-damage)
  - <a name="mana-evidence"></a>[Mana evidence](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#mana-evidence)
  - <a name="joint-comparison"></a>[Joint comparison](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#joint-comparison)
- <a name="gear-and-replay-checks-13-december-2026"></a>[Gear and replay checks, 13 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#gear-and-replay-checks-13-december-2026)
  - <a name="item-stat-changes"></a>[Item stat changes](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#item-stat-changes)
  - <a name="crusader-and-melee-damage"></a>[Crusader and melee damage](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#crusader-and-melee-damage)
- <a name="ability-values-and-fight-conditions-behind-the-ability-orders-13-december-2026"></a>[Ability values and fight conditions behind the ability orders, 13 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#ability-values-and-fight-conditions-behind-the-ability-orders-13-december-2026)
- <a name="the-two-fight-engines-against-the-logs-and-the-report-sections-on-the-pull-simulator-13-december-2026"></a>[The two fight engines against the logs, and the report sections on the pull simulator, 13 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#the-two-fight-engines-against-the-logs-and-the-report-sections-on-the-pull-simulator-13-december-2026)
- <a name="talent-tools-compared-before-talent_optimizerpy-was-removed-13-december-2026"></a>[Talent tools compared before talent_optimizer.py was removed, 13 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#talent-tools-compared-before-talent_optimizerpy-was-removed-13-december-2026)
- <a name="mana-thresholds-and-swift-judgement-13-december-2026"></a>[Mana thresholds and Swift Judgement, 13 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#mana-thresholds-and-swift-judgement-13-december-2026)

### 12 December 2026

- <a name="selected-target-aggro-losses-12-december-2026"></a>[Selected target aggro losses, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#selected-target-aggro-losses-12-december-2026)
- <a name="threat-changes-between-samples-12-december-2026"></a>[Threat changes between samples, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#threat-changes-between-samples-12-december-2026)
- <a name="threat-recovery-with-hidden-amounts-12-december-2026"></a>[Threat recovery with hidden amounts, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#threat-recovery-with-hidden-amounts-12-december-2026)
- <a name="wisdom-hold-through-a-health-reset-12-december-2026"></a>[Wisdom hold through a health reset, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#wisdom-hold-through-a-health-reset-12-december-2026)
- <a name="wisdom-returns-near-the-mana-cap-12-december-2026"></a>[Wisdom returns near the mana cap, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#wisdom-returns-near-the-mana-cap-12-december-2026)
- <a name="consecration-first-tick-coverage-12-december-2026"></a>[Consecration first-tick coverage, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#consecration-first-tick-coverage-12-december-2026)
- <a name="consecration-and-multiple-judgements-of-wisdom-12-december-2026"></a>[Consecration and multiple Judgements of Wisdom, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#consecration-and-multiple-judgements-of-wisdom-12-december-2026)
- <a name="consecration-rank-on-paired-hints-12-december-2026"></a>[Consecration rank on paired hints, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#consecration-rank-on-paired-hints-12-december-2026)
- <a name="mana-for-adjacent-judgements-12-december-2026"></a>[Mana for adjacent Judgements, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#mana-for-adjacent-judgements-12-december-2026)
- <a name="holy-shield-reserve-after-reload-12-december-2026"></a>[Holy Shield reserve after reload, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#holy-shield-reserve-after-reload-12-december-2026)
- <a name="recovery-timing-across-a-full-schedule-12-december-2026"></a>[Recovery timing across a full schedule, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#recovery-timing-across-a-full-schedule-12-december-2026)
- <a name="mana-gap-before-holy-shield-12-december-2026"></a>[Mana gap before Holy Shield, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#mana-gap-before-holy-shield-12-december-2026)
- <a name="discounts-at-aura-interval-boundaries-12-december-2026"></a>[Discounts at aura interval boundaries, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#discounts-at-aura-interval-boundaries-12-december-2026)
- <a name="mana-and-duration-of-aura-intervals-12-december-2026"></a>[Mana and duration of aura intervals, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#mana-and-duration-of-aura-intervals-12-december-2026)
- <a name="trash-aura-scores-by-attacker-count-12-december-2026"></a>[Trash aura scores by attacker count, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#trash-aura-scores-by-attacker-count-12-december-2026)
- <a name="consecration-macro-border-12-december-2026"></a>[Consecration macro border, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#consecration-macro-border-12-december-2026)
- <a name="trash-attacker-overlap-12-december-2026"></a>[Trash attacker overlap, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#trash-attacker-overlap-12-december-2026)
- <a name="overlapping-attackers-12-december-2026"></a>[Overlapping attackers, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#overlapping-attackers-12-december-2026)
- <a name="combat-aura-selection-with-adds-12-december-2026"></a>[Combat aura selection with adds, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#combat-aura-selection-with-adds-12-december-2026)
- <a name="gear-scores-for-boss-pulls-with-adds-12-december-2026"></a>[Gear scores for boss pulls with adds, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#gear-scores-for-boss-pulls-with-adds-12-december-2026)
- <a name="single-boss-timing-samples-12-december-2026"></a>[Single-boss timing samples, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#single-boss-timing-samples-12-december-2026)
- <a name="remaining-attackers-after-a-boss-12-december-2026"></a>[Remaining attackers after a boss, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#remaining-attackers-after-a-boss-12-december-2026)
- <a name="instance-changes-and-named-bosses-12-december-2026"></a>[Instance changes and named bosses, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#instance-changes-and-named-bosses-12-december-2026)
- <a name="selecting-priorities-with-input-delays-12-december-2026"></a>[Selecting priorities with input delays, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#selecting-priorities-with-input-delays-12-december-2026)
- <a name="priority-cast-spacing-12-december-2026"></a>[Priority cast spacing, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#priority-cast-spacing-12-december-2026)
- <a name="native-cast-spacing-12-december-2026"></a>[Native cast spacing, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#native-cast-spacing-12-december-2026)
- <a name="paired-cast-observations-12-december-2026"></a>[Paired cast observations, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#paired-cast-observations-12-december-2026)
- <a name="paired-spell-priority-12-december-2026"></a>[Paired spell priority, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#paired-spell-priority-12-december-2026)
- <a name="paid-pairs-with-hidden-mana-12-december-2026"></a>[Paid pairs with hidden mana, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#paid-pairs-with-hidden-mana-12-december-2026)
- <a name="consecration-after-learning-a-rank-12-december-2026"></a>[Consecration after learning a rank, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#consecration-after-learning-a-rank-12-december-2026)
- <a name="consecration-shortcut-conflicts-12-december-2026"></a>[Consecration shortcut conflicts, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#consecration-shortcut-conflicts-12-december-2026)
- <a name="periodic-spirit-recovery-12-december-2026"></a>[Periodic spirit recovery, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#periodic-spirit-recovery-12-december-2026)
- <a name="mana-after-paid-casts-12-december-2026"></a>[Mana after paid casts, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#mana-after-paid-casts-12-december-2026)
- <a name="mana-readings-at-paid-casts-12-december-2026"></a>[Mana readings at paid casts, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#mana-readings-at-paid-casts-12-december-2026)
- <a name="recovery-around-five-seconds-12-december-2026"></a>[Recovery around five seconds, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#recovery-around-five-seconds-12-december-2026)
- <a name="timed-holy-shield-reserve-12-december-2026"></a>[Timed Holy Shield reserve, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#timed-holy-shield-reserve-12-december-2026)
- <a name="party-threat-forecasts-12-december-2026"></a>[Party threat forecasts, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#party-threat-forecasts-12-december-2026)
- <a name="consecration-hint-comparisons-12-december-2026"></a>[Consecration hint comparisons, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#consecration-hint-comparisons-12-december-2026)
- <a name="sustain-reserve-12-december-2026"></a>[Sustain reserve, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#sustain-reserve-12-december-2026)
- <a name="opening-mana-forecasts-12-december-2026"></a>[Opening mana forecasts, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#opening-mana-forecasts-12-december-2026)
- <a name="starting-mana-for-objectives-12-december-2026"></a>[Starting mana for objectives, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#starting-mana-for-objectives-12-december-2026)
- <a name="objective-plan-duration-12-december-2026"></a>[Objective plan duration, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#objective-plan-duration-12-december-2026)
- <a name="consecration-rank-changes-12-december-2026"></a>[Consecration rank changes, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#consecration-rank-changes-12-december-2026)
- <a name="alternative-iron-creed-timing-12-december-2026"></a>[Alternative Iron Creed timing, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#alternative-iron-creed-timing-12-december-2026)
- <a name="iron-creed-damage-by-attacker-12-december-2026"></a>[Iron Creed damage by attacker, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#iron-creed-damage-by-attacker-12-december-2026)
- <a name="iron-creed-timing-12-december-2026"></a>[Iron Creed timing, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#iron-creed-timing-12-december-2026)
- <a name="inspiration-armor-12-december-2026"></a>[Inspiration armor, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#inspiration-armor-12-december-2026)
- <a name="macro-hints-and-temporary-buffs-12-december-2026"></a>[Macro hints and temporary buffs, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#macro-hints-and-temporary-buffs-12-december-2026)
- <a name="well-fed-experience-bonus-12-december-2026"></a>[Well Fed experience bonus, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#well-fed-experience-bonus-12-december-2026)
- <a name="paying-for-a-missing-blessing-12-december-2026"></a>[Paying for a missing blessing, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#paying-for-a-missing-blessing-12-december-2026)
- <a name="blessing-comparisons-12-december-2026"></a>[Blessing comparisons, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#blessing-comparisons-12-december-2026)
- <a name="macro-spell-ids-12-december-2026"></a>[Macro spell IDs, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#macro-spell-ids-12-december-2026)
- <a name="spirit-recovery-sensitivity-12-december-2026"></a>[Spirit recovery sensitivity, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#spirit-recovery-sensitivity-12-december-2026)
- <a name="spell-affordability-and-expired-buffs-12-december-2026"></a>[Spell affordability and expired buffs, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#spell-affordability-and-expired-buffs-12-december-2026)
- <a name="action-binding-checks-12-december-2026"></a>[Action binding checks, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#action-binding-checks-12-december-2026)
- <a name="recovery-after-payment-12-december-2026"></a>[Recovery after payment, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#recovery-after-payment-12-december-2026)
- <a name="regeneration-between-payments-12-december-2026"></a>[Regeneration between payments, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#regeneration-between-payments-12-december-2026)
- <a name="holy-shield-exhaustion-and-refund-timing-12-december-2026"></a>[Holy Shield exhaustion and refund timing, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#holy-shield-exhaustion-and-refund-timing-12-december-2026)
- <a name="consecration-rank-comparisons-12-december-2026"></a>[Consecration rank comparisons, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#consecration-rank-comparisons-12-december-2026)
- <a name="holy-shield-reserve-checks-12-december-2026"></a>[Holy Shield reserve checks, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#holy-shield-reserve-checks-12-december-2026)
- <a name="pull-recap-and-macro-diagnostics-12-december-2026"></a>[Pull recap and macro diagnostics, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#pull-recap-and-macro-diagnostics-12-december-2026)
- <a name="stacking-stamina-and-timed-search-12-december-2026"></a>[Stacking Stamina and timed search, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#stacking-stamina-and-timed-search-12-december-2026)
- <a name="consecration-macro-button-12-december-2026"></a>[Consecration macro button, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#consecration-macro-button-12-december-2026)
- <a name="hammer-of-wrath-by-pull-haste-12-december-2026"></a>[Hammer of Wrath by pull haste, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#hammer-of-wrath-by-pull-haste-12-december-2026)
- <a name="combined-replay-and-opener-checks-12-december-2026"></a>[Combined replay and opener checks, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#combined-replay-and-opener-checks-12-december-2026)
- <a name="priority-timing-and-target-identity-12-december-2026"></a>[Priority timing and target identity, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#priority-timing-and-target-identity-12-december-2026)
- <a name="geilhast-encounter-times-12-december-2026"></a>[Geilhast encounter times, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#geilhast-encounter-times-12-december-2026)
- <a name="opening-mana-estimates-12-december-2026"></a>[Opening mana estimates, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#opening-mana-estimates-12-december-2026)
- <a name="consecration-ranks-12-december-2026"></a>[Consecration ranks, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#consecration-ranks-12-december-2026)
- <a name="aura-comparisons-12-december-2026"></a>[Aura comparisons, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#aura-comparisons-12-december-2026)
- <a name="mana-at-spell-completion-12-december-2026"></a>[Mana at spell completion, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#mana-at-spell-completion-12-december-2026)
- <a name="archive-and-dungeon-alternatives-12-december-2026"></a>[Archive and dungeon alternatives, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#archive-and-dungeon-alternatives-12-december-2026)
- <a name="consecutive-pulls-and-prediction-error-12-december-2026"></a>[Consecutive pulls and prediction error, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#consecutive-pulls-and-prediction-error-12-december-2026)
- <a name="adaptive-rotation-simulation-12-december-2026"></a>[Adaptive rotation simulation, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#adaptive-rotation-simulation-12-december-2026)
- <a name="defensive-effects-and-mana-audit-12-december-2026"></a>[Defensive effects and mana audit, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#defensive-effects-and-mana-audit-12-december-2026)
- <a name="advisor-duration-matches-12-december-2026"></a>[Advisor duration matches, 12 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#advisor-duration-matches-12-december-2026)

### 8 to 11 December 2026

- <a name="wisdom-prediction-check-11-december-2026"></a>[Wisdom prediction check, 11 December 2026](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#wisdom-prediction-check-11-december-2026)
- <a name="original-comparison"></a>[Original comparison](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#original-comparison)
- <a name="counts-that-dont-depend-on-pull-boundaries"></a>[Counts that don't depend on pull boundaries](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#counts-that-dont-depend-on-pull-boundaries)
- <a name="numbers-with-two-possible-definitions"></a>[Numbers with two possible definitions](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#numbers-with-two-possible-definitions)
- <a name="pull-level-numbers-depend-on-the-5-s-gap"></a>[Pull-level numbers (depend on the 5 s gap)](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#pull-level-numbers-depend-on-the-5-s-gap)
- <a name="spell-power-fits-non-crit-hits-base-amount-judgement-of-the-crusader-excluded"></a>[Spell-power fits (non-crit hits, base amount, Judgement of the Crusader excluded)](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#spell-power-fits-non-crit-hits-base-amount-judgement-of-the-crusader-excluded)
- <a name="found-while-validating"></a>[Found while validating](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#found-while-validating)
- <a name="movement-in-pulls-2026-12-10"></a>[Movement in pulls (2026-12-10)](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#movement-in-pulls-2026-12-10)
- <a name="kroldok-battlegears-stacking-stamina-2026-12-10"></a>[Krol'dok Battlegear's stacking Stamina (2026-12-10)](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#kroldok-battlegears-stacking-stamina-2026-12-10)
- <a name="combatant_info-at-boss-encounters-2026-12-09"></a>[COMBATANT_INFO at boss encounters (2026-12-09)](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#combatant_info-at-boss-encounters-2026-12-09)
  - <a name="checked-against-known-values"></a>[Checked against known values](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#checked-against-known-values)
  - <a name="hp-and-mana-bases-by-level"></a>[HP and mana bases by level](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#hp-and-mana-bases-by-level)
  - <a name="not-verified"></a>[Not verified](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#not-verified)
  - <a name="default-output-unchanged"></a>[Default output unchanged](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#default-output-unchanged)
  - <a name="found-while-checking"></a>[Found while checking](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#found-while-checking)
- <a name="environmental_damage-2026-12-09"></a>[ENVIRONMENTAL_DAMAGE (2026-12-09)](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#environmental_damage-2026-12-09)
- <a name="december-tuning-in-the-archived-logs"></a>[December tuning in the archived logs](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#december-tuning-in-the-archived-logs)
- <a name="zulfarrak-replay-on-9-december"></a>[Zul'Farrak replay on 9 December](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#zulfarrak-replay-on-9-december)
- <a name="rotation-replay-of-the-9-december-zulfarrak-log"></a>[Rotation replay of the 9 December Zul'Farrak log](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#rotation-replay-of-the-9-december-zulfarrak-log)
- <a name="redoubt-procs-on-every-swing-2026-12-10"></a>[Redoubt procs on every swing (2026-12-10)](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#redoubt-procs-on-every-swing-2026-12-10)
- <a name="resisted-magic-damage-2026-12-10"></a>[Resisted magic damage (2026-12-10)](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#resisted-magic-damage-2026-12-10)
- <a name="reckoning-proc-chances-2026-12-10"></a>[Reckoning proc chances (2026-12-10)](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#reckoning-proc-chances-2026-12-10)
- <a name="open-model-values-measured-from-the-logs-2026-12-11"></a>[Open model values measured from the logs (2026-12-11)](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#open-model-values-measured-from-the-logs-2026-12-11)
  - <a name="armor-constant"></a>[Armor constant](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#armor-constant)
  - <a name="holy-strike"></a>[Holy Strike](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#holy-strike)
  - <a name="judgement-of-the-crusader-per-ability"></a>[Judgement of the Crusader, per ability](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#judgement-of-the-crusader-per-ability)
  - <a name="iron-creed-and-improved-righteous-fury"></a>[Iron Creed and Improved Righteous Fury](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#iron-creed-and-improved-righteous-fury)
  - <a name="crits-consecration-and-healing-items"></a>[Crits, Consecration and healing items](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#crits-consecration-and-healing-items)
  - <a name="not-in-the-logs"></a>[Not in the logs](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#not-in-the-logs)
- <a name="pull-simulator-against-the-logs-2026-12-11"></a>[Pull simulator against the logs (2026-12-11)](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#pull-simulator-against-the-logs-2026-12-11)
  - <a name="rules-measured-for-the-simulator"></a>[Rules measured for the simulator](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#rules-measured-for-the-simulator)
  - <a name="zulfarrak"></a>[Zul'Farrak](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#zulfarrak)
  - <a name="wailing-caverns"></a>[Wailing Caverns](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#wailing-caverns)
  - <a name="open"></a>[Open](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#open)
- <a name="blocks-hidden-by-a-full-absorb-2026-12-11"></a>[Blocks hidden by a full absorb (2026-12-11)](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#blocks-hidden-by-a-full-absorb-2026-12-11)
- <a name="enemy-swings-from-behind-2026-12-11"></a>[Enemy swings from behind (2026-12-11)](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#enemy-swings-from-behind-2026-12-11)
  - <a name="share-of-the-swings-from-behind"></a>[Share of the swings from behind](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#share-of-the-swings-from-behind)
  - <a name="block-bonuses-against-attackers-in-front"></a>[Block bonuses against attackers in front](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#block-bonuses-against-attackers-in-front)
  - <a name="dodge-parry-and-miss-against-the-character-sheet"></a>[Dodge, parry and miss against the character sheet](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#dodge-parry-and-miss-against-the-character-sheet)
  - <a name="effect-on-the-stat-weights"></a>[Effect on the stat weights](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#effect-on-the-stat-weights)
- <a name="zulfarrak-rotation-groups-2026-12-13"></a>[Zul'Farrak rotation groups (2026-12-13)](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#zulfarrak-rotation-groups-2026-12-13)
- <a name="creatures-with-the-neutral-reaction-bit-2026-12-11"></a>[Creatures with the neutral reaction bit (2026-12-11)](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#creatures-with-the-neutral-reaction-bit-2026-12-11)
- <a name="warchiefs-blessing-and-the-global-cooldown-2026-12-11"></a>[Warchief's Blessing and the global cooldown (2026-12-11)](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#warchiefs-blessing-and-the-global-cooldown-2026-12-11)
  - <a name="offline-replay-trial"></a>[Offline replay trial](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#offline-replay-trial)
- <a name="wailing-caverns-mana-accounting-2026-12-11"></a>[Wailing Caverns mana accounting (2026-12-11)](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#wailing-caverns-mana-accounting-2026-12-11)
  - <a name="passive-regeneration"></a>[Passive regeneration](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#passive-regeneration)
  - <a name="shield-specialization"></a>[Shield Specialization](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#shield-specialization)
  - <a name="timing-still-to-resolve"></a>[Timing still to resolve](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#timing-still-to-resolve)
- <a name="pull-effect-timelines-2026-12-11"></a>[Pull effect timelines (2026-12-11)](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-08-to-11.md#pull-effect-timelines-2026-12-11)
