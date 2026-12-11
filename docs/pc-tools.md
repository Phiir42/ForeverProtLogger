# PC tools

The Python scripts that read the native combat log and the SavedVariables, and the model modes that use their output. The [README](../README.md) covers install, gear scores and commands.

## Combat log parser (`parse_combatlog.py`)

Setup, once:

```powershell
cd C:\CharacterExport
python -m venv .venv
.venv\Scripts\python -m pip install -r pipeline\requirements.txt
```

Run:

```powershell
.venv\Scripts\python pipeline\parse_combatlog.py "C:\Program Files (x86)\World of Warcraft\_forever_\Logs\WoWCombatLog-120626_202402.txt" --zone "Krol'dok Stronghold" --summary
```

| Flag | Meaning |
|---|---|
| `--since`, `--until` | Only pulls starting in this window, e.g. `2026-12-06T23:15` |
| `--zone` | Only pulls in this zone (`--zones` lists them) |
| `--min-mobs` | Only pulls with at least this many attackers |
| `--gap` | Seconds without a hostile exchange that end a pull (default 5, in `constants.yaml`) |
| `--gap-sensitivity` | Pull counts and lengths for several gaps |
| `--summary` | Print the model's LOG inputs over the selected pulls |
| `--combatant` | Print your stats, armor and talent points at each boss encounter, and what changed in talents and gear since the previous one; also write the boss encounter records (below). Off by default |
| `--out`, `--no-write` | Where to write the pull records (default `inputs/pulls_<log>.json`) |

### Pull record (schema 1)

One JSON object per pull, in `inputs/pulls_<log>.json` under `pulls`:

| Field | Meaning |
|---|---|
| `start`, `t_start`, `t_end`, `duration_s` | Local start time; seconds from the start of the log; length. A pull is a run of hostile exchanges involving you with no gap longer than `gap_s`. The other side of an exchange is a creature whose unit flags carry the hostile (0x40) or the neutral (0x20) reaction bit; a neutral creature keeps its bit while it fights. |
| `zone`, `encounter` | From `ZONE_CHANGE` and `ENCOUNTER_START` |
| `mana` | `max`, `start` (your last logged mana before the pull, with `start_age_s`), `first_cast` (mana on your first cast, before its cost), `end`, `min`, `below_low_s` (seconds below 15%) |
| `health` | `max`, `start`, `min`, `died` |
| `me_at_start` | Your HP, AP, spell power, armor and mana from the log's advanced block |
| `buffs_at_start` | Auras on you at the start. Auras applied before the log file started are missing. |
| `attackers` | GUID → name, NPC ID, level, armor, swings and specials aimed at you |
| `incoming_melee` | Outcome counts (miss, dodge, parry, block_full, block_partial, block_absorbed, crit, crush, hit, absorb_full) split by state: `none`, `hs` (Holy Shield), `redoubt`, `both`. `block_absorbed` is a swing logged as absorbed in full that your shield spike answered within `pulls.spike_after_block_s`: a block whose remainder Light's Fury absorbed. Without a shield spike such a swing stays `absorb_full`. |
| `incoming_arc` | The same swings by where the attacker stood, `front` (within 90 degrees of your facing) or `behind`, each split by the same states. The positions are the advanced blocks' nearest in time to the swing; a swing with either one more than `pulls.position_max_age_s` (3 s) away is in neither. An enemy behind you is never dodged, parried or blocked ([evidence](parser-validation.md#enemy-swings-from-behind-2026-12-11)). |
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
| `combatant` | Only with `--combatant`, and only on pulls overlapping a boss encounter: your `COMBATANT_INFO` record from that encounter (below) |

What the log can't supply: threat, auras applied before the file starts, your level, tooltips, and talents and gear outside boss encounters. Those come from the addon.

Environmental damage (`ENVIRONMENTAL_DAMAGE`: falling, fire, drowning) is left out. It doesn't open or extend a pull, it isn't incoming damage, and the advanced block on its line isn't read, so the HP it costs you shows only in your next logged block.

### Boss encounter record (`--combatant`)

At each boss encounter the game writes a `COMBATANT_INFO` line for every group member, right after `ENCOUNTER_START`. Ordinary pulls get none. The parser reads yours (the GUID in `constants.yaml`): stats, ratings, armor, spec, talents and gear as the game had them at the pull.

With `--combatant`, the JSON also includes an `encounters` record for each boss start within the time and zone filters. The encounter list ignores `--min-mobs`. Pulls in the same zone that overlap a complete encounter receive its `combatant`. For a missing end event, the parser links only the first pull already in progress or opened under that boss before the next boss starts. An unrecognized player record produces a `WARNING COMBATANT_INFO` on stderr.

| Field | Meaning |
|---|---|
| `index`, `log` | Order in its log; the log's file name |
| `encounter_id`, `name`, `difficulty_id`, `group_size`, `instance_id` | From `ENCOUNTER_START` |
| `zone` | From `ZONE_CHANGE` |
| `start`, `t_start`, `end`, `t_end` | Local time and seconds from the start of the log, at `ENCOUNTER_START` and `ENCOUNTER_END` (empty if the log has no end) |
| `kill`, `fight_time_ms` | From `ENCOUNTER_END`: true for a kill, false for a wipe; the fight's length in ms |
| `pulls` | The `index` of each pull in the same log that overlaps the encounter, including pulls that `--min-mobs` or the time window left out of `pulls`. A boss pull usually opens a moment before `ENCOUNTER_START`, so the pull's own `encounter` is often empty |
| `me_at_start`, `me_at_start_age_s` | Your last advanced block before `ENCOUNTER_START`, as on pulls, and its age in seconds |
| `combatant` | Your `COMBATANT_INFO` (below) with its `time`, `encounter_id` and `encounter`; empty if the encounter has no line for you |

`COMBATANT_INFO` splits into 34 fields at the commas outside brackets; positions count the event name as 0. "Verified" means checked against a value known from elsewhere; the evidence is in `docs/parser-validation.md`.

