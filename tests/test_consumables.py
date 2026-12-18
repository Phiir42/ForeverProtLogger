"""Tests for pipeline/auction_prices.py and pipeline/consumables.py, on a made-up Auctionator file and the model's
default character (no SavedVariables or logs needed)."""
import tempfile
import unittest
from pathlib import Path

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline import auction_data as ap
from pipeline import consumable_values as cs


def enc(value):
    """CBOR for the shapes Auctionator writes: non-negative integers, byte strings and maps."""
    def head(major, n):
        if n < 24:
            return bytes([major << 5 | n])
        for info, size in ((24, 1), (25, 2), (26, 4), (27, 8)):
            if n < 1 << 8 * size:
                return bytes([major << 5 | info]) + n.to_bytes(size, "big")
        raise ValueError(n)
    if isinstance(value, bool):
        return bytes([0xF5 if value else 0xF4])
    if isinstance(value, int):
        return head(0, value)
    if isinstance(value, str):
        raw = value.encode()
        return head(2, len(raw)) + raw
    return head(5, len(value)) + b"".join(enc(k) + enc(v) for k, v in value.items())


def lua_string(raw):
    """A Lua string literal as the client writes one: quote, backslash, line ends and NUL escaped, the rest raw."""
    out = bytearray(b'"')
    for b in raw:
        out += {0x22: b'\\"', 0x5C: b"\\\\", 0x0A: b"\\n", 0x0D: b"\\r", 0x00: b"\\000"}.get(b, bytes([b]))
    return bytes(out + b'"')


def record(price, days):
    """One item's record: days = {day: (high, low or None, on sale)}."""
    return dict(m=price, h={str(d): h for d, (h, _, _) in days.items()},
                l={str(d): low for d, (_, low, _) in days.items() if low is not None},
                a={str(d): n for d, (_, _, n) in days.items()})


def auctionator(realms):
    """The bytes of an Auctionator.lua whose price database holds these realms' {item key: record}."""
    out = b'AUCTIONATOR_CONFIG = {\r\n["x"] = "y",\r\n}\r\nAUCTIONATOR_PRICE_DATABASE = {\r\n["__dbversion"] = 8,\r\n'
    for name, chunks in realms.items():
        out += b'["' + name.encode() + b'"] = {\r\n'
        for i, items in enumerate(chunks, 1):
            out += lua_string(enc(items)) + b", -- [%d]\r\n" % i
        out += b'["serialized"] = true,\r\n},\r\n'
    return out + b'}\r\nAUCTIONATOR_POSTING_HISTORY = {\r\n["13454"] = {\r\n},\r\n}\r\n'


DAY = 2534      # 2026-12-09
ITEMS = {
    "13454": record(24000, {DAY: (26000, 24000, 12), DAY - 1: (20000, None, 3), DAY - 9: (10000, None, 1)}),
    "13935": record(800, {DAY: (800, None, 40)}),
    "gr:15231:15": record(5, {DAY: (5, None, 1)}),
    "20750": record(8800, {DAY - 2: (8800, None, 7)}),
    "suffixes": True,
    "92": record(34 * 256 + 10, {DAY: (34 * 256 + 10, None, 1)}),      # bytes 0x22 and 0x0A inside the string
}


class AuctionPricesTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / "Auctionator.lua"

    def write(self, realms):
        self.path.write_bytes(auctionator(realms))
        return self.path

    def test_prices_by_item_id(self):
        first = {k: ITEMS[k] for k in ("13454", "13935", "gr:15231:15", "suffixes")}
        second = {k: ITEMS[k] for k in ("20750", "92")}
        realms = ap.load(self.write({"PvE Horde": [first, second],
                                     "Other": [{"13454": record(1, {DAY: (1, None, 1)})}]}))
        self.assertEqual(set(realms), {"PvE Horde", "Other"})
        prices = realms["PvE Horde"]
        self.assertEqual(set(prices), {13454, 13935, 20750, 92})       # no random-suffix keys, no flags
        self.assertEqual(prices[13454], dict(price=24000, day=DAY, date="2026-12-09", low7=20000, available=12))
        self.assertEqual(prices[20750]["date"], "2026-12-07")
        self.assertEqual(prices[92]["price"], 34 * 256 + 10)

    def test_the_realm_with_most_prices_is_the_default(self):
        path = self.write({"Small": [{"1": record(1, {DAY: (1, None, 1)})}], "PvE Horde": [ITEMS]})
        self.assertEqual(ap.realm_prices(path)[0], "PvE Horde")
        name, prices = ap.realm_prices(path, "Small")
        self.assertEqual((name, set(prices)), ("Small", {1}))
        with self.assertRaises(ap.PriceError):
            ap.realm_prices(path, "Missing")

    def test_a_file_without_the_database_or_in_an_older_format_stops(self):
        self.path.write_bytes(b'AUCTIONATOR_CONFIG = {\r\n}\r\n')
        with self.assertRaises(ap.PriceError):
            ap.load(self.path)
        self.path.write_bytes(b'AUCTIONATOR_PRICE_DATABASE = {\r\n["__dbversion"] = 6,\r\n["Realm"] = {\r\n'
                              b'["13454"] = {\r\n["m"] = 5,\r\n},\r\n},\r\n}\r\n')
        with self.assertRaises(ap.PriceError):
            ap.load(self.path)

    def test_a_record_without_a_price_is_left_out(self):
        self.assertIsNone(ap.entry(dict(m=0, h={}, l={}, a={})))
        self.assertIsNone(ap.entry(True))
        self.assertEqual(ap.entry(dict(m=7)), dict(price=7, day=None, date=None, low7=None, available=None))

    def test_lua_escapes(self):
        self.assertEqual(ap.lua_strings(rb'x = "a\"b\\c\n\065\0z", "\r"'), [b'a"b\\c\nA\x00z', b"\r"])

    def test_a_literal_cut_off_after_a_backslash_ends_the_list(self):
        self.assertEqual(ap.lua_strings(b'"ok", "cut\\'), [b"ok", b"cut"])

    def test_money(self):
        self.assertEqual([ap.money(c) for c in (40, 800, 8600, 24000, 4151000)],
                         ["40c", "8s", "86s", "2.40g", "415.10g"])
        self.assertEqual(ap.gold(8600), "0.86g")


def model_data():
    from model import forever_prot_weights_model as m
    char = dict(m.CHAR, LEVEL=48)
    return m, dict(CHAR=dict(buff_independent={k: dict(value=v) for k, v in char.items()}), FIGHT={}, TALENTS={},
                   ASSUMPTIONS={}, per_pull=[])


def quote(copper, date="2026-12-09"):
    return dict(price=copper, day=DAY, date=date, low7=copper, available=5)


class ConsumablesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model, cls.data = model_data()
        cls.entries = cs.load_config()
        prices = {e["item"]: quote(1000 * (1 + i % 7)) for i, e in enumerate(cls.entries)}
        del prices[20749]       # Brilliant Wizard Oil: no price
        cls.table = cs.rows(cls.model, cls.data, cls.entries, prices)
        cls.by_name = {r["name"]: r for r in cls.table}

    def test_the_config_loads_and_every_effect_is_one_the_model_takes(self):
        self.assertGreater(len(self.entries), 50)
        self.assertEqual(len({e["item"] for e in self.entries}), len(self.entries))
        valued = [r for r in self.table if set(r["effect"]) - set(r.get("blocked", {}))]
        self.assertTrue(all(r["value"] is not None for r in valued), [r["name"] for r in valued if r["value"] is None])
        self.assertTrue(all(r["value"] is None for r in self.table if r not in valued))

    def test_a_class_buff_of_the_same_stat_blocks_elixirs_and_scrolls_only(self):
        # class_buffs: Stamina from Power Word: Fortitude
        self.assertIsNone(self.by_name["Scroll of Stamina IV"]["value"])
        self.assertIn("Power Word: Fortitude", self.by_name["Scroll of Stamina IV"]["note"])
        self.assertEqual(self.by_name["Elixir of Brute Force"]["blocked"], {"Stamina": "Power Word: Fortitude"})
        self.assertGreater(self.by_name["Elixir of Brute Force"]["value"], 0)       # its Strength still counts
        self.assertNotIn("blocked", self.by_name["Clam Linguine"])                  # food stacks with Fortitude
        self.assertNotIn("blocked", self.by_name["Rumsey Rum Black Label"])         # so does alcohol
        inputs = dict(CHAR=dict(SPEED=2.0), TALENTS=dict(TOUGHNESS=1.06),
                      ASSUMPTIONS=dict(HP_PER_STA=15, KINGS=1.1, PULL_INTERVAL=60.0))
        self.assertEqual(cs.swap(dict(effect={"Strength": 18, "Stamina": 18}, blocked={"Stamina": "x"}), inputs),
                         {"Strength": 18})

    def test_a_scroll_shares_the_group_of_the_elixirs_of_its_stat(self):
        # Chris, in game 2026-12-18: Scroll of Protection IV does not stack with Elixir of Greater Defense.
        # wowsims/forever counts every scroll with the elixirs of its stat, the stronger alone.
        group = {e["name"]: e["group"] for e in self.entries}
        for scroll, elixir in (("Scroll of Protection IV", "Elixir of Greater Defense"),
                               ("Scroll of Protection III", "Elixir of Defense"),
                               ("Scroll of Strength IV", "Elixir of Greater Strength"),
                               ("Scroll of Agility IV", "Elixir of Greater Agility"),
                               ("Scroll of Intellect IV", "Elixir of Greater Intellect")):
            self.assertEqual(group[scroll], group[elixir], scroll)
        # every scroll whose one stat an elixir gives alone sits in that elixir's group
        single = {next(iter(e["effect"])): e["group"] for e in self.entries
                  if e["kind"] == "elixir" and len(e["effect"]) == 1}
        for e in self.entries:
            if e["kind"] == "scroll" and len(e["effect"]) == 1 and next(iter(e["effect"])) in single:
                self.assertEqual(e["group"], single[next(iter(e["effect"]))], e["name"])
        # the buying order takes the cheap scroll first, then puts the elixir in its place instead of adding it
        scroll, elixir = (self.row(n, group[n], v, cost) for n, v, cost in
                          (("Scroll of Protection IV", 14.6, 0.1), ("Elixir of Greater Defense", 28.2, 1.0)))
        steps = cs.ladder([scroll, elixir], 48)
        self.assertEqual([(s["row"]["name"], s["replaces"] and s["replaces"]["name"]) for s in steps],
                         [("Scroll of Protection IV", None), ("Elixir of Greater Defense", "Scroll of Protection IV")])

    def test_a_bad_entry_stops_the_load(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "c.yaml"
            for text in ("consumables:\n  - {name: A, item: 1, level: 1, kind: elixir, group: g, effect: {}}\n",
                         "consumables:\n  - "
                         "{name: A, item: 1, level: 1, kind: pie, group: g, minutes: 5, effect: {}}\n",
                         "consumables:\n  - {name: A, item: 1, level: 1, kind: food, group: g, minutes: 5}\n",
                         "consumables:\n  - "
                         "{name: A, item: 1, level: 1, kind: food, group: g, minutes: 5, effect: {}}\n"
                         "  - {name: B, item: 1, level: 1, kind: food, group: g, minutes: 5, effect: {}}\n"):
                path.write_text(text, encoding="utf-8")
                with self.assertRaises(ValueError):
                    cs.load_config(path)

    def test_effects_become_model_stats(self):
        inputs = dict(CHAR=dict(SPEED=2.0), TALENTS=dict(TOUGHNESS=1.06),
                      ASSUMPTIONS=dict(HP_PER_STA=15, KINGS=1.1, PULL_INTERVAL=60.0))
        self.assertEqual(cs.swap(dict(effect={"health": 330, "armor": 530}), inputs), {"Stamina": 20.0, "Armor": 500.0})
        self.assertEqual(cs.swap(dict(effect={"weapon_damage": 8}), inputs), {"Attack power": 56.0})
        # a haste buff shortens the sheet's attack speed; the swing's damage follows the weapon's own 2.0 s
        hasted = dict(inputs, CHAR=dict(SPEED=1.6, W_SPEED=2.0))
        self.assertEqual(cs.swap(dict(effect={"weapon_damage": 8}), hasted), {"Attack power": 56.0})
        self.assertEqual(cs.swap(dict(effect={"Spell power": 35}), inputs), {"Spell power": 35})
        # a 2 min cooldown with a pull a minute: half a use per pull
        self.assertEqual(cs.swap(dict(effect={"heal": 1000, "mana": 600}, cooldown=120), inputs),
                         {"Use healing per pull": 500.0, "Use mana per pull": 300.0})

    def test_health_is_worth_its_stamina(self):
        fort, sta = self.by_name["Elixir of Fortitude"], self.by_name["Clam Linguine"]
        self.assertAlmostEqual(fort["value"] / sta["value"], 200 / (15 * 1.1) / 20, places=1)

    def test_price_per_application_and_gold_per_hour(self):
        oil = self.by_name["Wizard Oil"]
        full = next(1000 * (1 + i % 7) for i, e in enumerate(self.entries) if e["name"] == "Wizard Oil")
        self.assertAlmostEqual(oil["price"], full / 5)                  # 5 charges
        self.assertAlmostEqual(oil["per_hour"], full / 5 / 10000 * 2)   # 30 min each
        self.assertAlmostEqual(oil["per_gold"], oil["value"] / oil["per_hour"])
        potion = self.by_name["Greater Stoneshield Potion"]
        self.assertAlmostEqual(potion["per_hour"], potion["price"] / 10000 * 30)    # one every 2 min
        none = self.by_name["Brilliant Wizard Oil"]
        self.assertEqual((none["price"], none["per_hour"], none["per_gold"]), (None, None, None))
        self.assertIsNotNone(none["value"])
        kit = self.by_name["Mystic Thick Armor Kit"]
        self.assertIsNone(kit["per_hour"])
        self.assertAlmostEqual(kit["per_gold"], kit["value"] / (kit["price"] / 10000))

    def test_a_short_buff_counts_for_the_time_it_is_up(self):
        self.assertEqual(cs.uptime(dict(minutes=0.5, cooldown=120)), 0.25)
        self.assertEqual(cs.uptime(dict(minutes=2, cooldown=120)), 1.0)
        self.assertEqual(cs.uptime(dict(minutes=60)), 1.0)
        blast = self.by_name["Superior Spellblasting Potion"]
        salmon = self.by_name["Baked Salmon"]
        self.assertAlmostEqual(blast["value"] / salmon["value"], 0.25 * 33 / 28, places=1)

    def row(self, name, group, value, per_hour, level=1, kind="elixir"):
        return dict(name=name, group=group, kind=kind, level=level, value=value, per_hour=per_hour,
                    per_gold=value / per_hour if per_hour else None, price=100, effect={"Stamina": 1}, minutes=60)

    def test_the_buying_order_follows_each_groups_hull(self):
        table = [self.row("Cheap", "a", 10, 1.0), self.row("Middle", "a", 11, 3.0), self.row("Best", "a", 20, 4.0),
                 self.row("Worse", "a", 9, 2.0), self.row("Other", "b", 6, 1.0),
                 self.row("Later", "b", 50, 1.0, level=55),
                 self.row("Potion", "c", 99, 1.0, kind="potion"), self.row("Unpriced", "d", 5, None)]
        steps = cs.ladder(table, 48)
        self.assertEqual([(s["row"]["name"], s["replaces"] and s["replaces"]["name"]) for s in steps],
                         [("Cheap", None), ("Other", None), ("Best", "Cheap")])
        # Middle is skipped: Cheap to Best buys 10 for 3 gold, more per gold than Cheap to Middle's 1 for 2
        self.assertAlmostEqual(steps[2]["value"], 10)
        self.assertAlmostEqual(steps[2]["per_hour"], 3.0)
        self.assertEqual([round(s["per_gold"], 2) for s in steps], [10.0, 6.0, 3.33])
        later = cs.ladder(table, 55)
        self.assertEqual(later[0]["row"]["name"], "Later")

    def test_report(self):
        text = cs.report(self.table, 48, "PvE Horde", "2026-12-09")
        self.assertIn("## What to buy, in order", text)
        self.assertIn("| Brilliant Wizard Oil |", text)
        self.assertIn("no price", text)
        self.assertIn("Elixir of the Phalanx (level 55)", text)
        order = text.split("## What to buy, in order")[1].split("##")[0]
        self.assertNotIn("Phalanx", order)          # not usable at 48
        self.assertNotIn("Stoneshield", order)      # potions are in their own table


if __name__ == "__main__":
    unittest.main()
