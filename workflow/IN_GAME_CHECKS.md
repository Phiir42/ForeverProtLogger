# In-game checks for the panel, tooltips and settings

The mock client tests cover the logic behind these items, but not how the
panel and tooltips look, taint or frame time, so each item needs a check in the
Forever client. Install the addon with `.\tools\deploy.ps1`, type `/reload`,
and go through the list. Mark each item with the date and what you saw, or
write down what was wrong.

## 0.5.69

- [ ] In a pull the panel's next ability and the bar highlight move right after each cast, and an ability on
  cooldown is highlighted when it comes ready, with no visible delay compared with 0.5.68. Countdown numbers may
  change up to a quarter second late.
- [ ] The attacker count and the profile badge follow enemies joining and dying as before.
- [ ] No Lua errors over a dungeon run, and after `/reload` the newest pulls still carry `mana_probe` rows.

## 0.5.68

- Out of combat, target a trash enemy with no seal up: the panel's next ability and the bar highlight are Seal of
  Fury. Cast it: they move to Judgement. Let the seal run out: they return to the seal.

## 0.5.67

- [ ] Play normally through a low-mana fight and recovery. Leave the enemy targeted
  for some of the fight. No test heal is required. Check for Lua errors or pauses.
  After combat, reload or log out and run the [mana comparison](../docs/pc-tools.md#mana-affordability-mana_probepy).
  Check for cast times, both mana flags and fixed prices on each Holy Light rank.
  Inspect disagreements before relying on any new threshold.

## 0.5.66

- [ ] Alone outdoors, check that carried oil and food appear when their effects are missing.
  Eat Mithril Head Trout for 10 seconds. Well Fed should remove the food line. Apply oil and check
  that its line disappears. Join and leave a party without changing the reminders.
- [ ] In `/fpl options`, open **Missing consumables**. Check that the list appears above Settings,
  excludes carried and active groups, and works with the rotation panel hidden.

## After 0.5.62 (Rotation.lua split)

- [ ] **Load.** Run `.\tools\deploy.ps1`, close the game fully and start it again. `/fpl` shows the installed version and no Lua
  error appears at login. `/fpl rotation show` shows the panel, and the next-ability glow, the prep list and
  `/fpl rotation reads` after one pull work as before.

## Rotation panel

- [ ] **Layout.** Type `/fpl rotation show` out of combat.
  - The panel is dark, with a thin edge.
  - "ROTATION" is at the top left and a pull size badge at the top right.
  - Below them is a 40 px icon with the ability's name and a grey line. Then
    comes a numbered list with small icons, then notes with coloured dots.
  - No text overlaps the icon or runs past the right edge.
- [ ] **Width.** With EllesmereUI's font loaded, no ability name ends in "...", and
  the panel is as wide as its longest row.
  - Hover the bottom-right corner and a resize grip shows. Drag it wider, then
    `/reload`: the width stays.
  - With the panel locked, the grip doesn't show.
  - Reset position sets the width back to Auto.
- [ ] **Long names.** Find a row with a long ability name and a condition, such
  as "Blessing of Sanctuary". The panel widens to fit the whole name, and the
  condition sits at the right edge. Only at 420 px is the condition cut with
  "...".
- [ ] **Next row.** In a pull, the row for the ability to use next has a faint
  green bar, a white name and a gold number. The other rows' names are grey.
- [ ] **Badge.** With the pull size on Auto (`/fpl rotation auto`), after
  `/reload` and before any pull, the badge reads something like "2-4 mobs?" in
  dim grey. During and after a pull it shows the attackers counted, for example
  "2-4 mobs (3)". If the count can't be read it keeps the "?", and a boss pull
  shows "Boss" with no count. After `/fpl rotation 2-4` it reads "2-4 mobs" in
  near-white, with no count, and keeps that after `/reload`.
- [ ] **Boss header.** After `/fpl rotation boss`, the header shows the boss's
  name in place of ROTATION.
- [ ] **Glow colour.** In a pull, the glow around the big icon matches the action
  bars: gold with the proc animation, or green if the bars use the plain outline.
  `/fpl rotation check` reports which style the bars use.
- [ ] **Out-of-combat highlight (0.5.60).** Out of combat, target a living enemy: the next ability's button is
  highlighted. Clear the target: only missing self-buffs stay highlighted. The Consecration macro button has no
  green border.
- [ ] **Reason note (0.5.60).** In a pull the panel has a grey note such as "3 attackers   Threat: default".
  When another enemy joins, the note and badge should change together.
- [ ] **Taunt note (0.5.60).** In a dungeon party, let an enemy other than your target attack a party member. A red
  note reads "Not on you: <name>   Target it, Judgement", or a count if names are hidden. `/fpl rotation reads`
  lists `loose` when it was shown. If it never shows, the tanking flag on nameplates is hidden in dungeons.
- [ ] **Wisdom at low mana (0.5.61).** Fight one enemy until Consecration is greyed out for mana. The panel
  suggests Seal of Wisdom, then Judgement, then Seal of Fury again once it is affordable.
- [ ] **Fade.** Out of combat with no target, the panel drops to 60% opacity.
  It returns to full within a second of targeting an enemy, and stays at full in
  combat. `/fpl rotation fade` turns the fade off, and typing it again turns it
  back on.
- [ ] **Drag, scale, reset.** Drag the panel somewhere, then type
  `/fpl rotation scale 1.5` and `/fpl rotation scale 0.8`. The top-left corner
  stays where you put it, and `/reload` keeps the position. `/fpl rotation reset`
  moves the panel back to just right of and below the centre of the screen.
- [ ] **Lock.** `/fpl rotation lock` stops dragging. Typing it again unlocks.
- [ ] **Compact and rows.** `/fpl rotation compact` hides the conditions and the
  notes, except the aura line. `/fpl rotation rows 4` shows only the top four
  abilities.
- [ ] **Aura line.** The aura recommendation fills `FPLRotation.aura` out of
  combat from the score table's aura values. With a
  different aura up, the notes start with "Aura: <name> (now <running>)" and a
  gold dot. With no aura up, the line ends in "(none up)". Once you switch to
  the named aura, the line goes away.
- [ ] **Prep reminders.** In a dungeon out of combat, check that only carried items appear.
  Drag the unlocked panel’s bottom-right corner up to limit the rows and check the hidden count.
  Start combat or disable "Prep reminders" and check that the list disappears.

- [ ] **Prep list contents.** `/dump FPLRotation.prep` out of combat lists an
  armor kit line for a chest, legs, hands or feet item of item level 25 or more
  without a Mystic Thick Armor Kit, unless the score table values the enchant on
  it at least as highly as the kit; an enchant the table hasn't valued gives a
  line with `known = false`. An item with the kit gets no line. Check that the elixir buff IDs
  (Holy Power 1310077, Greater Arcane Elixir 17539) and Well Fed (1249520) match
  the buffs the items give on Forever: drinking the elixir or eating should
  remove its line. Whether the two elixirs stack is not yet known. With one of
  them up, `/fpl snapshot` and the next refresh should export without an
  unknown-buff stop; the buff table in `config/constants.yaml` has their
  spell power from the item tooltips.
- [ ] **Prep list from the PC's consumables.** After `deploy.ps1` and a game
  restart with `inputs\AdviceData.lua` built, `/dump FPLAdvice.level` prints a
  number. In a dungeon out of combat, each consumable group with no buff up
  shows its most valuable item in your bags. Groups with no carried item stay hidden.
  Drinking an elixir, eating or reading a scroll should remove its
  group's line; a line that stays means the buff ID in
  `config\consumables.yaml` is not the buff the item gives on Forever. With
  one of them up, `/fpl snapshot`, `/reload` and the next refresh should
  export without an unknown-buff stop (`inputs\auto\last-refresh.md`). Also
  check whether a party member's buff of the same stat (Power Word: Fortitude
  against a Scroll of Stamina) replaces the scroll's buff: the list can't tell
  and would keep naming the scroll.