| Pos | Field | Unit | Status |
|---|---|---|---|
| 1 | `guid` | GUID | Verified: yours, as in `constants.yaml` |
| 2 | `faction` | 0 or 1 | Unknown: 0 on every line seen. Retail writes 0 for Horde, and you are Horde |
| 3, 4 | `stats.strength`, `stats.agility` | points, buffs included | Match the 7 Dec character sheet (179, 73); no second check |
| 5 | `stats.stamina` | points, buffs included | Verified: max HP is a per-level base + 15 × Stamina (levels 41–47) |
| 6 | `stats.intellect` | points, buffs included | Verified: max mana is a per-level base + 15 × Intellect |
| 7 | `stats.spirit` | points, buffs included | Matches the sheet (126); no second check |
| 8–23 | `ratings`: `dodge`, `parry`, `block`, `crit_melee`, `crit_ranged`, `crit_spell`, `speed`, `leech`, `haste_melee`, `haste_ranged`, `haste_spell`, `avoidance`, `mastery`, `versatility_damage_done`, `versatility_healing_done`, `versatility_damage_taken` | rating points, not % | `parry` (9) verified: 15, the probe's `GetCombatRating(CR_PARRY)`. The other names follow retail's order and are unverified. `block` (10) and the three crits (11–13, always equal) are above 0 on some lines; `dodge` (8) and 14–23 are 0 on every line |
| 24 | `armor` | armor | Verified: equals the advanced block's armor (164 of 165 encounters) |
| 25 | `spec_id` | Forever's spec ID | Verified: 1486, the spec ID in your item links (probe). Group members show 1484–1491 |
| 26 | `talents` | `node_id`, `entry_id`, `rank` for each ranked node | Verified: 14 nodes, 37 points and their ranks, as in the probe; Reckoning (node 105627) gains a rank at each level from 45 to 47. The IDs are presumably the `C_Traits` node and entry IDs that the addon snapshot's `talents.nodes` names (not yet checked). `talent_points` is the sum of the ranks |
| 27 | `pvp_talents` | four IDs | Unknown: always 0 |
| 28 | `items` | `slot`, `item_id`, `item_level`, `enchants`, `bonus_ids`, `gem_ids`. 19 slots in inventory order (1 head … 16 main hand, 17 off hand, 18 ranged, 19 tabard); empty slots are left out | Verified: item IDs and levels in slots 16 and 17 (probe item links); the item levels as a whole (their 16-slot average is the advanced block's last field). `enchants`: the permanent enchant first (verified), the temporary one (oil, stone) second (verified), the third always 0 (unknown). `bonus_ids` unknown (29 IDs from 12718 to 12917); no gems seen |
| 29 | `auras` | `source_guid`, `spell_id`, `value` | Only some auras: at Overseer Mugg three of your own, with IDs the log never names, while the pull's `buffs_at_start` had eleven. Spells and casters read right (Warchief's Blessing 16609; Blessing of Blackfathom 8733 from the null GUID); `value` unknown, always 1 |
| 30–33 | `pvp_honor_level`, `pvp_season`, `pvp_rating`, `pvp_tier` | – | Unknown: always 1, 0, 0, 0 |

`--combatant` prints one line per encounter: Str to Spi, armor, spec, talent points and the ratings above 0 from `COMBATANT_INFO`, and max HP, spell power, attack power and max mana from `me_at_start`. Under it, what changed since the previous encounter:

```
start                boss                       result pulls    Str  Agi  Sta  Int  Spi  armor  spec talents     HP   SP    AP  mana  ratings
WoWCombatLog-120626_202402.txt:
2026-12-06 23:40:15  Twilight Commander Zarmok  kill   76       172   81  286   92  115   3148  1486      37   4826   95   854  2264  -
2026-12-06 23:56:36  Nar'gurk                   kill   91       173   73  322   92  115   4444  1486      37   5366   89   844  2264  parry 15
    changed: slot 3 item 7718 -> 287014; slot 10 item 14949 -> 287012; slot 12 item 9588 -> 275000; slot 16 enchants [853, 25, 0] -> [853, 0, 0]
```

## Model inputs (`fpl_export.py`)

After the parser setup above:

```powershell
.venv\Scripts\python pipeline\fpl_export.py
```

By default it takes the latest complete snapshot and every pull since your last level-up, gear change or balance patch (with an older `--snapshot`, up to the next change after it), finds the combat logs that cover those pulls, writes `inputs\fpl_inputs_<date>.json`, and prints how each value differs from the one in the model. It stops instead (exit status 2) and lists what it can't value, with spell IDs, names and tooltip text: a buff that isn't in `constants.yaml`'s `buffs` table, an oil or stone on your weapon that isn't in `weapon_buffs`, or a buff whose values come from its tooltip when that text holds a number the export doesn't read. Add them and run it again. The buffs of the elixirs, flasks, scrolls and potions in `config\consumables.yaml` count as in the table, with that file's effects, and any food's Well Fed is read from its own text. Elixir of the Mongoose and Elixir of the Grizzly are the exceptions: their melee crit has no key in the buff table, so a snapshot taken with one up still stops. It also stops when the snapshot lists no aura but its stats show buffs: an attack speed faster than the main-hand weapon's, or the same stats as another snapshot at that level that listed buffs, your own included, whose effects show in the recorded stats. Resistances, periodic mana and an oil on the snapshot's own weapon don't count. The addon keeps only the auras it could read, so the buffs on such a snapshot are unknown. Snapshot #12 of 9 December is one: its stats equal #11's, which had Arcane Intellect, your own Blessing of Kings and Warchief's Blessing. When the attack speed without the removed buffs still differs from the weapon's own, the export prints a note.

| Flag | Meaning |
|---|---|
| `--since`, `--until` | Pulls starting in this window (local time, e.g. `2026-12-09T02:04`) instead of since the last change |
| `--instance` | Only pulls in this instance or zone (`any` = any instance) |
| `--min-mobs` | Only logged pulls with at least this many attackers |
| `--snapshot` | The snapshot to use (default: the latest complete one) |
| `--list-snapshots` | List saved snapshots, their level and zone, and the number of pulls recorded under each. A complete snapshot that lists no aura is marked `no auras listed`. Pulls that started before the first complete snapshot are counted on a line of their own. Reads SavedVariables only. |
| `--logs` | Use the specified files. By default the exporter finds logs that cover the pulls in both the active Logs folder and the configured Warcraft Logs archive. |
| `--sv` | Another SavedVariables file |
| `--out`, `--no-write` | Where to write the file, or don't write it |
| `--no-diff` | Don't print the differences |
| `--bootstrap` | Resamples for the standard errors (default 200, in `constants.yaml`) |

If you changed gear after a dungeon and have no pulls in the new gear, the exporter suggests an earlier snapshot with logging on. Use `--list-snapshots` to see the recorded history. For the saved 9 December Zul'Farrak run, `--snapshot 2 --instance "Zul'Farrak"` selects the level-47 gear window.

For matched boss pulls, `checks.boss_encounters` compares the player's logged attributes and armor with the selected sheet. Each row also includes max health, max mana, spell power and armor from the preceding native advanced block, with its age. These diagnostic readings can include group buffs and leave the buff-independent sheet intact.

Every value in the file is `{"value", "source", "n", "se", "note"}`. The source is `snapshot` (the character sheet), `tooltip` (a spell or talent tooltip in the snapshot), `items`, `snapshots:n=…` (a fit across snapshots), `pulls:n=…` (the logged pulls), `pulls:n=…+tooltip` (a log fit and the tooltips combined), `constants.yaml`, or `model` (kept from the model, with the reason). `n` is the sample size of what the value is taken over (attackers with a known level for `MOB_LVL`, crits for a crit multiplier); `se` is the standard error, from a bootstrap over the pulls for values from the logs.

