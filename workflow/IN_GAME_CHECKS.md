# In-game checks

The mock client tests cover the logic behind these items, but not the real client. The addon checks part of its
behaviour itself during normal play (`SelfCheck.lua`), and each refresh writes the result to
`inputs\auto\in-game-checks.md` (`pipeline/self_checks.py`). Checked automatically, with no action from Chris:

- the installed version and build (the commit it was installed from) and the installed RotationData, ItemScoreData
  and AdviceData tables are the ones the client loaded, and the styled panel attached;
- no action blocked by the client and no Lua error in the addon, per session;
- the panel ran every pull without an error, and its longest refresh stayed under one frame;
- each highlighted action button still held the highlighted spell (checked every 2 s in a pull);
- how many dungeon pulls began without a seal and with the seal icon up before them, and whether the client's threat
  status says who holds an enemy.

What still needs Chris is below: things only a person can see, or that need a particular action in game. Each is
one check on the current build. Tell the thread what you saw, or tick the box. Checks named by older builds, and
what the saves showed for them, are in the archive's
[in-game checks to 17 December](../docs/archive/in-game-checks-to-2026-12-17.md).

## How it looks

- [ ] **Combat panel.** After the first `/reload` it is compact. In a pull the large icon and its button's gold highlight
  move right after each cast, and the highlight fits both the large and the small icon. A click on the header opens
  Preparation out of combat and does nothing in combat; a drag moves the panel. With "Match EllesmereUI style" no ability
  name in a pull ends in "...".
- [ ] **Fixed size.** From standing in town to a pull with cues, a boss and the reminders after the pull, the panel's four
  edges stay where they are, and no text or icon crosses them or covers another. Only a red row that depends on hidden health
  may cover the lines under it.
- [ ] **Drag corner.** Out of combat, drag the panel's bottom-right corner sideways, down and diagonally: the edges follow
  the cursor, the top-left corner stays, and the size is the same after a `/reload`.
- [ ] **Red cues.** In a pull under 70% health with Templar's Bulwark ready, its button turns red, any gold on it
  disappears, and a red row shows in the lower part of the panel. Both clear after a heal. If the row shows only its icon, the
  client refused a hidden colour on text: say so. The healing potion does the same under 30%.
- [ ] **Survival cover.** On Auto, in a pull with Holy Shield ready but not the next action, drop under 50% health: Holy
  Shield covers the action with its text, and clears above 50%.
- [ ] **Solo order.** Without a group, target a normal enemy: the header reads SOLO and the first cast is the opening Seal. In
  the fight, once the other abilities are used, Consecration covers "Wait" with "Mana above NN%" and its button turns gold.
  Both clear when your mana falls below that share. With one Priest in the party outdoors the header
  reads DUO; with anyone else, or in a dungeon together, it reads PROTECTION.
- [ ] **Duo dungeon.** In a dungeon with one Priest and nobody else, with 2 to 4 enemies on you: Consecration is the action once
  the other abilities are used. In a full group it doesn't show for 2 to 4 enemies.
- [ ] **Worn item cue.** With Chained Essence of Eranikus worn and ready, five enemies on you for 2 seconds (two are enough
  outdoors, alone or with one other player): a row on the panel, and gold or blue on its button. It clears after the use.
- [ ] **Trinket change.** In a dungeon, use Chained Essence of Eranikus and end the pull: the panel shows "Put on:" with the
  third trinket's name. Put it on: the line goes. When a minute of the cooldown is left, "Put back:" names the Essence.
- [ ] **Trinket macro.** After a pull in which you used Chained Essence of Eranikus, the macro's button turns gold, and the gold
  leaves when a press puts the filler trinket on or a pull starts. Chris saw the other direction work (0.5.167): gold again when a
  minute of the cooldown is left. If it stays dark, type
  `/fpl rotation check` and `/reload`: the save then holds what the addon read.
- [ ] **Nameplate mark.** Outdoors in a group, a Judgement's icon in gold with an arrow stands at the left of the enemy that
  attacks a party member and leaves with its nameplate. It is not expected inside dungeons, where the client hides the readings.
- [ ] **Marks on the party's enemies.** In a dungeon, an arrow with a spell's icon sits at the left of each nameplate whose
  enemy attacks a party member, and only there: red for the healer, gold for the others. The icon is Judgement or Swift
  Judgement with Seal of Fury up and Seal of Fury without it. While both cool down only the red arrow stays, without an
  icon. If every nameplate has an arrow, or none ever does, say so.
- [ ] **Stun cue.** With Hammer of Justice ready and casters in reach, a blue row shows, and the Hammer's icon in a moving
  blue border stands at the right of each caster's nameplate during its cast. The button turns blue once you target one of
  them. In a dungeon too.