- [ ] **Talent line.** With `AdviceData.lua` installed and a talent point
  unspent after a level-up, the notes show "Talent point: " and the next talent
  of the PC's order with its rank, such as "Talent point: Iron Creed 2/3", out
  of combat. It goes away a few seconds after you spend the point on that
  talent (the talent change saves a snapshot, which the line reads), and also
  after a point spent on another talent, until the next refresh on the PC and
  `/reload`. It is hidden in combat and after `/fpl rotation talents` or
  "Talent hint" on the settings page turns it off. If the line stays after the
  point is spent, check with `/fpl status` that a new snapshot was saved.
- [ ] **EllesmereUI style.** Turn on "Match EllesmereUI style".
  - The header and the next row's number take EllesmereUI's accent colour
    (bronze by default on Forever), and all the text takes its font.
  - Change the accent in EllesmereUI, and the panel follows at its next redraw.
  - Turn the setting off, and the gold and the game's fonts come back.

## Item tooltips

- [ ] **Bag item.** Hover an armour piece in your bags.
  - After a blank line, "FPL upgrade score" shows in gold, with
    "vs <worn item>" on the right in grey.
  - There's one row per pull size, with one decimal and a + or - sign.
  - A grey "Hold Shift for details" line follows. An item scored from its
    stats alone also shows an amber "Estimate from stats only" line without
    Shift.
