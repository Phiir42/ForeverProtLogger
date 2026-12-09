# parse_combatlog.py vs the stat-weight doc (2026-12-08)

The parser was run on the two logs the doc was calibrated on, and compared with the numbers in `model/forever-prot-stat-weights.md`. The doc's own parsing rules are unknown, so where the two disagree, both numbers are shown.

Commands:

```powershell
.venv\Scripts\python scripts\parse_combatlog.py "<Logs>\WoWCombatLog-120626_202402.txt" --zone "Krol'dok Stronghold" --since 2026-12-06T23:15 --until 2026-12-07T00:23 --summary --gap-sensitivity
.venv\Scripts\python scripts\parse_combatlog.py "<Logs>\WoWCombatLog-120526_232353.txt" --summary --gap-sensitivity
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
| Holy Strike | 0.43 per SP | not usable | not usable |

SP takes only 2–4 distinct values per log (group buffs), so these fits are only as good as that spread. Two fits need more work before the export script uses them:
- **Holy Strike** also scales with weapon damage, so a fit against SP alone is incomplete.
- **Consecration** ticks need to be limited to casts that hit at most 4 targets.

## Found while validating

- **Disarm:** mobs' Disarm (6713) makes your white swings unarmed, with a fixed raw amount of 58–68 and 2–8 damage. These swings had been counted as glancing blows. The parser now leaves them out and counts them separately.
- **No glancing blows in Krol'dok:** against level-41 mobs at level 46 there are none; Dec 5 had 9.3% against level-43 mobs.
- **Krol'dok white swing count:** 1,179 against the doc's 527, which may have been a single target or a shorter window. Miss and dodge rates agree in shape.
