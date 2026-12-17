import unittest

from test_encounter_scores import item, score_profile
from test_model_modes import inputs_file, m
from model import item_lines
from model import rotation_calibration
from test_parse_combatlog import LogTest, MINI_LOG
from pipeline.score_tables import encounter_inputs
from pipeline import fpl_common


class EyeTargets(LogTest):
    def test_mixed_targets(self):
        lines = list(MINI_LOG)
        idx = next(i for i, line in enumerate(lines) if "  SWING_DAMAGE," in line)
        fields = lines[idx].split(",")
        fields[1:5], fields[5:9] = fields[5:9], fields[1:5]
        swing = ",".join(fields)
        lines[idx+1:idx+1] = [swing, swing.replace("-258972-", "-6243-"),
                              swing.replace("Twilight Commander Zarmok", "Test Murloc")]
        _, pulls = self.parse(lines)
        self.assertEqual(pulls[0]["eye_hits"], dict(total=3, murloc=2))
        group = [(dict(start_mana=1., length=20), pulls[0])]
        self.assertAlmostEqual(encounter_inputs(group, fpl_common.load_constants())[0]["MURLOC_SHARE"], 2/3)


class Eye(unittest.TestCase):
    def setUp(self):
        self.data = inputs_file()
        self.eye = item("Cursed Murloc Eye", "INVTYPE_TRINKET", item_id=273840, unscored=[item_lines.EYE_LINE])
        self.old = item("Plain", "INVTYPE_TRINKET", 13, item_id=222)
        inventory = self.data["items"]
        inventory["slots"]["INVTYPE_TRINKET"] = [13]
        inventory.update(equipped=[self.old], bags=[self.eye])

    def test_hit_mix_and_removal(self):
        def score(share):
            return score_profile(m, self.data, dict(MURLOC_SHARE=share), [(1., 30)])

        regular, mixed, all_murloc = [score(s)["rows"][0] for s in (0, .25, 1)]
        self.assertGreater(regular["delta"], 0)
        self.assertAlmostEqual(mixed["delta"], 1.75 * regular["delta"])
        self.assertAlmostEqual(all_murloc["delta"], 4 * regular["delta"])
        self.assertIn("25%", mixed["caveats"][0])
        self.data["items"].update(equipped=[dict(self.eye, slot=13)], bags=[dict(self.old, slot=None)])
        reverse = score(1)
        self.assertGreater(reverse["worn"][13]["value"], 0)
        self.assertAlmostEqual(reverse["worn"][13]["value"], -reverse["rows"][0]["delta"])

    def test_unknown_text_stays_unscored(self):
        self.eye["unscored"] = [item_lines.EYE_LINE.replace("2 Shadow", "3 Shadow")]
        row, = score_profile(m, self.data, {}, [])["rows"]
        self.assertEqual(row["delta"], 0)
        self.assertIn("Unrecognized effect", row["caveats"][0])

    def test_landed_attacks_and_each_ground_target(self):
        def run(**kw):
            return m.model(a=dict(m.ASSUMPTIONS, CURSED_EYE=1), MANA_LIMITED=False,
                           N_MOBS=6, CONS_UPTIME=.5, **kw)

        self.assertEqual(run(OWN_MISS=100, CONS_MISS=100, JUDGE_MISS=100)["dmg"]["cursed_eye"], 0)
        r = run(OWN_MISS=100, CONS_MISS=25, JUDGE_MISS=100)
        self.assertAlmostEqual(r["dmg"]["cursed_eye"], 6 * .5 * .75 * 2)
        self.assertAlmostEqual(r["parts"]["cursed_eye"], r["dmg"]["cursed_eye"] * (1 + m.ASSUMPTIONS["RF_ALL"]))

    def test_rotation_counts_melee_once_and_spells_per_action(self):
        def run(delta):
            return rotation_calibration.calibrate(m, self.data, dict(N_MOBS=2, MURLOC_SHARE=1,
                                                  rotation_delta=delta, CONS_MISS=0), {})
        before, _, original = run({})
        after, actions, ev = run({"Cursed Murloc Eye": 1})
        t = 8 * (1 + m.ASSUMPTIONS["RF_ALL"])
        self.assertAlmostEqual(after["base_threat_per_second"] - before["base_threat_per_second"],
                               t * ev["swings"] * ev["landing"])
        self.assertAlmostEqual(after["consecration_threat_per_tick"] - before["consecration_threat_per_tick"], 2*t)
        self.assertAlmostEqual(actions["Judgement"][0] - original["incoming"]["judgement_per_cast"],
                               t * ev["judge_landing"])
