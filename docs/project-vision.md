# Project vision

Build a local simulator for Phiir, the character I play in WoW: Forever. SimulationCraft and Raidbots are the reference for the decisions it should support. What changes if I equip this item? What should I cast in this fight? The addon should collect the evidence automatically. The simulator should run on my machine and return results I can use in game.

## Why I use it

When several cast orders work about equally well, I want a consistent suggestion so I can spend less attention deciding whether Holy Strike, Judgement, Swift Judgement or Holy Shield comes next. I want to watch which enemy is about to turn on another player, switch targets to hold threat, decide who needs Cleanse, or use Hammer of Justice before a caster finishes Polymorph or Hex. I make those decisions and every cast myself.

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

Use repeated disagreements to look for missing mechanics, situations I anticipated and decisions I could improve. Judge the advice by how well it predicts outcomes on later pulls. Matching my casts is a poor measure of accuracy.

## Return decisions in game

### Gear

Simulate the entire equipped loadout before and after a swap. Account for lost as well as gained effects, including set thresholds, enchants, procs and caps. Put the result in the item's in-game tooltip with the comparison slot and encounter. The score should tell me whether an item improves the outcome I care about and when a different item wins.

### Rotation

Compare legal action sequences using the project's priorities in order of importance. Give survival the most weight, including the healer's workload and damage to the group, followed by holding threat and then dealing damage. Start each comparison with the same gear, talents, resources and encounter. Model cooldowns, the global cooldown, mana, buffs, debuffs and proc state. The observed rotation supplies a comparison and a test of the rules. The simulator should be able to find a better sequence even if I have never played it.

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
