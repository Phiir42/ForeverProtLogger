# Project handoff

Use this file when another agent needs to resume unfinished work. Include the
objective, branch or worktree, commit, and any uncommitted paths. Record what
was checked, what remains open, and the next action. Link to the relevant
diff, issue, or project document. Remove the entry when the work is resolved.
See the [shared instructions](../AGENTS.md) for review and test conventions.

## Current state, 16 December 2026

`master` is the working branch at addon 0.5.121: branch from it and open pull requests against it.
`C:\CharacterExport` tracks `origin/master`, and `pipeline/fpl_service.py` there fast-forwards it every 5
minutes, runs the fast tests and deploys. Don't pull or deploy there by hand. Known gaps against the repository
standard are listed at the end of [docs/repo-standard.md](../docs/repo-standard.md).

### Upgrade scores against the item worn now (Claude Code, 07:40Z)

Branch `claude/compare-worn-now`, addon 0.5.124 (next free 0.5.125). `ItemScores.lua` `wornEstimate` prices a
worn item the table never scored from its stats (`C_TooltipInfo.GetInventoryItem`, `approximate(..., slot)`)
and subtracts it from candidate rows. Two-handers and items the estimate can't read keep the old "Compared with"
line. `build_item_scores.py --candidates` (passed by the refresh) scores `config/candidates/levels_48_60.yaml` into
`FPLGearScores.catalog` by item id, so listed items outside the bags get a full model score; this adds 395
hypothetical swaps per profile to the build (not timed on the PC yet; gear_plan.py scores the same list twice in
about 260 s). Mock tests `test_a_worn_item_outside_the_table_is_priced_from_its_stats`,
`test_a_listed_item_uses_the_pc_score_by_item_id` and the synthetic pipeline test; not yet seen in game.

### Repository standard and Chris's 16 December decisions (Claude Code, 06:40Z)

Done and merged: PRs 195, 198, 210, 213 (exporter, combat log parser and item effects split into library modules
with CLI-only scripts; every Python function under 100 lines except the rate model's `model`, `evaluate`,
`simulate` and `fpl_refresh.build_tables`; no file over 1,000 lines), 196 (Seal of the Crusader only on the boss,
once a pull, Chris's rule), 211 (`tests/test_replay_fixture.py` exports and replays 7 real pulls from an
anonymised 10-minute Maraudon log in `tests/fixtures/replay/`), 217 (version read from the TOC and checked by
`tests/test_version.py`; `model/tooltip_numbers.py`). Refactors were checked byte-identical on all 13 generated
tables (performance, item scores, rotation, advice, gear plan on Maraudon snapshot 216) and on
`pull_sim_report --validate --swing-check`.

Fourth independent review (master `81cb829`): 6.5/10, project file `bookkeeping/repo-review-4-2026-12-16.md`.
Chris answered two cards at 06:16Z:

1. "Keep 30, PC keeps the rest". PR 218 adds `pipeline/snapshot_archive.py`: the refresh reads its save copy
   through `snapshot_archive.load`, which keeps every snapshot in `inputs/auto/save-copy/snapshot-archive.json.xz`,
   and `fpl_sv.load_sv` adds archived snapshots older than the save's oldest. Draft PR 219 (addon 0.5.123) sets
   `keep_snapshots` to 30 and removes the mana recorder. Merge 219 only after 218 is installed by the service
   and `snapshot-archive.json.xz` exists on the PC holding about 200 snapshots; otherwise the older snapshots are
   lost. PR 221 takes 0.5.122. If another PR takes 0.5.123 first, renumber 219.
2. "Move them, then delete": move the remaining rate-model advice to the event simulator (`model/pull_sim.py`
   through `live_encounters`), each step with before and after tables in its PR, then delete the rate model's
   rotation code. Steps: the in-game seal table (`seal_planner`, `rotation_theory` seal grids), the boss opener
   when the event order has no Crusader (`rotation_data.event_opening`), the gear scores' stat weights
   (`forever_prot_weights_model` via `encounter_scores` and `model_modes`), then remove `rotation_search`,
   `rotation_theory` order code, `seal_planner` and the rate model. Not started.

