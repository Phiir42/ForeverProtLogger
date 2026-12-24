"""The run review (pipeline/run_review.py): facts read from a recorded pull, the review built from a run's holdout
row, the table file it writes, and the window that shows it in game (addon RunReview.lua, mock only: the mock
stores the text and the shown state and draws nothing)."""
import tempfile
import unittest
from pathlib import Path

import checkout_paths  # noqa: F401
from harness import Game
from pipeline import lua_data
from pipeline import run_review as rr
from pipeline import run_predictions as ar


def trace(shield_on_at_start=False):
    """A recorded pull of 20 s: six swings at you, Holy Shield cast at 4 s and gone at 12 s, mana 900 -> 300."""
    auras = [dict(name="Holy Shield", t=-2.0)] if shield_on_at_start else []
    return dict(length=20.0, carry_in=dict(auras=auras),
                aura_events=[dict(name="Holy Shield", event="applied", t=4.0),
                             dict(name="Holy Shield", event="removed", t=12.0),
                             dict(name="Seal of Fury", event="applied", t=5.0)],
                incoming=[dict(t=t) for t in (1.0, 3.0, 5.0, 8.0, 15.0, 25.0)],
                mana_readings=[dict(t=0.5, mana=900, mana_max=3000), dict(t=19.0, mana=300, mana_max=3000),
                               dict(t=22.0, mana=100, mana_max=3000)])


def measures(lowest=0.6, taken=1000.0, threat=5000.0, casts=None):
    return dict(seconds=20.0, threat=threat, dealt=2000.0, taken=taken, lowest=lowest, spent=400.0, healer=0.1,
                died=0.0, casts=casts or {})


def pull(i, band, low, play=None, recorded=None, advice=None, mobs=3):
    return dict(start=f"2026-12-16T20:{i:02d}:00.000", band=band, mobs=mobs, seconds=20.0,
                log_values=dict(lowest=low, taken=1000.0, threat=5000.0),
                recorded=recorded or measures(), advice=advice or measures(), play=play)


def play(swings=10, met=5, start=2000, end=1500, cap=3000, attacked=False):
    return dict(swings=swings, shield_swings=met, mana_start=start, mana_end=end, mana_max=cap,
                healer_attacked=attacked)


def run_row():
    packs = dict(recorded=measures(lowest=0.55, taken=1200.0, casts={"Holy Shield": 0.5, "Consecration": 3.0}),
                 advice=measures(lowest=0.62, taken=1080.0, threat=5600.0,
                                 casts={"Holy Shield": 2.5, "Consecration": 2.0}))
    pulls = [pull(1, "2-4 attackers", 0.8, play(start=2800)),
             pull(2, "5+ attackers", 0.31, play(swings=20, met=4, start=600, attacked=True), mobs=11, **packs),
             pull(3, "5+ attackers", 0.5, play(swings=20, met=10), mobs=7, **packs),
             pull(4, "Single boss", 0.7, play(end=2100), mobs=1)]
    return dict(zone="Maraudon", session="2026-12-16T19:47:14", level=52, pulls=pulls)


class PullPlay(unittest.TestCase):
    def test_shield_swings_and_mana_from_the_trace(self):
        got = rr.pull_play(trace(), healer_attacked=True)
        # 25 s is after the pull's end; 5 and 8 s fall inside the shield's 4 to 12 s
        self.assertEqual((got["swings"], got["shield_swings"]), (5, 2))
        self.assertEqual((got["mana_start"], got["mana_end"], got["mana_max"]), (900, 300, 3000))
        self.assertTrue(got["healer_attacked"])

    def test_a_shield_carried_into_the_pull_counts_from_its_start(self):
        self.assertEqual(rr.pull_play(trace(shield_on_at_start=True))["shield_swings"], 4)

    def test_an_empty_trace_reads_nothing(self):
        got = rr.pull_play({})
        self.assertEqual((got["swings"], got["mana_start"]), (0, None))


