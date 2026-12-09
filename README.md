# ForeverProtLogger

A WoW: Forever addon (`/fpl`) and Python companion scripts. Together they feed the Protection Paladin stat-weight model in `model/forever_prot_weights_model.py` from recorded game data instead of screenshots.

**Status (0.2.1):**
- **Phase 0 (API probe):** done (0.1.x). What the probe found is summarised below; the raw output is in `docs/probe/`.
- **Phase 1 (character snapshots)** and **Phase 3 (commands and export):** built in 0.2.0 and run through Zul'Farrak on 2026-12-09 (login and talent snapshots, 19 pulls, the probe; see below). The export popup and the bank scan haven't been tried in game yet.
- **Phase 2 (per-pull combat numbers):** these come from the game's own combat log file, through `scripts/parse_combatlog.py`, because Forever blocks the combat-log event for addons. The addon adds what the log can't give: real combat start and end, the buffs on you at the start, and checks of what is readable in combat. It also switches combat logging on in dungeons and raids.
- **Phase 4 (`fpl_export.py`):** next; a schema-2 SavedVariables file now exists.

## Layout

```
ForeverProtLogger/   the addon (ForeverProtLogger.lua, .toc)
scripts/             parse_combatlog.py, constants.yaml, deploy.ps1, requirements.txt; fpl_export.py later
docs/                addon-design.md (the 0.2.1 spec), parser-validation.md, prompt.md, probe/ (raw probe output)
tests/               Lua 5.1 mock of the Forever client and the addon tests
model/               stat-weight model and its docs (tracked, so changes show as diffs)
reference/           MidnightGatherLogger, for style only; not shipped
inputs/              generated JSON (gitignored)
```

## Install

1. Run `scripts\deploy.ps1`. It copies `ForeverProtLogger\` into `C:\Program Files (x86)\World of Warcraft\_forever_\Interface\AddOns\`. All paths are in `scripts/constants.yaml`.
2. The `.toc` declares `## Interface: 16001`, the same number other Forever addons use (client 1.60.1). If the game lists it as out of date, tick **Load out of date AddOns**.
3. `/reload` (or log in). Chat shows `FPL v0.2.1 loaded`, and about 8 seconds later `FPL snapshot #1 saved (login)`. After later updates, deploy again and `/reload`.

Everything the addon records stays in memory until you `/reload`, log out or disconnect. Only then does the game write `WTF/Account/<account>/SavedVariables/ForeverProtLogger.lua`. The chat line after each snapshot says so.

## Commands

| Command | What it does |
|---|---|
| `/fpl` | Status: version, snapshots and pulls stored, the last snapshot, autolog state, whether the game is logging combat now (or that its answer was unclear), and what isn't on disk yet (or that nothing is being saved; see the schema section) |
| `/fpl help` | List commands |
| `/fpl snapshot` | Take a snapshot now. If nothing changed since the last one, it says so and stores nothing |
| `/fpl snapshot force` | Store it even if nothing changed (reason `force`) |
| `/fpl pulls [n]` | One line for each of the last `n` pulls (default 5) |
| `/fpl keep <n>` | Keep the last `n` pulls (default 300); older ones are dropped at once |
| `/fpl export` | Copy popup with the latest snapshot as JSON |
| `/fpl export brief` | The same without tooltips, descriptions and the spellbook |
| `/fpl export pulls` | Copy popup with the stored pulls as JSON |
| `/fpl reset [snapshots\|pulls\|all]` | Delete recorded data after a Yes/No dialog: `snapshots` with the text archive, `pulls` with the buff descriptions, or `all` (the default), which also deletes the bank scan, probe output and error log. Settings stay, and snapshot and pull numbers keep counting up |
| `/fpl autolog [on\|off]` | Automatic combat logging in dungeons and raids (default on). No argument shows the state |
| `/fpl debug on\|off` | Debug mode: extra chat lines, and the diagnostic commands below |

Diagnostic commands, **debug mode only** (`/fpl debug on` first):

