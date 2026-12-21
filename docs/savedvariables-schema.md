# SavedVariables schema (version 2)

What `ForeverProtLoggerDB` holds, field by field. The [README](user-guide.md#what-the-addon-records) says when each record is taken.

`ForeverProtLoggerDB` in `WTF/Account/<account>/SavedVariables/ForeverProtLogger.lua`. Sources are the game APIs the addon calls; **assumed** means the call exists in the retail API but hasn't yet been seen working on Forever. A value the game hides is stored as the string `"<secret>"`; an API the client lacks as `"<missing>"`.

A file from a newer version is never changed. If `schema_version` is higher than this addon's, it says so at login, records into memory only (keeping your settings), and saves nothing that session. Install the newer addon again to go on recording.

### Top level

| Field | Unit / type | Meaning |
|---|---|---|
| `schema_version` | int | 3 (snapshot sections may be `{same_as = id}`; schema 2 files are read and upgraded) |
| `addon_version` | string | Addon version that last loaded this file |
| `migrated_from` | int | Schema the file was upgraded from, if it was |
| `debug` | bool | Debug mode |
| `settings.autolog` | boolean or `"instance"` | `true` requests all-zone logging, `"instance"` limits it to dungeons and raids, and `false` leaves native logging under manual control. |
| `settings.keep_pulls` | count | Pulls kept (default 300) |
| `settings.keep_full_snapshots` | count | Snapshots kept whole (default 3, at least 1; a saved 20, the old default, becomes 3). With gear scores installed, a snapshot newer than the one they were built from stays whole until the PC has archived it, up to 20 whole |
| `settings.keep_snapshots` | count | Snapshots kept in all (default 30; a saved 200, the old default, becomes 30); the oldest go first, and the PC keeps every snapshot it read (`pipeline/snapshot_archive.py`) |
| `settings.keep_texts` | count | Texts kept per kind in `texts` (default 3000) |
| `settings.threat` | bool | Threat samples in pulls (default true) |
| `settings.threat_max_samples` | count | Samples kept per pull (default 600) |
| `settings.keep_threat_pulls` | count | Pulls that keep their samples (default 100); older pulls lose only `threat` |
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
| `spell_ids` | string | Comma-separated numeric IDs from the original spellbook when trimmed. Missing on older saves and when no book was available. An empty string means no numeric IDs were read. |
| `bank_seen` | epoch s | Time of the bank scan held in `bank`, if any |
| `header`, `stats`, `auras`, `talents`, `spellbook`, `equipped`, `bags` | | Below |

#### `header`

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

#### `stats`

Each value is the API's own return list, in the API's order. A single return is stored as a number; a nil inside a list as `"<nil>"`.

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

Buff-independent values (what the model's `CHAR` wants) are the effective values minus the buffs you didn't cast yourself, using the aura list (`points`, tooltips) and the buff table in `config/constants.yaml`. The "positive" and "bonus" positions above can't be used for that, since they include gear.

#### `auras`

One record per buff, then per debuff, sorted by spell ID. Source: `C_UnitAuras.GetAuraDataByIndex`.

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

#### `talents`

Forever has one talent tree for all three specs (tree 1100, 51 nodes), read through `C_ClassTalents` and `C_Traits`.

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

#### `spellbook`

`tabs` = `{index, name, offset, count}`; `spells` = one record per spellbook slot (each rank is its own slot):

| Field | Unit / type | Source |
|---|---|---|
| `slot`, `tab` | | Spellbook position |
| `name`, `rank`, `spell_id`, `type`, `passive` | | `C_SpellBook.GetSpellBookItemName` / `GetSpellBookItemInfo` |
| `cost` | list of `{type, name, cost, min_cost}` (mana) | `C_Spell.GetSpellPowerCost` |
| `base_cd` | `cooldown, gcd` (ms) | `GetSpellBaseCooldown` |
| `v_cooldown` | `{start (GetTime s), duration (s)}` | `C_Spell.GetSpellCooldown`, at capture time |
| `tooltip` | lines | `C_TooltipInfo.GetSpellBookItem`. The numbers in it are parsed in Python, not here |

#### Tooltip lines

Each line is `{l, r, c, v}`: left text, right text (if any), left colour as `rrggbb` (green set bonuses are active, grey ones aren't), and `v = true` if the line changes on its own (durability, sell price, cooldown or time left, the vendor-refund timer) or says nothing about the character ("Transmogrified to:" and the appearance's name, "Equipment Sets:"). A temporary weapon enchant such as "Brilliant Mana Oil (29 min)" keeps its name in `l` and moves the time left to `v_left`. `v` lines and `v_left` are not part of the hash. Colour codes are removed. Lines another addon adds to the game's tooltip (`ItemID`, `SpellID`, `IconID`) are dropped.

#### Item records

Item records in `equipped`, `bags.gear` and the bank's `gear` have these fields:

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

#### `bags`

`scanned` = `{bag, slots, kind}` per bag read (backpack 0, bags 1–4, reagent bag 5); `gear` = item records for weapons and armor (not bags or quivers); `consumables` = `{item_id, name, count, subclass_id, subclass, use}` summed over all stacks, where `use` is the tooltip's first `Use:` line. Grey (junk) items are skipped.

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
| `buffs_source` | `live` / `cache` / `unknown` | The pull-start aura list, the last out-of-combat list, or neither. An unknown list cannot establish that a buff was absent. |
| `holy_sp`, `holy_sp_source`, `holy_sp_age_s` | points, source, seconds | Holy spell power at combat entry. A cached reading includes its age. These fields are absent when no reading was available and in pulls before 0.3.1. |
| `buffs_age_s` | seconds | Age of a cached starting buff list in 0.3.2 and later. An empty list with an age records a successful scan that found no buffs. |
| `target` | `{name, level}` | Your target at the start, if any. Inside Forever's dungeons the name is usually `"<secret>"` (hidden in combat); the parser has the names from the log |
| `creature_types` | table or absent | Full creature or vehicle GUID to the localized `UnitCreatureType` string. Read at combat entry and on target change. A conflicting type for the same GUID leaves `false`. Missing, hidden or failed reads add nothing. Up to 40 distinct targets per pull. |
| `creature_types_capped` | boolean or absent | A further distinct type observation did not fit. |
| `died` | bool | You died during the pull |
| `threat` | table | 0.3.0, while `settings.threat` is on. `reads` (calls made), `stored` (samples kept: changes only), `stop` (`cap`, `secret`, `error: …` or `off` if sampling ended before the pull did). `samples`: `"t tanking status scaled raw value target;…"`, where `t` is seconds since the start (3 decimals; the sample's epoch time is `start + t`), the next five are `UnitDetailedThreatSituation(player, target)`'s returns in its order (`tanking` 1 or 0, numbers to 2 decimals), and `target` is the target serial; `"t - target"` means no values (no target or no threat list). `targets`: `"serial t guid level;…"`, serial 0 being the target at the start; `guid` is `<secret>` if the game hid it, `-` with no target |
| `recovery` | table | The gap after this pull, written by `Recovery.lua`. Times are seconds after the pull ended. `v` (1), `why` (`pull`: the next pull began; `cap`: 600 s passed; `left`: a loading screen, `/reload` or logout; `dead`; `open`: the session ended without closing it), `ended` (when recording stopped). `moves`: `"t 1;t 0;…"`, `PLAYER_STARTED_MOVING` (1) and `PLAYER_STOPPED_MOVING` (0) changes, up to 80; `moving_at_open` (`IsPlayerMoving()`, absent when unreadable), `moving_s`, `still_s` (seconds of the gap in each state; a part whose state is unknown counts in neither). `auras`: `"member spell kind start length end how points;…"` for each drink, food, Well Fed, Cannibalize or Innervate aura (`member` 0 = you, 1 to 4 = the `party` entry; `kind` `drink`, `food`, `both`, `fed`, `cannibalize`, `innervate`; `start` = `expirationTime - duration` when readable, else when first seen, and may be before 0 for one already running; `how` `finished` (ran its length), `moved` (you started moving), `stopped` (ended early otherwise: stood up, cast, cancelled), `combat`, `left`, `cap`, `dead`; `?` = unread), up to 24. `ticks`: times of your `UNIT_POWER_FREQUENT` updates while a drink was on you, up to 120 (updates, not necessarily drink ticks; the pipeline keeps these records in `recovery-archive.json.xz` after the pull leaves the save); `power_events`: all of them in the gap. `ladder`: the distinct mana costs in your spellbook, cheapest first (at most 48); `mana`: `"t rung;…"`, the number of those costs `C_Spell.IsSpellUsable` said you could pay, each time it changed (0: not the cheapest); your mana was at least `ladder[rung]`. `party`: `"guid role class max_mana;…"` for party1 to party4 at the gap's start. `reads`: counts of plain and hidden aura reads, hidden ladder answers, full ladder checks and non-monotone answers in them (`ladder_bad`), movement events, and `*_capped` flags |
| `diag` | table | 2 s in. `secrets` = whether health, mana, a buff's spell ID and threat were hidden (`true`/`false`); for the buff, `"nil"` (no record came back), `"secret record"` or `"error: …"` instead, and for threat `"no target"` or `"no values"`. `threat` = `UnitDetailedThreatSituation(player, target)` as returned: `isTanking, status, scaled %, raw %, threat value`. `restricted` = `{enum, <type> = {active, state}}`: the `Enum` table's name, and per restriction type `IsAddOnRestrictionActive` and `GetAddOnRestrictionState` (only if one `Enum` table of types is found: the one whose name contains `Restrict`, or of several the one ending in `Type`; Forever's isn't known yet, so it is usually absent). `logging` = `{start, at_2s}`, what `LoggingCombat()` answered (`true`, `false`, `"nil"`, `"<secret>"` or `"<error: …>"`) |

### Text archive (`texts`)

Four maps, `item`, `spell`, `talent` and `aura`. Each key is the thing's ID, `#`, and the first 8 hex digits of a hash of the text, so a text that changes (a spell's mana cost after a level, a talent at a new rank) gets a second entry:

| Kind | Key | Fields |
|---|---|---|
| `item` | item string | `item_string`, `name`, `lines` |
| `spell` | spell ID | `spell_id`, `name`, `rank`, `lines` |
| `talent` | `entry_id:rank` | `entry_id`, `spell_id`, `name`, `rank`, `desc`, `desc_rank` |
| `aura` | spell ID | `spell_id`, `name`, `rank`, `desc`, `lines` |

Entries last seen at or before the snapshot the installed gear scores were built from are dropped when those scores
carry `texts_archived = true`; the PC keeps them in `text-archive.json.xz` beside its save copy
(`pipeline/snapshot_archive.py`) and `fpl_sv.load_sv` adds them back.

Every entry also has `first` and `last` (snapshot IDs) and `first_time`, `last_time` (epoch s). `lines` are tooltip lines without the `v` lines and `v_left`.

### Buff descriptions (`buff_info`)

Spell ID → `{name, rank, desc, tooltip, first}`: `C_Spell.GetSpellInfo`, `GetSpellSubtext` and `GetSpellDescription`, the buff's tooltip lines (without `v` lines), and the local time it was first seen. Filled out of combat, once per spell ID, for every buff that appears on you.

## Provenance

Code comments mark every API use **confirmed on Forever** (seen working in a probe, with the date) or **assumed**. `docs/addon-design.md` lists both groups. Each assumed call runs under `pcall`, so a missing one leaves a gap in `missing` or `api` and never an error. The debug probe (`/fpl probe`) calls each assumed API once, so one probe run settles them.
