"""Boss spell profiles: amounts, cast timing, the timeline a projected boss pull gets, and the catalog builder."""
import json
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import checkout_paths  # noqa: F401
from pipeline import boss_spell_logs as scan
from pipeline import boss_spell_model as build
from pipeline import boss_spells as bs
from pipeline import upcoming_dungeons as up

DATA = dict(
    scale=dict(levels=[40, 50], ratio=[2.0, 3.0], spells=[5, 5]),
    mitigation=dict(magic=dict(factor=0.9, avoid=0.0, hits=10), physical=dict(factor=0.5, avoid=0.0, hits=10),
                    periodic=dict(factor=1.0, avoid=0.0, hits=10)),
    rate=0.5,
    bosses={"900": dict(name="Chief", level=50, dungeon="Near Dungeon", source="test", spells=[
        dict(id=1, name="Bolt", school=4, event="timer", first=[0.0, 0.0], repeat=[4.0, 4.0], chance=1.0, tank=1.0,
             parts=[dict(kind="spell", base=100.0, level=40, cap=0, per_level=0.0, scaled=True)]),
        dict(id=2, name="Strike", school=1, event="timer", first=[5.0, 5.0], repeat=[10.0, 10.0], chance=1.0,
             tank=1.0, parts=[dict(kind="weapon", base=50.0, level=40, cap=0, per_level=0.0)]),
        dict(id=3, name="Enrage Burst", school=4, event="hp", hp=50, first=[0.0, 0.0], repeat=None, chance=1.0,
             tank=1.0, parts=[dict(kind="spell", base=10.0, level=1, cap=0, per_level=0.0,
                                               scaled=False)]),
    ])},
)


class AmountTest(unittest.TestCase):
    def test_scale_is_linear_between_levels_and_held_at_the_ends(self):
        self.assertEqual(bs.scale(30, DATA), 2.0)
        self.assertAlmostEqual(bs.scale(45, DATA), 2.5)
        self.assertEqual(bs.scale(60, DATA), 3.0)

    def test_parts(self):
        spell = DATA["bosses"]["900"]["spells"]
        self.assertAlmostEqual(bs.part_amount(spell[0]["parts"][0], 45, 300, DATA), 250.0)
        self.assertAlmostEqual(bs.part_amount(spell[1]["parts"][0], 45, 300, DATA), 350.0)
        self.assertAlmostEqual(bs.part_amount(dict(kind="percent", base=150.0), 45, 300, DATA), 450.0)

    def test_measured_amount_moves_with_the_scale(self):
        spell = dict(DATA["bosses"]["900"]["spells"][0], measured=dict(amount=200.0, level=40))
        self.assertAlmostEqual(bs.hit_amount(spell, spell["parts"][0], 50, 0, DATA), 300.0)


