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


def measures():
    return dict(seconds=20.0, threat=5000.0, dealt=2000.0, taken=1000.0, lowest=0.6, spent=400.0, healer=0.1, died=0.0)


def pull(i, band, low, play=None, mobs=3):
    return dict(start=f"2026-12-16T20:{i:02d}:00.000", band=band, mobs=mobs, seconds=20.0,
                log_values=dict(lowest=low, taken=1000.0, threat=5000.0),
                recorded=measures(), advice=measures(), play=play)


def pattern(yours="Consecration", advice="Holy Shield", band="5+ attackers", verdict="likely improvement", pulls=12,
            lowest=0.07, taken=-120.0, threat=600.0, run=True):
    """A disagreement pattern with its effect over the whole run, mana carried (play_disagreements.summarise)."""
    carried = dict(effect=dict(lowest=lowest, taken=taken, threat=threat), base=dict(lowest=0.55, taken=1200.0, threat=5000.0))
    return dict(band=band, yours=yours, advice=advice, verdict=verdict, pulls=pulls, run=carried if run else None)


def play(swings=10, met=5, start=2000, end=1500, cap=3000, attacked=False):
    return dict(swings=swings, shield_swings=met, mana_start=start, mana_end=end, mana_max=cap,
                healer_attacked=attacked)


