"""Whether the log shows a clean kill of each enemy of a pull, and the repair of the records that do not."""
from itertools import accumulate

from model import pull_sim as ps


def exclusion(enemy):
    if not enemy.get("hp") or enemy["hp"] <= 0:
        return "missing or changing maximum HP"
    hits = enemy["health_events"]
    # The log writes 0 or more on a killing blow and -1 on other hits, but also -1 on most kills with no excess
    # (repaired). Never use a pull boundary as death.
    if not hits or hits[-1][3] < 0:
        return "no final killing blow"
    if any(hit[3] >= 0 for hit in hits[:-1]):
        return "multiple killing blows"
    if hits[-1][0] < enemy["first"] or any(hit[2] < 0 for hit in hits):
        return "invalid damage timeline"
    return None


def complete(row):
    return bool(row["enemies"]) and all(not exclusion(e) for e in row["enemies"])


def party_curve(enemy):
    hits = enemy["health_events"]
    party = [(t, amount) for t, mine, amount, _ in hits if not mine]
    # A killing blow could do its full damage against a healthier target. Only its effective
    # portion counts toward sustained DPS if the group must continue after the recording.
    end = hits[-1][0]
    duration = end - enemy["first"]
    effective = sum(max(0, a - max(0, over)) for _, mine, a, over in hits if not mine)
    return ps.PartyDamage(tuple(t for t, _ in party), tuple(accumulate(a for _, a in party)),
                          end, effective / duration if duration > 0 else 0)


def replay_death(enemy):
    """Use the simulator's cumulative party damage and substitute recorded player hits for generated hits."""
    party = party_curve(enemy)
    needed = enemy["hp"]
    death = party.lethal_time(needed)
    changes = [(t, -a) for t, mine, a, _ in enemy["health_events"] if mine]
    changes.extend((t, amount) for t, amount, _ in enemy.get("heals", ()))
    for t, change in sorted(changes):
        if t >= death:
            break
        needed = min(needed + change, enemy["hp"] + party.delivered(t))
        death = max(t, party.lethal_time(needed)) if needed > 0 else t
    return death if death <= party.end else None


def reproducible(row):
    return all(replay_death(e) == e["health_events"][-1][0] for e in row["enemies"])


# The death record follows the killing blow by a median 0.02 s and at most 0.41 s (1,622 enemies with both, 28 logs to
# 18 December 2026). A judgement a little above that.
KILL_SLACK = .5
# An enemy that took less than this share of its logged health was mostly fought in an earlier pull: on 24 December 2026,
# 18 of 43 such enemies had one of the same name left alive in a pull that ended under 2 minutes before. A judgement.
PART_FIGHT = .5


def repaired(enemy):
    """The enemy with one killing blow that the replay reproduces, or None when the log shows no death, no damage
    or only the end of a longer fight (PART_FIGHT).

    A clean record stays as it is. Three things spoil the others: a hit that takes exactly the health left is mostly
    marked -1 like any other (58 of 82 such hits), several hits can carry a killing mark, and the recorded damage can
    differ from the enemy's health when some of it is missing from the log. Such an enemy dies at its last hit before the
    recorded death, and its health is the damage it took until then, so its heals are left out (docs/parser-validation.md,
    "Wins that the kill check rejected"). max_hp keeps the logged health, which tells an elite from an ordinary enemy."""
    hits = enemy["health_events"]
    if not exclusion(enemy) and replay_death(enemy) == hits[-1][0]:
        return enemy
    died = enemy.get("died")
    if died is None and enemy.get("life") is not None:
        died = enemy["first"] + enemy["life"]
    if died is None and hits and hits[-1][3] >= 0:
        died = hits[-1][0]
    if died is None:
        return None
    # An earlier hit with a killing mark counts only what it took off.
    kept = [(t, mine, amount - max(0, over), -1) for t, mine, amount, over in hits if t <= died + KILL_SLACK]
    if not kept or kept[-1][0] < enemy["first"] or any(hit[2] < 0 for hit in kept):
        return None
    kept[-1] = (*kept[-1][:3], 0)
    health = sum(hit[2] for hit in kept)
    if health < PART_FIGHT * (enemy.get("hp") or 0):
        return None
    out = dict(enemy, health_events=kept, hp=health, max_hp=enemy.get("hp"), heals=[], corrections=[])
    return out if health > 0 and replay_death(out) == kept[-1][0] else None


def repair_wins(sessions):
    """Give every pull that you survived and in which every enemy died usable kill records (repaired), in place, so
    that it counts in the ordinary estimates like any other win. A row says since the scan of 24 December 2026 whether
    you died; an older one stays as it is, because it could be a lost pull."""
    for session in (sessions or {}).values():
        for row in session["rows"]:
            if row.get("died") is False:
                enemies = [repaired(enemy) for enemy in row["enemies"]]
                if all(enemies):
                    row["enemies"] = enemies
