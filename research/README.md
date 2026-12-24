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

None of these changed the installed advice. All are from December 2026, near level 54 or below. ± is two standard errors, which leave out the simulator's own error.

| Question | Answer | Tool and evidence |
|---|---|---|
| How far can an assumption move before the installed advice changes? | Devotion beats Retribution in every pull size by 4.0 to 6.3% of the survival cost, with no flip inside the recorded range. The seal before trash is close to a tie. [Details](#what-would-change-the-installed-advice) | [`flip_maps`](docs/flip-maps.md), `ecad7bd5`, [pull request 494](https://github.com/Phiir42/ForeverProtLogger/pull/494) |
| When should each long cooldown be spent? | Potions on cooldown and the emergency cues on every pull save a little each. No single cooldown passes the build's margins. All fitted rules together save 4.0% of the survival cost, and most of the added uses are potions. | [`cooldown_planner`](docs/cooldown-planner.md), `5607a17`, [record](../docs/parser-validation.md#when-to-spend-each-long-cooldown-22-december-2026) |
| How hard should mana be spent in each pull, and when is drinking worth it? | No plan without waiting passes the margins, even with the whole run known. Drinking while you stand still anyway costs no time and helps. | [`run_planner`](docs/run-planner.md), `37ed8fc`, [record](../docs/parser-validation.md#plans-for-spending-mana-over-whole-runs-22-december-2026) |
| Does more threat keep enemies off the healer? | Yes, by too little to model. 10% more threat saves 0.09% of the survival cost. Judgement of Fury brings an enemy back in 97.8% of its next swings. | [`healer_attacks`](docs/healer-attacks.md), `f1404f9`, [record](../docs/parser-validation.md#threat-and-attacks-on-the-healer-22-december-2026) |
| Can the party simulation predict who dies? | No. On held-out logs it forecast 23.1 deaths against 12 recorded, 7.0 of them the right player. | [`party_study`](docs/party-validation.md#researchparty_studypy), `82f7c5a`, [record](../docs/parser-validation.md#party-replay-rules-against-the-log-22-december-2026) |
| Would attacking loose enemies have saved anyone? | Not measurably. Teammates take 3.1% less damage and you take 0.7% more than in the control, with no saving in deaths. | [`party_sim`](docs/party-sim.md), `82f7c5a`, [record](../docs/parser-validation.md#attacking-loose-enemies) |
| How well does the simulator time kills? | The last kill was 1.31 s off on average. [Details](#fight-length-with-your-casts) | [`dynamic_fights`](docs/dynamic-fights.md), [pull request 489](https://github.com/Phiir42/ForeverProtLogger/pull/489) |
| What would one different cast have changed? | A viewer for one run. The answer depends on the run. | [`dungeon_replay`](docs/dungeon-replay.md), [pull request 485](https://github.com/Phiir42/ForeverProtLogger/pull/485) |
| What is mana worth between pulls? | Mana per 5 s, Intellect and Spirit gave 1.7, 1.4 and 11 times what the gear scores counted, because a trial opened at the recorded mana whatever you wore. With the mana restored since the last pull, the scores count 81 to 87% of it. [Record](../docs/parser-validation.md#mana-restored-between-pulls-24-december-2026) | `mana_income`, `5bd997dd` |
| Should the panel tell you to cast Cannibalize between pulls? | No. Casting it after every pull that ends under 65% mana near a corpse adds about 3 casts a run and 0.9 ± 0.1% threat, and your gaps with a cast were about 13 s longer than like gaps without one. [Record](../docs/parser-validation.md#cannibalize-between-pulls-24-december-2026) | `cannibalize`, then `mana_income --sit`, `58871ebd` |
| What should you wear and press when you play alone? | A tool to run on request for the current character and gear. At level 54, alone: Retribution in every fight and no Hammer of Justice. With 20 s between fights, that saves 3.8 ± 0.4% of the time spent fighting and sitting. After long pauses, Consecration last (then Hammer of Wrath on one enemy) as well makes a fight 21% shorter, 18.1 s against 22.9 s. No owned item was better than the worn one. Packs are simulated only. | [`solo_play`](docs/solo-play.md), `46940b7a` |

## Checks behind values the advice uses

These repeat a measurement that a live value rests on. Keep them while the value is in use.

| Value | Tool | Record |
|---|---|---|
| The cloud of Chained Essence of Eranikus (`item.chained_essence_cloud` in the [facts](../docs/facts.md)) | `cloud_check LOG...` | the fact's evidence |
| The healer under attack (`healer.attacked`), and half a point of threat per point healed (`threat.heal`) | `healer_attacks` | [constants](../docs/parser-validation.md#the-constants-for-an-attacked-healer) |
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

### Fight length with your casts

Of 65 pulls in one run, 42 had kills that the log reproduces. All 840 paired trials finished alive. The rest lacked final
blows (10), had inconsistent kill times (6), no stable maximum health (4) or two killing blows on one enemy (3).

## Retired

`cooldown_timing.py` compared spending a cooldown now with saving it on logged fight windows. `cooldown_planner.py` plays
the same rule, "now against later", with health, mana and healing. The old script's results were never recorded. It ran
last at `4c9028e4`, as `tools/cooldown_timing.py`.
