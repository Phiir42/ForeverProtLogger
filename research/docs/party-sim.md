# Party simulation

## research/party_sim.py

Run from the desktop checkout with one or more advanced Forever combat logs. Give each log once. Keep the
report under the ignored inputs folder on the PC. It changes no scores, advice or saved records.

```powershell
.venv\Scripts\python -m research.party_sim run.txt
.venv\Scripts\python -m research.party_sim --details first.txt second.txt > inputs\party-sim.md
```

The report uses the configured character. Use `--guid` for another protection paladin.
With `--details` it lists each member's lowest health, damage taken, effective healing received, damage
dealt and death in each pull. It also shows healer spending and estimated mana gains. Pull numbers follow
input order. A member number identifies a player within one pull only.
Use the [validation report](party-validation.md) to include every configured log and check for missing runs.

### What would attacking loose enemies have changed?

The log column counts what happened. Three trials replay it from the same opening health, actors and
recorded attacks. Health, threat, healing and enemy survival evolve together until each trial ends.

| Column | Enemy targets and heals | Your attacks |
| --- | --- | --- |
| Forecast | Chosen by rule | As recorded |
| Replay | As recorded while the players concerned live | As recorded |
| Switch | As in the replay until a change in threat or health alters them | Moved to loose enemies |

The forecast shows how well the rules predict a fight nobody has recorded. The replay shows how closely the
simulation can reproduce the log. The switch answers what your choice of target would have changed, so
compare it with the replay.

A loose enemy last swung at a living teammate. The switch moves your melee swings, Holy Strikes and
Judgements to a loose enemy in reach, trying the one with the smallest threat gap first. Reach is 8 yards for
swings and Holy Strikes and 10 for Judgements, between positions the log showed in the last four seconds.
The bonus damage of a swing follows it. An enemy hit by Judgement of Fury needs no second attack before its
next swing. The first attack on an enemy that nobody has fought yet stays on it. The switch adds no attacks
and no walking.

