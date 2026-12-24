"""Check the armor kit scores against the prep list in the mock client."""
from unittest.mock import patch

import checkout_paths  # noqa: F401
from pipeline import generated
from pipeline import score_tables as scores
from harness import Game
from test_model_modes import inputs_file
from test_rotation_display import Base


def build_cache(db):
    consts = scores.fpl_common.load_constants()
    snap = scores.fpl_sv.snapshots(db)[-1]
    level = scores.fpl_sv.level_of(snap)
    items = scores.fpl_items.items_section(db, snap, consts, {})
    data = inputs_file(snapshot=dict(id=snap["id"], date=snap["date"], hash=snap["hash"], level=level),
                       items=items, selection=dict(pull_levels=[level]))
    observations = [(dict(index=1, start_mana=.5, length=30), dict(zone="Dungeon", n_attackers=3))]
    with patch.object(scores, "match_recordings", return_value=observations), \
            patch.object(scores, "encounter_inputs", return_value=(dict(N_MOBS=3), [], [(.5, 30)])):
        return scores.build(data, db, consts)


class ConsumableScoring(Base):
    def test_detailed_level_matches_the_prep_list_and_preserves_a_better_enchant(self):
        self.g = game = Game()
        self.install()
        for slot, loc, base, detailed in [(5, "INVTYPE_CHEST", 24, 25), (8, "INVTYPE_FEET", 25, 24)]:
            item = dict(id=300000 + slot, name=loc, loc=loc, q=2, classID=4, subID=4, ilvl=base,
                        detailed=[detailed, False, base], sell=1, tip=[[loc], ["Enchanted: +30 Stamina"]])
            game.equip(slot, game.to_lua(item), 999)
        kit = dict(id=252462, name="Mystic Thick Armor Kit", q=1, ilvl=40, icon=1234,
                   classID=0, subID=5, stack=20, sell=1)
        game.setBagItem(0, 11, game.to_lua(kit), 2)
        game.login()
        cache = build_cache(game.db())
        kits = cache["profiles"][0]["kits"]
        self.assertIn(5, kits)
        self.assertLess(kits[5]["value"], 0)
        self.assertNotIn(8, kits)
        game.lua.execute("FPLGearScores = " + generated.lua(cache))
        game.setInstance(game.to_lua({"name": cache["zone"]}))

        game.ns.rotation.R.remind("kit", True)      # reminders are opt-in

        def reminders():
            game.advance(1.5)
            return {e[2] for e in game.ns.rotationView.state.notes.values() if e[1] == "prep"}

        self.assertEqual(reminders(), {"Armor kit: legs (2 in bags)", "Armor kit: hands (2 in bags)"})
        game.setInstance(game.to_lua({"name": "Another dungeon"}))
        # the scored zone's weights still apply elsewhere, so the better chest enchant stays
        self.assertEqual(reminders(), {"Armor kit: legs (2 in bags)", "Armor kit: hands (2 in bags)"})
        game.setInstance(game.to_lua({"name": cache["zone"]}))
        game.setBagItem(0, 11, 252462, 1)
        self.assertEqual(reminders(), {"Armor kit: legs (1 in bags)", "Armor kit: hands (1 in bags)"})
        game.setBagItem(0, 11, None)
        self.assertEqual(reminders(), set())
        self.assertEqual(game.errors, [])

    def test_hidden_level_does_not_abort_other_scores(self):
        db = Game().login().db()
        gear = {r["slot"]: r for r in scores.fpl_sv.snapshots(db)[-1]["equipped"]}
        gear[7].update(item_level="<secret>", detailed_ilvl=25)
        gear[8].update(item_level=40, detailed_ilvl="<secret>")
        gear[10].pop("detailed_ilvl")
        gear[10]["item_level"] = "<secret>"
        cache = build_cache(db)
        kits = cache["profiles"][0]["kits"]
        self.assertIn(7, kits)
        self.assertNotIn(8, kits)
        self.assertNotIn(10, kits)
        self.assertIn(10, cache["equipped"])
        generated.lua(cache)

    def test_base_level_is_available_for_older_records_only_when_readable(self):
        worn = [dict(slot=slot, link=f"item:{slot}:0", item_level=level)
                for slot, level in [(5, 25), (7, "<secret>"), (8, None), (10, float("nan"))]]
        kits = scores.kit_values(worn, {"Spell power": 1, "Armor": .1})
        self.assertEqual(set(kits), {5})
