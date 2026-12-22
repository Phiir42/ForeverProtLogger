# Prompt for Claude Code: ForeverProtLogger addon + model feed

This is the original project brief, kept as a record. It assigns no work. Its setup steps, folder layout, phases and
chat output have been replaced. Follow [AGENTS.md](../AGENTS.md) where they differ.

Give Claude Code this file together with `forever-prot-model-files.zip`, and paste everything below the line as the prompt.

---

## Setup: the attached zip

I've attached `forever-prot-model-files.zip`. Before anything else:

1. Create a new repo folder for this project (ask me where if it isn't obvious) and `git init` it.
2. Unzip the archive into the repo root. It contains:
   - `model/forever_prot_weights_model.py`: the stat-weight model (the inputs this project must feed).
   - `model/forever-prot-stat-weights.md`: the living doc that explains every input, the formulas confirmed against logs, and the open questions.
   - `model/forever-prot-rotation.md`: ability costs, cooldowns and rotation, useful for spell IDs and what to record per ability.
   - `model/forever-dungeon-mob-levels.md`: mob levels per dungeon, for checking recorded attacker levels.
   - `reference/MidnightGatherLogger.lua` and `.toc`: my existing addon, for style and conventions only. Don't modify or ship it.
3. Keep `model/` tracked in git so later changes to the model show up as diffs. Add `reference/` to the repo too, but don't package it with the addon.
4. Confirm the layout to me in one line, then read the `model/` files fully before starting Phase 0.

Target layout:

```
<repo>/
  ForeverProtLogger/        the addon (ForeverProtLogger.lua, .toc)
  scripts/                  fpl_export.py, parse_combatlog.py, constants.yaml, requirements.txt
  model/                    from the zip
  reference/                from the zip
  inputs/                   generated JSON (gitignored)
  README.md, CHANGELOG.md
```

## Goal

Build a WoW: Forever addon, **ForeverProtLogger** (slash command `/fpl`), plus a Python companion script, so that my Protection Paladin's stat-weight model can be updated from data the game records instead of from screenshots I send by hand.

The model is `model/forever_prot_weights_model.py`. Its inputs are the `CHAR`, `FIGHT`, `TALENTS` and `ASSUMPTIONS` dicts at the top of the file. Every value there is tagged in comments as coming from the character sheet, a tooltip, a combat log (`LOG`) or an assumption. `model/forever-prot-stat-weights.md` explains each input, the formulas that were confirmed against logs, and the open questions. Read both files fully before you design anything. The aim is that **every input the model uses has an automatic source**, and that the open questions listed in the doc can be answered from recorded data.

Character: Phiir, Protection Paladin, level 46–47 at the time of writing, Alliance. I level often, swap gear after most dungeons, and retrain spell ranks.

## Platform facts and limits

- **WoW: Forever runs on a Classic-era style client with Blizzard's own changes** (new talents such as Shieldsworn, changed coefficients, new dungeons). Do not assume the API matches either Classic Era 1.15 or retail exactly. Phase 0 below exists to find out.
- **No file I/O.** An addon can only persist data through SavedVariables, which the client writes on logout, `/reload` or disconnect. The script reads `WTF/Account/<account>/SavedVariables/ForeverProtLogger.lua`. Ask me for the exact install path of the Forever client and account folder; don't guess it.
- **No clipboard API.** `CopyToClipboard` is restricted. For any in-game export, use a custom ScrollFrame + multi-line EditBox popup that the user can select-all and copy from, as in my MidnightGatherLogger.
- **SavedVariables size and load time matter.** Store per-pull aggregates, not every combat event. A raw-event ring buffer is fine for debugging if it is capped (e.g. last 2,000 events) and off by default.
- **The full native combat log is still the best raw source.** The addon should call `LoggingCombat(true)` on entering a dungeon or raid instance and `LoggingCombat(false)` on leaving (toggle with `/fpl autolog on|off`, default on), so `Logs/WoWCombatLog.txt` exists for every run. The addon's own summaries are for the quick path; the text log is for deep calibration.

## Conventions to follow (from my existing addon, `reference/MidnightGatherLogger.lua`)

- Single `ForeverProtLogger.lua` plus `.toc`. Header comment listing every slash command. `local VERSION` and `local SCHEMA_VERSION`; store `schema_version` and `addon_version` on every record.
- Initialise SavedVariables at `PLAYER_LOGIN`, not at load. Guard every event handler with `if not DB then return end`.
- Strip color markup (`|cff…|r`, `|H…|h`) before comparing any string.
- Aura iteration can have nil holes; don't stop at the first nil.
- Debug mode (`/fpl debug on`) gates diagnostic commands and verbose chat output. Normal mode prints one short line per snapshot or pull at most.
- Comments carry provenance: mark each API use as **confirmed on Forever** (after I run Phase 0) or **assumed**. Flag open questions inline.
- I test in game and paste output back to you verbatim. Prefer adding a diagnostic command over guessing at a fix. Keep confirmed and speculative code clearly separated.
- The Python side uses a virtual environment and `slpp` to parse SavedVariables. I'm on Windows with PowerShell (backtick for line continuation).
- Put every numeric constant the companion script needs (buff values, spell IDs, conversion factors) in one `constants.yaml`, not in code.

## Phase 0: API probe (build this first, then stop and wait for my output)

`/fpl probe` prints, for each API below, whether it exists and a sample return value. Use `pcall` so a missing or changed API can't break the addon.

- `GetBuildInfo()` (so we can set `## Interface:` correctly; also print `select(4, GetBuildInfo())`)
- Stats: `UnitStat` (all five, including the positive/negative buff split), `UnitArmor`, `UnitDefense`, `UnitAttackPower`, `UnitDamage`, `UnitAttackSpeed`, `UnitHealthMax`, `UnitPowerMax(…, 0)`, `GetDodgeChance`, `GetParryChance`, `GetBlockChance`, `GetShieldBlock`, `GetCritChance`, `GetSpellCritChance(2)`, `GetHitModifier`, `GetSpellHitModifier`, `GetSpellBonusDamage(2)`, `GetSpellBonusHealing`, `GetManaRegen`, `GetExpertise`, `GetCombatRating`/`GetCombatRatingBonus` (do they exist, and is any expertise or rating non-zero?)
- Talents: `GetNumTalentTabs`, `GetTalentTabInfo`, `GetNumTalents`, `GetTalentInfo` (print the full return list for one talent, since Forever's talents are custom), and whether `C_Traits` or `C_ClassTalents` exist
- Spells: `GetNumSpellTabs`, `GetSpellTabInfo`, `GetSpellBookItemName`, `GetSpellInfo` vs `C_Spell.GetSpellInfo`, `GetSpellPowerCost` vs `C_Spell.GetSpellPowerCost`, `GetSpellCooldown`, and whether `GameTooltip:SetSpellBookItem` works
- Items: `GetInventoryItemLink`, `GetItemInfo` vs `C_Item.GetItemInfo`, `GetItemStats`, `C_Container.GetContainerNumSlots` vs `GetContainerNumSlots`
- Auras: `UnitAura` vs `C_UnitAuras.GetAuraDataByIndex` (print one full aura record, including source unit and spell ID)
- Combat: `CombatLogGetCurrentEventInfo`, `UnitDetailedThreatSituation`, `LoggingCombat`, nameplate units (`NAME_PLATE_UNIT_ADDED`)

Write a compatibility layer (`local API = {}`) that picks the working variant of each call once at login, so the rest of the code doesn't branch.

## Phase 1: Character snapshots

A snapshot is a full record of the character at one moment. Take one automatically on `PLAYER_LEVEL_UP`, `PLAYER_EQUIPMENT_CHANGED` (debounced ~2 s, since a gear swap fires many events), `CHARACTER_POINTS_CHANGED`, `SPELLS_CHANGED` / `LEARNED_SPELL_IN_TAB`, and on `/fpl snapshot`. Skip a snapshot if a hash of its content matches the previous one. Don't snapshot in combat; queue it for `PLAYER_REGEN_ENABLED`.

Each snapshot contains:

1. **Header:** time, level, zone, in-instance flag, and whether a snapshot was taken out of combat with full health and mana.
2. **Sheet stats,** with the API's own base/buff split where available: max HP, max mana, the five stats (base, positive buff, negative buff), armor (base and effective), defense (base + modifier), dodge, parry, block chance, block value (`GetShieldBlock`), melee AP, melee crit, spell crit for Holy, hit and spell hit modifiers, expertise if present, Holy spell power, healing power, main-hand min/max damage and speed, mana regen (casting and not casting), resistances.
3. **Active auras** on the player, with spell ID, name, rank if shown, caster unit and whether the caster is me, stacks, remaining time. The companion script uses this to compute the **buff-independent** character (I want gear decisions made only with buffs I provide myself: Blessing of Kings, Righteous Fury, my aura and seal; never Fortitude, Divine Spirit, Blood Pact, camp buffs or other group buffs).
4. **Talents:** every talent in every tab with tab name, name, rank, max rank and position. Also the 0/24/12-style summary.
5. **Spellbook:** every spell with spell ID, name, rank, mana cost, cooldown, and the **full tooltip text** captured with a hidden scanning tooltip. Tooltip numbers (e.g. "29 Holy damage per swing", Holy Shield block %, Retribution Aura damage, Reckoning %) are model inputs, and Forever has changed them several times. Store the text; parse it in Python, not Lua.
6. **Equipped items,** slots 1–19: item link, item ID, enchant ID, suffix ID, random-property ID, item level, quality, `GetItemStats` output, and the full tooltip text (for "Equip:" lines such as block value, hit, defense, spell power, and set bonus lines with how many pieces are active).
7. **Bag items:** the same item fields for every bag slot that holds equippable gear (skip consumables and junk, but record consumable counts by item ID). Bank contents when `BANKFRAME_OPENED` fires, marked with when they were last seen.

## Phase 2: Combat summaries per pull

A **pull** starts on `PLAYER_REGEN_DISABLED` and ends on `PLAYER_REGEN_ENABLED`. Store one record per pull, aggregated from `COMBAT_LOG_EVENT_UNFILTERED` and unit events. These are the numbers the stat-weight doc calls `LOG`, so match its definitions.

**Pull context**
- Start time, duration, zone, instance name and difficulty.
- Mana at the start (as % and absolute), at the end, the minimum, and the time spent below 15%.
- Health at the start, the minimum, and whether I died.
- Distinct attackers that landed or attempted a hit on me (by GUID), their names, NPC IDs and levels. CLEU doesn't carry level, so keep a GUID → level cache filled from nameplates, target, mouseover and focus. Record "unknown" rather than guessing; skull-level mobs as -1.
- Active buffs on me at the start of the pull (spell IDs), so the script can tell buffed pulls from unbuffed ones.

**Incoming melee** (hits on me from NPC swings)
- Counts by outcome: miss, dodge, parry, block (full and partial), crit, crushing, ordinary hit. Count blocked hits with the blocked amount.
- Damage: sum, count and a small fixed histogram of landed amounts; the median unmitigated swing can be estimated in Python from the armor formula, so also record my armor at pull start.
- **Each outcome split by whether Holy Shield and/or Redoubt were active at that moment** (track my auras with `SPELL_AURA_APPLIED/REMOVED/REFRESH` by spell ID). This is how the model measures the Holy Shield and Redoubt block bonuses, which are an open question: the logs show below the tooltips' +30%.
- Swing timing so the script can compute swings per second landing on me.

**Incoming specials and spells**
- By spell ID and school: hits, damage, blocked, absorbed, resisted, and whether it was physical. The model needs the magic share and the physical non-swing share.

**My outgoing damage**
- White swings: count by outcome (hit, crit, miss, dodge, parry, glancing), damage, and the glancing average.
- Per ability by spell ID (Seal of Fury and other seal procs, Judgement, Holy Strike, Consecration ticks, Holy Shield damage, Retribution Aura, Exorcism, Hammer of Wrath, Mithril Shield Spike, trinket and enchant procs): casts, hits, crits, misses and resists, total and per-hit damage, and the crit multiplier observed. Record my Holy spell power at each cast or at pull start, so the script can fit `base + coefficient × SP`.
- Consecration: ticks per cast and the number of targets hit per tick.
- Reckoning extra attacks: count.

**Mana**
- Every mana spend by spell ID with its cost (from `UNIT_SPELLCAST_SUCCEEDED` paired with the power change, or from the cost API).
- Every `SPELL_ENERGIZE` / mana gain by spell ID (Shield Specialization refunds, Mana Spring, potions, Cannibalize or other racials).
- Regen intervals: time and mana gained while inside and outside the five-second rule (time since my last mana spend < 5 s or ≥ 5 s). The model's `OUT5_FRAC` and Spirit value depend on this.
- Casts per ability per pull, so the script can compute the share of cooldowns used (e.g. Consecration on 57% of its cooldowns).

**Threat** (only if `UnitDetailedThreatSituation` works on Forever): sample my threat on my target every 1 s during the pull, plus whether I held aggro on every mob attacking me. Keep it to summary values per pull (mean threat per second, times I lost aggro and on which mob).

Keep the last N pulls (default 300, configurable with `/fpl keep <n>`), dropping the oldest.

## Phase 3: Commands and export

- `/fpl` status: version, snapshots stored, pulls stored, last snapshot time, autolog state.
- `/fpl snapshot`, `/fpl pulls [n]` (one-line summary each), `/fpl reset [snapshots|pulls|all]` with a confirm dialog.
- `/fpl export`: opens the EditBox popup with the latest snapshot as compact JSON-like text, for when I want to paste a snapshot into a chat without logging out. Make sure no item link or color code survives into the text.
- Remind me in chat after a snapshot or a session of pulls that I need to `/reload` or log out before the data is on disk.

## Phase 4: Companion script

`fpl_export.py` (Python 3, venv, `slpp`):

1. Reads `ForeverProtLogger.lua` from the SavedVariables path in `constants.yaml`.
2. Builds the model's inputs from the latest snapshot and a chosen set of pulls (default: all pulls since the last level-up or gear change; flags `--since`, `--instance`, `--min-mobs`):
   - `CHAR`: from the snapshot. Write two versions: **as recorded**, and **buff-independent**, removing group and camp buffs using the aura list and a buff-value table in `constants.yaml` (Fortitude, Divine Spirit, Blood Pact, Mark of the Wild, camp buffs, etc., with values by rank). If an active buff isn't in the table, stop and list it rather than guess.
   - Block value: check the snapshot's `GetShieldBlock` against the doc's formula, `1.3 × (shield block + item block value) + Str/20 − 2`, and report the difference.
   - `FIGHT`: median attacker level, attackers per pull, swings per second landing on me, median pre-mitigation swing (from landed swings and my armor), physical share, and mob armor if it can be derived.
   - `TALENTS`: ranks from the snapshot; Holy Shield and Redoubt block bonuses measured from the per-buff block counts, with ± standard errors.
   - `ASSUMPTIONS`: spell power fits (base + coefficient × SP, with standard error) for every ability, crit rates and crit multipliers, miss rates by ability, mana costs, cooldowns, `OUT5_FRAC`, Shield Specialization refund per proc, start-mana distribution and pull lengths, glancing rate and size.
3. Writes `inputs/fpl_inputs_<date>.json`, with every value carrying its source (`snapshot`, `tooltip`, `pulls:n=…`, `constants.yaml`) and sample size.
4. Prints a **diff against the values currently hard-coded in the model**, flagging any change larger than its standard error. It must not edit the model's numbers itself.
5. Add an optional `--inputs <json>` flag to `forever_prot_weights_model.py` that overrides `CHAR`/`FIGHT`/`TALENTS`/`ASSUMPTIONS` from the JSON, and a per-pull mode that runs the model once per recorded pull (its start mana and length) and averages the weights, as the doc's method describes. Leave the defaults unchanged when no flag is passed.
6. A gear mode: score every equippable item in my bags and bank against what's equipped, using the general-purpose (buff-independent) weights, and print the upgrades.

A second script, `parse_combatlog.py`, is a stretch goal: compute the same pull aggregates from `WoWCombatLog.txt` so older logs can be used, and so the two sources can be checked against each other.

## Open questions the data should answer

Make sure the recorded data can settle these from the stat-weight doc:

- Holy Shield and Redoubt block bonuses vs their +30% tooltips (per-buff block counts; a single-mob test is the cleanest).
- Whether Forever has expertise on gear, and its conversion.
- Judgement's low crit rate (4.9% in one log).
- The block value formula, especially whether "+X block value" items are multiplied by Shield Specialization.
- Spirit's value between pulls (record time spent drinking between pulls and the mana gained).

## How to work

- Build Phase 0 first and stop. I'll paste the probe output; then build on what is confirmed.
- Then Phases 1–3 in game, with me testing each, then Phase 4.
- Write a README with install steps, commands, the SavedVariables schema (every field, its unit and source), and a CHANGELOG.
- Tell me which values in the model the addon still can't fill, and why.
