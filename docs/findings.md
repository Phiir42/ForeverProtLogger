# What the Forever client showed

These are observations of the addon running on the Forever client. The [addon design](addon-design.md) lists which API calls are confirmed and which are assumed. [Parser validation](parser-validation.md) compares recorded combat with the logs.

## Workaround checks, 15 December 2026

The save written at 09:49 local time on 15 December holds the newest workaround read of each kind: a dungeon pull at
01:09:59 local time (three level 47 elites, 40 s) and an outdoor pull at 09:35:38 (a level 39 normal enemy, 12 s).
Both agree with the reads of 13 December. `C_Spell.GetSpellCooldown` returned plain `isActive` and `isEnabled`
with secret start, duration and modRate; Judgement showed `isActive` true in the dungeon read. Holy Shield,
Consecration, Hammer of Wrath and Judgement returned a duration object; the global cooldown spell returned nil.
`C_Spell.IsSpellUsable(Hammer of Wrath)` stayed plain and changed within the dungeon pull: usable at 24 s, short
of mana at 39 s, neither at 1, 26 and 40 s. Your health percent, mana percent and every unit's maximum health were
secret, and unit level and classification were plain on the target and both nameplates. The mana and health
markers were applied and the curve was built. `GetPlayerAuraBySpellID` gave nil for all six seals with Seal of
Fury cast, `C_AssistedCombat.GetNextCastSpell` gave nil, and no "not enough mana" error fired. `UNIT_DIED` fired
twice in the dungeon pull with a secret GUID and not in the outdoor pull, where nothing died in the 12 s read;
`UNIT_POWER_UPDATE` fired 26 times in 40 s and 6 times in 12 s. The Cleanse cue's `AuraContainer` was built.

The live advice already uses each plain answer that decides something: `isActive` and `isOnGCD` for readiness,
`IsSpellUsable` for usability, shortage of mana and Hammer of Wrath, the health step curve for the emergency cues,
and the aura container for Cleanse. The auto objective's switch to Survival under 50% health reads
`UnitHealth`, which is secret in combat, so it does not switch during a pull. `UNIT_DIED` with a secret GUID
counts deaths in a pull but cannot say whose.

## Mana and spell usability, 13 December 2026

The 0.5.64 save included snapshot 135 on Forever 1.60.1 build 71346.
Its level 49 maximum mana was 2,075 and full mana was unknown. The
20 retained rotation summaries matched pulls 345–364 by start time
within two seconds. All recorded secret advisor mana and plain spell
usability. Four recorded both values of the shortage flag, three entered
the hidden Wisdom check, two recorded a reserve rejection and four
recorded coverage for a paid pair. These groups can overlap.

