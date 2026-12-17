"""pipeline/lua_data.py reads the Lua data WoW writes to SavedVariables files."""
import gzip
import math
from pathlib import Path
import unittest

import checkout_paths  # noqa: F401
from pipeline import lua_data


class Values(unittest.TestCase):
    def test_scalars(self):
        self.assertEqual([lua_data.decode(t) for t in ("1", "-2", "0.5", "1e+20", "-1.5E-3", "0x1F", "true", "false",
                                                       "nil")],
                         [1, -2, 0.5, 1e20, -0.0015, 31, True, False, None])
        self.assertTrue(math.isinf(lua_data.decode("inf")))
        self.assertIsInstance(lua_data.decode("3"), int)

    def test_every_escape_is_decoded(self):
        self.assertEqual(lua_data.decode(r'"a\"b\\c\nd\re\t\065\0z\x41\'"'), 'a"b\\c\nd\re\tA\x00zA\'')
        self.assertEqual(lua_data.decode("'it\\'s'"), "it's")
        self.assertEqual(lua_data.decode('"a\\z   b"'), "ab")
        self.assertEqual(lua_data.decode("[[x\\n]]"), "x\\n")
        self.assertEqual(lua_data.decode("[==[\nlong]]text]==]"), "long]]text")

    def test_wow_colour_codes_stay_as_written(self):
        self.assertEqual(lua_data.decode('"|cff1eff00|Hitem:1|h[Ring]|h|r"'), "|cff1eff00|Hitem:1|h[Ring]|h|r")


class Tables(unittest.TestCase):
    def test_keyless_entries_make_a_list_and_comments_are_skipped(self):
        self.assertEqual(lua_data.decode('{\n"a", -- [1]\n{ 1, 2 }, -- [2]\n}'), ["a", [1, 2]])

    def test_an_empty_table_is_a_dict(self):
        self.assertEqual(lua_data.decode("{}"), {})

    def test_keys(self):
        self.assertEqual(lua_data.decode('{ ["x"] = 1, y = 2, [3] = "c", [true] = 0, [1.5] = 4; }'),
                         {"x": 1, "y": 2, 3: "c", True: 0, 1.5: 4})

    def test_explicit_number_keys_stay_a_dict(self):
        self.assertEqual(lua_data.decode('{ [1] = "a", [2] = "b" }'), {1: "a", 2: "b"})

    def test_keyless_entries_of_a_mixed_table_count_from_1(self):
        self.assertEqual(lua_data.decode('{ "a", z = 1, "b" }'), {1: "a", 2: "b", "z": 1})


    def test_a_true_key_beside_the_number_1_is_refused(self):
        for text in ('{ "a", [true] = 0 }', '{ [1] = "a", [true] = 0 }', '{ [false] = 0, [0] = 1 }'):
            with self.subTest(text=text), self.assertRaises(lua_data.LuaDataError):
                lua_data.decode(text)
        self.assertEqual(lua_data.decode('{ [true] = 0, [false] = 1, [2] = 2 }'), {True: 0, False: 1, 2: 2})


class Bytes(unittest.TestCase):
    def test_decimal_escapes_are_utf8_bytes(self):
        self.assertEqual(lua_data.decode('"caf\\195\\169"'), "caf\u00e9")
        self.assertEqual(lua_data.decode('"\\xc3\\xa9"'), "\u00e9")

    def test_bytes_that_are_not_utf8_are_read_one_character_each(self):
        self.assertEqual(lua_data.decode('"\\233t\\233"'), "\u00e9t\u00e9")


class Files(unittest.TestCase):
    def test_assigned_reads_one_variable_and_ignores_the_others(self):
        text = '\r\nFPLRotationDB = {\r\n["n"] = 1,\r\n}\r\nForeverProtLoggerDB = {\r\n["v"] = "x",\r\n}\r\n'
        self.assertEqual(lua_data.assigned(text, "ForeverProtLoggerDB"), {"v": "x"})
        self.assertEqual(lua_data.assigned(text, "FPLRotationDB"), {"n": 1})
        self.assertIsNone(lua_data.assigned(text, "Other"))

    def test_the_recorded_save_reads(self):
        path = Path(__file__).parent / "fixtures" / "replay" / "ForeverProtLogger.lua.gz"
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            db = lua_data.assigned(fh.read(), "ForeverProtLoggerDB")
        self.assertTrue(db["snapshots"] and db["pulls"])


class ArchivedText(unittest.TestCase):
    def test_escapes_left_by_the_old_reader_are_resolved(self):
        self.assertEqual(lua_data.resolve_escapes({"a\\nb": ["x\\n\\065", "plain", 3, "\\q"]}),
                         {"a\nb": ["x\nA", "plain", 3, "\\q"]})


class Errors(unittest.TestCase):
    def test_bad_text_raises(self):
        for text in ('"open', "{ 1, 2", "{ 1 2 }", "1 2", '"\\q"', "@", "{ [1] 2 }"):
            with self.subTest(text=text), self.assertRaises(lua_data.LuaDataError):
                lua_data.decode(text)

    def test_a_table_or_nil_key_raises_the_module_error(self):
        for text in ("{ [{}] = 1 }", "{ [nil] = 1 }"):
            with self.subTest(text=text), self.assertRaises(lua_data.LuaDataError):
                lua_data.decode(text)


if __name__ == "__main__":
    unittest.main()
