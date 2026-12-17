"""Measure Reckoning's proc chances from combat logs: procs per block and per critical hit taken, by talent rank."""
import collections
import math
import os

from pipeline import combatant_info

from pipeline import combatlog_lines
LOCKOUT_S = 1.5
RECKONING_NODE = 105627
HIT_EVENTS = ("SWING_DAMAGE", "SPELL_DAMAGE", "RANGE_DAMAGE")
MISS_EVENTS = ("SWING_MISSED", "SPELL_MISSED", "RANGE_MISSED")


def name_of(full):
    """A combat log unit name without its realm suffix."""
    return full.split("-", 1)[0]


def taken(e):
    """'crit', 'block', 'absorb' or None for a hostile attack that reached you."""
    if e.ev in HIT_EVENTS:
        d = combatlog_lines.damage_fields(e.sfx)
        return "crit" if d["crit"] else "block" if d["blocked"] else None
    if e.ev in MISS_EVENTS:
        miss = e.sfx[0] if e.sfx else None
        if miss == "BLOCK":
            return "block"
        if miss == "ABSORB":
            return "crit" if combatlog_lines.miss_fields(e.sfx).get("crit") else "absorb"
    return None


def measure(path, player, window=0.06):
    """Counts for one log, by Reckoning rank: eligible blocks, crits taken, procs credited to each, unattributed
    procs."""
    stats = {"events": collections.Counter(), "bad_lines": 0, "unexpected_layout": collections.Counter()}
    scan = _Scan(player, window)
    first = None
    for e in combatlog_lines.iter_events(path, stats):
        if first is None:
            first = e.ts
        scan.add(e)
    by_rank: collections.defaultdict[int | str, collections.Counter[str]] = collections.defaultdict(collections.Counter)
    for i, seg in enumerate(scan.segments):
        before = scan.ranks[i - 1] if i > 0 else None
        after = scan.ranks[i] if i < len(scan.ranks) else None
        rank = before if before is not None and (after is None or after == before) else "?"
        by_rank[rank].update(seg)
    return dict(log=os.path.basename(path), date=first.date().isoformat() if first else None,
                found_player=scan.me is not None, by_rank=dict(by_rank))


class _Scan:
    """measure's running state: your GUID once seen, counts between COMBATANT_INFO lines (segments) with the
    Reckoning rank at each line (ranks), and the recent qualifying hits ([time, kind, credited]) a proc can follow."""

    def __init__(self, player, window):
        self.player, self.window = player, window
        self.me = None
        self.segments: list[collections.Counter[str]] = [collections.Counter()]
        self.ranks = []
        self.pending = []
        self.last_block_proc = -1e9

    def add(self, e):
        if e.ev == "COMBATANT_INFO":
            self._combatant(e)
            return
        if self.me is None:
            for guid, name in ((e.src, e.src_name), (e.dst, e.dst_name)):
                if guid.startswith("Player-") and name_of(name) == self.player:
                    self.me = guid
            if self.me is None:
                return
        if e.dst != self.me:
            return
        if e.ev in ("SPELL_AURA_APPLIED", "SPELL_AURA_APPLIED_DOSE") and e.spell_name == "Reckoning":
            self._proc(e)
        elif combatlog_lines.is_hostile_npc(e.src, e.src_flags):
            self._hit(e)

    def _combatant(self, e):
        try:
            info = combatant_info.parse_combatant_info(e.raw)
        except ValueError:
            return
        # Until your GUID is known the line's owner can't be told; the player shows up first.
        if self.me is None or info["guid"] != self.me:
            return
        self.ranks.append(next((t["rank"] for t in info["talents"] if t["node_id"] == RECKONING_NODE), 0))
        self.segments.append(collections.Counter())

    def _proc(self, e):
        """Credit a Reckoning proc to the latest uncredited qualifying hit in the window, a crit first."""
        out = self.segments[-1]
        live = [p for p in self.pending if not p[2] and 0 <= e.t - p[0] <= self.window]
        pick = next((p for p in reversed(live) if p[1] == "crit"), live[-1] if live else None)
        if pick is None:
            out["unattributed_procs"] += 1
            return
        pick[2] = True
        out[pick[1] + "_procs"] += 1
        if pick[1] in ("block", "absorb"):       # a proc after a full absorb was most likely a block
            self.last_block_proc = pick[0]

    def _hit(self, e):
        """A hostile attack that reached you: a block (outside the proc lockout), a crit or a full absorb."""
        out = self.segments[-1]
        kind = taken(e)
        if kind is None:
            return
        if kind == "absorb":
            out["full_absorbs"] += 1
        elif kind == "block":
            if e.t - self.last_block_proc < LOCKOUT_S:
                out["blocks_in_lockout"] += 1
                return
            out["blocks"] += 1
        else:
            out["crits"] += 1
        self.pending = [p for p in self.pending if e.t - p[0] <= self.window] + [[e.t, kind, False]]


def rate(k, n):
    """(k/n, its standard error) as fractions, or None when n is 0."""
    if not n:
        return None
    p = k / n
    return p, math.sqrt(p * (1 - p) / n) if 0 < p < 1 else 0.0


def fmt(r):
    return "n/a" if r is None else f"{100 * r[0]:.1f}% +/- {100 * r[1]:.1f}"


def row(label, c):
    """One printed table row for label: blocks, crits and absorbs, with their proc counts and rates."""
    return (f"{label:40s} {c['blocks']:6d} {c['block_procs']:5d} {fmt(rate(c['block_procs'], c['blocks'])):>16s} "
            f"{c['crits']:5d} {c['crit_procs']:5d} {fmt(rate(c['crit_procs'], c['crits'])):>16s} "
            f"{c['absorb_procs']:8d} {c['unattributed_procs']:5d}")
