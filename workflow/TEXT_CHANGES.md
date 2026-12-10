# Player-facing text changes (visual polish)

Wording changes from the text pass. Each line is old -> new. To veto one, say which
and it goes back.

Terms used everywhere now: "mobs" (not "attackers") for pull sizes the player picks,
"pull size", "scores", "rebuild", "rotation panel" (not "display"), "settings page"
(not "options page"). Chat lines keep the addon's existing style: lowercase after
the "FPL" prefix.

The PC tables still name the profiles "1 attacker", "2-4 attackers" and "5+
attackers". The tooltip shows them as "Single target", "2-4 mobs" and "5+ mobs".
Rotation.lua matches profiles by those labels, so the data is unchanged.

## Item tooltips (ItemScores.lua)

Amber messages are now one short line. The steps show only with Shift held, and
a grey "Hold Shift for details" line shows otherwise.

- "Not in the score table yet: it was saved after the table was built. Type /reload, rebuild FPL gear scores on your PC, then /reload again."
  -> "Not scored yet: the scores are older than this item." With Shift: "Type /reload, rebuild the scores on your PC, then /reload again."
- "Not in the score table. Put it in your bags, type /fpl snapshot and /reload, then rebuild FPL gear scores on your PC, then /reload."
  -> "Not scored yet." With Shift: "Put it in your bags, type /fpl snapshot and /reload, then rebuild the scores on your PC and /reload."
- "Your level, gear or talents changed since the scores were built: rebuild FPL gear scores on your PC, then /reload."
  -> "Scores out of date: your level, gear or talents changed." With Shift: "Rebuild the scores on your PC, then /reload."
- "Waiting for an out-of-combat character check." -> "Scores show after combat."
- "Item stat needs a full comparison." / "Equipped stat needs a full comparison." / "The equipped item has effects that need a full comparison."
  -> "Not scored: needs a full comparison on your PC." With Shift: "Rebuild the scores on your PC, then /reload."
- "Approximate stat comparison" -> "Estimate from stats only"
- "Shift: details" -> "Hold Shift for details"
- "no upgrade found" (equipped item, older score tables) -> "no upgrade"

## Rotation panel (RotationFrame.lua, Rotation.lua)

- "Hidden in combat" / "Use the list below" -> "Casts hidden in combat" / "Follow the list below"
- Plain text fallback: "Next: hidden in combat, use the list" -> "Next: casts hidden in combat, follow the list"
- "Low on mana: a lower Consecration rank." -> "Low mana: use a lower Consecration rank."
- "Not ranked yet (rerun on the PC): ..." -> "New, not ranked yet: ..."
- Conditions (the panel now sizes to its text, so these are kept under 20 characters):
  - Seal of the Crusader: "if its Judgement is off the target" -> "Judgement missing"
  - Seal of Fury: "if no seal is active" -> "if no seal is up"
  - Judgement: "with Fury, or to judge a seal" -> "seal not yet judged" (it's cast with a seal up
    unless that seal's Judgement is already on the target; Fury's never is)
  - Swift Judgement: "a second Judgement" -> "second Judgement"
  - Holy Shield: "if Holy Shield is down" -> "if it's down"
  - Hammer of Wrath: "target below 20% health" -> "target under 20%"

New panel note: "Aura: Devotion (now Retribution)" / "Aura: Devotion (none up)". A trailing " Aura" is dropped from both names.

New in the badge: in auto mode, the attackers counted in the pull, as in "2-4 mobs (3)".

New panel lines, out of combat in a dungeon: a "Prep" label, then up to three of "Elixir of Holy Power (2 in bags)", "Baked Salmon (none in bags)", "Armor kit: legs (none in bags)" or "Armor kit: hands (check)", then "+N more". New setting: "Prep reminders in dungeons", tooltip "Out of combat in a dungeon, lists missing elixirs, food and armor kits, with how many are in your bags."

Width slider tooltip: "The panel's least width. Auto fits the text; longer text still widens it." -> "The panel's smallest width. Auto fits the text, and longer text still widens the panel."

