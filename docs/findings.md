# What the Forever client showed

Observations from the addon running on the Forever client. The [addon design](addon-design.md) lists which API calls are confirmed and which are assumed, and [parser validation](parser-validation.md) compares recorded combat with the logs.

## Zul'Farrak with 0.2.0 (2026-12-09, level 47)

19 pulls and 3 snapshots, no errors and no blocked calls. Raw output: `docs/probe/probe-0.2.0.txt`.

- Pull windows match the log. `parse_combatlog.py` finds the same pulls: the addon's start is 0.5–1.1 s before the first hit (once 21 ms after it, within a frame), its end 0.5–4 s after the last hit.
- Buffs at the start were read live in 18 pulls; one used the list read before combat.
- Hidden even out of combat: your health (in Zul'Farrak and in Tanaris after it) and mana. **Hidden in combat:** unit names (your target, nameplates). Reading a buff 2 s in failed: no record or an error (0.2.0 didn't say which; 0.2.1 does).
- Readable in combat: threat. `UnitDetailedThreatSituation(player, target)` returns plain values, e.g. `true, 3, 100, 255, 1099`; the threat value was between 0 and 2601 two seconds in.
- `UnitDefenseSkill` works: 234 base, 30 modifier.
- Most of what 0.2.0 assumed works (the design doc's "Confirmed by 0.2.0" list). `GetRealmName()` returns an empty string. Not seen yet: the addon switching logging on itself (other addons always had), the bank layout, a debuff's tooltip. 0.4.0 has since done the first two, on 9 December.
- `C_RestrictedActions.IsAddOnRestrictionActive` needs a restriction type; called without one it raises.
- Tooltip data from `C_TooltipInfo` carries the game's plural codes unresolved (`1 |4hour:hrs;`, `56 |4minute:minutes; remaining`); the game's own tooltip shows them resolved. 0.2.1 resolves them before storing.
- `LoggingCombat()` didn't answer "on" at the first pull after a reload, although the log file was being written (the pull started 4 s after logging restarted). What it answered wasn't kept: an unclear answer and a clean "off" both fit. 0.2.1 records the answer (`diag.logging`), leaves `logging` out of a pull when it isn't a clean on or off, and never acts on such an answer.

## API probe (2026-12-08, client 1.60.1, Interface 16001)

The client presents as Classic (`WOW_PROJECT_ID` 18, expansion level 0) but runs Blizzard's 12.x engine, with its restrictions on addons. Raw output: `docs/probe/probe-0.1.2.txt` and `probe-0.1.3.txt`.

Works:
- Stats: `UnitStat` (with the buff split), `UnitArmor`, `UnitAttackPower`, `UnitDamage`, `UnitAttackSpeed`, `UnitHealthMax`, `UnitPowerMax`, dodge, parry, block, `GetShieldBlock` (58), melee and spell crit, hit modifiers, spell power and healing, `GetManaRegen`, `UnitResistance`.
- Combat ratings exist: parry rating 15 gives +1% parry, and hit rating 15 gives +1.5% melee and spell hit. Expertise reads 0.
- Talents: through the new trait API. `C_ClassTalents.GetActiveConfigID()` gives config 268209, with one tree (1100) of 51 nodes. Node → entry → definition → spell gives every talent's name and rank: 37 points in 14 talents, Protection 25 and Retribution 12. The legacy talent API is missing.
- Spells and items: `C_SpellBook` (4 skill lines, 103 slots), `C_Spell.GetSpellInfo` / `GetSpellSubtext` (the rank) / `GetSpellPowerCost` / `GetSpellCooldown` / `GetSpellDescription`, `C_Item.GetItemInfo` / `GetItemStats` / `GetDetailedItemLevelInfo`, and `C_Container`. The legacy globals are all missing.
- Tooltips: `C_TooltipInfo.GetSpellBookItem`, `GetSpellByID` and `GetInventoryItem` return clean lines. Holy Shield rank 1: "Increases chance to block by 30% for 10 sec, and deals 66 Holy damage for each attack blocked…". The shield's "21 Block" appears only in its tooltip, not in `GetItemStats`. The game's own tooltip gets extra `SpellID`/`ItemID`/`IconID` lines from another addon.
- Auras: `C_UnitAuras.GetAuraDataByIndex` returns the spell ID, `sourceUnit` (`"player"` for your own buffs, nil for the campfire) and the full aura record.
- Bags: `Enum.BagIndex` (backpack 0, bags 1–4, reagent bag 5, character bank tabs 6–14, account bank tabs 15–23, keyring −1).
- Combat logging: `LoggingCombat()` can be read, and setting it to the state it already has is allowed. Whether an addon may switch it on isn't settled: in Zul'Farrak other logging addons had switched it on before FPL looked.

Restricted or missing:
- `COMBAT_LOG_EVENT_UNFILTERED` is protected (`ADDON_ACTION_FORBIDDEN`), and `CombatLogGetCurrentEventInfo` is missing.
- `UnitPower(player, 0)` is a hidden (secret) value even out of combat (`C_Secrets.ShouldUnitPowerBeSecret` says so).
- `UnitDefense`, the legacy talent API (`GetNumTalentTabs`, `GetTalentInfo`) and the `LEARNED_SPELL_IN_TAB` event are missing.
- Item links use a new colour code, `|cnIQ3:`, which the addon removes.

The native combat log is complete: `WoWCombatLog-*.txt` is written with `ADVANCED_LOG_ENABLED`. Damage, heal, energize and cast lines carry an advanced block for one unit: current and max health and mana, attack power, spell power, armor, the mana cost of a cast, and a last field that is the level for NPCs. For the player, that last field matched the average equipped item level over 16 slots, rounded down, at all 173 recorded boss encounters. [Parser validation](parser-validation.md) gives the comparison. Which unit the block describes depends on the event; see `scripts/constants.yaml`.
