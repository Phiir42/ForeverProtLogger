# User guide

What the addon shows in game, its commands and what it records. The [PC tools](pc-tools.md) guide covers the
scripts that build the tables the addon displays.

## Overview

The watcher updates [prediction accuracy](../inputs/auto/accuracy.md) and [enemy profiles](../inputs/auto/enemy-profiles.md) locally. Open **Dungeon alternatives** in a performance report to compare your casts with the simulator's priority orders across a recorded run. The [PC tools guide](tools/calibration.md#dungeon-history-dungeon_historypy) explains the evidence and assumptions.

The background refresh updates [Wisdom calibration](tools/calibration.md#wisdom-calibration-wisdom_calibrationpy) after a save. Open `inputs/auto/wisdom-validation.md` for predicted and observed returns. The dungeon, rotation and gear reports include **Gear and Wisdom**, which compares single-item swaps at the same starting mana percentage and duration.

Open `inputs/auto/defense-validation.md` for defensive talent and item measurements. Each [dungeon report](tools/reports.md#post-dungeon-performance-performance_reportpy) includes a mana audit for same-level replays and simulated survival, mana and threat outcomes for each encounter profile with starting mana data.

Read **Adaptive rotation** for one fight and **Consecutive pulls** for a series of fights. The latter carries mana between pulls and compares extra drinking with continuing immediately after the recorded gap. **Prediction accuracy** separates historical estimates from forecasts scored during play.

Use `/fpl rotation` to see the next spell. With a current rotation table, the advisor can show a cheaper Consecration rank, reserve mana for Holy Shield and switch seals. The time estimate is for the current target. **Save mana** and **Build threat** need readable party threat. **Recover threat** can use your own threat reading when the game confirms you are in a party. The panel only recommends actions. Its new combat readings still need verification on Forever.

Item tooltips compare a bag item or an item link with your equipped gear for each recorded encounter. The score table also holds each worn item's own value, which is what taking it off would lose. See [Encounter gear scores](#encounter-gear-scores).

## The addon's windows

| Window | How to open it | What it shows |
|---|---|---|
| Combat panel | `/fpl rotation`, or right-click the minimap button | The action to press now, a Judgement to use with it, the two casts that likely follow, and cues in red or blue. |
| Preparation | Click the panel's header out of combat, or `/fpl prep` | Gear to swap, a trinket to change while another one cools down, your aura and blessing, a blessing for each party member who has none of yours, the opening for each pull size and notes on the dungeon. |
| Consumables | The button on the preparation page, or `/fpl consumables` | Which potion cues and reminders you want, and what your bags lack. |
| Rotation reference | A link on the preparation page, or `/fpl reference` | The opening and the ability order for each pull size. |
| Equipment | "Compare" on the preparation page, or `/fpl gear` | Suggested swaps for a goal, what the sets count on, and what to wear, check, keep or sell. |
| Run review | By itself once after a run, or `/fpl review` | Your lowest health in each pull, Holy Shield's share of the enemy swings, your mana after pulls and what to try next. |
| Settings | Left-click the minimap button, or `/fpl options` | The settings used most and the state of the installed advice. |

Drag a window by its header. It remembers its place, and Esc closes it. No window casts, equips or buys anything. In combat
the game hides buffs and gear details, so an open page keeps what it showed and reads again after the fight.

**Colours.** Gold is what to press now: at most one cast and one ability that takes no global cooldown with it. Blue is
something to consider, such as a potion, a trinket or a missing buff. Red is an emergency and covers the other two on
the same button. The addon can't read your health in combat. It gives the client a colour that shows only under a set
share, so a red cue names the share ("Health under 30%") and not your current health. The Cleanse button keeps the colour
of the effect inside a blue glow. A still blue frame replaces the animation if the client cannot play it.

**Preparation.** The page follows the dungeon you are in; the arrow beside its name picks another one or the general plan.
"Ready for pull" means that no swap the tables are sure of and no buff that could be read is left to do. A party
member without a blessing of yours gets a suggestion: Wisdom for healers and priests, and Kings for everyone else. If another
paladin has already cast that one, it suggests the next best. It never asks you to replace a blessing you cast.

**Consumables.** Tick a consumable and the panel lists it between pulls while you carry it and its effect is missing. None is
ticked at first. The "Prep reminders" setting turns all of these reminders off at once.

**Equipment.** Values are in Stamina equivalents. "Check" means that the saved verdict can't be used yet: the item is new, or
the gear it was compared with changed. "Uncertain" means that the gain is within the scores' error.

**Rotation reference.** The opening is the seal before the pull, Holy Shield about a second before you pull, Judgement,
then the order as it falls with nothing on cooldown. Choosing a tab does not change the pull size that the panel detects.
Exorcism stands where the highlight uses it against an Undead or Demon. A pull size whose order leaves it out says so: with
2 or more enemies and on bosses the simulator finds no clear gain for its mana, so its highlight ends when a second enemy
joins and can return when one is left.

## Encounter gear scores

Cursed Murloc Eye estimates 2 Shadow damage per landed melee swing, Holy Strike, Judgement of Fury or Consecration tick per target. It uses 8 damage against the [Blindlight tribe](https://warcraft.wiki.gg/wiki/Blindlight_tribe) in Blackfathom Deeps (NPCs 4818–4820 and 6243) and enemies with Murloc in their name. The score uses the share of eligible hits on those targets in each profile. Unrecognized enemies receive the base damage. The estimate assumes no cooldown, resistance, critical bonus or extra triggers from seals, retaliation or other procs. Trigger eligibility still needs an equipped combat log.

Use `/fpl gear balanced` out of combat to print the balanced gear changes for each recorded encounter in chat; `/fpl gear` alone opens the equipment page. To focus on one fight, try `/fpl gear damage ghamoo-ra` or `/fpl gear mana 2-4`. The goal can be `balanced`, `survival`, `damage`, `threat` or `mana`. The encounter is optional. Use its name or `1`, `2-4` or `5+`. The addon lists swaps from the equipped set and their saved bag or bank locations. A set whose score counts on a use with a long cooldown, such as Chained Essence of Eranikus, says in how many pulls, on how many enemies and what the use is worth. The panel shows when to use the item, about as often as the score counts. Trinkets can't be changed in combat, so the sets of a goal hold the same two for every pull size: the best pair over your usual mix of pulls. For an item with a use on a cooldown of 10 minutes or more, the plan can name a third trinket to wear while it cools. Between pulls in a dungeon, the panel then shows "Put on:" with its name after the use, and "Put back:" when 60 seconds of the cooldown are left. Check the tradeoffs before changing equipment. The addon never equips items. Smelting Pants are kept for smelting only. They show no combat score even when worn.

About 35 minutes after a dungeon run the PC writes a short review of it. After the next /reload or login, outside an instance, its window opens once: a bar for your lowest health in each pull (click one to see what it was and what the log says about its danger), how much of the enemy melee came while Holy Shield was up, the mana left after pulls, and up to three changes to try, each with what it was worth when the simulator replayed your pulls with the advice. `/fpl review` shows it again, and `/fpl review auto off` stops it from opening by itself.

`/fpl gear list` sorts the gear in your saved bags and bank. Wear means the item beats the worn one in every pull size, and names what to take off, by pull size when no single swap wins on all of them. Keep names what it is for: the pull sizes or bosses it wins, swimming or another travel use, a profession tool, a best balanced or survival set, or the level it needs. Either line says when the item's score counts on a use with a long cooldown, and which weapon enchant you would lose. That loss counts against the new weapon: one that beats yours only without enchants is kept until it has the same enchant. Sell means it wins no fight and the PC is sure that you lose nothing by it, and gives the vendor price. The PC compares your best set without the item with the best one with it. The first must be as good within 2% survival cost, for a whole dungeon run, for bosses and for pulls of 5 or more, and must not deal over 2.5% less damage in smaller pulls, all with two standard errors to spare. A weapon is also tried with the enchant of the one you wear, and an effect for some areas or creatures is tried there. When two spares replace each other equally well, only the worse one is sold because of the other. An item that fails one of these reads Keep and names it, such as "may kill faster in small pulls". "Undecided" means that the PC can't tell. That is the case for many weapons that lose by little, and for nearly every weapon that grants extra attacks and wins no fight, because the price of extra attacks missed the simulator by up to 4.8 percentage points. Armor type decides only what to wear, never what to sell. Hovering a bag item shows the same verdict in one tooltip line. The list is as new as the last gear score build.

The PC compares complete sets on land. It checks distinct item copies, equip limits and set thresholds across all changed slots. Very large inventories use a limited search, marked in the output. Mana selects the most ending mana among sets that lose at most 1% threat and increase modeled survival cost by at most 2% against worn gear. The fallback allows at most 2% less time to death and must preserve every fully covered pull. Measured survival uses Stamina equivalents. Measured mana compares sets starting with the same amount of mana. If any candidate lacks measurements, the PC compares all sets again on the recorded pull lengths. This fallback starts at the same fraction of each set’s mana pool. It ranks survival by pulls with no net damage, then percentage change in time to death on the remaining pulls. Damage, threat and mana can still be compared when healing and absorbs cover incoming damage.

The command and the **Best gear sets** section of the report compare whole
loadouts. An earlier-gear warning means the comparison still uses the old
equipment. Check **Before selling gear** in `inputs/encounter-gear-scores.md`
for bag and bank locations, the bank scan date, each item's best displayed
swap and uses outside combat. A piece can lose every single swap and still
help in combination. **Complete sets without one copy** shows what you
would lose for each goal if you removed that copy. Two identical rings
can each show a tie when you need to keep one.

A boss name includes all recorded variants. For example, `/fpl gear damage geilhast` compares the available fights and `/fpl gear damage geilhast with adds` selects only kills with multiple attackers. Other pulls include incomplete encounters and mismatched pull and kill times. Automatic single-boss buff advice uses only the plain boss entry. When adds join, the rotation follows the pack size. Aura advice uses the current enemy count if the log shows that count while the boss was alive, with at least two seconds and two incoming swings observed.

Hover a bag item or chat item link. The first lines give the range of the change over the pull sizes, a verdict in words, the reason and the worn item it is compared with. A ring or trinket is compared with both worn ones: "Replace Jewel of the Guard Captain" names the better swap over a whole run, with each pull size counted as often as you meet it, and an "Instead of" line for each worn item gives the range of that swap and its survival part. "Keep both" means neither swap pays, and an item that is unique with a worn one says so. Hold Shift for one row per pull size and the bosses. When armor is meant for another class, or the item comes from group loot, a "Loot etiquette" section says so.

With Shift, each row gives the change from the equipped item in **Stamina equivalents**, combining modeled survival and threat. Positive favors the candidate. A score no larger than the error measured when whole dungeon runs were predicted before they were played shows grey with that margin ("+1.2 ±2.0"): the two items make no real difference there. A ring or trinket has two columns instead, one for each swap: the change when it replaces the first item and the other stays on, and the reverse. A "?" marks a difference no larger than the error. When you changed gear after the scores were built, the rows compare with the item you wear now if the table scored that item too (it was in your bags), and an amber line names the old item when it did not. A "Survival" line under the rows gives the same comparison without the threat term, as one value or a range over all rows, so a swap that trades survival for threat or mana shows a negative survival value beside a positive score. When the table has three or more named pulls (bosses and their packs), they share one "Boss pulls (N)" line with the range of their scores, and the pull sizes keep a row each. Shift shows every row: a named pull with its survival value on the same line, a pull size with its own indented Survival line and its scenario lines (Krol'dok stacks, underwater, slaying enchants). Cloth, leather and mail (mail from level 40) carry a line naming the classes they are meant for; cloaks are exempt, and `/fpl armor off` turns it off. A pull size scored from fewer than 3 pulls is grey with its pull count. An amber "Estimate from stats only" line marks a score from the item's stats alone. Hold Shift for the details: the source dungeon and combat level, the slot each encounter replaces, and caveats for item effects or set bonuses outside the calculation. A zero can occur when both items provide benefits the model cannot value. A "Chance on hit" line that restores mana or raises a stat for some seconds counts at an assumed 1.35 procs a minute (no Forever rate is published or measured yet), as MP5 or as the stat times its uptime, and Shift shows "Assumed proc rate" for it; other on-hit effects such as damage or life steal are listed as not counted. A "chance when struck" stat buff (Mark of the Chosen) counts as the stat times its uptime, from each pull type's landed enemy swings a minute and the proc's cooldown. An item whose stats and effects the scores can't read still gets rows: the value of swapping it in with nothing counted for it, with the left-out effects named.

When a swap gains or loses Krol'dok Battlegear's five-piece bonus, the two Stamina totals (with Shift) show the entire comparison with no stacks and with 20 stacks throughout the fight. A positive swap at zero and a negative swap at 20 means the set can win while you keep stacks between pulls. The main score assumes you start without stacks and gain them during the pull. Each total is a separate case.

Before selling a piece with a negative score, check for **In saved gear sets**.
When the scan shows one copy, the tooltip can also show the largest modeled
gain over the best set without it for each goal. The gains can come from
different encounters. For example, a set can add 200 ending mana but the
next best set without this piece can add 199. That piece accounts for one
mana in this comparison. Small differences can fall below model accuracy.
The summary skips partial searches and comparisons that depend on how
many pulls take no net damage. Check the PC report for those cases.

Without Shift the tooltip shows only the first sentence of the set summary. Hold Shift while hovering to see the rest and up to four of the sets that use this exact variant (`/fpl gear` lists all of them). Each line describes
the entire set, including the other swaps. A mana set can gain very little mana and lose
survival. Compare the size of both changes before equipping it. The absence of a set
line does not settle the value of an unscored effect, a profession bonus or a future set.

Hover an equipped item (in the character pane, or a chat link of a worn item) to see "FPL item value / equipped": one row per pull size with what the item is worth, the Stamina equivalents you would lose by taking it off (whole numbers from 10, one decimal below). The rows follow the same compact layout as upgrade scores (named pulls as one range, one Survival line). Below that, "Best upgrade (<pull size>)" names the largest scored gain from a bag or bank item for the slot ("+1.2 <name>", grey with its margin when it is within the measured error), when any beats the worn item; Shift lists the best one per pull size. Rings and trinkets use the slot you hover, and a candidate counts for the slot it scored best in. Movement speed counts in every value (time spent moving between mobs is time without swings), and swim speed gets an indented "Underwater (swim speed -33%)" line under each pull size with Shift, in upgrades and equipped values alike; the percentage is the swim speed change the swap makes, and Shift adds a line saying so. A weapon's value counts its damage and speed against bare hands (where bare hands would make Seal of Fury's absorbs cover all the modeled damage, that pull size keeps the stats-only value and says "Weapon damage and speed not counted"), and a slaying enchant adds an indented line under each pull size with the total against that kind of enemy ("vs beasts (Beastslaying +6)"). Each indented total includes the base value above it. A negative underwater swap score means the worn item still wins in water. Hold Shift for the dungeon and combat level, the item's caveats (for example a shield's block chance and Holy Shield, which its value leaves out, or an effect the model leaves out, named by when it would matter, such as "Mounted, not in combat"), and "No scored upgrade in your saved bags" when nothing beats it. Hold Shift before you hover: pressing it over an open tooltip doesn't redraw it. A score table built before worn values were added shows "FPL upgrade score / equipped" with only the best upgrades.

Hover loot, a vendor item or a chat link to compare it before you own it. FPL reads the displayed variant from the game and applies the latest encounter weights. It flags omitted effects and requirements in amber. Hold Shift before hovering for the full list. A piece with no readable modeled stats or recognized effect gets no numeric estimate. Cursed Murloc Eye and Satchel of Potions have separate previews when their effect text matches.

Weapon estimates use the change in damage per second and swing speed when both weapons have readable values. Two-handed items replace both hand slots. The estimate omits changes to shield mechanics. New set bonuses and unique group limits need a full check. Items scanned in bags or the bank receive whole-loadout swap scores when supported. If the character, level, equipped variants or talents change, rebuild for the new loadout.

A trinket's use effect counts when `constants.yaml` lists it under `use_effects` with what one use is worth, read from the combat logs. The score counts one use per cooldown of dungeon time, spread over the pulls: with a pull every `PULL_INTERVAL` seconds (the export's mean start-to-start time, 71 s in Zul'Farrak), a 10-minute trinket is ready in about 1 pull in 8. Satchel of Potions is listed: per use, 80 health and 188 mana on average, from Phiir's 62 uses (Healing Potion, Restore Mana, Speed, or about 220 Nature damage to yourself). Its tooltip row says "Use effect averaged over pulls". Dog Whistle isn't listed: its hound dealt a median of 83 damage per summon over 35 summons, and its threat is the hound's, so it still counts as nothing.

### Updating scores

Put new gear in your bags and use `/fpl snapshot`. Open the bank to refresh
its inventory. Use `/reload` or log out to write the save. If the PC watcher
is running, wait for it to finish before reloading the UI to read the new
tables. A first installation can require restarting the client. See the
[PC tools](tools/gear.md#gear-scores-in-tooltips-build_item_scorespy) for manual builds.

Pack scores use level-weighted dungeon history when available. The report
distinguishes the export's pull count from the sample used for enemy stats,
fight duration and opening mana. The main five-piece Stamina score uses a
buildup estimate. The [measured triggers](archive/validation/2026-12-14.md#ogre-dominance-triggers-14-december-2026)
are still being checked against recorded fights.

## Rotation in game

Outside combat, `/fpl` lists higher ranks to check at a trainer for spells you
already know. It compares the spellbook with the PC level table. The trainer
can confirm availability. Take a new snapshot after learning a rank.

Use `/fpl rotation` to show or hide the panel. The minimap button opens the settings window on left-click and
toggles the panel on right-click. EllesmereUI puts the button in its addon group. You can also open `/fpl options`. The addon
prints nothing to chat on its own: when the button turns red, its tooltip and `/fpl status` list what needs
attention, such as Lua errors this session, combat logging that could not be switched, advanced combat
logging off, or a PC service problem.

### Reading the panel

The large icon is the cast to press now, with the goal above its name. An icon on its right is a Judgement to press
together with it. "Likely next" is a forecast from what is ready now and changes with the fight. Below it stand at most
one red cue and two blue ones. The panel keeps one size in and out of a pull, so it never grows over another frame. With two
or three cues due, they take the place of "Likely next" and get smaller. A line about an enemy on a party member stays in view
beside up to two cues. The panel is compact by default; with Compact off (`/fpl rotation compact`) it also lists
the abilities in order, their conditions and the mana reminders. The cross hides the panel and `/fpl rotation show` brings
it back. Auto mode uses the attacker count to select Single trash, 2-4 mobs or 5+ mobs. A boss keeps the boss order until
five or more enemies are on you. It marks an
unknown count. A named boss needs a matching encounter ID, creature ID or name.

Before combat, buttons glow for missing Righteous Fury, a blessing and the recommended paladin aura.
The addon skips an aura another paladin supplies. Target a living enemy to highlight the next attack too.
With an enemy targeted, a missing Righteous Fury, or one with under 5 minutes left, is the next action
ahead of the opening seal. If a pull starts without it, it stays there until you cast it.

During combat, a grey line explains the pull size and [objective](#rotation-objectives). In a party,
**Recover threat** requires the game to say you are not tanking your target. Positive threat on it confirms
the loss. With zero or hidden threat the panel needs confirmation that a party member is tanking it. The
check uses only the current readings. **Save mana** and **Build threat** need the enemy ID to compare threat
over time.

During recovery the panel suggests Seal of Fury if needed, then Judgement or Swift Judgement when available.
Survival can still put Holy Shield first. A red line can suggest switching to an enemy attacking another
player. It pauses while the panel recommends recovering your target and can return during a cast or channel.
The game must reveal the nameplate's tanking flag and who the enemy is targeting.
Party and nameplate tanking flags still need verification in a Forever dungeon.
If the client hides your casts, the panel keeps the priority list and warns you. `/fpl rotation reads` shows
the last pull's checks. `recovery_without_id` records whether the panel detected a loss from positive threat
(`player`) or from both tanking flags (`flags`).

### Prep and talents

A line that starts with "Use:" names the carried consumables and armor kits that you ticked in the consumables checklist,
with how many you carry. It shows out of combat, even when you are alone outdoors. It recommends one item per missing buff group. The PC's advice table ranks the choices. A temporary
main-hand enchant suppresses oil reminders. Any Well Fed buff suppresses food reminders.

For example, if you carry Mithril Head Trout and have no Well Fed buff, eat for at least 10 seconds.
The trout gives 20 Attack Power for 15 minutes and 5% more experience from kills. The panel also
recognizes food outside the catalogue when its English use text mentions Well Fed.

Open `/fpl options` and click **Show list** beside **Missing consumables**. The list checks your bags
and buffs when you open it. It shows the PC's budget picks first and lists alternatives separately.
You can open it with prep reminders or the panel turned off. Only carried items appear on the panel.

With advice installed, an unspent point can show the next planned talent if your build still follows the
plan. Toggle these reminders with `/fpl rotation talents` and `/fpl rotation prep`.

At its normal height, the compact panel has room for four lines of reminders between pulls. When there are more, the last
line says "More in Preparation": a click on the panel's header opens that page, and its Consumables button opens the
checklist.

### Moving and sizing the panel

Drag the unlocked panel to move it. Drag its bottom-right corner to change the width and the height. In a higher panel more
reminders fit. A lower one drops "Likely next" and the less urgent cues first when several things are due. With Compact off,
a vertical drag changes the number of abilities in the list. You can't resize it in combat. Only these settings and
switching Compact change the panel's size. A text that is too long for the width ends in "...". The panel fades to 60% out
of combat with no enemy targeted. See [addon commands](#addon-commands) for locking, scaling and resetting it.

### Updating priorities

The built-in priorities use your spellbook for learned abilities and ranks. The panel identifies new
abilities the model has yet to rank. To use newer fights, add `--addon-data inputs\RotationData.lua` to
the [rotation comparison](tools/refresh.md#rotation-comparison), run `.\tools\deploy.ps1` and reload the UI.
The generator fills missing pull sizes from your character export. See the
[addon design](addon-design.md#rotation-display-rotationlua) for details.

No group order lists Hammer of Wrath. Over whole dungeon runs in the simulator its mana and the second without avoidance
cost slightly more than its damage saves ([study](../research/README.md#orders-with-enemies-that-die-from-damage)).
No order lists Hammer of Justice either: the panel names it [while an enemy casts](#hammer-of-justice).

## Before the pull

Inside a dungeon, the Preparation page's "Dungeon notes" show three lists the PC wrote from your logs: the trash there that
lives 15 seconds or more when fought alone ("Crusader targets"), the Undead and Demons seen there, which Exorcism hits, and
the likely casters and healers. Click the panel's header between pulls to open the page. The game hides each mob's name inside a dungeon, so the glows can't apply these to your target;
you can see which mob it is.

With pull size on Auto, target a living hostile elite or boss to preview its opening seal.
Inside a dungeon the game hides the target's name and the pull's size is unknown until it starts, so before a
trash pull the panel shows the seal the PC picked over all your recorded trash pulls (`prepull_seal` in
RotationData.lua). When that is Seal of the Crusader and Fury is not already up, it shows Crusader on any trash
target. When the PC found that different pull sizes want different seals (`prepull_bands`), both seals glow
with the sizes written on their buttons, for example Crusader "1-4" and Fury "5+": you can see the pack, so you
pick. Between dungeon pulls a note names the seal for each size and for bosses, with or without a target, for example
"Seal before a pull: Crusader 1-4 and bosses, Fury 5+". It names bosses because the game hides which target is one.
With no seal up and no enemy targeted, the big icon is the seal to put on until one is up, with the same sizes on the line
under it. In a dungeon that is the seal for 2-4 enemies and the seal buttons glow; elsewhere it is the first seal of the
order shown, without a glow.
A boss the addon does recognise shows its own opening seal, also picked on the PC. Outside a dungeon,
Crusader needs a readable elite, rare elite or world boss classification and an estimated lifetime
of at least 15 seconds for that enemy name. An unknown name or hidden classification rules out Crusader.
The estimate uses the level-weighted median time to kill that enemy alone. If you have only fought it
in packs, the estimate uses 54.6% of its median pack lifetime, based on enemies fought both ways.
For a named boss with a mana table, the panel also checks your available mana. The simulator compares Crusader and Fury at different mana levels one global cooldown before contact. It accounts for the cost saved by keeping an active Fury. When mana is hidden, the panel keeps an eligible active seal and otherwise uses the full-mana choice. Once the recommended seal is active, the panel suggests Judgement on pull. The addon never casts for you.

With Seal of Fury active, an icon on the right with a plus sign before its name means you can press the two highlighted buttons together. The panel can pair either Judgement with Holy Strike, Holy Shield or Consecration. When mana is hidden, both spells must be usable. Two paid spells can appear together only when full-rank Consecration is usable and its verified cost covers both spells and any Consecration reserve.

The recommended aura glows on the stance bar and on regular action buttons holding the learned rank. Changing aura costs no mana but takes a global cooldown, so before a pull the panel lists the aura for each pull size when the sizes differ ("Aura by pull size: Retribution 1;  Devotion 2-4, 5+"). In a pull the event simulator's aura glows only while enough of the pull is left for the change to pay for its global cooldown (the PC works out how much for each pull size); an aura picked only by the tie rule is never suggested in combat. A separate aura reminder stays in combat until your aura changes. If the client hides your buffs, the addon checks the stance bar, the last readable auras and successful aura casts.

The following macro button glows for all three Consecration ranks. SHIFT and CTRL appear over the button for ranks 1 and 2 when the client exposes the macro text. The panel repeats the modifier when the visible macros agree. The normal press casts the highest learned rank. Leave the modified key combinations unbound elsewhere.

```text
#showtooltip
/cast [mod:shift] Consecration(Rank 1); [mod:ctrl] Consecration(Rank 2); Consecration
```

If the macro is on 1, check Shift+1 and Ctrl+1 in Keybindings. Action Page 1 and Pet Action Button 1 can take priority over the macro. Keep 1 bound and clear or reassign the conflicting shortcuts. Try holding Shift while clicking the button to test the macro independently of the keyboard shortcut.

Leave the final Consecration without a rank number to follow new ranks. An explicit final rank keeps casting that rank. If the panel recommends full rank and only an older fixed rank is available on the macro, it reminds you to remove the final rank number. A missing lower rank gets a separate message. `/fpl rotation check 1` lists the recognized macro slots and rank assignments and flags a normal press below your highest learned rank.

If a number-row key points to the glowing macro and its modified shortcut selects another action, the panel suggests Shift-click or Ctrl-click. This requires readable active bindings to a main action button or a named left-click button. The addon leaves your bindings unchanged.

After combat, `/fpl rotation reads` lists the last pull's readable Consecration casts with the most recent rank hint, modifier and button match. A hint expires after half a second. For paired hints the addon counts second casts within 500 ms and later casts up to one second separately. The PC accuracy report shows the profile, first cast and delay to the other spell after a save. It counts either order and checks ranks separately.

Run `/fpl rotation check 1` to see the active bindings for 1, Shift+1 and Ctrl+1. Substitute another letter or number to check that key. The command also shows the configured binding when an override changes it. An unbound modifier combination can reach the macro. “Unavailable” means the addon could not read the binding. This check never changes bindings.

## Rotation objectives

Speed, Sustain and Survival use the median duration of at least two successful policy simulations for the same encounter or attacker band at your level. The addon selects those plans in the matching zone with a reliable count. Outside it, with adds on a boss, or without enough samples, it uses the generic plans. Threat keeps the shared priority selected from replay.

The encounter plans simulate 25%, 50%, 75% and full opening mana. The addon selects the nearest starting percentage once per pull. If mana is hidden at combat start, it can use a reading from the last 1.25 seconds before combat unless you cast in between. Without either reading it keeps the full-mana plan. Live affordability checks still apply.

For a missing or expiring blessing, Speed chooses the highest modeled damage, Threat chooses the most threat and Sustain chooses the most ending mana. The addon checks the encounter and learned ranks first. Auto and Survival use the balanced stat weights. If the comparison is incomplete, the addon uses matching weights when available, then Kings, Might and Wisdom in that order.

When your blessing is missing, the comparison deducts each spell's mana cost from the same starting balance. This requires every choice to be affordable on every sampled pull. Otherwise, or for an expiring blessing, the addon uses the comparison starting already buffed at the same mana percentage.

For packs and single trash, the PC plays your recorded pulls with each candidate order. Speed is the order that kills fastest, Sustain the one that spends the least mana while killing within about 11% of Speed's time, and Survival the one that costs the healer least; Speed and Sustain only use orders that are as safe as the best. When orders are within the simulator's error, the plan stays the Threat order. For a single boss, Sustain compares learned Consecration ranks and skipping the cast and chooses the lowest modeled mana spend among tested orders that retain at least 90% of the fastest order's modeled ability damage. With readable mana it protects the larger of the next trash pull's budget and the cost of Holy Shield due within five seconds when choosing Consecration. If that constraint rules out the damage target, it chooses the highest damage under the constraint. Other spells can still spend the reserve.

Keep the lower ranks on your bars if you want their buttons to light up. When mana is hidden, the addon uses the plan calculated without the trash reserve. It drops below the planned rank only when the client reports insufficient mana and confirms a cheaper rank is usable.

For auras, Auto, Sustain and Survival use the aura the PC's event simulator picks for the pull size: it plays your recorded pulls with Retribution Aura and with Devotion Aura, the group healer and the same random rolls, adds what each aura does for the rest of the group, and keeps the one that costs the healer less, then the one with more threat, then more damage. When the difference is within the error, the advice keeps the aura it already recommends for that pull size, and Retribution wins a tie when there is none yet. Without that pick, Auto and Sustain use the balanced encounter score and Survival favors damage prevented after absorbs and healing. Speed favors damage and Threat favors threat. These comparisons use your learned ranks in the matching zone. If no aura scores positively and you have no aura active, the panel suggests Retribution or Devotion, skipping auras another paladin supplies. See [learned aura effects](../inputs/auto/encounter-gear-scores.md) for the numbers.

Choose an objective in `/fpl options` or use `/fpl rotation objective auto`. Auto prioritizes health below 50%, then a threatened loss of aggro. The game hides your health in combat, so during a pull Auto cannot read it: while Holy Shield is ready and is not already the next ability, the panel draws Holy Shield over the next action, with the line "Health under 50%", and the game shows that cover only while your health is under 50%, as it does for the emergency cues. With a reliable count it can conserve mana when party threat is low or a solo pull would leave too little for one modeled trash pull. Other cases, solo pulls against much lower enemies included, use the threat order. The [parser validation](archive/validation/2026-12-14.md#auto-objective-switch-thresholds-14-december-2026) has the replays behind these thresholds. Replace `auto` with `speed`, `sustain`, `threat` or `survival` to choose manually. Urgent party threat overrides Speed and Sustain. Survival keeps Holy Shield first when ready.

"Likely next" previews up to two follow-ups, assuming your highlighted casts succeed. Cooldowns count down from observed casts. A kill count beside the estimate means the time comes from local history. Mana and party threat estimates require readable client values. The party percentage compares the highest party member with you on your current target. Equal threat can occur before an enemy changes targets. A question mark on a pack or "count uncertain" means some enemies could only be estimated.

## Potions and worn items

A row on the panel, and a coloured highlight on the item's action bar button if it has one, says that a potion or a worn item is ready and worth using now. No score, set or ability order assumes that you drink potions.

| Cue | When it shows in a pull |
|---|---|
| Health potion (red) | Under 30% health, simulated at about one a dungeon run |
| Mana potion (blue, off by default) | Under 20% mana, simulated at all five carried in a run |
| Worn item with area damage or a defensive effect, such as Chained Essence of Eranikus (gold or blue) | Five enemies on you for 2 seconds, or 5 seconds into a boss pull. Outdoors, alone or with one other player, Chained Essence of Eranikus needs only two enemies, or an elite near your level |
| Worn item that raises your damage (gold or blue) | Two enemies on you for 2 seconds, or a boss |
| Worn item with a cooldown under 5 minutes (blue) | Whenever it is ready |
| Worn item that restores mana (blue) | Under 50% mana |

A worn item is gold when it costs no global cooldown and the panel shows no Judgement to press with the main cast. Otherwise it is blue.

The game hides your health and mana, so it draws the potion cues itself, as it does for the emergency cues. A row that appears directly under the panel is one of these: your health or mana is under the share it names. The gear scores count a worn item's long cooldown on a share of the pulls, and these cues aim at about that many uses. The list of covered items is `I.GEAR` in `ItemCues.lua`.

A macro can wear a filler trinket while the one with the use cools down:

```
#showtooltip 13
/use 13
/run if not InCombatLockdown() then local s,d=C_Item.GetItemCooldown(10455) C_Item.EquipItemByName(s+d-GetTime()>60 and "Shard of the Splithooves" or "Chained Essence of Eranikus",13) end
```

Out of combat, its button turns gold when an exchange is due. After the use, a press puts the filler on, as long as more than 3
minutes of the cooldown are left and the filler is in your bags. Later a press puts the trinket with the use back on, here from
60 seconds before it is ready. The addon takes the item's number, the filler's name and the seconds from the macro, so change them
there for another trinket. It finds the macro
by its name, so give the macro a name that no other macro has. The setting for worn item cues turns this off too, and
`/fpl rotation check` lists the macros that the addon found.

## Hammer of Justice

While the stun is ready and enemies with mana cast or channel within its 10 yards, a blue row on the panel says so, and each
of them has the Hammer's icon in a moving blue border at the right of its nameplate. The spell's button turns blue only while
your target is one of them, because pressing it stuns your target: switch first. All of it goes away when the cast ends or the
stun is used. Nothing shows while the Hammer cools down or your mana is too low for it. Bosses are left out, because most are
immune.

The game tells the addon that an enemy casts and hides which spell it is. Read the name on the enemy's cast bar: a heal, a
fear, a polymorph or a frost volley is worth the stun, and a single bolt is worth it when nothing better is likely. There is no
red cue: in the simulator, keeping the stun until you are under 50% health saved nothing
([study](../research/README.md#what-hammer-of-justice-is-worth)). `/fpl stuncue off` turns the cue off.

## Checking the advisor

After a save, open [prediction accuracy](../inputs/auto/accuracy.md) to compare the last 20 duration forecasts with recorded fights. If a pull grows, the opening and revised forecasts are scored separately against the same fight. The report shows which pulls can train a correction. Missing client readings stay unknown. The offline mana comparison uses the recorded starting mana and the expected spend saved at the start of the fight.

The watcher tests duration corrections against later log sessions for the same character, level, dungeon and profile. A correction is limited to 25% in either direction. It needs at least eight test pulls across two later sessions and a 10% reduction in mean absolute error. A new table takes effect on the next UI reload.

## Addon commands

| Command | What it does |
|---|---|
| `/fpl` | Status: version, snapshots and pulls stored, the last snapshot, autolog state, whether the game is logging combat now (or that its answer was unclear), and what isn't on disk yet (or that nothing is being saved; see the schema section) |
| `/fpl status` | The same as `/fpl` |
| `/fpl help` | List commands |
| `/fpl snapshot` | Take a snapshot now. If nothing changed since the last one, it says so and stores nothing |
| `/fpl snapshot force` | Store it even if nothing changed (reason `force`) |
| `/fpl pulls [n]` | One line for each of the last `n` pulls (default 5) |
| `/fpl keep <n>` | Keep the last `n` pulls (default 300); older ones are dropped at once |
| `/fpl export` | Copy popup with the latest snapshot as JSON |
| `/fpl export brief` | The same without tooltips, descriptions and the spellbook |
| `/fpl export pulls` | Copy popup with the stored pulls as JSON (without the threat samples, which only the SavedVariables file has) |
| `/fpl reset [snapshots\|pulls\|all]` | Delete recorded data after a Yes/No dialog: `snapshots` with the text archive, `pulls` with the buff descriptions, or `all` (the default), which also deletes the bank scan, probe output and error log. Settings stay, and snapshot and pull numbers keep counting up |
| `/fpl autolog [on\|instance\|off]` | `on` enables all-zone logging (default), `instance` limits it to dungeons and raids, and `off` disables automatic control. Omit the argument to see the current setting and native logging state. |
| `/fpl armor [on\|off]` | Turn the cloth, leather and mail warning in item tooltips on or off. |
| `/fpl threat [on\|off]` | Toggle sampling or check the current or last sampled pull. Out of combat, also shows Righteous Fury and combat logging now. |
| `/fpl prep` | Open the preparation page |
| `/fpl consumables` | Open the consumables checklist |
| `/fpl reference` | Open the rotation reference |
| `/fpl gear` | Open the equipment page |
| `/fpl gear <goal> [encounter]` | Print full sets in chat for `balanced`, `survival`, `damage`, `threat` or `mana`, for one encounter or all |
| `/fpl gear list` | Bag and bank gear sorted into wear, keep (with the situation) or sell |
| `/fpl rotation` | Show or hide the rotation panel (see [Rotation in game](#rotation-in-game)); `show` and `hide` (or `on` and `off`) set it |
| `/fpl rotation objective auto\|speed\|sustain\|threat\|survival` | Choose a [rotation objective](#rotation-objectives) |
| `/fpl rotation help` | List the rotation commands with their current values |
| `/fpl rotation auto\|boss\|1\|2-4\|5+` | Pick the pull size the panel follows; `auto` (default) counts the enemies on your threat table |
| `/fpl review` | Open the review of your last dungeon run |
| `/fpl review auto [on\|off]` | Let a new review open by itself (on by default) |
| `/fpl upcoming [on\|off]` | Show "Likely next" on the panel (on by default) |
| `/fpl targetmark [on\|off]` | Mark the nameplate of an enemy that attacks a party member (on by default) |
| `/fpl stuncue [on\|off]` | Show Hammer of Justice in blue while an enemy in reach casts (on by default). [When it shows](#hammer-of-justice) |
| `/fpl tooltips [on\|off]` | Add the advice to item tooltips (on by default) |
| `/fpl options` | Open the settings window (also `/fpl config`). All settings are under Esc > Options > AddOns > ForeverProtLogger |
| `/fpl minimap [on\|off]` | Show or hide the minimap button |
| `/fpl rotation lock` | Lock or unlock the panel's position |
| `/fpl rotation scale <0.5-2>` | The panel's size |
| `/fpl rotation prep` | Toggle the reminders ticked in the consumables checklist |
| `/fpl rotation reset` | Restore the starting position and the automatic width |
| `/fpl rotation width <n\|auto>` | The panel's width, from 220 to 420; `auto` is 300 |
| `/fpl rotation fade` | Turn the 60% fade out of combat with no enemy targeted on or off |
| `/fpl rotation eui` | Match EllesmereUI's font and colours and use the Forever border from Damage Meters or Chat when available (off by default) |
| `/fpl rotation compact` | Show the next actions only (on by default), or also the ability list with its conditions and the notes |
| `/fpl rotation talents` | Turn the line with the next planned talent on or off |
| `/fpl rotation rows <3-8>` | How many abilities the list shows (default 8) |
| `/fpl rotation buttons` | Turn the glow on the next ability's action bar buttons on or off |
| `/fpl rotation emergency` | Turn the red emergency cues on Templar's Bulwark, Lay on Hands, Divine Shield and Holy Light buttons on or off |
| `/fpl rotation healthpotion` | Turn the health potion cue on or off (on by default): your best healing potion shows on the panel, and its button turns red, while you are under 30% health in a pull and it is ready |
| `/fpl rotation manapotion` | Turn the mana potion cue on or off (off by default): the same in blue under 20% mana. Both potions share one cooldown |
| `/fpl rotation useitems` | Turn the cues for worn items with a use effect on or off (on by default). [When they show](#potions-and-worn-items) |
| `/fpl rotation cleanse` | Turn the colour on your Cleanse button on or off: blue, green or brown inside a blue glow while you or a party member has a magic, poison or disease effect it removes |
| `/fpl rotation check` | What the action bar glow can see, saved for the PC |
| `/fpl rotation test` | Try the damage meter and assisted combat APIs and save the results (also runs 3 s into each pull) |
| `/fpl rotation reads` | What the game let the panel read in the last pull |
| `/fpl debug on\|off` | Debug mode: extra chat lines, and the diagnostic commands below |

Diagnostic commands, **debug mode only** (`/fpl debug on` first):

| Command | What it does |
|---|---|
| `/fpl probe` | API probe: what exists on this client, with sample returns, plus the recorder's state. Saved and shown in the copy popup |
| `/fpl probe show` | Reopen the last probe |
| `/fpl probe cleu` | Try to capture combat-log events. Forever forbids this, so expect an error popup; it is the test |
| `/fpl probe cleu stop` | Stop a capture and open the popup (if the game refused the capture, the popup shows the refusal) |
| `/fpl errors` | The last 10 of the errors the addon recorded (it keeps up to 30) |

In the popup, click the text, press Ctrl+A, then Ctrl+C. Esc closes it. Export text is plain JSON with no `|` characters: links are left out, colour codes are removed, and any remaining `|` is written as `\u007c`. Probe text shows every `|` doubled (`||`) instead, so codes stay visible.

## What the addon records

### Snapshots

A snapshot is the character as the game shows it: sheet stats, buffs, talents, spellbook with tooltips, equipped items with tooltips, and the gear and consumables in your bags.

| When | Delay | `reason` |
|---|---|---|
| Login or `/reload` | 8 s after the loading screen | `login` |
| Level up | 3 s | `level` |
| Gear change | 2 s after the last change | `equipment` |
| Talent change | 2 s | `talents` |
| New spell or rank learned | 3 s | `spells` |
| `/fpl snapshot` | none | `manual` |
| `/fpl snapshot force` | none | `force` |

- Automatic triggers share one timer, so a level-up that also brings talent points gives one snapshot with reason `level+talents`.
- **Never in combat.** A trigger during combat waits until 2 s after combat ends. A retry that falls in combat waits too, and still replaces the snapshot it belongs to. A pull under way counts as combat even if the game's combat check says otherwise.
- **No duplicates.** A snapshot identical to the latest one is not stored. "Identical" ignores what changes by itself: time, buff time left, cooldowns, durability, sell prices, the vendor-refund timer, a weapon oil's or stone's time left, and consumable counts. It also ignores tooltip lines that say nothing about the character: the transmog appearance and equipment-manager sets. A changed buff, stat, talent, spell or item does count.
- **Incomplete data is retried.** If the game hasn't loaded an item's data yet, the snapshot is stored with `complete = false`, and the capture is retried every 3 s, up to 3 times. Each retry replaces it in place. A later snapshot that is identical but complete replaces it too.
- **Talent picks not yet applied** in the talent window are noted under `missing`, so such a snapshot is marked incomplete; the ranks are the applied ones. So is a spellbook the game wouldn't let the addon read whole (a skill line or slot unreadable).
- By default, the addon keeps 30 snapshots and retains the newest 3 in
  full; the PC archives every snapshot before the addon drops it. Adjacent
  snapshots share unchanged sections. Trimmed snapshots keep stats, buffs,
  ranked talents, equipped item strings and the observed spell IDs when
  available. They lose the full spellbook, bags and tooltip text.
- The text archive holds up to 3,000 entries of each kind. The exporter
  restores unambiguous tooltips for historical pulls. Observed spell IDs
  restrict which ranks can be restored. Older records without IDs can only
  support inferred ranks. A trimmed snapshot cannot supply a new export's
  character sheet. Use `--list-snapshots` to identify full snapshots.

### Pull windows

The addon checks the current target's creature type at combat entry and
on target changes, including with threat sampling off. The export uses
only unambiguous readings matched by full attacker GUID. Hidden types
remain unknown. These observations do not change live priorities.

A pull runs from entering combat to leaving it. The addon stores its start and end (epoch seconds with milliseconds, lined up with the combat log's clock), zone, your level, the buffs on you at the start and which of them you cast, your target, whether you died, and whether the game was logging. Pulls hold spell IDs only: the first time a buff is seen out of combat, its name, rank, description and tooltip go into `buff_info`. Two seconds into each pull it also records which values are hidden in combat (health, mana, buffs, threat), so later versions know what they can sample. The last 300 pulls are kept. Half a second after the pull ends it also keeps the built-in damage meter's totals (`meter`: damage done and taken, healing, absorbs, with your own share), as a fallback for fights without a combat log. Nothing is printed per pull. In debug mode (`/fpl debug on`), leaving an instance prints how many pulls were recorded there and how many since login aren't on disk yet; outside it the addon only prints answers to commands, errors and warnings.

### Threat samples

During each pull the addon reads your threat on your target (`UnitDetailedThreatSituation`: tanking, status, scaled %, raw %, threat value) whenever the game says a threat list changed, at most every 0.1 s, and at least once a second. It keeps a reading only when it differs from the last one kept, and marks each target change with the mob's GUID and level. Every value is checked first: if the game hides one, or the call fails, sampling stops for that pull and the pull says why (`stop`). A pull keeps at most 600 readings. Samples stay on the last 100 pulls; older pulls keep everything else. `/fpl threat off` turns it off.

### Bank

Opening the bank records the gear and consumables in it, 1 s after the bank opens and again when its contents change. Which containers are the bank on Forever is still assumed (see `layout_source`). The scan kept from 9 December (0.4.0, 13:48:36) found one 48-slot tab, `CharacterBankTab_1` (bag 6), holding 15 kinds of consumable (35 items) and no gear; an earlier scan that day was overwritten, since the addon keeps only the latest. Account bank tabs haven't been seen.

### Automatic combat logging

With automatic logging enabled, the addon checks the native logger after entering the world and on zone changes. Two clear off readings three seconds apart trigger a start attempt. The addon reads the result back and reports a refusal. An unclear reading before the start attempt schedules a delayed check. A change requested during combat waits for combat to end. Logging already started by another addon or by `/combatlog` stays under its existing control.

The all-zone setting keeps recording across dungeon entrances and exits. If a pull starts with logging off, the addon records that gap and rechecks after combat. `/fpl autolog instance` selects dungeon and raid logging and stops a log that FPL owns when you leave. `/fpl autolog off` persists across reloads and leaves an active recording under your control. Advanced Combat Logging in **System → Network** supplies the detailed native records used by the parser.
