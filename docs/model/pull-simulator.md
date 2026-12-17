# Pull simulator

[The combat rules](../../model/pull_rules.py) define the character, enemies, encounter, hit tables, priority
policy and result summaries, and [`pull_healer.py`](../../model/pull_healer.py) the group's healer. [The event loop](../../model/pull_sim.py) processes each enemy's swings, your white swings, your
casts, Consecration's ticks, procs, absorbs and mana changes. Its `Pull` class takes its setup (random streams,
starting state, first events) from [`pull_init.py`](../../model/pull_init.py), your attacks from
[`pull_attacks.py`](../../model/pull_attacks.py) and the enemies' actions, damage taken and healing from
[`pull_incoming.py`](../../model/pull_incoming.py); [`pull_events.py`](../../model/pull_events.py) names the event
kinds. Every outcome is rolled from the same hit tables and
per-hit values the [stat-weight model](forever-prot-stat-weights.md) and
[`ability_formulas.py`](../../model/ability_formulas.py) use. One run is one possible pull. Many runs give the mean
and the spread of threat, damage taken and mana for one way of playing it.
`pipeline/pull_sim_report.py` builds the inputs from an export and writes the reports.
[PC tools](../tools/reports.md#whole-pulls-simulated-pull_sim_reportpy) lists its flags.

The simulator schedules casts, enemy attacks, mana returns and healer decisions as individual events.
Enemy counts change as units arrive and die. Holy Shield charges respond to the individual block rolls.
`model/cast_replay.py` checks a supplied schedule against recorded timings and mana payments.
It does not choose a rotation.

## What a run tracks

| Part | Rule | Source |
|---|---|---|
| Enemy swings | One roll per swing: miss, dodge, parry, block, crit, crushing blow, hit. Dodge, parry and block are the sheet's plus 0.2 points per level you are above the enemy. | Classic table; the model's |
| Swings from behind | A share of the enemies' swings (`Encounter.behind_share`, the export's `FIGHT.BEHIND`, 0.14 in the model) comes from outside your front 180 degrees. Such a swing can miss, crit or crush and is never dodged, parried or blocked. Each enemy has its own random stream for this, so the other rolls stay the same at any share. | Measured ([parser validation](https://github.com/Phiir42/ForeverProtLogger-archive/blob/cea6df0f90a0b5247c1f8c04c1054d65c964694d/validation/2026-12-08-to-11.md#enemy-swings-from-behind-2026-12-11)) |
| Armor | armor / (armor + 400 + 85 x attacker level), both ways. Improved Righteous Fury takes 12% off, Iron Creed 2% per rank for 6 s after a Holy Strike. Validation uses the rank before the pull when known. | [Iron Creed measurements](https://github.com/Phiir42/ForeverProtLogger-archive/blob/cea6df0f90a0b5247c1f8c04c1054d65c964694d/validation/2026-12-14.md#iron-creed-by-saved-rank-14-december-2026) support ranks 1 and 2. Rank 3 is an extrapolation. |
| Holy Shield | 4 charges for 10 s, 30 points of block against enemies in front of you. Each block uses a charge and deals Holy damage. | Tooltip; logs |
| Redoubt | 10% on every swing at you, avoided ones too; 30 points of block against enemies in front of you for 5 blocks or 10 s. | Tooltip; measured |
| Reckoning | A stored attack on a block (1.5 s between two) or a crit taken, at most 4. All land with your next swing, each with its own seal hit. | Tooltip; measured |
| Shield Specialization | 4% of maximum mana per block, at most once in 3 s. | Tooltip; logs |
| Mithril Shield Spike | Once on every block, also one that left no damage. | Measured |
| Retribution Aura | Once on every swing that dealt damage to you; never on a swing a block or an absorb took whole. | Measured |
| Seal of Fury | A Holy hit with every landed white swing. | Tooltip; logs |
| Seal of the Crusader | Add the seal's attack power times base weapon speed divided by 14 to each white hit, then divide the result by 1.4. Divide the next swing interval by 1.4 while the seal is active. Changing seals leaves an existing timer alone. | Rank tooltips and [swing checks](https://github.com/Phiir42/ForeverProtLogger-archive/blob/cea6df0f90a0b5247c1f8c04c1054d65c964694d/validation/2026-12-15.md#crusader-melee-15-december-2026) |
| Light's Fury | Each landed seal replaces the remaining pool for 10 s. The default is the full hit. Replays estimate dungeon scaling from earlier pulls at the same target level. | Seal tooltip and paired aura amounts |
| Templar's Bulwark | Maximum HP for 8 s. Light's Fury absorbs first. With Sacred Duty rank 2, cooldown is 240 s and Forbearance lasts 50 s. | Spell and talent tooltips, native absorb rows |
| Your white swings | One roll: miss, dodge, parry, glancing, crit, hit. The enemy's level adds 0.04% crit per point of skill difference. A parry by either side takes 40% of the swing time off the parrying side's next swing. | Classic rules; measured crit |
| Holy Strike | Rank 6 uses 43% of weapon damage and rank 7 uses 46%, with attack power at a 2.4 s swing, plus the rank's Holy part. Historical formula replay uses the cast spell ID when the pull has one known rank. Judgement of the Crusader adds 42.9% of its value. | Measured |
| Judgement | Off the global cooldown. The cast uses the current target unless a replay names an active enemy. | Spellbook and [Alcaz targets](https://github.com/Phiir42/ForeverProtLogger-archive/blob/cea6df0f90a0b5247c1f8c04c1054d65c964694d/validation/2026-12-16.md#judgement-targets) |
| Seal of Wisdom and Judgement of Wisdom | The seal returns its rank's mana on 49.3% of your landed white swings and Holy Strikes. Its Judgement puts a 40 s debuff on the kill target that your landed hits refresh; each landed swing or Holy Strike on it, and each Consecration cast with it standing inside, returns the Judgement's mana on 44.8%, and a Judgement of Fury on it 0.92 returns on average. A new Judgement of the Crusader replaces it and the other way round. | Tooltips; logs ([Wisdom mana returns](https://github.com/Phiir42/ForeverProtLogger-archive/blob/cea6df0f90a0b5247c1f8c04c1054d65c964694d/validation/2026-12-15.md#wisdom-mana-returns-15-december-2026)) |
| Global cooldown | 1.5 s, shortened by haste in the proportion haste shortens your swing time: 1.30 s at 15% haste. A swing slower than the weapon's does not lengthen it. | Measured |
| Touch of the Grave | 20% for each swing, Holy Strike, damaging Judgement and Hammer of Wrath, at most once in 15 s: Shadow damage of 4% of maximum health. The 5% heal is recorded and not counted in damage taken. | Tooltip; measured ([parser validation](https://github.com/Phiir42/ForeverProtLogger-archive/blob/cea6df0f90a0b5247c1f8c04c1054d65c964694d/validation/2026-12-13.md#touch-of-the-grave-and-hammer-of-wrath-13-december-2026)) |
| Dual wielding enemy | Misses 19 points more often. A native off-hand flag or a clear excess of misses identifies the creature ID. Without either, assume one weapon. See [native observations](https://github.com/Phiir42/ForeverProtLogger-archive/blob/cea6df0f90a0b5247c1f8c04c1054d65c964694d/validation/2026-12-16.md#native-off-hand-swings). | Classic's rule; measured ([parser validation](https://github.com/Phiir42/ForeverProtLogger-archive/blob/cea6df0f90a0b5247c1f8c04c1054d65c964694d/validation/2026-12-13.md#dual-wielding-enemies)) |
| Hammer of Wrath | Only on your target at or below 20% health, where enemy health is tracked. A 1 s cast, shortened by haste. Nothing is dodged, parried or blocked during it and the swing timer starts again at its end. 286 to 314 plus 3/7 of spell power, crits x2. | Tooltip; measured |
| Consecration | 8 ticks, one a second. The first four enemies take the full tick, the rest the small one. Crits are x1.5. | Measured |
| Mana | Costs, refunds, MP5 at all times, Spirit regeneration from 5 s after the last cost, with 0.40 s of Spirit credited when the rule ends. | Sheet; five-second rule; logs (SPIRIT_LEAD) |
| Threat | Damage x 1.8 with Righteous Fury, and x 1.9 more for Holy. Holy Shield x 1.2. Kept per enemy. | Measured |
| Righteous Fury changes | The player aura's application or removal changes threat multipliers and Improved Righteous Fury for subsequent swings, including those with recorded armor. | Native aura events. Hits at the same timestamp use the new state. Losing the aura is assumed to end Iron Creed. |
| Recorded self-healing | Apply gross healing to the simulated health deficit at the logged time, up to maximum health. A dead player receives no healing. | Player-to-self heal events for the spells and consumables in `rotation_observations.SELF_HEALS`. See [self-heal replays](https://github.com/Phiir42/ForeverProtLogger-archive/blob/cea6df0f90a0b5247c1f8c04c1054d65c964694d/validation/2026-12-14.md#recorded-self-healing-14-december-2026). |
| Maximum health in validation | Keep the player's health percentage when maximum health increases by 15 or 30. Use the first reading of each new cap for its time. | [Ogre Dominance measurements](https://github.com/Phiir42/ForeverProtLogger-archive/blob/cea6df0f90a0b5247c1f8c04c1054d65c964694d/validation/2026-12-14.md#maximum-health-during-recorded-pulls-14-december-2026). The exact transition time between readings is unknown. |
| Krol'dok Resolve in validation | Simulated melee blocks and recorded special blocks share a one-second cooldown. Heal against the current deficit after the hit. The preceding snapshot must show the four-piece set. | [Cooldown and measured zones](https://github.com/Phiir42/ForeverProtLogger-archive/blob/cea6df0f90a0b5247c1f8c04c1054d65c964694d/validation/2026-12-14.md#kroldok-resolve-cooldown-14-december-2026). The cooldown starts ready on each pull. |
| Ogre Dominance in validation | Start with recorded charges. Direct physical hits including blocks and absorbs can add a stack every three seconds. Each trigger resets the 30-second timer even at 20 stacks. | [Trigger counts and comparison](https://github.com/Phiir42/ForeverProtLogger-archive/blob/cea6df0f90a0b5247c1f8c04c1054d65c964694d/validation/2026-12-14.md#ogre-dominance-triggers-14-december-2026). Compare Stamina separately to avoid adding it to the recorded health twice. |
| Hammer of Justice | An active stun removes enemy dodge and parry. An attack due during the stun waits until release; a recorded enemy's later swings, spell hits at you and the heals it casts move by the time the stun held it. A stun misses 5 of 216 times and lasts half its time 10 of 49 times. | [Hammer of Justice checks](https://github.com/Phiir42/ForeverProtLogger-archive/blob/cea6df0f90a0b5247c1f8c04c1054d65c964694d/validation/2026-12-14.md#hammer-of-justice-14-december-2026), [Hammer of Justice and Turn Undead](https://github.com/Phiir42/ForeverProtLogger-archive/blob/cea6df0f90a0b5247c1f8c04c1054d65c964694d/validation/2026-12-15.md#hammer-of-justice-and-turn-undead-15-december-2026). Extending the white swing result to Holy Strike is an assumption. |
| Turn Undead | Sends the hardest hitting Undead enemy other than your target fleeing for the tooltip's time or until the group's next recorded hit on it; your Judgement and Consecration skip it and targeting it ends the fear. | Two casts in the logs; the break rule is a judgement ([Hammer of Justice and Turn Undead](https://github.com/Phiir42/ForeverProtLogger-archive/blob/cea6df0f90a0b5247c1f8c04c1054d65c964694d/validation/2026-12-15.md#hammer-of-justice-and-turn-undead-15-december-2026)). |
| Defensive cooldowns | Divine Protection 8 s and Divine Shield 10 s: enemies stop attacking you, and Divine Shield halves your damage. Blessing of Protection 10 s: physical attacks stop and spell damage lands. Bulwark, these three and Forbearance (50 s) block each other. Lay on Hands heals maximum health, takes all mana and gives back 250. | Tooltips; logs ([defensive cooldowns](https://github.com/Phiir42/ForeverProtLogger-archive/blob/cea6df0f90a0b5247c1f8c04c1054d65c964694d/validation/2026-12-15.md#defensive-cooldowns-and-self-heals-15-december-2026)) |
| Self-heals | Holy Light and Flash of Light on yourself: cast time, cost and heal range from the tooltip, crits x1.5, need you standing still and are pushed back by hits. Half of the effective healing is threat, split over the engaged enemies. Recorded casts of these stay as recorded. | Tooltips; heal threat is the Classic rule, unmeasured |
| Group healer | Optional (`Encounter.healer`, a `Healer`). It starts a direct heal when the health it expects to be missing when the heal lands (missing now plus the last 3 s of damage taken over the 2.5 s cast) reaches a drawn threshold, and lands a drawn share of your maximum health. It puts Renew on you (5 ticks 3 s apart, 14.5% of maximum health) when the missing share reaches another drawn threshold and none is running, on 41% of the chances. With a healer a run tracks your health and reports the lowest health and the healer's mana as a share of its pool. Nothing in the advice uses it yet. | Fitted on 848 pulls with a healer (`pipeline/incoming_healing.py`, `GROUP_HEALER`); held-out check in [parser validation](https://github.com/Phiir42/ForeverProtLogger-archive/blob/cea6df0f90a0b5247c1f8c04c1054d65c964694d/validation/2026-12-14.md#healing-received-from-the-group-14-december-2026) |
| Time without melee | Enemies still arriving, a change of target, and movement. Your swing timer runs on while you move, so moving for a share of the pull costs a smaller share of swings. | Game rule |

A run uses separate random streams for each enemy's swings, for your attacks and for timing. Two ways of playing
the same seed meet the same enemy rolls, so their difference carries less chance than two independent runs.

## Checked against the logs

`pull_sim_report.py --validate` replays each recorded pull of an export. It takes from the log what the dice do not
decide: which enemies were there, their levels, armor, arrival and death, the times of their swings and the size of
their hits before armor, your casts and their times, the stretches without your melee, the size of your white
swings before armor, who stood in Consecration, and mana from outside (totems, potions). It simulates every hit,
miss, crit, block, proc, absorb and refund, 200 times by default, and compares the totals with the log.
The optional `--swing-check` fixes recorded outcomes to isolate mitigation. Full absorbs
establish contact even when the log cannot identify a block. This replay includes effects
through the last recorded event, even after all enemies have died.

The log attributes each absorb to a spell. For non-melee damage the replay adds the two shield amounts
back to the damage received, then applies the simulated shields at that time. It keeps the effects of
other mitigation fixed. The replay restores pools still active at the start from earlier grants and
payments. The report checks ending mana again with the recorded block refunds to isolate the effects
of rolling different blocks. See [shield and mana validation](https://github.com/Phiir42/ForeverProtLogger-archive/blob/cea6df0f90a0b5247c1f8c04c1054d65c964694d/validation/2026-12-13.md#shield-events-mana-and-joint-search-13-december-2026).

Priority simulations reconsider a spell at the first instant that passive mana income can cover its price
and reserve. The calculation splits the interval at the end of the five-second rule. A refund, an intervening
cast or another event causes a new calculation. This models continuous income. The game can pay in ticks.

## Comparing equipment and orders together

[Joint search](../tools/gear.md#joint-equipment-and-rotation-comparison-joint_searchpy) evaluates each
supported loadout and order with the same event simulator. It holds the encounter fixed across swaps
and can compare a ready Bulwark with saving it. The ordinary addon tables still use the cumulative
rotation search and the gear rate model with sampled block responses.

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

## Limits of the fixed-duration comparison

- The top orders are usually within 0.5% of each other in threat. The differences that matter are the first one
  or two entries and whether Holy Shield's mana is kept.
- The recorded pulls set the enemies' lifetimes. An order that deals more damage does not shorten the pull.
- Damage taken counts melee swings and, in a replay, the logged spell damage. Holy Shield's value against a
  described pull's casters is not counted.
- The [validation record](../parser-validation.md) includes several zones and levels.
  Estimates against low-level enemies do not establish accuracy against at-level bosses.
  The cumulative priority checks and the offline Exorcism comparison also run encounters
  with finite enemy health where the log supports them.
