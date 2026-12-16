# Changelog

## 2026-12-16

### Changed

- Ruff checks the 120-character line limit. Tooltip exclusion rules have a separate module.
- The analytical gear model separates incoming damage, attacks, mana and item changes.
- Python commands import their shared calculations from library modules. Direct script names stay the same.
- The refresh and saved-run replay share one module for grouping runs and naming exports.
  Holdout checks and gear weights share the same stat conversions.

## 0.5.127

### Changed

- Split the panel refresh, event handling and startup checks into smaller functions.
  The panel reuses its row data between draws.

## 0.5.126

### Changed

- Tooltip estimates explain why a stat or effect is missing. Item hovers reuse the drawing functions
  and prepare detailed notes only with Shift held.

## 0.5.125

### Changed

- Rotation state, the panel and the gear command use the private addon namespace.
  Other addons can use the former global names without interfering with the panel.

## 2026-12-16

### Fixed

- Candidate swaps include Forever set thresholds. Timed spell power bonuses use proc uptime.
  Gear plans and tooltip caveats give the reason for omitted effects.
- Gear plans honor equipped copy limits and score damage per block like the worn tooltip.
- Event reports count pulls, sessions and weight after limiting the sample to nearby levels.
  They apply the level cutoff only after excluding incomplete kills.
- Enemy profiles store level, health and sample count in JSON rows so the PC refresh can write them.
- After-run reports, advice comparisons and defensive studies select the correct attacker band again.
  Holdout forecasts and joint gear and rotation searches use the enemy health module for encounter setup.

- Reports date runs by their first pull and show net mana differences in mana per pull.

- The rotation comparison applies Shieldsworn to Holy Strike and Warchief's Blessing to Cleanse,
  Devotion Aura, Retribution Aura, Hammer of Justice and Divine Shield. A group with no shared priority
  no longer stops the cumulative build. The PC self-check reads snapshot IDs from generated Lua tables.

- The Consecration report shows kill time for event plans and damage relative to Speed for single simulations.

- Alcaz projections use measured creature levels and health after the first recorded visit. Enemy profiles
  show each observed level and health pair and all incoming damage abilities.

### Changed

- The theory report compares event priorities and shows how removing each ability changes the result.
  The timed rate optimizer is retired. The separate payment audit replays supplied casts.
- The event simulator applies haste once to global cooldowns, including casts before combat.
  Holy Strike keeps its 1.5 second global cooldown.
- Shieldsworn allows direct spell blocks for six seconds after Holy Strike. The simulator
  accounts for the blocked damage, Holy Shield charges and mana returns.
- Talent comparisons and the Shieldsworn respec use the same event mechanics on described and recorded
  fights. Removing Shieldsworn or Sanctified Judgement removes its effects. Holy Conduit discounts all
  four spells in its saved text. Failed replanning keeps a compatible cached talent order.
- Performance reports compare event orders on each pull and check their example casts against the payment audit.
- Recorded rotation comparisons use paired event simulations for the shared order, individual pulls,
  held-out pulls, mana reserves and delays between casts. They include heals after the last enemy dies.

- Speed, Sustain and Survival use event trials even when enemy health is incomplete. The trials set
  each opening mana fraction explicitly and compare affordable Consecration ranks while protecting
  Holy Shield. The report shows the chosen rank and ability order.

- The cumulative search plays each order on the event simulator. The 2 to 4 attacker comparison
  measures the threat gained per additional mana spent on Consecration.

- The standalone seal, gear and low-mana comparisons use the same event policies as the live grid.
  Wisdom reports separate unused returns at the mana cap. Hold checks the last five seconds even
  between swings.

- The event simulator builds the in-combat seal tables for single enemies and bosses. It checks the
  group healer's cost, net threat and damage on the cumulative enemy for each band.

- The event simulator compares pre-casting Fury or Crusader and keeping an active Fury before a boss.
  Without enough isolated kills it uses the cumulative boss duration.

- Event item comparisons apply timed per-hit reductions and look up client proc rates by item ID.
  The command identifies unsupported effect lines instead of dropping them.

- Order comparisons read the installed Holy Shield reserve and generic boss priority. They repeat the
  search with Hammer of Justice when its position affects the order.

- Gear stat weights come from paired event simulations for trash and bosses. A pack size missing from
  the latest run still gets a gear profile when the cumulative history supports it.

## 0.5.124: Upgrade scores against the item worn now

### Changed

- A candidate's upgrade score compares with the item worn now when the score table never scored that item (a
  quest reward or drop equipped since the build). The worn item's value against the item the table was built
  with comes from its stats estimate (`ItemEstimate.lua` `approximate` limited to that slot) and is subtracted
  from the candidate's row, with survival, margin and scenario lines. Shift names the estimated item. Before,
  the rows stayed against the old item under "Compared with <old item>, worn when the scores were built".
  Requested by Chris, 16 December 2026 (Gizlock's Hypertech Buckler showed against Crest of Elucidation
  while Fatebound Buckler was worn).
