"""Added damage against recorded kill times: how much sooner logged enemies would have died, with no simulated fight.

Every logged hit and heal keeps its time. Hammer of Wrath or Consecration is added, and an enemy dies when its logged and
added damage reach its health. It assumes the mana was there and nothing else was given up, so each result is an upper
limit. Damage taken is saved at the pull's own rate per enemy alive.

Usage: python research/extra_damage.py HISTORY.json [--level 40] [--low 2026-12-01] [--cut 2026-12-22T12] [--tick 33] [--hammer 430]
"""
import argparse
import json
import random
import statistics
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from pipeline import kill_records

LATENCY = 0.3  # seconds between a button being usable and his press, the median wait in his logs
HAMMER_CAST, HAMMER_COOLDOWN, HAMMER_MANA = 1.0, 6.0, 360
HAMMER_LIMIT = 0.2  # share of health under which Hammer of Wrath can be cast
CONSECRATION_TICKS, CONSECRATION_TARGETS, CONSECRATION_MANA = 8, 4, 392
BANDS = ('1', '2-4', '5+')


def band(count):
    return '1' if count <= 1 else '2-4' if count <= 4 else '5+'


def health_line(enemy, extra=()):
    """(time, health left) after each logged hit or heal, with (time, damage) hits added."""
    left = enemy['hp']
    events = [(when, -amount) for when, _, amount, _ in enemy['health_events']]
    events += [(when, amount) for when, amount, _ in enemy.get('heals', ())] + [(when, -amount) for when, amount in extra]
    for when, change in sorted(events):
        left = min(enemy['hp'], left + change)
        yield when, left


def logged_death(enemy):
    return enemy['health_events'][-1][0]


def death(enemy, extra):
    """When the enemy dies with the added hits; never later than it did."""
    end = logged_death(enemy)
    return next((min(when, end) for when, left in health_line(enemy, extra) if left <= 0), end)


def my_target(row, when):
    """Index of the enemy last switched to at a time, or None."""
    switches = [(at, i) for i, enemy in enumerate(row['enemies']) for at in enemy.get('switches', ()) if at <= when]
    return max(switches)[1] if switches else None


def with_hammer(row, amount):
    """(new death times, casts, casts that land too late, seconds each low target had left) when every target of his
    under a fifth of its health gets a Hammer of Wrath as soon as he can cast it."""
    enemies = row['enemies']
    ends = [logged_death(e) for e in enemies]
    new, windows, casts, late, ready = list(ends), [], 0, 0, float('-inf')
    for i in sorted(range(len(enemies)), key=ends.__getitem__):
        low = next((when for when, left in health_line(enemies[i]) if left <= HAMMER_LIMIT * enemies[i]['hp']), None)
        if low is None or my_target(row, low + 0.05) != i:
            continue
        windows.append(ends[i] - low)
        start = max(low + LATENCY, ready)
        if start >= ends[i]:
            continue
        casts += 1
        lands = start + HAMMER_CAST
        ready = lands + HAMMER_COOLDOWN
        late += lands >= ends[i]
        new[i] = death(enemies[i], [(lands, amount)])
    return new, casts, late, windows


def with_consecration(row, tick, first=3.0, every=None):
    """(new death times, casts) with Consecration on the first four living enemies, once or on every cooldown."""
    enemies = row['enemies']
    ends = [logged_death(e) for e in enemies]
    added = defaultdict(list)
    casts, when = 0, min(e['first'] for e in enemies) + first
    while when < max(ends):
        casts += 1
        for beat in range(1, CONSECRATION_TICKS + 1):
            now = when + beat
            alive = [i for i, e in enumerate(enemies) if e['first'] <= now < ends[i]]
            for i in alive[:CONSECRATION_TARGETS]:
                added[i].append((now, tick))
        if every is None:
            break
        when += every
    return [death(e, added[i]) for i, e in enumerate(enemies)], casts


def saved(rows, change):
    """Share of fight time and of damage taken saved over the pulls, each with two standard errors, and mean casts."""
    time, less_time, damage, less_damage, casts = [], [], [], [], []
    for row in rows:
        enemies = row['enemies']
        ends = [logged_death(e) for e in enemies]
        new, count = change(row)[:2]
        alive = sum(max(0.0, end - e['first']) for e, end in zip(enemies, ends))
        taken = sum(e['damage'] for e in enemies)
        time.append(max(ends) - min(e['first'] for e in enemies))
        less_time.append(max(ends) - max(new))
        damage.append(taken)
        less_damage.append((sum(ends) - sum(new)) * taken / alive if alive else 0.0)
        casts.append(count)
    return ratio(less_time, time), ratio(less_damage, damage), statistics.mean(less_time), statistics.mean(casts)


def ratio(top, bottom, draws=400):
    rng = random.Random(1)
    size, shares = len(top), []
    for _ in range(draws):
        pick = rng.choices(range(size), k=size)
        shares.append(sum(top[i] for i in pick) / (sum(bottom[i] for i in pick) or 1.0))
    return sum(top) / (sum(bottom) or 1.0), 2 * statistics.pstdev(shares)


def usable(row, level):
    return (row.get('level') and row['level'] >= level and row['seconds'] > 0 and not row.get('died')
            and kill_records.complete(row) and kill_records.reproducible(row))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('history', type=Path)
    parser.add_argument('--level', type=float, default=40, help='lowest enemy level of a pull')
    parser.add_argument('--low', default='2026-12-01')
    parser.add_argument('--cut', default='2026-12-22T12', help='sessions from here on stay unread')
    parser.add_argument('--tick', type=float, default=33.0, help='one Consecration tick')
    parser.add_argument('--hammer', type=float, default=430.0, help='one Hammer of Wrath, misses and crits averaged in')
    args = parser.parse_args()
    sessions = {key: s for key, s in json.loads(args.history.read_text(encoding='utf-8'))['sessions'].items()
                if args.low <= key < args.cut and not s.get('projected')}
    kill_records.repair_wins(sessions)
    pulls = defaultdict(list)
    for session in sessions.values():
        for row in session['rows']:
            if usable(row, args.level):
                pulls[band(len(row['enemies']))].append(row)
    changes = (('Hammer of Wrath on each target under 20%', HAMMER_MANA, lambda row: with_hammer(row, args.hammer)),
               ('Consecration once, 3 s in', CONSECRATION_MANA, lambda row: with_consecration(row, args.tick)),
               ('Consecration on every cooldown', CONSECRATION_MANA, lambda row: with_consecration(row, args.tick, every=8.0)))
    for name in BANDS:
        rows = pulls[name]
        if not rows:
            continue
        print(f'{name} enemies: {len(rows)} pulls')
        for title, mana, change in changes:
            (time, time_error), (damage, damage_error), seconds, casts = saved(rows, change)
            print(f'  {title}: {casts:.2f} casts ({casts * mana:.0f} mana), {seconds:.2f} s sooner ({time:.1%} +/- {time_error:.1%}), '
                  f'damage taken {-damage:+.1%} +/- {damage_error:.1%}')
        played = [with_hammer(row, args.hammer) for row in rows]
        windows = [w for one in played for w in one[3]]
        if windows:
            print(f'  Targets under 20%: {len(windows)}, median {statistics.median(windows):.2f} s to live; '
                  f'{sum(one[2] for one in played) / max(1, sum(one[1] for one in played)):.0%} of hammers land on a dead target')


if __name__ == '__main__':
    main()
