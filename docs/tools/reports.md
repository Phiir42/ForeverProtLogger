# Performance and rotation reports

The after-run reports, the rotation comparisons and the simulator studies. The [PC tools index](../pc-tools.md) lists every page.

## Post-dungeon performance (`performance_report.py`)

**Mana available for recorded casts** checks how often a balance difference changes
whether a paid instant cast meets its modeled mana cost. It excludes missing balances,
free spells, cast-time spells and payments after a replay violation. A separate check
compares the highest affordable Consecration rank after reserving one Holy Shield
with each balance. It tests sensitivity to mana alone, regardless of cooldowns and
the rotation objective. It cannot establish which button the addon highlighted.

**Iron Creed coverage** compares logged buff windows with six seconds after
each Holy Strike. Uptime counts overlapping refreshes once. Damage uses the
order of hits and aura changes in the log, including events at the same
timestamp. The report counts the remaining duration of an aura carried into
combat and clips windows at pull end. It leaves coverage unknown when an end
is missing more than 50 ms past its expected time. No mitigation is added
to the rotation search by this comparison.

The melee comparison matches each swing to a unique landed copy with the
same attacker, timestamp and damage fields to read the player's armor. It
groups normal and crushing swings separately by pull, attacker and armor,
excluding pulls with a recorded Righteous Fury change. It uses the same
minimum base damage as the Improved Righteous Fury check. Each side needs
at least two eligible swings. Reduction is one minus the mean damage-to-base
ratio with Iron Creed divided by the corresponding mean without it.

The rotation comparison generated with `--addon-data` includes **Consecration
by opening mana** for measured encounter plans. A limit of Skip excludes the
spell from the order. None in the Casts column means the simulation did not
cast it, even if the priority allowed it. Read mixed ranks from left to right.
The forecast uses the simulated net spend, including mana returned during the fight.

**Starting mana plans** in `accuracy.md` compares the ending mana predictions
of the selected and full-mana plans using the same native starting balance.
The table appears for uniquely matched partial-mana openings with both native
balances and a stable, eligible encounter profile. A band mismatch still counts
in prediction error. The table separates pre-pull readings from readings taken
at combat start. It measures forecast accuracy regardless of the spells cast.

**Moving Holy Strike** isolates the effect of changing strike times on those
physical swings. A single eligible swing is enough because the comparison
assumes the rank 1 reduction of 2%. It requires a same-level replay without
issues, no player death, a rank 1 pull snapshot, Righteous Fury carried into
the pull without changes and a matching Iron Creed application or refresh
within 25 ms of each successful strike. The comparison undoes the recorded
reduction before applying six-second windows to both schedules. Overlapping
windows count once. Positive values mean more damage taken with the suggested
timing. The comparison does not affect search ranking.

**Recovery after payment** uses the first uncapped native reading strictly after
payment and before five seconds, then the balance before the next paid cast.
It subtracts logged returns between those readings, including returns already
reflected in the final reading. This check requires a snapshot with both regeneration
rates and does not need the cost of the first spell. Its sample count differs from
the prepayment comparison. A positive difference does not prove an unlogged proc.
For intervals longer than five seconds, the report also tests three extra amounts
of recovery using each pull's positive spirit rate. Closer and farther compare
absolute errors against the unadjusted prediction. Ties count in neither column.
These scenarios do not change the mana available to the rotation search.

**Regeneration between payments** compares the prepayment balances of consecutive paid
casts. The first cost comes from the modeled spell rank. Logged mana returns after the
first payment and before the next one are subtracted in native event order. A free cast
does not restart the five-second rule. The report excludes capped or missing balances,
observed mana cap changes and overflow. The spirit rate uses the pull's same-level
snapshot when available, then the reference snapshot, then the character model.
The extra rate is the difference between total and casting regeneration.

If a Holy Shield cast matches the recorded application within 25 milliseconds, an
early removal with one last known charge ends the estimate of extra block refunds.
Later logged refunds remain in the replay. Moving the cast outside that tolerance
uses the simulated charges to estimate additional returns.

**Consecration ranks** counts native cast successes by spell ID, including pulls excluded from replay.
It changes only the last Consecration in each eligible pull, once per cheaper comparable rank.
The alternatives preserve cast timing and verified payment order. Compare ending mana with the
spell cost difference to see how much of the saving survived the mana cap. The threat difference
is a total for that pull. It cannot show whether an individual enemy would have switched targets.

**Dungeon alternatives** plays each run 30 times with recorded casts, each encounter
group's chosen order and its mana-matched order. Each pull in each trial gets a
distinct seed. All three plans use that seed for the same pull. The Auto and Wisdom
comparisons use the same method.

Recorded casts start each pull at the recorded mana. To compare a plan, subtract
the mana the recorded casts left from what the plan left on that same trial of
the previous pull. Add the difference to the next recorded opening, bounded by
zero and the mana cap. Identical casts therefore preserve the recorded opening
even when random refunds vary between trials.

A recorded or simulated death, a missing pull, a log or zone change or a pull
without a mana reading ends a stretch. The next pull opens at its recorded mana.
The comparison assumes extra drinking up to the lower of 40% of maximum mana
and the recorded opening, at 5% of maximum per second. Elapsed threat per second
includes recorded gaps inside stretches and extra drinking. Health, seal,
cooldowns and Holy Shield reset to their recorded starting conditions. The
intervals measure simulation noise only.

**Consecutive pulls** compares the recorded sequence, the threat search and the reserve search on each clean replay. Each also gets variants that omit the last Consecration, use a cheaper final rank or omit all Consecrations. Every sequence must still meet the pull's prevention requirement. The search carries absolute mana forward, caps it at the next pool and replays each candidate at that balance. It drops dominated paths and keeps up to 64 by accumulated threat per elapsed second. This bounded search can miss a better sequence.

The elapsed time includes fixed fight lengths, recorded gaps and extra drinking. A gap credits spirit regeneration five seconds after the last mana payment, with no assumed drink during the gap. If a cast would fail for mana, the drinking scenario adds enough time before that pull to fund the schedule at an assumed 5% of maximum mana per second. This continuous approximation omits tick timing. The first pull always starts at its recorded or projected balance. The comparison without extra drinking rejects unaffordable sequences. Other conditions, including initial cooldowns, come from each replay. A failed replay, missing pull, overlap or log boundary interrupts the sequence. These estimates cannot establish a faster clear.

**Prediction accuracy** shows mean signed and absolute errors. A historical baseline predicts duration and the fraction of maximum mana spent from prior pulls of the same profile in this report. The live advisor uses the installed profile's median simulated net spend and duration, the player's opening mana and observations made during combat. Live errors cover the configured character across the retained history, including other zones, builds and player choices. They can include changes in rotation or group composition. They do not update spell coefficients.

The mana audit compares prepayment balances on instant casts at the exported level. Expand each pull for modeled costs, recorded gains, regeneration boundaries and the native balances of unaffordable casts. A cast-time spell reports its native balance at completion. The replay charges Hammer of Wrath at completion and uses the observed duration when the native start matches. Warchief's Blessing contributes the saved tooltip rate when the pull starts with the buff in a confirmed party instance. A Holy Shield activation within 25 ms of the recorded start retains the logged refund during that window. A different cast schedule still depends on modeled charges. The audit never supplies extra mana to make a failed replay pass.

