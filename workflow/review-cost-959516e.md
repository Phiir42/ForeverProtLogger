# CPU and memory review of the addon at 959516e

Claude Code measured the six addon Lua files at master `959516e` on 10 December 2026, on the branch
`visual-polish-7`, and fixed the findings in `RotationFrame.lua` and the tooltip code of `ItemScores.lua`. The
findings in `Rotation.lua` and `ForeverProtLogger.lua` belong to the pipeline thread and are listed with a
suggested fix, unchanged.

Method: `tests/measure_scenarios.py` loads all six files in .toc order in the Lua mock, with a rotation table, a
score table, the styled panel, 48 action buttons and 300 frames of other addons, and plays five scenarios: 60 s
idle in town, 60 s out of combat in a dungeon, a 60 s pull with 3 nameplates, casts every 1.5 s and `UNIT_AURA`
every second, 20 item tooltips, and 3 bag updates. It counts the Lua lines each addon function runs (a line
hook; exact) and the KB allocated inside each addon `OnUpdate`, `OnEvent` and the tooltip post-call, with the
collector stopped. Client calls run in the mock's Lua and count toward the KB, as a table-returning C API
allocates in game. The mock runs its frame loop 40 times a second; a client at 60 to 144 frames a second runs
the per-frame handlers in R4 that much more often. These are mock results: the relative cost of each part, not
frame time on the Forever client. The SavedVariables sizes in R7 are from the file on disk (2,953,110 bytes,
written 10 December 01:40).

Baseline at `959516e`, per scenario: Lua lines run and KB allocated in addon handlers.

| Scenario | Rotation.lua | RotationFrame.lua | ItemScores.lua | ForeverProtLogger.lua | KB |
|---|---|---|---|---|---|
| Idle in town, 60 s | 59,664 | 1,080 | 0 | 0 | 404 |
| Dungeon, out of combat, 60 s | 60,702 | 2,945 | 3,398 | 1,287 | 457 |
| 60 s pull, 3 mobs | 209,169 | 16,394 | 3,417 | 7,920 | 641 |
| 20 item tooltips | 9,944 | 200 | 8,426 | 0 | 356 |
| 3 bag updates | 4,196 | 60 | 10,167 | 36 | 55 |

A ten-minute session (3 minutes idle, five 60 s pulls 30 s apart, then idle) keeps 40.7 KB more after a full
collection, the pull records in both SavedVariables tables. `Options.lua` and `Launcher.lua` run nothing on
their own: their `OnUpdate` scripts exist only while the panel's grip or the minimap button is dragged, and each
registers `PLAYER_LOGIN` only.

## Rotation.lua and ForeverProtLogger.lua (pipeline thread, not changed)

### R1. Read bookkeeping in a pull: 29% of the pull's lines

`Rotation.lua:93` `note`, `:103` `call` and `:89` `secret` run for every client read the display makes. In the
pull scenario they ran 30,195, 20,239 and 10,201 lines a minute, 60,635 of Rotation.lua's 209,169. `note` runs
`seen:find(status, 1, true)` on every read, though after the first read of a kind the status is almost always
the one already recorded.

Fix: in `note`, return at once when `seen == status`, before the `find`. A pull that reads a kind as both plain
and secret then pays the `find` only on the reads that differ from the first.

### R2. The bar-name scan on every refresh: 28% of idle lines

`Rotation.lua:490` `candidates` builds two closures (`consider`, `named`) on every call, and `named` then
indexes `_G[prefix .. i]` for every name of 16 bar prefixes, 480 names, on every refresh: once a second out of
combat and ten times a second in a pull. Idle in town, `consider` (`:493`) and `named` (`:501`) ran 11,232 and
6,024 of 59,664 lines a minute; in the pull, 12,360 and 6,526. The names of bars that don't exist (most of the
480) are new strings each time.

Fix: build the 480 names once into a table at load. Move `consider` and `named` out of `candidates`. Run the
named-bar look only after a bar event, `ADDON_LOADED` or `PLAYER_ENTERING_WORLD`, or while no button has been
found, as the whole-UI scan already does.

### R3. Aura reads out of combat: 271 of 404 KB a minute idle

`Rotation.lua:720` `myAuras` runs in `R.checkBuffs` at most every 5 seconds and after each `UNIT_AURA`. For every
buff it reads the buff's tooltip (`C_TooltipInfo.GetUnitBuffByAuraInstanceID`), concatenates its lines into one
string, lowercases it and makes a table. Measured: 22.6 KB per check, 271 KB of the 404 KB allocated a minute
idle in town. Tooltip reads are among the costlier client calls.