`Rotation.lua` accumulates labels over each pull. The label `enough`
only means a plain false shortage flag. It can accompany an unusable
spell. The summaries omit the spell, timestamp and order of these checks.
The Wisdom label is recorded before the seal affordability check.
The world combat probe reported secret mana percent, a built curve and
an applied mana marker. This confirms the drawing call ran. The visible
transition still needs inspection. See the [threshold study](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/validation/2026-12-13.md#mana-thresholds-and-swift-judgement-13-december-2026).

## Zul'Farrak with 0.2.0 (2026-12-09, level 47)

The run recorded 19 pulls and 3 snapshots, with no errors and no blocked calls. The raw output is in `docs/probe/probe-0.2.0.txt`.

- Pull windows match the log. `parse_combatlog.py` finds the same pulls. The addon's start is 0.5–1.1 s before the first hit, and once 21 ms after it, within a frame. Its end is 0.5–4 s after the last hit.
- Buffs at the start of a pull were read live in 18 pulls. One pull used the list read before combat.
- Your health and mana are hidden even out of combat, in Zul'Farrak and in Tanaris after it. Unit names (your target, nameplates) are hidden in combat. Reading a buff 2 s into a pull failed, either with no record or with an error. 0.2.0 did not record which; 0.2.1 and later store the outcome.
- Threat is readable in combat. `UnitDetailedThreatSituation(player, target)` returns plain values, for example `true, 3, 100, 255, 1099`. Two seconds in, the threat value was between 0 and 2601.
- `UnitDefenseSkill` works: 234 base, 30 modifier.
- Most of the calls 0.2.0 assumed work; the design doc lists them under "Confirmed by 0.2.0". `GetRealmName()` returns an empty string. This run did not show the addon switching logging on itself (other addons always had), the bank layout or a debuff's tooltip. 0.4.0 showed the first two on 9 December.
- `C_RestrictedActions.IsAddOnRestrictionActive` needs a restriction type. Called without one, it raises.
- Tooltip data from `C_TooltipInfo` carries the game's plural codes unresolved (`1 |4hour:hrs;`, `56 |4minute:minutes; remaining`). The game's own tooltip shows them resolved. The addon resolves them before storing.
- `LoggingCombat()` did not answer "on" at the first pull after a reload, although the log file was being written; the pull started 4 s after logging restarted. 0.2.0 did not keep the answer, so an unclear answer and a clean "off" both fit. The addon records the answer (`diag.logging`), leaves `logging` out of a pull when the answer is not a clean on or off, and never acts on such an answer.

## API probe (2026-12-08, client 1.60.1, Interface 16001)

The client presents as Classic (`WOW_PROJECT_ID` 18, expansion level 0) but runs Blizzard's 12.x engine, with its restrictions on addons. The raw output is in `docs/probe/probe-0.1.2.txt` and `probe-0.1.3.txt`.

These work:

- Stats: `UnitStat` (with the buff split), `UnitArmor`, `UnitAttackPower`, `UnitDamage`, `UnitAttackSpeed`, `UnitHealthMax`, `UnitPowerMax`, dodge, parry, block, `GetShieldBlock` (58), melee and spell crit, hit modifiers, spell power and healing, `GetManaRegen` and `UnitResistance`.
- Combat ratings: parry rating 15 gives +1% parry, and hit rating 15 gives +1.5% melee and spell hit. Expertise reads 0.
- Talents, through the trait API. `C_ClassTalents.GetActiveConfigID()` gives config 268209, with one tree (1100) of 51 nodes. Following node, entry, definition and spell gives every talent's name and rank: 37 points in 14 talents, Protection 25 and Retribution 12. The legacy talent API is missing.
- Spells and items: `C_SpellBook` (4 skill lines, 103 slots), `C_Spell.GetSpellInfo`, `GetSpellSubtext` (the rank), `GetSpellPowerCost`, `GetSpellCooldown` and `GetSpellDescription`, `C_Item.GetItemInfo`, `GetItemStats` and `GetDetailedItemLevelInfo`, and `C_Container`. The legacy globals are all missing.
- Tooltips: `C_TooltipInfo.GetSpellBookItem`, `GetSpellByID` and `GetInventoryItem` return clean lines. Holy Shield rank 1 reads "Increases chance to block by 30% for 10 sec, and deals 66 Holy damage for each attack blocked…". The shield's "21 Block" appears only in its tooltip, not in `GetItemStats`. Another addon adds `SpellID`, `ItemID` and `IconID` lines to the game's own tooltip.
- Auras: `C_UnitAuras.GetAuraDataByIndex` returns the spell ID, `sourceUnit` (`"player"` for your own buffs, nil for the campfire) and the full aura record.
- Bags: `Enum.BagIndex` gives backpack 0, bags 1–4, reagent bag 5, character bank tabs 6–14, account bank tabs 15–23 and keyring −1.
- Combat logging: `LoggingCombat()` can be read, and setting it to the state it already has is allowed. The probe could not show whether an addon may switch it on, because in Zul'Farrak other logging addons had switched it on before FPL looked.

These are restricted or missing:

- `COMBAT_LOG_EVENT_UNFILTERED` is protected (`ADDON_ACTION_FORBIDDEN`), and `CombatLogGetCurrentEventInfo` is missing.
- `UnitPower(player, 0)` is a hidden (secret) value even out of combat, as `C_Secrets.ShouldUnitPowerBeSecret` reports.
- `UnitDefense`, the legacy talent API (`GetNumTalentTabs`, `GetTalentInfo`) and the `LEARNED_SPELL_IN_TAB` event are missing.
- Item links use a new colour code, `|cnIQ3:`, which the addon removes.

The native combat log, `WoWCombatLog-*.txt`, is complete and written with `ADVANCED_LOG_ENABLED`. Damage, heal, energize and cast lines carry an advanced block for one unit: current and max health and mana, attack power, spell power, armor, the mana cost of a cast, and a last field that is the level for NPCs. For the player, that last field matched the average equipped item level over 16 slots, rounded down, at all 173 recorded boss encounters; [parser validation](parser-validation.md) gives the comparison. Which unit the block describes depends on the event, as listed in `config/constants.yaml`.

## Recorded runs behind the first tables

The API probe ran on the Forever client with 0.1.x. Its findings are summarised below, and the raw output is in `docs/probe/`. Character snapshots, the commands and the export were built in 0.2.0 and ran through Zul'Farrak on 2026-12-09: login and talent snapshots, 19 pulls and the probe. The export popup has not been tried in game. The bank scan ran on 9 December with 0.4.0 (see [Bank](user-guide.md#bank)).

Forever blocks the combat-log event for addons, so the per-pull combat numbers come from the native combat log, which `pipeline/parse_combatlog.py` reads. The addon adds combat start and end, the buffs at pull start, and checks of what the game lets it read in combat. Automatic combat logging covers all zones by default.

Since 0.3.0 the addon samples your threat on your target through each pull, so `pipeline/threat_join.py` can set it beside what the log shows you did. The SavedVariables of 9 Dec hold 70 Badlands pulls with samples but logging off, and 13 solo Durotar pulls with a log. Those read white swings at ×1.80 and Holy damage at ×3.42, which is Righteous Fury's Holy bonus multiplying its bonus to all threat ([threat samples](tools/capture.md#threat-samples-beside-the-log-threat_joinpy)). The 31 Wailing Caverns pulls of 9 December read 1.92, against 1.90 for multiplying and 1.50 for adding, so the model multiplies (`RF = 'mult'`).

For the level-47 Zul'Farrak run, `fpl_export.py --snapshot 2 --instance "Zul'Farrak"` matched 17 of 19 addon pulls. One had only 0.023 s of log coverage and one had no match. The level-48 snapshot #9 has no recorded pulls. The model accepts the export with `--inputs`. [Model inputs](tools/capture.md#model-inputs-fpl_exportpy) gives the source and limits of each measurement.

`pipeline/rotation_report.py` compares the recorded Zul'Farrak casts with shared and individual event priorities (`pipeline/event_replays.py`); see [Rotation comparison](tools/refresh.md#rotation-comparison). In game, the addon shows the priority for the pull size and marks the next ability ([Rotation in game](user-guide.md#rotation-in-game)). A scheduled task can rebuild the gear scores and the rotation orders after each save ([Background refresh](tools/refresh.md#background-refresh-fpl_refreshpy)).
