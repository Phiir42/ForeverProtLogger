"""Retribution Aura against Devotion Aura on the event simulator (live_encounters.aura_check)."""
from types import SimpleNamespace
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from pipeline import live_encounters as le
from model import pull_sim as ps
from test_pull_sim import mobs, setup


class DevotionArmor(unittest.TestCase):
    def test_armor_from_the_learned_ranks_tooltip(self):
        ch = SimpleNamespace(spells={le.DEVOTION: dict(tooltip="Gives 735 additional armor to party members within "
                                                               "30 yards. Players can only have one Aura on them "
                                                               "per Paladin at any one time.")})
        self.assertEqual(le.devotion_armor(ch), 735)
        self.assertIsNone(le.devotion_armor(SimpleNamespace(spells={})))
        self.assertIsNone(le.devotion_armor(SimpleNamespace(spells={le.DEVOTION: dict(tooltip="")})))


class AuraPick(unittest.TestCase):
    def test_worn_rank_is_removed_before_applying_the_learned_rank(self):
        buff = dict(name=le.DEVOTION, mine=True, effects=dict(armor=390))
        ch = SimpleNamespace(bases={le.RETRIBUTION: {4: {}}}, char=dict(LEVEL=50),
                             data=dict(buffs=dict(kept=[buff])))
        sheet = setup(char=dict(ARMOR=4938), values=dict(RET=False))
        worn = le.worn_devotion(ch, sheet)
        self.assertEqual(worn, 390)
        full = [(1., (sheet, ps.Encounter(mobs=mobs(2)), None))]
        row = dict(taken=100., value=400., dps=150., lowest=None)
        with mock.patch.object(le, "measure", return_value=row) as measure:
            le.aura_check(full, ((ps.SHIELD,), False), 2., 0, 505, worn)
        sheets = [call.args[0][0][1][0] for call in measure.call_args_list]
        self.assertEqual([(s.values["RET"], s.char["ARMOR"]) for s in [*sheets, sheet]],
                         [(True, 4548), (False, 5053), (False, 4938)])
        buff["mine"] = False
        self.assertIsNone(le.worn_devotion(ch, sheet))
        buff.update(mine=True, effects={})
        self.assertIsNone(le.worn_devotion(ch, sheet))
        buff.update(effects=dict(armor=505))
        ch.bases.clear()
        self.assertIsNone(le.worn_devotion(ch, sheet))

    def check(self, ret, dev):
        seen = []

        def measure(full, key, mana_value, runs, seed, below=None):
            sheet = full[0][1][0]
            seen.append((sheet.values["RET"], sheet.char["ARMOR"], runs))
            row = dev if seen[-1][0] is False else ret
            return dict(dict(seconds=30.0, spend=1000.0, threat=450.0, dps=150.0, value=400.0, lowest=None,
                             lowest_se=None, priority=key[0], reserve=key[1]), **row)
        sheet = setup(values=dict(RET=True))
        full = [(1.0, (sheet, ps.Encounter(mobs=mobs(2)), None))]
        with mock.patch.object(le, "measure", measure):
            tested = le.aura_check(full, ((ps.SHIELD,), False), 2.0, 0, 735)
        self.assertEqual(seen, [(True, sheet.char["ARMOR"], le.AURA_RUNS),
                                (False, sheet.char["ARMOR"] + 735, le.AURA_RUNS)])
        self.assertEqual((tested["pulls"], tested["armor"]), (1, 735))
        return tested["pick"]

    def test_devotion_when_it_takes_less_damage_past_the_tolerance(self):
        self.assertEqual(self.check(dict(taken=105.0, value=420.0), dict(taken=100.0, value=380.0)), le.DEVOTION)

    def test_retribution_keeps_a_tie_in_damage_taken_and_wins_on_threat(self):
        self.assertEqual(self.check(dict(taken=101.0, value=420.0), dict(taken=100.0, value=380.0)), le.RETRIBUTION)
        self.assertEqual(self.check(dict(taken=101.0), dict(taken=100.0)), le.RETRIBUTION)

    def test_lowest_health_comes_first(self):
        ret = dict(taken=100.0, value=420.0, lowest=0.40, lowest_se=0.005)
        dev = dict(taken=101.0, value=380.0, lowest=0.45, lowest_se=0.005)
        self.assertEqual(self.check(ret, dev), le.DEVOTION)


if __name__ == "__main__":
    unittest.main()
