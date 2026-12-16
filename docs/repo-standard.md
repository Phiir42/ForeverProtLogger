# Repository standard

The rules this repository follows for layout, linting, documents and generated files, with the source of each
rule. [AGENTS.md](../AGENTS.md) covers writing style, review and handoff. The last section lists where the
repository does not meet these rules yet.

## Layout

- One directory per kind of thing: `addon/ForeverProtLogger/` holds only what the game loads, `pipeline/` the
  scripts a person or the refresh task runs, `model/` the model and simulators, which read no local data (only
  tracked files under `config/`) and have no command line except the stat-weight model's own (`model_modes.py`,
  which the [project brief](prompt.md) asks for; `tests/test_import_graph.py` checks both), `config/`
  data that people edit, `tools/` PowerShell for the PC, `tests/` every test and fixture, `docs/` documents.
- The addon folder carries the addon's name and holds the `.toc`, the Lua files in load order and `Bindings.xml`.
  Addon projects that publish to CurseForge or Wago describe their package in `.pkgmeta` and build it with the
  [BigWigs packager](https://github.com/BigWigsMods/packager). This addon is private and installed by
  `tools/deploy.ps1`, which copies the folder, so it has no `.pkgmeta`. Add one if the addon is ever published;
  its `ignore` list would name the tests and documents.
- Python has no install step. `pipeline/_paths.py` and `tests/checkout_paths.py` put the checkout on the import
  path. The common advice for a Python library is a `src/` package installed into the environment
  ([Real Python, project layout](https://realpython.com/ref/best-practices/project-layout/)). It is not followed
  here because every worktree shares one virtual environment, and an editable install would point all of them
  and the refresh task at one checkout.
- A script in `pipeline/` has a module docstring that says what it reads and writes, and every command-line flag
  of a script in `pipeline/` or `model/` has a line in a [PC tools](pc-tools.md) page under `docs/tools/`, in the
  section whose heading names the script (`tests/test_docs_flags.py` checks this).
- A Lua file or Python module is split by responsibility before it passes 1,000 lines, and a Python function
  before it passes 100. This is a project rule, set after `Rotation.lua` grew past 3,000 lines (it is eight
  `Rotation*.lua` files now). `tests/test_size_limits.py` checks both and lists the files and functions that were
  over when the limits became tests; a listed one may shrink but not grow.
- Imports form no cycle, counting imports inside functions, and no `model/` module imports a `pipeline/` one.
  Code that two scripts share lives in a module that neither script is; `generated.py` (file writes and the Lua
  encoder) is the example. `tests/test_import_graph.py` checks both rules.
- Two modules do not answer the same question. A new script that overlaps an existing one replaces it or
  extends it in the same change.

## Linting and tests

- Python is checked with [ruff](https://docs.astral.sh/ruff/), configured in `pyproject.toml`: syntax errors,
  undefined names, unused imports and unused variables (`E9`, `F`), likely bugs (`B`, `PLE`) and `noqa` comments
  that suppress nothing (`RUF100`). Run `ruff check .` from the root. Five `B` rules that flag style in working
  code are ignored there, each named with its reason. Guides for new projects also enable `I` and `UP`
  ([KDnuggets, Python project setup 2026](https://www.kdnuggets.com/python-project-setup-2026-uv-ruff-ty-polars));
  those are left off until the existing code is brought to them, because they would reformat most files. CI
  installs one minor version of ruff, since a newer one can add checks to a selected group.
- Python dependencies carry a lower and an upper bound (`pipeline/requirements.txt`,
  `tests/requirements-test.txt`), so a new major release cannot change the refresh that runs unattended.
- Lua is checked with [luacheck](https://github.com/lunarmodules/luacheck), the linter WoW addon projects use,
  configured in `.luacheckrc` for Lua 5.1 with the client calls the addon reads and the globals it defines. Run
  `luacheck addon` from the root. A new client call or addon global is added to `.luacheckrc` in the change that
  introduces it.
- CI (`.github/workflows/tests.yml`) runs the unit tests on Windows and both linters on Linux for every pull
  request. A change merges with all three green.
- Unused code is deleted, not commented out or kept for later. Git keeps it.

## Documents

Each document has one job, following the split between tutorials, how-to guides, reference and explanation
described by [Diátaxis](https://diataxis.fr/) and GitHub's
[documentation guide](https://github.blog/developer-skills/documentation-done-right-a-developers-guide/).

| Document | Job |
|---|---|
| `README.md` | What the project is, its status in a few sentences, layout, install, links. Under two screens. |
| `docs/user-guide.md` | What the addon shows in game, its commands and what it records. |
| `docs/pc-tools.md` | Index of the script pages. |
| `docs/tools/*.md` | Every script, by group: what it does, its flags, how to run it. |
| `docs/addon-design.md`, `docs/savedvariables-schema.md`, `docs/model/` | How the addon, its saved data and the model work. |
| `docs/findings.md`, `docs/parser-validation.md`, `docs/validation/` | Client observations, current measurements and dated validation archives. |
| `CHANGELOG.md`, `docs/changelog/` | What changed for someone using the addon or scripts, per version; older entries in dated archive pages. |
| `workflow/HANDOFF.md` | Open work only. An entry is removed when its work is merged or settled. |
| `workflow/IN_GAME_CHECKS.md` | Behavior tested in the mock that still needs a look on the client. |
| `workflow/review-*.md` | Review records the handoff links to: who reviewed which commits, the findings and which were addressed. |
| `workflow/TEXT_CHANGES.md` | The in-game wording changes of one text pass (old -> new, for the owner to veto) and the terms new text uses. |

- A fact is written in one document and linked from the others.
- Put new measurements in [parser validation](parser-validation.md). When moving earlier results to the
  [archive](parser-validation.md#archive-index), link directly to the new location and keep the original
  fragment as a named anchor in the index. The documentation link test checks internal Markdown links.
- The changelog follows [Keep a Changelog](https://keepachangelog.com/en/2.0.0/): newest version first, one
  entry per version with its date, changes grouped by kind, written for a reader and not copied from commit
  messages. Test counts, file lists and what was verified belong in the commit or pull request.
- A decision that later work depends on is recorded where the thing it governs is documented (the design, the
  model docs or this file), with its reason. The repository keeps no separate decision-record folder.

## Generated and local files

- Nothing generated is committed. `inputs/` (exports, reports, the `*Data.lua` tables), virtual environments
  and tool caches are in `.gitignore`. The addon loads `ItemScoreData.lua`, `RotationData.lua` and
  `AdviceData.lua`, which the PC builds and `deploy.ps1` or the refresh installs.
- Game logs and SavedVariables stay on the PC. A test that needs recorded data reads a small tracked fixture in
  `tests/fixtures/` or skips when the local file is missing. A fixture cut from a log or SavedVariables replaces
  every player's name and GUID, as `tests/make_replay_fixture.py` does for `tests/fixtures/replay/`.
- A fixture whose bytes matter has its line endings fixed in `.gitattributes`.

## Addon cost

The addon runs in the game's frame loop, so its work per minute is measured, not estimated.
`tests/measure_scenarios.py` plays six scenarios in the mock and counts the Lua lines the addon runs and the
kilobytes its handlers allocate. These are relative figures from the mock, not frame time on the client.

| Scenario, 60 s | Lines at 0.5.68 | Lines at 0.5.69 | KB at 0.5.68 | KB at 0.5.69 |
|---|---:|---:|---:|---:|
| Idle in town | 81,014 | 77,013 | 352 | 294 |
| Dungeon, out of combat | 88,894 | 84,899 | 566 | 504 |
| Pull with 3 mobs | 772,611 | 405,870 | 4,588 | 2,221 |

The scenarios answer `C_Spell.IsSpellUsable` and send a power event every half second in the pull, so the advice's
usability checks and the mana recorder in `Pulls.lua` run as they do in game. Before 0.5.69 the scenarios had no
such call; on those, the pull ran 236,900 lines and 877 KB on 10 December (`959516e`) and 449,011 lines and
2,367 KB at 0.5.68.

At 0.5.110 (15 December) the same scenarios ran 41,318, 56,806 and 393,167 lines and allocated 220, 441 and
2,344 KB, so the features added since 0.5.69 left the per-minute cost where it was. The largest single item left in
the pull is the mana recorder: its price reads allocate 548 KB of the pull's 2,344 KB in the mock, and its rows
were 0.63 MB of the 6.9 MB save on 15 December. The save itself is the largest memory item: the client keeps all of
it loaded, and 200 snapshots hold 5.7 MB of it.

- A change to code that runs on every panel refresh or every frame (`RotationPanel.lua`, `RotationAdvice.lua`,
  `RotationProfile.lua`, `RotationButtons.lua`, the `OnUpdate` handlers) reports the pull scenario before and
  after in its pull request.
- Code on those paths defines no function inside a function that runs per pass, and reuses its working tables.
  State that several helpers share is kept in
  file-level locals (`pk...` in `RotationAdvice.lua`, the count's state in `RotationProfile.lua`).
- A recorder added for one measurement is removed when the measurement is done. The mana recorder is such a
  recorder; its removal waits on the comparison described in the [handoff](../workflow/HANDOFF.md).

## Where the repository does not meet this yet

- `pull_chain.py` and `rotation_report.py` replay recorded pulls with the rate model (`rotation_search.py`) for
  the performance report's cast review and "Consecutive pulls", while `model/pull_sim.py` plays whole pulls event
  by event for "Encounter trials" and "Dungeon alternatives". Moving the first group to the pull simulator
  changes results and needs its own comparison on recorded runs.
- The in-game seal table comes from `seal_planner` on the rate model, and so does the boss opener when the event
  simulator's boss order keeps Seal of the Crusader.
- Changelog entries do not follow the rule above: most hold one paragraph with measurements instead of changes
  grouped by kind (Added, Changed, Fixed, Removed), and versions and dated script entries are interleaved.
  Entries from 16 December on use the groups.
- 29 modules with a command line are also imported by other modules (`pull_sim_report` by 17, `rotation_theory`
  by 13), against the shared-code rule above. `tests/test_import_graph.py` lists them in
  `SHARED_SCRIPTS`, which may only shrink; the shared functions belong in library modules that no command line
  lives in, as `fpl_build.py` is for `fpl_export.py` and `combatlog_pulls.py` for `parse_combatlog.py`.
- The rate model (`model/forever_prot_weights_model.py`, `rotation_search` with 8 importers, `rotation_theory`
  with 13, `seal_planner` with 5) still supplies the gear scores' rate weights and the orders above. The event
  simulator no longer imports it; both take armor and enemy crits from `ability_formulas.py`.
- No file is over 1,000 lines. Four Python functions are over 100 lines (the list in `tests/test_size_limits.py`): the
  rate model's `model`, `evaluate` and `simulate`, and `fpl_refresh.build_tables`.
  Lua function length is not checked; `ItemScores.lua`'s tooltip handler is about 390 lines and
  `RotationPanel.lua`'s `R.refresh` about 250.
- Most tests that compare the parser and the simulator with recorded logs need the owner's logs and
  SavedVariables, so CI skips them (29 tests). CI runs one such comparison: `tests/test_replay_fixture.py` exports
  and replays 7 Maraudon pulls from the anonymised 10-minute fixture.
