"""The gear choice of the flip maps (research/flip_gear.py): which items it tests, how it puts them on and what they are
worth. The trials and their value are those of pipeline/item_events.py."""
from dataclasses import replace
import json
import os
from pathlib import Path
import pickle
from types import SimpleNamespace
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from model import pull_rules
from model import pull_sim as ps
from pipeline import fpl_build, gear_payload
from pipeline import live_encounters as le
from pipeline import talent_history as te
from research import flip_assumptions as fa
from research import flip_gear as fg
from research import flip_maps as fm
from research import flip_page, flip_report
from research import flip_points as fp
from research import flip_trials as ft
from test_aura_comparison import KEY
from test_flip_trials import ALONE, MANY, OTHER, PACK, STUN, Woken, recorded, world

PROC = "Equip: When struck in combat has a 1% chance of dealing 75 to 125 Fire damage to the attacker."
BY_THE_MINUTE = "Chance on hit: Deal 112 Fire damage."
BELT = "Equip: Deals 20 to 30 Physical damage every time you block."
WORN = [dict(slot=8, name="Old Boots", item_id=1, equip_loc="INVTYPE_FEET", stats={"Armor": 300., "Stamina": 9.}),
        dict(slot=9, name="Old Bracers", item_id=2, equip_loc="INVTYPE_WRIST",
             stats={"Armor": 200., "Nature resistance": 10.}),
        dict(slot=6, name="Old Belt", item_id=3, equip_loc="INVTYPE_WAIST", stats={"Armor": 250.},
             effects=[dict(text=BELT)]),
        dict(slot=16, name="Old Sword", item_id=4, equip_loc="INVTYPE_WEAPONMAINHAND", stats={"Spell power": 60.},
             weapon=dict(min=36, max=67, speed=2.2)),
        dict(slot=1, name="Set Helm", item_id=5, equip_loc="INVTYPE_HEAD", stats={"Armor": 400.}, set_id=7),
        dict(slot=3, name="Set Shoulders", item_id=6, equip_loc="INVTYPE_SHOULDER", stats={"Armor": 400.}, set_id=7)]


def setUpModule():
    unittest.enterModuleContext(mock.patch.dict(os.environ, FPL_SIM_WORKERS="1"))
    # The unit takes the runs of the swaps, as in item_events.value.
    unittest.enterModuleContext(mock.patch.object(fg, "UNIT_RUNS", 4))


def record(name, loc, stats, item_id=100, **kw):
    return dict(dict(name=name, item_id=item_id, equip_loc=loc, stats=stats, unscored=[], set_id=None), **kw)


def swapped(new, slot, worn=WORN, **row):
    planned = dict(name=new["name"], slot="Feet", place="Somewhere", score=12., margin=3., set_slot=False)
    return fg.swap(dict(planned, **row), new, slot, worn)


