# In-game checks for the visual polish

Every item below passed in the mock client only. Each one needs a look in the
Forever client. Install `local/integration` with `.\scripts\deploy.ps1`, type
`/reload`, then go through the list. Mark an item done with the date and what you
saw, or note what was wrong.

## Rotation panel

- [ ] **Panel layout.** Type `/fpl rotation show` out of combat. Check:
  - The dark panel is 260 px wide and has a thin edge.
  - "ROTATION" sits at the top left, with a pull size badge at the top right.
  - Below them: a 40 px icon with its name and a grey line, then a numbered list
    with small icons, then notes with coloured dots.
  - No text overlaps the icon or runs past the right edge.
- [ ] **Long names.** Look at a row with a long ability name and a condition,
  such as "Blessing of Sanctuary". The condition sits at the right edge, and the
  name ends with "..." before it instead of running into it.
- [ ] **Next row without colour.** In a pull, the row for the ability to use next
  has a white name and a gold number, as well as the faint green bar. The other
  rows' names are grey.
- [ ] **Guessed badge.** After `/reload`, before any pull, the badge reads like
  "2-4 mobs?" in dim grey. Type `/fpl rotation 2-4`, and it reads "2-4 mobs" in
  near-white.
- [ ] **Glow colour.** In a pull, the big icon's border glow matches the action
  bar glow: gold with the proc flipbook, or green if the bars show the plain
  outline. `/fpl rotation check` reports which style the bars use.
- [ ] **Fade.** Out of combat with no target, the panel drops to 60% opacity.
  Target an enemy and it returns to full within a second. It stays at full in
  combat. `/fpl rotation fade` turns the fade off; type it again to turn it back on.
- [ ] **Drag, scale, reset.** Drag the panel somewhere, then type
  `/fpl rotation scale 1.5` and `/fpl rotation scale 0.8`. The top-left corner
  stays where you put it. `/reload` keeps the position. `/fpl rotation reset`
  moves it back to the right of and below the screen's centre.
- [ ] **Lock.** `/fpl rotation lock` stops dragging. Type it again to unlock.
- [ ] **No data.** With `RotationData.lua` removed from the installed folder, the
  panel says "No rotation data installed" (optional; put the file back after).

## Item tooltips

- [ ] **Bag item.** Hover an armour piece in your bags. Check:
  - A blank line, then "FPL upgrade score" in gold, with "vs <worn item>" on the
    right in grey.
  - One row per pull size, one decimal each, with + or - signs.
  - A grey "Hold Shift for details" line. An item scored from its stats alone
    has an amber "Estimate from stats only" line without Shift.