- The PC scores the item list `config/candidates/levels_48_60.yaml` (395 dungeon drops, quest rewards and other
  items for levels 48 to 60) into the score table's `catalog`, by Wowhead item id (`build_item_scores.py
  --candidates`, `pipeline/candidate_items.py`). A tooltip for a listed item that is not in your bags or bank shows
  that model score instead of "Estimate from stats only", and a listed item worn since the build is compared through
  it. Items with a random suffix and items outside the list still use the in-game estimate. Before, the table held
  only worn, bag and bank items (5 scored items in the 16 December Alcaz Prison build).

## 0.5.123: Thirty snapshots, no mana recorder

### Changed

- The addon keeps 30 snapshots (`settings.keep_snapshots`, was 200; a saved 200 becomes 30). The PC keeps every
  snapshot it read (`pipeline/snapshot_archive.py`). Chris's choice, 16 December 2026.

### Removed

- The mana recorder (`mana_probe` in pulls, `pipeline/mana_probe.py`); its comparison is done
  (docs/validation/2026-12-15.md). Old saves drop their `mana_probe` rows at the next pull. In the mock the 60 s
  pull scenario went from 395,887 to 340,777 Lua lines and 2,345 to 1,750 KB allocated.

## 0.5.122: Colour on the Cleanse button

### Added

- `CleanseOverlay.lua` colours your Cleanse button while you or a party member has an effect it removes: blue for
  Magic, green for Poison, brown for Disease (Purify: Poison and Disease). One AuraContainer per unit (you, party
  1-4) with one slot per type, filter "HARMFUL" with the candidate filter `includeDispelTypes`, as EllesmereUI's
  raid frames build their dispel highlight. The client shows each slot; the addon sizes and colours it only when the
  client creates it and never writes to it again. Only the addon's own holder frame moves to the button, out of
  combat. Setting `cleanse_overlay` (settings page, `/fpl rotation cleanse`); `FPLRotationDB.workarounds.cleanse_overlay`
  saves whether the containers were built and how many slots were coloured.

## 2026-12-16: Snapshot archive on the PC

### Added

- The refresh keeps every snapshot it reads in `inputs/auto/save-copy/snapshot-archive.json.xz`
  (`pipeline/snapshot_archive.py`), and `fpl_sv.load_sv` adds the archived snapshots older than the save's
  oldest when the archive sits beside the save. This lets the addon keep fewer snapshots (Chris, 16 December
  2026) without losing history on the PC.

## 2026-12-16: Version read from the TOC, one tooltip number helper

### Changed

- The tests read the addon's version from the TOC, and `tests/test_version.py` checks that the Lua file, its
  header, the README status line and a changelog heading match it.
- `model/tooltip_numbers.py` holds the tooltip number and duration readers that `effect_text` and `paladin_mods`
  each had.
- `PARRY_HASTE` and `PARRY_FLOOR` name their source (the classic client's rule) and are marked unmeasured.

### Removed

- `item_effects.parse_lines`, which nothing called.

## 0.5.121: Cleanse cue removed

### Removed

- The Cleanse cue (`Dispel.lua`, the `dispel` setting and `/fpl rotation dispel`). In Alcaz Prison on 16 December
  2026 its AuraContainer slot raised "Attempt to access forbidden object" from a tint parented to the Blizzard aura
  button, also after an `IsForbidden` check returned false, and it never showed an effect with Shadow Word: Pain,
  Drain Life and Serpent Sting on the group. The addon can't read auras in combat, so it could only
  show the cue between pulls. Chris uses EllesmereUI's unit frames, which colour dispellable debuffs. Cleanse stays
  valued in the pull simulator.

## 2026-12-16: Lines that hold only while a bleed or stun is on you

"Increases Strength by 38 while affected by a Bleed" (Fingerbreaker Stamp) and Ironweave's "reducing damage taken
while Stunned by 15%" now count at the share of pull time that condition is on you, per pull band. The refresh
measures it once a day (`pipeline/condition_shares.py`, command line `condition_uptime.py`): every debuff creatures
put on you in the combat logs, joined by time to the dungeon history's pulls, with bleeds and stuns named by effect
name. `debuff_scan.py`'s log reading moved to `pipeline/debuff_lines.py`.
## 2026-12-16: Shorter simulator, replay and scoring functions

### Changed

- `pull_sim.run` and `cast`, `pull_incoming._mob_swing`, `pull_sim_report.recorded_pull` and `prepared_pulls`,
  `rotation_observations._native_timelines`, `rotation_search.run_priority`, `build_item_scores.build` and
  `model_modes.evaluate_gear` are split into helpers under the 100-line limit. The random draws, the tables and
  the replays are unchanged. Only the rate model's three functions and `fpl_refresh.build_tables` stay over it.

## 2026-12-16: Replay test on an anonymised Maraudon log

### Added

- `tests/fixtures/replay/` holds 10 minutes of the 14 December 2026 Maraudon combat log and the SavedVariables
  records of that time, gzipped, with every player's name and GUID and every pet's name replaced
  (`tests/make_replay_fixture.py`). `tests/test_replay_fixture.py` exports its 7 pulls and replays them on the
  simulator, so CI compares the parser and the simulator with a real log: threat bias -0.8% and 8.3% per pull,
  mana at the end -6.8%.

## 0.5.120: Cleanse cue leaves the client's aura slot alone

### Fixed

- The Cleanse cue no longer raises "Attempt to access forbidden object from code tainted by an AddOn" (Dispel.lua
  line 108, Alcaz Prison, 16 December 2026). Once the client puts an aura in an AuraContainer slot, the slot and the
  cue's tints and icons parented to it are closed to addon code, in and out of combat. Each call on them now checks
  `IsForbidden` first and skips a closed object; the tints keep their last places until the slot opens again, and
  `FPLRotationDB.workarounds.dispel.closed` records the time a call was skipped.

## 2026-12-16: Shorter report functions

### Changed

- `pipeline/event_report.py` holds the event comparison's report lines (`lines`, `band_lines`, `row_line`,
  `check_lines`), so `live_encounters.py` is under the 1,000-line limit and `rotation_report` no longer imports it.
- `replay_validation.validation_lines`, `item_score_report.report`, `rotation_report.describe` and `prepare`, and
  `performance_report.describe` are split into section helpers under the 100-line limit. Outputs are unchanged.

## 2026-12-16: Percent of Spirit and armor, spell damage taken debuff

"Increases Spirit by 5%" and "Increases your Armor contribution from items by 4%" now count as that share of your
Spirit or armor, in points. "Spell damage taken by target increased by 15% for 5 sec" counts as threat: your spell
damage's share of your threat (0.70 in the 14 December Maraudon log summary: Consecration, Retribution Aura, Holy
Shield, Judgement and Seal of Fury, Holy Strike, Touch of the Grave and Fiery Weapon) on the target's share of the
pull, at the debuff's uptime. Lowering your targets' magical resistances gives the reason that enemies have no Holy
resistance to lower.

## 2026-12-16: Boss order on the event simulator

### Changed

- `live_encounters.refine` compares the Single boss order on the event simulator, with the timed search's order
  without Seal of the Crusader as an added candidate, and runs the Hammer of Wrath, Exorcism, Holy Wrath, Hammer
  of Justice, Turn Undead and aura checks on the chosen order. `boss_checks` is removed. On Maraudon snapshot 216
  the boss order keeps Seal of the Crusader (3% more threat per second, net threat tied, 195 more mana per pull),
  Hammer of Wrath and Exorcism leave it and the boss aura is Retribution Aura (docs/parser-validation.md).
- The event simulator opens with Seal of the Crusader once a pull and, on a pull with a boss, only on the boss:
  it judges the boss and changes to Seal of Fury, and on an add it changes to Fury without a Judgement of the
  Crusader (Chris, 16 December 2026). It used to reopen Crusader on every target without its Judgement, 3.7 times
  a pull on Maraudon boss pulls with adds. Boss pulls name their boss through the profile label
  (`rotation_cumulative.pull_shape`'s `bosses`, `pull_sim.Mob.boss`).
- The boss opener is Seal of Fury at any mana when the event simulator's boss order has no Seal of the Crusader
  (`rotation_data.event_opening`).

### Fixed

- `live_encounters.select` and `tied` no longer keep an incumbent order that is short of the safe rows on survival
  when it is also more than the tolerance behind on net threat (`survival_only_reversal`).

## 2026-12-16: Silence and disarm procs, Mana Spring Totem

Silence procs ("Chance on hit: Silences an enemy ... for 6 sec") now count as the target's share of the spell damage
you take, removed for the proc's uptime. Disarm procs and uses count as half of an armed enemy's melee damage
(Wowpedia's vanilla archive gives 50-70% less damage for mobs that wield weapons), on the pull's Humanoid share.
Neither counts on boss profiles. The Enamored Water Spirit's Mana Spring Totem counts as 396 mana per use. Deceit's
decoy and the Benediction/Anathema swap get their own no-value reasons. `model/item_effect_values.py` now holds the
valuation of the effect kinds `model/item_effect_rules.py` reads.

## 2026-12-16: Item lines that change your abilities valued on the event simulator

Item lines that change a paladin ability (cooldowns, mana costs, cast times, stun and fear seconds, Judgement damage
and duration, seal duration, Judgement of the Crusader's bonus, Holy Shield block value) are read into modifiers by
`model/paladin_mods.py` and played on the event simulator by `pipeline/modifier_events.py`: the same pulls, orders and
scoring as `talent_events.py`, plus the single boss pulls. The values, in Stamina equivalents per band, go to
`inputs/auto/ability-modifiers.json`, which the item scores and the in-game line values read. A modifier worth
nothing in every band shows in game as "No fight value" with the reason ("your simulated pulls don't cast
Cleanse"). The refresh runs the step after the rotation tables when the file is missing, a day old or from another
level (about a minute on the PC's pulls). At level 51 on 397 pulls: Judgement of the Crusader +33 is worth +53
Stamina on single targets, Hammer of Justice +0.5 s +20 on single targets, Judgement damage +4% +2 to +8, seal
duration +4 s +5 to +8 on packs, Swift Judgement 10 s shorter +1 to +5, Holy Shield block value +30% +3 to +7.

## 0.5.119: Every item in the Forever database

`config/items/forever_items.json.gz` lists every wearable item in WoW Forever's client data (11,592 items, 2,088
more that the item tables leave out, and 198 sets), built by `pipeline/forever_catalog.py` from wowsims/forever's
extract of Forever's game files (MIT licence, pinned commit). Every one of its 1,225 distinct effect lines and set
bonuses is now read by `model/item_effects.py` or the new `model/item_effect_rules.py`, or named with the reason it
has no fight value; `tests/test_effect_lines.py` fails on any unread line. New effect kinds: enemy attack power
lowered, enemy stuns, faster attacks, lower mana costs, more damage taken from one school and melee immunity, each
valued through the existing item channels. `pipeline/effect_coverage.py --catalog` reports the coverage with a count
of the no-value lines by reason.

The refresh now gives the in-game estimate a per-profile value for every effect line of catalog items within 10
levels of you (`model/line_values.py`, `model/item_catalog.py`), and the table carries `line_reasons`, so a line
with no fight value shows "No fight value: <line> (<reason>)" in place of "Not counted". Two folded stat lines ("damage
and healing done by up to N for all magical spells and effects", "chance to Block attacks with a shield") are read
by ItemEstimate.lua itself so their stat token is not counted twice.

## 0.5.118: Enchants scored apart from items

Item scores compare items without their enchants, and each enchant gets its own value (Chris, 2026-12-16). A worn
item's value and every swap leave out the enchant on either item (`model/enchants.py` `base_item`); Mithril Spike no
longer counts for or against a shield. `model/enchant_values.py` scores each enchant per profile: one on worn gear
by what taking it off would lose, one on a bag or bank item or in the catalogue by what it would add. Weapon damage
enchants count on the worn main hand; a slaying enchant keeps its "vs <type>s" line, now on the enchant.

The catalogue `config/enchants.yaml` (64 enchants) is written by `pipeline/enchant_catalog.py` from wowsims/forever's
item database, which carries Forever's enchant IDs, with proc, spike, weapon damage, block, crit, dodge, threat and
speed effects from Wowhead Forever's spell tooltips. Minor Speed counts 4% movement speed (Forever's spell 13890),
not Classic's 8%.

In game, `ItemEnchants.lua` adds the lines: under a worn item's value "Enchant: <name>" with its value, and with
Shift up to three other enchants for the slot as the change from yours; under a candidate's rows "Your enchant:
<name>" for the enchant on the item it replaces, and for an enchanted candidate "Its enchant" and "As enchanted"
(the rows plus its enchant less yours). Estimates for items outside the table no longer note enchant lines.

## 2026-12-16: Guard Captain trinkets in the candidate list

### Added

- Jewel of the Guard Captain (270225) and Rune of the Guard Captain (19120), sold at Revantusk Village, are in
  `config/candidates/levels_48_60.yaml`, so the gear plan scores them and the table carries their tripled-in-Forest
  lines in `line_values`.

## 0.5.117: Biome item effects and every read line counted in game

Items whose effect changes by area type now count it by the table's zone. `config/biomes.yaml` lists the biomes of
98 zones and dungeons from Wowhead Forever's Biomes Overview Guide (patch 1.60.1); `model/biomes.py` reads it. A line
"This effect is doubled/tripled in <biome> areas" counts that multiple where the encounter's zone has the biome and
its base value elsewhere (`zone_bonus`, `zone_mult`); "... in <biome> areas" counts only there (`zone_only`). Profiles
carry their zone (`ZONE`, from `recordings.encounter_inputs`), and the table carries `biomes` for ItemEstimate.lua,
which applies the same rule and notes when a bonus does not apply. `fpl_items.equip_stats` leaves biome lines to
`item_effects`, so the stat token is not counted as well.

Every candidate-list effect line the model reads now has a per-profile value in the table (`line_values`,
`model/line_values.py`); ItemEstimate.lua uses it for a line it cannot read itself, so such lines no longer show as
"Not counted". The item channel values now include Incoming damage (%), Enemy armor and Health.
`tests/test_effect_lines.py` fails when a candidate-list line has no rule or reason, or reads into a stat with no
weight; one shorthand line remains listed (Dragonscale Breastplate). Charm resistance is now named as no fight value.

## 2026-12-16: Log parser separate from its command line

### Changed

- `parse_combatlog.py` holds only its command line. Reading log lines (event sets, advanced block positions,
  `iter_events`, `log_num`, `damage_fields`, `miss_fields` and the rest) moved to `pipeline/combatlog_lines.py`,
  and `Parser` to `pipeline/combatlog_pulls.py`. Modules import those, `combatant_info` and `combat_summary` directly.
- `Parser.run`, `Parser.collect`, `fpl_logvalues.log_values` and `item_effects.parse` are split into helpers.
  The tooltip outcome patterns moved to `model/effect_text.py` (`outcomes`). The Maraudon snapshot 216 export is
  identical before and after, and `item_effects.parse` gives the same records for all 426 tooltip lines in the
  local inputs.

## 2026-12-16: Export builder separate from its command line

### Changed

- `fpl_export.py` holds only its command line. The export's builder, `run()` and `options()` (the command line's
  defaults for a caller in the same process, used by `replay_exports`) moved to `pipeline/fpl_build.py`. Modules
  that read names through `fpl_export` import the `fpl_*` module that defines them. The Maraudon snapshot 216
  export is identical before and after.

### Added

- `tests/test_import_graph.py` fails when a script (a module with a `__main__` block) not in `SHARED_SCRIPTS` is
  imported by another module, and when a listed one no longer is.

## 0.5.116: Long trinket uses saved for bosses

A use effect with a cooldown of 5 minutes or more (`item_effects.DEFAULTS["long_use_s"]`, 300 s) now counts as
ready once per pull on boss profiles and as nothing on the pack bands (1 attacker, 2-4, 5+), since such uses are
saved for bosses. Shorter cooldowns keep the spread rule, min(1, pull interval / cooldown). This applies to stat
uses, damage and healing uses, and fear immunity, in `build_item_scores` (profile flag `BOSS_PROFILE`, rate key
`boss`) and in ItemEstimate.lua for items outside the table. When to use it within a run is left to a future
whole-dungeon simulation.

## 0.5.115: One aura before a pull

Out of combat the aura advice no longer follows the targeted enemy or the last pull's size. The aura you run stays
while any pack band's event simulator pick is that aura; with none running, or one no band picks, the addon suggests
the pick with the most recorded pulls, Retribution on equal counts (`prePullAura` in RotationBuffs.lua). Inside a
pull each band's pick still applies. Evidence: docs/parser-validation.md, "Pre-pull aura".

## 2026-12-16: No local data read in model/

### Changed

- `encounter_scores` no longer reads `inputs/auto/weight-errors.json` when imported. `pipeline/weight_error_file.py`
  reads it, `encounter_scores.error_table` lays the measured errors over `WEIGHT_ERROR`, and
  `build_item_scores.build` passes that table to `score_profile`, so tests no longer depend on the local file.

### Added

- `tests/test_import_graph.py` checks that `model/` reads nothing under `inputs/` and that only the stat-weight
  model has a command line.

## 2026-12-16: Shorter exporter functions

### Changed

- Ten exporter functions over 100 lines are split into named helpers without changing what they compute:
  `fpl_export.build`, `fpl_logs.scan_logs`, `fpl_sections.assumption_values`, `fpl_char.buff_independent`,
  `fpl_buffs.classify_auras`, `fpl_fits.measure_conversions`, `fpl_items.item_record`, `fpl_sv.fill_for_replay`,
  `combat_summary.summarize` and `defense_calibration._scan_segment`. The export of Maraudon snapshot 216 and the
  defense calibration counts of the six newest logs are identical before and after.

## 0.5.114: Holy Wrath

The event simulator models Holy Wrath (`pull_sim`, `live_encounters.holy_wrath_check`): a 2 s cast that hits and
stuns every engaged Undead and Demon enemy. The refresh checks it first, early and last in each band against
all-Undead pulls; on Maraudon snapshot 217 it stays out of every band (docs/parser-validation.md, "Holy Wrath").
RotationData.lua carries `holy_wrath` on a profile where the check places it, and the addon then adds it against
Undead and Demon targets after Exorcism (`RotationAdvice.lua`).

## 2026-12-16: Fear immunity and resistance use effects (addon 0.5.113)

Glimmering Mithril Insignia's "Use: Increases all Resistances by 10 and grants Immunity to Fear for 30 sec. (10 Min
Cooldown)" showed as "Not counted": neither `item_effects.parse` nor the addon's estimate read a buff joined to a
second effect by "and grants", and the gear scores had no value for fear immunity.

- `parse_combatlog` counts the fears an enemy puts on you per pull (`fears`, `feared_s`), from the spell IDs in
  constants.yaml `fears` (`pull_effects.FearClock`). The export's FIGHT gains `FEARED_S` (seconds feared per pull)
  and `FEAR_PULLS` (share of the run's pulls with a fear); each encounter profile takes its own `FEARED_S`.
- `item_effects` reads the Insignia's line as resistances for 30 s plus a new kind, `fear_immunity`, worth the
  threat the prevented feared seconds would cost (`fear_lost_share` 0.78, measured on the 12 fears on Phiir in the
  logs). A use is saved for the pulls with a fear. Mark of Resolution's 1% fear chance counts the same way.
- ItemScoreData profiles carry `feared_s`, `fear_pulls` and a `Threat (%)` effect weight; `ItemEstimate.lua` prices
  the same line on items outside the table.
- On Maraudon (log of 14 December) the only fear on you was Princess Theradras's Repulsive Gaze, 1.5 s in one of
  95 pulls: the Insignia's fear immunity is worth about 2% threat on her profile (about 6 Stamina equivalents at the
  default model's weights) and nothing elsewhere.

## 2026-12-16: Four long modules split

### Changed

- `Pull`'s setup methods (`_init_*`, `_queue_events`) and `_stream` moved from `model/pull_sim.py` to the
  `PullInit` class in `model/pull_init.py`.
- The group healer (`Healer`, `HealerState`, `draw_quantile` and the Renew and Prayer of Mending timings) moved
  from `model/pull_rules.py` to `model/pull_healer.py`, and `EPS` to `model/pull_events.py`.
- The recorded pull's sheet helpers (`regen_sheet`, `recorded_crit`, `recorded_creed`, `worn_item_procs`, the
  set-bonus readers and `historical_weapon`) moved from `pull_sim_report.py` to `pipeline/recorded_sheet.py`.
- Table installation (`addon_dir`, `toc_entries`, `publish`, `installed`, `install_tables`) moved from
  `fpl_refresh.py` to `pipeline/table_install.py`.

## 2026-12-16: Review fixes

### Changed

- `enemy_crit`, `ENEMY_CRIT_LEVEL` and `LOW_LEVEL_ENEMY_CRIT` moved from `forever_prot_weights_model.py` to
  `ability_formulas.py`, so the event simulator (`pull_sim.py`, `pull_incoming.py`) no longer imports the rate model.
- `parse_combatlog.load_constants` is now `read_constants`, so it is not confused with
  `fpl_common.load_constants`, which adds the consumable buffs.
- `enemy_profiles.npc_id` is now `guid_npc_id` (it reads any unit type, unlike `parse_combatlog.npc_id`), and
  `switch_thresholds.band_of` is now `band_of_count`. `prescore_items` uses `build_item_scores.enchant_id` instead
  of its own copy.
- Luacheck reports a name redefined in the same scope (41x); it still ignores names that reuse an outer scope's.
- `workflow/HANDOFF.md` opens with the current state, and its entries are headed sections.

### Added

- `tests/test_size_limits.py` fails on a module or addon file over 1,000 lines or a Python function over 100,
  with the current exceptions listed. `tests/test_docs_flags.py` also checks `model/` scripts and single-quoted
  flags, and `tests/test_import_graph.py` checks that module names are unique.

## 2026-12-16: Single boss plans from the event simulator

The Single boss Speed, Sustain and Survival plans in RotationData.lua come from `live_encounters.event_plans`, as
the pack sizes' do. On Maraudon snapshot 216 all three are the boss order (Seal of the Crusader > Seal of Fury >
Holy Shield > Holy Strike) at 921 mana, where the rate model planned Seal of Fury with Consecration at 1,675 to
1,979 mana (docs/parser-validation.md). The rotation report's "Objective plans on the event simulator" gains a
Single boss table.

## 2026-12-16: Shorter documentation pages

`docs/pc-tools.md` is now an index of six pages under `docs/tools/` (recording and export, gear, calibrations,
reports, talents, refresh), and `tests/test_docs_flags.py` reads those pages. The 15 December measurements moved
from `docs/parser-validation.md` to `docs/validation/2026-12-15.md`, with named anchors left in the archive index.
Changelog entries for 14 December and earlier moved to `docs/changelog/2026-12-08-to-14.md`. Links in other
documents point to the new locations; no text was dropped.

## 2026-12-16: No import cycles

The pull size bands (PACKS, BANDS, band_of and the level scale) moved to `pipeline/pull_bands.py`, which
`rotation_cumulative` and `upcoming_dungeons` both import. `projected_weights` moved to `upcoming_dungeons`.
`rotation_cumulative.report` takes the event simulator's band lines as an argument (`live_encounters.band_lines`)
instead of importing `live_encounters`. `addon_data`, `apply_timing` and `_live_plans` moved to
`pipeline/rotation_table.py`, so `pull_sim_report` writes the addon table without importing `rotation_data`.
`tests/test_import_graph.py` now fails on any cycle.

## 0.5.112

The addon records its own checks during play (`SelfCheck.lua`): a row per login in `FPLRotationDB.self_checks` with
the version and generated tables the client loaded and whether the styled panel attached, and at logout the client's
blocked-action reports and the addon's errors since login; each pull row gains `check` with the panel's refresh count
and time (debugprofilestop) and the highlight check, which reads each highlighted button's slot again every 2 s and
counts a slot that holds another spell. Nothing is shown. `pipeline/self_checks.py` compares the rows with the
installed addon and writes `inputs/auto/in-game-checks.md`; the refresh runs it on every build.
workflow/IN_GAME_CHECKS.md lists what is now automatic and the four items that still need a person.

## 2026-12-16: Pack objective plans from the event simulator

The Speed, Sustain and Survival plans of the 1, 2-4 and 5+ attacker sizes in RotationData.lua come from
`live_encounters.event_plans` instead of the rate model: candidate orders (the size's Threat order, its variants and
the rate model's plans) play every recorded pull of the size with the group healer. Speed has the shortest kill time,
Sustain the least mana within 1/0.9 of Speed's time, Survival the lowest survival cost; a tie keeps the Threat order.
The single-attacker reserve comes from the event Sustain plan. The rotation report gains "Objective plans on the
event simulator". Single boss keeps the rate model. On Maraudon snapshot 216 the 5+ Sustain plan drops Consecration
and the reserve falls from 472 to 288 mana (docs/parser-validation.md).

## 2026-12-15: Shorter export, refresh and gear evaluation functions

`fpl_export.build`, `fpl_refresh.build_tables` and `model_modes.evaluate_gear` were 316, 254 and 242 lines. Their
stages are now separate functions (the export's sheet choice, pull pairing, log measurements, FIGHT section and
per-pull records; the refresh's calibration update and its score, rotation, advice and install step; each gear
option's notes), and the three are 159, 149 and 142 lines. Outputs are unchanged.

## 2026-12-15: Six modules left in the import cycle

`pipeline/recordings.py` holds the recording helpers that were in `build_item_scores.py` (`match_recordings`,
`encounter_inputs`, `saved_character` and five more). Scripts import `fpl_export`, `model_modes` and `pull_rules`
directly. `pull_actions`, `priorities` and the Wisdom helpers moved to `rotation_theory.py`, `rotation_orders` and
`orders` to `live_encounters.py`, `calibrated` and `dynamic_case` to `enemy_health.py`, `PACKS` to
`rotation_cumulative.py`, and the Exorcism and Hammer of Justice rules to `live_encounters.py` (`exorcism_rule`,
`justice_rule`). The remaining cycle has 6 modules instead of 17. Outputs are unchanged.

## 2026-12-15: Fewer import cycles between scripts

Scripts no longer import `build_item_scores.py` to write files: `write_atomic` and the Lua table encoder `lua` are in
`pipeline/generated.py`, which imports nothing from the checkout. `physical_share` and `armor_constant` moved to
`model/ability_formulas.py`, `wisdom_clusters.py` is part of `wisdom_calibration.py` (its `scan` is `scan_pairs`), and
the replay scripts read RotationData.lua with `replay_experiment.load_orders`. `rotation_observations.py` and
`defense_calibration.py` import the export's modules (`fpl_logs`, `fpl_sv`, `fpl_items`) directly. Four import cycles
are gone and the largest went from 29 modules to 17; `tests/test_import_graph.py` fails on any new cycle and on a
`model/` module that imports a script. Outputs are unchanged.

## 2026-12-15: Every talent on the event simulator

`talent_events.py` prices the talents the saved build lacks and the Protection talents a build leaves out
(`Events.full_tree`), and offers them to the search with `--full`. `pull_sim` models Vindication as a proc with an
optional spread by tab targeting, Vengeance, Eye for an Eye, Seal of Command, Repentance, Holy Shock, Reverence,
Spiritual Focus and Consecrated Ground. `--boss` adds the single boss pulls as a band. The refresh's search is
unchanged.

## 2026-12-15: Independent pull_sim random streams

Each `pull_sim` random stream takes its seed from a hash of (run seed, stream name, enemy index) in `_stream`. The
old seeds were linear in the run seed, so runs with neighbouring seeds shared streams: the healer stream of seed s
was the attack stream of seed s + 1, and `simulate` plays seeds seed, seed + 1, and so on. Every simulated result
changes by sampling noise; paired comparisons on one seed still meet the same rolls.

## 2026-12-15: Separate seed for item proc rolls

`pull_sim` seeded `rng_items` with the same value as `rng_seal`, so on every seed the item proc rolls drew from the
Seal of Light, Judgement of Light and Seal of Justice roll sequence. `rng_items` now has its own seed. Simulated
results for setups with item procs change by the sampling noise of those rolls; setups without item procs are
unchanged. Long report functions in `pipeline/` and `model/` have docstrings.

## 0.5.111

Two addon files are split without a change in behavior. `ItemEstimate.lua` holds the item key reader and the score
estimate for items outside the score table, which `ItemScores.lua` reads through `ns.itemEstimate`.
`SnapshotStore.lua` holds the text archive, slimming of old snapshots and shared sections from `Snapshots.lua`.
`/reload` loads the new files.

## 2026-12-15: Talent order on the event simulator

`pipeline/talent_events.py` runs `talent_path.py`'s search with every build played by the event simulator on the
1, 2-4 and 5+ attacker pulls near the character's level, valued in Stamina equivalents from the survival cost and
threat net of mana. `pull_sim` models Sacred Arbiter, Shieldsworn and Sanctified Judgement, and
`pull_sim_report.with_saved_talents` applies their saved ranks to every event setup. `advice_data.py` uses the
event search when the refresh passes the dungeon history and the rotation table, and searches again once for a plan
from the formula search.

## 2026-12-15: RotationData and gear score report in their own modules

`pipeline/rotation_data.py` builds RotationData.lua's table (`complete_profiles`, `objective_plans`, `addon_data`)
from a `rotation_report.analyze` result, and `pipeline/item_score_report.py` writes the gear score report that
`build_item_scores.py` used to hold. The command lines and the generated tables are unchanged.

## 2026-12-15: Pull simulator in three files

`model/pull_sim.py` keeps the event loop, setup and casting; your attacks are in `model/pull_attacks.py` and the
enemies' actions, damage taken and healing in `model/pull_incoming.py`. `Pull.__init__` is split into one method per
part of its state. Simulated results are unchanged.

## 2026-12-15: Shared command line for the replay experiments

`switch_thresholds.py`, `defensive_thresholds.py`, `advice_vs_play.py` and `wisdom_plan.py` read their common flags,
load the export or logs and write the report through `pipeline/replay_experiment.py`. Flags and output are unchanged.

## 2026-12-15: Report after each dungeon run

`pipeline/after_run.py` compares each finished dungeon run with the forecast and the planner built from the
sessions before it (`holdout_runs.run_rows`, limited by `sources` to those two predictions), and writes
`inputs/auto/after-run.md`. The watcher runs it while no save waits (`fpl_refresh.AfterRunJob`) and stops it when
one arrives. Each run's rows are kept, and the stat errors measured on all of them are written to
`inputs/auto/weight-errors.json`, which `encounter_scores.measured_errors` reads in place of `WEIGHT_ERROR` for stats
with 20 or more band samples. `holdout_runs` measures the share of the healer's pool spent on you (`healer`).

## 0.5.110

Saved snapshots share a section with the next snapshot when the two differ only in a spell's cooldown state, an
item's durability or a volatile tooltip line (durability, sell price, cooldown remaining and the rest of
`Tip.VOLATILE`). Before, any such difference kept a full copy. The older snapshot reads the newer one's values for
those parts; no PC script reads them. The stored snapshots are shared again once at login (`shared_sections` 2). On
the 15 December save this takes the shared sections from 4.2 MB to 2.7 MB, about a fifth of the file.

The emergency cue check refills its two working tables instead of making new ones on each cooldown event.
`U.same` is removed; nothing else used it.

## 2026-12-15: Gear plan margins, armor type and 67 more candidates

`gear_plan.py` prints each score's margin and marks cloth, leather and mail (the list's `armor_type`) as loot meant
for other classes, kept out of the place totals and the upgrade order. `config/candidates/levels_48_60.yaml` marks
22 mail items and adds 67 items from the same zone pages that the first filter left out; every entry's stats were
checked against its Forever tooltip.

## 2026-12-15: Ties between pack orders broken on recorded pulls

When orders are tied on the projected shapes in both trial batches (`live_encounters.tied`: safe on survival and
within `TOLERANCE` of the best net threat), `compare` replays them on the band's recorded pulls
(`recorded_tiebreak`, the qualifying pulls the confirmation uses) with paired seed blocks. A challenger replaces the
pick when its survival cost is lower by more than two paired standard errors, or when it is not higher by more than
two and its threat net of mana is higher by more than two. The refresh report lists each tied order's difference.
The owner chose this rule on 15 December 2026.

## 0.5.109

In a pull on Auto the panel shows the Survival pick under 50% health. The game hides your health in combat, so the objective
cannot change on it; the panel instead draws the Survival pick, Holy Shield while it is ready, over the Next icon
and its two lines through a step curve on `UnitHealthPercent`, the same client-side read the emergency cues use. The
cover shows only under the share (`LOW_HEALTH`), on Auto, without urgent party threat, and when Holy Shield is not
already the next ability or up. Survival's other order changes are not shown. Repainted on each draw and on
`UNIT_HEALTH`.

The emergency cue on Templar's Bulwark shows under 70% health, up from 50%: on 281 grouped pulls the survival cost
in the healer's mana was lowest from 70 to 90% (docs/parser-validation.md, "Health cue thresholds under the
survival cost, 15 December 2026").

## 2026-12-15: Holy Strike tried ahead of Consecration

`live_encounters.variants` also tries an order without Holy Strike with it inserted just before Consecration, where
the Sustain and Survival orders have it, besides appending it at the end.

## 2026-12-15: Health cue thresholds under the survival cost

`switch_thresholds.measures` and `defensive_thresholds.measures` report the survival cost in the healer's mana
(`live_encounters.survival_costs`, split out of `measure` with `group_swing_rate`). `defensive_thresholds.py` tries
Bulwark at 30 to 100% and adds a table with cooldowns carried between the pulls of a log (`chained`, `COOLDOWNS`).
On 281 grouped December pulls Bulwark at 70% has the least survival cost; the addon's cue is set from this
measurement.

## 2026-12-15: The healer's Renew rate from the newest pulls

`incoming_healing.GROUP_HEALER.hot_chance` is fitted on the newest 160 pulls with the healer (`HOT_RECENT`,
`recent_rows`) and is 0.682, up from 0.408 fitted on every pull. Replays of pulls before 7 December use
`EARLIER_HOT_CHANCE` (0.393) through `healer_on`. `fit` reports both, and `validate` and `fit_hot_chance` take
`mend_since` so pulls from before Prayer of Mending replay without it.

## 0.5.108

`config/dungeon_npcs.txt` lists Alcaz Prison's 17 elite creatures from its Wowhead zone page with judged levels, plus
Zarla Ober, and `upcoming_dungeons.ZONES` names zone 16620, so the gear scores and ability orders include projected
Alcaz Prison pulls until a run of it is recorded. The rotation panel's boss list (`RotationProfile.lua`) takes the six
Alcaz bosses, so a pull on one of them uses the single boss order.

## 2026-12-15: Worn item procs checked against the logs

`pipeline/defense_calibration.py` counts a worn proc with an internal cooldown only against trigger events while the
item is ready (cooldowns from `struck_cooldowns` in constants.yaml or a `cooldown` in `config/proc_rates.yaml`),
counts procs that come sooner than that cooldown, and splits a "when struck" proc's procs and events by the kind of
hit that struck you (melee, ranged, spell, periodic). `inputs/auto/defense-validation.md` gets a "Worn item procs"
table with the logged rate beside the rate the scores use. `config/proc_rates.yaml` has a row for Mark of the
Chosen (tooltip 2%, aura 21970) so its procs are found once it is worn. The defense cache version is 7, so the next
refresh rescans the logs.

## 0.5.107

Item effects of every kind are read and scored: chance on hit, on spell cast, when struck and on block; use effects
(once per cooldown of pull time); equip effects; set bonuses; and weapon enchants (Fiery Weapon, Crusader). The
effects become damage, healing, mana, extra attacks or buff stats, priced in the rate model's channels for the
gear table and rolled as item procs in `pull_sim`, which counts them on landed white swings, Holy Strikes, Seal of
Fury hits, Judgements, Exorcism, Hammer of Wrath and landed or blocked enemy swings. Item damage and healing stay
out of the replay measures that compare against logged casts.

A use effect that summons or creates something is valued as its product (`model/item_products.py`): Signet of
Expertise counts Hammer of Expertise as a main hand for the share of time it lasts, and 0 when your main hand is
better; Cannonball Runner counts the Scarlet Cannon's damage.

Each proc takes its rate from, in order: the tooltip's own number, your combat logs once 400 trigger events and 10
procs back it, Wowhead's Forever proc chance or procs a minute, wowsims/forever's measured or observed rate
(`config/proc_rates.yaml`, 255 items), and a default (1.95 a minute on hit, the median of wowsims' 137 measured
weapon rates). Each source carries a rate error, and the rate error adds to the score's margin, so an item on a
default rate shows grey until its value exceeds the uncertainty. Seal of Fury hits roll weapon procs (0.85 seal hits
per landed white swing).

The in-game estimate for items outside the table reads the same effect kinds, uses the table's `proc_rates` and
`effect_defaults`, and counts an effect it cannot price as 0 with a note naming it. Each profile carries
`effect_rates` and `effect_weights` in place of `struck_per_min`; `on_hit_procs_per_min` is removed from
constants.yaml. `pipeline/effect_coverage.py` lists which effect lines of worn, bag, bank and candidate items are
counted, carry no fight value, are read elsewhere, or are not read.

## 2026-12-15: Survival measured in the healer's mana

The live checks (`live_encounters.select`, the seal, aura, Hammer of Justice, Hammer of Wrath and Exorcism checks)
rank rows by one survival cost in units of the group healer's mana pool: the mana it spends, 1.198 for each maximum
health missing at your lowest point, and 0.327 for each of your maximum health of damage the rest of the group takes
while a member out-threatens you. Rows within two standard errors or 2% of the least cost are tied and threat, then
damage, decide among them. An incumbent order or the order without an added ability stays while its cost is within
the replay error (8%). `pull_sim` counts recorded party damage as threat of the group's top member
(`top_threat_share` 0.635). `seal_comparison.py --rates` measures the two rates. Rows without the healer keep the
earlier rule. On the level 51 bands this keeps Seal of Fury, picks Retribution Aura over Devotion in all three
bands, and leaves Hammer of Justice out of the single and 2-4 attacker orders.

## 2026-12-15: First visits at level and the healer's Prayer of Mending

The planner plays a dungeon-history pull recorded at a lower character level with its enemies lifted to the current
level: their level raised and their hits grown 4.6% per level (`rotation_cumulative.lifted`, `HIT_PER_LEVEL`,
`level_shift`). The rate model's enemy hit grows the same way. Held out on 8 runs, damage taken was predicted within
-4 to +1% on average instead of 10 to 19% low.

The group healer casts Prayer of Mending (`Healer.mend`, `mend_first`, `mend_gap`; `incoming_healing.MENDING`,
`mending_samples`, `fit_mend_wait`, `healer_on`). Each charge heals 5.8% of your maximum health on the next hit you
take. Replays of pulls before the healer's first use (Maraudon, 15 December 00:18) leave it out. Held out within
Maraudon, the replayed lowest health came within 0 to 1.4 points of the log instead of 5 to 6 points low.

## 0.5.106

Items with "chance when struck" stat buffs, such as Mark of the Chosen ("2%
chance when struck in combat of increasing all stats by 21 for 1 min"), are
scored. The buff counts as its stats times the share of combat it is up. That
share comes from each encounter profile's landed enemy swings a minute (enemy
count over swing time, less misses, dodges and parries on your sheet) and the
proc's cooldown in constants.yaml `struck_cooldowns` (120 s for Mark of the
Chosen, from Wowhead's Forever tooltip). The PC table, the candidate lists and
the in-game estimate for items outside the table all use it; each profile in
the table carries `struck_per_min` for the tooltip.

The tooltip estimate no longer says "Not scored yet" for an item it can read
but whose stats and effects the scores don't count. It shows the value of the
swap with nothing counted for the item, which is minus the worn item's value,
and names what was left out. "Not scored yet" remains for items whose tooltip
or stats the client has not loaded.

## 0.5.105

Each gear score carries a margin: the expected error of its stat changes, from each stat's error in Stamina
equivalents when eight dungeon runs were predicted from the sessions before them. A score no larger than its margin
shows grey with the margin in the tooltip ("+1.2 ±2.0") and in "Best upgrade" lines, and Shift explains it. The
score itself always shows. `build_item_scores.py` writes `margin` on each score and `weight_errors` and
`weapon_error` on each profile, and the report marks scores within error.

The planner's fight shapes that carry their own enemies (the dungeon history's pulls) come from pulls within
`LEVEL_GAP` levels of the nearest (`rotation_cumulative.near_levels`). Drawn from every weighted pull, they had
predicted 40 to 44% less damage taken than held-out runs had. A pack band keeps the order the installed
RotationData.lua shows unless the comparison finds a better one on both trial batches
(`live_encounters.incumbent`). New `pipeline/holdout_runs.py` predicts recorded runs from the evidence before them
and reports the errors.

## 0.5.104

Item tooltips are shorter without Shift. Named pulls (three or more bosses and
their packs) share one "Boss pulls (N)" line with the range of their scores,
the pull sizes keep a row each, and one Survival line gives the value or range
over all rows. Scenario lines (Krol'dok stacks, underwater, slaying enchants),
the per-row Survival lines and the per-pull-size best upgrades move behind
Shift; without it the equipped view names the single largest upgrade. The
saved-set note shows its first sentence, and Shift shows at most four set
lines.

## 2026-12-15: Seal of Light, Seal of Justice and Blessing of Sacrifice

`model/pull_sim.py` plays Seal of Light (heal per landed swing or Holy Strike), Judgement of Light (heal per hit
on the judged enemy, replaces the other judgements) and Seal of Justice (2 s stun per landed hit at 5 a minute),
with constants in `model/pull_rules.py`. The priority judges under Light only when the target lacks Judgement of
Light, never under Justice, and holds Fury behind Light until the target is judged when Light is in the order
ahead of it; a seal with a health line (`below`) stays while health is under it. `live_encounters.seal_check` and
`pipeline/seal_comparison.py` compare them with Fury on each band's recorded pulls and measure Blessing of
Sacrifice's moved damage from the logs. The refresh does not run the comparison and the addon is unchanged.

## 2026-12-15: Hammer of Wrath decided over several seeds

The PC check that puts Hammer of Wrath last in an order now repeats the
comparison over eight seed blocks. It keeps the spell only when its net
threat gain is more than two paired standard errors above zero. The
level 50 boss orders no longer end in Hammer of Wrath. The single-enemy
order keeps it.

## 2026-12-15: Enemies that die from damage in Wisdom replays

- `pull_sim_report.finite_encounter` lets each recorded enemy with a killing blow die from damage (its logged
  damage taken as health, everyone else's damage at its recorded times), and `wisdom_plan.py --finite` uses it, so
  running out of mana lengthens a pull. Your recorded casts replay within 0.6 s a pull; the Wisdom plan results are
  in docs/parser-validation.md, "Banking mana with Seal of Wisdom".

## 2026-12-15: Combat log parser modules

Boss character records and aggregate pull statistics have separate
modules. The parser command and public imports are unchanged.

## 2026-12-15: Swing timing in older combat logs

Log-only replays use the recorded main hand and measured swing intervals
to estimate haste. The template weapon no longer determines haste for
older characters with a known weapon or measurable swing interval.

## 2026-12-15: Paired threat comparisons

The PC priority report estimates the uncertainty in relative threat by
comparing the same simulation seeds for the proposed and recorded casts.

## 2026-12-15: Weapon damage validation

`pull_sim_report.py --validate --weapon-check` compares the normal replay
with one that calculates weapon damage without the pull's observed hit sizes.

## 2026-12-15: Attack power after an equipment change

The exporter and replay use the attack power difference measured for the
equipped main hand when enough snapshots agree. Older exports and sparse
measurements retain the log-wide correction.

## 2026-12-15: Equipment changes during historical replays

Validation uses the main hand recorded for each pull to separate weapon
speed from haste and calculate the weapon contribution to Holy Strike.

## 2026-12-15: Seal of the Crusader in the event simulator

An active Crusader seal increases melee attack power and shortens the
next swing interval. Switching seals leaves a running swing timer intact.

## 0.5.103

`/fpl` and the PC rotation report list higher ranks to check at a trainer
when the character has a lower rank than the model expects at this level.

## 2026-12-15: Critical hits absorbed in full

The parser counts fully absorbed critical swings in defense estimates
and replay comparisons. The recorded swing check uses the critical flag
instead of rolling it again.

## 2026-12-15: Party healing in replay validation

The swing check compares lowest health and effective self-healing with
the reactive healer and with recorded party heals.

## 2026-12-15: Set gains in item tooltips

Generated tooltips show the largest modeled gains over the best sets
without one saved copy, when the scan identifies that copy and the
search checked all combinations.

## 2026-12-15: Smaller gear data

The PC generator leaves report-only fields and empty tooltip notes out
of ItemScoreData.lua. It writes consecutive numeric keys as Lua arrays
and preserves the explicit keys on sparse scores and equipment slots.

## 2026-12-15: Wisdom comparisons

The Wisdom report uses the same threat rate calculation for every plan,
records the recovery settings and rejects incompatible comparison files.

## 2026-12-15: Mana between pulls

Whole-run comparisons pair each plan with the matching trial of recorded
casts and use distinct random seeds for consecutive pulls. The performance,
Auto and Wisdom reports share the same mana and drinking calculation.

## 0.5.102

The panel shares target checks during each refresh. The pull sampler
uses the same target identity for health, threat and attacker counts
even when the panel is hidden.

## 2026-12-15: Blocks hidden by absorbs

Replay validation counts a Redoubt charge loss after a fully absorbed
swing when no other attack could account for it in the response window.

## 2026-12-15: Talent triggers on special attacks

Historical validation rolls Reckoning on eligible special blocks and
Redoubt on melee abilities, including avoided attacks. Regular and
special blocks share the Reckoning lockout.

## 2026-12-15: Pull report modules

The PC tool keeps the command line and pull construction in
`pull_sim_report.py`. Separate modules handle defensive replay, validation
and priority comparisons.

## 2026-12-15: Block responses in recorded fights

Replays keep Redoubt charges at pull start. Historical validation applies
shield responses to blocked special attacks. The second replay in
`--swing-check` distinguishes isolated absorbs without a spike response
and reports block counts, mana returns and shield damage.

## 2026-12-15: Priority search CPU time

The PC performance report shares a simulated fight across orders that
make the same choices and reuses the initial trials when scoring finalists.

## 2026-12-15: Inventory alternatives

The PC gear report compares complete sets with and without each bag or
bank copy in a winning set. It marks limited searches and ties.

## 2026-12-15: Combat exit in replay validation

When native events continue after combat ends, validation reports the final in-combat
mana reading and its prediction alongside the full trace.

## 0.5.101

The mana probe records a readable balance at combat exit and the first Drink or Refreshment
seen by the buff cache in the following minute. The PC audit compares these with native
readings separately from combat affordability.

## 2026-12-15: Event simulation setup

Event simulations read rank costs, cooldowns and spell timing without running the average
damage calculation. The rotation comparison still computes per-ability values.

## 2026-12-15: Mana in historical replays

The log-only replay estimates continuous mana income separately from Mana Well and prices
recorded spell ranks from their own listed costs. The gear report uses singular wording for
a single recorded pull.

## 0.5.100

The panel skips repeated action bar scans when no button needs a highlight. It still checks the
bar at startup, after slot changes and when a highlight is requested.

## 2026-12-15: Boss gear scores by swing school

Named boss profiles use recorded swing schools to price armor, block and resistance. The
rate model applies the same 75% armor mitigation cap as the event simulator.

## 2026-12-15: Elemental swings

Recorded and finite-health encounters retain the enemy's swing school. Elemental swings bypass
armor, block and Blessing of Protection. The enemy report lists the school for each creature kind.

## 2026-12-15: Stuns and dispels

The simulator keeps a delayed enemy hit when the delay in seconds equals the index of a
dispelled effect.

## 0.5.99

When combat mana is visible, the panel uses separate seal choices for ordinary single targets
and bosses. Both use the level-weighted enemies from the rotation report. The PC stores each
choice as one character. Older tables still work.

## 0.5.98

The panel checks the layout of the seal table once. For complete ordered tables it reads the four
surrounding choices directly. It still searches older or incomplete tables by mana and time.

## 2026-12-15: timed rotation search

The search stops checking a cast after the first failed rule and copies candidate states without
looking up the dataclass fields on every cast. Recorded replays still report every failed rule.

## 0.5.97

The mana recorder checks spell costs and encodes pairs of readable usability flags with fewer Lua
calls. It keeps the existing sample timing, prices and separate markers for missing and hidden values.

## 2026-12-15: Retribution Aura against enemy abilities

Historical validation now checks Retribution Aura against isolated damaging melee abilities as well as
ordinary swings. A fully absorbed hit triggers no retaliation.

## 0.5.96

Boss matching, lifetime, threat, seal and judgement checks share the target GUID during each panel
refresh. The panel discards the reading before the next update, including after an error.

## 2026-12-15: affordability evidence by spell price

The mana probe report separates each observed price, counts distinct pulls and compares direct
Consecration checks with requiring evidence that the cast leaves enough mana for Holy Shield.

## 2026-12-15: Power Word: Shield in historical validation

The simulator replays the priest's shield from its recorded application or remaining capacity at pull start.
Each trial spends that capacity against incoming melee and spell damage. The report compares the simulated
absorption with the logged amount.

## 0.5.95

The addon and PC export recognize both spellings of passive mana regeneration on gear, including
“Restores 6 Mana per 5 sec.” on Earth Warder's Vest. The tooltip and item stat count once together.

## 0.5.94

Changing rotation objectives or opening mana plans now keeps Hammer of Wrath last only in profiles
that selected it. Learning it for one profile no longer adds it to other encounters.

## 2026-12-15: missing swing damage in mixed pulls

When a replay enemy has fewer than three landed damage samples, the replay estimates missing raw swings
from the same creature ID and level in the pull before using the whole pack.

## 2026-12-15: encounter upgrades in the gear plan

The PC gear plan lists items that beat the worn item in individual encounters even when their average
scores fall below the listing cutoff. The table includes missing comparisons and unscored effects.

## 2026-12-15: shields from other players

The validation report separates pulls with another player's shield and shows how much melee and other
damage each shield absorbed. The simulator leaves these observed amounts out of gear and rotation comparisons.

## 2026-12-15: recorded Wisdom returns in the mana diagnostic

The fixed mana check now replays net Wisdom returns alongside Shield Specialization refunds. The ordinary
replay models each Wisdom effect only when it knows that effect's return amount.

## 2026-12-15: Mana Well in historical pulls

Replays and rotation reports read the Mana Well tooltip from the pull's regeneration snapshot when it
has an aura list. A later export after Camp Benefits expires no longer loses the earlier mana income.

## 0.5.93

Before combat, the panel reads the player's buffs once for both the opening seal and buff reminders after
an aura change. It still checks seals separately when the client hides another buff's source.

## 2026-12-15: aura comparisons with Devotion Aura active

The rotation report and addon tables keep comparing Retribution and Devotion when you save with Devotion active.
The simulator subtracts the active rank's armor before testing the learned ranks.

## 2026-12-15: the refresh builds from a copy of the save

- `fpl_refresh.refresh` copies the SavedVariables to `inputs/auto/save-copy/` at the start and every step reads the copy;
  the tables install beside the save in the game folder. A save written during the build no longer stops it (while
  playing, saves came faster than the 10-minute build, and the tables stayed on snapshot 190). The watcher builds
  again from the newer save afterwards.

## 2026-12-15: code updates while the watcher builds

- When the watcher holds the checkout lock and a fast-forward is waiting, `fpl_service.update` stops the watcher's
  build and takes the lock within `LOCK_WAIT_S` (60 s). That build ran on the code being replaced, and the new watcher
  builds the tables again. Before, a save that came before each build finished kept the lock held and the update
  waited indefinitely (15 December 2026, Maraudon: no fetch from 01:20 to 01:49).
- `Watcher.stop` ends the watcher's whole process tree on Windows, the build's scripts included.

## 0.5.92

- Exorcism inside dungeons: `UnitCreatureType` is secret in combat in an instance (Maraudon, 15 December 2026), so the
  Exorcism check falls back on the target's creature ID against the Undead and Demon creatures of the dungeons of
  levels 43 to 62 (`config/creature_types.txt`, 210 creatures from Wowhead's WoW Forever zone pages; Maraudon's satyrs,
  Corruptors, Poison Sprites and Lord Vyletongue are Demons).
- `upcoming_dungeons.mix` treats the catalog's ordinary share as a floor: a dungeon whose listing has fewer ordinary
  creatures than the template pulls keeps the templates' mix. Held out, Maraudon's 5+ pulls go from 0.14 to 0.33
  ordinary (recorded 0.52). Measurements in docs/parser-validation.md, "Maraudon against its projection".

## 0.5.91

- `live_encounters.aura_check` plays every qualifying pull of a trash band with Retribution Aura and with Devotion Aura (the learned rank's armor from its tooltip) and the group healer, and keeps the higher lowest health, then damage taken within the 2% survival tolerance, then net threat; Retribution keeps ties. The pick goes into RotationData as each profile's `aura` and into the band report.
- `R.bestAura` uses that pick under Auto, Sustain and Survival when the spell is learned and no other paladin runs it. Speed and Threat keep their per-mode values.

## 2026-12-15: enemy lifetimes for the Crusader opener

- `rotation_cumulative.lifetimes` gives each enemy's expected life when fought alone: the weighted median of its
  kills alone, else its pack lifetime times `ALONE_RATIO` (0.546), and counts `alone` kills. A missing death record
  takes the time of the single killing blow (`death_time`), up to `END_SLACK` (1 s) after the pull's end.
  The addon's Crusader opener on single elites reads these lifetimes.

## 0.5.90

- Cooldowns survive a /reload. Cast times, seal and Holy Shield ends, judgement marks, cooldown ends read from the
  client, the emergency cues' last casts and Forbearance are saved at logout and read back at login (dropped when
  the computer restarted in between, since GetTime() starts over). At login the addon reads every running cooldown
  while the times are plain, for use in combat when they are hidden. In combat, the plain isActive flag marks a
  spell ready when it is not cooling down, and one cooling down outside the global cooldown with no known end is
  checked again each second. Before, a spell cast before a /reload showed as ready in combat.

## 2026-12-15: replays drop crit buffs that ended

- `pull_sim_report.recorded_crit` takes a world or consumable buff's crit off the replayed sheet when every pull's
  opening record lacks it (Rallying Cry ended mid-run in the 15 December Maraudon export).
- `constants.yaml` lists Stoneskin (rank 5), Resting and Welcoming Campfire, which stopped the Maraudon exports.

## 0.5.88

- Gear scores count "Chance on hit" lines that restore mana or raise a stat for a set time, at an assumed 1.35 procs a
  minute (`on_hit_procs_per_min` in constants.yaml, a judgement until a log measures one): mana as MP5, a buff as the
  stat times its uptime. `fpl_items.on_hit_stats` adds them to the item's stats and lists the lines under `procs`;
  caveats read "Assumed proc rate". The tooltip's stats-only estimate does the same with the rate the score table
  carries (`on_hit_per_min`). "Chance on hit to restore N mana" without a colon was dropped before and is now read.

## 0.5.87

- Item tooltips show a "Survival" line under each pull size: the same comparison with no threat term, in Stamina
  equivalents. `build_item_scores` writes each item's, worn item's and replacement's `survival` and each profile's
  `survival_weights`; the stats-only estimate uses them. The blended score above it is unchanged.
- Cloth, leather and mail (mail from level 40) get a line under the score header naming the classes the armor is
  meant for, whatever the score. Cloaks are exempt. `/fpl armor on|off` and the settings page turn it off.

## 2026-12-15: Wisdom banking plans over whole runs

- `pipeline/wisdom_plan.py` replays addon-recorded runs in order with the Auto advice and with Seal of Wisdom plans
  around it (judge under a mana share, optionally hold the seal to a higher share on one or two enemies), carrying
  mana between pulls; `--reserve 0` lets pulls open at whatever mana is left. With no waiting for mana every plan
  costs threat or damage taken, so the addon keeps Wisdom for when Holy Shield lacks mana (docs/parser-validation.md,
  "Banking mana with Seal of Wisdom").
- `Priority` keeps its seal while `Pull.seal_lock` is set, and replays count Seal of Wisdom as a modeled cast.

## 0.5.86

- Cleanse cue (`Dispel.lua`): while a poison, disease or magic effect your Cleanse removes (Purify: poison and
  disease) is on you or a party member, its icon shows left of the rotation panel beside your dispel's icon, and your
  Cleanse buttons get a blue layer for one on you. In combat an AuraContainer with the "HARMFUL|RAID" filter finds and
  draws the effect; without that frame type the cue works out of combat only. The path the client allowed is saved in
  `FPLRotationDB.workarounds.dispel`. `/fpl rotation dispel` and the options page turn it off.
- `pull_sim` models dispels: `Encounter.dispellable` holds effects on you with their ticks, and a `Spell` with
  `dispel` ends the oldest running one.
- `pipeline/debuff_scan.py` measures debuffs on you and the group from the combat logs, with dispel types from the
  dispels seen; `pipeline/cleanse_comparison.py` compares Cleanse in front of the order with the order alone
  (docs/parser-validation.md, "Cleanse and Purify").

## 2026-12-15: Wisdom mana in the simulator

- `pull_sim` models Seal of Wisdom's and Judgement of Wisdom's mana returns with rates measured from the logs
  (docs/parser-validation.md, "Wisdom mana returns"), the 40 s debuff that your hits refresh, and Judgement of the
  Crusader and of Wisdom replacing each other. `Priority` judges under Seal of Wisdom while the target lacks the
  debuff. `pull_sim_report` gives the setup Seal of Wisdom from the spellbook, models your Wisdom returns in replays
  instead of replaying them (another paladin's Judgement of Wisdom stays recorded), carries a Judgement of Wisdom on
  an enemy into the pull, and sends your white swings to the enemies your recorded swings went to.

## 0.5.85

- A targeted elite whose creature ID is a dungeon boss of level 40 to 63 (config/dungeon_npcs.txt) selects the boss
  profile before the pull, so the Seal of the Crusader opener shows. Before, only a "worldboss" classification or
  a boss1 unit (which exists only once the encounter starts) did, and Maraudon's Razorlash showed the trash order.

## 2026-12-15: code updates while the game runs

- `pipeline/fpl_service.py` fetches, tests and deploys every 5 minutes whether or not the game runs, since the client
  reads the addon's files and `.toc` again at each `/reload`. The `Wow*.exe` process check is gone.

## 0.5.84

- Emergency cues (`Emergency.lua`): a red layer on the action bar buttons of Templar's Bulwark under 50% health, Lay
  on Hands under 20%, Divine Shield under 30% while Lay on Hands is cooling down, and Holy Light under 50% out of a
  group while Bulwark and Lay on Hands are cooling down. The client compares your hidden health with each share on a
  color curve; the addon tracks cooldowns and Forbearance from its own casts. `/fpl rotation emergency` and the
  options page turn it off. Shares from 1,231 replayed pulls (docs/parser-validation.md, "Defensive cooldowns and
  self-heals").
- `pull_sim` models Divine Protection, Divine Shield, Blessing of Protection, Lay on Hands, Holy Light and Flash of
  Light on yourself, with Forbearance, heal crits and heal threat. `pull_rules.Emergency` adds a cast under a health
  share in front of an order. `pull_sim_report` reads these spells from the spellbook and keeps recorded casts of them
  as recorded.
- `pipeline/defensive_thresholds.py` measures each spell's value at several health shares, with the group's healer
  and without it.

## 0.5.83

- Item tooltips compare with the item worn now when the score table was built with another one in that slot: the
  row's delta minus the worn item's own delta from the same table (both are against the old item), or plus the old
  item's own value when the slot is now empty. When the table has no score for the worn item, an amber line names
  the old item the row still compares with. Hovering a newly worn item in the character pane scores it as a
  candidate instead of showing the old item's values.
- The out-of-date note says what changed (level, which slot's item, talents, character), and its Shift line says
  to /reload again once the PC's rebuild finishes. `/fpl gear` prints the same reason.
- Scenario rows drop "Total": "Underwater (swim speed -33%)", "vs beasts (Beastslaying +6)". A row whose adjustment
  is under 0.05 is left out, and Shift adds one line explaining the underwater rows.

## 0.5.82

- Hammer of Justice joins an order where the PC placed it (`live_encounters.justice_check`; RotationData lists it in
  the profile's priority). It needs a target and shows "stun your target". At level 49 it goes first on 1 attacker
  and stays out on packs (docs/parser-validation.md, "Hammer of Justice and Turn Undead").
- `pull_sim` applies a stun to recorded enemies: their later recorded swings, spell hits and heals move by the time
  the stun held them. Hammer of Justice misses 5 of 216 times and lasts half its time 10 of 49 times.
- `pull_sim` models Turn Undead on another Undead enemy, ended by the next hit on it from the group;
  `live_encounters.turn_check` keeps it out at level 49.
- `pull_rules.Priority` takes `below`, a health share under which an ability may go out.

## 2026-12-15: Hammer of Wrath and Exorcism on bosses

- `live_encounters.boss_checks` runs the Hammer of Wrath and Exorcism checks on the single boss order, on every
  complete boss pull. At level 49 boss profiles get Exorcism early against Undead and Demon bosses and leave Hammer
  of Wrath out (docs/parser-validation.md). `check_lines` reports both checks for packs and bosses.

## 0.5.81

- Exorcism joins a pack profile's order against an Undead or Demon target when the PC chose a place for it
  (RotationData `exorcism` = "early", before the first of Holy Strike, Consecration and Hammer of Wrath, or
  "last"). The target's type comes from `UnitCreatureType`; an unreadable type leaves Exorcism out.
- `live_encounters.exorcism_check` measures the band's order without Exorcism, with it early and with it last on
  every qualifying pull with all enemies Undead, and keeps a place only past the replay error. At level 49 it
  puts Exorcism early on 1 attacker and leaves it out on 2-4 and 5+ (docs/parser-validation.md).
- `pull_sim_report.policy_for` keeps Holy Shield's mana before Exorcism as before Consecration when the order reserves it.

## 2026-12-15: cast pushback

- `model/pull_rules.py` `PUSHBACK`: each damaging hit during a cast sets it back 1.0, 0.8, 0.6, 0.4, then 0.2 s,
  never by more than the time already cast (32 casts in the logs, error 0.089 s). `pull_sim` applies it to casts
  it chooses; replayed casts keep their recorded timing. Fleeing by enemy kind is measured in
  docs/parser-validation.md and not added to the simulator. No addon or table change.

Entries for 14 December 2026 and earlier, down to the first version, are in the
[changelog archive](docs/changelog/2026-12-08-to-14.md).
