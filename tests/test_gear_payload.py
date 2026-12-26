"""Keep PC diagnostics out of the addon without changing gear, aura or tooltip values."""
from copy import deepcopy
import unittest

import checkout_paths  # noqa: F401
from pipeline import generated
from pipeline import gear_payload
from lupa.lua51 import LuaRuntime


class GearPayload(unittest.TestCase):
    def test_variant_summary_does_not_change_pc_report_or_other_variants(self):
        cache = dict(loadouts={k: dict(summary="Used in sets") for k in ("A", "B")})
        payload = gear_payload.for_addon(cache, {"A": "A gain."})
        self.assertEqual(payload["loadouts"]["A"]["summary"], "Used in sets. A gain.")
        self.assertEqual(payload["loadouts"]["B"]["summary"], "Used in sets")
        self.assertEqual(cache["loadouts"]["A"]["summary"], "Used in sets")

    def test_only_pc_fields_are_removed(self):
        gear = dict(tested=6, exact=False, excluded=2, lines=["fallback"], slots=[7],
                    objectives=dict(survival=dict(lines=["survival"], covered_pulls=1, slots=[7]),
                                    threat=dict(lines=["threat"], threat_pct=3.1)))
        p = dict(label="Pack", samples=3, enemy_history=dict(pulls=120), pulls=[3, 4, 5], fight=dict(armor=500),
                 regret=dict(equal=8.0, items={"a": []}), gear=gear, weights={"Stamina": 1}, survival_weights={"Stamina": 1.2},
                 add_auras={3: dict(auras={"Armor per point": 0}, aura_effects={}, seconds=30, swings=15)})
        cache = dict(profiles=[p], extra_sets=[p], schema=1)
        before = deepcopy(cache)
        payload = gear_payload.for_addon(cache)
        for group in ("profiles", "extra_sets"):
            row, = payload[group]
            self.assertEqual(row["gear"], dict(tested=6, exact=False, excluded=2,
                                               objectives=dict(survival=dict(lines=["survival"], covered_pulls=1),
                                                               threat=dict(lines=["threat"]))))
            self.assertEqual(row["samples"], 3)
            self.assertEqual(row["survival_weights"], p["survival_weights"])
            self.assertEqual(row["add_auras"][3], dict(auras={"Armor per point": 0}, aura_effects={}))
            self.assertNotIn("fight", row)
            self.assertNotIn("regret", row)
        self.assertEqual(cache, before)

    def test_dense_and_sparse_indices_keep_their_lua_meaning(self):
        cache = dict(equipped={7: dict(scores={2: dict(value=2), 1: dict(value=-.02, caveats=[], scenarios=[])})},
                     items={"key": dict(scores={2: dict(delta=0, caveats=["proc"], scenarios=[dict(value=4)])})})
        payload = gear_payload.for_addon(cache)
        self.assertIsInstance(payload["equipped"][7]["scores"], list)
        lua = LuaRuntime()
        result = lua.eval(generated.lua(payload))
        self.assertIsNone(result.equipped[1])
        self.assertAlmostEqual(result.equipped[7].scores[1].value, -.02)
        self.assertEqual(result.equipped[7].scores[2].value, 2)
        self.assertIsNone(result.equipped[7].scores[1].scenarios)
        scores = result["items"]["key"].scores
        self.assertIsNone(scores[1])
        self.assertEqual((scores[2].delta, scores[2].caveats[1], scores[2].scenarios[1].value), (0, "proc", 4))
