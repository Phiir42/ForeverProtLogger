"""Recorded defensive effects and conditioned swing checks for historical validation."""
from bisect import bisect_left
from collections import Counter, defaultdict
from dataclasses import replace
import statistics
from typing import cast

from model import pull_sim as ps
from model.pull_sim import SHIELD
from pipeline import rotation_observations as observations


NO_ROLL = ("IMMUNE", "EVADE")   # logged miss types of a swing that never reached the hit table
# 343 visible blocks in Zul'Farrak established the parser's response window.
# The same limit for Holy Shield and Redoubt is a judgement.
BLOCK_WINDOW_MS = 120


def recorded_retribution(setup, trace, me):
    """Follow the tank's own aura in historical replays. Leave the fallback intact without native evidence."""
    def own(e):
        return e["name"] == "Retribution Aura" and e.get("source") == me and e.get("target") == me

    carried = any(own(e) for e in trace["carry_in"]["auras"])
    changes = tuple((e["t"], e["event"] != "removed") for e in trace["aura_events"]
                    if own(e) and e["event"] in ("applied", "removed")
                    and 0 <= e["t"] <= trace["length"])
    if not carried and not changes:
        return setup
    # A first removal establishes activity even when the log started after application.
    active = carried or not changes[0][1]
    return replace(setup, values=dict(setup.values, RET=active), ret_changes=changes)


def _possible_block(hit):
    # No block response followed any of 38 fully absorbed critical swings in the historical replays.
    return hit.get("miss_type") == "ABSORB" and not hit.get("crit")


def _block_candidates(trace):
    for i, hit in enumerate(trace["incoming"]):
        if hit.get("blocked") or hit.get("miss_type") == "BLOCK" or _possible_block(hit):
            yield i, hit
    for hit in trace.get("incoming_damage", ()):
        if hit["event"] not in observations.SWING_EVENTS and (hit.get("blocked") or hit.get("miss_type") in ("BLOCK",
            "ABSORB")):
            yield None, hit


def _charge_blocks(trace, hidden):
    """A charge loss has no attacker ID. Exclude overlapping candidates from any enemy."""
    losses = [(round(a["t"] * 1000), a.get("order")) for a in trace.get("aura_events", ())
              if a["name"] == "Redoubt" and a["event"] == "removed_dose"]
    if not losses:
        return
    # Every one of 189 isolated absorbs followed by a charge loss in pulls
    # with a spike also had an independent spike or Holy Shield response.
    times = sorted(round(hit["t"] * 1000) for _, hit in _block_candidates(trace))
    for i, hit in enumerate(trace["incoming"]):
        if i in hidden or not _possible_block(hit):
            continue
        at = round(hit["t"] * 1000)
        if bisect_left(times, at + BLOCK_WINDOW_MS + 1) - bisect_left(times, at - BLOCK_WINDOW_MS) != 1:
            continue
        if any(0 <= t - at <= BLOCK_WINDOW_MS and
               (t > at or (order is not None and "order" in hit and order > hit["order"])) for t, order in losses):
            hidden.add(i)


def _block_times(trace, targets):
    candidates = defaultdict(list)
    for i, hit in _block_candidates(trace):
        if hit.get("target") in targets and (i is not None or hit.get("miss_type") != "ABSORB"):
            candidates[hit["target"]].append((hit, i))
    # A visible block (including a special) takes priority. Each block can cause both kinds
    # of response, but cannot account for two responses of the same kind.
    times = {}
    for target, hits in candidates.items():
        hits.sort(key=lambda pair: (pair[0]["t"], pair[0].get("order", 0)))
        times[target] = [round(hit["t"] * 1000) for hit, _ in hits]
    return candidates, times


