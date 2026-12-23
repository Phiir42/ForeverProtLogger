# Repository standard

The rules this repository follows for layout, linting, documents and generated files, with the source of each
rule. [AGENTS.md](../AGENTS.md) covers writing style, review and handoff. The last section lists where the
repository does not meet these rules yet.

## Layout

- One directory per kind of thing: `addon/ForeverProtLogger/` holds only what the game loads, `pipeline/` the
  scripts a person or the refresh task runs, `model/` the model and simulators, which read no local data (only
  tracked files under `config/`) and have no command line except the stat-weight model's own (`model_modes.py`,
  which the [project brief](prompt.md) asks for; `tests/test_import_graph.py` checks both), `config/`
  data that people edit, `tools/` PowerShell and shell scripts for the PC, `tests/` every test and fixture, `docs/` documents.
- The addon folder carries the addon's name and holds the `.toc`, the Lua files in load order and `Bindings.xml`.
  Addon projects that publish to CurseForge or Wago describe their package in `.pkgmeta` and build it with the
  [BigWigs packager](https://github.com/BigWigsMods/packager). This addon is private and installed by
  `tools/deploy.ps1`, which copies the folder, so it has no `.pkgmeta`. Add one if the addon is ever published;
  its `ignore` list would name the tests and documents.
- Python has no install step. `pipeline` and `model` are packages, and every import of checkout code names its
  package (`from pipeline import fpl_common`, `from model.pull_sim import Pull`); a module uses no other module's
  underscore names, and model/ imports nothing from pipeline/ (`tests/test_import_graph.py` checks all three). A
  script run as a file (`python pipeline/x.py`) starts with `if not __package__: import _paths`, which puts the
  checkout root first on the import path; `tests/checkout_paths.py` does the same for the tests. The common advice for a Python library is a `src/` package installed into the environment
  ([Real Python, project layout](https://realpython.com/ref/best-practices/project-layout/)). It is not followed
  here because every worktree shares one virtual environment, and an editable install would point all of them
  and the refresh task at one checkout.
- A script in `pipeline/` has a module docstring that says what it reads and writes, and every command-line flag
  of a script in `pipeline/` or `model/` has a line in a [PC tools](pc-tools.md) page under `docs/tools/`, in the
  section whose heading names the script (`tests/test_docs_flags.py` checks this).
- Split Lua and Python files by responsibility before they exceed 1,000 lines. Functions in both languages
  have a 100-line limit, including anonymous callbacks. `tests/test_size_limits.py` checks both limits.
- Ruff reports functions above 20 branches. Radon includes boolean operators and reports complexity above 25
  or the existing allowance in `tests/test_complexity.py`. Both are advisory. Keep the file and function size tests.
- `mypy` checks `pipeline/` and `model/` in CI, as on Linux and as on Windows (`[tool.mypy]` in `pyproject.toml`).
  It checks function bodies by default. The first override requires complete signatures. The second lists
  modules where mypy still skips unannotated bodies. Remove a module from that list when both platforms
  pass. Use a dataclass or a `TypedDict` for a record passed between functions.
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
  those are left off until the existing code is brought to them, because they would reformat most files.
- Python dependencies carry a lower and an upper bound (`pipeline/requirements.txt`,
  `tests/requirements-test.txt`), so a new major release cannot change the refresh that runs unattended.
  `requirements.lock` pins those ranges to exact versions with hashes for every supported Python
  (`uv pip compile requirements.in --universal --python-version 3.11 --generate-hashes -o requirements.lock`);
  CI and the PC install from it with `--require-hashes`. `requirements-dev.lock` pins ruff, coverage, radon and mypy the same way.
- The [test workflow](../.github/workflows/tests.yml) has one Ubuntu job (Python 3.11) that blocks a merge: Ruff, mypy
  for both platforms when Python changed, Luacheck when Lua changed, then the tests, a few modules at a time on every
  core. [Path rules](../tools/changed_parts.py) choose them. Markdown alone runs the documentation, version, facts and
  owner-rule tests. Addon changes with only known tests and Markdown run the addon suite and the mock performance
  scenarios. A change under `research/` runs that folder's own tests, and no other change does. Everything else runs
  the full suite.
- A Windows job blocks the merge as well when the change touches the PC service, code that starts or ends processes or
  replaces files, PowerShell, the locked packages, a workflow, or a test of those. It runs only their tests
  ([list](../tools/changed_parts.py), [runner](../.github/windows_tests.py)), the Git integration classes in a second
  process beside the rest. They may change neither the checkout's `inputs/` nor a stand-in game folder where the
  settings lead. Changes under `.github/` require fresh checks on master.
- After merge the [gate](../tools/ci_gate.py) checks for a successful PR workflow from this repository with
  the same parents, tree and required jobs. Direct pushes, different bases, workflow or verification changes
  and missing evidence run fresh checks. The PC service still requires a successful master gate and local checks.
- Run [diagnostics](../.github/workflows/diagnostics.yml) manually on a development branch for Python 3.13
  on Ubuntu and Windows and the Python 3.11 coverage report. Its 82% floor applies to that report only.
  Use a branch commit away from an installation in progress because the PC service checks all jobs on a commit.
- Lua is checked with [luacheck](https://github.com/lunarmodules/luacheck), the linter WoW addon projects use,
  configured in `.luacheckrc` for Lua 5.1 with the client calls the addon reads and the globals it defines. Run
  `luacheck addon` from the root. A new client call or addon global is added to `.luacheckrc` in the change that
  introduces it.
- Follow [AGENTS.md](../AGENTS.md) for review, merge and ordinary prose changes.
- Unused code is deleted, not commented out or kept for later. Git keeps it.

## Documents

Each document has one job, following the split between tutorials, how-to guides, reference and explanation
described by [Diátaxis](https://diataxis.fr/) and GitHub's
[documentation guide](https://github.blog/developer-skills/documentation-done-right-a-developers-guide/).

| Document | Job |
|---|---|
| `README.md` | What the project is, its status in a few sentences, layout, install, links. Under two screens. |
| `ROADMAP.md` | The current milestones in order, each with the measure that says it is done. |
| `docs/user-guide.md` | What the addon shows in game, its commands and what it records. |
| `docs/pc-tools.md` | Index of the script pages. |
| `docs/tools/*.md` | Every script, by group: what it does, its flags, how to run it. |
| `docs/addon-design.md`, `docs/savedvariables-schema.md`, `docs/model/` | How the addon, its saved data and the model work. |
| The [archive](archive/README.md) | History: dated validation records, older changelog pages, review records, the text-change record and the December research reference. A comment that cites `archive validation/<date>.md` means that file there. Never read it as current fact. |
| `config/facts.yaml`, `docs/facts.md` | The register of current game facts, with confidence, evidence and what would change each; the page is generated from the register. |
| `docs/findings.md`, `docs/parser-validation.md` | Client observations and current measurements. |
| `CHANGELOG.md` | What changed for someone using the addon or scripts, per version. Older pages are in the archive. |
| `workflow/COORDINATOR.md` | Coordinating workers, pauses and audits. |
| `docs/advice-rules.md` | Rules for evidence, advice, scores and sources, and the accuracy benchmark. |
| `docs/addon-rules.md` | Rules for the addon and its versions. |
| `workflow/PC.md` | Where work runs, keeping tests away from live files, holds, usage readings and the PC pause. |
| `workflow/HANDOFF.md` | Open work only. An entry is removed when its work is merged or settled. |
| `workflow/IN_GAME_CHECKS.md` | Behavior tested in the mock that still needs a look on the client. |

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
- Each of those tables has a `format` number (`TABLE_FORMATS` in `pipeline/generated.py` and in
  `ForeverProtLogger.lua`). Raise it in both when a change to a table's layout could be misread by the other
  side (a field renamed, removed or given another meaning); the addon then sets aside a table in another format
  until the PC rebuilds it. Adding a field the addon can ignore needs no new number.
- Game logs and SavedVariables stay on the PC. A test that needs recorded data reads a small tracked fixture in
  `tests/fixtures/` or skips when the local file is missing. A fixture cut from a log or SavedVariables replaces
  every player's name and GUID, as `tests/make_replay_fixture.py` does for `tests/fixtures/replay/`.
- A fixture whose bytes matter has its line endings fixed in `.gitattributes`.

## Addon cost

The addon runs in the game's frame loop, so its work per minute is measured, not estimated.
`tests/measure_scenarios.py` plays six scenarios in the mock and counts the Lua lines the addon runs and the
kilobytes its handlers allocate. These are relative figures from the mock, not frame time on the client.

| Scenario, 60 s | Lines at 0.5.68 | Lines at 0.5.69 | Lines on 17 Dec | KB at 0.5.68 | KB at 0.5.69 | KB on 17 Dec |
|---|---:|---:|---:|---:|---:|---:|
| Idle in town | 81,014 | 77,013 | 42,242 | 352 | 294 | 221 |
| Dungeon, out of combat | 88,894 | 84,899 | 57,637 | 566 | 504 | 434 |
| Pull with 3 mobs | 772,611 | 405,870 | 344,390 | 4,588 | 2,221 | 1,750 |

The scenarios answer `C_Spell.IsSpellUsable` and send a power event every half second in the pull, so the advice's
usability checks run as they do in game. Before 0.5.69 the scenarios had no
such call; on those, the pull ran 236,900 lines and 877 KB on 10 December (`959516e`) and 449,011 lines and
2,367 KB at 0.5.68.

The PC archive retains older snapshots. The addon keeps 30 and has no dedicated mana recorder.
See the [0.5.127 mock comparison](archive/validation/2026-12-16.md#addon-work-per-minute).

- A change to code that runs on every panel refresh or every frame (`RotationPanel.lua`, `RotationAdvice.lua`,
  `RotationProfile.lua`, `RotationButtons.lua`, the `OnUpdate` handlers) reports the pull scenario before and
  after in its pull request.
- Code on those paths defines no function inside a function that runs per pass, and reuses its working tables.
  State that several helpers share is kept in
  file-level locals (`pk...` in `RotationAdvice.lua`, the count's state in `RotationProfile.lua`).
- A recorder added for one measurement is removed when the measurement is done.

## Where the repository does not meet this yet

- `pull_chain.py` tests fixed cast lists and recovery gaps with the payment audit in `model/cast_replay.py`.
  The performance and rotation reports use event simulations for their priority comparisons. The chain
  diagnostic still estimates threat and prevention analytically when it compares recorded schedules.
- The analytical model still supplies weapon and item effect comparisons, set searches, and fallback weights
  for bands without usable trials. The event simulator supplies the live stat weights when those trials exist.
- Most tests that compare the parser and the simulator with recorded logs need the owner's logs and
  SavedVariables, so CI skips them (29 tests). CI runs one such comparison: `tests/test_replay_fixture.py` exports
  and replays 7 Maraudon pulls from the anonymised 10-minute fixture.
