"""generated.lua writes the Lua literals of the addon's tables."""
import unittest

import checkout_paths  # noqa: F401
from pipeline.generated import lua


class LuaLiteral(unittest.TestCase):
    def test_keys_are_sorted(self):
        self.assertEqual(lua({"b": 1, "a": [True, "x\"y"]}), '{["a"]={true,\n"x\\"y"},\n["b"]=1}')

    def test_number_keys_come_before_string_keys(self):
        self.assertEqual(lua({"n": 1, 2: 0, 1: 0}), '{[1]=0,\n[2]=0,\n["n"]=1}')

    def test_a_value_lua_cannot_hold_is_refused(self):
        for value in (float("nan"), None, {1, 2}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                lua(value)


if __name__ == "__main__":
    unittest.main()