class Review(unittest.TestCase):
    def test_the_lines_name_the_lowest_pull_and_why(self):
        t = rr.review(run_row())
        self.assertEqual((t["zone"], t["date"], t["pulls"], t["deaths"]), ("Maraudon", "16 December", 4, 0))
        self.assertEqual(t["lines"], [
            "Lowest health 31% on pull 2 of 4 (11 attackers): enemies attacked your healer, Holy Shield was up for "
            "20% of the swings at you, you opened it at 20% mana.",
            "Holy Shield was up for 40% of the enemy swings at you (35% on pulls of 5 or more).",
            "Mana 93% at the first pull, 70% after the last; 1 of 4 pulls opened under 30%."])

    def test_tips_name_the_casts_that_differed_and_what_they_were_worth(self):
        t = rr.review(run_row())
        self.assertEqual(t["tips"], ["On 5+ attacker pulls (2), cast Holy Shield 2.0 more and Consecration 1.0 fewer "
                                     "per pull: in the replay, lowest health +7 pts, damage taken -10%, threat +12%."])

    def test_a_death_leads(self):
        row = run_row()
        row["pulls"][3]["log_values"]["lowest"] = 0.0
        t = rr.review(row)
        self.assertEqual(t["deaths"], 1)
        self.assertTrue(t["lines"][0].startswith("You died on pull 4 of 4 (a boss)"))

    def test_the_page_gets_each_pull_its_shares_and_the_steps(self):
        t = rr.review(run_row())
        self.assertEqual([p.get("low") for p in t["series"]], [80, 31, 50, 70])
        self.assertEqual(t["series"][1], dict(what="11 attackers", low=31, why=(
            "Enemies attacked your healer, Holy Shield was up for 20% of the swings at you, you opened it at 20% mana.")))
        self.assertEqual((t["shield"], t["mana"], t["minutes"]), (0.4, 0.5, 3))
        self.assertEqual(t["steps"], [dict(
            spell="Holy Shield", title="Cast Holy Shield more often", where="5+ attacker pulls (2)",
            text="Per pull: Holy Shield 2.0 more and Consecration 1.0 fewer. "
                 "In the replay: lowest health +7 pts, damage taken -10%, threat +12%.")])

    def test_values_the_log_lacks_stay_out_of_the_page(self):
        row = run_row()
        for p in row["pulls"]:
            p["play"] = None
        row["pulls"][0]["log_values"]["lowest"] = None
        row["pulls"][1]["log_values"]["lowest"] = 0.0
        t = rr.review(row)
        self.assertNotIn("shield", t)
        self.assertNotIn("mana", t)
        self.assertEqual(t["series"][:2], [dict(what="3 attackers"), dict(what="11 attackers", low=0, died=True)])

    def test_no_tip_when_the_advice_did_no_better(self):
        row = run_row()
        for p in row["pulls"]:
            p["advice"] = dict(p["recorded"])
        self.assertEqual(rr.review(row)["tips"], ["Your casts did as well as the advice in the replay on every "
                                                  "pull size."])

    def test_rows_written_before_the_review_existed(self):
        row = run_row()
        for p in row["pulls"]:
            p.pop("play")
            p["recorded"].pop("casts", None)
        t = rr.review(row)
        self.assertEqual(len(t["lines"]), 1)
        self.assertTrue(t["tips"][0].startswith("On 5+ attacker pulls (2), follow the panel's order: in the replay"))

    def test_the_table_file_and_the_report(self):
        t = rr.review(run_row())
        with tempfile.TemporaryDirectory() as folder:
            path = rr.write(t, Path(folder))
            self.assertEqual(path.name, "RunReviewData.lua")
            read = lua_data.read_table(path, "FPLRunReview")
        self.assertEqual(read["id"], "2026-12-16T19:47:14 Maraudon")
        self.assertEqual(read["lines"], t["lines"])
        text = "\n".join(rr.markdown(t))
        self.assertIn("## In game", text)
        self.assertIn("Next time:", text)

    def test_the_after_run_summary_starts_with_the_review(self):
        row = run_row()
        row.update(log="x.txt", healer=True, prior_sessions=3, first_visit=False, history_pulls=4,
                   sources={"own pulls": []})
        text = ar.summary(row, review=rr.review(row))
        self.assertLess(text.index("## In game"), text.index("## Forecast against the run"))


