# Rules for the addon

Read this before changing the addon's Lua, its TOC or its version. Chris's decisions here are standing rules: ask before
changing one.

- Keep the addon's CPU and memory use as low as the features allow, and measure changes with
  `tests/measure_scenarios.py`.
- The addon prints no automatic chat lines unless `/fpl debug on` is set. The one exception is a line saying that the
  addon failed to start, when its own status display can't show it (`Ev.startFailed` in `Events.lua`).
- Support EllesmereUI action bars and panels.
- Show dispellable effects only on the addon's own frames. `CleanseOverlay.lua` makes its own `AuraContainer`
  frames over the Cleanse button and colours them by dispel type, as EllesmereUI does on its raid frames. Never
  write to, hook or reparent Blizzard's frames, because that taints them.
- Advice in combat is display only: no screen reading and no outside programs (Blizzard addon policy).
- Check in-game behaviour with the addon's silent self-checks (`SelfCheck.lua`, read by `pipeline/self_checks.py`)
  instead of asking Chris to test by hand. Keep the short list of what needs him in
  [in-game checks](../workflow/IN_GAME_CHECKS.md).

## Player-facing text

Write like an experienced WoW player. In combat, keep cues short and explain why the action matters now.
Name the relevant Seal or effect when known. Use familiar terms like AoE, threat, and defensives.
Use conversational sentences in explanations and run reviews. Keep settings and tooltips direct and factual.
Use Oxford commas. Apply the same rules to text generated on the PC.

Show useful numbers, such as potion thresholds and replay outcomes. Say “Cast Holy Shield more often”
instead of giving fractional casts per pull. Distinguish replay estimates from recorded events. Holy Shield
coverage counts incoming melee swings while the buff was active. Uptime measures elapsed time.

## Tests

- Say whether a result comes from the mock client or from the Forever client. The Lua mock accepts calls the client
  refuses in combat (secret values), so an addon change is unverified until a self-check or a save shows it.
- Lua that changes live advice, score display or combat cues ships with a regression test that runs the changed
  behaviour. Lua that changes what the addon records is checked against the pipeline's readers (`test_addon_records.py`,
  `test_fpl_export.py`, the self-check tests).

## Versions

- Lua changes join one pending version until the game has loaded it. Merges don't wait for play.
- The TOC's `## Version` is the only place the version is written (the addon reads it at load;
  `tests/test_version.py`). A change to the addon's Lua joins the version on master and adds its entries under that
  version's changelog heading, unless the game has already loaded that version; then it raises the version and adds
  the new heading. Just before merging, read master's TOC and the line at the top of `inputs/auto/in-game-checks.md`
  on the PC, which says whether the installed version was loaded in game. A version the line doesn't name has not
  been installed, so it is still pending. A change to the scripts or model alone gets a dated changelog heading and
  keeps the version.
- Each self-check names the build that ran it. `tools/deploy.ps1` writes the commit it installs from into the
  installed TOC as `## X-Build` (with `-modified` when the checkout's addon folder differs from it), and the session
  and pull rows of `SelfCheck.lua` record it with the version. `/fpl status` shows it.
