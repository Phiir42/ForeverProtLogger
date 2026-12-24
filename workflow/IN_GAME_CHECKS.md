# In-game checks

The mock client tests cover the logic behind these items, but not the real client. The addon checks part of its
behaviour itself during normal play (`SelfCheck.lua`), and each refresh writes the result to
`inputs\auto\in-game-checks.md` (`pipeline/self_checks.py`). Checked automatically, with no action from Chris:

- the installed version and build (the commit it was installed from) and the installed RotationData, ItemScoreData
  and AdviceData tables are the ones the client loaded, and the styled panel attached;
- no action blocked by the client and no Lua error in the addon, per session;
- the panel ran every pull without an error, and its longest refresh stayed under one frame;
- each highlighted action button still held the highlighted spell (checked every 2 s in a pull);
- how many dungeon pulls began without a seal and with the seal icon up before them, and whether the client says which
  party member an enemy attacks.

What still needs Chris is below: things only a person can see, or that need a particular action in game. Each is
one check on the current build. Tell the thread what you saw, or tick the box. Checks named by older builds, and
what the saves showed for them, are in the archive's
[in-game checks to 17 December](../docs/archive/in-game-checks-to-2026-12-17.md).

## How it looks

- [ ] **Rotation panel.** `/fpl rotation show` out of combat. With EllesmereUI's font, no ability name ends in
  "...". Out of combat with no target the panel fades to 60%. Drag, `/fpl rotation scale`, `lock` and `compact`
  work, and "Match EllesmereUI style" in the settings takes the accent and font.
- [ ] **Bar highlight.** In a pull the panel's Next ability and its action bar button move right after each cast.
  Out of combat, targeting a living enemy highlights the first ability. No green macro border.
- [ ] **Survival cover.** On Auto, in a pull with Holy Shield ready but not Next, drop under 50% health: Holy
  Shield with "Survival   health under 50%" covers the Next icon and both lines, and clears above 50%. If only
  the icon changes, the client refused a hidden colour on text: say so.
- [ ] **Templar's Bulwark cue.** Its action bar button turns red when health falls under the cue's share in a
  pull, and clears when health rises.
- [ ] **Potion and worn item cues.** In a pull under 30% health with a healing potion ready, its icon with a red rim
  shows over the panel's top edge, and its button turns red if it is on a bar. With Chained Essence of Eranikus worn
  and ready, its icon with a green rim shows once five enemies have been on you for 2 seconds, or 5 seconds
  into a boss pull. Both clear after the use.
- [ ] **Service health.** After a /reload, the minimap button's icon has its normal colour and its tooltip shows no
  red line while `inputs\auto\last-update.md` and `last-refresh.md` show no failure.
- [ ] **Run review.** After a dungeon run and a /reload outside the dungeon about 35 minutes later, the review
  window opens once: its text fits, the close button and Esc close it, it can be dragged, and `/fpl review`
  opens it again.
- [ ] **Cleanse overlay.** With a magic, poison or disease effect on you or a party member, in and out of combat,
  the Cleanse button shows a blue, green or brown layer, and clicking it still casts Cleanse. Move the button to
  another bar page outside combat: the layer follows it. BugSack shows no ForeverProtLogger error. If nothing
  shows, the save's `workarounds.cleanse_overlay` tells the PC how far setup got.

- [ ] **Dungeon mobs.** Between pulls in a dungeon with tips, the panel lists one mob per line with its action at the
  right edge, and nothing overlaps.

## Tooltips and gear

- [ ] **Item tooltips.** Hover a worn item, a bag item in the score table, one outside it, and a scored item linked
  in chat. Each shows FPL lines; with Shift the detail lines appear; a shirt or tabard shows none. A
  candidate item's lines start with the verdict, and no line shows ±.
- [ ] **After a gear change.** Swap a worn item for a bag item, then hover another candidate for that slot before
  the PC rebuilds: it reads "vs <item worn now>". The old item in the bags shows an upgrade score, not
  "FPL item value equipped".
- [ ] **Wear, keep, sell.** Hovering a bag item shows one line such as "FPL: Keep (swimming)"; the worn item shows
  none. `/fpl gear list` prints the bag and bank items, Wear first, and the vendor total of the Sell items.

## Settings

- [ ] **Settings page and launcher.** `/fpl options` (or Esc > Options > AddOns) opens the page; the minimap button
  and, where the client has it, the addon compartment open it too. Change both dropdowns and close the page: BugSack stays empty. In combat
  `/fpl options` says the page opens after combat. Esc > Options > Keybindings > AddOns has an FPL section.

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
