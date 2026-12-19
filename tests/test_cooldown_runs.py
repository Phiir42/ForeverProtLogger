import itertools
import os
import random
import tempfile
import unittest

from pipeline import cooldown_runs as cr

ME = "Player-1-00000001"
BOSS = "Creature-0-1-109-7-5710-0000000001"
ADD = "Creature-0-1-109-7-5226-0000000002"
FAR = "Creature-0-1-109-7-5226-0000000003"
LATER = "Creature-0-1-109-7-5226-0000000004"
OTHER_VISIT = "Creature-0-1-109-8-5226-0000000005"
FRIEND = "Player-1-00000002"


def stamp(t):
    m, s = divmod(t, 60)
    return f"12/19/2026 00:{int(m):02d}:{s:06.3f}-5"


def info(guid, x, y, hp=100, top=100):
    return f"{guid},0000000000000000,{hp},{top},0,0,0,0,0,0,0,0,0,0,{x},{y},0,0.0,50"


def hit_me(t, guid, x, amount=100, hp=100):
    return (f"{stamp(t)}  SWING_DAMAGE,{guid},\"Enemy\",0xa48,0x0,{ME},\"Phiir-Realm\",0x511,0x0,"
            f"{info(guid, x, 0.0, hp)},{amount},{amount},-1,1,0,0,0,nil,nil,nil")


def i_hit(t, guid, amount=200, me_x=0.0):
    return (f"{stamp(t)}  SWING_DAMAGE,{ME},\"Phiir-Realm\",0x511,0x0,{guid},\"Enemy\",0xa48,0x0,"
            f"{info(ME, me_x, 0.0)},{amount},{amount},-1,1,0,0,0,nil,nil,nil")


def died(t, guid):
    return f"{stamp(t)}  UNIT_DIED,0000000000000000,nil,0x0,0x0,{guid},\"Enemy\",0x10a48,0x0"


def zone(t, map_id=109, name="The Temple of Atal'Hakkar"):
    return f"{stamp(t)}  ZONE_CHANGE,{map_id},\"{name}\",1"


def aura(t):
    """An event between two friendly players that has nothing to do with any fight."""
    return (f"{stamp(t)}  SPELL_AURA_APPLIED,{FRIEND},\"Friend-Realm\",0x512,0x0,{ME},\"Phiir-Realm\",0x511,0x0,"
            "1243,\"Power Word: Fortitude\",0x2,BUFF")


def fight_lines():
    """Two pulls in one visit: a boss with an add standing next to you, an add 9 yd away, and a later pack."""
    out = [zone(0.0)]
    for k in range(13):
        t = 1.0 + k
        out.append(hit_me(t, BOSS, 2.0, hp=100 - 7 * k))
        out.append(hit_me(t + 0.1, ADD, 3.0, hp=100 - 5 * k))
        out.append(hit_me(t + 0.2, FAR, 9.0))
        out.append(i_hit(t + 0.3, BOSS))
    out += [died(14.5, ADD), died(14.6, FAR), died(15.0, BOSS)]
    for k in range(10):
        out.append(hit_me(60.0 + k, LATER, 1.0, hp=100 - 10 * k))
        out.append(i_hit(60.3 + k, LATER))
    out.append(died(70.0, LATER))
    return out


def write(lines):
    fh = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8")
    fh.write("\n".join(lines) + "\n")
    fh.close()
    return fh.name


