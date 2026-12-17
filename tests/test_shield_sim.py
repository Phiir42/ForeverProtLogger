"""Event and report contracts for absorb shields and the joint gear search."""
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import checkout_paths  # noqa: F401
from pipeline import joint_search as search
from model import pull_init
from model import pull_sim as ps
from pipeline import pull_replay as report
from pipeline import rotation_observations as ro
from pipeline import rotation_cumulative as history
from test_pull_sim import CONDITIONS, mobs, one, setup, trace
from test_rotation_observations import LOG, ME, MOB, ALLY, row


def unit(guid):
    return (guid, "Player", "0x410", "0x0")


class Shields(unittest.TestCase):
    def setUp(self):
        self.sheet = setup(char={"HP": 100})
        self.sheet = replace(self.sheet, spells={**self.sheet.spells, ps.BULWARK: ps.Spell(99, 240, 0)})
        self.enc = ps.Encounter(mobs=mobs(swing_times=()), max_seconds=12)
        self.start = ps.Start(mana=200, seal=None)

    def test_bulwark_is_max_health_and_fury_goes_first(self):
        enc = replace(self.enc, other_hits=((1, 80), (2, 60)))
        start = replace(self.start, lf_pool=25, lf_left=10)
        r = one(self.sheet, enc, start, casts=[(0, ps.BULWARK, None)])
        self.assertEqual((r.taken["absorbed"], r.taken["bulwark"], r.taken["other"]), (25, 100, 15))
        self.assertEqual(r.paid, 99)
        self.assertAlmostEqual(r.mana_end, start.mana - r.paid + sum(r.mana_gained.values()))

    def test_special_blocks_spend_charges_without_counting_another_swing(self):
        hits = [dict(t=1, name="Cleave", school=1, event="SPELL_DAMAGE", target=MOB, blocked=55),
                dict(t=2, name="Shoot", event="SPELL_MISSED", target=MOB, miss_type="BLOCK"),
                dict(t=3, name="Bladestorm", event="SPELL_DAMAGE", target=MOB, blocked=40),
                dict(t=4, name="Strike", event="SPELL_MISSED", target=MOB, miss_type="DODGE")]
        enc = replace(self.enc, mobs=mobs(guid=MOB, swing_times=()), other_hits=((1, 10),))
        checked = report.validation_encounter(dict(incoming_damage=hits), enc)
        self.assertFalse(enc.block_responses)
        self.assertEqual(checked.block_responses, ((1, 0, True), (2, 0, False)))
        start = replace(self.start, shield_left=8, shield_charges=3, redoubt_left=5, redoubt_charges=4)
        self.assertEqual(checked.redoubt_attempts, ((1, 0, True), (4, 0, False)))
        with patch.object(pull_init, "REDOUBT_CHANCE", 0):
            sim = ps.Pull(self.sheet, checked, start)
        result = sim.run()
        self.assertEqual((sim.shield_charges, sim.redoubt_charges), (1, 2))
        self.assertEqual((result.counts["block"], result.counts["swings_in"], result.counts["shield_blocks"]),
                         (0, 0, 2))
        self.assertEqual((result.taken["other"], result.taken["blocked"], result.counts["refunds"]), (10, 0, 1))
        self.assertGreater(result.damage_by_source["holy_shield"], 0)
        self.assertAlmostEqual(result.damage_by_source["shield_spike"], self.sheet.values["SPIKE_DMG"], delta=5)

    def test_special_and_regular_blocks_share_the_reckoning_lockout(self):
        enc = replace(self.enc, mobs=mobs(swing_times=(2, 2.5), swing_outcomes=("block", "block")),
                      block_responses=((1, 0, True),))
        result = one(setup(talents=dict(RECK_BLOCK=1)), enc, self.start)
        self.assertEqual(result.counts["reckoning"], 2)
        self.assertEqual(one(setup(talents=dict(RECK_BLOCK=0)), enc, self.start).counts["reckoning"], 0)

    def test_redoubt_rolls_after_a_special_block_and_on_avoided_attacks(self):
        enc = replace(self.enc, block_responses=((1, 0, True),), redoubt_attempts=((1, 0, True), (2, 0, False)))
        start = replace(self.start, redoubt_left=6, redoubt_charges=1)
        with patch.object(pull_init, "REDOUBT_CHANCE", 1):
            for any_attack, procs in ((True, 2), (False, 1)):
                sim = ps.Pull(setup(talents=dict(REDOUBT_ANY_SWING=any_attack)), enc, start)
                self.assertEqual(sim.run().counts["redoubt"], procs)
                self.assertEqual(sim.redoubt_charges, ps.REDOUBT_BLOCKS)
            self.assertEqual(one(setup(talents=dict(REDOUBT=0)), enc, self.start).counts["redoubt"], 0)

    def test_special_and_regular_block_share_refund_cooldown(self):
        enc = replace(self.enc, mobs=mobs(swing_times=(2, 5), swing_outcomes=("block", "block")),
                      block_responses=((1, 0, False),))
        result = one(setup(), enc, replace(self.start, shield_left=2, shield_charges=1))
        self.assertEqual((result.counts["refunds"], result.counts["block"], result.counts["shield_blocks"]), (2, 2, 1))

    def test_partial_redoubt_at_pull_start(self):
        t = trace()
        t["carry_in"]["auras"].append(dict(name="Redoubt", remaining=2.5, charges=1))
        sheet, enc, start, _, _ = report.recorded_pull(t, CONDITIONS, setup(), {})
        sim = ps.Pull(sheet, enc, start)
        self.assertEqual((sim.redoubt_end, sim.redoubt_charges), (2.5, 1))

    def test_missing_spike_requires_an_isolated_absorb_and_complete_window(self):
        hit = dict(event="SWING_MISSED", miss_type="ABSORB", t=1, target=MOB)
        t = dict(length=1.12, incoming=[hit], damage=[])
        self.assertFalse(report.unblocked_absorbs(t, set()))
        t["damage"].append(dict(t=.3, target=MOB, name="Mithril Shield Spike"))
        self.assertEqual(report.unblocked_absorbs(t, set()), {0})
        self.assertFalse(report.unblocked_absorbs(t, {0}))
        self.assertFalse(report.unblocked_absorbs(dict(t, length=1.119), set()))
        t["incoming_damage"] = [dict(hit, event="SPELL_MISSED", t=1.12)]
        self.assertFalse(report.unblocked_absorbs(t, set()))

    def test_unblocked_absorb_preserves_critical_hits(self):
        sheet = setup(char=dict(LEVEL=50, DEF=200, BLOCK=40))
        times = tuple(t / 100 for t in range(1, 501))
        enc = replace(self.enc, mobs=mobs(level=50, swing_times=times, swing_outcomes=("unblocked",) * len(times)))
        result = one(sheet, enc)
        self.assertGreater(result.counts["crit"], 0)
        self.assertEqual(sum(result.counts[k] for k in ("miss", "dodge", "parry", "block")), 0)

    def test_retribution_answers_isolated_melee_abilities_after_absorption(self):
        def hit(t, name, school=1):
            return dict(t=t, name=name, school=school, event="SPELL_DAMAGE", target=MOB)

        hits = [hit(1, "Cleave"), hit(2, "Strike"), hit(3, "Shoot"), hit(4, "Holy Strike", 2),
                hit(5, "Cleave"), hit(5, "Fire", 4), hit(6, "Strike", 4)]
        enc = replace(self.enc, mobs=mobs(guid=MOB, swing_times=()),
                      other_hits=tuple((i, 10) for i in range(1, 7)))
        checked = report.validation_encounter(dict(incoming_damage=hits), enc)
        self.assertEqual(checked.melee_specials, ((1, 0), (2, 0), (4, 0)))
        sheet = setup(values=dict(RET=True, RET_BASE=20, C_RET=0))
        for enabled, fight, expected in [(True, checked, 40), (False, checked, 0), (True, enc, 0)]:
            s = replace(sheet, values=dict(sheet.values, RET=enabled))
            result = one(s, fight, replace(self.start, lf_pool=15, lf_left=10), casts=[])
            self.assertEqual(result.damage_by_source["ret_aura"], expected)
            self.assertEqual(result.taken["other"], 45)

    def test_log_replays_keep_the_melee_abilities_retribution_answers(self):
        hits = [dict(t=1, name="Muscle Tear", school=1, event="SPELL_DAMAGE", target=MOB),
                dict(t=2, name="Shoot", school=1, event="SPELL_DAMAGE", target=MOB),
                dict(t=3, name="Sinister Strike", school=1, event="SPELL_MISSED", target=MOB)]
        enc = replace(self.enc, mobs=mobs(guid=MOB, swing_times=()))
        self.assertEqual(report.melee_specials(dict(incoming_damage=hits), enc), ((1, 0),))

    def test_priest_shield_pool_at_entry_and_spell_damage_before_absorbs(self):
        shield = (10899, ro.PRIEST_SHIELD, 2)
        lines = [row(1, "SPELL_AURA_APPLIED", ALLY, ME, spell=shield, suffix=("BUFF", 100)),
                 row(2, "SPELL_ABSORBED", MOB, ME, suffix=(*unit(ALLY), *shield, 40, 80, "nil")),
                 row(4, "SPELL_ABSORBED", MOB, ME, spell=(3, "Fire", 4),
                     suffix=(*unit(ALLY), *shield, 50, 90, "nil")),
                 row(5, "SPELL_AURA_REMOVED", ALLY, ME, spell=shield, suffix=("BUFF", 0))]
        saved = dict(log=LOG, index=1, start="2026-12-10T12:00:03.000", zone="Dungeon")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / LOG
            path.write_text("\n".join(lines), encoding="utf8")
            pairs = [(saved, dict(duration_s=5, attackers={MOB: dict(name="Target")}))]
            t = ro.extract_timelines(pairs, {"character": {"guid": ME}}, [path])[LOG, 1]
        enc = report.with_priest_shields(t, replace(self.enc, other_hits=((1, 5), (3, 20))))
        self.assertEqual(enc.priest_shields, ((0, 60, 28),))
        self.assertEqual(enc.other_hits, ((1, 55), (3, 20)))
        self.assertFalse(self.enc.priest_shields)
        r = one(self.sheet, enc, self.start, casts=[])
        self.assertEqual((r.taken["priest"], r.taken["other"]), (60, 15))

    def test_priest_refresh_replaces_the_pool_and_positive_removal_cancels_it(self):
        def event(t, kind, pool):
            return dict(t=t, name=ro.PRIEST_SHIELD, event=kind, pool=pool)
        t = dict(aura_events=[event(1, "applied", 100), event(3, "refresh", 30), event(5, "removed", 10)])
        enc = report.with_priest_shields(t, replace(self.enc, other_hits=((2, 40), (4, 20), (6, 100))))
        start = replace(self.start, lf_pool=15, lf_left=10, bulwark_pool=25, bulwark_left=10)
        r = one(self.sheet, enc, start, casts=[])
        self.assertEqual((r.taken["absorbed"], r.taken["priest"], r.taken["bulwark"], r.taken["other"]),
                         (15, 45, 25, 75))
        self.assertIs(report.with_priest_shields(dict(priest_spell_absorbs=[(1, 40)]), self.enc), self.enc)

    def test_expiry_is_exclusive_and_continuous_damage_splits_at_expiry(self):
        enc = replace(self.enc, other_hits=((7.999, 10), (8, 20)))
        r = one(self.sheet, enc, self.start, casts=[(0, ps.BULWARK, None)])
        self.assertEqual((r.taken["bulwark"], r.taken["other"]), (10, 20))
        enc = replace(self.enc, mobs=mobs(swing_times=(), other_dps=5))
        r = one(self.sheet, enc, self.start, casts=[(0, ps.BULWARK, None)])
        self.assertAlmostEqual(r.taken["bulwark"], 40)
        self.assertAlmostEqual(r.taken["other"], 20)

    def test_forbearance_mana_cooldown_and_policy_timer(self):
        for start in (replace(self.start, forbearance_left=20), replace(self.start, mana=0),
                      replace(self.start, cooldowns={ps.BULWARK: 20})):
            self.assertFalse(ps.Pull(self.sheet, self.enc, start).usable(ps.BULWARK))
        policy = ps.Priority([ps.BULWARK], not_before={ps.BULWARK: 3.125})
        r = one(self.sheet, self.enc, self.start, policy=policy)
        self.assertEqual(r.casts, [(3.125, ps.BULWARK)])

    def test_spirit_lead_arrives_when_the_rule_ends_and_not_before(self):
        base = replace(self.sheet, char=dict(self.sheet.char, MP5=0), spirit_mps=10,
                       values=dict(self.sheet.values, MANA_SPRING=0))
        # 3 mana short with nothing from MP5: the 4 mana of SPIRIT_LEAD at 5.0 s pay for it at once.
        start = ps.Start(mana=96, seal=None, since_spend=0)
        r = one(base, self.enc, start, policy=ps.Priority([ps.BULWARK]))
        self.assertAlmostEqual(r.casts[0][0], 5.0)
        # The cast at 5 s starts the rule again: a second lead at 10 s, then the rate to 12 s.
        self.assertAlmostEqual(r.mana_gained["regen"], 2 * 10 * ps.SPIRIT_LEAD + 10 * (12 - 10.0))
        # Already past the rule: no lead, only the rate.
        r = one(base, self.enc, ps.Start(mana=96, seal=None, since_spend=6), policy=ps.Priority([ps.BULWARK]))
        self.assertAlmostEqual(r.casts[0][0], 0.3)

    def test_ready_between_swings_after_spirit_resumes_with_reserve(self):
        base = replace(self.sheet, char=dict(self.sheet.char, MP5=5), spirit_mps=9,
                       values=dict(self.sheet.values, MANA_SPRING=0))
        # Need 19 mana. Five come from MP5 alone and 3.6 from SPIRIT_LEAD (0.4 s of Spirit) when the rule ends;
        # the remaining 10.4 take 1.04 seconds at 10 a second.
        start = ps.Start(mana=90, seal=None, since_spend=0)
        policy = ps.Priority([ps.BULWARK], reserve={ps.BULWARK: 10})
        r = one(base, self.enc, start, policy=policy)
        self.assertAlmostEqual(r.casts[0][0], 5 + (19 - 5 - 9 * ps.SPIRIT_LEAD) / 10)
        self.assertAlmostEqual(r.mana_min, 10)
        self.assertAlmostEqual(r.mana_end, start.mana + sum(r.mana_gained.values()) - r.paid)

    def test_rival_crossing_only_counts_time_after_threshold(self):
        sim = ps.Pull(self.sheet, replace(self.enc, group_dps=10, top_threat_share=1), self.start)
        sim._arrive(0)
        sim.threat[0] = 50
        sim._advance(8)
        self.assertAlmostEqual(sim.at_risk, 2.5)

    def test_sacred_duty_adjusts_base_cooldown(self):
        snap = dict(talents=dict(nodes=[dict(name="Sacred Duty", rank=2,
                                             desc_rank="Reduces Templar's Bulwark spells by 60 sec.")]),
                    spellbook=dict(spells=[dict(name=ps.BULWARK, base_cd=[300000, 0],
                                                desc="Applies Forbearance for 50 sec.")]))
        rule = ro.spell_rules(snap)[ps.BULWARK]
        self.assertEqual((rule["cooldown"], rule["gcd"], rule["forbearance"]), (240, 0, 50))

    def test_native_attribution_and_pool_at_pull_start(self):
        lines = [row(1, "SPELL_AURA_APPLIED", ME, ME, spell=(1311015, ps.BULWARK, 2), suffix=("BUFF", 100)),
                 row(2, "SPELL_ABSORBED", MOB, ME, suffix=(*unit(ME), 1311015, ps.BULWARK, 2, 40, 80, "nil")),
                 row(4, "SPELL_ABSORBED", MOB, ME, spell=(3, "Fire", 4),
                     suffix=(*unit(ME), 1310927, "Light's Fury", 2, 15, 90, "nil")),
                 row(4, "SPELL_ABSORBED", MOB, ME, spell=(3, "Fire", 4),
                     suffix=(*unit(ME), 1311015, ps.BULWARK, 2, 50, 90, "nil")),
                 row(5, "SPELL_ABSORBED", MOB, ME, suffix=(*unit(ALLY), 1311015, ps.BULWARK, 2, 90, 90, "nil")),
                 row(6, "SPELL_ABSORBED", MOB, ME, spell=(3, "Fire", 4),
                     suffix=(*unit(ALLY), 10899, "Power Word: Shield", 2, 20, 90, "nil"))]
        saved = dict(log=LOG, index=1, start="2026-12-10T12:00:03.000", zone="Dungeon")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / LOG
            path.write_text("\n".join(lines), encoding="utf8")
            pairs = [(saved, dict(duration_s=5, attackers={MOB: dict(name="Target")}))]
            t = ro.extract_timelines(pairs, {"character": {"guid": ME}}, [path])[LOG, 1]
        self.assertEqual(t["carry_in"]["auras"][0]["pool"], 60)
        self.assertEqual(ro.other_hits(t), ((1, 65),))
        self.assertEqual([x["amount"] for x in t["absorbs"]], [15, 50])
        self.assertEqual(t["external_absorbs"], {ps.BULWARK: dict(melee=90, other=0),
                                                 "Power Word: Shield": dict(melee=0, other=20)})

    def test_spell_misses_are_not_damage_and_a_full_absorb_is_restored_once(self):
        t = trace()
        t["incoming_damage"] = [dict(event="SPELL_MISSED", miss_type=k, amount=100, t=4)
                                for k in ("RESIST", "ABSORB")]
        t["absorbs"] = [dict(t=4, melee=False, amount=100, name=ps.BULWARK)]
        self.assertEqual(ro.other_hits(t), ((4, 100),))
        self.assertEqual(report.observed(t, self.sheet)["other"], 0)
        sheet = report.recorded_pull(t, dict(CONDITIONS, blessing_mp5=10), self.sheet, {})[0]
        self.assertEqual(sheet.char["MP5"], 39)

    def test_paired_hits_do_not_stack_and_earlier_tuning_is_excluded(self):
        hits = [dict(t=t, event="SPELL_DAMAGE", name=ps.FURY, amount=v, target="a") for t, v in [(1, 30), (2, 60)]]
        auras = [dict(t=t, event="refresh", name="Light's Fury", pool=v)
                 for t, v in [(1.01, 26), (2.01, 52), (2.02, 52)]]
        self.assertEqual(list(ro.fury_grants(dict(damage=hits, aura_events=auras))), [("a", 30, 26), ("a", 60, 52)])
        old = dict(start="2026-12-01", lf=dict(n=10, damage=100, shield=50))
        new = dict(start="2026-12-06", lf=dict(n=2, damage=90, shield=78))
        self.assertEqual(history.fury_ratio([(1, old), (.5, new)]), dict(grants=2, share=78/90))


class Joint(unittest.TestCase):
    def test_survival_then_risk_then_threat_then_damage(self):
        top = dict(taken=100, risk=.02, rival=90, threat=150, damage=48)
        other = [dict(top, taken=103, risk=0), dict(top, risk=.05, threat=200),
                 dict(top, threat=146, damage=100), dict(top, threat=151, damage=46)]
        self.assertEqual(search.choose([top, *other]), top)

    def test_same_session_cannot_supply_a_named_scenario(self):
        row_ = dict(profile="Solo", level=45, seconds=30, enemies=[dict(name="A", life=20)])
        with self.assertRaisesRegex(ValueError, "two sessions"):
            search.scenario({"only": dict(rows=[row_] * 25)}, 47, "1 attacker", "A")
