"""The rotation panel keeps one size and one place, whatever the encounter, the cues and the reminders are.

Mock results only. The mock stores anchors and sizes but lays nothing out, so this file resolves the rectangles itself, and
it gives texts a width and a wrapped height, because the mock counts 6 px a letter and one line for any text."""
import itertools
import unittest

import test_rotation_frame as frame

# Text metrics: PX pixels a letter, and a wrapped text as many 12 px lines as its width needs.
METRICS = """
    PX = %s
    local S, FS = Mock.F.state, Mock.F.methods.FontString
    function FS:SetWordWrap(on) S[self].wrap = on end
    function FS:GetStringWidth() local t = S[self].text; return type(t) == "string" and #t * PX or 0 end
    function FS:GetStringHeight()
        local s = S[self]
        local w = type(s.text) == "string" and #s.text * PX or 0
        return 12 * math.max(1, s.wrap and s.width > 0 and math.ceil(w / s.width) or 1)
    end
"""

# rect(region) -> left, top, right, bottom from the panel's top-left corner, y growing downwards.
GEOMETRY = """
    local S = Mock.F.state
    local X = { LEFT = 0, RIGHT = 1 }
    local Y = { TOP = 0, BOTTOM = 1 }
    local function share(point)
        local x, y = 0.5, 0.5
        for word, v in pairs(X) do if point:find(word) then x = v end end
        for word, v in pairs(Y) do if point:find(word) then y = v end end
        return x, y
    end
    function rect(r)
        local V, s = Mock.addon.rotationView, S[r]
        if r == V.frame then return 0, 0, s.width, s.height end
        local fixed, at = { {}, {} }, { nil, nil }
        for _, p in ipairs(s.points) do
            local a, rel, b, x, y = p[1], p[2], p[3], p[4], p[5]
            if type(rel) ~= "table" then rel = s.parent end
            if type(b) ~= "string" then b, x, y = a, b, x end
            local l, t, rr, bb = rect(rel)
            local bx, by = share(b)
            local ax, ay = share(a)
            fixed[1][ax] = l + bx * (rr - l) + (x or 0)
            fixed[2][ay] = t + by * (bb - t) - (y or 0)
        end
        local text = s.otype == "FontString"
        local size = { s.width > 0 and s.width or text and r:GetStringWidth() or 0,
                       s.height > 0 and s.height or text and r:GetStringHeight() or 0 }
        local low, high = {}, {}
        for i = 1, 2 do
            local f = fixed[i]
            if f[0] and f[1] then low[i], high[i] = f[0], f[1]
            elseif f[0] then low[i], high[i] = f[0], f[0] + size[i]
            elseif f[1] then low[i], high[i] = f[1] - size[i], f[1]
            else local c = f[0.5] or 0; low[i], high[i] = c - size[i] / 2, c + size[i] / 2 end
        end
        return low[1], low[2], high[1], high[2]
    end
    -- Every shown part of the panel as "group", left, top, right, bottom. Parts of one group may touch each other.
    function parts()
        local V = Mock.addon.rotationView
        local ui, out = V.ui, {}
        local function add(group, r)
            if type(r) ~= "table" or not r.IsShown or not r:IsShown() then return end
            if S[r].otype == "FontString" and (S[r].text or "") == "" then return end
            local l, t, rr, b = rect(r)
            out[#out + 1] = { group = group, l = l, t = t, r = rr, b = b, text = S[r].text }
        end
        for _, k in ipairs({ "icon", "idle", "pair" }) do add("picture", ui[k]) end
        for _, k in ipairs({ "goal", "name", "sub", "extra" }) do add(k, ui[k]) end
        for _, k in ipairs({ "strip", "next1", "next2", "arrow" }) do add("strip", ui[k]) end
        for i, c in ipairs(ui.cues) do for _, k in ipairs({ "icon", "title", "sub" }) do add("cue" .. i, c[k]) end end
        for i, c in ipairs(ui.rows) do for _, k in ipairs({ "num", "icon", "name", "cond" }) do add("row" .. i, c[k]) end end
        for i, c in ipairs(ui.notes) do add("note" .. i, c.text) end
        for i, c in ipairs(ui.armed) do if c:IsShown() then add("armed", c) end end
        return out
    end
"""

LONG = "Seal of the Crusader of the Endless Temple"
BOSS = "Jammal'an the Prophet and his Endless Following"


