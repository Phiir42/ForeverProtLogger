# Answered studies

The results of these studies informed the advice and facts register. To reproduce them, use the
[original checkout](https://github.com/Phiir42/ForeverProtLogger/tree/c5dcbb0869decf5a64d38de203feaedde128197b) with its matching dependencies.
The links below point to the original files, including the two tests that shared larger suites.

- [pipeline/ability_comparison.py](https://github.com/Phiir42/ForeverProtLogger/blob/c5dcbb0869decf5a64d38de203feaedde128197b/pipeline/ability_comparison.py)
- [pipeline/cleanse_comparison.py](https://github.com/Phiir42/ForeverProtLogger/blob/c5dcbb0869decf5a64d38de203feaedde128197b/pipeline/cleanse_comparison.py)
- [pipeline/debuff_scan.py](https://github.com/Phiir42/ForeverProtLogger/blob/c5dcbb0869decf5a64d38de203feaedde128197b/pipeline/debuff_scan.py)
- [pipeline/exorcism_comparison.py](https://github.com/Phiir42/ForeverProtLogger/blob/c5dcbb0869decf5a64d38de203feaedde128197b/pipeline/exorcism_comparison.py)
- [pipeline/joint_search.py](https://github.com/Phiir42/ForeverProtLogger/blob/c5dcbb0869decf5a64d38de203feaedde128197b/pipeline/joint_search.py)
- [pipeline/shieldsworn_respec.py](https://github.com/Phiir42/ForeverProtLogger/blob/c5dcbb0869decf5a64d38de203feaedde128197b/pipeline/shieldsworn_respec.py)
- [pipeline/stun_comparison.py](https://github.com/Phiir42/ForeverProtLogger/blob/c5dcbb0869decf5a64d38de203feaedde128197b/pipeline/stun_comparison.py)
- [tests/test_ability_formulas.py](https://github.com/Phiir42/ForeverProtLogger/blob/c5dcbb0869decf5a64d38de203feaedde128197b/tests/test_ability_formulas.py)
- [tests/test_cleanse.py](https://github.com/Phiir42/ForeverProtLogger/blob/c5dcbb0869decf5a64d38de203feaedde128197b/tests/test_cleanse.py)
- [tests/test_exorcism_comparison.py](https://github.com/Phiir42/ForeverProtLogger/blob/c5dcbb0869decf5a64d38de203feaedde128197b/tests/test_exorcism_comparison.py)
- [tests/test_shield_sim.py](https://github.com/Phiir42/ForeverProtLogger/blob/c5dcbb0869decf5a64d38de203feaedde128197b/tests/test_shield_sim.py)
- [tests/test_stun_comparison.py](https://github.com/Phiir42/ForeverProtLogger/blob/c5dcbb0869decf5a64d38de203feaedde128197b/tests/test_stun_comparison.py)

## Usage, as documented before removal

### Conditional abilities (`ability_comparison.py`, `exorcism_comparison.py`, `stun_comparison.py`, `cleanse_comparison.py`)

Both commands use the shared loader in `ability_comparison.py`. Pass the export
with `--inputs`, override the save with `--sv` or the dungeon history with
`--history`, choose paired trials per sample with `--runs` and the initial
random seed with `--seed`. Use `--report` to write a file.

### Exorcism

Compare omitting Exorcism, using it before other direct damage spells and
using it last. The target must be an Undead or Demon in range for this
comparison to apply. The command reads the English tooltip and Holy power at
the saved character level. The first table holds duration fixed. The second
lets enemy death times change on complete pulls with reproducible killing
blows. It includes the group healer and the recorded party's damage.

```powershell
.venv\Scripts\python pipeline\exorcism_comparison.py --inputs inputs\auto\Stranglethorn_Vale_20261213_0220_snap174_pooled.json --runs 40 --seed 400000 --report inputs\exorcism.md
```

### Hammer of Justice

Compare one Hammer of Justice at the first melee opportunity or after the first Holy
Shield with the same order without a stun. Each pack size uses the
level-weighted dungeon history.

```powershell
.venv\Scripts\python pipeline\stun_comparison.py --inputs inputs\auto\Stranglethorn_Vale_20261213_0220_snap174_pooled.json --runs 200 --seed 400000 --report inputs\hammer-of-justice.md
```

The report separates a miss or immunity, half duration and full duration. It assumes
an available cooldown, a target in melee range when cast and enemies that live for
the whole sample. It cannot identify interruptions or recommend stunning a particular
enemy. See the [stun comparison](../validation/2026-12-14.md#hammer-of-justice-14-december-2026).

### Cleanse

Compare Cleanse (or Purify) in front of the order with the order alone, for each damaging effect it removes that
the debuff scan found on you. `--debuffs` takes the scan's output. See
[Cleanse and Purify](../validation/2026-12-15.md#cleanse-and-purify-15-december-2026).

```powershell
.venv\Scripts\python pipeline\cleanse_comparison.py --inputs inputs\auto\Maraudon_20261214_2354_snap189.json --debuffs inputs\debuffs.json --runs 20 --seed 500000 --report inputs\cleanse.md
```


### Debuffs on you and the group (`debuff_scan.py`)

Reads the combat logs for debuffs creatures put on you and your group, their periodic damage and the dispels that
ended them, and writes one row per effect with its dispel type and whether Cleanse and Purify remove it. `--logs`
takes log files or folders (the archive folder too), `--out` the JSON to write, `--since YYYY-MM-DD` limits the rows
to newer logs while the dispel types still come from all of them, and `--guid` overrides the character GUID from
constants.yaml.

```powershell
.venv\Scripts\python pipeline\debuff_scan.py --logs "C:\Program Files (x86)\World of Warcraft\_forever_\Logs" --since 2026-12-06 --out inputs\debuffs.json
```



### Joint equipment and rotation comparison (joint_search.py)

Run `pipeline/dungeon_history.py` to refresh the local archive. Supply the current sheet with
`--inputs`, choose `--band` from `1 attacker`, `2-4 attackers`, `5+ attackers` or `Single boss`, and optionally
filter to pulls containing an exact `--enemy` name. The last band includes boss encounters with adds.
Use `--history` to select another archive belonging to the same character. The search requires the
cumulative minimum weight and at least two sessions. A named pack still includes the other attackers.

```powershell
.venv\Scripts\python pipeline\joint_search.py --inputs inputs\current.json --band "2-4 attackers" --enemy "Krol'dok Brute" --bulwark --runs 24
```

`--runs` is the number of simulations per shape and candidate. Repeat with a different nonnegative
`--seed` to check stability. `--bulwark` means the cooldown is available and Forbearance is absent.
It compares saving Bulwark with allowing it at the beginning, middle or end of a median pull. A delayed
cast waits until affordable. The search knows the historical median duration but cannot see upcoming hits.
The character starts with Fury already paid. The search tests the cumulative Fury priorities, including
reserving Holy Shield mana, on the equipped character and each supported individual swap. It lists
unsupported changes. It does not optimize sets, weapons, offhands, other seals or the next pull.

The same enemy rolls and starting mana fractions apply to each candidate. The report shows one example
sequence, the priorities, incoming damage, threat, damage dealt, mana spent, block refunds and ending mana.
Both reports require the recorded hits to account for every enemy death at the logged time and
at least two qualifying sessions. Each enemy starts with its recorded maximum HP. Other players
and pets repeat their recorded hits. The simulated paladin replaces the character's recorded attacks.
When a target dies its remaining attacks stop. The next available target follows the recorded order
of first melee contact. The paladin repeats recorded melee target changes while the new target is alive. Enemies receive their recorded effective heals up to maximum HP while the recipient and
any identified healer are alive. If a target survives longer, external damage continues at its observed effective
rate and previous melee attackers continue at the band cadence. No extra spell hits are invented.
The lowest mean total damage taken per completed pull defines the survival group using the existing 2% tolerance.
With `--rival-tps`, minimize the fraction of enemy time above the melee aggro threshold within that group.
This is a scenario with one rival generating the supplied threat per second on each enemy from contact.
Without that input the comparison uses threat per second. Within 1% of the most threat, prefer more damage.
This experimental report does not change addon priorities or item rankings.


### Pricing the Shieldsworn respec (`shieldsworn_respec.py`)

Runs each talent build that reaches Shieldsworn in each fight and reports threat and damage taken per second against your current build.

```powershell
.venv\Scripts\python pipeline\shieldsworn_respec.py --inputs inputs\auto\Zul_Farrak_20261209_0204_snap41.json --keep-pursuit --report inputs\shieldsworn.md
```

`--keep-pursuit` keeps Pursuit of Justice and prices the level 49 to 52 talent points instead of a respec. `--shared-cooldown` is the low case, where the strike's Shield Specialization proc shares the blocks' 3 s cooldown. `--mobs` (default 1 2 4), `--length` and `--start-mana` set the fights, `--report` writes the table, and `--sv` overrides the SavedVariables path.