class Chosen(unittest.TestCase):
    """The items that the installed scores put first."""

    PROFILES = [dict(label="1 attacker", samples=1), dict(label="Boss", samples=3)]

    def candidate(self, name, loc, item_id, scores, **kw):
        """An entry of the candidate list and its row in the score table."""
        slot = fg.gear_plan.SLOT_LABEL[loc]
        place = {"Feet": 8, "Wrists": 9, "Waist": 6, "Head": 1, "Ring": 11}[slot]
        return (dict(dict(name=name, id=item_id, equip_loc=loc, stats={"Armor": 1}, req_level=50), **kw),
                {item_id: dict(name=name, scores=[dict(delta=s, slot=place, margin=1.) for s in scores])})

    def best(self, *made, items=None, owned=()):
        entries, catalog = [e for e, _ in made], {k: v for _, c in made for k, v in c.items()}
        table = dict(gear_payload.pack_catalog(catalog), profiles=self.PROFILES, items=items or {})
        data = dict(items=dict(equipped=WORN, bags=list(owned)))
        spec = dict(items=entries, places=[dict(name="Near", levels="50-60"), dict(name="Far", levels="59-60")])
        return fg.best(table, spec, data, self.PROFILES, 54)

    def test_scores_come_back_from_their_packed_form(self):
        rows = [dict(delta=3., slot=6, margin=1.5, caveats=["x"]), dict(delta=-1., slot=6, survival=2.)]
        packed = gear_payload.pack_catalog({7: dict(name="A", scores=rows), 8: dict(name="B", scores={2: rows[0]})})
        self.assertEqual(fg.unpacked(packed), {7: {1: rows[0], 2: rows[1]}, 8: {2: rows[0]}})

    def test_the_best_item_of_each_slot_by_its_mean_score(self):
        """Profiles count by their pulls: Good is worth (4 + 3 x 20) / 4 and Bad (30 + 3 x 8) / 4."""
        found = self.best(self.candidate("Bad", "INVTYPE_FEET", 11, (30., 8.)),
                          self.candidate("Good", "INVTYPE_FEET", 12, (4., 20.)),
                          self.candidate("Best", "INVTYPE_WRIST", 13, (20., 20.)),
                          self.candidate("Worse than worn", "INVTYPE_WAIST", 14, (-1., -1.)))
        self.assertEqual([(row["name"], row["score"], slot) for row, _, slot in found],
                         [("Best", 20., 9), ("Good", 16., 8)])

    def test_only_items_that_you_own_or_can_get_now(self):
        mine = dict(record("Mine", "INVTYPE_FEET", {"Armor": 5}, 21), link="|Hitem:21::::::::54:::::|h[Mine]|h",
                    usable=True)
        scored = dict(name="Mine", scores=[dict(delta=9., slot=8)] * 2)
        found = self.best(self.candidate("Too high", "INVTYPE_FEET", 11, (90., 90.), req_level=55),
                          self.candidate("Too far", "INVTYPE_WRIST", 12, (90., 90.), place="Far"),
                          self.candidate("Leather", "INVTYPE_WAIST", 13, (90., 90.), armor_type="Leather"),
                          self.candidate("Open", "INVTYPE_WRIST", 14, (5., 5.), place="Near"),
                          items={fg.recordings.item_key(mine["link"]): scored}, owned=[mine])
        self.assertEqual([(row["name"], row["place"]) for row, _, _ in found], [("Mine", fg.OWNED), ("Open", "Near")])
        self.assertIs(found[0][1], mine)

    def test_without_a_score_table_or_a_better_item_the_report_says_so(self):
        found, left = fg.load(SimpleNamespace(scores=Path("ItemScoreData.lua")), {}, .5, None)
        self.assertIsNone(found)
        self.assertIn("no score table at ItemScoreData.lua", left["gear"])

    def test_the_first_slots_that_can_be_played_are_taken_and_the_others_named(self):
        made = [({"name": n, "slot": n, "score": s, "margin": 1., "place": "", "set_slot": False},
                 record(n, "INVTYPE_FEET", {"Armor": 5}, unscored=[]), 8)
                for n, s in (("A", 9.), ("B", 8.), ("C", 7.), ("D", 6.))]
        made[1][1]["effects"] = [dict(text="Use: Summons a cannon.")]
        with mock.patch.object(fg, "SLOTS", 2):
            swaps, left = fg.playable(made, WORN)
        self.assertEqual([s.name for s in swaps], ["A", "C"])
        self.assertEqual(left, {"gear: B": "Gear, B: these trials can't play B (installed score 8.0). Use: Summons a "
                                           "cannon: summoned helper (damage unmeasured)"})

    def test_a_score_against_another_worn_item_is_not_shown_as_todays(self):
        """The export can be newer than the score table, or another one."""
        found = [({"name": "A", "slot": "Feet", "score": 9., "margin": 1., "place": "", "set_slot": False},
                  record("A", "INVTYPE_FEET", {"Armor": 5}), 8)]
        self.assertEqual(len(fg.playable(found, WORN, {8: "Old Boots"})[0]), 1)
        swaps, left = fg.playable(found, WORN, {8: "Older Boots"})
        self.assertEqual(swaps, ())
        self.assertIn("The installed score compares it with Older Boots, and this export wears Old Boots",
                      left["gear: A"])


