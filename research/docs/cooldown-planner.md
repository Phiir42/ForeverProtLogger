# When to spend each long cooldown (cooldown_planner.py)

`research/cooldown_planner.py` plays your recorded dungeon visits on the event simulator and compares ways to spend each
long cooldown you have now. It covers Templar's Bulwark, Lay on Hands, Divine Shield, Divine Protection, Blessing of
Protection on yourself, a Superior Healing Potion, a Superior Mana Potion and the cloud of Chained Essence of Eranikus,
as far as the newest snapshot shows them in your spellbook, your bags or on you. It writes a report and changes no advice
or scores.

Run it on the desktop from the checkout root.

```powershell
.venv\Scripts\python -m research.cooldown_planner --out inputs\local-comparisons\cooldowns.md --json inputs\local-comparisons\cooldowns.json
```

It reads the newest export whose snapshot is whole, the save, `dungeon-history.json`, `RotationData.lua` and the combat
log of every session in the history. `--work` names the folder with the first four (default `inputs\auto`) and `--sv` the
save (default the copy in that folder's `save-copy`, else the game's). `--log` reads one combat log alone and can be
repeated. The newest export is the one written last, so a copy of the folder has to keep the times of its files. The
report names the snapshot it used.

`--trials` sets how often each visit is played with each rule (default 16) and `--seed` the first dice. `--last 2` tries the
rules on the two newest visits. `--only "Lay on Hands"` compares one cooldown and can be repeated. `--fights` is described
[below](#how-a-visit-is-played). `--workers` sets the processes (default `FPL_SIM_WORKERS`, else one fewer than the CPUs,
at most 8). The report prints unless you give `--out`, and `--json` also writes every number. Keep both files on the PC.

## What it compares

One cooldown at a time follows another rule while the rest follow the habit. The habit is how the logs show you play:
Templar's Bulwark at its cue on any pull, Lay on Hands and Divine Shield at their cues on boss pulls, the cloud at the
first contact with a boss, and a potion at each second where the log of that visit shows one. The evidence for each part
is in `cooldown_spends.habit`.

| Way | When it spends |
|---|---|
| never | not at all |
| bosses only | at its cue on boss pulls. Without a cue, on cooldown there |
| cue | at the installed emergency cue on every pull (`carried_runs.LADDER`), for Blessing of Protection at the 15% that `whole_runs.py` studied |
| on cooldown | as soon as it is ready. A potion waits until all of its restore fits, Lay on Hands until half health |
| one limit | at one limit for every pull, the one that earned the most on earlier visits. A cue in the addon holds one |
| now against later | where a use now is worth at least the best one expected within the next recharge |
| fitted | at the limits that earned the most on earlier visits, by the number of attackers |
| fitted, boss known | the same, with separate limits for boss pulls |
| route known | at one limit for each pull, planned on this very visit but on other dice |
| hindsight | at the moments of each trial whose uses add up to the most, dice included |

Nobody can play the last two. Hindsight picks from the moments that a limit can pick and values each use alone. Several
uses together can earn less than their sum, so it is no strict upper limit, and the report gives both the sum and what
the plan earned when played. The route shows how much of it is knowledge of the dungeon and how much is luck.

The report also plays whole kits: no long cooldown at all, every installed cue on every pull, and all fitted rules at
once. A separate table plays the installed cues with Lay on Hands at 30, 40, 50 and 60% of health instead of 20% and
compares each with the installed ones.

## What a rule may read

A rule reads your health or mana as a share of the maximum, how many enemies attack you, whether the cooldown is ready,
Forbearance and how many potions are left. The client hides your health and mana from the addon in combat, but it lights a
marker while either is under a share that the addon chose. So a limit such as "under 70% with five attackers" can become
a cue, although the addon never learns the number. The cloud reads only the number of attackers.

No save has shown yet that the addon can tell a boss pull in combat, so a rule with separate limits for bosses is offline
knowledge for the addon. You can still follow it.

## How a visit is played