- [ ] **Shift.** Hold Shift, then hover the item. The tooltip adds the zone and
  level line, "Values in Stamina equivalents", the "Replaces ..." lines when the
  slots differ, and the caveats. Pressing Shift over an open tooltip no longer
  redraws it (that could taint Blizzard's tooltip); move off and back.
- [ ] **Equipped item.** Open the character pane (C) and hover a worn item.
  - Check the header: "FPL item value" in gold, "equipped" in grey.
  - Check the rows: one per pull size with a white value (whole numbers from 10,
    one decimal below).
  - When something in your bags beats the worn item, a "Best upgrade" line
    follows with "+N.N Name" per pull size.
  - With Shift held: the zone line, "Values in Stamina equivalents", the item's
    caveats, and "No scored upgrade in your saved bags" when nothing beats it.
  - Hover a ring and a trinket in both slots; each uses its own slot. Shift adds
    "A ring or trinket counts for the slot it scores best in".
  - Wear a ring with an identical copy in your bags: the worn one still shows
    "FPL item value", not the copy's upgrade score.
  - A score table built before worn values shows "FPL upgrade score / equipped"
    with only the upgrades ("no upgrade" where none).
- [ ] **Shirt and tabard.** Neither gets any FPL lines.
- [ ] **Comparison tooltips.** Hover a bag item that shows the comparison
  tooltips beside it (Shift, or the always-compare setting). The comparison
  tooltips show no FPL lines, and the hovered item shows its block once.
- [ ] **Chat link.** Link a scored item in chat and click it. The chat link
  window shows the score block once. Link a worn item; it shows the equipped
  layout.
- [ ] **Changed gear.** Swap a worn item, then hover a bag item and a worn item.
  Both show the amber "Scores out of date ..." line under their
  header.

## Settings page and launcher

- [ ] **Settings page.** Type `/fpl options`, or go to Esc > Options > AddOns >
  ForeverProtLogger. Check:
  - "ForeverProtLogger <version>" appears at the top.
  - The three sections are Rotation panel, Logging and Other. Hovering a
    header shows its description, if the client draws header tooltips.
  - All controls are present: checkboxes, the scale slider (0.5-2), the pull size
    and combat logging dropdowns, and the Reset position button.
- [ ] **Two-way sync.** With the page open, type `/fpl rotation lock` in chat. The
  "Lock position" checkbox follows. If it doesn't, note it: the client
  lacks `Settings.NotifyUpdate`. Change the scale on the page, and the panel
  resizes.
- [ ] **Pull size list.** The pull size dropdown lists only Auto and the pull
  sizes the installed rotation data has.
- [ ] **Taint.** Open the settings page and change both dropdowns. Close it, use
  `/fpl rotation lock` and `/fpl rotation unlock` in chat, then enter combat and
  open a Blizzard settings dropdown or your spellbook. Note any "blocked action"
  or "interface action failed" message, and run `/console taintLog 1` before a
  second try if one shows.
- [ ] **In combat.** `/fpl options` in combat says the page opens after combat.
- [ ] **Minimap button.** With EllesmereUI's minimap, the FPL button sits in its
  addon button group. Without it, the button rides the minimap edge and drags
  around it.
  - Left-click opens the settings page; right-click shows or hides the panel.
  - The tooltip has a status line, for example "Pull size auto, logging on, scores
    from a snapshot 3 h ago".
- [ ] **Addon compartment.** If the client has the addon compartment (the button
  by the minimap with the list of addons), ForeverProtLogger is listed with the
  Holy icon, and clicking it does the same as the minimap button.
- [ ] **.toc icon.** The addon list (Esc > AddOns) shows the Seal of Fury icon
  next to ForeverProtLogger.

- [ ] **Short amber lines.** Hover an item that isn't scored. One amber line shows, with
  "Hold Shift for details" under it; Shift shows the steps. The wording list is in
  [TEXT_CHANGES.md](TEXT_CHANGES.md).

- [ ] **Key bindings.** Esc > Options > Keybindings > AddOns has an FPL section with "Show or
  hide the rotation panel" and "Open settings". Bind both and try them.

- [ ] **Boss header.** `/fpl rotation boss`: the panel header shows the boss
  name in place of ROTATION.

- [ ] **Width.** With EllesmereUI's font, no ability name is cut with "...". The
  panel is as wide as its longest row. Hover the bottom-right corner: a resize
  grip shows; drag it wider, `/reload`, and the width stays. Lock the panel: the
  grip doesn't show. Reset position sets the width back to Auto.
- [ ] **Compact and rows.** `/fpl rotation compact` hides the conditions and
  notes; `/fpl rotation rows 4` shows the top 4 abilities.

- [ ] **Aura line.** Once the aura table is installed (PR 31): with a different aura
  up, the panel's notes start with "Aura: <name> (now <running>)" and a gold dot;
  with no aura up, "(none up)"; after switching to it, the line goes away.
- [ ] **EllesmereUI style.** Turn on "Match EllesmereUI style": the header and the next
  row's number take EllesmereUI's accent (bronze by default on Forever) and the
  text takes its font. Change the accent in EllesmereUI: the panel follows at its
  next change. Turn it off: gold and the game fonts come back.
- [ ] **First run.** On a character with no PC tables installed, the settings page
  shows "Nothing from your PC yet: ..." under the version. With `/fpl debug on`,
  the next login prints the settings line once.

## Cost

- [ ] **No new lag.** Do a few pulls with the panel shown. Nothing stutters
  compared with before. `/fpl rotation reads` still reports the reads.