class Worn(unittest.TestCase):
    """What a swap changes."""

    def test_the_stats_are_the_difference_without_enchants(self):
        worn = [dict(WORN[0], enchant={"Stamina": 7.})]
        found = swapped(record("New", "INVTYPE_FEET", {"Armor": 340., "Strength": 11.}), 8, worn)
        self.assertEqual(found.stats, {"Armor": 40., "Stamina": -9., "Strength": 11.})
        self.assertEqual((found.name, found.worn, found.added, found.removed, found.weapons),
                         ("New", "Old Boots", (), (), None))

    def test_procs_are_taken_off_and_put_on(self):
        found = swapped(record("New", "INVTYPE_WAIST", {}, effects=[dict(text=PROC)]), 6)
        self.assertEqual(found.removed, (BELT.removeprefix("Equip: "),))
        proc, = found.added
        self.assertEqual((proc.damage, proc.chance), (100., .01))

    def test_a_resistance_is_named_because_the_trials_leave_it_out(self):
        found = swapped(record("New", "INVTYPE_WRIST", {"Armor": 200.}), 9)
        self.assertEqual(found.stats, {})
        self.assertEqual(found.left_out, "10 less Nature resistance")

    def test_what_the_trials_cannot_play_is_refused_with_the_reason(self):
        with self.assertRaisesRegex(ValueError, "set you wear"):
            swapped(record("New", "INVTYPE_HEAD", {}), 1, set_slot=True)
        with self.assertRaisesRegex(ValueError, "set you wear"):
            swapped(record("New", "INVTYPE_FEET", {}, set_id=7), 8)
        with self.assertRaisesRegex(ValueError, "Use: Summons a cannon"):
            swapped(record("New", "INVTYPE_FEET", {}, effects=[dict(text="Use: Summons a cannon.")]), 8)
        with self.assertRaisesRegex(ValueError, "Chance on hit: Makes the target dance"):
            swapped(record("New", "INVTYPE_FEET", {}, unscored=["Chance on hit: Makes the target dance."]), 8)
        with self.assertRaisesRegex(ValueError, "Use healing per s"):
            swapped(record("New", "INVTYPE_FEET", {"Use healing per s": 2.}), 8)
        with self.assertRaisesRegex(ValueError, "empty"):
            swapped(record("New", "INVTYPE_NECK", {}), 2)


def pulls():
    """Made-up recorded pulls whose sheets take their hit table from the formula, as a character export's do."""
    return [(w, (replace(sheet, table=ps.formula_table(*(sheet.char[k] for k in ("LEVEL", "HIT", "CRIT", "EXP")))), enc,
                 start)) for w, (sheet, enc, start) in recorded()]


def gear(*swaps, cases=None, runs=4):
    """A Gear of made-up pulls: the context holds no talents, so the saved build is played as it is."""
    model = fpl_build.load_model()
    a = model.ASSUMPTIONS
    ctx = SimpleNamespace(saved={}, per={}, nodes={}, tabs={}, assumptions=a, base=SimpleNamespace(model=model))
    events = object.__new__(fg.Events)
    events.ctx, events.spread, events.sworn_seconds, events.runs, events.mana_value = ctx, False, 4., runs, .5
    events.stamina_hp = te.STAMINA_STEP * a["HP_PER_STA"] * a["KINGS"]
    cases = pulls() if cases is None else cases
    events.bands = {PACK: dict(cases=cases, order=KEY[0], orders=[KEY[0]], reserve=False,
                               weight=sum(w for w, _ in cases))}
    return fg.Gear(events, {}, 1., tuple(swaps))


def made(name="New", **kw):
    row = dict(slot="Feet", name=name, worn="Old Boots", place="", score=12., margin=3., stats={})
    return fg.Swap(**dict(row, **kw))


def value(g, name="New", cases=None):
    """The value of an item on today's pulls, or on others with today's worth of Stamina."""
    today = [fg.play(g, PACK, {PACK: g.cases(PACK)})]
    return fg.joined(name, today if cases is None else [fg.play(g, PACK, {PACK: cases}, today=False)], today)


