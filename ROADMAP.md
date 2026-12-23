# Roadmap

Chris selects each assignment. Priorities here guide proposals and do not start work.

Chris plays a protection paladin in WoW: Forever, levelling through dungeons with a group healer. The addon and the
PC tools exist to make those runs safer and faster: score gear for the situation, suggest the next cast, and prepare
and review each dungeon run. The project has two purposes of equal standing: lower the attention Chris spends on
routine casts so he can make the interesting decisions, and build a simulator accurate enough to explain the game
and surprise him with results that hold up on later pulls. The [project vision](docs/project-vision.md) describes
the full scope.

This file lists the current milestones in order. Each has a measure that says when it is done. Work that serves no
milestone and not the situational decision support below waits. Update this file when a milestone is done or Chris
changes its order.

## How progress is measured

Measure outcomes in play and the simulator's error against the logs, not the code review score. The numbers come
from the [accuracy benchmark](docs/advice-rules.md#accuracy-benchmark) in CI, the replay and holdout reports in
[parser validation](docs/parser-validation.md), and the after-run report the PC writes for each dungeon run
(`pipeline/after_run.py`). Accuracy on encounters the simulator has not seen counts most: each new run is scored
against the prediction saved before it.

Judge the advice by the outcomes it predicts on later pulls, not by how often it matches Chris's casts. A
disagreement between his play and the advice is a question, not a mistake: it may show information the model lacks,
something he anticipated, a tie within error, an error in his judgment or an error in the model. Keep what the log
shows apart from what the simulator estimates, and don't count the simulator's estimate of its own suggestion as
independent proof that the suggestion was right.

Understanding a mechanic or improving prediction can justify work even when the change in play is small.

Chris's observed habits are hypotheses to test, not rules, unless he has stated them as a preference or a
constraint ([advice rules](docs/advice-rules.md) list those). Saving long cooldowns for bosses and rarely drinking are habits. A forecast
error is judged by the gear, rotation and cooldown recommendations it would have changed, and the original forecast
is kept unchanged as independent evidence.

Two rotation orders that differ by less than the simulator's measured error are tied. Don't spend work separating
them. A refactor that does not change results needs a reason from a milestone below, such as a file that blocks
the next change.

## 1. Plan before the pull, coach after the run

In instances the client hides creature names, IDs and types, so the addon can't tell most mobs apart during a
pull (see [handoff](workflow/HANDOFF.md), "Dungeon mob identification"). Advice that depends on the mob kind moves
out of combat: a per-dungeon card before the run (which mobs live long enough for Crusader and Judgement, which
are Undead or Demon for Exorcism, which flee, which cast) and a report after it.

The after-run report reviews disagreements rather than listing Chris's departures from the advice as losses. For
each one it shows what the log recorded at that moment (an enemy cast, an interrupt, a target change, the healer
under attack), the simulator's estimate for Chris's action and for the advice, and which explanation the evidence
supports: information the model lacks, something Chris anticipated, a tie within the measured error, a likely
misplay or a model error, or that the evidence can't separate them. Disagreements carry over between runs, so a
repeated one points to a missing mechanic.

Done when, for three consecutive dungeon runs without manual steps:

- the dungeon card and the pre-pull seal advice are in game before the first pull;
- the after-run report scores the run against the prediction made only from data recorded before the run (today a manual step, `pipeline/pull_sim_report.py --validate`);
- the after-run report is written within 15 minutes of the run's last pull and reviews the three largest
  disagreements between Chris's play and the advice as above, each with its measured or estimated difference in
  health, threat or mana and a label saying which;
- a running record across runs lists the situations where Chris's choice did better than the simulator predicted
  for its advice, and the reverse, separating outcomes the log shows from counterfactual estimates;
- the Ragefire Chasm identity probe has been read, and each signal it found plain is either used or recorded as
  unusable (`workflow/IN_GAME_CHECKS.md`, "Mob identity reads in a dungeon").

Track per run: deaths, lowest health, pulls where a mob left Chris for another player, and mana at the end.

## 2. Predict survival within the healer's margin

Survival comes first in the objective. One recorded pull is one draw of the healer's timing, so a single
pull's lowest health stays about 6.8 points from the prediction on average even when the predicted range is
right (see [healer replays by pull size](docs/parser-validation.md#healer-replays-by-pull-size-and-attacks-on-the-healer-17-december-2026)).
Chris chose on 17 December to measure the range and the death risk instead of the single-pull error.
`pipeline/incoming_healing.py --report rows/*.json --calibration` prints the table.

On 17 December, over 1,002 healed pulls, the log fell inside the simulated 5th to 95th percentiles on 90%. The
simulator has modeled attacks on the healer since that day: the number of enemies gives the chance of one, and an
attacked healer heals you about half as often. With that rule 7.7 deaths were expected against 9 logged. Lowest health
was predicted 2.0 points too high in pulls of 13 or more attackers and 4.6 points too low in the 13 attacked pulls
([the healer under attack](docs/parser-validation.md#the-healer-under-attack-17-december-2026)). Your threat doesn't
change the chance of an attack. Over 49 logs to 22 December, 10% more of it would have saved 0.09% (0.03% to 0.17%) of
the survival cost through the healer, too little to model
([threat and attacks on the healer](docs/parser-validation.md#threat-and-attacks-on-the-healer-22-december-2026)).

Done when:

- the log's lowest health falls between the simulated 5th and 95th percentiles on 85% to 95% of healed
  pulls, in each pull size and in pulls of 13 or more attackers;
- the mean difference between simulated and logged lowest health is within 2 points in each of those groups;
- predicted deaths across the healer replays are within a factor of 1.5 of the logged deaths;
- the full replays of Alcaz Prison and Maraudon stay within the accuracy benchmark's tolerance in CI.

## 3. Use long cooldowns over whole runs

Saving long cooldowns and trinket use effects for bosses is a habit, not a constraint (Chris, 19 December). The gear
scores count a use on the share of pulls where a rule that knows only the run so far spends it
(`model/item_effects.USE_POLICY`, `pipeline/cooldown_runs.py`). Choose each use over the whole run, with the usual
objective, from cooldown readiness, encounter timing, target positions, remaining enemy lifetimes, later chances
and uncertainty about the pulls to come. This ranks above the
milestones after it because it changes what the game recommends for survival on every run, on evidence already
recorded.

Done when:

- the whole-run study (`pipeline/cooldown_runs.py`, beside `pipeline/whole_runs.py`) compares a use policy that
  knows only the run so far against the hindsight-best plan for the same run and against saving for bosses, on
  recorded runs, with the gap between the policy and hindsight and the measured error;
- the policy replaces `BOSS_READY` in the gear scores and in-game advice, or is shown tied with it;
- for Chained Essence of Eranikus, activation timing and equipment choice are reported apart: wearing it all the
  time, wearing the Jewel of the Guard Captain all the time and feasible swaps under Forever's equip and cooldown
  rules, with whether the swap's gain is worth the management.

## 4. Explain and stress-test recommendations

A recommendation is worth more when the simulator can say why it holds and what would change it. The comparison of
Devotion and Retribution Aura by enemy count is the model: the same fights with each choice, the group damage
avoided, the healing needed, the change in threat and damage, and the enemy count and attack timing varied apart.

Done when:

- the installed aura, the pre-pull seal, the ability order for each pull size and the top gear pick each have a
  report that varies one assumption at a time (enemy count, enemy swing timing, healer model, proc rates, kill
  time) and gives the value at which the choice changes, beside the measured error;
- the PC refresh rebuilds those reports with the tables, and a choice whose margin is inside the error is shown
  as a tie.

## 5. Prepare for level 60 content

Use the latest verified snapshot for Chris's current level. For dungeons he hasn't visited yet, the simulator
uses projections. On 16 December, damage taken on first visits was predicted 26% low on 2-4 attacker pulls and 12% low
on 5+, because projections pick trash uniformly where the real dungeons have mostly elites.

Since 17 December projections draw trash by the classic placements and take the dungeon's ordinary share from them
([spawn counts](docs/parser-validation.md#spawn-counts-in-projected-dungeons-17-december-2026)). Held out on the
Uldaman, Zul'Farrak and Maraudon first visits, 5+ pulls are within 3% of the log, but 2-4 pulls are still 25% low
and single bosses 25% low. The 2-4 error comes from Uldaman, predicted before any catalog creature had a measured
health to tell elites from ordinary template enemies, and from how a dungeon spreads its ordinary creatures between
small and large pulls, which neither the placements nor the templates predict well.

Every dungeon from here to 60 is a first visit, so the cost of a forecast error is paid on each one. The Sunken
Temple forecast of 19 December predicted damage taken 63% to 116% too high by pull size
([forecast against the run](docs/parser-validation.md#sunken-temple-first-visit-forecast-against-the-run-19-december-2026)).
The gear picks, ability orders and aura built from that forecast match those built from the run's own pulls within the
measured error, and no installed cooldown decision reads a forecast
([comparison](docs/parser-validation.md#boss-advice-and-cooldown-plans-from-the-sunken-temple-forecast-22-december-2026)).
The one change was casting Consecration at low opening mana on 5+ attackers. A more accurate forecast would therefore
have changed little of the advice for that run.

Done when:

- projected dungeons draw their trash from spawn counts, and first-visit damage taken per second is within 15%
  of the log on each attacker band over the next three first visits;
- the gear plan and talent order run to level 60 on the event simulator, refreshed by the PC at each level;
- each dungeon from level 52 to 60 has a prep card before Chris first enters it.

## 6. Keep the advice running unattended

The PC service already installs released code, rebuilds tables, checks the addon in game, restarts itself on new
service code, retries refused renames, and shows a failed update or build, stale tables or a stopped service on the
minimap button. Remaining work:

- the open items in `workflow/HANDOFF.md` about the shared virtual environment and Windows PowerShell 5.1
  deployment;
- in-game self-checks for each remaining item in `workflow/IN_GAME_CHECKS.md`, so nothing on that list needs a
  manual test.

Done when a week of play passes with no install, table build or self-check failure that needs an agent or Chris.

## Situational decision support

This continues alongside the milestones. The addon keeps three functions apart: information (brief, unobtrusive
cues about what is happening, such as the Cleanse overlay's colour by dispel type), recommendation (the best action
the model can justify from what is readable, including situational utility) and decision (Chris decides and presses
every button). Develop all three wherever the Forever API, the evidence and Blizzard's addon policy allow, and add a
cue only when it is worth the screen space.

- Keep the Cleanse overlay. Model whom to Cleanse, how urgently and whether it is worth the global cooldown.
- Build the planned Hammer of Justice cue from enemy cast bars (handoff, "Dungeon mob identification" item 5) if the
  cast bars prove readable. In the simulator, compare using Hammer of Justice at once on the primary target with
  holding it for another enemy's Polymorph or Hex, give the cost of each and name what changes the answer.
- Target switching, interrupts and dispels stay open for future recommendations.
- No mechanic is left out of the model because Chris can judge it himself. Where the live API blocks an accurate
  recommendation in combat, study the decision offline with simulation, encounter history and counterfactuals
  after the run.

## Not planned

- Raising the code review score for its own sake.
- Rotation differences smaller than the simulator's measured error.