def run_row():
    pulls = [pull(1, "2-4 attackers", 0.8, play(start=2800)),
             pull(2, "5+ attackers", 0.31, play(swings=20, met=4, start=600, attacked=True), mobs=11),
             pull(3, "5+ attackers", 0.5, play(swings=20, met=10), mobs=7),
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
            "Your health dropped to 31% on pull 2 of 4 (11 enemies). Enemies attacked your healer, "
            "Holy Shield coverage was 20%, and you started with only 20% mana.",
            "Holy Shield coverage was 40% overall (35% on pulls of 5 or more enemies).",
            "You had 93% mana before the first pull and 70% after the last. You started 1 of 4 pulls below 30% mana."])

    def test_tips_name_the_casts_that_differed_and_what_they_were_worth(self):
        t = rr.review(run_row(), [pattern()])
        self.assertEqual(t["tips"], ["On pulls with 5+ enemies (12), cast Holy Shield more often and Consecration "
                                     "less often. In the replay, your lowest health rose by 7 percentage points, "
                                     "damage taken fell by 10%, and threat rose by 12%."])

    def test_one_enemy_and_a_single_replay_change(self):
        self.assertEqual(rr.series([pull(1, "1 attacker", 0.6, play(swings=0), mobs=1)])[0]["what"], "1 enemy")
        self.assertEqual(rr.tip(dict(where="boss pulls (3)", casts=[("Holy Shield", 0.7)],
                                     effects=["damage taken fell by 6%"])),
                         "On boss pulls (3), cast Holy Shield more often. In the replay, damage taken fell by 6%.")

    def test_one_pull_and_several_deaths(self):
        pulls = run_row()["pulls"]
        self.assertEqual(rr.mana_line(pulls[:1]), "You started the pull with 93% mana and finished with 50%.")
        for p in pulls[:3]:
            p["log_values"]["lowest"] = 0
        self.assertEqual(rr.lowest_line(pulls), "You died on pulls 1, 2, and 3 of 4.")

    def test_a_death_leads(self):
        row = run_row()
        row["pulls"][3]["log_values"]["lowest"] = 0.0
        t = rr.review(row)
        self.assertEqual(t["deaths"], 1)
        self.assertTrue(t["lines"][0].startswith("You died on pull 4 of 4 (a boss)"))

    def test_a_change_that_costs_later_pulls_their_mana_is_no_tip(self):
        """Sunken Temple, 24 December 2026: 47 more Consecrations made more threat on their own pulls and less over the run."""
        short = pattern(yours=None, advice="Consecration", verdict="better as you played", pulls=24, threat=-67752.0)
        thin = pattern(band="1 attacker", pulls=2)
        old = pattern(band="Single boss", run=False)
        self.assertEqual(rr.moves([short, thin, old, pattern(band="1 attacker", verdict="cannot conclude")]), [])
        better = [pattern(yours=None, advice="Holy Strike"), pattern(), pattern(band="2-4 attackers", advice=None)]
        self.assertEqual([(m["where"], m["casts"]) for m in rr.moves([short, *better])], [
            ("pulls with 5+ enemies (12)", [("Holy Strike", 1)]), ("pulls with 2-4 enemies (12)", [("Consecration", -1)])])

    def test_the_page_gets_each_pull_its_shares_and_the_steps(self):
        t = rr.review(run_row(), [pattern()])
        self.assertEqual([p.get("low") for p in t["series"]], [80, 31, 50, 70])
        self.assertEqual(t["series"][1], dict(what="11 enemies", low=31, why=(
            "Enemies attacked your healer, Holy Shield coverage was 20%, and you started with only 20% mana.")))
        self.assertEqual((t["shield"], t["mana"], t["minutes"]), (0.4, 0.5, 3))
        self.assertEqual(t["steps"], [dict(
            spell="Holy Shield", title="Cast Holy Shield more often", where="Pulls with 5+ enemies (12)",
            text="Cast Consecration less often. In the replay, your lowest health rose by 7 percentage points, "
                 "damage taken fell by 10%, and threat rose by 12%.")])

    def test_values_the_log_lacks_stay_out_of_the_page(self):
        row = run_row()
        for p in row["pulls"]:
            p["play"] = None
        row["pulls"][0]["log_values"]["lowest"] = None
        row["pulls"][1]["log_values"]["lowest"] = 0.0
        t = rr.review(row)
        self.assertNotIn("shield", t)
        self.assertNotIn("mana", t)
        self.assertEqual(t["series"][:2], [dict(what="3 enemies"), dict(what="11 enemies", low=0, died=True)])

    def test_no_tip_when_the_advice_did_no_better_or_could_not_be_measured(self):
        self.assertEqual(rr.review(run_row(), [pattern(verdict="equivalent")])["tips"], [
            "Counting the mana left for your later pulls, no change to your casts clearly did better in the replay."])
        self.assertEqual(rr.review(run_row())["tips"], [])

    def test_rows_written_before_the_review_existed(self):
        row = run_row()
        for p in row["pulls"]:
            p.pop("play")
        self.assertEqual(len(rr.review(row)["lines"]), 1)

    def test_the_table_file_and_the_report(self):
        t = rr.review(run_row(), [pattern()])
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
        table = rr.review(run_row(), [pattern()])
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
        self.assertEqual(f.pullName.GetText(f.pullName), "Pull 2 of 4, 11 enemies")      # the lowest one
        self.assertEqual(f.pullLow.GetText(f.pullLow), "31% health")
        self.assertIn("Enemies attacked your healer", f.pullWhy.GetText(f.pullWhy))
        self.assertEqual(f.shield.value.GetText(f.shield.value), "40%")
        self.assertEqual(g.G.FPLRotationDB.review_seen, "2026-12-16T19:47:14 Maraudon")
        self.assertEqual(g.chat, [])                                   # silent
        f.Hide(f)
        g.fire("PLAYER_ENTERING_WORLD", False, False)
        self.assertFalse(f.IsShown(f))                                 # seen: not again by itself
        g.slash("/fpl review")
        self.assertTrue(f.IsShown(f))
        self.assertEqual(g.errors, [])

    def test_the_changes_to_try_are_headed_by_their_pulls(self):
        """An ability named for two pull sizes must not look like the same advice twice (Chris, 25 December 2026)."""
        effects = ["your lowest health rose by 1 percentage point", "threat rose by 15%"]
        moves = [dict(where="single-target pulls (11)", casts=[("Holy Strike", 1.0)], effects=effects),
                 dict(where="pulls with 5+ enemies (41)", casts=[("Holy Strike", 2.0), ("Consecration", -1.0)],
                      effects=effects),
                 dict(where="boss pulls (9)", casts=[], effects=[])]
        table = dict(rr.review(run_row()), steps=[rr.step(m) for m in moves])
        with tempfile.TemporaryDirectory() as folder:
            data = rr.write(table, Path(folder)).read_text(encoding="utf-8")
        g = Game(prelude=data).login()
        replay = "In the replay, your lowest health rose by 1 percentage point and threat rose by 15%."
        rows = [self.window(g).steps.rows[i] for i in (1, 2, 3)]
        self.assertEqual([tuple(part.GetText(part) for part in (r.where, r.casts, r.replay)) for r in rows], [
            ("Single-target pulls (11)", "Cast Holy Strike more often.", replay),
            ("Pulls with 5+ enemies (41)", "Cast Holy Strike more often.\nCast Consecration less often.", replay),
            ("Boss pulls (9)", "Follow the panel's order.", "")])
        self.assertTrue(all(r.icon is None for r in rows))             # an icon would sort them by ability
        self.assertEqual(g.errors, [])

    def test_picking_a_bar_shows_that_pull(self):
        g = self.game()
        f = self.window(g)
        f.bars[4].Click(f.bars[4])
        self.assertEqual(f.pullName.GetText(f.pullName), "Pull 4 of 4, a boss")
        self.assertEqual(f.pullLow.GetText(f.pullLow), "70% health")

    def test_a_table_from_before_the_page_shows_its_sentences(self):
        table = rr.review(run_row(), [pattern()])
        for key in ("series", "steps", "shield", "mana", "minutes"):
            table.pop(key)
        with tempfile.TemporaryDirectory() as folder:
            data = rr.write(table, Path(folder)).read_text(encoding="utf-8")
        g = Game(prelude=data).login()
        f = self.window(g)
        self.assertIn("Your health dropped to 31% on pull 2 of 4", f.plain.GetText(f.plain))
        self.assertIn("cast Holy Shield more often", f.steps.rows[1].casts.GetText(f.steps.rows[1].casts))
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
