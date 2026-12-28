# ForeverProtLogger

A WoW: Forever addon (`/fpl`) and Python companion scripts. Together they feed the Protection Paladin stat-weight model in `model/forever_prot_weights_model.py` from recorded game data instead of screenshots.

The [project vision](docs/project-vision.md) describes the local character simulator, encounter-specific gear scores in item tooltips, and rotation optimization. For work with Codex or Claude Code, see the [shared instructions](AGENTS.md), the [roadmap](ROADMAP.md) and the [project handoff](workflow/HANDOFF.md).

## Status

The addon records character snapshots, pull windows, threat samples and a bank scan, shows encounter gear scores in item tooltips, and shows a rotation panel with the next ability, a talent line and a prep list. A background task on the PC rebuilds the score, rotation and advice tables after each save. Forever blocks the combat-log event for addons, so per-pull combat numbers come from the native combat log.

Most in-game behavior since 0.5.7 is tested in the mock only. The [in-game checks](workflow/IN_GAME_CHECKS.md) list what still needs a look on the client, and the [handoff](workflow/HANDOFF.md) lists open work.

## Layout

```
addon/ForeverProtLogger/   the addon: Lua files in the order the .toc loads them, Bindings.xml
pipeline/                  PC scripts: log parser, export, score and rotation builders, reports, background refresh
model/                     stat-weight model, rotation search and the whole-pull simulator
config/                    constants.yaml (paths and game data), consumables.yaml, candidates/ (item lists)
research/                  optional simulator studies, with their own tests and an index of answers
tools/                     deploy.ps1, install-refresh-task.ps1, scripts for CI and the PC
tests/                     Lua 5.1 mock of the Forever client, addon tests, script and model tests
docs/                      user-guide.md, pc-tools.md, tools/, addon-design.md, savedvariables-schema.md, findings.md,
                           parser-validation.md, repo-standard.md, project-vision.md, prompt.md,
                           facts.md, model/ (model docs), probe/ (raw probe output)
workflow/                  PC.md, HANDOFF.md (open work), IN_GAME_CHECKS.md
.github/workflows/         tests.yml: tests and linters on pushes to master and on pull requests
inputs/                    local exports, tables and reports (generated, gitignored)
```

[PC tools](docs/pc-tools.md) describes each script, and the [repository standard](docs/repo-standard.md) says where new files go.

## Install

1. Run `tools\deploy.ps1`. It copies `addon\ForeverProtLogger\` into `C:\Program Files (x86)\World of Warcraft\_forever_\Interface\AddOns\`. Use `-Destination` to specify a different addon folder.
2. The `.toc` declares `## Interface: 16001`, the same number other Forever addons use (client 1.60.1). If the game lists it as out of date, tick **Load out of date AddOns**.
3. Restart the game after the first install. After an update, `/reload` loads the new and changed files. The addon prints nothing at login unless debug mode is on (`/fpl debug on`); `/fpl` shows its status. On a fresh installation the first login snapshot follows about eight seconds later.

Everything the addon records stays in memory until you `/reload`, log out or disconnect. Only then does the game write `WTF/Account/<account>/SavedVariables/ForeverProtLogger.lua`.

The PC scripts find that file under the game folder named in `config/constants.yaml` (`paths.forever_root`), taking the most recently written one when several accounts have it. With the game installed elsewhere, or to pick an account, write the paths in `config/local.yaml`, which git ignores. That file also names your character (`pipeline/game_paths.py` lists the keys).

## Use

- [User guide](docs/user-guide.md): gear scores in tooltips, the rotation panel, the `/fpl` commands and what the addon records.
- [PC tools](docs/pc-tools.md): the combat log parser, the model inputs export, the reports, the background refresh and every script's options.

After a dungeon run, type `/reload`. The background refresh (`tools\install-refresh-task.ps1` installs it) rebuilds the tables from the save, and the next `/reload` loads them. Every minute it also takes new commits of the `release` branch, tests them and installs the addon; `/reload` loads the update.

## Reference

- [SavedVariables schema](docs/savedvariables-schema.md): every field the addon saves, and how API calls are marked confirmed or assumed.
- [What the Forever client showed](docs/findings.md): the API probe and the first dungeon run.
- [Game facts](docs/facts.md): the game facts the model uses, how sure each is and what would change it. The December research reference they came from is in the [archive](docs/archive/README.md).
- [Addon design](docs/addon-design.md), [parser validation](docs/parser-validation.md) and the [project vision](docs/project-vision.md).

## Tests

`tests/` holds a Lua 5.1 mock of the Forever client, built from the probe output, and tests that run the addon in it (load, schema upgrade, snapshots and dedupe, combat queueing, retries, export, secret values, autolog, pulls, reset, the probe, and what 0.2.0 showed on the client). Run them from the repo root:

```powershell
.venv\Scripts\python -m unittest discover -s tests -v
```

For a fresh checkout, follow the [test environment setup](tests/README.md#running) first.
