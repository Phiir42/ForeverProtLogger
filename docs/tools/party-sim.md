# Party simulation

## tools/party_sim.py

Run from the desktop checkout with one or more advanced Forever combat logs. Give each log once. Keep the
report under the ignored inputs folder on the PC. It changes no scores, advice or saved records.

```powershell
.venv\Scripts\python -m tools.party_sim run.txt
.venv\Scripts\python -m tools.party_sim --details first.txt second.txt > inputs\party-sim.md
```

The report uses the configured character. Use `--guid` for another protection paladin.
With `--details` it lists each member's lowest health, damage taken, effective healing received, damage
dealt and death in each pull. It also shows healer spending and estimated mana gains. Pull numbers follow
input order. A member number identifies a player within one pull only.
Use the [validation report](party-validation.md) to include every configured log and check for missing runs.

### What changed when you switched targets?

The log column counts what happened. Both estimates use the same opening health, actors and recorded
opportunities. Health, threat, healing and enemy survival evolve together until each plan ends. The
model follows the recorded melee targets except when a kill happens earlier or later. In the alternative,
you spend a melee swing on an enemy whose last swing was at a surviving teammate
and whose highest estimated threat is still on that
teammate. If several qualify, you try the smallest threat gap first. You do not change your spell targets.

A negative change means the rest of the party took less damage. Check your own health, deaths, enemies
killed, time to finish and healer mana too. A group that dies early can take less damage. Compare the
plans on pairs where both clear the pack and check deaths and unfinished outcomes on all attempts.
The mean absolute error compares the model with the same logs that supplied its attacks. It measures
agreement on those pulls. It cannot validate the alternative.

The range shows the smallest and largest paired change across the fitted healer's early, median and late
thresholds (25th, 50th and 75th percentiles), uncertain opening mana and both possibilities for unknown
Righteous Fury. It also tests the extreme case where the modeled healer makes no attacks. The central pair
attempts the healer's recorded attacks, uses median thresholds and assumes the aura active until a known state.
These choices are judgements. The range does not cover every uncertainty or give a probability.
It stays unknown for variable lengths if either plan fails to clear under any of the assumptions.

### When the fight ends

The [native parser](capture.md) ends your window at the last hostile exchange involving you. Party members
can keep fighting. The replay checks the same enemies for killing blows up to the configured pull gap later,
stopping at a new pull, zone or log. It needs one final killing blow per enemy and a stable maximum health.
Replaying damage and healing from each reconstructed opening must reproduce every kill. It allows the
same measured rounding corrections as the [enemy health audit](calibration.md#enemy-health-audit-enemy_healthpy).

On those pulls, each plan stops at its own last kill or when every player dies. The [battle rules](party-battle.md)
describe how measured melee can continue after the recording. A limit or lack of further attacks can leave
enemies alive. The report calls that fight unfinished. If the deaths cannot be verified, the report keeps
the original window and leaves kill time unknown. The [cast study](dynamic-fights.md) changes your spells
against a recorded party damage schedule. This study changes melee targets and lets the party react.

### What the log supplies

The [native parser](capture.md) defines the windows. The roster contains you and the party or raid players
who attacked an enemy, received an attack or exchanged a heal. The report counts one swing per attempt,
including misses. The second copy of a landed swing supplies a health reading only. Observed damage
excludes overkill. Observed healing excludes overheal and absorbed healing. Lowest observed health is the
lowest reading, or zero on a confirmed death. Sparse readings can miss the minimum. The report counts a
player death on a killing blow or when a death marker and a zero-health reading agree within that pull.
An unconfirmed player death marker leaves the minimum unchanged and produces a warning. Enemy kills use
either the killing blow or the death marker. Each actor counts at most once per pull.

Self-damage and environmental hits count against participating players inside the same window.
They do not identify a new attacker or earn threat. The environmental overkill field was zero
on both lethal and nonlethal hits in the [validation](../parser-validation.md), so the log needs
both a death marker and zero health to confirm such a death. The simulation applies the gross hit
to the health still available in that trial.

For each actor, the first health reading plus effective damage and minus effective healing through that
reading estimates opening health. A change in a living player's maximum health preserves that player's
health percentage before hits at the same time. The replay keeps the first maximum for each enemy.
If the opening exceeds that maximum the report caps it and says so. Missing
opening health or unreadable healing leaves the observations in the report and excludes that pull from
the paired totals. The study counts the supplied windows equally. It does not project a typical fight
for a new level.

### How the estimates work

Each player and enemy has its own health. Death stops its attacks and heals. A melee attacker whose
target died switches to the engaged enemy with least health. [Enemies that outlive their recorded
kill](party-battle.md) have priority. Damage from other sources against these
enemies stays on its original target and earns no modeled threat for the group. Enemy spells stay on
their recorded targets. Each reassigned swing retains its logged damage or miss. A different target
could have different armor, avoidance, distance or absorbs.

Enemy swings use estimated threat from earlier timestamps. The highest living player on that enemy's
threat list takes the swing. Ties keep the previous victim when possible, using the logged first target
for an opening tie. Otherwise roster order breaks ties. The [party threat study](party-threat.md)
describes the multipliers. Effective heals split their threat among enemies already fighting and still alive.
The estimates omit taunts, threat resets, pets as targets and other players' threat modifiers.
At a shared timestamp, incoming attacks resolve first, then party attacks, then healing. These target and
timing rules are judgements.

The likely healer is the single other player who restored the most health to you. Ties, no effective
healing on you or missing healer mana leave the simulation using recorded heals. With an identified
healer and mana, generated heals replace the healer's active healing spells. The first mana reading estimates
the opening budget. On a paid cast that reading precedes the debit in the isolated cases we could resolve
([parser validation](../parser-validation.md)). The range tests the higher opening balance if payment
had already happened. A final mana reading must coincide with the end of the fight.

The [healer schedule](party-healer.md) gives each attack, utility spell and heal one caster and one mana pool.
Rejected casts cannot deal damage or supply Dark Sacrifice mana later. A passive Touch of the
Grave heal requires its own hit to land. The model omits shield effects and
Prayer of Mending. A logged effect can land during another cast when the earlier spell has already succeeded.

One healer chooses among all injured survivors, including itself. It projects recent damage over a cast
using the [fitted healer](../../pipeline/healer_observations.py). It starts a direct heal on the player
with the highest projected fraction missing when that fraction reaches its threshold. Ties use roster
order, you first. The patient stays fixed during the cast. Death of either player cancels the cast.
A direct heal costs mana when it lands. Otherwise the healer can use Renew on the highest-risk eligible
player when the measured cast chance reaches half and the current deficit meets the threshold. Renew
costs mana immediately, takes the global cooldown and ticks separately. Casts require enough mana.
Sizes use the fit's reference health when available and your opening maximum health otherwise. The model
uses the fitted median direct heal or fitted Renew amount unless a shortage forces a cheaper direct heal.
That heal uses the time, cost and size of an earlier cast. Healing stops at
the recipient's maximum. The fit measured healing on you. Extending it to
everyone and choosing patients this way are unmeasured assumptions.
