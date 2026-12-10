# Review of b2d2fb2..3b7cd22

Claude Code reviewed Codex's commits `b2d2fb2..3b7cd22` (0.3.1 release and parser integration, calibration from
recorded combat, all-zone logging, gear scores in tooltips, encounter rotations) on 9 December 2026, on the branch
`claude/head-review`. It also re-checked at `3b7cd22` the 13 findings of the review of `a917947`.

Method: one reviewer per area (addon, export, parser and threat, model and gear scores, rotation, re-check). An
independent verifier then tried to refute each addon, threat, model and rotation finding on the Forever client's
SavedVariables and combat logs of 9 December, or in the Lua mock where marked. The export and re-check findings had
no separate verifier; each was reproduced before its fix. Fixes went in one commit per finding, except `90e5fd1`,
which covers the nine threat findings. Each was checked with the full suite
(`.\.venv\Scripts\python.exe -m unittest discover -s tests`; 516 tests, 1 skipped at `091dd53`: the Zul'Farrak
rotation comparison needs local exports) and a comparison of the exports before and after (the default snapshot, the
README's Zul'Farrak `--snapshot 9` recipe, snapshots 11, 12 and 15).

## Addressed on `claude/head-review`

| Finding | Commit | Change |
|---|---|---|
| threat-1, -3, -6, -7, -8, -9, -10 | `90e5fd1` | `threat_join.py` matches markers by NPC ID, uses first readings, keeps untargeted Consecration and Holy Shield casts in, handles cached start-buff reads and refreshes; tests and docs |
| threat-2 | `90e5fd1` | The Durotar readings (white ×1.80, Holy ×3.42) are in the README and the export's `RF` note. The model's `RF` stays `add`: a decision for the user and Codex ([handoff](HANDOFF.md)) |
| threat-5 | `90e5fd1` | The time-shift scan says what it can't rule out; recording read times is a Lua change ([handoff](HANDOFF.md)) |
| threat-11 | — | No log on disk has Salvation, so its IDs can't be added yet ([handoff](HANDOFF.md)) |
| export-3 | `3562560` | The exporter stops on a snapshot that lists no aura while its stats show buffs (snapshot #12) |
| export-5 | `d9acd4b` | No `NaN` in the export file; a rate without a denominator keeps the model's value. Before, such a rate reached the export as `null` labelled as measured (`pulls:n=K`, n 0) and left out of `not_filled`, while the model kept its own value; the model's value doesn't change |
| export-2 | `0917ae0` | `HSTRIKE_BASE` counts the hits of a pull with no snapshot; `--list-snapshots` lists such pulls. Not done: accepting a snapshot queued by the pull's own combat (taken within the addon's 2 s deferral after it) |
| export-4 | `4e5be33` | README and CHANGELOG say `per_pull` holds every selected addon pull |
| export-1 | `c983762` | Conversions are fitted to changes between consecutive snapshots: `AGI_PER_CRIT` 15.823 again, not 13.872 |
| triage-14 | `0ba86bb` | `--gear` doesn't score a held off-hand item against the shield |
| model-3 | `a44fe81` | Resistance lines are listed as effects outside the score |
| triage-6 | `b51495a` | `char_vs_pulls` names a snapshot aura by its own name |
| model-2 | `091dd53` | The exporter stops on a slimmed snapshot; the hidden-link half doesn't occur (the addon skips such links) |

The re-check found the 13 findings of the `a917947` review (triage-1 to -13) fixed at `3b7cd22`. The fix behind
triage-6 had a latent side effect, fixed in `b51495a`. triage-14 is a new finding next to one of them, found in
this re-check; the `0ba86bb` message credits it to the review of `a917947`.