- [ ] **Shift.** Hold Shift, then hover the item. The tooltip adds:
  - the zone and level line, and "Values in Stamina equivalents";
  - the "Replaces ..." lines when the slots differ;
  - the caveats.

  Pressing Shift while a tooltip is open doesn't redraw it, because a redraw
  could taint Blizzard's tooltip. Move off the item and back.
- [ ] **Unscored item.** Hover an item that isn't scored. It shows one amber line
  with "Hold Shift for details" under it, and Shift shows the steps. The
  wording is listed in [TEXT_CHANGES.md](TEXT_CHANGES.md).
- [ ] **Equipped item.** Open the character pane (C) and hover a worn item.
  - The header reads "FPL item value" in gold and "equipped" in grey.
  - Each pull size has a row with a white value: whole numbers from 10 up, one
    decimal below 10.
  - If something in your bags beats the worn item, a "Best upgrade" line
    follows, giving "+N.N Name" per pull size.
  - With Shift held, the tooltip shows the zone line, "Values in Stamina
    equivalents" and the item's caveats. It shows "No scored upgrade in your
    saved bags" when nothing beats the item.
  - Hover each ring and each trinket. Each one uses its own slot. Shift adds
    "A ring or trinket counts for the slot it scores best in".
  - Wear a ring that has an identical copy in your bags. The worn ring still
    shows "FPL item value", not the copy's upgrade score.
  - A score table built before worn values existed shows "FPL upgrade score /
    equipped", with only the upgrades, or "no upgrade" where there is none.
- [ ] **Shirt and tabard.** Neither one gets FPL lines.
- [ ] **Comparison tooltips.** Hover a bag item with the comparison tooltips
  beside it (hold Shift, or turn on the always-compare setting). The comparison
  tooltips have no FPL lines, and the hovered item shows its block once.
- [ ] **Chat link.** Link a scored item in chat and click it. The chat link window
  shows the score block once. A linked worn item shows the equipped layout.
- [ ] **Changed gear.** Swap a worn item, then hover a bag item and a worn item.
  Both show the amber "Scores out of date ..." line under the header.

## Settings page and launcher

- [ ] **Settings page.** Type `/fpl options`, or open Esc > Options > AddOns >
  ForeverProtLogger.
  - "ForeverProtLogger <version>" is at the top.
  - There are three sections: Rotation panel, Logging and Other. Hovering a
    section header shows its description, if the client draws header tooltips.
  - Every control is there: the checkboxes, the scale, rows and width sliders,
    the pull size and combat logging dropdowns, and the Reset position button.
- [ ] **First run.** On a character with no PC tables installed, the settings page
  shows "Nothing from your PC yet: ..." under the version. After
  `/fpl debug on`, the next login prints the settings line, once.
- [ ] **Two-way sync.** With the page open, type `/fpl rotation lock` in chat. The
  "Lock position" checkbox should follow; if it doesn't, the client lacks
  `Settings.NotifyUpdate`, so note that. Change the scale on the page, and the
  panel resizes.
- [ ] **Pull size list.** The pull size dropdown lists Auto and only the pull sizes
  in the installed rotation data.
- [ ] **Taint.** Open the settings page and change both dropdowns. Close the page.
  Type `/fpl rotation lock` and `/fpl rotation unlock` in chat. Enter combat
  and open a Blizzard settings dropdown or your spellbook. Write down any
  "blocked action" or "interface action failed" message. If one shows, run
  `/console taintLog 1` before trying again.
- [ ] **In combat.** `/fpl options` in combat says the page opens after combat.
- [ ] **Minimap button.** With EllesmereUI's minimap, the FPL button sits in its
  addon button group. Without EllesmereUI, the button sits on the minimap's edge
  and can be dragged around it.
  - Left-click opens the settings page, and right-click shows or hides the
    panel.
  - The tooltip has a status line, for example "Pull size auto, logging on,
    scores from a snapshot 3 h ago".
  - `/fpl minimap` hides the button and shows it again.
- [ ] **Addon compartment.** If the client has the addon compartment (the button
  by the minimap that lists addons), ForeverProtLogger is listed there with the
  Holy icon. Clicking it does the same as clicking the minimap button.