class Trials(unittest.TestCase):
    def test_an_item_that_changes_nothing_is_worth_nothing(self):
        """The same pulls on the same rolls: the worn item and the new one can't differ. A tie leaves the worn one."""
        found = value(gear(made()))
        self.assertEqual((found.value(), found.pick()), (0., 0))
        lead = found.leads(0)[1]
        self.assertEqual({lead[k] for k in ("worth", "worth_low", "worth_high", "survival", "survival_se", "threat",
                                            "threat_se")}, {0.})

    def test_ten_points_of_stamina_are_worth_ten(self):
        """The unit of the value is the same Stamina put on the worn gear."""
        found = value(gear(made(stats={"Stamina": float(te.STAMINA_STEP)})))
        self.assertAlmostEqual(found.value(), te.STAMINA_STEP, places=6)
        self.assertEqual(found.pick(), 1)

    def test_the_value_is_the_one_the_item_trials_give(self):
        """talent_history.Scorer on the pulls' own rows, as item_events.value calls it."""
        swap = made(stats={"Armor": 400., "Strength": 20.})
        g = gear(swap)
        base, stamina = g.events.run({}), g.events.run({}, stamina=g.events.stamina_hp)
        g.events.swap = swap.stats, swap.added, swap.removed
        metrics = g.events.run({})
        g.events.swap = None
        scorer = te.Scorer(g.events, stamina, g.lam)
        found = value(g)
        self.assertNotAlmostEqual(found.value(), 0)
        self.assertAlmostEqual(found.value(), scorer(metrics, base), places=9)
        per = scorer.bands(metrics, base)[PACK]
        self.assertAlmostEqual(found.leads(1)[0]["threat"], per["threat"] / 100, places=9)

    def test_a_point_of_stamina_keeps_todays_worth(self):
        """At every setting it saves the share of the survival cost that it saves on today's pulls. Harder pulls leave
        that share within the error of the trials, and a value in such a unit would say nothing."""
        swap = made(stats={"Armor": 400., "Strength": 20.})
        g = gear(swap)
        harder = fa.encounters(fa.enemy_damage)(g.cases(PACK), 1.5)
        cost = {}
        for key, stamina in (("worn", 0.), ("stamina", g.events.stamina_hp)):
            cost[key] = te.summary(g.events.run({}, stamina=stamina)[PACK][0], .5)["cost"]
        g.events.bands[PACK]["cases"] = harder
        base = g.events.run({})
        g.events.swap = swap.stats, swap.added, swap.removed
        metrics = g.events.run({})
        g.events.swap = None
        g.events.bands[PACK]["cases"] = pulls()
        kept = cost["stamina"] / cost["worn"]
        unit = [dict(r, cost=[c * kept for c in r["cost"]]) for r in base[PACK][0]]
        scorer = te.Scorer(g.events, {PACK: [unit]}, g.lam)
        self.assertAlmostEqual(value(g, cases=harder).value(), scorer(metrics, base), places=9)

    def test_todays_pulls_measure_the_unit_with_runs_of_its_own(self):
        g = gear(made())

        def runs(**kw):
            with mock.patch.object(ps, "simulate", wraps=ps.simulate) as played, mock.patch.object(fg, "UNIT_RUNS", 6):
                fg.play(g, PACK, {PACK: g.cases(PACK)}, **kw)
            return [call.kwargs["runs"] for call in played.call_args_list]
        n = len(pulls())
        self.assertEqual(runs(), [4] * 2 * n + [6] * 2 * n)
        self.assertEqual(runs(today=False), [4] * 2 * n)

    def test_the_unit_pairs_its_own_two_builds(self):
        """The Stamina build is compared with the worn gear on its own rolls, not with that of the swaps."""
        g = gear(made(stats={"Armor": 400.}))
        with mock.patch.object(fg, "UNIT_RUNS", 6):
            found = value(g)
        g.events.runs = 6
        cost = [te.summary(g.events.run({}, stamina=s)[PACK][0], .5)["cost"] for s in (g.events.stamina_hp, 0.)]
        g.events.runs = 4
        base = g.events.run({})
        g.events.swap = {"Armor": 400.}, (), ()
        metrics = g.events.run({})
        g.events.swap = None
        stamina = [dict(r, cost=[c * cost[0] / cost[1] for c in r["cost"]]) for r in base[PACK][0]]
        self.assertAlmostEqual(found.value(), te.Scorer(g.events, {PACK: [stamina]}, g.lam)(metrics, base), places=9)

    def test_the_draws_have_the_error_of_the_paired_runs(self):
        g = gear(made(stats={"Armor": 400.}), runs=16)
        found = value(g)
        base, metrics = (g.events.run({}) for _ in range(2))
        g.events.swap = {"Armor": 400.}, (), ()
        metrics = g.events.run({})
        g.events.swap = None
        cost = te.summary(base[PACK][0], .5)["cost"]
        se = te.paired_se(metrics[PACK][0], base[PACK][0]) / cost
        self.assertAlmostEqual(found.leads(1)[0]["survival_se"] / se, 1, delta=.2)

    def test_the_interval_holds_the_middle_of_the_draws(self):
        """A ratio of two measured values can be far off in a single draw, which would set a standard deviation."""
        found = value(gear(made(stats={"Armor": 400.}), runs=8))
        lead = found.leads(1)[0]
        drawn = [found.drawn(d).value() for d in range(fp.DRAWS)]
        for end, tail in (("worth_low", lambda x, at: x < at), ("worth_high", lambda x, at: x > at)):
            self.assertEqual(sum(tail(x, lead[end]) for x in drawn), fp.OUTSIDE * fp.DRAWS)
        self.assertTrue(lead["worth_low"] < lead["worth"] < lead["worth_high"])
        against = found.leads(0)[1]
        self.assertEqual((against["worth"], against["worth_low"], against["worth_high"]),
                         (-lead["worth"], -lead["worth_high"], -lead["worth_low"]))

    def test_a_new_weapon_brings_its_damage_speed_and_proc_rates(self):
        sword = record("New", "INVTYPE_WEAPONMAINHAND", {"Spell power": 60.}, weapon=dict(min=60, max=90, speed=2.8))
        swap = swapped(sword, 16)
        self.assertEqual(swap.weapons, (dict(min=36, max=67, speed=2.2), dict(min=60, max=90, speed=2.8)))
        worn = pull_rules.ItemProc("By the minute", ("hit",), .22, damage=40.)
        full = [(w, (replace(sheet, item_procs=(worn, replace(worn, name="By the hit"))), enc, start))
                for w, (sheet, enc, start) in pulls()]
        g = gear(replace(swap, rates={"By the minute": 2.8 / 2.2}), cases=full)
        sheet, enc = full[0][1][0], full[0][1][1]
        g.events.swap, g.events.new = (swap.stats, (), ()), g.swaps[0]
        changed, _ = g.events.build_case(sheet, enc, {})
        self.assertEqual(changed.char["W_SPEED"], 2.8)
        self.assertAlmostEqual(changed.char["SPEED"] / sheet.char["SPEED"], 2.8 / 2.2)
        self.assertAlmostEqual(changed.item_procs[0].chance, .28)
        self.assertEqual(changed.item_procs[1].chance, .22)

    def test_only_procs_that_stay_follow_the_new_weapon(self):
        """Both weapons can have the same effect. The new one's is already at the new speed."""
        def procs(_, speed):
            return [pull_rules.ItemProc(name, ("hit",), .1 * speed) for name in ("Enchant", "The weapon's own")]
        swap = made(weapons=(dict(speed=2.), dict(speed=3.)), removed=("The weapon's own",))
        with mock.patch.object(fg.recorded_sheet, "worn_item_procs", procs):
            rates = fg._rates({}, swap)
        self.assertEqual(list(rates), ["Enchant"])
        self.assertAlmostEqual(rates["Enchant"], 1.5)

    def test_an_unrelated_wake_changes_no_result(self):
        g = gear(made(stats={"Armor": 90., "Strength": 20.}))
        plain = value(g)
        with mock.patch.object(ps, "Pull", Woken):
            woken = value(g)
        self.assertAlmostEqual(woken.value(), plain.value(), places=6)
        for ours, theirs in zip(woken.rows, plain.rows, strict=True):
            for field, was in theirs.items():
                self.assertAlmostEqual(ours[field], was, places=6, msg=field)

    def test_an_unrelated_item_changes_no_result(self):
        alone, beside = value(gear(made())), value(gear(made("Other", stats={"Armor": 90.}), made()))
        self.assertEqual(alone, beside)

    def test_a_result_travels_between_processes(self):
        found = value(gear(made(stats={"Armor": 90.})))
        self.assertEqual(pickle.loads(pickle.dumps(found)), found)


