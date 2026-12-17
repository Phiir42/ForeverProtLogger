"""Tests of pipeline/rotation_conditions.py: cooldown and Holy Shield state carried into a pull, and opening mana
and the mana budget read from the native log."""

import unittest

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline.rotation_conditions import conditions


ME = "Player-1-123"
HOSTILE = "Creature-0-1-2-3-444-5"
CONSTS = dict(character={"guid": ME}, export={"start_mana_max_age_s": 1},
              pulls={"five_second_rule_s": 5},
              names={"righteous_fury": "Righteous Fury", "righteous_fury_spell_id": 25780})
SNAPSHOT = dict(auras=[dict(spell_id=45, name="Camp Benefits",
                           desc="Gained the following benefits:\nMana Well: Restores 29 Mana every 5 seconds.")],
                spellbook={"spells": [dict(name="Holy Shield", spell_id=20927, base_cd=[10000, 1500],
                                           cost=[{"name": "MANA", "cost": 135}])]})


def aura(name, spell_id, t, event, *, source=ME, kind="BUFF", **kwargs):
    return dict(name=name, spell_id=spell_id, t=t, event=event, target=ME, source=source, kind=kind, **kwargs)


def mana(t, amount, order, *, cost=None, event="SWING_DAMAGE", **kwargs):
    return dict(t=t, mana=amount, order=order, mana_max=1000, player_cast=cost is not None, native_cost=cost,
                event=event, name="Holy Shield" if cost else None, spell_id=20927 if cost else None, **kwargs)


