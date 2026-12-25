# Project vision

**I want a personal theorycrafting simulator for my Protection Paladin in WoW Forever.** What I value most
is being able to ask a question about my character, compare alternatives, and understand why the answer
changes. For example, when does a faster weapon make up for losing spell power? Would the answer change
if I pulled eight enemies or played with a different healer?

My second priority is demonstrably playing better. I expect to learn the mechanics and gain confidence in
the advice as we test predictions against actual play. I also enjoy studying obscure mechanics for their own
sake. Keep those studies in [research](../research/README.md), available on demand without slowing ordinary
updates or adding controls to the addon.

The addon is the simulator's in-game interface. It records what it can, helps me prepare, and highlights
the next action in time to use it. I choose the pull, the target, and every button press. The desktop runs
the simulations. I use Claude and Codex outside the game to investigate results and plan my character.

## My plans for level 60

Dungeon tanking comes first. When solo, I expect to spend most of my time questing, grinding reputation,
and farming large packs. Study difficult solo encounters and individual raid fights when I ask. My raid
plans are open. For now, consider PvP rewards as possible upgrades for PvE.

Keep the scope to this character. Test any legal Paladin talent distribution for tanking, including unusual
hybrids. Dedicated Retribution and Holy roles and other characters can wait. Respeccing is expensive.
Compare the best build for each activity with a single versatile tank build and the best pair I could keep
with dual specialization. Show what I give up with each choice. Use my actual talents in the addon.

## Objective

**In a dungeon, minimize the expected time the party needs to finish while keeping everyone safe.** Solo,
maximize sustained progress between fights as well as during them, with enough reserve for unexpected enemies.