class Sizes(unittest.TestCase):
    """Settings with more enemies: a pull counts among those of its new size, on the order installed for them."""

    def setUp(self):
        full = [(w, (replace(sheet, table=ps.formula_table(*(sheet.char[k] for k in ("LEVEL", "HIT", "CRIT", "EXP")))),
                     enc, start)) for w, (sheet, enc, start) in recorded(6)]
        self.swap = made(stats={"Armor": 400., "Strength": 20.})
        g = gear(self.swap, cases=full[1:4])
        g.events.bands[MANY] = dict(cases=full[4:], order=OTHER[0], orders=[OTHER[0]], reserve=OTHER[1],
                                    weight=sum(w for w, _ in full[4:]))
        w = world(full, names=(PACK, MANY))
        self.w = replace(w, gear=g, bands={
            name: replace(w.bands[name], cases=g.cases(name), key=key) for name, key in ((PACK, KEY), (MANY, OTHER))})

    def played(self, x=None):
        jobs = [ft.Job("gear", name, *(("enemies", x) if x else ())) for name in (PACK, MANY)]
        return [ft.play(self.w, job) for job in jobs]

    def rows(self, cases, key, build=None, stamina=0.):
        """Each pull's row for one order, on the rolls of its place in the band."""
        events = self.w.gear.events
        events.swap = (build.stats, (), ()) if build else None
        try:
            return events.run_order(dict(reserve=key[1]), key[0], [
                (w, events.build_case(sheet, enc, {}, stamina), start) for w, (sheet, enc, start) in cases])
        finally:
            events.swap = None

    def test_the_value_is_that_of_pulls_recorded_with_the_new_size(self):
        """One more enemy makes 3, 4 and 5 of 2, 3 and 4. The last one joins the pulls with five or more."""
        g, a = self.w.gear, self.w.assumption("enemies")
        more = {name: a.apply(g.cases(name), 1.) for name in (PACK, MANY)}
        self.assertEqual([len(enc.mobs) for name in more for _, (_, enc, _) in more[name]], [3, 4, 5, 6, 7])
        made = {}
        for name, build in (("worn", None), ("new", self.swap)):
            small, large = self.rows(more[PACK], KEY, build), self.rows(more[PACK], OTHER, build)
            made[name] = {PACK: [small[:2]], MANY: [large[2:] + self.rows(more[MANY], OTHER, build)]}
        stamina = {}
        for name, key in ((PACK, KEY), (MANY, OTHER)):
            today, with_more = (te.summary(self.rows(g.cases(name), key, stamina=s), .5)["cost"]
                                for s in (0., g.events.stamina_hp))
            stamina[name] = [[dict(r, cost=[c * with_more / today for c in r["cost"]]) for r in made["worn"][name][0]]]
        expected = te.Scorer(g.events, stamina, g.lam)(made["new"], made["worn"])
        self.assertAlmostEqual(fg.joined("New", self.played(1.), self.played()).value(), expected, places=9)

    def test_the_first_pull_of_a_list_takes_no_spell_from_the_others(self):
        """The order for one attacker stuns, which the sheets of larger pulls can't. One enemy fewer makes 2 and 1 of
        3 and 2, and only the second pull plays that order."""
        key, events = (le.with_justice(KEY[0], "first"), KEY[1]), self.w.gear.events
        pulls = events.bands[PACK]["cases"][1::-1]
        single = le.stunning_cases(pulls[1:], STUN)
        events.bands[PACK]["cases"] = pulls
        events.bands[ALONE] = dict(cases=single, order=key[0], orders=[key[0]], reserve=key[1], weight=1.)
        w = replace(self.w, bands={**self.w.bands, PACK: replace(self.w.bands[PACK], cases=pulls),
                                   ALONE: replace(self.w.bands[PACK], cases=single, key=key)})
        fewer = w.assumption("enemies").apply(pulls, -1.)
        self.assertEqual([len(enc.mobs) for _, (_, enc, _) in fewer], [2, 1])
        parts = ft.play(w, ft.Job("gear", PACK, "enemies", -1.))
        self.assertEqual(set(parts), {PACK, ALONE})
        self.assertEqual(parts[PACK]["rows"][fg.WORN][0]["order"], KEY[0])
        found, alone = parts[ALONE]["rows"][fg.WORN][0], self.rows(le.stunning_cases(fewer, STUN), key)[1]
        self.assertEqual(found["order"], key[0])
        self.assertAlmostEqual(found["cost"], sum(alone["cost"]) / len(alone["cost"]))

    def test_between_two_settings_a_size_can_come_or_go(self):
        """Four more enemies leave no pull with two to four."""
        today = self.played()
        few, many = fg.joined("New", today, today), fg.joined("New", self.played(4.), today)
        self.assertEqual([[b["band"] for b in found.bands] for found in (few, many)], [[PACK, MANY], [MANY]])
        for a, b in ((few, many), (many, few)):
            self.assertAlmostEqual(a.between(b, 1e-9).value(), a.value(), places=4)
            self.assertAlmostEqual(a.between(b, 1 - 1e-9).value(), b.value(), places=4)
            half = {b["band"]: b[fg.WORN][0]["weight"] for b in a.between(b, .5).bands}
            whole = sum(b[fg.WORN][0]["weight"] for b in few.bands)
            self.assertAlmostEqual(half[PACK], few.bands[0][fg.WORN][0]["weight"] / 2)
            self.assertAlmostEqual(sum(half.values()), whole)

    def test_the_report_covers_every_size(self):
        with mock.patch.object(fm, "ROUNDS", 1):
            made = fm.report(fm.sweep(self.w, ("gear",), ("enemies",)))
        settings = made["choices"][0]["maps"][0]["settings"]
        self.assertGreater(len(settings), 5)
        flip_report.markdown(json.loads(json.dumps(made, allow_nan=False)))

    def test_the_draws_of_pulls_that_come_together_are_added_up(self):
        """Pulls of two recorded sizes have rolls of their own, so the errors of their means add as independent ones."""
        today, parts = self.played(), self.played(4.)
        found = fg.joined("New", parts, today)
        part = [(p[MANY]["rows"][fg.WORN][0]["weight"], p[MANY]["draws"][fg.WORN][0]["cost"]) for p in parts]
        total = sum(w for w, _ in part)
        for d in range(fp.DRAWS):
            self.assertAlmostEqual(found.draws[0][fg.WORN][0]["cost"][d],
                                   sum(w * draws[d] for w, draws in part) / total)
        self.assertNotEqual(part[0][1], part[1][1])