Other open review items: 29 scripts are still imported as libraries (`SHARED_SCRIPTS` in
`tests/test_import_graph.py`, may only shrink); Lua functions over 100 lines (`ItemScores.lua` onItem about 390,
`RotationFrame.lua` V.render about 270, `RotationPanel.lua` R.refresh about 250) with no Lua length test;
onItem defines five closures per tooltip render; ruff does not select E501 (382 lines over 120); rotation files
publish globals (`FPLRotation`, `FPLRotationView`, `FPLShowGear`) where the logger files use `ns`; CHANGELOG.md
is over 1,000 lines with measurements in entries; this file still has entries from 10 to 15 December.

Gotchas: run `/tmp`-free checks on a refactor by comparing generated tables before and after (recipe in the
project memory, `repo-organization`); `tests/test_size_limits.py` and `SHARED_SCRIPTS` allow-lists may only
shrink; `fpl_refresh.py` is at 1,000 lines; the replay fixture test runs in a child process with
`TZ=EST5EDT` because the log's clock times and the addon's epochs agree only in the recording's time zone.

### Review items from 15 December

OpenAI Codex implemented and self-reviewed `8fb095c..c8e26f3` after Claude Code's work through 0.5.92, and
Claude Code reviewed it. The review found that the boss Hammer of Wrath check
decided on one seed: see [Hammer of Wrath after an objective change](../docs/validation/2026-12-15.md#hammer-of-wrath-after-an-objective-change-15-december-2026).
`hammer_check` now uses eight seed blocks and a paired standard error.
The next refresh removes Hammer of Wrath from the boss orders.
The 0.5.103 client performance changes were measured only in the Lua mock.

The full suite passed 1,952 tests without skips. Ruff and Luacheck passed.
Addon 0.5.103 and the tables from the 06:50 refresh matched the installation.
All four rotation consistency checks passed for level 50 snapshot 201.
The refresh included the per-item attack power correction in `5a0465e`.
Follow the [client checks](IN_GAME_CHECKS.md) after a reload.
Timing, memory and API counts were measured in the Lua mock. Check
`/fpl` against the trainer at level 50, then capture a fresh snapshot
after learning new ranks.

For review, check [elemental damage](../docs/validation/2026-12-15.md#elemental-swings-15-december-2026)
in `model/pull_sim.py` and [gear scores](../docs/validation/2026-12-15.md#boss-gear-scores-by-swing-school-15-december-2026)
in `model/forever_prot_weights_model.py`. The 1,216 historical replays use
recorded timing and casts. Check a new run before interpreting the remaining
error as predictive. Resistance, full absorbs, external shields, mana at
combat end and rank 4 Exorcism still need observations. The PC gear plan
lists situational upgrades separately. Its general ranking is unchanged
by the listing rule. See [excluding one copy](../docs/validation/2026-12-15.md#complete-sets-without-one-copy-15-december-2026)
for the meaning of the tooltip gains. A tiny modeled gain or a tied
alternative alone is insufficient to recommend selling a copy.

Review `pipeline/replay_defense.py` for [absorbed critical swings](../docs/validation/2026-12-15.md#fully-absorbed-critical-swings-15-december-2026)
and [party healing](../docs/validation/2026-12-15.md#effect-of-party-heal-timing-on-self-heals-15-december-2026).
Check the [weapon comparison](../docs/validation/2026-12-15.md#weapon-formula-without-observed-hit-sizes-15-december-2026)
in `pipeline/pull_sim_report.py` and [Crusader melee](../docs/validation/2026-12-15.md#crusader-melee-15-december-2026)
in `model/pull_sim.py`. The separate timed search still omits Crusader's
melee effects. Review [paired priority error](../docs/validation/2026-12-15.md#paired-priority-trials-15-december-2026)
in `pipeline/priority_comparison.py`. It measures simulation noise only.

For [older replays](../docs/validation/2026-12-15.md#reconstructed-weapon-timing-15-december-2026),
check the main-hand assignment in `pipeline/log_sheet_replays.py` at a swap
between bosses. The log-only estimate still assumes an attack power offset
of 209 outside the snapshot exporter. The next independent comparison
should test Holy Strike on each weapon and preserve the separate check
without fitted hit sizes. The split of `pipeline/parse_combatlog.py` into
the parser, `combatant_info.py` and `combat_summary.py` gave identical
pulls, boss records, statistics and formatted encounter text on 35 files
with 1,682 pulls and 241 encounters.

The [mana comparison through pull 565](../docs/validation/2026-12-15.md#affordability-through-pull-565-15-december-2026)
supersedes the initial sample through pull 404. Keep the reserve policy unchanged
until the cost of extra downranks has been compared over complete runs.
The [seal grids](../docs/validation/2026-12-15.md#single-target-seal-grids-by-enemy-15-december-2026)
affect only readable combat mana. Inspect the single-target hints separately
from precombat seal choices.

### Next capture

Run `.\.venv\Scripts\python.exe pipeline\pull_sim_report.py --validate --swing-check --weapon-check --inputs EXPORT`
with the new export. Compare normal rolls with known outcomes and record
the discrepancy by mechanic in [parser validation](../docs/parser-validation.md).
Keep current gear and order comparisons independent of observed outcomes.
Repeat the [large-pack check](../docs/validation/2026-12-14.md#large-pack-priority-14-december-2026)
on an at-level run.

## Open work

Each entry names the agent and date it was recorded; verify its open checks against the current checkout.

### Cleanse button colour (Claude Code, PR 221, 16 Dec)

The Cleanse cue (`Dispel.lua`) was removed in 0.5.121 at Chris's request: the client refuses addon writes to an
AuraContainer slot and its children while auras are secret, also when `IsForbidden` returns false and out of combat,
and its `HARMFUL|RAID` slot never showed. Chris relies on EllesmereUI's raid frames for who has the effect.
0.5.122 adds `CleanseOverlay.lua`: per-unit containers with `HARMFUL` + `includeDispelTypes` slots, sized and coloured
only in `initializeFrame`, over the Cleanse button. Mock-tested only. Next: after Chris's next dungeon save, read
`FPLRotationDB.workarounds.cleanse_overlay` (`container`, `slots`, `dressed`; expect "built", 15, 15) and his report
of the in-game check (IN_GAME_CHECKS 0.5.122). If the layer never shows or blocks clicks, turn the setting's default
off rather than write to the slots. Never call a method on a client aura slot or anything parented to it after its
creation callback.

### Boss seal table (Claude Code, 16 Dec)

The Single boss order and its checks come from the event simulator, which opens with Seal of the Crusader once and
only on the boss ([evidence](../docs/parser-validation.md#boss-order-on-the-event-simulator-16-december-2026)).
The in-game seal table, and the boss opener while the event order keeps Seal of the Crusader, still come from the
rate model (`seal_planner`). Next: design a seal table on the event simulator (the rate model's grid has 280 cells; one
event-simulator band takes about a minute).

### Swings from behind (Claude Code, PR 78, 11 Dec)

An enemy outside your front
180 degrees is never dodged, parried or blocked
([evidence](../docs/validation/2026-12-08-to-11.md#enemy-swings-from-behind-2026-12-11)). The parser places each swing
(`incoming_arc`), the export writes `FIGHT.BEHIND` and takes the block bonuses from the talent tooltips, the
model and `pull_sim.py` take the share from behind out of dodge, parry and block, and the built-in `HS_BLOCK`,
`REDOUBT` (0.30) and `SPIKE_PER_BLOCK` (1.11) are pooled again. Self-reviewed by Claude Code; no Codex review.
Checked: the parser on the 24 archived logs, run in a scratch copy on the PC; the suite on Linux. Not run: an
export, `build_item_scores.py` or `pull_sim_report.py --validate` on the PC's data with this branch. The next
refresh writes exports of schema 2; until then the model ignores a stored export's block fits
(`model_modes.all_swing_fit`). Open:
1. `pull_sim_report.py` gives every recorded pull the export's one `BEHIND`. Each pull's own share is in its
   `incoming_arc`; the simulator's validation tables predate the rule.
2. Holy Shield alone on 5 December adds 19.5 +/- 3.2 points from the front, 3 standard errors under 30. Not
   explained.
3. Settled 14 Dec: white swings, Holy Strike and Seal of Fury gain 0.04% crit per skill point of level gap
   ([parser validation](../docs/parser-validation.md), "Crit against lower-level enemies"); `pull_sim` applies
   it. The rate model has no enemy level and keeps the sheet's crit.
4. A direct in-game check of the rule is in [IN_GAME_CHECKS.md](IN_GAME_CHECKS.md), "Measurements that need
   play".

### Talent order and consumables (Claude Code, branch `claude/talent-consumable-advice`, 11 Dec)

`pipeline/talent_path.py`, `pipeline/consumables.py`, `pipeline/auction_prices.py` and `config/consumables.yaml`;
[PC tools](../docs/tools/talents.md#talent-order-to-60-talent_pathpy) has the options. Run on snapshot #49 with the 9
December Zul'Farrak export: Iron Creed at 49 and 50, Toughness at 51, Shieldsworn at 52, Sanctified Judgement at
53 to 55, Sacred Arbiter at 56, Deflection at 57 to 60. Open: (1) `rotation_theory.rules_for` does not apply a
saved Shieldsworn (the spellbook's Holy Strike cooldown is the base one); `talent_path.build_rules` applies it
itself, and `rotation_report.py` will need the same once the talent is taken at 52. (2) Assumed, not measured:
Iron Creed's damage reduction at rank 3 (2% per rank measured at ranks 1 and 2,
`--iron-creed-reduction 5` is the other reading), Sanctified Judgement's second rank (interpolated), Vindication
(rough), and that Swift Judgement returns no mana. (3) The
prerequisite arrows between talents are not saved, so a talent that needs another first is not checked.
(4) Whether Elixir of Holy Power and Greater Arcane Elixir stack, and whether a scroll stacks with a party
member's buff of the same stat, are untested in game; the consumable groups follow Wowhead's elixir types.
(5) In the addon since 0.5.7 (branch `claude/talent-consumable-addon`): `pipeline/advice_data.py` writes
`AdviceData.lua`, `fpl_refresh.py` builds and installs it, the panel names the next planned talent while a point
is unspent, and the prep list takes its consumables from the table. The installed addon needs `tools\deploy.ps1`
and a game restart once to load the table. Mock-tested only; the
[in-game checks](IN_GAME_CHECKS.md) list what to look at. Left out: weapon oils and stones (no confirmed read of
the main hand's temporary enchant in the addon, and the export stops on an oil that isn't in `weapon_buffs`),
and Elixir of the Mongoose and Elixir of the Grizzly (the buff table has no melee-only crit key, so the export
stops on their buffs). The consumables' buff spell IDs are Wowhead's; none is confirmed in game yet.

### Rotation from game formulas (Claude Code, PR 11, 10 Dec; two Codex reviews)

`model/ability_formulas.py` and `pipeline/rotation_theory.py`; `rotation_report.py --formulas` is opt-in, so the
background refresh still uses the log values; `build_item_scores.py --formulas` is opt-in too. Two terms no
tooltip shows are fitted to the logs (`LOG_CALIBRATION`): Retribution Aura +0.056 per spell power, Judgement
crit 6.6 points below the sheet. Holy Strike's third term is gone: its weapon part counts attack power over a
2.4 s swing (`HSTRIKE_NORM_SPEED`), which accounts for it. Open: (1) why those two exist (a hidden
coefficient, a Forever change). Hypothesis: Judgement ignores Conviction: its offset (-6.6 +/- 1.4) brackets
Conviction's 6%, and Zul'Farrak's sheet 10.83 less 6 is the logged 4.8; (2) enemy dodge and parry are the Classic chance times 0.51 and 0.64, measured on 1,976 attacks 1-9 levels below
(`pipeline/level_gap_outcomes.py`); above your level they are unmeasured, and the logs' few glancing blows below
your level (1-4% at 5-7 below) are left out; Judgement miss fits the 9 December logs but not Krol'dok's 5.2%;
(3) the coordinator measured Consecration's coefficient as 0.042, the tooltip slope is 0.0406; (4) Retribution
Aura's rank levels (16, 26, 36, 46, 56) come from leveling guides. Switching `rotation_report.py` to formulas by
default changes one Wailing Caverns in-game order (1 attacker: Consecration moves ahead of Seal of Fury).
(5) `--shieldsworn` follows the talent's text in the saved talents (snapshot #41: rank 0 of 1); its spell blocking
isn't modeled (`shieldsworn_respec.py` prices the point cost; it assumes 5 points per talent row and Iron
Creed's damage reduction at 2% per rank, measured for rank 1), and whether a missed strike still procs is unknown; check in game whether the strike's Shield Specialization
refund ignores the blocks' 3 s cooldown (modeled: it does; `--shared-cooldown` is the low case). (6) Another
level: `--set LEVEL=30` gives that level's ranks, costs and abilities (`ability_formulas.LEARNED_LEVELS`,
talents by row); stats, passive talents and enemy swings stay the export's unless set; Seal of the Crusader is
left out below the export's level. Judgement's cost is the export's at every level. (7) Codex review of PR 11
(gpt-6.2-sol, 10 Dec): fixed spare hit lost in formula gear scoring, hit table probabilities above 100%, the
shared-cooldown refund counted per landed strike, `--set AP` not moving weapon damage, enemy keys in `--set`
ignored, no Holy Shield learned, Retribution Aura below level 16, Crusader on the Shieldsworn echo, Iron Creed
uptime past the pull's end, `--min-prevention` range. Kept: `threat_only=True` in the calibration (outputs
byte-identical; it only stops a survival error in fights where it doesn't matter). Open: `rotation_report.py
--formulas` still prices lower Consecration ranks from the logs (`rotation_ranks.consecration_ranks`).

### Slimmed snapshots

Merged (PR 3, with the rotation check in PR 7):
`restore_slimmed` gives slimmed snapshots their item tooltips and spellbook back from `DB.texts`. This goes beyond
the "safe" list recorded here before: spell tooltips come back too, under the same exactly-one-covering-text rule,
because the Zul'Farrak exports depend on #1 and #2's spell tooltips (with #1–#4 slimmed and nothing restored, 13
values of the `--snapshot 9` export changed, most through the tooltip coefficients). On the 9 December data every text attributed to #2–#4 matched the snapshot's own (309
spells, 51 items), and the exports with #1–#6 slimmed give the same values; the CHANGELOG has the checks. Still
inferred, not recorded: a slimmed snapshot's spellbook membership (a talent spell is kept only if its ranked
talents name it). Unknown after slimming: spell costs, cooldowns, aura and talent texts, and the weapon's temporary
enchant. The local-data tests read a pinned SavedVariables copy and skip on slimmed snapshots (PR 6). One still
fails on the live data: `RealUnreadAuras.test_snapshot_12_stops` expects two reasons for stopping on #12 and gets one.

### Queued login snapshot (Claude Code)

Pull #1 of 9 December ran from 02:04:51.8 to 02:05:18.5, and login
snapshot #1 is stamped 02:05:20, after the addon's 2 s deferral for combat. `fpl_export.snapshot_at` takes only a
snapshot from before a pull's start, so that pull has no weapon or set bonuses and no rank for the spells it didn't
cast (Holy Shield, Retribution Aura). Holy Strike's base leaves out its 3 hits, Retribution Aura's base its 6, and
the melee swing share the whole pull. Accepting a login snapshot taken within the deferral after the pull's end
would restore them
(review of `b2d2fb2..3b7cd22`, export-2; check of `a1b4ac8..be14061`, docs-7).

### Next dungeon recording

The SavedVariables of 9 December hold 24 pulls from 0.2.0, 70 Badlands pulls from
0.3.0 with threat samples but logging off, and 13 solo Durotar pulls from 0.4.0 with a matching log. On the
Durotar pulls `pipeline/threat_join.py` reads white swings at ×1.80 and Holy damage at ×3.42 from a few clean
intervals (the multiplying Righteous Fury reading), but its fit needs longer pulls. Check `/fpl autolog` and
`/fpl threat` before a dungeon run, then save the run with `/reload`. With the matching native log,
run `pipeline/threat_join.py --summary-only` to compare the two Righteous Fury predictions. Verify the observed target
aggro losses and whether the client exposes live Holy spell power at the start of an instance pull (the 13 Durotar
pulls read it live outdoors). Also cast on one mob while another is engaged and compare the engaged mob's
readings: `threat_join.py` counts such a cast as threat spread over every mob and leaves the interval out, which
hasn't been checked in game. [PC tools](../docs/tools/capture.md#threat-samples-beside-the-log-threat_joinpy) describes the
fields and the fit.

### Krol'dok spell power

In the 6 December log Holy spell power rose from
67 to 89 after Shadow Oil had expired. The later boss gear records show no
temporary weapon enchant. The source of the extra 22 points is still unknown.
Future exports pair the addon's Holy reading with the native log reading.

### Bank items and Ogre Dominance

Verify the bank item locations against the next scan. The PC report now lists saved bag and bank items.
Check [Ogre Dominance](../docs/validation/2026-12-14.md#ogre-dominance-triggers-14-december-2026)
on more at-level pulls before replacing the buildup estimate in gear scores.

### Values that still count hits under listed auras

`parse_combatlog.py` sums every hit, so its per-ability
summaries (`log_summary`) count hits on mobs under the auras listed in `constants.yaml` (`target_effects`):
Twilight Lieutenants under Shield Wall in Krol'dok take a quarter of the base, and warrior mobs in Defensive
Stance in the November logs take 0.90 of it. Over the 6 December log the Shield Wall hits lower Holy Shield's mean
hit from 96.11 to 94.75, Retribution Aura's from 17.18 to 16.87 and Seal of Fury's from 28.91 to 28.44. The
exporter's per-hit values (each ability's mean and spell power fit) leave them out (`target_effects` in
`constants.yaml`, `fpl_export.TargetAuras`). The export values it takes from the parser's per-pull sums don't: the
crit multipliers, `SPIKE_DMG` (the parser's Mithril Shield Spike mean hit; the exporter's own spike hits rise 2.3%
on the 6 December log without them), `CONST_DPS`, the Seal of Fury damage behind `ABSORB_EFF`, and `GLANCE_DMG`.
No addon pull so far was in such a fight. The parser could use the same list; Claude Code left
`parse_combatlog.py` to Codex.

### The model's log-fit defaults

`SOF_BASE`, `JOF_BASE`, `CONS_TICK`, `HSHIELD_DMG`, `RET_BASE` and
`SPIKE_DMG` came with the baseline model files (`0335fe1`) as fits to the 6 December Krol'dok log. The repository
doesn't record whether those fits used the damage dealt or the log's base figure. Over that log the exporter's
per-hit means rise 1.4–2.5% when the hits under listed auras are left out; the base figures don't include those
auras. A refit of that log without those hits would settle it.

### Provisional target effects

Berserker Stance (×1.10) rests on 11 Caverndeep Reavers in the 18 November log,
and Curse of the Elements 1311677 (×1.08) on 3 mobs in the 6 December log; 1311676 measures 1.06 on 48 mobs. Both
are listed, so their hits are left out whatever the multiplier. Run `pipeline/target_effects.py` on later logs
with such mobs, or a warlock in the group, to firm up the values.

### Threat sample timing

The addon stores a reading only when it differs from the last one (`Threat.read`), so
`threat_join.py` can't tell when an update arrived, and its time-shift scan rarely rules a shift out. Recording the
time of the last unchanged read before each stored change would bound it. That is a Lua change, left to Codex.

### Salvation spell IDs

`threat_join.py` recognizes Blessing of Salvation at a pull's start by name only. None of
the 20 logs on disk has it, so a pull that starts with it before `buff_info` has its name reads as Righteous Fury
up or down. Add its IDs to `constants.yaml`, like `righteous_fury_spell_id`, from the first log that has it.

### Snapshots that list no aura (Claude Code)

The exporter knows such a snapshot's buffs weren't read only from
an attack speed faster than the weapon's or another snapshot with the same stats. #13 (your own Kings,
Retribution Aura and Righteous Fury) with its list emptied exports as buff-free (`KINGS` 1.0, `RET` False); only
the printed comparison with the pulls shows Kings and Retribution Aura in 5 of 5 pulls. Options: stop on any
complete snapshot that lists no helpful aura (every snapshot read so far lists tracking and Retribution Aura), or
take the selected pulls' starting auras as evidence. Fixing `Snap.auras` (below) removes the cause.

### Conversion steps (Claude Code)

A return is compared only with stat values seen since the last step, so an
offset after a lasting step, at a value from before it, isn't seen. Shifting the remembered values by each step
was tried and dropped; the [check record](review-a1b4ac8-be14061.md#verification) gives the trade-off. Revisit
with snapshots from a leveling session with several skill-ups.

### Findings for Codex

Claude Code's [review of `b2d2fb2..3b7cd22`](review-b2d2fb2-3b7cd22.md#open-codexs-files)
lists 11 open findings in Codex's files, with evidence and suggested fixes: the approximate tooltip score's price
of lost Intellect (medium), the level-47 replay's mana record (medium), six more in the rotation scripts and
guide, two in `ItemScores.lua` and the design doc, and failed aura reads in `Snap.auras`, which left snapshot
#12's aura list empty. The exporter now stops on such a snapshot and leaves it out of the conversion fits.
The [check of `a1b4ac8..be14061`](review-a1b4ac8-be14061.md#verification) adds one in the buff table:
`constants.yaml` gives Blessing of Wisdom an `mp5` effect, but the logs show its mana as
`SPELL_PERIODIC_ENERGIZE` every 5 s (5,735 ticks on the character in the archived logs), like Mana Spring, which
`GetManaRegen` leaves out (#1 and #2 record MP5 0.0 under it). If Wisdom is left out too, your own Wisdom on one
snapshot stops another with the same stats, and `buff_independent` subtracts its mp5 (another paladin's rank 4
added to #15 gives MP5 −30). Give Wisdom's rows a periodic effect like Mana Spring's `mana_per_s`, after a
snapshot taken under Wisdom confirms it.

## Pull simulator (Claude Code)

`model/pull_sim.py`, `pipeline/pull_sim_report.py`, `tests/test_pull_sim.py` and
[the model doc](../docs/model/pull-simulator.md) are on `master` (PR 74). No Lua change. Self-reviewed by Claude
Code; no Codex review. The comparison with the logs is in
[parser validation](../docs/validation/2026-12-08-to-11.md#pull-simulator-against-the-logs-2026-12-11).

The parser takes creatures with the neutral reaction bit for enemies (PR 76,
[evidence](../docs/validation/2026-12-08-to-11.md#creatures-with-the-neutral-reaction-bit-2026-12-11)). The level 47
character of `fpl_inputs_zulfarrak_2026-12-09.json` (snapshot #2) cannot be exported again, since the pinned
SavedVariables hold that snapshot slimmed.

Open, in the order they matter for the rotation advice:

1. The background refresh (`fpl_refresh.py`) still builds `RotationData.lua` with `rotation_report.py`.
   `pull_sim_report.py --advise --addon-data` writes the same format. Before switching, replay a second at-level
   dungeon with `--validate` and compare the two scripts' picks on it.
2. Enemy dodges and parries are below the sheet plus the level term in both replayed runs (Zul'Farrak 43 dodges
   and 53 parries in 888 swings against 63 and 66 simulated). That comparison predates the rule for swings from
   behind (`Encounter.behind_share`); it has not been run again with it.
3. `rotation_search.optimize` ranks its beam by threat and keeps no state for the mana of a later fixed cast. In
   Zul'Farrak pull 57 every kept state had spent the mana the recorded Cleanse needs; the search now returns the
   fixed casts alone there. `run_priority` reserves that mana and the beam could do the same.
4. The global cooldown is 1.30 s under 15% haste in the Wailing Caverns log. The simulator shortens it with
   haste. `rotation_search.py` and the rate model use 1.5 s.
5. White swing crits take Classic's level term in the simulator's formula table and not in the rate model.
6. The group's healer is in the simulator (`Encounter.healer`, fitted as `incoming_healing.GROUP_HEALER`). Chris
   chose lowest health first for survival (14 December). `pull_sim_report.pick` follows it (`--advise` and the
   performance report's sections), and so do the gear event corrections (`gear_comparison.event_corrections`)
   and the pack orders `live_encounters` installs. The rate model (`rotation_report.py`, `rotation_cumulative`,
   the 1-attacker and boss item scores, `joint_search.py`) still ranks survival by damage taken, since it has
   no health over time. The 5+ attacker correction is skipped while that band's order has a fault.
   The held-out check runs 14% low on healer mana and Renew casts (the December healer used Renew more often).
   Self-heals other than Touch of the Grave (Lay on Hands, potions, Krol'dok Resolve) are replayed from the log
   in the healer check but not modeled.
7. Not modeled: Exorcism damage, Touch of the Grave's heal in the survival objective and its threat, the
   level rule behind that heal, enemy spell damage in a described pull, resists, Windfury
   Totem (a replay repeats its logged attacks). Krol'dok and Badlands have no export with a matching log.
   The rate model and `encounter_scores.py` do not know dual wielding enemies; the simulator does.
   `sim_errors.py` still lists Sandfury Shadowhunter crits and Consecration on one attacker
   ([parser validation](../docs/validation/2026-12-13.md#simulator-error-by-mechanic-and-group-13-december-2026)).
8. The model's built-in `HS_BLOCK` and `REDOUBT` are the tooltips' 0.30 and `SPIKE_PER_BLOCK` is pooled with
   hidden blocks; `BEHIND` and `SPIKE_PER_BLOCK` were counted without neutral attackers.

## Local simulator development

Use the [project vision](../docs/project-vision.md) when extending the current model.

- The 15 saved character snapshots include the class talent tree. Identify the source of the separate Legacy point allocation and verify it against the character's UI. All 114 saved player aura rows are helpful; snapshot #12 lists none, probably because its aura reads failed. Player debuff capture and a timeline of other players' effects on enemies still need coverage.
- The parser supplies boss and pull records. The model already varies target count and uses per-pull mana and duration. Extend encounter descriptions with verified enemy classification, mechanics and timed interactions so that an elite pack and a boss can be compared explicitly.

### Tooltip verification

Version 0.4.0 returns saved swap scores and estimates for eligible new plain gear. The local level-48 cache covers nine bag items and four Zul'Farrak encounter profiles. The Python and Lua paths have been replayed with SavedVariables and native logs. Verify an actual bag hover after reload and a first-seen drop in the next run. [Scoring and regeneration](../docs/user-guide.md#encounter-gear-scores)

### Rotation

The [rotation comparison](../docs/tools/refresh.md#rotation-comparison) reconstructs a timed replay of Zul'Farrak and projects level-48 snapshot #13 onto it. It compares a reusable priority and a separate timed search with all 277 recorded casts across 16 pulls. A subsequent matching native log can test the priorities on a new run. The 70 Badlands pulls in the later SavedVariables had native logging off. The available Durotar log covers a different session. Further measurements should check per-target threat, the effects of changing Righteous Fury, movement and how much mana to retain between pulls.

### Item model: every Forever item, ability modifiers, conditions (16 December)

Merged: PR 203 (catalog of every Forever item, `config/items/forever_items.json.gz`, 0 unread lines), 204 (item lines
that change paladin abilities valued on the event simulator, `pipeline/modifier_events.py` ->
`inputs/auto/ability-modifiers.json`), 206 (silence and disarm procs, Mana Spring Totem), 207 (percent of Spirit and
armor, spell damage taken debuff as threat), 215 (bleed and stun conditional lines at the measured share of pull time,
`pipeline/condition_shares.py` -> `inputs/auto/conditions-on-you.json`, refreshed daily). This branch adds
`pipeline/item_events.py` (one item swap scored on the event simulator, per band and per boss) and corrects the
condition name lists.

Open:
- `condition_shares.CONDITIONS` matches bleeds and stuns by effect name. On Chris's logs (1,253 pulls) bleeds were
  0-2.2% of pull time and stuns 0.6-2%. Rend Flesh, Muscle Tear, Tendon Rip, Grievous Garrote and Rending Whirl were
  added as bleeds from the names alone; check each on Wowhead /forever (Mechanic: Bleeding) and remove any that is not.
- The in-game estimate and gear tables still use the rate model for item swaps. `item_events.py` gives the event
  simulator's value for one swap (Girdle of Extracted Answers vs Warder's Belt with Shieldsworn: +3 single target, +12
  2-4, +16 5+, +15 bosses, Stamina equivalents). A next step is running it for the gear plan's top candidates and
  comparing with the rate model's scores.
- Summoned helpers (whelps, ancestors, dragonling) stay unvalued: Forever's NPC data has no damage or healing numbers.
- Ability modifier values come from 2 runs per pull; Judgement of the Crusader and Hammer of Justice values on single
  targets have standard errors of about 8 Stamina. Dungeons hide creature types, so the Beast Holy Strike line is 0.
- Alcaz Prison has no recorded pulls; its bosses in the single boss band are projected (`upcoming_dungeons.py`), and
  condition shares there use the recorded bands.
