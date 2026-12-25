"""One pair of trinkets for a whole run (model/run_trinkets.py): the pair over the mix of pulls, the third trinket for a
long cooldown, and that every pull size's set then holds the pair. The values are made up."""
import unittest

from test_encounter_scores import item, measured_items
from test_model_modes import inputs_file, m
from model import run_trinkets
from model.encounter_scores import score_profile
from pipeline import inventory_verdicts, item_score_report
from pipeline import score_tables as scores

ONE, MANY = "1 attacker", "5+ attackers"


def trinket(item_id, name, slot=None, **more):
    stats = more.pop("stats", {})
    return dict(item(name, "INVTYPE_TRINKET", slot, item_id=item_id, **stats), link=f"item:{item_id}", **more)


class RunTrinkets(unittest.TestCase):
    """The Cloud heals 10,000 a use: with a 10 min cooldown the scores count 0.155 uses on a pull of 5 or more, worth 15.5
    Stamina at the test's rate of 0.01 a point, and none on one enemy."""

    def setUp(self):
        self.mark = trinket(501, "Mark", 13, stats=dict(Stamina=12))
        self.jewel = trinket(502, "Jewel", 14, stats=dict(Stamina=6))
        self.cloud = trinket(503, "Cloud", use_effect=dict(heal=10000, cooldown_s=600))
        self.extra = []

    def settle(self, weights=None, measured=(True, True)):
        profiles = []
        for (label, band, mobs), trials in zip(((ONE, "1", 1), (MANY, "5+", 4)), measured):
            data = inputs_file()
            if trials:
                measured_items(data)
            data["items"]["slots"]["INVTYPE_TRINKET"] = [13, 14]
            data["items"].update(equipped=[self.mark, self.jewel], bags=[self.cloud, *self.extra], bank=[])
            gear = score_profile(m, dict(data, _run_trinkets=True), {"USE_BAND": band, "N_MOBS": mobs}, [(.8, 30)],
                                 sets_only=True)
            profiles.append(dict(label=label, samples=1, gear=gear))
        before = [p["gear"]["objectives"]["balanced"]["slots"] for p in profiles]
        plan = scores.settle_trinkets(profiles, {ONE: 1, MANY: 1} if weights is None else weights)
        for p in profiles:
            self.assertNotIn("run", p["gear"])
        return plan, profiles, before

    def swaps(self, profiles, goal="balanced"):
        return [[line.split(" (")[0] for line in p["gear"]["objectives"][goal]["lines"] if " -> " in line]
                for p in profiles]

    def test_every_pull_size_gets_the_pair_for_the_run_and_the_third_trinket(self):
        plan, profiles, before = self.settle()
        # Alone, one enemy keeps the worn pair and only the large pulls ask for the Cloud.
        self.assertEqual(before, [[], [14]])
        self.assertEqual(self.swaps(profiles), [["trinket 14: Jewel -> Cloud"]] * 2)
        best = plan["balanced"]
        self.assertEqual({x["name"] for x in best["wear"]}, {"Mark", "Cloud"})
        self.assertEqual((best["use"], best["fill"]), (dict(item=503, name="Cloud"), dict(item=502, name="Jewel")))
        # The Jewel's 6 Stamina for 78% of the time; the Cloud gives nothing while it cools.
        self.assertEqual((best["seconds"], best["gain"]), (600, 4.68))
        text = "\n".join(item_score_report._trinket_lines(dict(run_trinkets=plan)))
        self.assertIn("Balanced: Mark and Cloud. Wear Jewel while Cloud cools down (+4.7 Stamina", text)

    def test_the_mix_of_pulls_decides(self):
        # The Cloud is worth 15.5 on one pull in 40, less than the Jewel gives on all of them, exchange or not.
        plan, profiles, _ = self.settle({ONE: 39, MANY: 1})
        self.assertEqual({x["name"] for x in plan["balanced"]["wear"]}, {"Mark", "Jewel"})
        self.assertNotIn("fill", plan["balanced"])
        self.assertEqual(self.swaps(profiles), [[], []])

    def test_no_exchange_for_a_short_cooldown_or_a_small_gain(self):
        self.cloud["use_effect"]["cooldown_s"] = 599
        self.assertNotIn("fill", self.settle()[0]["balanced"])
        self.cloud["use_effect"]["cooldown_s"] = 600
        self.jewel["stats"]["Stamina"] = 1.2                    # 78% of it is under 1 Stamina
        self.assertNotIn("fill", self.settle()[0]["balanced"])

    def test_the_third_trinkets_own_long_use_is_not_counted(self):
        self.extra = [trinket(504, "Second Cloud", use_effect=dict(heal=9000, cooldown_s=900))]
        self.assertEqual(self.settle()[0]["balanced"]["fill"]["name"], "Jewel")

    def test_only_goals_in_stamina_get_an_exchange(self):
        self.mark["stats"] = {"Spell power": 12}
        self.jewel["stats"] = {"Spell power": 6}
        plan, profiles, _ = self.settle()
        self.assertEqual({x["name"] for x in plan["threat"]["wear"]}, {"Mark", "Jewel"})
        self.assertNotIn("fill", plan["threat"])
        self.assertEqual(self.swaps(profiles, "threat"), [[], []])

    def test_sets_in_different_units_stay_as_they_are(self):
        plan, profiles, before = self.settle(measured=(True, False))
        self.assertEqual(plan, {})
        self.assertEqual([p["gear"]["objectives"]["balanced"]["slots"] for p in profiles], before)

    def test_the_rest_of_the_set_is_still_chosen_for_each_pull_size(self):
        cape = dict(item("Cape", "INVTYPE_CLOAK", item_id=600, Stamina=3), link="item:600")
        self.extra = [cape]
        _, profiles, _ = self.settle()
        for lines in self.swaps(profiles):
            self.assertEqual(sorted(line.split(" -> ")[1] for line in lines), ["Cape", "Cloud"])

    def test_the_verdicts_keep_all_three(self):
        plan, profiles, _ = self.settle()
        cache = dict(profiles=[], equipped={}, run_trinkets=plan, loadouts=scores.selected_loadouts(profiles))
        cache["items"] = {name: dict(scores={1: dict(delta=-5, slot=13)}) for name in "ab"}
        self.assertEqual(inventory_verdicts.verdict(self.cloud, cache, "a"),
                         ("Wear", "one of the two trinkets for a whole run"))
        self.assertEqual(inventory_verdicts.verdict(self.jewel, cache, "b"),
                         ("Keep", "wear it while Cloud cools down"))
        # The totals of a set say nothing about the third trinket, which the set does not hold.
        self.assertNotIn(scores.item_key("item:502"), cache["loadouts"])
        cache["run_trinkets"] = dict(survival=plan["balanced"])
        self.assertEqual(inventory_verdicts.verdict(self.jewel, cache, "b"),
                         ("Keep", "wear it while Cloud cools down"))

    def test_the_time_covered_follows_the_cooldown(self):
        self.assertEqual([run_trinkets.cover(s) for s in (300, 600, 900, 1800, 3600)], [0, .78, .85, .91, .91])
        self.assertAlmostEqual(run_trinkets.cover(750), .815)


if __name__ == "__main__":
    unittest.main()
