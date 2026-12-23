# How a party fight ends

The [party simulation](party-sim.md) runs its trials from the same health, mana, actors, attack
opportunities and cast attempts. The recorded kill times say when evidence for further attacks runs out.
Only damage that reduces an enemy's health to zero kills it in the simulation.

## One timeline

At a shared timestamp, a tank looking for a loose enemy chooses it from the preceding swings and
threat. Incoming hits resolve first, followed by health spent on earlier Dark Sacrifice casts.
A tick after its own cast at the same timestamp waits one microsecond for the cast to finish.
A dead player loses pending attacks and heals. The healer receives
any [estimated mana gain](party-healer.md) available at that time, settles
any completed direct heal's mana cost and tries any recorded casts due at that time. Party attacks
resolve next, then healing, then health changes that
[no logged hit or heal explains](party-sim.md#what-the-log-supplies), then the healer chooses a patient if
free. An enemy killed on this timestamp can swing on it. Neither its next swing nor its later spells can
land. These tie rules are judgements.

For a pull with a verified final hit on every enemy, the trial ends as soon as the last enemy or the
last party member dies. A surviving teammate can finish the fight after your death. A pending cast
finishing later spends no mana and has no effect. If the log lacks a verified kill time for even one
enemy, every trial stays inside the recorded window and reports no duration.

## A fight that runs longer

An enemy that survives its logged kill can keep swinging. The party uses its next available melee
attack on such an enemy after its recorded killing blow. It chooses the one with least health
among those still fighting after their recorded deaths, breaking ties in order of engagement.
Your attack on a loose enemy in the switch takes priority. The change gives the party
no extra attacks. Spells stay on their recorded target while it lives. This rule estimates how players
finish a target that survived an attack the log showed as lethal.

A party member can keep swinging beyond the last logged kill of the pack.
The first extra attempt comes one estimated swing interval later. The
interval is the median gap between that source's consecutive attempts in the pull, accepting gaps of
0.3 to 6 seconds as in [enemy observations](../../pipeline/enemy_observations.py). Without a valid gap
that source gets no extra attempts. Extra swings deal the source's mean effective damage per attempt,
counting misses as zero and excluding overkill. They use the last recorded swing's threat multipliers.
Enemy swings still draw their targets from threat. Players can change melee targets among engaged enemies.
The healer can keep healing and cannot swing while casting. No new offensive spells, utility spells or
attacks from outside the roster are generated.

These are unmeasured assumptions. A single interval can set the speed, and the average can miss
bursts, movement, a change of armor or a pause to cast. The [individual fight study](dynamic-fights.md)
uses aggregate party damage. This comparison keeps each player's attempts separate so that death and
casting can stop them. Both studies use the later of 300 seconds and four times the last logged kill
as a safety limit.

## Result fields

| Status | Meaning of `seconds` |
|---|---|
| `clear` | Time of the final simulated kill |
| `wipe` | Time the last surviving party member died |
| `unfinished` | Unknown. The remaining actions or the safety limit did not allow the fight to finish. |
| `window` | Unknown. The estimate covers the recorded window only. |

`kill_times` lists each simulated kill in enemy roster order. A living enemy has no kill time.
`extra_swings` counts enemy melee attempts after that enemy's logged kill. A wipe, unfinished trial
or fixed window cannot establish how much sooner the party would have won.