A negative change means the rest of the party took less damage. Check your own health, deaths, enemies
killed, time to finish and healer mana too. A group that dies early can take less damage. Compare the
replay and the switch on pairs where both clear the pack and check deaths and unfinished outcomes on all
attempts. In a close fight any small change alters who dies. The [study](party-validation.md#researchparty_studypy)
therefore measures the switch over all recorded pulls against a control. The mean absolute error compares
the forecast with the same logs that supplied its attacks. It measures agreement on those pulls.

The range shows the smallest and largest paired change across the fitted healer's early, median and late
thresholds (25th, 50th and 75th percentiles), uncertain opening mana, both possibilities for unknown
Righteous Fury and four sets of rolls for the enemies' targets. It also tests the extreme case where the
modeled healer makes no attacks. The central pair
attempts the healer's recorded attacks, uses median thresholds and assumes the aura active until a known state.
These choices are judgements. The range does not cover every uncertainty or give a probability.
It stays unknown for variable lengths if either trial fails to clear under any of the assumptions.

### When the fight ends

The [native parser](../../docs/tools/capture.md) ends your window at the last hostile exchange involving you. Party members
can keep fighting. The replay checks the same enemies for killing blows up to the configured pull gap later,
stopping at a new pull, zone or log. It needs one final killing blow per enemy and a stable maximum health.
Replaying damage and healing from each reconstructed opening must reproduce every kill. It allows the
same measured rounding corrections as the [enemy health audit](../../docs/tools/calibration.md#enemy-health-audit-enemy_healthpy).

On those pulls, each trial stops at its own last kill or when every player dies. The [battle rules](party-battle.md)
describe how measured melee can continue after the recording. A limit or lack of further attacks can leave
enemies alive. The report calls that fight unfinished. If the deaths cannot be verified, the report keeps
the original window and leaves kill time unknown. The [cast study](dynamic-fights.md) changes your spells
against a recorded party damage schedule. This study changes your targets and lets the party react.

### What the log supplies

The [native parser](../../docs/tools/capture.md) defines the windows. The roster contains you and the party or raid players
who attacked an enemy, received an attack or exchanged a heal. The report counts one swing per attempt,
including misses. The second copy of a landed swing supplies a health reading only. Observed damage
excludes overkill. Observed healing excludes overheal and absorbed healing. Lowest observed health is the
lowest reading, or zero on a confirmed death. Sparse readings can miss the minimum. The report counts a
player death on a killing blow or when a death marker and a zero-health reading agree within that pull.
A death that shows only after the window's last hit counts too if nothing hit that player in between.
An unconfirmed player death marker leaves the minimum unchanged and produces a warning. Enemy kills use
either the killing blow or the death marker. Each actor counts at most once per pull.

Self-damage and environmental hits count against participating players inside the same window.
They do not identify a new attacker or earn threat. The environmental overkill field was zero
on both lethal and nonlethal hits in the [validation](../../docs/parser-validation.md), so the log needs
both a death marker and zero health to confirm such a death. The simulation applies the gross hit
to the health still available in that trial.

A reading can differ from the last one by more than the logged hits and heals explain. Life Tap and
regeneration do this. The replay applies the unexplained part at that reading and never lets it kill.

For each actor, the first health reading plus effective damage and minus effective healing through that
reading estimates opening health. A change in a living player's maximum health preserves that player's
health percentage before hits at the same time. The replay keeps the first maximum for each enemy.
If the opening exceeds that maximum the report caps it and says so. Missing
opening health or unreadable healing leaves the observations in the report and excludes that pull from
the paired totals. The study counts the supplied windows equally. It does not project a typical fight
for a new level.

### How the estimates work

Each player and enemy has its own health. Death stops its attacks and heals. An attack that the log shows on an
enemy already dead is lost. When the switch kills an enemy earlier than the replay does, the party's later attacks on
it continue on the engaged enemy with least health. For melee swings
[enemies that outlive their recorded kill](party-battle.md) have priority. Damage from outside the roster
earns no modeled threat for the group. Enemy spells stay on their recorded targets.

Damage that lands after its source died in the trial, such as a spell in flight, is lost as well. In the replay of
the development logs that is 2.3% of the damage the party took.

The log gives each enemy's first target. After that every swing draws one from chances
[measured on the recorded swings](../party_targets.py). An enemy usually keeps its target. The odds that
it turns to another player rise with that player's threat divided by the threat of its present target. They
rise further for you if you damaged the enemy since its last swing. The healer has a separate measurement. After
a Judgement of Fury lands, the next swing goes to you in at least 98% of cases. An enemy whose target died
turns to the player with the most threat, a judgement. The replay narrows each roll to the part that gives
the recorded target and the switch reuses that roll. An enemy therefore keeps its recorded target unless the
switch changes its chances.

A swing that lands on a different player than in the log changes its damage. Per attempt, enemies dealt
teammates 1.9 times and healers 2.8 times the damage they dealt you, with misses counted as zero. These
averages cover differences in armor, avoidance and absorbs.

The [party threat study](party-threat.md) describes the threat multipliers. Effective heals split their threat
among enemies already fighting and still alive. The estimates omit threat resets, pets as targets and other
players' threat modifiers. At a shared timestamp, incoming attacks resolve first, then party attacks, then
healing. This order is a judgement.

The likely healer is the single other player who restored the most health to you. Ties, no effective
healing on you or missing healer mana leave the simulation using recorded heals. With an identified
healer and mana, generated heals replace the healer's heals in the forecast. The replay keeps the recorded
heals and the switch [adjusts them](party-healer.md#recorded-heals-in-the-replay-and-the-switch) to the need it
finds. The first mana reading estimates
the opening budget. On a paid cast that reading precedes the debit in the isolated cases we could resolve
([parser validation](../../docs/parser-validation.md)). The range tests the higher opening balance if payment
had already happened. A final mana reading must coincide with the end of the fight.

The [healer schedule](party-healer.md) gives each attack, utility spell and heal one caster and one mana pool.
Rejected casts cannot deal damage or supply Dark Sacrifice mana later. A passive Touch of the
Grave heal requires its own hit to land. The model omits shield effects, and the forecast omits
Prayer of Mending. A logged effect can land during another cast when the earlier spell has already succeeded.

In the forecast one healer chooses among all injured survivors, including itself. It projects recent damage over a cast
using the [fitted healer](../../pipeline/healer_observations.py). It starts a direct heal on the player
with the highest projected fraction missing when that fraction reaches its threshold. Ties use roster
order, you first. The patient stays fixed during the cast. Death of either player cancels the cast.
A direct heal costs mana when it lands. Otherwise the healer can use Renew on the highest-risk eligible
player when the measured cast chance reaches half and the current deficit meets the threshold. Renew
costs mana immediately, takes the global cooldown and ticks separately. Casts require enough mana.
Sizes use the fit's reference health when available and your opening maximum health otherwise. The model
uses the fitted median direct heal or fitted Renew amount unless a shortage forces a cheaper direct heal.
That heal uses the time, cost and size of an earlier cast. Healing stops at
the recipient's maximum. The recorded healers gave 1,123 of 1,257 direct heals to the player with the highest
projected fraction missing. The fit measured healing on you, so using its thresholds for everyone is an
assumption.

The modeled healer starts a heal the moment a player needs it. In half of those moments the recorded healers
made another cast first, and otherwise they started the heal about a second later. Giving the modeled healer
only that delay let far too many players die, so its quick reaction makes up for something else the forecast
lacks. Read the forecast's deaths by player as well as in total.