How the pulls and the log values are read:

- Matching. Each of the addon's pulls is matched with the log pull that overlaps it most. A match is turned down when the log pull is shorter than `pulls.min_pull_s` (3 s) or covers less than `export.min_match_cover` (25%) of the addon's pull: on 2026-12-09 pull #18 (28 s in combat) matched only a 0.023 s fragment, one swing as you mounted up. Turned-down pulls are listed with the pulls the logs don't have. Both stay in `per_pull` with a `skip` reason; `--per-pull` and `--gear` leave them out.
- Start mana is the last reading of your mana before the pull's first event, unless that reading is more than `export.start_mana_max_age_s` (1 s) old, as when a mob's swing opens the pull; then it's the first reading in the pull, or the mana at your first cast. Each `per_pull` entry says which (`start_mana_from`). In Zul'Farrak this changed two pulls: 0.11 → 0.23 (the old reading was 20 s old) and 0.82 → 1.00.
- Spell power coefficients come from two places: the logs' fit of damage dealt on spell power, and the tooltips' slope across snapshots at one level (Forever's tooltips include spell power). When both exist and agree within `export.coef_agree_se` (2) standard errors they are combined by inverse variance; when they don't, the log fit is used. Retribution Aura's tooltip reads 16 at spell power 67 and at 83: it shows the damage without spell power, and the log fit (16.2 + 0.058 × spell power) is used. With only one of the two, that one; with neither, the model's.
- Stat conversions (health per Stamina, mana per Intellect, attack power per Strength, crit and dodge per Agility, Holy crit per Intellect) come from the snapshots at the selected level with the same talents. Each slope uses the changes between consecutive snapshots, such as Blessing of Kings moving Agility between 60 and 66. A change with the stat unchanged is a step from something the snapshots don't record, such as a skill-up or an aura that wasn't read. So is a return to a stat value seen since the last step with a different result: the step is somewhere between the two snapshots. The changes from a step's first snapshot to its last, and the changes on either side, are left out, and the note names the step. When every change is next to a step, the conversion keeps its constants.yaml value and the note says so; when the stat never changed, the note says the fit needs two values. A snapshot with an unknown buff is left out, since its stats can't be cleared of it, and so is one that lists no aura while its stats show buffs (the evidence the exporter stops on); the notes name both. Snapshot #12 of 9 December had Warchief's Blessing's 300 health in its stats without listing it, which had looked like two health steps; beside #6 alone it gave 5 health per Stamina. A conversion that a left-out snapshot leaves with too few values keeps its constants.yaml value, with a note naming the snapshot. A step that comes with a change in the stat is seen only when a later snapshot returns to a value seen since the step before it, and before the next step; an offset on a single snapshot, such as an unread aura, is seen only when another snapshot between the same steps has its stat value. On 9 December melee crit rose 0.16% at Agility 66 between snapshots #11 and #13 (#12 is left out), with a defense skill-up (weapon skill isn't recorded); a fit over every snapshot put that rise on Agility and gave 13.9 Agility per 1% crit instead of 15.8. Spirit regeneration needs its intercept, so it is fitted over one snapshot per state.
- Ranks. An ability's damage values use only hits at the rank in the snapshot's spellbook, read from the spell IDs you cast in each pull (else from the snapshot in effect then). Hits at another rank are left out and counted in the note; if too few remain, the tooltip's damage at 0 spell power is used, or the model's value.
- `JUDGE_CD` is combat time per Judgement of Fury (hits, crits and misses), so Swift Judgement's count too: 84 in Zul'Farrak, against 72 casts of Judgement.
- Hits count on hostile mobs only, as the attempts do.
- Swings from behind and the block bonuses. `FIGHT.BEHIND` is the share of the pulls' placed swings that came from outside your front 180 degrees; the model takes that share out of dodge, parry and block. `TALENTS.HS_BLOCK` and `TALENTS.REDOUBT` are the bonuses against enemies in front of you: the talent tooltip's "chance to block by N%" (source `tooltip`), with the pulls' own figure in the note, which is the block rate of the swings from the front with the buff up less the rate with nothing up. A snapshot without the talent text exports that figure instead (source `pulls`). An export of schema 1 fitted both bonuses over every swing; the model keeps its own 0.30 in place of such a fit (`model_modes.all_swing_fit`), and a new export replaces it.
- Effects on the target. The log gives each hit's damage and a base figure from before the target's own modifiers. Twilight Lieutenants in Krol'dok Stronghold cast Shield Wall on themselves, and a hit on one under it deals a quarter of its base; warrior mobs in Defensive Stance take 0.90 of it. The export follows the auras on every NPC through the logs, from any caster. Each ability's per-hit values (its mean damage, the fit on spell power, and the base it implies) leave out the hits on a mob under an aura listed in `constants.yaml` (`target_effects`): Shield Wall (×0.25), Defensive Stance (×0.90), Berserker Stance (×1.10, provisional), Curse of the Elements (×1.06), and Judgement of the Crusader from anyone. They also leave out any non-crit hit whose damage, with partial resists, blocks and absorbs added back, is further from the base than 3 or 5% of the base, whichever is more, and the export lists the auras those mobs had. The log removes a dying mob's auras just before the killing blow, which was dealt with them up, so the auras removed in the 50 ms before a `PARTY_KILL` stay on the mob until it dies. `checks.target_effects` holds the counts, and the export prints them. Over the 20 logs on disk (7 Nov – 9 Dec) every hit away from its base is under a listed aura, and the per-hit values leave out 6,469 hits they used to count: 5,147 under Defensive Stance, 563 under Curse of the Elements, 394 under Berserker Stance, 344 under Shield Wall, and 21 killing blows under your Crusader. Holy Shield's mean rises by 1.5% and 1.9% on 6 and 8 Dec, Judgement of Fury's by 2.5% on 6 Dec, Retribution Aura's by 2.5% on 17 Nov and Seal of Fury's by 1.8% on 18 Nov. The recorded pulls checked (Zul'Farrak, and since the 9 Dec gear change) had no listed aura on the mobs you hit, so those exports are unchanged. Values taken from the parser's per-pull sums still count the hits under listed auras: the crit multipliers, `SPIKE_DMG`, `CONST_DPS`, the Seal of Fury damage behind `ABSORB_EFF`, and `GLANCE_DMG`, as does the parser's own `log_summary` (over the 6 Dec log the Shield Wall hits lower its Holy Shield mean hit from 96.11 to 94.75). [`target_effects.py`](#effects-on-the-target-target_effectspy) measures each aura's effect.
- Patches. `constants.yaml` lists balance patches (`patches`). A patch that changed values the export measures from the logs lists them (`keys`), and bounds the default selection the way a gear change does: for the latest snapshot the pulls start after it, so pulls from before a patch aren't mixed in. A `--since`/`--until` selection that spans one is reported. The diff marks a key `P` when the model's own number comes from logs older than a patch that changed it (`model_logs_until`, now the 6 Dec Krol'dok log). A patch without keys is on record only.
- The December class tuning is on record. Its paladin changes were announced for two waves, 4 and 7 Dec, without saying which came when: Righteous Fury's threat bonus, Seal of Fury, Judgement of Fury and Holy Shield damage, Seal of Fury's absorb, and Improved Righteous Fury. The logs put all the measurable ones in the first wave. On 5 Dec (the parsed pulls in `inputs/`), 6 Dec and 8–9 Dec alike, hits on you land at 0.884 of the armor formula with Righteous Fury up, the new 12%. Holy Shield and Seal of Fury deal the same per hit at the same spell power. On 6 and 8–9 Dec, Light's Fury shields are 0.93–1.0 of each Seal of Fury hit, the new 100%. Nothing measured changed across 7 Dec, so the model's numbers, calibrated on 5 and 6 Dec, are post-tuning. Righteous Fury's threat isn't in a combat log; its tooltip read +80% on 6 Dec and on 8–9 Dec.
- Righteous Fury. `RF_ALL` and `RF_HOLY` come from the tooltip. To measure mitigation, the exporter matches each whole NPC swing with the player's armor reading for that same hit. It uses the latest known buff observation at the hit, including casts and removals during combat. In Zul'Farrak the swings landed at 0.883 of armor-only damage with Righteous Fury active and 1.004 with it inactive. [Replay details](parser-validation.md#zulfarrak-replay-on-9-december)
- Holy spell crit. The model reads the Holy school chance from the selected sheet. For the level-47 Zul'Farrak sheet that was 11.7042%. The buff-independent estimate removes the Intellect and critical chance supplied by external buffs. Agility affects melee crit and shared crit bonuses affect both sheets. Older inputs retain the reference model's estimate.

| Section | Holds |
|---|---|
| `CHAR.recorded` | The snapshot's sheet as it was taken, with the buffs you had then. They can differ from the pulls' buffs: `checks.char_vs_pulls` says how, and which snapshot the pulls were taken under (`--snapshot` exports that one) |
| `CHAR.buff_independent` | The sheet with only your own buffs (Blessing of Kings, Righteous Fury, your aura and seal): group, camp, world and consumable buffs, weapon oils, and another paladin's aura removed, at the values their tooltips state (else `constants.yaml`'s) |
| `buffs` | The auras removed and kept, with their effects and where each value came from |
| `buff_independent_overrides` | Assumptions that change without group buffs: no Mana Spring, no Windfury, Fire Shield or weapon oil procs, `KINGS` from your own stat multipliers only |
| `FIGHT`, `TALENTS`, `ASSUMPTIONS` | The model's dictionaries. `KINGS` is the product of every stat multiplier you had (Blessing of Kings, the camp's Fish Bowl); the conversion factors the snapshots can't measure come from `constants.yaml` |
| `per_pull` | Start mana, source, and length, for every selected addon pull. A pull the logs don't have (logging was off, or too short) or whose match was turned down carries a `skip` reason; one the logs don't have also has `log`, `index`, `start_mana` and `n_attackers` null. `spell_power_at_start` gives available addon and native readings with their ages. `weapon_enchant` gives the temporary main-hand enchant observed at each start and changes during the native pull. |
| `checks` | Block value against the doc's formula, spell power against items and buffs, the snapshot's buffs against the pulls' (`char_vs_pulls`), Improved Righteous Fury from the swings you took and the pulls without Righteous Fury (`imp_rf`; swings taken under Iron Creed's aura are compared apart, and `with_iron_creed.own_reduction` is the aura's measured reduction), the patches the pulls span or the model's numbers predate (`patches`), the hits left out for effects on the target (`target_effects`), ability damage against the tooltips, the log's attack power offset, rating conversions |
| `log_summary` | The parser's summary of the selected pulls |
| `selection.pull_rules` | The parser's rule for which units a pull contains (`parse_combatlog.PULL_RULES`; 2 since neutral creatures count). `build_item_scores.py`, `rotation_report.py` and `pull_sim_report.py` pair an export with the log again. For an export written under an older rule they pair each pull by log and start time and take its attacker count and length from the log; the export's values measured over all pulls stay as written. A pull that starts at another time under the current rule stops them, and the run has to be exported again. |
| `items` | What you wear, your bags and bank, set bonuses and slots, for the gear mode |
| `not_filled` | The model values the export leaves alone, and why |

The diff lists each value beside the model's and marks it `*` when the change is larger than its standard error (any change, for values without one), and `P` when the model's number was measured before a patch changed it. The model file is never edited: copy a value in by hand, or run the model with `--inputs`.

### What the export can't fill, and why

| Value | Why |
|---|---|
| `RF` | Whether Righteous Fury's Holy bonus adds to its bonus to all threat (×2.7) or multiplies it (×3.42); the bonuses themselves (`RF_ALL`, `RF_HOLY`) come from its tooltip. The combat log has no threat, and the addon read threat only once per pull (2 s in) before 0.3.0. 0.3.0 samples threat through whole pulls, and `threat_join.py` sets the samples beside the log. The first such readings (13 solo Durotar pulls, 9 Dec) fit ×1.80 for white swings and ×3.42 for Holy damage, the multiplying reading. The 31 Wailing Caverns pulls of 9 December (a dungeon recording with a log) read 1.92 Holy to physical, against 1.90 for multiplying and 1.50 for adding, and the model multiplies (`mult`). |
| `LAM` | How much threat counts against survival: a choice, not a measurement. |
| `MANA_LIMITED` | Casts limited by mana (v3) or at fixed rates (v2): a modelling choice. |
| `GLANCE_DMG` | Kept from the model while there are fewer than 20 glancing blows (Zul'Farrak had 3). |

Filled, with caveats:

- Hit. Neither your white swings nor your spells missed in Zul'Farrak (0 of 414 swings, at 4.5% hit against mobs two levels below you). With no misses, more hit is worth nothing there, which is right for those mobs. Bosses a level or two above you would show misses. The gear mode prices hit you'd lose as if you were exactly at the cap (−1% costs 2.4 in Zul'Farrak), an upper bound, and shows each such item's score without that cost too.
- Holy Strike's coefficient. Its tooltips give 0.19 per spell power (37.5 at 67, 40.5 at 83). The log fit, 0.123 ± 0.092 from 51 hits, is too uncertain to compare. The model has the tooltip slope, 0.1875, which 668 hits across 5 to 9 December support (0.198 ± 0.006). The first pull's 3 hits are left out: it started before the first snapshot, so its weapon damage is unknown.
- Rating conversions. Hit, parry and defense ratings are read from the snapshot. No dodge, block, crit or expertise rating has been on your gear, so those conversions are unknown: an item with one lists it as unscored.
- Explained since: the Zul'Farrak login's spell power of 83, 16 above items and buffs, was a Lesser Wizard Oil on your sword: the snapshot's weapon tooltip shows it, and the log shows it removed at 02:22:24, when spell power fell to 67. The export reads oils and stones from the weapon's tooltip (`weapon_buffs` in `constants.yaml`). Retribution Aura's 20 per hit against a tooltip of 16 is its spell power part: the tooltip leaves spell power out.
- Explained since: Holy Strike's Holy part hit 12% above its tooltip (a fixed ~5 more per hit) because the strike counts attack power over a 2.4 s swing and the export took the weapon part off at the sword's 1.9 s. The export now takes it off at 2.4 s (`HSTRIKE_NORM_SPEED`).
- Unexplained, and reported under `checks`: Holy damage dealt runs about 1 above the log's own figure for each hit, and that extra was missing for about two minutes between pulls. Consecration ticks lower on some targets (18 and 4 instead of 20 and 6). In Krol'dok (6 Dec) your spell power read 22 above the sheet in runs of up to 15 minutes that ended mid-fight with no aura event; it wasn't the Shadow Oil on your sword then (removed at 23:44:51, with no change in spell power).
- Bank. Scanned on 9 December with 0.4.0: one 48-slot character tab with 15 kinds of consumable and no gear, so the gear mode sees only your bags. Open the bank again after storing gear there, then `/reload`.

## Threat samples beside the log (`threat_join.py`)

```powershell
.venv\Scripts\python pipeline\threat_join.py
.venv\Scripts\python pipeline\threat_join.py --since 2026-12-12T20:00 --lag-scan --csv threat.csv
```

The report matches target threat changes to your damage, misses, heals and casts in the native log. Forever's `UnitGUID` for a mob differs from the log's GUID for it except in the unit type, map and NPC ID fields (none of the 29 markers in the 13 Durotar pulls occurs in the log). So a marker is matched to the mob of its NPC ID that you damaged, missed or debuffed in the pull, or of several, the one you hit most with single-target attacks while it was the target. When a GUID is hidden, the report uses the mob with the most single-target attacks during that target selection. A tie leaves the target unknown. The first target's window starts `margin_s` (1 s) before the pull, for openers logged just before it.

Readings pair up by mob, across target changes. A mob's first reading also counts from 0 at the pull's start, since your threat on every mob is 0 when you enter combat. Its interval enters the fits only when exactly one event of yours on the mob came before it and the reading had moved off 0. A reading still at 0 after your damage means the game's update hadn't arrived, so the next interval on that mob is marked late and left out. So is the interval after a first reading that came after more than one event of yours on the mob, since that reading may have counted only some of them: pull #102 read 162 after a white hit of 90, a Seal of Fury hit of 27 and a Retribution Aura hit of 20, the white hit alone at ×1.8. The printout notes late rows, and the CSV has a `late` column. So are intervals in which the target died or had died, since a corpse's reading stops moving. Casts without a target listed in `threat_join.no_threat_casts` (Consecration and Holy Shield, measured) don't spread threat, so they don't exclude an interval.

`--since` and `--until` take pulls starting in that window (local time), `--pull 31 32` limits the report to those pull ids, `--sv` names another SavedVariables file, `--logs` names the combat log files instead of finding the ones that cover the pulls, and `--summary-only` prints the summary without each pull. Use `--lag-scan` to compare time shifts from −0.5 to +0.5 seconds, `--lag` to set one, or `--csv` to export the intervals. The addon stores a reading only when it differs from the last one, so intervals without a change are rare, and only those can rule a shift out. On the Durotar pulls every changed interval has something of yours in it at every shift. The number of changed intervals the scan scores varies with the shift (5 at −0.50 s, 2 at +0.00 s, 1 from +0.25 s on), since whether the target had died or a reading was late depends on the shift. The few intervals without a change argue only against −0.50, −0.45, −0.20 and −0.15 s. The clearest is pull #101 at −0.20 and −0.15 s: those shifts would put a Holy Strike logged 5 ms before the pull's start after the reading that already counts it. The scan doesn't pick a shift.

The Righteous Fury check fits threat per point of white-swing and plain Holy damage separately for intervals with the buff up and down. The fit excludes intervals with an unknown starting state, a buff transition, or known Blessing of Salvation. With the recorded +80% all-threat and +90% Holy tooltip, the additive interpretation predicts a Holy-to-physical ratio of 1.50. The multiplicative interpretation predicts 1.90.

The 13 Durotar pulls of 9 Dec (Forever client output: one solo session against low-level mobs, most dead within 2 s) give too few intervals for the fit, but their clean readings agree with the multiplicative reading. In pull #95, two intervals with only white swings and plain Holy damage rose by 492 and 317. That solves to 1.81 per point of white damage and 3.40 per point of Holy, and ×1.80 and ×3.42 predict 491.9 and 317.3. After a single hit the first reading off 0 read Judgement of Fury 118 → 404 (×3.42; in #96 the reading before it was still 0, so the report marks the row late and the fits leave it out), and Holy Strike 84 → 316 twice (×3.76, 3.42 with Iron Creed's 10%). In #107 a reading of 400 after Judgement of Fury 117 (×3.42) came from the corpse, after a killing white swing of 81 whose threat it doesn't show. The additive reading predicts ×2.7 for Holy. A dungeon recording with longer pulls is still needed for the fit. Blessing of Salvation is recognized by name only: none of the 20 logs on disk has it, so its Forever spell IDs are unknown.

Use `/fpl threat` to check Righteous Fury and combat logging before a run. During the pull it reports numeric samples and any reason the recorder stopped. The `value_samples` field counts stored samples with a numeric threat value, including zero. `aggro_losses` counts observed transitions from tanking to not tanking the same target with readable values on both sides. Target switches and gaps start a new comparison. Older pulls retain their original sample data.

## Effects on the target (`target_effects.py`)

```powershell
.venv\Scripts\python pipeline\target_effects.py
.venv\Scripts\python pipeline\target_effects.py --since 2026-12-06T20:00 --until 2026-12-07T01:00 --by-name
```

`--logs` names the log files (default: every log in the Logs folder and its archive that covers the window), and `--limit` sets how many rows print (default 40, 0 for all).

The report measures how each aura on the mobs you hit changes your damage to them, from every log in the Logs folder and its archive by default. Each non-crit hit under an aura is set against the mean of the same ability's hits at the same base figure without it, and the log ratios are averaged. White swings are left out because their base comes before armor. Hits on a mob under another listed aura are left out of both sides. Listed auras print first with their `constants.yaml` multiplier. Unlisted auras with at least `--min-hits` (20) hits follow, ordered by z, the ratio's distance from 1 in standard errors. The standard error treats hits as independent, and hits in one fight aren't, so z ranks candidates rather than proving them. `--by-name` groups an aura's ranks together.

On the 20 logs of 7 Nov – 9 Dec:

| Aura | Damage with / without | Hits | By ability |
|---|---|---|---|
| Shield Wall (1277424) | 0.255 ± 0.003 | 356 | 0.25 for each |
| Defensive Stance (7164) | 0.899 ± 0.001 | 5,453 on 156 mobs | 0.90 for each Holy ability |
| Berserker Stance (7366) | 1.117 ± 0.004 | 398 on 11 mobs | Retribution Aura 1.10, Seal of Fury 1.11, Holy Strike 1.11 |
| Curse of the Elements (1311676) | 1.059 ± 0.002 | 521 on 48 mobs | 1.06–1.07 for each Holy ability |
| Curse of the Elements (1311677) | 1.076 ± 0.006 | 57 on 3 mobs | Consecration 1.07, Retribution Aura 1.08 |
| Judgement of the Crusader (4 ranks) | 1.17–1.31 | 4,902 | Seal of Fury 1.37–1.45, Consecration 1.22–1.33, Retribution Aura 0.96–1.00 |
| Battle Stance (7165), not listed | 1.002 ± 0.001 | 1,158 on 59 mobs | 1.00 |

The 150 unlisted auras with at least 20 hits lie between 0.978 and 1.032, and those with 200 hits or more between 0.98 and 1.02. Before Defensive Stance was listed, auras that travel with it on warrior mobs showed part of its effect (Improved Blocking 0.95, Disarm 0.92, Curse of Recklessness 0.97). Touch of the Grave isn't changed by any listed aura. Judgement of the Crusader adds a fixed amount of Holy damage per rank, so its ratio depends on the hit's size, and Retribution Aura doesn't get it. Small hits round to whole numbers, so Consecration's ticks overstate a stance's ratio; the larger hits set the multipliers.

## The model's modes

```powershell
.venv\Scripts\python model\forever_prot_weights_model.py --inputs inputs\fpl_inputs_2026-12-09.json
.venv\Scripts\python model\forever_prot_weights_model.py --inputs inputs\fpl_inputs_2026-12-09.json --per-pull
.venv\Scripts\python model\forever_prot_weights_model.py --inputs inputs\fpl_inputs_2026-12-09.json --gear
```

| Flag | Meaning |
|---|---|
| `--inputs <json>` | CHAR, FIGHT, TALENTS and ASSUMPTIONS from the export. Values the file doesn't fill keep the model's numbers; both lists are printed first |
| `--char recorded`, `--char buff-independent` | The snapshot's sheet as it was taken, with the buffs it had then (the default; the header says how they differ from the pulls' buffs), or with only your own (then also no Mana Spring, no group or oil damage procs, and only your own stat multipliers) |
| `--per-pull` | Run the model once per recorded pull, with that pull's start mana and length, and average the weights (the stat-weight doc's method). Pulls the export marked to skip are left out and listed |
| `--gear` | Score every item you can use in your bags and bank by rerunning the model with it in place of what you wear, with the general-purpose weighting (buff-independent, averaged over the pulls, the mean of the multi-mob pull and single target), and print the upgrades |

With no arguments the model prints exactly what it printed before these modes existed (`tests/test_model_modes.py` checks it).

Gear mode reruns the model with all the changes from each swap. Rings and trinkets are compared with both occupied slots. A weapon comparison needs damage and speed for both weapons. Shield swaps account for gaining or losing a Mithril Spike using the model's calibrated damage and proc rate. An off-hand item that isn't a shield is listed as not scored, since the model keeps a shield's block, Holy Shield and spike. So is a shield when no shield is worn: the snapshot behind the model then has no shield's block to compare it with. Effects on either item that the model cannot price are listed.

Set comparisons use the current number of equipped pieces and apply each known bonus at its threshold. A four-to-three Krol'dok swap loses Resolve healing and retains the armor and Defense bonuses. A five-to-four swap retains Resolve and loses the stacking Stamina bonus: 1 Stamina a stack at 0.23 stacks a second, averaged over the pull. The Resolve estimate requires matching combat in one zone with at least 30 melee blocks while the set was equipped. The report gives a separate possible loss for bonuses whose thresholds are unknown. Hit losses use the miss rates in the inputs. When the modeled hit-dependent attacks had zero misses, a second score shows how the swap would fare with spare hit. Items within 0.05 Stamina-equivalents of the equipped choice are listed as about the same.

## Gear scores in tooltips (`build_item_scores.py`)

Builds the table that the item tooltips read: each item's value per encounter profile of one dungeon, against what you wear.

```powershell
.venv\Scripts\python pipeline\build_item_scores.py --inputs inputs\fpl_inputs_zulfarrak.json --report inputs\item-scores.md
```

`--inputs` is a single-zone `fpl_export.py` file. `--out` sets where the table is written (default `inputs\ItemScoreData.lua`), `--report` also writes a readable swap comparison, `--sv` and `--logs` override the export's SavedVariables and log discovery, and `--formulas` takes each ability's damage and hit chances from game formulas instead of the logs.

## Items you don't have yet (`prescore_items.py`)

Scores items from a list of their stats against your gear, so you can compare drops before you have them.

```powershell
.venv\Scripts\python pipeline\prescore_items.py --inputs inputs\fpl_inputs_zulfarrak.json --items config\candidates\levels_45_52.yaml --report inputs\prescore.md
```

`--inputs` is a single-dungeon export and `--items` a candidate list from `config\candidates\`. `--report` writes the table to a file as well as printing it, and `--sv` overrides the export's SavedVariables path.

## Upgrade plan by dungeon (`gear_plan.py`)

Scores a candidate list like `prescore_items.py` and turns the scores into a plan: a comparison of the dungeons and other sources, each one's items that beat what you wear, and the order of upgrades per slot. A score is the item's Stamina equivalents against the worn item, averaged over the export's recorded pulls.

```powershell
.venv\Scripts\python pipeline\gear_plan.py --inputs inputs\fpl_inputs_zulfarrak.json --items config\candidates\levels_48_60.yaml --harder 5 1.5 --report inputs\gear-plan.md
```

`--inputs` is a single-dungeon export and `--items` a candidate list whose items name a `place`. `--harder LEVELS HIT_SCALE` adds a second score against enemies that many levels higher whose hits are that many times as large, with ability values from game formulas; `--harder 5 1.5` on a Zul'Farrak export stands for enemies 2 to 3 levels above a level 48 character. `--report` writes the plan to a file as well as printing it, `--quiet` with `--report` prints one summary line instead of the plan, and `--sv` and `--logs` override the export's SavedVariables path and log discovery.

Read the plan with these limits in mind. Every score is for your current level and gear, so an item you can't equip for several levels is scored as if you wore it today. Procs, use effects and the set bonuses of a candidate's own set are not counted and are named in the last column. An item marked † replaces a piece of a set you wear: its score is for the first piece replaced, and a second swap loses further set bonuses that no row shows. Rerun the plan after a new recording or a few levels.

`config\candidates\levels_48_60.yaml` holds 326 items for levels 48 to 60 from eleven dungeons, crafting, vendors and the auction house, read from Wowhead on 2026-12-11. Its header comment says what was left out.

## Recorded pulls against other priorities (`rotation_report.py`)

Replays your recorded pulls with the shared priorities and a timed search, and compares the threat with what you did.

```powershell
.venv\Scripts\python pipeline\rotation_report.py --inputs inputs\fpl_rotation_level48_zulfarrak.json --reference-inputs inputs\fpl_inputs_zulfarrak_2026-12-09.json --refine --report inputs\rotation-comparison.md --json inputs\rotation-comparison.json
```

`--reference-inputs` is the export of the character at the level of the recorded pulls, needed when `--inputs` is at another level. `--report` writes the Markdown comparison, `--json` every proposed and recorded cast with its time, and `--addon-data` the in-game panel's table (`RotationData.lua`). `--step` (default 0.5 s) and `--beam-width` (default 128) set the timed search, and `--refine` repeats it at half the step and twice the width. `--formulas` takes damage and hit chances from game formulas, and `--sv` and `--logs` override the export's sources. The timed search keeps the casts outside the rotation (Cleanse, Righteous Fury) at their recorded times. When every sequence it kept has spent the mana one of those casts needs, the pull's search row is those casts alone, marked as pruned.

## A made-up fight (`rotation_theory.py`)

Finds the best priority for a fight you describe, with every ability's threat from game formulas. It needs an export for the character but no recording.

```powershell
.venv\Scripts\python pipeline\rotation_theory.py --inputs inputs\auto\Wailing_Caverns_20261209_2031_snap41.json --mob-level 20 --mobs 1 2 3 5 --report inputs\rotation-theory.md
```

`--mob-level`, `--mob-armor` and `--mobs` (default 1 2 3 5) set the enemies, and `--length` and `--start-mana` the pull (defaults: the export's median pull). `--recorded` uses the sheet with its buffs, and `--set KEY=VALUE ...` changes character or enemy values, such as `LEVEL=30 SP=120 MOB_RAW_HIT=500`. `--min-prevention 0.9` picks the highest-threat order that prevents at least 90% of the most damage any order prevents. `--shieldsworn` also runs each fight with the Shieldsworn talent. `--check EXPORT ...` compares the formula values with each export's log values. `--step` (default 0.5 s) and `--beam-width` (default 64) set the search, `--report` writes the result, and `--sv` overrides the SavedVariables path.

## Whole pulls, simulated (`pull_sim_report.py`)

Plays whole pulls event by event with `model/pull_sim.py`: every enemy swing, your swings and casts, Consecration ticks, procs, absorbs and mana changes, each rolled from the hit tables. [Pull simulator](model/pull-simulator.md) gives the rules and how close it comes to the logs.

```powershell
.venv\Scripts\python pipeline\pull_sim_report.py --inputs inputs\fpl_inputs_zulfarrak_2026-12-09.json --validate --report inputs\pull-sim-validation.md
.venv\Scripts\python pipeline\pull_sim_report.py --inputs inputs\fpl_inputs_zulfarrak_2026-12-09.json --advise --report inputs\pull-sim-advice.md
.venv\Scripts\python pipeline\pull_sim_report.py --inputs inputs\fpl_inputs_zulfarrak_2026-12-09.json --mob-level 50 --mobs 1 3 5 --length 40
```

`--validate` replays each recorded pull of the export with your casts and compares threat, damage, blocks, procs and mana with the log. `--advise` plays the same pulls with every priority order in place of your casts and picks one per encounter group; `--addon-data` also writes the picks as a `RotationData.lua`. With neither, the script plays described pulls: `--mob-level` (default: the export's), `--mobs` (default 1 3 5), `--length` (default 40 s), `--start-mana` (default 0.8 of your mana) and `--armor` (default: the level's) set them, and `--level` plays them as a character of another level. `--values log` takes ability damage from the export's log values instead of the game formulas, `--sheet buff_independent` uses the sheet without its buffs, and `--set KEY=VALUE ...` changes character or enemy values. `--runs` sets the simulated runs per pull (default 200 to validate, 30 to advise, 100 for a described pull) and `--seed` the random seed. `--report` writes the Markdown to a file instead of printing it, `--json` writes the numbers, and `--sv` and `--log` override the SavedVariables file and the combat logs.

## Pricing the Shieldsworn respec (`shieldsworn_respec.py`)

Runs each talent build that reaches Shieldsworn in each fight and reports threat and damage taken per second against your current build.

```powershell
.venv\Scripts\python pipeline\shieldsworn_respec.py --inputs inputs\auto\Zul_Farrak_20261209_0204_snap41.json --keep-pursuit --report inputs\shieldsworn.md
```

`--keep-pursuit` keeps Pursuit of Justice and prices the level 49 to 52 talent points instead of a respec. `--shared-cooldown` is the low case, where the strike's Shield Specialization proc shares the blocks' 3 s cooldown. `--mobs` (default 1 2 4), `--length` and `--start-mana` set the fights, `--step` and `--beam-width` (default 8) the search, `--report` writes the table, and `--sv` overrides the SavedVariables path.

## Talent order to 60 (`talent_path.py`)

Orders the talent points from the saved build to level 60, one per level. It reads the talent tree from the snapshot (tab, row, rank and rank text of every talent), runs each build through the rotation simulator in each fight, and values it against the saved build in Stamina equivalents: percent time to die plus percent threat, over the same for one point of Stamina. The order chosen is the one whose builds are worth most summed over the levels, so a talent that pays at its last rank, or sits in a row that opens later, is weighed against points that pay at once. The report gives the talent for each level, the build's value, its threat and damage taken in each fight, and the next best point.

```powershell
.venv\Scripts\python pipeline\talent_path.py --inputs inputs\auto\Zul_Farrak_20261209_0204_snap49.json --drop "Pursuit of Justice" --jobs 4 --report inputs\talent-path.md
```

`--drop TALENT` adds a second order with that talent's points freed and spent at the current level, to price keeping it. `--to-level` (default 60) ends the order sooner. `--mobs` (default 1 2 4), `--length` and `--start-mana` set the fights (defaults: the export's median pull). `--threat-weight` (default 1) is the percent threat counted per percent time to die, `--iron-creed-reduction` sets Iron Creed's damage reduction per rank in percent (default: the rank text's), and `--shared-cooldown` is the low case for Shieldsworn, as in `shieldsworn_respec.py`. `--end-weight` is how many levels the last build counts for when the order is chosen (default: one for each level before it). `--beam` (default 6) is the number of builds extended at each level, `--priorities` (default 12; 0 for all) the number of priorities kept from each probe build for the search, `--step` (default 0.5 s) the simulator's time step, and `--jobs` the number of processes. `--report` writes the table, and `--sv` overrides the SavedVariables path.

Stats, spell ranks and enemies stay the export's at every level; only the talents change. The script's docstring lists what each talent is taken to do; a talent it has no number for is never picked, and the report names those.

## Consumables by value per gold (`consumables.py`, `auction_prices.py`)

Values every consumable in `config\consumables.yaml` with the stat model on the export's character, in Stamina equivalents while its effect is up, and divides by what keeping it up costs per hour at Auctionator's last scanned prices. The report starts with what to buy in order: each row adds a consumable or puts a better one of the same group in its place, most value per gold per hour first. Elixirs, food, weapon oils, scrolls, potions and armor kits follow in full.

```powershell
.venv\Scripts\python pipeline\consumables.py --inputs inputs\auto\Zul_Farrak_20261209_0204_snap49.json --report inputs\consumables.md
```

`--prices` names the `Auctionator.lua` to read (default: the one beside the SavedVariables file the export names), and `--realm` the realm in its database (default: the one with the most prices). `--level` lists what is usable at another level; the values stay the export's character's. `--config` reads another consumables file, and `--report` writes the tables.

`auction_prices.py AUCTIONATOR_LUA [ITEM_ID ...]` prints the realm, the number of priced items and the listed items' prices. It reads Auctionator's price database in its version 8 format: each realm's strings of CBOR, with the last scan's lowest price per item. Auctionator writes the file when you log out or type `/reload`.

## Talent order and consumables in game (`advice_data.py`)

Writes `AdviceData.lua` (`FPLAdvice`), the table the addon reads for the talent line on the rotation panel and for the consumables in its prep list. The talent part is `talent_path.py`'s order from the saved build, one talent and rank per level. The consumable part is `consumables.py`'s table by group, each group's items best first, with the item the buying order holds for the group within a budget.

```powershell
.venv\Scripts\python pipeline\advice_data.py --inputs inputs\auto\Zul_Farrak_20261209_0204_snap49.json --out inputs\AdviceData.lua --plan inputs\auto\talent-plan.json
```

The talent search takes a minute or more, so `--plan` names a file that keeps the order between runs. The order is searched again when the file is missing or another character's, when the saved build is neither the plan's start nor the build after one of its steps, or when the character is three levels past the level the plan was made at. `--replan` searches it whatever the file holds, and `--jobs` (default 2) is the number of processes the search uses. Without `--plan` every run searches.

A group lists only the consumables the addon can tell are up: those with a buff ID in `config\consumables.yaml`, and food, where any Well Fed buff counts. Weapon oils and sharpening stones are left out, and so is a consumable whose buff the export would stop on. `--budget GOLD` (default 0.5) is the gold per hour the buying order may spend; a group's item within it is the one the addon names when the bags hold none of the group. `--prices` and `--realm` are as in `consumables.py`; without a price file the groups name nothing to buy. `--sv` names another SavedVariables file.

The table holds the character's GUID, and the addon ignores another character's. `fpl_refresh.py` runs this script after the rotation orders.

## Attack outcomes by level gap (`level_gap_outcomes.py`)

Counts dodge, parry, miss, glancing and crit for your attacks by enemy level minus your level. `ability_formulas.py` takes its measured avoidance and glancing from this table.

```powershell
.venv\Scripts\python pipeline\level_gap_outcomes.py <log> [<log> ...]
```

`--guid` gives your player GUID (default: the one in the SavedVariables snapshots), `--min-n` the fewest attacks a row needs (default 40), and `--sv` another SavedVariables file.

## Reckoning and Redoubt proc rates (`reckoning_rate.py`, `redoubt_rate.py`)

`reckoning_rate.py` measures Reckoning's proc chance per block and per critical hit taken, by talent rank. `redoubt_rate.py` measures Redoubt's proc chance by what hit you. [Parser validation](parser-validation.md) has the results.

```powershell
.venv\Scripts\python pipeline\reckoning_rate.py --player <name> --since 2026-12-01 <log> [<log> ...]
.venv\Scripts\python pipeline\redoubt_rate.py --guid Player-... <log> [<log> ...]
```

`--window` sets the seconds between a hit and the proc it causes. `reckoning_rate.py` takes your character's name with `--player` (default Phiir) and only logs from a date on with `--since`. `redoubt_rate.py` takes your player GUID with `--guid`.

## Background refresh (`fpl_refresh.py`)

Rebuilds the gear scores, the rotation orders and the advice table (talent order and consumables) from the latest snapshot and the most recent dungeon run recorded with logging, and installs them. They show in game after the next `/reload`. The talent order is kept in `inputs\auto\talent-plan.json` and searched again only when `advice_data.py`'s rules say so, so most refreshes spend a few seconds on it. A failed advice step leaves the installed advice table as it is and doesn't hold back the gear scores and rotation orders.

Each refresh also rewrites the upgrade plan, `inputs\gear-plan.md`, from the same export with `gear_plan.py --harder 5 1.5` and the list `config\candidates\levels_48_60.yaml`. The plan is a report to read: the addon doesn't load it. The step takes about a minute, and a failure leaves the last plan and holds back nothing else.

```powershell
.venv\Scripts\python pipeline\fpl_refresh.py --watch
```

`--watch` keeps running and refreshes after each save of the SavedVariables, checking every `--interval` seconds (default 15). `--no-deploy` builds the tables without installing them, `--fast` skips the rotation search's second pass, and `--sv` names another SavedVariables file. `tools\install-refresh-task.ps1` registers `--watch` as a scheduled task at logon, and `-Remove` deletes it.

`tools\deploy.ps1` copies the addon into the game. `-Destination` is the installed addon folder (default: the `_forever_` AddOns folder under Program Files (x86)), and `-ScoreData`, `-RotationData` and `-AdviceData` name the generated tables to install instead of `inputs\ItemScoreData.lua`, `inputs\RotationData.lua` and `inputs\AdviceData.lua`. A table that doesn't exist yet is skipped; the addon then runs on what it ships with.
