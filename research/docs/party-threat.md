# Enemy swings and healer pressure

## research/party_threat.py

Run this offline report from the checkout on the desktop. Give it each advanced Forever combat log once, in
the order you want to read the pulls. It prints Markdown. It leaves the simulator, advice and gear scores unchanged.

```powershell
.venv\Scripts\python -m research.party_threat run.txt
.venv\Scripts\python -m research.party_threat --details first.txt second.txt > inputs\party-threat.md
```

Use `--guid` to select another protection paladin in the group. The player recording the log then counts as a
group member. Use `--details` for every enemy's swing sequence. The report numbers pulls in input order
and labels group members within each pull. It omits player names, GUIDs and file names. Keep the output
under `inputs/` on the PC.

### Which enemy changed targets?

The [combat log parser](../../docs/tools/capture.md#combat-log-parser-parse_combatlogpy) sets each pull's first and last
hostile exchanges involving you. Inside that window each enemy has its own number. Two enemies with the same
NPC ID have separate sequences and share one summary row. The number of attackers counts enemies that attacked
you. The detail can include others that only fought the party.

Each row covers consecutive swings at one target, including misses. A switch from you requires a swing at you
followed by a swing at another party or raid player. A first swing at another player is counted separately.
A swing at a pet or outsider, conflicting targets at the same time or the target's death breaks the sequence.
A return is the next observed swing at you in that sequence. The elapsed time is between swings. The log
cannot establish how long the enemy was targeting someone else.

For repeated switches, look up the NPC ID in the detail. Check whether you had damaged that particular enemy
before it turned and how many swings landed or missed before it returned. An enemy that started on the party
before you hit it presents a different question from one that changed targets after taking damage from you.
An enemy's spell can damage the healer without any observed change of swing target.

### What the numbers can establish

Healing excludes overheal and absorbed healing. The likely healer is the party or raid player who restored
the most health to you during the pull. A tie, no effective healing or an unreadable party heal on you leaves
the role unknown. A missing heal amount also leaves the affected threat comparisons and healing totals unknown.
Pressure uses the [healer model's threshold](../../config/facts.yaml)
of 60% of your maximum health in enemy damage to that player. Missing maximum health leaves pressure unknown.
Healing after the first damage to the healer counts effective healing strictly later in the pull, including
periodic ticks. A heal landing after a hit can have started before it.

The log does not give threat or the reason for a change. Estimated threat starts at zero per enemy in each pull
and includes only events earlier than the first swing in the row. Your damage uses the simulator's default talent
modifiers, the tuning for the date of the pull and recorded Righteous Fury changes. A range gives both possibilities
for the time before the first known aura state. Party damage counts one for one. The estimate splits healing
threat over enemies already seen exchanging attacks with the group and still without a recorded death. The
[registered healing threat rule](../../config/facts.yaml) is unmeasured on Forever. Taunts, pets, threat resets
other than deaths and other players' threat modifiers are outside the estimate. A larger estimate alone cannot
establish why the enemy changed targets.
