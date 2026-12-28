# ForeverProtLogger design

Threat lead observations include `current`, `trend` and `seconds` alongside
`predicted` and `observed`. The warning projects only positive closing rates.
The signed trend projects each rival's gain relative to the player's in both
directions and takes the smallest resulting lead. Both use a three-second
horizon. Only the warning controls the rotation. The accuracy report compares
all three estimates on complete observations between 3 and 3.75 seconds.

The display retains the nearest simulated percentage from a readable mana
sample before combat. A player cast or spellbook rebuild clears it. On combat
entry the current reading takes precedence. The previous sample expires after
1.25 seconds. The selected percentage stays fixed through profile changes.
`reads.opening_mana` reports `live`, `prepull` or `unknown` in the forecast
zone. The previous sample never supplies current mana, ending mana or a
forecast validation pair.

The opening objective saves `planBand`, `bandSource` and `fullSpend` in the
duration record when an encounter plan applies. The comparison uses the
same objective and predicted duration as `planSpend`. A later objective
change leaves both opening estimates intact.

The generator estimates a trash reserve from the single attacker Sustain plan's
mana at full mana, on the event simulator where that size is measured. It reruns each objective candidate
with that reserve for Consecration. Within five seconds of Holy Shield becoming
ready, the larger reserve applies. The addon uses `reserved_sustain` only for
readable mana with a matching reserve. The full-mana comparison uses the same
reserve policy as the opening plan.

The pull recap stores the peak attacker count in `attackers` and the last nonempty count
in `lastCount`. When the last nameplate disappears before combat ends, the recap uses
the last nonempty count to select the final profile. Live targeting still uses current
observations. `reads.ground_macro` lists the highlights requested on a recognized
Consecration macro during combat. The pull recap stores no macro text or key bindings.
`reads.ground_button` records `matched` when the highlight finds a button,
`rank missing` when only other ranks are mapped, and `unmapped` when no
visible button resolves to Consecration. A pull can record several outcomes.
These values describe button matching and cannot confirm a visible glow or a key press.
Each pull keeps up to 12 readable Consecration successes in `groundCasts`. A
primary or paired recommendation is eligible until the next panel change,
a successful Consecration, hiding the panel or 0.5 seconds after its last
refresh. The `same` field compares spell IDs and stays absent without a recent
hint. Only rank labels, elapsed seconds, the modifier hint, match status and
comparison result are retained per cast.

For a visible Consecration macro, the button scan accepts a single English `/cast`
with explicit `[mod:shift]` or `[mod:ctrl]` rank choices and a plain Consecration
fallback or an explicit learned rank. It checks each rank against the exported spell IDs.
An explicit normal press keeps its assigned rank when the player learns another one.
The button check lists the assignments and flags a normal press below the highest rank. A recognized button
can glow before the modifier is pressed, including when Consecration is paired
with a Judgement. The overlay shows the required key. Other macro bodies use
the current spell ID when readable. The addon does not change key bindings.

The addon version is in `addon/ForeverProtLogger/ForeverProtLogger.toc`.

## Rotation forecasts

Each objective can carry a Consecration rank from the simulator. The addon checks the selected rank against the larger of the next-pull reserve and the cost of Holy Shield when due within five seconds. A shared priority can also require the Holy Shield reserve throughout the pull. If the client hides mana, a shortage at a higher rank rules out any lower rank whose cost plus the reserve meets or exceeds that higher cost. This assumes the exported costs still apply. A cheaper rank may still leave too little mana. All ranks share the same cooldown and ground timer.

When the client returns a readable player cast or channel name, the rotation panel shows it and suspends primary and paired rotation highlights. The aura reminder stays active. If the client hides the name, the panel continues using its usual rotation checks.

The advisor uses exported costs for matching spell IDs. It reserves Holy Shield's mana when the ability is due within five seconds and tries lower learned Consecration ranks in descending order. A rank suggestion limits the action bar glow to that spell ID. A readable single target with fewer than three seconds left suppresses Consecration. The seal table uses remaining time and current mana. Low mana alone does not select Wisdom. A switch requires an affordable seal and Judgement, including a return to Fury when the plan calls for one. The opener compares keeping an active Fury against paying for Crusader from the current balance.

The lifetime estimate uses up to six seconds of falling health and requires at least two seconds of history on the same target. Healing resets the estimate. Two seconds without damage suppresses it. Party mode compares player threat with every party member on that target. It projects each rival's positive closing rate three seconds forward, using samples at least half a second apart. Demand below 80% of player threat suppresses single-target Consecration. At 95% or above, or after losing the target's attention, the advisor prioritizes Fury and Judgement. Hidden, missing or reset readings disable the projection. Raids and pets are outside the comparison.

`FPLRotationDB.accuracy` holds up to 200 records with player GUID, pull start, source snapshot and available predicted and observed values. Earlier saves may omit this table. An automatic profile matching the instance predicts duration and ending mana at combat start. A boss also needs a target name match. The first target lifetime forecast requires a confirmed death on that same target to score. The projected threat lead is checked three to 3.75 seconds later with the same target and party. Missing outcomes are omitted.

This is the spec the addon is written to and the test harness is written against.
The README's SavedVariables section is generated from it once the addon is built.

