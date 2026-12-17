"""Compare permutations of the same abilities with identical mana reserves."""
from collections import defaultdict, namedtuple

from model import pull_sim as ps


# Ranking needs only these observations. Do not retain full event histories across the search.
Sample = namedtuple("Sample", "threat taken mana_end low_mana health_min")


class _Permutations(ps.Priority):
    """Track the orders that would still have made every decision in this trial."""

    def __init__(self, orders, reserve):
        super().__init__((), reserve)
        self.orders = orders
        # Each bit identifies one order. A rival matters only in the orders that put it first.
        earlier = defaultdict(lambda: defaultdict(int))
        for index, order in enumerate(orders):
            for position, chosen in enumerate(order):
                for rival in order[:position]:
                    earlier[chosen][rival] |= 1 << index
        self.earlier = {name: tuple(rivals.items()) for name, rivals in earlier.items()}

    def observe(self, sim, used, chosen):
        for rival, mask in self.earlier.get(chosen, ()):
            if (mask & self.matching and rival not in used and rival in sim.spells
                    and sim.usable(rival, check_mana=False) and self.wants(sim, rival)):
                self.matching &= ~mask

    def __call__(self, sim):
        # If no spell is affordable, the minimum price for the next wake is order independent.
        super().__call__(sim, on_choice=self.observe if self.matching & (self.matching - 1) else None)

    def play(self, case, seed):
        setup, encounter, start, fixed = case
        pending = (1 << len(self.orders)) - 1
        while pending:
            first = pending & -pending
            self.order = self.orders[first.bit_length() - 1]
            self.matching = pending
            result = ps.Pull(setup, encounter, start, self, fixed, seed).run()
            sample = Sample(result.threat, result.taken, result.mana_end, result.low_mana, result.health_min)
            matching = self.matching
            if not matching & first:
                raise RuntimeError("Trial excluded its own priority order")
            pending &= ~matching
            while matching:
                bit = matching & -matching
                yield bit.bit_length() - 1, sample
                matching ^= bit


def trials(case, policies, runs, seed):
    """Return samples per policy key, in seed order. Only plain Priority permutations can share a trial."""
    groups = defaultdict(list)
    results = {key: [] for key in policies}
    for key, policy in policies.items():
        if (type(policy) is not ps.Priority or policy.refresh_window or policy.min_targets
                or policy.not_before or policy.below):
            raise ValueError("Expected a plain priority order with optional reserves")
        names = frozenset(policy.order)
        if len(names) != len(policy.order):
            raise ValueError("Duplicate ability in priority order")
        groups[names, frozenset(policy.reserve.items())].append(key)
    for keys in groups.values():
        group = _Permutations([policies[k].order for k in keys], policies[keys[0]].reserve)
        for i in range(runs):
            for index, sample in group.play(case, seed + i):
                results[keys[index]].append(sample)
    return results