| Command | What it does |
|---|---|
| `/fpl probe` | API probe: what exists on this client, with sample returns, plus the recorder's state. Saved and shown in the copy popup |
| `/fpl probe show` | Reopen the last probe |
| `/fpl probe cleu` | Try to capture combat-log events. Forever forbids this, so expect an error popup; it is the test |
| `/fpl probe cleu stop` | Stop a capture and open the popup (if the game refused the capture, the popup shows the refusal) |
| `/fpl errors` | Errors the addon recorded (last 30) |

In the popup, click the text, press Ctrl+A, then Ctrl+C. Esc closes it. Export text is plain JSON with no `|` characters: links are left out, colour codes are removed, and any remaining `|` is written as `\u007c`. Probe text shows every `|` doubled (`||`) instead, so codes stay visible.

## What the addon records

### Snapshots

A snapshot is the character as the game shows it: sheet stats, buffs, talents, spellbook with tooltips, equipped items with tooltips, and the gear and consumables in your bags.

| When | Delay | `reason` |
|---|---|---|
| Login or `/reload` | 8 s after the loading screen | `login` |
| Level up | 3 s | `level` |
| Gear change | 2 s after the last change | `equipment` |
| Talent change | 2 s | `talents` |
| New spell or rank learned | 3 s | `spells` |
| `/fpl snapshot` | none | `manual` |
| `/fpl snapshot force` | none | `force` |

- Automatic triggers share one timer, so a level-up that also brings talent points gives one snapshot with reason `level+talents`.
- **Never in combat.** A trigger during combat waits until 2 s after combat ends. A retry that falls in combat waits too, and still replaces the snapshot it belongs to. A pull under way counts as combat even if the game's combat check says otherwise.
- **No duplicates.** A snapshot identical to the latest one is not stored. "Identical" ignores what changes by itself: time, buff time left, cooldowns, durability, sell prices, the vendor-refund timer, a weapon oil's or stone's time left, and consumable counts. It also ignores tooltip lines that say nothing about the character: the transmog appearance and equipment-manager sets. A changed buff, stat, talent, spell or item does count.
- **Incomplete data is retried.** If the game hasn't loaded an item's data yet, the snapshot is stored with `complete = false`, and the capture is retried every 3 s, up to 3 times. Each retry replaces it in place. A later snapshot that is identical but complete replaces it too.
- **Talent picks not yet applied** in the talent window are noted under `missing`, so such a snapshot is marked incomplete; the ranks are the applied ones. So is a spellbook the game wouldn't let the addon read whole (a skill line or slot unreadable).
- **Size:** the latest 20 snapshots are kept whole, and 200 in all (`settings.keep_full_snapshots`, `settings.keep_snapshots`). Older ones lose their tooltips, spellbook, bags, raw item links and unranked talent nodes, but keep stats, buffs, ranked talents and gear, so the history stays.
- **No text is lost.** Every distinct item and spell tooltip, talent description and buff text is also kept once in a text archive (`texts`), with the first and last snapshot that had it. Slimming a snapshot doesn't touch the archive. It holds up to 3000 texts of each kind (`settings.keep_texts`); past that, the texts seen longest ago go first.

### Pull windows