## /fpl rotation chat lines (Rotation.lua)

- "rotation display shown/hidden. /fpl rotation help for more" -> "rotation panel shown/hidden. /fpl rotation help for more"
- "rotation display locked/unlocked" -> "rotation panel locked/unlocked"
- "rotation display scale N" -> "rotation panel scale N"
- "rotation display moved back to its starting place" -> "rotation panel moved back to where it started"
- "rotation display fades out of combat: on/off" -> "rotation panel fade: on/off"
- "action bar highlight on/off" -> "action bar glow on/off"
- "no pull recorded since the rotation display was installed" -> "no pull recorded yet"
- Help:
  - "show or hide the display" -> "show or hide the panel"
  - "lock or unlock the display's position" -> "lock or unlock the panel"
  - "the display's size" -> "panel size"
  - "move the display back to its starting place" -> "move the panel back to where it started"
  - "fade the display out of combat with no enemy targeted" -> "fade out of combat with no enemy targeted"
  - "turn the action bar highlight on or off" -> "action bar glow on or off"
  - "what the action bar highlight can see (saved for the PC)" -> "what the action bar glow can see (saved for the PC)"
  - "what the game let the display read in the last pull" -> "what the game let the panel read in the last pull"

## /fpl help and messages (ForeverProtLogger.lua)

- "/fpl rotation [help]  show or hide the suggested ability order" -> "show or hide the rotation panel"
- "/fpl options  the settings page (also Esc > Options > AddOns)" -> "settings (also Esc > Options > AddOns)"
- "the rotation display (Rotation.lua) is not installed" -> "the rotation panel (Rotation.lua) is not installed"
- "the options page (Options.lua) is not installed" -> "the settings page (Options.lua) is not installed"

## Settings page (Options.lua)

- Section "Rotation display" ("The panel with the next ability. Drag it to move it.") -> "Rotation panel" ("Shows the next ability. Drag it to move it.")
- Section "Logging": "What the addon records for the gear scores and the rotation model on your PC." -> "What gets recorded for the scores on your PC."
- Top line: the "Gear scores in item tooltips and a rotation display for Protection paladins." description is gone; the version stays.
- "Show the rotation display" / "The panel with the next ability and the priority list." -> "Show the rotation panel" / "The next ability and the priority list."
- Fade: "60% opacity out of combat while no enemy is targeted." -> "60% opacity out of combat with no enemy targeted."
- "Lock its position" / "A locked display can't be dragged." -> "Lock position" / "Stops the panel from being dragged."
- Scale: "The display's size." -> "Panel size."
- Reset position: "Moves the display back to its starting place." -> "Moves the panel back to where it started."
- Pull size: "Which order the display follows. Auto counts the enemies on your threat table." -> "Which priority list to follow. Auto counts the mobs attacking you."
- Pull size choices: "Auto (count the enemies)", "1 attacker", "2-4 attackers", "5+ attackers" -> "Auto (count mobs)", "1 mob", "2-4 mobs", "5+ mobs"
- "Glow on the action bars" / "The proc glow on the next ability's buttons, and on the self-buffs out of combat." -> "Glow on action bars" / "Lights up the next ability's buttons, and missing buffs out of combat."
- Combat logging: "Where the addon switches the game's combat log on." -> "Where to turn the combat log on."
- "Threat samples in pulls" -> "Record threat"; "Record your threat on the target during each pull." -> "Record your threat on the target in each pull."
- Minimap button: "The button on the minimap, or in EllesmereUI's minimap button group." -> "On the minimap, or in EllesmereUI's button group."
- Debug mode: "Prints the automatic messages and allows /fpl probe and /fpl errors." -> "Prints automatic messages, and allows /fpl probe and /fpl errors."
- Chat: "options page failed:" -> "settings page failed:"; "the options page opens out of combat." -> "the settings page opens after combat."; "this client has no options page for addons: use /fpl help." -> "no settings page on this client: use /fpl help."

## Minimap button (Launcher.lua)

- "Right-click: show or hide the rotation display" -> "Right-click: show or hide the rotation panel"
