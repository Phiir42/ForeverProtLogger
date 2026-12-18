# Project handoff

Use this file when another agent needs to resume unfinished work. Include the
objective, branch or worktree, commit, and any uncommitted paths. Record what
was checked, what remains open, and the next action. Link to the relevant
diff, issue, or project document. Remove the entry when the work is resolved.
See the [shared instructions](../AGENTS.md) for review and test conventions.

## Aura change cost, 18 December 2026 (PR 401)

- `live_encounters.swap_seconds` spreads an aura's gain evenly over the pull. Check that against recorded pulls (the
  gain falls as enemies die) before reading the thresholds as measured break-even times.
- `R.auraSplit` lists the event simulator's picks by pull size before a pull without checking whether another
  paladin already runs one of those auras (`R.bestAura` skips those).
- `pull_rules.AURA_GCD` (1.5 s, hasted like other spells) comes from Chris's observation; measure an aura cast's
  global cooldown in the logs.

## Repository audit, 17 December 2026

Claude thread "Audit the repo and walk Chris through it". Merged: PR 383 (auction prices path), 384 (REVIEW.md,
`tools/review.sh`, AGENTS.md trim, Cleanse rule), 385 (`tests/baseline_guard.py`, `tests/test_owner_rules.py`),
386 (service deploy note), 387 (facts register `config/facts.yaml`), 388 (dated research moved to the private
[archive](https://github.com/Phiir42/ForeverProtLogger-archive)). Earlier handoff sections, including the
17 December overnight report, are in the archive's
[handoff to 17 December](https://github.com/Phiir42/ForeverProtLogger-archive/blob/e25cafe23254c7443f4e072ee9e4335727ea0a67/handoff-to-2026-12-17.md).

Open, in order:

1. Finish retiring the rate model (`model/forever_prot_weights_model.py`, Chris's 17 December approval). Rotation
   advice already runs on the event simulator, and gear scores price measured stats with `event_weights`. The rate
   model still does this, found 17 December:
   - item effect channels with no event curve, and bare-hands weapon comparisons (`event_weights.swaps` hands
     them to `model_modes._unmeasured_swaps`, which calls `model()`);
   - the gear set search (`model/gear_sets.py`: threat-only swaps and the Stamina weight);
   - stat weights when an export has no `event_weights` (`model/encounter_scores.py`), enchant values
     (`model/enchant_values.py`), consumable values and the `--general` weights;
   - the shield calibration baseline (`model/rotation_calibration.py`) and `gear_trials`' rate rows;
   - defaults that other modules read from `ASSUMPTIONS`, `TALENTS` and `FIGHT` (`fpl_sections`, `fpl_build`,
     `pull_replay`, `gear_trials`, `live_encounters`, `rotation_character`).
   Measured 17 December on the refresh's inputs (Maraudon snapshot 280 pooled with 36 Alcaz Prison pulls, 18,161
   priced swaps over 13 profiles; `repo-audit/rate_share.py` in the project files wraps `event_weights.swaps`): the
   rate model gives 93% of the absolute score value, 87% of it the Retribution Aura comparison alone (173 swaps,
   values up to 242,798 Stamina equivalents, so its survival term breaks down; the addon uses these only in Speed
   and Threat modes and when a profile has no event pick). Without the aura it gives 50%; weapon damage and speed
   (`:wpn`) are priced wholly by it, and on many items its part and the event part have opposite signs.
   Order: Retribution Aura's Stamina value moved first (its per-second `aura_effects` for Speed and Threat
   modes is still the rate model's) main-hand damage and speed second (`gear_trials.weapon_curves`) and Krol'dok's Stacking Stamina
   third (`gear_trials.ogre_dominance`). On 18 December the rate model gave 30% of the absolute score value, most
   of the rest in use healing and item damage procs (`repo-audit/rate_channels.py`), which moved fourth with
   Health (`gear_trials.item_rates`). "Use healing per s" stays with the rate model for now: it mixes proc heals
   already discounted by `heal_efficiency` (`item_effects._heal`), equip healing, absorbs and self-damage as
   negative healing, so moving it needs gross proc heals, self-damage as damage taken and steady healing applied
   against continuous damage in the simulator. Then move the other
   effect channels, the set search, enchants and consumables to paired event trials one at a time,
   each with a before and after score table (Chris, 16 December) and an unchanged accuracy benchmark; then move the
   defaults into register-backed config and delete the module. `talent_path.py` goes with its talent fights.
   Steady enemy damage (`Mob.other_dps`, no live trial sets it) is still split-dependent: an extra event changes
   lowest health with a steady healer rate and the group exposure count (`tests/test_sim_invariants.py` leaves it
   out); make `_continuous_damage` and steady healing exact before any trial uses it.
2. Stop `Workarounds.lua`'s per-pull reads only once the register lists, from saves, which fields are plain in
   combat and in instances (Chris, 17 December).
3. Add the remaining game constants to the register (about 100 to 150 in all).
4. Repeat-bug audit every two weeks or 50 pull requests, whichever comes first ([REVIEW.md](../REVIEW.md)).

## Verification

- Compare a new run with the prediction made before it (`pipeline/pull_sim_report.py --validate --swing-check
  --weapon-check --inputs EXPORT`). Lowest-health error was 8.28 points on 30 Alcaz pulls and 4.07 on 11 Maraudon
  pulls; examine sustained gaps in tank healing (Alcaz 101 and 102, Maraudon 21: recorded minimum 0 against
  52.9% simulated).
- `tests/test_fpl_refresh_reliability.py`'s restore test failed intermittently with Windows error 5 on
  `os.replace` during rollback. `generated.replace` now retries renames for 3.1 s; check whether it recurs.

## Open items from review 7, 17 December 2026

Claude merged PRs 315 to 329 for reviews 6 and 7. Master `1c5c2a2` (addon 0.5.144) is installed, and the
service task runs this code since 05:01 UTC. The [review 7 report](https://github.com/Phiir42/ForeverProtLogger-archive/blob/2ba07cdb92654ced05ef1740f1769ec2369342c1/reviews/review-7-2026-12-17.md) (an independent
Claude agent on master `89f59ad`) scored 7.0/10; PRs 328 and 329 fixed its findings 1, 2, 8, 12 and the docs
drift. These items remain open:

- Typing: `check_untyped_defs` is on by default (`pyproject.toml`); the second mypy override still lists the
  modules where it is off. Remove a module from that list when both platforms pass.
- Complexity: radon grade D fell from 157 functions to 50 overnight on 17 December; sixteen remain above 25, each
  with its maximum in `tests/test_complexity.py`, which runs on pull requests.
- The service installs and uninstalls pip packages in the `.venv` that every worktree shares.
- `tools/deploy.ps1` is tested under pwsh 7; the service runs it with Windows PowerShell 5.1.
- A timeout may leave grandchild processes running on Windows (`fpl_service.run` stops the child only).
- `pipeline/healer_observations.py` names other players' GUIDs (game data, kept so the healer fit works).

How installs work now: a pull request needs the `gate` check (Ubuntu Python 3.11 tests, ruff, mypy or luacheck for
the parts changed). After a merge, master runs the Windows and Python 3.13 tests and coverage when Python changed,
and the PC installs only after `gate` passes on master. The service checks every minute. An addon-only update runs
`ADDON_TESTS` (about 30 s); merge to install measured 5 min 10 s for PR 329. Before merging an addon change, read
the TOC version on master: parallel threads took 0.5.138 to 0.5.143 within minutes of each other.

## Dungeon mob identification, 17 December 2026

Claude thread "Advise per mob kind, and Hammer on fleeing mobs". Everything below is merged to master; nothing is
in flight. Addon versions: 0.5.138 (identity probe), 0.5.139 (pre-pull Crusader), 0.5.140 (both seals labelled
by pull size), 0.5.141 (dungeon tips), 0.5.142 (melee-range probe).

Settled facts:

- Inside instances, creature names, GUIDs, IDs and creature types are secret in and out of combat (Blizzard 12.0
  API notes; Maraudon save, 100 of 100 reads). Readable per mob: count, `UnitLevel`, `UnitClassification`.
  `C_DamageMeter` lists enemy IDs and names plain after fights. ID-based boss detection (PR 135) and Exorcism by
  creature ID never fire in dungeons.
- Seal of the Crusader set before the pull, against Seal of Fury (`live_encounters.prepull_check`, level 52,
  16 December history): 1 attacker +655 ± 62 threat-seconds, 2-4 +773 ± 37, 5+ −281 ± 96, pooled +308 ± 47 on 81
  pulls, bosses +1,377 ± 192 on 13. See docs/parser-validation.md, "Seal of the Crusader before the pull".
- TerriblePackWarnings and LittleWigs tell trash apart only by `UnitIsBossMob`, `UnitIsLieutenant`,
  `UnitClassification`, `UnitClass` and cast bars (spell IDs secret). Neither reads names or IDs.

Read on 17 December from the Ragefire Chasm run (docs/parser-validation.md, "Mob identity reads in Ragefire
Chasm"): power type, level, elite and combat state are plain; Exorcism's range answer is plain only on targets it
can hit; boss flag false on bosses; map position and subzone empty; raid markers and enemy cast bars untested.
PR "Exorcism by range answer, mana-bar tips" (0.5.145) uses the Exorcism answer for Exorcism and Holy Wrath and
lists mana-bar kinds on the dungeon card.

Open, in order:

1. Confirm the Exorcism range rule on Undead in a dungeon (Turn Undead's answer should behave the same) and on a
   Demon boss. Taragaman gave nil; his Forever type is unknown.
2. Raid markers and enemy cast bars: set a marker on a mob and pull a caster pack, then read
   `targets_instance[].raid_marker` and `events_instance.plate_casts`.
3. Map position is not readable in instances, so the position-matching plan is dropped.
4. If `reach` flips to false on a mob below 20% health, gate a Hammer of Wrath cue on "Hammer usable and target
   out of melee range" (a likely fleeing mob). pull_sim already models runners at low health
   (`Pull.fleeing_at_low_health`; 3.8% of enemies fled at 10% health or less, humanoids up to 29%, see
   docs/parser-validation.md "Cast pushback and fleeing enemies"); keep the cue only if it wins on replays. No mob fled in Ragefire.
5. Possible further work: live kill-time from nameplate count drops and `UNIT_DIED`; Hammer of Justice cue from
   plate cast starts; a raid-marker convention (skull = long mob) if `GetRaidTargetIndex` is plain.

Keep in-combat advice display-only. Use no screen reading and no outside programs (Blizzard addon policy).
