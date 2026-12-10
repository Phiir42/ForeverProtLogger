"""Aura values for the rotation display's out-of-combat glow: Retribution Aura as a swap from no aura."""
import unittest

import checkout_paths  # noqa: F401  (pipeline/ and model/ on the import path)
import forever_prot_weights_model as m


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