def hidden_blocks(trace):
    """Indices of absorbed melee swings with a subsequent block response from the player."""
    targets = {e["target"] for e in trace["incoming"] if _possible_block(e)}
    if not targets:
        return set()
    candidates, times = _block_times(trace, targets)
    used = set()
    hidden: set[int] = set()
    for answer in trace["damage"]:
        if answer["name"] not in (SHIELD, "Mithril Shield Spike"):
            continue
        target = answer["target"]
        if target not in times:
            continue
        at = round(answer["t"] * 1000)
        match = None
        for index in range(bisect_left(times[target], at - BLOCK_WINDOW_MS), len(times[target])):
            if times[target][index] > at:
                break
            hit, i = candidates[target][index]
            if "order" in hit and "order" in answer and hit["order"] >= answer["order"]:
                continue
            key = target, index, answer["name"]
            if key in used:
                continue
            if hit.get("miss_type") != "ABSORB":
                match = key, None
                break
            if match is None:
                match = key, i
        if match is not None:
            key, i = match
            used.add(key)
            if i is not None:
                hidden.add(i)
    _charge_blocks(trace, hidden)
    return hidden


def with_priest_shields(trace, encounter):
    """Replay the priest's grants. Damage in each trial determines when a shield runs out."""
    name = observations.PRIEST_SHIELD
    grants = [(0., a["pool"], a["remaining"]) for a in trace.get("carry_in", {}).get("auras", ())
              if a["name"] == name and a.get("pool") and a.get("remaining")]
    for event in trace.get("aura_events", ()):
        if event["name"] != name or not event.get("pool"):
            continue
        t = event["t"]
        if event["event"] in ("applied", "refresh"):
            grants.append((t, event["pool"], t + observations.AURA_DURATIONS[name]))
        elif event["event"] == "removed" and grants:
            # Positive remaining capacity means expiration or cancellation. A zero balance
            # instead reflects the recorded hits, which change when the simulator rolls again.
            grants.append((t, 0., t))
    if not grants:
        return encounter
    # Melee uses raw swings. Spell hits arrive after external absorbs, so restore those
    # amounts before spending the simulated pool. A missing opening grant stays unknown.
    hits: Counter[float] = Counter()
    for t, amount in encounter.other_hits:
        hits[t] += amount
    for t, amount in trace.get("priest_spell_absorbs", ()):
        latest = next((end for when, _, end in reversed(grants) if when <= t), None)
        if latest is not None and t < latest:
            hits[t] += amount
    return replace(encounter, priest_shields=tuple(grants), other_hits=tuple(sorted(hits.items())))


# Judgement for identifying melee abilities: at least ten isolated direct hits and 95% responses
# in logs before the Maraudon session. See parser validation for the held-out response counts. Muscle Tear
# (258 of 258 hits answered by Retribution Aura in the six logs to 16 December) and Sinister Strike (26 of 26) by
# the same count.
PHYSICAL_MELEE_SPECIALS = frozenset({
    "Cleave", "Strike", "Bladestorm", "Mortal Strike", "Arcing Smash", "Shield Bash", "Ravenous Claw",
    "Wide Slash", "Crusader Strike", "Backstab", "Kick", "Trample", "Ravage", "Pummel", "Muscle Tear",
    "Sinister Strike",
})


# 273 isolated blocks of these melee attacks returned a spike. None of 39
# Shoot, Hooked Net, Throw or Boulder blocks did. Unknown attacks omit the spike.
SPIKE_SPECIALS = frozenset({"Strike", "Cleave", "Mortal Strike", "Trample", "Wide Slash", "Arcing Smash",
                            "Sinister Strike", "Gouge", "Hamstring", "Knock Away", "Uppercut"})

# Classify by recorded melee responses. Redoubt triggered on 167 of 1,397
# isolated attempts, including 33 avoided attacks, and on none of 315 Bladestorm contacts. Muscle Tear is unchecked.
REDOUBT_SPECIALS = (PHYSICAL_MELEE_SPECIALS | SPIKE_SPECIALS | {"Holy Strike"}) - {"Bladestorm", "Muscle Tear"}