A visit is one dungeon run with a healer, at least 8 pulls and enemies near your level (`run_trials.near`). Its pulls play in
order with the installed orders, as in [the whole-run comparison](../../docs/tools/reports.md#advice-orders-over-whole-runs-run_orderspy).
Mana, cooldowns and Forbearance carry from pull to pull, so a use can keep another from going out later. A use also
changes your health, the healer's casts and whether you die. Every way meets the same dice.

The spells take today's cooldowns and the immunities today's length from the tooltips in the snapshot. A visit starts with
everything ready and with the potions that the snapshot's bags hold. A potion that the log shows is taken out of the
recorded pull. The habit drinks it at the same second out of those bags, and it starts the cooldown that the potions
share. What the Satchel of Potions gave you stays in the pull, because that trinket has its own cooldown.

Enemies come, hit and leave at their recorded times. Extra damage then ends nothing sooner, so the cloud is played with
enemies that die from damage on the pulls whose log shows every death (as in
[the fight-length study](dynamic-fights.md#what-ends-a-fight)). `--fights` plays every cooldown that way and serves as a
second opinion on the immunities, because Divine Protection and Blessing of Protection stop your own attacks.

## The price of an immunity

Under an immunity your enemies turn on the group, and the simulator leaves out what they do there. The tool adds it to
the survival cost at the rate of the damage that the rest of the group takes. Of each swing kept off you, another member
takes the share in `config/facts.yaml` (`loose.moved`), and of the other damage the share in
`cooldown_spends.TURNED_OTHER`. Blessing of Protection turns swings only.

`cooldown_windows.py` checks that price. It reads every immunity in the logs of the visits and compares what the enemies
dealt the group in it with as many seconds before. The report gives both sums.

Two things have no price: the death of another member, and the heals that you lose while the enemies attack the healer.
The report therefore gives how many times the price would cancel the saving, and in how many uses one death of another
member would. An immunity keeps the habit unless its saving passes the build's margins, holds without the visit that
helps it most, and the logs hold enough uses with few enough deaths of others to rule that rate out
(`cooldown_answers.doubts`).

## How a rule learns

The tool first plays each visit without the cooldown and notes when health, mana or the number of attackers first passed
each limit in each band. It plays the pull again with one use at each of those moments. The difference in survival cost,
threat and damage is what that use was worth. Where the use also moves another cooldown, the pulls after it are played
again until every other cooldown stands as it would have.

The fitted rule adds those uses up for every set of limits, a recharge apart and no more than the potions you carry. It takes
the set that saved the most survival cost over the visits that ended before the one it is tried on. Visits count less the
lower your level was (`rotation_cumulative.weigh`), and visits more than 12 levels lower are left out. Sets within two
standard errors tie, and the tie goes to more threat and then more damage, as in `run_trials.verdict`. A use there starts
the recharge, so a limit wins only where a use now is worth the later ones it blocks.

"Now against later" estimates those two sides apart. Both are means over the same earlier visits. The later side is the
use with the highest expected worth in the recharge after the moment, not the one that turned out best.

The report ends each cooldown with a check of the sums: what the fitted rule saves on the scored visits when single uses
are added up, and when the visit is played in full.

## Reading the report

The report starts with a short answer for each cooldown. The fitted rule alone decides whether anything beats the habit,
because the best of ten ways on the same visits looks better than it is. If it does, the answer names the simplest way
that beats the habit too and that no richer way beats. The order is the cue, on cooldown, one limit, the fitted limits.
Other ways that beat the habit are only named. The answer gives the saving again without the visit that helps it most.

The limits in the answer are for the next visit, learned from every visit so far. The saving was earned with the limits of
each visit, learned from the visits before it. Each cooldown's last table lists them.

Survival cost is in pools of the group healer's mana (`survival_cost.py`): the healer's work, your lowest health, the
damage the rest of the group takes, and two pools for a death. Every change is a mean per visit against the habit with two
standard errors over the visits. It leaves out the simulator's own error, which the section on the replay against the
logs shows for the casts that were really made. Visits carry the date of their first pull in the log's local time.

Each way is judged twice. By the paired error it is better when its survival cost is lower by more than two standard
errors, or when survival ties and its threat is higher by more than two (`run_trials.verdict`). By the build's margins two
ways tie within 2% of the lower survival cost and then within 8% of the threat and the damage
(`survival_cost.safe_rows`, `live_encounters.select`). A way that passes only the first is better by too little to
change what the game shows.

A rule with no effect still passes the paired error now and then. The report gives that chance for its number of visits
(Student's t) and the chance that at least one of its fitted rules passes. Trust a verdict more when related ways agree
with it.

"Of hindsight" is the share of what the plans in hindsight save over never using the cooldown.

The table of uses per pull has the bands of `USE_POLICY` in `model/item_effects.py`, which values trinkets with a long
cooldown.

## What it leaves out

- Health, seal, Holy Shield and Consecration at the start of a pull are as recorded. A visit goes on after a death.
- The group healer never dies and never runs out of mana. The Lay on Hands cue at 20% was chosen on
  pulls with and without a healer ([15 December 2026](../../docs/archive/validation/2026-12-15.md)), so a saving here does not
  settle it.
- The death of another member and the heals you lose under an immunity have [no price](#the-price-of-an-immunity).
- Blessing of Protection on yourself replaces your own Blessing of Kings, and the tool keeps the Kings.
- A potion restores its tooltip's mean, and what it costs you to replace is not weighed. Items take no global cooldown
  and wait for a cast to end.
- Each rule is fitted with the other cooldowns on the habit. "All fitted" in the table of whole kits shows what they do
  together.
- The habit's cue limits were chosen on 15 December 2026 from pulls that include five of the visits scored here. The
  fitted rules have not seen the visit they are tried on.
