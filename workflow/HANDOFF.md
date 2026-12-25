# Project handoff

Chris decides which work to resume. Entries here record evidence and possible next steps.

Use this file when another agent needs to resume unfinished work. Include the
objective, branch or worktree, commit, and any uncommitted paths. Record what
was checked, what remains open, and the next action. Link to the relevant
diff, issue, or project document. Remove the entry when the work is resolved.

## Level 55 to 60 study: what is left, 25 December 2026

The study is finished; its assessment, guide and scripts are kept outside the repository. Nothing below has a branch in
progress, and none of it is authorized until Chris assigns it. The addon's interface is frozen until his next gameplay
feedback.

- **When a small loss is a Sell.** An item that wins no fight and is in no best set reads "Sell" however small its loss.
  [PR 635](https://github.com/Phiir42/ForeverProtLogger/pull/635) kept every item whose loss is inside its error. It
  was closed without merging, because about 60% of the Sells on 402 listed items, and over 90% of the weapon Sells,
  would have become Keep. Horns of Eranikus still read Sell with it, because mail has to win by its margin. Next: measure
  the error of the difference between two items over a whole run, instead of one margin for each pull size.
- **Blackmaw Hold's bosses.** The catalog (`config/dungeon_npcs.txt`) lists none, so its boss pulls hold elites. Public
  logs mark seven bosses, which hit a median 1.33 times as hard as its elite trash
  ([limits](../docs/parser-validation.md#who-the-projected-enemies-are-25-december-2026)). Next: add the seven with their
  logged health and hits. The terms of Warcraft Logs don't settle whether a table of single creatures may be published,
  so ask Chris before committing one. The dungeon's trash magic isn't corrected either (`pipeline/trash_magic.py`).
- **Libram of Fervor and the Lamellar gauntlets.** [PR 638](https://github.com/Phiir42/ForeverProtLogger/pull/638) is
  released, but the first tables after it still showed the old boss scores of +65 and +35. After the next PC build and
  `/reload` they should read about +22 and +13. If they don't, check that `pipeline/modifier_events.py` replaced the
  value table of the older method.
- **Argent Defender.** Its block effect is scored without the 20-second pause between activations, so its score is too
  high in large pulls. Next: add the pause to the item's effect and compare the scores with 5 or more enemies.
- **Agility at level 55.** The model takes 20 Agility for 1% critical chance (`AGI_PER_CRIT`), a level 60 value, until a
  save shows two Agility values at the new level. Until then Agility's critical chance counts about 9% too little.
- **Opening against 2 to 4 enemies at level 60.** The planner settles the order before the opening seal and picks Seal
  of Fury. In the simulator its survival cost is 0.9% higher and its threat 3% lower than with Seal of the Crusader and
  the earlier order. Next: compare order and opening together. It is worth doing before level 60.
- **Touch of the Grave's heal in dungeons.** On 565 logged heals, the standard elite health at the dungeon's level over that
  at the enemy's level fits better (average error 0.003) than the fitted exponent (0.005, `GRAVE_HEAL_EXPONENT` in
  `model/pull_rules.py`). The estimated effect is under 0.5% of the damage taken.
- **Privacy.** The repository contains details that identify the character, which the standing rules keep on the PC.
  They were there before this study. Chris decides whether to remove them. Removing them from master leaves them in the
  git history. The project's private notes say where they are.
- **Unexplained, no work planned.** With 5 or more enemies, "Save mana" can switch between full-rank and Rank 3
  Consecration from build to build, because the two tie. One prediction about the healer's mana failed: a tank's bad
  luck costs healers more on other players than the simulator charges.

## Interface redesign, 24 December 2026

Built, and checked on the mock client only. What to look at in game is in [in-game checks](IN_GAME_CHECKS.md). What the
pages can't show without new work on the PC is listed under "Windows and pages" in the
[addon design](../docs/addon-design.md); Chris has not assigned it.

## Worn slots the game can't name, 22 December 2026

`ItemEstimate.lua` `wornSlot` and its readers are verified on the mock client only. After the first sessions that load
it, read the self-check "Worn items readable" (how often each kind of missing answer happens, and whether it
recovers). A slot with only an icon counts as unread, and its snapshot stays incomplete, unless the icon is the slot's
own background (`GetInventorySlotInfo`). If "icon only" or "tooltip only" counts appear with a slot that really is
empty, that test in `wornSlot` must go, because it would keep every snapshot incomplete. Not covered: a worn item
outside the table whose tooltip is loaded except for its spell text is priced without that effect (see "Tooltips
without their spell text").

## Recovery between pulls, 21 December 2026

`Recovery.lua` (addon 0.5.155) and `pipeline/recovery.py` are verified on the mock client only. After the first sessions
on 0.5.155, read the self-checks "Between-pull records", "Your auras readable between pulls", "Mana ladder between
pulls", "Moving events between pulls" and "Party auras readable between pulls", and `inputs\auto\recovery.md`. Unchecked
on Forever: whether `IsPlayerMoving`, `UnitGroupRolesAssigned`, party aura reads and the moving events work out of
combat, and whether `UNIT_POWER_FREQUENT` fires per drink tick (self-check "Power updates while drinking" says only
whether it fired; the report's update counts are not taken as ticks). Open: the two fastest gaps of 19 December (86 and 100
mana a second) are above one Moonberry Juice; the still share (27% here, 16% in the drinking study) differs by method;
the healer is the member who healed you most, and their drinks are inferred from mana above 50 a second until the
addon's party records arrive. The whole-run drinking study (`mana_strategies.py --set drinking`) doesn't yet read
`recovery.json`; feeding it measured gaps should take the drink part out of the openings
(`recovery.without_drinks`, which returns nothing for gaps with hidden auras or an unmeasured drink, so those gaps
must stay out of a measured comparison). The archive (`recovery-archive.json.xz`) starts from the pulls still in the
save when it is first written; pulls that had already left the save are not recoverable. Two processes that update the archive at
the same moment (the background refresh and `recovery_report.py`) can each replace the other's write; a record lost
that way returns at the next update while its pull is still in the save, so the archive takes no lock.

## Your play against the advice, 20 December 2026 (PR 456)

- Patterns are priced over the whole run with the mana difference carried (`run_mana.py`, 21 December 2026), and a
  Judgement with no seal waits for one. Limits: a pattern replays the rest of your casts as recorded, so a later cast
  short of mana is skipped rather than replaced with a cheaper one, which weighs against any change that spends mana
  (the three Sunken Temple Seal of Fury patterns are "better as you played" on that basis while the advice as a whole
  wins the run). Re-planning your later casts around the new mana would close it. Pull lengths stay as recorded, and
  the drinking rate (5% of maximum a second up to 40%) is an assumption. The absolute carry drifts 30 to 505 mana from
  the log's openings over a run; the anchored difference assumes both chains share that drift. A pattern's drinking
  seconds are an estimate that carries each drink's mana to the next pull; the drinking replay is measured only for
  the advice as a whole. Open from the Codex review of PR 460: the whole-run lowest health counts pulls where you cast
  something, while `play_disagreements.engaged` also counts pulls with only incoming damage or melee swings.
- Merged with one open review failure (review 9, Chris's 20 December decision to merge when the remaining failures
  need the job's own files damaged by hand): if a run's disagreement file is deleted or truncated after a job that
  analysed it ended and before the watcher's next look, the watcher treats the returning work as the work that job
  ended on and doesn't start it until something else changes (`after_run_job.AfterRunJob.ended_on`). Recording
  whether the ended job left that work unfinished would close it. Review 9 also suggested showing a measured zero
  replay damage or block count in the report and reusing loaded run files within one watcher look.

## Mana inside a pull against the log, 21 December 2026 (PR 461)

Open from `pipeline/mana_error.py` ([parser validation](../docs/parser-validation.md)): Shield Specialization returns
3% less mana than the log while the replay blocks about 8% more swings (22 a pull short on 5+ attackers; the 3 s
internal cooldown against block timing is the untested suspect); regeneration is +22 a pull high on single bosses,
unexplained; the ledger books Lay on Hands' drain as a logged change, which cancels against "other modeled" and hides
nothing but reads oddly. Wailing Caverns of 7 November carries -112 mana on the replay's own mana since its
Judgements under Seal of Righteousness go out; the anchored comparisons don't use that carry. Codex suggestion 3 on
PR 461: when a Holy Strike refund is cut short by a nearly full bar, `mana_error.sim_ledger` can book later Sanctified
Judgement mana as Shield Specialization; tracking the refund actually credited would keep the parts apart.

## Drinking over whole runs, 21 December 2026 (PR 467)

Reported to Chris before any live change. Open: the share of a gap that can be spent drinking is unmeasured (sparse
positions show a median 16% standing still); the healer's own drinking and pull lengths that shorten with more damage
are not modeled; the disagreement and whole-run reports still drink at `pull_alternatives.DRINK` (5% of maximum a
second), about 1.2 to 1.9 times the real drink at level 55. Several modules read the checkout's `inputs/auto`
whatever `--work` says, so a worktree run needs a copy of it there.

## Tooltips without their spell text, 20 December 2026

The PC fills item tooltips that a login snapshot took before the client had loaded their spell text
(`pipeline/item_texts.py`, [parser validation](../docs/parser-validation.md)). The addon still stores such a snapshot
as complete: `Snap.itemRecord` retries only on "Retrieving item information". Next, if Chris assigns it: treat a bare
"Set:" line as not loaded and retry for a few seconds (snapshot 282 was complete 12 s after the blank 281), and
compare a tooltip with the addon's archived text of the same item to catch a missing Equip line. The in-game estimate
for items outside the table (`ItemEstimate.lua`) reads live tooltips and is not covered by the PC fill.

Known limits, accepted by Chris on 20 December 2026 after four Codex reviews of PR 452. Each needs Forever to change a
set bonus's numbers or an effect's wording between two snapshots, which no recorded snapshot shows: a worn piece whose
set lines are partly loaded keeps its loaded line while the others take the archive's (a changed value counts twice);
of two equally complete archived effect texts the longer wins over the newer; a reworded effect is added again when
another effect line of the same item is also missing. The fix the reviewer suggested: reconcile set bonuses one by one
by piece count and position, prefer the newest equally complete effect text, and match effects by their parsed
identity (`item_effects.parse`) instead of text.

## Holy Wrath before the pull, 19 December 2026 (PR 438)

Whether a pack is within 20 yards of a cast before the pull without aggro first rests on 3 Sunken Temple casts.
Review suggestions left: once the seal is up, the Holy Wrath line does not reserve the opening Judgement's mana;
`research/holy_wrath_casts.py` does not count SPELL_MISSED, so "no miss" in parser validation needs that count. The Holy Wrath, Exorcism and Turn Undead checks type enemies by creature ID
(`live_encounters.typed_cases`); a band whose pulls have no listed Undead or Demon still assumes every enemy is
eligible, and outdoor creatures are not in `config/creature_types.txt`.

- Dungeon card. The panel now lists the tips one mob per line (PR 513), which covers that part. The separate tips window (`DungeonCard.lua`, `/fpl card`) and the `undead_order`/`exorcism_answer` reads are
  built and tested on 43bcc4b (62 tests in test_dungeon_tips, test_load_order, test_rotation_frame pass, luacheck
  clean) but not pushed: apply `/mnt/project-files/dungeon-card/dungeon-card-on-43bcc4b.patch` (one commit) on
  master (PR 438 has merged), resolve `undeadOrder` in RotationAdvice.lua, and open it as its own PR under the
  pending addon version. The two reads are no longer needed: the run of 24 December showed that Exorcism is missing because
  the order leaves it out with 2 or more enemies.

## Carried Ogre Dominance stacks, 19 December 2026 (PR 443)

`history_store.scan` takes Ogre Dominance contacts only from the pulls it keeps (at least `min_pull_s`, with
attackers, in a dungeon zone), so the opening stacks after a skipped pull can be low. Collecting contacts from every
pull of a log, apart from which pulls are kept, would remove that. The 14 December check validated a chain within
one zone that breaks at a pull without contact; `ogre_openings` has not been recounted against the aura events.

## Process cleanup failures after a timeout, 19 December 2026 (PR 447)

The Codex review of PR 447 found no failure and left one suggestion. `pipeline/child_process.end_tree` ignores a
`taskkill` that exits nonzero or can't start. It then ends only the process it started, and the processes below that
one can keep running with nothing recorded. The fix is to return the cleanup's outcome, or add it to the
`TimeoutExpired` text, and have `fpl_refresh.step` and `fpl_service.run` write it to the build log and `service.log`.
A test is needed in which `taskkill` fails.

## First-visit forecast errors left as they are, 22 December 2026

The Sunken Temple forecast's errors changed no gear pick, order, aura or cooldown decision beyond the measured error
([comparison and causes](../docs/parser-validation.md#boss-advice-and-cooldown-plans-from-the-sunken-temple-forecast-22-december-2026)),
so nothing was corrected. If Chris assigns ROADMAP milestone 5's 15% target, start with the two faults in the generated
tables: read the classic dump's rows for Nightmare Scalebane and Jammal'an before changing
`dungeon_spawn_build.measured_speed`, and stop drawing a Forever-only ID with no listed health when its classic
namesake has one. Correcting caster swing rates made Alcaz Prison worse, so it needs the casters' spells as well. The
study's scripts and outputs are on the laptop in `inputs\local-comparisons\first-visit-20261222`.

## Dungeon names the game reports, 19 December 2026 (PR 439)

`upcoming_dungeons.GAME_NAMES` maps "The Temple of Atal'Hakkar" to the catalog's Sunken Temple for the planner and the
held-out forecast. The review found no failure and left three suggestions: `boss_auras.trash_hits` (a report script)
still compares the raw zone name; the name pair is written twice, in `GAME_NAMES` and `dungeon_tips.ALIASES` (a test
keeps them equal; derive one from the other); the after-run forecast's seen check uses the raw zone, so an earlier visit
stored under the catalog name would not count as seen (no such visit is stored).

## Long cooldowns over whole runs, 19 December 2026

ROADMAP milestone 3. `pipeline/cooldown_runs.py` compares the boss habit, on cooldown, an in-the-moment threshold
policy and the hindsight-best plan on the recorded dungeon visits ([validation](../docs/parser-validation.md#long-cooldowns-over-whole-runs-19-december-2026)).
For Chained Essence of Eranikus the threshold policy (trash: four enemies in reach that look to live the full 20 s;
boss pulls: the boss in reach) dealt 2.8 times the habit's damage; survival gains are inside the error. `model/item_effects.USE_POLICY` now
replaces `BOSS_READY` in gear scores and the addon (uses per pull by use kind, cooldown and band). Open: on trash the
Essence gains only +0.9 to +1.6 against the Jewel although it is now used on 20% of 5+ pulls; the trash profiles put
little weight on item damage, so check that weight against the cloud's 4,439 damage a use before trusting the trash
verdict. Next: a live cue for the moment (the addon reads no positions in instances; the number of enemies attacking
you is the readable stand-in, untested).

State on 19 December 2026, 22:30Z:

- The objective check ran on the PC (docs/parser-validation.md, "Long cooldowns over
  whole runs"): the rates stay, labelled preliminary. Open from it: the defensive rows depend on the survival score
  (fitted on the full cost, the 10 min defensive use goes on 0.184 of boss pulls instead of 0.026); a refit of
  `USE_POLICY` on the full cost needs more visits first, because the fitted rows are noisy (5 min defensive boss 0.039
  against 10 min 0.184).
- PR 444 review round 2 (Codex, 93d459a) found that `ItemEstimate.lua` classed area damage uses as single-target;
  fixed with a test that fails without it. Score build 93d459a against master 8e753ea: gear-measurements identical;
  Chained Essence against the Jewel on 5+ attackers -5.2 to +26.5 (margin 22.4), bosses about a quarter of before.
  Open suggestions: the study counts enemies the group fought while profiles count attackers on you.

## Chained Essence of Eranikus, 19 December 2026

The trinket's cloud is checked against a group member's three uses in the Sunken Temple log (facts
`item.chained_essence_cloud`, `research/cloud_check.py`). "Twice as much damage to Trolls" counts on the share of a
profile's attackers listed in `config/creature_races.txt`, written from creature models by
`pipeline/creature_races_build.py` (422 creatures). The model rule matches the four creatures the log shows in a
cloud; undead trolls such as Ogom and Unliving Atal'ai were never in one, so whether Forever doubles damage on them is
unmeasured. Ticks can crit (2 of 19 at 1.5 times) and are counted without
crits, about 5% of the cloud's damage.


Left from the review of PR 440: Forever-only catalog creatures with no classic namesake get no race (Atal'ai
Ritualist 221426 is a troll by name and unlisted); boss profiles and packs without history count the export's
attackers while packs with history count the history's enemies.

## Dragon's Call whelp follow-ups, 19 December 2026 (PR 433)

The fallback review of [PR 433](https://github.com/Phiir42/ForeverProtLogger/pull/433) found no failure and left
four suggestions, kept out of the PR so its score build stays on the reviewed head. (1) `model/pull_guardian.py`
creates `guardian_summons`, `guardian_spits` and `guardian_swings` on first use, so `pull_rules.summarize` raises
`KeyError` when one seed has no summon; start them at 0 in `pull_init` when a guardian proc is worn (only tests call
`summarize` today). (2) `model/pull_attacks.py` applies Divine Shield's and Divine Protection's `kept_share` to
`guardian` damage; exempt `guardian` as Vengeance does. (3) The simulator plays 3.16 swings per full summon and the
gear channel prices the logged 2.94 (about 7% apart, in `docs/parser-validation.md`). (4) Write down in
`model/guardians.py` that whelp swings never miss, glance aside, and Acid Spit is never resisted, and that the logged
hit counts may already exclude misses. Open evidence: whelp level for owners 52 to 54, whelp survivability, which
paladin attacks roll the proc, and per-summon spit counts in more logs (see `item.emerald_whelp` in the facts register).

## Addon 0.5.151 follow-ups (warnings out of chat)

0.5.151 merged with PRs 421 and 424. Check a save or self-check from the Forever client for the new status lines.
The Codex review of [PR 424](https://github.com/Phiir42/ForeverProtLogger/pull/424) found no failure and left
three suggestions, each reproduced in the mock client:

- `Events.lua` login failure: with neither the minimap nor LibDBIcon available, `launcher.built` is set although no
  button exists, so the one chat line is suppressed and `/fpl status` says "still loading". Check for a button.
- `Autolog.lua`: after a failed switch, turning logging on by hand leaves the "type /combatlog" instruction in
  status, and following it would turn logging off. Clear the notice when logging is in the wanted state.
- `Events.lua` newer schema: `U.notice` runs before `C.setDB`, so with debug on in that file no debug line
  appears. Raise the notice after the database is set.

## Mana gear checks, 18 December 2026

[PR 415](https://github.com/Phiir42/ForeverProtLogger/pull/415) at `a6396177` passed 2,591 Windows tests
with nine skips, the accuracy benchmark and the gate. Its [review](https://github.com/Phiir42/ForeverProtLogger/pull/415#issuecomment-7850810880)
suggested clarifying the limits in the reports and comments. The 2% and 1% caps are conservative decisions
within replay error. The measured comparison limits the rise in survival cost. The fallback limits the mean
drop in time to death (`mana_survival`), treating newly covered pulls as zero gain. Describe both in the
reports, the addon and the scorer docstring when revisiting those files.

[PR 416](https://github.com/Phiir42/ForeverProtLogger/pull/416) keeps Smelting Pants out of combat sets
and tooltip scores even when worn. The [review](https://github.com/Phiir42/ForeverProtLogger/pull/416#issuecomment-7851285502)
suggested keeping the Python and Lua rules in sync. Run `test_inventory_verdicts` whenever changing either.
The local comparison kept every other item's scores and all loadout choices unchanged.

## Scrolls and elixirs of one stat, 18 December 2026 (PR 405)

Each single-stat scroll sits in its stat's elixir group (`config/consumables.yaml`; facts
`consumable.armor_scroll_with_elixir`, `consumable.stat_scroll_with_elixir`), and `advice_data.regroup` puts kept
groups back into the current config's groups. Open:

- The Strength, Agility and Intellect pairs come from wowsims/forever only; confirm one in game or in a save.
- Scroll of Spirit IV keeps its own group although Elixir of the Sages also gives Spirit (partial overlap).
- The prep list counts a group as up while any of its buffs is on, so a Protection scroll up hides the stronger
  Elixir of Greater Defense until the scroll ends.

## Rate model retirement, 18 December 2026

[PR 406](https://github.com/Phiir42/ForeverProtLogger/pull/406) moves individual gear comparisons, aura and
blessing effects to event trials. Check the PR for review and local comparison results.
The rate model still fills missing trials. Before removing it, cover incomplete measurements and move rotation
calibration, consumable values and command-line weights to event trials. Use the same local stage for both builds.

The [review](https://github.com/Phiir42/ForeverProtLogger/pull/406#issuecomment-7843541198) also suggests
measuring a mana deduction for fresh blessings near the mana cap, checking whether Vengeance should affect
Cursed Murloc Eye and limiting absorb accumulation before engagement. Compare steady and burst healing on
the same pulls. Plans now reuse weapon sheets and the fallback groups swaps by weapon.

The [second review](https://github.com/Phiir42/ForeverProtLogger/pull/406#issuecomment-7844611837)
also suggests checking the profile weights used for missing aura bands and comparing gear rankings where
measured and fallback values mix. Verify proc healing with log timestamps. Clarify the balanced exclusion
message in `ItemScores.lua` and document why self-damage uses the negative of a measured positive absorb.

Complete loadouts now use the reference field for percentage changes and restart the whole search on
missing measurements. The retained trinket regression covers both fallback cases from the
[third review](https://github.com/Phiir42/ForeverProtLogger/pull/406#issuecomment-7845119150).
The [last review](https://github.com/Phiir42/ForeverProtLogger/pull/406#issuecomment-7845503231) flagged
aura comparisons that mix gross damage prevented with net damage prevented after healing. Check how often
that changes the ranking on incomplete trials.

[PR 412](https://github.com/Phiir42/ForeverProtLogger/pull/412) at `87b76a22` passed the gate, Windows
suite (2,587 tests, nine skips), all 19 accuracy checks and [review](https://github.com/Phiir42/ForeverProtLogger/pull/412#issuecomment-7846174884).
Local comparison on two items and 13 profiles preserved individual, balanced and survival choices.
Check these assumptions before changing the scores again.

- The measured reference omits worn trinket use healing. Correct the `_MeasuredPlans` docstring and test
  a worn heal with measured prices. Compare extra healing against a pool that already covers the damage.
  Missing-trial tests check equality with the fallback, including a restart after pruning.
- Measured mana compares equal absolute starts. The fallback starts at equal fractions. Check the effect on
  Intellect against recorded pulls. In the copy report, label the two starting assumptions, distinguish
  reference percentages from means over cases and clarify that measured rankings do not use the case count.

## Aura change cost, 18 December 2026 (PR 401)

[PR 408](https://github.com/Phiir42/ForeverProtLogger/pull/408) filters the pre-pull list on each new aura scan. The mock client passed the regression test
and the ten-minute scenario without errors. The [log check](../docs/parser-validation.md#aura-cast-timing-and-damage-over-a-pull-18-december-2026)
supports the hasted global cooldown. Compare delayed swaps on paired replays before changing the even spread in
`live_encounters.swap_seconds`. The logged late damage share varies by pack size.

The [aura review](https://github.com/Phiir42/ForeverProtLogger/pull/408#issuecomment-7844039671) suggests
updating the source comment for `AURA_GCD` to cite the timing check. Verify party attribution before expanding
the Retribution sample beyond the player's own `DAMAGE_SHIELD` events. Profile the pre-pull list if rebuilding
it on each scan becomes costly.

## Review follow-ups, 18 December 2026

- [PR 409](https://github.com/Phiir42/ForeverProtLogger/pull/409) accepts Water Walking without adding stats.
  Identify its source from a Forever item tooltip or a matching cast before naming a consumable in the facts.

## Repository audit, 17 December 2026

Claude thread "Audit the repo and walk Chris through it". Merged: PR 383 (auction prices path), 384 (REVIEW.md,
`tools/review.sh`, AGENTS.md trim, Cleanse rule), 385 (`tests/baseline_guard.py`, `tests/test_owner_rules.py`),
386 (service deploy note), 387 (facts register `config/facts.yaml`), 388 (dated research moved to the
[archive](../docs/archive/README.md)). Earlier handoff sections, including the
17 December overnight report, are in the archive's
[handoff to 17 December](../docs/archive/handoff-to-2026-12-17.md).

Open, in order:

1. Retire `model/forever_prot_weights_model.py` once the following readers have migrated.
   - `model/rotation_calibration.py` measures Holy Shield and Crusader combinations for both
     `rotation_character` and `recorded_casts`. Check refunds, absorbs and per-cast effects.
   - `pipeline/consumable_values.py` prices ordinary items with general weights and healing separately.
     Cover both the advice table and the CLI. The mana curve still uses one 200-mana step.
   - `weights_cli`, `model_modes.run`, `general_weights` and `_unmeasured_swaps` still need event replacements.
     Preserve scores for missing bands and whole weapon changes. Check gear, enchant and underwater comparisons.
   - Check `gear_trials` comparison rows and `fpl_build.load_model`, which loads the model by path.
     `stat_changes` already owns `stat_steps` and the resistance mappings. `ability_formulas` owns
     `armor_constant` and `resist_mean`. Move `block_response` and the remaining sheet and fight defaults.
     Verify `talent_path`, `seal_planner` and the replay fixtures against the benchmark.
   - Before any trial uses steady enemy damage, remove the dependence on extra events in `_continuous_damage`
     and steady healing. Check lowest health and group exposure on identical pulls.
2. Stop `Workarounds.lua`'s per-pull reads only once the register lists, from saves, which fields are plain in
   combat and in instances (Chris, 17 December).
3. Add the remaining game constants to the register (about 100 to 150 in all).

## Verification

- Compare a new run with the prediction made before it (`pipeline/pull_sim_report.py --validate --swing-check
  --weapon-check --inputs EXPORT`). Lowest-health error was 8.28 points on 30 Alcaz pulls and 4.07 on 11 Maraudon
  pulls; examine sustained gaps in tank healing (Alcaz 101 and 102, Maraudon 21: recorded minimum 0 against
  52.9% simulated).
- `tests/test_fpl_refresh_reliability.py`'s restore test failed intermittently with Windows error 5 on
  `os.replace` during rollback. `generated.replace` now retries renames for 3.1 s; check whether it recurs.

## Open items from review 7, 17 December 2026

Claude merged PRs 315 to 329 for reviews 6 and 7. The [review 7 report](../docs/archive/reviews/review-7-2026-12-17.md) (an independent
Claude agent on master `89f59ad`) scored 7.0/10; PRs 328 and 329 fixed its findings 1, 2, 8, 12 and the docs
drift. These items remain open:

- Typing: `check_untyped_defs` is on by default (`pyproject.toml`); the second mypy override still lists the
  modules where it is off. Remove a module from that list when both platforms pass.
- The service installs and uninstalls pip packages in the `.venv` that every worktree shares.
- `tools/deploy.ps1` is tested under pwsh 7; the service runs it with Windows PowerShell 5.1.
- `pipeline/healer_observations.py` names other players' GUIDs (game data, kept so the healer fit works).

The [CI rules](../docs/repo-standard.md#linting-and-tests) describe the checks on each revision.
The PC service follows the `release` branch ([PC rules](PC.md#release-and-restore)). Lua changes
join the pending version until the game loads it ([addon rules](../docs/addon-rules.md#versions)).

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

1. Confirm the Exorcism range rule on a Demon boss. Taragaman gave nil; his Forever type is unknown. On Undead it works:
   plain on an Unliving Atal'ai in combat (19 December 2026), and the panel named Exorcism on six kinds of Undead and on
   Atal'ai Slaves (Demons) in the Sunken Temple run of 24 December.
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
