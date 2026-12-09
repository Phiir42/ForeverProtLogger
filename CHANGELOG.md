# Changelog

## Unreleased (2026-12-08): combat log parser

- Per-pull summaries now come from the game's combat log file rather than the addon, because Forever blocks the combat-log event for addons.
- Adds `scripts/parse_combatlog.py`. It reads `COMBAT_LOG_VERSION` 22 advanced logs, splits them into pulls (5 s gap), and writes schema-1 pull records to `inputs/`. `--summary` prints the model's LOG inputs: incoming attack table, block bonuses by Holy Shield and Redoubt with standard errors, swing rate and size, specials, white swings, per-ability crits, misses and spell-power fits, casts and costs, mana gains, regen, and `OUT5_FRAC`.
- Disarmed white swings are left out of the white-swing table; they had looked like glancing blows.
- Adds `docs/parser-validation.md`, a comparison against the doc's numbers for the 5 Dec and 6 Dec logs.
- `constants.yaml` now holds the character GUID, the log format notes, pull thresholds, and the aura and ability names.
- Adds a repo `.venv` and `requirements.txt` (slpp, PyYAML, numpy).

## 0.1.3 (2026-12-08): second probe round

- **Fix:** booleans printed as `<boolean>`; they now print as `true` or `false`.
- **New probes:**
  - **Talents:** new-style trait trees (`C_ClassTalents` and `C_Traits` configs, trees, nodes, ranked nodes), plus `C_SpecializationInfo`.
  - **Tooltips:** `C_TooltipInfo` for spells and items, the corrected `SetSpellBookItem` argument, and the spell tooltip text.
  - **Restricted APIs:**
    - whether `LoggingCombat` may be called (it is set to the state it already has, so nothing changes);
    - the `C_CombatLog`, `C_DamageMeter` and `C_RestrictedActions` namespaces;
    - `UnitPowerPercent`.
  - **Searches:** global function names containing Defense, Expertise, Talent, Threat, CombatLog, Logging, Secret or Rating, and the `Enum.BagIndex` values.
- **Events:** `LEARNED_SPELL_IN_TAB`, which doesn't exist on Forever, is replaced by trying `LEARNED_SPELL_IN_SKILL_LINE`, `COMBAT_RATING_UPDATE`, `UNIT_STATS`, `PLAYER_LEVEL_CHANGED` and `SKILL_LINES_CHANGED`.
- `stripMarkup` now removes the new `|cnIQ3:` colour code in item links.
- Compatibility-layer choices are now marked as confirmed on Forever, and the README records what the probe found.

## 0.1.2 (2026-12-08): hidden ("secret") values

- **Fix:** the probe crashed at `UnitPower(player,0)`, which returns a hidden ("secret") value on Forever even out of combat. Rounding it is not allowed and taints execution. The formatter now checks with `issecretvalue` first and shows `<secret>`, or `<secret:text>` if `tostring` is allowed.
- Each probe section now runs on its own, and so does each call's formatting, so one failure costs a single line or section instead of the whole probe.

## 0.1.1 (2026-12-08): blocked combat-log event

- **Fix:** `/reload` raised `ADDON_ACTION_FORBIDDEN` because the login loop registered `COMBAT_LOG_EVENT_UNFILTERED`, which the Forever client blocks for addons, as the 12.x retail engine does. That event is now tried only by `/fpl probe cleu`.
- The probe now records which call the client blocked: it listens for `ADDON_ACTION_FORBIDDEN` / `ADDON_ACTION_BLOCKED` and shows the call that was running. A blocked call doesn't raise a Lua error, so `pcall` alone missed it.
- The probe now also checks for `C_DamageMeter`, `issecretvalue` and `C_RestrictedActions`, the 12.x replacements and restrictions.
- Event handlers now run under `pcall`, so a failed combat sample can't break the addon.

## 0.1.0 (2026-12-08): Phase 0, API probe

- Adds `/fpl probe`, which reports for every API the later phases need whether it is missing, raises an error, or works, with sample return values (full return lists, nils included). It covers build info, stats, talents, the spellbook and its tooltips, items and bags, auras, combat and unit APIs, and event registration.
- Adds `/fpl probe cleu`, which captures sample combat-log events involving the player so the argument layout can be confirmed.
- Adds a compatibility layer (`API.*`) that picks one variant of each call at login. Every choice is assumed until the probe output confirms it.
- Adds a copy popup (ScrollFrame + EditBox) with a chat fallback. Probe output is also saved to SavedVariables.