Refuted: addon-1 (the duplicate-line guard can't fire after `ClearLines`, which empties the left column), addon-2
(an older installed score table is the designed behaviour of a locally built table), addon-3 (the 8 December
client probes show the tooltip post-call mechanism), threat-4 (pull #95 shows no threat per Seal of Fury proc beyond
its damage).

## Open: Codex's files

Each item names the evidence and a suggested fix. "Tested" means the reviewer ran the fix on a scratch copy of
`3b7cd22` with the full suite; nothing here is committed.

- **model-1 (medium), `ForeverProtLogger/ItemScores.lua` `approximate()` (~189–215).** The approximate tooltip score
  prices a lost stat at the model's one-sided +10 weight. In the "1 attacker" profile a pull ends with 9 mana, so
  +10 Intellect is worth 0.015 per point while losing Intellect costs casts (−5 Int: −1.438). A first-seen plain
  bracer (+10 Stamina, 150 Armor) over Revelosh's Armguards (5 Intellect) shows +0.88 in green; the rerun gives
  −0.456. Suggested fix: add `Intellect-5`, `Spirit-5` and `MP5-5` swaps beside `hit-1` in
  `model_modes.evaluate_gear`, return `loss_weights`, carry them through `encounter_scores.py` and
  `build_item_scores.py` into each profile, and price a negative net stat with them in `approximate()`. Checked with
  a Python port of the formula, not the Lua: the worst error per profile falls to 0.12/0.06/0.21/0.28.
- **rotation-1 (medium, record), `model/rotation_search.py` ~333, `scripts/rotation_report.py` `describe()`.** The
  3b7cd22 message reports one 9.4-mana discrepancy; that is the level-48 projection only. The level-47 replay of the
  same 277 casts flags 11 casts in 7 pulls as short of mana (worst 49.3, #48 Holy Shield at 67.723 s), although the
  native mana before each covered it: `mana_budget.residual` is positive on 14 of 16 pulls (3.9 to 80.4). Suggested
  fix: say in the report that "mana short" means modeled income fell below the native readings, print each pull's
  residual, and record the level-47 count in `docs/parser-validation.md`.
- **rotation-2, `scripts/rotation_observations.py` ~330.** `observed_costs()` has no caller outside tests, so no check
  compares the snapshot's spell costs with what the pulls paid. Snapshot #12 lists untalented costs (Judgement 72,
  Holy Strike 17, Holy Shield 150, Consecration 320, Seal of Fury 140) with Benediction 5/5; the pulls paid 64, 15,
  135, 288 and 126. The exporter now stops on #12 (export-3). Suggested fix (tested): in `rotation_report.analyze()`
  warn when a core spell's cost differs from the most common native payment by more than 5%.
- **rotation-3, `model/rotation_search.py` `replay()` ~421.** A recorded Consecration recast up to 25 ms before the
  8 s cooldown ends drops the old cast's 8th tick; the native log keeps it (11 recasts at 7.98–7.998 s). Suggested
  fix (tested): before the cast, tick the old ground effect when `next_tick <= time + tolerance`. Level 48, 5+
  attackers recorded threat +853.4; no other result changes.
- **rotation-4, `scripts/rotation_conditions.py` `_spell_power()` ~84.** Pull #54 uses spell power 67: the export's
  last pre-pull reading is 20.2 s old, but the first native reading in the pull (0.000 s) and all 177 in it read 83
  (Lesser Wizard Oil until 02:22:24). Suggested fix (tested): fall back to the first native reading in the pull when
  it is within `export.start_mana_max_age_s` of the start. Only #54 changes.
- **rotation-5, `scripts/rotation_report.py` ~411–412.** "Learned Consecration ranks share one cooldown and ground
  effect" is printed as fact; no log on disk mixes Consecration ranks, and the refined timed search proposes 16
  lower-rank casts. Suggested fix: state it as the model's assumption, untested in play, and qualify "Fall back to a
  cheaper rank" in `model/forever-prot-rotation.md`.
- **rotation-6, `model/forever-prot-rotation.md` ~20.** The mana-retaining Gahz'rilla order "passed up an early
  Consecration"; it casts no Consecration or Hammer of Wrath at all. Suggested fix: say so.
- **rotation-7, `scripts/rotation_report.py` `prepare()` ~157.** The level-48 projection charges Seal of Wisdom at
  Rank 2 (153 mana) but keeps the recorded Rank 1 returns (50 and 33). No current schedule casts it. Suggested fix
  (tested): make Wisdom unsearchable when its recorded returns don't match the projected rank.
- **addon-4, `ForeverProtLogger/ItemScores.lua` `plainStats` ~155.** The tooltip asks to save and refresh scores for
  any weapon, but the builder skips weapons the character can't use (Mining Pick, Blacksmith Hammer: "can't use
  Weapon / Miscellaneous"), so the prompt returns after every rebuild. Suggested fix (tested in the mock): store the
  skipped items' reasons in the table and show "Not scored: …".
- **addon-5, `ForeverProtLogger/ItemScores.lua` ~228, ~334–336.** `onItem` and the `OnEvent` handler run outside
  `pcall` and can't reach `DB.errors`, and line 335 compares the event's unit with `"player"` without a secrecy test
  (`ForeverProtLogger.lua` guards the same pattern). `docs/addon-design.md` line 23 still says the addon is a single
  Lua file. No error has been observed.
- **addon-6, `docs/addon-design.md` ~257, ~384, ~406, ~462–467.** Items listed as assumed that the 0.4.0
  SavedVariables now show: Holy spell power read live at combat entry (13 of 13 pulls, outdoors), `LoggingCombat(true)`
  turning logging on (`autolog_owned`), and the bank in `CharacterBankTab_1` (bag 6, 48 slots, scanned 13:48, no
  gear). Also, at ~469–471: `UnitDetailedThreatSituation` read through whole pulls (64 of the 83 pulls with threat
  samples hold values after 2 s, the latest at 89.6 s) and `UnitGUID("target")` in combat (149 markers, none hidden;
  it differs from the log's GUID except in unit type, map and NPC ID). Still open: `LoggingCombat(false)`, account
  bank tabs, spell power in instance combat. The handoff's bank and spell power items are updated.
- **Snapshot aura reads (from export-3), `ForeverProtLogger.lua` `Snap.auras` ~1213–1248.** A failed `GetAura` call
  is skipped without a trace, so an empty aura list can't be told from an unread one. Recording failed reads (for
  example in the snapshot's `missing` table) would let the exporter stop on evidence instead of inference.

## Checked afterwards

Claude Code's check of the fixes, `a1b4ac8..be14061`, is in its own
[record](review-a1b4ac8-be14061.md). Its finding IDs restart at 1 for each area.
