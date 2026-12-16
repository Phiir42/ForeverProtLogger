# PC tools

The Python scripts that read the native combat log and the SavedVariables, and the model modes that use their output. The [README](../README.md) covers install, gear scores and commands.

## Mana affordability (`mana_probe.py`)

After a session and logout or UI reload, run from the repository root

```powershell
.\.venv\Scripts\python.exe pipeline\mana_probe.py > inputs\mana-probe.json
```

The default inputs are the configured SavedVariables and native log directory.
To compare a backup, pass the save path followed by one or more log files or
directories. Include archived logs explicitly when needed. The report reads
[mana probe rows](savedvariables-schema.md#mana-affordability) and does not
change the save, logs or rotation. A save without probes produces an error.

The `recovery` array separates the first readable combat-exit balance from a
subsequent Drink or Refreshment observation. `delay` is seconds after combat.
With aligned clocks and stable native mana, `difference` is addon minus native
mana. A different maximum mana prevents the comparison. Missing Drink observations
cannot establish that no drink was used. These rows never alter combat estimates.

The tool estimates the clock offset per pull using unique nearby player
successes of the same spell. It rejects inconsistent offsets, requires
two distinct native timestamps for coarse clocks and accepts a single
anchored match only within 100 ms. It excludes readings within 250 ms
of player casts or recorded resource changes and windows with changing
mana or maximum. `bracketed` requires matching player readings before and
after the sample within 250 ms. `nearby` has only one side within 100 ms.
Treat nearby results as weaker evidence. Neither rules out unlogged changes.

Check `totals` for missing matches and capture limits. Each spell's
`flags_*` counts include all rows. Of the unaligned pulls, `no_casts` have no
saved casts and `unmatched_casts` have no reliable match. Counts prefixed
`inferred_` use archived tooltip coverage when the preceding snapshot lost
its spellbook and has no saved IDs. They also count toward `unconfirmed_rank`.
Other comparisons require an observed rank in the preceding snapshot.
Both groups require a recorded fixed cost and either usable
with explicit no shortage or a shortage without a contradictory positive
usability result. Inspect `conflicts` for timing, discounts and target
conditions. Zero conflicts with no shortage samples cannot validate a rank.

`thresholds` separates spell IDs, prices, evidence groups and flags. It reports both row counts and
distinct pulls plus the observed mana range. A single pull can supply multiple rows and groups.
`reserves` tests a hypothetical cast of Consecration with Holy Shield due, all three ground ranks
allowed and no other mana commitment. The direct rule uses the cast's own usability and shortages
at higher ranks. The bounded rule requires a usable probe priced at least as high as the total.
`over` spends the reserve, `under` skips or chooses a lower rank than needed and `match` agrees with
the highest rank affordable at the native balance. Missing checks and contradictory bounds are separate.
The inputs are sampled states, so these counts do not measure what the player actually cast.

## Combat log parser (`parse_combatlog.py`)

`parse_combatlog.py` reads events and groups them into pulls.
`combatant_info.py` reads boss character records, compares successive
builds and attaches the records to pulls. `combat_summary.py` computes
aggregate rates, fitted coefficients and sampling errors. The command
and Python imports through `parse_combatlog` work for all three.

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
| `effects` | Debuffs on the player and effects from other players or pets on enemies involved in the pull. See the timeline fields below. |
| `me_at_start` | Your HP, AP, spell power, armor and mana from the log's advanced block |
| `buffs_at_start` | Auras on you at the start. Auras applied before the log file started are missing. |
| `attackers` | GUID → name, NPC ID, level, armor, swings and specials aimed at you |
| `incoming_melee` | Outcome counts (miss, dodge, parry, block_full, block_partial, block_absorbed, crit, crush, hit, absorb_full) split by state: `none`, `hs` (Holy Shield), `redoubt`, `both`. `block_absorbed` is a swing logged as absorbed in full that your shield spike answered within `pulls.spike_after_block_s`: a block whose remainder Light's Fury absorbed. Without a shield spike such a swing stays `absorb_full`. |
| `incoming_arc` | The same swings by where the attacker stood, `front` (within 90 degrees of your facing) or `behind`, each split by the same states. The positions are the advanced blocks' nearest in time to the swing; a swing with either one more than `pulls.position_max_age_s` (3 s) away is in neither. An enemy behind you is never dodged, parried or blocked ([evidence](validation/2026-12-08-to-11.md#enemy-swings-from-behind-2026-12-11)). |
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

Each `effects` row identifies the source and target by GUID and name, the spell by ID and name, and the native buff or debuff classification in `kind`. The model export includes these rows in `per_pull` with `rank` from the saved spellbooks when the ID matches. A missing rank or stack count stays null.

Times are seconds relative to pull start. `start` and `end` bound the observation within the pull. `changes` preserves the order of applications, refreshes and stack changes. A carried row starts at zero and `observed_at` gives the last pre-pull observation. A refresh or dose can be the first evidence of an effect. `ended_by` distinguishes removal, death, a log or zone reset and an ambiguous removal. If the log gives no caster for a removal with several possible sources, the timeline stops counting all those copies. An unobserved end stays null.

`hits` counts hostile damage events against you during a player debuff and your damage events against the affected enemy during an external effect, grouped by attack name. A hit can appear under more than one effect. The parser retains effects removed up to 50 ms before a party kill for the killing blow. These observations do not change the coefficient filters in `checks.target_effects`.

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

By default it takes the latest complete snapshot and every pull since your last level-up, gear change or balance patch (with an older `--snapshot`, up to the next change after it), finds the combat logs that cover those pulls, writes `inputs\fpl_inputs_<date>.json`, and prints how each value differs from the one in the model. When it takes the latest snapshot and that snapshot's stats can't be cleared of buffs for one of the reasons below, it uses the newest earlier snapshot that can be and prints a note naming both; with `--snapshot`, or when no earlier snapshot clears either, it stops instead (exit status 2) and lists what it can't value, with spell IDs, names and tooltip text: a buff that isn't in `constants.yaml`'s `buffs` table, an oil or stone on your weapon that isn't in `weapon_buffs`, or a buff whose values come from its tooltip when that text holds a number the export doesn't read. Add them and run it again. The buffs of the elixirs, flasks, scrolls and potions in `config\consumables.yaml` count as in the table, with that file's effects, and any food's Well Fed is read from its own text. Elixir of the Mongoose and Elixir of the Grizzly are the exceptions: their melee crit has no key in the buff table, so a snapshot taken with one up still stops. It also stops when the snapshot lists no aura but its stats show buffs: an attack speed faster than the main-hand weapon's, or the same stats as another snapshot at that level that listed buffs, your own included, whose effects show in the recorded stats. Resistances, periodic mana and an oil on the snapshot's own weapon don't count. The addon keeps only the auras it could read, so the buffs on such a snapshot are unknown. Snapshot #12 of 9 December is one: its stats equal #11's, which had Arcane Intellect, your own Blessing of Kings and Warchief's Blessing. When the attack speed without the removed buffs still differs from the weapon's own, the export prints a note. Another paladin's Blessing of Kings is kept as your own, since it multiplies stats the same way, and the export prints a note.

| Flag | Meaning |
|---|---|
| `--since`, `--until` | Pulls starting in this window (local time, e.g. `2026-12-09T02:04`) instead of since the last change |
| `--instance` | Only pulls in this instance or zone (`any` = any instance) |
| `--min-mobs` | Only logged pulls with at least this many attackers |
| `--snapshot` | The snapshot to use (default: the latest complete one) |
| `--restored` | With `--snapshot`, accept a snapshot the addon slimmed: its stats are whole, and the item tooltips and talent texts it lost are filled from the text archive and from unslimmed snapshots. For replaying pulls with the sheet of their day (`pull_sim_report.py --validate`, `sim_errors.py`), not for gear scores. |
| `--list-snapshots` | List saved snapshots, their level and zone, and the number of pulls recorded under each. A complete snapshot that lists no aura is marked `no auras listed`. Pulls that started before the first complete snapshot are counted on a line of their own. Reads SavedVariables only. |
| `--logs` | Use the specified files. By default the exporter finds logs that cover the pulls in both the active Logs folder and the configured Warcraft Logs archive. |
| `--sv` | Another SavedVariables file |
| `--out`, `--no-write` | Where to write the file, or don't write it |
| `--no-diff` | Don't print the differences |
| `--bootstrap` | Resamples for the standard errors (default 200, in `constants.yaml`) |

If you changed gear after a dungeon and have no pulls in the new gear, the exporter suggests an earlier snapshot with logging on. Use `--list-snapshots` to see the recorded history. For the saved 9 December Zul'Farrak run, `--snapshot 2 --instance "Zul'Farrak"` selects the level-47 gear window.

For matched boss pulls, `checks.boss_encounters` compares the player's logged attributes and armor with the selected sheet. Each row also includes max health, max mana, spell power and armor from the preceding native advanced block, with its age. These diagnostic readings can include group buffs and leave the buff-independent sheet intact.

For Inspiration, the exporter looks within one hour for complete snapshots without a percentage armor buff. It matches character, level, equipped links, talents, Agility and flat armor buffs. The readings must agree and fall within 1% of the percentage estimate. The armor note identifies the nearest matching snapshot. Without a reliable match the exporter divides armor by the listed multiplier. The time and error limits are conservative choices for this comparison.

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
- Righteous Fury. `RF_ALL` and `RF_HOLY` come from the tooltip. To measure mitigation, the exporter matches each whole NPC swing with the player's armor reading for that same hit. It uses the latest known buff observation at the hit, including casts and removals during combat. In Zul'Farrak the swings landed at 0.883 of armor-only damage with Righteous Fury active and 1.004 with it inactive. [Replay details](validation/2026-12-08-to-11.md#zulfarrak-replay-on-9-december)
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

`per_pull.attack_power_calibration` identifies the equipped main hand,
the amount subtracted from logged attack power, the number of matching
readings and the total number of distinct log timestamps compared. It
requires three matching readings and a strict majority for that item in
the same log. Otherwise the exporter uses `checks.log_attack_power_offset`
for the whole file. See the [weapon comparison](parser-validation.md#attack-power-by-equipped-item-15-december-2026).

The diff lists each value beside the model's and marks it `*` when the change is larger than its standard error (any change, for values without one), and `P` when the model's number was measured before a patch changed it. The model file is never edited: copy a value in by hand, or run the model with `--inputs`.

### Modules of the export

`fpl_export.py` holds `build` and `main`; the rest is in these modules.

| Contents | Module |
|---|---|
| Shared names (paths, `Stop`, `V`, `rnd`, `load_constants`) | `fpl_common.py` |
| SavedVariables, with `lua_array_value`, `unit_stat` and `helpful_auras` | `fpl_sv.py` |
| Combat logs | `fpl_logs.py` |
| Snapshot: talents, spellbook; Items | `fpl_items.py` |
| Buffs | `fpl_buffs.py` |
| CHAR; Block value check | `fpl_char.py` |
| Conversion factors; Tooltip damage values | `fpl_fits.py` |
| Values from the combat logs, with `pull_buff_ids` | `fpl_logvalues.py` |
| Sections | `fpl_sections.py` |
| Model and diff; Main (`build`, `main`) | `fpl_export.py` |

No module imports a later one in this table. `fpl_export.py` re-exports every name the modules
define, so `fe.<name>` works as before. A `mock.patch.object(fe, ...)` reaches only lookups in `fpl_export.py`
itself: the tests patch `load_sv` and `load_constants`, which `build` and `main` call there. A new test that
patches a name used inside one of the modules has to patch that module.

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

Use `/fpl threat` to check Righteous Fury and combat logging before a run. During the pull it reports numeric samples and any reason the recorder stopped. The `value_samples` field counts stored samples with a numeric threat value, including zero. `aggro_losses` counts observed transitions from tanking to not tanking the same target with readable values on both sides. The command reports the `zero_threat_losses` subset separately as uncertain. Older records without this field show the combined count. Target switches and gaps start a new comparison.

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

For a named encounter, the PC groups recorded swings by zone, boss and whether adds were
present. The same level weights as the rotation report apply. The share of physical swings
determines how often a block is possible. Damage shares also account for the hit size of each
enemy. Missing schools count as physical. The report gives the sample for encounters with
elemental swings. Resistance values use the Classic formula and have limited validation on
Forever. See [boss gear scores](parser-validation.md#boss-gear-scores-by-swing-school-15-december-2026).

The report's **Before selling gear** table lists bag and bank locations,
the best displayed swap for each saved variant, and which complete sets
use it. It includes tools outside the combat model. Check crafting, travel
and other utility separately. Duplicate locations do not imply that a set
requires every copy. The report uses the saved bank scan, which may be older
than the character snapshot.

**Complete sets without one copy** excludes each piece in a winning set from
all slots, then finds the best remaining tested result for that goal. A ring
in another bag slot can still substitute. The mana comparison keeps the 5%
threat limit. A limited search can miss a better substitute. Each comparison
assumes you keep every other piece.

Builds the table that the item tooltips read: each item's value per encounter profile of one dungeon, against what you wear.

```powershell
.venv\Scripts\python pipeline\build_item_scores.py --inputs inputs\fpl_inputs_zulfarrak.json --report inputs\item-scores.md
```

`--inputs` is a single-zone `fpl_export.py` file. `--out` sets where the table is written (default `inputs\ItemScoreData.lua`), `--report` also writes a readable swap comparison, `--sv` and `--logs` override the export's SavedVariables and log discovery, and `--formulas` takes each ability's damage and hit chances from game formulas instead of the logs. `--history` names the dungeon history (default `inputs\auto\dungeon-history.json`): the 1, 2-4 and 5+ attacker profiles are scored against the enemy level, swing damage, swing rate and number alive of all its pulls near your level, and the report states the sample. The same weighted fight shapes supply starting mana and duration. The script runs the cumulative order through
`pull_sim` to sample damage before each block and the available Light's Fury absorb. It uses those samples
for block damage and Retribution Aura across equipment swaps. On the 2-4 and 5+ attacker profiles it also
runs each item stat through the event simulation of those pulls (`gear_comparison.event_corrections`,
40 paired runs per shape, with the group healer `incoming_healing.GROUP_HEALER` and survival measured by how
low your health falls) and adds the difference from the rate model, per point, to the rate model's
survival and threat. The rate model in that comparison uses the sampled blocks too, so the corrections add
to them. `--rate-only` leaves the corrections out.
The export still supplies damage schools and the timing of aura changes. Without the file each profile
uses the export's own pulls.

## Items you don't have yet (`prescore_items.py`)

Scores items from a list of their stats against your gear, so you can compare drops before you have them.

```powershell
.venv\Scripts\python pipeline\prescore_items.py --inputs inputs\fpl_inputs_zulfarrak.json --items config\candidates\levels_45_52.yaml --report inputs\prescore.md
```

`--inputs` is a single-dungeon export and `--items` a candidate list from `config\candidates\`. `--report` writes the table to a file as well as printing it, and `--sv` overrides the export's SavedVariables path.

## Item effect coverage (`effect_coverage.py`)

Lists every effect line on your worn, bag and bank items and on candidate lists, and what each counts as:
counted (with where its proc rate comes from), no fight value (with the reason), read by other code, or unread.
An unread line needs a rule in `model/item_effects.py`.

```powershell
.venv\Scripts\python pipeline\effect_coverage.py --inputs inputs\fpl_inputs_zulfarrak.json --items config\candidates\levels_48_60.yaml --report inputs\effect-coverage.md
```

`--inputs` is a model export, `--items` a candidate list (repeat it for several), and `--report` writes the
report to a file as well as printing it. A proc's rate is the tooltip's own number when it gives one. Otherwise
it is your logs' rate once they hold enough procs of a worn item (`defense_calibration.py`, shown in
`defense-validation.md` as `proc_<item id>` rows), else Wowhead Forever's "Proc chance" or "procs per minute",
else wowsims/forever's table in `config/proc_rates.yaml`, and last a default (`item_effects.DEFAULTS`) with a
wide error that widens the gear score's margin.

## Upgrade plan by dungeon (`gear_plan.py`)

The plan compares sources, lists their upgrades and gives the order of upgrades per slot.
Both candidate tools accept `--history` (default `inputs/auto/dungeon-history.json`).
They use the same level-weighted enemies, simulated blocks and stat corrections as
the tooltip builder where available. The plan averages the change in Stamina equivalents
using each pack profile's cumulative weight and the recorded pull count for other profiles.
The encounter table shows gains above 0.5 Stamina equivalents for items that neither average would list.
Its gains come from the ordinary profiles. Missing comparisons stay unknown and the place totals exclude
these items. Check the required level, set losses and effects the model cannot price before keeping a drop.
The plan shows swaps that change sign between zero and 20 stacks in a separate table. The
harder-enemy calculation changes the enemy and omits corrections fitted to the original
fight. The refresh shares the original measurements and the cumulative rotation search
between processes in its temporary directory. It checks the export and the character's
history with enemy profiles applied before reusing the results. The rotation report
retains the original ability values even when the event simulation chooses another order.
Each score carries its margin (± in the tables), averaged over the profiles with the score's weights. Armor whose
list entry has an `armor_type` other than plate is marked ‡ as loot meant for other classes and stays out of the
place totals and the upgrade order.

```powershell
.venv\Scripts\python pipeline\gear_plan.py --inputs inputs\fpl_inputs_zulfarrak.json --items config\candidates\levels_48_60.yaml --harder 5 1.5 --report inputs\gear-plan.md
```

`--inputs` is a single-dungeon export and `--items` a candidate list whose items name a `place`. `--harder LEVELS HIT_SCALE` adds a second score against enemies that many levels higher whose hits are that many times as large, with ability values from game formulas; `--harder 5 1.5` on a Zul'Farrak export stands for enemies 2 to 3 levels above a level 48 character. `--report` writes the plan to a file as well as printing it, `--quiet` with `--report` prints one summary line instead of the plan, and `--sv` and `--logs` override the export's SavedVariables path and log discovery.

Read the plan with these limits in mind. Every score is for your current level and gear, so an item you can't equip for several levels is scored as if you wore it today. Procs, use effects and the set bonuses of a candidate's own set are not counted and are named in the last column. An item marked † replaces a piece of a set you wear: its score is for the first piece replaced, and a second swap loses further set bonuses that no row shows. Rerun the plan after a new recording or a few levels.

`config\candidates\levels_48_60.yaml` holds 326 items for levels 48 to 60 from eleven dungeons, crafting, vendors and the auction house, read from Wowhead on 2026-12-11. Its header comment says what was left out.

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
[elemental swing comparison](parser-validation.md#elemental-swings-15-december-2026).

Run `.\.venv\Scripts\python.exe pipeline\enemy_profiles.py` to rebuild `inputs/auto/enemy-kinds.json` and `enemy-kinds.md` by hand; the watcher runs it after the dungeon history. It reads every current and archived combat log, keeps what it read per file in `inputs/auto/enemy-scan.json` and reads a file again only when its size or modification time changes. Each kind of enemy (NPC ID) gets its hit before armor relative to the level curve, spread, seconds between swings, swings at you per second of contact, spell damage per second by school, lifetime and health, each shrunk toward the pooled value by its sample. The report also gives the held-out check: each log predicted from the others. Evidence: [parser validation](validation/2026-12-14.md#enemy-kinds-by-npc-id-14-december-2026).


## Projected dungeons (`upcoming_dungeons.py`)

The gear scores, the gear plan and the ability orders add pulls for dungeons you have not recorded. Each is one of your recorded pulls from the highest-level dungeons with its enemies replaced by creatures of the dungeon, listed in `config/dungeon_npcs.txt` from Wowhead's Forever zone pages. A dungeon counts when the level you would run it at is within 4 levels of yours, and the dungeons in range together weigh half as much as the recorded pulls they were built from. The rotation report lists them under "Projected dungeons". Each recorded enemy keeps its class: elites become the dungeon's elite trash and ordinary adds its ordinary creatures, and some enemies switch class so that the dungeon's share of ordinary enemies follows the share of ordinary creatures it lists. To add a dungeon, add its zone id to `ZONES` and its creatures to the list, with ordinary ones of 1,000 health or more. Evidence: [parser validation](validation/2026-12-14.md#projected-dungeons-14-december-2026).
## Post-dungeon performance (`performance_report.py`)

**Mana available for recorded casts** checks how often a balance difference changes
whether a paid instant cast meets its modeled mana cost. It excludes missing balances,
free spells, cast-time spells and payments after a replay violation. A separate check
compares the highest affordable Consecration rank after reserving one Holy Shield
with each balance. It tests sensitivity to mana alone, regardless of cooldowns and
the rotation objective. It cannot establish which button the addon highlighted.

**Iron Creed coverage** compares logged buff windows with six seconds after
each Holy Strike. Uptime counts overlapping refreshes once. Damage uses the
order of hits and aura changes in the log, including events at the same
timestamp. The report counts the remaining duration of an aura carried into
combat and clips windows at pull end. It leaves coverage unknown when an end
is missing more than 50 ms past its expected time. No mitigation is added
to the rotation search by this comparison.

The melee comparison matches each swing to a unique landed copy with the
same attacker, timestamp and damage fields to read the player's armor. It
groups normal and crushing swings separately by pull, attacker and armor,
excluding pulls with a recorded Righteous Fury change. It uses the same
minimum base damage as the Improved Righteous Fury check. Each side needs
at least two eligible swings. Reduction is one minus the mean damage-to-base
ratio with Iron Creed divided by the corresponding mean without it.

The rotation comparison generated with `--addon-data` includes **Consecration
by opening mana** for measured encounter plans. A limit of Skip excludes the
spell from the order. None in the Casts column means the simulation did not
cast it, even if the priority allowed it. Read mixed ranks from left to right.
The forecast uses the simulated net spend, including mana returned during the fight.

**Starting mana plans** in `accuracy.md` compares the ending mana predictions
of the selected and full-mana plans using the same native starting balance.
The table appears for uniquely matched partial-mana openings with both native
balances and a stable, eligible encounter profile. A band mismatch still counts
in prediction error. The table separates pre-pull readings from readings taken
at combat start. It measures forecast accuracy regardless of the spells cast.

**Moving Holy Strike** isolates the effect of changing strike times on those
physical swings. A single eligible swing is enough because the comparison
assumes the rank 1 reduction of 2%. It requires a same-level replay without
issues, no player death, a rank 1 pull snapshot, Righteous Fury carried into
the pull without changes and a matching Iron Creed application or refresh
within 25 ms of each successful strike. The comparison undoes the recorded
reduction before applying six-second windows to both schedules. Overlapping
windows count once. Positive values mean more damage taken with the suggested
timing. The comparison does not affect search ranking.

**Recovery after payment** uses the first uncapped native reading strictly after
payment and before five seconds, then the balance before the next paid cast.
It subtracts logged returns between those readings, including returns already
reflected in the final reading. This check requires a snapshot with both regeneration
rates and does not need the cost of the first spell. Its sample count differs from
the prepayment comparison. A positive difference does not prove an unlogged proc.
For intervals longer than five seconds, the report also tests three extra amounts
of recovery using each pull's positive spirit rate. Closer and farther compare
absolute errors against the unadjusted prediction. Ties count in neither column.
These scenarios do not change the mana available to the rotation search.

**Regeneration between payments** compares the prepayment balances of consecutive paid
casts. The first cost comes from the modeled spell rank. Logged mana returns after the
first payment and before the next one are subtracted in native event order. A free cast
does not restart the five-second rule. The report excludes capped or missing balances,
observed mana cap changes and overflow. The spirit rate uses the pull's same-level
snapshot when available, then the reference snapshot, then the character model.
The extra rate is the difference between total and casting regeneration.

If a Holy Shield cast matches the recorded application within 25 milliseconds, an
early removal with one last known charge ends the estimate of extra block refunds.
Later logged refunds remain in the replay. Moving the cast outside that tolerance
uses the simulated charges to estimate additional returns.

**Consecration ranks** counts native cast successes by spell ID, including pulls excluded from replay.
It changes only the last Consecration in each eligible pull, once per cheaper comparable rank.
The alternatives preserve cast timing and verified payment order. Compare ending mana with the
spell cost difference to see how much of the saving survived the mana cap. The threat difference
is a total for that pull. It cannot show whether an individual enemy would have switched targets.

**Dungeon alternatives** plays each run 30 times with recorded casts, each encounter
group's chosen order and its mana-matched order. Each pull in each trial gets a
distinct seed. All three plans use that seed for the same pull. The Auto and Wisdom
comparisons use the same method.

Recorded casts start each pull at the recorded mana. To compare a plan, subtract
the mana the recorded casts left from what the plan left on that same trial of
the previous pull. Add the difference to the next recorded opening, bounded by
zero and the mana cap. Identical casts therefore preserve the recorded opening
even when random refunds vary between trials.

A recorded or simulated death, a missing pull, a log or zone change or a pull
without a mana reading ends a stretch. The next pull opens at its recorded mana.
The comparison assumes extra drinking up to the lower of 40% of maximum mana
and the recorded opening, at 5% of maximum per second. Elapsed threat per second
includes recorded gaps inside stretches and extra drinking. Health, seal,
cooldowns and Holy Shield reset to their recorded starting conditions. The
intervals measure simulation noise only.

**Consecutive pulls** compares the recorded sequence, the threat search and the reserve search on each clean replay. Each also gets variants that omit the last Consecration, use a cheaper final rank or omit all Consecrations. Every sequence must still meet the pull's prevention requirement. The search carries absolute mana forward, caps it at the next pool and replays each candidate at that balance. It drops dominated paths and keeps up to 64 by accumulated threat per elapsed second. This bounded search can miss a better sequence.

The elapsed time includes fixed fight lengths, recorded gaps and extra drinking. A gap credits spirit regeneration five seconds after the last mana payment, with no assumed drink during the gap. If a cast would fail for mana, the drinking scenario adds enough time before that pull to fund the schedule at an assumed 5% of maximum mana per second. This continuous approximation omits tick timing. The first pull always starts at its recorded or projected balance. The comparison without extra drinking rejects unaffordable sequences. Other conditions, including initial cooldowns, come from each replay. A failed replay, missing pull, overlap or log boundary interrupts the sequence. These estimates cannot establish a faster clear.

**Prediction accuracy** shows mean signed and absolute errors. A historical baseline predicts duration and the fraction of maximum mana spent from prior pulls of the same profile in this report. The live advisor uses the installed profile's median simulated net spend and duration, the player's opening mana and observations made during combat. Live errors cover the configured character across the retained history, including other zones, builds and player choices. They can include changes in rotation or group composition. They do not update spell coefficients.

The mana audit compares prepayment balances on instant casts at the exported level. Expand each pull for modeled costs, recorded gains, regeneration boundaries and the native balances of unaffordable casts. A cast-time spell reports its native balance at completion. The replay charges Hammer of Wrath at completion and uses the observed duration when the native start matches. Warchief's Blessing contributes the saved tooltip rate when the pull starts with the buff in a confirmed party instance. A Holy Shield activation within 25 ms of the recorded start retains the logged refund during that window. A different cast schedule still depends on modeled charges. The audit never supplies extra mana to make a failed replay pass.

**Encounter trials** is the [pull simulator's](#whole-pulls-simulated-pull_sim_reportpy) priority-order search on each encounter group's recorded pulls, 30 runs per order: the enemies, their swings, your movement and your starting mana are the recorded ones and only your casts change. Each group gets the pick (the most threat among orders that take no more damage than your recorded casts do in the same simulation), the six orders with the most threat, and the mana-matched pick, where every cast must leave the mana your casts ended the pull with. A simulated order casts in the instant an ability is ready, so its gain over your casts is an upper limit. The section does not compare gear or talents (the item scores and `talent_path.py --nearby` do) and has no Seal of Wisdom plans (**Single-target seal decisions** covers those). It does not change the in-game rotation panel. `pipeline/pull_alternatives.py` builds both sections.

Trials sample Krol'dok Resolve and Stamina stacks using measured rates with 20 prior observations at 75% and 50% respectively. Resolve uses the profile's mean healing per block. Shadow Oil uses the observed bolt ratio and mean damage when a majority of the group's starts show that coating. This assumes immediate bolts. Active trinket use is excluded. The confidence intervals omit uncertainty in mechanics, fitted rates and encounter inputs.

For each replay without warnings, the report compares the highest threat found with a sequence that finishes with at least the replay's modeled mana. Both keep utility casts fixed and preserve modeled damage prevention. Mana may fall below the target during combat. The search checks the final balance after regeneration and refunds. A gap requires consecutive native pull numbers in the same log. The model starts each pull independently and makes no assumption about drinking or regeneration between pulls.

Pass a single dungeon export with `--inputs`. The report shows recorded casts, hostile damage, mana readings and target tanking samples. Each pull gets its own timed search. The search preserves utility casts and requires the replay's modeled damage prevention. It can use more mana. Rows with global cooldown warnings are excluded from the combined threat estimate.

```powershell
.venv\Scripts\python pipeline\performance_report.py --inputs inputs\auto\Blackfathom_Deeps_20261211_1609_snap79.json
```

`--out` sets the Markdown path (default `inputs/dungeon-performance.md`). Use `--sv` for another SavedVariables file and `--logs` for one or more native log paths. When the character level differs from the recorded level, supply the same pulls exported at the recorded level with `--reference-inputs`. Without that reference, the report still shows recorded observations.

## Recorded pulls against other priorities (`rotation_report.py`)

Both reports include a separate single-target projection. The model averages the export's single-target encounters, uses the snapshot's formula damage and starts with ready cooldowns and either no seal or a fresh Fury. It compares five policies at four mana levels and ten target lifetimes. All use the same spell order. A winner must preserve Fury's ending mana and net damage. These are sampled decisions, not exact lifetime thresholds.

The projection uses the most common recorded haste multiplier among single-target pulls, with missing readings treated as 1. It models regular swings, extra attacks, Reckoning, landed Holy Strikes and Fury judgements, and one opportunity per Consecration cast. The spellbook supplies mana per return. The ordinary replay still uses observed return timestamps. The projection uses expected mana, so a real cast may be unaffordable when a roll fails.

The addon uses separate in-combat tables for ordinary single targets and bosses. Each uses the level-weighted enemy from the corresponding cumulative rotation comparison. A band without enough history gets no table. The rotation report shows every choice, with and without Fury active. All surrounding samples must agree between tested mana percentages and durations. An alternative must leave at least 1% of maximum mana more than Fury. Wisdom must also win at half both estimated return rates and with a flat Seal prior. The hint waits for a falling health sample over at least two seconds and checks tanking, mana for the planned casts and Judgement availability. A target change resets the health estimate. Combat API availability needs verification on Forever.

Replays your recorded pulls with the shared priorities and a timed search, and compares the threat with what you did.

```powershell
.venv\Scripts\python pipeline\rotation_report.py --inputs inputs\fpl_rotation_level48_zulfarrak.json --reference-inputs inputs\fpl_inputs_zulfarrak_2026-12-09.json --refine --report inputs\rotation-comparison.md --json inputs\rotation-comparison.json
```

`--reference-inputs` is the export of the character at the level of the recorded pulls, needed when `--inputs` is at another level. `--report` writes the Markdown comparison, `--json` every proposed and recorded cast with its time, and `--addon-data` the in-game panel's table (`RotationData.lua`). `--step` (default 0.5 s) and `--beam-width` (default 128) set the timed search, and `--refine` repeats it at half the step and twice the width. `--formulas` takes damage and hit chances from game formulas, and `--sv` and `--logs` override the export's sources. The timed search keeps the casts outside the rotation (Cleanse, Righteous Fury) at their recorded times. When every sequence it kept has spent the mana one of those casts needs, the pull's search row is those casts alone, marked as pruned.

The rotation comparison repeats the selected shared priority with minimum gaps of 250 and 500 milliseconds between spell starts. These scenarios test the effect of staggered inputs when the simulation could otherwise cast several spells together. Fixed utility casts stay at their recorded times. The simulator checks mana, cooldowns and eligibility again after each delay. The comparison leaves the addon order unchanged. The JSON stores these results under `spacing_trials`.

The next table tests whether changing the order helps at each gap. It searches the same candidate orders and reserve settings. For each held-out pull, both the original and revised order are selected using the other pulls, then run on the held-out pull at the same gap. The profile's combat calibration stays fixed, so this tests order selection only. The held-out count excludes comparisons where either order cannot preserve fixed casts. A single pull has no held-out comparison. The JSON includes the fitted order and each paired result.

Named boss replays include the entire pull. The single-boss duration and mana estimates require one confirmed kill, at most one recorded attacker and a pull end within half a second of the kill. These checks exclude cleanup after a boss and pulls that ended before the kill. When fewer than two eligible runs remain at the current level, the advisor uses its general objective plans. A measured lifetime for a matching boss NPC can still inform the opening seal.

## A made-up fight (`rotation_theory.py`)

Finds the best priority for a fight you describe, with every ability's threat from game formulas. It needs an export for the character but no recording.

```powershell
.venv\Scripts\python pipeline\rotation_theory.py --inputs inputs\auto\Wailing_Caverns_20261209_2031_snap41.json --mob-level 20 --mobs 1 2 3 5 --report inputs\rotation-theory.md
```

`--mob-level`, `--mob-armor` and `--mobs` (default 1 2 3 5) set the enemies, and `--length` and `--start-mana` the pull (defaults: the export's median pull). `--recorded` uses the sheet with its buffs, and `--set KEY=VALUE ...` changes character or enemy values, such as `LEVEL=30 SP=120 MOB_RAW_HIT=500`. `--min-prevention 0.9` picks the highest-threat order that prevents at least 90% of the most damage any order prevents. `--shieldsworn` also runs each fight with the Shieldsworn talent. `--check EXPORT ...` compares the formula values with each export's log values. `--step` (default 0.5 s) and `--beam-width` (default 64) set the search, `--report` writes the result, and `--sv` overrides the SavedVariables path.

## Conditional abilities (`ability_comparison.py`, `exorcism_comparison.py`, `stun_comparison.py`, `cleanse_comparison.py`)

Both commands use the shared loader in `ability_comparison.py`. Pass the export
with `--inputs`, override the save with `--sv` or the dungeon history with
`--history`, choose paired trials per sample with `--runs` and the initial
random seed with `--seed`. Use `--report` to write a file.

### Exorcism

Compare omitting Exorcism, using it before other direct damage spells and
using it last. The target must be an Undead or Demon in range for this
comparison to apply. The command reads the English tooltip and Holy power at
the saved character level. The first table holds duration fixed. The second
lets enemy death times change on complete pulls with reproducible killing
blows. It includes the group healer and the recorded party's damage.

```powershell
.venv\Scripts\python pipeline\exorcism_comparison.py --inputs inputs\auto\Stranglethorn_Vale_20261213_0220_snap174_pooled.json --runs 40 --seed 400000 --report inputs\exorcism.md
```

### Hammer of Justice

Compare one Hammer of Justice at the first melee opportunity or after the first Holy
Shield with the same order without a stun. Each pack size uses the
level-weighted dungeon history.

```powershell
.venv\Scripts\python pipeline\stun_comparison.py --inputs inputs\auto\Stranglethorn_Vale_20261213_0220_snap174_pooled.json --runs 200 --seed 400000 --report inputs\hammer-of-justice.md
```

The report separates a miss or immunity, half duration and full duration. It assumes
an available cooldown, a target in melee range when cast and enemies that live for
the whole sample. It cannot identify interruptions or recommend stunning a particular
enemy. See the [stun comparison](validation/2026-12-14.md#hammer-of-justice-14-december-2026).

### Cleanse

Compare Cleanse (or Purify) in front of the order with the order alone, for each damaging effect it removes that
the debuff scan found on you. `--debuffs` takes the scan's output. See
[Cleanse and Purify](parser-validation.md#cleanse-and-purify-15-december-2026).

```powershell
.venv\Scripts\python pipeline\cleanse_comparison.py --inputs inputs\auto\Maraudon_20261214_2354_snap189.json --debuffs inputs\debuffs.json --runs 20 --seed 500000 --report inputs\cleanse.md
```

## Debuffs on you and the group (`debuff_scan.py`)

Reads the combat logs for debuffs creatures put on you and your group, their periodic damage and the dispels that
ended them, and writes one row per effect with its dispel type and whether Cleanse and Purify remove it. `--logs`
takes log files or folders (the archive folder too), `--out` the JSON to write, `--since YYYY-MM-DD` limits the rows
to newer logs while the dispel types still come from all of them, and `--guid` overrides the character GUID from
constants.yaml.

```powershell
.venv\Scripts\python pipeline\debuff_scan.py --logs "C:\Program Files (x86)\World of Warcraft\_forever_\Logs" --since 2026-12-06 --out inputs\debuffs.json
```

## Whole pulls, simulated (`pull_sim_report.py`)

With `--validate`, the report includes **Mana before post-combat recovery** when native
events continue more than one second after the final matched addon combat. The addon clock
must be anchored. The diagnostic replays to the last eligible reading in that window's final
second. The JSON field `combat_exit` includes the timing and predictions or an exclusion
reason. The main totals continue to use the entire trace.

Add `--weapon-check` to `--validate` to see how much the match depends on
using the pull's own white hit sizes. For each pull with a matched weapon
and swing interval, the second replay uses the item's damage range and
attack power without centering it on logged damage. It keeps the same
seeds, casts, movement and enemies. The JSON stores `weapon_check` on each
comparable pull. This can run alongside `--swing-check`.

Add `--swing-check` to `--validate` for a second simulation with the same seeds. It keeps each
known enemy melee outcome at its recorded time and rolls uncertain outcomes. A full absorb
without block evidence rules out a miss, dodge or parry. When the same pull shows a Mithril
Shield Spike, an isolated absorb with no response over the full 120 ms window is treated
as unblocked. The diagnostic reads the critical flag on full absorbs and rolls for a
critical hit only if that field is missing. It still rolls for possible crushing blows and leaves the
block roll open for other unexplained absorbs. Blocked crits remain uncertain. The report
compares melee damage, block responses and effective self-healing with the normal replay.
The JSON stores `swing_check` per pull. This check uses
observed outcomes and cannot evaluate a different loadout or priority.

When the trace includes party healing, `--swing-check` also replays those
heals at their logged times with the recorded gross amounts. This replaces
the reactive healer for one diagnostic pass. Overheal depends on simulated
health. **Party healing and overheal** compares errors in lowest health
and effective self-healing across the same pulls. The JSON stores the
additional results under `swing_check.party`.

Both validation runs keep recorded blocks of special attacks. Their damage already
reflects the block. The simulation spends active shield charges, checks the shared
refund cooldown and returns damage to the attacker. The ordinary swing count excludes
special attacks. Gear and rotation searches do not use these recorded block responses.

The validation report lists damage absorbed by other players' shields from hostile NPC attacks. The JSON
stores each spell's melee and other totals in `external_absorbs`. A pull with both an external shield and
Templar's Bulwark counts once in the other-player group. Both validation and `sim_errors.py` replay
Power Word: Shield from its recorded capacity and grant time. The JSON field `priest_absorbed` gives
the mean damage it absorbed across trials, or null without a grant or known starting balance. Gear
and priority comparisons do not assume those grants. The fixed mana check replays logged net Shield Specialization and Wisdom returns
to isolate spending and passive regeneration.

For `--validate`, `--history` selects a dungeon history file (default `inputs/auto/dungeon-history.json`).
The report identifies dual wielders from other sessions with swing counts. It excludes all sessions
represented by the export's unskipped pulls. If any of those log names cannot be parsed, or no
usable history for the configured character remains, all enemies use the one-weapon miss rate.
The JSON includes the number of contributing sessions, the classified creature IDs and the number
of dual wielders in each replay. This option does not change priority searches.

Ending mana comparisons require a player reading in the final second with the expected mana cap,
after recorded costs and gains. A paid cast's own reading precedes payment. The report shows
`n/a` without a qualifying reading and lists the reasons below the table. The JSON field
`mana_exclusion` identifies the reason for each affected pull.

For minimum health, validation requires an opening reading at most one second old and a matching
maximum in the pull. It replays observed increases of 15 or 30 HP, preserving the fraction of health
remaining. A different change or an explicit HP override excludes that comparison. The JSON
`health` section gives the starting values, number of changes, exclusion reason and minimum
fractions. Other measures still run. Gear and priority searches retain their comparison sheet.

Plays whole pulls event by event with `model/pull_sim.py`: every enemy swing, your swings and casts, Consecration ticks, procs, absorbs and mana changes, each rolled from the hit tables. [Pull simulator](model/pull-simulator.md) gives the rules and how close it comes to the logs.

```powershell
.venv\Scripts\python pipeline\pull_sim_report.py --inputs inputs\fpl_inputs_zulfarrak_2026-12-09.json --validate --report inputs\pull-sim-validation.md
.venv\Scripts\python pipeline\pull_sim_report.py --inputs inputs\fpl_inputs_zulfarrak_2026-12-09.json --advise --report inputs\pull-sim-advice.md
.venv\Scripts\python pipeline\pull_sim_report.py --inputs inputs\fpl_inputs_zulfarrak_2026-12-09.json --mob-level 50 --mobs 1 3 5 --length 40
```

`--validate` replays each recorded pull of the export with your casts and compares threat, damage, blocks, procs and mana with the log; each pull takes its Spirit regeneration from the snapshot saved before it (the nearest snapshot when none is from the 6 hours before), and the report counts both. `--advise` plays the same pulls with every priority order in place of your casts and picks one per encounter group; `--addon-data` also writes the picks as a `RotationData.lua`. With neither, the script plays described pulls: `--mob-level` (default: the export's), `--mobs` (default 1 3 5), `--length` (default 40 s), `--start-mana` (default 0.8 of your mana) and `--armor` (default: the level's) set them, and `--level` plays them as a character of another level. `--values log` takes ability damage from the export's log values instead of the game formulas, `--sheet buff_independent` uses the sheet without its buffs, and `--set KEY=VALUE ...` changes character or enemy values. `--runs` sets the simulated runs per pull (default 200 to validate, 30 to advise, 100 for a described pull) and `--seed` the random seed. `--report` writes the Markdown to a file instead of printing it, `--json` writes the numbers, and `--sv` and `--log` override the SavedVariables file and the combat logs.

## Whole runs predicted in advance (`holdout_runs.py`)

Predicts a recorded dungeon run from the evidence that existed before it and measures the error. The dungeon
history, the enemy kind profiles and the projections of unrecorded dungeons are all cut at the run's session. Three
predictions (`every`: shapes with enemies from every weighted pull; `level`: shapes from the near levels, as the
planner builds them; `dungeon`: the run's own dungeon, earlier pulls or its projection) and the run's own pulls are
played with the installed advice, with the same seeds, and compared per pull-size band. The run's own pulls are
also played with other seeds for the noise floor, and the log's replayed pulls with the casts made and with the
advice. The same shapes rank candidate orders and stat steps.

```powershell
.venv\Scripts\python pipeline\holdout_runs.py --log "<Logs>\WoWCombatLog-121426_214428.txt" --template inputs\auto\Maraudon_20261214_2354_snap201.json --rotation-data inputs\auto\RotationData.lua --rows inputs\holdout\maraudon.json --runs 40
.venv\Scripts\python pipeline\holdout_runs.py --rows inputs\holdout\maraudon.json inputs\holdout\zulfarrak.json --out inputs\holdout\report.md
```

`--template` is an export whose snapshot is whole; each run takes its sheet from its own first pull. `--zones`
limits the run to some instances of the log, `--sv`, `--history` and `--scan` override the default inputs, `--runs`
sets the simulator runs per shape (40 matches the gear corrections) and `--jobs` the worker processes (Linux and
macOS only). One log at 40 runs took about 10 minutes with 4 processes. Results: [parser validation](parser-validation.md#whole-runs-predicted-before-they-were-played-15-december-2026).

## After each dungeon run (`after_run.py`)

The background refresh compares each finished dungeon run with what the evidence before it predicted, and writes a
short report. A run is one dungeon in one combat log with 10 or more pulls in the dungeon history, finished 30
minutes after its last pull. For each run without a report, `holdout_runs.run_rows` cuts the history, the enemy kinds
and the projections at the run's session and plays the dungeon's forecast (its catalog projection on a first visit,
its earlier pulls otherwise) and the planner's near-level pulls with the installed advice, against the run's own
pulls played the same way and again with other seeds. The log's pulls are replayed with your casts and with the
advice. 20 simulator runs per shape; Maraudon's 84 pulls took 4 minutes on one core.

`inputs\auto\after-run.md` holds the newest report: per pull-size band the log, the run's own pulls, the forecast
and the planner for damage taken per second, lowest health, threat per second, the share of the healer's mana pool
spent on you and pull length, with each prediction's error; the largest miss; the advice against your casts; and
the gear score margins. Each run's report is kept as `inputs\auto\after-run\<session>_<dungeon>.md` and its rows as
`after-run\rows\<session>_<dungeon>.json`. After each run every row file is measured again for each stat's error
in Stamina equivalents (the method of [parser validation](parser-validation.md#whole-runs-predicted-before-they-were-played-15-december-2026))
and written to `inputs\auto\weight-errors.json`; a stat measured on 20 or more band samples replaces
`encounter_scores.WEIGHT_ERROR` in the gear score margins from the next refresh.

The watcher starts `after_run.py --auto` while no save waits to be built, at most every 5 minutes, and stops it when
one arrives, so the comparison never delays the tables; it starts over at the next quiet moment. Its output goes to
`inputs\auto\after-run.log`. A run that fails three times gets a report naming the error and is not tried again.
On its first start the job reports runs finished in the last day only; `after-run\state.json` holds that start.

```powershell
.venv\Scripts\python pipeline\after_run.py --pending
.venv\Scripts\python pipeline\after_run.py --auto
.venv\Scripts\python pipeline\after_run.py --summary inputs\auto\after-run\rows\2026-12-14T214428_Maraudon.json
```

`--pending` lists the finished runs without a report, `--auto` reports them, newest first, and `--summary` prints
the report of a row file again.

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

`--nearby MOVES` (0 to 5) compares builds instead of ordering points, for a level 40 or higher Paladin with Holy Shield. It lists every legal build that spends the whole budget and moves at most that many spent points, varying Toughness, Anticipation, Deflection, Iron Creed, Benediction and Shieldsworn, and runs each in the same fights. For each point budget the report names the build with the most threat and the one that takes the least damage, among builds no worse than the saved one on both. The tree checks are strict here: every purchased talent must sit where the [Paladin tree](https://wowforever.gg/en/talents/paladin/) puts it, and a talent needs the talent its arrow comes from (Holy Shield for Shieldsworn).

The snapshot gives spent and unspent class points and does not identify Legacy perks. `--legacy-points` (0 to the [launch cap of 16](https://worldofwarcraft.blizzard.com/en-us/news/24315821/), the default) is a hypothetical Legacy total. The [Legacy tree](https://wowforever.gg/en/talents/legacy/) requires five ranks of Well Rested before Talented, and each Talented rank starts class points one level earlier, up to 51 points. The report adds one budget per Talented rank that fits; `--legacy-points 0` compares only the points recorded on the character.

```powershell
.venv\Scripts\python pipeline\talent_path.py --inputs inputs\auto\Zul_Farrak_20261209_0204_snap49.json --nearby 2 --jobs 4 --report inputs\talents.md
```

`pipeline/talent_tree.py` holds the tree's layout, the point budgets and the list of nearby builds.

## Talent order on the event simulator (`talent_events.py`)

The same search as `talent_path.py` (one point per level, the best builds extended, runs of points for talents that pay late), with every build played on the event simulator instead of the three made-up fights: the complete recorded and projected pulls of the 1, 2-4 and 5+ attacker bands near your level, with the group healer, each band's installed order from `RotationData.lua` and each pull's level weight. Every build meets the same rolls, so small differences stay readable. A build's value is in the gear scores' unit, Stamina equivalents: the change in survival cost (healer mana, lowest health and the group's damage, as the live order picks use) times the danger scale, plus the percent change in threat net of mana, over one Stamina's survival change, weighted over the bands. A band whose order leaves Holy Strike out also tries it with Holy Strike after Holy Shield, because Shieldsworn and Sacred Arbiter change what Holy Strike is worth. The saved ranks of Shieldsworn, Sacred Arbiter and Sanctified Judgement are applied to every event simulation (`pull_sim_report.with_saved_talents`), so the gear scores and the live orders model them once taken. The docstring lists what each talent does in the simulator.

```powershell
.venv\Scripts\python pipeline\talent_events.py --inputs inputs\auto\Maraudon_20261214_2354_snap206.json --history inputs\auto\dungeon-history.json --rotation inputs\auto\RotationData.lua --drop "Pursuit of Justice" --per-point --jobs 4 --report inputs\talent-events.md
```

`--history` is the dungeon history the rotation tables use and `--rotation` the installed `RotationData.lua` (its band orders; the threat per mana comes from `rotation-comparison.md` beside it). `--runs` (default 6) is the runs per pull and build, `--beam` (default 4) the builds extended at each level, `--threat-weight` (default 1, the gear scores' value) the percent threat counted per percent survival, `--drop TALENT` adds the order with that talent's points freed, `--per-point` adds each open talent's value per point against the saved build with its standard error, `--jobs` the number of processes, `--report` the output file and `--sv` the SavedVariables path. On 358 pulls with `--drop`, `--per-point`, 6 runs and 4 processes it took about 75 minutes. The refresh's search (`advice_data.py`) uses 1 run and a beam of 1: about 4 minutes on 2 processes, with the same order except near-ties.

`--full` offers the talents `talent_path.py` does not price as well (`FULL_TREE`: Vengeance, Eye for an Eye, Spiritual Focus, Reverence, Consecrated Ground, Healing Light, Champion of the Light, Purifying Power, Seal of Command, Holy Shock, Repentance, Divine Precision). Their effects and sources are in `Events.full_tree` and the constants above it; a build that leaves out a saved Protection talent loses its effect the same way (Redoubt, Reckoning, Improved Righteous Fury, Shield Specialization, Sacred Duty, Templar's Bulwark, Holy Shield, Swift Judgement, Precision). `--boss` adds the single boss pulls as a band played with the 1 attacker order. `--spread` plays Vindication spread by tab targeting: white swings and Holy Strike go to an engaged enemy without the debuff while your target has it. Repentance is priced as an upper bound, with every enemy counted as a Humanoid, because the pulls carry no creature types. The pulls are single fights, so talents that act only through cooldowns longer than a pull (Sacred Duty, Guardian's Favor) or through heals the orders never cast (Healing Light, Holy Power, Illumination, Divine Favor) show no value here.

## Consumables by value per gold (`consumables.py`, `auction_prices.py`)

Values every consumable in `config\consumables.yaml` with the stat model on the export's character, in Stamina equivalents while its effect is up, and divides by what keeping it up costs per hour at Auctionator's last scanned prices. The report starts with what to buy in order: each row adds a consumable or puts a better one of the same group in its place, most value per gold per hour first. Elixirs, food, weapon oils, scrolls, potions and armor kits follow in full.

A group holds the consumables that do not stack with each other. Elixirs are grouped by stat, as in Wowhead's Forever stacking guide: one elixir per stat counts, and a school damage elixir such as Elixir of Holy Power is a group of its own beside Greater Arcane Elixir. `class_buffs` in the same file names the stats your group's class buffs already give (Stamina from Power Word: Fortitude); that part of an elixir's or scroll's effect is left out, so a Scroll of Stamina has no value and Elixir of Brute Force counts its Strength only. Food and alcohol keep theirs.

```powershell
.venv\Scripts\python pipeline\consumables.py --inputs inputs\auto\Zul_Farrak_20261209_0204_snap49.json --report inputs\consumables.md
```

`--prices` names the `Auctionator.lua` to read (default: the one beside the SavedVariables file the export names), and `--realm` the realm in its database (default: the one with the most prices). `--level` lists what is usable at another level; the values stay the export's character's. `--config` reads another consumables file, and `--report` writes the tables.

`auction_prices.py AUCTIONATOR_LUA [ITEM_ID ...]` prints the realm, the number of priced items and the listed items' prices. It reads Auctionator's price database in its version 8 format: each realm's strings of CBOR, with the last scan's lowest price per item. Auctionator writes the file when you log out or type `/reload`.

## Talent order and consumables in game (`advice_data.py`)

Writes `AdviceData.lua` (`FPLAdvice`), the table the addon reads for the talent line on the rotation panel and for the consumables in its prep list. The talent part is the order from the saved build, one talent and rank per level: [`talent_events.py`'s](#talent-order-on-the-event-simulator-talent_eventspy) when `--history` (the dungeon history) and `--rotation` (the installed `RotationData.lua`) are given, as the refresh does, otherwise `talent_path.py`'s. A plan kept from the other search is searched again. The consumable part is `consumables.py`'s table by group, each group's items best first, with the item the buying order holds for the group within a budget.

```powershell
.venv\Scripts\python pipeline\advice_data.py --inputs inputs\auto\Zul_Farrak_20261209_0204_snap49.json --out inputs\AdviceData.lua --plan inputs\auto\talent-plan.json
```

The talent search takes a minute or more, so `--plan` names a file that keeps the order between runs. The order is searched again when the file is missing or another character's, when the saved build is neither the plan's start nor the build after one of its steps, or when the character is three levels past the level the plan was made at. `--replan` searches it whatever the file holds, and `--jobs` (default 2) is the number of processes the search uses. Without `--plan` every run searches. `--kept` names a file that stores the consumable groups of the last run that had values. When the model has no values for an export, because healing covers all the damage of its pulls, the table takes the stored groups for the same character within three levels, and the output line says so.

The table covers foods, weapon oils and consumables with buff IDs the exporter recognizes.
The addon checks Well Fed for food and the main-hand temporary enchant for oils. Sharpening stones
and weightstones depend on weapon type and are omitted. `--budget GOLD` (default 0.5) limits the
buying plan in gold per hour. The [missing consumables list](user-guide.md#prep-and-talents) distinguishes
budget picks from alternatives. Without prices there are no budget picks. `--prices` and `--realm`
work as in `consumables.py`. Use `--sv` for another SavedVariables file.

The table holds the character's GUID, and the addon ignores another character's. `fpl_refresh.py` runs this script after the rotation orders.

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

`reckoning_rate.py` measures Reckoning's proc chance per block and per critical hit taken, by talent rank. `redoubt_rate.py` measures Redoubt's proc chance by what hit you. [Parser validation](parser-validation.md) has the results.

```powershell
.venv\Scripts\python pipeline\reckoning_rate.py --player <name> --since 2026-12-01 <log> [<log> ...]
.venv\Scripts\python pipeline\redoubt_rate.py --guid Player-... <log> [<log> ...]
```

`--window` sets the seconds between a hit and the proc it causes. `reckoning_rate.py` takes your character's name with `--player` (default Phiir) and only logs from a date on with `--since`. `redoubt_rate.py` takes your player GUID with `--guid`.

## Background refresh (`fpl_refresh.py`)

Writes `inputs/auto/<dungeon>_<date>_<time>_performance.md` for the newest successful export. Both addon tables use the latest snapshot and the most recent run that supports gear scores and rotation orders. If the run was recorded at a different level and no reference for those pulls at that level is available, the refresh tries older runs for both tables. If none qualify, it keeps both previous tables. Installed changes appear after the next `/reload`.

After the rotation table, the same export builds the advice table (talent order and consumables), `AdviceData.lua`. The talent order is kept in `inputs\auto\talent-plan.json` and searched again only when `advice_data.py`'s rules say so, so most refreshes spend a few seconds on it. A failed advice step leaves the installed advice table as it is and doesn't hold back the gear scores and rotation orders. An installed addon whose manifest doesn't list `AdviceData.lua` gets the other two tables, and the refresh log says to run `tools\deploy.ps1`.

The tables, the advice and the upgrade plan are for enemies near your level. A run whose median attacker is more than 5 levels below you is passed over for all of them, and the refresh uses the most recent run within 5 levels; the log names each run passed over. After six such runs, or with no nearer run, it uses the newest one and the log says so. The passed-over run still gets its performance report. The addon keeps the last 300 pulls (`/fpl keep`), so a run leaves the save file as later pulls arrive. When no near run is left there, the refresh uses the newest export of one that it kept in `inputs/auto/` at your level, with the worn gear of that export's snapshot, and the log names the file. A kept export from a lower level qualifies while its enemies are within 5 levels of your current level.

Outdoor pulls in one zone with no gap over an hour form a run under the same rule, used only when no dungeon run near your level is in the save file or kept on disk: outdoor enemies hit for less than half as much as dungeon enemies of their level, and the model has no survival or consumable values against them. To the run it builds from, the refresh adds the pulls of the other kept near-level exports of the same kind (dungeon or outdoor) fought at the same character level (`*_pooled.json` in `inputs/auto/`), so each profile by attacker count is measured over all of them. The tables name the newest run's zone, and the per-zone calibrations are that zone's. Pulls fought at another level are not pooled, because the rotation comparison replays a pull with the character of its level. A near run with fewer than 15 measured pulls after pooling is passed over while another near run has more.

Each refresh also rewrites the upgrade plan, `inputs\gear-plan.md`, from the same export with `gear_plan.py --harder 5 1.5` and the list `config\candidates\levels_48_60.yaml`. The plan is a report to read: the addon doesn't load it. The step takes about a minute, and a failure leaves the last plan and holds back nothing else.

```powershell
.venv\Scripts\python pipeline\fpl_refresh.py --watch
```

`--watch` keeps running and refreshes after each save of the SavedVariables, checking every `--interval` seconds (default 15). `--no-deploy` builds the tables without installing them, `--fast` skips the rotation search's second pass, and `--sv` names another SavedVariables file. `tools\install-refresh-task.ps1` registers the hands-off service below, which runs `--watch`, as a scheduled task at logon, and `-Remove` deletes it.

`tools\deploy.ps1` copies the addon into the game. `-Destination` is the installed addon folder (default: the `_forever_` AddOns folder under Program Files (x86)), and `-ScoreData`, `-RotationData` and `-AdviceData` name the generated tables to install instead of `inputs\ItemScoreData.lua`, `inputs\RotationData.lua` and `inputs\AdviceData.lua`. A table that doesn't exist yet is skipped; the addon then runs on what it ships with.

A refresh copies the save to `inputs\auto\save-copy\` when it starts and builds every table from that copy, so a save the game writes during the build (one every few minutes while playing; a build takes about 10) does not stop it. The tables install when the build ends, and the watcher then builds again from the newer save. The copy stays after the build: the exports name it as their save, so a script run by hand on a kept export reads the save that export came from.

While no save waits to be built, the watcher also writes the report of each finished dungeon run (`after_run.py`
above) to `inputs\auto\after-run.md`.

After three failed refresh attempts the watcher waits for a new save. To retry the same save after correcting an error, restart the watcher. It remembers successful refreshes and saves without usable runs across restarts.

## Hands-off service (`fpl_service.py`)

The scheduled task from `tools\install-refresh-task.ps1` runs `pipeline\fpl_service.py` hidden from Windows logon, at below normal priority. It keeps `fpl_refresh.py --watch` running and starts it again if it stops; a watcher that stops within a minute of its start waits 1, 2, 4 and up to 30 minutes before the next start.

Every 5 minutes the service fetches the checkout's upstream branch. When the branch has new commits that fast-forward the checkout and the tracked files have no local changes, it takes them, installs `pipeline\requirements.txt` and `tests\requirements-test.txt` again if either changed, and runs the fast tests (the refresh, the table loader, `deploy.ps1`, the addon in the mock and this service; about 35 s). If a test fails it moves the checkout back and doesn't try that commit again; the next new commit is tried. It then compares the installed addon with the checkout's files and runs `tools\deploy.ps1` when one differs, and restarts the watcher on the new code. The watcher's saved state names the code it built the tables with, so it rebuilds them from the current save without waiting for a new one. All of this also happens while the game runs: the client reads the addon's files, its `.toc` and any new file included, at each `/reload`, so the next `/reload` loads the update. A refresh in progress delays the update by two minutes. Changes to `fpl_service.py` or `checkout_lock.py` take effect when the task restarts (next logon, `install-refresh-task.ps1`, or `Stop-ScheduledTask` and `Start-ScheduledTask` on 'ForeverProtLogger refresh').

`--no-update` keeps the watcher running and leaves the code and the installed addon alone (`install-refresh-task.ps1 -NoUpdate`). Events go to `inputs\auto\service.log`, the watcher's own output to `inputs\auto\watcher.log`, and the latest update attempt, with the tail of any failed test run, to `inputs\auto\last-update.md`. A fetch that needs a password fails instead of waiting for one, so git must have stored credentials for the remote.

## Complete inventory sets

`model/gear_sets.py` replays each supported land loadout on the encounter's starting mana fractions and
durations. Each slot can keep its worn item. The search excludes hypothetical loot and checks copy and equip
limits on the resulting set. It recomputes set thresholds, weapon speed, enchants and supported effects together.
Unknown effects stay in the caveats. The mana objective maximizes mean ending mana subject to retaining 95%
of equipped threat on average. Balanced uses Stamina equivalents. Survival maximizes mean relative change
in time to death. Damage and threat use mean percentage changes in DPS and TPS.

The generator enumerates up to 16,384 raw combinations and 65,536 combination and sample pairs per encounter.
For larger inventories it retains the equipped set and up to ten leaders per goal as each slot is considered.
This can miss a later set bonus or a swap that resolves an equip restriction. The report and addon label these
searches as limited. Encounter sets without finite survival weights are in `extra_sets` so their other goals
remain available without creating invalid tooltip weights.

## Advisor duration checks

The watcher writes `forecast-validation.json` and `accuracy.md` under `inputs/auto/`. An advisor row matches a
unique native pull within two seconds of its start and three seconds of its duration. Duplicate matches, missing
opening context, changes of profile, uncertain readings, addon errors and bosses with additional targets stay
out of calibration. The offline mana comparison subtracts the opening spend forecast from native starting mana
and clamps to the observed capacity. The opening and closing readings must be within one second of their
respective boundaries. The comparison excludes final readings before payment or a later logged mana gain.
The performance report still shows raw last readings.

The combat readings table matches retained pull diagnostics to duration forecasts using the same start time,
snapshot and duration rounded to tenths. It counts pulls with readable, hidden, mixed or unavailable readings.
Missing records may mean a check was never attempted. A readable result does not establish that a spell
was active or that the player had threat.

The recent combat diagnostics table shows the last 20 retained account-wide pulls, newest first.
It includes fights without a matching forecast and lists the access recorded for each check. An unspecified
instance type can mean an outdoor fight or an older record. These diagnostics do not train the model.

Within each zone, level and opening profile, the candidate is the median ratio of observed duration to the
uncorrected estimate, limited to 0.75 through 1.25. Each test session uses only earlier sessions and needs at
least three earlier pulls. Eight or more test pulls across at least two later log sessions must reduce mean
absolute error by at least 10% before the generator exports a correction. The final ratio uses all eligible
observations. The addon retains the original forecast for future comparisons. The revised prediction is a
total pull duration, recorded once when a different measured profile is detected with at least the opening
count and its estimate still exceeds elapsed time. Revisions never replace the opening prediction.

## Running the reports

Commands for the reports named above, with what to read in each.

### Post-dungeon performance

The background refresh writes `inputs/auto/<dungeon>_<date>_<time>_performance.md` for the newest run it can export. Its filename is in `inputs/auto/last-refresh.md`. The report still runs when the gear model cannot score the dungeon or the rotation search cannot find one priority for every pull.

To review a single dungeon export separately, run the following from the repository root with your export path.

```powershell
.\.venv\Scripts\python.exe pipeline\performance_report.py --inputs inputs\auto\Blackfathom_Deeps_20261211_1609_snap79.json
```

Open `inputs/dungeon-performance.md` or choose a path with `--out`. The report accepts the rotation comparison's `--sv`, `--logs` and `--reference-inputs` options. Supply a reference for the same pulls at the recorded level when projecting a different level.

In **Mana for the next pull**, compare threat and mana saved by keeping at least the replay's ending mana. Both searches preserve modeled damage prevention. The cast review shows the sequence to use when saving mana changes the recommendation.

**Single-target seal decisions** compares Fury, Crusader and Wisdom by starting mana and time remaining. Expand the tables for threat, ending mana and damage. The rotation panel uses the PC table when it can read one enemy's falling health, your mana and tanking status. It keeps the ordinary priority when those readings are unavailable. Run the rotation export with `--addon-data` or let the background refresh generate the table.

To compare talent changes near your build, run [`talent_path.py --nearby`](#talent-order-to-60-talent_pathpy).

```powershell
.\.venv\Scripts\python.exe pipeline\talent_path.py --inputs inputs\auto\Blackfathom_Deeps_20261211_1609_snap79.json --nearby 2 --report inputs\talents.md
```

Open `inputs/talents.md` for threat and defense picks. The report separates your saved point budget from hypothetical Legacy allocations. Use `--legacy-points 0` to compare only the points recorded on your character.

The first table uses combat log damage, mana readings and casts. The addon records changes in your current target's threat readings. The tanking fraction counts usable readings, so it cannot tell you how long you held threat across the pack.

The Effects section lists debuffs on you and effects other players or pets placed on enemies you fought. Expand a pull to see casters, targets, spell IDs, known ranks, timing, stack changes and overlapping hits. The summary counts effect records, so refreshing an effect does not add a second record. The native log labels some beneficial spells as debuffs. Missing events can leave the start or end uncertain. See [pull records](#pull-record-schema-1) for the exported fields.

The second table compares two simulations on the selected snapshot. The timed search knows when the pull ends and can spend more mana. Check ending mana and the cast changes before trying a sequence. An asterisk marks a replay that conflicts with the modeled global cooldown. These comparisons are excluded from the total threat change. The cast review explains missing comparisons and the report lists excluded export records.

### Rotation comparison

When the export records a 1.15 haste multiplier at pull start, replay and search use a 1.304 s global cooldown after Consecration, Holy Shield, Seal of Fury, Seal of the Crusader, Righteous Fury and Blessing of Kings. The model assumes that haste lasts for the pull and applies it to any remaining global cooldown from a cast just before combat. Holy Strike keeps its 1.5 s global cooldown. Individual spell cooldowns and the saved cast time of Hammer of Wrath stay unchanged. See the [timing measurements](validation/2026-12-08-to-11.md#warchiefs-blessing-and-the-global-cooldown-2026-12-11) for the sample sizes and mana limitations.

Run this from the repository root to compare the current gear and talents with the casts recorded in Zul'Farrak. The single-instance exports must cover the same combat window. Use the combat-level export as both character and reference to analyze the original build.

```powershell
.\.venv\Scripts\python.exe pipeline\fpl_export.py --snapshot 2 --since 2026-12-09T02:04 --until 2026-12-09T02:30 --instance "Zul'Farrak" --no-diff --out inputs\fpl_inputs_zulfarrak_2026-12-09.json
.\.venv\Scripts\python.exe pipeline\fpl_export.py --snapshot 13 --since 2026-12-09T02:04 --until 2026-12-09T02:30 --instance "Zul'Farrak" --no-diff --out inputs\fpl_rotation_level48_zulfarrak.json
.\.venv\Scripts\python.exe pipeline\rotation_report.py --inputs inputs\fpl_rotation_level48_zulfarrak.json --reference-inputs inputs\fpl_inputs_zulfarrak_2026-12-09.json --refine --report inputs\rotation-comparison.md --json inputs\rotation-comparison.json
```

The addon has since slimmed snapshot #2, so the first command now stops. The reference export made before that still works: `rotation_report.py` checks a reference export against its saved snapshot, and accepts a slimmed one when the addon's text archive gives back every equipped item tooltip.

The report compares the recorded cadence, a priority order shared across each profile, and a sequence optimized for each pull. Both alternatives aim to increase total threat while retaining modeled damage prevention. The shared priority uses an aggregate prevention requirement. The timed search applies the requirement to each pull. It preserves recorded utility casts and their resource costs. Its knowledge of enemy lifetimes and incoming swings makes it a retrospective comparison. A second shared-priority comparison requires each pull to retain its ending mana as well as its prevention. A holdout check chooses the primary shared priority on the other pulls when a profile has multiple samples.

The search defaults to half-second decisions and up to 128 candidate states at each decision point. The optional `--refine` pass tries quarter-second decisions with 256 states and retains the better qualifying sequence. Use `--step` and `--beam-width` to set the initial resolution. The original timestamps, predicted alternatives, ending mana, constraint discrepancies and encounter assumptions are available in the local results. The [rotation guide](model/forever-prot-rotation.md) also contains the earlier level-45 analysis.

### Rotation from game formulas

`pipeline/rotation_theory.py` finds the best priority for a fight you describe instead of one you recorded: enemy level, number of enemies, pull length and starting mana. It takes the character, spellbook and talents from an export, and each ability's damage from game formulas in [`model/ability_formulas.py`](../model/ability_formulas.py): the rank's tooltip less its spell power coefficient times the spell power it was read at, plus the coefficient times your spell power, 43% of weapon damage for Holy Strike (the weapon's own damage plus attack power over a 2.4 s swing, whatever the weapon's speed), a Classic hit table from the level difference, armor on white swings, crits, and a multiplying Righteous Fury (x1.8, then x1.9 on Holy). It also tries each lower Consecration rank in place of the highest one, with no downrank penalty.

```powershell
.\.venv\Scripts\python.exe pipeline\rotation_theory.py --inputs inputs\auto\Wailing_Caverns_20261209_2031_snap41.json --mob-level 20 --mobs 1 2 3 5 --report inputs\rotation-theory.md
.\.venv\Scripts\python.exe pipeline\rotation_theory.py --check inputs\auto\Wailing_Caverns_20261209_2031_snap41.json inputs\auto\Zul_Farrak_20261209_0204_snap41.json
```

`--length` and `--start-mana` set the pull (default: the export's median pull), `--mob-armor` the armor (default: the export's, or an estimate from the mob level), `--recorded` uses the sheet with its buffs, and `--set SP=120 AP=500 MOB_RAW_HIT=500` changes character and enemy values (a different AP moves the weapon's damage). `--check` compares the formula values with each export's log values and runs the search with both. `rotation_report.py --formulas` uses the same formula values for the recorded pulls. `build_item_scores.py --formulas` scores gear with them, for each encounter's enemy level.

The search also reports damage taken per second for each order and the order that takes least. `--min-prevention 0.9` picks the highest-threat order that prevents at least 90% of the most damage any order prevents (Holy Shield's blocks, mostly). `--shieldsworn` reruns each fight with Forever's Shieldsworn talent: Holy Strike every 6 s instead of 10, and each landed strike deals one Holy Shield hit while Holy Shield is up and procs Shield Specialization, neither spending a charge. Its spell blocking is not modeled. `pipeline/shieldsworn_respec.py --inputs <export>` prices the respec: Shieldsworn needs 30 Protection points, so a 27/12 build moves Pursuit of Justice and two more Retribution points into Shieldsworn and three of Iron Creed, Toughness and Anticipation, and each build is simulated in each fight. In `rotation_theory.py`, `--set LEVEL=30 SP=20 ...` describes another character: each ability's rank, damage and mana cost follow the level, and abilities it can't have yet are left out (talents by their row: Swift Judgement 25, Holy Shield 30, Shieldsworn 40). Seal of the Crusader is left out below the export's level (its ranks aren't parsed). Give its other stats, and the enemies' swings, with `--set`; passive talents stay the export's, and the report says so.

`pipeline/talent_path.py --inputs <export>` orders the talent points from the saved build to level 60 with the same simulator: one point per level, each build valued against today's in Stamina equivalents, and the order chosen by the sum over the levels. `--drop "Pursuit of Justice"` adds the order with that talent's points freed, to show what keeping it costs. `pipeline/consumables.py --inputs <export>` values the consumables in [`config/consumables.yaml`](../config/consumables.yaml) with the stat model and ranks them by value per gold per hour, at the prices of your last Auctionator scan. [PC tools](#talent-order-to-60-talent_pathpy) has the options of both. `pipeline/advice_data.py` writes the order and the consumables by group as `AdviceData.lua` for the addon ([Rotation in game](user-guide.md#rotation-in-game)).

Two values no tooltip shows come from the logs: Retribution Aura gains 0.056 per spell power (its tooltip shows none), and Judgement crits 6.6 points below the sheet's crit. Judgement of the Crusader adds 42.9% of its value to a Holy Strike and each other ability's spell power coefficient times its value; the measurements are in [parser validation](validation/2026-12-08-to-11.md#open-model-values-measured-from-the-logs-2026-12-11).

Enemies dodge and parry about half as often as in Classic: 0.51 and 0.64 of the Classic chance, measured on 1,976 attacks against enemies 1–9 levels below you. `pipeline/level_gap_outcomes.py <logs>` tabulates dodge, parry, miss, glancing and crit by level gap. It takes your level from the addon's pull records and the enemy's from the advanced log block.

### Whole pulls, simulated

`model/pull_sim.py` plays a pull event by event: every enemy swing, your swings and casts, Consecration ticks, Holy Shield charges, Redoubt, Reckoning, Light's Fury absorbs and mana, each rolled from the hit tables, with threat kept per enemy. `pipeline/pull_sim_report.py` runs it from an export in three ways:

```powershell
.\.venv\Scripts\python.exe pipeline\pull_sim_report.py --inputs inputs\fpl_inputs_zulfarrak_2026-12-09.json --validate --report inputs\pull-sim-validation.md
.\.venv\Scripts\python.exe pipeline\pull_sim_report.py --inputs inputs\fpl_inputs_zulfarrak_2026-12-09.json --advise --report inputs\pull-sim-advice.md
.\.venv\Scripts\python.exe pipeline\pull_sim_report.py --inputs inputs\fpl_inputs_zulfarrak_2026-12-09.json --mob-level 50 --mobs 1 3 5
```

`--validate` replays each recorded pull with your casts and compares it with the log: on the 17 Zul'Farrak pulls of 9 December the simulated threat is 1.4% above the log's in total and 4.0% off for a typical pull, and melee damage taken 3.0% below and 11.2% off. `--advise` plays the same pulls with every priority order and picks one per encounter group. With neither flag it ranks the orders on pulls you describe, at any character level. [Pull simulator](model/pull-simulator.md) has the rules, the accuracy and the limits. The background refresh still builds the in-game orders with `rotation_report.py`.

### Running the background refresh

`pipeline\fpl_refresh.py` rebuilds the gear scores, the rotation orders and the advice table (talent order and
consumables) from the latest save and copies the three tables (`ItemScoreData.lua`, `RotationData.lua`,
`AdviceData.lua`) into the installed addon, so `/reload` in game loads them. It takes
the latest snapshot (current gear, talents and level) and the most recent dungeon run with combat logging, and falls
back to an older run when the score builder can't use one (a dungeon far below your level gives "attack table
overflow"). It installs nothing when the gear scores can't be built or when the tables are unchanged, and a failed
rotation or advice step leaves that table as it was; each run's steps are in `inputs\auto\last-refresh.md`. It
doesn't install the addon's own code: run `deploy.ps1` for that, once after an addon update that adds a table.

```powershell
.\.venv\Scripts\python.exe pipeline\fpl_refresh.py            # once
.\.venv\Scripts\python.exe pipeline\fpl_refresh.py --watch    # after every save (/reload or logout)
.\tools\install-refresh-task.ps1                               # service at every Windows logon, hidden
.\tools\install-refresh-task.ps1 -Remove
```

The game writes the save file only on `/reload` or logout, so a refresh follows those, and its result shows on the
next `/reload`. The scripts run from this checkout. The service keeps it at the newest commit of its upstream branch (see [hands-off service](#hands-off-service-fpl_servicepy)).

## Shared pack comparisons (live_encounters.py)

The gear and rotation builders use the same encounter generator for the one, two to four and
five or more attacker groups. Refresh dungeon history after changing parser versions. With
insufficient verified kills or missing direction data, the builders keep the cumulative formulas
and fixed-duration block simulation. Boss priorities still use the cumulative formulas.

For each pack size the rotation builder tests the original priority, moving Holy Shield ahead
of other global cooldowns, toggling the reserve and adding or removing Holy Strike or Consecration
one at a time. The opener stays fixed. Each of two batches runs four paired trials per duration
sample. Compare total damage per pull first. Keep the existing 2% survival limit for a trade
for threat. Require a survival advantage above the 8% replay margin to reverse the original
choice on survival alone. Among safe candidates prefer threat per second after pricing mana
carried to the next pull, then damage per second. Keep the original on unresolved ties, disagreement
between batches or a failed removal check. Any proposed change must also win on every qualifying
pull taken together with the original level weights and 40 new paired trials per pull.
The report shows the original calculation, the
finite HP decision and the effect of removing each ability.

The gear builder samples blocked damage and the Light's Fury pool with the selected priority,
the candidate sheet and each enemy's recorded attack opportunities. The additive score formula
uses this distribution for block value and Retribution Aura. Other marginal stat effects
still use the rate calculation. Historical defender armor only enters recorded character replay.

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
.\.venv\Scripts\python.exe pipeline\replay_exports.py --sv "C:\Program Files (x86)\World of Warcraft\_forever_\WTF\Account\2261099#1\SavedVariables\ForeverProtLogger.lua" inputs\sv-pinned\ForeverProtLogger.lua
```

## Replays of pulls before the addon recorded (log_sheet_replays.py)

The historical reconstruction estimates passive mana from adjacent pulls at the same level.
It separates small continuous gains from periodic Mana Well ticks. The listed spell price and
the applicable talent discount take precedence over a session estimate for verified instant
spells. Cast-time spells use their full price. See the
[comparison with recorded payments](parser-validation.md#archived-mana-income-and-prices-15-december-2026).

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

## Replay experiment flags (replay_experiment.py)

`pipeline/replay_experiment.py` is not run on its own. It holds the flags and the loading that
`switch_thresholds.py`, `defensive_thresholds.py` and `advice_vs_play.py` share. `--rotation-data` is the installed
RotationData.lua whose orders are played. `--inputs` is a recorded export from `replay_exports.py`, with `--sv` the
SavedVariables that match it; or `--template`, `--sv` and `--logs` replay combat logs as `log_sheet_replays.py`
does. Either writes one row per pull to the single `--rows` file, with `--runs` trials per pull (20) and enemy
profiles from `--history`, the dungeon history. Without `--inputs` or `--logs`, `--rows` takes the row files and the
report goes to `--out` or the screen.

## Auto objective switch thresholds (switch_thresholds.py)

`pipeline/switch_thresholds.py` replays recorded pulls with the switches the addon's Auto objective makes
(Survival below a share of maximum health, Sustain when party threat is low, Speed solo) at several thresholds,
using the orders of `--rotation-data` (an installed RotationData.lua). With `--inputs` (a recorded export from
`replay_exports.py`) and `--sv`, or with `--template`, `--sv` and `--logs` (as `log_sheet_replays.py`), it writes
one row per pull to the single `--rows` file; `--runs` is trials per pull and policy (20), `--history` the
dungeon history. Without either, `--rows` takes the row files and the report goes to `--out` or the screen; a
pull in both an addon export and a log replay keeps the export's row. `--wisdom` with `--inputs` and `--sv`
prints seal_planner's Seal of Wisdom against Fury comparison at 2 to 8% mana instead, and writes it to the one
`--rows` file. Results: [parser validation](validation/2026-12-14.md#auto-objective-switch-thresholds-14-december-2026).

```powershell
.\.venv\Scripts\python.exe pipeline\switch_thresholds.py --rotation-data inputs\RotationData.lua --inputs inputs\replay\Zul_Farrak_20261209_0204_snap1.json --rows inputs\replay\switch-zf.json
.\.venv\Scripts\python.exe pipeline\switch_thresholds.py --rows inputs\replay\switch-*.json --out inputs\replay\switch-report.md
```

## Defensive cooldown thresholds (defensive_thresholds.py)

`pipeline/defensive_thresholds.py` replays recorded pulls with the Threat order of `--rotation-data` and one rule in
front of it: cast Templar's Bulwark, Lay on Hands, Divine Shield, Divine Protection, Blessing of Protection, Holy
Light or Flash of Light on yourself while health is under a share of maximum, at several shares, and a few ladders
of two or three. The recorded casts of those spells and their heals are taken out first. A pull where a party member
healed you is also played with the healer gone. Inputs are as for `switch_thresholds.py`: `--inputs` and `--sv`, or
`--template`, `--sv` and `--logs`, each writing one `--rows` file (`--runs` trials per pull and rule, 20;
`--history` the dungeon history). Without either, `--rows` takes the row files and the report goes to `--out` or
the screen. Results: [parser validation](parser-validation.md#defensive-cooldowns-and-self-heals-15-december-2026).

```powershell
.\.venv\Scripts\python.exe pipeline\defensive_thresholds.py --rotation-data inputs\RotationData.lua --inputs inputs\replay\Zul_Farrak_20261209_0204_snap1.json --sv inputs\sv-pinned\ForeverProtLogger.lua --rows inputs\replay\defense-zf.json
.\.venv\Scripts\python.exe pipeline\defensive_thresholds.py --rows inputs\replay\defense-*.json --out inputs\replay\defense-report.md
```

## The advice against your casts (advice_vs_play.py)

`pipeline/advice_vs_play.py` replays recorded pulls twice with the same dice: once with your recorded casts and
once with the order the addon's Auto objective would have shown (Survival under 50% health, Threat when party
threat is urgent, Sustain under 80% of your threat, otherwise the band's Threat order from `--rotation-data`). The
advice is pressed your own median wait after each global cooldown, measured from your casts in that pull; the
report also shows it pressed at once. Casts the advice does not choose stay at their recorded times. Inputs are as
for `switch_thresholds.py`: `--inputs` and `--sv`, or `--template`, `--sv` and `--logs`, each writing one `--rows`
file (`--runs` trials per pull, 20; `--history` the dungeon history). `--chain` with `--inputs` plays the run in order instead, carrying the
advice's mana from pull to pull as `pull_alternatives.py` does and counting the drinking it needs. Without either,
`--rows` takes the row files and the report goes to `--out` or the screen. Results:
[parser validation](validation/2026-12-14.md#the-advice-against-your-casts-14-december-2026).

```powershell
.\.venv\Scripts\python.exe pipeline\advice_vs_play.py --rotation-data inputs\RotationData.lua --inputs inputs\replay\Zul_Farrak_20261209_0204_snap1.json --rows inputs\replay\advice-zf.json
.\.venv\Scripts\python.exe pipeline\advice_vs_play.py --chain --rotation-data inputs\RotationData.lua --inputs inputs\replay\Zul_Farrak_20261209_0204_snap1.json --rows inputs\replay\advice-chain-zf.json
.\.venv\Scripts\python.exe pipeline\advice_vs_play.py --rows inputs\replay\advice-*.json --out inputs\replay\advice-report.md
```

## Seal of Light, Seal of Justice and Blessing of Sacrifice (`seal_comparison.py`)

`pipeline/seal_comparison.py` plays each trash band's installed order (`--rotation-data`, default
`inputs\auto\RotationData.lua`) on the band's qualifying recorded pulls from `--history` (default
`inputs\auto\dungeon-history.json`) with the sheet and spellbook of the export in `--inputs`, with Seal of Fury
and with Seal of Light or Seal of Justice in its place. `--band` limits it to one band (repeatable). `--logs`
(a glob, repeatable) adds the Blessing of Sacrifice table: per party member, the enemy hits on them in your pulls
and the damage the blessing would have moved to you. `--rates` (with `--inputs`) adds the healer mana rates behind
the survival cost in `live_encounters.py` (`LOWEST_RATE`, `TAKEN_RATE`), per band and pooled over the pack bands;
re-measure them when the healer model or the level changes. `--out` writes the report to a file. It takes about a
minute for all three bands.

```powershell
.\.venv\Scripts\python.exe pipeline\seal_comparison.py --inputs inputs\auto\Maraudon_20261214_2354_snap206.json --logs "C:\Program Files (x86)\World of Warcraft\_forever_\Logs\WoWCombatLog-*.txt" --out inputs\seals.md
```

See [Seal of Light, Seal of Justice and Blessing of Sacrifice](parser-validation.md#seal-of-light-seal-of-justice-and-blessing-of-sacrifice-15-december-2026).

## Banking mana with Seal of Wisdom (wisdom_plan.py)

`pipeline/wisdom_plan.py` plays each addon-recorded run in order with the addon's Auto advice (as
`advice_vs_play.py` does) and once more per Wisdom plan around it: Seal of Wisdom and its Judgement on your target
while mana is under a share of maximum, then Seal of Fury, or the seal kept until mana reaches a higher share,
optionally only while one or two enemies are engaged. Mana carries from pull to pull. A pull that would open below
both its recorded mana and `--reserve` of maximum (0.40, `pull_alternatives.RESERVE`) waits for it at `--rate` of
maximum per second (0.05); `--reserve 0` lets every pull open at whatever mana the plan left. `--finite` makes
the enemies that died in the recording die from damage instead (`pull_sim_report.finite_encounter`), so a pull
where you deal less damage lasts longer and you take more swings; the report then compares your recorded casts'
replayed length with the recorded one. With `--inputs`, a
replay export, `--sv` its SavedVariables, `--rotation-data` the installed RotationData.lua, `--runs` trials per
run (10) and `--history` the dungeon history, it writes one `--rows` file. Without `--inputs`, `--rows` takes the
row files and the report goes to `--out` or the screen. Compare files with the
same plans and recovery settings. The report uses the common trial count
across runs and averages threat per second over those trials. Older files
without recovery settings can be compared separately. See the
[paired recovery results](parser-validation.md#wisdom-with-paired-recovery-15-december-2026).

```powershell
.\.venv\Scripts\python.exe pipeline\wisdom_plan.py --rotation-data inputs\auto\RotationData.lua --inputs inputs\replay\Zul_Farrak_20261209_0204_snap1.json --reserve 0 --rows inputs\replay\wisdom-zf.json
.\.venv\Scripts\python.exe pipeline\wisdom_plan.py --rows inputs\replay\wisdom-*.json --out inputs\replay\wisdom-report.md
```

## Simulator error by mechanic (sim_errors.py)

`pipeline/sim_errors.py` shows where the pull simulator and the log disagree. It works in two
steps. With `--inputs` (a recorded export), `--sv` (the intact SavedVariables that match it) and
`--runs` (trials per pull, 200 unless given) it replays every recorded pull of that export and
writes one row per pull to the single file named by `--rows`. `--history` selects the dungeon
history that names the dual wielding enemies; the export's own sessions are left out of that
decision. Without `--inputs`, `--rows` takes any number of row files and the script prints the
report, or writes it to `--out`.

The report gives, for each measure and group of pulls (all, run, pack size, enemy level, enemy
kind), the simulated total against the logged one and z, the difference in standard deviations of
the simulated total. It lists cells with absolute z of 3 or more. Small or rare samples may
not follow a normal distribution. A separate table shows differences when every trial gives
the same result, including effects absent from the simulation. The replay keeps the recorded
casts, swing times, hit sizes and facing. Check both the combat rule and the completeness
of the original observations before adjusting a formula.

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

## Gear comparison (gear_comparison.py)

Use `--inputs` for the current model export, `--history` for the character's dungeon archive
(default `inputs/auto/dungeon-history.json`) and `--runs` for paired event simulations per fight shape.
Use `--exposure` for a separate paired attack power check on every accepted pull, including spell
damage. It reports the level-weighted duration, sum of enemy lifetimes, incoming swings and damage
taken with the current character and priority. The default comparison uses the same finite HP rosters
as the joint search for event simulation. The rate model keeps fixed durations as a control.
Use `--sample-blocks` to include the simulated block adjustment in the rate calculation.
`--control no-absorb` gives Seal of Fury no Light's Fury absorb in the event simulation and
`--control fixed-length` makes every enemy leave at its recorded time whatever damage it took.
Give `--control` twice for both. The rate columns do not change, so the event columns show how
much of a difference each effect explains. `--healer` adds the group healer to the event simulation and
measures survival by the health missing at each pull's lowest point instead of the melee damage taken; the
item scores use that measure.
The report compares one stat at a time with identical enemy rolls and starting mana fractions.
It isolates melee damage taken. It excludes resistance, set healing and stacking health.

## Joint equipment and rotation comparison (joint_search.py)

Run `pipeline/dungeon_history.py` to refresh the local archive. Supply the current sheet with
`--inputs`, choose `--band` from `1 attacker`, `2-4 attackers`, `5+ attackers` or `Single boss`, and optionally
filter to pulls containing an exact `--enemy` name. The last band includes boss encounters with adds.
Use `--history` to select another archive belonging to the same character. The search requires the
cumulative minimum weight and at least two sessions. A named pack still includes the other attackers.

```powershell
.venv\Scripts\python pipeline\joint_search.py --inputs inputs\current.json --band "2-4 attackers" --enemy "Krol'dok Brute" --bulwark --runs 24
```

`--runs` is the number of simulations per shape and candidate. Repeat with a different nonnegative
`--seed` to check stability. `--bulwark` means the cooldown is available and Forbearance is absent.
It compares saving Bulwark with allowing it at the beginning, middle or end of a median pull. A delayed
cast waits until affordable. The search knows the historical median duration but cannot see upcoming hits.
The character starts with Fury already paid. The search tests the cumulative Fury priorities, including
reserving Holy Shield mana, on the equipped character and each supported individual swap. It lists
unsupported changes. It does not optimize sets, weapons, offhands, other seals or the next pull.

The same enemy rolls and starting mana fractions apply to each candidate. The report shows one example
sequence, the priorities, incoming damage, threat, damage dealt, mana spent, block refunds and ending mana.
Both reports require the recorded hits to account for every enemy death at the logged time and
at least two qualifying sessions. Each enemy starts with its recorded maximum HP. Other players
and pets repeat their recorded hits. The simulated paladin replaces the character's recorded attacks.
When a target dies its remaining attacks stop. The next available target follows the recorded order
of first melee contact. The paladin repeats recorded melee target changes while the new target is alive. Enemies receive their recorded effective heals up to maximum HP while the recipient and
any identified healer are alive. If a target survives longer, external damage continues at its observed effective
rate and previous melee attackers continue at the band cadence. No extra spell hits are invented.
The lowest mean total damage taken per completed pull defines the survival group using the existing 2% tolerance.
With `--rival-tps`, minimize the fraction of enemy time above the melee aggro threshold within that group.
This is a scenario with one rival generating the supplied threat per second on each enemy from contact.
Without that input the comparison uses threat per second. Within 1% of the most threat, prefer more damage.
This experimental report does not change addon priorities or item rankings.

## Shield and mana evidence (shield_audit.py)

Run `pipeline/shield_audit.py` to print per-session JSON from current and archived logs. It groups
paired Seal of Fury damage and absorb grants by zone and level, checks remaining pools at removal,
counts split hits, and compares native cost fields with short intervals between mana readings.
The output belongs in local `inputs/`.

## In-game self-checks (self_checks.py)

The addon records its own checks during normal play (`SelfCheck.lua`, from 0.5.112): a row per login with the
version and generated tables the client loaded and whether the styled panel attached, the client's blocked-action
reports and the addon's Lua errors at logout, and on each pull row the panel's refresh time and whether each
highlighted button still held the highlighted spell. `self_checks.py` compares those rows with the installed addon
and writes a pass, fail or no data line per check to `inputs\auto\in-game-checks.md`. The refresh runs it on every
build and names any failure in `last-refresh.md`.

`--sv` is the SavedVariables file, `--addon` the installed addon folder (default: `Interface\AddOns\ForeverProtLogger`
of the game folder that holds the save), and `--out` the report (default `inputs\auto\in-game-checks.md`). A panel
refresh longer than 16.7 ms (one frame at 60 frames a second, a judgement) fails the timing check.