A pull runs from entering combat to leaving it. The addon stores its start and end (epoch seconds with milliseconds, lined up with the combat log's clock), zone, your level, the buffs on you at the start and which of them you cast, your target, whether you died, and whether the game was logging. Pulls hold spell IDs only: the first time a buff is seen out of combat, its name, rank, description and tooltip go into `buff_info`. Two seconds into each pull it also records which values are hidden in combat (health, mana, buffs, threat), so later versions know what they can sample. The last 300 pulls are kept. Nothing is printed per pull; when you leave an instance, one line says how many pulls were recorded there and how many since login aren't on disk yet.

### Bank

Opening the bank records the gear and consumables in it, 1 s after the bank opens and again when its contents change. Which containers are the bank on Forever is still assumed (see `layout_source`); the first bank visit will tell.

### Automatic combat logging

On entering a dungeon or raid, the addon checks twice, 3 s apart, that the game isn't logging, then calls `LoggingCombat(true)` and reads the state back. Other logging addons get to go first: on the Forever client this was built for, EllesmereUI, Archon Logger and the Aegis journal switch logging on in dungeons too, and when they have, the addon leaves it to them. An answer from `LoggingCombat()` that isn't a clean on or off (it happened right after a reload) is never acted on; the addon looks again a few times, 5 s apart. On leaving, it switches logging off, but only if it switched it on itself; logging you started with `/combatlog` is left alone. If the game refuses, the addon says so once and stops trying for the session. If advanced combat logging is off while the game is logging (whoever started it), it reminds you once; `parse_combatlog.py` needs it (System > Network > Advanced Combat Logging). `/fpl autolog off` leaves any logging running and hands it to you.

## SavedVariables schema 2

`ForeverProtLoggerDB` in `WTF/Account/<account>/SavedVariables/ForeverProtLogger.lua`. Sources are the game APIs the addon calls; **assumed** means the call exists in the retail API but hasn't yet been seen working on Forever. A value the game hides is stored as the string `"<secret>"`; an API the client lacks as `"<missing>"`.

**A file from a newer version is never changed.** If `schema_version` is higher than this addon's, it says so at login, records into memory only (keeping your settings), and saves nothing that session. Install the newer addon again to go on recording.

### Top level

| Field | Unit / type | Meaning |
|---|---|---|
| `schema_version` | int | 2 |
| `addon_version` | string | Addon version that last loaded this file |
| `migrated_from` | int | Schema the file was upgraded from, if it was |
| `debug` | bool | Debug mode |
| `settings.autolog` | bool | Automatic combat logging (default true) |
| `settings.keep_pulls` | count | Pulls kept (default 300) |
| `settings.keep_full_snapshots` | count | Snapshots kept whole (default 20, at least 1) |
| `settings.keep_snapshots` | count | Snapshots kept in all (default 200); the oldest go first |
| `settings.keep_texts` | count | Texts kept per kind in `texts` (default 3000) |
| `autolog_owned` | bool | Combat logging is on because this addon switched it on |
| `next_id.snapshot`, `next_id.pull` | int | Next record IDs |
| `snapshots` | array | Snapshots, oldest first |
| `pulls` | array | Pulls, oldest first |
| `texts` | table | Text archive, below |
| `buff_info` | map | Buff descriptions, below |
| `bank` | table | Latest bank scan, or absent |
| `errors` | array | Last 30 errors: `time` (epoch s), `date`, `where`, `msg`, `addon_version`, `schema_version` |
| `probe`, `probe_cleu` | table | Debug output: `{time, addon_version, schema_version, lines}` |

### Snapshot

| Field | Unit / type | Meaning |
|---|---|---|
| `id` | int | Snapshot number |
| `schema_version`, `addon_version` | | Versions that wrote it |
| `reason` | string | Trigger(s), joined with `+` (`login`, `level`, `equipment`, `talents`, `spells`, `manual`, `force`); `+retry` if a retry completed it |
| `time` | epoch s | `time()` |
| `date` | string | Local time, `YYYY-MM-DD HH:MM:SS` |
| `hash` | 16 hex | Hash of the parts that define the character (see Snapshots above) |
| `complete` | bool | Every part was read |
| `missing` | strings | What couldn't be read, and why |
| `api` | map | Which API variant produced each kind of tooltip, with counts |
| `slim` | bool | Trimmed to save space (absent otherwise) |
| `bank_seen` | epoch s | Time of the bank scan held in `bank`, if any |
| `header`, `stats`, `auras`, `talents`, `spellbook`, `equipped`, `bags` | | Below |

**`header`**

| Field | Unit / type | Source |
|---|---|---|
| `name`, `realm`, `guid` | string | `UnitName`, `GetRealmName` (`""` on Forever), `UnitGUID` |
| `level` | int | `UnitLevel` |
| `class`, `class_file`, `class_id` | | `UnitClass` |
| `race`, `faction` | string | `UnitRace`, `UnitFactionGroup` |
| `zone`, `subzone`, `map_id` | | `GetRealZoneText`, `GetSubZoneText`, `C_Map.GetBestMapForUnit` (nil inside Zul'Farrak) |
| `in_instance` | bool | `IsInInstance` |
| `instance` | table | In an instance only: `name`, `type`, `difficulty_id`, `difficulty_name`, `max_players`, `map_id` from `GetInstanceInfo` |
| `out_of_combat` | bool | Not `InCombatLockdown()` and not `UnitAffectingCombat("player")` |
| `health`, `health_max` | HP | `UnitHealth`, `UnitHealthMax`. Your health is hidden on Forever even out of combat (seen inside and outside a dungeon), so `health` is `"<secret>"` there |
| `full_health` | bool or `"unknown"` | `health >= health_max`; `"unknown"` if health is hidden |
| `mana_max` | mana | `UnitPowerMax("player", 0)` |
| `full_mana` | `"unknown"` | Current mana is hidden on Forever, even out of combat |
| `mounted`, `resting` | bool | `IsMounted`, `IsResting` |
| `build` | table | `GetBuildInfo`: `version`, `build`, `date`, `interface` |

**`stats`**: each value is the API's own return list, in the API's order. A single return is stored as a number; a nil inside a list as `"<nil>"`.

| Field | Returns (unit) | Probe values, 2026-12-08 |
|---|---|---|
| `UnitStat[1..5]` | Str, Agi, Sta, Int, Spi: `stat, effective, positive, negative` (points). **Positive includes gear as well as buffs**: `stat - positive - negative` is the value with no gear or buffs | Str `{147,147,69,0}` (Kings was the only stat buff) |
| `UnitArmor` | Four values on Forever: `base, effective, armor, bonus` (armor). `bonus` = effective − base, which was item armor, not buff armor | `{537,4273,4273,3736}` |
| `UnitDefenseSkill` | `base, modifier` (skill points); confirmed on Forever 2026-12-09. Whether the character sheet's defense is the sum isn't checked yet | `{234,30}` at level 47 |
| `UnitAttackPower` | `base, positive, negative` (AP) | `{412,0,0}` |
| `UnitDamage` | `min, max, offhand min, offhand max, positive, negative, percent` (damage) | `{80.91,102.91,0,0,0,0,1}` |
| `UnitAttackSpeed` | main-hand swing time (s) | 1.9 |
| `UnitHealthMax`, `UnitPowerMax` | HP, mana | 3956, 1949 |
| `GetDodgeChance`, `GetParryChance`, `GetBlockChance` | % | 5.63, 6.69, 5.76 |
| `GetShieldBlock` | block value (damage) | 58 |
| `GetCritChance` | melee crit % | 10.83 |
| `GetHitModifier`, `GetSpellHitModifier` | hit % from talents and effects (ratings are in `ratings`) | 3, 3 |
| `GetSpellCritChance[1..7]` | spell crit % per school (2 = Holy) | Holy 11.07 |
| `GetSpellBonusDamage[1..7]` | spell power per school | Holy 67 |
| `GetSpellBonusHealing` | healing power | 73 |
| `GetManaRegen` | `not casting, casting` (mana per second) | `{17.63,0.001}` |
| `GetExpertise`, `GetExpertisePercent` | expertise; % | `{0,0,0}` |
| `UnitResistance[1..7]` | school 0..6: `base, total, positive, negative` | |
| `ratings` | `{index, name, rating, bonus}` for each combat rating that isn't 0; `name` is the `CR_*` constant; `bonus` is % (`GetCombatRating`, `GetCombatRatingBonus`) | parry 15 → 1%; hit 15 → 1.5% |

**Buff-independent values** (what the model's `CHAR` wants) are the effective values minus the buffs you didn't cast yourself, using the aura list (`points`, tooltips) and the buff table in `scripts/constants.yaml`. The "positive" and "bonus" positions above can't be used for that, since they include gear.

**`auras`**: one record per buff, then per debuff, sorted by spell ID. Source: `C_UnitAuras.GetAuraDataByIndex`.

| Field | Unit / type | Meaning |
|---|---|---|
| `filter` | `HELPFUL` / `HARMFUL` | Buff or debuff |
| `spell_id`, `name`, `rank` | | Rank from `C_Spell.GetSpellSubtext` |
| `source` | unit token | Who cast it (`"player"` = you; absent for camp and area effects) |
| `mine` | bool | `source == "player"`: self-provided, so it counts as buff-independent |
| `from_player` | bool | `isFromPlayerOrPlayerPet` |
| `stacks` | count | |
| `duration` | s | Full duration; 0 = no expiry |
| `points` | list | The aura's effect values, when the client provides them |
| `desc` | string | `C_Spell.GetSpellDescription` |
| `tooltip` | lines | The buff's tooltip, see Tooltip lines |
| `v_index`, `v_remaining` (s), `v_expiration` (`GetTime` s), `v_instance` | | Change on their own, so not part of the hash |

**`talents`**: Forever has one talent tree for all three specs (tree 1100, 51 nodes), read through `C_ClassTalents` and `C_Traits`.

| Field | Meaning |
|---|---|
| `config_id`, `tree_ids`, `spec_index` | Active trait config, its trees, `C_SpecializationInfo.GetSpecialization()` |
| `unspent` | `GetNumUnspentTalents` |
| `points`, `summary` | Points spent; per tab, e.g. `0/25/12` |
| `tabs` | `{index, name, points, min_x, max_x}`. **Assumed:** a tab is a cluster of node x positions, named Holy, Protection, Retribution from left to right (`tab_source` says so). Python can recompute it from `x` |
| `nodes` | Every node (slimmed snapshots: ranked nodes only): `node_id`, `entry_id`, `definition_id`, `spell_id`, `name`, `rank`, `max_rank`, `x`, `y` (tree position), `tab`, `group_ids`, `type`, `visible`, `desc` (`C_Spell.GetSpellDescription`), `desc_rank` (`C_Traits.GetTraitDescription` at the current rank; assumed). `rank` is `currentRank`, else `activeRank`, else `ranksPurchased` |
| `nodes[].rank_raw` | Only when the node's rank fields disagree: `current`, `active`, `purchased`, `increased`, `entry` (the active entry's rank), as returned |
| `staged` | `C_Traits.ConfigHasStagedChanges`: talent picks waiting to be applied |
| `unnamed` | Nodes with no name (0 in probe 0.1.3) |
| `groups_raw` | `C_Traits.GetGroupDisplayInfoByTreeID` as returned (for working out tabs) |

**`spellbook`**: `tabs` = `{index, name, offset, count}`; `spells` = one record per spellbook slot (each rank is its own slot):

| Field | Unit / type | Source |
|---|---|---|
| `slot`, `tab` | | Spellbook position |
| `name`, `rank`, `spell_id`, `type`, `passive` | | `C_SpellBook.GetSpellBookItemName` / `GetSpellBookItemInfo` |
| `cost` | list of `{type, name, cost, min_cost}` (mana) | `C_Spell.GetSpellPowerCost` |
| `base_cd` | `cooldown, gcd` (ms) | `GetSpellBaseCooldown` |
| `v_cooldown` | `{start (GetTime s), duration (s)}` | `C_Spell.GetSpellCooldown`, at capture time |
| `tooltip` | lines | `C_TooltipInfo.GetSpellBookItem`. The numbers in it are parsed in Python, not here |

**Tooltip lines**: each line is `{l, r, c, v}`: left text, right text (if any), left colour as `rrggbb` (green set bonuses are active, grey ones aren't), and `v = true` if the line changes on its own (durability, sell price, cooldown or time left, the vendor-refund timer) or says nothing about the character ("Transmogrified to:" and the appearance's name, "Equipment Sets:"). A temporary weapon enchant such as "Brilliant Mana Oil (29 min)" keeps its name in `l` and moves the time left to `v_left`. `v` lines and `v_left` are not part of the hash. Colour codes are removed. Lines another addon adds to the game's tooltip (`ItemID`, `SpellID`, `IconID`) are dropped.

**Item records** (`equipped`, `bags.gear`, bank `gear`):

| Field | Unit / type | Source |
|---|---|---|
| `slot` | 1..19 | Equipped only (16 main hand, 17 off hand) |
| `bag`, `bag_slot`, `count` | | Bags and bank only |
| `link` | string | The raw item link. Stored for reference, never exported; dropped from slimmed snapshots |
| `item_string` | string | `item:279886:853:::::::46:1486::11:::::::` |
| `item_id`, `enchant_id`, `gem_ids`, `suffix_id`, `unique_id`, `link_level`, `spec_id`, `context`, `bonus_ids` | | Fields of the item string |
| `name`, `quality`, `item_level`, `req_level`, `class`, `subclass`, `class_id`, `subclass_id`, `max_stack`, `equip_loc`, `icon`, `sell_price` (copper), `bind_type`, `expansion`, `set_id` | | `C_Item.GetItemInfo` |
| `detailed_ilvl` | item level | `C_Item.GetDetailedItemLevelInfo` |
| `stats` | map | `C_Item.GetItemStats`, e.g. `STAMINA = 5`. Shield block is **not** in it; it is in the tooltip ("21 Block") |
| `tooltip` | lines | `C_TooltipInfo.GetInventoryItem` (equipped) or `GetBagItem`. Includes enchants and set bonuses |
| `v_durability` | `{cur, max}` | `GetInventoryItemDurability`, equipped only |

**`bags`**: `scanned` = `{bag, slots, kind}` per bag read (backpack 0, bags 1–4, reagent bag 5); `gear` = item records for weapons and armor (not bags or quivers); `consumables` = `{item_id, name, count, subclass_id, subclass, use}` summed over all stacks, where `use` is the tooltip's first `Use:` line. Grey (junk) items are skipped.

### Bank scan (`bank`)

`time` (epoch s), `date`, `addon_version`, `schema_version`, `containers` (`{bag, slots, kind}`), `gear`, `consumables`, `missing`, `layout_source`. Containers: every `Enum.BagIndex` entry with "bank" in its name and slots in it (Forever lists `CharacterBankTab_1..9` = 6–14 and `AccountBankTab_1..9` = 15–23), plus `BANK_CONTAINER` if the client defines it.

### Pull

| Field | Unit / type | Meaning |
|---|---|---|
| `id` | int | Pull number |
| `schema_version`, `addon_version` | | |
| `start`, `stop` | epoch s, 3 decimals | Entering and leaving combat (`PLAYER_REGEN_DISABLED` / `_ENABLED`) |
| `duration` | s | From `GetTime()` |
| `clock` | string | `anchored`: start and stop are good to the millisecond, within `clock_err`. `coarse`: whole seconds (the clock wasn't anchored yet) |
| `clock_err` | s | Anchored only: the most the anchor can be off (half the length of the frame in which `time()` ticked; at most 0.125) |
| `date` | string | Local time of the start |
| `zone`, `subzone`, `in_instance`, `instance` | | As in the snapshot header. If the game hides `IsInInstance` in combat, `in_instance` is the last state read out of combat |
| `level` | int | Your level |
| `logging` | bool | The game was writing the combat log at the start. Left out when `LoggingCombat()` gave no clean on or off |
| `advanced` | string | Logging only: the `advancedCombatLogging` CVar, `"1"` = on |
| `buffs` | spell IDs | Buffs on you at the start |
| `buffs_mine` | spell IDs | The ones of those you cast (`sourceUnit == "player"`) |
| `buffs_source` | `live` / `cache` | Read at the start, or (if hidden in combat) the last lists read out of combat |
| `target` | `{name, level}` | Your target at the start, if any. Inside Forever's dungeons the name is usually `"<secret>"` (hidden in combat); the parser has the names from the log |
| `died` | bool | You died during the pull |
| `diag` | table | 2 s in. `secrets` = whether health, mana, a buff's spell ID and threat were hidden (`true`/`false`); for the buff, `"nil"` (no record came back), `"secret record"` or `"error: …"` instead, and for threat `"no target"` or `"no values"`. `threat` = `UnitDetailedThreatSituation(player, target)` as returned: `isTanking, status, scaled %, raw %, threat value`. `restricted` = `{enum, <type> = {active, state}}`: the `Enum` table's name, and per restriction type `IsAddOnRestrictionActive` and `GetAddOnRestrictionState` (only if one `Enum` table of types is found: the one whose name contains `Restrict`, or of several the one ending in `Type`; Forever's isn't known yet, so it is usually absent). `logging` = `{start, at_2s}`, what `LoggingCombat()` answered (`true`, `false`, `"nil"`, `"<secret>"` or `"<error: …>"`) |

### Text archive (`texts`)

Four maps, `item`, `spell`, `talent` and `aura`. Each key is the thing's ID, `#`, and the first 8 hex digits of a hash of the text, so a text that changes (a spell's mana cost after a level, a talent at a new rank) gets a second entry:

| Kind | Key | Fields |
|---|---|---|
| `item` | item string | `item_string`, `name`, `lines` |
| `spell` | spell ID | `spell_id`, `name`, `rank`, `lines` |
| `talent` | `entry_id:rank` | `entry_id`, `spell_id`, `name`, `rank`, `desc`, `desc_rank` |
| `aura` | spell ID | `spell_id`, `name`, `rank`, `desc`, `lines` |

Every entry also has `first` and `last` (snapshot IDs) and `first_time`, `last_time` (epoch s). `lines` are tooltip lines without the `v` lines and `v_left`.

### Buff descriptions (`buff_info`)

Spell ID → `{name, rank, desc, tooltip, first}`: `C_Spell.GetSpellInfo`, `GetSpellSubtext` and `GetSpellDescription`, the buff's tooltip lines (without `v` lines), and the local time it was first seen. Filled out of combat, once per spell ID, for every buff that appears on you.

## Provenance

Code comments mark every API use **confirmed on Forever** (seen working in a probe, with the date) or **assumed**. `docs/addon-design.md` lists both groups. Each assumed call runs under `pcall`, so a missing one leaves a gap in `missing` or `api` and never an error. The debug probe (`/fpl probe`) calls each assumed API once, so one probe run settles them.

## What 0.2.0 found in Zul'Farrak (2026-12-09, level 47)

19 pulls and 3 snapshots, no errors and no blocked calls. Raw output: `docs/probe/probe-0.2.0.txt`.

- **Pull windows match the log.** `parse_combatlog.py` finds the same pulls: the addon's start is 0.5–1.1 s before the first hit (once 21 ms after it, within a frame), its end 0.5–4 s after the last hit.
- **Buffs at the start** were read live in 18 pulls; one used the list read before combat.
- **Hidden even out of combat:** your health (in Zul'Farrak and in Tanaris after it) and mana. **Hidden in combat:** unit names (your target, nameplates). Reading a buff 2 s in failed: no record or an error (0.2.0 didn't say which; 0.2.1 does).
- **Readable in combat:** threat. `UnitDetailedThreatSituation(player, target)` returns plain values, e.g. `true, 3, 100, 255, 1099`; the threat value was between 0 and 2601 two seconds in.
- **`UnitDefenseSkill`** works: 234 base, 30 modifier.
- **Most of what 0.2.0 assumed works** (the design doc's "Confirmed by 0.2.0" list). `GetRealmName()` returns an empty string. Not seen yet: the addon switching logging on itself (other addons always had), the bank layout, a debuff's tooltip.
- **`C_RestrictedActions.IsAddOnRestrictionActive`** needs a restriction type; called without one it raises.
- **Tooltip data** from `C_TooltipInfo` carries the game's plural codes unresolved (`1 |4hour:hrs;`, `56 |4minute:minutes; remaining`); the game's own tooltip shows them resolved. 0.2.1 resolves them before storing.
- **`LoggingCombat()`** didn't answer "on" at the first pull after a reload, although the log file was being written (the pull started 4 s after logging restarted). What it answered wasn't kept: an unclear answer and a clean "off" both fit. 0.2.1 records the answer (`diag.logging`), leaves `logging` out of a pull when it isn't a clean on or off, and never acts on such an answer.

## What the probe found on Forever (2026-12-08, client 1.60.1, Interface 16001)

The client presents as Classic (`WOW_PROJECT_ID` 18, expansion level 0) but runs Blizzard's 12.x engine, with its restrictions on addons. Raw output: `docs/probe/probe-0.1.2.txt` and `probe-0.1.3.txt`.

**Works:**
- **Stats:** `UnitStat` (with the buff split), `UnitArmor`, `UnitAttackPower`, `UnitDamage`, `UnitAttackSpeed`, `UnitHealthMax`, `UnitPowerMax`, dodge, parry, block, `GetShieldBlock` (58), melee and spell crit, hit modifiers, spell power and healing, `GetManaRegen`, `UnitResistance`.
- **Combat ratings exist:** parry rating 15 gives +1% parry, and hit rating 15 gives +1.5% melee and spell hit. Expertise reads 0.
- **Talents:** through the new trait API. `C_ClassTalents.GetActiveConfigID()` gives config 268209, with one tree (1100) of 51 nodes. Node → entry → definition → spell gives every talent's name and rank: 37 points in 14 talents, Protection 25 and Retribution 12. The legacy talent API is missing.
- **Spells and items:** `C_SpellBook` (4 skill lines, 103 slots), `C_Spell.GetSpellInfo` / `GetSpellSubtext` (the rank) / `GetSpellPowerCost` / `GetSpellCooldown` / `GetSpellDescription`, `C_Item.GetItemInfo` / `GetItemStats` / `GetDetailedItemLevelInfo`, and `C_Container`. The legacy globals are all missing.
- **Tooltips:** `C_TooltipInfo.GetSpellBookItem`, `GetSpellByID` and `GetInventoryItem` return clean lines. Holy Shield rank 1: "Increases chance to block by 30% for 10 sec, and deals 66 Holy damage for each attack blocked…". The shield's "21 Block" appears only in its tooltip, not in `GetItemStats`. The game's own tooltip gets extra `SpellID`/`ItemID`/`IconID` lines from another addon.
- **Auras:** `C_UnitAuras.GetAuraDataByIndex` returns the spell ID, `sourceUnit` (`"player"` for your own buffs, nil for the campfire) and the full aura record.
- **Bags:** `Enum.BagIndex` (backpack 0, bags 1–4, reagent bag 5, character bank tabs 6–14, account bank tabs 15–23, keyring −1).
- **Combat logging:** `LoggingCombat()` can be read, and setting it to the state it already has is allowed. Whether an addon may switch it on isn't settled: in Zul'Farrak other logging addons had switched it on before FPL looked.

**Restricted or missing:**
- `COMBAT_LOG_EVENT_UNFILTERED` is protected (`ADDON_ACTION_FORBIDDEN`), and `CombatLogGetCurrentEventInfo` is missing.
- `UnitPower(player, 0)` is a hidden (secret) value even out of combat (`C_Secrets.ShouldUnitPowerBeSecret` says so).
- `UnitDefense`, the legacy talent API (`GetNumTalentTabs`, `GetTalentInfo`) and the `LEARNED_SPELL_IN_TAB` event are missing.
- Item links use a new colour code, `|cnIQ3:`, which the addon removes.

**The native combat log is complete:** `WoWCombatLog-*.txt` is written with `ADVANCED_LOG_ENABLED`. Damage, heal, energize and cast lines carry an advanced block for one unit: current and max health and mana, attack power, spell power, armor, the mana cost of a cast, and a last field that is the level for NPCs. For you that last field reads 39 at level 46, so it isn't your level (perhaps item level). Which unit the block describes depends on the event; see `scripts/constants.yaml`.

## Combat log parser

Setup, once:

```powershell
cd C:\CharacterExport
python -m venv .venv
.venv\Scripts\python -m pip install -r scripts\requirements.txt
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

**What the log can't supply:** threat, auras applied before the file starts, your level, tooltips, talents and gear. Those come from the addon.

## Tests

`tests/` holds a Lua 5.1 mock of the Forever client, built from the probe output, and tests that run the addon in it (load, schema upgrade, snapshots and dedupe, combat queueing, retries, export, secret values, autolog, pulls, reset, the probe, and what 0.2.0 showed on the client). Run them from the repo root:

```powershell
.venv\Scripts\python -m pip install -r tests\requirements-test.txt
.venv\Scripts\python -m unittest discover -s tests -v
```
