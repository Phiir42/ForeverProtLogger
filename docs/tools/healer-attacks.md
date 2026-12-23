# When enemies turn to the healer

## tools/healer_attacks.py

This offline study reads Forever combat logs and asks two questions. When does an enemy start attacking the group's
healer, and does the healer then heal you less? It prints Markdown with counts and fits. It changes no table, advice
or score, and it prints no player, creature or log name.

```powershell
C:\CharacterExport\.venv\Scripts\python.exe -m tools.healer_attacks --workers 4
C:\CharacterExport\.venv\Scripts\python.exe -m tools.healer_attacks --known 010226 --known 010326
C:\CharacterExport\.venv\Scripts\python.exe -m tools.healer_attacks first.txt second.txt
```

Without file names it reads every session in the game's current and archived log folders once, preferring the current
copy. `--workers` sets how many logs to read at once and defaults to
[the simulator's worker count](../../pipeline/sim_pool.py). `--known` names a log that helped to choose the rules, by
any part of its file name. Repeat it for each such log. The report then also fits every rule on the known logs alone
and scores it on the others.

### Which pulls and enemies count?

A pull counts when it started inside an instance and the healer cast something in the minute before it or during it.
A run is one visit to an instance without a break of 30 minutes. Its healer is the member who healed you most in it.
The log records melee swings, not targets. Each swing at the group is one row, including misses, and the swing before
it shows whom the enemy had attacked. An enemy on its way to the healer shows nothing until it arrives. An enemy that
casts from a distance and never swings gets rows for its direct spells that hit one member. The rules are not fitted
on those rows. The report says how well the rule from the swings predicts them.

### Estimated threat

Your threat is your damage times the simulator's multipliers for the day. Others get one threat per damage and
[half the effective healing](../facts.md), split over the enemies in an exchange with the group at the time. A joining
enemy also gets its share of the heals in the 3 s before its first exchange, because it was already running to the
group. Prayer of Mending, Vampiric Embrace, Devouring Plague and Touch of the Grave count as no threat, and so do your
own heals. The client's threat readings gave those little or none ([evidence](../../tools/healer_attacks.py)). Only
events before the swing count. A dead player's threat starts again at zero. Taunts, threat drops and other players'
modifiers are left out.

### Comparing the rules

Every rule is a logistic regression, so the rules differ only in what they know: nothing, the pack size, the seconds
since the enemy joined, whether you had hit it, or the healer's threat over that of the enemy's current target. The
report predicts each run from the others. It gives the log loss, where lower is better, and the AUC, where 0.5 is a
guess, for swings, for enemies and for whole pulls. The last row is the simulator's present form, one chance per pull
from the pack size. `Heals on you only` leaves out what the simulator doesn't model, the healer's damage and the
heals on others. Each interval draws whole runs again.

The coefficient tables refit the threat rule for several values of threat per point healed and per point of damage.
The lowest log loss marks the value that fits best.

### Damage to the healer and heals on you

The damage table splits what enemies dealt the healer into swings, spells of enemies whose last swing was at the
healer, spells of enemies attacking someone else, spells before any swing and spells that hit two members at once.
Better threat can prevent the first two. It can't prevent area damage. An enemy counts as on the healer for 3 s after a
swing at the healer, or until its next swing or its death.

The last tables take every half second in which the healer could start a cast and you missed 20% of your health or
more. They count the direct heals on you that started within a second and compare them with the same run's healer at
the same missing health, unhurt and with no enemy on them. A ratio of 1 means no fewer heals. Moments follow each other
within a pull, so read the interval rather than the number of moments.