class Flips(unittest.TestCase):
    def setting(self, x, noise=0.):
        """The new item costs the healer 2% more for every unit past 3 and makes as much threat, so 3 is the flip."""
        def rows(cost):
            return (dict(weight=2., cost=cost, net=100., seconds=10., danger=.5, dealt=100., taken=50., order=("a",)),)

        def errors(i):
            return (dict({k: [0.] * fp.DRAWS for k in fg.DRAWN}, cost=[noise * e for e in fp._normal(f"{i}")]),)
        builds = dict(worn=rows(1.), today=rows(1.), stamina=rows(.9), new=rows(1. + .02 * (x - 3)))
        return fp.Setting(x, x, fg.Value((dict(band=PACK, **builds),), ({k: errors(k) for k in builds},), 1., 8))

    def test_a_known_flip_is_found_with_its_reason(self):
        for noise in (0., .002):
            settings = [self.setting(x, noise) for x in (1., 2., 4., 5.)]
            found, = fp.flips(settings, 1)
            self.assertAlmostEqual(found.value, 3., places=3)
            self.assertEqual((found.up, found.to, found.why), (True, 0, fg.WORTH))
            self.assertLessEqual(found.low, 3.)
            self.assertGreaterEqual(found.high, 3.)
            self.assertEqual(found.high - found.low > .01, noise > 0)

    def test_both_builds_are_shown_with_their_rates(self):
        worn, new = self.setting(1.).result.rows
        self.assertEqual((worn["survival"], worn["value"], worn["dps"], worn["worth"]), (1., 10., 10., 0.))
        self.assertAlmostEqual(new["survival"], .96)
        self.assertGreater(new["worth"], 0)
        self.assertEqual(self.setting(1.).result.reasons(), [fg.WORTH, None])
        self.assertEqual(self.setting(4.).result.reasons(), [None, fg.WORTH])


