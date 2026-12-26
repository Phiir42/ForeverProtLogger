"""Every effect line the gear scores meet is counted or has a stated reason not to be (model/item_effects.py,
model/line_values.py), and biome lines count by the encounter's zone (config/biomes.yaml, model/biomes.py)."""
from pathlib import Path
import unittest

import yaml

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from model import biomes
from model import encounter_scores
from pipeline import fpl_common
from pipeline import fpl_items
from pipeline import score_tables
from model import item_catalog
from model import item_effects as ie
from model import line_values

CANDIDATES = Path(__file__).resolve().parents[1] / "config" / "candidates"
JEWEL = ("Equip: Increases damage and healing done by magical spells and effects by up to 8. This effect is tripled in "
         "Forest and Grassland areas.")
RUNE = "Equip: +14 Attack Power. This effect is tripled in Forest and Grassland areas."
# Candidate-list lines no rule reads, each with the reason.
UNREAD = {
    "Use: absorbs 600 magic damage (5 min cooldown)":
        "shorthand from the 45-52 list; the Forever tooltip of Dragonscale Breastplate is not on hand",
}
# The stats the rate model weighs on every profile (a built table's "weights" keys).
MODEL_STATS = {"Agility", "Arcane resistance", "Armor", "Attack power", "Block (1%)", "Block value", "Crit (1%)",
               "Defense", "Dodge (1%)", "Expertise (1%)", "Fire resistance", "Frost resistance", "Hit (1%)",
               "Intellect", "MP5", "Nature resistance", "Parry (1%)", "Shadow resistance", "Spell crit (1%)",
               "Spell power", "Spirit", "Stamina", "Strength"}


def rates(zone="", **kw):
    r = dict(hits=1.0, spells=0.2, attacks=1.2, struck=1.0, blocks=0.3, weapon_speed=2.0, t_pull=40.0,
             interval=80.0, n_mobs=1, types={"Humanoid": 0.5, "Undead": 0.3, "Beast": 0.2}, defaults=ie.DEFAULTS,
             phys_dps=30.0, magic_dps=5.0, magic_hits=0.1, mag_shares={"Fire": 0.5}, raw_hit=150.0, landed_hit=60.0,
             mana_cost=100.0, spell_casts=0.3, feared_s=0.0, fear_pulls=0.0, boss=True, biomes=biomes.biomes_of(zone))
    r.update(kw)
    return r


