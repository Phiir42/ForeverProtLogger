# ForeverProtLogger

A WoW: Forever addon (`/fpl`) and a Python companion script. Together they feed the Protection Paladin stat-weight model in `model/forever_prot_weights_model.py` from recorded game data instead of screenshots.

**Status:**
- **Phase 0 (API probe):** the addon checks which APIs exist on the Forever client. A final probe round (v0.1.3) is waiting to be run in game.
- **Per-pull combat summaries** come from the game's own combat log file, through `scripts/parse_combatlog.py`, not from the addon: Forever blocks the combat-log event for addons. The parser works and reproduces the doc's log numbers (see `docs/parser-validation.md`).
- **Still to build:** character snapshots (Phase 1), export commands (Phase 3) and `fpl_export.py` (Phase 4).

## Layout

```
ForeverProtLogger/   the addon (ForeverProtLogger.lua, .toc)
scripts/             parse_combatlog.py, constants.yaml, deploy.ps1, requirements.txt; fpl_export.py later
docs/                parser-validation.md: parser vs the stat-weight doc
model/               stat-weight model and its docs (tracked, so changes show as diffs)
reference/           MidnightGatherLogger, for style only; not shipped
inputs/              generated JSON (gitignored)
```

## Install

1. Run `scripts\deploy.ps1`. It copies `ForeverProtLogger\` into `C:\Program Files (x86)\World of Warcraft\_forever_\Interface\AddOns\`. All paths are in `scripts/constants.yaml`.
2. The `.toc` declares `## Interface: 16001`, the same number other Forever addons use (client 1.60.1). If the game lists it as out of date, tick **Load out of date AddOns**.
3. `/reload` (or log in). Chat shows `FPL v0.1.3 loaded`. If it doesn't appear in the AddOns list, restart the client. After later updates, deploy again and `/reload`.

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

**The native combat log is complete:** `WoWCombatLog-*.txt` is written with `ADVANCED_LOG_ENABLED`. Damage, heal, energize and cast lines carry an advanced block for one unit: current and max health and mana, attack power, spell power, armor, the mana cost of a cast, and a last field that is the level for NPCs. For you that last field reads 39 at level 46, so it isn't your level (perhaps item level). Which unit the block describes depends on the event; see `scripts/constants.yaml`.

## Combat log parser

Setup, once:

```powershell
cd C:\CharacterExport
python -m venv .venv
.venv\Scripts\python -m pip install -r scriptsequirements.txt
```

Run:

```powershell
.venv\Scripts\python scripts\parse_combatlog.py "C:\Program Files (x86)\World of Warcraft\_forever_\Logs\WoWCombatLog-120626_202402.txt" --zone "Krol'dok Stronghold" --summary
```

| Flag | Meaning |
|---|---|
| `--since`, `--until` | Only pulls starting in this window, e.g. `2026-12-06T23:15` |
| `--zone` | Only pulls in this zone (`--zones` lists them) |
| `--min-mobs` | Only pulls with at least this many attackers |
| `--gap` | Seconds without a hostile exchange that end a pull (default 5, in `constants.yaml`) |
| `--gap-sensitivity` | Pull counts and lengths for several gaps |
| `--summary` | Print the model's LOG inputs over the selected pulls |
| `--out`, `--no-write` | Where to write the pull records (default `inputs/pulls_<log>.json`) |

### Pull record (schema 1)

One JSON object per pull, in `inputs/pulls_<log>.json` under `pulls`:

| Field | Meaning |
|---|---|
| `start`, `t_start`, `t_end`, `duration_s` | Local start time; seconds from the start of the log; length. A pull is a run of hostile exchanges involving you with no gap longer than `gap_s`. |
| `zone`, `encounter` | From `ZONE_CHANGE` and `ENCOUNTER_START` |
| `mana` | `max`, `start` (your last logged mana before the pull, with `start_age_s`), `first_cast` (mana on your first cast, before its cost), `end`, `min`, `below_low_s` (seconds below 15%) |
| `health` | `max`, `start`, `min`, `died` |
| `me_at_start` | Your HP, AP, spell power, armor and mana from the log's advanced block |
| `buffs_at_start` | Auras on you at the start. Auras applied before the log file started are missing. |
| `attackers` | GUID → name, NPC ID, level, armor, swings and specials aimed at you |
| `incoming_melee` | Outcome counts (miss, dodge, parry, block_full, block_partial, crit, crush, hit, absorb_full) split by state: `none`, `hs` (Holy Shield), `redoubt`, `both` |
| `incoming_landed` | One row per landed swing: amount, unmitigated base, blocked, absorbed, state, outcome |
| `incoming_swing_times` | Seconds into the pull of every swing at you |
| `incoming_spells` | Spell ID → name, school, hits, crits, damage, base, blocked, absorbed, resisted, partial blocks, misses |
| `outgoing_white` | Your melee swing outcomes, damage, amounts by outcome; `disarmed` counts swings while disarmed (left out) |
| `abilities` | Ability name → IDs, hits, crits, damage, misses, and `by_sp` buckets keyed `"<spell power>|jc or -"` (Judgement of the Crusader on the target) holding n, sum and sum of squares of the base amount |
| `casts` | Ability name → IDs, casts, total mana cost, cast times |
| `consecration_ticks` | Ticks and targets hit per tick |
| `extra_attacks` | Reckoning extra attacks |
| `mana_gains` | Spell → procs, mana, overheal-style excess |
| `regen` | Seconds and mana gained inside and outside the five-second rule, from intervals with no cast or energize |
| `out5_s`, `spends` | Seconds outside the five-second rule; times of your mana spends |
| `before` | Gap since the previous pull, seconds of drinking or Cannibalize in it, mana at the previous end and at this start |

**What the log can't supply:** threat, auras applied before the file starts, your level (use the addon's snapshot), tooltips, talents and gear. Those come from the addon.
