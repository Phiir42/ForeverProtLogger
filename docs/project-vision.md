# Project vision

Build a local simulator for Phiir, the character I play in WoW: Forever. SimulationCraft and Raidbots are the reference for the decisions it should support. What changes if I equip this item? What should I cast in this fight? The addon should collect the evidence automatically. The simulator should run on my machine and return results I can use in game.

## Why I use it

When several cast orders work about equally well, I want a consistent suggestion so I can spend less attention deciding whether Holy Strike, Judgement, Swift Judgement or Holy Shield comes next. I want to watch which enemy is about to turn on another player, switch targets to hold threat, decide who needs Cleanse, or use Hammer of Justice before a caster finishes Polymorph or Hex. I make those decisions and every cast myself.

The addon and simulator keep three functions apart. Information tells me what is happening through brief,
unobtrusive combat cues, such as the colour on the Cleanse button when someone has a dispellable effect.
Recommendation gives the best action the model can justify from the information available, including situational
utility: whom to Cleanse first, when to switch targets, and whether to use Hammer of Justice now or hold it for a
caster. Decision stays with me: I decide what to do and press every button. Wanting to decide does not mean fewer
cues or a smaller model. Develop all three wherever the Forever API, the evidence and Blizzard's addon policy
allow, and add a cue only when it is worth the screen space.

No mechanic is left out of the model because I can judge it myself. Those are often the most interesting decisions
to work out. Using Hammer of Justice at once on a primary target that can be stunned can be the best way to cut
incoming damage, and holding it for an expected Polymorph or Hex can be better in another pull. The simulator should
compare both, give the cost of each and name the circumstances that change the answer. Where the live API keeps a
recommendation from being accurate in combat, study the decision offline with simulation, encounter history and
counterfactuals after the run. A limit on what the addon can show live is not a limit on what we model.

I also enjoy finding out how accurately I can model a game I know well. A result that surprises me and holds up against later pulls is worth investigating even if it changes little about how I play. I want to understand when to trust my intuition, when to revise it and where the simulator still misses something.

## Reproduce the character and the fight

Record the character's level, statistics, equipped gear and bonuses, talents, Legacy point allocation, spellbook and ranks, buffs, debuffs and consumables as they change. Keep enough history to identify the build, gear, temporary weapon enchant and active effects for a given pull. An item in a bag shows availability. A cast, aura or consumption event shows use.

Enable native logging for outdoor, dungeon and raid combat. Combine the log's timestamped events with character snapshots and the observations the addon can make during combat. Preserve the caster, target, rank, timing and stacks of relevant effects when available. Another player's debuff on a boss can change the apparent coefficient of my spell. The model needs to account for that before using the hit to estimate my damage.

Vary target count, enemy level and fight length. Distinguish ordinary enemies, elites and bosses. Model their abilities, damage schools and attack timing. Include phases, additional targets, group effects and starting resources when they affect the comparison. A long single-target boss fight and a short pull of six elites should each have a result.

## Use recorded combat to improve the simulation

Start by modeling which actions are legal, how they consume resources and time, and how hits, mitigation, absorbs, healing, threat and procs interact. Use repeated observations to estimate uncertain rules. Keep each measurement tied to the character state, patch and encounter that produced it. Check predictions on other pulls, and retain the sample size and uncertainty when the evidence is limited. An unreadable field or an unobserved effect should stay identifiable as unknown.

### Explain surprising results

One result that surprised me was the simulator favoring Retribution Aura against one enemy and Devotion Aura against several. What made the choice change for those pulls? Compare the same fights with each aura. Show how much damage the group avoided, how much healing was needed and what changed in threat and damage dealt. Vary enemy count and attack timing separately to see which assumptions change the answer. Show the size of the difference alongside the measured error before generalizing to other fights.

### Learn from disagreements

When I choose a different action, first ask what was happening at that moment. If I used Hammer of Justice instead of Holy Strike, did the log show an enemy cast and an interrupt? What might have happened if I had followed the suggestion? Separate what the log shows from what the simulator estimates. If we cannot tell whom a spell would have hit or what it would have cost the group, say so.

A deviation from the suggestion is not a mistake by default. It may show information the simulator lacks,
something I anticipated, an equally good alternative, an error in my judgment or an error in the model. Report
which of these the evidence supports, or that it cannot tell them apart.