def melee_specials(trace, encounter):
    """(second, enemy index) of the pull's isolated enemy melee abilities that dealt damage: Retribution Aura answers
    them as it answers a swing. other_hits sums the spell damage of one instant, and a second attack can leave damage
    when the first was absorbed whole, so instants with two hits are left out."""
    spells = [e for e in trace.get("incoming_damage", ()) if not e["event"].startswith("SWING")]
    counts = Counter(e["t"] for e in spells)
    targets = {m.guid: i for i, m in enumerate(encounter.mobs) if m.guid}
    return tuple((e["t"], targets[e["target"]]) for e in spells
                 if e["event"] == "SPELL_DAMAGE" and counts[e["t"]] == 1 and e.get("target") in targets
                 and ((e.get("school") == 1 and e.get("name") in PHYSICAL_MELEE_SPECIALS)
                      or (e.get("school") == 2 and e.get("name") == "Holy Strike")))


def validation_encounter(trace, encounter):
    """Retain the attacker for isolated melee abilities without reading the player's aura damage."""
    encounter = with_priest_shields(trace, encounter)
    spells = [e for e in trace.get("incoming_damage", ()) if not e["event"].startswith("SWING")]
    targets = {m.guid: i for i, m in enumerate(encounter.mobs) if m.guid}
    blocks = []
    attempts = []
    for e in spells:
        miss = e.get("miss_type")
        if (e["event"] in ("SPELL_DAMAGE", "SPELL_MISSED") and e.get("name") in REDOUBT_SPECIALS
                and e.get("target") in targets and miss in (None, "BLOCK", "ABSORB", "PARRY", "DODGE", "MISS")):
            attempts.append((e["t"], targets[e["target"]], miss in (None, "BLOCK", "ABSORB")))
        # Bladestorm spent no Holy Shield charges in 55 isolated blocks with the shield up.
        if (e["event"] in ("SPELL_DAMAGE", "SPELL_MISSED") and e.get("target") in targets
                and e.get("name") != "Bladestorm" and (e.get("blocked") or e.get("miss_type") == "BLOCK")):
            blocks.append((e["t"], targets[e["target"]], e.get("name") in SPIKE_SPECIALS))
    specials = melee_specials(trace, encounter)
    if specials or blocks or attempts:
        return replace(encounter, melee_specials=tuple(specials), block_responses=tuple(blocks),
                       redoubt_attempts=tuple(attempts))
    return encounter


def unblocked_absorbs(trace, hidden):
    """Infer a non-block only for isolated absorbs observed through the entire spike response window."""
    # 3,355 of 3,361 visible isolated blocks in pulls with a spike answered within 120 ms.
    # A missing response is evidence only in the conditioned replay.
    spikes = [h for h in trace["damage"] if h["name"] == "Mithril Shield Spike"]
    if not spikes:
        return set()
    hits = defaultdict(list)
    for _, hit in _block_candidates(trace):
        hits[hit.get("target")].append(round(hit["t"] * 1000))
    unblocked = set()
    for i, hit in enumerate(trace["incoming"]):
        if i in hidden or not _possible_block(hit):
            continue
        at = round(hit["t"] * 1000)
        if at + BLOCK_WINDOW_MS > round(trace["length"] * 1000):
            continue
        if sum(abs(t - at) <= BLOCK_WINDOW_MS for t in hits[hit["target"]]) == 1:
            unblocked.add(i)
    return unblocked


