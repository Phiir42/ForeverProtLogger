"""Display generated loadouts through the mock client's /fpl gear command."""
import unittest

from harness import Game
from test_encounter_scores import item, measured_items
from test_item_scores import PRELUDE
from test_model_modes import inputs_file, m
from test_score_pipeline import LIVE_CHARACTER
from pipeline.generated import lua
from model.encounter_scores import score_profile


class GearSetDisplay(unittest.TestCase):
    def setUp(self):
        self.game = Game(prelude=PRELUDE).login(advance=0)
        self.game.G.scoreFixture = self.game.to_lua(dict(
            links={}, guid="Player-100", level=48, config=1, ids=[10],
            nodes={10: dict(currentRank=1, activeEntry=dict(entryID=20))}))
        self.game.lua.execute(LIVE_CHARACTER)

    def load(self, profiles, **extra):
        cache = dict(schema=1, character_guid="Player-100", level=48, equipped={},
                     talents=dict(config_id=1, nodes={10: dict(rank=1, entry_id=20)}),
                     zone="Test", snapshot_id=1, profiles=profiles, **extra)
        self.game.lua.execute("FPLGearScores = " + lua(cache))

    def gear(self, args="balanced"):
        return "\n".join(self.game.slash("/fpl gear " + args))

    def profile(self, *, finite=False):
        data = inputs_file()
        data["items"]["slots"]["INVTYPE_TRINKET"] = [13, 14]
        limit = dict(group="shared", count=1)
        healing = dict(item("Healing trinket", "INVTYPE_TRINKET", item_id=10), equip_limit=limit,
                       use_effect=dict(cooldown_s=1, heal=1000))
        data["items"]["bags"] = [healing]
        if finite:
            data["items"]["bank"] = [dict(item("Stamina trinket", "INVTYPE_TRINKET", item_id=11, Stamina=20),
                                          equip_limit=limit, bag=6, bag_slot=4)]
        plan = score_profile(m, data, {}, [(0.8, 10), (0.8, 40)], sets_only=True)
        return dict(label="2-4 attackers", samples=2, gear=plan)

    def test_measured_survival_displays_stamina_equivalents(self):
        data = measured_items(inputs_file())
        data["items"]["bags"] = [item("Drape", "INVTYPE_CLOAK", item_id=10, Stamina=13)]
        plan = score_profile(m, data, {}, [(.8, 16)], sets_only=True)
        self.load([dict(label="Pack", samples=1, gear=plan)])
        for goal in ("balanced", "survival"):
            text = self.gear(goal)
            self.assertIn("survival +13.00 Stamina equivalents", text)
            self.assertNotIn("time to death", text)

    def test_covered_survival_is_scored_even_when_no_balanced_swap_is_finite(self):
        self.load([self.profile()])
        balanced = self.gear()
        self.assertNotIn("Keep equipped gear", balanced)
        self.assertNotIn("saved bank", balanced)
        self.assertIn("No tested loadout has a finite balanced score", balanced)
        self.assertIn("/fpl gear survival 2-4 attackers", balanced)
        survival = self.gear("survival 2-4")
        self.assertIn("No net damage on 1 of 2 modeled pulls", survival)
        self.assertIn("Time to death on remaining pulls", survival)
        self.assertIn("Healing trinket (bags)", survival)
        self.assertNotIn("without finite survival scores", survival)

    def test_partial_exclusions_apply_only_to_balanced(self):
        self.load([self.profile(finite=True)], bank_time=1234)
        balanced = self.gear("balanced 2-4 mobs")
        self.assertIn("saved bank", balanced)
        self.assertIn("Stamina trinket (bank 6, slot 4)", balanced)
        self.assertIn("2 of 4 loadouts", balanced)
        self.assertNotIn("2 of 4 loadouts", self.gear("survival"))
        self.assertNotIn("2 of 4 loadouts", self.gear("damage"))

    def test_empty_inventory_retains_no_eligible_swaps_message(self):
        plan = score_profile(m, inputs_file(), {}, [(0.8, 10)], sets_only=True)
        self.load([dict(label="1 attacker", samples=1, gear=plan)])
        self.assertIn("No eligible swaps.", self.gear("balanced 1"))

    def test_staged_talent_change_keeps_the_cached_plan(self):
        self.load([self.profile()])
        self.assertIn("Healing trinket", self.gear("survival"))
        self.game.lua.execute("C_Traits.ConfigHasStagedChanges = function() return true end")
        output = self.gear("survival")
        self.assertIn("Healing trinket", output)            # unverifiable, not changed: no note
        self.assertNotIn("Scored ", output)
        self.game.lua.execute("C_Traits.ConfigHasStagedChanges = function() return false end")
        self.assertIn("Healing trinket", self.gear("survival"))

    def test_combat_exit_retries_dirty_talents_but_reuses_an_unchanged_tree(self):
        self.load([self.profile()])
        g = self.game
        g.lua.execute("""
            GearNodes = 0
            local info = C_Traits.GetNodeInfo
            C_Traits.GetNodeInfo = function(config, node)
                if config == 1 and node == 10 then GearNodes = GearNodes + 1 end
                return info(config, node)
            end
        """)
        self.assertNotIn("Scored ", self.gear("survival"))
        initial = g.G.GearNodes
        self.assertGreater(initial, 0)
        g.fire("PLAYER_REGEN_ENABLED")
        g.advance(.1)
        self.assertEqual(g.G.GearNodes, initial)
        g.G.scoreFixture.config = 2
        self.assertIn("Scored ", self.gear("survival"))
        g.G.scoreFixture.config = 1
        self.assertNotIn("Scored ", self.gear("survival"))
        self.assertGreater(g.G.GearNodes, initial)
        g.enter_combat()
        g.G.scoreFixture.nodes[10].currentRank = 2
        g.fire("TRAIT_CONFIG_UPDATED", 1)
        g.advance(.1)
        g.leave_combat()
        g.advance(.1)
        self.assertIn("Scored ", self.gear("survival"))

    def test_combat_guard_precedes_equipment_reads(self):
        self.load([self.profile()])
        self.game.lua.execute("""
            InCombatLockdown = function() return true end
            GearReads = 0
            GetInventoryItemLink = function() GearReads = GearReads + 1 end
        """)
        self.assertIn("out of combat", self.gear("survival"))
        self.assertEqual(self.game.G.GearReads, 0)

    def test_legacy_balanced_plan_does_not_recommend_the_missing_goal(self):
        self.load([dict(label="Ghamoo-ra", samples=1, gear=dict(tested=1, lines=["Legacy swap"]))])
        self.assertIn("Legacy swap", self.gear("balanced ghamoora"))
        missing = self.gear("damage ghamoora")
        self.assertIn("no damage score", missing)
        self.assertIn("/fpl gear balanced Ghamoo-ra", missing)
        self.assertNotIn("Try /fpl gear damage", missing)

    def test_profiles_without_plans_do_not_hide_scored_encounters(self):
        self.load([dict(label="Old profile", samples=1), self.profile()])
        self.assertIn("Healing trinket", self.gear("survival"))

    def test_only_extra_sets_preserve_limited_search_and_encounter_filter(self):
        plan = dict(tested=3, exact=False, objectives=dict(damage=dict(lines=["Damage +2%"])))
        self.load([], extra_sets=[dict(label="5+ attackers", samples=3, gear=plan), self.profile()])
        output = self.gear("damage 5+")
        self.assertIn("limited search", output)
        self.assertIn("Damage +2%", output)
        self.assertNotIn("2-4 attackers", output)
        self.assertIn("/fpl gear damage 5+ attackers", self.gear("survival 5+"))

    def test_omitted_legacy_encounters_respect_the_filter(self):
        self.load([self.profile()], omitted={"Ghamoo-ra": "No weights", "Other": "Missing"})
        self.assertNotIn("Ghamoo-ra", self.gear("survival 2-4"))
        output = self.gear("balanced ghamoora")
        self.assertIn("Ghamoo-ra unavailable", output)
        self.assertNotIn("No recorded encounter", output)
        self.assertNotIn("Other", output)
