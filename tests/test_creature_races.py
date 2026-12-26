import unittest

from test_encounter_scores import item, score_profile
from test_model_modes import inputs_file, m
from test_parse_combatlog import LogTest, MINI_LOG
from model import encounter_scores
from model import item_effects
from pipeline import creature_races
from pipeline import creature_races_build as crb
from pipeline import creature_targets
from pipeline import fpl_common
from pipeline.score_tables import _profile_fight

CLOUD = ("Use: Creates a cloud of poison in a 0 yard radius around the caster. Enemies inside the cloud suffer 140 "
         "Nature damage every 2 sec.  Deals 2 times as much damage to Trolls.  Lasts for 20 sec. (10 Min Cooldown)")
STAT_PROC = "Chance on hit: Increases your Strength by 50 for 10 sec."


def pull(*npc_ids):
    return {"attackers": {f"Creature-0-1-1-1-{n}-{i:010X}": {"npc_id": n} for i, n in enumerate(npc_ids)}}


DUMP = """CREATE TABLE `creature_template` (
  `Entry` mediumint unsigned NOT NULL,
  `Name` char(100) NOT NULL,
  `ModelId1` mediumint unsigned NOT NULL,
  `ModelId2` mediumint unsigned NOT NULL,
  `ModelId3` mediumint unsigned NOT NULL,
  `ModelId4` mediumint unsigned NOT NULL
) ENGINE=MyISAM;
INSERT INTO `creature_template` VALUES (8580,'Dire',1,0,0,0),(11,'Priest',2,3,0,0),(12,'Mixed',2,4,0,0),
(13,'Worm',4,0,0,0);
"""
DISPLAYS = [dict(ID="1", ModelID="971", ExtendedDisplayInfoID="0"),
            dict(ID="2", ModelID="185", ExtendedDisplayInfoID="0"),
            dict(ID="3", ModelID="7", ExtendedDisplayInfoID="9"), dict(ID="4", ModelID="5", ExtendedDisplayInfoID="0")]
EXTRAS = [dict(ID="9", DisplayRaceID="8")]
MODELS = [dict(ID="971", ModelName="Creature\\TrollDire\\TrollDire.mdx"),
          dict(ID="185", ModelName="Character\\Troll\\Male\\TrollMale.mdx"),
          dict(ID="7", ModelName="Character\\Unknown\\Unknown.mdx"), dict(ID="5", ModelName="Creature\\Worm\\Worm.mdx")]


class Build(unittest.TestCase):
    def test_every_model_must_show_a_troll(self):
        displays = crb.troll_displays(DISPLAYS, EXTRAS, MODELS)
        self.assertEqual(sorted(displays), [1, 2, 3])
        rows = crb.trolls(crb.creature_models(DUMP), displays,
                          {"Temple": [dict(id=211, name="Priest"), dict(id=300, name="Forever Only")]})
        self.assertEqual([(i, n) for i, n, _ in rows], [(11, "Priest"), (211, "Priest"), (8580, "Dire")])
        self.assertTrue(rows[2][2].startswith("Sunken Temple log"))   # a measured creature keeps its log evidence
        self.assertIn("classic namesake", rows[1][2])


class Table(unittest.TestCase):
    def test_measured_trolls_are_listed(self):
        table = creature_races.load()
        self.assertEqual(table[8580], "Troll")       # Atal'alarion
        self.assertEqual(table[5710], "Troll")       # Jammal'an the Prophet

    def test_log_checked_non_trolls_are_not_listed(self):
        table = creature_races.load()
        self.assertNotIn(8384, table)                # Deep Lurker took the plain 140 tick
        self.assertNotIn(5226, table)                # Murk Worm took the plain 140 tick
        self.assertEqual(table[5256], "Troll")       # Atal'ai Warrior, the same TrollDire model as Atal'alarion

    def test_share_of_attackers(self):
        table = {8580: "Troll"}
        self.assertEqual(creature_races.shares([pull(8580, 8384, 8384), pull(5226)], table), {"Troll": 0.25})
        self.assertEqual(creature_races.shares([pull(8384)], table), {})
        self.assertEqual(creature_races.shares([], table), {})


