"""Reconcile recorded enemy deaths before changing the length of a party fight."""
from collections import Counter
from itertools import groupby

from pipeline import combatlog_lines as log
from pipeline import combatlog_pulls, enemy_lifetimes, history_store


def windows(path, consts):
    """The native tank window plus up to pulls.gap_s for the party to finish the same enemies."""
    me = consts["character"]["guid"]
    pulls = combatlog_pulls.Parser(consts).run(path)
    if not pulls:
        return
    stats = dict(events=Counter(), unexpected_layout=Counter(), bad_lines=0)
    events = iter(log.iter_events(path, stats))
    e = next(events, None)
    fury = None
    for i, p in enumerate(pulls):
        core, tail = [], []
        stop = p["t_end"] + consts["pulls"]["gap_s"]
        cutoff = pulls[i+1]["t_start"] if i+1 < len(pulls) else float("inf")
        while e is not None and e.t <= stop and e.t < cutoff:
            if e.ev == "COMBAT_LOG_VERSION":
                fury = None
            if e.t > p["t_end"] and (e.ev == "COMBAT_LOG_VERSION" or (
                    e.ev == "ZONE_CHANGE" and len(e.row) > 2 and e.row[2] != p["zone"])):
                break
            if e.dst == me and e.spell_name == consts["names"]["righteous_fury"]:
                if e.ev in ("SPELL_AURA_APPLIED", "SPELL_AURA_REFRESH"):
                    fury = True
                elif e.ev == "SPELL_AURA_REMOVED":
                    fury = False
            if e.t >= p["t_start"]:
                (core if e.t <= p["t_end"] else tail).append((e, fury))
            e = next(events, None)
        yield p, core, tail


def killing_hit(e):
    if e.ev not in log.DAMAGE_EVENTS or len(e.sfx) < 3:
        return False
    over = log.int_or_none(e.sfx[2])
    return over is not None and over >= 0


def continuation(tail, members, enemies):
    """Leave nearby packs out. No final blow means no reason to move the measured boundary."""
    end = max((e.t for e, _ in tail if e.dst in enemies and killing_hit(e)), default=None)
    if end is None:
        return []
    out = []
    for e, aura in tail:
        if e.t > end:
            break
        if e.src in enemies or e.dst in enemies:
            out.append((e, aura))
        elif (e.src in members or e.dst in members) and not (
                log.is_hostile_npc(e.src, e.src_flags) or log.is_hostile_npc(e.dst, e.dst_flags)):
            out.append((e, aura))
    return out


def late_deaths(events, members):
    """Members whose zero health and death marker follow the window with no later hit to explain them.

    A tank's final hit can close the window before the log shows its effect. In one development pull
    zero health came 6 ms and the marker 24 ms after a hit for three times the health left.
    """
    zero, marked, hit = set(), set(), set()
    for e, _ in events:
        if e.adv and log.int_or_none(e.adv[log.A_HP]) == 0:
            zero.add(e.adv[log.A_GUID])
        if e.ev == "UNIT_DIED":
            marked.add(e.dst)
        elif (e.ev in log.DAMAGE_EVENTS or e.ev == "ENVIRONMENTAL_DAMAGE") and e.dst not in zero | marked:
            hit.add(e.dst)
    return (zero & marked & set(members)) - hit


def verified(enemies, opening, samples, hits, heals):
    """Require one reproducible lethal hit per enemy using measured opening HP and post-event health.

    The corrections accepted by history_store.health_deltas use only consecutive samples. Never add
    damage just to make an enemy die on time. Use the same damage-before-healing order as the battle.
    """
    if not enemies:
        return (), {}, "No enemy exchange identified."
    kills, corrections = [], {}
    for key in enemies:
        hp = opening[key].hp if key in opening else None
        if not hp or len({s["max_hp"] for s in samples[key]}) != 1:
            return (), {}, "Missing opening health or changing enemy maximum health."
        attacks = hits[key]
        raw = [h for _, h in attacks]
        reason = enemy_lifetimes.exclusion(dict(hp=hp, health_events=raw, first=0))
        if reason:
            return (), {}, reason
        for i, delta in history_store.health_deltas({"health": samples[key]}, raw, heals[key]):
            corrections[attacks[i][0]] = delta
        damage = [(t, 0, amount + corrections.get(idx, 0)) for idx, (t, _, amount, _) in attacks]
        timeline = sorted(damage + [(t, 1, amount) for t, amount, _ in heals[key]])
        for t, group in groupby(timeline, key=lambda r: r[0]):
            for _, heal, amount in group:
                if heal:
                    hp = min(hp + amount, opening[key].cap)
                else:
                    hp -= amount
                if hp <= 0:
                    break
            if hp <= 0:
                break
        if hp > 0 or t != raw[-1][0]:
            return (), {}, "Damage and healing do not reproduce every kill."
        kills.append(t)
    return tuple(kills), corrections, None
