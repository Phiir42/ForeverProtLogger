# What to wear and press while questing beside a priest

`research.duo_play` plays the activities you do outdoors: questing alone, and questing with one priest who attacks and heals.
It uses the routes, searches and reserve of [`solo_play`](solo-play.md) and adds a partner. It changes nothing in the game.
Run it on the desktop from the checkout root.

```powershell
.venv\Scripts\python -m research.duo_play --setups SETUPS.json --inputs EXPORT.json --sv SAVE.lua `
    --rotation RotationData.lua --only "duo quest" --sizes 1 2 3 4 5 --json OUT.json --out OUT.md
```

`SETUPS.json` holds what outdoor logs measured and stays on the PC. `research/tests/test_duo_play.py` shows its format: enemies
(ordinary, elite, demon), pauses between fights, the number of enemies in a fight, and one or more priests. Other studies can
call `duo_play.situations()` for the same characters, enemies and pauses.

## What the partner does

- Attacks your target with a steady damage a second, and every other enemy with a smaller one, from a few seconds after your
  first contact. Under 20% mana only the wand is left.
- Heals you by the rules of [`model/pull_healer.py`](../../model/pull_healer.py). A heal takes the time of an attack: each fight
  with a heal is played twice, the second time without the damage the first one says was missed.
- Pays for both from one pool of mana, which is carried from fight to fight. You both sit when either is under the line for
  drinking, until both are full.
- Heals you between fights when you are under your line for eating.

The reserve is checked twice, with the partner there and with the partner gone.

`--sizes` compares a number of enemies fought at once with the same enemies, 5 s apart, fought one after the other. Comparing
one enemy per pause with several per pause instead makes large pulls look far better than they are.

## Answers of 26 December 2026

Level 55, snapshot 347, simulated, with the enemies, pauses and priest measured in the Blasted Lands on 25 December. ± is two
standard errors of the random rolls. Pauses are two thirds of the time.

| Question, questing beside the priest | Fighting and sitting | All time |
|---|---:|---:|
| The solo order of the combat panel against its group order | 26.1 against 29.6 s | 44 against 42 fights an hour |
| Devotion Aura instead of Retribution | -2.4 ± 0.7% | -0.8 ± 0.2% |
| Consecration down to 0% mana instead of 40% | -10.6 ± 0.7% | -3.4 ± 0.2% |
| Seal of Righteousness instead of Fury | +3.4 ± 0.7% | +1.1 ± 0.2% |
| Chained Essence of Eranikus instead of the Jewel | +3.5 ± 0.7% | +1.1 ± 0.2% |
| Every pause 20 s instead of 41 s | | 77 against 54 fights an hour |

Righteousness leaves 24% health instead of 37% in the worst of 20 fights in which more enemies join and the priest is gone.
Might, Wisdom and Kings on you are within 1% of each other in time, and Kings leaves the most health.

| Enemies at once against in turn | 2 | 3 | 4 | 5 |
|---|---:|---:|---:|---:|
| With the priest, enemies an hour | +7 ± 4% | +14 ± 4% | +24 ± 4% | +29 ± 4% |
| Health left in the worst of 20 at once | 87% | 69% | 48% | 38% |
| Alone, enemies an hour | +4 ± 4% | +8 ± 3% | +8 ± 3% | -6 ± 3% |
| Health left in the worst of 20 at once | 77% | 50% | 24% | 0% |

### Beside another partner

The solo order against the group order, with made-up partners who never heal and never run out of mana, in the measured mix of
fights (240 routes a row). Partner: damage a second on your target and on each other enemy. The last column adds up, over all
enemies, the seconds in which one has more than 110% of your threat for the partner: group order, then solo order.

| Partner | Fighting and sitting saved | Seconds an enemy prefers the partner, a fight |
|---|---:|---:|
| The Shadow priest as logged, 96 and 28 | 11.8 ± 0.4% | 3.5, 0.4 |
| The same priest as a healer, 103 and 0 | 12.4 ± 0.4% | 0.05, 0.00 |
| 40 and 0 | 15.1 ± 0.6% | 0.04, 0.00 |
| 300 and 0 | 7.8 ± 0.4% | 0.5, 0.1 |
| 150 and 75 | 10.5 ± 0.5% | 9.7, 4.1 |
| 150 and 150 | 8.7 ± 0.3% | 16.8, 7.2 |

The health left is within 2% for every row. The solo order holds the other enemies better because the group order has no
Consecration below five enemies. Nobody ran a second tank, a partner whose crowd control breaks on damage, or two partners, so
the combat panel uses the solo order beside a priest only.

## What it can't tell

- **Nothing attacks the partner.** The report counts the seconds in which an enemy's threat for the partner is above 110% of
  yours. In the outdoor logs of 25 December 2026 a fifth of the enemies hit the priest at least once.
- **Large pulls look safer than they were.** Twelve fights of that evening, replayed with the casts you made, were 2 s too long
  (39.3 against 37.2 s) with the logged damage taken. With four or more enemies at once your lowest health came out at 72%
  against 57% in the log.
- The logs hold 15 fights of only the two of you, in one zone. The mix of fights, the pauses and the priest's damage by number
  of enemies rest on them.
- Enemies stay near your level, don't flee and don't control you. Your emergency buttons are left out and come on top.
- That Seal of Righteousness sets off your weapon enchant is an assumption, as in `solo_play`.
