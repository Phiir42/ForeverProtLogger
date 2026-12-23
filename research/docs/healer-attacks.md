# When enemies turn to the healer

## research/healer_attacks.py

This offline study reads Forever combat logs and asks three questions. When does an enemy start attacking the group's
healer? Does the healer then heal you less? What would more or less of your threat change? It prints Markdown with
counts and fits. It changes no table, advice or score, and it prints no player, creature or log name.

```powershell
C:\CharacterExport\.venv\Scripts\python.exe -m research.healer_attacks --workers 4
C:\CharacterExport\.venv\Scripts\python.exe -m research.healer_attacks --known 010226 --known 010326
C:\CharacterExport\.venv\Scripts\python.exe -m research.healer_attacks first.txt second.txt
```

Without file names it reads every session in the game's current and archived log folders once, preferring the current
copy. `--workers` sets how many logs to read at once and defaults to
[the simulator's worker count](../../pipeline/sim_pool.py). `--known` names a log that helped to choose the rules, by
any part of its file name. Repeat it for each such log. The report then also fits every rule on the known logs alone
and scores it on the others.

### Which pulls and enemies count?

A pull counts when it started inside an instance and the healer cast something in the minute before it or during it.
A run is one visit to an instance without a break of 30 minutes, also when the visit goes on in the next log file. Its
healer is the member who healed you most in it, chosen for each file. A run counts as known when any of its files is.
The log records melee swings, not targets. Each swing at the group is one row, including misses, and the swing before
it shows whom the enemy had attacked. An enemy on its way to the healer shows nothing until it arrives. An enemy that
casts from a distance and never swings gets rows for its direct spells that hit one member. The rules are not fitted
on those rows. The report says how well the rule from the swings predicts them.

### Estimated threat

Your threat is your damage times the simulator's multipliers for the day. Others get one threat per damage and
[half the effective healing](../../docs/facts.md), split over the enemies in an exchange with the group at the time. A joining
enemy also gets its share of the heals in the 3 s before its first exchange, because it was already running to the
group. Prayer of Mending, Vampiric Embrace, Devouring Plague and Touch of the Grave count as no threat, and so do your
own heals. The client's threat readings gave those little or none ([evidence](../healer_attacks.py)). Damage
and heals count only before the swing. One thing looks ahead: a heal is split over the enemies that the log shows
again after it, so an enemy that is never seen again drops out at its last exchange. Keeping such an enemy for 15 s
more changes the log loss of the threat ratio by 0.2 of 545, and that of any rule by at most 2.6 (five logs). A dead
player's threat starts again at zero. Taunts, threat drops and other players' modifiers are left out.

### Comparing the rules

Every rule is a logistic regression, so the rules differ only in what they know: nothing, the pack size, the seconds
since the enemy joined, whether you had hit it, or the healer's threat over that of the enemy's current target. The
report predicts each run from the others. It gives the log loss, where lower is better, and the AUC, where 0.5 is a
guess, for swings, for enemies and for whole pulls. The last row is the simulator's present form, one chance per pull
from the pack size. `Heals on you only` leaves out what the simulator doesn't model, the healer's damage and the
heals on others. Each interval draws whole runs again.

The coefficient tables refit the threat rule for several values of threat per point healed and per point of damage.
The lowest log loss marks the value that fits best.

The table on what brings an enemy back takes the enemies whose last swing was at another member. It counts how often
the next swing was at you, by what you had done to the enemy: Judgement of Fury since that swing, only other damage, or
nothing.

### Damage to the healer and heals on you

The damage table splits what enemies dealt the healer into swings, spells of enemies whose last swing was at the
healer, spells of enemies attacking someone else, spells before any swing and spells that hit two members at once.
Better threat can prevent the first two, and the next two where the enemy was after the healer without a swing that
shows it. It can't prevent area damage. An enemy counts as on the healer for 3 s after a swing at the healer, or until
its next swing or its death.

The next tables take every half second in which the healer could start a cast and you missed 20% of your health or
more. They count the direct heals on you that started within a second and compare them with the same run's healer at
the same missing health, unhurt and with no enemy on them. A ratio of 1 means no fewer heals. Moments follow each other
within a pull, so read the interval rather than the number of moments.

The table of constants repeats the counts behind the simulator's healer under attack
([`healer.attacked`](../../docs/facts.md)) and says whether each constant lies inside the interval of these logs.

### What is more threat worth?

The last section decides every recorded swing again with your estimated threat multiplied by 0.75 to 1.5. The threat
ratio rule gives each swing's chance to be at the healer. The random part of the recorded choice is kept: a swing at
the healer stays there unless its chance falls, and another goes there only if its chance rises. So the recorded threat
gives the recorded swings back. Where one swing went decides whom the enemy is on for the next.

The change is priced in shares of the healer's mana, like the simulator's
[survival cost](../../pipeline/survival_cost.py). Damage to the healer costs what the group's damage costs there. A
swing that stays off the healer counts as a swing at you, even where another member has more threat than you, and costs
the same for each health bar. An enemy's swing deals you less than it deals the healer, so part of the saving remains.
This is the net saving, and the report gives the gross one, without that charge, once. What the swing does to your
lowest health is left out, so the net saving can still be too high.

Lost heals count as if your lowest point fell by all of them, which overstates most. Your deaths, and the time without
a living healer, count where enemies on the healer did half or more of the damage to the healer. They follow that
damage. The last table gives the recorded survival cost for comparison.

The row without an enemy on the healer is not the most that threat could save. It leaves the single-target spells of
enemies whose last swing was not at the healer as recorded, although some of those enemies may have been on the healer
without a swing.

Everything else stays as recorded: when enemies join, swing and die, how long the pull lasts, everyone's damage and
healing, your judgements, and the other members' threat and the enemies on them. A damage dealer who takes an enemy
from you therefore doesn't appear here. The simulator charges that already. A fitted rule can't tell cause from
coincidence, and errors in the estimated threat tend to make its slope too flat, so a true effect can be larger than
this one. The report compares the result with a condition set beforehand, 2% of a pull size's survival cost for 10% more
threat.
