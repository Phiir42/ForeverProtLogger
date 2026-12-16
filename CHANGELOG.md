# Changelog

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

## 2026-12-14: tooltip block bonuses in the pull simulator

Scripts only; the addon is unchanged.

- `pull_sim_report.setup_for` with game formulas keeps a Holy Shield or Redoubt block bonus that the export read from the talent tooltip. It replaced every bonus with the model's 0.30, which is wrong below 5/5 Redoubt (the tooltip gives 6 points per rank). A bonus fitted to the pulls is still replaced.

## 2026-12-14: consumable stacking and durations

- `config/consumables.yaml`: stat elixirs that lasted 30 minutes last 1 hour, and Winterfall Firewater 30 minutes,
  after the 2026-12-11 hotfix. Elixir groups follow Wowhead's Forever stacking guide: one per stat (strength,
  agility, attack power, spell power, holy power, intellect, health, armor, mp5).
- `class_buffs` in that file names stats a class buff in the group already gives. `consumables.py` leaves those
  stats out of elixirs and scrolls: with Power Word: Fortitude up, Scroll of Stamina has no value and Elixir of
  Brute Force counts its Strength only.

## 2026-12-14: the advice against your casts

- `pipeline/advice_vs_play.py` replays recorded pulls with your casts and with the Auto objective's order (same
  dice, pressed your own median wait after each global cooldown) and reports what the advice would have changed
  by pack size, solo or grouped, your level and enemy level; `--chain` plays a run in order with mana carried.
  Results in docs/parser-validation.md. No addon or table change.

## 2026-12-14: hands-off background refresh

- `pipeline/fpl_service.py` runs from the logon task in place of `fpl_refresh.py --watch`. It keeps the watcher
  running, and while the game is closed it fast-forwards the checkout to its upstream branch, runs the fast tests
  (moving back on a failure), runs `deploy.ps1` when the installed addon differs and restarts the watcher on the new
  code. Logs: `inputs/auto/service.log`, `watcher.log`, `last-update.md`.
- The watcher's saved state includes the git trees of `pipeline/`, `model/` and `config/`, so new code rebuilds
  the tables from the current save.
- The refresh lock moved to `pipeline/checkout_lock.py`, which the service also holds while it updates.
- `install-refresh-task.ps1` registers the service at below normal priority, restarts it after a crash, stops the
  running instance first and takes `-NoUpdate`.

## 0.5.80

- Auto switches to Survival below 50% of maximum health (was 35%) and no longer switches to Speed when solo
  against an enemy 8 or more levels below. The hidden-mana Seal of Wisdom waits for a known time to live of 40 s
  (was 8 s). The Save mana share (80%) and Build threat share (95%) are named constants.
- `pipeline/switch_thresholds.py` replays recorded pulls with these switches at several thresholds. Other players'
  recorded damage on each enemy is their threat (`pull_sim_report.rival_curve`, `Mob.rival`); `Result.at_risk`
  and `Pull.rival_threat` count it. `sim_errors.pull_rows` and `log_sheet_replays.log_rows` take a `row_for`.

## 2026-12-14: lowest health in the replay rows

- `sim_errors.replay_row` takes the log's lowest health and stores the trials' mean, 10th and 90th percentile and
  the log's rank among them (`lowest_health`); `sim_errors.py` and `log_sheet_replays.py` pass it, and the report
  has a "Lowest health" table by healer and character level.

## 2026-12-14: level rules checked against levels 19 to 48

- docs/parser-validation.md records the avoidance shift per enemy level, the armor constant by attacker level and
  crushing blows against 1,238 pulls with a COMBATANT_INFO. No rule changed.

## 2026-12-14: no enemy crits below character level 40

- `forever_prot_weights_model.enemy_crit` gives the enemy's crit chance: 0.07% while the character is below level
  40 (`ENEMY_CRIT_LEVEL`, `LOW_LEVEL_ENEMY_CRIT`), Classic's formula from 40. `pull_sim` and the rate model use it.
- `log_sheet_replays` fits defense to enemy crits from character level 40, from enemies of every level.

## 2026-12-14: replays of pulls before the addon recorded

- `pipeline/log_sheet_replays.py` replays dungeon pulls from logs with no addon record, with the character sheet
  from COMBATANT_INFO and the rest measured from the session's other pulls. Pulls before 4 December get the
  pre-tuning values.
- `pull_rules.Setup.grave_damage` holds Touch of the Grave's damage share (5% of maximum health before 8 December).
- `sim_errors.replay_row` replays one pull; `pull_rows` uses it. A cell shows z only when the simulated total varies.

## 2026-12-14: each pull's share of swings from behind

- A swing with no recorded side, and a swing past the recorded ones, comes from behind at the pull's own share
  of placed swings shrunk toward its band's share (`pull_rules.pull_behind`, `BEHIND_PRIOR_SWINGS` 250).
  History pulls take the band's share from every recorded pull (`rotation_cumulative.behind_pools`) instead of
  8% on one attacker and the export's FIGHT BEHIND on packs; replays fall back to `BEHIND_BY_ENEMIES`.
- `rotation_cumulative.zone_bases` reads a history row's `enemies`, so Touch of the Grave's dungeon base is the
  lowest enemy level and not the lowest pull median.

## 2026-12-14: no Seal of Fury hit on a killing swing

- A replayed enemy killed by your white swing (`Mob.killed_by_swing`, from the log's overkill field) gets no seal
  hit from your last swing on it before its recorded death. Trace damage rows carry `killing`.

## 2026-12-14: replays with the sheet of their day

- `fpl_export.py --restored` accepts a snapshot the addon slimmed. `fpl_sv.fill_for_replay` fills its item, aura,
  talent and spell texts from the addon's text archive and its spell costs from whole snapshots. Such exports are
  for replays only.
- `pipeline/replay_exports.py` exports every recorded run of one or more save files with the newest snapshot at or
  before the run, for `sim_errors.py` and `pull_sim_report.py --validate`.
- The tooltip coefficient fit leaves out a spell tooltip read at another spell power, and `rank_bases` takes such a
  tooltip's base damage at the spell power it was read at.
## 2026-12-14: crit against lower-level enemies

- `pull_sim` adds the enemy-level crit term (0.04% per skill point, `pull_rules.LEVEL_CRIT_PER_POINT`) to Holy
  Strike and Seal of Fury hits as well as white swings. The hit-table key is `level_crit`.
- `rotation_calibration.py` values Hammer of Wrath crits at twice the damage.
- `pipeline/level_crit.py` compares crit rates by level gap with the character sheet.

## 2026-12-14: ordinary adds in projected dungeons

- `config/dungeon_npcs.txt` lists 57 ordinary creatures with 1,000 health or more from the Wowhead zone pages.
- `upcoming_dungeons.project` keeps each template enemy's class: ordinary adds become the dungeon's ordinary
  creatures, or keep their own hit and health where the dungeon lists none. Enemies switch class so the
  dungeon's ordinary share is its listed share times `KIND_TO_PULL`, with large packs keeping more adds. A
  switched enemy's hit and health change by `ORDINARY_HIT` and `ORDINARY_HP`.
- A recorded kind's health is moved to the creature's catalog level by the health curve's slope.

## 2026-12-14: projected pulls for unrecorded dungeons

- `pipeline/upcoming_dungeons.py` builds pulls for the dungeons of levels 46 to 60 with no recorded pulls from the
  recorded at-level pulls and the creatures in `config/dungeon_npcs.txt` (Wowhead Forever). The gear scores, the
  gear plan and the ability orders read them through `rotation_cumulative.planning_sessions`; validation tools
  read recorded pulls only.
- A projected dungeon counts when its run level is within 4 levels of the character. The dungeons in range share
  half the weight of the template pulls (`PROJECTED_SHARE`).
- The enemy a band assumes comes from the pulls nearest the level by level alone (`level_weight`), so the
  projections decide it once the recorded dungeons are 5 or more levels behind.

## 0.5.79

- Out of combat with an enemy targeted, show a missing or ending Righteous
  Fury on the Next line ahead of the seal opener. The opener used to hide
  the self-buff list there, leaving only the action bar glow.
- In a pull that began without Righteous Fury, show it on the Next line,
  with the rotation's next ability after it, until it is cast. It was a
  note below the list.

## 2026-12-14: Touch of the Grave's heal counts toward survival

- The simulator's Touch of the Grave heal follows the logged dungeon rule: 5% of maximum health x
  (lowest enemy level of the dungeon / enemy level) ** 1.72, whole outdoors. History pulls carry their
  dungeon's lowest level (`rotation_cumulative.zone_bases`).
- The rate model counts the heal's average effective health per second in net damage taken (`GRAVE`,
  `GRAVE_HEAL_EFF`).

## 2026-12-14: critical strike under Rallying Cry

- Replay the snapshot's melee and Holy crit in recorded pull validation
  when the snapshot and the pull's opening buffs both show Rallying Cry.

## 2026-12-14: mana on death and replay diagnostics

- Drain mana before the observed Lay on Hands return. Exclude readings
  at zero health from ending mana comparisons.
- Separate higher-level enemies and report differences hidden by zero
  simulated variance in `sim_errors.py`.

## 2026-12-14: inventory review

- List the best displayed comparisons, saved locations, complete set uses
  and special effects in the PC gear report before selling items.

## 0.5.78

- Recheck equipped items and the active talent configuration after combat
  without rereading every talent node when the applied talents are unchanged.

## 2026-12-14: simulator organization

- Separate combat rules, encounter inputs and results from the event loop.
  Existing scripts still import the simulator through `pull_sim`.

## 2026-12-14: absorbed swings and periodic damage

- Keep recorded poison ticks, regeneration and active buffs through the end
  of historical pulls. Require full absorbs to connect in the diagnostic
  swing replay.

## 2026-12-14: historical Iron Creed ranks

- Replay Iron Creed mitigation and Holy Strike threat at the rank saved
  before combat. Identify pulls that fall back to the export's rank.

## 2026-12-14: Exorcism comparisons

- Compare two Exorcism priorities with skipping the spell against an eligible
  target. Exorcism and Hammer of Justice use the same sampled fights on the PC.

## 0.5.77

- Record readable creature types on target changes and combat entry. The export
  keeps unambiguous matches to individual attackers for future ability and gear checks.

## 2026-12-14: Hammer of Justice comparisons

- Replay confirmed stun windows on their original targets. The PC report
  `stun_comparison.py` compares an immediate stun with waiting for Holy Shield
  and with skipping the cast. It leaves live priorities unchanged.

## 2026-12-14: shared rotation and gear measurements

- One refresh uses the same enemy profiles and cumulative rotation search for the
  gear and rotation tables. The refresh skips kept exports without a usable snapshot
  before starting a separate scoring process.

## 0.5.76

- Tooltips identify items used by recommended gear sets. Hold Shift to see the
  encounter, number of swaps for a combination and the change in survival and threat.
  Mana comparisons retain the sign of gains and losses smaller than one point.

## 0.5.75

- The rotation panel skips cooldown queries for spells excluded by the target or
  paired cast. Attacker sampling checks its interval before entering the protected
  call. The panel reuses target health samples and mana projection functions.

## 2026-12-14: check every optional ability in extended orders

