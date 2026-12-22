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
dealt and death in each pull. It also shows healer mana spent. Pull numbers follow input order. A member
number identifies a player within one pull only.

### What changed when you switched targets?

Each comparison covers the same recorded pull through your last hostile exchange. The log column counts
what happened. Both estimates use the same opening health, actors, attack times and attack amounts. The
model keeps the recorded melee targets while they live. In the alternative, you spend a melee swing on an
enemy whose last swing was at a surviving teammate and whose highest estimated threat is still on that
teammate. If several qualify, you try the smallest threat gap first. You do not change your spell targets.

A negative change means the rest of the party took less damage. Check your own health, deaths, enemies
killed, healer mana and remaining enemies too. An enemy that lives beyond the recording has no further
attacks in these estimates. The report cannot tell whether the party would have finished that fight.
The mean absolute error compares the model with the same logs that supplied its attacks. It measures
agreement on those pulls. It cannot validate the alternative.

The range shows the smallest and largest paired change across the fitted healer's early, median and late
thresholds (25th, 50th and 75th percentiles), uncertain opening mana and both possibilities for unknown
Righteous Fury. It also tests the extreme case where the modeled healer makes no attacks. The central pair
keeps the healer's recorded attacks, uses median thresholds and assumes the aura active until a known state.
These choices are judgements. The range does not cover every uncertainty or give a probability.

### What the log supplies

The [native parser](capture.md) defines the windows. The roster contains you and the party or raid players
who attacked an enemy, received an attack or exchanged a heal. The report counts one swing per attempt,
including misses. The second copy of a landed swing supplies a health reading only. Observed damage
excludes overkill. Observed healing excludes overheal and absorbed healing. Lowest observed health is the
lowest reading, or zero on a confirmed death. Sparse readings can miss the minimum. The report counts a
player death on a killing blow or when a death marker and a zero-health reading agree within that pull.
An unconfirmed player death marker leaves the minimum unchanged and produces a warning. Enemy kills use
either the killing blow or the death marker. Each actor counts at most once per pull.

For each actor, the first health reading plus effective damage and minus effective healing through that
reading estimates opening health. The estimate uses the first maximum throughout. It can miss an effect
that changed maximum health. If the opening exceeds that maximum the report caps it and says so. Missing
opening health or unreadable healing leaves the observations in the report and excludes that pull from
the paired totals. The study counts the supplied windows equally. It does not project a typical fight
for a new level.

### How the estimates work

Each player and enemy has its own health. Death stops its attacks and heals. A melee attacker whose
target died switches to the engaged enemy with least health. Damage from other sources against these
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
healer and mana, generated heals replace that player's recorded heals. The first mana reading estimates
the opening budget. On a paid cast the [log configuration](../../config/constants.yaml) places that
reading before payment and [recovery](../../pipeline/recovery.py) places it after. The range also tests
adding back the cast cost up to the mana maximum. The log shows mana spent
on all recorded casts. The model spends only on direct heals and Renew. It omits mana recovery,
shields as separate casts and Prayer of Mending.

Both main estimates replay the healer's recorded attacks, including misses, with the same rules for
damage, threat, targeting and death as other players. Their timing stays fixed and can overlap a
generated heal. The model schedules no new attacks for the healer and charges no time or mana for the
recorded ones. It can overstate how much healing the player could fit around those attacks.

One healer chooses among all injured survivors, including itself. It projects recent damage over a cast
using the [fitted healer](../../pipeline/healer_observations.py). It starts a direct heal on the player
with the highest projected fraction missing when that fraction reaches its threshold. Ties use roster
order, you first. The patient stays fixed during the cast. Death of either player cancels the cast.
A direct heal costs mana when it lands. Otherwise the healer can use Renew on the highest-risk eligible
player when the measured cast chance reaches half and the current deficit meets the threshold. Renew
costs mana immediately, takes the global cooldown and ticks separately. Casts require enough mana.
Sizes use your maximum health and the fitted median direct heal or fitted Renew amount for every
recipient. Healing stops at the recipient's maximum. The fit measured healing on you. Extending it to
everyone and choosing patients this way are unmeasured assumptions.