class Swept(unittest.TestCase):
    """The gear choice among the others, from the sweep to the reports."""

    @classmethod
    def setUpClass(cls):
        cls.swaps = (made("Boots of Armor", stats={"Armor": 400.}, left_out="10 less Nature resistance"),
                     made("Bracers of Strength", slot="Wrists", worn="Old Bracers", stats={"Strength": 30.}))
        cls.world = replace(world(pulls()), gear=gear(*cls.swaps), gaps={"gear: Odd Ring": "Odd Ring: no rule"},
                            level=54)
        cls.played = []
        real = ft.play

        def play(w, job):
            cls.played.append(job)
            return real(w, job)
        with mock.patch.object(ft, "play", play), mock.patch.object(fm, "ROUNDS", 0):
            cls.sweep = fm.sweep(cls.world, ("gear",), ("damage", "healer"))
        cls.report = json.loads(json.dumps(fm.report(cls.sweep)))

    def test_each_item_is_a_choice_against_the_worn_one(self):
        """The installed scores put the new item first."""
        found = [c for c in ft.choices(self.world) if c.kind == "gear"]
        self.assertEqual([(c.title, c.options, c.installed, c.bands) for c in found],
                         [("Gear, Feet", ("Old Boots", "Boots of Armor"), 1, (PACK,)),
                          ("Gear, Wrists", ("Old Bracers", "Bracers of Strength"), 1, (PACK,))])
        self.assertEqual(len({c.key for c in found}), 2)
        self.assertNotIn("gear", {c.kind for c in ft.choices(world())})

    def test_today_is_the_value_of_the_item_trials(self):
        for c, swap in zip(self.sweep.choices, self.swaps, strict=True):
            self.assertEqual(self.sweep.today(c), value(self.world.gear, swap.name))

    def test_the_items_share_their_trials(self):
        """One job for each pull size and setting, whatever the number of items."""
        self.assertEqual(len(self.played), len(set(self.played)))
        self.assertEqual({job.x for job in self.played if job.assumption == "damage"}, {.4, .7, 1.5, 2.5})
        self.assertEqual(ft.work(self.world, ft.Job("gear", PACK)) / ft.work(self.world, ft.Job("aura", PACK)),
                         ((1 + 2) * fg.RUNS + 2 * fg.UNIT_RUNS) / (2 * ft.auras.BLOCK_RUNS))

    def test_a_setting_changes_the_pulls_the_item_is_played_on(self):
        damage = ft.play(self.world, ft.Job("gear", PACK, "damage", 2.5))
        cases = self.world.assumption("damage").apply(self.world.gear.cases(PACK), 2.5)
        self.assertEqual(damage, fg.play(self.world.gear, PACK, {PACK: cases}, today=False))
        c = self.sweep.choices[0]
        a = self.world.assumption("damage")
        settings, _ = self.sweep.settings(c, a)
        today = ft.play(self.world, ft.Job("gear", PACK))
        self.assertEqual(settings[-1].result, fg.joined(c.swap.name, [damage], [today]))

    def test_there_is_no_value_without_a_healer(self):
        """The value counts what a pull costs the healer. The other settings of the healer's situation are played."""
        self.assertEqual({job.x for job in self.played if job.assumption == "healer"}, {"left alone", "attacked"})
        for c in self.report["choices"]:
            self.assertEqual([s["name"] for m in c["maps"] if m["assumption"] == "healer" for s in m["settings"]],
                             ["recorded", "left alone", "attacked"])

    def test_the_report_holds_the_installed_score_beside_the_measured_one(self):
        first = self.report["choices"][0]
        self.assertEqual(first["swap"], dict(place="", score=12., margin=3., left_out="10 less Nature resistance"))
        lead, _ = first["leads"] if first["picked"] else first["leads"][::-1]
        self.assertLess(lead["worth_low"], lead["worth"])
        self.assertEqual([r["worth"] for r in first["rows"]][0], 0.)
        self.assertEqual(self.report["pulls"], {PACK: [3, 3]})

    def test_both_readable_reports_give_the_value_in_stamina(self):
        for text in (flip_report.markdown(self.report), flip_page.page(self.report)):
            for words in ("Boots of Armor", "Old Boots", "points of Stamina", "10 less Nature resistance",
                          "Odd Ring: no rule", f"3 with {PACK}"):
                self.assertIn(words, text)


