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
