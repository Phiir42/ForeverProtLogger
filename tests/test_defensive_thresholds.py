"""defensive_thresholds.py tries the shares the addon's emergency cues (Emergency.lua) use, with the same spells."""
from pathlib import Path
import re
import unittest

import checkout_paths  # noqa: F401
from pipeline import defensive_thresholds as dt

ps = dt.ps
EMERGENCY = Path(__file__).resolve().parents[1] / "addon" / "ForeverProtLogger" / "Emergency.lua"


def _local_names(text):
    return dict(zip(("BULWARK", "LOH", "SHIELD", "LIGHT"),
                    re.findall(r'"([^"]+)"', re.search(r"local BULWARK, LOH, SHIELD, LIGHT = (.+)", text)[1])))


def addon_rungs():
    """[(spell name, share)] of E.RUNGS in Emergency.lua."""
    text = EMERGENCY.read_text(encoding="utf-8")
    names = _local_names(text)
    rungs = re.search(r"E\.RUNGS = \{(.*?)\n\}", text, re.S)[1]
    return [(names[n], float(s)) for n, s in re.findall(r"name = (\w+), share = ([\d.]+)", rungs)]


def addon_forbearance():
    text = EMERGENCY.read_text(encoding="utf-8")
    names = _local_names(text)
    line = re.search(r"E\.FORBEARANCE = \{(.*)\}", text)[1]
    return {names.get(n) or s for n, s in re.findall(r'\[(?:(\w+)|"([^"]+)")\] = true', line)}


class AddonShares(unittest.TestCase):
    def test_every_cue_share_was_tried_for_its_spell(self):
        rungs = addon_rungs()
        self.assertEqual([n for n, _ in rungs], [ps.BULWARK, ps.LAY_ON_HANDS, ps.DIVINE_SHIELD, ps.HOLY_LIGHT])
        for name, share in rungs:
            with self.subTest(spell=name):
                self.assertIn(share, dt.SHARES[name])

    def test_the_addon_and_the_simulator_agree_on_forbearance(self):
        self.assertEqual(addon_forbearance(), set(ps.FORBEARANCE_SPELLS))


class Policies(unittest.TestCase):
    def test_one_policy_per_spell_share_and_ladder(self):
        base = object()
        out = dt.policies(base)
        self.assertEqual(list(out), dt.policy_keys())
        self.assertIs(out["none"], base)
        rule = out[f"{ps.BULWARK} 70%"]
        self.assertIs(rule.base, base)
        self.assertEqual(rule.rules, ((ps.BULWARK, 0.7),))
        self.assertEqual(out["Bulwark 70%, Lay on Hands 20%"].rules, ((ps.BULWARK, 0.7), (ps.LAY_ON_HANDS, 0.2)))

    def test_every_tried_spell_has_a_cooldown(self):
        self.assertEqual(set(dt.SHARES), set(dt.COOLDOWNS))


def report_row(i, band):
    """A replayed pull with every policy measured in both scenes; values differ by pull and policy."""
    def measured(k):
        return dict(survival=0.1 + 0.01 * i + 0.002 * k, died=0.01 * (i % 2), lowest=0.4 + 0.03 * i - 0.001 * k,
                    taken=1000.0 + 50 * i - 3 * k, threat=5000.0 + 80 * i + 7 * k, mana_end=900 - 20 * i,
                    at_risk=1.5 + 0.1 * i, seconds=30.0 + i, **{"uses " + n: 0.2 * (k % 3) for n in dt.DEFENSIVE})
    scenes = {scene: {key: measured(k) for k, key in enumerate(dt.policy_keys())}
              for scene in ("healer gone", "as recorded")}
    return dict(log=f"log{i % 2}", start=f"2026-12-14T23:{i:02d}:00", band=band, level=50, enemy_level=48 + i % 4,
                scenes=scenes)


class Report(unittest.TestCase):
    def test_report_has_a_table_per_scene_and_band_and_the_carried_cooldowns(self):
        rows = [report_row(i, band) for i, band in enumerate(ps_bands() * 2)]
        text = "\n".join(dt.report(rows))
        self.assertIn("## Healer gone, all bands", text)
        self.assertIn("## As recorded, all bands", text)
        self.assertIn("## Cooldowns carried between pulls, as recorded", text)
        rule = dt.policy_keys()[1]
        self.assertRegex(text, rf"\| {re.escape(rule)} \| [+-]\d")


def ps_bands():
    return list(dt.st.BANDS)


if __name__ == "__main__":
    unittest.main()
