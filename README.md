# ForeverProtLogger

A WoW: Forever addon (`/fpl`) and a Python companion script. Together they feed the Protection Paladin stat-weight model in `model/forever_prot_weights_model.py` from recorded game data instead of screenshots.

**Status: Phase 0 (API probe).** The addon only checks which APIs exist on the Forever client. Character snapshots (Phase 1), per-pull combat summaries (Phase 2), export commands (Phase 3) and the companion script (Phase 4) come after the probe output confirms the API.

## Layout

```
ForeverProtLogger/   the addon (ForeverProtLogger.lua, .toc)
scripts/             fpl_export.py, parse_combatlog.py, constants.yaml, requirements.txt (Phase 4)
model/               stat-weight model and its docs (tracked, so changes show as diffs)
reference/           MidnightGatherLogger, for style only; not shipped
inputs/              generated JSON (gitignored)
```

## Install

1. Run `scripts\deploy.ps1`. It copies `ForeverProtLogger\` into `C:\Program Files (x86)\World of Warcraft\_forever_\Interface\AddOns\`. All paths are in `scripts/constants.yaml`.
2. The `.toc` declares `## Interface: 16001`, the same number other Forever addons use (client 1.60.1). If the game lists it as out of date, tick **Load out of date AddOns**.
3. `/reload` (or log in). Chat shows `FPL v0.1.0 loaded`. If it doesn't appear in the AddOns list, restart the client. After later updates, deploy again and `/reload`.

## Commands (Phase 0)

| Command | What it does |
|---|---|
| `/fpl` | Status: version, debug state, when the last probe and capture ran |
| `/fpl help` | List commands |
| `/fpl debug on\|off` | Debug mode |
| `/fpl probe` | Run the API probe, save it, and open a copy popup |
| `/fpl probe show` | Reopen the last probe |
| `/fpl probe cleu` | Capture combat-log events involving you: up to 3 per sub-event, 80 in all |
| `/fpl probe cleu stop` | Stop the capture early and open the popup |

In the popup, click the text, press Ctrl+A, then Ctrl+C. Every `|` in game text appears doubled (`||`) so links and colour codes stay visible.

## Running the probe

Some checks need the right situation, so do this:

1. **Out of combat, with buffs up and a shield equipped:** target a hostile mob, then `/fpl probe`. This covers stats, talents, the spellbook and a Holy Shield tooltip, items and tooltips, auras and the compatibility layer.
2. **Fight a few mobs with nameplates shown (V key):** this fills the nameplate, spellcast, mana and threat samples.
3. **Then `/fpl probe cleu`** and fight two or three pulls. Cast Holy Shield, Consecration, Judgement and Holy Strike, block some hits, and drink once. The popup opens when the cap is reached, or use `/fpl probe cleu stop`.
4. **Run `/fpl probe` again** so the event counts and samples are filled in. Paste both popups back.

Both outputs are also written to SavedVariables on `/reload` or logout, as a backup.

## SavedVariables schema (v1, Phase 0)

`ForeverProtLoggerDB` in `WTF/Account/<account>/SavedVariables/ForeverProtLogger.lua`:

| Field | Type | Meaning |
|---|---|---|
| `schema_version` | int | Schema of this file (1) |
| `addon_version` | string | Addon version that last wrote it |
| `debug` | bool | Debug mode |
| `probe` | table | `{time, addon_version, schema_version, lines}`; `lines` is the probe text, one string per line |
| `probe_cleu` | table | Same shape; the CLEU capture |

## Provenance

Every API the addon uses is tagged **assumed** in code comments until the probe output confirms it. Confirmed uses are re-tagged **confirmed on Forever** with the date.

One limit of the probe: on older clients, registering an unknown event may fail silently instead of raising an error. "OK" with zero fires is therefore not proof that an event exists. Its fire count after some play is.

## What the probe found on Forever (2026-12-08, client 1.60.1, Interface 16001)

The client presents as Classic (`WOW_PROJECT_ID` 18, expansion level 0) but runs Blizzard's 12.x engine, with its restrictions on addons.

**Works:**
- **Stats:** `UnitStat` (with the buff split), `UnitArmor`, `UnitAttackPower`, `UnitDamage`, `UnitAttackSpeed`, `UnitHealthMax`, `UnitPowerMax`, dodge, parry, block, `GetShieldBlock` (58), melee and spell crit, hit modifiers, spell power and healing, `GetManaRegen`, `UnitResistance`.
- **Combat ratings exist:** parry rating 15 gives +1% parry, and hit rating 15 gives +1.5% melee and spell hit. Expertise rating and `GetExpertise` read 0.
- **Spells and items:** `C_SpellBook` (4 tabs, 103 slots), `C_Spell.GetSpellInfo` / `GetSpellPowerCost` / `GetSpellCooldown`, `C_Item.GetItemInfo` / `GetItemStats` / `GetDetailedItemLevelInfo`, and `C_Container`. The legacy globals are all missing.
- **Tooltips:** `GameTooltip:SetInventoryItem` and `SetSpellByID` read through a hidden tooltip.
- **Auras:** `C_UnitAuras.GetAuraDataByIndex` returns the spell ID and `sourceUnit`.
- **Units:** nameplate events, and `UnitGUID`, `UnitLevel` and `UnitClassification` on nameplate units.

**Restricted or missing:**
- `COMBAT_LOG_EVENT_UNFILTERED` is protected (`ADDON_ACTION_FORBIDDEN`), and `CombatLogGetCurrentEventInfo` is missing.
- `UnitPower(player, 0)` is a hidden (secret) value even out of combat.
- `UnitDefense`, the legacy talent API (`GetNumTalentTabs`, `GetTalentInfo`) and the `LEARNED_SPELL_IN_TAB` event are missing.
- Item links use a new colour code, `|cnIQ3:`, which `stripMarkup` now removes.

**The native combat log is complete:** `WoWCombatLog-*.txt` is written with `ADVANCED_LOG_ENABLED`. Every event carries the actor's current and max health and mana, attack power, spell power, armor and level, for mobs as well as you.
