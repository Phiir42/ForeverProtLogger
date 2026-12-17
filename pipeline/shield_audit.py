"""Check shield amounts, ordering and mana payments against all local native sessions."""
from collections import Counter, defaultdict
import json

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import fpl_common

from pipeline import fpl_logs
from pipeline import combatlog_lines
from pipeline import rotation_observations as ro

LF, BULWARK = "Light's Fury", "Templar's Bulwark"


def measure(events, me):
    """(counts, payments, grants by zone and level) from one combat log for Light's Fury and Templar's Bulwark:
    grants, their pairing with Seal of Fury hits, absorbed amounts and the mana each cast paid."""
    audit = _Audit(me)
    for e in events:
        audit.add(e)
    counts = audit.counts
    for order in audit.split.values():
        if len(order) == 2 and set(order) == {LF, BULWARK}:
            counts["split hits"] += 1
            counts["Light first"] += order[0] == LF
    return counts, audit.payments, [dict(zone=z, level=lv, **c) for (z, lv), c in audit.grants.items()]


class _Audit:
    """The running state of measure over one log."""

    def __init__(self, me):
        self.me = me
        self.counts: Counter[str] = Counter()
        self.last_hit = self.last_cast = self.last_refund = self.last_payment = None
        self.payments = defaultdict(Counter)
        self.pools = {}
        self.zone = "unknown"
        self.grants = defaultdict(Counter)
        self.split = defaultdict(list)

    def add(self, e):
        me = self.me
        if e.ev == "COMBAT_LOG_VERSION":
            self.pools.clear()
            self.last_hit = self.last_cast = self.last_refund = self.last_payment = None
        if e.ev == "ZONE_CHANGE" and len(e.row) > 2:
            self.zone = e.row[2]
        if e.src != me and e.dst != me:
            return
        name = e.spell_name
        self._shield_events(e, name)
        mana, cap = ro.mana_reading(e, me)
        if e.ev in ro.ENERGIZE_EVENTS and e.dst == me:
            self.last_payment = None
            if name == "Shield Specialization" and cap:
                self._refund(e, cap)
        if mana is not None:
            self._payment(e, name, mana, cap)

    def _shield_events(self, e, name):
        me = self.me
        if e.src == me and name == "Seal of Fury" and e.ev == "SPELL_DAMAGE":
            self.last_hit = (e.t, combatlog_lines.damage_fields(e.sfx)["amount"],
                             e.adv[combatlog_lines.A_LEVEL] if e.adv and e.adv[combatlog_lines.A_GUID] == e.dst
                             else "?")
        if e.src == me and e.dst == me and name in (LF, BULWARK) and len(e.sfx) >= 2:
            self._shield_aura(e, name)
        if name == BULWARK and e.src == me and e.ev == "SPELL_CAST_SUCCESS" and e.adv:
            self._bulwark_cast(e)
        absorb = ro.shield_absorb(e, me)
        if absorb:
            shield, value, melee = absorb
            self.counts[shield + (" melee" if melee else " other")] += value
            self.split[e.t, e.src, melee].append(shield)
            if shield in self.pools:
                at, remaining = self.pools[shield]
                self.pools[shield] = at, remaining - value

    def _shield_aura(self, e, name):
        """A Light's Fury or Bulwark grant (paired with the Seal of Fury hit before it) or removal."""
        counts, pools = self.counts, self.pools
        amount = combatlog_lines.log_num(e.sfx[1])
        if e.ev in ("SPELL_AURA_APPLIED", "SPELL_AURA_REFRESH"):
            counts[name + " grants"] += 1
            pools[name] = (e.t, amount)
            # A short pairing window excludes stale hits. One hit can explain only one grant.
            last_hit = self.last_hit
            if name == LF and last_hit and 0 <= e.t - last_hit[0] <= .1 and last_hit[1]:
                kind = "refresh" if e.ev.endswith("REFRESH") else "apply"
                counts[kind + " paired"] += 1
                group = self.grants[self.zone, last_hit[2]]
                group["hits"] += 1
                group["damage"] += last_hit[1]
                group["shield"] += amount
                group["exact"] += amount == last_hit[1]
                if amount == last_hit[1]:
                    counts[kind + " exact"] += 1
                if abs(amount - last_hit[1] / 2) <= .5:
                    counts[kind + " half"] += 1
                self.last_hit = None
        elif e.ev == "SPELL_AURA_REMOVED" and name in pools:
            at, remaining = pools.pop(name)
            counts[name + " removals"] += 1
            counts[name + " conserved"] += remaining == amount
            if amount > 0:
                counts[name + " nonempty"] += 1
                counts[name + " timed"] += abs(e.t - at - (8 if name == BULWARK else 10)) < .2

    def _bulwark_cast(self, e):
        counts, pools = self.counts, self.pools
        counts["bulwark casts"] += 1
        if BULWARK in pools and abs(e.t - pools[BULWARK][0]) <= .1:
            counts["bulwark paired"] += 1
            counts["bulwark max HP"] += pools[BULWARK][1] == combatlog_lines.log_num(e.adv[combatlog_lines.A_HPMAX])
        if self.last_cast is not None:
            gap = round(1000*(e.t-self.last_cast))
            counts["shortest gap ms"] = min(counts.get("shortest gap ms", gap), gap)
        self.last_cast = e.t

    def _refund(self, e, cap):
        """A Shield Specialization refund: its gap from the last one and whether it is 4% of the pool."""
        counts = self.counts
        if self.last_refund is not None:
            counts["refund gaps"] += 1
            counts["refund under 2.95s"] += e.t - self.last_refund < 2.95
        self.last_refund = e.t
        total = sum(combatlog_lines.log_num(x) for x in e.sfx[:2])
        counts["refunds"] += 1
        counts["four percent"] += abs(total - .04 * cap) <= 1

    def _payment(self, e, name, mana, cap):
        """The share of its listed cost the last cast paid, read from the next mana reading."""
        if self.last_payment:
            at, before, maximum, cost, spell = self.last_payment
            # A quarter-second interval reduces the chance of an intervening regeneration tick
            # but cannot rule it out. This judgement affects only the audit.
            if cap == maximum and 0 < e.t - at <= .25 and mana < before:
                self.payments[spell][round((before - mana) / cost, 2)] += 1
        self.last_payment = None
        if (e.ev == "SPELL_CAST_SUCCESS" and e.src == self.me
                and combatlog_lines.log_num(e.adv[combatlog_lines.A_COST]) > 0):
            self.last_payment = e.t, mana, cap, combatlog_lines.log_num(e.adv[combatlog_lines.A_COST]), name


def main():
    cfg = fpl_common.load_constants()
    files = fpl_logs.find_logs(cfg, None, 0, float("inf"))
    rows = []
    for path in files:
        stats = dict(events=Counter(), unexpected_layout=Counter(), bad_lines=0)
        counts, payments, grants = measure(combatlog_lines.iter_events(path, stats), cfg["character"]["guid"])
        rows.append(dict(log=path.split("WoWCombatLog-")[-1], counts=counts, payments=payments,
                         grants=grants, bad_lines=stats["bad_lines"]))
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main()
