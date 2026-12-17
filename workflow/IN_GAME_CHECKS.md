# In-game checks for the panel, tooltips and settings

The mock client tests cover the logic behind these items, but not the real client. Since 0.5.112 the addon checks
part of this itself during normal play (`SelfCheck.lua`) and the refresh writes the result to
`inputs\auto\in-game-checks.md` (`pipeline/self_checks.py`). Checked automatically, with no action from you:

- the installed version and the installed RotationData, ItemScoreData and AdviceData tables are the ones the client
  loaded, and the styled panel attached;
- no action blocked by the client and no Lua error in the addon, per session;
- the panel ran every pull without an error, and its longest refresh stayed under one frame;
- each highlighted action button still held the highlighted spell (checked every 2 s in a pull).

Items below that these cover are marked "(automatic)". What still needs you, because only a person can see it or
it needs a particular action in game:

1. How the panel, the bar highlight and the tooltips look (layout, colours, the Survival cover at low health).
2. At level 50 and later, `/fpl` against the trainer's ranks after learning a rank.
3. Hovering items: a worn item, a bag item in the score table and one outside it show score lines.
4. The settings page (`/fpl options`) and the launcher button open and change settings.

Install with `.\tools\deploy.ps1` when a change adds a file, then `/reload`.

## 0.5.147

- [ ] After a /reload, the minimap button's icon has its normal colour and its tooltip shows no red line while
  `inputs\auto\last-update.md` and `last-refresh.md` show no failure. `ServiceHealthData.lua` is in the installed
  addon folder and its `.toc`.

## 0.5.146

- [ ] After the first dungeon run on 0.5.146 and a /reload outside the dungeon about 35 minutes later, the run
  review window opens once: its text fits the window, the close button and Esc close it, it can be dragged, and
  `/fpl review` opens it again. With the panel's EllesmereUI style on, the header takes the accent and the font.

## 0.5.125 through 0.5.127

- [ ] After reloading, compare the installed and loaded versions and snapshot IDs in
  `inputs/auto/in-game-checks.md`. Test the launcher, settings, action buttons and panel with EllesmereUI.
- [ ] Change between a boss and trash, change the row limit and enter combat. Check for leftover rows,
  incorrect cooldowns or stale notes. Confirm the Survival cover changes at the normal health threshold.
- [ ] Compare the same item before and after changing the worn piece. Check Shift for missing effect
  reasons on both items, and check the normal tooltip for a score in every available profile.

## 0.5.124

- [ ] With an item worn that the loaded score table never scored (for example Fatebound Buckler after a table built
  with Crest of Elucidation), a bag or chat candidate for that slot shows "vs <worn item>" and no amber "Compared
  with ..., worn when the scores were built" line.
- [ ] After the first table built with this version, a listed dungeon item you don't carry (for example Gizlock's
  Hypertech Buckler) shows its rows with no "Estimate from stats only" line.

## 0.5.132

- [ ] After the first table built with this version, hovering a bag item (for example Cloak of Hermitic Bliss) shows
  one line such as "FPL: Keep (swimming)", once, and hovering the worn item on the character pane shows none.
- [ ] `/fpl gear list` prints the bag and bank items, Wear first, and the vendor total of the Sell items.

## 0.5.131

- [ ] Take off an item the loaded scores were built with and put on another (for example Dusty Mail Boots off,
  Gnomish Water Sinking Device on). Before the next rebuild, the old item in the bags shows "FPL upgrade score vs
  <item worn now>", not "FPL item value equipped".

## 0.5.129 and 0.5.130

- [ ] In Auto with a party threat warning, a ready and usable Holy Shield should cover the Next line
  under half health. Check the warning and the ordinary suggestion again above half health.
- [ ] Move the existing Cleanse button between pages or change its macro outside combat. Check that
  the colour follows the button, casts still work and BugSack stays empty with EllesmereUI.
  Page changes during combat should take effect after combat.

## 0.5.122

