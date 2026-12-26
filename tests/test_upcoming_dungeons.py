"""Projected pulls of unrecorded dungeons, on synthetic history and a small catalog."""
import math
import tempfile
import unittest
from pathlib import Path

import checkout_paths  # noqa: F401
from pipeline import enemy_lifetimes
from pipeline import rotation_cumulative as rc
from pipeline import trash_magic
from pipeline import upcoming_dungeons as up

KINDS = dict(curve=[3.0, 0.045], hit_shift=0.0, speed=2.0, uptime=0.7, kinds={})


def enemy(name="Raider", hp=6000, level=45, mine=2000, party=4000, raw=250, kill_by_party=True):
    """An enemy killed at 20 s: your hits at 5 s and the party's at 10 s and 20 s, the last one with 100 overkill."""
    first = party / 2
    events = [(5.0, True, mine, -1), (10.0, False, first, -1),
              (20.0, not kill_by_party, party - first + 100, 100)]
    if not kill_by_party:
        events = [(5.0, False, party, -1), (20.0, True, mine + 100, 100)]
    return dict(id=1, name=name, hp=hp, level=level, first=0.0, focus=0.0, switches=[0.0], unit=0, life=20.0,
                health_events=events, heals=[], corrections=[], sides=[False] * 8, swing_bases=[raw] * 8,
                swing_times=[2.0 * k for k in range(8)], raw=raw, other=[(3.0, 40)], armor=3000, damage=1600,
                peak=300, rolls=8, misses=1)


def row(profile="2–4", level=45, enemies=None, t0=0.0):
    enemies = enemies if enemies is not None else [enemy(), enemy(name="Caster", hp=5000, mine=1000, party=4000)]
    return dict(profile=profile, level=level, seconds=20.0, enemies=enemies, t0=t0, index=int(t0), mana=1500, end=900,
                cap=2000, swings=16, raw=250, other_hits=[(3.0, 40)], zone="Old Dungeon",
                lf=dict(n=1, damage=10, shield=8))


CATALOG = {
    "Near Dungeon": [dict(id=101, name="Brute", level=50, elite=True, boss=False, hp=6000),
                     dict(id=102, name="Shaman", level=51, elite=True, boss=False, hp=None),
                     dict(id=103, name="Chief", level=52, elite=True, boss=True, hp=20000)],
    "Far Dungeon": [dict(id=201, name="Giant", level=60, elite=True, boss=False, hp=9000)],
    "Old Dungeon": [dict(id=301, name="Raider", level=45, elite=True, boss=False, hp=4600)],
}


