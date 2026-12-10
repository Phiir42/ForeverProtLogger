"""Aura values for the rotation display's out-of-combat glow: Retribution Aura as a swap from no aura."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "model"))
import forever_prot_weights_model as m  # noqa: E402


class RetributionAuraSwap(unittest.TestCase):
    def test_turning_the_aura_on_matches_the_model_with_it_on(self):
        off = m.model(RET=False, swaps={"ret": {"Retribution Aura": 1}})
        on = m.model(RET=True)
        self.assertEqual(off["dmg"]["ret_aura"], 0.0)
        self.assertGreater(on["dmg"]["ret_aura"], 0.0)
        self.assertGreater(off["swaps"]["ret"]["value"], 0.0)
        self.assertAlmostEqual(off["swaps"]["ret"]["threat"], on["threat"], places=6)


if __name__ == "__main__":
    unittest.main()
