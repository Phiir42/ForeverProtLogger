"""A guardian that a worn item's proc summons (model/guardians.py), played event by event in pull_sim.Pull.

Pull inherits these methods. A summon starts at the proc against the enemy the proc's hit landed on and leaves
`lasts` seconds later, at the end of the pull at the latest. It keeps its target while that enemy is engaged; when
the enemy dies or leaves it takes your target, else the first engaged enemy. A cast whose target is gone at its end
deals nothing (a hardcast fails on a dead target), and the whelp's next action takes a new target. Its damage counts
as damage dealt and makes no threat of yours (pull_rules.threat_multipliers). Enemies attack you, not the guardian:
the simulator has no enemy that changes target to it, so it never dies (5,082 health at level 57, EV-0021; no
whelp death is reported there).
"""
from model.ability_formulas import physical_share
from model.pull_events import EPS, EV_GUARDIAN
from model.pull_state import PullState


class Summon:
    """One summon's state: its guardian, when it came and when it leaves, its target, when its swing is ready, the end
    of its cast in progress and a version that drops swings a cast or a new swing replaced."""
    __slots__ = ("guardian", "start", "end", "target", "swing_ready", "cast_end", "ver")

    def __init__(self, guardian, end, target, now):
        self.guardian, self.start, self.end, self.target = guardian, now, end, target
        self.swing_ready, self.cast_end, self.ver = now, -1.0, 0


class Guardians(PullState):
    def _summon(self, guardian, i):
        """A proc's summon against enemy i: a swing as it arrives and its first spell slot."""
        now = self.now
        k = len(self.summons)
        self.summons.append(Summon(guardian, min(now + guardian.lasts, self.enc.max_seconds), i, now))
        self.counts["guardian_summons"] = self.counts.get("guardian_summons", 0) + 1
        self.schedule(now, EV_GUARDIAN, (k, "swing", 0))
        self.schedule(now + self.rng_guardian.uniform(*guardian.first_spit), EV_GUARDIAN, (k, "slot", 0))

    def _on_guardian(self, when, arg):
        k, action, ver = arg
        s = self.summons[k]
        if when + EPS >= s.end:
            return
        if action == "slot":
            self._guardian_slot(k, s, when)
        elif action == "land":
            self._guardian_spit(k, s, when)
        elif ver == s.ver and when + EPS >= s.swing_ready and when + EPS >= s.cast_end:
            self._guardian_swing(k, s, when)

    def _guardian_target(self, s):
        """The summon's target, or a new one when its enemy is gone: your target, else the first engaged enemy."""
        if s.target is not None and self.state[s.target] == 1:
            return s.target
        f = self.focus
        s.target = f if f is not None and self.state[f] == 1 else next(
            (j for j in range(self.n) if self.state[j] == 1), None)
        return s.target

    def _guardian_slot(self, k, s, when):
        g, rng = s.guardian, self.rng_guardian
        end = when + g.spit_cast
        if rng.random() < g.spit_share:
            # A cast that the summon's end cuts off still holds the swing; its landing falls after the end and is
            # dropped (_on_guardian).
            s.cast_end = end
            s.ver += 1                        # the cast holds the swing that was due
            self.schedule(end, EV_GUARDIAN, (k, "land", s.ver))
        self.schedule(end + rng.uniform(*g.spit_wait), EV_GUARDIAN, (k, "slot", s.ver))

    def _guardian_spit(self, k, s, when):
        g = s.guardian
        i = s.target
        if i is not None and self.state[i] == 1:
            spread = g.spit_mean * g.spit_spread
            self.counts["guardian_spits"] = self.counts.get("guardian_spits", 0) + 1
            self._deal(i, self.rng_guardian.uniform(g.spit_mean - spread, g.spit_mean + spread), "guardian")
        self._guardian_target(s)
        # The swing timer starts again at the cast's end.
        s.swing_ready = when + g.swing_speed
        s.ver += 1
        self.schedule(s.swing_ready, EV_GUARDIAN, (k, "swing", s.ver))

    def _guardian_swing(self, k, s, when):
        g, rng = s.guardian, self.rng_guardian
        i = self._guardian_target(s)
        if i is not None:
            mob = self.mobs[i]
            armor = max(0.0, (mob.armor or 0.0) + self.a.get("ENEMY_ARMOR", 0.0))
            amount = rng.uniform(*g.swing) * physical_share(armor, g.level)
            if rng.random() < g.glance_chance(mob.level):
                amount *= rng.uniform(*g.glance_share(mob.level))
            self.counts["guardian_swings"] = self.counts.get("guardian_swings", 0) + 1
            self._deal(i, amount, "guardian")
        s.swing_ready = when + g.swing_speed
        s.ver += 1
        self.schedule(s.swing_ready, EV_GUARDIAN, (k, "swing", s.ver))
