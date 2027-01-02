# tests/: a simulated WoW: Forever client for ForeverProtLogger

The addon runs here outside the game: a Lua 5.1 runtime (lupa) loads a simulated client,
then the addon's files and its SavedVariables, and Python drives it with events, timers
and slash commands. The simulated client ("the mock") reproduces what the real Forever
client returned in `docs/probe/probe-0.1.3.txt` and `probe-0.1.2.txt`, not what the addon
expects.

| File | What it is |
|---|---|
| `wowmock.lua` | The mock (Lua 5.1, one global control table `Mock`). |
| `harness.py` | Python side: `Game` (one client session), the SavedVariables writer, `parse_saved`/`saved_view`. |
| `test_addon.py` | The 21 scenarios of `docs/addon-design.md` ("Test scenarios"), classes `S01`-`S21` (`S20`: every stored field has the design's name; `S21`: the threat samples, driven by `Mock.setThreat`), run against `addon/ForeverProtLogger/`. |
| `test_mock_fidelity.py` | Runs the 0.1.3 release in the mock and compares its `/fpl probe` output with the real client's, with and without the assumed APIs. |
| `test_mock_selftest.py` | Tests of the mock and the harness alone (no addon loaded). |
| `test_mock_addon_checks.py` | Checks `test_addon.py` without running it: names, call signatures, harness and Mock attributes, regular expressions, and the controls its scenarios drive. |
| `test_addon_records.py` | The addon's saved data and its guards: a newer SavedVariables file left untouched, a retry queued by combat, cosmetic tooltip lines, the text archive and size caps, pull fields, buff descriptions, staged talents, `/fpl pulls`, and the hidden-value guards (a hidden aura record in combat, an unreadable spellbook slot, hidden event arguments, no snapshot during a pull). |
| `test_client_behavior.py` | The addon against behavior seen on the Forever client (Zul'Farrak, 2026-12-09): plural codes in tooltip data resolved before storing, `LoggingCombat()` answers that can't be used never acted on (and left out of pulls), logging switched on only after a second clean "off", and the pull check 2 s in (buff read outcome, threat with no values, restriction types, the probe's restriction lines). |
| `test_parse_combatlog.py` | Tests of `pipeline/parse_combatlog.py` (no Lua): `COMBATANT_INFO` decoding, boss encounter records and `--combatant`, and the `ENVIRONMENTAL_DAMAGE` layout, on real lines from Phiir's logs of 13, 18 and 23 Nov and 6 and 8 Dec (a group member's GUID replaced); blocks hidden by a full absorb, swings placed in front of or behind you and creatures with the neutral reaction bit, on made-up lines. It reads no log files. |
| `test_auras.py` | The model with no inputs: the `Retribution Aura` swap (turning the aura on from none) agrees with the model run with it on (the aura glow itself is in `test_rotation_display.py`); Holy Strike's damage against the 9 December log (attack power over a 2.4 s swing, weapon speed, Judgement of the Crusader's bonus per ability); the armor constant. |
| `test_fpl_export.py` | Tests for `pipeline/fpl_export.py`: buff text parsing (two stats in one text, numbers left unread) and the buff table (an unknown buff stops the export), another paladin's aura, weapon oils, `KINGS`, Camp Benefits parts, the buff-independent arithmetic, tooltip coefficients by level, item lines (only `Equip:` lines are stats; set lines with piece counts), enchants, pull matching (a stray swing is turned down), the default selection's bounds, start mana, the coefficient rules, spell ranks, log values on hand-made pulls (Judgement rate, ranks, sample sizes), the snapshot's buffs against the pulls', patches in the selection and the diff, Righteous Fury's tooltip and the Improved Righteous Fury check, the log attack power calibration, standard errors, and the diff flags; then the whole export on the real Zul'Farrak data when it is on this machine (skipped otherwise). |
| `test_model_modes.py` | Tests for the model's `--inputs`, `--char`, `--per-pull` and `--gear` modes (`model/model_modes.py`): merging an inputs file over the model's numbers, Righteous Fury's bonuses as inputs, per-pull averaging and the pulls left out, the model's `swaps` reruns, the general-purpose weights, item comparisons (rings against each worn ring, the model's own pick, lost hit, empty slots, enchants on both items, set bonuses lost or turned on, weapon swaps, slots it can't handle, the bank's scan date), and that the model with no arguments prints `fixtures/model_default_output.txt`. |
| `test_threat_join.py` | Tests for `pipeline/threat_join.py` on a made-up combat log and pull: reading the addon's samples, which log line lands in which interval, the target's GUID taken from the log when the game hid it, the time shift, the single-ability summary and the CSV. |
| `test_item_scores.py` | The tooltip score module (`ItemScores.lua`) in the mock: score lines, staleness checks, approximate estimates, equipped-item values and the cases that show no lines. |
| `test_worn_slots.py` | Gear comparisons, Wear and Sell lines, snapshots and self-checks when a worn slot's item is late, hidden or unreadable. Which of these cases Forever produces is what the self-check rows show. |
| `test_rotation_display.py` | The rotation display (`Rotation.lua` and its six parts, `harness.ROTATION_FILES`) in the mock, including the aura glow. Whether the Forever client gives plain spell IDs, cooldowns and nameplate threat in combat is what the per-pull `reads` record shows in game. |
| `test_run_trinkets.py` | The pair of trinkets for a whole run (`model/run_trinkets.py`): the mix of pulls, the third trinket for a long cooldown, and that every pull size's set holds the pair. |
| `test_trinket_plan.py` | The trinket change while another one cools (`TrinketPlan.lua`) in the mock: when it is asked for, and what the panel and the pages say. |
| `test_trinket_macro.py` | The highlight on your own macro that exchanges two trinkets (`TrinketPlan.lua`) in the mock: when a press puts the filler or the item back on, and never in combat. |
| `test_prep_view.py` | The preparation page (`PrepView.lua`) and the consumables checklist (`ConsumablesView.lua`) in the mock, with a made-up party and stand-ins for the gear and rotation pages' answers. |
| `test_rotation_frame.py` | The styled rotation panel (`RotationFrame.lua`) in the mock. The mock stores what the view sets and draws nothing, so the look needs a check in game. |
| `test_nameplates.py` | The mark on the nameplate of the one enemy that attacks a party member (`Nameplates.lua`), on nameplate frames that the test makes: when it shows, when it leaves, and when the enemy's name goes to the panel. |
| `test_interface.py` | All addon files together: the commands and links that open the pages, in and out of combat, and the red cues on the combat panel. |
| `test_workarounds.py` | The workaround checks (`Workarounds.lua`) in the mock: how a missing call, a hidden answer, a plain answer and an error are recorded, the counts kept during a pull, the marker and the seal sound request. The mock lacks the curve, duration-object and aura-sound calls, so the answers that matter come from the game. |
| `test_options.py` | The settings page (`Options.lua`) and the minimap launcher (`Launcher.lua`), with a prelude standing in for the Settings API and the minimap, which the mock lacks. |
| `test_settings_coverage.py` | Every setting on the settings page has a `/fpl` command, a control, a tooltip and a default that a fresh install reads. |
| `test_load_order.py` | Every `.toc` file loads in order, and the commands, panel, tooltips and launcher run without a Lua error with no PC tables, empty ones, older formats and wrong types. |
| `test_lua_constants.py` | Python constants that copy an addon value (`LOW_HEALTH`, `SAVE_SHARE`) equal the Lua's. |
| `test_shared_snapshots.py` | A snapshot section equal to the next snapshot's is stored once (`Snap.SHARED`) and read back whole by the addon and by `fpl_export.load_sv`. |
| `test_protected_run.py` | `tools/protected_run.py`: on Windows, a protected command and its children can't change a folder outside their scratch folder. |
| `test_deploy.py` | `tools/deploy.ps1` and the key bindings (`Bindings.xml`). |
| `test_build_item_scores.py` | `pipeline/build_item_scores.py`: which pulls feed each encounter group, the check that a cached export comes from the same recording, the pairing of an export written under an older pull rule, item variant keys, and scoring with adjusted fight inputs. |
| `test_score_pipeline.py` | Runs the score generator and loads its Lua output through the installed addon's `.toc`. |
| `test_encounter_scores.py` | `model/encounter_scores.py`: per-encounter item scores (set bonuses, dual slots, lost hit, unmodeled effects), worn-item values and aura values. |
| `test_prescore_items.py` | `pipeline/prescore_items.py` and `pipeline/candidate_items.py`: candidate lists become item records the gear scorer accepts, and their rows move to the table's catalog. |
| `test_gear_plan.py` | `pipeline/gear_plan.py`: scores averaged over the recorded pulls, totals per place (best item per slot, one for a worn set), the upgrade order per slot, the report's tables and summary line, and the places and drop chances in `config/candidates/levels_48_60.yaml`. |
| `test_ability_formulas.py` | `model/ability_formulas.py` and `pipeline/rotation_theory.py`, with no SavedVariables or logs. |
| `test_pull_sim.py` | `model/pull_sim.py` and `pipeline/pull_sim_report.py`: the simulator's rules one at a time, its long-run block and Reckoning rates against the rate model, the replay of a hand-made recorded pull, and the priority order ranking. With the local Zul'Farrak export, SavedVariables and log it also checks the replay against the log; without them that test skips. |
| `test_pull_sim_control.py` | Hammer of Justice stuns, Exorcism and dispels in `model/pull_sim.py`, recorded stun windows in `pipeline/pull_replay.py`, and `pipeline/debuff_lines.scan`. |
| `test_replay_fixture.py` | The exporter and the simulator on real data: `fixtures/replay/` holds 10 minutes of the 14 December 2026 Maraudon log and the SavedVariables records of that time, gzipped, with every player's name and GUID replaced (`make_replay_fixture.py` writes it). `replay_fixture.py` exports the 7 pulls and replays them in a child process with `TZ` set to the recording's time zone; the test checks the pulls found and the replay's bias against the log. |
| `test_accuracy_benchmark.py` | The accuracy benchmark (`accuracy_benchmark.py`): the replay fixture's pulls replayed, played by the planned character, and predicted as a first visit from the evidence in `fixtures/benchmark/` (dungeon history, enemy scan and boss spell scan from before the session, the character's `COMBATANT_INFO` record, `RotationData.lua`; `make_benchmark_fixture.py` writes them). Fails when a score is worse than `fixtures/benchmark/baseline.json` by more than its tolerance. |
| `test_baseline_guard.py` | `baseline_guard.py`, which CI runs on every change: a score in `fixtures/benchmark/baseline.json` may get worse than at the base commit only with a reason added in `worse_because` in the same change. |
| `test_facts.py` | The facts register: complete entries, existing paths, each check still gives the registered value, and `docs/facts.md` is generated from it. |
| `test_owner_rules.py` | Owner's rules from AGENTS.md read from the addon source: no Blizzard unit or aura frame named or hooked, `AuraContainer` frames parented to the addon's own frames, no `Dispel.lua`, and chat output only from the slash commands and the say and debug helpers. |
| `test_incoming_healing.py` | The group's healer in `model/pull_sim.py` (its thresholds, cast, Renew and mana, health tracking, unchanged runs without one) and `pipeline/incoming_healing.py`'s samples, log values, replay and fit on hand-made rows. |
| `test_grave_hammer.py` | Touch of the Grave and Hammer of Wrath in `model/pull_sim.py`: the drain's chance, cooldown, damage and heal, the cast's cost, cooldown, swing timer and missing avoidance, and the check that decides whether Hammer of Wrath stays in an order. |
| `test_sim_errors.py` | `pipeline/sim_errors.py` on made-up rows: creature ids, group labels, z from summed variances, hidden blocks per enemy, the list of disagreements, and the simulator's per-enemy swing record adding up to the pull's counts. |
| `test_enemy_profiles.py` | `pipeline/enemy_profiles.py`: the likelihood rule that names a dual wielding enemy, sessions left out of the decision, history rows without miss counts, the simulated enemy's 19 points of extra misses, reading a made-up combat log, kind profiles shrunk by sample, the held-out check, and the kind set on history rows. |
| `test_talent_path.py` | `pipeline/talent_path.py`: talent rows and per-rank numbers from the saved tree, which points are open, the search on made-up build values (a closed row reached as early as the points allow, a talent that pays at its last rank, points already free, the weight of the last build), and the talents' effects on a made-up character through the simulator. |
| `test_consumables.py` | `pipeline/auction_prices.py` on a made-up Auctionator file (CBOR strings, Lua escapes, realms, older formats) and `pipeline/consumables.py` on the model's default character: every entry of `config/consumables.yaml` is valued, prices per application and per hour, and the buying order. |
| `test_advice_data.py` | `pipeline/advice_data.py`: when a kept talent order is reused or searched again, the consumable groups the addon can check and the item each would buy within the budget, and the whole script with the export, the search and the model replaced (the table loads in Lua; one failed half still writes the other). |
| `test_candidate_health.py` | Heals keep their worn-gear size when a gear stat, talent build, held-out stat step, the Wisdom gear table or a health override changes maximum health; runs with unchanged health stay identical. |
| `test_cast_replay.py` | Recorded spell, health and mana checks in `model/cast_replay.py`. |
| `test_rotation_conditions.py` | `pipeline/rotation_conditions.py`: cooldown and Holy Shield state carried into a pull, and opening mana and the mana budget from the log. |
| `test_rotation_observations.py` | `pipeline/rotation_observations.py`: spellbook ranks, global cooldowns, talent-adjusted cooldowns, and the player's casts, costs and enemy health in a pull. |
| `test_rotation_ranks.py` | `pipeline/rotation_ranks.py`: Consecration rank estimates from the current tooltips and their spell power coefficients. |
| `test_rotation_report.py` | `pipeline/rotation_report.py`: the addon table, observed target lifetimes, per-cast scores against the gear model, and the Zul'Farrak comparison when the local exports exist. |
| `test_reckoning_rate.py` | `pipeline/reckoning_rate.py`: procs credited to the block or crit taken just before them, with the 1.5 s block lockout. |
| `test_redoubt.py` | Redoubt in the swing simulator: by default every melee swing at you can proc it. |
| `test_resistance.py` | Resistance in the model: it scales the logged magic damage of its school by the change in the average resisted. |
| `test_target_effects.py` | Effects on the target: `fpl_export`'s aura tracking on mobs, the hits left out of the damage values, and `pipeline/target_effects.py`'s survey. Also the log scan's mark on swings taken under Iron Creed's aura. |
| `test_fpl_refresh.py` | `pipeline/fpl_refresh.py`: choosing the run and the reference export, installing the tables, the upgrade plan step, and the watcher's retries, step timeouts and file-error guards. |
| `test_fpl_service.py` | `pipeline/fpl_service.py`: the fast-forward on temporary git repositories, its undo when the fast tests fail, local changes and commits that stop an update, the refresh lock, the installed-addon comparison, the game's process names and the watcher's restart delays. |
| `test_service_processes.py` | The services, watchers and their children as real processes: which of them end with the one that started them, and what a new service does about one that is left. |
| `test_history_files.py` | `pipeline/history_files.py`, `history_recover.py`, `history_readers.py`: no script replaces a history that it can't read or that newer code wrote, entries that would be lost stay in a kept copy, and only the recovery that a person starts adds usable entries from one. |
| `test_pause_builds.py` | `tools/pause_builds.py`: the pause, the window's question and the start of the task. |
| `test_restore_addon.py` | `tools/restore_addon.py`: the kept copies, putting one back, and the hold for the service and the table installer. |
| `test_refresh_task.py` | `tools/install-refresh-task.ps1` with a stand-in task scheduler: the task it registers, `-NoUpdate` and `-Remove`. |
| `test_import_paths.py` | The pipeline and model modules the tests import come from this checkout. |
| `test_planned_sheet.py` | The planned character (`pipeline/planned_sheet.py`): the same sheet from a snapshot with or without Kings, Fortitude once at the recorded rank, and the recorded sheets and replays unchanged. |
| `local_data.py` | Tests use `inputs\sv-pinned\` first. The Zul'Farrak rotation comparison also checks `inputs\sv-backup\ForeverProtLogger*.lua` for one save containing both complete snapshots with matching IDs, hashes and character GUID. |
| `checkout_paths.py` | Puts this checkout's root and `tests/` first on the import path, so `pipeline` and `model` import as this checkout's packages; test modules that import pipeline or model code import it first. |
| `measure_cost.py`, `measure_scenarios.py` | Not tests: scripts that count the addon's Lua work and allocation in the mock, run as `.venv\Scripts\python.exe tests\measure_cost.py`. |
| `fixtures/sv_v1_real.lua` | A real schema-1 SavedVariables file written by the client. |
| `fixtures/model_default_output.txt` | What `forever_prot_weights_model.py` prints with no arguments: regenerated on purpose when a model change moves the default weights. |
| `fixtures/ForeverProtLogger-0.1.3.lua` | The release that produced `probe-0.1.3.txt` (used only by the fidelity test). |

## Running

In a fresh checkout, use Python 3.11 and run these commands in PowerShell from the repository root.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install --require-hashes -r requirements.lock
```

Run the suite from the same directory. For the [lint checks](../docs/repo-standard.md#linting-and-tests),
install Ruff with `.venv\Scripts\python -m pip install ruff` and put
[`luacheck.exe`](https://github.com/lunarmodules/luacheck/releases) in `.venv\Scripts`.
Run `.venv\Scripts\ruff check .` and `.venv\Scripts\luacheck addon` from the repository root.

```powershell
.venv\Scripts\python -m unittest discover -s tests -v
```

Some tests read the recorded 9 December data: the game's SavedVariables and combat logs. The addon keeps whole only the newest 3 snapshots, so those tests skip, and say which snapshot, once the game has slimmed one they need. To keep them running, copy a SavedVariables file that still holds those snapshots whole to `inputs\sv-pinned\ForeverProtLogger.lua`; the tests read it instead of the game's file (`tests/local_data.py`). Like the rest of `inputs\`, it stays out of commits.

For Markdown changes use `python tools/changed_parts.py --test docs`. For the addon and its listed tests use
`python tools/changed_parts.py --test addon` and `python tests/measure_scenarios.py`. Other changes use the full
suite above. The [CI rules](../docs/repo-standard.md#linting-and-tests) explain when Windows runs.

To run only the mock's own tests, or only the addon's:

```powershell
.venv\Scripts\python -m unittest discover -s tests -p "test_mock_*.py" -v
.venv\Scripts\python -m unittest discover -s tests -p "test_addon*.py" -v
.venv\Scripts\python -m unittest discover -s tests -p "test_client_*.py" -v
```

`test_addon.py`, `test_addon_records.py` and `test_client_behavior.py` test the addon in
`addon/ForeverProtLogger/` (files from its `.toc`). The `test_mock_*` files do not load it.

To check that a `test_addon_records.py` or `test_client_behavior.py` test catches the bug it
was written for, run it against an older copy of the addon. `FPL_ADDON_FILE` takes one file, so this works for
versions up to 0.5.3, when the recorder was a single `.lua` file. For example, 0.5.3 itself (commit `b83dcd1`):

```powershell
cmd /c "git show b83dcd1:addon/ForeverProtLogger/ForeverProtLogger.lua > %TEMP%\fpl-old.lua"
$env:FPL_ADDON_FILE = "$env:TEMP\fpl-old.lua"; .venv\Scripts\python -m unittest discover -s tests -p test_addon_records.py
Remove-Item Env:FPL_ADDON_FILE
```

(`cmd /c` keeps the file's bytes; PowerShell 5.1's own `>` would write UTF-16.)

Hidden values: the mock's secrets raise on arithmetic, concatenation, `#`, indexing,
calls and `string.format`, but Lua 5.1 compares a userdata with a string or `nil`
without calling `__eq`, so `secret == "player"` is simply false here. Comparisons and
truthiness tests on hidden values are therefore reviewed in the addon, not tested.

## Writing a test

```python
from harness import Game

g = Game()                       # mock, then the addon's .toc files, then (optionally) SavedVariables
g.login()                        # ADDON_LOADED, PLAYER_LOGIN, PLAYER_ENTERING_WORLD(true, false), ... then 10 s
g.slash("/fpl snapshot")         # returns the chat lines it printed
g.equip(17, 7726)                # any Mock control, called through the Game object
g.advance(3)                     # game time in frames of 25 ms (harness.DEFAULT_STEP)
g.advance(30, 0.4)               # a slow client: 400 ms frames
g.enter_combat(); g.advance(5); g.leave_combat()
db = g.db()                      # ForeverProtLoggerDB as plain Python data
assert g.errors == [] and g.secret_path() is None
```

- `Game(addon_files=None, sv_file=None, sv_text=None, unverified=True, keep_unverified=None,
  prelude=None, toc=None, echo=False)`: `addon_files=[]` loads no addon (use this for tests
  of the mock; `Game()` loads `addon/ForeverProtLogger/`); `unverified=False` calls
  `Mock.removeUnverified()` before anything is loaded, `keep_unverified=[...]` keeps the named
  entries (e.g. `["C_Timer.After callback firing"]`); `prelude` is Lua run before the
  addon's files (e.g. `"C_TooltipInfo.GetInventoryItem = nil"` to force a fallback the addon
  would otherwise capture at load time); `echo=True` also prints chat. `g.load_sv(text)`
  keeps all of these.
- Load order is the client's: the addon's files in `.toc` order (chunk names
  `@ForeverProtLogger/<file>`, called with the addon name and a shared namespace table), then
  the SavedVariables file, then `ADDON_LOADED` (fired by `login()`).
- Observations: `g.chat`, `g.errors` (uncaught Lua errors: where, msg, traceback),
  `g.forbidden` (ADDON_ACTION_FORBIDDEN raised by the client), `g.logging_calls`,
  `g.warnings` (mock notes: unmodelled template, widget method or field), `g.popup_text()`
  (last text put into an EditBox), `g.static_popup()`, `g.accept_popup()`,
  `g.cancel_popup()`, `g.mock.itemRequests` (every request for an uncached item: id, time,
  frame).
- SavedVariables: `g.save_sv(path=None)` writes the DB in the client's format (CRLF, a
  leading empty line, `["key"] = value,`, array values bare, no tabs, floats at 14
  significant digits, functions and secret values skipped and listed in `g.sv_skipped`);
  `g.load_sv(text)` is a new session started from that text, as after `/reload`. The same
  file loaded twice is written with the same bytes; the real fixture comes back with the
  same lines in another order (the client's own hash order), the same line shapes, and the
  same data through `pipeline/lua_data.py` (`test_mock_selftest.SavedVariablesTest`).
- `parse_saved(text)` parses with `pipeline/lua_data.py`, as the project's Python side does: an empty
  table is `{}`, a table with keyless entries and other keys counts the keyless ones from 1, and every
  string escape is decoded. `saved_view(g.db())` rounds floats to the 14 significant digits the writer
  keeps, so `parse_saved(g.save_sv()) == saved_view(g.db())` is the round-trip check.
- `to_py()` turns a Lua table with keys exactly 1..n into a list, any other table into a
  dict (an empty table becomes `{}`), and a secret value into `harness.SECRET`.

`test_addon.py` conventions: every test ends with `assertClean(g)`: no entry in
`Mock.errors`, no secret anywhere in the DB (keys included), `DB.errors` empty unless the
scenario provokes one, snapshot and pull IDs increasing, no two adjacent snapshots with the
same hash unless the later one was forced, and no snapshot whose second lies inside a
recorded pull. Its failure message lists the mock's warnings.

## What the mock models

Every value in `wowmock.lua` carries a provenance comment: **LITERAL** (copied from the
probe output), **INFERRED** (the design says it worked on Forever, the detail wasn't
printed), **SYNTHETIC** (not in the probe; invented but shaped like the retail API or the
probe's records) or **ASSUMED** (an API the design doc lists as assumed).

- Sandbox. No `os`, `io`, `require`, `package`, `debug`, `dofile`, `loadfile`. WoW's
  library aliases (`strsplit`, `strtrim`, `strjoin`, `format`, `tinsert`, `wipe`, `bit`,
  `CopyTable`, `Mixin` ...). `string.format("%d")` works on values above 2^31.
- Clock and frames. Virtual. `GetTime()` starts at 12345.678 (ms resolution); `time()`
  at 2026-12-08 22:00:00 local (UTC-5, derived from the fixture's stored times) and ticks
  over at whole virtual seconds; `date()` uses that zone. `Mock.advance(seconds, step)` runs
  frames of `step` seconds (default `Mock.DEFAULT_STEP` = 0.025: a 50 ms frame would sit
  exactly on the design's "frame of 50 ms or less" clock-anchor bound, and float noise puts
  40 % of such frames above it). Each frame (SYNTHETIC order, as on retail): the clock moves,
  timers due by then run in due order (creation order on a tie; a timer created during a
  frame runs at the earliest in the next one, `After(0)` included), then every shown
  frame's `OnUpdate(elapsed)`.
- Errors. Event handlers, scripts, timer callbacks and slash handlers each run in a
  protected call; an error goes to `Mock.errors` and to the error handler
  (`seterrorhandler`), never swallowed; an error in the error handler is recorded too.
  `StaticPopup_Show` and `SetFormattedText` format with `string.format` and fail on a secret.
- Secret values. `UnitPower` and `UnitPowerPercent` are secret always, for every unit
  (LITERAL, probe 0.1.3 l.39, l.239-240). In combat (SYNTHETIC beyond the design's
  "secret in combat"): `UnitHealth` of the player and the target, every aura field except
  `auraInstanceID` (also inside `UNIT_AURA` payloads; `points` entries too) while
  `Mock.secretAurasInCombat` (default), `UnitThreatSituation` and
  `UnitDetailedThreatSituation` with a target, and `IsInInstance()` if
  `Mock.secretInstanceInCombat`. A secret is a sentinel: `issecretvalue` is true; `type`
  gives the kind (`"number"`, `"string"`); arithmetic, concatenation, `<`/`<=`, `#`,
  indexing, calls and `secret == secret` raise an error containing "secret"; `tonumber`,
  `math.*` and `string.format` raise "attempt to perform numeric conversion on a secret
  number value"; `tostring` returns a secret *string* (the 0.1.3 probe's `<secret>` output
  is produced that way). `Mock.isSecretAnywhere(t)` returns the path of the first secret
  inside `t`, keys included (`g.secret_path()` for the DB).
- Frames. `CreateFrame` with Frame, Button, CheckButton, EditBox, ScrollFrame,
  GameTooltip, Slider, StatusBar, MessageFrame ...; templates `GameTooltipTemplate`
  (LITERAL), `BasicFrameTemplate(WithInset)`, `BackdropTemplate` (adds `SetBackdrop` and
  the other backdrop methods; plain frames have none) and `UIPanelScrollFrameTemplate`
  (INFERRED: the 0.1.x popup showed), close and panel buttons (any other template is a
  plain frame, with a warning). Widget methods in three tiers: the ones the mock implements;
  real retail widget methods it does not model (a no-op returning nothing, with a warning);
  anything else is nil (as on the client: calling it fails) with a warning. Scripts
  (`OnEvent`, `OnUpdate` while shown, `OnShow`, `OnHide`, `OnClick`, `OnTextChanged` ...),
  show/hide, parent/child, global names, `UISpecialFrames`, chat (`print`,
  `DEFAULT_CHAT_FRAME:AddMessage` go to `Mock.chat`).
- Events. `RegisterEvent`, `RegisterUnitEvent`, `UnregisterEvent`; dispatch in
  registration order. Known events: those probe 0.1.3 registered OK (LITERAL), `PLAYER_LOGIN`,
  `ADDON_ACTION_FORBIDDEN`/`ADDON_ACTION_BLOCKED` (the 0.1.1 release used them), the load
  and logout events (`ADDON_LOADED`, `VARIABLES_LOADED`, `PLAYER_LOGOUT`,
  `PLAYER_LEAVING_WORLD`) and `BANKFRAME_CLOSED` (ASSUMED). Registering any other event
  raises the client's error text ("Attempt to register unknown event", LITERAL from probe
  0.1.2 l.205), with a warning saying whether it is a retail event (`F.SYNTHETIC_EVENTS`,
  e.g. `GET_ITEM_INFO_RECEIVED`, `BAG_UPDATE`, `UNIT_HEALTH`) or unknown everywhere. This is
  stricter than the client may be: the probe only proves the events it tried. A test that
  needs one calls `Mock.allowEvents{...}` or `Mock.allowSyntheticEvents()`; `Mock.fire` of
  an unknown event raises. Registering `COMBAT_LOG_EVENT_UNFILTERED` raises no Lua error; it
  is not registered and `ADDON_ACTION_FORBIDDEN(addon, func)` fires (CHANGELOG 0.1.1; the
  `func` string, "UNKNOWN()", is SYNTHETIC).
- Timers. `C_Timer.After` and `NewTicker` exist (LITERAL), `NewTimer` (SYNTHETIC);
  handles with `Cancel`/`IsCancelled`. That a callback fires is ASSUMED.
- Slash commands (`SlashCmdList`, `SLASH_*n`), **StaticPopup** (ASSUMED),
  `LoggingCombat` (read and same-state set LITERAL; switching ASSUMED; with
  `Mock.loggingAllowed = false` a switch is forbidden), `GetCVar` (`Mock.cvars`),
  combat lockdown (`InCombatLockdown()` is still false inside `PLAYER_REGEN_DISABLED`
  handlers, like the client; `UnitAffectingCombat` is already true).
- Game data. The probe's character (Phiir, level 46 Paladin): build, stats, ratings,
  resistances, the 103-slot spellbook with tooltips (C_TooltipInfo has no injected lines;
  the GameTooltip gets the `SpellID`/`ItemID`/`IconID` lines another addon adds), the trait
  tree (1100, 51 nodes, 14 ranked, 37 points; unranked node positions SYNTHETIC, giving the
  design's "0/25/12"), slots 16 and 17 with their links, stats and tooltips (slot 17's
  transmog lines and slot 16's "Equipment Sets: |cFFFFFFFFProtection|r" LITERAL; the sell
  price is text with `|A:coin-…|a` atlases in GameTooltip and an empty line in C_TooltipInfo,
  LITERAL for slot 17, by analogy for slot 16), the six auras, bags (backpack with the
  Hearthstone), instance info, GUIDs. The rest of the gear, the bag and bank contents,
  temporary enchants and most descriptions are SYNTHETIC. Everything the probe printed as
  MISSING is nil.
- Controls (`Mock.*`, also `g.<name>(...)`): `enterCombat`/`leaveCombat`,
  `setTarget`/`clearTarget`, `setInstance(def)`/`leaveInstance` (fire
  `PLAYER_ENTERING_WORLD(false, false)` then `ZONE_CHANGED_NEW_AREA`), `setZone`,
  `setLogging` (no event, no call), `setCooldown`, `setDurability`, `setUncached(id)` (item
  info nil until requested, then loaded 1 s later), `setUncached(id, "never")` (never
  loads), `setUncached(id, false)`, `equip`, `setBagItem`, `setTransmog(slot, name|nil)`,
  `setEquipmentSet(slot, name|nil)`, `setTempEnchant(slot, name|nil, seconds)` (the time
  left in the client's `ITEM_ENCHANT_TIME_LEFT_*` formats: "(50 min)", "(1 hour)",
  "(2 hrs)"), `openBank`/`closeBank`, `addAura`/`removeAura`/`auraHole`, `setTalentRank`,
  `setTalentsReady`, `learnSpell`, `setLevel`/`levelUp`, `die`/`revive`, `setHealth`,
  `setResting`, `logout`, `fire(event, ...)`; flags `secretAurasInCombat`,
  `secretInstanceInCombat`, `stagedTalents`, `loggingAllowed`, `cvars`. Each control fires
  the events the client would.
- Assumed APIs. `Mock.UNVERIFIED` lists 40 APIs and behaviours that the 0.2.0 addon design
  treated as unconfirmed on the client, in the order that design listed them. 36 of them
  have since been confirmed (the design doc's "Confirmed by 0.2.0" paragraph) and 4 are
  still listed in its "Assumed" paragraph; `test_mock_selftest` checks both lists against
  the design doc. The mock provides them all; `Mock.removeUnverified(keep)`
  (`Game(unverified=False)`) takes each away as the real client would lack it: a missing
  function becomes nil; one the probe showed exists (`UnitDefenseSkill`,
  `GetExpertisePercent`, `GetNumUnspentTalents`, the `C_Traits`, `C_SpecializationInfo` and
  `C_RestrictedActions` ones) stays but raises when called; the `ITEM_ENCHANT_TIME_LEFT_*`
  and `TRANSMOGRIFIED_HEADER` strings become nil (the tooltips keep their text); no
  `C_Timer` callback ever runs; `LoggingCombat` can no longer switch;
  `UnitDetailedThreatSituation` returns nothing in combat too; `BANKFRAME_CLOSED` becomes
  an unknown event. Nothing the probe confirmed is in the list.

## What it does not model

- The combat log and anything derived from it. Pull data comes from the client's log file,
  which the Python scripts parse.
- Taint and protected functions in general: only CLEU registration and a forbidden
  `LoggingCombat` switch raise `ADDON_ACTION_FORBIDDEN`.
- Secrecy beyond the cases above. `secret == number` is false instead of an error (Lua 5.1
  calls `__eq` only for two userdata), and a secret can be used as a table key (but
  `isSecretAnywhere` finds it there).
- Drawing and layout: sizes, points, fonts and text wrapping are stored, never computed.
  The list of real widget methods is the retail API from memory (SYNTHETIC); a real method
  missing from it is reported as unknown.
- Events the real client fires on its own (login sends the sequence in `Game.login()`
  only) and event payloads other than what the controls send.
- Server latency, except the 1 s load of an item marked uncached.
- Other addons, other characters, realms, factions, races and locales (enUS only).
- How the real client writes SavedVariables beyond what the fixture shows (key order is
  Lua's `next()` order; floats use 14 significant digits; neither is confirmed).

The studies have their own tests: `python -m unittest discover -s research/tests`.

## Fidelity check

`test_mock_fidelity.py` loads `fixtures/ForeverProtLogger-0.1.3.lua` into the mock, logs in,
runs `/fpl probe` and compares `ForeverProtLoggerDB.probe.lines` with
`docs/probe/probe-0.1.3.txt` line by line (trailing spaces stripped). Every line must match,
global-name searches, namespace key dumps and event fire counts included; the only allowed
difference is line 1 (the date and time the probe ran). The popup must show the probe text
without a "popup failed" line. The same comparison runs a second time after
`Mock.removeUnverified()`: the probe only lists names, so taking the assumed APIs away must
not change a line.

All 305 lines match except line 1, in both runs.

If the fidelity test fails, the mock is wrong: change the mock to match the probe text.