- [ ] With a magic, poison or disease effect on you or a party member, in and out of combat, your Cleanse button
  shows a blue, green or brown layer and clicking it still casts Cleanse. No ForeverProtLogger error in BugSack.
  If nothing shows, the save's `workarounds.cleanse_overlay` (container, slots, dressed) tells the PC how far setup got.

## 0.5.121

- [ ] After `/reload`, BugSack shows no Dispel.lua error and nothing appears left of the rotation panel.

## 0.5.119

- [ ] After the next refresh and `/reload`, hover an item near your level with an effect the model gives no fight
  value (for example a "Reduces the hit chance of Charm effects" line). Its note should read "No fight value: ..."
  with the reason, not "Not counted: ...".

## 0.5.118

- [ ] After the next refresh and `/reload`, hover Crest of Elucidation (or another shield) with Twilight Barrier worn.
  The rows compare the two shields without Mithril Spike, and a line "Your enchant: Mithril Shield Spike" gives
  the spike's value. Hover the worn Twilight Barrier: an "Enchant: Mithril Shield Spike" line under its value, and
  with Shift up to three other shield enchants as the change from the spike.

## 0.5.117

- [ ] After the next refresh and `/reload`, hover Jewel and Rune of the Guard Captain at the Revantusk vendor. The
  spell power and attack power lines should no longer show as "Not counted"; on a Maraudon table each should note
  that the Forest and Grassland bonus does not apply.

## 0.5.116

- [ ] After the next refresh and `/reload`, hover Glimmering Mithril Insignia and Satchel of Potions. The pack lines
  (1 attacker, 2-4, 5+) should no longer count their use; boss lines should count it in full.

## 0.5.113

- [ ] Hover Glimmering Mithril Insignia (vendor, Stranglethorn Vale) after the next refresh and `/reload`. Its use
  line should no longer show as "Not counted"; the Princess Theradras line should be about 6 higher than before
  (fear immunity), the others close to unchanged.

## 0.5.111

- [ ] After `/reload` on 0.5.111, hover a worn item, a bag item in the score table and one outside it. Each should
  show the same lines as on 0.5.110, and `/fpl snapshot` should store a snapshot with no Lua error. 0.5.111 moves
  code into two new files (`ItemEstimate.lua`, `SnapshotStore.lua`) without changing what it does.

## 0.5.110

- [ ] After the first login or `/reload` on 0.5.110, wait 10 seconds out of combat, then `/reload` again. The saved
  file (`WTF\Account\<account>\SavedVariables\ForeverProtLogger.lua`) should be about 1.3 MB smaller, the next
  refresh should build its tables as before, and `/fpl` should show no Lua error.

## 0.5.109

- [ ] In a pull with the objective on Auto and Holy Shield ready but not the Next ability, drop under 50% health.
  Holy Shield with "Survival   health under 50%" should cover the Next icon and both lines, and clear above 50%.
  If only the icon changes and the old text still shows, the client refused a hidden colour on text: say so.

## 0.5.93 through 0.5.103

- [ ] At level 50, compare `/fpl` with the trainer for Seal of Fury 6,
  Holy Shield 3 and Consecration 4. After learning a rank, check that
  the reminder disappears once the spellbook updates.

- [ ] Switch from a friendly unit to an enemy before a pull. Check
  the opener and panel fade. Hide the panel during a pull, switch
  targets, then show it and check the attacker count and threat hint.

- [ ] After a fight, compare the first readable mana with the audit's
  `exit` row. Drink before the next pull and check the `drink` row for
  the aura ID, elapsed time and mana regeneration. Check that the next
  pull starts without inheriting the prior reading.

- [ ] (automatic: highlight check) With no highlighted spell, wait for the action bars to load. Move
  a spell or edit its macro, then target an enemy. Verify the highlight
  follows the correct button and clears when no spell is needed.

- [ ] Before combat, change aura or blessing and switch targets. Check that
  reminders clear immediately when you apply the missing buff.