- The rotation search checks both Holy Strike and Consecration when it restores an
  ability in a tie. An order that fails the cumulative check cannot replace the addon
  table. The [five-or-more attacker comparison](docs/validation/2026-12-14.md#large-pack-priority-14-december-2026)
  gives the resulting priority and the effect of each removal.

## 2026-12-14: consistent gear comparisons

- The upgrade plan and candidate reports use the tooltip builder's cumulative dungeon
  enemies, block samples and event simulation corrections. One refresh shares those
  measurements between reports. The plan separates swaps that change sign between zero
  and 20 Stamina stacks.

## 2026-12-14: gear values with and without Stamina stacks

- Gear comparisons that gain or lose the five-piece bonus show the total at zero
  and 20 stacks alongside the usual score. The gear report shows full totals for
  conditional swaps. These comparisons leave the default ranking unchanged.

## 2026-12-14: Ogre Dominance in pull validation

- Defensive calibration counts direct physical hits that grant or refresh the five-piece
  bonus, including full blocks and absorbs. Pull validation compares gains and average
  Stamina with the log and tracks stacks carried between pulls.

## 2026-12-14: Krol'dok Resolve in pull validation

- Defensive calibration separates blocks during the one-second cooldown. Validation
  simulates the four-piece heal in zones with measured amounts and reports the number
  of heals, gross healing and effective healing. Live gear scores are unchanged.

## 2026-12-14: armor on delayed swing records

- The replay accepts a unique defender armor reading up to 25 ms after its matching swing,
  including the last swing in a pull.

## 2026-12-14: replay with recorded enemy swings

- Recorded enemy attacks at the exact end time count before the simulator ends the pull.

- `pull_sim_report.py --validate --swing-check` compares the normal simulation with a second
  replay that holds known enemy attack outcomes fixed and still computes damage and healing.

## 2026-12-14: health before an opening hit

- The parser restores the damage of an opening enemy spell to starting health when its player
  reading already includes the hit. The raw reading and observed minimum stay unchanged.

## 2026-12-14: health during replay validation

- Validation uses recent opening health and replays observed 15 or 30 HP increases. It compares
  minimum health as a fraction of the maximum at the time and counts excluded pulls.

## 2026-12-14: recorded self-healing

- Recorded pulls replay the player's self-directed healing spells and consumables. The simulator
  recalculates overhealing from current health and reports effective healing against the log.

## 2026-12-14: blocks hidden by absorption

- Both replay reports match shield responses to earlier attacks by the same enemy. A visible block
  takes priority and one response can confirm at most one absorbed swing.

## 2026-12-14: direct ending mana readings

- Pull validation and simulator error reports compare ending mana only with a recent reading after payment.
  The validation report lists why it excluded readings.

## 2026-12-14: Righteous Fury during recorded pulls

- The pull simulator applies recorded Righteous Fury gains and removals to threat and melee mitigation.
  The comparison applies the same changes when estimating threat from recorded hits.

## 0.5.74 (2026-12-14)

- Item tooltips and the gear report show the total value underwater or against a creature type.
  Each total includes the base score for the same slot.

## 0.5.73 (2026-12-13)

- The rotation panel shares one threat reading per nameplate between attacker counts and party warnings,
  reads party size once per count and reuses lists for button highlights, cooldowns and follow-up casts.

## 2026-12-13: enemy miss rates in validation

- Pull validation and the simulator error report identify dual wielders from sessions outside the export.
  Pull validation reports the sample size and whether it fell back to one weapon.

## 2026-12-13: time below the cheapest spell cost

- The simulator counts time until regeneration covers the cheapest paid global cooldown spell, including
  recovery between events.
- The pull advice report writes per-pull mana floors to JSON and handles recorded casts with zero threat.

## 0.5.72 (2026-12-13)

- Trimmed snapshots keep spell IDs. The exporter uses them to exclude archived ranks absent from that snapshot.
- The mana report separates inferred ranks from observed ranks and distinguishes missing casts from failed matches.

## 0.5.71 (2026-12-14)

- Item tooltips and `/fpl gear` show scores built for an earlier level, gear or talents, with a note that they
  update at the next save. Only another character's table stays hidden.
- Blessing, aura and prep advice use the gear score weights from another level or zone.
- The export keeps another paladin's Blessing of Kings as the player's own, since the multiplier is the
  same, instead of stopping the refresh.
- When the newest snapshot's stats can't be cleared of buffs (an unknown buff, auras not read), the export
  uses the newest earlier snapshot that can be and notes it.
- A run without a reference sheet of its pulls' level replays them with the current sheet instead of
  skipping both tables.

## 2026-12-14: replays use the Spirit rate of the day

- `pull_sim_report.py --validate` and `sim_errors.py` replay each recorded pull with the Spirit rate of the
  snapshot taken before it (`regen_sheet`), falling back to the nearest snapshot, and say how many pulls fell
  back. Advice, gear scoring, `pull_alternatives.py` and `enemy_health.py` keep the export's sheet.

## 2026-12-14: Spirit regeneration timing

- `model/pull_sim.py`: Spirit regeneration stays continuous after the five-second rule and credits `SPIRIT_LEAD`
  (0.40 s of Spirit) when the rule ends, measured from mana readings in 25 logs. The replay's error in mana before
  each paid cast fell from 19.6 to 14.3 mana on 123 recorded pulls.

## 2026-12-14: gear and pack orders scored on lowest health

- `gear_comparison.event_corrections`, which the item scores add on the 2-4 and 5+ attacker profiles,
  measures survival with the group healer as the health missing at each pull's lowest point instead of
  the melee damage taken. `gear_comparison.py --healer` shows the same measure in its report.
- `live_encounters` plays every pack pull with the group healer and keeps only orders whose mean lowest
  health is within two standard errors of the best before its damage taken, threat and damage rules.
  Hammer of Wrath stays out of an order that lowers it by more than that.
- `pull_sim.Healer.reference_hp` keeps a heal's amount fixed when a stat changes your maximum health.

## 2026-12-14: lowest health first in the simulator's order picks

- `pull_sim_report.py` tracks your health on every recorded pull and adds the fitted healer
  (`incoming_healing.GROUP_HEALER`) where a party member healed you. The pick keeps only orders whose
  mean lowest health is within two standard errors of the best order's and of the recorded casts', then
  applies the damage taken, threat and damage rules as before. The advice tables show lowest health.
- `rotation_observations.py` records party members' heals on you (`party_heals`).

## 2026-12-14: the group's healer

- `pipeline/incoming_healing.py` measures the healing received in recorded pulls by source and spell,
  with the healer's mana, and fits a healer from it (`GROUP_HEALER`). `--validate` replays the pulls
  after 1 December with a healer fitted on the earlier ones.
- `pull_sim.Encounter.healer` adds that healer to a run: direct heals at a drawn threshold of expected
  missing health, Renew, the healer's mana, and the lowest health (`Result.health_min`). Runs without
  a healer are unchanged. `Start.health` sets the health a pull opens with.

## 2026-12-14: enemy kinds by NPC ID

- `pipeline/enemy_profiles.py` reads every creature's swings and spells at the character from all
  combat logs (cached in `inputs/auto/enemy-scan.json`) and writes each kind's hit size, swing speed,
  swing rate, spell damage by school, lifetime and health, shrunk toward pooled values, to
  `inputs/auto/enemy-kinds.json` and `enemy-kinds.md`. The watcher runs it after the dungeon history.
- Swings the event simulation generates past a recorded enemy's last swing use the kind's speed and
  rate instead of the pooled enemy.

## 2026-12-14: danger is the default survival measure

- `SURVIVAL_MEASURE` defaults to `"danger"`: survival counts less only on pulls against enemies that
  would do little damage even without the player's mitigation. Chris chose this.

## 2026-12-14: survival scaled by enemy danger

- `SURVIVAL_MEASURE = "danger"` scales survival by the damage the enemies would do before the
  player's mitigation, so mitigation keeps full credit on dangerous pulls. The model reports
  `raw_dtps`. The default stays `"log"`.

## 2026-12-13: pack gear scores from the event simulation

- `build_item_scores.py` corrects the survival and threat value of each stat on the 2-4 and 5+
  attacker profiles by the difference the event simulation measures on the recorded shapes (40 paired
  runs per shape, steps of 4 points for percent stats). `--rate-only` turns this off.
- `SURVIVAL_MEASURE` in the rate model chooses between log time to die (`"log"`, the default) and
  health lost per pull (`"health"`), which counts survival less on pulls that cost little health.

## 2026-12-13: causes of the rate and event stat differences

- `gear_comparison.py --control no-absorb` and `--control fixed-length` remove Light's Fury or
  finite enemy health from the event simulation, which separates the causes of each stat's
  difference from the rate model.
- An enemy swing's roll is laid out so that a sheet with more dodge or block differs from the base
  sheet, on the same seed, only in swings that were ordinary hits. No chance changes. The spread of
  one attacker dodge value across seed sets fell from 0.44 to 0.14.

## 2026-12-13: simulator error by mechanic, dual wielding enemies

- `pipeline/sim_errors.py` replays the recorded pulls of each export and reports where the simulator
  and the log disagree, by measure, run, pack size, enemy level and enemy kind.
- An enemy with a weapon in each hand misses 19 points more often in the simulator. The dungeon
  history counts each enemy's misses and `pipeline/enemy_profiles.py` names the dual wielders from
  them. The history rescans every log once.
- A replayed pull leaves out enemy swings that met an immunity and drains mana at Lay on Hands.
- A simulated pull records each enemy's swing outcomes.

## 2026-12-13: Touch of the Grave and Hammer of Wrath in the simulator

- The pull simulator rolls Touch of the Grave (20% for each attack, 15 s apart, 4% of maximum health) and
  casts Hammer of Wrath with its cast time: nothing is dodged, parried or blocked during the cast and the
  swing timer starts again at its end.
- The health audit's recorded-cast comparison reports both effects left out, generated and supplied
  from the log.
- The rotation table leaves Hammer of Wrath out of a pack order when a paired check on every qualifying
  pull finds more damage taken or no more threat net of mana.

## 2026-12-13: live pack simulations and replay corrections

- Gear tables sample block outcomes during fights with finite enemy HP. Rotation tables compare
  nearby priorities and Holy Shield reserves in the same fights.
- Combat replay uses recorded attack direction, swing size, armor and target switches. Both
  models cap physical damage reduction from armor at 75%.
- The health audit checks displayed damage against consecutive HP readings and measures the
  effect of replaying recorded Touch of the Grave and Hammer of Wrath hits.

## 2026-12-13: enemy health and death timing

- Dungeon history records maximum HP, attacks, healing and killing blows for each enemy.
- The offline gear and rotation comparisons share finite enemy HP. The joint search ranks total
  damage taken per completed pull before threat and damage rates.
- The enemy health audit checks the recorded damage and can replay casts from an intact export.

## 2026-12-13: shield and mana simulation

- Pull replays track Light's Fury and Templar's Bulwark separately across melee and spell damage.
  The validation report also checks ending mana with recorded Shield Specialization refunds.
- Priority simulations reconsider spells when mana covers the cost and reserve.
- Dungeon history records paired shield grants and non-melee hits. The gear comparison uses the
  level-weighted grant ratio when sampling blocks.
- The joint search compares gear swaps, ability priorities and Bulwark timing in one simulation.

## 0.5.70 (2026-12-13)

- Crusader requires an elite, rare elite or world boss with a recorded median lifetime of at least 15 seconds.
- Pack gear scores use cumulative pull durations and starting mana. Simulated blocks determine damage left
  after blocking and whether Retribution Aura answers a block.
- The gear comparison reports each stat's survival, threat and damage effects in both models.
  The replay report compares observed error with simulated variation and separates pulls with other absorbs.

## 2026-12-13: pack gear scores use the enemy of all recorded dungeon pulls

- `build_item_scores.py` scores the 1, 2-4 and 5+ attacker profiles against the enemy level, swing damage, swing
  rate and number alive that `pipeline/rotation_cumulative.py` takes from every dungeon pull in
  `inputs/auto/dungeon-history.json` (`--history`), the same enemy the ability orders use. The export's own pulls
  still supply the damage schools, the pull lengths and the starting mana. A named boss keeps its own pulls. The
  report states each profile's sample.

## 2026-12-13: an ability is dropped for damage taken only past the limit

- The order choice measured its 2% damage-taken limit from the single least-damage order, so Holy Strike left the
  5+ list for adding 0.6% (75.78 against 75.34 damage taken per second, for 3.5% more threat). The choice now
  also keeps an ability when the order with it takes at most 2% more damage than the same order without it and
  its threat net of mana is not more than 1% lower.

## 2026-12-13: ability orders from all recorded pulls

- Each pull size's order in `RotationData.lua` now comes from `pipeline/rotation_cumulative.py`. It simulates
  the candidate orders on fight lengths, enemy counts and starting mana from every dungeon pull in the history,
  weighted toward the current level, against the enemy level, swing damage and swing rate recorded near that
  level. It replaces the order fitted to the newest run's pulls and the fixed 12, 20, 25 and 45 second fights.
- The choice keeps the orders whose damage taken is within 2% of the least, then takes the most threat net of
  mana. Unspent mana is valued at the share that carries into the next pull times Consecration's return on 2-4
  attackers. Ties go to the order that keeps more abilities, then to less damage taken and an earlier Holy
  Shield.
- The Crusader opener is considered only for boss profiles, and its list reads in cast order: Seal of the
  Crusader, Judgement, Seal of Fury, Swift Judgement.
- Speed and Sustain plans choose among the plans whose prevention is within the same 2% of the most.
- The rotation report gains a section with each band's sample, enemy, order, the cost of dropping each ability
  and a consistency check. `dungeon-history.json` rows carry `level`, `swings` and `raw`; logs still on disk are
  scanned again once.
- [AGENTS.md](AGENTS.md) has an evidence section for rules and constants.
## 0.5.69 (2026-12-13): less work per second in a pull

- In a pull the rotation panel refreshed ten times a second. It now refreshes on an event (a cast, an aura change,
  a new target, a changed attacker count), at the moment the next cooldown, seal, Holy Shield or Consecration timer
  runs out, and otherwise four times a second. A countdown number or a change in what mana allows can show up to
  0.25 s later than before. The advice rules are unchanged.
- The ability choice and the attacker count no longer build functions and tables on every pass, and each spell's
  usability is read once per refresh.
- The mana recorder reads spell prices only when it saves a row (a changed flag or target, a cast, or a second
  since the last row). The saved rows have the same format.
- Buttons of the known action bars are looked for every 30 s once the addon has been loaded for a minute, not on
  every bar check.
- `tests/measure_scenarios.py` defines `C_Spell.IsSpellUsable` and sends power events in its pull, so the advice's
  usability checks and the mana recorder are measured.

## 2026-12-13: second cleanup pass

- Ruff also checks for likely bugs (`B`, `PLE`) and for `noqa` comments that suppress nothing. Seven such comments
  are removed.
- Python dependencies have version ranges, and CI installs one minor version of ruff. A newer push to a branch
  cancels the CI run in progress for it.
- Removed: `rotation_observations.observed_costs`, which nothing called, and the copy of MidnightGatherLogger under
  `docs/reference/`, an addon this project does not load or build.
- The [repository standard](docs/repo-standard.md#addon-cost) records the addon's measured cost per scenario on
  10 December and at 0.5.68 and asks a change to the per-refresh code to report it.

## 0.5.68 (2026-12-13): the seal before the pull

- Out of combat with a living enemy targeted and no seal up, the next ability is the profile's seal, then Judgement.
  Since 0.5.60 the panel followed the list's in-combat order there, which put Consecration first on trash. Boss
  targets already had the opening seal.
- Before a trash pull the active seal is read from the player's buffs, so a seal cast before a reload counts.

## 0.5.67 (2026-12-13)

- Record spell affordability and mana prices during combat for comparison with native logs.
  The rotation recommendations are unchanged.

## 0.5.66 (2026-12-13)

- Prep shows carried consumables and armor kits out of combat in every zone, even when solo.
- Mithril Head Trout is included in food scoring. The panel also recognizes unlisted food whose tooltip promises Well Fed.
- Open Missing consumables in the addon settings to see useful items absent from your bags, with budget picks listed first.

## 0.5.65 (2026-12-13)

- The rotation panel now updates the attacker count in the explanation and badge together.
- Prep settings and help now cover outdoor groups. The panel skips a redundant bag count check when sorting reminders.

## 2026-12-13 (mana audit)

- The mana audit reuses events in combat log order for related calculations. Ruff checks the full module.

## 0.5.64 (2026-12-13): an unused name removed

- `RotationPanel.lua` no longer imports `secret`, which 0.5.63 left unused. No change in behavior.

## 0.5.63 (2026-12-13): prep list outdoors in a group

- The prep list (weapon oil, elixirs, food, armor kits) was built and shown only inside a dungeon or raid. It now also shows outdoors while you are in a group. Alone outdoors, and in a battleground or arena, it stays hidden.

## 0.5.62 (2026-12-13): Rotation.lua split into seven files

- `Rotation.lua` (3,595 lines) is now `Rotation.lua`, `RotationAdvice.lua`, `RotationProfile.lua`, `RotationButtons.lua`, `RotationBuffs.lua`, `RotationPanel.lua` and `RotationEvents.lua`, each under 700 lines. Every function moved unchanged; the files share names through `ns.rotation` ([addon design](docs/addon-design.md#rotation-display-rotationlua)). Nothing the addon shows or records changes.
- Six new files need `tools\deploy.ps1` and one full game restart; `/reload` does not load new files.
- In the mock, a minute of combat runs 27,480 hundred Lua instructions against 27,523 before, and 29,704 against 29,784 with the styled panel.

## 2026-12-13: performance report sections from the pull simulator

The addon is unchanged.

- The performance report's "Encounter trials" and "Dungeon alternatives" now come from `model/pull_sim.py` through the new `pipeline/pull_alternatives.py`. On the recorded runs the pull simulator's threat was within 3.5% to 8.4% of the log per pull and the old engine's within 8.3% to 22.5% ([parser validation](docs/parser-validation.md)).
- "Encounter trials" is the priority-order search of `pull_sim_report.py --advise` per encounter group. "Dungeon alternatives" plays the run in order with your recorded casts, the groups' picks and the mana-matched picks, carrying each plan's mana difference from pull to pull.
- Removed with the old engine: `encounter_trials.py`, `dungeon_trials.py`, `adaptive_rotation.py` and their tests. The two sections no longer compare gear swaps, the Toughness to Anticipation point or the Seal of Wisdom plans; item scores, `talent_path.py --nearby` and "Single-target seal decisions" cover those.
- On the Wailing Caverns export (33 pulls) the two sections take 43 s against 25 s before.

## 2026-12-13: one talent tool

The addon and the talent order it shows are unchanged.

- `talent_optimizer.py` is removed. Its comparison of builds near the saved one is `talent_path.py --nearby MOVES`, with `--legacy-points` for the Legacy budgets. The builds are run in `talent_path.py`'s fights (1, 2 and 4 enemies at the export's median pull) with its fifteen modeled talents, in place of the recorded pulls with six.
- `pipeline/talent_tree.py` holds the tree layout, point budgets, prerequisites and the list of nearby builds. `encounter_trials.py` reads the tree from it.
- `talent_path.py` now requires the talent an arrow comes from (Holy Shield for Shieldsworn) and scales only item armor with Toughness when the export has item records. On the Zul'Farrak export the order to 60 is the same and each build's value moves by at most 0.3 Stamina.

## 2026-12-13: repository standard, linters, shorter README

Documents and tooling only; the addon and the scripts' results are unchanged.

- [Repository standard](docs/repo-standard.md): where files go, what each document is for, what stays out of commits, and where the repository does not meet it yet.
- `ruff check .` and `luacheck addon` run in CI (`pyproject.toml`, `.luacheckrc`). Removed the unused names they and vulture found in `model/` and `pipeline/`.
- The README keeps status, layout, install and links. Its in-game sections are now the [user guide](docs/user-guide.md), its script sections are in [PC tools](docs/pc-tools.md#running-the-reports), and its notes on the first recorded runs are in [findings](docs/findings.md).
- The handoff lists open work only: the paragraphs for builds 0.5.9 to 0.5.59 are reduced to the check each one asked for, and merged or settled entries are removed.
- `.gitattributes` checks out `tests/fixtures/sv_v1_real.lua` with CRLF, which fixes two `test_mock_selftest` failures on Linux.

## 0.5.61 (2026-12-13): Seal of Wisdom with hidden mana, rebuffs in combat, weapon oils

- The client hides current mana in combat (secret in 20 of 20 saved pulls on 12 December), and the seal rule stopped without it, so Seal of Wisdom was never suggested. With mana hidden the panel now uses the per-spell "not enough mana" flag, which was readable in all 20: when full-rank Consecration or Holy Shield lacks mana against one attacker, or Holy Shield lacks mana in a pack, it suggests Seal of Wisdom and then Judgement, with the reason "Low mana: Wisdom, then Judgement". It does not when Judgement of Wisdom is already on the target, when a known time to live is under 8 seconds, or when Seal of Wisdom itself lacks mana. `/fpl rotation reads` lists `hidden_mana_seal`. Mock-tested only.
- A Righteous Fury or blessing reminder that is due when a pull begins stays in combat, on the action bar and as a "Rebuff:" note, until you cast it. Any blessing cast ends the blessing reminder. Buffs are hidden in combat, so the addon goes by its last reading before the pull and your own casts.
- `Workarounds.lua` records how the client answers calls that could stand in for hidden combat values (percent curves for mana and target health, cooldown flags, Hammer of Wrath's usable flag, seal auras by spell ID, three events). It reads once 3 seconds into each pull and on `/fpl rotation workarounds`, saves to `FPLRotationDB.workarounds`, and changes nothing the rotation display uses. `/fpl rotation marker` shows two test squares and `/fpl rotation sealsound` asks the client for a sound when the last seal ends. A new addon file: it needs a full game restart.
- The prep list names a weapon oil from the PC's advice when the client says the main hand has no temporary enchant (`GetWeaponEnchantInfo`). With no answer from the client it names none. `advice_data.py` now writes the oils as a `weapon` group; sharpening stones and weightstones stay out because each fits only some weapon types. Whether the read works on Forever needs an in-game check.

## 2026-12-13: fights whose damage is all absorbed are still scored

Scripts and model only; the addon is unchanged.

- When absorbs and block healing cover every hit of a profile's pulls, the model has no time to death and raised an error. `consumables.py` then wrote no consumable values and `build_item_scores.py` left the profile out. Both now score such a fight with a tenth of the incoming damage counted as getting through (`NET_FLOOR`, set from `FLOOR_SHARE` in the model; 0 and unused otherwise). Threat, damage and mana stats keep their value, so Wizard Oil is ranked on its spell power; survival weights there are a lower bound, and the gear report names the profiles scored this way. The tenth is an assumption, not a measurement.

## 2026-12-13: tables and advice from a run near your level

Scripts only; the addon is unchanged.

- `fpl_refresh.py` builds the gear scores, the rotation orders, `AdviceData.lua` and `inputs/gear-plan.md` from the most recent run whose median attacker is within 5 levels of the character, and passes over up to six runs whose enemies are further below. A passed-over run still gets its performance report, and the refresh log names it. Item tooltips no longer score against a boss 20 levels below the character.
- The addon keeps the last 300 pulls, so later pulls remove an older run from the save file. When no run within 5 levels is left there, the refresh uses the newest export of such a run kept in `inputs/auto/` at the character's level, with the worn gear of that export's snapshot, before it uses a run further below.
- The outdoor pulls of one zone, with no gap over an hour, form a run under the same 5-level rule.
- The tables pool pulls. To the run it builds from, the refresh adds the pulls of every other kept near-level export fought at the same character level, so a profile such as "1 attacker" is measured over all of them. The tables carry the zone of the newest run. If the pooled pulls do not score, the refresh uses the run alone and the log says so.
- A near run whose tables would be measured over fewer than 15 pulls, pooled ones included, waits: the refresh takes the next near run with more and returns to the small one only when there is none. Before pooling, the refresh exports up to eight other runs at the same level so their pulls can be added.
- A pull outside a dungeon no longer splits the dungeon's run in two.
- Dungeon data comes before outdoor runs. Outdoor enemies of the same level hit for less than half as much as dungeon ones (105 against 250 before armor at level 46), which left block value worth nothing and the model without consumable values. The order is: a near dungeon run in the save file, a near dungeon run's kept export, a near outdoor run, a near run under 15 pulls, the newest run. Pooling joins dungeon runs with dungeon runs and outdoor runs with outdoor runs; an outdoor run's export is marked `selection.outdoor`.
- `advice_data.py --kept FILE` stores the consumable groups of the last export that had values and uses them, for the same character within three levels, when the model has none for the current export. The refresh passes `inputs/auto/consumables-kept.json`.
- A kept export from a lower character level is used when its enemies are within 5 levels of the current level; its tables are built with the character of that export's snapshot.

## 0.5.60 (2026-12-13): the installed build and master in one version

Two builds carried the number 0.5.7: master's, with the talent line, and the one installed on the PC, with
`/fpl gear`, which went on to 0.5.59. This version holds both. The entries of both follow below.

### In game

- The Consecration macro button has no green border. It gets the same highlight as every other button, with SHIFT
  or CTRL over it for ranks 1 and 2.
- Out of combat with a living enemy targeted, the next ability's buttons are highlighted beside the missing
  self-buffs. With no enemy targeted only the self-buffs are highlighted.
- In a pull the panel has a grey note that says what set the list and the objective, such as
  "3 attackers   Threat: default" or "1 attacker   Sustain: mana for the next pull". Compact mode hides it.
- In a party, a red note names an enemy that attacks a party member while the client says you are not tanking it:
  "Not on you: Sandfury Witch Doctor   Target it, Judgement". It counts enemies with a nameplate other than your
  target, shows a count when the name is hidden or there are several, and shows nothing when the tanking flag is
  hidden. The addon does not change your target. Mock-tested only.
- The rotation panel shows the talent line and reads the PC's consumable advice (`AdviceData.lua`) beside the
  0.5.59 panel. The prep list shows only consumables that are in the bags, as in 0.5.59, so the PC's advice
  chooses and orders the lines and an advised consumable that is not in the bags gets no line.

### On the PC

- The background refresh builds `AdviceData.lua` and `inputs/gear-plan.md` after the rotation table and publishes
  them with the other tables of the same build. A failure or a timeout in either step leaves its last output in
  place and holds back nothing else.
- The gear model uses master's measured values (enemy swings from behind, Holy Shield and Redoubt at 30% against
  attackers in front, 1.11 damage spikes per block) together with the installed build's Redoubt proc chance,
  target Holy resistance and rotation deltas. `build_item_scores.build` takes `adjust_fight` and the overlap
  arguments.

## 0.5.59 (2026-12-12)

- Separate zero-threat tanking changes in `/fpl threat` and show both readings around each same-target loss in dungeon reports.

## 0.5.58 (2026-12-12)

- Recheck tanking on threat changes before the next party trend sample. Report which tanking flags and threat amounts were readable and how the addon detected lost threat.

## 0.5.57 (2026-12-12)

- Recommend threat recovery when the player is not tanking and a party member is, even with zero or unreadable threat amounts. Clear pending Wisdom holds on target changes and when hiding the panel.

## 0.5.56 (2026-12-12)

- Keep a confirmed Wisdom hold through a brief health trend reset. Avoid repeating Wisdom or Crusader setup on the same identified enemy after a successful Judgement.

## 2026-12-12

- Cap each possible Wisdom return before averaging cast outcomes. Show gross and retained Wisdom mana separately in gear comparisons.
- Compare Wisdom returns with first-tick Consecration damage, misses and missing observations on judged enemies.
- Compare Consecration mana returns with predictions for multiple enemies affected by Judgement of Wisdom. Keep these casts separate from single-target calibration.

## 0.5.55 (2026-12-12)

- Preserve the original Consecration rank and modifier for paired casts. Show the paired rank, latest recommendation and actual cast in combat diagnostics and the accuracy report.

## 0.5.54 (2026-12-12)

- Use Holy Shield's readable cooldown for the Consecration reserve after a reload. Check insufficient mana on higher ranks even when the plan limits Consecration to Rank 1.

## 2026-12-12

- Check recorded Judgement pairs against mana before either cast, including the timed Holy Shield reserve for Consecration.
- Compare full recorded schedules under different spirit recovery timings when replay misses an affordable instant cast.
- Break down mana disagreements on recorded casts by time between payments in the dungeon performance report.
- Use discounted mana costs at aura interval boundaries when repeated payments in the same recording confirm the spellbook cost. Reuse matched timelines for gear and seal reports.
- Weight aura scores for each active attacker count by elapsed time and estimate starting mana from recent combat log readings.

## 0.5.53 (2026-12-12)

- Use measured incoming swing rates for aura recommendations at each observed trash pack size. Recheck the aura when the count changes within the same rotation profile.

## 0.5.52 (2026-12-12)

- Show a steady green border inside the recommended Consecration macro button alongside its animation and any SHIFT or CTRL hint.

## 2026-12-12

- Estimate simultaneous attackers for trash gear scores from time in combat. Show average and peak counts and time with multiple attackers in the gear report.

## 0.5.51 (2026-12-12)

- Use overlapping attacker lifetimes for gear scores on boss pulls with adds. Estimate in-combat aura effects from each observed attacker count before the boss dies.

## 0.5.50 (2026-12-12)

- Use boss-specific aura scores during a fight with adds when the measured attacker count matches. Keep the pack rotation and return to normal pack aura advice after the encounter.

## 0.5.49 (2026-12-12)

- Score single bosses, boss kills with adds and other boss pulls separately for gear, aura and blessing comparisons. Show the sample size and duration even when survival weights are unavailable.
- Include all recorded variants when searching for a boss by name with `/fpl gear`.

## 2026-12-12

- Keep mixed encounters in dungeon replays while excluding them from single-boss duration and spending estimates. Exclude changed final profiles from duration calibration.

## 0.5.48 (2026-12-12)

- Use the remaining attacker count after a boss encounter ends. Keep the boss profile in the pull recap and PC diagnostics when combat continues.

## 0.5.47 (2026-12-12)

- Ignore named boss profiles from a different dungeon and player names that resemble a boss. Keep the prep list without applying another dungeon's item values. Clear cached opening choices and mana samples when changing zones.

## 2026-12-12

- Recheck alternative spell orders at each simulated input delay and compare their threat, prevention and mana on pulls withheld from order selection.

- Test the selected rotation order with 250 ms and 500 ms between priority spell starts. Report changes in threat, prevention, cast count and ending mana.

## 0.5.46 (2026-12-12)

- Separate paired casts that arrive after 500 ms and within one second. Compare both timing ranges with consecutive native spell successes in the dungeon report.

## 0.5.45 (2026-12-12)

- Compare paired recommendations with successful casts in `/fpl rotation reads` and the PC accuracy report. Record the profile, first spell and delay to the other spell.

## 0.5.44 (2026-12-12)

- Keep the next global cooldown available for a higher-priority spell when the addon cannot confirm a pair with Judgement.

## 0.5.43 (2026-12-12)

- Allow two paid highlights with hidden mana when usable full-rank Consecration covers both verified spell costs and any Consecration reserve.

## 0.5.42 (2026-12-12)

- Keep Consecration rank limits after learning a new rank. Explain a missing downrank button or an outdated normal macro rank on the rotation panel.

## 0.5.41 (2026-12-12)

- Suggest Shift-click or Ctrl-click for a Consecration rank when the corresponding number-row shortcut is bound to another action.

## 2026-12-12

- Preserve the full five-second spirit delay for an opening payment at time zero. Compare periodic recovery in the dungeon report and support optional periodic timing in recorded replays.

- Check whether mana differences at paid casts persist into the next reading using comparable casts in the same pull.

- Compare mana readings at paid casts with earlier readings under the same regeneration rule in the dungeon report.

- Split mana recovery differences at the readings around five seconds after each payment in the dungeon report.

- Compare affordable Consecration ranks in the dungeon report when reserving mana for Holy Shield only if it is ready or due within five seconds.

- Keep gear scores and rotation orders together when the newest run lacks a matching reference. Try older runs for both tables and keep the newest performance report.

- Restarting the watcher retries a save that failed all three refresh attempts. Successful saves and saves without usable runs still stay handled across restarts.

## 0.5.40 (2026-12-12)

- Compare the party threat warning with unchanged and signed trend forecasts on the same pulls. Keep live aggro priorities unchanged.

## 0.5.39 (2026-12-12)

- Compare readable Consecration casts with recent recommended ranks, modifiers and button matches in `/fpl rotation reads` and the accuracy report.

## 2026-12-12

- Show simulated Consecration casts beside each rank limit, opening mana percentage and objective in the rotation comparison.

## 0.5.38 (2026-12-12)

- Simulate the next trash pull's mana reserve when choosing Consecration ranks in Sustain with readable mana. Keep the five-second Holy Shield reserve in both simulations.

## 0.5.37 (2026-12-12)

- Save the opening mana plan and a full-mana comparison for the same objective. Compare their ending mana errors and show button matches in the accuracy report.

## 0.5.36 (2026-12-12)

- Simulate encounter objectives at 25%, 50%, 75% and full starting mana. Select a plan from the opening reading or a recent pre-pull reading.

## 0.5.35 (2026-12-12)

- Simulate Speed, Sustain and Survival at the encounter's median duration when two comparable pulls are available. Use generic plans outside the matching zone, level or attacker band.

## 0.5.34 (2026-12-12)

- Preserve Consecration macro highlights for explicit lower ranks after learning a higher one. Show the mapped ranks and any outdated normal press in `/fpl rotation check 1`.

## 2026-12-12

- Estimate how alternative Holy Strike timing changes rank 1 Iron Creed coverage on recorded melee swings.
- Compare physical damage with and without Iron Creed against the same attacker at the same armor in the dungeon report.
- Compare logged Iron Creed uptime and damage coverage against six seconds after each Holy Strike in the dungeon report.
- Use matching armor readings without Inspiration when available. Keep the percentage estimate for unmatched or contradictory snapshots.
- Recognize the temporary Iron Creed aura during character export without applying a permanent damage reduction.
- Recognize Windfury Totem rank 3 and account for Inspiration in the group armor adjustment.

## 0.5.33 (2026-12-12)

- Repeat the Consecration macro modifier in the rotation panel. Record whether a recommended rank matched a button in `/fpl rotation reads`.

## 2026-12-12

- Parse Well Fed attack power without treating the experience bonus from kills as an unknown combat effect.

## 0.5.32 (2026-12-12)

- Compare casting a missing blessing with starting already buffed. Speed, Threat and Sustain account for the initial mana payment when all learned options have comparable samples.

## 0.5.31 (2026-12-12)

- Compare learned blessings in the encounter gear report. Use matching rank effects for Speed, Threat and Sustain even when survival weights are unavailable.

## 0.5.30 (2026-12-12)

- Highlight macros when the action bar returns a spell ID. Look up the macro by its button text for Consecration rank hints and skip item macros.

## 0.5.29 (2026-12-12)

- Use matching character, level, zone and encounter weights for blessing recommendations. Fall back to Kings, Might and Wisdom in that order when weights are missing.

## 0.5.28 (2026-12-12)

- Show active and configured actions for a key and its Shift and Ctrl combinations with `/fpl rotation check 1`. No bindings are changed.

## 0.5.27 (2026-12-12)

- Recognize Consecration macro highlights with an explicit final rank matching the highest learned spell.
- Show and save “Count unknown” when no attacker count is available. Keep manual profile choices and known bosses separate from the fallback order.

## 2026-12-12

- Compare three spirit recovery adjustments with native mana readings in the dungeon report.
- Recover Warchief's Blessing mana from its saved tooltip when a later snapshot lacks the buff and all matched party pulls confirm the spell ID.
- Compare native and replay mana against instant cast costs and Consecration rank thresholds before any earlier replay failure.
- Check mana recovery between native readings independently of estimated spell costs.
- Use the regeneration reading from the character snapshot associated with each pull when available.
- Compare mana recovery between payments on either side of the five-second rule using native balances and logged returns.

- Stop estimating extra shield refunds after an early recorded removal at one remaining charge when the cast time matches.
- Show recorded Consecration ranks and compare the mana and threat effects of downranking the final cast of each pull.

## 0.5.26 (2026-12-12)

- Reserve Holy Shield mana in the model and the addon when its cooldown ends within five seconds. Honor an all-fight reserve when the selected shared priority requires one.
- Skip a Consecration rank when the client reports a mana shortage on a higher rank and the lower rank plus reserved mana would cost at least as much.

## 0.5.25 (2026-12-12)

- Keep the last nonempty attacker count for the pull recap. Report peak attackers, stance visibility, spell mana checks and Consecration macro highlights separately.

## 0.5.24 (2026-12-12)

- Show SHIFT or CTRL on the highlighted Consecration macro when its modifier selects the recommended rank.

## 2026-12-12

- Count the total Stamina on the Ogre Dominance aura tooltip once. Apply the stack count only to the per-stack fallback.
- Start the timed search with the best eligible sequence from all tested priorities on each pull. Show how much damage the shared priority and timed search each prevent compared with recorded casts.
- Use the pull's measured haste state for modeled Hammer of Wrath casts and missing cast starts. Recorded start and completion times still take precedence.

## 0.5.23 (2026-12-12)

- Retain the selected opening Judgement on contact. Require nearby estimates to agree before changing seals.
- When mana is hidden, pair individually usable spells only if one is free. Preserve the recommended Consecration rank limit.
- Clear stale button mappings on page changes and retain a verified aura reminder through a brief gap in precombat readings.
- Ignore dead targets and retain confirmed threat loss when other party members have missing readings.
- End Crusader bonuses when the target dies or loses the debuff. Exclude Holy Strike while disarmed and account for cast starts in carried cooldowns.
- Apply verified post-payment mana gains in replay. Report closely spaced Wisdom returns separately from calibration.
- Serialize refreshes, detect changed saves during generation and retain backups when rollback fails.
- Compare Crusader against keeping active Fury. Require model support for Wisdom at low mana.
- Apply measured melee haste to each replay and use exact cooldown times in encounter trials.
- Account for payments between pulls, drinking and recovery after death in dungeon estimates.

## 0.5.22 (2026-12-12)

- Simulate opening seals at different starting mana levels. Retain the prepared seal on contact when mana becomes hidden.
- Evaluate priorities at actual cooldown and cast completion times. Use paired native starts and successes for measured Hammer of Wrath durations.
- Keep weapon speed and spell haste separate. Check whether a proposed Wisdom or Crusader strategy actually judged its chosen seal.
- Compare Wisdom probability estimates on the same held-out opportunities and separate evidence by weapon for Seal of Wisdom.
- Preserve usable gear comparisons when another candidate has no finite survival score. Account for set bonuses and unique equipment groups in bounded searches.
- Skip bag scans with Prep disabled and preserve readable consumables when another bag slot is restricted.

- Count enemies attacking the player when threat is hidden and deduplicate targets across party members and nameplates.
- Check the cost of Judgement before suggesting a pre-pull seal. Pause that recommendation during casts.
- Pair emergency Holy Shield and urgent Judgement with compatible ready abilities. Share cooldown readings between the highlights and countdowns.
- Keep aura suggestions and action highlights when unrelated buff sources or spell names are hidden. Recompute aura values after a rank upgrade.
- Exclude other targets' Judgements from replay. Resolve numerical ties in objective scores before comparing secondary benefits.
- Reconcile logged mana changes against consecutive readings and check defensive effects against player and equipment evidence. Report repeated rotation changes and five-second damage windows.

## 0.5.21 (2026-12-12)

- Remember Crusader and Wisdom Judgement timers separately for each identifiable target. Clear an unidentifiable target's timer when changing targets.
- Compare opening seals using the boss's isolated lifetime when available.

## 2026-12-12

- Recognize Gelihast in Geilhast encounter kills when the log omits the unit death. Only assign an encounter end to a single matching creature.

## 0.5.20 (2026-12-12)

- Use each rotation objective's mana cost when an enemy has a kill history. Compare opening mana forecasts with the same recorded pulls even when the client hides current mana.

## 0.5.19 (2026-12-12)

- Compare lower Consecration ranks in rotation objectives. Apply the mana reserve to the selected rank and display the rank beside Consecration in paired recommendations.
- When mana is hidden, use a cheaper rank if the client reports insufficient mana for the intended rank and confirms the cheaper spell is usable.

## 0.5.18 (2026-12-12)

- Estimate unseen gear from the displayed item and encounter weights, including convertible ratings. List omitted stats and effects. Preview Cursed Murloc Eye and Satchel of Potions separately from owned gear.

## 0.5.17 (2026-12-12)

- Keep valid encounter aura scores when a hypothetical resistance rank would prevent all remaining damage.
- Compare learned auras by damage, threat and net damage prevented per second. Use those comparisons for manual Speed, Threat and Survival recommendations in the matching zone.

## 0.5.16 (2026-12-12)

- If no aura is active and the fight has no usable aura scores, highlight Retribution Aura, then Devotion Aura. Skip auras already supplied by another paladin.
- Check readable stance buttons when the client hides buffs, including when an aura is toggled off in combat.

## 0.5.15 (2026-12-12)

- Show the current cast or channel while the client exposes its name. Pause rotation highlights during the cast and keep the aura reminder visible.
- Check Hammer of Wrath affordability at cast start, then deduct mana and restart the five-second rule at success. Compare replay and recorded mana at success in the dungeon report.
- Score ending mana using readings within one second of the pull boundaries. Exclude final readings that precede a spell payment or a later logged gain.
- Carry the time until spirit regeneration resumes across consecutive pulls and drinking breaks.

## 2026-12-12

- List recent account-wide combat API readings separately from character-specific forecasts, including fights outside the modeled dungeon.
- Apply Warchief's Blessing to the global cooldown after Seal of Wisdom. Account for the pre-pull seal's own cooldown and mana payment when comparing openers.
- Show how often the client exposed mana, targeting, aura and cast information for recent advisor forecasts in the accuracy report.

- Score Cursed Murloc Eye on landed attacks and spell hits. Weight its extra Shadow damage by the share of hits on recognized Murlocs in each encounter.

## 0.5.14 (2026-12-12)

- Keep the opening forecast and the first revised duration estimate when a pull grows. Record the opening profile, raw duration, expected spend, level, peak count and uncertain readings.
- Match advisor forecasts to recorded fights and compare projected ending mana with native mana samples. Test duration corrections on later log sessions before using them in the addon.

## 0.5.13 (2026-12-12)

- Highlight the recommended aura on Blizzard and EllesmereUI stance buttons and update the glow on stance changes.
- Search complete gear sets from equipped gear, bags and the last bank scan. Filter `/fpl gear` by objective and encounter. Report limited searches and retain damage, threat and mana comparisons where survival weights are unavailable.

## 0.5.12 (2026-12-12)

- Targeting a known boss previews its opening seal and Judgement before combat. The model compares pre-casting Crusader and Fury at full mana.
- Highlight compatible off-GCD and on-GCD casts together. Keep the aura switch reminder during combat until the switch is observed.
- Count the target separately when it differs from every engaged plate. Check who an enemy is attacking when plate threat is hidden and mark uncertain counts.
- Add Auto, Speed, Sustain, Threat and Survival to rotation settings. The simulator compares cast priorities for damage, mana spending and damage prevention.
- Show follow-up casts, cooldowns, historical enemy lifetime estimates, projected ending mana and party threat when the required readings are available. Record advisor mana forecasts for comparison with pull outcomes.

## 0.5.11 (2026-12-12)

- Prep shows only items in your bags and hides when none apply. All available reminders appear by default.
- Drag the bottom-right corner vertically to change the number of prep rows, or rotation rows when there are fewer than two prep items. Horizontal dragging still sets the width.

## 0.5.10 (2026-12-12)

- The rotation panel follows the current attacker count and saves the peak for the pull report. It distinguishes single trash, single bosses, 2-4 mobs and 5+ mobs. The generator models missing profiles from the character export.
- Boss profiles match encounter IDs, creature IDs and names. An unidentified boss uses the generic single-boss profile.

## 0.5.9 (2026-12-12)

- The rotation panel checks mana, suggests learned Consecration ranks and estimates remaining target lifetime. Party threat readings can change the suggested cast.
- Dungeon reports compare consecutive pulls with and without extra drinking and track prediction errors. The addon saves paired forecasts and observations in FPLRotationDB.

## 2026-12-12

- The watcher builds a cross-dungeon accuracy report and enemy profiles from recorded pulls. Dungeon reports compare full sequences of simulated gear, talent and rotation alternatives with paired uncertainty estimates.
- Rotation replay restores Warchief's Blessing mana income on confirmed party pulls and keeps observed Holy Shield refunds for matching casts even when expected charges ran out earlier.
- Dungeon reports compare adaptive Fury, Consecration delays and lower ranks, and single-target Wisdom strategies against a fixed Fury schedule. The simulator shares attack rolls across plans and samples Wisdom mana returns during each fight.
- The watcher measures defensive talents, Krol'dok set effects, Shadow Oil and Satchel of Potions from native logs.
- Dungeon reports show a mana ledger and paired encounter simulations for the equipped character, gear swaps and an eligible talent change.

## 0.5.8 (2026-12-11)

- Dungeon and rotation reports compare seal and Judgement choices by mana and target lifetime. The rotation panel uses the exported single-target recommendations when combat readings are available.

## 2026-12-11

- The watcher fits Wisdom probabilities from saved combat logs and checks each session against predictions from earlier ones. Formula rotations and gear comparisons estimate mana from attacks and casts. The proc model supports fixed probabilities, procs per minute and shared cooldowns.

- The dungeon report compares the highest threat found with a sequence that also preserves the replay's ending mana. It shows time to the next recorded pull and the casts needed to save mana.

- The PC talent optimizer compares nearby Paladin builds across recorded dungeon pulls and projects class point budgets from Talented.

- Native pull records and model exports now track player debuffs and other players' and pets' effects on enemies. The performance report summarizes them by pull and shows timing, stack changes, casters, targets and overlapping hits.

- Rotation replay and search use shorter global cooldowns for six spells when a pull starts with Warchief's Blessing. This includes lower Consecration ranks and cooldowns still active at the start of combat.

- The background refresh writes a post-dungeon performance report with recorded damage, mana, tanking samples and casts. It compares individual pulls with timed alternatives and flags replay conflicts.

## 0.5.7 (2026-12-11), the build installed on the PC: gear swaps

- `/fpl gear` and the PC report show the best one or two gear swaps from saved bags and bank for each encounter. They list changes in time to death, threat and Stamina equivalents, along with set bonuses gained or lost.

## 2026-12-11: upgrade plan in the background refresh

Scripts only; the addon is unchanged.

- `fpl_refresh.py` rewrites `inputs/gear-plan.md` on every refresh: `gear_plan.py` with `--harder 5 1.5` on the refresh's export and `config/candidates/levels_48_60.yaml`. A plan step that fails or runs past the step time limit leaves the last plan and holds back nothing else.
- `gear_plan.py --quiet`, with `--report`, prints one summary line instead of the plan.

## 2026-12-11: gear plan for levels 48 to 60

- `pipeline/gear_plan.py` scores a candidate list and prints an upgrade plan: the dungeons and other sources compared (best item per slot, what you can equip now, expected gain per clear from the drop chances), each one's items that beat the worn item, and the order of upgrades per slot. `--harder LEVELS HIT_SCALE` adds a score against stronger enemies.
- `config/candidates/levels_48_60.yaml` lists 326 items with Forever stats from Zul'Farrak, Maraudon, Alcaz Prison, Sunken Temple, Blackrock Depths, Dire Maul, Blackrock Spire, Blackmaw Hold, Scholomance, Stratholme and The Shaper's Terrace, plus crafted, vendor and world-drop items. Each item names its place, its source and the drop chance Wowhead lists.
- `build_item_scores.build` takes `adjust_fight`, a function applied to each encounter's measured fight inputs before scoring.

## 2026-12-11: enemy swings from behind

Scripts and model only; the addon is unchanged. `docs/parser-validation.md` has the measurements.

- An enemy outside your front 180 degrees is never dodged, parried or blocked. The parser places each swing at you
  in front of or behind you from the positions in the log (`incoming_arc` on a pull; `incoming_arc` and
  `block_by_state_front` in the summary; `pulls.position_max_age_s`).
- Model: `FIGHT.BEHIND` (0.14) is the share of swings from behind and is taken out of dodge, parry and block.
  The single-target scenario uses 0.08. `HS_BLOCK` and `REDOUBT` are 0.30, the tooltips' bonus against enemies in
  front (0.24 and 0.235 before, fitted over every swing). `SPIKE_PER_BLOCK` is 1.11 with hidden blocks counted
  (1.21). In the default output's 3-mob pull Dodge and Parry fall from 4.20 to 3.47 per 1%, Block chance from
  4.09 to 3.13 and Defense from 0.78 to 0.67, so gear scores change for items with those stats.
- Export (schema 2): `FIGHT.BEHIND` is measured from the pulls' placed swings. `TALENTS.HS_BLOCK` and `REDOUBT`
  come from the talent tooltips, with the pulls' front-arc fit in the note; without the talent text the front-arc
  fit is exported. The model ignores the block fits of a schema 1 export, which ran over every swing.
- `pull_sim.py`: `Encounter.behind_share` rolls each enemy swing as coming from behind on its own random stream.
  `pull_sim_report.py` passes the export's `BEHIND`.

## 2026-12-11: global cooldown under haste in the pull simulator

Scripts and model only; the addon is unchanged.

- The simulator shortens the global cooldown by the share haste shortens your swing time: 1.30 s at 15% haste,
  as the Wailing Caverns log shows. An order played under haste fits more casts into a pull. A replay of recorded
  casts gives the same numbers as before and no longer reports casts 1.30 s apart as made during the global
  cooldown.
- `pull_sim_report.py --advise` stopped with a division by zero for a group whose recorded casts take no damage
  in the simulation (Kresh in Wailing Caverns). The report now gives the damage as a number there.

## 2026-12-11: neutral creatures count as attackers

Scripts and model only; the addon is unchanged. `docs/parser-validation.md` has the counts.

- The parser takes a creature with the neutral reaction bit for an enemy, as it does one with the hostile bit. A
  neutral creature keeps that bit while it fights, so Zul'Farrak's Scarabs (84 swings on 8 December) and Kresh in
  Wailing Caverns were in no pull. Attacker counts, swing counts, block rates, damage taken and pull lengths
  include them from the next export, and a fight against only such creatures is a pull.
- An export records the rule it was written under (`selection.pull_rules`). For an older export the scripts that
  pair it with the log again take each pull's attacker count and length from the log. A pull that now starts at
  another time needs a new export.
- The rotation report's timed search returns the casts outside the rotation alone for a pull where every kept
  sequence had spent the mana one of them needs. It stopped the whole report before.
- The simulator's comparison with the logs is taken again with these attackers: Zul'Farrak threat 1.0% high, melee
  damage taken 1.3% low, mana at the end 0.2% low.

## 0.5.7 (2026-12-11), master: talent line and the PC's consumables in the prep list

### In game

- The rotation panel names the next talent of the PC's order while a point is unspent, out of combat: "Talent
  point: Iron Creed 2/3". It compares the order with the newest snapshot's talent ranks, which the addon saves a few
  seconds after a level-up and after each talent change, so it calls no talent API. A build that has left the order
  gets no line until the PC searches a new one. `/fpl rotation talents` and "Talent hint" on the settings page turn
  it off.
- The prep list in dungeons takes its consumables from the PC when its table is installed: one line for each group
  of consumables with no buff up, naming the most valuable one in your bags, or with none there the one the PC's
  buying order holds for that group. Without the table it is the built-in Elixir of Holy Power, Greater Arcane
  Elixir and food.
- Prep lines for what your bags hold come before the lines for what they lack.

### On the PC

- `pipeline/advice_data.py` writes `AdviceData.lua` (`FPLAdvice`): `talent_path.py`'s order from the saved build
  and `consumables.py`'s table by group, each group with the item the buying order holds within `--budget` gold
  per hour (default 0.5). The talent order is kept in a plan file and searched again when the saved build leaves
  it, another character is exported, or the character is three levels past the plan's level.
- `fpl_refresh.py` builds the table after the rotation orders and installs it with the other two. A failed or
  timed-out advice step leaves the installed table and still installs the gear scores and rotation orders. An
  addon installed before 0.5.7 doesn't load the table: run `tools\deploy.ps1` once and restart the game.
  `deploy.ps1` takes `-AdviceData`.
- The export knows the buffs of the elixirs, flasks, scrolls and potions in `config/consumables.yaml`, and reads
  any food's Well Fed from its text, so a snapshot taken with one of them up exports with the buff taken off
  where it stopped on an unknown buff. Elixir of the Mongoose and Elixir of the Grizzly still stop it (their melee
  crit has no key in the buff table), and the addon's table leaves those two out.

## 2026-12-11: blocks hidden by a full absorb

Scripts only; the addon is unchanged.

- The parser counts a swing logged as absorbed in full as a block (`block_absorbed`) when your shield spike hit
  the attacker within 0.12 s (`pulls.spike_after_block_s`). Light's Fury absorbing the rest of a blocked swing
  hides the block from the log. The export's `HS_BLOCK`, `REDOUBT`, `blocks` and `SPIKE_PER_BLOCK` include these
  blocks from the next refresh: block rates rise and spike hits per block fall.

## 2026-12-11: whole-pull simulator

Scripts and model only; the addon is unchanged. [Pull simulator](docs/model/pull-simulator.md) describes it and
`docs/parser-validation.md` has the comparison with the logs.

- `model/pull_sim.py` simulates one pull as timed events: each enemy's swings, your white swings and casts,
  Consecration ticks, Holy Shield charges, Redoubt, Reckoning, Shield Specialization, Light's Fury, Iron Creed,
  mana with the five-second rule, time without melee, and threat per enemy. Many seeded runs give the mean and
  the spread.
- `pipeline/pull_sim_report.py --validate` replays an export's recorded pulls and compares 23 measures with the
  log. `--advise` plays the recorded pulls with every priority order and picks one per encounter group, and
  `--addon-data` writes the picks in `RotationData.lua`'s format. Without either it ranks the orders on described
  pulls, at another character level with `--level`.
- The simulator's formula table adds Classic's level term to white swing crits (0.04% per point of skill
  difference), and with formulas it uses the model's pooled Holy Shield and Redoubt block bonuses in place of
  the export's.

## 2026-12-11: talent order to 60 and consumables by value per gold

- `pipeline/talent_path.py` orders the talent points from the saved build to level 60. It reads the saved talent tree, runs each build through the rotation simulator on 1, 2 and 4 enemies, and picks the order whose builds are worth most summed over the levels. `--drop "Pursuit of Justice"` prices keeping a talent against freeing its points.
- `pipeline/consumables.py` values the 65 consumables of `config/consumables.yaml` (elixirs, flasks, food, weapon oils, scrolls, potions and armor kits, from Wowhead's Forever tooltips) with the stat model and ranks them by value per gold per hour. Its report lists what to buy in order.
- `pipeline/auction_prices.py` reads the prices from Auctionator's SavedVariables file (price database version 8).

## 2026-12-11: open model values measured from the logs

Scripts and model only; the addon is unchanged. The measurements are in `docs/parser-validation.md`.

- Holy Strike: the weapon part counts attack power over a 2.4 s swing whatever the weapon's speed
  (`HSTRIKE_NORM_SPEED`), the whole strike is Holy, and the spell power coefficient is the tooltip's 0.1875. The
  fitted extra 0.054 per spell power is removed. A weapon's speed no longer changes Holy Strike; only its damage
  range does. The export takes the weapon part off logged hits at 2.4 s as well, so `HSTRIKE_BASE` from an export
  made before this change is about 8 too high until the next refresh.
- Judgement of the Crusader is a model input of its own (`target_holy`): Holy Strike gains 42.9% of its value,
  the other Holy abilities their spell power coefficient times it, Retribution Aura nothing. The rotation
  calibration had given Holy Strike its spell power coefficient, +24 to +31 per strike under the 127 debuff
  where the logs show +54.4.
- Attack power adds damage per swing at the main-hand weapon's own speed (`W_SPEED`, read from the export's
  worn weapon). A sheet recorded under a haste buff used its shortened attack speed there.
- Armor: K = 400 + 85 x attacker level at every level. The branch for level 60 and above (7,285 at 63) is gone;
  the planner's own figure gives 5,754 at 63. Armor is worth more against level 60+ attackers than before.
- The model's built-in Holy Strike numbers are rank 6's tooltip (24.9 + 0.1875 x spell power). In the default
  output spell power's weight falls about 5% (1.66 to 1.58 single target), Strength's rises about 5%, and the
  others move 4% or less.
- The export's Improved Righteous Fury check compares swings taken under Iron Creed's aura apart and reports the
  aura's own reduction (`checks.imp_rf.with_iron_creed`): 2% at rank 1.
- `workflow/IN_GAME_CHECKS.md` lists what the logs can't give yet: Iron Creed's later ranks, the Flurry Axe proc
  rate, a healing-only item.

## 0.5.6 (2026-12-10): movement and swim speed

- Movement speed on items is scored. Your 9 December logs put you on the move for 8.1% of pull time (from the positions in the advanced combat log); a speed change stretches or shrinks that time, and the time is taken from or given to your melee swings. "Minor Speed Increase" on boots counts as 8%.
- A speed change is measured against the speed your worn items give (100% plus their bonuses), so taking off +33% makes moving take 133/100 as long. Only lasting bonuses ("Equip:" lines and enchants) count; a use or proc that lasts seconds stays a caveat.
- Swim speed gets a line of its own under each pull size, "underwater (swim speed +33%)": how much more (or less) the swap is worth when the fight is in water, from one evaluation with both the movement and the swim change against your speed in water. Upgrades, equipped values, estimates for unscanned items and the `--gear` report show it.
- Mount speed is labeled "Mounted, not in combat" and stays out of the score.

## 0.5.5 (2026-12-10): weapons and item effects in the equipped values

- An equipped weapon's value counts its damage and speed, against bare hands (1-2 damage at 2.0 speed plus your attack power, and no Holy Strike, which needs a melee weapon). A slaying enchant such as Beastslaying +6 gets an indented line under each pull size in the tooltip, and a note in the report: what it adds against that creature type.
- Krol'dok Battlegear's 5-piece stacking Stamina is scored: 1 Stamina a stack, at the 0.23 stacks a second your logs show, averaged over each encounter's pulls (`docs/parser-validation.md`). The stacks are part of each pull's baseline while you wear the set, and taking a piece off loses them.
- An effect outside the score is named in the tooltip by the situation it matters in: "Land movement", "Underwater", "Mounted", "Non-combat" (professions), or "Not counted" for the rest, instead of "Item effects outside score".

## 0.5.4 (2026-12-10): the recorder in eight files

- `ForeverProtLogger.lua` is split by its section banners into eight files that the .toc loads in the old order:
  `ForeverProtLogger.lua` (utilities and the compatibility layer), `Tooltips.lua` (tooltips and the copy popup),
  `Events.lua` (events and the clock), `Snapshots.lua` (snapshots and the bank), `Pulls.lua` (pull windows and
  threat samples), `Autolog.lua`, `Probe.lua` and `Commands.lua`. Every line moved unchanged. The module tables,
  `VERSION`, `SCHEMA_VERSION` and three helper functions reach the later files through the addon's private table
  (`ns.core`); each file keeps `DB` as its own local, and the login handler sets them all. SavedVariables, slash
  commands, events and globals are the same.
- The game loads a new file only at launch, so after installing this version restart the game instead of typing
  `/reload`.

## 0.5.3 (2026-12-10): less work out of combat

Measured with `tests/measure_scenarios.py` in the mock client, against 0.5.2: 60 s idle in town runs 59,800 Lua
lines instead of 78,700 and allocates 280 KB instead of 888 KB; a 60 s pull runs 225,100 lines instead of 237,900
and allocates 824 KB instead of 949 KB. These are mock counts, not frame time on the Forever client.

- The buff check keeps each buff's tooltip text by spell ID instead of reading every buff's tooltip every 5 seconds.
- The prep list reads the bags in one pass, kept until `BAG_UPDATE_DELAYED` or `PLAYER_EQUIPMENT_CHANGED`; either
  event also makes the next check read the list again.
- The prep list is built only in a dungeon or raid, so its bag and enchant reads don't run in the open world or a battleground.
- The attacker sampler's `OnUpdate` is set only during a pull.
- The bar look builds its 468 button names once, and refills its name-to-buttons map and the glow's tables in
  place.
- A pull's read log returns at once when a read has the status already logged.
- The panel's refresh reads the saved settings once.
- The pull description for debug output is built only with debug on.

## 0.5.2 (2026-12-10): the prep list is filled

### Prep list

- `FPLRotation.prep` lists what is missing before a pull, refreshed with the buff check and cleared in combat: Elixir of Holy Power, Greater Arcane Elixir once you are level 47, Well Fed food (the one of Baked Salmon and Lobster Stew you carry more of), and a Mystic Thick Armor Kit for each chest, legs, hands or feet item of item level 25 or more that lacks enchant 8489. Entries are sorted by value, best first; each has `kind`, `name`, `icon`, `count` in bags, `slot` and `slot_name` for kits, `value` in Stamina equivalents for the current pull size, and `known = false` when the addon can't tell whether the item is missing.
- Elixirs and food are valued with the profile's spell power weight. A kit's value comes from the score table: `build_item_scores.py` writes each profile's `kits`, the kit's worth on each slot net of the enchant it replaces, and the addon uses it only while that enchant is still on the item. A kit worth no more than the enchant it would replace isn't listed; an enchant the PC hasn't valued gives a line with `known = false`.
- The exporter knows the three consumable buffs (Holy Power 1310077, Greater Arcane Elixir 17539, Well Fed 1249520) as consumables, so a snapshot taken with one up still exports. Any Well Fed buff takes the food line off the list.
- The panel shows the list in a dungeon or raid, not in a battleground or arena.
- The exporter counts an enchant's spell power with its item when it checks the character's spell power, so a Mystic armor kit's +5 isn't left out as unexplained.
- Kit slot names come from the client's `INVTYPE_CHEST`, `INVTYPE_LEGS`, `INVTYPE_HAND` and `INVTYPE_FEET` strings.

### Chat wording

- Chat messages after the "FPL" prefix start in lower case and name the PC log parser instead of a script file. An unknown `/fpl` command points to `/fpl help` instead of printing it.

### Item tooltips and panel cost

- Item tooltips parse each item link once, and gear events no longer walk the talent tree. Staged talent changes still withhold scores after a gear event.
- The panel's change check makes no client call and skips the prep comparison during a pull.
- `tests/measure_scenarios.py` counts Lua lines and allocation for each scenario, timer callbacks included.

## 0.5.1 (2026-12-10): aura recommendations, prep reminders and the rotation panel

### Aura recommendations

- Out of combat the rotation display also glows the paladin aura the model values most for the pull size, when it isn't the one you run: Devotion Aura (its armor from your rank's tooltip), Retribution Aura, or a resistance aura where that school hits you. An aura another paladin already gives you is skipped. The PC side (`encounter_scores.aura_values`) gives each profile Retribution Aura's value and Devotion's value per point of armor, against no aura; the score report lists them.
- On the Zul'Farrak profiles at level 48: Retribution Aura is worth 18 (Gahz'rilla), 20 (1 attacker), 33 (2-4) and 36 (5+); Devotion's 505 armor would be about 12, 25, 22 and 22. So Devotion for single targets, Retribution for packs and Gahz'rilla.

### Prep reminders on the panel

- The panel can show the list; nothing fills `FPLRotation.prep` in this version.
- Out of combat in a dungeon, the panel lists the elixirs, food and armor kits that are missing, under a "Prep" label: "Elixir of Holy Power (2 in bags)", "Armor kit: legs (none in bags)", or "(check)" when it can't be told whether a kit is on. Lines with none in bags are grey. Entries with a value come first, best first; after 3 lines the rest become "+N more". It reads `FPLRotation.prep`, which the data side fills (PR 31). "Prep reminders in dungeons" on the settings page and `/fpl rotation prep` turn it off.

### Panel polish, third round

- In auto mode the panel's badge shows the attackers counted in the pull, for example "2-4 mobs (3)". A guess keeps its "?", and a pull size chosen by hand shows no count.
- `R.refresh` hands the panel one state table, filled in place, and only while the panel is up. It used to build a new one 10 times a second in a pull, and on each refresh with no rotation data. The badge count is part of the state only in auto mode, so a new count with a chosen pull size or a boss doesn't redraw. `tests/measure_cost.py --panel` measures with the panel loaded.
- `workflow/IN_GAME_CHECKS.md` is regrouped by panel, tooltips and settings, with plainer wording.

### Panel polish, second round

- The panel shows the aura the PC tables pick when it isn't the one up: "Aura: Devotion (now Retribution)", or "(none up)", with a gold dot. Nothing shows when that aura is already up or there's no aura table. Compact mode keeps the line. It reads `FPLRotation.aura`, filled by the aura recommendation (PR 31).
- "Match EllesmereUI style" (settings page, `/fpl rotation eui`, off by default): the panel's header, the next row's number and the aura note's dot take EllesmereUI's accent colour, and its text takes EllesmereUI's font. Without EllesmereUI nothing changes.
- `/fpl minimap [on|off]` shows or hides the minimap button, so every setting on the settings page also has a command.
- New tests: every .toc file loads and the commands, panel, tooltips and launcher run without a Lua error with no PC tables, empty ones, older formats and wrong types (`tests/test_load_order.py`); every settings control has a command and reads its default on a fresh install (`tests/test_settings_coverage.py`).
- First run: with no gear scores or rotation table from the PC, the settings page says so in one line at the top. The minimap button's tooltip already shows "no gear scores".
- A one-time chat line names `/fpl options` and the minimap button. Like the other automatic lines it shows only in debug mode, the first time you log in with debug on.

### Rotation panel and settings

- The rotation display is a dark panel (`RotationFrame.lua`): a pull size badge, the next ability with its icon, the priority list with icons and conditions, and the notes. The plain text display comes back if the panel raises an error.
- `/fpl rotation lock`, `scale` and `reset` lock, size and reset the panel. It keeps its top-left corner in place when it is dragged, rescaled, or its list changes length.
- Out of combat with no enemy targeted, the panel fades to 60% (`/fpl rotation fade` turns this off).
- A boss profile puts the boss's name in the panel header. The settings page's pull size list has only the pull sizes the installed data has. While the panel is up, the plain text fallback lines aren't formatted on each refresh.
- An icon the client hadn't loaded yet is read again on the next refreshes (up to 10), and a failed panel setup hides what it made.
- The panel's width follows its text (220 to 420 px): ability names are never cut, and a condition is cut only at 420. The top-left corner stays put when the width changes, and the text is measured again when the panel is shown and 3 s after login, for font replacers. A resize grip in the bottom-right corner (on mouseover, hidden when locked) sets a least width; `/fpl rotation width <n|auto>` and a Width slider do the same, and Reset position sets it back to Auto. Shorter conditions: "Judgement missing", "seal not yet judged", "second Judgement", "target under 20%".
- `/fpl rotation compact` hides the conditions and notes, and `/fpl rotation rows <3-8>` shows only the top abilities; both are on the settings page. Lines and positions snap to screen pixels where the client has PixelUtil, and a font without a shadow gets one.
- The panel's glow is gold or green to match the action bar glow, and follows a change of the action bar style at once. A guessed pull size badge is dimmer. Long ability names are cut with "..." before the condition.
- The next row is marked by a white name and a gold number as well as its green bar.
- Item tooltips show "FPL upgrade score" with the worn item and one one-decimal row per pull size (grey with the pull count under 3 pulls). Holding Shift while hovering shows the details (pressing Shift over an open tooltip doesn't redraw it: that could taint Blizzard's tooltip). "Estimate from stats only" shows without Shift. Comparison tooltips get no lines, and chat links and redraws show the block once.
- Equipped-item tooltips show "FPL item value / equipped" with the worn item's own value per pull size (whole numbers from 10, one decimal below). "Best upgrade" follows with the best scored bag or bank item for that slot per pull size ("+1.2 <name>") when there is one.
  - Shift adds the dungeon and combat level, the units, the item's caveats, and "No scored upgrade in your saved bags" when there is none. Rings and trinkets note that a bag candidate counts for the slot it scores best in.
  - The character pane's slot wins over a bag copy of the same item in the score table.
  - A table built before worn values shows "FPL upgrade score / equipped" with the best upgrade or "no upgrade found" per pull size.
  - The upgrade lookup is built once per slot from the score table.
- A settings page (Esc > Options > AddOns, `/fpl options`). It shows the addon version at the top and a description for each section, and has a Reset position button. After a `/fpl` command changes a setting, its control reads it again.
- A minimap button: left-click opens the settings, right-click shows or hides the rotation display. EllesmereUI's minimap groups it with the other addon buttons. Its tooltip has a status line: the pull size setting, where combat logging is on, and how old the gear scores' snapshot is.
- Key bindings (Esc > Options > Keybindings > AddOns): show or hide the rotation panel, open settings. `deploy.ps1` now copies every file the .toc lists, and `Bindings.xml`.
- `workflow/IN_GAME_CHECKS.md` lists what still needs a look in game.

### Resistances in the gear scores

- Fire, Nature, Frost, Shadow and Arcane resistance on items are now scored. The export splits the non-swing damage you took by school (`MAG_FIRE` and so on, shares of the model's non-swing damage) for each encounter, and reads your resistances from the snapshot (`RES_FIRE` and so on, buffs included). More resistance cuts its school's damage by the change in the average resisted, 0.75 x R / (5 x attacker level) [classic's formula, not yet checked on Forever]. A resistance gets a weight only in encounters where that school hit you; the tooltip's profiles carry 0 for the others.
- On the Zul'Farrak run of 9 Dec, Gahz'rilla's frost damage gives Frost resistance 0.41 Stamina per point; Fire resistance is worth about 0.06 in packs. Wailing Caverns' non-swing damage was all Nature.
- Each resistance comes from the client twice (`RESISTANCE<n>_NAME` and `ITEM_MOD_<SCHOOL>_RESISTANCE_SHORT`); only the first is counted. Holy resistance stays unscored and is named on the item.

- Magic damage logged in older gear is projected from the resistance worn then (FIGHT `LOG_RES_<S>`, from the snapshots in effect at the pulls) to today's. Resistance buffs (Shadow Protection, Mark of the Wild) come off the buff-independent character, by school. `build_item_scores.py` stops on an export from before resistances were read. A tooltip estimate counts a resistance once though the game lists it under two tokens.

## fpl_export.py in nine modules (2026-12-10)

- `pipeline/fpl_export.py` is split by its section banners into `fpl_common`, `fpl_sv`, `fpl_logs`, `fpl_items`, `fpl_buffs`, `fpl_char`, `fpl_fits`, `fpl_logvalues` and `fpl_sections`; `build`, `main` and the model diff stay in `fpl_export.py`, which re-exports every moved name, so `fpl_export.<name>` and the command line work as before. All 150 top-level statements are unchanged, and exports of snapshots 36 and 44 match byte for byte apart from the time they were written.

## Pipeline helper names and docstrings (2026-12-10)

- `fpl_export.num` is now `saved_num` and `parse_combatlog.num` is now `log_num`. The two read different inputs: saved data, where secret or missing values are strings and give None, and combat log fields, where empty and nil give 0. `fpl_export.load_constants` is `parse_combatlog.load_constants`, which takes an optional path.
- 66 docstrings in `fpl_export.py`, `parse_combatlog.py`, `rotation_report.py` and `build_item_scores.py`, and 18 in `fpl_refresh.py`, `level_gap_outcomes.py`, `reckoning_rate.py`, `rotation_theory.py`, `shieldsworn_respec.py` and `prescore_items.py`.
- `rotation_report.pct` is now `change_text`, `threat_join.select` is now `threat_pulls` and `parse_combatlog.select` is now `select_pulls`.

## Background refresh keeps going after errors (2026-12-10)

- A refresh that fails with an error (for example, reading the save file while the game rewrites it) is tried again on the next two checks before the watcher waits for the next save. A step that runs longer than 15 minutes is stopped and the refresh is retried like one that raised. A newer save gets its own two retries. A step writes its `--out` file beside the real one and replaces it only when it succeeds, so a failed or stopped step keeps the last good export. Whether the tables changed is judged against the copies installed in the game, not against `inputs/`, so a failed install is tried again on the next refresh instead of reading as unchanged. A damaged `state.json`, a save file that disappears for a moment, or a status file that can't be written no longer stops the watcher.

## Import paths in two modules (2026-12-10)

- `pipeline/_paths.py` and `tests/checkout_paths.py` put the same checkout's `pipeline/` and `model/` (and for the tests, `tests/`) first on the import path. They replace the `sys.path.insert` lines in scripts, the model and tests, along with the imports, path variables and `noqa: E402` marks only those lines needed. Nothing needs installing, and each worktree imports its own code from the shared venv.
- `pipeline/`, `model/` and `tests/` have an `__init__.py` that imports the path module, so `python -m pipeline.x` and `python -m unittest tests.test_x` work from the repository root.
- `tests/test_import_paths.py` fails when pipeline or model modules load from another checkout.

## Gear model fixes from the model review (2026-12-10)

- Seal of Fury's absorb counts every seal hit the absorb rate was measured on: Reckoning swings and crits too (7.0 to 8.3 absorbed per second in the default single-target run).
- Non-swing damage is the damage that landed in the logs, so Improved Righteous Fury no longer reduces it a second time.
- With too little mana for all of Holy Shield and the seal, both run for the share the mana pays for, and the absorb with them. Holy Strike, Judgement and Consecration share what is left by threat per mana (Holy Strike's Iron Creed bonus included).
- A trinket's use effect is an amount per pull, spread over each pull's own length: worth more in short pulls.
- `--gear` no longer suggests a second copy of a unique item.
- White swings take glancing blows and crits as shares of all swings (one attack table), not of the landed ones.
- The incoming table puts block before crit, as in Classic: at high block, block pushes crits off the table. Dodge, parry, block and miss stay at 0 or above against enemies far above you.
- Armor's constant follows the attacker's level above 60 (7,285 at 63).
- Formula mode: the sheet's expertise takes off enemy dodge and parry; Judgement's crit can sit below 0 until a gear change is added.
- Rotation: a spellbook entry without a mana cost or cooldown (a slimmed snapshot) takes the export's or the model's value instead of 0, which had let Holy Strike be cast every GCD for free.
- Rotation: in a described fight (`rotation_theory.py`) your white swings refresh Judgement of the Crusader, as in the logs, so it no longer runs out mid-fight. Holy Shield's blocks carry Seal of Fury's damage on the Reckoning swings they bring. Prevented damage stops at the damage that came in.
- `rotation_theory.py --set LEVEL=N` above the export's level names the ranks the saved spellbook lacks (it models them at the highest saved rank).
- The default weights moved (tests/fixtures/model_default_output.txt): crit and spell crit rose most, through the larger absorb; the single-target run has little net damage left, so its survival weights move furthest.

## Pre-scores for levels 45 to 52, consumables and enchants (2026-12-10)

- `config/candidates/levels_45_52.yaml`: 22 tank items with Forever stats from Wowhead (weapons, Blacksmithing Warder's pieces, BRD and Sunken Temple drops, Stockade Pauldrons). At level 48 on the Zul'Farrak profiles: Crest of Supremacy +28 to +67, Stockade Pauldrons +17 to +25, Foreman's Head Protector +16 to +27, Warder's Sabatons +13 to +21, Arbiter's Blade +8 to +12 (0 on one attacker). Flurry Axe without its proc is -8 to -15; it matches Arbiter's Blade when its extra attack procs on about 7% of swings on one attacker, 14% on Gahz'rilla, 27% on 2-4 attackers and over 30% on 5 or more.
- `prescore_items.py` also values consumables and enchants listed under `enhancements:` with each profile's stat weights. An armor kit is valued net of the enchant it replaces on each slot, and not on an empty slot. At level 48 a Mystic Thick Armor Kit is worth +4 to +5 on your unenchanted legs and +2 to +3 on hands and feet over their Strength and Agility enchants, and about nothing on the chest over its +2 all stats.
- The model takes an `Extra attack chance` swap stat (extra attacks per regular swing, each with Seal of Fury's damage and absorb) for items such as Flurry Axe and Ironfoe.

## Redoubt procs on every swing (2026-12-10)

- The logs show Redoubt's 10% chance on every melee swing at you, including misses, dodges, parries and full blocks (about 10% each over 6,000 swings), not only on hits that land. The simulator now rolls it on every swing (`TALENTS.REDOUBT_ANY_SWING`, default True). Redoubt is up more often, so block value and avoidance weigh a little more: in the default output Dodge and Parry go from 3.61 to 4.17 and Block value from 2.16 to 2.29 per point, in Stamina equivalents. `scripts/redoubt_rate.py` measures the proc chance by attack type.

## Rotation from game formulas (2026-12-10)

- `model/ability_formulas.py` derives each ability's per-hit damage from its rank's tooltip less the spell power coefficient times the tooltip's spell power, and the miss, dodge, parry and glancing chances from the level difference (Classic formulas, Forever's single hit stat). Righteous Fury multiplies (x1.8 x1.9 on Holy). Lower Consecration ranks keep the full coefficient.
- `scripts/rotation_theory.py` searches the best priority for a described fight (enemy level, count, pull length, starting mana) with those values, and tries each lower Consecration rank in place of the highest. `--check` compares them with an export's log values. `rotation_report.py --formulas` uses them for recorded pulls.
- Checked on the 9 December exports: Seal of Fury, Judgement, Consecration and Holy Shield bases are within 0.1-3.7% of the logs' (Wailing Caverns, 25 pulls; Zul'Farrak, 17). The best order is the same with formula and log values, and the modeled threat per second differs by 2.5% and 0.1%.
- Three terms no tooltip shows are fitted to the logs: Holy Strike's Holy part gains 0.054 per spell power above its tooltip slope (83 hits), Retribution Aura 0.056 per spell power (its tooltip shows none), and Judgement crits 6.6 points below the sheet's crit (fits 26.2%, 4.8% and 4.9% in three logs). Judgement's miss chance is the melee miss less hit.
- `rotation_theory.py` reports damage taken per second beside threat, and `--min-prevention` keeps the order's prevented damage near the best. `build_item_scores.py --formulas` scores gear with the formula values; on the Zul'Farrak export the weights stay within about 10% of the log-based ones (Spell power +6%, Intellect +8%, Strength -10%).
- `rotation_theory.py --shieldsworn` compares each fight with Forever's Shieldsworn talent (from the talent's text in the saved talents; Chris's snapshot has it at rank 0 of 1). Each landed strike returns Shield Specialization's full 4% of maximum mana, since the text says the strike triggers it without its cooldown. In Zul'Farrak it adds 40% threat against 1 enemy and 29% against 4; in Wailing Caverns 18% and 10%. Its spell blocking isn't modeled.
- `rotation_theory.py --set LEVEL=N` gives the abilities, ranks and mana costs of a level-N character; other stats still come from the export unless set.
- `shieldsworn_respec.py` simulates every respec into Shieldsworn from a 27/12 build (Pursuit of Justice and two of Benediction, Improved Judgement and Conviction out; Shieldsworn and three of Iron Creed, Toughness and Anticipation in). On the Zul'Farrak export every one beats the current build by 35-44% threat on 1 enemy and 24-31% on 4, and takes 2-22% less damage. The best: Iron Creed to 3/3 plus one Anticipation, dropping a Benediction and an Improved Judgement rank. Taking Iron Creed to 3/3 matters most; among those builds the other choices move threat by up to 4 points. If the strike's refund shares the blocks' 3 s cooldown (`--shared-cooldown`), the gains are 27-36% and 12-18%. The script stops unless the snapshot has the 0/27/12 build it starts from.
- `--set LEVEL=N` leaves Seal of the Crusader out below the export's level (its ranks aren't parsed); passive talents stay the export's.
- The gear model no longer stops on enemies far below your level: block fills what avoidance and crits leave of the attack table. Gear scores for the Wailing Caverns export now build for 3 of its 8 profiles instead of stopping; the other 5 are left out because Seal of Fury's absorbs cover all modeled damage. Rotation calibration runs in that case too (`threat_only`). Zul'Farrak's gear scores are unchanged.

## Background refresh (2026-12-10)

- `fpl_refresh.py` reruns the export, gear scores and rotation comparison for the latest dungeon run and installs the two generated tables in the game; `--watch` does it after each save, and `install-refresh-task.ps1` starts the watcher at Windows logon. It installs only changed tables and never the addon's code.
- The 5-piece set proc Ogre Dominance (Stamina per stack) is a "proc" buff: counted per stack and taken off the buff-independent character, since the set bonus's average is valued already. It stopped the export before.

## Pre-scoring items you don't have yet (2026-12-10)

- `scripts/prescore_items.py` scores a list of items (`scripts/candidates/*.yaml`: name, slot, stats in the model's names) against your gear and an export's encounter profiles, as if they were in your bags. `scripts/candidates/alcaz_prison.yaml` lists the Alcaz Prison drops and quest rewards with their Forever stats. The Girdle of Extracted Answers' damage on block counts as Mithril Spike damage per proc; conditional and use effects are listed as not counted.

- Sayge's Dark Fortune of Armor (Darkmoon Faire, +10% armor) is a world buff: the buff-independent character's armor is divided by 1.1. It stopped the export before.

## 0.5.0 (2026-12-10): rotation display in game

- `Rotation.lua` shows the rotation comparison's shared priority for the pull size in a movable frame, with the model's condition for each ability, and marks the ability to use next from the player's own casts. `rotation_report.py --addon-data` writes the table (`RotationData.lua`), and `deploy.ps1` installs it. `/fpl rotation` shows or hides it, picks the pull size and prints what the last pull let it read.
- The display reads the spellbook in game at login, level-up, a new spell and a talent change: each order holds the abilities known now, with their rank, cooldown and duration from the game. Without a PC table it uses the orders built into `Rotation.lua`. A new ability that damages enemies is named until the PC model ranks it.
- Lighter on the CPU: the rotation display refreshes once a second out of combat and writes a line only when it changes; the action bars, auras and nameplates are read again on their events (or every 5 s) instead of on every refresh; the probe's own events are registered only in debug mode. In the mock, out of combat the module's Lua work per minute drops about 90% and in combat about 60%; `tests/measure_cost.py` measures it.
- Each pull keeps the built-in damage meter's totals for the fight (`meter`: seconds, and damage done, damage taken, healing done and absorbs, each with the total and your own amount), read half a second after combat ends. A fallback for fights without a combat log; the meter's amounts are secret during combat.
- The addon is quiet in chat outside debug mode: the login line, automatic snapshot lines, combat logging on/off and the instance reminder print only with `/fpl debug on`. The out-of-combat API test runs on its own after each login, and the in-combat one 3 s into each pull; the damage meter's sessions are tried with each session and meter type.
- Out of combat the rotation doesn't glow; Righteous Fury and the best blessing (Kings, Might or Wisdom by the gear score's stat weights, skipping a type someone else gave you and Kings under a camp's all-stats buff) glow when missing or under 5 minutes.
- The next ability's action bar buttons get a green outline (default bars, Bartender4, ElvUI). The target counts as one attacker when it has you on its threat table, so a single enemy picks the 1-attacker order with enemy nameplates hidden.
- In the mock client the next-ability mark gives the same casts as `rotation_search.run_priority` over a 30-second fight. On Forever, whether spell IDs, cooldowns and nameplate threat are readable in combat is still unknown; the display saves what each pull could read in `FPLRotationDB`.

- Fixes: a pull keeps the damage meter's totals only when the meter's fight matches it; the Judgement debuff counts on the mob it was judged on; a seal outside the rotation replaces the one recorded; `ENCOUNTER_START` before combat keeps the boss order; attackers are counted with the display hidden; a spell learned just before combat shows after it; a secret `IsInInstance` answer is never saved; `fpl_export` reads the SavedVariables file whichever table comes first.

## Smaller saved file (2026-12-10)

- Snapshots store a spellbook, talents, gear or bags section once when the next snapshot's is exactly the same: the older one holds `{same_as = <newer id>}`. Existing files are converted once at login. Nothing is lost: `fpl_export.load_sv` fills the sections back in for every PC script. Phiir's file went from 4.2 MB to 3.0 MB.

- The SavedVariables schema is now 3, so an older addon that doesn't know shared sections leaves the file alone instead of misreading it. A file converted while you were in combat is converted after combat. Sections are compared exactly (before, numbers were compared to ten digits).

## Worn item values in the score table (2026-12-10)

- The score table now holds each worn item's own value per encounter profile (`equipped[slot].scores[i] = {value, caveats}`): what you would lose by taking the item off and leaving the slot empty, in Stamina equivalents. It counts the item's stats, enchant, trinket use effect and the scored set bonuses it holds up, so each set piece's value includes the whole bonus and set pieces don't add up. It also counts a shield's armor, block value and Mithril Spike. A weapon's damage and speed and a shield's block chance and Holy Shield are not counted, because the model always has a weapon and a shield on; their caveats say so. A worn item with hit says its value assumes you are right at the hit cap. The readable report has a new "Worn items" table. The equipped-item tooltip shows them.

## 0.4.1 (2026-12-10): out-of-date score table in tooltips

- A bag or bank item that isn't in the score table now says why in plain words. If a snapshot or bank scan saved after the table was built holds the item, the tooltip says the table is out of date: type `/reload`, rebuild the scores on your PC, then `/reload` again. An approximate estimate for such an item carries the same line. An item no saved scan holds says to put it in your bags, type `/fpl snapshot` and `/reload`, then rebuild. An item in the table's own scan that the build skipped gets neither line. Before, every such item said "Save the item in your bags and refresh scores", also when it was already in the bags.
- The score table records the time of the bank scan it read (`bank_time`). A table built before this change compares only snapshots.
- The changed-character line names what changed (level, gear or talents) and the same rebuild steps.

## Trinket use effects in the gear scores (2026-12-09)

- The gear scores count a trinket's use effect when `constants.yaml` lists it (`use_effects`: health and mana per use, cooldown). A use counts once per cooldown of dungeon time, spread over the pulls: min(1, `PULL_INTERVAL` / cooldown) uses per pull, its health as healing per second against the damage you take and its mana as MP5. `PULL_INTERVAL` is a new export value, the mean time from one pull's start to the next in the same log, gaps capped at 600 s (`export.pull_gap_cap_s`); 71.4 s over the Zul'Farrak pulls of 9 December.
- Satchel of Potions is listed with 80 health and 188 mana per use, read from Phiir's 62 uses in the logs of 20 Nov - 9 Dec. With it, swapping Satchel of Potions for Mithril Insignia scores -0.6 to +0.5 in the Zul'Farrak profiles (it was +1.3 to +2.6 with the Satchel at zero), so Mithril Insignia's best slot is Dog Whistle's (+1.3 to +2.6).
- The score table marks such an item "Use effect averaged over pulls", and keeps it out of the tooltip's approximate estimates.

## Rotation comparison with a slimmed reference snapshot (2026-12-09)

- `rotation_report.py` and `build_item_scores.py` check an existing export against its saved snapshot. They now restore a slimmed snapshot from the text archive first and accept it when every equipped item has its tooltip back (`pick_snapshot(..., restored=True)`). Exports still refuse slimmed snapshots.
- A slimmed item keeps its item string, which now stands in for the removed link in the item record.
- The Zul'Farrak rotation comparison runs again with snapshot #2 slimmed. Its results match the earlier report within 0.4 percentage points; the mana-matched order now puts Holy Shield before Holy Strike.

## Slimmed snapshots read back from the text archive (2026-12-09)

- The exporter gives a slimmed snapshot back its equipped item tooltips and its spellbook from the addon's text archive (`DB.texts`), so pulls taken under it keep their weapon, set bonuses and spell ranks, and its spell tooltips count in the tooltip coefficients again (`restore_slimmed`). A text comes back when exactly one archived text for that item or spell covers the snapshot (first seen at or before it, last seen at or after it), or, once the archive has reached `settings.keep_texts`, when it was first or last seen at that snapshot. The spellbook is inferred from the spells with a covering text; a talent spell also needs the snapshot's ranked talents to name it. The snapshot stays slimmed: `--snapshot` still stops on it, and its spell costs, cooldowns, aura and talent texts and the weapon's temporary enchant (a volatile tooltip line) stay unknown.
- Checked on the SavedVariables of 9 December 21:12: every archived text attributed to snapshots #2 to #4 matched the snapshot's own tooltip (309 spells, 51 items). With #1 and #2 slimmed by the addon and the newer snapshots dropped, `--snapshot 15` over the Zul'Farrak window gives the same values as the export made at 21:03 with them whole; only the notes and the main-hand enchant at pull start (now unverified) differ. With #1 to #6 slimmed in memory, the `--snapshot 13` and default exports give the same values.
- `--list-snapshots` says what the archive gives back for a slimmed snapshot, and `checks.slimmed_snapshots` lists it per snapshot.

## Rallying Cry of the Dragonslayer (2026-12-09)

- The exporter reads Forever's Rallying Cry of the Dragonslayer tooltip ("Increases critical chance of all spells and attacks by 10%, increases Attack Power by 140, and increases spell damage and healing by up to 80") as 10% crit, 140 attack power and 80 spell power. Before, it read nothing from that wording and stopped on every snapshot taken under the buff (#16 to #21 of 9 December). "increases Attack Power by" in lower case now reads as attack power.

## Exporter checks (2026-12-09)

- The exporter stops on a snapshot that lists no aura while its stats show buffs: an attack speed faster than the main-hand weapon's, or the same stats as another snapshot at that level that listed buffs, your own Blessing of Kings included, whose effects show in the recorded stats (not resistances, periodic mana or an oil on the snapshot's own weapon). Snapshot #12 of 9 December was exported as buff-free with Warchief's Blessing and Arcane Intellect in its health, Intellect, mana, mana regeneration and attack speed, and with `KINGS` 1.0 although #11, with the same stats, had your own Blessing of Kings. `--list-snapshots` marks such snapshots. A snapshot with the same stats that also lists a buff constants.yaml doesn't have counts through the buffs it lists that are known. A snapshot whose stats no other snapshot shares isn't checked this way, so your own Blessing of Kings left unlisted on such a snapshot still goes unseen. A rating or hit bonus stored as `<secret>` no longer stops the export: the rating comes from constants.yaml, and the recorded hit has no value, with a note. The attack-speed comparison with the weapon now runs on every export, not only after a haste buff is removed.
- The export file holds no `NaN`, which strict JSON parsers reject. The parser's crit rate for an ability that never landed (Hammer of Justice on the Zul'Farrak run: one cast, immune) is written as null. A crit or miss rate without a denominator keeps the model's value.
- A pull that started before the first complete snapshot has no weapon, set bonuses or snapshot spell ranks (since 2d239d2), so its Holy Strike hits leave `HSTRIKE_BASE`. The note now counts them: 3 hits of the first Zul'Farrak pull. `--list-snapshots` counts such pulls on a line of their own. The README quotes the current Holy Strike log fit, 0.123 ± 0.092.
- The README says that `per_pull` holds every selected addon pull (since da6b468). A pull the logs don't have carries a `skip` reason, with `log`, `index`, `start_mana` and `n_attackers` null. The default export of 9 December has 83 rows: 5 matched, 7 turned down, 70 with logging off and 1 not in the logs. `model_modes.py`, `build_item_scores.py` and `rotation_report.py` skip these rows.
- `--gear` lists an off-hand item that isn't a shield as not scored. It had scored one against the worn shield by its stats alone, keeping the shield's block chance, Holy Shield and Mithril Spike in the model (a test orb with +10 Stamina scored −100.5). Encounter scores already skipped such items. A shield over a worn off-hand item that isn't a shield, or into an empty off hand, is listed as not scored too ("no shield worn to compare with"), as encounter scores already did.
- The snapshot conversions (health per Stamina, crit per Agility and the others) are fitted to the changes between consecutive snapshots. A change with the stat unchanged is named in the note, and the changes next to it are left out. Melee crit rose 0.16% at Agility 66 between snapshots #12 and #13, and the fit over every snapshot had put it on Agility: `AGI_PER_CRIT` fell from 15.823 to 13.872 as snapshots were added. It is 15.823 again. The other conversions keep their values. This replaces the rule that left out conflicting Stamina anchors (3b7cd22). A return to a stat value seen since the last step, with a different result, is also a step, and the changes over its span are left out. A conversion whose changes are all next to steps keeps its constants.yaml value with a note naming them; one whose stat never changed says it needs two values. A snapshot that repeats an earlier state keeps its place in the changes. A snapshot that lists no aura while its stats show buffs is left out of the fits, as one with an unknown buff already was, and the notes name both: #12's unlisted Warchief's Blessing (300 health) had looked like two health steps, and beside #6 alone it gave 5 health per Stamina. The 9 December exports keep their values; their notes name #12. In smaller sets of snapshots, leaving #12 out can leave a conversion too few values, and it then keeps its constants.yaml value with the note (Holy crit per Intellect 54 where #12 had measured 48.077, for example); Spirit regeneration and its intercept do the same.
- An item's resistance lines (`+7 Fire Resistance`, and also a negative one or `+5 to All Resistances`) are listed with its effects outside the score, as the README promises. Their stat tokens were ignored without a note, so swapping out the Desert Ziggurat Drape lost 14 resistance unseen. Scores are unchanged; `--gear` now shows "lost effects outside the score: +7 Fire Resistance; +7 Nature Resistance" for a cloak swap, and the tooltip scores carry the caveat once they are rebuilt.
- The exporter, and the score builder through it, stops on a snapshot the addon has slimmed. The addon keeps whole only the newest 20 snapshots, and a slimmed one has no spellbook, item tooltips or talent descriptions: exported anyway, it read as untalented (Improved Righteous Fury 0, Shield Specialization 1.0, shield block value 0) with no warning. It also stops when the newest complete snapshot is slimmed, which happens when 20 incomplete snapshots follow it. `--list-snapshots` marks slimmed snapshots. Pulls taken while a slimmed snapshot was in effect lose their weapon and spell ranks; the hits they leave out of Holy Strike's base and the rank-checked damage values are now counted with their reason (no snapshot for the pull, a slimmed snapshot, no attack power reading, cast at another rank), and the export names the slimmed snapshots, in its printout and in `checks.slimmed_snapshots`, instead of offering `--snapshot` for one. Their spell tooltips are gone, so the tooltip coefficients, damage bases and level shifts use only the other snapshots. None of the 15 saved snapshots is slimmed yet.

## Threat samples beside the log (2026-12-09)

- `threat_join.py` matches each target marker to the log by NPC ID. Forever's `UnitGUID` for a mob differs from the log's GUID except in the unit type, map and NPC ID, so before this no marker of the 13 Durotar pulls matched and nothing was attributed to a target.
- Readings pair up by mob across target changes, and a mob's first reading counts from 0 at the pull's start. That interval enters the fits only after exactly one event on the mob and a reading off 0. Intervals marked late, which start from a reading still at 0 after damage or from a first reading that came after more than one event on the mob, stay out of the fits and the time-shift scan, as do intervals in which the target died or had died. The printout notes late rows, and the CSV has a `late` column. The first target's window reaches 1 s before the pull for openers.
- Consecration and Holy Shield casts without a target no longer exclude an interval (`threat_join.no_threat_casts`, measured on pull #95). A refresh of Righteous Fury or Salvation no longer counts as a change. A cached start-buff read is replayed from when it was made, and a log restart after the read leaves the state unknown. Only that replay reads log lines from before the pull: target matching, the intervals, the logging-off check and the time-shift scan use the pull's own lines, so mobs of earlier pulls aren't candidates for its markers.
- The time-shift scan says that only intervals without a change can rule a shift out, instead of printing `nan%`. The Durotar readings, white swings ×1.80 and Holy damage ×3.42, are in the README and the export's `RF` note; the model's choice is unchanged.

## Effects on the target (2026-12-09)

- The exporter leaves hits on a mob under a damage-changing aura out of each ability's per-hit values (mean damage and the fit on spell power). Twilight Lieutenants in Krol'dok Stronghold cast Shield Wall on themselves, and hits on them during it deal a quarter of the log's base figure. Warrior mobs in Defensive Stance take 0.90 of it. `constants.yaml` (`target_effects`) lists Shield Wall, Defensive Stance, Berserker Stance (provisional), Curse of the Elements, and Judgement of the Crusader from any caster (before, only your own). Any other non-crit hit further from its base than rounding is also left out, with the auras on that mob reported in `checks.target_effects`. Killing blows count under the auras the log removes just before them. Over the 20 logs of 7 Nov – 9 Dec, 6,469 hits leave the per-hit values, 5,147 of them under Defensive Stance, and no hit away from its base is left unexplained. The exports of the recorded Zul'Farrak and later pulls are unchanged. Crit multipliers and the other values from the parser's per-pull sums still count these hits.
- `scripts/target_effects.py` measures each aura's effect on your hits from the logs. [Effects on the target](docs/pc-tools.md#effects-on-the-target-target_effectspy)

## Local rotation model (2026-12-09)

- Replayed 277 recorded casts in 16 Zul'Farrak pulls. The local simulator now compares the recorded buttons with a shared encounter priority and with a timed search that keeps the recorded defensive requirement and utility casts.
- The search models separate Judgement cooldowns, Holy Shield charges, all three learned Consecration ranks, execute windows, incoming swings, incapacitation, spell costs, pre-pull state and conditional mana returns. The [rotation comparison](docs/pc-tools.md#rotation-comparison) includes commands for the original level-47 sheet and the current level-48 projection.
- The health-per-Stamina fit now omits a Stamina value when snapshots at that value disagree on health after known buffs are removed. The later level-48 recordings exposed a 300-health discrepancy at equal Stamina. The remaining measurements give 15 health per Stamina.

## 0.4.0 (2026-12-09)

- Bag and item-link tooltips display the best legal equipped-slot comparison for each encounter. The first local cache scores nine bag items for Gahz'rilla and three groups of non-boss pulls with one, 2–4 and 5+ attackers. The scores project the level-48 loadout into Zul'Farrak combat recorded at level 47.
- The model reruns each saved swap with the encounter's attack rate, damage mix, enemy stats, mana and durations. Tooltip comparisons check item variants, equipment, talents and character level. New plain-stat items can show approximate scores before a bag scan. Set thresholds, unknown effects and hit-cap assumptions are identified when they affect a comparison.
- The [score builder and install instructions](docs/user-guide.md#encounter-gear-scores) cover regeneration after a run. Personal score data stays on the local machine.

## 0.3.3 (2026-12-09)

- Automatic combat logging now covers outdoor, dungeon and raid combat by default. The previous SavedVariables contained five outdoor Tanaris pulls with logging off. `/fpl autolog instance` selects the earlier dungeon and raid behavior. An existing explicit off setting persists.
- The [project vision](docs/project-vision.md) describes the goal of a local character simulator with encounter-specific item tooltip scores and rotation optimization.

## 0.3.2 (2026-12-09)

- The addon records how long before combat it last read a cached buff list. Closing the bank before the delayed scan, or reading zero bank containers, preserves the last inventory.
- The exporter uses per-swing armor and aura observations to measure Improved Righteous Fury. It reconstructs main-hand oil changes from snapshot tooltips and native enchant events and retains native spell-power readings for older pulls.
- Stat weights use the recorded Holy crit chance. Consecration uses measured damage on targets beyond the first four when enough ticks are available.
- Gear scoring includes Krol'dok Resolve healing measured in the selected zone. Removing a set piece applies each known bonus at the actual piece threshold. The gear report labels projections that pair a newer character sheet with combat from a different level. [Zul'Farrak measurements](docs/validation/2026-12-08-to-11.md#zulfarrak-replay-on-9-december)

## 0.3.1 (2026-12-09)

- `/fpl threat` shows Righteous Fury, numeric threat samples, and observed losses of aggro on the current target. Pulls record Holy spell power at combat entry when readable. A cached reading includes its age. Missing starting buffs are marked unknown.
- `--combatant` reads boss stats, talents, and gear. The parser handles environmental damage to pets and keeps it out of pull metrics. All 19 archived logs parsed, covering 1,215 pulls and 173 player boss records. Default output on the 18 previously readable logs matched the prior version except for the generation timestamp.
- The exporter recognizes lower spell ranks and uses the same uncertainty to select, weight, and report a coefficient. On the 17 matched Zul'Farrak pulls the combined Seal of Fury coefficient changed from 0.0878 to 0.0834. Buff comparisons include the player's own stat buffs.
- `fpl_export.py --list-snapshots` lists the saved gear history and recorded pull counts. If the latest gear has no pulls, the exporter can suggest an eligible earlier snapshot. The exporter and threat analysis search both the active log folder and the configured Warcraft Logs archive.
- Matched boss pulls now compare the recorded boss stats with the selected character sheet. A rank-controlled check of boss swings puts the Improved Righteous Fury mitigation change between the 1 and 5 December runs. The sample counts and calculation are in [parser validation](docs/validation/2026-12-08-to-11.md#december-tuning-in-the-archived-logs).
- The threat fit separates Righteous Fury states and omits intervals with known Salvation or a change of either buff. Event lookup in the lag scan uses sorted timestamps. The data on disk still predates continuous sampling.
- Gear scores account for Mithril Spike changes, set thresholds at the current equipped count, and the miss rates in the inputs. Incomplete weapon comparisons are listed separately. Swap reruns compute only the Stamina weight needed to express the result. The model's no-argument output is unchanged.

## December class tuning (2026-12-09)

The class tuning announced for 4 and 7 Dec changed Righteous Fury's threat bonus (80%, was 33%), Seal of Fury, Judgement of Fury and Holy Shield damage (about 18% lower), Seal of Fury's absorb (100% of its damage, was 50%) and Improved Righteous Fury (4/8/12%, was 3/6/9%). The announcement didn't say which change came on which date.

- What the logs show: every measurable one was live by the 5 Dec log, before every log the model or the export uses. Hits on you landed at 0.884 of the armor formula with Righteous Fury up on 5, 6 and 8–9 Dec (12%). Holy Shield and Seal of Fury dealt the same per hit at the same spell power on 5 and 6 Dec, and within 2% on 8–9 Dec. Light's Fury shields were 0.93–1.0 of each Seal of Fury hit on 6 and 8–9 Dec. Nothing changed across 7 Dec, so the model's numbers stand. Righteous Fury's threat isn't in a combat log; its tooltip read +80% on 6 and 8–9 Dec.
- Patches in `constants.yaml` (`patches`, `model_logs_until`). A patch that lists keys bounds the export's default pull selection like a gear change. A `--since`/`--until` selection across one is reported, and the diff marks `P` the model's values measured before a patch changed them. Both tuning waves are on record; only the first lists keys.
- Righteous Fury's bonuses are model inputs (`RF_ALL` 0.80, `RF_HOLY` 0.90), read by the export from its tooltip. The model's default output is unchanged. At 33% the model's threat would be 19% lower, but no weight moves by more than 0.06 (expertise per 1%; Intellect 0.03): the weights count percentage changes in threat, so only the physical and Holy mix matters.
- Improved Righteous Fury from the logs (`checks.imp_rf`): the swings you took whole, against the armor formula, split by whether Righteous Fury was up at the pull's start (from the addon's buff list). Zul'Farrak: 0.888 with it (the tooltip says 12%), 0.989 without. The export also names pulls that started without Righteous Fury: #11–#17 in Zul'Farrak.
- Righteous Fury from threat samples (`threat_join.py`): threat per point of white-swing damage and of plain Holy damage (Seal of Fury, Consecration, Retribution Aura: `threat_join.rf_check` in `constants.yaml`), fitted together over the intervals in which only those touched the target, and set beside Righteous Fury's tooltip: the bonus to all threat, and whether the Holy bonus adds to it (Holy at 1.50 times physical with 80% and 90%) or multiplies it (1.90 times). It waits on 0.3.0 threat samples from a dungeon.
- Tests: patches in the selection and the diff, the tooltip, the check, the threat fit; 341 pass.

## Export and model fixes (2026-12-09)

Checking the export and the model against the Zul'Farrak data found these problems; each is fixed and tested.

- Pulls. A log pull shorter than 3 s, or covering less than a quarter of the addon's pull, no longer stands for it: pull #18 (28 s in combat) had matched a 0.023 s fragment, one swing as you mounted up, and counted as a full run in `--per-pull` and `--gear`. Such pulls are listed and kept in `per_pull` with a `skip` reason. With an older `--snapshot`, the default selection now ends at the next level-up or gear change.
- Start mana. A start reading more than 1 s old (a mob's swing opened the pull) gives way to the first reading in the pull: two Zul'Farrak pulls moved, 0.11 → 0.23 and 0.82 → 1.00.
- Spell power coefficients. The log fit and the tooltips' slope are combined when they agree within 2 standard errors; when they don't, the log fit is used. Retribution Aura's tooltip leaves spell power out (16 at 67 and at 83), which had set `C_RET` to 0; it is now 0.058 from the log. Seal of Fury, Judgement of Fury, Consecration and Holy Shield combine both.
- Ranks. Hits cast at another rank than the snapshot's are left out of an ability's damage values.
- `JUDGE_CD` counts every Judgement of Fury, Swift Judgement's too (84, against 72 Judgement casts): 8.8 s.
- Buffs. Another paladin's aura is taken off with the stats its tooltip names, and no longer counts as your Retribution Aura. A text naming two stats is read whole, and a tooltip-valued buff whose text holds a number the export doesn't read stops it. The table now has every rank of the common group buffs, blessings and Devotion Aura (Blood Pact and Battle Shout are read from their tooltips, since they grow with level). Oils and stones are read from the weapon's tooltip (`weapon_buffs`: Lesser Wizard Oil, +16 spell power, which explains Zul'Farrak's login reading of 83; Shadow Oil, whose Shadow Bolt procs now count in `CONST_DPS`).
- `KINGS` is the product of every stat multiplier (the camp's Fish Bowl too); the buff-independent override keeps only your own.
- Items. Only `Equip:` lines count as stats; `Use:` and `Chance on hit:` lines are listed as unscored. Set lines carry their piece count and stats, for the gear mode.
- Checks and sample sizes. `checks.char_vs_pulls` says how the snapshot's buffs differ from the pulls' and which snapshot the pulls were taken under. `n` counts what each value is taken over (attackers with a level, landed swings with a base, crits, spike hits), and per-hit samples count hostile mobs only.
- Filled now: `TALENTS.HSTRIKE_THREAT` from Iron Creed's tooltip (1.1), and the conversion factors the snapshots can't measure from `constants.yaml`. The remaining game numbers and thresholds in the code moved to `constants.yaml`.
- The model keeps its conversion factors in `ASSUMPTIONS` (`HP_PER_STA`, `AP_PER_STR`, `STR_PER_BV`, `ARMOR_PER_AGI`, `AGI_PER_CRIT`, `AGI_PER_DODGE`, `SPI_REGEN`, `REGEN_BASE`) and Iron Creed in `TALENTS.HSTRIKE_THREAT`, so `--inputs` can set them; with no arguments it prints exactly what it did before. `model()` takes `swaps` and reruns the model for each.
- `--gear` prices each swap with one rerun of the model instead of adding up weights. Lost hit is priced as if you were at the cap (an upper bound) and also shown without; enchants count on both items; a set bonus the item would turn on counts; rings and trinkets are tried against each one you wear; items within 0.05 are "about the same"; it lists items for slots it doesn't handle and says when the bank was last scanned. `--per-pull` leaves skipped pulls out and lists them. `--char recorded` is described as what it is: the snapshot's buffs.
- Tests: 327 pass.

## 0.3.0 (2026-12-09): threat samples; export and model modes

- Threat samples. During each pull the addon reads your threat on your target (`UnitDetailedThreatSituation`) when the game says a threat list changed (at most every 0.1 s) and at least once a second, and keeps the readings that differ from the last one kept, with a marker (GUID and level) at each target change. A hidden value or a failed call ends the sampling for that pull, and the pull says why (`stop`). At most 600 readings per pull; samples stay on the last 100 pulls. `/fpl threat on|off`; `/fpl` shows the last pull's count. Why: the one threat reading per pull (2 s in) didn't follow damage in Zul'Farrak, and the model's Righteous Fury choice depends on what threat does follow. Reading threat repeatedly through a pull is assumed until a run shows it.
- `/fpl export pulls` leaves the samples out (they can be long); the SavedVariables file has them.
- `scripts/threat_join.py`: each threat change beside what the log shows you did to that mob since the previous sample, the threat change per damage over intervals with a single ability, a time-shift scan, and CSV rows.
- `scripts/fpl_export.py` builds the model's CHAR (as recorded and buff-independent), FIGHT, TALENTS and ASSUMPTIONS from the latest snapshot and the logged pulls, every value with its source, sample size and standard error, and prints the differences from the model without editing it. It stops and lists any active buff that isn't in `constants.yaml`'s table.
- The model's modes (`model/model_modes.py`, through `forever_prot_weights_model.py`): `--inputs`, `--char buff-independent`, `--per-pull` (one run per recorded pull, weights averaged) and `--gear` (bag and bank items scored against what you wear). With no arguments the model prints exactly what it did before.
- Tests: 12 addon tests for the samples (the mock's `Mock.setThreat` gives varying, empty, hidden and failing returns), and tests for the exporter, the model's modes and the join.

## 0.2.1 (2026-12-09): what the first dungeon run showed

0.2.0 ran on the client through Zul'Farrak: 19 pulls, 3 snapshots, no errors, and pull windows that match the combat log. These changes follow from that run.

- Plural codes resolved. Tooltip text from `C_TooltipInfo` carries the game's plural codes unresolved (`1 |4hour:hrs;`, `56 |4minute:minutes; remaining`, `(1 |4Hr:Hr; Cooldown)`). Stored text now reads `1 hour`, `56 minutes remaining`, `(1 Hr Cooldown)`, as the game's own tooltip shows it: the singular only after exactly 1. Text stored by 0.2.0 keeps the codes.
- Combat logging state read with care. Right after a reload, `LoggingCombat()` didn't answer "on" at the first pull although the game was writing the log. What it answered wasn't kept: an unclear answer and a clean "off" both fit, and 0.2.1 now records it. An answer that isn't a clean on or off is now never acted on: the addon looks again up to 3 times, 5 s apart. A pull leaves `logging` out rather than store a wrong `false`. Logging is switched on only after two clean "off" answers 3 s apart, so other logging addons go first, and an unreadable answer after switching on is neither claimed nor reported as a failure. `/fpl` and `/fpl autolog` then say the state is unknown instead of "off".
- Pull check 2 s in. The buff read says what happened (`"nil"`, `"secret record"` or `"error: …"`) instead of `n/a`. Threat says `"no values"` when the call returns nothing. The restriction state is read per restriction type when the game has one `Enum` table of them (of several, the one whose name ends in `Type`), and left out otherwise; called without a type, both functions raise on Forever, which filled every 0.2.0 pull with two error strings. New: `diag.logging`, what `LoggingCombat()` answered at the start and 2 s in.
- Provenance: most of what 0.2.0 assumed is now confirmed on the client: the design doc lists it under "Confirmed by 0.2.0", and code comments and the README say so. Still assumed: switching logging on (other addons always had), the bank layout, a debuff's tooltip, `SetHyperlink`, the enchant-time and transmog strings. Your health is hidden on Forever even out of combat, also outside dungeons, so a snapshot's `health` is `"<secret>"` and `full_health` `"unknown"`.
- Probe: lists the `Enum` tables whose name contains `Restrict`. Its note said `|` shows doubled; the popup shows game text raw, with single `|`.
- Docs: what 0.2.0 found (README), the probe output in `docs/probe/probe-0.2.0.txt`, `UnitDefenseSkill` confirmed (234, 30 at level 47).
- Tests: the mock now hides the player's health even out of combat (`Mock.setHealth(n)` makes it readable), returns threat as plain values, raises on restriction calls without a type, and gives tooltip data with plural codes that only GameTooltip resolves (all as seen on the client). New `tests/test_client_findings.py`: 15 tests, 14 of which fail on 0.2.0. 203 tests pass.

## 0.2.0 (2026-12-09): snapshots, pull windows, export, autolog

- Character snapshots. Sheet stats, buffs with their caster, talents (through the trait API), the whole spellbook with tooltips, equipped items with item strings, stats and tooltips, and the gear and consumables in your bags. Taken 8 s after login, after a level-up, a gear, talent or spellbook change, and on `/fpl snapshot`. Never in combat (queued until combat ends, retries included). An unchanged snapshot is not stored; transmog and equipment-set lines, a weapon oil's time left and the vendor-refund timer don't count as changes. Missing item data is retried up to 3 times. The latest 20 snapshots are kept whole and 200 in all.
- Text archive: every distinct tooltip and description is kept once, with the first and last snapshot that had it, so trimming old snapshots loses no text.
- Bank scan when the bank is open.
- Pull windows: combat start and end to the millisecond (with the clock's error bound), buffs at the start and which of them you cast, target, deaths, and a check 2 s into each pull of which values the game hides in combat. Each new buff's name, description and tooltip are stored once. The last 300 pulls are kept (`/fpl keep`).
- Automatic combat logging in dungeons and raids (`/fpl autolog on|off`). It only switches off logging it switched on itself, and reminds you once if advanced logging is off.
- Commands: status, `snapshot [force]`, `pulls [n]`, `keep <n>`, `export [brief|pulls]` (JSON with no `|` characters), `reset [snapshots|pulls|all]` with a Yes/No dialog, `autolog`, `debug`.
- Debug only: `/fpl probe` and `/fpl probe cleu` need `/fpl debug on` first, like the new `/fpl errors`. The probe now also tries the APIs that 0.2.0 assumes, prints every rank field of one talent node, and reports the recorder's state. A refused `/fpl probe cleu` is saved like a capture, so `/fpl probe cleu stop` shows the refusal.
- SavedVariables schema 2. A schema-1 file is upgraded on login; debug mode and the last probe output are kept. A file from a newer version is never changed: that session records in memory only and says so.
- Errors in any part are logged (last 30) and reported once in chat, and never stop the other parts. No value the game hides is ever compared, stored or used as a key. Every code path that can run in combat was reviewed for this: a buff record the game hides makes the pull use the buffs seen before it, an unreadable spellbook line or slot marks the snapshot incomplete instead of silently shortening it, hidden event arguments are never compared or formatted, and no snapshot is taken while a pull is under way.
- Docs: the `UnitStat` and `UnitArmor` positions are labelled as the 12.x engine returns them (the "positive" value includes gear).
- Adds `tests/`: a Lua 5.1 mock of the Forever client, built from the probe output, and tests for the addon.

## Combat log parser (2026-12-08)

- Per-pull summaries now come from the game's combat log file rather than the addon, because Forever blocks the combat-log event for addons.
- Adds `scripts/parse_combatlog.py`. It reads `COMBAT_LOG_VERSION` 22 advanced logs, splits them into pulls (5 s gap), and writes schema-1 pull records to `inputs/`. `--summary` prints the model's LOG inputs: incoming attack table, block bonuses by Holy Shield and Redoubt with standard errors, swing rate and size, specials, white swings, per-ability crits, misses and spell-power fits, casts and costs, mana gains, regen, and `OUT5_FRAC`.
- Disarmed white swings are left out of the white-swing table; they had looked like glancing blows.
- Adds `docs/parser-validation.md`, a comparison against the doc's numbers for the 5 Dec and 6 Dec logs.
- `constants.yaml` now holds the character GUID, the log format notes, pull thresholds, and the aura and ability names.
- Adds a repo `.venv` and `requirements.txt` (slpp, PyYAML, numpy).

## 0.1.3 (2026-12-08): second probe round

- Fix: booleans printed as `<boolean>`; they now print as `true` or `false`.
- New probes:
  - Talents: new-style trait trees (`C_ClassTalents` and `C_Traits` configs, trees, nodes, ranked nodes), plus `C_SpecializationInfo`.
  - Tooltips: `C_TooltipInfo` for spells and items, the corrected `SetSpellBookItem` argument, and the spell tooltip text.
  - Restricted APIs:
    - whether `LoggingCombat` may be called (it is set to the state it already has, so nothing changes);
    - the `C_CombatLog`, `C_DamageMeter` and `C_RestrictedActions` namespaces;
    - `UnitPowerPercent`.
  - Searches: global function names containing Defense, Expertise, Talent, Threat, CombatLog, Logging, Secret or Rating, and the `Enum.BagIndex` values.
- Events: `LEARNED_SPELL_IN_TAB`, which doesn't exist on Forever, is replaced by trying `LEARNED_SPELL_IN_SKILL_LINE`, `COMBAT_RATING_UPDATE`, `UNIT_STATS`, `PLAYER_LEVEL_CHANGED` and `SKILL_LINES_CHANGED`.
- `stripMarkup` now removes the new `|cnIQ3:` colour code in item links.
- Compatibility-layer choices are now marked as confirmed on Forever, and the README records what the probe found.

## 0.1.2 (2026-12-08): hidden ("secret") values

- Fix: the probe crashed at `UnitPower(player,0)`, which returns a hidden ("secret") value on Forever even out of combat. Rounding it is not allowed and taints execution. The formatter now checks with `issecretvalue` first and shows `<secret>`, or `<secret:text>` if `tostring` is allowed.
- Each probe section now runs on its own, and so does each call's formatting, so one failure costs a single line or section instead of the whole probe.

## 0.1.1 (2026-12-08): blocked combat-log event

- Fix: `/reload` raised `ADDON_ACTION_FORBIDDEN` because the login loop registered `COMBAT_LOG_EVENT_UNFILTERED`, which the Forever client blocks for addons, as the 12.x retail engine does. That event is now tried only by `/fpl probe cleu`.
- The probe now records which call the client blocked: it listens for `ADDON_ACTION_FORBIDDEN` / `ADDON_ACTION_BLOCKED` and shows the call that was running. A blocked call doesn't raise a Lua error, so `pcall` alone missed it.
- The probe now also checks for `C_DamageMeter`, `issecretvalue` and `C_RestrictedActions`, the 12.x replacements and restrictions.
- Event handlers now run under `pcall`, so a failed combat sample can't break the addon.

## 0.1.0 (2026-12-08): API probe

- Adds `/fpl probe`, which reports for every API the later phases need whether it is missing, raises an error, or works, with sample return values (full return lists, nils included). It covers build info, stats, talents, the spellbook and its tooltips, items and bags, auras, combat and unit APIs, and event registration.
- Adds `/fpl probe cleu`, which captures sample combat-log events involving the player so the argument layout can be confirmed.
- Adds a compatibility layer (`API.*`) that picks one variant of each call at login. Every choice is assumed until the probe output confirms it.
- Adds a copy popup (ScrollFrame + EditBox) with a chat fallback. Probe output is also saved to SavedVariables.