- [ ] **Shape of the nameplate arrow.** It is one chevron with a sharp point and a dark outline all round, without a line across
  its middle or steps along its edges.
- [ ] **Size of the nameplate marks.** The icons are about as large as EllesmereUI's debuffs and lie in front of the plate. Say so
  if they are too large in a big pull, or if one stands away from its nameplate.
- [ ] **Service health.** After a /reload, the minimap button's icon has its normal colour and its tooltip shows no
  red line while `inputs\auto\last-update.md` and `last-refresh.md` show no failure.
- [ ] **Pages.** `/fpl prep`, `/fpl consumables`, `/fpl reference`, `/fpl gear` and `/fpl options`: pictures, icons and
  symbols show, no text runs over an edge, windows drag and Esc closes them. In a dungeon the preparation page shows the
  zone's picture; a band without one means that the guessed file name is wrong.
- [ ] **Preparation in a group.** In a dungeon out of combat, every member shows your blessing, or the one to cast:
  Wisdom for the healer and Kings for the others. Tick a consumable that you carry: it appears on the panel
  between pulls and goes away once its effect is up.
- [ ] **Run review.** After a dungeon run and a /reload outside the dungeon about 35 minutes later, the review
  opens once with a bar for each pull. Clicking a bar changes the line under the bars.
  Each entry under "Try next run" is headed by its pulls, such as "Boss pulls (9)", with the casts to change below it.
- [ ] **Blue and red borders.** The blue border (Hammer of Justice, Cleanse, a worn item) and the red one (Templar's
  Bulwark, Lay on Hands, the healing potion) move like the gold one, and the icon inside keeps its own colours.
- [ ] **Cleanse highlight.** With a magic, poison or disease effect on you or a party member, in and out of combat,
  the Cleanse button has the animated blue border and no colour over its icon. Check that it animates again on
  a second effect and clicking still casts Cleanse. Move the button to
  another bar page outside combat: the border follows it. BugSack shows no ForeverProtLogger error. If nothing
  shows, the save's `workarounds.cleanse_overlay` tells the PC how far setup got.

- [ ] **Dungeon notes.** In a dungeon with notes, the panel names no enemies between pulls. A click on its header opens
  Preparation, and "Dungeon notes" there lists the Crusader targets, the Undead and demons, and the likely casters.

## Tooltips and gear

- [ ] **Item tooltips.** Hover a worn item, a bag item, one outside the score table, a scored item linked in chat and a loot
  roll. Each shows FPL lines that start with the verdict; with Shift the pull sizes appear; a shirt or tabard shows none.
  The loot roll shows "Loot etiquette" (the client's names for reading a roll were not checked).
- [ ] **Rings and trinkets.** Hover a ring or trinket from the bags: the line under the verdict says which worn one to
  replace, or to keep both, and two "Instead of" lines name both. Hold Shift: each pull size shows two values in the order
  of the names above them. Say if a line wraps, or if a name is cut so short that you can't tell the two apart.
- [ ] **Equipment page.** Click a row and compare its values with the tooltip's. Put a suggested item on: its row changes to
  "Worn".
- [ ] **After a gear change.** Swap a worn item for a bag item, then hover another candidate for that slot before
  the PC rebuilds: it reads "vs <item worn now>". The old item in the bags shows an upgrade score, not
  "FPL item value equipped".
- [ ] **Wear, keep, sell.** Hovering a bag item shows one line such as "FPL: Keep (swimming)"; the worn item shows
  none. `/fpl gear list` prints the bag and bank items, Wear first, and the vendor total of the Sell items.

## Settings

- [ ] **Settings and launcher.** Left-click the minimap button and change one switch: Esc > Options > AddOns shows the same
  value. In combat the window opens, and "All settings" says that the page opens after combat. BugSack stays empty. Esc >
  Options > Keybindings > AddOns has an FPL section.

## Game values that need play

- [ ] **Ranks at a level up.** At a level that unlocks a rank, `/fpl` names it in "Check with a trainer for ...";
  after learning it at the trainer, that rank leaves the line.
- [ ] **Iron Creed ranks 2 and 3.** Hover Iron Creed in the talent window and write down the "Next rank" damage
  reduction. With the rank taken, tank one dungeon with Holy Strike on cooldown; the export measures it
  (register entry `mitigation.iron_creed`).
- [ ] **Percent markers and seal sound** (`Workarounds.lua`). `/fpl rotation marker`, then spend mana below 30%:
  the left square appears in combat with no error; a target under 20% health shows the right square.
  `/fpl rotation sealsound`, then Judge in combat: a sound when the seal leaves means the client accepts it.
- [ ] **Cost.** Several pulls with the panel shown: nothing stutters.
