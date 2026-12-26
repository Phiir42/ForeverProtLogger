# Simulator studies

Optional tools that ask one question each of the simulator and the combat logs. No refresh, service, table or addon file
imports them, and nothing they write changes advice. Their tests run on request, so a change elsewhere can break a study
until someone runs it again. The commit in the table is the one that gave the answer.

Run a study on the desktop from the checkout root, with its output under `inputs/`. Run the tests before trusting a new
result.

```powershell
.venv\Scripts\python -m research.flip_maps --help
.venv\Scripts\python -m unittest discover -s research/tests
node research/tests/test_dungeon_replay.js
```

A new study names the decision it could change and adds its answer here. When a study is retired, its answer stays.

## Answers

Only the row that says so changed the addon. All are from December 2026, near level 54 or below. ± is two standard errors, which leave out the simulator's own error.

| Question | Answer | Tool and evidence |
|---|---|---|
| How far can an assumption move before the installed advice changes? | Devotion beats Retribution in every pull size by 4.0 to 6.3% of the survival cost, with no flip inside the recorded range. The seal before trash is close to a tie. [Details](#what-would-change-the-installed-advice) | [`flip_maps`](docs/flip-maps.md), `ecad7bd5`, [pull request 494](https://github.com/Phiir42/ForeverProtLogger/pull/494) |
| When should each long cooldown be spent? | Potions on cooldown and the emergency cues on every pull save a little each. No single cooldown passes the build's margins. All fitted rules together save 4.0% of the survival cost, and most of the added uses are potions. | [`cooldown_planner`](docs/cooldown-planner.md), `5607a17`, [record](../docs/parser-validation.md#when-to-spend-each-long-cooldown-22-december-2026) |
| How hard should mana be spent in each pull, and when is drinking worth it? | No plan without waiting passes the margins, even with the whole run known. Drinking while you stand still anyway costs no time and helps. | [`run_planner`](docs/run-planner.md), `37ed8fc`, [record](../docs/parser-validation.md#plans-for-spending-mana-over-whole-runs-22-december-2026) |
| Does more threat keep enemies off the healer? | Yes, by too little to model. 10% more threat saves 0.09% of the survival cost. Judgement of Fury brings an enemy back in 97.8% of its next swings. | [`healer_attacks`](docs/healer-attacks.md), `f1404f9`, [record](../docs/parser-validation.md#threat-and-attacks-on-the-healer-22-december-2026) |
| Can the party simulation predict who dies? | No. On held-out logs it forecast 23.1 deaths against 12 recorded, 7.0 of them the right player. | [`party_study`](docs/party-validation.md#researchparty_studypy), `82f7c5a`, [record](../docs/parser-validation.md#party-replay-rules-against-the-log-22-december-2026) |
| Would attacking loose enemies have saved anyone? | Not measurably. Teammates take 3.1% less damage and you take 0.7% more than in the control, with no saving in deaths. | [`party_sim`](docs/party-sim.md), `82f7c5a`, [record](../docs/parser-validation.md#attacking-loose-enemies) |
| How well does the simulator time kills? | The last kill was 1.31 s off on average. [Details](#fight-length-with-your-casts) | [`dynamic_fights`](docs/dynamic-fights.md), [pull request 489](https://github.com/Phiir42/ForeverProtLogger/pull/489) |
| How often does the gear set search miss the best set? | Never without a set in the bag. With one, it missed the best set in 254 of 2,100 made-up bags of 20 to 60 spares, by 2 to 7 Stamina equivalents on average; keeping the best plan for each number of set pieces brings that to 5 of 2,100. Smaller bags are searched in full. | `set_search_misses`, 24 December 2026 |
| What would one different cast have changed? | A viewer for one run. The answer depends on the run. | [`dungeon_replay`](docs/dungeon-replay.md), [pull request 485](https://github.com/Phiir42/ForeverProtLogger/pull/485) |
| What is mana worth between pulls? | Mana per 5 s, Intellect and Spirit gave 1.7, 1.4 and 11 times what the gear scores counted, because a trial opened at the recorded mana whatever you wore. With the mana restored since the last pull, the scores count 81 to 87% of it. [Record](../docs/parser-validation.md#mana-restored-between-pulls-24-december-2026) | `mana_income`, `5bd997dd` |
| Should Seal of Wisdom or Consecration depend on how much mana you have? | No. Wisdom earlier than the panel asks costs 1.7% (at 20% mana) to 4.3% (at 70%) more survival. Never using it saves 0.4 to 0.7% in the simulator, but gives up mana for the healer worth about half of that or more. Keeping 40% mana before Consecration on a boss saves 0.4 to 0.6%. Every pull opened at full mana would save 1.9 to 2.2% and add 6% threat. [Record](../docs/parser-validation.md#when-to-use-seal-of-wisdom-and-hold-back-consecration-24-december-2026) | `mana_rules`, `dc19eff4` |
| Should the panel tell you to cast Cannibalize between pulls? | No. Casting it after every pull that ends under 65% mana near a corpse adds about 3 casts a run and 0.9 ± 0.1% threat, and your gaps with a cast were about 13 s longer than like gaps without one. [Record](../docs/parser-validation.md#cannibalize-between-pulls-24-december-2026) | `cannibalize`, then `mana_income --sit`, `58871ebd` |
| Which blessing is best on you? | Kings. Might costs 3.8 to 8.6% more survival by pull size and Wisdom 3.5 to 10.1%. Over whole runs Wisdom gives 3.5% more threat and still costs 4.7% more survival. 5% more damage from the rest of the group saves 0.8 to 3.2% of the cost. | [`blessings`](blessings.py), [record](../docs/parser-validation.md#blessings-for-the-party-24-december-2026) |
| What is each party buff and debuff worth to you, and which blessing suits a camp or a second paladin? | Kings stays the best blessing on you at 54 and at 60: Might costs 3.4 to 8.6% more survival and Wisdom 3.6 to 9.4%. If a camp gives 8% to all stats and shares its place with Kings, all blessings on you are within 2.2%. Of single effects Fortitude, Blood Pact, Thunder Clap, Curse of Weakness, Mark of the Wild and Grace of Air save 3 to 17% each, and attack power, mana and critical strike buffs at most 3%. 10% more group damage saves 2 to 6% and ends pulls 1 to 5% sooner. Each effect counts as up all the time, and level 60 has planned pulls only. | `party_effects`, `0cc4d8f2`, 48 pulls a size on two sets of rolls, 25 December 2026 |
| Would aiming for the fastest safe run change the advice? | No. Over 8 recorded visits, 1% less survival cost saves about 1.8 s of a 45-pull run and 1% more threat about 2.0 s, so the gear score's equal weights already stand in for time. The weight for threat that fits run time best moves between 0.3 and 2.4 with the assumed pauses. Retribution saves 15 ± 6 s a run for 4.4 ± 1.6% more survival cost. Survival cost ranks 37 choices alike on other dice (0.98) and simulated deaths do not (0.02 to 0.32). Two pulls played as one come out more dangerous than recorded pulls with as much enemy health, so the tool can't price bigger pulls. | `safe_time`, `fabeedb3`, 24 December 2026 |
| What should you wear and press when you play alone? | A tool to run on request for the current character and gear. At level 54, alone: Retribution in every fight and no Hammer of Justice. With 20 s between fights, that saves 3.8 ± 0.4% of the time spent fighting and sitting. After long pauses, Consecration last (then Hammer of Wrath on one enemy) as well makes a fight 21% shorter, 18.1 s against 22.9 s. No owned item was better than the worn one. Packs are simulated only. | [`solo_play`](docs/solo-play.md), `46940b7a` |
| What should you wear, press and pull when you quest beside a priest? | A tool to run on request. At level 55 the panel's solo order beats its group order there too (26.1 against 29.6 s a fight, health left the same). Every other change of buttons or gear saves 1% of all time or less, because two thirds of it is pauses. Four enemies at once give 24 ± 4% more kills an hour than the same four in turn beside the priest, and 8 ± 3% alone. [Details](docs/duo-play.md) | `duo_play`, `e214e047`, 26 December 2026 |
| Does the simulator value mana regeneration enough? | Yes for threat, slightly too little for survival, and no advice you see depends on it. In a fight its mana matches your logs. A mana left over is worth 2.0 ± 0.8 threat at the openings you really have, and the scores count 2.2. Outdoors a bar that never empties would save 2% of all time. In dungeons 20 mana per 5 s gives 3.6% more threat and 0.3% less fighting time. [Record](../docs/parser-validation.md#the-price-of-mana-26-december-2026) | `mana_worth`, `mana_use`, `mana_replay`, `mana_income`, 26 December 2026 |
| Which talents at level 60, and is a second build worth it? | In dungeons 0/35/16 (Deflection 5, Anticipation 3, Toughness 5, no Benediction) has 3 to 4% less survival cost than today's talents with Sacred Arbiter and Deflection 4, in about the same time when you and the healer drink together. Without a respec take Sacred Arbiter, then Deflection; Toughness and Anticipation in its place are a tie or slightly slower. Alone, the two are within 1.5% for quests. 12/31/8 with Holy Conduit farms packs of 5 lower enemies 7 to 9% faster, before the walking that Pursuit of Justice saves. The character, gear and enemies of level 60 are projected. | `talent_search` (names the builds, which were then played in whole runs), 25 December 2026 |
| Which casts belong before the pull, and which order fits a boss with adds? | Changed the addon. Holy Shield 1.5 s before every pull makes 1.3 ± 0.2% more threat for no more survival cost, in all 8 runs. Consecration before the pull costs 1.9 ± 0.3% threat. A boss with adds plays best on the boss or the 5+ order. [Details](#casts-before-the-pull-and-the-order-for-each-number-of-enemies) | `whole_openers` (whole runs), `openers` (one pull at a time), `101001f3`, [pull request 553](https://github.com/Phiir42/ForeverProtLogger/pull/553) |
| Do the installed orders hold when damage can end a fight sooner? | Changed the addon: no group order has Hammer of Wrath. The others hold. Hammer of Justice was in the order for one enemy and has since left it (next row). [Details](#orders-with-enemies-that-die-from-damage) | `whole_kills` (whole runs), `extra_damage` (logged kill times, no simulation), `d4c0e12a` |
| When does the state of a fight justify another cast than the order's? | Changed the addon: no Consecration while a boss is the only enemy on you. Of 43 conditions that the addon can read, nothing else is worth a change, and a table of exceptions by order, cast, count and mana learned on one half of the runs loses on the other. [Details](#casts-that-depend-on-the-state-of-a-fight) | `cast_conditions`, `32ea48b2` |
| When is Hammer of Justice worth its cooldown? | Changed the addon: no order lists it, and a blue cue shows it while an enemy with mana casts in reach. A stun on a cast prevents more per use than a routine one, but the routine use fits in two to three times as many uses. [Details](#what-hammer-of-justice-is-worth) | `stun_uses` (logs, no simulation), `a6b30251`, and `whole_kills`, `77824125` |
| How far are the installed orders from the best next cast? | One pull at a time, choosing each cast by playing every option to the end 16 times saves 5.5 ± 4.5% of the survival cost with 1 enemy, 2.4 ± 1.1% with 2-4, 1.0 ± 0.9% with 5 or more and 0.6 ± 2.1% on a boss alone. With 2-4 nearly all of it is Consecration, whose mana is missed later in whole runs. On a boss with adds it made 13.6 ± 4.3% more net threat than the order shown before pull request 553, against 11.6 ± 4.0% for the boss order. | `best_casts`, `274eec4e` and `06e865c7` |
| Does anything change when a pull goes wrong? | No. Under ten kinds of trouble (healer late, attacked, away for 8 s or dead, harder hits, more enemies, silence, cooldowns spent, several at once) no other aura or order costs less survival with 5 or more enemies or a boss, and Stamina and block value stay the best stats. Without the emergency cues, 17.6 ± 7.0 more pulls in 100 of 5 or more enemies end in death when the healer dies. [Record](../docs/parser-validation.md#pulls-that-go-wrong-24-december-2026) | `adversity`, `6cf3a72b` |
| Should the Lay on Hands cue come before 20% health? | No. At 25% it saves 1.1 ± 1.0 deaths in 100 pulls in which everything goes wrong at once and nothing you would notice elsewhere. At 30% it costs 1.2 ± 1.0 in 100 when the healer dies, because it is spent more often. [Record](../docs/parser-validation.md#the-lay-on-hands-cue-over-whole-visits-24-december-2026) | `emergency_visits`, `76d5c403` |
| And if you answer in 1.5 s, as you do for Templar's Bulwark? | Then an earlier cue passes: 25% saves 0.5 ± 0.4 deaths in 100 troubled pulls, 30% with 8 or more enemies and else 25% saves 0.8 ± 0.7, at no cost in healer mana. One of the 8 visits holds over half of it. 30% always fails. Chris chose 25%, installed since. [Record](../docs/parser-validation.md#the-lay-on-hands-cue-at-your-answer-time-25-december-2026) | `emergency_visits --kits`, `9e227e02` |
| Should the emergency cues follow the number of enemies, spent cooldowns or a dead healer? | No. Of 13 changes the best was Lay on Hands under 30% with 8 or more enemies. In a pull in which much goes wrong it saves 1.6 ± 1.3 deaths in 100 if you press after 1.5 s and nothing after 0.5 s, which the test required. In the logged fights it comes in time in 8 of 33 bad pulls against 7. Bulwark under 50% saves deaths too but costs 2.2% more healer mana every visit. An earlier potion cue does nothing. [Record](../docs/parser-validation.md#emergency-cues-that-follow-the-pull-24-december-2026) | `emergency_visits --kits`, `0629ebd1` |
| Should an emergency button wait for a boss, or for another button to be spent? | No. Lay on Hands on bosses only costs 1.2 to 5.0 more deaths in 100 pulls in which the healer is away or dead, and Templar's Bulwark on bosses only 0.76 ± 0.42 pools of healer mana a visit. A potion under 40% before Lay on Hands is a tie in deaths. What helps is a second instant heal beside the potion, such as a warlock's Healthstone: 800 health under 45% saves 0.6 to 0.9 deaths in 100 of those pulls. With you and the enemies raised to level 60 (12 trials, newer healer) the same: Lay on Hands on bosses only costs 7.7 ± 2.5 more deaths in 100 pulls without a healer, the second heal saves 0.7 to 1.5, and Lay on Hands under 20% is worse than the installed 25% by 0.65 to 1.75 in four of five kinds of trouble. 8 visits, 24 trials at level 54 with the healer before pull request 625, an answer after 1.5 s. | `emergency_visits --kits`, `9f1fb6c5` (54), `--raised`, `511f3745` (60) |
| Which trinkets should you carry through a dungeon, and which exchange between pulls? | At level 54, against Chained Essence of Eranikus and Mark of the Chosen with the Jewel while the Essence cools: Force of Will, counted before armor, saves 5.0 ± 2.0% of the survival cost beside the Essence, Defiler's Talisman 4.0 ± 1.5%, and both with the Essence 7.3 ± 2.8%, for 1.6 to 3% less threat. Carrying three or four use trinkets and changing up to 43 times a visit saves no more than the best plan with the Essence's exchange alone. The Essence is best at its cue of 5 enemies: holding it for bosses costs 0.9 ± 0.4%. With you and the enemies raised to level 60 (hits 1.31 times as large), against the same plan: Essence, Force of Will and Defiler's Talisman 6.4 ± 2.4% for 2.2 ± 0.8% less threat and 9 s less fighting and drinking a visit; the same pair without the Essence costs 5.8% threat and gains no time; 2% dodge 0.6 ± 0.6%. No plan changes deaths. ASSUMED: 30 s before a trinket put on can be used. | `trinket_kits`, `f9e8cc64` (54), `511f3745` (60) |
| Which two of six owned trinkets for each activity, and which exchange? | No change. Of 59 plans with Chained Essence of Eranikus, Mark of the Chosen, Jewel of the Guard Captain, Golden Banana, Shard of the Splithooves and Guardian Talisman at level 55, none saves 2% of the survival cost over 8 dungeon visits against the Essence and the Mark with the Jewel while the Essence cools: -1.0 to +1.9% as recorded, -1.1 to +1.4% with every dungeon as Forest and Grassland, -0.9 to +2.3% with every enemy a Demon. Pairs without the Essence cost 2.5 to 6% threat. Alone and with a priest, the Essence pressed from 2 enemies saves 1.1 to 1.8% of the time when questing, 1.4 to 2.6% on packs of 3 and 3.8% on low packs of 6 against Mark and Jewel. What stands beside it, any exchange and the Banana change at most 1.1%. ASSUMED: 30 s before a trinket put on can be used. The Banana's use is not seen in any log. | `trinket_kits --owned`, `39cb18fe`, and `trinket_routes`, `d86e32d9` |
| Which trinket should replace Chained Essence of Eranikus while it cools, and is mana regeneration undervalued in that choice? | It makes no difference that passes the limits, and regeneration is not undervalued there. At level 55, against the Essence and Mark of the Chosen with Jewel of the Guard Captain: with Shard of the Splithooves -0.24 to +0.04% of all time outdoors (Forest and Grassland +0.13 to +0.44%), and -0.5 ± 0.4% of the survival cost over 8 dungeon visits. Essence and Jewel with the Shard: -0.25 to +0.11% outdoors, +0.6 ± 0.2% in dungeons. Routes of 60 fights. Keeping 40% of mana from Consecration is best for every plan tried. Of the Shard's mana, 37 to 64% becomes Consecration, and 31 to 44% is lost because the bar fills in the pause. Half the proc rate of the Mark or pauses of 22 s change nothing. The outdoor runs played with 8 spell power too little. Repeated at `d6c6bcc7` in two activities, no figure moved by more than 0.06 points. | `trinket_routes --fights 60 --keep --mark --pause --resolve 14 22`, `trinket_kits --owned`, `d6782062` |
| How much can you safely pull? | Not known. Each enemy adds about the same damage, and the first wave's total health over the group's damage a second forecasts a fall under 35% health better than the number of enemies does, also for 50 other tanks. Pulls of 8 or more are too few to call any size safe, and the simulator shows far too little danger on planned pulls. [Record](../docs/parser-validation.md#how-much-can-be-pulled-safely-24-december-2026) | desktop scripts on 990 logged and 2,084 public trash fights |
| Can the addon warn you of a bad pull? | No. The best sign it can read, 6 or more enemies on you at once, came before 19 of 33 bad pulls (under 20% health or a death) and before 219 others. [Record](../docs/parser-validation.md#warning-of-a-bad-pull-24-december-2026) | desktop script on 948 logged pulls, no simulation |
| Does the simulated healer leave you waiting too long? | Yes, about twice as often as the real one, but none of ten other rules predicts your lowest health better over all pulls, and those that start heals at a rate per second predict three times the deaths. [Record](../docs/parser-validation.md#waits-for-a-heal-24-december-2026) | `healer_waits`, `953e7c27` |
| How many fights does a comparison of two stats or orders need? | The rolls of a fight, not the choice of pulls, set the error of a gear score. With a separate random stream for each kind of attack and healer decision, a comparison needs 25 to 33% fewer fights than before for the same certainty of survival cost with 1, 2-4 and 5 or more enemies, and 15 to 45% fewer for net threat. On a boss rare deaths decide the error of the survival cost, and nothing is saved there. Mirrored rolls, uneven numbers of fights and changing every stat at once don't help. | `fight_sampling`, 24 December 2026 |
| Which pulls and how many fights should measure a stat value? | Changed the item scores. 24 pulls at equal steps of fight length do as well as every pull with fewer fights each. On a boss, 120 fights a pull instead of 40 bring clearly wrong pairs of items for one slot from 0.70 to 0.23%. With 5 or more enemies, 54 instead of 80 raise them from 0.45 to 0.70%. Measuring what Stamina saves on every pull, to price threat, brings an item's score error with 5 or more enemies from 4.2 to 2.9 Stamina and hardly changes the order of items. Measured on 647 pulls with 280 fights each, 397 items and their 13 main stats. | `value_plans`, on the fights of `fight_sampling`, 24 December 2026 |

## Checks behind values the advice uses

These repeat a measurement that a live value rests on. Keep them while the value is in use.

| Value | Tool | Record |
|---|---|---|
| The cloud of Chained Essence of Eranikus (`item.chained_essence_cloud` in the [facts](../docs/facts.md)) | `cloud_check LOG...` | the fact's evidence |
| Hits that one use of that cloud lands in recorded fights | `cloud_hits LOG...` | [24 December](../docs/parser-validation.md#hits-of-one-essence-use-24-december-2026) |
| The healer under attack (`healer.attacked`), and half a point of threat per point healed (`threat.heal`) | `healer_attacks` | [constants](../docs/parser-validation.md#the-constants-for-an-attacked-healer) |
| How long a proc's buff and cooldown last in combat (`item.proc_clock`), on Mark of the Chosen | `mark_uptime --sv SAVE --before DATE --out DIR` | the fact's evidence |
| Pushback on Holy Wrath's cast | `holy_wrath_casts --guid GUID LOG...` | [19 December](../docs/parser-validation.md#holy-wrath-before-and-after-the-pull-19-december-2026) |
| Dragon's Call's whelp (`item.emerald_whelp`) | `whelp_check` | [19 December](../docs/parser-validation.md#dragons-calls-whelp-against-ev-0021-19-december-2026) |
| An aura change costs a global cooldown | `aura_timing --level N` | [18 December](../docs/parser-validation.md#aura-cast-timing-and-damage-over-a-pull-18-december-2026) |

Other facts name their measuring script in `pipeline/` as `recipe` in `config/facts.yaml`.

## Answers recorded only in pull requests

### What would change the installed advice

339 pulls of the level 54 history, 77 recorded and the rest projected. "Cost" is the survival cost.

| Choice | Wins | Lead | Flips inside the recorded range |
|---|---|---|---|
| Aura, 1 attacker | Devotion | 6.0 ± 1.1% less cost | none |
| Aura, 2-4 attackers | Devotion | 6.3 ± 1.9% less cost | none |
| Aura, 5+ attackers | Devotion, in 90% of the redrawn rolls | 5.2 ± 3.1% less cost | none |
| Aura, single boss | Devotion | 4.0 ± 1.8% less cost | none |
| Seal before trash | Crusader | 0.37 ± 0.16% more net threat | enemies above 5.3 (today 5.0); kill time below 28.1 s (today 29.6 s) |
| Seal before a boss | Crusader | 3.2 ± 0.7% more net threat | kill time below 24.0 s (today 37.5 s) |
| Order, 1 attacker | installed | "Consecration last" costs 3.8 ± 1.7% less, inside the 8% replay error | none |
| Order, 2-4 attackers | "Consecration last"; whole runs keep the installed one | 3.5 ± 1.1% less cost | enemies below 2.0 (today 3.1) |
| Order, 5+ and boss | installed | ties | none |
| Items for feet, weapon, wrists | the best scored ones | 20.3, 14.2 and 14.7 points of Stamina | none |

The simulator's error in the threat of a pull is about 8%, 22 times the lead of the trash seal. When the recorded pulls
were redrawn, Seal of Fury won there in 40% of the draws.

### Casts before the pull and the order for each number of enemies

Eight recorded runs near level 54, 357 pulls, mana and cooldowns carried, 24 trials. The installed way is what the addon
showed: the order of the number of enemies on you now. Changes are in percent of the whole runs' total.

| Way | Survival cost | Threat |
|---|---|---|
| Holy Shield 1.5 s before every pull | -0.53 ± 0.38 | +1.27 ± 0.19 |
| Holy Shield 0.5 s before every pull | -0.47 ± 0.30 | +0.55 ± 0.16 |
| Consecration 1.5 s before every pull | +0.93 ± 0.38 | -1.90 ± 0.26 |
| Boss with adds: the boss order below 5 enemies | +0.05 ± 0.13 | +0.83 ± 0.09, or +8.2 ± 0.5 in those 34 pulls |
| Boss with adds: the 5+ order from 2 enemies | -0.02 ± 0.10 | +0.77 ± 0.08 |
| One order from the start of a pull to its end | +0.88 ± 0.27 | -0.40 ± 0.19 |
| The 5+ order while 3 or more are left | +0.58 ± 0.24 | -0.17 ± 0.14 |
| 2-4 enemies: Consecration last | +0.67 ± 0.19 | +0.15 ± 0.14 |

One pull at a time, Consecration last with 2-4 enemies looked best (3.3 ± 0.7% less survival cost, 12.3 ± 2.1% more net
threat). It empties the mana of the pulls after it, which open with 20% less. The replay never casts Hammer of Justice.
The errors cover the dice, not the difference between runs.

`--study orders` plays every candidate of `run_orders.py` only while the addon shows its band, and `--study ranks` tries
lower ranks of Consecration. None beats the installed orders (`85ed1242`). The nearest is a boss without Consecration:
0.38 ± 0.27% less survival cost, not clear in the earlier half of the runs, and 0.67 ± 0.08% less threat. Rank 1 to 3 in
place of the full rank with 5 or more enemies loses 2.7 to 5.2% threat and saves no survival cost.

`--study exorcism` asks where Exorcism belongs with 2-4 enemies against Undead and Demons (`7b7686df`, 40 trials). Only two of
the runs have such enemies, in 36 of 149 pulls. Against leaving it out, casting it last costs 0.32 ± 0.23% more survival and
makes 0.30 ± 0.16% less threat over the runs, and casting it early does the same within the errors. It gains 0.4 to 0.6%
threat in the 2-4 pulls and loses more in the pulls of 5 or more, which open with less mana. `--study exorcism-any` counts every
enemy of those pulls as Undead, as the build does, and agrees: last costs 0.58 ± 0.17% more survival and makes 0.25 ± 0.14% less
threat. One pull at a time, last gains 11 to 12% net threat. All pulls use the level 54 rank, also those played at 50.

### Orders with enemies that die from damage

`run_orders.py` and `whole_openers` replay enemies that leave at their recorded death, so damage can't end a fight sooner there
and Hammer of Wrath is never cast. `whole_kills` plays the same 8 runs (357 pulls, 5 to 19 December) with mana carried and
enemies that die from damage. Every change is against the installed way, and less cost is better. The first five rows play 48
trials at `d4c0e12a` on seeds that the search did not use. The others play 12 at `968336dc`. The order for one enemy also plays when
one enemy of a larger pull is left, where 93% of its stuns land.

| Change | Survival cost | Threat | Fight time |
|---|---:|---:|---:|
| 1 enemy: without Hammer of Wrath | -0.13 ± 0.07% | +0.20 ± 0.06% | +0.03 ± 0.01% |
| 1 enemy: without Hammer of Justice | +0.14 ± 0.19% | +1.17 ± 0.11% | -0.26 ± 0.02% |
| 1 enemy: without both | -0.08 ± 0.17% | +1.48 ± 0.10% | -0.20 ± 0.02% |
| 2 or more: Hammer of Justice last | -0.93 ± 0.22% | -0.75 ± 0.10% | -0.01 ± 0.03% |
| 2 or more: Hammer of Justice last, 1 enemy: without both | -1.31 ± 0.23% | +0.08 ± 0.12% | -0.05 ± 0.03% |
| Every size: Hammer of Wrath last | +2.37 ± 0.47% | -1.96 ± 0.27% | +0.27 ± 0.07% |
| 2-4: Consecration last | +1.43 ± 0.42% | -0.99 ± 0.33% | +0.03 ± 0.07% |
| 2-4: Consecration last, above 50% mana | +0.11 ± 0.22% | +0.71 ± 0.26% | -0.13 ± 0.05% |
| 5+: without Consecration | +1.61 ± 0.56% | -8.13 ± 0.18% | +0.82 ± 0.05% |

When enemies die from damage only in pulls whose log shows every death (`--kills whole`), Hammer of Wrath gives -0.11 ± 0.07% and the stun moved to
2 or more enemies -1.22 ± 0.20%. The stun gains in all 8 runs and in both halves of them. Its gain may be overstated: the 98 stuns
he landed himself stay in the recorded swings of every arm, and the simulated ones come on top. It leaves out the value of a stun
kept for a dangerous cast. In the logs, 18 of the 98 stopped a spell, and 7 of 9 casts on bosses met immunity.

Exorcism was played again on the two runs with Undead or Demons (Maraudon at 50, Sunken Temple at 53, 149 pulls), 160 trials at
`32bf3146`. With 2-4 enemies the installed way leaves it out, and with 1 it casts it before Holy Strike.

| Change | Survival cost | Threat | Fight time |
|---|---:|---:|---:|
| 2-4: Exorcism early | +0.20 ± 0.11% | -0.13 ± 0.05% | +0.04 ± 0.02% |
| 2-4: Exorcism last | +0.20 ± 0.10% | -0.09 ± 0.05% | +0.04 ± 0.02% |
| 1 enemy: without Exorcism | -0.48 ± 0.11% | +0.15 ± 0.06% | +0.16 ± 0.01% |
| 1 enemy: Exorcism last | -0.12 ± 0.07% | +0.10 ± 0.04% | +0.05 ± 0.01% |

With 2-4 it adds 0.5 to 0.7% threat and saves 0.3 to 0.4% of the time in the 2-4 pulls, and the pulls of 5 or more pay for it.
Each way of killing gives 0.2 to 0.4% more survival cost. Both runs point the same way, Maraudon only just beyond the errors. So
the build never places it there. For one enemy it stays: without it the pulls of one enemy lose 7% threat, and nearly all of the
saving comes from Sunken Temple. All casts use the level 54 rank, so repeat this at level 60 (`--arms Exorcism`).

`extra_damage` adds a hit to the logged enemies and counts how much sooner they die, an upper limit because nothing is given up
for the cast. From 14 December, one Consecration on 2-4 enemies shortens the fight by 0.8 ± 0.3% and saves 1.1 ± 0.4% of the
damage taken. Hammer of Wrath on one enemy gives 1.1 ± 0.5% and 0.9 ± 0.4% for 360 mana. Of the 39 Hammers of Wrath he started
in the 8 runs, 28 hit, 17 of them as the killing blow, and half of the other 11 targets lived less than 1.8 s longer.

### What Hammer of Justice is worth

`stun_uses` lays one stun with its 60 s cooldown over 4.6 hours of recorded dungeon fights (13 logs, 1 to 22 December, near level
54 or below) and counts what the stunned enemy did in those 5 s. These are upper limits: a real stun delays part of that damage
instead of removing it. The cost in mana is not in them.

| The stun goes to | Uses an hour | Damage and healing prevented a use | Ends a cast | Damage at him prevented |
|---|---:|---:|---:|---:|
| His target when ready | 92 | 212 | 5% | 3.5 ± 0.4% |
| The hardest hitter when ready | 94 | 219 | 3% | 3.6 ± 0.5% |
| Any cast in reach | 43 | 310 | 76% | 1.1 ± 0.4% |
| A cast of an enemy with mana (the cue) | 33 | 337 | 73% | 0.8 ± 0.5% |
| Only casts that heal or control | 18 | 350 | 53% | 0.3 ± 0.2% |

The most costly casts were an Alcaz Chaplain's Heal (3,187 a cast), the Frostbolt Volleys of Strashaz Enchantresses (1,151) and of
Tidemistress Ca'zass (2,256, immune), and Sandfury Witch Doctors' Flash Heal (995). Fear, Polymorph and Sleep held a teammate for
2 to 3 s on average. All 23 immune results, 20 November to 22 December, were on named enemies, nearly all bosses.

`whole_kills` plays the 8 runs above without any stun as the base (357 pulls, 48 trials). It has no enemy casts to stop.

| Hammer of Justice | Survival cost | Threat |
|---|---:|---:|
| First on 1 enemy (installed until 24 December) | -0.17 ± 0.12% | -1.30 ± 0.06% |
| Last on 2 or more | -1.03 ± 0.14% | -1.42 ± 0.08% |
| Under 35% health | +0.15 ± 0.12% | -0.09 ± 0.03% |
| Under 50% health | +0.04 ± 0.14% | -0.19 ± 0.04% |
| Under 70% health | -0.31 ± 0.12% | -0.67 ± 0.06% |
| First on a single boss, if none were immune | +0.22 ± 0.11% | -0.46 ± 0.04% |

Used last on 2 or more it saves survival cost in all 8 runs and loses more threat than that in percent. Both are inside the build's
2% ties, so it stays out of the orders. In a single pull of one enemy a ready stun saves 13 to 15% of the cost, but such pulls are
29 of 357 and hold 1.5% of a run's cost, so always having it ready there would save about 0.2% of a run. His own recorded stuns do
not hide more: it saves the same in the 21 pulls without one.

### Casts that depend on the state of a fight

`cast_conditions looks` plays the installed orders over the 8 runs above. At 88,860 free global cooldowns it also plays every other
spell, a second's wait and leaving a cast out for 6 s to the end of the pull, 4 times each. A table of the best choice for each
order, cast, number of enemies and tenth or so of mana, learned on the four earlier runs, costs the four later ones 3.0 ± 0.8%
more survival and 6.3 ± 0.8% threat. The other way round it costs 0.3 ± 0.4% and gains 0.8 ± 0.6% threat. So the number of enemies
on you is nearly all that an order needs.

`cast_conditions arms` plays single rules over whole runs, with mana carried and enemies that die from damage. This is the last
round, against exactly what the panel shows (`--panel`), with 48 trials on new dice. The marks were set before it.

| While | Survival cost | Threat | Survival cost and threat in the pulls it is for |
|---|---:|---:|---:|
| A boss alone: no Consecration (built) | -0.41 ± 0.15% | +0.44 ± 0.08% | -4.76 ± 0.96%, +2.01 ± 0.70% |
| 3 or 4 enemies, over 70% mana: Consecration last | +0.09 ± 0.12% | +0.52 ± 0.10% | -0.53 ± 0.17%, +3.79 ± 0.16% |
| 4 enemies, over 70% mana: Consecration last | -0.03 ± 0.08% | +0.44 ± 0.08% | -0.47 ± 0.15%, +3.07 ± 0.14% |
| 3 or 4 enemies, over 60% mana: Consecration last | +0.13 ± 0.11% | +0.58 ± 0.11% | -0.64 ± 0.19%, +5.07 ± 0.17% |
| Last enemy, not a boss, under 20% health: no Holy Shield | -0.10 ± 0.06% | +0.27 ± 0.06% | -0.11 ± 0.29%, +0.61 ± 0.40% |

The boss rule also holds with 250 mana more or less at every pull's start and with the other way of letting enemies die. Part
of its threat in boss pulls comes from the panel's switch to Seal of Wisdom, which it then asks for half as often. With that switch
off, the rule gives -3.16 ± 0.84% survival cost and -0.79 ± 0.51% threat there, and -0.28 ± 0.14% and +0.21 ± 0.05% over the runs. Without
Consecration on a boss at any count, the pulls with adds lose 7.6 ± 0.3% threat. The rule for 3 or 4 enemies missed its mark, a
survival cost of at most +0.05% over the runs: the pulls after it open with less mana. A dying last enemy got 7 of his 845 Holy
Shields, so that rule would change nothing.

Earlier rounds, 24 and 48 trials against a simpler panel, turned down: Consecration only from 6, 7, 8 or 10 enemies (1.8 to 7.4%
less threat), Holy Shield or Holy Strike held under 15, 30 or 50% mana (0.5 to 4.4% more survival cost), Holy Shield left out
while at most one enemy swings (+0.7%), and Holy Shield first by number of enemies or by health (no measurable change).

The logs of the 8 runs agree on threat a point of mana, damage from the log times the simulator's threat multipliers: on a boss
alone Consecration made 2.0 (24 casts), Judgement 5.6, Holy Shield 7.2 and Holy Strike 36. On 3 or 4 enemies Consecration
made 6.2 (334 casts). A point of mana kept is worth about 4.5 to 5 threat later in a simulated run.

### Fight length with your casts

Of 65 pulls in one run, 42 had kills that the log reproduces. All 840 paired trials finished alive. The rest lacked final
blows (10), had inconsistent kill times (6), no stable maximum health (4) or two killing blows on one enemy (3).

## Retired

`cooldown_timing.py` compared spending a cooldown now with saving it on logged fight windows. `cooldown_planner.py` plays
the same rule, "now against later", with health, mana and healing. The old script's results were never recorded. It ran
last at `4c9028e4`, as `tools/cooldown_timing.py`.