class Words(unittest.TestCase):
    LEAD = dict(worth=19.3, worth_low=15., worth_high=33.2, survival=.05, survival_se=.01, effect_se=0., threat=.03,
                threat_se=.002, damage=.01)

    def choice(self, picked=1, sure=1.):
        leads, reasons = [None, None], [None, None]
        leads[1 - picked], reasons[1 - picked] = self.LEAD, fg.WORTH
        return dict(kind="gear", title="Feet", options=["Old Boots", "New Boots"], installed=1, picked=picked,
                    sure=sure, held=False, leads=leads, reasons=reasons, runs=8, bands=[PACK],
                    swap=dict(place="Scholomance", score=18.2, margin=8.3, left_out=""))

    def test_the_headline_compares_the_trials_with_the_installed_score(self):
        self.assertEqual(flip_report.headline(self.choice()),
                         "New Boots (Scholomance) wins today, as in the installed scores, by 19.3 points of Stamina "
                         "over Old Boots (random rolls: 15.0 to 33.2). The installed score of New Boots is 18.2 with a "
                         "margin of 8.3.")

    def test_a_worn_item_that_wins_is_not_the_installed_advice(self):
        text = flip_report.headline(self.choice(0))
        self.assertIn("Old Boots wins today by 19.3 points of Stamina over New Boots (random rolls: 15.0 to 33.2). The "
                      "installed scores put New Boots (Scholomance) first.", text)

    def test_a_lead_within_its_error_is_called_that(self):
        self.assertIn("In 12% of the redrawn rolls the other item wins, so these trials don't tell the "
                      "two apart.", flip_report.headline(self.choice(sure=.88)))
        self.assertNotIn("apart", flip_report.headline(self.choice()))

    def test_what_the_trials_leave_out_is_named(self):
        made = self.choice()
        made["swap"]["left_out"] = "10 less Nature resistance"
        self.assertIn("New Boots has 10 less Nature resistance, which the trials don't play.",
                      flip_report.headline(made))

    def test_a_flip_names_the_item_that_wins(self):
        a = dict(title="Kill time", unit="seconds", digits=1, suffix=" s", names=None)
        found = dict(value=40., low=30., high=50., up=True, to=0, why=fg.WORTH, reach="inside")
        m = dict(today=20., settings=[dict(value=v) for v in (9., 90.)])
        self.assertEqual(flip_report.flip_text(found, self.choice(), a, m),
                         "above 40.0 s (random rolls: 30.0 s to 50.0 s) Old Boots wins: the trials value it "
                         "higher")


if __name__ == "__main__":
    unittest.main()