class History(unittest.TestCase):
    def test_weighted_share_of_each_rows_enemies(self):
        table = {8580: "Troll"}
        rows = [(3.0, {"enemies": [{"id": 8580}, {"id": 8384}]}), (1.0, {"enemies": [{"id": 8384}]}),
                (5.0, {"enemies": []})]
        self.assertEqual(creature_races.history_shares(rows, table), {"Troll": 0.375})
        self.assertEqual(creature_races.history_shares(rows[1:], table), {})


class ProfileFight(LogTest):
    def _fight(self, lines):
        _, pulls = self.parse(lines)
        group = [(dict(start_mana=1., length=20, index=0), pulls[0])]
        return _profile_fight("Boss", group, fpl_common.load_constants(), {}, None, None, None)[0]

    def test_race_shares_only_when_a_listed_creature_attacks(self):
        self.assertNotIn("RACE_SHARES", self._fight(list(MINI_LOG)))
        trolls = [line.replace("-258972-", "-8580-") for line in MINI_LOG]
        self.assertEqual(self._fight(trolls)["RACE_SHARES"], {"Troll": 1.0})

    def test_a_pack_profile_takes_the_race_share_from_the_history(self):
        _, pulls = self.parse([line.replace("-258972-", "-8580-") for line in MINI_LOG])
        group = [(dict(start_mana=1., length=20, index=0), pulls[0])]
        consts = fpl_common.load_constants()
        history = dict(fight=dict(MOB_LVL=54, RACE_SHARES={"Troll": 0.1}), samples=[])
        fight = _profile_fight("5+ attackers", group, consts, {}, None, history, None)[0]
        self.assertEqual(fight["RACE_SHARES"], {"Troll": 0.1})
        no_trolls = dict(fight=dict(MOB_LVL=54), samples=[])
        fight = _profile_fight("5+ attackers", group, consts, {}, None, no_trolls, None)[0]
        self.assertNotIn("RACE_SHARES", fight)      # the export's own Troll attacker does not decide a pack profile


class CreatureTypes(LogTest):
    """The addon reads no creature types inside instances, so a bonus against Undead or Demons counted there at the share
    of the last outdoor enemies, or at nothing."""
    DEMON, UNDEAD = 8318, 5267      # Atal'ai Slave and Unliving Atal'ai, config/creature_types.txt

    def test_shares_come_from_the_creature_ids(self):
        rows = [(3.0, {"enemies": [{"id": self.DEMON}, {"id": 8384}]}), (1.0, {"enemies": [{"id": self.UNDEAD}]})]
        self.assertEqual(creature_targets.history_shares(rows), {"Demon": 0.375, "Undead": 0.25})
        self.assertEqual(creature_targets.history_shares([(1.0, {"enemies": [{"id": 8384}]})]), {"Demon": 0, "Undead": 0})
        self.assertEqual(creature_targets.shares([pull(self.DEMON, 8384)]), {"Demon": 0.5, "Undead": 0})
        self.assertIsNone(creature_targets.shares([pull(8384)]))        # nothing listed: keep what the addon read

    def test_a_profile_takes_them_from_its_own_pulls_or_the_history(self):
        _, pulls = self.parse([line.replace("-258972-", f"-{self.DEMON}-") for line in MINI_LOG])
        group = [(dict(start_mana=1., length=20, index=0), pulls[0])]
        consts = fpl_common.load_constants()
        self.assertEqual(_profile_fight("Boss", group, consts, {}, None, None, None)[0]["TYPE_SHARES"],
                         {"Demon": 1.0, "Undead": 0.0})
        history = dict(fight=dict(MOB_LVL=54, TYPE_SHARES={"Demon": 0.1, "Undead": 0.2}), samples=[])
        self.assertEqual(_profile_fight("5+ attackers", group, consts, {}, None, history, None)[0]["TYPE_SHARES"],
                         {"Demon": 0.1, "Undead": 0.2})

    def test_the_addons_readings_split_the_rest(self):
        read = {"Beast": 0.3, "Humanoid": 0.1, "Demon": 0.6}
        self.assertEqual(encounter_scores.with_listed(read, None), read)
        got = encounter_scores.with_listed(read, {"Demon": 0.1, "Undead": 0.1})
        self.assertEqual({k: round(v, 6) for k, v in got.items()},
                         {"Demon": 0.1, "Undead": 0.1, "Beast": 0.6, "Humanoid": 0.2})
        self.assertEqual(encounter_scores.with_listed({}, {"Demon": 0.1}), {"Demon": 0.1})