class RotationConditions(unittest.TestCase):
    def test_mana_well_uses_the_pull_tooltip_and_requires_pull_evidence(self):
        trace = dict(length=8, carry_in=dict(last_spend=None, auras=[]), aura_events=[],
                     mana_readings=[mana(0, 700, 2)], mana_changes=[], pre_pull_mana=None)
        empty = dict(SNAPSHOT, auras=[])

        def rate(reference, pull, buffs):
            result = conditions(trace, dict(start_mana=.7, addon_ids=[1]), {}, reference, CONSTS,
                                regen_snapshot=pull, addon_pulls=[dict(id=1, buffs=buffs, buffs_source="live")],
                                buff_info={45: dict(name="Camp Benefits")})
            return result["camp_mp5"]

        self.assertEqual(rate(empty, SNAPSHOT, [45]), 29)
        self.assertEqual(rate(empty, SNAPSHOT, []), 0)
        self.assertEqual(rate(SNAPSHOT, empty, [45]), 0)
        self.assertEqual(rate(SNAPSHOT, dict(slim=True), [45]), 29)

    def test_slim_pull_regeneration_overrides_later_sheet_but_missing_rates_fall_back(self):
        trace = dict(length=8, carry_in=dict(last_spend=None, auras=[]), aura_events=[],
                     mana_readings=[mana(0, 700, 2)], mana_changes=[], pre_pull_mana=None)
        reference = dict(SNAPSHOT, id=8, stats=dict(GetManaRegen=[22, 2]))
        for rates, expected, source in [([19, 2], 17, 5), ([2, 2], 0, 5), ([], 20, 8),
                                        (["secret", 2], 20, 8), ([1, 2], 20, 8)]:
            saved = dict(start_mana=.7, addon_ids=[])
            pull = dict(id=5, slim=True, stats=dict(GetManaRegen=rates))
            result = conditions(trace, saved, {}, reference, CONSTS, regen_snapshot=pull)
            self.assertEqual(result["snapshot_spirit_mana_per_second"], expected)
            self.assertEqual(result["mana_budget"]["spirit_snapshot"], source)

    def test_spent_shield_requires_own_application_last_charge_and_early_removal(self):
        from pipeline.rotation_conditions import _spent_shields
        def shield(t, event, charges=None, source=ME):
            return aura("Holy Shield", 20927, t, event, charges=charges, duration=10, source=source)
        applied = shield(1, "applied", 4)
        one = shield(2, "removed_dose", 1)
        end = shield(3, "removed")
        for events, expected in [([applied, one, end], [(1, 3)]), ([applied, end], []),
                                 ([one, end], []), ([applied, one, shield(11, "removed")], []),
                                 ([applied, one, shield(2.5, "refresh", 4), end], []),
                                 ([applied, one, shield(3, "removed", source=HOSTILE)], [])]:
            self.assertEqual(list(_spent_shields(dict(aura_events=events), ME)), expected)

    def test_carry_in_lock_and_observed_end_of_shield(self):
        trace = dict(length=20, pre_pull_mana=mana(-0.4, 835, 1, cost=150),
                     carry_in={"last_spend": -0.4, "auras": [
                         aura("Hex", 11641, -0.4, "applied", source=HOSTILE, kind="DEBUFF", remaining=1.5),
                         aura("Holy Shield", 20927, -0.4, "applied", remaining=9.6),
                     ]},
                     aura_events=[aura("Holy Shield", 20927, 5.02, "removed"),
                                  aura("Net", 6533, 7, "applied", source=HOSTILE, kind="DEBUFF"),
                                  aura("Net", 6533, 12, "removed", source=HOSTILE, kind="DEBUFF"),
                                  aura("Freeze Solid", 11836, 10, "applied", source=HOSTILE, kind="DEBUFF"),
                                  aura("Freeze Solid", 11836, 10.8, "removed", source=HOSTILE, kind="DEBUFF"),
                                  aura("Righteous Fury", 25780, 18, "applied")],
                     mana_readings=[mana(0, 700, 2)],
                     mana_changes=[dict(name="Shield Specialization", t=5.03, order=4, source=ME, amount=40),
                                   dict(name="Shield Specialization", t=10, order=5, source=ME, amount=40)])
        result = conditions(trace, dict(start_mana=0.835, addon_ids=[1]), {}, SNAPSHOT, CONSTS,
                            addon_pulls=[dict(id=1, buffs=[45], buffs_source="live")],
                            buff_info={45: dict(name="Camp Benefits")})
        self.assertEqual(result["start_mana"], 700)
        self.assertEqual(result["max_mana"], 1000)
        self.assertEqual(result["blocked_windows"], [(0, 1.5), (10, 10.8)])
        self.assertEqual(result["shield_windows"], [(0, 5.02)])
        self.assertEqual([row["holy_shield_active"] for row in result["shield_refunds"]["events"]], [True, False])
        self.assertEqual(result["righteous_fury"]["start"], False)
        self.assertEqual(result["righteous_fury"]["changes"], [(18, True)])
        self.assertEqual(result["camp_mana_per_second"], 5.8)

    def test_opening_and_budget_use_native_mana_and_separate_paid_cost_from_refund(self):
        trace = dict(length=10, pre_pull_mana=None, carry_in={"last_spend": None, "auras": []}, aura_events=[],
                     mana_readings=[mana(0, 700, 2, cost=150), mana(0.1, 565, 3), mana(1, 594, 4),
                                    mana(2, 634, 5, event="SPELL_ENERGIZE"), mana(4.9, 634, 6),
                                    mana(5.1, 637, 7), mana(7.1, 677, 8)],
                     mana_changes=[dict(name="Shield Specialization", t=2, order=5, source=ME, amount=40)])
        saved = dict(spell_power_at_start=dict(log_sp=83, log_age_s=0.4))
        result = conditions(trace, saved, {}, SNAPSHOT, CONSTS)
        self.assertEqual(result["spell_power"], 83)
        self.assertEqual(result["regen"]["inside"]["mana"], 29)
        self.assertEqual(result["regen"]["outside"]["mana"], 40)
        self.assertEqual(result["mana_budget"]["known_spend"], 135)
        self.assertEqual(result["mana_budget"]["unaccounted"], 72)
        self.assertEqual(result["mana_budget"]["uncapped_pair_unaccounted"], 72)
        self.assertEqual(result["camp_mana_per_second"], 5.8)