This is the goal for future comparisons. The [live scoring rules](advice-rules.md#advice-and-scores) still
prioritize survival, threat and damage. The rotation selector keeps alternatives tied on survival, compares
threat adjusted for mana, then uses damage. Changing the objective, safety limits or tie-breaks in game needs
a separate decision from Chris and the applicable [review](../REVIEW.md).

### How much survival is enough?

Set a safety standard from ordinary play and reasonably foreseeable disruptions. Include delayed or interrupted
heals, unlucky bursts, early attacks by damage dealers, missed actions and extra enemies. Check which problems
occur together. Use a distribution of competent teammates drawn from my history, accounting for the current
party and available buffs. Avoid assuming perfect play or designing for every imaginable disaster.

Compare strategies on matched encounters. Identify cases where my choice turns survival into a death, including
a teammate's death. Check party wipes separately. Allow only negligible added risk. A time saving cannot excuse
an unsafe choice. Never price a death or wipe in minutes to justify taking that risk.

Use my actual play as a check and the safest feasible alternative to understand what is possible. Neither defines
the safety standard. Estimate how much interruption each strategy can withstand and how often it needs emergency
help. Count a defensive response only to the extent that it is available, I can see the danger and I can act in
time. Carry the spent cooldown into later pulls.

The acceptable risk limits remain open. A small sample with no deaths cannot establish them. Where safety is
uncertain, prefer the better-supported safe choice. Keep failed and incomplete pulls available to test safety
even when they cannot tell us how long a successful fight would take.

### What saves time?

Compare equivalent progress across sequences of pulls. Count combat, travel and additional waiting once.
Carry health, mana and cooldowns forward. For example, I wait until the healer finishes drinking and usually
drink at the same time. When the healer is ready I often pull despite low mana. Test that pattern against
recorded behavior. Saving mana matters when it changes a later decision, preserves safety or reduces a delay.
Moving a drinking break one pull later may save no time at all.

Include the effect of my choices on everyone else's performance. A shield can help the group finish faster if it
lets the healer attack or makes a larger pull safe. A support cast can be worth losing personal damage. Regaining
a dangerous enemy may take priority over everything else. Chasing a dying enemy that poses little danger may
cost the group more than leaving it alone.

Use only what I could know at the time. Estimate later encounters from history. Keep exact knowledge of the
route for offline comparisons. Adapt to the pull I actually made. When safe choices are tied within measured
error, prefer manageable execution, stable advice and fewer unnecessary switches. Given a choice of equally
practical, equally fast safe pulls, I enjoy the larger one.

## Before a dungeon

I want one preparation panel with readable rows, familiar icons and the most important changes visible first.
Start with general advice, let me select a dungeon before travelling and recognize it on entry. Give useful
first-visit advice and refine it with my runs.

- Show the recommended set, actual swaps, and worthwhile drops in the selected dungeon. Include enemy types,
  terrain, and boss mechanics where they change a decision. Put lessons from previous losses here in context.
- Recommend a blessing for each party member and an aura for the group. Respect requests and account for buffs
  already provided. Include the time, mana and lost cast when comparing switches.
- Show opening sequences by situation in cast order. Keep ordinary blessing, aura and rotation cues in their
  usual places during play.
- Give consumables a separate toggleable checklist reachable from preparation. Show useful options, what I own
  and reminders for effects I choose to maintain. Enable emergency health potion cues by default and let me
  opt into mana potion cues. Keep a baseline without routine consumables. Compare it with inexpensive options
  for ordinary dungeons and, on request, the best compatible combination for difficult content. Show the extra
  cost and benefit of each.

## During a pull

Highlight the best practical next action on my bars. Keep a short preview of likely follow-ups and distinguish
deliberate waiting from an unavailable action. Give urgent defensives, dispels, target changes and resource
warnings enough space to be noticed. Keep numerical uncertainty out of combat. Preserve the lightweight
EllesmereUI presentation. I should never need to operate a planning panel during a pull.

Compare legal sequences starting from the same state. Consider abilities I rarely use when they could change
the result. Include the global cooldown, lost attacks and realistic reaction time. For example, compare using
Hammer of Justice now with saving it for a dangerous cast. Consider hard-casting Holy Light only as a last
resort to prevent a death.

Track the active seal separately from the judgement on an enemy. Compare waiting for mana with switching to
Wisdom or judging it and returning to Fury. Include threat, protection and the ability to regain control. When
the client hides a required input, use a validated alternative such as observed enemy lifetimes where applicable,
move the cue before the pull or study the choice offline.

## Gear and loot

Start with a group tanking set and a solo set from what I own. I prefer two or three sets in practice, but
show when another would save enough time or improve safety enough to justify the bag space and upkeep.
Suggest alternatives when they matter for a dungeon or boss. Avoid routine armor changes between pulls.
Compare complete loadouts including lost enchants, set thresholds, conditional effects, caps, procs, and
feasible swaps. Separate the value of wearing an item from the
value of activating it. If a recommendation relies on using a trinket, explain the assumption and cue a realistic
opportunity to use it.

Give a signed estimate and a plain verdict before the loot timer expires, including for unfamiliar items.
Name the slot replaced. Flag close or situational choices for discussion. Reserve a decisive downgrade for
something I can safely discard across relevant uses. The goal is to show performance separately from loot
etiquette. Existing armor penalties remain in force until a scoring change is approved.

### Planning upgrades outside the game

Keep broader progression planning with Claude and Codex. Show the theoretical best equipment alongside
practical alternatives. For each worthwhile upgrade, compare the gain over what I own, where it helps,
the likely time and gold to get it, and how soon I might replace it. I'll farm for a meaningful gain and
spend heavily on an upgrade that lasts. Let me decide whether the difference is worth it.

**Blacksmithing and Mining are permanent.** Distinguish what I can craft myself, what I can commission,
and what requires a profession to equip or use. Exclude options I can't use with my professions.

## What earns trust

Record the character state, encounter, advice actually displayed, action taken and result where observable.
Distinguish a missing reading from zero, an item carried from an item used, and a computed suggestion from a
visible prompt. My habits can reflect earlier recommendations. Treat them as hypotheses unless I have made
them preferences or constraints.

Keep enough context to reproduce a comparison on request. Separate logged events, replay results, forecasts
and estimates of what would have happened under another choice. Preserve forecasts made before the run.
Check later outcomes and ask which decisions change when assumptions change. A disagreement with my play
is a question to investigate. The simulator cannot independently validate its own recommendation.

Keep evidence private and collection automatic. Run heavy computation on the desktop, yielding to any game
and using spare capacity while idle. Keep usable advice through a level change, missing data or a delayed
refresh. An agent owns code delivery. Routine character and combat updates should improve the tables without
an agent present.

## Current implementation

The addon records snapshots, pull windows and threat samples. The PC joins them to combat logs and builds
rotation and gear tables from level-weighted dungeon history. The event simulator replays timed actions,
enemy swings, mitigation, mana and healing. The panel combines precomputed orders with readable game state.
Complete-fight data and client visibility limit what these results establish.

The [user guide](user-guide.md) describes available features. See the [roadmap](../ROADMAP.md) for priorities,
[validation record](parser-validation.md) for measurements and [client checklist](../workflow/IN_GAME_CHECKS.md)
for what still needs confirmation in Forever.