class Footprint(frame.PanelBase):
    """One panel driven through many states. Only the player's settings may change its size."""
    WIDTH, PX = 300, 6

    def panel(self, width=None, height=None):
        g = self.pull()
        g.lua.execute(METRICS % self.PX)
        g.lua.execute(GEOMETRY)
        g.G.FPLRotationDB.settings.width = width
        g.G.FPLRotationDB.settings.height = height
        self.state()
        return g

    def size(self):
        f = self.g.ns.rotationView.frame
        points = self.g.lua.eval("(function() local f, t = Mock.addon.rotationView.frame, {} "
                                 "for i = 1, f:GetNumPoints() do local a, _, b, x, y = f:GetPoint(i) "
                                 "t[i] = table.concat({ a, tostring(b), tostring(x), tostring(y) }, ' ') end "
                                 "return table.concat(t, ';') end)()")
        return f.GetWidth(f), f.GetHeight(f), points

    def render(self, **fields):
        """Draws the last state with these fields changed; None takes one away."""
        lua = self.g.lua
        lua.execute("""
            local V = Mock.addon.rotationView
            BASE = BASE or (function() local t = {} for k, v in pairs(V.last) do t[k] = v end return t end)()
            NEXT = {} for k, v in pairs(BASE) do NEXT[k] = v end
        """)
        for key, value in fields.items():
            lua.globals().NEXT[key] = self.g.to_lua(value) if isinstance(value, (dict, list)) else value
        lua.execute("Mock.addon.rotationView.last = nil; Mock.addon.rotationView.render(NEXT)")

    def check(self, want, what):
        width, height, points = self.size()
        self.assertEqual((width, height, points), want, what)
        parts = [dict(p.items()) for p in self.g.G.parts().values()]
        bands = {}
        for p in parts:
            self.assertGreaterEqual(p["l"], 0, (what, p))
            self.assertGreaterEqual(p["t"], 29, (what, p))
            self.assertLessEqual(p["r"], width, (what, p))
            self.assertLessEqual(p["b"], height, (what, p))
            if p["group"] not in ("armed", "picture"):      # an armed row lies over its slot, a picture beside the text
                top, bottom = bands.get(p["group"], (p["t"], p["b"]))
                bands[p["group"]] = (min(top, p["t"]), max(bottom, p["b"]))
        if self.PX <= 6:        # the longest count takes 5 px a letter in Arial at this size
            header, badge = (list(self.g.G.rect(part)) for part in (self.g.ns.rotationView.ui.header,
                                                                    self.g.ns.rotationView.ui.badgeText))
            self.assertLessEqual(38, header[0], (what, header))             # right of the shield symbol
            self.assertLessEqual(header[0], header[2], (what, header))
            self.assertLessEqual(header[2], badge[0], (what, header, badge))
            self.assertLessEqual(badge[2], width - 26, (what, badge))       # left of the cross
            self.assertLessEqual(header[3], 29, (what, header))
        # An armed row covers "Likely next" or a blue cue whole or not at all, and never the red cue.
        for a in (p for p in parts if p["group"] == "armed"):
            for name, (top, bottom) in bands.items():
                if (name == "strip" or name.startswith("cue")) and top < a["b"] and a["t"] < bottom:
                    self.assertTrue(a["t"] <= top and bottom <= a["b"], (what, name, (top, bottom), a))
                    self.assertFalse(name == "cue1" and "red" in what[1], (what, a))
        pair = [p["l"] for p in parts if p["group"] == "picture" and p["l"] > 100]
        for p in parts:
            if pair and p["group"] in ("name", "sub", "extra"):
                self.assertLessEqual(p["r"], pair[0], (what, p))
        for (a, (top, bottom)), (b, (top2, bottom2)) in itertools.combinations(bands.items(), 2):
            self.assertTrue(bottom <= top2 or bottom2 <= top, (what, a, (top, bottom), b, (top2, bottom2)))

    REMINDERS = dict(talent="Improved Righteous Fury 2/3", rebuff="Blessing of Sanctuary",
                     trinket="Put on: Chained Essence of Eranikus", aura="Devotion Aura", aura_running="Retribution Aura",
                     auraSizes="Retribution 1;  Devotion 2-4, 5+", seals="Crusader 1-4 and bosses, Fury 5+",
                     prep=[dict(kind="elixir", name="Elixir of Something Long %d" % i, count=i) for i in range(1, 9)])

    # Nine abilities, more than any order of the installed table has.
    OTHER = dict(kind="pack", label="5+ attackers", min=5, max=99, reserve_shield=True, lower_ranks=["Consecration (Rank 2)"],
                 priority=["Holy Shield", "Judgement", "Swift Judgement", "Consecration", "Holy Strike", "Seal of Fury",
                           "Exorcism", "Holy Wrath", "Hammer of Wrath"])

    def scenes(self):
        """(name, the state's fields) for the pull and for the time around it."""
        lost = dict(lost=True, pick=None, pair=None, preview=None, preview2=None, rebuff="Blessing of Sanctuary")
        taunt = dict(taunt="On your healer: Atal'ai Warrior of the Deep   Target it, Seal of Fury, Judgement")
        return [
            ("named boss", dict(profile=dict(self.OTHER, kind="boss", label=BOSS), why="boss", count=1, uncertain=True)),
            ("an order that the table doesn't hold", dict(profile=self.OTHER)),
            ("solo", dict(count=1)), ("2-4", dict(count=3)), ("5+", dict(count=9)),
            ("uncertain", dict(count=1, uncertain=True)),
            ("long spell and Judgement", dict(pick=LONG, pair="Swift Judgement", pairSeal="Seal of the Crusader")),
            ("long line", dict(reason="Not enough mana for Holy Shield and the Judgement that follows it", pair=None)),
            ("casting", dict(casting=LONG, pair=None)),
            ("an enemy on the healer", taunt), ("and a missing blessing", dict(taunt, rebuff="Blessing of Sanctuary")),
            ("casts hidden", dict(lost)), ("wait", dict(pick=None, pair=None)),
            ("nothing follows", dict(preview=None, preview2=None)), ("likely next is off", dict(upcoming=False)),
            ("between pulls", dict(pull=False, taunt=None)),
            ("all reminders", dict(self.REMINDERS, pull=False, taunt=None)),
            ("opener", dict(self.REMINDERS, pull=False, pick=LONG, pair=None,
                            opening="Before pull, then Holy Wrath and Judgement  (Crusader 1-4 and bosses, Fury 5+)")),
            ("hidden before a pull", dict(self.REMINDERS, pull=False, lost=True, pick=None, pair=None)),
            ("buffs", dict(pull=False, pick=None, pair=None, buffs=["Blessing of Sanctuary", "Righteous Fury", LONG])),
        ]

    CUES = [("red", "red", False), ("blue one", "blue", False), ("blue two", "blue", False), ("armed", "red", True)]

    def offers(self, due):
        """The cues named in `due` are on and the others are off."""
        for order, (key, kind, armed) in enumerate(self.CUES):
            if key not in due:
                self.g.ns.rotationView.offer(key, None)
            else:
                self.offer(key, kind=kind, order=order, title="Greater Mana Potion of " + LONG,
                           sub="Under 20% mana and a long line of text behind it", **({"alpha": 1} if armed else {}))

    def every_scene(self, want):
        keys = [c[0] for c in self.CUES]
        for n in range(len(keys) + 1):
            for due in itertools.combinations(keys, n):
                self.offers(due)
                for name, fields in self.scenes():
                    self.render(**fields)
                    self.check(want, (name, due))
        self.offers(())
        self.assertEqual(self.g.errors, [])

    def test_the_encounter_never_changes_the_size_or_the_place(self):
        self.panel()
        want = self.size()
        self.assertEqual(want[0], self.WIDTH)
        self.every_scene(want)

    def test_the_same_holds_at_a_saved_width_and_with_a_wide_font(self):
        for width, px in ((220, 6), (420, 6), (300, 10)):
            with self.subTest(width=width, px=px):
                self.PX = px
                self.panel(width)
                want = self.size()
                self.assertEqual(want[0], width)
                self.every_scene(want)

    def test_the_same_holds_at_a_saved_height(self):
        for width, height in ((220, 160), (300, 167), (300, 172), (300, 183), (300, 199), (420, 320)):
            with self.subTest(width=width, height=height):
                self.panel(width, height)
                want = self.size()
                self.assertEqual(want[:2], (width, height))
                self.every_scene(want)

    def test_the_lowest_panel_keeps_the_urgent_cue_and_the_enemy_on_the_healer(self):
        self.panel(220, 160)
        view = self.g.ns.rotationView
        for due in (("red",), ("red", "blue one"), ("red", "blue one", "blue two"), ("red", "armed")):
            with self.subTest(due=due):
                self.offers(due)
                self.render(taunt="On your healer: Test Ogre   Target it, Judgement")
                self.assertEqual([c.kind for c in view.state.cues.values()], ["red"])
                self.assertEqual([n[1] for n in view.state.notes.values()], ["taunt"])
                self.assertEqual(view.ui.armed[1] is not None and view.ui.armed[1].IsShown(view.ui.armed[1]), "armed" in due)

    def test_a_higher_panel_shows_more_reminders(self):
        shown = []
        for height in (160, 184, 260):
            self.panel(300, height)
            self.render(**dict(self.REMINDERS, pull=False))
            shown.append(len(self.g.ns.rotationView.state.notes))
        self.assertLess(shown[0], shown[1])
        self.assertLess(shown[1], shown[2])

    def test_the_same_holds_with_the_ability_list(self):
        g = self.panel()
        compact = self.size()[1]
        g.G.FPLRotationDB.settings.compact = False
        # Every order of the table has five abilities, so the panel keeps room for five.
        g.lua.execute("""order({ "Holy Shield", "Judgement", "Consecration", "Seal of Fury", "Holy Strike" })
            local R = Mock.addon.rotation.R
            R.d = setmetatable({}, { __index = R.d })""")
        self.state()
        self.assertEqual(g.ns.rotationView.rowCount, 5)
        g.lua.execute("BASE = nil")
        want = self.size()
        self.assertGreater(want[1], compact)
        self.every_scene(want)

    def test_a_real_pull_starts_and_ends_in_place(self):
        g = self.panel()
        want = self.size()
        g.lua.execute("""
            FPLRotationData.dungeon_tips = { Maraudon = { long = { "Primordial Behemoth", "Celebrian Dryad" },
                exorcism = { "Putridus Satyr" }, mana = { "Maraudine Priest", "Theradrim Guardian" } } }
            Mock.addon.rotation.R.rebuild()
        """)
        for step in (lambda: g.leave_combat(), lambda: g.setTarget(None),
                     lambda: g.lua.execute('Mock.setInstance({ name = "Maraudon" })'), lambda: g.setTarget({}),
                     lambda: g.enter_combat(), lambda: self.cast("Seal of Fury"), lambda: g.leave_combat(),
                     lambda: g.lua.execute("Mock.leaveInstance()")):
            step()
            self.state()
            self.check(want, "real pull")
        self.assertEqual(g.errors, [])

    def test_the_setup_page_has_the_same_size(self):
        g = self.panel()
        want = self.size()
        g.lua.execute("Mock.addon.rotation.R.rebuild = function() return nil end; Mock.addon.rotation.R.d = nil")
        self.state()
        self.check(want, "no data")

    def test_an_enemy_on_a_party_member_is_named_beside_every_cue(self):
        self.panel()
        for due in (("red",), ("blue one",), ("red", "blue one"), ("red", "blue one", "blue two"), ("red", "armed")):
            with self.subTest(due=due):
                self.offers(due)
                self.render(taunt="Not on you: Test Ogre   Target it, Judgement")
                state = self.g.ns.rotationView.state
                self.assertEqual([n[1] for n in state.notes.values()], ["taunt"])
                self.assertLessEqual(len(state.cues), 2)
                self.assertEqual(state.cues[1].kind, due[0].split()[0])

    def test_what_is_left_out_is_named_and_the_talent_never_is(self):
        for width in (220, 300, 420):
            with self.subTest(width=width):
                self.panel(width)
                self.render(**dict(self.REMINDERS, pull=False))
                notes = [n[2] for n in self.g.ns.rotationView.state.notes.values()]
                self.assertEqual(notes[0], "Talent point: Improved Righteous Fury 2/3")
                self.assertEqual(notes[-1], "More in Preparation")
                self.render(pull=False, talent="Toughness 4/5")
                notes = [n[2] for n in self.g.ns.rotationView.state.notes.values()]
                self.assertEqual(notes, ["Talent point: Toughness 4/5"])

    def test_only_notes_on_the_panel_are_recorded_as_shown(self):
        self.panel()
        view = self.g.ns.rotationView
        self.render(rebuff="Blessing of Kings")
        self.assertTrue(view.noted.rebuff)
        self.offers(("red", "blue one"))
        self.render(rebuff="Blessing of Kings")
        self.assertFalse(view.noted.rebuff)


if __name__ == "__main__":
    unittest.main()