class Catalog(unittest.TestCase):
    def test_alcaz_health_is_in_combat_units_and_unavailable_to_its_own_holdout(self):
        def alcaz(before=None):
            return {c["id"]: c for c in up.load_catalog(before=before)["Alcaz Prison"]}
        prior = alcaz("2026-12-15T19:44:04")
        self.assertEqual(prior[255702]["level"], 52)
        self.assertFalse(any("samples" in c for c in prior.values()))
        current = alcaz()
        self.assertEqual(sum(n for c in current.values() for _, _, _, n in c.get("samples", [])), 200)
        self.assertIn((271784, 48, 8311, 3), current[255377]["samples"])
        boss = current[255702]
        self.assertEqual(boss["level"], 53)
        template = dict(enemy(), spells={"Unrelated ability": 1})
        projected = up.project_enemy(template, boss, KINDS, up.hp_fit(up.load_catalog(), KINDS))
        self.assertEqual(projected["spells"], {})
        self.assertEqual(template["spells"], {"Unrelated ability": 1})
        self.assertAlmostEqual(projected["hp"], 33170)
        self.assertTrue(enemy_lifetimes.reproducible(dict(enemies=[projected], roster=[projected])))

    def test_alcaz_reveal_form_does_not_add_another_boss_to_the_rotation(self):
        catalog = up.load_catalog()
        boss = row(profile="Boss", enemies=[enemy(name="Boss")])
        projected = up.project("Alcaz Prison", catalog["Alcaz Prison"], [("s", boss)] * 10,
                               KINDS, up.hp_fit(catalog, KINDS))
        names = [r["profile"] for r in projected["rows"]]
        self.assertNotIn("Zarla Ober", names)
        self.assertEqual(names.count("Blazeroar"), 2)

    def test_reads_the_shipped_list(self):
        catalog = up.load_catalog()
        self.assertIn("Maraudon", catalog)
        self.assertTrue(any(not c["elite"] for c in catalog["Blackrock Depths"]))
        bosses = {c["name"] for c in catalog["Scholomance"] if c["boss"]}
        self.assertIn("Darkmaster Gandling", bosses)

    def test_classic_dungeons_of_level_50_and_up_list_their_ordinary_creatures(self):
        # Without one, an ordinary enemy of the template pulls stays a creature of the old dungeon (_Projection.pick).
        catalog = up.load_catalog()
        for dungeon in ("Blackrock Depths", "Blackrock Spire", "Dire Maul", "Scholomance", "Stratholme"):
            with self.subTest(dungeon=dungeon):
                placed = [c for c in catalog[dungeon] if not c["elite"] and c["spawns"] > 0]
                self.assertTrue(placed)
                self.assertTrue(all(c["hp"] and c["health_multiplier"] for c in placed))

    def test_creatures_of_the_level_58_dungeons_have_a_health(self):
        catalog = up.load_catalog()
        for dungeon in ("Dire Maul", "Scholomance", "Stratholme"):
            self.assertEqual([c["name"] for c in catalog[dungeon] if not c["hp"]], [], dungeon)

    def test_trash_placed_many_times_is_not_a_boss(self):
        trash = [dict(id=i, name=f"Guard {i}", elite=True, boss=False, hp=7000, spawns=9.0) for i in range(4)]
        big = dict(id=9, name="Construct", elite=True, boss=False, hp=15000, spawns=12.0)
        named = dict(id=10, name="Wing boss", elite=True, boss=False, hp=15000, spawns=1.0)
        self.assertEqual(up.bosses([*trash, big, named]), [named])
        spire = {c["name"] for c in up.bosses(up.load_catalog()["Blackrock Spire"])}
        self.assertNotIn("Rage Talon Dragon Guard", spire)
        self.assertIn("Overlord Wyrmthalak", spire)

    def test_five_player_pulls_leave_out_the_ten_player_spire(self):
        catalog = up.load_catalog()
        spire = catalog["Blackrock Spire"]
        self.assertEqual(up.UPPER_SPIRE - {c["name"] for c in spire}, set())
        fit = up.hp_fit(catalog, KINDS)
        out = up.project("Blackrock Spire", spire, [("s", row(t0=float(i))) for i in range(60)], KINDS, fit)
        met = {e["name"] for r in out["rows"] for e in r["enemies"]}
        self.assertEqual(met & up.UPPER_SPIRE, set())
        self.assertIn("Bloodaxe Veteran", {c["name"] for c in spire} - up.UPPER_SPIRE)

    def test_parses_lines_and_names_bosses(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "npcs.txt"
            path.write_text("# comment\nzone|id|name|min|max|cls|boss|hp\n2100|1|A|46|48|1|0|5000\n"
                            "2057|2|Rattlegore|61|61|1|0|\n9999|3|Elsewhere|50|50|1|0|1\n", encoding="utf-8")
            catalog = up.load_catalog(path)
        self.assertEqual(catalog["Maraudon"][0], dict(id=1, name="A", level=47, elite=True, boss=False, hp=5000))
        self.assertTrue(catalog["Scholomance"][0]["boss"])
        self.assertEqual(set(catalog), {"Maraudon", "Scholomance"})


class Projection(unittest.TestCase):
    def setUp(self):
        self.fit = dict(ratio=1.3, pairs=10, curve=(7.6, 0.02))

    def test_party_hits_grow_so_the_kill_time_holds(self):
        e = enemy()
        out = up.project_enemy(e, CATALOG["Near Dungeon"][0], KINDS, self.fit)
        self.assertAlmostEqual(out["hp"], 6000 * 1.3)
        mine = [a for _, m, a, _ in out["health_events"] if m]
        self.assertEqual(mine, [2000])
        effective = sum(a for _, _, a, _ in out["health_events"]) - out["health_events"][-1][3]
        self.assertAlmostEqual(effective, out["hp"])
        self.assertEqual(enemy_lifetimes.replay_death(out), 20.0)

    def test_an_enemy_only_you_hit_keeps_its_health(self):
        e = enemy(mine=6000, party=0)
        e["health_events"] = [(5.0, True, 3000, -1), (20.0, True, 3100, 100)]
        out = up.project_enemy(e, CATALOG["Near Dungeon"][0], KINDS, self.fit)
        self.assertEqual(out["hp"], 6000)
        self.assertEqual(out["health_events"], e["health_events"])

    def test_unseen_creature_grows_the_replaced_hit_by_level(self):
        out = up.project_enemy(enemy(level=45, raw=250), CATALOG["Near Dungeon"][1], KINDS, self.fit)
        grow = math.exp(0.045 * 6)
        self.assertAlmostEqual(out["raw"], 250 * grow)
        self.assertAlmostEqual(out["swing_bases"][0], 250 * grow)
        self.assertAlmostEqual(out["kind"]["hit"], 250 * grow)
        self.assertIsNone(out["armor"])
        # No Wowhead health: a standard elite's of its level.
        self.assertAlmostEqual(out["hp"], up.STANDARD_ELITE[51])

    def test_a_boss_without_health_grows_the_replaced_health_by_level(self):
        creature = dict(CATALOG["Near Dungeon"][1], boss=True)
        out = up.project_enemy(enemy(level=45), creature, KINDS, self.fit)
        self.assertAlmostEqual(out["hp"], 6000 * math.exp(0.02 * 6))

    def test_known_kind_uses_its_profile(self):
        kinds = dict(KINDS, kinds={"101": dict(hit_ratio=1.5, landed=40, speed=1.4, uptime=0.9, hp=7000,
                                               dual_wield=True, swing_school=8)})
        out = up.project_enemy(enemy(), CATALOG["Near Dungeon"][0], kinds, self.fit)
        self.assertAlmostEqual(out["raw"], math.exp(3.0 + 0.045 * 50) * 1.5)
        self.assertEqual(out["hp"], 7000)
        self.assertEqual(out["kind"]["speed"], 1.4)
        self.assertEqual(out["kind"]["swing_school"], 8)
        self.assertTrue(out["dual_wield"])

    def test_an_unmet_creature_known_to_swing_for_magic_does(self):
        fireguard = dict(CATALOG["Near Dungeon"][0], id=8909)
        self.assertEqual(up.project_enemy(enemy(), fireguard, KINDS, self.fit)["kind"]["swing_school"], 4)
        met = dict(KINDS, kinds={"8909": dict(hit_ratio=1.5, landed=40, speed=2.0, uptime=0.9, swing_school=1)})
        self.assertEqual(up.project_enemy(enemy(), fireguard, met, self.fit)["kind"]["swing_school"], 1)
        other = up.project_enemy(enemy(), CATALOG["Near Dungeon"][0], KINDS, self.fit)
        self.assertEqual(other["kind"]["swing_school"], 1)

    def test_trash_of_a_classic_dungeon_casts_at_the_public_rate(self):
        # 400 enemies seen for 60 s each: the mean magic a second is the dungeon's, 38.2 in Scholomance with a mana bar.
        for mana, rate in ((True, 38.2), (False, 12.7)):
            creature = dict(CATALOG["Near Dungeon"][0], id=900, trash_magic=trash_magic.rule("Scholomance", mana))
            total = sum(a for k in range(400) for t, a in up.project_enemy(
                dict(enemy(), first=float(k), life=60.0), creature, KINDS, self.fit)["magic"])
            self.assertAlmostEqual(total / 400 / 60 / rate, 1.0, delta=0.2)

    def test_the_rule_keeps_physical_abilities_and_leaves_other_creatures_alone(self):
        e = dict(enemy(), first=2.0, life=30.0, magic=[(4.0, 100.0)], other=[(6.0, 80.0)])
        creature = dict(CATALOG["Near Dungeon"][0], level=58)
        old = up.project_enemy(e, creature, KINDS, self.fit)
        new = up.project_enemy(e, dict(creature, trash_magic=trash_magic.rule("Stratholme", True)), KINDS, self.fit)
        self.assertEqual(old["magic"][0][0], 4.0)
        self.assertAlmostEqual(new["other"][0][1], old["other"][0][1] / 2)
        self.assertTrue(all(2.0 <= t < 32.0 for t, _ in new["magic"]))

    def test_an_enemy_without_a_recorded_death_casts_to_the_end_of_the_pull(self):
        creature = dict(CATALOG["Near Dungeon"][0], id=900, trash_magic=trash_magic.rule("Scholomance", True))
        times = [t for k in range(50) for t, _ in up.project_enemy(
            dict(enemy(), first=10.0 + k / 100, life=None, magic=[(1.0, 5.0)]), creature, KINDS, self.fit,
            seconds=40.0)["magic"]]
        self.assertGreater(max(times), 35.0)
        self.assertTrue(all(10.0 <= t < 40.0 for t in times))

    def test_only_trash_of_the_five_classic_dungeons_gets_a_rule(self):
        catalog = up.load_catalog()
        ruled = {name for name, creatures in catalog.items() if any(c.get("trash_magic") for c in creatures)}
        self.assertEqual(ruled, set(trash_magic.RATES))
        self.assertFalse(any(c["boss"] and c.get("trash_magic") for creatures in catalog.values() for c in creatures))
        fireguard = next(c for c in catalog["Blackrock Depths"] if c["id"] == 8909)     # has a mana bar
        self.assertEqual(fireguard["trash_magic"], trash_magic.rule("Blackrock Depths", True))

    def test_boss_pull_takes_the_dungeons_boss_and_seeded_trash(self):
        boss = dict(row(profile="Old Boss", enemies=[enemy(name="Old Boss", hp=20000, party=16000), enemy()]),
                    t0=5.0)
        rows = [("s1", row()), ("s1", boss)]
        first = up.project("Near Dungeon", CATALOG["Near Dungeon"], rows, KINDS, self.fit)
        again = up.project("Near Dungeon", CATALOG["Near Dungeon"], rows, KINDS, self.fit)
        self.assertEqual(first, again)
        self.assertEqual(first["rows"][1]["profile"], "Chief")
        self.assertEqual(first["rows"][1]["enemies"][0]["name"], "Chief")
        self.assertIn(first["rows"][1]["enemies"][1]["name"], {"Brute", "Shaman"})
        self.assertEqual(rc.band_of(first["rows"][1]), "Single boss")
        self.assertIsNone(first["rows"][0]["lf"])
        self.assertEqual((first["typical"], first["base"]), (50.5, 50))

    def test_missing_damage_of_a_repaired_kill_does_not_inflate_the_projection(self):
        # 4,500 of the 6,000 health were logged. The creature has 1.5 times the logged health, so the recorded damage
        # grows by 1.5 as well.
        fit, brute = self.fit, dict(CATALOG["Near Dungeon"][0], measured_hp=9000)
        e = dict(enemy(hp=4500, mine=1500, party=3000), max_hp=6000)
        self.assertAlmostEqual(up.project_enemy(e, brute, KINDS, fit)["hp"], 6750)
        unseen = dict(brute, measured_hp=None, hp=None, level=45)
        self.assertAlmostEqual(up.health(unseen, KINDS, fit, e), 6000)

    def test_health_follows_the_levels_standard_and_the_classic_multiplier(self):
        # A caster's classic health (8,140 at level 60) is 0.8 of a fighter's; Forever gives both the same.
        caster = dict(id=1, name="Caster", level=60, elite=True, boss=False, hp=8140, health_multiplier=3.0)
        self.assertEqual(up.health(caster, KINDS, self.fit), 13095)
        self.assertAlmostEqual(up.health(dict(caster, health_multiplier=5.0), KINDS, self.fit), 21825)
        # The logs' own health comes first, and a level without a standard keeps the classic health times the ratio.
        self.assertEqual(up.health(dict(caster, measured_hp=9000), KINDS, self.fit), 9000)
        self.assertAlmostEqual(up.health(dict(caster, level=45), KINDS, self.fit), 8140 * self.fit["ratio"])

    def test_an_unlisted_creature_of_forevers_own_dungeon_has_the_standard_health(self):
        catalog = {c["name"]: c for c in up.load_catalog()["Blackmaw Hold"]}
        self.assertEqual(up.health(catalog["Blackmaw Thrall"], KINDS, self.fit), 11265)
        self.assertEqual(up.health(catalog["Swarming Imp"], KINDS, self.fit), 11265 * 0.25)
        self.assertIsNone(up.standard_health(dict(catalog["Blackmaw Thrall"], boss=True)))

    def test_a_logged_hit_replaces_a_wrong_classic_one(self):
        catalog = up.load_catalog()
        brute = next(c for c in catalog["Dire Maul"] if c["id"] == 11441)
        self.assertGreater(brute["classic_hit"], 0)
        self.assertEqual(up.project_enemy(enemy(), brute, KINDS, self.fit)["raw"], up.LOGGED_HIT[11441])
        for creature in catalog["Blackmaw Hold"]:
            if not creature["boss"]:
                self.assertEqual(up.project_enemy(enemy(), creature, KINDS, self.fit)["raw"],
                                 up.LOGGED_TRASH_HIT["Blackmaw Hold"][creature["elite"]])

    def test_ordinary_enemies_stay_ordinary(self):
        fit = dict(self.fit, elite=(45, 7000), classes={7: False})
        add = dict(enemy(name="Peon", hp=2500, party=500), id=9)
        listed = dict(enemy(name="Slave", hp=6000), id=7)
        self.assertTrue(up.non_elite(add, fit))
        self.assertTrue(up.non_elite(listed, fit))
        self.assertFalse(up.non_elite(enemy(), fit))
        # A repaired kill has the recorded damage as its health; the logged health still says that it was an elite.
        self.assertFalse(up.non_elite(dict(enemy(hp=900), id=9, max_hp=6000), fit))
        creatures = CATALOG["Near Dungeon"] + [dict(id=104, name="Imp", level=49, elite=False, boss=False, hp=2000)]
        out = up.project("Near Dungeon", creatures, [("s1", row(enemies=[enemy(), add]))], KINDS, fit)
        self.assertEqual(out["rows"][0]["enemies"][1]["name"], "Imp")
        self.assertIn(out["rows"][0]["enemies"][0]["name"], {"Brute", "Shaman"})
        self.assertEqual(out["base"], 49)
        # No ordinary creature listed: the add keeps its name and moves to the dungeon's trash level.
        out = up.project("Near Dungeon", CATALOG["Near Dungeon"], [("s1", row(enemies=[enemy(), add]))], KINDS, fit)
        kept = out["rows"][0]["enemies"][1]
        self.assertEqual((kept["name"], kept["level"]), ("Peon", 50.5))
        self.assertAlmostEqual(kept["hp"], 2500 * math.exp(0.02 * 5.5))

    def test_a_short_ordinary_listing_keeps_the_templates_mix(self):
        fit = dict(self.fit, elite=(45, 7000), classes={})
        add = dict(enemy(name="Peon", hp=2500, party=500), id=9)
        rows = [("s1", row(enemies=[enemy(), add], t0=k)) for k in range(4)]
        few = [dict(id=110 + k, name=f"Trash {k}", level=50, elite=True, boss=False, hp=6000) for k in range(9)] + \
            [dict(id=104, name="Imp", level=49, elite=False, boss=False, hp=2000)]
        # Listed share 1/10 x 1.3 = 0.13 is under the templates' 0.5: nothing converts.
        self.assertEqual(up.mix(rows, few[-1:], few[:-1], fit), {})
        # Listed share 2/3 x 1.3 = 0.87 is over it: elites convert.
        many = few[:1] + [dict(few[-1], id=105 + k) for k in range(2)]
        out = up.mix(rows, many[1:], many[:1], fit)
        self.assertGreater(out["2-4 attackers"][False], 0.0)

    def test_placements_set_the_draw_and_the_mix(self):
        fit = dict(self.fit, elite=(45, 7000), classes={})
        add = dict(enemy(name="Peon", hp=2500, party=500), id=9)
        rows = [("s1", row(enemies=[enemy(), add], t0=k)) for k in range(4)]
        brute, shaman = (dict(c, spawns=n) for c, n in zip(CATALOG["Near Dungeon"][:2], (30, 0)))
        imp = dict(id=104, name="Imp", level=49, elite=False, boss=False, hp=2000, spawns=5)
        # A creature with no placement of its own is never drawn while another one is placed.
        self.assertEqual(up.placement_weights([brute, shaman]), [30, 0])
        self.assertIsNone(up.placement_weights([dict(shaman)]))
        out = up.project("Near Dungeon", [brute, shaman, imp], rows, KINDS, fit, ordinary_share=0.5)
        self.assertEqual({e["name"] for r in out["rows"] for e in r["enemies"]}, {"Brute", "Imp"})
        # The placements' ordinary share moves the templates' 0.5 either way, unlike the listed share.
        lower = up.mix(rows, [imp], [brute], fit, ordinary_share=0.1)
        self.assertGreater(lower["2-4 attackers"][True], 0.0)
        self.assertEqual(lower["2-4 attackers"][False], 0.0)
        self.assertGreater(up.mix(rows, [imp], [brute], fit, ordinary_share=0.9)["2-4 attackers"][False], 0.0)
        self.assertEqual(up.mix(rows, [imp], [brute], fit, ordinary_share=0.5), {})
        # With no ordinary creature to draw, an elite can't become ordinary.
        self.assertEqual(up.mix(rows, [], [brute], fit, ordinary_share=0.9), {})
        self.assertGreater(up.mix(rows, [], [brute], fit, ordinary_share=0.1)["2-4 attackers"][True], 0.0)

    def test_spawn_file_reaches_the_catalog(self):
        spawns, shares = up.load_spawns()
        self.assertAlmostEqual(shares["Uldaman"], 0.509)
        catalog = up.load_catalog()
        uldaman = {c["name"]: c["spawns"] for c in catalog["Uldaman"]}
        self.assertEqual(uldaman["Earthen Rocksmasher"], 28)
        self.assertTrue(all("spawns" not in c for c in catalog["Alcaz Prison"]))
        self.assertTrue(all("classic_hit" not in c for c in catalog["Alcaz Prison"]))
        brawler = next(c for c in catalog["Uldaman"] if c["name"] == "Stonevault Brawler")
        self.assertGreater(brawler["classic_hit"], 0)
        self.assertEqual(set(spawns), set(shares))

    def test_classic_damage_gives_an_unseen_creature_its_hit(self):
        brute = dict(CATALOG["Near Dungeon"][0], classic_hit=400.0)
        out = up.project_enemy(enemy(level=45, raw=250), brute, KINDS, self.fit)
        self.assertAlmostEqual(out["raw"], 400.0 * up.CLASSIC_HIT)
        self.assertAlmostEqual(out["swing_bases"][0], 400.0 * up.CLASSIC_HIT)
        # A measured kind keeps its own hit.
        kinds = dict(KINDS, kinds={"101": dict(hit_ratio=1.5, landed=40, speed=1.4, uptime=0.9, hp=7000)})
        out = up.project_enemy(enemy(), brute, kinds, self.fit)
        self.assertAlmostEqual(out["raw"], math.exp(3.0 + 0.045 * 50) * 1.5)

    def test_enemies_of_the_high_level_dungeons_deal_ten_percent_more(self):
        catalog = up.load_catalog()
        guard = next(c for c in catalog["Blackrock Depths"] if c["name"] == "Anvilrage Warden")
        out = up.project_enemy(enemy(level=45, raw=250), guard, KINDS, self.fit)
        self.assertAlmostEqual(out["raw"], guard["classic_hit"] * up.CLASSIC_HIT * 1.1)
        uldaman = next(c for c in catalog["Uldaman"] if c["name"] == "Stonevault Brawler")
        out = up.project_enemy(enemy(level=45, raw=250), uldaman, KINDS, self.fit)
        self.assertAlmostEqual(out["raw"], uldaman["classic_hit"] * up.CLASSIC_HIT)

        def spells(dungeon, zone, start):
            old = dict(row(), zone=zone, start=start)
            out = up.project(dungeon, CATALOG["Far Dungeon"], [("s", old)], KINDS, self.fit)
            return out["rows"][0]["enemies"][0]["other"][0][1]
        # What a recorded enemy lends the creature grows by the same 10%, unless its own dungeon already had it.
        plain = spells("Far Dungeon", "Uldaman", "2026-12-05T20:00:00")
        self.assertAlmostEqual(spells("Scholomance", "Uldaman", "2026-12-05T20:00:00"), plain * 1.1)
        name = "The Temple of Atal'Hakkar"
        self.assertAlmostEqual(spells("Scholomance", name, "2026-12-18T20:00:00"), plain)
        self.assertAlmostEqual(spells("Scholomance", name, "2026-11-20T20:00:00"), plain * 1.1)

    def test_a_boss_with_classic_damage_keeps_it(self):
        chief = dict(CATALOG["Near Dungeon"][2], classic_hit=700.0)
        boss = dict(row(profile="Old Boss", enemies=[enemy(name="Old Boss", hp=20000, party=16000), enemy()]),
                    t0=5.0)
        out = up.project("Near Dungeon", CATALOG["Near Dungeon"][:2] + [chief], [("s1", boss)], KINDS, self.fit)
        self.assertAlmostEqual(out["rows"][0]["enemies"][0]["raw"], 700.0 * up.CLASSIC_HIT)
        # Without classic damage, a boss of a dungeon with no classic placements (Forever's own) takes
        # FOREVER_BOSS_RATIO times the projected trash hit.
        out = up.project("Near Dungeon", CATALOG["Near Dungeon"], [("s1", boss)], KINDS, self.fit)
        trash = out["rows"][0]["enemies"][1]["kind"]["hit"]
        self.assertAlmostEqual(out["rows"][0]["enemies"][0]["raw"], trash * up.FOREVER_BOSS_RATIO)

    def test_blackmaw_holds_boss_pulls_hold_its_bosses(self):
        # Its catalog listed none, so a projected boss pull there held elite trash (assessment of 25 December 2026).
        creatures = up.load_catalog()["Blackmaw Hold"]
        self.assertEqual(sum(c["boss"] for c in creatures), 7)
        boss = dict(row(profile="Old Boss", enemies=[enemy(name="Old Boss", hp=20000, party=16000), enemy()]),
                    t0=5.0)
        out = up.project("Blackmaw Hold", creatures, [("s1", boss)], KINDS, self.fit)
        first, add = out["rows"][0]["enemies"]
        self.assertEqual(first["name"], "Withermaw")
        self.assertAlmostEqual(first["raw"], up.LOGGED_BOSS["Blackmaw Hold"]["hit"])
        self.assertAlmostEqual(first["hp"], up.STANDARD_ELITE[58] * up.LOGGED_BOSS["Blackmaw Hold"]["multiplier"] / 3)
        self.assertIn(add["raw"], up.LOGGED_TRASH_HIT["Blackmaw Hold"].values())

    def test_classic_class_and_forever_share(self):
        fit = dict(self.fit, classes={})
        # Cleft Scorpid (7078) and Stonevault Oracle (4852) of Uldaman are not in the catalog.
        self.assertTrue(up.non_elite(dict(enemy(hp=9000), id=7078), fit))
        self.assertFalse(up.non_elite(dict(enemy(hp=100), id=4852), fit))
        self.assertEqual(up.ordinary_target("Alcaz Prison", {"Uldaman": 0.509}), up.FOREVER_ORDINARY)
        self.assertEqual(up.ordinary_target("Uldaman", {"Uldaman": 0.509}), 0.509)
        self.assertEqual(up.ordinary_target("Stratholme", {"Stratholme": 0.273}), up.LOGGED_ORDINARY["Stratholme"])

    def test_recorded_dungeons_are_not_projected(self):
        sessions = {"2026-12-05T20:00:00": dict(rows=[row()])}
        out = up.projected_sessions(sessions, KINDS, CATALOG)
        self.assertEqual(set(out), {"projected Near Dungeon", "projected Far Dungeon"})

    def test_a_dungeon_recorded_under_the_games_name_is_not_projected(self):
        catalog = dict(CATALOG, **{"Sunken Temple": CATALOG["Near Dungeon"]})
        sessions = {"2026-12-05T20:00:00": dict(rows=[row(), dict(row(), zone="The Temple of Atal'Hakkar")])}
        out = up.projected_sessions(sessions, KINDS, catalog)
        self.assertNotIn("projected Sunken Temple", out)
        self.assertEqual(up.catalog_name("The Temple of Atal'Hakkar"), "Sunken Temple")
        self.assertEqual(up.catalog_name("Maraudon"), "Maraudon")

    def test_a_first_visit_under_the_games_name_is_forecast_from_the_catalog_dungeon(self):
        from pipeline import holdout_trials as hr
        catalog = dict(CATALOG, **{"Sunken Temple": CATALOG["Near Dungeon"]})
        prior = {"2026-12-05T20:00:00": dict(rows=[row(t0=k) for k in range(10)])}
        game = hr.predictions(prior, KINDS, "The Temple of Atal'Hakkar", 50, catalog)
        named = hr.predictions(prior, KINDS, "Sunken Temple", 50, catalog)
        self.assertIn("dungeon", game)
        self.assertEqual([r["enemies"] for _, r in game["dungeon"]], [r["enemies"] for _, r in named["dungeon"]])

    def test_every_game_name_belongs_to_a_catalog_dungeon(self):
        from pipeline import dungeon_tips
        dungeons = set(up.ZONES.values())
        self.assertTrue(set(up.GAME_NAMES.values()) <= dungeons)
        self.assertEqual({game: dungeon for dungeon, names in dungeon_tips.ALIASES.items() for game in names},
                         up.GAME_NAMES)


class Weights(unittest.TestCase):
    def sessions(self):
        recorded = {"2026-12-05T20:00:00": dict(rows=[row(t0=k) for k in range(10)])}
        return dict(recorded, **up.projected_sessions(recorded, KINDS, CATALOG))

    def test_only_dungeons_in_range_count_and_share_the_projected_weight(self):
        sessions = self.sessions()
        weights = up.projected_weights(sessions, 52)
        self.assertEqual(set(weights), {"projected Near Dungeon"})
        gap = abs(50.5 + rc.ABOVE - 52)
        self.assertAlmostEqual(weights["projected Near Dungeon"], up.PROJECTED_SHARE * math.exp(-gap / rc.LEVEL_SCALE))
        self.assertEqual(set(up.projected_weights(sessions, 61)), {"projected Far Dungeon"})

    def test_projected_rows_enter_the_weighted_pulls_at_the_characters_level(self):
        weighted = rc.weigh(self.sessions(), 52)
        projected = [r for _, r in weighted if r.get("projected")]
        self.assertEqual(len(projected), 10)
        self.assertTrue(all(r["level_offset"] == r["level"] - 52 for r in projected))
        self.assertTrue(all(r["grave_base"] == 50 for r in projected))
        recorded = [r for _, r in weighted if not r.get("projected")]
        self.assertTrue(all(r["level_weight"] == w for w, r in weighted if not r.get("projected")))
        self.assertEqual(len(recorded), 10)

    def test_projected_enemy_decides_the_fight_when_nearer_the_level(self):
        summary = rc.summarize(rc.weigh(self.sessions(), 54), 54)["2-4 attackers"]
        self.assertGreater(summary["fight"]["MOB_RAW_HIT"], 250)
        self.assertGreater(summary["fight"]["MOB_LVL"], 50)

    def test_mana_carry_reads_recorded_pulls_only(self):
        sessions = self.sessions()
        recorded = {k: s for k, s in sessions.items() if not s.get("projected")}
        self.assertEqual(rc.carry(sessions), rc.carry(recorded))


if __name__ == "__main__":
    unittest.main()
