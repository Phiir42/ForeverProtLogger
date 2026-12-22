"""Shared parts of the healer-scaling experiment. Reads the checkout named by HX_REPO; changes nothing in it.

Variants: S = current model (heals grow with max health), F = heals fixed at worn-gear health,
SG / FG = the same with the party-damage term divided by worn-gear health."""
import os
import sys
from dataclasses import replace
REPO = os.environ["HX_REPO"]
sys.path.insert(0, REPO)
from pipeline import live_encounters as le  # noqa: E402
from pipeline import sim_pool, survival_cost as sc  # noqa: E402

VARIANTS = ("S", "F", "SG", "FG")
ORIG_MEASURE, ORIG_COSTS, ORIG_MANY = le.measure, le.survival_costs, sim_pool.simulate_many


def fixed_case(case, base_hp):
    sheet, enc, start = case
    return sheet, replace(enc, healer=replace(enc.healer, reference_hp=base_hp)), start


def group_costs(base_hp):
    """survival_costs with only the party-damage term divided by base_hp."""
    def costs(results, enc, hp):
        values = ORIG_COSTS(results, enc, hp)
        if values is None:
            return None
        rate = sc.group_swing_rate(enc) * sc.TAKEN_RATE * (1 / base_hp - 1 / hp)
        return [v + r.at_risk * rate for v, r in zip(values, results, strict=True)]
    return costs


class Rig:
    """Stands in for live_encounters.measure inside stat_weights. Only a trial whose sheet health differs from
    base_hp can differ between variants, so every other trial is simulated once. The trials of one seed set are
    kept by call order, and stat_weights is repeated on them for each variant."""

    def __init__(self, base_hp):
        self.base_hp, self.rows, self.variant, self.at, self.hp_trials = base_hp, [], "S", 0, 0

    def begin(self, variant):
        self.variant, self.at = variant, 0

    def __call__(self, cases, key, mana_value, runs, seed, below=None):
        hps = {sheet.char["HP"] for _, (sheet, _, _) in cases}
        ident = (key, runs, seed, tuple(sorted(hps)))
        if self.at == len(self.rows):
            self.rows.append((ident, self.trial(cases, key, mana_value, runs, seed, below, hps)))
        old, rows = self.rows[self.at]
        assert old == ident, "stat_weights asked for a different trial"
        self.at += 1
        got = rows[self.variant]
        if isinstance(got, Exception):
            raise got
        return got

    def trial(self, cases, key, mana_value, runs, seed, below, hps):
        out = {}
        same = hps == {self.base_hp}
        self.hp_trials += not same
        for v in ("S",) if same else ("S", "F"):
            trials = cases if v == "S" else [(w, fixed_case(c, self.base_hp)) for w, c in cases]
            policy = le.replay.policy_for(*key, cases[0][1][0].spells)
            policy.below = {}
            try:
                batches = ORIG_MANY([(s, e, st, policy, (), runs, seed + i * runs)
                                     for i, (_, (s, e, st)) in enumerate(trials)])
                out[v] = self.reduce(trials, key, mana_value, runs, seed, below, batches, ORIG_COSTS)
                out[v + "G"] = (out[v] if same else
                                self.reduce(trials, key, mana_value, runs, seed, below, batches,
                                            group_costs(self.base_hp)))
            except ValueError as error:
                out[v] = out[v + "G"] = error
        if same:
            out["F"], out["FG"] = out["S"], out["SG"]
        return out

    @staticmethod
    def reduce(trials, key, mana_value, runs, seed, below, batches, costs):
        """live_encounters.measure's own arithmetic on runs already simulated."""
        assert not below
        sim_pool.simulate_many, le.survival_costs = (lambda calls: (list(calls), batches)[1]), costs
        try:
            return ORIG_MEASURE(trials, key, mana_value, runs, seed)
        finally:
            sim_pool.simulate_many, le.survival_costs = ORIG_MANY, ORIG_COSTS


def load(args):
    """The inputs build_item_scores reads: (data, consts, db)."""
    from model import model_modes
    from pipeline import fpl_common, fpl_sv
    data = model_modes.load_inputs(args.inputs)
    consts = fpl_common.load_constants()
    if getattr(args, "fixture", False):     # the public fixture's anonymised character
        consts["character"] = {**consts["character"], "name": "Tank", "guid": "Player-0001-00000001",
                               "log_name": "Tank-Realm-Normal-US"}
    db = fpl_sv.load_sv(args.sv or data.get("saved_variables") or consts["paths"]["saved_variables"])
    return data, consts, db


if os.environ.get("HX_GUID"):       # cloud smoke tests on the public fixture's anonymised character
    from pipeline import fpl_common as _fc
    _load = _fc.load_constants

    def _anonymised(*a, **k):
        c = _load(*a, **k)
        c["character"] = {**c["character"], "name": "Tank", "guid": os.environ["HX_GUID"],
                          "log_name": "Tank-Realm-Normal-US"}
        return c
    _fc.load_constants = _anonymised