class TimingTest(unittest.TestCase):
    def test_health_threshold_fires_once_at_its_share_of_the_pull(self):
        spell = DATA["bosses"]["900"]["spells"][2]
        self.assertEqual(bs.casts(spell, 40.0, random.Random(1), DATA), [20.0])

    def test_cast_rate_comes_from_the_spell_then_the_bosses(self):
        bolt = DATA["bosses"]["900"]["spells"][0]
        self.assertEqual(bs.cast_rate(bolt, DATA), 0.5)
        self.assertEqual(bs.cast_rate(dict(bolt, rate=0.8), DATA), 0.8)
        self.assertEqual(bs.cast_rate(DATA["bosses"]["900"]["spells"][2], DATA), 1.0)

    def test_timeline_matches_expected_damage(self):
        seconds, total, runs = 40.0, 0.0, 400
        for seed in range(runs):
            magic, other = bs.timeline(900, 45, seconds, 300, random.Random(seed), DATA)
            self.assertEqual(magic, sorted(magic))
            self.assertTrue(all(t < seconds for t, _ in magic + other))
            total += sum(a for _, a in magic + other)
        expected = bs.expected_dps(900, 45, 300, seconds, DATA) * seconds
        self.assertAlmostEqual(total / runs / expected, 1.0, delta=0.08)

    def test_unmeasured_spells_of_a_high_level_dungeon_deal_ten_percent_more(self):
        bolt, weapon = DATA["bosses"]["900"]["spells"][:2]
        logged = dict(bolt, id=5, measured=dict(amount=200.0, level=45))
        for spell, factor in ((bolt, 1.1), (weapon, 1.0), (logged, 1.0)):
            boss = dict(DATA["bosses"]["900"], spells=[spell])
            low, high = (bs.expected_dps(902, 45, 300, 40.0, dict(DATA, bosses={"902": dict(boss, dungeon=d)}))
                         for d in ("Uldaman", "Scholomance"))
            self.assertAlmostEqual(high / low, factor)

    def test_spells_with_a_cast_time_do_not_overlap(self):
        bolt = dict(DATA["bosses"]["900"]["spells"][0], cast=True, repeat=[1.0, 1.0], rate=1.0)
        data = dict(DATA, bosses={"901": dict(DATA["bosses"]["900"], spells=[bolt, dict(bolt, id=4)])})
        magic, _ = bs.timeline(901, 45, 12.0, 300, random.Random(1), data)
        times = [t for t, _ in magic]
        self.assertEqual(times, [0.0, 3.0, 6.0, 9.0])

    def test_unknown_boss_has_no_timeline(self):
        self.assertIsNone(bs.timeline(1, 45, 30.0, 300, random.Random(1), DATA))


class ProjectionTest(unittest.TestCase):
    def test_projected_boss_casts_its_own_spells_from_its_first_second(self):
        enemy = dict(id=5, name="Old Boss", first=3.0, life=30.0, magic=[(4.0, 999)], other=[])
        with mock.patch.object(bs, "load", return_value=DATA):
            magic, other = up.boss_timeline(enemy, 900, 45, 300)
        self.assertTrue(magic and other)
        self.assertNotIn((4.0, 999), magic)
        self.assertTrue(all(3.0 <= t < 33.0 for t, _ in magic + other))
        self.assertEqual(min(t for t, _ in magic), 3.0)

    def test_boss_without_profile_keeps_the_template(self):
        with mock.patch.object(bs, "load", return_value=DATA):
            self.assertIsNone(up.boss_timeline(dict(first=0.0, life=30.0), 1, 45, 300))


SPELL_ROW = {f"{k}{n}": "0" for n in (1, 2, 3) for k in (
    "Effect", "EffectBasePoints", "EffectDieSides", "EffectApplyAuraName", "EffectAmplitude",
    "EffectImplicitTargetA", "EffectImplicitTargetB", "EffectTriggerSpell")}
SPELL_ROW.update({f"EffectRealPointsPerLevel{n}": "0" for n in (1, 2, 3)})


def spell_row(**fields):
    row = dict(SPELL_ROW, SpellName="Test", School="4", SpellLevel="30", MaxLevel="0", ProcChance="0", DmgClass="1",
               CastingTimeIndex="5")
    row.update(fields)
    return row