The item tooltip module reads a local score table installed with the addon. It verifies the character, level, equipped item variants and talent ranks before displaying scores. A fresh install without a generated table can still record combat. The [gear score workflow](user-guide.md#encounter-gear-scores) describes the model inputs, comparisons and refresh procedure.

Sources of truth, in order:
1. `docs/probe/probe-0.1.3.txt` and `docs/probe/probe-0.1.2.txt`: what the Forever client
   actually returned (2026-12-08). Anything shown there is **confirmed on Forever**.
2. `docs/prompt.md` (the user's original prompt): the requirements for snapshots and gear scoring.
3. This file, for names and layout.

Per-pull combat aggregates come from the native combat log via
`pipeline/parse_combatlog.py`. The addon can't compute them itself: `COMBAT_LOG_EVENT_UNFILTERED` is
protected on this client (registering it raises `ADDON_ACTION_FORBIDDEN`), and current
mana is a secret value. The addon only records **pull windows** (real combat start and
end, which the log does not carry), the buffs on the player at the start,
diagnostics about what can be read in combat, and the built-in damage meter's totals
after the pull (`meter`, see [Pull](#pull)).

## Platform rules the code must follow

- The .toc loads the recorder's nine files first, in this order: `ForeverProtLogger.lua`
  (utilities and the compatibility layer), `Tooltips.lua` (tooltips and the copy popup),
  `Events.lua` (events and the clock), `Snapshots.lua` (snapshots and the bank), `SnapshotStore.lua`
  (the text archive, slimming of old snapshots and shared sections), `Pulls.lua` (pull windows and threat
  samples), `Autolog.lua`, `Probe.lua` and `Commands.lua` (the `/fpl` command). Then `ItemEstimate.lua` (item
  keys, worn slot reads and estimated scores for items outside the score table), `ItemCompare.lua` (scored items
  against the gear worn now), `ItemEnchants.lua` (enchant lines in item
  tooltips) and `ItemScores.lua` (item tooltips);
  `Rotation.lua` and its parts `RotationAdvice.lua`, `RotationProfile.lua`, `RotationSolo.lua`,
  `RotationButtons.lua`, `RotationBuffs.lua`, `RotationPanel.lua`, `RotationEvents.lua` and `RotationCues.lua` (the rotation logic; `Rotation.lua`
  describes the split); `Workarounds.lua` (checks of client calls that could stand in for hidden combat
  values); `UIKit.lua`, `UIGlyphs.lua` and `UIGlow.lua` (the shared windows, symbols and button highlights);
  `Emergency.lua` (emergency cues); `ItemCues.lua` (when to drink an emergency potion or use a worn item);
  `CleanseOverlay.lua` (colour on the Cleanse button for removable effects on the group); `Nameplates.lua` (the mark on an
  enemy that attacks a party member); `StunCue.lua` (Hammer of Justice while an enemy in reach casts); `RotationFrame.lua` (the combat panel);
  `TrinketPlan.lua` (the trinket to put on while another one cools, and the highlight on your macro that exchanges them); the pages `PrepView.lua`,
  `ConsumablesView.lua`, `RotationView.lua`, `GearView.lua`, `SettingsView.lua` and `RunReview.lua`; `Options.lua` (the
  complete settings page) and `Launcher.lua` (the minimap button, key bindings and addon compartment). The `.toc` has the
  exact order. `Bindings.xml` names the key bindings. A later file
  may use what an earlier one defines: `RotationFrame.lua` takes `ns.rotation.R.secret` and
  `ns.rotation.R.savedSettings` from `Rotation.lua` when it loads.
- Lua 5.1: at most 200 locals per function and **60 upvalues per function**, so
  the recorder is grouped in module tables (`U`, `API`, `Tip`, `UI`, `Ev`,
  `Probe`, `Snap`, `Pulls`, `Autolog`, `Cmd`). Lua locals don't cross files, so
  `ForeverProtLogger.lua` puts those tables, `VERSION`, `SCHEMA_VERSION` and its helpers in the
  addon's private table (`ns.core`, from `local ADDON_NAME, ns = ...`), and each later recorder
  file starts by copying what it uses into locals. `DB` is set at login: each file keeps its own
  `DB` local, registered with `ns.core.onDB`, and the login handler calls `ns.core.setDB`.
  Rotation and panel state use `ns.rotation.R` and `ns.rotationView`. The gear command is `ns.showGear`.
  Options and the launcher use `FPLOptions` and `FPLLauncher`. `ItemScores.lua`
  uses file locals and the helpers `ItemEstimate.lua` puts in `ns.itemEstimate`.
- `ns.itemEstimate.wornSlot(slot)` is the one reader of worn gear for comparisons. It answers "item", "empty" or
  "unread". A comparison treats only "empty" as an empty slot. For "unread" it keeps the saved comparison, says so,
  and makes no upgrade or sale conclusion.
- No `os`, `io`, `require`, `debug`, `CopyToClipboard`. Use `time()`, `date()`, `GetTime()`.
- Secret values: test every value read from the game with `issecretvalue` before any
  arithmetic, comparison, concatenation, `tonumber`, `string.format` or storing.
  **A secret value is never written to SavedVariables**; it is replaced by the string
  `"<secret>"`.
- Never register `COMBAT_LOG_EVENT_UNFILTERED` except in the debug-only `/fpl probe cleu`.
- Every event handler and every subsystem runs under its own `pcall`; an error is logged
  to `DB.errors`, counted in one status line (minimap tooltip and `/fpl status`), and never
  stops another subsystem.
- Strip markup before comparing or storing display strings (`|cnIQ3:`, `|cAARRGGBB`, `|r`,
  `|H…|h`, `|T…|t`, `|A…|a`, `|n`).
- Aura iteration runs over all 40 indexes; nil holes do not end it.
- Outside debug mode the addon prints only the lines listed under "Chat" in
  [Commands](#commands). Debug mode (`/fpl debug on`) also enables the
  diagnostic commands (`/fpl probe…`, `/fpl errors`).

## Commands

| Command | Action |
|---|---|
| `/fpl` or `/fpl status` | Version and build, snapshots stored, pulls stored, last snapshot time and reason, autolog state and whether the client is logging now, records not yet on disk. |
| `/fpl help` | List commands. |
| `/fpl snapshot` | Take a snapshot now. Skipped (with a message naming the matching snapshot) if its hash equals the latest one. |
| `/fpl snapshot force` | Store it even if unchanged. |
| `/fpl pulls [n]` | One line for each of the last `n` pulls (default 5). |
| `/fpl keep <n>` | Keep the last `n` pulls (default 300); trims immediately. |
| `/fpl export` | Popup with the latest snapshot as JSON. |
| `/fpl export brief` | Same without tooltips and the spellbook. |
| `/fpl export pulls` | Popup with the stored pulls as JSON. Threat samples are left out (their counts stay); they are only in the SavedVariables file. |
| `/fpl reset [snapshots\|pulls\|all]` | Confirm dialog, then delete. `snapshots` takes the text archive with it, `pulls` the buff descriptions. Default `all` = snapshots, text archive, pulls, buff descriptions, bank scan, probe output and errors. Settings are kept, and snapshot and pull IDs keep counting. |
| `/fpl autolog on\|instance\|off` | Select all zones, dungeons and raids only, or manual control. The default is all zones. Omit the argument to show the state. |
| `/fpl threat on\|off` | Toggle threat samples. With no argument, show current or last sampled pull and Righteous Fury at its start. Out of combat, also check current Righteous Fury and logging. |
| `/fpl prep`, `/fpl consumables`, `/fpl reference`, `/fpl gear`, `/fpl review`, `/fpl options` | Open a page. See [Windows and pages](#windows-and-pages). |
| `/fpl gear <goal> [encounter]`, `/fpl gear list` | Print the sets, or the bag and bank verdicts, in chat. |
| `/fpl upcoming`, `/fpl targetmark`, `/fpl tooltips`, `/fpl review auto` | Each with `on` or `off`: a switch of `Options.lua`. |
| `/fpl rotation` | Show or hide the rotation panel. `show` or `on`, `hide` or `off` set it. See [Rotation display](#rotation-display-rotationlua). |
| `/fpl rotation auto\|boss\|1\|2-4\|5+` | Pick the pull size, or `auto` to follow the pull. A one-word profile label also works. |
| `/fpl rotation lock` | Lock or unlock the panel's position. |
| `/fpl rotation scale <0.5-2>` | Panel scale. Once the panel has been dragged, its top-left corner stays put. |
| `/fpl rotation width <n\|auto>` | The panel's width in UI units (220 to 420), or `auto` for 300. |
| `/fpl rotation height <n\|auto>` | The compact panel's height in UI units (160 to 320), or `auto` for 184. |
| `/fpl rotation rows <3-8>` | How many abilities the list shows. |
| `/fpl rotation compact` | The next actions only (on by default), without the ability list, conditions and notes. The aura, talent and prep lines stay. |
| `/fpl rotation prep` | Toggle the reminders ticked in the consumables checklist: carried items out of combat, in any zone or group size. |
| `/fpl rotation talents` | Turn the line with the next planned talent on or off. |
| `/fpl rotation fade` | Fade to 60% out of combat with no enemy targeted (on by default). |
| `/fpl rotation eui` | Use EllesmereUI's background, border, font and accent colour on the panel. |
| `/fpl rotation reset` | Move the panel back to where it started and set the width and height to Auto. |
| `/fpl rotation buttons` | Turn the action bar glow on or off. |
| `/fpl rotation check` | List what the action bar glow can see; saved in `FPLRotationDB.button_check`. |
| `/fpl rotation test` | Try the damage meter and assisted combat APIs and save the result in `FPLRotationDB.api_tests`. It also runs 3 s after each pull starts, if the player is in combat then. |
| `/fpl rotation workarounds [on\|off]` | Run the workaround checks of `Workarounds.lua` now, print each answer and save them in `FPLRotationDB.workarounds`. `off` stops the checks that run in each pull, `on` resumes them. |
| `/fpl rotation marker` | Show or hide two test squares: the left one is drawn while mana is below 30%, the right one while the target is below 20% health. The client draws them from a percent curve; the addon reads neither value. |
| `/fpl rotation sealsound` | Ask the client to play a sound when the seal last cast leaves the player (`C_UnitAuras.AddAuraSound`), and print the client's answer. The request lasts until `/reload`. |
| `/fpl rotation reads` | What the game let the panel read in the last pull. |
| `/fpl rotation help` | List these, most with their current value. |
| `/fpl options` or `/fpl config` | Open the settings page (Esc > Options > AddOns > ForeverProtLogger), out of combat only. |
| `/fpl minimap [on\|off]` | Show or hide the minimap button. With no argument, toggle it. |
| `/fpl debug on\|off` | Debug mode. |
| `/fpl probe` (debug) | API probe, saved to `DB.probe`, shown in the popup. |
| `/fpl probe show` (debug) | Reopen the last probe. |
| `/fpl probe cleu` / `cleu stop` (debug) | Combat-log event capture test (expected to be forbidden). |
| `/fpl errors` (debug) | Recent errors recorded by the addon. |

Export text is valid JSON. It contains no `|` character at all: links are omitted, display
strings are stripped of markup, and any remaining `|` is written as the JSON escape `\u007c`.

Events used only by the probe (the counted `PROBE_EVENTS`, and the power, nameplate and cast samples) are
registered only in debug mode, from `/fpl debug on` until the next `/reload`.

Chat: the addon is quiet outside debug mode (`/fpl debug on`). Automatic messages print only there: the
version line at login, "snapshot #N saved ... /reload or log out to write it to disk", the bank scan, the
reminder when leaving an instance after recording pulls there, and combat logging turning on or off.
Outside debug mode chat shows answers to commands (including a snapshot you ask for with `/fpl snapshot`)
and nothing else, with one exception: when the addon failed to start and the minimap button was not built
or is hidden, one line says so.

Warnings go to the status display instead (Chris, 19 December 2026): the minimap button turns red, and its
tooltip and `/fpl status` list one line each for Lua errors this session (count and last place), a failure
to switch combat logging, logging without advanced combat logging, a newer SavedVariables file that isn't
being saved, a failed start, generated tables set aside, and the PC service's health. Debug mode also prints
each warning and each error.

## Automatic snapshots

| Trigger | Delay | Reason string |
|---|---|---|
| First `PLAYER_ENTERING_WORLD` after login | 8 s | `login` |
| `PLAYER_LEVEL_UP` | 3 s | `level` |
| `PLAYER_EQUIPMENT_CHANGED` | 2 s (debounced) | `equipment` |
| `CHARACTER_POINTS_CHANGED`, `TRAIT_CONFIG_UPDATED`, `PLAYER_TALENT_UPDATE`, `ACTIVE_TALENT_GROUP_CHANGED` | 2 s | `talents` |
| `LEARNED_SPELL_IN_SKILL_LINE`; `SPELLS_CHANGED` when the list of spellbook spell IDs changed | 3 s | `spells` |
| `/fpl snapshot` | none | `manual` (`force` with the force flag) |

All automatic triggers share one debounce timer; reasons that arrive before it fires
are joined with `+` (e.g. `level+talents`).

In combat (`InCombatLockdown()` or `UnitAffectingCombat("player")`, or a pull under way, so
from `PLAYER_REGEN_DISABLED` to `PLAYER_REGEN_ENABLED` whatever the two calls say; a secret
answer counts as in combat) nothing is captured;
the reasons are queued and the snapshot runs 2 s after `PLAYER_REGEN_ENABLED`. A retry
that falls in combat keeps its state (`attempt`, `replace`), so it still replaces the
incomplete snapshot it belongs to.

**Dedupe:** a snapshot whose `hash` equals the latest stored snapshot's hash is not stored
(unless forced). The hash covers `header.level`, `stats`, `auras`, `talents`, `spellbook`,
`equipped` and `bags.gear`, and leaves out:
- every key whose name starts with `v_` (volatile: aura time left, spell cooldown state,
  durability, aura instance IDs);
- tooltip lines marked `v = true`: durability, sell price, cooldown remaining, time left,
  the vendor-refund timer ("for a full refund"), and lines that say nothing about the
  character: "Transmogrified to:" (or the client's `TRANSMOGRIFIED_HEADER`) with the
  appearance's name on the next line, and "Equipment Sets:";
- a temporary weapon enchant's time left: in item tooltips, a line matching the client's
  `ITEM_ENCHANT_TIME_LEFT_*` formats (assumed) or the English "<name> (<n> sec|min|hour(s)|
  hr(s)|day(s))" keeps the name in `l` and moves the time left to `v_left`;
- `bags.consumables` (counts change with every drink);
- the header except `level`, and the record's own meta fields.

**Incomplete snapshots:** if an item's info is not cached (`C_Item.GetItemInfo` returns
nil) or the talent config is not ready, the snapshot is stored with `complete = false` and
the reasons in `missing`, the item data is requested, and the capture is retried after 3 s
(at most 3 times). A retry replaces the incomplete snapshot in place (same `id`, reason gets
`+retry`); if the completed result equals the snapshot before it, the incomplete one is
removed instead. A later capture (not a retry) with the same hash as an incomplete latest
snapshot, and complete, replaces it in place too ("completed"). Also noted in `missing`,
without a retry: talent picks staged but not applied (`C_Traits.ConfigHasStagedChanges`),
ranked talent nodes without a name, and a spellbook that couldn't be read whole (a skill
line unreadable or its offset or size secret, or slots unreadable).

**Size:** the latest `settings.keep_full_snapshots` (default 3, at least 1) snapshots are
kept whole, and every snapshot newer than the one the installed gear scores were built from (the PC has not
archived it yet), up to 20 whole; and `settings.keep_snapshots` (default 30) in all; beyond that the oldest are
dropped. The newest complete snapshot stays whole beyond both limits while every newer one is incomplete, because the
PC builds from it.
Older ones are slimmed (`slim = true`): `spellbook`, all `tooltip` lists, `bags`, raw item
`link`s and unranked talent nodes are removed; `header`, `stats`, `auras` (without
tooltips), `talents` (ranked nodes, without descriptions) and `equipped` (item strings,
names, stats) stay, so gear and level history remain. The addon resolves shared spellbooks before
removing them and keeps the numeric spell IDs as one comma-separated string in `spell_ids`.

**Shared sections:** when a snapshot is stored, each of its predecessor's `spellbook`, `talents`, `equipped` and
`bags` that is equal to the newer one's is replaced in the predecessor by `{ same_as = <newer id> }`
(`Snap.sameContent`). The comparison leaves out `v_cooldown`, `v_durability` and tooltip lines marked `v = true`, so
a predecessor that differs only there reads the newer snapshot's values; no PC script reads them. Every other key,
`v_left` included, must be equal. The data stays in the newer snapshot; a chain of references ends at the snapshot that
holds it, and the newest snapshot always holds all four. Only snapshots both whole or both slim share. When a
whole snapshot is slimmed, its shared `equipped` and `talents` become copies first, and it then shares with a slim
predecessor. A retry that replaces or removes the newest snapshot gives the predecessor its data back first.
Files whose `shared_sections` is below 2 (unset, or 1 from the exact comparison) are shared again once, 2 seconds
after the login snapshot. `fpl_export.load_sv` resolves the references, so every PC script sees whole snapshots. On
Phiir's file of 2026-12-10 exact sharing took it from 4.2 MB to 3.0 MB. On the file of 2026-12-15 (200 snapshots)
leaving out the volatile parts took the four sections from 4.2 MB to 2.7 MB, and the file written by the test
harness from 7.0 MB to 5.7 MB.

**Text archive (`DB.texts`):** after a snapshot is stored (or replaced), every distinct
text in it is kept once, so slimming loses no text: item tooltips (key `item_string#h`),
spellbook tooltips (`spell_id#h`), talent descriptions (`entry_id:rank#h`) and aura texts
(`spell_id#h`), where `h` is the first 8 hex digits of the text's hash. Entries hold the
stable lines only (no `v` lines, no `v_left`) and `first`, `last` (snapshot IDs),
`first_time`, `last_time`. At most `settings.keep_texts` (default 3000) per kind; past
that, the entries with the oldest `last` go first. When the installed gear scores carry
`texts_archived = true`, entries last seen at or before their `snapshot_id` are dropped: the
PC refresh keeps every text it read in `text-archive.json.xz` beside its save copy, and
`fpl_sv.load_sv` adds them back.

## Pull windows

A pull starts on `PLAYER_REGEN_DISABLED` and ends on `PLAYER_REGEN_ENABLED`. Times are
epoch seconds with milliseconds: at login the addon watches for the moment `time()` ticks
and pairs it with `GetTime()`, so `start = anchor_epoch + (GetTime() - anchor_uptime)`.
Until the anchor is set, `clock = "coarse"` and `time()` is used. The tick lies between
two frames, so the anchor is their midpoint and `clock_err = frame / 2`. A tick seen in a
frame of 50 ms or less is used at once; otherwise the best tick of the next 10 s is used
if its frame was 250 ms or less, and if not, watching goes on. At most 250 ms of any
frame counts toward the 10 s, so one long stall can't end the wait.

Buffs at the start: read live; if any value is secret, or an aura record can't be read (a
secret record), use the lists from the last out-of-combat read of the player's auras (kept
current on `UNIT_AURA` out of combat).
`buffs_mine` are the ones with `sourceUnit == "player"`. The out-of-combat read also
fills `DB.buff_info` for every spell ID not seen before (name, rank, description, tooltip
lines, first seen), so pulls store IDs only.

`in_instance`: if `IsInInstance()` is secret, the last state read out of combat.
`advanced`: when logging, the `advancedCombatLogging` CVar.

Diagnostics stored per pull (`diag`): at 2 s into the pull, whether `UnitHealth`,
`UnitPower`, an aura's `spellId` and `UnitDetailedThreatSituation` are secret, plus the
sanitized threat return values. These decide whether in-combat sampling (threat, mana) is
possible in a later version. The aura read says what happened when there is no record to
test: `"nil"` (nothing came back), `"secret record"`, or `"error: <message>"`. Threat says
`"no values"` when the call returns nothing. `C_RestrictedActions.IsAddOnRestrictionActive`
and `GetAddOnRestrictionState` need a type (Forever raises without one), so they are called
once per value of the one `Enum` table whose name contains `Restrict` (of several, the one
whose name ends in `Type`); with no single such table `restricted` is left out (the probe
lists the candidates). `logging` holds
`LoggingCombat()`'s answer at the start and at 2 s, cleaned (`true`, `false`, `"nil"`,
`"<secret>"`, `"<error: …>"`).

On Forever (2026-12-09, 18 pulls in Zul'Farrak) health and mana were hidden, the aura read
gave no record or an error (0.2.0 didn't say which), and threat came back plain: e.g.
`true, 3, 100, 255, 1099`, the threat value ranging from 0 to 2601 two seconds in.

The last `settings.keep_pulls` (default 300) pulls are kept.

## Threat samples

The combat log carries no threat, and the model's threat side assumes threat follows
damage (Holy damage ×2.7 or ×3.42 under Righteous Fury, physical ×1.8). The one reading
per pull that `diag` holds doesn't settle it: in Zul'Farrak, pulls 2 and 11 had nearly the
same hits on the target 2 s in (a white swing, a Seal of Fury hit, a Retribution Aura hit)
and read threat 2 and 100. So during a pull the addon samples
`UnitDetailedThreatSituation("player", "target")`, and the companion script lines the
samples up with the log.

**When it reads** (only while a pull is under way, and only with `settings.threat` on):
- at the pull's start;
- on `UNIT_THREAT_LIST_UPDATE` (it fired 97 times in the 0.2.0 session); the event's
  argument isn't read. At most one read per 0.1 s: a trigger inside that interval
  schedules one read at its end;
- on `PLAYER_TARGET_CHANGED`, after starting a new target serial (below);
- every 1 s, from a `C_Timer.After` chain that ends with the pull (its token).

**What it keeps.** A read gives the five returns (`isTanking, status, scaled %, raw %,
threat value`) or none (no target, or the call returned nothing). It is stored as a
sample only when it differs from the last stored one: a value changed, the target serial
changed, or it went from values to none or back. `reads` counts every call. Every return is
tested with `issecretvalue` before it is compared or formatted. A hidden value ends the
sampling for that pull (`stop = "secret"`), and so does an error from the call
(`stop = "error: <message>"`); nothing of that read is stored. At
`settings.threat_max_samples` (default 600) stored samples, or 200 target markers, sampling
ends with `stop = "cap"`; `/fpl threat off` in a pull ends it with `stop = "off"`.

**Targets.** The target at the start is serial 0; each `PLAYER_TARGET_CHANGED` in the
pull starts the next serial and records the time, `UnitGUID("target")` (`"<secret>"` if
hidden, `-` with no target) and the target's level (`-` if none or hidden). Without these
markers a drop to 0 couldn't be told from a target swap. Forever's `UnitGUID` for a mob
differs from the log's GUID for it except in the unit type, map and NPC ID fields (9 Dec:
none of 29 markers was in the log), so the script matches a marker to the mob of its NPC ID
that you touched in the pull; without a GUID it takes the mob you were swinging at in the log.

**Stored on the pull** (as strings, to keep the file small):

```
threat = {
  v        1, the format of this record
  reads    calls made in the pull
  stored   samples stored
  value_samples  stored samples with a finite, nonnegative numeric threat value
  aggro_losses   observed tanking-to-not-tanking transitions on the same target
  zero_threat_losses  subset with zero threat on either side, absent in older records
  stop     "cap" | "secret" | "error: ..." | "off"; absent if sampling ran to the pull's end
  samples  "t tanking status scaled raw value target;..."  or  "t - target;..." for no values
  targets  "serial t guid level;..."
}
```

`t` is seconds since the pull's start (`GetTime()` minus the start's), 3 decimals, so a
sample's epoch time is the pull's `start + t`. Numbers keep at most 2 decimals, trailing
zeros dropped; `tanking` is 1 or 0. Threat samples are kept on the last
`settings.keep_threat_pulls` (default 100) pulls; older pulls lose `threat` when pulls are
trimmed, and keep everything else.

### Pack threat

With threat recording enabled, a separate scan runs at combat start and once a second.
It checks the target, focus, mouseover, four party targets and 40 nameplate tokens.
It skips known dead units and needs a readable GUID and at least one group member
with a numerical status, threat value or positive tanking flag. Hidden identities and
enemies without a token cannot be tracked. Short changes between scans can be missed.
A hidden target reading can stop the target series while this scan continues.

The optional `threat.pack` record has its own version (`v = 1`). Its space-separated
`ids` list assigns one-based indices to GUIDs. `player` identifies your index when
readable. Each semicolon-separated row of `samples` starts with elapsed seconds and
enemy index, then four space-separated fields per readable group identity in player
and party slot order. These are actor index, tanking (1 or 0), status and threat value
in client units. A question mark means unavailable. Zero is a reading. Each changed
row replaces the whole enemy state. A row with only time and enemy ends coverage.
A later appearance starts a new interval even if the values match.

For silent checks, `scans` counts passes, `stored` counts rows and `last` gives the
last scan time in seconds. `hidden` counts calls with hidden fields, `errors` failed
threat calls and `unknown_ids` hidden or failed GUID reads. Treat a scan truncated
by `stop` as incomplete. Recording stops on disable (`off`), at 256 distinct identities
(`identities`) or when another row would exceed the smaller of 600 and
`threat_max_samples` (`cap`). These limits and cadence are cost judgements.
Pack data stays out of the popup export and expires with the target series.
Only the original target series feeds existing analysis.

## Windows and pages

`UIKit.lua` (`ns.ui`) has the colours, text styles and parts that every window uses: header, picture band, sections, tabs,
lists, switches and links. Each page registers itself with `UI.register(name, open)`, and commands and links call
`UI.open(name)`. A page is built on its first opening, listens for events only while it is open, and reads nothing in
combat that the client hides. Its frame is `FPLWindow<name>`, and its place is saved in `settings.windows`. Windows never
cast, equip or click anything. An error in a page is recorded and leaves the others usable.

`UIGlow.lua` draws one highlight per action button with a layer per colour: gold for what to press now, blue for something
to consider, red for an emergency. All three are the client's animated proc border: gold as it is, blue from the client's
own blue copy, and red as a tint of the gold. Nothing is drawn over the middle of the icon and the button itself is never
changed. Red wins over gold and gold over blue. A red layer that depends on hidden health takes
its colour from the client, together with a cover that clears the gold beneath it. `UIGlyphs.lua` draws the symbols from lines, because
`tools/deploy.ps1` installs only the files that the `.toc` lists. The picture band uses the game's own loading screens, and
a bronze band with a symbol where the zone has none.

The preparation page suggests a blessing for a party member who has none of yours from a fixed order for the class and role
(`R.memberBlessing`, facts `blessing.healer` and `blessing.others`), and leaves out one that another paladin has cast.

What the pages can't show, because the PC writes no such data: solo gear, resistance gear to pack for a dungeon, and written dungeon notes.

## Rotation display (`Rotation.lua`)

The rotation display is nine files that the `.toc` loads in this order. "`Rotation.lua`" below means all of them.

| File | Contents |
|---|---|
| `Rotation.lua` | The built-in orders, the spellbook read (`R.rebuild`), settings, and the record of your own casts (`R.onCast`). |
| `RotationAdvice.lua` | Which ability comes next: cooldowns, mana, target lifetime, threat pressure, seal and Consecration choices, `R.pick`. |
| `RotationProfile.lua` | Pull size: attackers counted from nameplates and threat, boss matching, `R.profile`. |
| `RotationSolo.lua` | The order for playing alone or beside one priest outdoors, and the share of your mana above which its costly spells show. |
| `RotationButtons.lua` | Action bar buttons: which button holds which spell or macro, the glow, `R.checkButtons`. |
| `RotationBuffs.lua` | Out of combat: auras and blessings, the prep list, the talent line. |
| `RotationPanel.lua` | The frame, `R.refresh`, the opener and the aura reminder. |
| `RotationEvents.lua` | API tests, pull start and end, `R.command`, the event frame. |
| `RotationCues.lua` | The record of which recommendations were on screen in each pull (`R.cue`). |

Functions other addon files call are fields of `ns.rotation.R` (`R`). Names only these nine files share
go through `ns.rotation`: a file adds what later files use at its end, and each later file copies what it needs
into locals when it loads, so a call costs the same as a call to a local in one file. The panel's frame is created
after load, so the other files read it as `L.frame`. A function that a later file needs is added to the export
line at the end of its file and to the import line at the top of the file that uses it.

`Rotation.lua` shows the ability priority for each pull size. The orders come from `pipeline/rotation_report.py`:
`FPLRotationData` in `RotationData.lua` (written by `--addon-data`, installed by `deploy.ps1` after the addon's files)
when it is this character's, else the built-in table in `Rotation.lua` (Zul'Farrak, level 48, snapshot #22). The
talent line and the consumables of the prep list come from a third table, `FPLAdvice` in `AdviceData.lua`.

- **Spells from the game.** At login, level-up, a new spell or a talent change (out of combat, a second after the
  event; a change in combat waits for its end) the module reads the spellbook (`C_SpellBook`, confirmed) for the
  highest known rank of each ability, its cooldown and global cooldown (`GetSpellBaseCooldown`) and its duration
  (" for N sec" or " over N sec" in `C_Spell.GetSpellDescription`). An ability the player doesn't know is left out
  of every order; one learned later joins it. A cooldown the export shortened for talents (Judgement, 8 s rather
  than 10 s) is kept. Without a readable spellbook the table's own spell IDs and timers are used.
- **New abilities.** A known spell that the table's `known` list (the export's spellbook) lacks and whose description
  mentions damage to an enemy or target is named on the frame: "Not ranked yet (rerun on the PC)". Placing it in the
  order needs the PC model.

- **Playing alone or beside a priest.** When `IsInGroup` plainly returns false and the goal is Auto, `R.profile` hands out the
  solo order for 1 and for 2-4 enemies (`R.soloPlay.follow`). The header reads SOLO. The same holds outside instances with
  exactly one other player whose class is Priest (`S.company`), the only partner the study
  (`research/docs/duo-play.md`) covers. The header reads DUO there. If the client hides one of these
  answers in combat, the last plain one stands until a loading screen or a change of the group. Threat warnings force Seal of Fury and Judgement as in any group, but a wide
  threat lead doesn't leave out Consecration there. The installed profile is used as before in any other group,
  when the group can't be read, for 5 or more enemies, for a boss and with a chosen goal. It is also used for the rest of
  a pull once you target an elite fewer than 6 levels below you, or one whose level is hidden. The choice is made again at
  every refresh, so it follows you into and out of a group during a fight, within a quarter of a second.
  In a dungeon with exactly one other player, a Priest (`S.duoDungeon`), the group's display stays, with Consecration added last to
  the installed order for 2-4 enemies and to its plans (`S.buildDuo`, `R.d.duo`). A wide threat lead doesn't leave it out there either.
  The order was simulated (`research/docs/solo-play.md`) and no recorded fight was played with it. Consecration and Hammer
  of Wrath come last in it and are worth their mana only while a share of your maximum stays after the cast. The client
  hides your mana, so the panel names nothing by itself: it says Wait, and the client draws the spell over it, and the gold
  on its button, above that share plus the spell's cost (`UnitPowerPercent` with a step curve). Without curves neither
  shows. The seal comparisons and the hidden-mana switch to Seal of Wisdom were fitted on group pulls and are off here.
  The saved pull has `solo = true`.
- **The list.** A movable, non-secure frame lists the chosen profile's order, one line per ability with the
  condition the model uses, plus "Keep enough mana for Holy Shield" when the profile reserved that mana and a line
  for lower Consecration ranks. The list needs no reads in combat.
- **The panel (`RotationFrame.lua`).** `Rotation.lua` keeps the frame (position, drag, `/fpl rotation lock`,
  `/fpl rotation scale`, the refresh timer) and its plain text lines. When `RotationFrame.lua` is loaded, it hides
  those lines and draws the state that `Rotation.lua` hands it at each refresh:
  - a header with the enemy count or the boss's name. Out of combat a click on it opens the preparation page;
  - the cast that takes the global cooldown as a large icon with the goal above its name, and a Judgement to use with it
    on the right;
  - "Likely next", the two casts that follow if the highlighted ones succeed;
  - up to one red and two blue cues. Other files hand them over with `V.offer(key, cue)`. A cue that depends on hidden
    health or mana is an "armed" row: the client gives it its colour, transparent above the share, and Lua never learns
    whether it shows (`V.recolor`). Armed rows lie over the first blue cue, else over a place that a red cue leaves free
    for them, else over the notes. Nothing moves when one appears;
  - with Compact off, one row per ability with its condition, and the notes.

  Before a pull, it shows the first self-buff to cast by its icon and the rest on the line below. It uses
  textures and the game's `GameFont*` objects, or EllesmereUI's font with the style below.

  Its size depends only on the settings and the installed table (`V.resize`), never on the fight, a cue or a text, so it
  can't grow over another frame. The width is 300 or the one set with the grip or `/fpl rotation width`. The compact height
  is the header, the action and one area below it (`placeLower`), 72 units high unless the grip or `/fpl rotation height`
  set another height (48 to 208). At 72, "Likely next" takes 32 and one cue 40. Two cues take the whole area. Three, or two
  beside a note about an enemy on a party member, get 24 each and show no reason line. A lower area drops "Likely next" and
  the less urgent cues first, and the lowest one still holds the most urgent cue and one line about an enemy on a party
  member. A higher one has room for more notes. Notes fill what is left in a fixed order, and one that doesn't fit whole is
  left out. Out of combat the last line then says "More in Preparation". The talent note comes first there, because that
  page doesn't show it. The carried consumables are one note, without zero and unknown bag counts. When the client hides
  your casts, the ability list uses the same area. With Compact off, the ability list and three more lines of notes add a
  fixed height, set by the rows setting and the longest list in the table, and a vertical drag of the grip changes the rows
  instead of the height. `RotationCues.lua` records a note as shown only when it had room.

  It skips a redraw when none of these changed: the pull size, the count, the next ability, the buffs, the order,
  the notes, the glow style or a setting. It reads each icon once until `SPELLS_CHANGED`, and an icon the client
  hasn't loaded yet up to 10 more times. An error in it brings the plain
  text back for the session. All of this is checked in the mock only, and the look needs an in-game check.
- **Settings page and minimap button (`Options.lua`, `Launcher.lua`).** `/fpl options` and the minimap button open the
  settings window (`SettingsView.lua`), which uses the same controls. The complete page is a vertical layout category of the
  game's Settings API with proxy settings (as the Forever addons Aegis Instance Journal and ProfessionShoppingList use
  it): show, lock, fade, scale, EllesmereUI style, compact, prep reminders, talent hint, rows, width, pull size,
  objective and action bar glow for the panel, combat logging and threat samples, the minimap button and debug mode. Each control reads the saved setting and changes it through the matching command
  (`ns.rotation.R.command`, or `/fpl` itself for autolog, threat and debug, which print their usual answer), so nothing
  is decided twice. Without that API it falls back to `InterfaceOptions_AddCategory` with the on/off settings.
  "All settings" in that window opens it, out of combat only. The launcher is a LibDataBroker-1.1 data object when
  another addon has loaded that library, drawn by LibDBIcon-1.0 when that is loaded (`LibDBIcon10_ForeverProtLogger`),
  else the addon's own `ForeverProtLoggerMinimapButton` on the Minimap; no library is embedded. EllesmereUIMinimap
  puts either into its addon button group: it gathers named Buttons on the Minimap at least 20 px wide whose names
  don't end in a digit, or that start with `LibDBIcon10_`. The .toc also names addon compartment functions. The
  button's state is `FPLRotationDB.launcher` (`hide`, `minimapPos`). Mock results only, with a stand-in Settings
  API and minimap.
- **EllesmereUI style** (`/fpl rotation eui`, off by default). EllesmereUI 10.0.9, as installed, exposes its accent
  colour as `ELLESMERE_GREEN`, its panel colours as `DARK_BG` and `BORDER_COLOR`, and its font through
  `GetFontPath()` and `GetFontOutlineFlag()`. The panel reads them on each redraw. The accent colours the
  suggested action, headings, row numbers, highlight, badge background, inner border and dividers. Ability
  names keep their brightness difference and warning dots keep their own colours. Each label keeps its size.
  When Damage Meters uses the Forever look, `RotationBorder.lua` reads its Slim, Slim Textured or Heavy Bronze
  selection through `DMFvKindShared()`. Otherwise it checks Chat's `ChatFvKind()`. EllesmereUI keeps this choice
  until reload. Its border helpers draw the rim and inner shadow on a child of the rotation panel. The panel
  uses the meter's inset black fill and, when the header atlas is available, its header band and bronze divider.
  Without the helpers the panel keeps the accent border. Switching the style off restores the panel colours
  and GameFont objects.
  Read from the installed addon's code; mock-tested only.
- **Profile.** `/fpl rotation auto|boss|1|2-4|5+` defaults to auto. The current number of nameplates on the
  player's threat table selects the profile. Count the target separately if it differs from all counted plates.
  Hidden plate threat falls back to simple threat, the enemy targeting the player, or an estimated count of
  hostile units in combat while solo. Hidden identity can leave a lower bound. The badge marks partial counts.
  The pull report keeps the peak. With no count, a hostile target in combat implies single trash unless a boss
  is detected. Without a target or count the panel previews the 2-4 order and says "Count unknown".
  Encounter events, a boss unit, worldboss classification or a known boss identify a boss pull. The boss order stays
  while up to four attackers are counted; five or more select the 5+ order (`BOSS_ORDER_MOST`). Until the boss is dead
  the 2-4 order isn't used, because it leaves out Consecration. While the boss is the only enemy counted on you, Consecration
  is left out of its order too (`bossAlone`); with a partial count it stays. A named order requires matching encounter or NPC
  identity or a normalized name. Otherwise the panel uses Single boss. The generator fills gaps with modeled
  fights at full mana using 1 mob for 12 seconds, a boss for 45 seconds, 3 mobs for 20 seconds or 5 for 25
  seconds. Older tables use the built-in priorities for missing sizes.
- **Objectives.** For each pull size (1, 2-4 and 5+ attackers and Single boss) the PC plays candidate orders on the
  event simulator against every recorded pull of the size, weighted toward your level, with the group healer
  (`live_encounters.event_plans`). The candidates are the size's Threat order, its variants and the rate model's
  plans. Speed has the shortest kill time, Sustain the least mana among orders that kill within 1/0.9 of Speed's
  time, and Survival the lowest survival cost in the healer's mana. Speed and Sustain only choose among orders tied
  for the best survival, and a tie on any objective keeps the Threat order. Pull sizes without calibrated enemies
  keep the rate model: it compares permutations of Fury, Holy Strike, Holy Shield and
  Consecration from full mana, Speed maximizes modeled damage with threat multipliers removed, Sustain minimizes
  net mana cost at 90% or more of that damage, and Survival maximizes prevention. Threat retains the recorded
  priority where present. The live seal planner, emergency Holy Shield, execute and party threat overrides can
  change the simulated order.
  The reserve is one single-attacker Sustain pull's mana (event simulator where measured). Speed, Sustain and Survival use their own modeled
  net mana rates over the expected remaining time. Threat uses the historical rate when available.
  Enemy history requires the same character,
  zone and NPC with at least three isolated kills within 15% of current mana capacity. Group size is unknown.
  Forecasts with readable ending mana appear under `planMana` in the accuracy report. During the first
  second the addon saves the opening objective and estimated total spend in `duration` even if mana is hidden.
  The offline report compares this estimate and the profile baseline on the same native mana readings.
- **Next ability.** The highlight repeats the event priority's eligibility checks. It times seals, Holy Shield and
  Consecration from the player's own `UNIT_SPELLCAST_SUCCEEDED` events with the durations from the export.
  Crusader and Wisdom Judgements track the last judged seal per readable target GUID. A timer without
  an ID only applies until the next target change. For one known boss NPC, the opener comparison prefers
  the median lifetime from qualifying isolated kills over the duration of pulls that can include adds.
  Cooldowns come from `C_Spell.GetSpellCooldown` when its fields are plain; a duration of 1.5 s or less is the global
  cooldown and doesn't count. When the fields are hidden, the cooldowns come from the export timed from the last cast
  seen. `C_Spell.IsSpellUsable` skips an ability it reports unusable; Hammer of Wrath needs it to say usable. A
  hidden spell ID in a cast turns the highlight off for the rest of the pull ("hidden in combat, use the list").
  Another character's table is ignored for the built-in one. Mana is hidden, so the mana reserve
  isn't enforced, and Holy Shield's charges aren't tracked: Holy Shield is down when its duration ends. The
  ranking itself comes from the PC: after a gear or talent change the order stays the table's until the comparison
  is rerun. An error saves its text with the pull and stops the highlight until the next pull.
- **Action bar.** The next ability's buttons get the retail proc highlight: a looping flipbook of the client's
  `UI-HUD-ActionBar-Proc-Loop-Flipbook` atlas (6 x 5 frames, 1 s a loop, 1.4 times the button), in a child frame the
  module creates 40 levels above the button (above EllesmereUI's borders). Without that atlas or flipbook animations
  it draws a green outline. Out of combat the highlight is for the missing self-buffs, and with a living enemy
  targeted also for the next ability. The button itself is never changed. Buttons are found by name (default bars, Bartender4,
  ElvUI, EllesmereUI's `EABButton1`-`180`) and then across the whole UI (`EnumerateFrames`); only shown buttons are
  outlined, since a bar addon hides Blizzard's. A button's slot is its "action" attribute (EllesmereUI rewrites it
  when a bar pages), LibActionButton's `_state_action`, or, out of combat only, its `action` field (protected in
  combat because EllesmereUI reports taint from reading it there). A macro with the spell subtype supplies
  a spell ID directly. The addon resolves its macro index from the action text to read rank choices.
  For an unresolved macro it checks `GetMacroSpell`. Item macros are skipped.
  `/fpl rotation buttons` toggles the glow. Hiding the frame
  clears it; `/fpl rotation check` lists what it found and saves it in `FPLRotationDB.button_check`. Observed
  2026-12-10: the outline showed on Chris's EllesmereUI bars once hidden buttons were skipped.
- Automatic boss matching ignores names and IDs from a different known instance. The addon
  remembers the last readable instance name if combat hides it. Entering the world resets that
  name, the selected opener, the aura recommendation and the pre-pull mana sample. A zone
  mismatch leaves inventory counts available without another dungeon's prep weights.
- After a matching encounter ends, a positive attacker count sampled at least half a second
  later switches automatic advice to the remaining enemies. The recap retains the preceding
  boss in `bossProfile` and reports the final profile separately. With no remaining attackers
  the previous boss recap is preserved. A new encounter starts its own classification.
- During an active named boss fight with adds, automatic count selection can use the boss's
  multi-attacker aura scores while keeping the shown order. The count must be certain and
  match a measured interval before the boss kill. The PC uses the swing rate for that count
  and the full group's damage mix. Each interval uses the pull's opening mana fraction as
  an estimate. A missing score, a manual profile, a different count or
  an encounter end restores ordinary profile selection for auras.
- **Openers and paired casts.** For a known boss, the generator simulates Fury and Crusader at five percentage
  point intervals of starting mana. It charges the seal one global cooldown before contact. Crusader must
  increase threat without increasing damage taken. The addon uses Fury between disagreeing estimates and
  checks whether it can afford a seal and a ready Judgement. With Fury already active, the comparison
  uses the cost of keeping Fury, which is zero. Hidden mana keeps an active Fury or Crusader and
  uses the full-mana choice when neither seal is active.
  A seal prepared for this target stays selected through the first Judgement unless the target changes,
  the seal expires or an urgent threat override applies. The opening priority ends after three seconds.
  With Fury active, a ready off-GCD Judgement can share the highlight with a ready Holy Strike, Holy Shield
  or Consecration. When mana is hidden, both spells must be usable. If both cost mana, full-rank
  Consecration must report usable with no mana shortage and its price must cover both casts plus
  any Consecration reserve. All three fixed mana costs must match their live power cost entries.
  When Judgement comes first, a higher-priority global spell that cannot be paired holds its place.
  An unavailable spell or a known mana shortage still allows a lower-priority choice.
  During threat recovery with readable mana, an unpriced spell can yield to a verified pair.
  A seal change cannot share that highlight. Each button still requires player input.
  Each retained pull can store up to 12 `pairCasts` entries with the profile, suggested names,
  first observed spell and elapsed pull time. A hint expires after 500 ms. The next readable
  rotation spell must match the other name within one second to record a delay in milliseconds.
  After 500 ms a newer matching hint takes precedence. The two timing ranges are counted separately.
  No event counts toward two completed pairs. Rows without a delay retain the first cast.
  In combat the seal comparison covers 10 to 100 percent mana and 5 to 70 seconds remaining.
  All surrounding estimates must agree on the switch. Alternatives must retain at least one percent
  of maximum mana more than Fury in the simulation.
- **Aura switches.** Blizzard and EllesmereUI stance buttons have form indices. The addon matches a form to
  the learned aura through its spell ID or name, with a unique learned aura icon as fallback. Ordinary spell
  buttons still require the learned rank. A readable form change can confirm a switch when buffs are hidden.
  Before combat, a readable aura list can cover up to 2.5 seconds of missing readings.
  In combat the addon checks the aura recommendation on profile changes, player aura updates
  and every two seconds. Hidden fields use the stance bar when readable, then the last readable list
  updated by successful aura casts. Without a positive encounter score and with no personal aura active,
  the panel suggests learned Retribution Aura first, then Devotion Aura. It skips party duplicates.
  A target change can capture the player’s auras before combat hides them. The addon checks encounter
  scores against the current zone, character and level. Manual Speed, Threat and Survival settings
  compare per-second effects for matching spell IDs. Auto and Sustain use the balanced score.
- **Self-buffs out of combat.** Outside a pull the panel highlights the opening seal and missing self-buffs.
  It recommends Righteous Fury when it is missing or has under 5 minutes left (the
  pre-pull rule in the mechanics reference), and one blessing when the player's own is missing or has under 5
  minutes left. Speed, Threat and Sustain use damage per second, threat per second and ending mana respectively
  when the encounter table has values for every learned blessing at its current rank. For a missing blessing,
  the addon uses the paid comparison when all learned choices have it and skips costs above readable current
  mana. An expiring blessing uses the comparison starting already buffed. Without matching effects, and for Auto
  and Survival, the blessing is the known one of Kings, Might and Wisdom worth most with the stat weights of the
  pull size's gear score profile (`FPLGearScores`, Stamina = 1): Kings is its percent (from its description) of the
  five stats now (`UnitStat`), Might its attack power, Wisdom its mana per 5 seconds, each times the stat's weight.
  If the character, level or encounter differs, or a recorded zone differs from the current zone, the addon
  uses Kings, Might and Wisdom in that order. The same order applies when survival weights are missing.
  A blessing type someone else already put on the player is skipped,
  and so is Kings under another buff whose tooltip says "all stats" (a camp's Fish Bowl; whether they stack on
  Forever isn't checked). Auras are read with `C_UnitAuras.GetAuraDataByIndex` and
  `C_TooltipInfo.GetUnitBuffByAuraInstanceID`; when a read fails the panel skips the self-buff check.
- **Prep list.** Out of combat, the panel shows only carried items for missing effects. The advice
  table ranks eligible items by group. A main-hand temporary enchant suppresses oil suggestions.
  Any Well Fed aura covers food. The built-in foods and oils also work with older advice tables.
  For unlisted Food & Drink items, the bag scan checks the English use text for Well Fed and caches
  the result by item ID. The level requirement still applies. The armor kit comparison uses gear scores.
- **Missing consumables.** The settings button checks bags and auras independently of the panel toggle.
  It lists one choice per absent group, preferring the PC buying plan. Alternatives and kits appear
  separately. An incomplete bag scan prevents a missing-item recommendation.

- **Talent line.** `FPLAdvice.talents` is `talent_path.py`'s order from the build the PC saw: `points` (the points
  that build had spent) and one `{level, name, rank, max}` per later point. Out of combat, `ns.rotation.R.talentHint`
  compares it with the newest snapshot's talent ranks; a snapshot is taken a few seconds after a level-up and after
  each talent change, so no talent API is called here. While the snapshot has fewer points spent than the order
  expects by the player's level, and every point spent since the PC's build followed the order, the panel's notes
  show "Talent point: " with the next step, such as "Iron Creed 2/3". A build that left the order gets no line
  until the PC searches a new order at its next refresh. The result is kept until the table, the newest snapshot
  or the level changes. Mock-tested only.
- **API tests.** On its own 5 seconds after each login or `/reload` and 3 seconds into each pull (or with
  `/fpl rotation test`), the module calls every `Get`, `Is`, `Has` and
  `Can` function of `C_DamageMeter` and `C_AssistedCombat` with no arguments (never anything that changes state, such
  as a reset) and saves each result's type, or "secret", "nil", "missing" or the error, in
  `FPLRotationDB.api_tests` under `idle_world`, `idle_instance`, `combat_world` or `combat_instance`. Each saved pull
  also records `instance` (the `IsInInstance` type), so its `reads` show what dungeons hide.
- **Cost.** Outside a pull the list refreshes once a second. In a pull it refreshes on an event (a cast, an aura
  change, a new target, a changed attacker count), when the next cooldown, seal, Holy Shield or Consecration timer
  runs out, and otherwise every 0.25 s, never more often than every 0.1 s. A line is written
  only when its text changes. The action bars are read again after `ACTIONBAR_SLOT_CHANGED`,
  `ACTIONBAR_PAGE_CHANGED`, `UPDATE_BONUS_ACTIONBAR`, `UPDATE_MACROS` or `PLAYER_ENTERING_WORLD` (the first is
  assumed on Forever, not probed), and otherwise every 5 seconds; the whole-UI frame scan runs only when no button
  was found (at most once a minute) or after `PLAYER_ENTERING_WORLD`. The self-buff check reads the auras when
  `UNIT_AURA` fires for the player (registered with `RegisterUnitEvent`), otherwise every 5 seconds. Attackers are
  counted twice a second over the nameplates that `NAME_PLATE_UNIT_ADDED`/`_REMOVED` report, with one look at all
  40 when a pull starts. `tests/measure_cost.py` counts the client calls and the module's Lua work per minute in
  the mock.
- **What a pull could read.** Each combat window from `PLAYER_REGEN_DISABLED` to `PLAYER_REGEN_ENABLED` stores a
  record. `/fpl rotation reads` prints the last one.

`FPLRotationDB` is a second SavedVariables table, so `ForeverProtLoggerDB`'s schema doesn't change:

```
settings   shown (boolean), locked (boolean), fade (boolean, absent = on), scale (0.5-2), point ({point,
           relativePoint, x, y}, the top-left corner), width (220-420, absent = 300),
           height (160-320, absent = 184, for the compact panel), rows (3-8, absent = 8),
           compact (boolean), eui (boolean, the EllesmereUI style), buttons (boolean, the action bar glow),
           prep (boolean, absent = on), talents (boolean, absent = on),
           profile ("auto", "boss", "1", "2-4", "5+" or a profile label)
pulls[]    the last 20: start (time()), seconds, attackers (peak count, absent if never read), boss (true or absent),
           casts (own casts matched to the table), picks (times the highlight changed), profile (label),
           data_snapshot (the table's snapshot id), instance (the instance type, absent in the open world), reads,
           error (the pull's first error, up to 200 characters)
cues       what was on screen: { dungeon = the last 160 pulls, world = the last 30 }, each row with start, seconds,
           attackers, boss, snapshot, version, build, seal (the seal up when the pull began, or "none"),
           cues (cue name -> "from to;from to", seconds from the pull's start, from 60 s before it; the names are at the
           top of RotationCues.lua) and victims (dungeon groups: how often the client answered whether an enemy's
           target is a party member: plain, hidden, failed, and party, the answers that named one; read, not shown)
reads      kind -> "plain", "secret", "missing" or "error", joined with "+" when a pull saw more than one:
           cast_unit, cast_id, spell_name, cooldown (the table), cooldown_fields (its start and duration), usable,
           target, plates, plate_threat, target_threat, boss, action_info; encounter is "seen" when
           ENCOUNTER_START fired
launcher   hide (boolean), minimapPos (degrees around the minimap), in LibDBIcon's format
welcomed   true once the one-time settings line has printed (debug mode only)
button_check  { time, lines }: the last /fpl rotation check
api_tests  idle_world, idle_instance, combat_world, combat_instance: the last /fpl rotation test result in
           each situation, { time, combat, instance, results }
workarounds  idle_world, idle_instance, combat_world, combat_instance: the last workaround read of each kind,
           { time, combat, place, results }. results holds, as text, how each call answered: cooldowns (the
           cooldown table and duration object of four spells and of the global cooldown), hammer_usable,
           mana_percent, health_percent, curve, mana_marker, health_marker, seal_auras, seal_cast, units
           (maximum health, level and kind of the target and five nameplates) and assisted_next.
           events_world, events_instance: the last pull's counts { seconds, power_events, died_events,
           died_registered, died_guid, no_mana_errors, hammer (when Hammer of Wrath's usable answer changed),
           read }. target_world, target_instance: the target's maximum health, level and kind read out of
           combat. seal_sound: the last /fpl rotation sealsound answer. auto: false after workarounds off.
```

## Auto-logging

On `PLAYER_ENTERING_WORLD` and `ZONE_CHANGED_NEW_AREA` (after 2 s), and on `/fpl autolog`:
- A saved `true` requests logging in every zone. A saved `false` leaves logging under manual control. The value `"instance"` requests logging when `IsInInstance()` reports a party instance or raid.
- logging = `LoggingCombat()`, used only when it is a clean on or off (`true`/`1` or
  `false`/`0`). Any other answer (nil, a hidden value, an error) is never acted on: look
  again in 5 s, at most 3 times in a row. On Forever, right after a reload, the read didn't
  answer "on" at the first pull although the log file was being written (2026-12-09), and
  two other logging addons on this client treat such an answer as unknown.
- want, not logging: look again 3 s later; only if it is still a clean off, call
  `LoggingCombat(true)` and read it back. Other logging addons (three are installed on the
  user's client) get to go first. Read back on: set `DB.autolog_owned = true` and print one
  line in debug mode. Read back off: list a warning in the status display saying it failed,
  and make no further attempts this session. Read back unusable: neither claim the log nor give up.
- When instance-only mode no longer requests logging and FPL owns the active log, call
  `LoggingCombat(false)`, read back and clear `autolog_owned`. In all-zone mode, a
  confirmed off reading at pull start schedules a check after combat.
- In combat: wait for `PLAYER_REGEN_ENABLED` (checked first, before anything is read).
- Whenever logging is on, whoever started it, and `GetCVar("advancedCombatLogging") ~= "1"`,
  list one warning in the status display: the parser needs advanced logging. Also checked
  at each pull start.
- If `ADDON_ACTION_FORBIDDEN` or `ADDON_ACTION_BLOCKED` fires during the call, autolog
  stops trying for the session and says so.
- `/fpl autolog off` hands logging FPL started over to the user: it stays on, and
  `autolog_owned` is cleared, so FPL won't switch it off on leaving.

## SavedVariables schema 3 (`ForeverProtLoggerDB`)

```
schema_version   3   (2 until 0.5: sections were never shared; 3 adds `{ same_as = id }`)
addon_version    "0.2.1"
migrated_from    schema the file was upgraded from (1), absent if it started at 2
debug            boolean
settings         { autolog = true, keep_pulls = 300, keep_full_snapshots = 3,
                   keep_snapshots = 30,  keep_texts = 3000, threat = true,
                   threat_max_samples = 600, keep_threat_pulls = 100 }
autolog_owned    boolean: logging is on because this addon switched it on
next_id          { snapshot = <int>, pull = <int> }
snapshots        array, oldest first
pulls            array, oldest first
texts            { item = {}, spell = {}, talent = {}, aura = {} }: the text archive
buff_info        { [spell_id] = { name, rank, desc, tooltip, first } }
bank             latest bank scan, or nil
errors           array of { time, date, where, msg, addon_version, schema_version }, last 30
probe            { time, addon_version, schema_version, lines }   (unchanged from schema 1)
probe_cleu       { time, addon_version, schema_version, lines }   (unchanged from schema 1)
```

Migration from schema 1 (only `debug`, `probe`, `probe_cleu`, `schema_version`,
`addon_version`): keep those, add the rest with defaults. Missing settings are always
filled with defaults. A file from a newer schema is never modified: a warning is listed in the status display,
and the session records into a detached in-memory table (with `settings` and `debug`
copied) that is never saved; `/fpl` and every "write to disk" line say so.

### Snapshot

```
id, schema_version, addon_version
reason          see the triggers table (login, level, equipment, talents, spells, manual, force; +retry)
time            epoch seconds (time())
date            "YYYY-MM-DD HH:MM:SS", local time
hash            16 hex digits (two 32-bit hashes of the canonical JSON of the hashed sections)
complete        boolean
missing         array of strings: what could not be read
api             map: which API variant produced aura tooltips, bag tooltips, defense etc.
slim            true once trimmed (absent otherwise)
header          see below
stats           raw API returns, see below
auras           array
talents         table
spellbook       table
equipped        array of item records with `slot`
bags            { scanned, gear, consumables }
bank_seen       time of DB.bank, or nil
```

`header`: `name, realm, guid, level, class, class_file, class_id, race, faction, zone, subzone,
map_id, in_instance, instance = { name, type, difficulty_id, difficulty_name, max_players,
map_id }, out_of_combat, health ("<secret>" if secret), health_max, full_health
(true | false | "unknown"), mana_max, full_mana ("unknown": current mana is secret on
Forever), mounted, resting, build = { version, build, date, interface }`.

`stats`: each key is the API name, each value its return list (positions as the API
returns them; an interior nil is stored as the string `"<nil>"`, trailing nils dropped;
a single return is stored as a scalar):

| Key | Call | Probe value (2026-12-08) |
|---|---|---|
| `UnitStat` | array of 5 lists, `UnitStat("player", i)`, i = 1..5 Str, Agi, Sta, Int, Spi: `stat, effective, positive, negative`. Positive includes gear and buffs; `stat - positive - negative` is the value with neither | `{147,147,69,0}` … (Kings the only stat buff) |
| `UnitArmor` | `UnitArmor("player")`: 4 values on Forever, `base, effective, armor, bonus`; bonus = effective − base (item armor here, no armor buff was up) | `{537,4273,4273,3736}` |
| `UnitDefenseSkill` | assumed | not yet called |
| `UnitAttackPower` | `UnitAttackPower("player")` | `{412,0,0}` |
| `UnitDamage` | `UnitDamage("player")` | `{80.9143,102.914,0,0,0,0,1}` |
| `UnitAttackSpeed` | `UnitAttackSpeed("player")` | `1.9` |
| `UnitHealthMax`, `UnitPowerMax` | `("player")`, `("player", 0)` | 3956, 1949 |
| `GetDodgeChance`, `GetParryChance`, `GetBlockChance`, `GetShieldBlock` | | 5.6306, 6.69125, 5.76, 58 |
| `GetCritChance`, `GetHitModifier`, `GetSpellHitModifier`, `GetSpellBonusHealing` | | 10.8306, 3, 3, 73 |
| `GetSpellCritChance`, `GetSpellBonusDamage` | arrays over schools 1..7 | school 2: 11.0691, 67 |
| `GetManaRegen` | `{not casting, casting}` | `{17.626,0.001}` |
| `GetExpertise`, `GetExpertisePercent` | | `{0,0,0}`, assumed |
| `UnitResistance` | array of 7 lists, index = school + 1 (school 0 = armor) | |
| `ratings` | array of `{ index, name, rating, bonus }` for every index 1..30 where either is non-zero; `name` is the `CR_*` global with that value, if any | 4 (parry) 15/1; 6, 7, 8 (hit) 15/1.5 |

Buff-independent values come from the effective values minus the known value of each buff
not cast by the player (aura `points` and tooltips, plus the buff table in
`config/constants.yaml`), never from the "positive" or "bonus" positions, which include gear.

`auras`: one record per aura, helpful then harmful:
`filter ("HELPFUL"|"HARMFUL"), v_index, spell_id, name, rank, source (unit token or nil),
mine (source == "player"), from_player (isFromPlayerOrPlayerPet), stacks, duration,
v_remaining, v_expiration, v_instance, points, tooltip, desc`. Records are sorted by filter
then spell ID, so the order in which buffs were cast doesn't change the hash; the aura's
index is therefore volatile (`v_index`).

`talents`: `config_id, tree_ids, spec_index, unspent, points, summary ("0/25/12"),
tab_source, tabs = [{ index, name, points, min_x, max_x }], nodes = [{ node_id, entry_id,
definition_id, spell_id, name, rank, max_rank, x, y, tab, group_ids, type, visible, desc,
desc_rank, rank_raw }], staged, unnamed, groups_raw`. `rank` is `currentRank`, else
`activeRank`, else `ranksPurchased`; `rank_raw = { current, active, purchased, increased,
entry }` is kept only when those fields disagree (an unreadable rank is noted in
`missing`). `staged` = `C_Traits.ConfigHasStagedChanges(config_id)` (assumed); `unnamed` =
nodes without a name. Forever has one trait tree (1100, 51 nodes); tabs are **assumed** to be the
three clusters of node `x` positions (gap > 1200), named Holy, Protection, Retribution from
left to right. Python may recompute them.

`spellbook`: `tabs = [{ index, name, offset, count }]`, `spells = [{ slot, tab, name, rank,
spell_id, type, passive, cost = [{ type, name, cost, min_cost }], base_cd, v_cooldown =
{ start, duration }, tooltip }]`. Every spellbook slot is recorded; each rank of a spell is
its own slot.

Tooltip lists (`tooltip`): array of `{ l = left text, r = right text or nil, c = "rrggbb"
left colour or nil, v = true if volatile or cosmetic, v_left = a temporary enchant's time
left }`, markup stripped, empty lines dropped.
Lines that another addon injects into GameTooltip (`ItemID`, `SpellID`, `IconID` … with a
number on the right) are dropped. `C_TooltipInfo` is used first (it has no injected lines);
the hidden GameTooltip is the fallback.

Item record (equipped, bags, bank):
`slot` (equipped) or `bag` + `bag_slot`, `count` (bags), `link` (raw link; SavedVariables
only, never exported), `item_string` ("item:279886:853:::::::46:1486::11:::::::"),
`item_id, enchant_id, gem_ids, suffix_id, unique_id, link_level, spec_id, context,
bonus_ids`, `name, quality, item_level, detailed_ilvl, req_level, class, subclass,
class_id, subclass_id, max_stack, equip_loc, bind_type, expansion, set_id, sell_price, icon,
stats`
(`C_Item.GetItemStats`), `tooltip`, `v_durability = { cur, max }` (equipped only).

`bags`: `scanned = [{ bag, slots, kind }]` (kind `Backpack`, `Bag_<n>` or `ReagentBag`),
`gear` = item records of weapons and armor (class 2 or 4, an equip location other than
bags and quivers), `consumables = [{ item_id, name, count, subclass_id, subclass, use }]`
summed by item ID (`use` = the tooltip's first "Use:" line).

### Bank scan (`DB.bank`)

Taken 1 s after `BANKFRAME_OPENED` and again (debounced 1 s) on `BAG_UPDATE_DELAYED`
while the bank is open: `time, date, addon_version, schema_version, containers =
[{ bag, slots, kind }], gear, consumables, missing, layout_source`. The containers are every
`Enum.BagIndex` value whose key contains "Bank" (case-insensitive) and has slots, plus
`BANK_CONTAINER` if it is a number. On this client `Enum.BagIndex.Keyring` is -1, so -1 is
never taken to be the bank. The scan kept in the SavedVariables, with 0.4.0 on 2026-12-09 at
13:48:36, found one container, `CharacterBankTab_1` (bag 6, 48 slots), with 15 kinds of
consumable (35 items) and no gear. An earlier scan at 13:37:58, before the 0.4.0 login
snapshot #14, was overwritten, since `DB.bank` keeps only the latest; its version isn't recorded.
`layout_source` still says the list is assumed: account bank tabs haven't been seen.

### Pull

```
id, schema_version, addon_version
start, stop     epoch seconds with ms
duration        seconds
clock           "anchored" | "coarse"
clock_err       anchored only: the anchor's error bound, seconds (frame / 2, at most 0.125)
date            local time of the start
zone, subzone, in_instance, instance = { name, type, difficulty_id, difficulty_name, map_id }
level
logging         LoggingCombat() at the start; absent when it gave no clean on or off
advanced        logging only: the advancedCombatLogging CVar ("1" = on)
buffs           array of spell IDs of helpful auras on me at the start
buffs_mine      the ones of those with sourceUnit == "player"
buffs_source    "live" | "cache" | "unknown" (when neither list was readable)
buffs_age_s     seconds since the last successful out-of-combat aura scan, for a cached list including an empty one
holy_sp, holy_sp_source  Holy spell power in points, from GetSpellBonusDamage(2) at combat entry
                or the last readable out-of-combat buff scan. Omitted when neither is available.
holy_sp_age_s   age in seconds for a cached reading only. The 13 Durotar pulls of 0.4.0 (2026-12-09,
                outdoors) all read it live at combat entry; inside an instance it hasn't been seen.
target          { name, level } at the start, or nil (inside Forever's instances the name is
                usually hidden in combat: "<secret>")
died            boolean (PLAYER_DEAD during the pull)
diag            { secrets = { health, power, aura, threat }, threat, restricted,
                  logging = { start, at_2s } }
threat          { v, reads, stored, stop, samples, targets, pack } (see "Threat samples")
meter           the built-in damage meter's totals, read 0.5 s after the pull ends and out of combat, as a
                fallback for pulls without a combat log: { seconds, damage_done, damage_taken, healing_done,
                absorbs }, each { total (everyone's), mine } from C_DamageMeter.GetCombatSessionFromType's Current
                session. A total or amount that is secret is left out. The whole field is left out when the
                meter's fight length is more than 3 s from the pull's (the session is another fight).
```

## API inventory and provenance

**Confirmed on Forever** (probe 0.1.2/0.1.3, 2026-12-08): `GetBuildInfo`, `UnitName`,
`UnitLevel`, `UnitClass`, `UnitGUID`, `UnitStat`, `UnitArmor`, `UnitAttackPower`,
`UnitDamage`, `UnitAttackSpeed`, `UnitHealthMax`, `UnitPowerMax`, `UnitPower` (secret),
`GetDodgeChance`, `GetParryChance`, `GetBlockChance`, `GetShieldBlock`, `GetCritChance`,
`GetSpellCritChance`, `GetHitModifier`, `GetSpellHitModifier`, `GetSpellBonusDamage`,
`GetSpellBonusHealing`, `GetManaRegen`, `GetExpertise`, `UnitResistance`,
`GetCombatRating`, `GetCombatRatingBonus`, the `CR_*` constants;
`C_ClassTalents.GetActiveConfigID`, `C_Traits.GetConfigInfo/GetTreeNodes/GetNodeInfo/
GetEntryInfo/GetDefinitionInfo`, `C_SpecializationInfo.GetSpecialization`;
`C_SpellBook.GetNumSpellBookSkillLines/GetSpellBookSkillLineInfo/GetSpellBookItemName/
GetSpellBookItemInfo`; `C_Spell.GetSpellInfo/
GetSpellSubtext/GetSpellPowerCost/GetSpellCooldown/GetSpellDescription`;
`C_TooltipInfo.GetSpellByID/GetSpellBookItem/GetInventoryItem` (`data.lines[i].leftText/
rightText`); GameTooltip `SetSpellBookItem/SetSpellByID/SetInventoryItem` (another addon
adds `ItemID`/`SpellID`/`IconID` lines); `GetInventoryItemLink`, `GetInventoryItemID`,
`C_Item.GetItemInfo/GetItemStats/GetDetailedItemLevelInfo`; `C_Container.
GetContainerNumSlots/GetContainerItemInfo/GetContainerItemLink`, `Enum.BagIndex`;
`C_UnitAuras.GetAuraDataByIndex`; `LoggingCombat()` read and same-state set (not blocked);
`GetInstanceInfo`, `IsInInstance`, `UnitClassification`; `issecretvalue`,
`C_Secrets.ShouldUnitPowerBeSecret`; `C_Timer.After` exists; `CreateFrame` with
`GameTooltipTemplate`;
the events listed as OK in the probe. Legacy globals (`GetSpellInfo`, `GetItemInfo`,
`UnitAura`, `GetContainerNumSlots`, `UnitDefense`, `GetTalentInfo` …) are **missing**.

**Confirmed by 0.2.0** (probe 0.2.0 and the Zul'Farrak run, 2026-12-09; these were assumed
when 0.2.0 was written, and the tests' `Game(unverified=False)` still takes them away to
check the fallbacks): a `C_Timer.After` callback firing (the 8 s login snapshot),
`UnitDefenseSkill` (234, 30), `GetExpertisePercent` (0, 0, 0), `GetNumUnspentTalents` (0),
`C_Traits.GetTraitDescription`, `C_Traits.GetGroupDisplayInfoByTreeID`,
`C_Traits.ConfigHasStagedChanges`, `C_SpecializationInfo.GetSpecializationInfo`,
`GetSpellBaseCooldown` (Holy Shield: 10000, 1500), `C_TooltipInfo.GetUnitBuffByAuraInstanceID/
GetUnitAura/GetBagItem/GetHyperlink` (lines carry `leftColor`; plural codes come unresolved),
GameTooltip `SetUnitAura/SetBagItem`, `C_Item.IsEquippableItem`,
`C_Item.RequestLoadItemDataByID` (exists), `GetInventoryItemDurability`, `UnitHealth` (the
player's is hidden even out of combat, in Zul'Farrak and in Tanaris), `IsMounted`,
`IsResting`, `GetRealZoneText`, `GetSubZoneText`, `C_Map.GetBestMapForUnit` (nil inside
Zul'Farrak, 1446 in Tanaris), `UnitRace`, `UnitFactionGroup`, `GetRealmName` (returns `""`),
`GetCVar` (`advancedCombatLogging` = `"1"`), `InCombatLockdown`, `UnitAffectingCombat`,
`StaticPopupDialogs` and `StaticPopup_Show` (exist; the dialog hasn't been shown yet),
`UnitDetailedThreatSituation` in combat (plain values), `C_RestrictedActions.
GetAddOnRestrictionState/IsAddOnRestrictionActive` (exist; raise without a type), the event
`BANKFRAME_CLOSED` (registers; hasn't fired yet). Also what 0.1.x only inferred:
`Enum.SpellBookSpellBank.Player` (0), and the copy popup's `BasicFrameTemplateWithInset` with
`UIPanelScrollFrameTemplate`.

**Seen in the SavedVariables of 2026-12-09** (0.3.0 and 0.4.0; listed as assumed before):
`LoggingCombat(true)` switching logging on (`autolog_owned` is true, and all 13 pulls of
0.4.0 have logging on), the bank's container (`CharacterBankTab_1`, see [Bank scan](#bank-scan-dbbank)),
`GetSpellBonusDamage(2)` at combat entry outdoors (`holy_sp_source` "live" in all 13 pulls of
0.4.0), `UnitDetailedThreatSituation(player, target)` read through whole pulls (83 pulls with
samples, 64 of them holding a value after 2 s, the latest at 89.6 s), `UnitGUID("target")`
in combat (149 target markers, none hidden; such a GUID differs from the combat log's except
in its unit type, map and NPC ID), and `UNIT_THREAT_LIST_UPDATE` firing in combat (inferred
from counts: the 83 pulls made 4567 threat reads, while the first read, the 1 s tick and the
target changes allow at most 2257, and 70 pulls exceed what those allow).

**Assumed** (not yet seen working on Forever): for the rotation display, plain spell IDs from `UNIT_SPELLCAST_SUCCEEDED` in combat (the 0.2.0 probe's samples had them, with mana hidden), the
`ENCOUNTER_START` event, `C_Spell.GetSpellCooldown` fields in combat, accurate mana thresholds for individual ranks from `C_Spell.IsSpellUsable` ([plain flags observed](findings.md#mana-and-spell-usability-13-december-2026)), `UnitExists` and `UnitDetailedThreatSituation` on nameplate units in combat, and `UnitExists("boss1")`; the `ITEM_ENCHANT_TIME_LEFT_*` and
`TRANSMOGRIFIED_HEADER` strings, `LoggingCombat(false)` switching logging off,
`C_RestrictedActions.CheckAllowProtectedFunctions` (not called), the restriction-type `Enum`
table, GameTooltip `SetHyperlink`, `C_TooltipInfo.GetUnitDebuffByAuraInstanceID`,
`C_CVar.GetCVar` (a fallback), account bank tabs among the `Enum.BagIndex` entries,
`GetSpellBonusDamage(2)` at combat entry inside an instance, and when `UNIT_THREAT_LIST_UPDATE`
fires relative to a threat change (a read that finds no change isn't stored). Each is called under `pcall`, and a
missing one is recorded in the snapshot's `missing` or `api` fields, never an error.

## Test scenarios (harness in `tests/`)

1. All code loads under Lua 5.1 with no error; `/fpl` exists; login prints nothing outside debug mode.
2. The real schema-1 file (`tests/fixtures/sv_v1_real.lua`) upgrades to the current schema and
   keeps `debug` and `probe`.
3. Baseline snapshot after login holds the probe's values (stats, 6 auras with Kings from
   "player", 14 ranked talent nodes and 37 points, Holy Shield at slot 49 with its 4
   tooltip lines, slots 16 and 17 with item strings, enchants 853 and 463 and the
   "21 Block" tooltip line).
4. Dedupe: a later trigger with only time, aura time left, durability, a spell cooldown
   or a consumable count changed stores nothing; equipping another item stores one.
5. In combat a trigger stores nothing; after `PLAYER_REGEN_ENABLED` one snapshot appears.
6. An uncached item (info nil) gives `complete = false`, then a retry completes it in place.
7. SavedVariables round trip: the DB written in WoW's format parses with `pipeline/lua_data.py` to the
   same data.
8. `/fpl export` text parses as JSON and contains no `|`, though the game strings had
   `|cnIQ3:`, `|cFFFFFFFF…|r` and `|A:coin-gold…|a`.
9. No secret value anywhere in the DB, in or out of combat.
10. `COMBAT_LOG_EVENT_UNFILTERED` is never registered and nothing is forbidden in normal use.
11. All-zone logging starts outdoors and continues across an instance transition.
    Instance-only mode starts in party instances and raids and stops an owned log on exit.
    Manual logging and a saved opt-out survive reloads. A refused start is reported once.
12. Pulls: one record per combat window with buffs and duration; `/fpl keep` trims;
    `/fpl pulls 3` prints three lines.
13. `/fpl reset pulls` deletes nothing until the dialog is accepted, then only pulls and the
    buff descriptions.
14. With every **assumed** API removed, the whole flow still runs without an error and
    the gaps show up in `missing`/`api`.
15. `/fpl probe` (debug on) completes with no `SECTION CRASHED`; with debug off it refuses.
16. A SavedVariables file with a higher `schema_version` is written back byte for byte the
    same, and the session still records in memory.
17. A retry that falls in combat replaces its incomplete snapshot after combat.
18. Transmog lines, "Equipment Sets:" and a temporary enchant's time left don't change the
    hash; the text archive keeps one entry per distinct text and survives slimming.
19. Pulls store `buffs_mine`, `clock_err` (when anchored), and `buff_info` fills out of combat.
20. Every stored record uses the schema's field names: none missing, none the design
    doesn't name.
21. Threat samples: a pull stores reads and the changes only, in order, with target serials
    and GUIDs; a hidden value or an error ends the sampling for that pull with `stop`, and
    nothing hidden is stored; the cap holds; `/fpl threat off` stops it; samples stay on the
    last `keep_threat_pulls` pulls only; `/fpl export pulls` leaves the samples out.
