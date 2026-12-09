# Changelog

## 0.1.0 (2026-12-08): Phase 0, API probe

- Adds `/fpl probe`, which reports for every API the later phases need whether it is missing, raises an error, or works, with sample return values (full return lists, nils included). It covers build info, stats, talents, the spellbook and its tooltips, items and bags, auras, combat and unit APIs, and event registration.
- Adds `/fpl probe cleu`, which captures sample combat-log events involving the player so the argument layout can be confirmed.
- Adds a compatibility layer (`API.*`) that picks one variant of each call at login. Every choice is assumed until the probe output confirms it.
- Adds a copy popup (ScrollFrame + EditBox) with a chat fallback. Probe output is also saved to SavedVariables.