**Encounter trials** is the [pull simulator's](#whole-pulls-simulated-pull_sim_reportpy) priority-order search on each encounter group's recorded pulls, 30 runs per order: the enemies, their swings, your movement and your starting mana are the recorded ones and only your casts change. Each group gets the pick (the most threat among orders that take no more damage than your recorded casts do in the same simulation), the six orders with the most threat, and the mana-matched pick, where every cast must leave the mana your casts ended the pull with. A simulated order casts in the instant an ability is ready, so its gain over your casts is an upper limit. The section does not compare gear or talents (the item scores and `talent_path.py --nearby` do) and has no Seal of Wisdom plans (**Single-target seal decisions** covers those). It does not change the in-game rotation panel. `pipeline/pull_alternatives.py` builds both sections.

Trials sample Krol'dok Resolve and Stamina stacks using measured rates with 20 prior observations at 75% and 50% respectively. Resolve uses the profile's mean healing per block. Shadow Oil uses the observed bolt ratio and mean damage when a majority of the group's starts show that coating. This assumes immediate bolts. Active trinket use is excluded. The confidence intervals omit uncertainty in mechanics, fitted rates and encounter inputs.

Pass a single dungeon export with `--inputs`. The report shows recorded casts, hostile damage, mana readings and target tanking samples. On each pull the simulator compares your casts with alternative orders using eight paired event trials. It checks survival first, then threat and damage. Each order retains the fixed utility spells. The example from its first trial must also pass the separate cast and payment checks and preserve damage prevention. Replay warnings exclude a pull from the combined threat estimate.

The reserve comparison requires the recorded mean ending mana or more and checks the example's ending mana independently. The chain comparison replays the example schedules with mana carried between pulls. A gap requires consecutive native pull numbers in the same log.

```powershell
.venv\Scripts\python pipeline\performance_report.py --inputs inputs\auto\Blackfathom_Deeps_20261211_1609_snap79.json
```

`--out` sets the Markdown path (default `inputs/dungeon-performance.md`). Use `--sv` for another SavedVariables file and `--logs` for one or more native log paths. When the character level differs from the recorded level, supply the same pulls exported at the recorded level with `--reference-inputs`. Without that reference, the report still shows recorded observations.

## Single-target seal comparisons (`rotation_report.py`)

The single-target diagnostic compares Fury, Wisdom and Hold at four starting mana levels and ten
lifetimes. With Fury already active it also checks Late. Each cell uses eight paired event trials on
the export's single-target enemy and the snapshot's character. A switch must judge the chosen seal
and retain at least Fury's mean ending mana. The comparison then checks survival cost, threat and damage.
The event simulator rolls Wisdom returns on eligible hits. The gear table separates gross returns
from mana retained below the cap. It changes convertible stats and weapon damage and speed, holding
worn procs fixed. This diagnostic does not set the in-game advice.

The addon uses separate in-combat tables for ordinary single targets and bosses. Each uses the level-weighted enemy from the corresponding cumulative rotation comparison. A band without enough history gets no table. The rotation report shows every choice, with and without Fury active. All surrounding samples must agree between tested mana percentages and durations. An alternative must leave at least 1% of maximum mana more than Fury. Wisdom must also win with the mana per return halved and on independent trials. The hint waits for a falling health sample over at least two seconds and checks tanking, mana for the planned casts and Judgement availability. A target change resets the health estimate. Combat API availability needs verification on Forever.

## Recorded pulls against other priorities (`rotation_report.py`)

The event simulator compares your casts with a shared order for each group and an order fitted to each pull.

```powershell
.venv\Scripts\python pipeline\rotation_report.py --inputs inputs\fpl_rotation_level48_zulfarrak.json --reference-inputs inputs\fpl_inputs_zulfarrak_2026-12-09.json --refine --report inputs\rotation-comparison.md --json inputs\rotation-comparison.json
```

Use `--reference-inputs` for the original character when the new sheet is at another level. The two exports must cover the same pulls. The projected sheet retains the observed deficit from full mana and the difference between recorded spell power and the original sheet. The native readings still determine attack power and weapon timing.

`--report` writes Markdown. `--json` saves the first trial's timestamps and discrepancies across all trials. `--addon-data` writes the in-game table from cumulative orders. `--refine` increases paired event trials per order from eight to sixteen. `--formulas` uses formulas for ability damage and hit chances. `--sv` and `--logs` override the sources.

The recorded and proposed sequences run through the end of the recording, including utility casts after the last enemy leaves. Orders that miss a fixed cast or violate its cooldown or mana requirement are excluded. The comparison reserves the cost of upcoming utility casts. For heals recorded only at completion it estimates their start from the saved cast time. The mana-matched comparison requires at least the recorded sequence's mean ending mana on every pull.

The rotation comparison repeats the selected shared priority with minimum gaps of 250 and 500 milliseconds between spell starts. These scenarios test the effect of staggered inputs when the simulation could otherwise cast several spells together. Fixed utility casts stay at their recorded times. The simulator checks mana, cooldowns and eligibility again after each delay. The comparison leaves the addon order unchanged. The JSON stores these results under `spacing_trials`.

The report also tests whether changing the order helps at each gap. It searches the same candidate orders and reserve settings. For each held-out pull, both the original and revised order are selected using the other pulls, then run on the held-out pull at the same gap. The profile's combat calibration stays fixed, so this tests order selection only. The held-out count excludes comparisons where either order cannot preserve fixed casts. A single pull has no held-out comparison. The JSON includes the fitted order and each paired result.

Named boss replays include the entire pull. The single-boss duration and mana estimates require one confirmed kill, at most one recorded attacker and a pull end within half a second of the kill. These checks exclude cleanup after a boss and pulls that ended before the kill. When fewer than two eligible runs remain at the current level, the advisor uses its general objective plans. A measured lifetime for a matching boss NPC can still inform the opening seal.

## A made-up fight (`rotation_theory.py`)

Finds the best priority for a fight you describe, with every ability's threat from game formulas. It needs an export for the character but no recording.

```powershell
.venv\Scripts\python pipeline\rotation_theory.py --inputs inputs\auto\Wailing_Caverns_20261209_2031_snap41.json --mob-level 20 --mobs 1 2 3 5 --report inputs\rotation-theory.md
```

`--mob-level`, `--mob-armor` and `--mobs` (default 1 2 3 5) set the enemies, and `--length` and `--start-mana` the pull (defaults: the export's median pull). `--recorded` uses the sheet with its buffs, and `--set KEY=VALUE ...` changes character or enemy values, such as `LEVEL=30 SP=120 MOB_RAW_HIT=500`. `--min-prevention 0.9` requires 90% of the largest damage reduction compared with making no casts. `--boss` describes a single boss and permits the Crusader opener. The simulator compares learned rank limits and reports the effects of omitting each ability. `--shieldsworn` adds a trial with the talent when it is available and unlearned. `--check EXPORT ...` compares formula and log values on the same event cases. `--report` writes the result and `--sv` overrides the SavedVariables path.

## Bleeds and stuns on you per pull band (`condition_uptime.py`)

Measures the share of pull time a bleed or a stun was on you, per pull band, for item lines that hold only then ("Increases Strength by 38 while affected by a Bleed", Ironweave's "reducing damage taken while Stunned by 15%"). Every debuff a creature put on you (`debuff_lines.scan`) is joined by time to the pulls of `dungeon-history.json`; the combat log carries no aura mechanic, so each condition is a list of effect names (`condition_shares.CONDITIONS`). The report lists every debuff seen on you during pulls with its seconds, so the lists can be checked. The refresh runs it once a day after the enemy kinds; `pipeline/fpl_common.py` loads the file into `model/conditions.py`, and the item scores count a conditional line at its band's share.

```powershell
.venv\Scripts\python pipeline\condition_uptime.py --logs "C:\Program Files (x86)\World of Warcraft\_forever_\Logs" --history inputs\auto\dungeon-history.json --report inputs\auto\conditions-on-you.md
```

`--logs` takes log files or folders, `--history` the dungeon history, `--since` reads only logs started on or after a date, `--min-level` keeps pulls at or above a level, `--guid` your player GUID (default: `constants.yaml`), `--out` the JSON file (default `inputs\auto\conditions-on-you.json`) and `--report` a Markdown report.
## Whole pulls, simulated (`pull_sim_report.py`)

With `--validate`, the report includes **Mana before post-combat recovery** when native
events continue more than one second after the final matched addon combat. The addon clock
must be anchored. The diagnostic replays to the last eligible reading in that window's final
second. The JSON field `combat_exit` includes the timing and predictions or an exclusion
reason. The main totals continue to use the entire trace.

Add `--weapon-check` to `--validate` to see how much the match depends on
using the pull's own white hit sizes. For each pull with a matched weapon
and swing interval, the second replay uses the item's damage range and
attack power without centering it on logged damage. It keeps the same
seeds, casts, movement and enemies. The JSON stores `weapon_check` on each
comparable pull. This can run alongside `--swing-check`.

Add `--swing-check` to `--validate` for a second simulation with the same seeds. It keeps each
known enemy melee outcome at its recorded time and rolls uncertain outcomes. A full absorb
without block evidence rules out a miss, dodge or parry. When the same pull shows a Mithril
Shield Spike, an isolated absorb with no response over the full 120 ms window is treated
as unblocked. The diagnostic reads the critical flag on full absorbs and rolls for a
critical hit only if that field is missing. It still rolls for possible crushing blows and leaves the
block roll open for other unexplained absorbs. Blocked crits remain uncertain. The report
compares melee damage, block responses and effective self-healing with the normal replay.
The JSON stores `swing_check` per pull. This check uses
observed outcomes and cannot evaluate a different loadout or priority.

When the trace includes party healing, `--swing-check` also replays those
heals at their logged times with the recorded gross amounts. This replaces
the reactive healer for one diagnostic pass. Overheal depends on simulated
health. **Party healing and overheal** compares errors in lowest health
and effective self-healing across the same pulls. The JSON stores the
additional results under `swing_check.party`.

Both validation runs keep recorded blocks of special attacks. Their damage already
reflects the block. The simulation spends active shield charges, checks the shared
refund cooldown and returns damage to the attacker. The ordinary swing count excludes
special attacks. Gear and rotation searches do not use these recorded block responses.

The validation report lists damage absorbed by other players' shields from hostile NPC attacks. The JSON
stores each spell's melee and other totals in `external_absorbs`. A pull with both an external shield and
Templar's Bulwark counts once in the other-player group. Both validation and `sim_errors.py` replay
Power Word: Shield from its recorded capacity and grant time. The JSON field `priest_absorbed` gives
the mean damage it absorbed across trials, or null without a grant or known starting balance. Gear
and priority comparisons do not assume those grants. The fixed mana check replays logged net Shield Specialization and Wisdom returns
to isolate spending and passive regeneration.

For `--validate`, `--history` selects a dungeon history file (default `inputs/auto/dungeon-history.json`).
The report identifies dual wielders from other sessions with swing counts. It excludes all sessions
represented by the export's unskipped pulls. If any of those log names cannot be parsed, or no
usable history for the configured character remains, all enemies use the one-weapon miss rate.
The JSON includes the number of contributing sessions, the classified creature IDs and the number
of dual wielders in each replay. This option does not change priority searches.

Ending mana comparisons require a player reading in the final second with the expected mana cap,
after recorded costs and gains. A paid cast's own reading precedes payment. The report shows
`n/a` without a qualifying reading and lists the reasons below the table. The JSON field
`mana_exclusion` identifies the reason for each affected pull.

For minimum health, validation requires an opening reading at most one second old and a matching
maximum in the pull. It replays observed increases of 15 or 30 HP, preserving the fraction of health
remaining. A different change or an explicit HP override excludes that comparison. The JSON
`health` section gives the starting values, number of changes, exclusion reason and minimum
fractions. Other measures still run. Gear and priority searches retain their comparison sheet.

Plays whole pulls event by event with `model/pull_sim.py`: every enemy swing, your swings and casts, Consecration ticks, procs, absorbs and mana changes, each rolled from the hit tables. [Pull simulator](../model/pull-simulator.md) gives the rules and how close it comes to the logs.

```powershell
.venv\Scripts\python pipeline\pull_sim_report.py --inputs inputs\fpl_inputs_zulfarrak_2026-12-09.json --validate --report inputs\pull-sim-validation.md
.venv\Scripts\python pipeline\pull_sim_report.py --inputs inputs\fpl_inputs_zulfarrak_2026-12-09.json --advise --report inputs\pull-sim-advice.md
.venv\Scripts\python pipeline\pull_sim_report.py --inputs inputs\fpl_inputs_zulfarrak_2026-12-09.json --mob-level 50 --mobs 1 3 5 --length 40
```

`--validate` replays each recorded pull of the export with your casts and compares threat, damage, blocks, procs and mana with the log; each pull takes its Spirit regeneration from the snapshot saved before it (the nearest snapshot when none is from the 6 hours before), and the report counts both. `--advise` plays the same pulls with every priority order in place of your casts and picks one per encounter group; `--addon-data` also writes the picks as a `RotationData.lua`. With neither, the script plays described pulls: `--mob-level` (default: the export's), `--mobs` (default 1 3 5), `--length` (default 40 s), `--start-mana` (default 0.8 of your mana) and `--armor` (default: the level's) set them, and `--level` plays them as a character of another level. `--values log` takes ability damage from the export's log values instead of the game formulas, `--sheet buff_independent` uses the sheet without its buffs, and `--set KEY=VALUE ...` changes character or enemy values. `--runs` sets the simulated runs per pull (default 200 to validate, 30 to advise, 100 for a described pull) and `--seed` the random seed. `--report` writes the Markdown to a file instead of printing it, `--json` writes the numbers, and `--sv` and `--log` override the SavedVariables file and the combat logs.

## Whole runs predicted in advance (`holdout_runs.py`)

Predicts a recorded dungeon run from the evidence that existed before it and measures the error. The dungeon
history, the enemy kind profiles, the projections of unrecorded dungeons and the boss spells measured from the logs
are all cut at the run's session. Three
predictions (`every`: shapes with enemies from every weighted pull; `level`: shapes from the near levels, as the
planner builds them; `dungeon`: the run's own dungeon, earlier pulls or its projection) and the run's own pulls are
played with the installed advice, with the same seeds, and compared per pull-size band. The run's own pulls are
also played with other seeds for the noise floor, and the log's replayed pulls with the casts made and with the
advice. The same shapes rank candidate orders and stat steps.

```powershell
.venv\Scripts\python pipeline\holdout_runs.py --log "<Logs>\WoWCombatLog-121426_214428.txt" --template inputs\auto\Maraudon_20261214_2354_snap201.json --rotation-data inputs\auto\RotationData.lua --rows inputs\holdout\maraudon.json --runs 40
.venv\Scripts\python pipeline\holdout_runs.py --rows inputs\holdout\maraudon.json inputs\holdout\zulfarrak.json --out inputs\holdout\report.md
```

`--template` is an export whose snapshot is whole; each run takes its sheet from its own first pull. `--zones`
limits the run to some instances of the log, `--sv`, `--history` and `--scan` override the default inputs,
`--boss-scan` the creature spell scan whose earlier logs build the projected bosses' spells, `--runs`
sets the simulator runs per shape (40 matches the gear corrections) and `--jobs` the worker processes (Linux and
macOS only). One log at 40 runs took about 10 minutes with 4 processes. Results: [parser validation](../archive/validation/2026-12-15.md#whole-runs-predicted-before-they-were-played-15-december-2026).

## After each dungeon run (`after_run.py`)

The background refresh compares each finished dungeon run with what the evidence before it predicted, and writes a
short report. A run is one dungeon in one combat log with 10 or more pulls in the dungeon history, finished 30
minutes after its last pull. For each run without a report, `holdout_runs.run_rows` cuts the history, the enemy kinds,
the projections and the logged boss spells at the run's session and plays the dungeon's forecast (its catalog projection on a first visit,
its earlier pulls otherwise) and the planner's near-level pulls with the installed advice, against the run's own
pulls played the same way and again with other seeds. The log's pulls are replayed with your casts and with the
advice. 20 simulator runs per shape; Maraudon's 84 pulls took 4 minutes on one core (26 s on the PC at four cores).

`inputs\auto\after-run.md` holds the newest report: per pull-size band the log, the run's own pulls, the forecast
and the planner for damage taken per second, lowest health, threat per second, the share of the healer's mana pool
spent on you and pull length, with each prediction's error; the largest miss; the advice against your casts; and
the gear score margins. Each run's report is kept as `inputs\auto\after-run\<session>_<dungeon>.md` and its rows as
`after-run\rows\<session>_<dungeon>.json`. After each run every row file is measured again for each stat's error
in Stamina equivalents (the method of [parser validation](../archive/validation/2026-12-15.md#whole-runs-predicted-before-they-were-played-15-december-2026))
and written to `inputs\auto\weight-errors.json`; a stat measured on 20 or more band samples replaces
`encounter_scores.WEIGHT_ERROR` in the gear score margins from the next refresh. Beside it,
`weight-error-ranges.json` says how far each error could move with other runs (`pipeline/error_ranges.py`): its 95%
range when whole runs are drawn again with replacement, its range when any one run is left out, how often a redraw
picks the other survival measure or has no samples, and the largest share one run and pull size contributes. No score reads it.

Each report opens with the review the addon shows (`pipeline/run_review.py`): the pull where your health was
lowest, with whether enemies attacked the healer in it, the share of the swings at you that came while Holy Shield
was up and your mana when it opened; Holy Shield's share of the enemy swings over the run; your mana at the first
and last pull; and up to three pull sizes on which the replay with the advice beat your casts, by the owner's order
(lowest health, then damage taken, then threat, each past `advice_trials.TOLERANCE`), naming the two casts per pull
that differed most and what the difference was worth. For the newest run it writes `inputs\RunReviewData.lua` and
copies it into the installed addon, which shows it once after the next /reload outside an instance
(`/fpl review` shows it again). Rows written before the review existed have no casts or log facts, so their review
names no casts and leaves out the Holy Shield and mana lines.

The watcher starts `after_run.py --auto` while no save waits to be built, at most every 5 minutes, and stops it when
one arrives, so the comparison never delays the tables; it starts over at the next quiet moment. Its output goes to
`inputs\auto\after-run.log`. A run that fails three times gets a report naming the error and is not tried again.
On its first start the job reports runs finished in the last day only; `after-run\state.json` holds that start.

```powershell
.venv\Scripts\python pipeline\after_run.py --pending
.venv\Scripts\python pipeline\after_run.py --auto
.venv\Scripts\python pipeline\after_run.py --summary inputs\auto\after-run\rows\2026-12-14T214428_Maraudon.json
```

`--pending` lists the finished runs without a report, `--auto` reports them, newest first, and `--summary` prints
the report of a row file again.

## Pack threat in dungeon reports

The pack section of `inputs/auto/disagreements.md` and each new after-run summary compares two predictions
with saved readings. The highest cumulative damage from one other player or pet estimates the top party threat.
The recorded-cast replay estimates your threat at each change. Both use the same enemy and time as the reading.
The comparison uses the saved pull start plus elapsed seconds, with zero lag as in `threat_join.py`.
It accepts a unique start within one second and lengths within a factor of two. An exact enemy GUID wins.
A different GUID needs a unique creature type and NPC ID on both sides.

Only the diagnostic count of enemy-seconds at risk replaces the damage estimate with the highest complete
party reading. Each reading lasts at most one second and ends at the next change, disappearance or last scan,
whichever comes first. Missing amounts, uncertain identities, incomplete parties and drops in cumulative
threat leave estimates in place. A measured zero counts. If your threat drops, later readings on that enemy
are excluded from your comparison. The report compares change rows, so frequent changes count more often.
Bias and mean absolute error are in threat points. No threshold changes advice or scores.

A run without usable records shows Pending. A later save with new pack pull times can reopen a finished
comparison. The existing disagreement JSON carries the summary through paired builds. Once a pull ages
out of the save, the snapshot archive cannot reconstruct its readings. Keep the run report for its results.

## Where your play and the advice disagreed (`after_run.py --disagreements`)

After its own reports, `after_run.py --auto` analyses each reported run with `pipeline/play_disagreements.py`. Each
of the log's pulls is replayed with your casts, each only when the replay's mana pays for it (a cast short of mana
waits for it until your next press on the same cooldown, and is skipped after that), and at each moment you cast something and each moment a cooldown of
yours sat ready past your own median reaction time, the installed advice is asked what it would cast in the replay's
state then (your mana, cooldowns, seal, Holy Shield's charges, the enemies alive); nothing it answers is cast.
Disagreements of the same kind (you cast another spell, you cast nothing, or you cast a spell where the advice casts
nothing), pull size and pair of spells form a pattern, valued by replaying each of its pulls with only those moments
changed and the same dice. The run's file records each pull's log values, your casts' replay, the advice alone
three ways (at once as the after-run figure presses it, after your reaction, and not before your first action), the
log's facts at each moment, the damage of each source in your casts' replay against the log, and each pattern's
effect, trial noise, evidence and verdict: equivalent, simulator error, better as you played, missing information,
likely improvement or cannot conclude. Each pattern is also replayed over the whole run (`pipeline/run_mana.py`):
every pull in order, each opening at its recorded mana plus the mana difference the change carries through the
regeneration and your logged mana changes between pulls, and that whole-run difference decides it. The run's file
also compares your casts with the advice over the whole run without drinking and with a player who drinks every
opening up to 40% at 5% of maximum a second (both drinking figures are assumptions), and checks the carry with the
replay's own mana against the log's opening readings. The method and its limits are in the module's docstring.

The run's section is added to its after-run report, and `inputs\auto\disagreements.md` holds the newest run's
findings, the patterns that appeared in two or more runs with their verdicts, and the damage sources the replay
values more than 10% off the log in the same direction in every run. Each run's file is
`inputs\auto\disagreements\<session>_<dungeon>.json`. A run is pending once its after-run row file exists; one that
fails three times, or whose log has no replayable pull, is skipped (`disagreements\state.json`). The watcher starts the
job for a pending analysis even when no after-run report is pending, and a job stopped before it finished publishing
(each run file's hash goes into the state file last) publishes again at its next start. A job that ends by itself
with the same work left (a file it can't write) isn't started again until that work changes. A run analysed again
replaces its section in the after-run report; unchanged runs are not rewritten. Run files of an earlier format are analysed again. The 65 pulls of the Sunken Temple run took 201 to 221 s on the laptop (82 s before the whole-run replay).

```powershell
.venv\Scripts\python pipeline\after_run.py --disagreements 2026-12-18T19:39:52 "The Temple of Atal'Hakkar"
.venv\Scripts\python pipeline\after_run.py --disagreements
```

`--disagreements` with a session key and a zone writes that run's file again and rebuilds `disagreements.md`; with
nothing after it, it only rebuilds the report from the run files. A carried opening stays between empty and a full
bar. Patterns with fewer than three instances or two pulls rank after the rest, so one pull's chance doesn't fill the
top three.

## Mana carried through whole runs (`whole_run_mana.py`)

For every finished run in the dungeon history whose combat log is on this PC, plays the run's pulls in order with your
casts carried on the replay's own mana (the error of its openings against the log's readings, beside the gap model
alone), and your casts against the advice after your reaction anchored to the log's openings, without and with
drinking (`pipeline/run_mana.py`). Writes `inputs\auto\whole-run-mana.md` and a JSON row file beside it, or the
file `--out` names. `--runs` sets the trials per pull (10) and `--zones` limits it to the comma-separated dungeons.

```powershell
.venv\Scripts\python pipeline\whole_run_mana.py --runs 10
```

## Mana inside a pull against the log (`mana_error.py`)

For every finished run in the dungeon history whose combat log is on this PC, replays each pull with your casts and
only what the mana pays for, from its recorded opening to the last mana reading the log confirms, and splits the
difference in mana there into costs, modeled returns (Shield Specialization, Wisdom, talents, items), gains copied
from the log, regeneration and what the bar's limits took. It also lists each spell's logged and replayed casts with
the log's native cost beside the model's. Writes `inputs\auto\mana-error.md` and a JSON row file beside it, or the
file `--out` names. `--runs` sets the trials per pull (10) and `--zones` limits it to the comma-separated dungeons.

```powershell
.venv\Scripts\python pipeline\mana_error.py --runs 10
```

## Mana strategies over whole runs (`mana_strategies.py`)

For every finished run in the dungeon history whose combat log is on this PC, plays the run's pulls in order with
mana carried and anchored to the log's openings (`pipeline/run_mana.py`) under each strategy: your casts, the installed
advice after your reaction, the advice with no mana reserves, the advice keeping 20% or 40% of maximum mana for Holy
Shield, the advice with Seal and Judgement of Wisdom under 20%, 30% or 50% of maximum mana (`wisdom_plan.Bank`), and
your casts or the advice drinking before a pull that would open under 20%, 40% or 60%. Each strategy is compared with
the installed advice over paired trials: survival cost, lowest health, damage taken, threat, threat per second of the
run's time, the run's time with drinking, and the pulls that open under 30% of maximum mana. Writes
`inputs\auto\mana-strategies.md` and a JSON row file beside it, or the file `--out` names. `--runs` sets the trials
per pull (10), `--zones` limits it to the comma-separated dungeons and `--work` names the inputs folder (default
`inputs\auto`). `--set drinking` plays the advice drinking to each line from 10% to full instead, with none, a fifth, half or
all of the recorded gap before each pull spent drinking at no cost in time (`run_mana.Drink`), and writes
`mana-drinking-vendor.md`; the report also gives the gaps between pulls. Drinks restore mana at the best vendor drink
of each pull's level (`run_mana.VENDOR_DRINKS`, Forever tooltips); `--drinks carried` stops at Moonberry Juice, the
drink in your bags.

```powershell
.venv\Scripts\python pipeline\mana_strategies.py --runs 10
```

## Recovery between pulls (`recovery_report.py`)

For every dungeon gap between two pulls in the combat logs on this PC, reads your and the healer's mana, health and
position at the gap's edges and inside it, your logged mana gains and casts, and the addon's gap records
(`Recovery.lua`: Drink and Food auras, moving and standing time, the mana ladder, the party's drinks). It splits your
mana in each gap into logged gains, cast costs, regeneration, drinking and what is left, and reports the
healer's mana rate, overlap of your drinks with the healer's and the time from a drink's end to the next pull.
Drinking is the drink's rate over its own seconds: the rise between the first and last ladder step-up inside the
drink, less regeneration and logged gains in that span, with a low and high bound from the times the ladder was
checked. A drink with fewer than two step-ups takes the median rate of the same drink at the same level, or stays
unmeasured. Gaps whose aura reads were hidden are reported as hidden, not as gaps without drinks. The rates table
lists each drink spell and level with its sample. Power updates during drinks are counted but not treated as
ticks. The addon's records are kept in `recovery-archive.json.xz` beside the save copy, so a gap stays after its
pull leaves the save; paired builds carry the archive and return both reports. The
background refresh writes the same files after each update. Writes `inputs\auto\recovery.md` and `recovery.json`, or
under the folder `--out-dir` names; `--sv` names the SavedVariables file (default: `constants.yaml`'s). The scan of
each log is cached in `inputs\auto\recovery-history.json` by size and time.

```powershell
.venv\Scripts\python pipeline\recovery_report.py
```

## Advisor duration checks

The watcher writes `forecast-validation.json` and `accuracy.md` under `inputs/auto/`. An advisor row matches a
unique native pull within two seconds of its start and three seconds of its duration. Duplicate matches, missing
opening context, changes of profile, uncertain readings, addon errors and bosses with additional targets stay
out of calibration. The offline mana comparison subtracts the opening spend forecast from native starting mana
and clamps to the observed capacity. The opening and closing readings must be within one second of their
respective boundaries. The comparison excludes final readings before payment or a later logged mana gain.
The performance report still shows raw last readings.

The combat readings table matches retained pull diagnostics to duration forecasts using the same start time,
snapshot and duration rounded to tenths. It counts pulls with readable, hidden, mixed or unavailable readings.
Missing records may mean a check was never attempted. A readable result does not establish that a spell
was active or that the player had threat.

The recent combat diagnostics table shows the last 20 retained account-wide pulls, newest first.
It includes fights without a matching forecast and lists the access recorded for each check. An unspecified
instance type can mean an outdoor fight or an older record. These diagnostics do not train the model.

Within each zone, level and opening profile, the candidate is the median ratio of observed duration to the
uncorrected estimate, limited to 0.75 through 1.25. Each test session uses only earlier sessions and needs at
least three earlier pulls. Eight or more test pulls across at least two later log sessions must reduce mean
absolute error by at least 10% before the generator exports a correction. The final ratio uses all eligible
observations. The addon retains the original forecast for future comparisons. The revised prediction is a
total pull duration, recorded once when a different measured profile is detected with at least the opening
count and its estimate still exceeds elapsed time. Revisions never replace the opening prediction.

## Shared pack comparisons (live_encounters.py)

The gear and rotation builders use the same encounter generator for the one, two to four and
five or more attacker groups. Refresh dungeon history after changing parser versions. With
insufficient verified kills or missing direction data, the builders keep the cumulative formulas
and fixed-duration block simulation. Boss priorities still use the cumulative formulas.

For each pack size the rotation builder tests the original priority, moving Holy Shield ahead
of other global cooldowns, toggling the reserve and adding or removing Holy Strike or Consecration
one at a time. The opener stays fixed. Each of two batches runs four paired trials per duration
sample. Compare total damage per pull first. Keep the existing 2% survival limit for a trade
for threat. Require a survival advantage above the 8% replay margin to reverse the original
choice on survival alone. Among safe candidates prefer threat per second after pricing mana
carried to the next pull, then damage per second. Keep the original on unresolved ties, disagreement
between batches or a failed removal check. Any proposed change must also win on every qualifying
pull taken together with the original level weights and 40 new paired trials per pull.
The report shows the original calculation, the
finite HP decision and the effect of removing each ability.

The gear builder samples blocked damage and the Light's Fury pool with the selected priority,
the candidate sheet and each enemy's recorded attack opportunities. The additive score formula
uses this distribution for block value and Retribution Aura. Other marginal stat effects
still use the rate calculation. Historical defender armor only enters recorded character replay.

## Replay experiment flags (replay_experiment.py)

`pipeline/replay_experiment.py` is not run on its own. It holds the flags and the loading that
`switch_thresholds.py`, `defensive_thresholds.py` and `advice_vs_play.py` share. `--rotation-data` is the installed
RotationData.lua whose orders are played. `--inputs` is a recorded export from `replay_exports.py`, with `--sv` the
SavedVariables that match it; or `--template`, `--sv` and `--logs` replay combat logs as `log_sheet_replays.py`
does. Either writes one row per pull to the single `--rows` file, with `--runs` trials per pull (20) and enemy
profiles from `--history`, the dungeon history. Without `--inputs` or `--logs`, `--rows` takes the row files and the
report goes to `--out` or the screen.

## Auto objective switch thresholds (switch_thresholds.py)

`pipeline/switch_thresholds.py` replays recorded pulls with the switches the addon's Auto objective makes
(Survival below a share of maximum health, Sustain when party threat is low, Speed solo) at several thresholds,
using the orders of `--rotation-data` (an installed RotationData.lua). With `--inputs` (a recorded export from
`replay_exports.py`) and `--sv`, or with `--template`, `--sv` and `--logs` (as `log_sheet_replays.py`), it writes
one row per pull to the single `--rows` file; `--runs` is trials per pull and policy (20), `--history` the
dungeon history. Without either, `--rows` takes the row files and the report goes to `--out` or the screen; a
pull in both an addon export and a log replay keeps the export's row. `--wisdom` with `--inputs` and `--sv`
prints seal_planner's Seal of Wisdom against Fury comparison at 2 to 8% mana instead, and writes it to the one
`--rows` file. Results: [parser validation](../archive/validation/2026-12-14.md#auto-objective-switch-thresholds-14-december-2026).

```powershell
.\.venv\Scripts\python.exe pipeline\switch_thresholds.py --rotation-data inputs\RotationData.lua --inputs inputs\replay\Zul_Farrak_20261209_0204_snap1.json --rows inputs\replay\switch-zf.json
.\.venv\Scripts\python.exe pipeline\switch_thresholds.py --rows inputs\replay\switch-*.json --out inputs\replay\switch-report.md
```

## Defensive cooldown thresholds (defensive_thresholds.py)

`pipeline/defensive_thresholds.py` replays recorded pulls with the Threat order of `--rotation-data` and one rule in
front of it: cast Templar's Bulwark, Lay on Hands, Divine Shield, Divine Protection, Blessing of Protection, Holy
Light or Flash of Light on yourself while health is under a share of maximum, at several shares, and a few ladders
of two or three. The recorded casts of those spells and their heals are taken out first. A pull where a party member
healed you is also played with the healer gone. Inputs are as for `switch_thresholds.py`: `--inputs` and `--sv`, or
`--template`, `--sv` and `--logs`, each writing one `--rows` file (`--runs` trials per pull and rule, 20;
`--history` the dungeon history). Without either, `--rows` takes the row files and the report goes to `--out` or
the screen. Results: [parser validation](../archive/validation/2026-12-15.md#defensive-cooldowns-and-self-heals-15-december-2026).

```powershell
.\.venv\Scripts\python.exe pipeline\defensive_thresholds.py --rotation-data inputs\RotationData.lua --inputs inputs\replay\Zul_Farrak_20261209_0204_snap1.json --sv inputs\sv-pinned\ForeverProtLogger.lua --rows inputs\replay\defense-zf.json
.\.venv\Scripts\python.exe pipeline\defensive_thresholds.py --rows inputs\replay\defense-*.json --out inputs\replay\defense-report.md
```

## Whole dungeon runs (whole_runs.py)

`pipeline/whole_runs.py` plays each dungeon run of a combat log pull by pull in recorded order, carrying your mana,
cooldowns and Forbearance from one pull to the next. Between pulls mana regenerates (MP5, Mana Spring, Spirit
outside the five-second rule) and your logged spends and gains between the pulls (seals, blessings, Cannibalize)
are applied; mana the log shows arriving from outside the model (a camp's Mana Well) is fitted per run. Each run is
played with your recorded casts (the opening mana check) and with the advice of `--rotation-data` under the addon's
emergency ladder in five ways: carried, fresh (each pull at its recorded mana with every defensive ready, as the
one-pull replays assume), saved (Lay on Hands and Divine Shield kept for bosses), protection and favor (Blessing of
Protection added, with and without Guardian's Favor). Boss pulls are those the dungeon history (`--history`) labels
with a boss. Inputs are `--template`, `--sv` and `--logs` as for `switch_thresholds.py` (`--inputs` is not taken),
optionally `--zones` (comma-separated dungeons), each writing one `--rows` file with `--runs` trials per run and
way (20). Without `--logs`, `--rows` takes the row files and the report goes to `--out` or the screen: opening mana
against the log, the ways compared, and the share of boss pulls a use saved for bosses is ready on, by cooldown
(the source of `item_effects.BOSS_READY`). Results:
[validation](../archive/validation/2026-12-16.md#whole-dungeon-runs).

```powershell
.\.venv\Scripts\python.exe pipeline\whole_runs.py --template inputs\auto\Alcaz_Prison_20261216_0043_snap255.json --sv inputs\auto\save-copy\ForeverProtLogger.lua --rotation-data inputs\auto\RotationData.lua --logs "C:\Program Files (x86)\World of Warcraft\_forever_\Logs\WoWCombatLog-121526_194404.txt" --rows inputs\replay\runs-alcaz.json
.\.venv\Scripts\python.exe pipeline\whole_runs.py --rows inputs\replay\runs-*.json --out inputs\replay\runs-report.md
```

## Long cooldowns over whole runs (cooldown_runs.py)

`pipeline/cooldown_runs.py` tests when to spend a use effect with a long cooldown over a whole dungeon visit. It
reads each visit of the combat logs as a timeline (enemies' positions, health and deaths, your position, the damage
each enemy dealt you), and for every 2 s step of every pull it works out what one use would have done (damage,
threat and the damage you would not have taken) and what it looked worth from what you could see then. It compares
the habit of saving the use for bosses, using it on cooldown, a threshold on the in-the-moment estimate fitted on
the other visits, and the hindsight-best plan, for the shapes in `SHAPES` (Chained Essence of Eranikus' cloud, the
same cloud on 5 and 30 min cooldowns, a single-target damage use and a defensive use). It also checks the cloud's
reach against the logged uses. Inputs are the logs and `--player` (Phiir); `--shapes` picks shapes by name and
`--min-pulls` (8) leaves out shorter visits; `--table` also writes the estimate policy's uses per pull by band
as JSON, the source of `model/item_effects.USE_POLICY`. Results:
[validation](../parser-validation.md#long-cooldowns-over-whole-runs-19-december-2026).

```powershell
.\.venv\Scripts\python.exe pipeline\cooldown_runs.py "C:\Program Files (x86)\World of Warcraft\_forever_\Logs\WoWCombatLog-*.txt" --out inputs\local-comparisons\cooldown-runs\report.md
```

## Choosing a cooldown from earlier visits (cooldown_timing.py)

`python -m tools.cooldown_timing` compares the boss habit, a fitted threshold, a rule that prices later uses and
the best schedule in hindsight. It reads the same combat logs and uses the full survival cost from
`cooldown_runs.py`. Each plan starts ready. Opportunities depend on the recorded fight windows. As in
`cooldown_runs.steps`, the two-second steps start at a pull's first exchange and stop at its last. All plans
require a positive estimate. Only enemies seen fighting by that step count toward the estimate or identify a boss.
The report makes no change to advice or scores.

A defensive use can respond to a hit at that step and prevent damage only after it. A single-target use stays
on the last enemy you hit in the pull that you had not seen die. A cloud stays at your last observed position.
Later movement and deaths determine which ticks land. The estimate of damage avoided by killing an enemy sooner
uses only hits from the first possible tick onward in the recorded damage rates. It still assumes the group's
other actions and healing stay as recorded.

The timing rule compares two quantities in healer mana pools.

1. A use now earns the mean score of earlier steps with the same boss status and estimate range. The ranges
   follow the threshold cutoffs in `cooldown_runs.THRESHOLDS`.
2. Spending now can cost a later use. At the same elapsed time in each earlier visit that lasted that long,
   compare the best schedule after now with the best schedule starting when the cooldown returns. Average the
   differences. These schedules know the earlier visits in full, so waiting can look better than it is in play.

Spend when a positive gain covers that cost. If either estimate lacks history, use the threshold fitted on earlier
visits. The report lists the chosen times, both estimates and how often a hindsight use fell during recharge or
while the rule was waiting.

The comparison needs maximum health within each visit. Training also needs an enemy level and leaves room after
the last hit for death and position samples. Visits use the log timestamps. Both fits weight history by
`exp(-levels behind / LEVEL_SCALE)` from the cumulative model. The level reached is the highest median enemy
level of any completed visit so far plus `ABOVE`. The cumulative model filters individual pulls. This study
keeps a schedule intact by dropping a whole training visit when its median enemy level falls more than
`LEVEL_GAP` below the highest previous median. Such visits still count in the evaluation. Differences show
sampling error across the same evaluated visits. They do not measure error in the simulated effects.

Use `--shape` for any one name in `cooldown_runs.SHAPES` (default `cloud`), `--player` for the character (Phiir)
and `--min-pulls` for the shortest visit to include (8 pulls). The report prints unless you give `--out`.

```powershell
.\.venv\Scripts\python.exe -m tools.cooldown_timing "C:\Program Files (x86)\World of Warcraft\_forever_\Logs\WoWCombatLog-*.txt" --shape cloud --out inputs\local-comparisons\cooldown-timing.md
```

## Advice orders over whole runs (run_orders.py)

`pipeline/run_orders.py` chooses each band's advice order by playing whole recorded dungeon runs with your mana,
cooldowns and Forbearance carried from pull to pull (`pipeline/carried_runs.py`, as `whole_runs.py` plays them),
instead of one pull at a time. Each band's candidates are the installed order of `--rotation-data` and its
neighbours (Holy Shield moved, Consecration or Holy Strike removed or added, Holy Shield's mana kept or not); boss
pulls play the "Single boss" order. Every candidate plays every run `--runs` times (20) on the same dice under the
addon's Auto switch and emergency ladder. Runs are weighted to `--level` (default: the highest level among them) by
exp(-levels below / 8). A candidate replaces the installed order when its survival cost in the healer's mana is
lower by more than two paired standard errors, or is not higher by more than two and its threat is higher by more
than two, on all runs and on the earlier and the later half of the runs by date separately. Inputs are `--template`,
`--sv`, `--logs` and `--history` as for `whole_runs.py` (`--inputs` is not taken), optionally `--zones`; `--workers`
logs are played at once (one fewer than the processors), and `--fresh` also plays every candidate one pull at a time
as a control. Without `--logs`, `--rows` takes the row files and the report goes to `--out` or the screen.

`--auto` is the PC refresh's step: it reads `inputs\auto`'s dungeon history, the newest export with a whole snapshot,
the installed `RotationData.lua`, the save copy (or `--sv`) and the logs of the history's sessions within 12 levels
of the character, and writes `inputs\auto\run-orders.json` (the picks) and `run-orders.md` (the report). The next
build holds each band whose installed order is a pick's base to that pick (`live_encounters.refine`). The file keeps
a key of the code, history, logs, installed orders and the character's level and spells, and an unchanged key skips
the comparison. Results: [validation](../archive/validation/2026-12-16.md#advice-orders-over-whole-runs).

```powershell
.\.venv\Scripts\python.exe pipeline\run_orders.py --template inputs\auto\Alcaz_Prison_20261216_0043_snap255.json --sv inputs\auto\save-copy\ForeverProtLogger.lua --rotation-data inputs\auto\RotationData.lua --logs "C:\Program Files (x86)\World of Warcraft\_forever_\Logs\WoWCombatLog-121526_194404.txt" --fresh --rows inputs\replay\orders.json
.\.venv\Scripts\python.exe pipeline\run_orders.py --rows inputs\replay\orders.json --level 52 --out inputs\replay\orders.md
.\.venv\Scripts\python.exe pipeline\run_orders.py --auto
```

## Boss-specific auras and stuns (boss_auras.py)

`pipeline/boss_auras.py` plays each boss with a spell profile (`config/boss_spells.json`) in the dungeons within four
levels of the character in place of the boss of every recorded single-boss pull near that level, and compares
Retribution Aura, Devotion Aura and each learned resistance aura, and Hammer of Justice's places
(`live_encounters.justice_check`), on the event simulator with the group healer. Devotion's armor on the rest of the
group counts (`pipeline/aura_comparison.py`); a resistance aura's effect on them is not measured. `--inputs` is the export, `--sv` the
save, `--history` the dungeon history (its folder also holds `enemy-kinds.json`) and `--rotation` the installed
`RotationData.lua`, whose single-boss order and aura are the baseline. The report goes to `--out` or the screen. The
PC refresh does not run it. Results: [validation](../archive/validation/2026-12-16.md#boss-specific-auras-and-stuns).

```powershell
.\.venv\Scripts\python.exe pipeline\boss_auras.py --inputs inputs\auto\Alcaz_Prison_20261216_0043_snap268.json --sv inputs\auto\save-copy\ForeverProtLogger.lua --history inputs\auto\dungeon-history.json --rotation inputs\auto\RotationData.lua --out inputs\boss-auras.md
```

## The advice against your casts (advice_vs_play.py)

`pipeline/advice_vs_play.py` replays recorded pulls twice with the same dice: once with your recorded casts and
once with the order the addon's Auto objective would have shown (Survival under 50% health, Threat when party
threat is urgent, Sustain under 80% of your threat, otherwise the band's Threat order from `--rotation-data`). The
advice is pressed your own median wait after each global cooldown, measured from your casts in that pull; the
report also shows it pressed at once. Casts the advice does not choose stay at their recorded times. Inputs are as
for `switch_thresholds.py`: `--inputs` and `--sv`, or `--template`, `--sv` and `--logs`, each writing one `--rows`
file (`--runs` trials per pull, 20; `--history` the dungeon history). `--chain` with `--inputs` plays the run in order instead, carrying the
advice's mana from pull to pull as `pull_alternatives.py` does and counting the drinking it needs. Without either,
`--rows` takes the row files and the report goes to `--out` or the screen. Results:
[parser validation](../archive/validation/2026-12-14.md#the-advice-against-your-casts-14-december-2026).

```powershell
.\.venv\Scripts\python.exe pipeline\advice_vs_play.py --rotation-data inputs\RotationData.lua --inputs inputs\replay\Zul_Farrak_20261209_0204_snap1.json --rows inputs\replay\advice-zf.json
.\.venv\Scripts\python.exe pipeline\advice_vs_play.py --chain --rotation-data inputs\RotationData.lua --inputs inputs\replay\Zul_Farrak_20261209_0204_snap1.json --rows inputs\replay\advice-chain-zf.json
.\.venv\Scripts\python.exe pipeline\advice_vs_play.py --rows inputs\replay\advice-*.json --out inputs\replay\advice-report.md
```

## Seal of Light, Seal of Justice and Blessing of Sacrifice (`seal_comparison.py`)

`pipeline/seal_comparison.py` plays each trash band's installed order (`--rotation-data`, default
`inputs\auto\RotationData.lua`) on the band's qualifying recorded pulls from `--history` (default
`inputs\auto\dungeon-history.json`) with the sheet and spellbook of the export in `--inputs`, with Seal of Fury
and with Seal of Light or Seal of Justice in its place. `--band` limits it to one band (repeatable). `--logs`
(a glob, repeatable) adds the Blessing of Sacrifice table: per party member, the enemy hits on them in your pulls
and the damage the blessing would have moved to you. `--rates` (with `--inputs`) adds the healer mana rates behind
the survival cost in `live_encounters.py` (`LOWEST_RATE`, `TAKEN_RATE`), per band and pooled over the pack bands;
re-measure them when the healer model or the level changes. `--out` writes the report to a file. It takes about a
minute for all three bands.

```powershell
.\.venv\Scripts\python.exe pipeline\seal_comparison.py --inputs inputs\auto\Maraudon_20261214_2354_snap206.json --logs "C:\Program Files (x86)\World of Warcraft\_forever_\Logs\WoWCombatLog-*.txt" --out inputs\seals.md
```

See [Seal of Light, Seal of Justice and Blessing of Sacrifice](../archive/validation/2026-12-15.md#seal-of-light-seal-of-justice-and-blessing-of-sacrifice-15-december-2026).

## Banking mana with Seal of Wisdom (wisdom_plan.py)

`pipeline/wisdom_plan.py` plays each addon-recorded run in order with the addon's Auto advice (as
`advice_vs_play.py` does) and once more per Wisdom plan around it: Seal of Wisdom and its Judgement on your target
while mana is under a share of maximum, then Seal of Fury, or the seal kept until mana reaches a higher share,
optionally only while one or two enemies are engaged. Mana carries from pull to pull. A pull that would open below
both its recorded mana and `--reserve` of maximum (0.40, `pull_alternatives.RESERVE`) waits for it at `--rate` of
maximum per second (0.05); `--reserve 0` lets every pull open at whatever mana the plan left. `--finite` makes
the enemies that died in the recording die from damage instead (`pull_sim_report.finite_encounter`), so a pull
where you deal less damage lasts longer and you take more swings; the report then compares your recorded casts'
replayed length with the recorded one. With `--inputs`, a
replay export, `--sv` its SavedVariables, `--rotation-data` the installed RotationData.lua, `--runs` trials per
run (10) and `--history` the dungeon history, it writes one `--rows` file. Without `--inputs`, `--rows` takes the
row files and the report goes to `--out` or the screen. Compare files with the
same plans and recovery settings. The report uses the common trial count
across runs and averages threat per second over those trials. Older files
without recovery settings can be compared separately. See the
[paired recovery results](../archive/validation/2026-12-15.md#wisdom-with-paired-recovery-15-december-2026).

```powershell
.\.venv\Scripts\python.exe pipeline\wisdom_plan.py --rotation-data inputs\auto\RotationData.lua --inputs inputs\replay\Zul_Farrak_20261209_0204_snap1.json --reserve 0 --rows inputs\replay\wisdom-zf.json
.\.venv\Scripts\python.exe pipeline\wisdom_plan.py --rows inputs\replay\wisdom-*.json --out inputs\replay\wisdom-report.md
```

## Simulator error by mechanic (sim_errors.py)

`pipeline/sim_errors.py` shows where the pull simulator and the log disagree. It works in two
steps. With `--inputs` (a recorded export), `--sv` (the intact SavedVariables that match it) and
`--runs` (trials per pull, 200 unless given) it replays every recorded pull of that export and
writes one row per pull to the single file named by `--rows`. `--history` selects the dungeon
history that names the dual wielding enemies; the export's own sessions are left out of that
decision. Without `--inputs`, `--rows` takes any number of row files and the script prints the
report, or writes it to `--out`.

The report gives, for each measure and group of pulls (all, run, pack size, enemy level, enemy
kind), the simulated total against the logged one and z, the difference in standard deviations of
the simulated total. It lists cells with absolute z of 3 or more. Small or rare samples may
not follow a normal distribution. A separate table shows differences when every trial gives
the same result, including effects absent from the simulation. The replay keeps the recorded
casts, swing times, hit sizes and facing. Check both the combat rule and the completeness
of the original observations before adjusting a formula.

## Shield and mana evidence (shield_audit.py)

Run `pipeline/shield_audit.py` to print per-session JSON from current and archived logs. It groups
paired Seal of Fury damage and absorb grants by zone and level, checks remaining pools at removal,
counts split hits, and compares native cost fields with short intervals between mana readings.
The output belongs in local `inputs/`.
