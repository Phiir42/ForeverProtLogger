# Calibrations, history and enemies

Fits from the logs, the dungeon history, enemy kinds and health, projected dungeons, healing received and the replays of older pulls. The [PC tools index](../pc-tools.md) lists every page.

## Wisdom calibration (`wisdom_calibration.py`)

Run `.\.venv\Scripts\python.exe pipeline\wisdom_calibration.py` to refresh manually. The watcher checks for new or changed native logs after a quiet interval and runs calibration before rebuilding tables on a character save. A log change alone updates calibration without installing tables. The watcher keeps session counts in `inputs/auto/wisdom.json` for the configured character. It replaces a growing session, prefers the current log over an archived copy, and retains counts when a session leaves the archive. File size and modification time identify changes.

Open `inputs/auto/wisdom-validation.md` to check predictions. Each session is evaluated using only earlier session counts. This is a historical backtest when logs are first imported. The aggregate table shows nominal Wilson intervals for the observed success fraction. The warning rule uses predictive variance including uncertainty in the fitted probability. It cannot detect every change to the game rules. Each dated row compares predictions with observed successes and gross mana on isolated opportunities. A success may have several returns. The totals exclude collisions, misses and events without a matching aura. A session's sole main-hand ID in boss records is a proxy for the weapon in use.