Fix: keep each buff's lowercased tooltip text by spell ID (the text changes only with the rank, which is another
spell ID), and read the tooltip of a buff only when no other check names it: the text is used for one test, whether a buff
raises all stats (`:814`, a camp's Fish Bowl). Reuse the per-aura tables between checks.

### R4. Two OnUpdate scripts run every frame

`Rotation.lua:1317`, the event frame's `OnUpdate`, runs every frame for the whole session and does work only in
a pull (`R.sample`). Idle it ran 2,400 times and 4,800 lines a minute in the mock. `Rotation.lua:909`, the display
frame's `OnUpdate`, runs every frame while the panel is shown and refreshes once a second out of combat and ten
times a second in a pull; the other calls only add `dt`.

Fix: set the event frame's `OnUpdate` at `PLAYER_REGEN_DISABLED` and clear it at `PLAYER_REGEN_ENABLED` (or use
a `C_Timer.NewTicker(0.5)` for the pull). For the display, a `C_Timer.NewTicker` of 1 s out of combat, replaced
by 0.1 s at `PLAYER_REGEN_DISABLED`, removes the per-frame calls; `R.dirty` can call `R.refresh` through a
`C_Timer.After(0)` instead of the next frame.

### R5. The same lookups several times per refresh

In the pull, `settings()` (`Rotation.lua:223`) ran 2,415 times a minute, four times per refresh, for 12,075
lines; `R.profile` (`:422`) 12,080 lines; `data()` (`:212`) 3,646 calls. Each refresh asks for the same settings,
data table and profile again.

Fix: read `settings()`, `data()` and `R.profile(d)` once at the top of `R.refresh` and pass them to `R.pick`,
`R.glow` and the state fill.

### R6. Allocation per refresh

Out of combat, `R.pick` allocates 1.1 KB and `R.glow` 1.0 KB per refresh (67 and 59 KB a minute); in a pull,
`R.refresh` as a whole allocates 1 KB per refresh (589 KB a minute). `buttonsByName` (`:527`) builds a new
name-to-buttons map with a new list per spell every 5 seconds.

Fix: refill the map and its lists in place, and in `R.pick` reuse the candidate tables from the last refresh.

### R7. SavedVariables: 20 full snapshots are 1.7 MB of 2.95 MB

The file on disk holds 52 snapshots: 20 full ones at 85 KB on average and 32 slimmed ones at 11.8 KB, 2.08 MB in
all. The text archive is 323 KB (`spell` 190 KB, `item` 74 KB, `talent` 41 KB, `aura` 17 KB), 186 pulls 277 KB
(1.5 KB each, at most 3.3 KB), `FPLRotationDB` 22 KB. The client loads all of it into memory at login. The cap
on pulls is 300 (`keep_pulls`), so pulls stay under about 450 KB.

Fix: lower the default `keep_full_snapshots` from 20. The exporter takes the latest complete snapshot unless
`--snapshot` names another, and `restore_slimmed` (`pipeline/fpl_export.py:191`) gives a slimmed snapshot back
its item tooltips and spellbook from the text archive; cooldowns, aura texts and talent texts stay gone. At 5 the
file would be about 1.3 MB smaller. Which older snapshots the model still needs whole is the pipeline thread's
call.

### R8. Debug strings

The 11 `U.dbg` calls in `ForeverProtLogger.lua` build their message before the debug check, but each runs on
a rare event (login, a snapshot, leaving an instance, logging switched). Nothing to change.

## Our files (fixed on visual-polish-7)

| Finding | Commit | Change and measurement |
|---|---|---|
| O1. `ItemScores.lua` `itemKey` split the link into two tables and a string on every call; the gear check calls it for 17 worn links after each inventory event, a tooltip two or three times | `2bdf61d` | Keys kept per link, emptied at 256. ItemScores.lua lines: 3 bag updates 10,167 to 6,121, 20 tooltips 8,426 to 6,396 |
| O2. Every `PLAYER_EQUIPMENT_CHANGED` and `UNIT_INVENTORY_CHANGED` (which fires with bag changes) dropped the whole score-table check, so the next check read every talent node again | `3e83e53` | The talent half is kept until a talent, level, spell, login or zone event. 3 bag updates: 6,121 to 4,051 (`talentsMatch` 1,722 to 574) |
| O3. The panel's change check called `IsShown()` on the glow and compared the prep lists on every refresh, ten times a second in a pull | `4b8135b` | `setGlow` records the state; two nil lists compare equal at once. RotationFrame.lua lines in the pull: 16,394 to 13,417 |

A tooltip hover allocates 1 to 2 KB in steady state; the first hover after the score-table check is dropped pays
that check once. The mock's own tooltip lines are about 44% of the measured 13 KB per hover. Nothing more to
change there.

Still to check in game: frame time with the panel shown, in a pull, before and after R1 to R4; and
`collectgarbage("count")` growth over a dungeon run, which `/fpl debug` could print at the end of each pull.