Use repeated disagreements to look for missing mechanics, situations I anticipated and decisions I could improve. Keep a running record of the situations where my choice did better than the simulator predicted for its suggestion, and the reverse. Keep conclusions the log supports apart from counterfactual estimates. The simulator's estimate of what its own suggestion would have done is not independent proof that the suggestion was right. Judge the advice by how well it predicts outcomes on later pulls. Matching my casts is a poor measure of accuracy.

### Treat my habits as hypotheses

How I usually play is a hypothesis to test, not a rule, unless I have stated it as a preference or a constraint.
Saving long cooldowns for bosses and rarely drinking between pulls are habits. Keeping Pursuit of Justice for
movement is a preference, and keeping Smelting Pants out of combat sets is a constraint. Look for ways to improve my
play, including assumptions built into how I play now, and say when a habit costs survival, threat or damage and by
how much against the measured error.

### Judge a forecast by the decisions it changes

When a forecast misses, find which gear, rotation and cooldown recommendations would have changed had the
encounters been predicted accurately. A large error that changes no decision matters less than a small one that
changes the advice. Keep the original forecast unchanged as independent evidence, and compare later corrections
with it.

## Return decisions in game

### Gear

Simulate the entire equipped loadout before and after a swap. Account for lost as well as gained effects, including set thresholds, enchants, procs and caps. Put the result in the item's in-game tooltip with the comparison slot and encounter. The score should tell me whether an item improves the outcome I care about and when a different item wins.

### Objective

The objective is a weighted trade-off. Its order reflects what a good tank does.

1. Survive. A dead tank does no damage and lets the group die. Taking less effective damage, counting mitigation and
   self-healing, lowers the risk of dying and the load on the healer.
2. Hold threat. Without it the enemies attack the group and the tank isn't doing the job.
3. Deal damage. Enemies that die sooner do less damage, cost the group less mana and other resources, and leave less
   time for something to go wrong.

A small loss on a higher priority can be worth a large gain on a lower one. The weights must come from data. The
current code approximates this with ties: it keeps the orders tied for the best survival, then those tied for threat,
then picks on damage. It doesn't trade a survival loss beyond its error margins for more threat or damage.

### Rotation

Compare legal action sequences using the project's priorities in order of importance. Give survival the most weight, including the healer's workload and damage to the group, followed by holding threat and then dealing damage. Start each comparison with the same gear, talents, resources and encounter. Model cooldowns, the global cooldown, mana, buffs, debuffs and proc state. The observed rotation supplies a comparison and a test of the rules. The simulator should be able to find a better sequence even if I have never played it.

### Cooldowns over a whole run

Choose when to use long cooldowns and item use effects over the whole dungeon run with the same
[objective](#objective). Account for when each cooldown is ready, the encounter's timing, where the targets stand,
how long the remaining enemies will live, later chances to use it and the uncertainty about what comes next. The
best plan in hindsight, knowing every pull of the run, is a theoretical comparison. A recommendation uses only what I
could know at the time. Treat when to activate an item separately from whether to wear it: compare wearing it all
the time, wearing the alternative all the time and swaps I could make, under Forever's equipment and cooldown rules,
and say whether the gain is worth managing the swap.

### Ties and display

Treat differences within the simulator's measured error as ties and use the documented tie-break to give a consistent suggestion. Keep the combat display brief. Save the detailed comparison for after the pull.

## Current implementation

The addon takes character snapshots, records pull windows and samples threat.
The PC export joins those observations to the native combat log. Exact spell
IDs survive snapshot trimming. The export accepts a creature type only when
the saved target GUID matches a native attacker and the observations agree.
Legacy point allocation and some in-combat fields remain unknown.

The event simulator replays timed actions, enemy swings, mitigation, mana,
heals and changes in maximum health. The [validation record](parser-validation.md)
separates measured outcomes from estimates. One diagnostic fixes recorded
swing outcomes to isolate errors in mitigation. Ordinary comparisons roll
new outcomes so a different loadout can change avoidance and blocks.

The PC builds rotation and gear tables from the same level-weighted dungeon
history. Where the log contains enough complete fights, the simulator tracks
individual enemies until death, applies recorded party damage and models the
group healer. The rotation search checks the effect of removing abilities
before publishing an order. The panel uses that order, the current pull
and readable cooldowns and resources to suggest the next cast.

Item tooltips compare swaps by encounter. Conditional scores include the
rest of the swap, and items selected for a complete set can show the cost
and benefit of that set. Estimates for unseen items cannot price every
effect. The [user guide](user-guide.md) explains the displays and the
[client checklist](../workflow/IN_GAME_CHECKS.md) lists unverified behavior.
The [handoff](../workflow/HANDOFF.md) identifies open model work.