The starting assumptions are 15 procs per minute for Seal and 50% for Judgement, based on [Classic player research](https://github.com/AskalonDev/classic-paladin-tank/wiki/Mana-Regeneration). These are provisional on Forever. Seal uses unhasted weapon speed times 15/60, capped at 100%. Unknown speeds use 50%. Haste affects swing frequency independently.

Each effect and trigger starts with 20 prior trials. The fit adds the observed successes and trials for the matching rank and weapon, plus up to 20 trials at the pooled rate from other eligible combinations. Seal pools ranks only on the same weapon because its expected probability depends on weapon speed. Judgement pools across weapons as well. Unknown ranks and weapons contribute only to the capped pool. Repeated Fury judgement returns use a separate mean with five single returns as prior. No Wisdom cooldown is assumed. The generic proc rules also support a shared cooldown for effects that have one.

The accuracy table includes only opportunities with relevant evidence from an earlier session. It compares the starting probability, the fitted probability and a fit starting at 50% on the same history. Each Brier score averages squared probability errors over individual opportunities. Lower scores indicate smaller errors. The comparison does not automatically change the model. An attack with both effects active counts once for each effect. Multiple mana returns from one effect count as one success.

**Gear and Wisdom** reruns the five strategies for each supported single swap at 50% starting mana over 60 seconds against a single target. It uses the same item stat changes, weapon damage, speed and set adjustments as the inventory comparison. It also holds the Wisdom opener constant for a direct comparison of gross mana, ending mana, casts and threat. The regular tooltip score keeps its own survival and threat objective.

## Defensive and item effects (`defense_calibration.py`)

Run `.\.venv\Scripts\python.exe pipeline\defense_calibration.py` to refresh manually. The watcher also checks these effects when it checks Wisdom. The character's session counts are in `inputs/auto/defense.json`. A changed log replaces that session. The report in `inputs/auto/defense-validation.md` compares later event counts with rates from earlier sessions. The cache retains sessions that leave the archive.

After 30 eligible attacks at the matching rank, exports blend observed Reckoning and rank-five Redoubt rates with 20 prior trials. Guaranteed effects retain their tooltip values. Shield Specialization checks the gross refund separately from timing. Satchel of Potions uses mean net health and gross mana per known outcome after 20 outcomes.

## Dungeon history (`dungeon_history.py`)

Run `.\.venv\Scripts\python.exe pipeline\dungeon_history.py` to rebuild the local reports manually. The watcher checks the archive after character saves and when changed native files stop growing. It reuses sessions by timestamp, size, modification time and known zone names. Current logs take precedence over archived copies. The character-specific `inputs/auto/dungeon-history.json` keeps parsed sessions when files leave the archive. A growing file replaces its session. The first scan takes longer than subsequent checks.

`inputs/auto/accuracy.md` compares each pull with medians from preceding pulls with the same zone and boss name or attacker band. A zone qualifies from a saved party or raid instance or a native boss encounter. A pull needs an attacker and the configured minimum duration. The comparison spans character levels and equipment. Duration and damage are per pull. Ending mana uses the earlier median fraction of the pool spent and requires a starting reading at most one second old. Target threat uses the longest nondecreasing stretch of at least three seconds on one recorded target. The dashboard separates these historical baselines from Wisdom and defensive proc forecasts and the live advisor's paired observations. A blank error means there were no usable pairs.

`inputs/auto/enemy-profiles.md` and `enemy-profiles.json` group observations by zone and NPC ID. Mean incoming damage includes encounters with zero damage from that enemy. Lifetime starts at first contact and needs a recorded death or a successful encounter end matching the boss name. The companion counts include repeated members of a pack. School totals compare actual damage dealt with partial resists. Full resists are counted separately by spell. Neither provides an exact resistance stat.

## Enemy kinds (`enemy_profiles.py`)

The swing school comes from damaging swings of the same creature ID. Missed attempts have no
school field. The event simulator treats unknown or conflicting schools as physical. See the
[elemental swing comparison](../archive/validation/2026-12-15.md#elemental-swings-15-december-2026).

Run `.\.venv\Scripts\python.exe pipeline\enemy_profiles.py` to rebuild `inputs/auto/enemy-kinds.json` and `enemy-kinds.md` by hand; the watcher runs it after the dungeon history. It reads every current and archived combat log, keeps what it read per file in `inputs/auto/enemy-scan.json` and reads a file again only when its size or modification time changes. Each kind of enemy (NPC ID) gets its hit before armor relative to the level curve, spread, seconds between swings, swings at you per second of contact, spell damage per second by school, lifetime and health, each shrunk toward the pooled value by its sample. The report also gives the held-out check: each log predicted from the others. Evidence: [parser validation](../archive/validation/2026-12-14.md#enemy-kinds-by-npc-id-14-december-2026).


## Projected dungeons (`upcoming_dungeons.py`)

The gear scores, the gear plan and the ability orders add pulls for dungeons you have not recorded. Each is one of your recorded pulls from the highest-level dungeons with its enemies replaced by creatures of the dungeon, listed in `config/dungeon_npcs.txt` from Wowhead's Forever zone pages. A dungeon counts when the level you would run it at is within 4 levels of yours, and the dungeons in range together weigh half as much as the recorded pulls they were built from. The rotation report lists them under "Projected dungeons". Each recorded enemy keeps its class: elites become the dungeon's elite trash and ordinary adds its ordinary creatures, drawn in proportion to how often each is placed in the dungeon (`config/dungeon_spawns.txt`), and some enemies switch class so that the projected share of ordinary enemies follows the share public logs show (`LOGGED_ORDINARY`, six dungeons), else the dungeon's share of ordinary placements. Alcaz Prison and Blackmaw Hold have no classic placements: their creatures are drawn equally, and Alcaz Prison takes `FOREVER_ORDINARY`. A creature's health is its recorded one, else the standard elite's of its level times its classic multiplier (`standard_health`, levels 50 to 62), else Wowhead's times 1.30. Trash of the five classic dungeons in `pipeline/trash_magic.py` deals the magic damage a second that public logs show there; other trash keeps the spells of the enemy it replaces. To add a dungeon, add its zone id to `ZONES` and its creatures to the list, with ordinary ones of 1,000 health or more, then rebuild the placements. Evidence: [parser validation](../archive/validation/2026-12-14.md#projected-dungeons-14-december-2026), [spawn counts](../parser-validation.md#spawn-counts-in-projected-dungeons-17-december-2026), [shares and health](../parser-validation.md#who-the-projected-enemies-are-25-december-2026).

## Dungeon casters (`dungeon_mana_build.py`)

Writes `config/dungeon_mana.txt` from the same cmangos dump: the catalog creatures whose classic unit class has a mana bar. The dungeon tips use it for enemies without a logged kind profile. Run `python pipeline/dungeon_mana_build.py --classic-db ClassicDB_1_12_1_z2815.sql`; `--out` writes elsewhere. Rerun it after a change to `config/dungeon_npcs.txt`.

## Troll creatures (`creature_races_build.py`)

Writes `config/creature_races.txt`: the creatures whose every model shows a troll, from the same cmangos dump and the 1.12.1 client tables `CreatureDisplayInfo.csv`, `CreatureDisplayInfoExtra.csv` and `CreatureModelData.csv` (github.com/Gamemechanicwow/wow-tables, `clients/1.12.1.5875`). Item lines such as Chained Essence of Eranikus's "2 times as much damage to Trolls" count on each profile's share of these attackers, because the addon reads no creature types inside instances. Run `python pipeline/creature_races_build.py --classic-db ClassicDB_1_12_1_z2815.sql --client-tables DIR`; `--out` writes elsewhere. Rerun it after a change to `config/dungeon_npcs.txt`.

## Dungeon placements (`dungeon_spawn_build.py`)

Writes `config/dungeon_spawns.txt` from the cmangos classic world database: for each catalog creature, how many times it is placed in its dungeon, its melee damage and its health multiplier, and for each dungeon the share of ordinary creatures among its placements at level. Download `Full_DB/ClassicDB_1_12_1_z2815.sql.gz` from github.com/cmangos/classic-db, unpack it, and run `python pipeline/dungeon_spawn_build.py --classic-db ClassicDB_1_12_1_z2815.sql` (about 2 s). `--out` writes elsewhere. Rerun it after a change to `config/dungeon_npcs.txt`.

## Boss spells (`boss_spell_scan.py`, `boss_spell_build.py`)

Projected boss pulls cast the boss's own spells from `config/boss_spells.json` (`boss_spells.timeline`); a boss the
file does not list keeps the template boss's spell damage moved by level. Each boss lists its spells with when it
first casts each one, how often it repeats it, the chance the cast reaches the tank and the damage of each part. A
boss in the classic data that the logs have not met also gets a melee hit: the dungeon's projected elite trash hit
times the classic ratio of the boss's melee to the trash's (`melee_ratio`, times `melee_adjust` from level 40).
Evidence: [boss spells](../archive/validation/2026-12-16.md#boss-spells) and
[boss spells from logs and scripts](../archive/validation/2026-12-16.md#boss-spells-from-logs-and-scripts).

The background refresh keeps the file current without the classic sources. `fpl_refresh.refresh_boss_spells` scans
new or grown logs into `inputs/auto/boss-spell-scan.json` (one entry per log, so the log the game is writing is
scanned again alone) and runs `boss_spell_model.refresh()` (the rules of the build live in `boss_spell_model.py`, the scan in `boss_spell_logs.py`), which applies every log to each boss's classic spells
(kept in the file as `classic`) and writes `inputs/auto/boss-spells.json`. `boss_spells.load()` reads that copy
while its `base` matches the committed file's `version`, and the committed file once a new build replaces it. The
same step by hand: `boss_spell_build.py --refresh`.

A full build reads the classic sources. `boss_spell_scan.py LOG [LOG ...] --player GUID` reads combat logs and adds
the creature spells cast, the spells' uses on the group and the spell damage on the player (`--player`, the
character's GUID in the logs) to the scan at `--out` (default `inputs/auto/boss-spell-scan.json`); logs already in
it are skipped unless they grew. `boss_spell_build.py` then writes `--out` (default `config/boss_spells.json`) from
the scan (`--scan-file`), the creature levels in the enemy scan (`--levels`, default `inputs/auto/enemy-scan.json`),
the recorded bosses in the dungeon history (`--history`, default `inputs/auto/dungeon-history.json`), the cmangos
classic world database (`--classic-db`, the uncompressed Full_DB SQL from github.com/cmangos/classic-db), the 1.12
spell table (`--spell-sql`, `sql/base/dbc/original_data/Spell.sql` from github.com/cmangos/mangos-classic) and the
ScriptDevAI boss scripts (`--scripts`, `src/game/AI/ScriptDevAI/scripts` from the same repository) for the timers of
bosses with C++ AI. The build takes under a minute once the logs are scanned.

## Attack outcomes by level gap (`level_gap_outcomes.py`)

Counts dodge, parry, miss, glancing and crit for your attacks by enemy level minus your level. `ability_formulas.py` takes its measured avoidance and glancing from this table.

```powershell
.venv\Scripts\python pipeline\level_gap_outcomes.py <log> [<log> ...]
```

`--guid` gives your player GUID (default: the one in the SavedVariables snapshots), `--min-n` the fewest attacks a row needs (default 40), and `--sv` another SavedVariables file.

## Crit by level gap against the sheet (`level_crit.py`)

Compares the crit rate of one attack kind with the character sheet's crit chance, by your level minus the enemy's. It fits the crit points added per point of skill difference, against the sheet and within each log. `pull_rules.LEVEL_CRIT_PER_POINT` comes from this comparison.

```powershell
.venv\Scripts\python pipeline\level_crit.py <log> [<log> ...] [--kind "Holy Strike"] [--basis holy]
```

`--kind` is `white` (default), `Holy Strike`, `Seal of Fury`, `Judgement of Fury`, `Consecration`, `Exorcism` or `Hammer of Wrath`. `--basis holy` compares with the Holy spell crit on the sheet instead of the melee crit. The sheet comes from a snapshot taken up to 6 hours before the attack, so only logs from 9 December 2026 on have one. `--sv` and `--guid` work as above.

## Reckoning and Redoubt proc rates (`reckoning_rate.py`, `redoubt_rate.py`)

`reckoning_rate.py` measures Reckoning's proc chance per block and per critical hit taken, by talent rank. `redoubt_rate.py` measures Redoubt's proc chance by what hit you. [Parser validation](../parser-validation.md) has the results.

```powershell
.venv\Scripts\python pipeline\reckoning_rate.py --player <name> --since 2026-12-01 <log> [<log> ...]
.venv\Scripts\python pipeline\redoubt_rate.py --guid Player-... <log> [<log> ...]
```

`--window` sets the seconds between a hit and the proc it causes. `reckoning_rate.py` takes your character's name with `--player` (default Phiir) and only logs from a date on with `--since`. `redoubt_rate.py` takes your player GUID with `--guid`.

## Enemy health audit (enemy_health.py)

Refresh the dungeon history and run `pipeline/enemy_health.py`. Use `--history` to select a different archive. It checks every recorded dungeon enemy
with a stable maximum HP and a single final killing blow. It compares cumulative damage with HP and
reports missing damage, early kills and exact matches. The sensitivity check increases only the
player's logged hits by 10% while keeping attack times fixed. It does not predict a new rotation.

Supply a recorded export with `--inputs`, the corresponding intact SavedVariables with `--sv` and
a positive trial count with `--runs` to compare simulated damage and death times with recorded casts.
This second check includes complete pulls where the recorded hits fall short of maximum HP.
Kill errors compare the mean simulated death time for each enemy with its last killing blow.
The damage comparison successively adds facing, recorded defender armor, base hit sizes and
switches back to previously attacked targets. The simulator generates Touch of the Grave and
Hammer of Wrath. `generated` compares their hits and damage with the log, `without_grave_and_hammer`
repeats the replay with both left out, and a conditional comparison supplies their recorded hits
with generation off. The shared search never uses those hits.

## Replay exports with the sheet of their day (replay_exports.py)

`pipeline/replay_exports.py` writes one export per recorded run for the replay checks. `--sv` takes the
SavedVariables files to read, the live save first and then older copies such as `inputs\sv-pinned`; a run found
in an earlier file is not exported again from a later one. Each run (one dungeon instance or one outdoor zone, no
gap over an hour, no level-up) is exported with `fpl_export.py --restored` and the newest snapshot taken at or
before its first pull, so a replay uses the stats, gear, talents and spell ranks of that day even after the addon
slimmed the snapshot. The files go to `--out-dir` (`inputs\replay` unless given), named like the refresh's kept
exports; a file that exists is kept unless `--force` is given. Pass each file to `sim_errors.py --inputs` or
`pull_sim_report.py --validate`. These exports are not for gear scores or advice.

```powershell
.\.venv\Scripts\python.exe pipeline\replay_exports.py --sv "C:\Program Files (x86)\World of Warcraft\_forever_\WTF\Account\<account>\SavedVariables\ForeverProtLogger.lua" inputs\sv-pinned\ForeverProtLogger.lua
```

## Replays of pulls before the addon recorded (log_sheet_replays.py)

The historical reconstruction estimates passive mana from adjacent pulls at the same level.
It separates small continuous gains from periodic Mana Well ticks. The listed spell price and
the applicable talent discount take precedence over a session estimate for verified instant
spells. Cast-time spells use their full price. See the
[comparison with recorded payments](../archive/validation/2026-12-15.md#archived-mana-income-and-prices-15-december-2026).

`pipeline/log_sheet_replays.py` replays dungeon pulls from combat logs that have no addon record. It
reads the character sheet from COMBATANT_INFO and estimates missing stats from other pulls of
the same session at the same level. For known main-hand items, two or more matching gaps
between white swings can identify normal or hasted timing within a pull. Short or ambiguous
pulls use the median interval for that item, level and log. The combatant record can miss a
swap between bosses. Spell haste inferred this way is an estimate, not a buff observation.

`--template` is a whole-snapshot export whose tooltips and
spellbook give ability damage and ranks, `--sv` the SavedVariables that hold its snapshot, `--logs` the combat
logs, `--zones` the zones to keep (the dungeon history's unless given), `--min-group` the fewest pulls at one level
a session needs (6), `--history` the dungeon history that names the dual wielding enemies, `--runs` the trials
per pull (200), and `--rows` the file for the rows. Run `sim_errors.py --rows` over the rows for the report.
These rows are for checking the simulator, not for gear scores or advice. Make the template with the current
`fpl_export.py`: an export written by an older exporter (such as `inputs\fpl_inputs_zulfarrak_2026-12-09.json`)
puts mana at the end of the November pulls 28% low.

```powershell
.\.venv\Scripts\python.exe pipeline\fpl_export.py --sv inputs\sv-pinned\ForeverProtLogger.lua --snapshot 2 --restored --since 2026-12-09T02:04:50 --until 2026-12-09T02:25:40 --instance "Zul'Farrak" --no-diff --out inputs\replay\zf_1209_template.json
.\.venv\Scripts\python.exe pipeline\log_sheet_replays.py --template inputs\replay\zf_1209_template.json --sv inputs\sv-pinned\ForeverProtLogger.lua --logs "C:\Program Files (x86)\World of Warcraft\_forever_\Logs\WoWCombatLog-120626_202402.txt" --rows inputs\replay\log-1206.json
```

## Healing received (incoming_healing.py)

`pipeline/incoming_healing.py` measures the healing the character receives in recorded pulls, from
the group's healer, other players and its own effects, and fits the simulator's healer from it. It
works in two steps. `--log` scans one combat log and writes that log's pulls, with the damage and
heals on the character and the healer's casts, to the JSON file named by `--out`. `--report` takes
any number of those files and prints the healing by source and spell, the healer's share of the
damage taken and its mana, the health missing when its heals land and the lowest health by pack
size. `--summary-json` also writes the per-pull figures.

`--validate` fits the healer on the pulls before 1 December 2026 and replays the later ones: the
recorded damage and the heals from anyone else, with the healer modeled. It prints, per pack size,
the log against the replay for healing, lowest health, healer mana and casts. `--threshold` (`land`
unless given) and `--lookback` (3 s unless given) choose how the healer's threshold is fitted;
`--thresholds` and `--lookbacks` compare several on the earlier pulls first. The fit on every pull is
printed last; `GROUP_HEALER` in the script holds it.

`--calibration` replays every healed pull with the healer the simulator uses for it (`healer_on`, the
shipped fit) and prints the survival target of the [roadmap](../../ROADMAP.md): per pull size, and for
pulls of 13 or more attackers and pulls in which enemies hit the healer for at least 60% of your
maximum health, the mean lowest health in the log and the replay, the mean and absolute differences,
how often the log falls between the replay's 5th and 95th percentiles, and deaths in the log against
the replay's expected count. `--since` limits it to pulls starting at or after an ISO time. Row files
written before 17 December 2026 lack the damage on party members and count every healer as not
attacked; scan the logs again for that group.