- [ ] During a single-target fight, check the seal hint before and after a
  target change. Record whether current mana and the threat state are visible.
  Compare a boss with an ordinary enemy. The opening seal uses separate rules.
- [ ] At low enemy health, check Hammer of Wrath after changing objectives.
  Snapshot 201 permits it last on ordinary single targets and omits it from
  the pack and boss orders. Check the table again after a new export.
- [ ] Hover Earth Warder's Vest and verify its passive mana effect has no
  unsupported-effect warning. Check the Noxxion and Razorlash scores against
  the installed gear report for the same snapshot.
- [ ] (automatic: refresh time) Compare frame time during repeated pulls. After a save, check mana
  probe counts, price and rank coverage and whether any pull reached the cap.

## 0.5.72 through 0.5.77

- [ ] During a party pull, switch targets and verify the panel, action bar and
  nameplate threat update without errors. Check panel timing during a cast
  and immediately after a cooldown ends. Compare frame time with the panel
  open and closed under similar conditions.
- [ ] Check a five-enemy pull with Seal of Fury active. Compare the suggested
  ability and Holy Shield reserve with the regenerated rotation table.
- [ ] Shift-hover a scored item used by a saved set. Confirm the relevant
  encounter, number of swaps and survival or mana trade. Check the fifth
  Krol'dok piece at zero and full stacks, and an underwater comparison.
- [ ] After changing targets in combat, save and check whether the pull has
  `creature_types` for those exact GUIDs. Compare matches with the native
  attackers in the export. Keep hidden targets unclassified.
- [ ] Check a trimmed snapshot after learning a rank. Confirm the saved
  spell IDs agree with the full spellbook at that level.

## 0.5.69

- [ ] In a pull the panel's next ability and the bar highlight move right after each cast, and an ability on
  cooldown is highlighted when it comes ready, with no visible delay compared with 0.5.68. Countdown numbers may
  change up to a quarter second late.
- [ ] The attacker count and the profile badge follow enemies joining and dying as before.
- [ ] (automatic: Lua errors) No Lua errors over a dungeon run.

## 0.5.68

- Out of combat, target a trash enemy with no seal up: the panel's next ability and the bar highlight are Seal of
  Fury. Cast it: they move to Judgement. Let the seal run out: they return to the seal.

## 0.5.67

- [ ] Play normally through a low-mana fight and recovery. Leave the enemy targeted
  for some of the fight. No test heal is required. Check for Lua errors or pauses.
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
- [ ] **Aura line.** The panel recommends an aura out of
  combat from the score table's aura values. With a
  different aura up, the notes start with "Aura: <name> (now <running>)" and a
  gold dot. With no aura up, the line ends in "(none up)". Once you switch to
  the named aura, the line goes away.
- [ ] **Prep reminders.** In a dungeon out of combat, check that only carried items appear.
  Drag the unlocked panel’s bottom-right corner up to limit the rows and check the hidden count.
  Start combat or disable "Prep reminders" and check that the list disappears.

- [ ] **Prep list contents.** The prep panel out of combat lists an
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
  wording is listed in [TEXT_CHANGES.md](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/TEXT_CHANGES.md).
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
- [x] **Mob identity reads in a dungeon (0.5.138).** Read 17 December from Ragefire Chasm; results in
  docs/parser-validation.md, "Mob identity reads in Ragefire Chasm". Still open: raid markers, enemy cast bars,
  a fleeing mob, an Undead target. In any dungeon, click several different mobs out of combat
  (a boss, a caster, a melee mob, an Undead or Demon if there is one), pull a pack, then `/reload`.
  `workarounds.targets_instance` lists each clicked mob: which of `class`, `sex`, `power_type`, `power_max`,
  `family`, `creature_type`, `boss_mob`, `raid_marker` and the `spells` range and usable answers are plain, and
  `where` (map, position, subzone). `events_instance.plate_casts` above zero means enemy cast starts are visible.
  `events_instance.reach` (0.5.142) shows whether Holy Strike's range on the target is plain in combat: let a
  humanoid flee at low health to see it turn false.