class BuilderTest(unittest.TestCase):
    def test_parts_reads_damage_and_follows_triggers(self):
        spells = {1: spell_row(Effect1="2", EffectBasePoints1="99", EffectDieSides1="21"),
                  2: spell_row(Effect1="6", EffectApplyAuraName1="23", EffectAmplitude1="2000", EffectTriggerSpell1="1",
                               EffectImplicitTargetA1="22")}
        found, area = build.parts(spells, 1)
        self.assertEqual([(p["kind"], p["base"], p["scaled"]) for p in found], [("spell", 110.0, True)])
        found, area = build.parts(spells, 2)
        self.assertTrue(area)
        self.assertEqual((found[0]["hits"], found[0]["tick"]), (bs.DEFAULT_TICKS, 2.0))

    def test_ranged_attack_is_one_cast_at_the_start(self):
        spells = {7: spell_row(Effect1="2", EffectBasePoints1="9", DmgClass=str(build.RANGED))}
        spell = build.entry(spells, 7, (0.0, 5.0), (3.0, 4.0), 1.0)
        self.assertEqual((spell["first"], spell["repeat"]), ([0.0, 0.0], None))

    def test_logged_casts_set_the_spell_rate(self):
        spell = dict(DATA["bosses"]["900"]["spells"][0], parts=[dict(kind="spell", base=1.0)])
        rec = dict(success=5, start=6, first=[0.0], gaps=[4.0, 4.0, 4.0, 4.0], hits=5, miss={}, periodic=0,
                   hit_list=[(0, 100)] * 5)
        build.measured(spell, rec, 45, 38.0)
        self.assertAlmostEqual(spell["rate"], 0.5)
        self.assertEqual(spell["measured"]["amount"], 100)

    def test_scale_fit_leaves_out_bosses_and_mismatched_parts(self):
        part = dict(kind="spell", base=100.0, level=30, cap=0, per_level=0.0, scaled=True)
        obs = [dict(npc=str(k), sid=k, level=41, part=part, amount=200.0 + k, hits=3, boss=False) for k in range(5)]
        obs += [dict(npc="b", sid=9, level=41, part=part, amount=900.0, hits=3, boss=True),
                dict(npc="c", sid=10, level=41, part=part, amount=50.0, hits=3, boss=False)]
        fit = build.fit_scale(obs)
        self.assertEqual(fit["levels"], [40])
        self.assertAlmostEqual(fit["ratio"][0], 2.02)


BOSS = 'Creature-0-1-2-3-700-0000000001,"Boss",0xa48,0x80000000'
ME = "Player-1-00000001"
MATE = "Player-1-00000002"
DAMAGE_TAIL = ("Player-1-00000001,0000000000000000,100,100,0,0,0,0,0,0,0,1,1,0,0,0,0,0,44,{amount},{base},-1,1,0,0,0,"
               "nil,nil,nil,ST")


def line(clock, body):
    return f"12/16/2026 01:00:{clock:06.3f}-5  {body}\n"


def log_lines():
    """A boss that casts Bolt on you (a cast, a hit, a hit absorbed whole) and lands Garrote, which has no cast event,
    on you once and on a party member once."""
    return [
        line(0.0, f'SWING_DAMAGE,{BOSS},{ME},"Me",0x511,0x80000000,' + DAMAGE_TAIL.format(amount=50, base=60)),
        line(2.0, f'SPELL_CAST_SUCCESS,{BOSS},{ME},"Me",0x511,0x80000000,1,"Bolt",0x4,x,0,1,1'),
        line(2.2, f'SPELL_DAMAGE,{BOSS},{ME},"Me",0x511,0x80000000,1,"Bolt",0x4,' + DAMAGE_TAIL.format(amount=80,
                                                                                                        base=100)),
        line(8.0, f'SPELL_CAST_SUCCESS,{BOSS},{ME},"Me",0x511,0x80000000,1,"Bolt",0x4,x,0,1,1'),
        line(8.2, f'SPELL_MISSED,{BOSS},{ME},"Me",0x511,0x80000000,1,"Bolt",0x4,ABSORB,nil,90,110,nil,ST'),
        line(10.0, f'SPELL_AURA_APPLIED,{BOSS},{ME},"Me",0x511,0x80000000,2,"Garrote",0x1,DEBUFF'),
        line(10.0, f'SPELL_DAMAGE,{BOSS},{ME},"Me",0x511,0x80000000,2,"Garrote",0x1,' + DAMAGE_TAIL.format(
            amount=300, base=400)),
        line(22.0, f'SPELL_AURA_APPLIED,{BOSS},{MATE},"Mate",0x512,0x80000000,2,"Garrote",0x1,DEBUFF'),
        line(30.0, f'UNIT_DIED,0000000000000000,nil,0x80000000,0x80000000,{BOSS}'),
    ]


