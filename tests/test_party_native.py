"""Maximum health readings in native party windows and the two simulated fights."""
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

import checkout_paths  # noqa: F401
from model.pull_healer import Healer
from pipeline import combatlog_lines
from test_party_sim import fight
from test_party_threat import A, ME, OTHER, advanced, attack, event
from tools import party_sim, party_windows
from tools.party_battle import Action, simulate


def reading(t, player, hp, cap):
    block = advanced(player).replace(",900,1000,", f",{hp},{cap},")
    return event(t, "SPELL_CAST_SUCCESS", player, player, '2,"Buff",0x2,' + block)


def native(*lines):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "test.txt"
        path.write_text("\n".join(lines), encoding="utf-8")
        cfg = combatlog_lines.read_constants()
        cfg["character"]["guid"] = ME
        (pull, events, _), = party_windows.windows(path, cfg)
        return party_sim._Record(pull, events, ME)


class MaximumHealth(unittest.TestCase):
    def test_last_valid_cap_at_each_time_applies_before_hits_without_copying_health(self):
        lines = (attack(0, ME, A), attack(.2, A, ME, 100), attack(.3, OTHER, A),
                 attack(1, A, ME, 1000), reading(1, ME, 8, 1500), reading(1, OTHER, 400, 1300),
                 reading(1, ME, 10, 2000), reading(1, ME, 1100, 1000), reading(2, ME, 1400, 2000),
                 reading(3, ME, 800, 1000), attack(4, A, ME, 100))
        record = native(*lines)
        case = record.encounter()
        changes = [(a.t, a.dst, a.amount) for a in case.events if a.kind == "max_hp"]
        self.assertCountEqual(changes, [(1, ME, 2000), (1, OTHER, 1300), (3, ME, 1000)])
        self.assertEqual(record.observed()["members"][0]["low"], .005)
        # 900 - 100 = 800, then 1,600 - 1,000 = 600, then 300 - 100 = 200.
        for result in party_sim.compare(case)[:2]:
            tank, other = result["members"]
            self.assertEqual((tank["low"], tank["taken"], other["low"]), (.2, 1200, .9))

    def test_no_change_from_a_dead_player_or_enemy(self):
        kill = attack(1, A, OTHER, 925).replace("925,925,-1", "925,925,25")
        lines = (attack(0, ME, A), attack(.1, A, ME), attack(.2, OTHER, A), kill,
                 reading(1, OTHER, 0, 850), reading(2, OTHER, 400, 900),
                 reading(2, A, 500, 1200), attack(3, A, ME))
        record = native(*lines)
        self.assertFalse(any(a.kind == "max_hp" for a in record.encounter().events))
        self.assertIn("enemy maximum", record.reason)

    def test_heals_use_the_opening_reference_and_minimum_keeps_its_fraction(self):
        case = fight(Action(0, "max_hp", None, "tank", 200), Action(0, "spell", "a", "tank", 100),
                     Action(3, "max_hp", None, "tank", 80), mana=20)
        result = simulate(case)
        self.assertEqual(result["deaths"], 0)
        tank = result["members"][0]
        self.assertEqual((tank["low"], tank["healed"], result["healer_spent"]), (.5, 40, 20))

    def test_cap_alone_never_starts_a_cast_but_changes_the_next_projection(self):
        case = fight(Action(0, "spell", "a", "tank", 10), mana=20,
                     profile=Healer((.3,), (.4,), cast=2, lookback=2, heal_mana=.2))
        cap = Action(1, "max_hp", None, "tank", 25)
        self.assertEqual(simulate(replace(case, events=case.events + (cap,))), simulate(case))
        decision = Action(1, "spell", "b", "tank", 0)
        later = simulate(replace(case, events=case.events + (decision, cap)))
        self.assertEqual((later["healer_spent"], later["members"][0]["healed"]), (20, 2.5))

    def test_a_new_cap_cannot_revive_a_dead_teammate(self):
        case = fight(Action(0, "spell", "a", "mage", 40), Action(.5, "max_hp", None, "mage", 25),
                     Action(1, "spell", "a", "mage", 5), Action(2, "max_hp", None, "mage", 200),
                     Action(3, "heal", "tank", "mage", 10), Action(4, "spell", "mage", "a", 100), mana=0)
        result = simulate(case)
        mage = result["members"][2]
        self.assertEqual((result["deaths"], result["kills"], mage["healed"], mage["taken"]), (1, 0, 0, 45))
