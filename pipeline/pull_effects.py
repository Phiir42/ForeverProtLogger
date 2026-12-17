"""Native aura observations for the player and enemies involved in a pull, and the fears on you (FearClock)."""
from collections import Counter, defaultdict


CHANGES = {"SPELL_AURA_APPLIED", "SPELL_AURA_REFRESH", "SPELL_AURA_APPLIED_DOSE",
           "SPELL_AURA_REMOVED_DOSE", "SPELL_AURA_REMOVED"}


class PullEffects:
    """Follow auras across pulls. Keep the combat log's order even at identical timestamps."""

    def __init__(self, me):
        self.me = me
        self.active: defaultdict[str, dict[tuple, dict]] = defaultdict(dict)
        self.start = None

    def begin(self, start):
        self.start = start
        self.targets = {self.me}
        self.events = []
        self.initial = {target: dict(held) for target, held in self.active.items()}

    def record(self, time, target, event, key=None, data=None):
        if self.start is not None:
            self.events.append((time, target, event, key, data))

    def exchange(self, e, enemy, damage):
        self.targets.add(enemy)
        if damage:
            self.record(e.t, e.dst, "hit", data=e.spell_name or "Melee")

    def update(self, e):
        """Follow event e: clear every aura at a log or zone change, and record deaths, kills and the aura
        applications, refreshes, doses and removals on targets in the pull."""
        if e.ev in ("COMBAT_LOG_VERSION", "ZONE_CHANGE"):
            for target in self.active:
                self.record(e.t, target, "reset")
            self.active.clear()
            return
        target = e.dst
        if e.ev == "UNIT_DIED":
            self.active.pop(target, None)
            self.record(e.t, target, "death")
            return
        if e.ev == "PARTY_KILL":
            self.record(e.t, target, "kill")
            return
        if e.ev not in CHANGES or e.spell_id is None or not e.sfx:
            return
        if not self.tracked(e):
            return
        self._aura_change(e, target)

    def _aura_change(self, e, target):
        event = e.ev.removeprefix("SPELL_AURA_").lower()
        key = e.spell_id, e.src
        held = self.active[target]
        unknown = e.src in ("", "nil", "0000000000000000")
        if unknown and event != "applied":
            matches = [k for k in held if k[0] == e.spell_id]
            if len(matches) == 1:
                key = matches[0]
            elif len(matches) > 1 and event == "removed":
                for k in matches:
                    held.pop(k)
                    self.record(e.t, target, "ambiguous_removal", k)
                if not held:
                    self.active.pop(target, None)
                return
        old = held.get(key)
        if event == "removed":
            held.pop(key, None)
            if not held:
                self.active.pop(target, None)
            if old:
                self.record(e.t, target, event, key)
            return
        state = self.aura_state(e, event, key, old, unknown)
        held[key] = state
        self.record(e.t, target, event, key, state)

    def tracked(self, e):
        """Whether an aura change belongs to the pull: a debuff on you, or an aura from a player or pet (or a removal
        with no source) on a creature, not your own."""
        target = e.dst
        if target == self.me:
            return e.sfx[0] == "DEBUFF"
        if not target.startswith(("Creature-", "Vehicle-")) or e.src == self.me:
            return False
        return e.src.startswith(("Player-", "Pet-")) or (
            e.ev == "SPELL_AURA_REMOVED" and e.src in ("", "nil", "0000000000000000"))

    def aura_state(self, e, event, key, old, unknown):
        """The aura's state after an application, refresh or dose; a refresh without a count keeps the old one."""
        stacks = int(e.sfx[1]) if len(e.sfx) > 1 and e.sfx[1].isdigit() else None
        if event == "refresh" and stacks is None and old:
            stacks = old["stacks"]
        return dict(spell_id=e.spell_id, name=e.spell_name, kind=e.sfx[0],
                    source=key[1] if not unknown or old else None,
                    source_name=old["source_name"] if unknown and old else e.src_name,
                    target=e.dst, target_name=e.dst_name, player=e.dst == self.me, stacks=stacks,
                    observed_at=e.t, origin=event)

    def finish(self, end):
        """Clip to the last hostile exchange. Events during the parser's gap still affect the next pull."""
        start, self.start = self.start, None
        rows = []
        live: defaultdict[str, dict[tuple, dict]] = defaultdict(dict)
        removed: defaultdict[str, list[dict]] = defaultdict(list)
        dying: defaultdict[str, list[dict]] = defaultdict(list)

        def open_effect(target, key, state, t, event):
            row: dict = dict(state, start=t, end=None, ended_by=None, hits=Counter(),
                       changes=[dict(t=t, event=event, stacks=state["stacks"])])
            row["observed_at"] = round(state["observed_at"] - start, 3)
            live[target][key] = row
            rows.append(row)

        for target, held in self.initial.items():
            if target in self.targets:
                for key, state in held.items():
                    open_effect(target, key, state, 0.0, "carried")
        for time, target, event, key, data in self.events:
            if target not in self.targets or time > end:
                continue
            t = round(time - start, 3)
            current = live[target]
            if event == "hit":
                for row in [*current.values(), *dying[target]]:
                    row["hits"][data] += 1
            elif event == "kill":
                # Some killing blows follow aura removals and PARTY_KILL in the native log.
                dying[target] = [r for r in removed[target] if t - r["end"] <= 0.050]
            elif event in ("death", "reset"):
                for row in current.values():
                    row.update(end=t, ended_by=event)
                current.clear()
                removed[target].clear()
                dying[target].clear()
            elif event in ("removed", "ambiguous_removal"):
                closed = current.pop(key, None)
                if closed:
                    closed.update(end=t, ended_by=event)
                    if event == "removed":
                        removed[target].append(closed)
            elif key in current:
                current[key]["changes"].append(dict(t=t, event=event, stacks=data["stacks"]))
            else:
                open_effect(target, key, data, t, event)
        self.initial.clear()
        self.events.clear()
        return rows


class FearClock:
    """Times the fears on you. aura() takes each aura event on you; close() writes the pull's `fears` (fears an enemy
    put on you in the pull) and `feared_s` (seconds you were feared inside the pull). A fear still on you when the
    pull closes counts up to the pull's end, and its rest counts in the next pull if one opens before it ends."""

    def __init__(self, consts):
        self.ids = frozenset((consts.get("fears") or {}).get("spell_ids") or ())
        self.open = {}          # spell id -> when it started, or when the last pull it ran into closed
        self.count = 0
        self.seconds = 0.0

    def aura(self, e, ev, pull, hostile):
        """An aura event on you, in the pull open at the time (None between pulls); hostile: a hostile creature
        cast it."""
        if e.spell_id not in self.ids:
            return
        if ev == "SPELL_AURA_APPLIED" and hostile:
            self.open[e.spell_id] = e.t
            self.count += pull is not None
        elif ev == "SPELL_AURA_REMOVED" and e.spell_id in self.open:
            start = self.open.pop(e.spell_id)
            if pull is not None:
                self.seconds += max(0.0, e.t - max(start, pull["t_start"]))

    def close(self, p):
        """Write the closing pull's fear counts and start the next pull's."""
        for sid, start in self.open.items():
            self.seconds += max(0.0, p["t_end"] - max(start, p["t_start"]))
            self.open[sid] = p["t_end"]
        p["fears"], p["feared_s"] = self.count, round(self.seconds, 3)
        self.count, self.seconds = 0, 0.0