class ScanTest(unittest.TestCase):
    def scanned(self, folder, lines, name="WoWCombatLog-121626_010000.txt"):
        path = Path(folder) / name
        path.write_text("".join(lines), encoding="utf-8")
        return path

    def test_casts_uses_and_absorbed_hits(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self.scanned(folder, log_lines())
            data = scan.scan([str(path)], ME, Path(folder) / "scan.json")
        rec = data["npcs"]["700"]
        bolt, garrote = rec["spells"]["1"], rec["spells"]["2"]
        self.assertEqual((bolt["success"], bolt["hits"], bolt["gaps"]), (2, 2, [6.0]))
        # The hit absorbed whole counts with its absorbed amount and its amount before mitigation.
        self.assertEqual((bolt["amount"], bolt["absorbed"], bolt["base"], bolt["miss"]), (80, 90, 210, {}))
        self.assertEqual((garrote["success"], garrote["uses"], garrote["uses_me"]), (0, 2, 1))
        self.assertEqual((garrote["use_first"], garrote["use_gaps"]), ([10.0], [12.0]))

    def test_grown_log_is_scanned_again_alone_and_archive_copies_count_once(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "scan.json"
            first = self.scanned(folder, log_lines()[:3])
            other = self.scanned(folder, log_lines(), "WoWCombatLog-121526_010000.txt")
            scan.scan([str(first), str(other)], ME, out)
            first.write_text("".join(log_lines()), encoding="utf-8")
            archived = self.scanned(folder, log_lines(), "Archive-WoWCombatLog-121526_010000.txt")
            data = scan.scan([str(first), str(archived)], ME, out)
            self.assertEqual(sorted(json.loads(out.read_text())["logs"]),
                             ["WoWCombatLog-121526_010000.txt", "WoWCombatLog-121626_010000.txt"])
        self.assertEqual(data["npcs"]["700"]["spells"]["1"]["success"], 4)
        self.assertEqual(data["npcs"]["700"]["units"], 2)


SCRIPT = """
enum
{
    SPELL_CLEAVE     = 20691,
    SPELL_BLAST      = 11130,
    SPELL_BOLT       = 7588,
};

struct boss_testAI : public ScriptedAI
{
    void Reset() override
    {
        m_uiCleaveTimer = 6000;
        m_uiBlastTimer = urand(5 * IN_MILLISECONDS, 10 * IN_MILLISECONDS);
    }

    void UpdateAI(const uint32 uiDiff) override
    {
        if (m_uiCleaveTimer < uiDiff)
        {
            DoCastSpellIfCan(m_creature->GetVictim(), SPELL_CLEAVE);
            m_uiCleaveTimer = 7000;
        }
        else
            m_uiCleaveTimer -= uiDiff;

        if (m_uiBlastTimer < uiDiff)
        {
            if (Unit* pTarget = m_creature->SelectAttackingTarget(ATTACKING_TARGET_RANDOM, 1))
                if (DoCastSpellIfCan(pTarget, SPELL_BLAST) == CAST_OK)
                    m_uiBlastTimer = urand(15000, 20000);
        }
        else
            m_uiBlastTimer -= uiDiff;
    }
};

struct boss_otherAI : public CombatAI
{
    boss_otherAI(Creature* creature) : CombatAI(creature, 1)
    {
        AddCombatAction(OTHER_BOLT, 1000u);
    }

    void ExecuteAction(uint32 action) override
    {
        switch (action)
        {
            case OTHER_BOLT:
                if (DoCastSpellIfCan(m_creature->GetVictim(), SPELL_BOLT) == CAST_OK)
                    ResetCombatAction(action, urand(2900, 4800));
                break;
        }
    }
};

UnitAI* GetAI_boss_test(Creature* pCreature)
{
    return new boss_testAI(pCreature);
}

UnitAI* GetAI_boss_other(Creature* pCreature)
{
    return new boss_otherAI(pCreature);
}

void AddSC_boss_test()
{
    Script* pNewScript = new Script;
    pNewScript->Name = "boss_test";
    pNewScript->GetAI = &GetAI_boss_test;
    pNewScript->RegisterSelf();
    pNewScript = new Script;
    pNewScript->Name = "boss_other";
    pNewScript->GetAI = &GetAI_boss_other;
    pNewScript->RegisterSelf();
}
"""


class LogMeasureTest(unittest.TestCase):
    def test_spell_without_casts_takes_timing_and_share_from_uses(self):
        rec = dict(success=0, start=0, first=[], gaps=[], hits=3, miss={}, periodic=2, uses=4, uses_me=1,
                   use_first=[6.0], use_gaps=[12.0, 12.0, 12.0], hit_list=[[90, 100, 0], [20, 30, 1], [20, 30, 1]],
                   school="0x1", name="Garrote")
        spell = build.measured_only(5, rec, [])
        build.measured(spell, rec, 52, 48.0)
        self.assertEqual((spell["first"], spell["repeat"], spell["tank"]), ([6.0, 6.0], [12.0, 12.0], 0.5))
        self.assertGreater(spell["rate"], 0)
        direct, dot = spell["parts"]
        self.assertEqual((direct["kind"], direct["measured"]["amount"]), ("weapon", 100))
        self.assertEqual((dot["kind"], dot["measured"]["amount"], dot["hits"]), ("dot", 30, 2.0))
        self.assertEqual(bs.hit_amount(spell, dot, 52, 500, DATA), 30)

    def test_late_first_casts_and_wide_gaps_stay_in_range(self):
        spell = dict(DATA["bosses"]["900"]["spells"][1], parts=[dict(kind="weapon", base=1.0)])
        rec = dict(success=3, start=0, first=[13.4, 11.3, 106.0], gaps=[8.2, 43.9], hits=1, miss={}, periodic=0,
                   hit_list=[[10, 20, 0]])
        build.measured(spell, rec, 50, 60.0, 3)
        self.assertEqual(spell["first"], [11.3, 13.4])
        self.assertEqual(spell["repeat"], [8.2, 43.9])

    def test_script_timers(self):
        casts = build.script_casts(SCRIPT, "boss_test")
        self.assertEqual(casts, [(20691, (6.0, 6.0), (7.0, 7.0), "victim"),
                                 (11130, (5.0, 10.0), (15.0, 20.0), "not tank")])
        self.assertEqual(build.script_casts(SCRIPT, "boss_other"), [(7588, (1.0, 1.0), (2.9, 4.8), "victim")])


class MeleeTest(unittest.TestCase):
    def test_ratio_is_adjusted_from_level_40(self):
        data = dict(DATA, melee_adjust=1.2, bosses={"1": dict(level=50, melee_ratio=2.0, spells=[]),
                                                    "2": dict(level=30, melee_ratio=2.0, spells=[])})
        self.assertAlmostEqual(bs.melee_ratio(1, data), 2.4)
        self.assertAlmostEqual(bs.melee_ratio(2, data), 2.0)
        self.assertIsNone(bs.melee_ratio(3, data))

    def test_classic_melee_per_two_seconds(self):
        row = dict(MinMeleeDmg="90", MaxMeleeDmg="110", DamageMultiplier="2", MeleeBaseAttackTime="1000")
        self.assertEqual(build.classic_melee(row), 400.0)


class RefreshTest(unittest.TestCase):
    def test_refresh_applies_new_logs_to_the_classic_spells(self):
        bolt = DATA["bosses"]["900"]["spells"][0]
        base = dict(DATA, adjust={}, version="abc", bosses={"900": dict(DATA["bosses"]["900"], spells=[bolt])})
        rec = dict(name="Chief", units=1, life=40.0, spells={"1": dict(
            name="Bolt", school="0x4", success=4, start=0, first=[1.0], gaps=[9.0, 9.0, 9.0], hits=4, miss={},
            periodic=0, hit_list=[[150, 150, 0]] * 4, uses=4, uses_me=4)})
        out = build.refresh({"logs": ["a"], "npcs": {"900": rec}}, {}, {}, base)
        boss = out["bosses"]["900"]
        self.assertEqual(out["base"], "abc")
        self.assertEqual(boss["classic"], [bolt])
        self.assertEqual(boss["spells"][0]["repeat"], [9.0, 9.0])
        self.assertEqual(boss["spells"][0]["measured"]["amount"], 150)
        again = build.refresh({"logs": [], "npcs": {}}, {}, {}, dict(out, version="abc"))
        self.assertEqual(again["bosses"]["900"]["spells"], [bolt])

    def test_held_out_catalog_sees_only_earlier_logs(self):
        bolt = DATA["bosses"]["900"]["spells"][0]
        base = dict(DATA, adjust={}, version="abc", bosses={
            "900": dict(DATA["bosses"]["900"], spells=[bolt]),
            "901": dict(name="Forever boss", level=50, dungeon="New", source="logs", classic=[], spells=[bolt])})
        rec = dict(name="Chief", units=1, life=40.0, spells={"1": dict(
            name="Bolt", school="0x4", success=4, start=0, first=[1.0], gaps=[9.0, 9.0, 9.0], hits=4, miss={},
            periodic=0, hit_list=[[150, 150, 0]] * 4, uses=4, uses_me=4)})
        scan = {"version": 2, "logs": {
            "WoWCombatLog-120126_220936.txt": {"size": 1, "npcs": {}},
            "WoWCombatLog-121526_194404.txt": {"size": 1, "npcs": {"900": rec, "901": rec}}}}
        history = {"sessions": {"2026-12-01T22:09:36": {"rows": []}, "2026-12-15T19:44:04": {"rows": []}}}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "scan.json"
            path.write_text(json.dumps(scan), encoding="utf-8")
            held = build.before(path, "2026-12-15T19:44:04", history, {}, base)
            later = build.before(path, "2026-12-16T00:00:00", history, {}, base)
        self.assertEqual(held["logs"], 1)
        self.assertEqual(held["bosses"]["900"]["spells"], [bolt])
        # A boss known only from the run's own log has no profile before it, so it keeps the template's spells.
        self.assertNotIn("901", held["bosses"])
        self.assertEqual(later["bosses"]["900"]["spells"][0]["measured"]["amount"], 150)
        with bs.held_out(held):
            self.assertIs(bs.load(), held)
            self.assertIsNone(bs.timeline(901, 50, 30.0, 100.0, random.Random(1)))
        self.assertIsNot(bs.load(), held)

    def test_load_takes_the_refreshed_copy_only_for_the_current_catalog(self):
        with tempfile.TemporaryDirectory() as folder:
            config, auto = Path(folder) / "config.json", Path(folder) / "auto.json"
            config.write_text(json.dumps(dict(version="v1", bosses={"1": {}})), encoding="utf-8")
            auto.write_text(json.dumps(dict(base="v1", bosses={"2": {}})), encoding="utf-8")
            with mock.patch.object(bs, "CONFIG", config), mock.patch.object(bs, "AUTO", auto):
                bs.clear_cache()
                self.assertEqual(list(bs.load()["bosses"]), ["2"])
                config.write_text(json.dumps(dict(version="v2", bosses={"1": {}})), encoding="utf-8")
                bs.clear_cache()
                self.assertEqual(list(bs.load()["bosses"]), ["1"])
            bs.clear_cache()


if __name__ == "__main__":
    unittest.main()
