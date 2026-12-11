# Pull simulator

`model/pull_sim.py` plays one pull as a sequence of timed events: each enemy's swings, your white swings, your
casts, Consecration's ticks, procs, absorbs and mana changes. Every outcome is rolled from the same hit tables and
per-hit values the [stat-weight model](forever-prot-stat-weights.md) and
[`ability_formulas.py`](../../model/ability_formulas.py) use. One run is one possible pull. Many runs give the mean
and the spread of threat, damage taken and mana for one way of playing it.
`pipeline/pull_sim_report.py` builds the inputs from an export and writes the reports;
[PC tools](../pc-tools.md#whole-pulls-simulated-pull_sim_reportpy) lists its flags.

The stat-weight model works with rates averaged over a pull, and `rotation_search.py` schedules casts against those
averages. The simulator keeps what they average away: the number of enemies changes as they arrive and die, Holy
Shield's four charges meet the actual sequence of swings, mana is tracked second by second, and each enemy has its
own threat.

## What a run tracks

| Part | Rule | Source |
|---|---|---|
| Enemy swings | One roll per swing: miss, dodge, parry, block, crit, crushing blow, hit. Dodge, parry and block are the sheet's plus 0.2 points per level you are above the enemy. | Classic table; the model's |
| Swings from behind | A share of the enemies' swings (`Encounter.behind_share`, the export's `FIGHT.BEHIND`, 0.14 in the model) comes from outside your front 180 degrees. Such a swing can miss, crit or crush and is never dodged, parried or blocked. Each enemy has its own random stream for this, so the other rolls stay the same at any share. | Measured ([parser validation](../parser-validation.md#enemy-swings-from-behind-2026-12-11)) |
| Armor | armor / (armor + 400 + 85 x attacker level), both ways. Improved Righteous Fury takes 12% off, Iron Creed 2% per rank for 6 s after a Holy Strike. | Measured ([parser validation](../parser-validation.md)) |
| Holy Shield | 4 charges for 10 s, 30 points of block against enemies in front of you. Each block uses a charge and deals Holy damage. | Tooltip; logs |
| Redoubt | 10% on every swing at you, avoided ones too; 30 points of block against enemies in front of you for 5 blocks or 10 s. | Tooltip; measured |
| Reckoning | A stored attack on a block (1.5 s between two) or a crit taken, at most 4. All land with your next swing, each with its own seal hit. | Tooltip; measured |
| Shield Specialization | 4% of maximum mana per block, at most once in 3 s. | Tooltip; logs |
| Mithril Shield Spike | Once on every block, also one that left no damage. | Measured |
| Retribution Aura | Once on every swing that dealt damage to you; never on a swing a block or an absorb took whole. | Measured |
| Seal of Fury | A Holy hit with every landed white swing. | Tooltip; logs |
| Light's Fury | An absorb of 88% of the latest Seal of Fury hit. A new seal hit replaces what is left. It lasts 10 s. | Measured |
| Your white swings | One roll: miss, dodge, parry, glancing, crit, hit. The enemy's level adds 0.04% crit per point of skill difference. A parry by either side takes 40% of the swing time off the parrying side's next swing. | Classic rules; measured crit |
| Holy Strike | 43% of weapon damage with attack power at a 2.4 s swing, plus the rank's Holy part. Judgement of the Crusader adds 42.9% of its value. | Measured |
| Judgement | Off the global cooldown. Seal of Fury's deals damage on the enemy with the least of your threat; Seal of the Crusader's puts the debuff on the kill target. | Spellbook |
| Global cooldown | 1.5 s, shortened by haste in the proportion haste shortens your swing time: 1.30 s at 15% haste. A swing slower than the weapon's does not lengthen it. | Measured |
| Consecration | 8 ticks, one a second. The first four enemies take the full tick, the rest the small one. Crits are x1.5. | Measured |
| Mana | Costs, refunds, MP5 at all times, Spirit regeneration from 5 s after the last cost. | Sheet; five-second rule |
| Threat | Damage x 1.8 with Righteous Fury, and x 1.9 more for Holy. Holy Shield x 1.2. Kept per enemy. | Measured |
| Time without melee | Enemies still arriving, a change of target, and movement. Your swing timer runs on while you move, so moving for a share of the pull costs a smaller share of swings. | Game rule |

A run uses separate random streams for each enemy's swings, for your attacks and for timing. Two ways of playing
the same seed meet the same enemy rolls, so their difference carries less chance than two independent runs.

## Checked against the logs

`pull_sim_report.py --validate` replays each recorded pull of an export. It takes from the log what the dice do not
decide: which enemies were there, their levels, armor, arrival and death, the times of their swings and the size of
their hits before armor, your casts and their times, the stretches without your melee, the size of your white
swings before armor, who stood in Consecration, and mana from outside (totems, potions). It simulates every hit,
miss, crit, block, proc, absorb and refund, 300 times, and compares the totals with the log.

Zul'Farrak, 9 December, level 47 against levels 44 to 47, 17 pulls, 96 enemies, 743 s of combat:

| Measure | Log | Simulated | Difference in total | Typical error of one pull |
|---|---:|---:|---:|---:|
| Modeled threat | 258,913 | 261,385 | +1.0% | 3.6% |
| Damage dealt | 112,630 | 114,741 | +1.9% | 3.9% |
| Melee damage taken | 57,039 | 56,286 | -1.3% | 12.3% |
| Blocks | 244 | 256 | +5.0% | 17.3% |
| Your white swings | 429 | 431 | +0.4% | 3.0% |
| Shield Specialization refunds | 109 | 110 | +1.0% | 10.6% |
| Mana at the end, summed over pulls | 8,793 | 8,775 | -0.2% | 10.3% |

The log's value is inside the simulated 5-95% range in 88% of the pulls for threat, 82% for damage taken and 94%
for ending mana; 90% is what a correct simulator gives. [Parser validation](../parser-validation.md#pull-simulator-against-the-logs-2026-12-11)
has every measure, the second dungeon and the rules measured for this.

Known differences:

- Enemies dodge and parry less than the sheet says: 43 dodges and 53 parries in 888 swings, where the simulator
  gives 63 and 66. With fewer swings avoided the log also has fewer blocks than simulated (244 against 256). The
  table was simulated without the rule for swings from behind: 19% of the Zul'Farrak swings came from behind,
  and those are never dodged, parried or blocked.
- Light's Fury absorbs 13% more in the log than simulated.
- Your white swings deal 4.7% more damage than in the log at the same number of swings.
- Wailing Caverns at level 48 against level 20 enemies is 4.7% low on threat. Two of its pulls ran at a faster
  swing than the sheet's from an effect that is not identified, and blocks so far below your level are 16% more
  frequent than simulated.

Not modeled: Hammer of Wrath, Exorcism and other casts outside the rotation (a replay charges their mana and
nothing else), spell damage from enemies in a described pull, resists, the group's healing unless given, and
Windfury Totem (a replay repeats its logged attacks).

## Priority orders

`--advise` plays the recorded pulls of each encounter group (each boss, packs of 1, 2-4 and 5+ attackers) with
every order of Seal of Fury, Holy Strike, Holy Shield and Consecration in place of your casts. Each of the 24
orders is tried with and without keeping Holy Shield's mana before Consecration, against a single enemy also with
a Seal of the Crusader opening, and with lower Consecration ranks after the top one where the spellbook has them.
Judgement and Swift Judgement are cast whenever they are ready, since they are off the global cooldown. The
enemies, their swings, your movement and your starting mana stay as recorded. All orders first get 6 runs per
pull; the 10 with the most threat and the 10 that take the least damage then get the full number.

The pick takes no more damage than your recorded casts do in the same simulation. Among such orders, those within
0.5% of the most threat tie, and the tie goes to the least damage taken. A simulated order casts in the instant an
ability is ready and spends mana down to nothing, so its gain over your casts is an upper limit. The mana-matched
line repeats the search with the rule that every cast must leave the mana your recorded casts ended that pull with.

Without `--validate` or `--advise` the script plays described pulls: enemies of one level that swing for the
export's `MOB_RAW_HIT` at the export's swing rate and die one after another over the second half of the pull.
`--level` plays them as a character of another level, with that level's ranks and costs. This is how the order
follows your level and the situation without a recording.

`--advise --addon-data FILE` writes the picks in the format of `RotationData.lua`. The background refresh
(`fpl_refresh.py`) still builds that file with `rotation_report.py`.

## Limits of the advice

- The top orders are usually within 0.5% of each other in threat. The differences that matter are the first one
  or two entries and whether Holy Shield's mana is kept.
- The recorded pulls set the enemies' lifetimes. An order that deals more damage does not shorten the pull.
- Damage taken counts melee swings and, in a replay, the logged spell damage. Holy Shield's value against a
  described pull's casters is not counted.
- One Zul'Farrak run is the only at-level validation so far. Each further dungeon export can be checked with
  `--validate`.