- [ ] **Percent markers.** `/fpl rotation marker`, then spend mana to below 30%: the left square should appear
  in combat with no error. Bring a target below 20% health: the right square should appear.
- [ ] **Seal sound.** Cast a seal, `/fpl rotation sealsound`, then Judge in combat. A sound at the moment the
  seal leaves means the client accepts the request. The line printed by the command shows the client's answer.
- [ ] **Scores after a change (0.5.71).** Equip a different item or level up, then hover an item: the scores
  should still show, under an amber line saying they were built for your earlier level, gear or talents. After
  the next save and refresh the line should go away.

## Checks named by builds 0.5.14 to 0.5.59

These checks cover the addon and the measurements to make after a save.
The [changelog](../CHANGELOG.md) describes each build.

- [ ] 0.5.59: Check `/fpl threat` after the next party pull. Evidence: [selected target aggro losses](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#selected-target-aggro-losses-12-december-2026).
- [ ] 0.5.58: Check the first live party reads after reload. Evidence: [threat changes between samples](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#threat-changes-between-samples-12-december-2026).
- [ ] 0.5.57: Check tanking flag availability during live party combat. Evidence: [threat recovery with hidden amounts](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#threat-recovery-with-hidden-amounts-12-december-2026).
- [ ] 0.5.56: Check live hold behavior when mana, threat and target identity are readable. Evidence: [Wisdom hold after healing](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#wisdom-hold-through-a-health-reset-12-december-2026).
- [ ] Compare discrete returns near the cap when native overflow becomes available. Evidence: [Wisdom overflow](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#wisdom-returns-near-the-mana-cap-12-december-2026).
- [ ] Check gross versus usable Wisdom returns near the mana cap before changing the seal planner. Evidence: [first-tick report](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#consecration-first-tick-coverage-12-december-2026).
- [ ] Check first damage ticks for evidence that judged enemies were actually inside Consecration. Evidence: [multi-target Wisdom report](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#consecration-and-multiple-judgements-of-wisdom-12-december-2026).
- [ ] 0.5.55: Check the first live paired Consecration after reload for the original and latest ranks. Evidence: [paired rank diagnostics](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#consecration-rank-on-paired-hints-12-december-2026).
- [ ] Compare the next low-mana pairs against actual addon hints before changing live pairing rules. Evidence: [mana for adjacent Judgements](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#mana-for-adjacent-judgements-12-december-2026).
- [ ] 0.5.54: Check live rank advice when cooldown fields are hidden after a reload. Evidence: [Holy Shield reserve after reload](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#holy-shield-reserve-after-reload-12-december-2026).
- [ ] Compare errors and later failures on the next independent run before changing live timing. Evidence: [recovery timing across a full schedule](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#recovery-timing-across-a-full-schedule-12-december-2026).
- [ ] Check whether the next independent recording also shows excess recovery in long intervals before changing the replay. Evidence: [mana gap before Holy Shield](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#mana-gap-before-holy-shield-12-december-2026).
- [ ] Compare Holy Shield payments on another recording with more than one isolated sample. Evidence: [confirmed discounts](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#discounts-at-aura-interval-boundaries-12-december-2026).
- [ ] 0.5.53: Check the next at-level pack with balanced scores and confirm recent cast payments against player readings. Evidence: [mana and duration of aura intervals](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#mana-and-duration-of-aura-intervals-12-december-2026).
- [ ] 0.5.53: Check the next at-level pack for aura changes and compare the recorded count with the native timeline. Evidence: [trash aura scores](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#trash-aura-scores-by-attacker-count-12-december-2026).
- [ ] 0.5.52: Check the green border on button 1 after the next client reload. Evidence: [Consecration macro border](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#consecration-macro-border-12-december-2026).
- [ ] Check the estimate on the next large trash pull, especially any attackers with only one recorded event. Evidence: [trash attacker overlap](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#trash-attacker-overlap-12-december-2026).
- [ ] 0.5.51: Check the measured aura scores against new boss fights with adds. Evidence: [overlapping attackers](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#overlapping-attackers-12-december-2026).
- [ ] 0.5.50: Check the next live named boss pull with multiple attackers for the aura source. Evidence: [combat aura selection with adds](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#combat-aura-selection-with-adds-12-december-2026).
- [ ] 0.5.49: Compare the recommendations after more multi-attacker kills. Evidence: [gear scores with adds](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#gear-scores-for-boss-pulls-with-adds-12-december-2026).
- [ ] Compare future boss-only forecasts after reload. Evidence: [single-boss timing](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#single-boss-timing-samples-12-december-2026).
- [ ] 0.5.48: Check live encounter end events and remaining counts. Evidence: [remaining attackers](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#remaining-attackers-after-a-boss-12-december-2026).
- [ ] 0.5.47: Confirm profile selection after the next live instance transfer. Evidence: [instance changes](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#instance-changes-and-named-bosses-12-december-2026).
- [ ] Check the results on an independent run before recommending a revised order. Evidence: [order selection at delayed inputs](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#selecting-priorities-with-input-delays-12-december-2026).
- [ ] Check whether alternative spell orders improve results at measured input delays before changing the installed priority. Evidence: [priority cast spacing](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#priority-cast-spacing-12-december-2026).
- [ ] 0.5.46: Check later paired cast records against the next dungeon log. Evidence: [native cast spacing](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#native-cast-spacing-12-december-2026).
- [ ] 0.5.45: Check the next saved pair records against native cast times. Evidence: [paired cast observations](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#paired-cast-observations-12-december-2026).
- [ ] 0.5.44: Compare the next live paired recommendations with the active profile. Evidence: [paired spell priority](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#paired-spell-priority-12-december-2026).
- [ ] 0.5.43: Check the next live pull for readable cost and usability fields. Evidence: [paid pairs with hidden mana](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#paid-pairs-with-hidden-mana-12-december-2026).
- [ ] 0.5.42: Check actual rank advice after learning Rank 4. Evidence: [new rank checks](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#consecration-after-learning-a-rank-12-december-2026).
- [ ] 0.5.41: Check the panel after a client reload if a number-row shortcut is intercepted. Evidence: [shortcut conflicts](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#consecration-shortcut-conflicts-12-december-2026).
- [ ] Compare the next independent run before adopting periodic recovery. Evidence: [periodic spirit recovery](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#periodic-spirit-recovery-12-december-2026).
- [ ] Test whether a model with periodic mana updates predicts the observed payment balances across runs before changing rotation decisions. Evidence: [mana after paid casts](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#mana-after-paid-casts-12-december-2026).
- [ ] Check whether the excess at payment persists into the first later reading using spells with validated costs. Evidence: [mana readings at paid casts](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#mana-readings-at-paid-casts-12-december-2026).
- [ ] Compare the final step into paid casts with intermediate samples across the four runs before changing spirit recovery. Evidence: [recovery around five seconds](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#recovery-around-five-seconds-12-december-2026).
- [ ] Check the selected run in `last-refresh.md` after a level change.
- [ ] Check `last-refresh.md` after the next real save failure.
- [ ] 0.5.40: Check later live forecasts before changing aggro decisions. Evidence: [party threat forecasts](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#party-threat-forecasts-12-december-2026).
- [ ] 0.5.39: Check actual casts in the next saved diagnostics. Evidence: [Consecration hint comparisons](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#consecration-hint-comparisons-12-december-2026).
- [ ] Compare the simulation's mixed ranks with future live casts.
- [ ] 0.5.37: Check the first eligible partial-mana forecast against native balances when available. Evidence: [opening mana forecasts](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#opening-mana-forecasts-12-december-2026).
- [ ] 0.5.36: Check `reads.opening_mana` and the resulting spend estimate on future dungeon pulls. Evidence: [starting mana for objectives](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#starting-mana-for-objectives-12-december-2026).
- [ ] 0.5.35: Compare live mana spending on a later run. Evidence: [objective plan duration](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#objective-plan-duration-12-december-2026).
- [ ] 0.5.34: Check the live diagnostic on the next rank change. Evidence: [Consecration rank changes](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#consecration-rank-changes-12-december-2026).
- [ ] Check damage coverage on a higher-damage session before revising the talent optimizer's uptime estimate. Evidence: [Iron Creed timing](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#iron-creed-timing-12-december-2026).
- [ ] Check the percentage estimate at a different armor baseline when recorded. Evidence: [Inspiration armor](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#inspiration-armor-12-december-2026).
- [ ] 0.5.33: Check the panel hint in combat and compare armor on another matched pair with Inspiration. Evidence: [macro hints and temporary buffs](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#macro-hints-and-temporary-buffs-12-december-2026).
- [ ] 0.5.31: Confirm live pre-pull recommendations when a blessing is missing or near expiration. Evidence: [blessing comparisons](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#blessing-comparisons-12-december-2026).
- [ ] 0.5.30: Confirm the live highlight after reload. Evidence: [macro spell IDs](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#macro-spell-ids-12-december-2026).
- [ ] Check the 0.15 s scenario on the next independent run before changing live recommendations. Evidence: [spirit recovery sensitivity](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#spirit-recovery-sensitivity-12-december-2026).
- [ ] Check the remaining Holy Shield shortfall against another run before changing regeneration timing. Evidence: [spell affordability and expired buffs](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#spell-affordability-and-expired-buffs-12-december-2026).
- [ ] 0.5.28: After reload, `/fpl rotation check 1` shows active and configured key actions. Evidence: [action binding checks](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#action-binding-checks-12-december-2026).
- [ ] 0.5.26: Check the next save for `reads.ground_reserve` alongside `reads.ground_macro`. Evidence: [Holy Shield reserve rule](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#holy-shield-reserve-checks-12-december-2026).
- [ ] 0.5.25: After the next save with 0.5.25 loaded, check `inputs/auto/accuracy.md` for the last count and macro indicators. Evidence: [recap diagnostics](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#pull-recap-and-macro-diagnostics-12-december-2026).
- [ ] 0.5.24: After reload, check whether the client exposes the macro text and shows SHIFT and CTRL on the player's action bar. Evidence: [Consecration macro checks](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#consecration-macro-button-12-december-2026).
- [ ] After a player reload and a new pull, check the saved addon version, `usable_mana`, `stance_forms`, enemy count, opener and aura changes.
- [ ] Check the next mixed-haste run with an intact snapshot for changes in the selected execute window. Evidence: [Hammer timings](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#hammer-of-wrath-by-pull-haste-12-december-2026).
- [ ] Check the next isolated Gelihast pull for the history indicator after reload. Evidence: [Geilhast encounter times](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#geilhast-encounter-times-12-december-2026).
- [ ] 0.5.20: After the player reloads, check for `duration.planSpend` from `Rotation.lua` and objective errors in `inputs/auto/accuracy.md`. Evidence: [opening mana estimates](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#opening-mana-estimates-12-december-2026).
- [ ] 0.5.19: Check the next client save for rank-specific spell IDs and combat mana visibility after reload. Evidence: [Consecration ranks](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#consecration-ranks-12-december-2026).
- [ ] Check the next dungeon save for readings on the new build.
- [ ] 0.5.16: Check the empty aura reminder and stance highlight on the client after reload.
- [ ] The client still needs to confirm this during Hammer of Wrath and confirm that the aura highlight persists until switching. Check the next save for current cast, channel and aura visibility before changing fallback behavior.
- [ ] 0.5.14: After the client reloads, check the opening profiles, revised forecasts and offline mana comparisons in `inputs/auto/accuracy.md`. Evidence: [advisor duration matches](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-12.md#advisor-duration-matches-12-december-2026).
- [ ] After a party run on this build, inspect the saved rotation reads and the live advisor section of the accuracy report for target health, party threat and power coverage. Compare the timing of the first regeneration samples after five seconds with `pipeline/mana_audit.py` before changing the spirit model in `model/cast_replay.py`.
- [ ] 0.5.91: After the PC refresh rebuilds RotationData, with Retribution Aura running and the objective on Auto, the aura reminder should suggest Devotion Aura for trash pulls of every size. On Speed or Threat it should keep Retribution Aura. If another paladin in the group runs Devotion Aura, the reminder should not suggest it.
- [ ] 0.5.90: Cast Holy Shield (or Swift Judgement), /reload at once, then pull: the panel should not offer it until its cooldown ends.
- [ ] 0.5.86: With the rotation panel shown, get a poison, disease or magic effect on you (Maraudon's Putridus Tricksters, Corruptors or Poison Sprites): its icon should show left of the panel next to the Cleanse icon, and your Cleanse button should turn blue, in combat as well. After the pull, `/fpl rotation workarounds` is not needed: the reload saves `workarounds.dispel` (container "built" or the error, and mode). If the cue shows only out of combat, the client lacks AuraContainer. A party member's effect should show with their number (1 to 4) and no blue button.
- [ ] 0.5.85: Target a dungeon boss before pulling (for example Razorlash or Noxxion in Maraudon): the panel should read Single boss and open with Seal of the Crusader.
- [ ] 0.5.81: Target an Undead or Demon in a single-enemy pull with Exorcism learned and ready: the Next line should show Exorcism after Holy Shield and before Holy Strike. Against a Beast or Humanoid it should never show. After /reload, the pull's saved `reads.creature_type` says whether the type was plain or secret in combat.
- [ ] 0.5.84: Let health fall under half in a pull with Templar's Bulwark ready: its action bar button should turn red, and clear when health rises above half or after the cast. Under 20% the Lay on Hands button should turn red. If neither ever shows, run `/fpl rotation workarounds` out of combat and after a pull and look at `health_marker`.
- [ ] 0.5.82: In a single-enemy trash pull (not a boss) with Hammer of Justice ready, the Next line should show Hammer of Justice first with "stun your target", and after the cast it should not return for 60 s. In a pack it should not show.
- [ ] 0.5.80: On Auto, let health fall below half in a pull: the panel's objective should read Survival, "health under 50%". Solo against a much lower enemy it should stay on Threat.
- [ ] 0.5.79: Right-click Righteous Fury off, target a single outdoor enemy: the Next line should read Righteous Fury, "Before the pull, then" the next ability. Pull without casting it: the Next line should read Righteous Fury, "Missing since the pull began", until you cast it.
- [ ] 0.5.83: Swap a worn item for a bag item the score table scored, then hover another candidate for that slot before the PC rebuilds: the header should name the item worn now, with "Scored before you changed your <slot> item." under it. Hover an item for a slot whose new item the table never scored: an amber "Compared with <old item>, worn when the scores were built." line.
- [ ] 0.5.87: Hover a bag or loot item after the PC rebuilds the scores: each pull size shows an indented "Survival" line. Hover a leather or cloth piece (not a cloak): an orange or red "meant for" line under the header; `/fpl armor off` removes it.
- [ ] 0.5.88: Hover Fist of Stone (or any weapon with "Chance on hit to restore N mana") after the PC rebuilds the scores: Shift shows "Assumed proc rate: restore 32 mana…" instead of "Not counted".
- [ ] 0.5.92: In a dungeon with Undead or Demon trash (Sunken Temple's Atal'ai undead, Dire Maul's satyrs), target one on a single pull: Exorcism should appear early in the Next line in combat even though the creature type reads secret. After a /reload the pull record in FPLRotationDB reads `creature_type_id = "used"`.