class ReadTest(unittest.TestCase):
    def runs(self, lines, bosses=frozenset({5710})):
        path = write(lines)
        try:
            return cr.read_log(path, "Phiir", bosses)
        finally:
            os.unlink(path)

    def test_pulls_bosses_and_deaths(self):
        runs = self.runs(fight_lines())
        self.assertEqual(len(runs), 1)
        pulls = runs[0].pulls
        self.assertEqual(len(pulls), 2)
        self.assertEqual(pulls[0].boss, "Enemy")
        self.assertIsNone(pulls[1].boss)
        self.assertEqual(set(pulls[0].enemies), {BOSS, ADD, FAR})
        self.assertEqual(runs[0].units[BOSS].died, 15.0)
        self.assertEqual(len(runs[0].me.to_me), 49)

    def test_outside_instances_nothing_is_read(self):
        lines = fight_lines()
        lines[0] = zone(0.0, 1, "Durotar")
        self.assertEqual(self.runs(lines), [])

    def test_new_instance_starts_a_new_run(self):
        lines = fight_lines() + [hit_me(100.0, OTHER_VISIT, 1.0), died(101.0, OTHER_VISIT)]
        runs = self.runs(lines)
        self.assertEqual([len(r.pulls) for r in runs], [2, 1])

    def test_area_ticks_reach_and_death(self):
        run = self.runs(fight_lines())[0]
        pull = run.pulls[0]
        got = cr.area_ticks(cr.CLOUD, run, pull, 1.3, (0.0, 0.0))
        # The add dies at 14.5: ticks at 3.3 ... 13.3 land (6); the boss lives to 15.0 (6 ticks to 13.3); the add
        # 9 yd away is out of reach.
        self.assertEqual(got, {ADD: 6, BOSS: 6})

    def test_an_unrelated_event_changes_nothing(self):
        base = self.runs(fight_lines())
        extra = fight_lines()
        extra.insert(5, aura(2.05))
        extra.insert(40, aura(30.0))
        with_aura = self.runs(extra)
        for name in ("cloud", "target", "defensive"):
            a = [s for r in base for s in cr.steps(r, cr.SHAPES[name])]
            b = [s for r in with_aura for s in cr.steps(r, cr.SHAPES[name])]
            self.assertEqual(a, b, name)

    def test_the_estimate_uses_only_what_happened_before(self):
        lines = fight_lines()
        run = self.runs(lines)[0]
        cut = [ln for ln in lines if cr_time(ln) <= 5.0]
        early = self.runs(cut)[0]
        for name in ("cloud", "target", "defensive"):
            shape = cr.SHAPES[name]
            self.assertEqual(cr.estimate(shape, run, run.pulls[0], 5.0),
                             cr.estimate(shape, early, early.pulls[0], 5.0), name)

    def test_report_from_the_command_line(self):
        path = write(fight_lines())
        out = path + ".md"
        try:
            cr.main([path, "--min-pulls", "1", "--out", out])
            with open(out, encoding="utf-8") as fh:
                text = fh.read()
        finally:
            os.unlink(path)
            if os.path.exists(out):
                os.unlink(out)
        self.assertIn("1 dungeon runs, 2 pulls", text)
        self.assertIn("| hindsight |", text)

    def test_table_gives_uses_per_pull_by_band(self):
        runs = self.runs(fight_lines())
        got = cr.table(runs, ["cloud"])["cloud"]
        self.assertEqual((got["kind"], got["cooldown_s"]), ("area", 600.0))
        self.assertEqual(set(got["rates"]), set(cr.BANDS))
        # One visit: the boss pull and the single pull; the policy, fitted on no other visit, uses the cloud once.
        self.assertEqual(sum(v or 0 for v in got["rates"].values()), 1.0)

    def test_defensive_counts_damage_in_its_window(self):
        run = self.runs(fight_lines())[0]
        dmg, surv = cr.realized(cr.SHAPES["defensive"], run, run.pulls[0], 1.0)
        taken = sum(x for t, x in run.me.to_me if 1.0 <= t <= 21.0)
        self.assertEqual(dmg, 0.0)
        self.assertAlmostEqual(surv, 0.2 * taken)


def full_lines():
    """One enemy that hits you 100 and a friend 50 a second for 10 s while you hit it 200 a second; your health
    falls 100 a hit from 1,000 and the enemy dies at 11 s."""
    out = [zone(0.0)]
    for k in range(10):
        t = 1.0 + k
        out.append(hit_me(t, LATER, 1.0, hp=100 - 9 * k))
        out.append(f"{stamp(t + 0.1)}  SWING_DAMAGE,{LATER},\"Enemy\",0xa48,0x0,{FRIEND},\"Friend-Realm\",0x512,0x0,"
                   f"{info(LATER, 1.0, 0.0)},50,50,-1,1,0,0,0,nil,nil,nil")
        out.append(f"{stamp(t + 0.2)}  SWING_DAMAGE,{ME},\"Phiir-Realm\",0x511,0x0,{LATER},\"Enemy\",0xa48,0x0,"
                   f"{info(ME, 0.0, 0.0, hp=1000 - 100 * (k + 1), top=1000)},200,200,-1,1,0,0,0,nil,nil,nil")
    out.append(died(11.0, LATER))
    return out


