"""Talent comparisons on synthetic trees, gear and encounters."""
from pathlib import Path
import re
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import checkout_paths  # noqa: F401
import forever_prot_weights_model as model
import talent_optimizer as opt
import rotation_theory as rt
from test_talent_optimizer import saved_tree


def node(talents, name):
    return next(n for n in talents["nodes"] if n["name"] == name)


def probed_tree():
    """The probe lists purchased nodes. Supply the four unpurchased choices separately."""
    path = Path(__file__).resolve().parents[1] / "docs/probe/probe-0.1.3.txt"
    line = next(s for s in path.read_text(encoding="utf-8").splitlines() if "nodes with points (14):" in s)
    nodes = []
    for entry in line.split(": ", 1)[1].split("; "):
        name, rank, cap, x, y = re.fullmatch(r"(.+) (\d+)/(\d+) \(pos (\d+),(\d+)\)", entry).groups()
        nodes.append(dict(name=name, tab=2 if int(x) <= 6820 else 3, x=int(x), y=int(y),
                          rank=int(rank), max_rank=int(cap)))
    for name, tab, y, cap in (("Deflection", 3, 2130, 5), ("Anticipation", 2, 3930, 5),
                              ("Iron Creed", 2, 5130, 3), ("Shieldsworn", 2, 5730, 1)):
        nodes.append(dict(name=name, tab=tab, y=y, rank=0, max_rank=cap))
    return dict(nodes=nodes, points=37, unspent=0, summary="0/25/12")


class TalentLegality(unittest.TestCase):
    def test_reckoning_cannot_count_toward_holy_shield(self):
        talents = probed_tree()
        nodes, old = opt.tree(talents)
        self.assertFalse(opt.legal(nodes, dict(old, Toughness=2, Deflection=1)))
        node(talents, "Reckoning")["y"] = 2130
        with self.assertRaisesRegex(ValueError, "Reckoning"):
            opt.tree(talents)

    def test_probed_talent_positions_and_rank_limits(self):
        talents = probed_tree()
        for n in talents["nodes"]:
            if not n["rank"]:
                continue
            for key, wrong in [("x", n["x"] + 600), ("y", (2730 if n["y"] == 2130 else 2130)),
                               ("max_rank", 4 if n["max_rank"] == 5 else 5)]:
                with self.subTest(name=n["name"], key=key), patch.dict(n, {key: wrong}):
                    with self.assertRaisesRegex(ValueError, n["name"]):
                        opt.tree(talents)

    def test_invalid_saved_budget_cannot_create_a_legacy_projection(self):
        for level, saved in [(48, 38), (48, 45), (59, 52), (60, 50), (48, 39.5)]:
            with self.subTest(level=level, saved=saved), self.assertRaises(ValueError):
                opt.budgets(level, saved, 16)
        self.assertEqual(opt.budgets(48, 44, 0), {44: 0})

    def test_misplaced_unpurchased_nodes_cannot_bypass_tree_requirements(self):
        for name, change in [("Shieldsworn", dict(y=2130)), ("Shieldsworn", dict(visible=False)),
                             ("Anticipation", dict(tab=3)),
                             ("Holy Shield", dict(max_rank=2)), ("Deflection", dict(y=None))]:
            talents = saved_tree()
            node(talents, name).update(change)
            with self.subTest(name=name), self.assertRaises(ValueError):
                opt.tree(talents)

    def test_stoicism_cannot_supply_points_before_its_row(self):
        talents = probed_tree()
        talents["nodes"].append(dict(name="Stoicism", tab=2, y=2130, rank=0, max_rank=2))
        with self.assertRaisesRegex(ValueError, "Stoicism"):
            opt.tree(talents)

    def test_unreadable_ranks_totals_and_inconsistent_tabs(self):
        for change in [dict(unspent="<secret>"), dict(unspent=-1), dict(unspent=True),
                       dict(points=39.5), dict(summary="0/26/13"), dict(nodes=[None])]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                opt.tree(dict(saved_tree(), **change))
        for value in [None, False, 0.5, "<secret>"]:
            talents = saved_tree()
            node(talents, "Deflection")["rank"] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                opt.tree(talents)

    def test_fixed_talents_still_need_their_prerequisites(self):
        talents = saved_tree()
        node(talents, "Other").update(name="Shield Specialization", y=3330)
        with self.assertRaises(ValueError):
            opt.tree(talents)
        node(talents, "Fixed 0")["name"] = "Redoubt"
        nodes, old = opt.tree(talents)
        self.assertFalse(opt.legal(nodes, dict(old, Redoubt=4)))
        self.assertFalse(opt.legal(nodes, dict(old, Deflection=6)))
        self.assertFalse(opt.legal(nodes, dict(old, Deflection=-1)))
        self.assertFalse(opt.legal(nodes, dict(old, Deflection=1.5)))
        node(talents, "Shield Specialization")["max_rank"] = 3
        with self.assertRaises(ValueError):
            opt.tree(talents)

    def test_saved_budget_not_spent_total_limits_unspent_point_choices(self):
        nodes, old = opt.tree(dict(saved_tree(), unspent=3))
        rows = list(opt.candidates(nodes, old, opt.budgets(48, 42, 9), 0))
        self.assertEqual({sum(r.values()) for r in rows}, {42, 43})
        self.assertTrue(all(opt.moved(old, r) == 0 for r in rows))
        self.assertEqual({sum(r.values()) for r in rows if r["Shieldsworn"]}, {43})