- [ ] **Key bindings.** Esc > Options > Keybindings > AddOns has an FPL section
  with "Show or hide the rotation panel" and "Open settings". Bind both and try
  them.
- [ ] **.toc icon.** The addon list (Esc > AddOns) shows the Seal of Fury icon
  beside ForeverProtLogger.

## Cost

- [ ] **No new lag.** Do a few pulls with the panel shown. Nothing stutters
  compared with before, and `/fpl rotation reads` still reports the reads.

## Recorder in eight files (0.5.4)

The mock loads the eight files in `.toc` order, but only the client shows that it does. The game reads a new
file only at launch, so quit the game completely after `.	ools\deploy.ps1` and start it again; `/reload` is
not enough.

- [ ] **Login.** No Lua error at login, and the AddOns list shows ForeverProtLogger 0.5.4.
- [ ] **Status.** `/fpl status` prints the status lines as before.
- [ ] **Snapshot.** `/fpl snapshot force` stores a snapshot, and `/fpl status` counts it.
- [ ] **Pull.** After one pull, `/fpl pulls 1` lists it with its time, length and zone.
- [ ] **Rotation.** `/fpl rotation` hides or shows the rotation panel; type it again to put it back.
- [ ] **Reload.** `/reload` gives no Lua error, and `/fpl pulls 1` still lists the pull.

## Measurements that need play (2026-12-11)

The 24 logs through 10 December could not settle these. Combat logging is on in every zone by default
(`/fpl` shows it), and the next refresh reads the new log.

- [ ] **Iron Creed, ranks 2 and 3.** Rank 1 is 2% (58 of 58 logged hits). Open the talent window and hover Iron
  Creed: write down the "Next rank" line's damage reduction, and after taking that rank the one after it. With
  rank 2 or 3 taken, tank one dungeon with Righteous Fury up and use Holy Strike on cooldown. The export then
  prints "with Iron Creed up as well ... Iron Creed takes off N%"; about 60 swings taken under the aura give
  N within half a point.
- [ ] **Flurry Axe proc rate.** With a Flurry Axe in the main hand, fight for about 5 minutes (200 landed white
  swings; any enemies, the normal rotation). The log's `SPELL_EXTRA_ATTACKS` lines name the proc, so Reckoning's
  extra attacks do not mix in. 200 swings give the rate within about 2 points; a full dungeon run within 1.
- [ ] **A healing-only item.** If an item reads "Increases healing done by up to X" with no damage part, hover
  Seal of Fury in the spellbook out of combat and write down the "inflicts A to B" numbers, equip the item,
  and read them again. One third of X as spell power raises both by 0.35 x X / 3. Then `/reload` so the snapshot
  has it.
- [ ] **Swings from behind.** The logs show that an enemy behind you is never dodged, parried or blocked, read
  from the positions in 49,798 swings. A direct check takes two minutes: pull one enemy that only melees, cast
  Holy Shield, turn your back to it for a minute (about 30 swings), then face it for a minute. The first minute
  should have no dodge, parry or block in the log.
- [ ] **Holy Strike's tooltip at each new level.** After each level up, `/fpl snapshot force` out of combat. The
  saved spellbook shows whether the rank's "additional A to B" grows with level at the same spell power.
- [ ] **Workaround checks (`Workarounds.lua`).** After a full game restart, fight one enemy outdoors until it
  dies and one pack in a dungeon, then `/reload`. `FPLRotationDB.workarounds` then holds `combat_world`,
  `combat_instance`, `events_world` and `events_instance`. The answers that decide what to build: whether
  `isActive` and `isOnGCD` in `cooldowns` are plain in combat, whether `hammer_usable` is plain and `hammer`
  shows it turning true near 20% health, whether `mana_marker` says "applied", whether `seal_auras` differs
  between the seal that is up (`seal_cast`) and the others, whether `units` shows plain maximum health before
  and during a pull, and whether `power_events` and `died_events` are above zero.
- [ ] **Percent markers.** `/fpl rotation marker`, then spend mana to below 30%: the left square should appear
  in combat with no error. Bring a target below 20% health: the right square should appear.
- [ ] **Seal sound.** Cast a seal, `/fpl rotation sealsound`, then Judge in combat. A sound at the moment the
  seal leaves means the client accepts the request. The line printed by the command shows the client's answer.
- [ ] **Scores after a change (0.5.71).** Equip a different item or level up, then hover an item: the scores
  should still show, under an amber line saying they were built for your earlier level, gear or talents. After
  the next save and refresh the line should go away.