class FullCostTest(unittest.TestCase):
    """The owner's survival cost of one use (cooldown_runs.full), against the parts worked by hand."""

    def setUp(self):
        path = write(full_lines())
        self.addCleanup(os.unlink, path)
        (self.run,) = cr.read_log(path, "Phiir", frozenset())
        self.pull = self.run.pulls[0]

    def test_target_use_saves_healer_group_and_lowest_health(self):
        from pipeline import survival_cost as sc
        shape = cr.SHAPES["target"]
        dmg, mine = cr.realized(shape, self.run, self.pull, 1.2)
        # Ticks at 3.2 ... 9.2 land before the death at 11 s (4 x 140); the group dealt 2,000 over its last 10 s,
        # so the enemy dies 560 / 200 = 2.8 s sooner.
        self.assertEqual(dmg, 560)
        gained = 560 / (2000 / 10)
        total, healer, group, lowest = cr.full(shape, self.run, self.pull, 1.2, mine)
        self.assertAlmostEqual(healer, sc.TAKEN_RATE * mine / 1000)
        self.assertAlmostEqual(group, sc.TAKEN_RATE * gained * (500 / 10) / 1000)
        # The hits at 9 and 10 s (inside the last 2.8 s) no longer land: the health samples at 9.2 and 10.2 s rise
        # from 0.1 and 0.0 to 0.2, level with the sample at 8.2 s, so your lowest share rises by 0.2.
        self.assertAlmostEqual(lowest, sc.LOWEST_RATE * 0.2)
        self.assertAlmostEqual(total, healer + group + lowest)

    def test_defensive_use_and_scores(self):
        from pipeline import survival_cost as sc
        shape = cr.SHAPES["defensive"]
        total, healer, group, lowest = cr.full(shape, self.run, self.pull, 1.0, 0.2 * 1000)
        self.assertEqual(group, 0.0)
        self.assertAlmostEqual(lowest, sc.LOWEST_RATE * 0.2 * 1000 / 1000)
        step = cr.steps(self.run, shape)[0]
        self.assertAlmostEqual(cr.score_full(step), step[6] + cr.DAMAGE_WEIGHT * step[4] * sc.TAKEN_RATE / 1000)

    def test_no_maximum_health_gives_no_full_cost(self):
        self.run.me.tops = cr.Track()
        self.assertIsNone(cr.full(cr.SHAPES["target"], self.run, self.pull, 1.2, 10.0))
        self.assertEqual(cr.score_full(cr.steps(self.run, cr.SHAPES["target"])[0]), 0.0)

    def test_agreement_reports_both_scores(self):
        got = cr.agreement([self.run], cr.SHAPES["target"])
        self.assertEqual(got["runs"], 1)
        full = got["plans"]["hindsight, full score"]["full"]
        for plan in got["plans"].values():
            self.assertLessEqual(plan["full"], full + 1e-12)


def cr_time(line):
    clock = line.split()[1].split("-")[0]
    _, m, s = clock.split(":")
    return int(m) * 60 + float(s)


def point(t, value, boss=False, est=1.0):
    return (t, 0, boss, est, value, value)


class PolicyTest(unittest.TestCase):
    def test_hindsight_matches_brute_force(self):
        rng = random.Random(4)
        for _ in range(40):
            points = sorted(point(rng.uniform(0, 100), rng.uniform(0, 10)) for _ in range(9))
            cd = rng.choice((5.0, 20.0, 40.0))
            best = 0.0
            for n in range(len(points) + 1):
                for pick in itertools.combinations(points, n):
                    if all(b[0] - a[0] >= cd for a, b in zip(pick, pick[1:])):
                        best = max(best, sum(cr.score(p) for p in pick))
            got = cr.hindsight(points, cd)
            self.assertAlmostEqual(sum(cr.score(p) for p in got), best)
            self.assertTrue(all(b[0] - a[0] >= cd for a, b in zip(got, got[1:])))

    def test_play_waits_for_the_cooldown_and_the_rule(self):
        points = [point(0, 1), point(5, 9, boss=True), point(12, 1, boss=True), point(30, 1)]
        self.assertEqual([p[0] for p in cr.play(points, 10, cr.cooldown_rule)], [0, 12, 30])
        self.assertEqual([p[0] for p in cr.play(points, 10, cr.boss_rule)], [5])

    def test_nobody_beats_hindsight(self):
        rng = random.Random(9)
        points = sorted(point(rng.uniform(0, 600), rng.uniform(0, 10), rng.random() < 0.2, rng.uniform(0, 3000))
                        for _ in range(200))
        best = sum(cr.score(p) for p in cr.hindsight(points, 120))
        for rule in (cr.boss_rule, cr.cooldown_rule, cr.threshold_rule(1000, 0)):
            self.assertLessEqual(sum(cr.score(p) for p in cr.play(points, 120, rule)), best + 1e-9)


if __name__ == "__main__":
    unittest.main()