class TalentChoices(unittest.TestCase):
    def test_projected_budgets_cannot_select_a_loss_against_the_current_build(self):
        _, old = opt.tree(saved_tree())
        for metrics in [(9, 5, 10), (10, 6, 10), (9, 4, 10), (11, 6, 10)]:
            rows = [(dict(old, Toughness=4), metrics)]
            with self.subTest(metrics=metrics):
                self.assertEqual(list(opt.winners(rows, (10, 5, 10), old)), [])

    def test_toughness_does_not_scale_armor_from_other_sources(self):
        _, old = opt.tree(saved_tree())
        base = SimpleNamespace(char=dict(DEF=200, ARMOR=1565, DODGE=1, PARRY=2, BLOCK=3),
                               records=dict(equipped=[dict(stats={"Armor": 868}, enchant={"Armor": 32})],
                                            sets=[dict(stats={"Armor": 100})]))
        changed = opt.sheet(base, old, dict(old, Toughness=5))
        self.assertEqual(changed.char["ARMOR"], 1605)
        self.assertEqual(base.char["ARMOR"], 1565)


class TalentProjection(unittest.TestCase):
    def setUp(self):
        ch = self.ch = rt.Character.__new__(rt.Character)
        ch.char = dict(model.CHAR, LEVEL=48)
        ch.snap = dict(talents=saved_tree())
        _, self.old = opt.tree(ch.snap["talents"])
        ch.fight = dict(model.FIGHT, N_MOBS=1, MOB_SPEED=10)
        ch.model, ch.bases = model, {}
        ch.spells = {name: dict(mana_cost=cost, cooldown=cd, gcd=gcd) for name, cost, cd, gcd in (
            (rt.JUDGE, 60, 8, 0), (rt.FURY, 120, 0, 1.5), (rt.STRIKE, 15, 10, 1.5),
            (rt.SHIELD, 135, 10, 1.5), (rt.GROUND, 288, 8, 1.5))}
        ch.records = dict(equipped=[dict(slot=16, equip_loc="INVTYPE_WEAPON"),
                                    dict(slot=17, equip_loc="INVTYPE_SHIELD", stats={"Armor": 900})])
        ch.data = dict(CHAR={}, FIGHT={}, TALENTS={}, ASSUMPTIONS={}, items=ch.records, snapshot=dict(id=7))
        self.pairs = [(dict(start_mana=.6, length=12), dict(zone="Dungeon", n_attackers=1))]
        self.measured = dict(MURLOC_SHARE=.25)

    def rules(self, old, new, shared=False):
        with patch.object(opt.gear, "encounter_inputs", return_value=(self.measured, [], [(.6, 12)])), \
                patch.object(rt, "run_priority", wraps=rt.run_priority) as run:
            score, _, _ = opt.evaluator(self.ch, old, self.pairs, {}, shared)
            score(new)
            return run.call_args.args[0]

    def test_iron_creed_matches_direct_calibration_with_cursed_eye(self):
        self.ch.records["equipped"].append(dict(item_id=273840, slot=13,
                                                unscored=[opt.gear.model_modes.EYE_LINE]))
        fight = dict(self.ch.fight, **self.measured)
        data = self.ch.formula_data(fight)
        data["TALENTS"] = dict(HSTRIKE_THREAT=dict(value=1.3))
        reference, _ = rt.rules_for(self.ch, data, fight)
        candidate = self.rules(self.old, dict(self.old, **{"Iron Creed": 3}))
        self.assertAlmostEqual(candidate.actions[rt.STRIKE].threat, reference.actions[rt.STRIKE].threat)

    def test_unspiked_shield_cannot_gain_threat_from_spike_defaults(self):
        self.measured.update(N_MOBS=2, MOB_SPEED=2)
        shield = self.ch.records["equipped"][1]
        unknown = self.rules(self.old, self.old)
        shield["mithril_spike"] = True
        self.assertEqual(self.rules(self.old, self.old), unknown)
        shield["mithril_spike"] = False
        plain = self.rules(self.old, self.old)
        self.assertLess(plain.base_threat_per_second, unknown.base_threat_per_second)
        self.assertLess(plain.shield_threat_per_proc, unknown.shield_threat_per_proc)
        self.ch.data["ASSUMPTIONS"]["SPIKE_DMG"] = dict(value=80)
        self.assertEqual(self.rules(self.old, self.old), plain)
        self.assertEqual(self.ch.data["ASSUMPTIONS"]["SPIKE_DMG"], dict(value=80))
        self.ch.data["ASSUMPTIONS"]["SPIKE_DMG"] = dict(value=0)
        shield["mithril_spike"] = True
        self.assertEqual(self.rules(self.old, self.old), plain)

    def test_spike_absence_can_come_from_the_snapshot_or_the_export(self):
        shield = self.ch.records["equipped"][1]
        exported = dict(shield)
        self.ch.data["items"] = dict(equipped=[exported])
        unknown = self.rules(self.old, self.old)
        with patch.dict(shield, mithril_spike=False):
            from_snapshot = self.rules(self.old, self.old)
        with patch.dict(exported, mithril_spike=False):
            from_export = self.rules(self.old, self.old)
        self.assertEqual(from_snapshot, from_export)
        self.assertLess(from_snapshot.base_threat_per_second, unknown.base_threat_per_second)

    def test_haste_advances_real_priority_casts(self):
        run = rt.run_priority
        results = []

        def capture(*args, **kwargs):
            results.append(run(*args, **kwargs))
            return results[-1]

        pairs = [(dict(haste=haste), {}) for haste in (None, 1.15)]
        with patch.object(opt.gear, "encounter_inputs", return_value=(self.measured, [], [(.6, 12)] * 2)), \
                patch.object(rt, "run_priority", side_effect=capture):
            score, _, _ = opt.evaluator(self.ch, self.old, pairs, {}, False)
            score(self.old)
        regular, hasted = results
        self.assertIn((1.5, rt.SHIELD), regular.casts)
        self.assertIn((1.5 / 1.15, rt.SHIELD), hasted.casts)
        self.assertIn((3 / 1.15, rt.STRIKE), hasted.casts)
        self.assertNotEqual(regular.threat, hasted.threat)

    def test_reused_cast_times_match_independent_searches(self):
        old = self.old
        builds = [old, dict(old, Toughness=4), dict(old, **{"Iron Creed": 2}),
                  dict(old, Anticipation=1), dict(old, Deflection=1), dict(old, Benediction=4),
                  dict(old, Shieldsworn=1)]
        pairs = [(dict(haste=haste), {}) for haste in (None, 1.15)]
        samples = [(.1, 12), (.6, 12)]
        with patch.object(opt.gear, "encounter_inputs", return_value=(self.measured, [], samples)):
            score, _, _ = opt.evaluator(self.ch, old, pairs, {}, False)
            with patch.object(rt, "run_priority", wraps=rt.run_priority) as run:
                scores = [score(build) for build in builds]
                self.assertEqual(run.call_count, 5 * len(pairs))
            self.assertNotEqual(scores[0][0], scores[2][0])
            self.assertNotEqual(scores[0][1], scores[1][1])
            for build, actual in zip(builds, scores):
                independent, _, _ = opt.evaluator(self.ch, old, pairs, {}, False)
                self.assertEqual(actual, independent(build))

    def test_shield_specialization_chance_applies_before_the_refund_cooldown(self):
        fight = dict(self.ch.fight, **self.measured)
        full, evidence = rt.rules_for(self.ch, self.ch.formula_data(fight), fight)
        off, on = evidence["blocks_per_second"]
        refund = evidence["refund"]
        for rank in (0, 1, 2):
            old = dict(self.old, **{"Shield Specialization": rank})
            chance = rank / 2
            for shared in (True, False):
                with self.subTest(rank=rank, shared=shared):
                    rules = self.rules(old, dict(old, Shieldsworn=1), shared)
                    self.assertAlmostEqual(rules.base_mana_per_second,
                                           full.base_mana_per_second - refund(off) + refund(chance * off))
                    ratio = (refund(chance * on) - refund(chance * off)) / (refund(on) - refund(off))
                    self.assertAlmostEqual(rules.shield_mana_per_second, full.shield_mana_per_second * ratio)
                    strike = rules.actions[rt.STRIKE]
                    if shared:
                        rate = on + evidence["landing"] / strike.cooldown
                        gain = (refund(chance * rate) - refund(chance * on)) * strike.cooldown
                    else:
                        gain = chance * evidence["landing"] * evidence["refund_fraction"] * rules.max_mana
                    self.assertAlmostEqual(strike.mana_gain, gain)

    def test_shieldsworn_cooldown_is_applied_exactly_once(self):
        old = dict(self.old, Shieldsworn=1)
        for saved in (6, 10):
            with self.subTest(saved=saved), patch.dict(self.ch.spells[rt.STRIKE], cooldown=saved):
                self.assertEqual(self.rules(old, old).actions[rt.STRIKE].cooldown, 6)
                self.assertEqual(self.rules(old, self.old).actions[rt.STRIKE].cooldown, 10)

    def report(self, **kwargs):
        with patch.object(rt, "Character", return_value=self.ch), \
                patch.object(opt.gear, "match_recordings", return_value=self.pairs), \
                patch.object(opt.gear, "encounter_inputs", return_value=(self.measured, [], [(.6, 12)])):
            return opt.build(self.ch.data, {}, {}, moves=0, **kwargs)

    def test_comparison_requires_the_equipment_for_its_priority(self):
        for item in self.ch.records["equipped"]:
            with self.subTest(slot=item["slot"]), patch.dict(item, equip_loc="INVTYPE_HOLDABLE"):
                with self.assertRaisesRegex(ValueError, "weapon|shield"):
                    self.report(legacy=0)

    def test_report_uses_only_available_spells_and_never_recommends_a_loss(self):
        def score(ranks):
            return (100, 3, 500) if ranks == self.old else (99, 3, 600)

        with patch.object(opt, "evaluator", return_value=(score, 12, [])):
            report = self.report(legacy=6)
        self.assertNotIn(rt.SWIFT, report)
        self.assertIn("| 39 | Saved budget | Threat | +0.00", report)
        self.assertIn("| 40 | Talented 1/5 (6 total, 0 left) | —", report)
        self.assertIn("No qualifying allocation", report)

    def test_report_counts_real_candidates_and_replays_the_priority(self):
        report = self.report(legacy=6)
        self.assertIn("Compared 5 allocations", report)
        self.assertIn("1 attacker", report)
        self.assertIn("Each row starts from the saved ranks", report)
        self.assertIn("Projections assume 6 Legacy points", report)
        self.assertNotIn(rt.SWIFT, report)
        self.assertIn("no Shield Specialization mana refunds", report)
        self.assertIn("Toughness scales 900 armor", report)
        self.assertIn("2% per rank", report)
        self.assertIn("maximum rank", report)

    def test_no_legacy_plan_when_only_the_saved_build_fits(self):
        report = self.report(legacy=0)
        self.assertIn("Compared 1 allocation on 1 pull", report)
        self.assertNotIn("Well Rested", report)

    def test_swift_judgement_needs_both_a_rank_and_a_spell(self):
        before = self.report(legacy=0)
        with patch.dict(self.ch.spells, {rt.SWIFT: dict(mana_cost=0, cooldown=60, gcd=0)}):
            self.assertEqual(self.report(legacy=0), before)
        talents = self.ch.snap["talents"]
        node(talents, "Other").update(name="Templar's Bulwark", rank=1, max_rank=1, y=3330)
        talents["nodes"].append(dict(name=rt.SWIFT, tab=2, rank=1, max_rank=1, y=3930))
        with self.assertRaisesRegex(ValueError, "Swift Judgement"):
            self.report(legacy=0)
        self.ch.spells[rt.SWIFT] = dict(mana_cost=0, cooldown=60, gcd=0)
        self.assertIn(rt.SWIFT, self.report(legacy=0))