def candidate_lines():
    for path in sorted(CANDIDATES.glob("*.yaml")):
        for it in (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("items") or []:
            for text in it.get("unscored") or []:
                if not text.startswith("Set bonuses of "):
                    yield it["name"], text


class Biomes(unittest.TestCase):
    def test_a_flat_reduction_comes_off_before_armor(self):
        line, = ie.parse("Equip: When struck in combat has a 6% chance to reduce all damage taken by 51 for 10 sec. (30s cooldown)")

        def saved(**kw):
            r = rates(magic_hits=0.0, **kw)
            return ie._absorb(line, r, 0.0)["Absorb per s"] / ie.uptime(line, r)
        self.assertAlmostEqual(saved(), 51 * 60 / 150)                                  # armor lets 40% through
        self.assertAlmostEqual(saved(raw_hit=60.0, landed_hit=24.0), 30 * 24 / 60)      # half of a small hit

    def test_zones_from_the_wowhead_forever_guide(self):
        self.assertEqual(biomes.biomes_of("Maraudon"), ("marsh and swamp", "haunted", "cavernous or underground"))
        self.assertIn("forest and grassland", biomes.biomes_of("Dire Maul"))
        self.assertIn("forest and grassland", biomes.biomes_of("The Hinterlands"))
        self.assertEqual(biomes.biomes_of("Sunken Temple"), biomes.biomes_of("The Temple of Atal'Hakkar"))
        self.assertEqual(biomes.biomes_of("Nowhere"), ())
        self.assertTrue(biomes.in_biome("Underground", biomes.biomes_of("Maraudon")))

    def test_guard_captain_trinkets_triple_in_forest_and_grassland(self):
        for line, stat, n in ((JEWEL, "Spell power", 8.0), (RUNE, "Attack power", 14.0)):
            (e,) = ie.parse(line)
            self.assertEqual((e["zone_bonus"], e["zone_mult"]), ("Forest and Grassland", 3.0))
            self.assertEqual(ie.equivalents(e, rates("Maraudon")), {stat: n})
            self.assertEqual(ie.equivalents(e, rates("Dire Maul")), {stat: 3 * n})
            self.assertEqual(ie.equivalents(e, rates()), {stat: n})     # unknown zone: the base value

    def test_golden_banana_is_stronger_and_longer_in_forest_and_grassland(self):
        """Item 270226: 16 to all stats for 15 s, 32 for 30 s in Forest and Grassland. Only the amount was doubled."""
        (e,) = ie.parse("Use: Increases all attributes by 16 for 15 sec. Effect and duration are doubled in Forest and "
                        "Grassland areas. (5 Min Cooldown)")
        self.assertEqual((e["seconds"], e["cooldown_s"]), (15.0, 300.0))
        there, elsewhere = (ie.equivalents(e, rates(zone, t_pull=40.0)) for zone in ("Dire Maul", "Maraudon"))
        self.assertEqual(sorted(elsewhere), ["Agility", "Intellect", "Spirit", "Stamina", "Strength"])
        self.assertAlmostEqual(elsewhere["Stamina"], 16 * ie.USE_POLICY["defensive"][0][1][0] * 15 / 40)
        self.assertAlmostEqual(there["Stamina"], 4 * elsewhere["Stamina"])
        # A pull shorter than the longer buff cuts it.
        self.assertAlmostEqual(ie.equivalents(e, rates("Dire Maul", t_pull=20.0))["Stamina"],
                               32 * ie.USE_POLICY["defensive"][0][1][0])

    def test_an_effect_only_in_a_biome_counts_only_there(self):
        (e,) = ie.parse("Equip: Restores 4 Mana per 5 sec in Forest and Grassland areas.")
        self.assertEqual(ie.equivalents(e, rates("Maraudon")), {})
        self.assertEqual(ie.equivalents(e, rates("Krol'dok Stronghold")), {"MP5": 4.0})

    def test_a_biome_line_on_worn_gear_is_not_also_counted_from_its_stat_token(self):
        item = dict(name="Jewel of the Guard Captain", item_id=270225, stats={"ITEM_MOD_SPELL_POWER_SHORT": 8},
                    tooltip=[dict(l="Jewel of the Guard Captain"), dict(l=JEWEL)])
        consts = fpl_common.load_constants()
        rec = fpl_items.item_record(item, consts, {}, 51)
        self.assertNotIn("Spell power", rec["stats"])
        self.assertEqual([e["stats"] for e in rec["effects"]], [{"Spell power": 8.0}])
        self.assertEqual(rec["unscored"], [])


class EveryLineCounted(unittest.TestCase):
    def test_every_candidate_line_is_read_or_has_a_reason(self):
        unread = []
        for name, text in candidate_lines():
            line = text if text.startswith(("Equip:", "Use:", "Chance on hit:", "Set:", "(")) else "Equip: " + text
            if not ie.parse(line) and not any(rx.search(line) for rx in fpl_items.OTHER_READERS) \
                    and text not in UNREAD:
                unread.append(f"{name}: {text}")
        self.assertEqual(unread, [], "give item_effects a rule, or a NO_VALUE reason")

    def test_every_line_of_every_forever_item_is_read_or_has_a_reason(self):
        """Every effect line and set bonus of the catalog (config/items/forever_items.json.gz: every wearable item in
        Forever's game files, unlisted ones included) is read by item_effects, a stat line reader, or named with
        the reason it has no fight value."""
        catalog = item_catalog.read()
        lines = {line for it in catalog["items"] + catalog["unlisted"] for line in it.get("lines") or []}
        lines |= {f"({n}) Set: {text}" for s in catalog["sets"].values() for n, text in s["bonuses"]}
        unread = sorted(line for line in lines if not ie.parse(line)
                        and not any(rx.search(line) for rx, _ in fpl_items.EQUIP_LINES)
                        and not any(rx.search(line) for rx in fpl_items.OTHER_READERS))
        self.assertGreater(len(lines), 1000)
        self.assertEqual(unread, [], "give item_effects or item_effect_rules a rule, or a reason")

    def test_catalog_lines_near_your_level_have_a_value_or_a_reason_for_the_addon(self):
        weights = {s: 1.0 for s in (*MODEL_STATS, "Shield spike damage")}
        channels = {k: 1.0 for k in encounter_scores.EFFECT_UNITS}
        inputs = dict(ASSUMPTIONS=dict(ITEM_RATES=rates("Maraudon", max_health=4000)), CHAR=dict(LEVEL=51))
        values = line_values.values_for(inputs, weights, channels)
        self.assertEqual([key for key, _ in line_values.known_lines(51) if key not in values], [])
        self.assertGreater(len(values), len(line_values.known_lines()))       # the catalog adds lines
        reasons = line_values.line_reasons(51)
        self.assertFalse(set(reasons) & set(values))
        self.assertEqual(reasons["Equip: Reduces the hit chance of Charm effects against you by 10%."],
                         "charm resistance (charms on you are not modeled)")

    def test_a_use_that_raises_block_value_is_read(self):
        (e,) = ie.parse("Use: Increases the block value of your shield by 235 for 20 sec. (2 Min Cooldown)")
        self.assertEqual((e["stats"], e["seconds"], e["cooldown_s"]), ({"Block value": 235.0}, 20.0, 120.0))

    def test_a_trinket_keeps_its_value_when_you_outlevel_it(self):
        lines = [key for key, _ in line_values.known_lines(60)]
        self.assertTrue(any(key.startswith("Use: Increases all attributes by 16 for 15 sec.") for key in lines))

    def test_the_addon_finds_lines_as_the_game_prints_them(self):
        """A candidate list writes "(15s cooldown)" behind a line for the model. The game doesn't, so the addon, which
        looks for the whole line, counted nothing for it."""
        inputs = {"CHAR": {"LEVEL": 54}, "ASSUMPTIONS": {"ITEM_RATES": rates()}}
        values = line_values.values_for(inputs, {s: 1.0 for s in MODEL_STATS},
                                        {k: 1.0 for k in encounter_scores.EFFECT_UNITS})
        energize = ("Equip: When struck in combat, has a chance to energize you for 66 to 110 mana. This effect cannot "
                    "occur more than once every 15 sec.")
        self.assertGreater(values[energize], 0)
        self.assertEqual([key for key in values if key.endswith("s cooldown)")], [])

    def test_each_saved_line_has_an_expected_error_for_the_addon(self):
        """The addon showed a line's value with no error of its own, so its margin was too small for "Uncertain"."""
        weights = {s: 2.0 for s in MODEL_STATS}
        channels = {k: 2.0 for k in encounter_scores.EFFECT_UNITS}
        inputs = {"CHAR": {"LEVEL": 54}, "ASSUMPTIONS": {"ITEM_RATES": rates("Maraudon")}}
        got = line_values.errors_for(inputs, weights, channels, {"Attack power": 0.5})
        place = line_values.line_index(54)
        self.assertEqual(len(got), len(place))
        self.assertEqual(sorted(place.values()), list(range(1, len(got) + 1)))      # Lua counts places from 1
        values = line_values.values_for(inputs, weights, channels)
        beasts = "Equip: +18 Attack Power against Beasts."
        self.assertAlmostEqual(got[place[beasts] - 1], values[beasts] / 2 * 0.5, places=1)
        # A proc whose rate is assumed carries the error of that rate, also where no weight has an error.
        effects = dict(line_values.known_lines(54))
        assumed = [k for k, e in effects.items() if len(e) == 1 and ie.rate_sd(e[0]) * values.get(k, 0) > 0.1]
        self.assertTrue(assumed)
        for key in assumed:
            self.assertGreater(got[place[key] - 1], 0, key)

    def test_a_catalog_items_bonus_against_one_creature_type_has_a_value(self):
        """Shard of the Splithooves read "Not counted: +21 Attack Power against Demons" in game: the catalog holds the
        bonus as a number beside the item's stats, not as a line."""
        shard = "Equip: +21 Attack Power against Demons."
        lines = dict(line_values.known_lines(55))
        self.assertIn(shard, lines)
        self.assertEqual(ie.stats_for(lines[shard], rates(types={"Demon": 0.5})), {"Attack power": 10.5})
        self.assertEqual(ie.stats_for(lines[shard], rates(types={"Beast": 1.0})), {})
        for it in item_catalog.read()["items"]:
            for line in item_catalog.conditional_lines(it):
                for effect in ie.parse(line) or [{}]:
                    self.assertIn(effect.get("only_vs"), it["stats_vs"], line)

    def test_every_line_the_model_reads_has_a_value_for_the_addon(self):
        """line_values.values_for drops a line whose stats have no weight; with every model stat and item channel
        weighed, none may drop, so the in-game estimate never shows a read line as not counted."""
        weights = {s: 1.0 for s in MODEL_STATS}
        channels = {k: 1.0 for k in encounter_scores.EFFECT_UNITS}
        inputs = dict(ASSUMPTIONS=dict(ITEM_RATES=rates("Maraudon")))
        values = line_values.values_for(inputs, weights, channels)
        missing = [key for key, _ in line_values.known_lines() if key not in values]
        self.assertEqual(missing, [])
        self.assertIn("Equip: +18 Attack Power against Beasts.", values)
        self.assertNotIn("(Proc chance", " ".join(values))     # keys are the game's text, without Wowhead's tail


class Judgements(unittest.TestCase):
    """Lines whose tooltip leaves a number out (model/item_judgements.py): valued by a stated assumption, with a wide
    error so that the score doesn't call them better than a close alternative."""

    def value(self, line, **kw):
        effects = ie.parse(line)
        for e in effects:
            self.assertGreaterEqual(ie.rate_sd(e), 0.5, line)
        return ie.stats_for(effects, rates(**{"boss": False, **kw}))

    def test_force_reactive_disk_deals_its_damage_at_every_block_to_the_enemies_near(self):
        line = ("Equip: When the shield blocks, it releases an electrical charge that damages all nearby enemies. This "
                "also has a chance of damaging the shield.")
        self.assertAlmostEqual(self.value(line, n_mobs=3)["Item magic damage per s"], 25 * 3 * 0.3)

    def test_summoned_helpers_fight_for_their_time_inside_the_pull(self):
        barov = "Use: Calls forth 3 servants of the House Barov that will fight, cook, and clean for you. (6 Min Cooldown)"
        uses = ie.policy_uses(360, "target", "5+")
        self.assertAlmostEqual(self.value(barov, n_mobs=5)["Guardian damage per s"], uses * 3 * 32.5 / 2 * 20 / 40)
        hound = "Use: Summons a tracking hound that will protect you for 3 min. (10 Min Cooldown)"
        self.assertAlmostEqual(self.value(hound, n_mobs=5)["Guardian damage per s"],
                               ie.policy_uses(600, "target", "5+") * 25)
        chicken = ("Use: Creates a Battle Chicken that will fight for you for 1.5 min or until it is destroyed. (30 Min "
                   "Cooldown)")
        self.assertGreater(self.value(chicken, n_mobs=5)["Guardian damage per s"], 0)

    def test_effects_on_one_creature_type_count_at_its_share(self):
        corpse = ("Use: Releases the spirit from an Undead corpse within 10 yds, laying it to rest and restoring 878 to "
                  "988 Health. (5 Min Cooldown)")
        per_pull = 933 * ie.policy_uses(300, "defensive", "5+")
        self.assertAlmostEqual(self.value(corpse, n_mobs=5)["Proc healing per s"], 0.3 * per_pull / 40)
        self.assertEqual(self.value(corpse, boss=True), {})
        shard = ("Equip: Restores 235 Mana when you kill a Dragonkin that gives experience. This effect cannot occur more "
                 "than once every 10 sec.")
        self.assertEqual(self.value(shard), {})
        few, many = (self.value(shard, n_mobs=n, types={"Dragonkin": 1.0})["MP5"] for n in (2, 9))
        self.assertAlmostEqual(few, 235 / 2 * 2 / 40 * 5)
        self.assertAlmostEqual(many, 235 / 2 / 10 * 5)

    def test_an_insignia_shortens_fears_and_a_libram_heals_you(self):
        insignia = "Use: Dispels all Fear, Polymorph and Stun effects. (5 Min Cooldown)"
        self.assertEqual(self.value(insignia), {})
        self.assertGreater(self.value(insignia, n_mobs=5, feared_s=1.0, fear_pulls=0.2)["Threat (%)"], 0)
        libram = "Equip: Causes Judgement to heal all nearby party members for 23 to 28."
        self.assertAlmostEqual(self.value(libram)["Use healing per s"], 2.55)

    def test_a_struck_by_spell_line_counts_only_on_the_spells_that_hit_you(self):
        plate = ("Equip: When struck by a non-periodic damage spell you have a 30% chance of getting a 6 sec spell shield "
                 "that absorbs 300 to 500 of that school of damage.")
        # 5 magic damage a second for 6 s is less than the shield holds.
        got = self.value(plate)["Absorb per s"]
        self.assertGreater(got, 0)
        self.assertLessEqual(got, 6 * 5 * 0.3 * 0.15)

    def test_the_part_beyond_a_plain_stat_is_added_to_it_once(self):
        line = "Equip: +38 Attack Power. In Haunted areas, gain an additional 12 Attack Power."
        (e,) = ie.parse(line)
        self.assertEqual(ie.equivalents(e, rates("Maraudon")), {"Attack power": 12.0})
        self.assertEqual(ie.equivalents(e, rates()), {})
        ring = dict(name="Loop of Lingering Echoes", item_id=278433, stats={"ITEM_MOD_ATTACK_POWER_SHORT": 38},
                    tooltip=[dict(l="Loop of Lingering Echoes"), dict(l=line)])
        rec = fpl_items.item_record(ring, fpl_common.load_constants(), {}, 60)
        self.assertEqual((rec["stats"]["Attack power"], len(rec["effects"]), rec["unscored"]), (38, 1, []))

    def test_a_bonus_against_one_creature_type_is_not_a_permanent_stat(self):
        """Shard of the Splithooves counted its 21 Attack Power against every enemy, and its stat token as not scored."""
        shard = dict(name="Shard of the Splithooves", item_id=10659,
                     stats={"ITEM_MOD_MANA_REGENERATION_SHORT": 6, "ITEM_MOD_HEALTH_REGEN_SHORT": 6,
                            "ITEM_MOD_ATTACK_POWER_VS_DEMON_SHORT": 21},
                     tooltip=[dict(l=line) for line in (
                         "Shard of the Splithooves", "Equip: Restores 6 Mana per 5 sec.",
                         "Equip: Restores 6 Health per 5 sec.", "Equip: +21 Attack Power against Demons.")])
        rec = fpl_items.item_record(shard, fpl_common.load_constants(), {}, 55)
        self.assertEqual((rec["stats"], rec["unscored"]), ({"MP5": 6}, []))
        self.assertEqual([(e["kind"], e.get("only_vs")) for e in rec["effects"]], [("heal", None), ("stats", "Demon")])
        # The addon's estimate notes every token it has no weight for, unless this list says a line covers it.
        self.assertLessEqual({"ITEM_MOD_HEALTH_REGEN_SHORT", "ITEM_MOD_ATTACK_POWER_VS_DEMON_SHORT"},
                             set(score_tables.stats_twice(fpl_common.load_constants())))


class ControlAndSummons(unittest.TestCase):
    def test_physical_damage_at_a_block_is_priced_as_a_shield_spike(self):
        """It passes the enemy's armor (779 logged hits of 25.0 from a line of 20 to 30). Other schools keep their channel."""
        r = ie.rates({"CHAR": {}, "FIGHT": {"N_MOBS": 3, "MOB_SPEED": 2.0}, "ASSUMPTIONS": {}})
        line = "Equip: Deals 20 to 30 {} damage every time you block."
        self.assertEqual({k: round(v, 9) for k, v in ie.stats_for(ie.parse(line.format("Physical")), r).items()},
                         {"Shield spike damage": 25})
        self.assertAlmostEqual(ie.stats_for(ie.parse(line.format("Holy")), r)["Item Holy damage per s"],
                               25 * r["blocks"])

    def test_silence_stops_spell_damage_and_disarm_half_of_an_armed_enemys_swings(self):
        r = rates(n_mobs=2, boss=False, phys_dps=30.0, magic_dps=10.0)
        silence = ie.stats_for(ie.parse("Chance on hit: Silences an enemy, preventing it from casting spells for "
                                        "6 sec."), r)["Incoming damage (%)"]
        disarm = ie.stats_for(ie.parse("Chance on hit: Disarm target's weapon for 6 sec."), r)["Incoming damage (%)"]
        # the same uptime on one of two enemies: a quarter of the damage is spells; half of the enemies are
        # Humanoids, which lose half their swings' damage
        self.assertAlmostEqual(silence / disarm, 0.25 / (0.75 * 0.5 * 0.5))
        # Inside dungeons only the Undead and Demon shares are known, which read as no Humanoid at all: half of the rest.
        for types, armed in ((dict(Undead=0.2, Demon=0.0), 0.4), (dict(Humanoid=0.7, Beast=0.3), 0.7), (dict(Beast=1.0), 0)):
            typed = ie.stats_for(ie.parse("Chance on hit: Disarm target's weapon for 6 sec."), dict(r, types=types))
            self.assertAlmostEqual(typed.get("Incoming damage (%)", 0.0), disarm * armed / 0.5)
        self.assertLess(silence, 0)
        self.assertEqual(ie.stats_for(ie.parse("Chance on hit: Disarm target's weapon for 6 sec."),
                                      rates(n_mobs=1, boss=True)), {})

    def test_a_mana_spring_totem_gives_its_mana_and_a_decoy_has_no_value_for_a_tank(self):
        totem = ie.parse("Use: Summons a Mana Spring Totem for 24 sec, restoring 33 Mana every 2 sec to party members "
                         "within 30 yards. (10 Min Cooldown)")
        self.assertEqual((totem[0]["kind"], totem[0]["amount"]), ("mana", 396.0))
        decoy = ie.parse("Use: Deceive enemies with a look-alike, causing nearby creatures to attack it for 15 sec. "
                         "(10 Min Cooldown)")
        self.assertEqual(decoy[0]["reason"], "pulls enemies off you (a tank doesn't use it)")


    def test_percent_of_spirit_and_armor_count_as_points_of_your_totals(self):
        r = rates(char={"SPI": 90, "ARMOR": 4000}, max_health=4000)
        self.assertEqual(ie.stats_for(ie.parse("Equip: Increases Spirit by 5%."), r), {"Spirit": 4.5})
        self.assertEqual(ie.stats_for(ie.parse("Equip: Increases your Armor contribution from items by 4%."), r),
                         {"Armor": 160.0})

    def test_a_spell_damage_taken_debuff_counts_as_threat_on_its_target(self):
        line = "Chance on hit: Spell damage taken by target increased by 15% for 5 sec."
        one, three = (ie.stats_for(ie.parse(line), rates(n_mobs=n))["Threat (%)"] for n in (1, 3))
        self.assertGreater(one, 0)
        self.assertAlmostEqual(three, one / 3)



class HitRates(unittest.TestCase):
    def hits(self, attackers, **talents):
        inputs = dict(CHAR=dict(SPEED=1.9, DEF=300, LEVEL=54, DODGE=12, PARRY=14), TALENTS=talents,
                      FIGHT=dict(N_MOBS=attackers, MOB_SPEED=2.0, MOB_LVL=54, BEHIND=0.2),
                      ASSUMPTIONS=dict(MOB_DODGE=5, MOB_PARRY=4, HSTRIKE_CD_TRUE=7))
        r = ie.rates(inputs)
        return 60 * r["hits"], 60 * r["struck"]

    def test_reckonings_attacks_roll_weapon_procs(self):
        # 240 logged minutes at level 48 and above had 74.9 landed hits a minute at 54 enemy swings that struck you.
        hits, struck = self.hits(2.5, RECK_BLOCK=0.4, RECK_CRIT=1.0)
        self.assertAlmostEqual(struck, 54, delta=2)
        self.assertAlmostEqual(hits, 74.9, delta=9)
        self.assertLess(self.hits(2.5)[0], 56)

    def test_more_attackers_bring_more_extra_attacks_up_to_the_lockout(self):
        one, three, six = (self.hits(n, RECK_BLOCK=0.4, RECK_CRIT=1.0)[0] for n in (1, 3, 6))
        self.assertLess(one, three)
        self.assertLess(three, six)
        self.assertLess(six - three, 3 * (three - one) / 2)

if __name__ == "__main__":
    unittest.main()
