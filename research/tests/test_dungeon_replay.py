"""The offline viewer uses pull IDs from the log, and pairs alternatives only within a run and band."""
from datetime import datetime, timedelta
import json
from types import SimpleNamespace
import unittest

import checkout_paths  # noqa: F401
from research import dungeon_replay as viewer


START = "2026-12-19T01:01:02.000"


def run():
    pattern = dict(kind="idle", yours=None, advice="Seal of Fury", band="5+ attackers", instances=2, pulls=1,
                   run={"effect": {"threat": -45}}, verdict="better as you played")
    change = dict(n=2, instances=[dict(t=3, mana=None), dict(t=1, mana=0)], effect={"threat": 5},
                  trials=[{"threat": 2}, {"threat": 8}])
    pull = dict(index=55, seconds=10, start=START, level=54, mobs=8, band=pattern["band"], mana_start=None,
                patterns={"idle|None|Seal of Fury": change}, log="private", casts={}, log_values={},
                advice={}, replay={})
    return dict(format=3, level=54, session="session", zone="Temple", pulls=[pull], patterns=[pattern])


class Viewer(unittest.TestCase):
    def test_party_rows_require_the_same_pull_and_keep_only_anonymous_readings(self):
        p = viewer.prepare(run())["pulls"][0]
        member = dict(label="You", guid="private", low=0, died=True)
        data = dict(index=55, start=START, observed=dict(members=[member], source="private", deaths=1,
                                                        healer_recovered=25, healer_spent=40, seconds=2.5),
                    warnings=["Missing health"], model=None, replay=None, alternative=None, path="private")
        other = dict(p, index=56)
        viewer.attach_party([p, other], [dict(data, start="2026-12-19T01:02:00"), data])
        self.assertEqual(p["party"]["observed"]["members"], [dict(label="You", low=0, died=True)])
        self.assertEqual(p["party"]["observed"]["healer_recovered"], 25)
        self.assertEqual(p["party"]["observed"]["healer_spent"], 40)
        self.assertEqual(p["party"]["observed"]["seconds"], 2.5)
        self.assertNotIn("private", json.dumps(p["party"]))
        self.assertIsNone(other["party"])
        for rows in ([], [dict(data, index=1)], [data, data]):
            with self.subTest(n=len(rows)), self.assertRaisesRegex(ValueError, "party"):
                viewer.attach_party([p], rows)

    def test_decision_time_and_band_are_independent_of_row_order(self):
        doc = run()
        doc["patterns"].insert(0, dict(doc["patterns"][0], band="Single boss", run={}))
        p = viewer.prepare(doc)["pulls"][0]
        self.assertEqual(p["index"], 55)
        self.assertEqual([x["mana"] for x in p["moments"]], [0, None])
        self.assertEqual([x["choice"] for x in p["moments"]], [0, 0])
        choice = p["choices"][0]
        self.assertEqual(choice["count"], 2)
        self.assertEqual(choice["effect"]["threat"], 5)
        self.assertAlmostEqual(choice["noise"]["threat"], 6)
        self.assertEqual(choice["summary"], 1)

    def test_no_action_no_trial_and_unknown_readings(self):
        doc = run()
        entry = next(iter(doc["pulls"][0]["patterns"].values()))
        entry["trials"] = [{"lowest": None, "threat": 0}]
        self.assertIsNone(viewer.prepare(doc)["pulls"][0]["choices"][0]["noise"]["threat"])
        doc["pulls"][0]["patterns"] = {}
        self.assertEqual(viewer.prepare(doc)["pulls"][0]["moments"], [])
        doc["pulls"] = []
        with self.assertRaises(ValueError):
            viewer.prepare(doc)

    def test_export_omits_paths_and_cannot_close_the_data_element(self):
        doc = run()
        doc["zone"] = "</script><img src=x>"
        doc["patterns"][0]["noise"] = {"lowest": float("inf")}
        html = viewer.render(viewer.prepare(doc))
        self.assertNotIn("</script><img", html)
        data = html.split('<script id="run" type="application/json">')[1].split("</script>")[0]
        self.assertNotIn("private", data)
        self.assertNotIn("Infinity", data)
        self.assertNotIn('"trials":[', data)
        self.assertEqual(json.loads(data)["zone"], doc["zone"])

    def test_adaptive_sidecar_requires_same_population_and_pattern(self):
        doc = run()
        side = dict(session="session", zone="Temple", starts=[START], trials=20,
                    patterns=[dict(doc["patterns"][0], adaptive={"effect": {"threat": 13}})])
        report = viewer.prepare(doc, side)
        self.assertEqual(report["patterns"][0]["study"]["adaptive"]["effect"]["threat"], 13)
        for key, value in (("session", "wrong"), ("zone", "Other"), ("starts", [])):
            with self.subTest(key=key), self.assertRaises(ValueError):
                viewer.prepare(doc, dict(side, **{key: value}))
        side["patterns"][0]["instances"] = 3
        with self.assertRaisesRegex(ValueError, "No adaptive pattern"):
            viewer.prepare(doc, side)

    def test_heals_show_only_the_amount_restored(self):
        start = datetime.fromisoformat(START)
        events = [SimpleNamespace(ts=start, src="other", dst="me", ev="SPELL_HEAL", adv=None,
                                  sfx=["100", "100", "10", str(absorbed)]) for absorbed in (90, 30)]
        p = viewer.prepare(run())["pulls"][0]
        viewer.add_trace([p], events, "me")
        self.assertEqual(p["events"], [[0, "Heal", 60]])

    def test_native_events_keep_health_zeros_and_cast_times_without_names(self):
        from pipeline import combatlog_lines as cl
        first = datetime.fromisoformat(START)
        adv = ["0"] * 30
        adv[cl.A_GUID], adv[cl.A_HPMAX], adv[cl.A_POWMAX] = "me", "2500", "900"

        def event(t, src, advanced):
            return SimpleNamespace(ts=first + timedelta(seconds=t), src=src, dst="other",
                                   ev="SPELL_CAST_SUCCESS", spell_name="Judgement", adv=advanced)
        events = [event(-1, "me", adv), event(0, "other", None), event(2, "me", adv),
                  event(2.5, "other", adv), event(11, "me", adv)]
        p = viewer.prepare(run())["pulls"][0]
        viewer.add_trace([p], events, "me")
        self.assertEqual(p["health"], [[2, 0]])
        self.assertEqual(p["mana"], [[2, 0]])
        self.assertEqual(p["events"], [[2, "Cast", "Judgement"]])