def with_recorded_swings(trace, encounter):
    """Keep the enemy hit table results fixed for a second pass over the same pull."""
    hidden = hidden_blocks(trace)
    unblocked = unblocked_absorbs(trace, hidden)
    events = defaultdict(list)
    for i, swing in enumerate(trace["incoming"]):
        miss = swing.get("miss_type")
        if miss in NO_ROLL:
            continue
        result = None
        if miss in ("DODGE", "PARRY", "MISS", "BLOCK"):
            result = miss.lower()
        elif miss == "ABSORB" and swing.get("crit"):
            result = "crit"
        elif i in hidden:
            result = "block"
        elif miss == "ABSORB":
            result = "unblocked" if i in unblocked else "contact"
            if swing.get("crit") is False:
                result += "_noncrit"
        elif swing["event"] == "SWING_DAMAGE":
            flags = [outcome for field, outcome in (("blocked", "block"), ("crit", "crit"), ("crushing", "crush"))
                     if swing.get(field)]
            # A blocked crit cannot be represented on the simulator's one-roll table.
            if len(flags) < 2:
                result = flags[0] if flags else "hit"
        events[swing["target"]].append((swing["t"], result))
    mobs = []
    for mob in encounter.mobs:
        rows = events.pop(mob.guid, [])
        if tuple(t for t, _ in rows) != mob.swing_times:
            raise ValueError("Recorded swing times do not match the replay enemy")
        mobs.append(replace(mob, swing_outcomes=tuple(outcome for _, outcome in rows)))
    if events:
        raise ValueError("Recorded swings have no matching replay enemy")
    return replace(encounter, mobs=tuple(mobs))


def _healing_check(trace, setup, fixed, start, casts, runs, seed, results):
    """Keep party heal amounts and times fixed while recomputing overheal against the trial's health."""
    heals = tuple((h["t"], h["amount"]) for h in trace.get("party_heals", ())
                  if h["amount"] > 0 and 0 <= h["t"] <= trace["length"])
    if not heals or fixed.healer is None:
        return {}
    encounter = replace(fixed, healer=None, heal_per_second=0.0, party_heals=heals)
    controlled = ps.simulate(setup, encounter, start, casts=casts, runs=runs, seed=seed)
    return dict(party=dict(events=len(heals), gross=sum(amount for _, amount in heals),
                           # The validation setup always tracks health.
                           lowest=statistics.mean(cast(float, r.lowest_share) for r in controlled),
                           self_healing=statistics.mean(r.healing.get("self", 0) - r.healing.get("self_over", 0)
                                                        for r in controlled)),
                lowest=statistics.mean(r.lowest_share for r in results))


def swing_check(trace, setup, encounter, start, casts, runs, seed):
    """Replay a pull with each enemy swing's recorded outcome fixed where the log gives it, and return the means of
    melee damage taken, blocks, Holy Shield blocks, refunds, Shield Spike and Holy Shield damage, self-healing and
    Ogre Dominance seconds, with how many outcomes were fixed."""
    fixed = with_recorded_swings(trace, encounter)
    outcomes = [value for m in fixed.mobs for value in m.swing_outcomes]
    results = ps.simulate(setup, fixed, start, casts=casts, runs=runs, seed=seed)
    contacts = outcomes.count("contact") + outcomes.count("contact_noncrit")
    unblocked = outcomes.count("unblocked") + outcomes.count("unblocked_noncrit")
    unknown = outcomes.count(None) + contacts + unblocked
    return dict(fixed=len(outcomes) - unknown, unknown=unknown, contacts=contacts, unblocked=unblocked,
                **_healing_check(trace, setup, fixed, start, casts, runs, seed, results),
                melee=statistics.mean(r.taken["melee"] for r in results),
                blocks=statistics.mean(r.counts["block"] for r in results),
                shield_blocks=statistics.mean(r.counts["shield_blocks"] for r in results),
                refunds=statistics.mean(r.counts["refunds"] for r in results),
                spike=statistics.mean(r.damage_by_source.get("shield_spike", 0) for r in results),
                shield=statistics.mean(r.damage_by_source.get("holy_shield", 0) for r in results),
                ogre_seconds=statistics.mean(r.counts["ogre_seconds"] for r in results) if setup.ogre else None,
                self_healing=statistics.mean(r.healing.get("self", 0) - r.healing.get("self_over", 0) for r in results))
