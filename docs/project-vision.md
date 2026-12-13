# Project vision

Build a local simulator for Phiir, the character I play in WoW: Forever. SimulationCraft and Raidbots are the reference for the decisions it should support. What changes if I equip this item? What should I cast in this fight? The addon should collect the evidence automatically. The simulator should run on my machine and return results I can use in game.

## Reproduce the character and the fight

Record the character's level, statistics, equipped gear and bonuses, talents, Legacy point allocation, spellbook and ranks, buffs, debuffs and consumables as they change. Keep enough history to identify the build, gear, temporary weapon enchant and active effects for a given pull. An item in a bag shows availability. A cast, aura or consumption event shows use.

Enable native logging for outdoor, dungeon and raid combat. Combine the log's timestamped events with character snapshots and the observations the addon can make during combat. Preserve the caster, target, rank, timing and stacks of relevant effects when available. Another player's debuff on a boss can change the apparent coefficient of my spell. The model needs to account for that before using the hit to estimate my damage.

Vary target count, enemy level and fight length. Distinguish ordinary enemies, elites and bosses. Model their abilities, damage schools and attack timing. Include phases, additional targets, group effects and starting resources when they affect the comparison. A long single-target boss fight and a short pull of six elites should each have a result.

## Use recorded combat to improve the simulation

Start by modeling which actions are legal, how they consume resources and time, and how hits, mitigation, absorbs, healing, threat and procs interact. Use repeated observations to estimate uncertain rules. Keep each measurement tied to the character state, patch and encounter that produced it. Check predictions on other pulls, and retain the sample size and uncertainty when the evidence is limited. An unreadable field or an unobserved effect should stay identifiable as unknown.

## Return decisions in game

### Gear

Simulate the entire equipped loadout before and after a swap. Account for lost as well as gained effects, including set thresholds, enchants, procs and caps. Put the result in the item's in-game tooltip with the comparison slot and encounter. The score should tell me whether an item improves the outcome I care about and when a different item wins.

### Rotation

Derive a rotation by comparing legal action sequences against an explicit goal, such as maintaining threat while surviving a boss's damage. Start each comparison with the same gear, talents, resources and encounter. Model cooldowns, the global cooldown, mana, buffs, debuffs and proc state. The observed rotation supplies a comparison and a test of the rules. The simulator should be able to find a better sequence even if I have never played it.

## Where it stands (`master`, 0.4.1, 10 December 2026)

The addon records snapshots (sheet stats, gear, talents, spellbook, buffs, bags and bank), pull windows and threat samples, and turns on native logging in every zone. The parser and exporter join these with the native log into model inputs. The native pull timeline tracks player debuffs and effects other players and pets apply to enemies. Legacy point allocation remains unknown.

The exporter fits conversions, coefficients and target effects from the logs and keeps each value's source and sample size. Krol'dok's five-piece proc, threat sample timing and several of the model's log-fit defaults wait on the measurements listed in the handoff. Righteous Fury's bonuses are measured to multiply, and the model multiplies them.

Item tooltips show whole-loadout swap scores per recorded encounter from a table built on the PC, including listed trinket use effects, and say when the table is out of date. A new plain-stat item gets an approximate estimate in game.

`rotation_report.py` compares the recorded casts with a shared priority and a timed search on the Zul'Farrak pulls, on the PC. In game, `/fpl rotation` shows that priority for the pull size and marks the ability to use next from the player's own casts; whether Forever lets the addon read spell IDs, cooldowns and nameplate threat in combat is still unconfirmed.

The [README](../README.md) describes the addon's features. The [handoff](../workflow/HANDOFF.md) identifies measurements and implementation work that remain open.
