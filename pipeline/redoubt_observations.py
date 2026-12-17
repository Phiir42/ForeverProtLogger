"""Redoubt's proc chance by what hit you, from combat logs."""
import bisect
import collections

from pipeline import combatlog_lines
PROC_EVENTS = ("SPELL_AURA_APPLIED", "SPELL_AURA_REFRESH")


def kind_of(e):
    """'swing crit', 'swing parry', 'special blocked', 'spell hit' and so on, or None for other events."""
    if e.ev == "SWING_DAMAGE":
        d = combatlog_lines.damage_fields(e.sfx)
        return "swing " + ("crit" if d["crit"] else "blocked" if d["blocked"] else "hit")
    if e.ev == "SWING_MISSED":
        return "swing " + combatlog_lines.miss_fields(e.sfx)["miss_type"].lower()
    what = "special " if (e.school or 0) == 1 else "spell "
    if e.ev == "SPELL_DAMAGE":
        return what + ("blocked" if combatlog_lines.damage_fields(e.sfx)["blocked"] else "hit")
    if e.ev == "SPELL_MISSED":
        return what + combatlog_lines.miss_fields(e.sfx)["miss_type"].lower()
    return None


def measure(path, me, window=0.06):
    """(attacks by kind, procs by kind, procs left out) for one log. Only isolated attacks count: no other attack
    reached you within `window` before or after. A proc counts when one of them is the only attack in the window
    before it; procs after clustered attacks are left out, and so are the clustered attacks, procs or not."""
    stats = {"events": collections.Counter(), "bad_lines": 0, "unexpected_layout": collections.Counter()}
    hits, proc_times = [], []                        # (time, kind) of every attack; times of every proc
    for e in combatlog_lines.iter_events(path, stats):
        if e.dst != me:
            continue
        if e.spell_name == "Redoubt" and e.ev in PROC_EVENTS:
            proc_times.append(e.t)
        elif combatlog_lines.is_hostile_npc(e.src, e.src_flags):
            kind = kind_of(e)
            if kind is not None:
                hits.append((e.t, kind))
    hits.sort()
    times = [t for t, _ in hits]
    isolated = [(i == 0 or t - times[i - 1] > window) and (i + 1 == len(times) or times[i + 1] - t > window)
                for i, t in enumerate(times)]
    attacks: collections.Counter[str] = collections.Counter()
    procs: collections.Counter[str] = collections.Counter()
    for (t, kind), alone in zip(hits, isolated):
        if alone:
            attacks[kind] += 1
    left_out, credited = 0, set()
    for pt in proc_times:
        lo = bisect.bisect_left(times, pt - window)
        hi = bisect.bisect_right(times, pt)
        cands = [i for i in range(lo, hi) if i not in credited]
        if len(cands) == 1 and isolated[cands[0]]:
            credited.add(cands[0])
            procs[hits[cands[0]][1]] += 1
        elif cands:
            left_out += 1
    return attacks, procs, left_out
