# What to wear and press alone

`research.solo_play` compares ways to play and the gear you own for fights without a group. It looks for the plan that
wins the most fights an hour, with the time to recover mana and health counted, among plans that keep a reserve for
unexpected enemies. The tool changes nothing in the game. The combat panel has one solo order, written by hand from these
results into `RotationSolo.lua` (level 54), so a new report changes it only when someone edits that file.

Run it on the desktop from the checkout root.

```powershell
.venv\Scripts\python -m research.solo_play enemies (Get-ChildItem LOGFOLDER\*.txt)
.venv\Scripts\python -m research.solo_play advice --out inputs/solo-advice.md
```

The first command measures outdoor enemies in combat logs and writes `inputs/solo-enemies.json`. Repeat it only when new
outdoor logs should count, and leave out logs that a frozen experiment reserves. The second reads that file, the
newest whole export and the installed orders in `inputs/auto`, and the game's save. Run it again after a level, a talent
change or new gear. `--inputs`, `--sv` and `--rotation` name other files. `FPL_SIM_WORKERS` sets the number of processes.

| Flag | Meaning |
|---|---|
| `--pause 20 300` | seconds between two fights. Each value gets its own advice |
| `--sizes 1 2 3 4` | also compares fighting that many enemies at once with fighting them one after the other |
| `--drink`, `--food` | mana and health a second while you sit. The defaults are Moonberry Juice and Spotted Yellowtail |

With three pauses and six sizes it takes about an hour with four processes.

## What it plays

A route is twelve fights in a row that start rested. Mana, health and cooldowns carry over. One fight in four is
against 2 or 3 enemies, the others against one. You walk for the pause and recover as you do out of combat, and sit down
to eat and drink when mana or health is under the plan's line. Every plan meets the same enemies.

The enemies are the ordinary ones measured in the logs, moved to your level or up to three below it. They die only from
your damage. Elites are left out by their health. The character is your sheet with your own buffs, without a priest's
Fortitude.

The search starts from the installed orders for 1 and for 2-4 attackers. It changes one thing at a time: leaving out,
adding or moving an ability, the seal, the opening seal, the aura, the blessing on yourself, the mana that
Consecration and Hammer of Wrath must leave, and when you eat, drink and use Cannibalize. Seal of Righteousness and
the blessings take their values from your tooltips. Then it tries each item in your bags and bank in place of the worn
one, on the same routes. Whole items are compared, with their procs and any damaging use. Stats that come and go count
at their average.

## The reserve and the margin

For the reserve, two more enemies join a fight against one enemy halfway, or one more joins a pack. These fights start with
the mana and health the plan has on its routes. At least 20% health must be left in the worst of 20 such fights, and
at most 1% may end in death. Your emergency buttons, heals and potions are left out, so they come on top. When the
installed orders miss the reserve, the search restores it first.

A change is advised when it saves at least 1% of the time spent fighting and sitting in two independent sets of random
rolls and is more than two standard errors from zero. Everything else stays as installed. These limits and the
route are judgements, written at the top of the module.

## The order in the combat panel

`RotationSolo.lua` shows one plan for any pause: Seal of the Crusader before the pull, Judgement, Swift Judgement, Holy
Shield, Holy Strike, Seal of Fury, Consecration, and against one enemy Hammer of Wrath. The last two need 40% of maximum mana
left after the cast. The aura is Retribution. These are the numbers behind it (24 December 2026, level 54, snapshot 324,
simulated). Seconds are per fight with sitting and deaths, without the pause, against the installed orders. They were
measured with 30% mana left. On one enemy 40% was 0.4 s faster at 20 s pauses and equal at 60 s.

| Enemies stand | 20 s pauses | 60 s | 300 s |
|---|---|---|---|
| near your level | 25.7 against 28.1 | 21.3 against 27.4 | 18.7 against 24.7 |
| 8 levels lower | 17.1 against 18.6 | 13.7 against 18.2 | 12.5 against 16.3 |

- Opening with Seal of Fury costs 0.8 to 1.1 s on one enemy near your level and saves 0.3 s on enemies 20 levels lower.
- In packs of 2, 3 and 4 the order is faster than the installed one, also when enemies hit 1.3 and 1.6 times as hard. It
  dies as rarely or less often in 17 of 18 settings with 40% mana left. The exception is three enemies that hit 1.3 times as
  hard, with 20 s pauses: 0.12 deaths in twelve fights against 0.06. Two enemies keep the reserve at each of these
  strengths, three only as measured, and four never.
- Against five, about one fight in twenty ends in death with this order and with the installed one, and they can't be told
  apart. The panel keeps the installed order there.
- Hammer of Justice first costs 1.5 s on one enemy and is not measurably safer. Devotion Aura costs 0.8 to 2 s in most
  packs and is not measurably safer.

## What it can't tell

- Only one complete outdoor fight near your level against 2 enemies has been recorded, so nothing checks the pack results
  there. 111 solo fights of 9 to 18 December 2026 against enemies at least 6 levels below you were replayed with the
  casts you made. The simulated fights were 1.6 s (6%) longer than the logged ones, with 1 to 9 enemies alike, and you
  took 14% less damage. The tool therefore makes every enemy hit 16% harder. That matches the damage in 8 fights
  near your level, and closes a third of the gap in the 111.
- You have not used Seal of Righteousness since it changed in December. Its damage comes from the tooltip. Four other
  paladins with one-handed weapons hit close to that, three about 40% harder. Whether its hits set off your weapon
  enchant is unknown. The tool assumes they do, as Seal of Fury's do.
- The seconds between the enemies of a group (5) and the share of fights that leave a corpse for Cannibalize (half) are
  assumptions.
- Seal of Command, a two-hander without a shield, healing yourself, enemies that flee, casters and elites are not
  modelled.
- An item is refused, with the reason, when it changes how many pieces of a set you wear or has an effect the
  simulator lacks. Resistances are ignored. Items are compared without their enchants, and a weapon swap keeps the worn
  weapon's enchant.
- The table of stats shows what more of a stat saves for the advised plan. It says nothing about group play.