class Inputs(unittest.TestCase):
    def setUp(self):
        self.data = inputs_file()

    def test_without_races_the_inputs_are_unchanged(self):
        a = encounter_scores.encounter_inputs(m, self.data, {})["ASSUMPTIONS"]
        self.assertNotIn("RACE_SHARES", a)
        self.assertNotIn("races", a["ITEM_RATES"])

    def test_races_scale_only_the_effects_that_name_them(self):
        plain = encounter_scores.encounter_inputs(m, self.data, dict(BOSS_PROFILE=1.0))["ASSUMPTIONS"]
        troll = encounter_scores.encounter_inputs(m, self.data, dict(BOSS_PROFILE=1.0,
                                                                     RACE_SHARES={"Troll": 0.25}))["ASSUMPTIONS"]
        self.assertEqual(troll["TYPE_SHARES"], plain["TYPE_SHARES"])
        cloud, = item_effects.parse(CLOUD)
        before = item_effects.equivalents(cloud, plain["ITEM_RATES"])
        after = item_effects.equivalents(cloud, troll["ITEM_RATES"])
        self.assertTrue(before)
        for key, value in before.items():
            self.assertAlmostEqual(after[key], value * 1.25)
        proc, = item_effects.parse(STAT_PROC)
        self.assertEqual(item_effects.equivalents(proc, plain["ITEM_RATES"]),
                         item_effects.equivalents(proc, troll["ITEM_RATES"]))


class Score(unittest.TestCase):
    def test_troll_share_raises_the_cloud_on_a_boss(self):
        data = inputs_file()
        essence = dict(item("Chained Essence of Eranikus", "INVTYPE_TRINKET", item_id=10455),
                       effects=item_effects.parse(CLOUD))
        old = item("Plain", "INVTYPE_TRINKET", 13, item_id=222)
        data["items"]["slots"]["INVTYPE_TRINKET"] = [13]
        data["items"].update(equipped=[old], bags=[essence])

        def delta(fight):
            rows = score_profile(m, data, fight, [(1., 30)])["rows"]
            return next(r["delta"] for r in rows if r["item"]["name"] == essence["name"])

        base = delta(dict(BOSS_PROFILE=1.0))
        self.assertGreater(base, 0)
        self.assertGreater(delta(dict(BOSS_PROFILE=1.0, RACE_SHARES={"Troll": 1.0})), base)
        self.assertEqual(delta(dict(BOSS_PROFILE=1.0, RACE_SHARES={"Orc": 1.0})), base)

    def test_a_demon_share_raises_an_item_against_demons(self):
        data = inputs_file()
        shard = dict(item("Shard of the Splithooves", "INVTYPE_TRINKET", item_id=10659),
                     effects=item_effects.parse("Equip: +21 Attack Power against Demons."))
        old = item("Plain", "INVTYPE_TRINKET", 13, item_id=222)
        data["items"]["slots"]["INVTYPE_TRINKET"] = [13]
        data["items"].update(equipped=[old], bags=[shard])

        def delta(**shares):
            rows = score_profile(m, data, dict(TYPE_SHARES=shares), [(1., 30)])["rows"]
            return next(r["delta"] for r in rows if r["item"]["name"] == shard["name"])
        self.assertGreater(delta(Demon=1.0, Undead=0.0), delta(Demon=0.0, Undead=1.0))


if __name__ == "__main__":
    unittest.main()