class InGame(unittest.TestCase):
    def game(self, sv="", inside=False):
        table = rr.review(run_row())
        with tempfile.TemporaryDirectory() as folder:
            data = rr.write(table, Path(folder)).read_text(encoding="utf-8")
        prelude = data + ("Mock.setInstance({ name = 'Maraudon' })" if inside else "")
        return Game(prelude=prelude, sv_text=sv or None).login()

    def window(self, g):
        return g.ns.runReview.frame

    def test_shown_once_after_login_outside_an_instance(self):
        g = self.game()
        f = self.window(g)
        self.assertTrue(f.IsShown(f))
        self.assertEqual(f.hero.title.GetText(f.hero.title), "Maraudon")
        self.assertEqual(f.hero.sub.GetText(f.hero.sub), "4 pulls  \u00b7  3 min")
        self.assertEqual(f.pullName.GetText(f.pullName), "Pull 2 of 4, 11 attackers")      # the lowest one
        self.assertEqual(f.pullLow.GetText(f.pullLow), "31% health")
        self.assertIn("Enemies attacked your healer", f.pullWhy.GetText(f.pullWhy))
        self.assertEqual(f.shield.value.GetText(f.shield.value), "40%")
        step = f.steps.rows[1]
        self.assertEqual(step.title.GetText(step.title), "Cast Holy Shield more often")
        self.assertEqual(g.G.FPLRotationDB.review_seen, "2026-12-16T19:47:14 Maraudon")
        self.assertEqual(g.chat, [])                                   # silent
        f.Hide(f)
        g.fire("PLAYER_ENTERING_WORLD", False, False)
        self.assertFalse(f.IsShown(f))                                 # seen: not again by itself
        g.slash("/fpl review")
        self.assertTrue(f.IsShown(f))
        self.assertEqual(g.errors, [])

    def test_picking_a_bar_shows_that_pull(self):
        g = self.game()
        f = self.window(g)
        f.bars[4].Click(f.bars[4])
        self.assertEqual(f.pullName.GetText(f.pullName), "Pull 4 of 4, a boss")
        self.assertEqual(f.pullLow.GetText(f.pullLow), "70% health")

    def test_a_table_from_before_the_page_shows_its_sentences(self):
        table = rr.review(run_row())
        for key in ("series", "steps", "shield", "mana", "minutes"):
            table.pop(key)
        with tempfile.TemporaryDirectory() as folder:
            data = rr.write(table, Path(folder)).read_text(encoding="utf-8")
        g = Game(prelude=data).login()
        f = self.window(g)
        self.assertIn("Lowest health 31% on pull 2 of 4", f.plain.GetText(f.plain))
        self.assertIn("cast Holy Shield 2.0 more", f.steps.rows[1].text.GetText(f.steps.rows[1].text))
        self.assertFalse(f.chart.IsShown(f.chart))
        self.assertEqual(g.errors, [])

    def test_the_setting_keeps_it_from_opening_by_itself(self):
        g = self.game(sv="FPLRotationDB = { settings = { review_popup = false } }")
        self.assertIsNone(self.window(g))
        g.slash("/fpl review")
        self.assertTrue(self.window(g).IsShown(self.window(g)))

    def test_seen_before_stays_closed(self):
        g = self.game(sv="FPLRotationDB = { review_seen = '2026-12-16T19:47:14 Maraudon' }")
        self.assertIsNone(self.window(g))

    def test_waits_until_you_leave_the_instance(self):
        g = self.game(inside=True)
        self.assertIsNone(self.window(g))
        g.leaveInstance()
        self.assertTrue(self.window(g).IsShown(self.window(g)))

    def test_no_review_installed(self):
        g = Game().login()
        out = g.slash("/fpl review")
        self.assertIn("no run review installed yet", " ".join(out))
        self.assertEqual(g.errors, [])

    def test_another_format_is_set_aside(self):
        g = Game(prelude="FPLRunReview = { format = 9, id = 'x', lines = {} }").login()
        self.assertIsNone(self.window(g))


if __name__ == "__main__":
    unittest.main()
