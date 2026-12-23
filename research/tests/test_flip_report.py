"""What the flip map reports say and draw (research/flip_report.py and research/flip_page.py)."""
from dataclasses import replace
from html import escape
from html.parser import HTMLParser
import json
import math
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from pipeline import live_encounters as le
from research import flip_assumptions as fa
from research import flip_maps as fm
from research import flip_page as page
from research import flip_report as fr
from research.flip_points import Flip
from test_flip_trials import PACK, recorded, world

MADE = {}


def setUpModule():
    unittest.enterModuleContext(mock.patch.dict(os.environ, FPL_SIM_WORKERS="1"))
    w = world(recorded(2), names=("1 attacker", PACK, le.BOSS_BAND))
    w = replace(w, gaps={"5+ attackers": "5+ attackers: no complete recorded pull near your level"}, sample=2, level=54)
    with mock.patch.object(fm, "ROUNDS", 1):
        MADE.update(json.loads(json.dumps(fm.report(fm.sweep(w, assumptions=("damage", "enemies", "healer"))))))


LEAD = dict(survival=.063, survival_se=.0074, effect_se=.0057, pulls_se=.0061, threat=-.0709, threat_se=.0015,
            damage=-.0626)
TIES = dict(ties=dict(survival=.02, threat=le.TOLERANCE, damage=le.TOLERANCE))
SEALS = (le.ps.FURY, le.ps.CRUSADER)
SWINGS = dict(title="Enemy swing timing at the same damage per second",
              unit="seconds between one enemy's recorded swings", digits=2, suffix=" s", names=None)


def choice(kind="aura", reason="survival", picked=1, installed=1, lead=None, options=(le.RETRIBUTION, le.DEVOTION),
           **kw):
    other = 1 - picked
    leads, reasons = [None, None], [None, None]
    leads[other], reasons[other] = lead or LEAD, reason
    return dict(dict(kind=kind, title="Aura, 2-4 attackers", options=list(options), picked=picked, installed=installed,
                     leads=leads, reasons=reasons, sure=1., held=False, pulls=123, runs=4, bands=["2-4 attackers"]),
                **kw)


def flip(value=4.1, low=3.02, high=6.11, up=True, to=0, why="threat", reach="inside", **kw):
    return dict(dict(value=value, low=low, high=high, up=up, to=to, why=why, reach=reach, share=1.), **kw)


def mapped(*flips, today=2.64):
    return dict(assumption="swings", today=today, covered=[2.02, 3.99], flips=list(flips),
                settings=[dict(value=v) for v in (1.06, 2.64, 6.34)])


class Words(unittest.TestCase):
    def test_a_flip_names_its_value_interval_winner_and_reason(self):
        self.assertEqual(fr.flip_text(flip(), choice(), SWINGS, mapped(flip())),
                         "above 4.10 s (random rolls: 3.02 s to 6.11 s) Retribution Aura wins: survival ties "
                         "and it makes more threat")
        below = flip(value=1.5, low=1.2, high=1.9, up=False, why="survival")
        self.assertEqual(fr.flip_text(below, choice(), SWINGS, mapped(below)),
                         "below 1.50 s (random rolls: 1.20 s to 1.90 s) Retribution Aura wins: it costs the "
                         "healer less")

    def test_every_section_says_that_its_intervals_leave_out_which_pulls_were_recorded(self):
        """The redraws move the rolls alone. For the seal before trash other pulls move a flip much further."""
        self.assertEqual(fr.rolls_note(choice()),
                         "The intervals of this choice cover the random rolls and the measured effects on the group, "
                         "not which pulls were recorded. Another sample of similar pulls gives today's lead in "
                         "survival over Retribution Aura two standard errors of 1.2%, rolls included.")
        orders = ("installed order", "with Consecration last")
        self.assertIn("cover the random rolls, not which pulls were recorded. Another sample of similar pulls gives "
                      "today's lead in survival over the installed order two standard errors of 1.2%",
                      fr.rolls_note(choice("order", "threat", options=orders)))
        unknown = ("The intervals of this choice cover the random rolls, not which pulls were recorded. These trials "
                   "don't measure what other pulls would change, which can be more.")
        without = {k: v for k, v in LEAD.items() if k != "pulls_se"}
        for made in (choice("seal", "threat", lead=without, options=SEALS),
                     choice("order", "damage", lead=without, options=orders)):
            self.assertEqual(fr.rolls_note(made), unknown)
        for text in (fr.markdown(MADE), page.page(MADE)):       # in every section and once on top
            self.assertEqual(text.count("not which pulls were recorded."), len(MADE["choices"]) + 1)
            self.assertNotIn("95% interval", text)
            self.assertNotIn("is shown and decides nothing", text)

    def test_a_choice_that_changes_back_is_not_called_a_lasting_change(self):
        """Both changes are given, and the summary says between which values the other option wins."""
        out = flip(value=2.1, low=2., high=2.2, up=False, why="replay error")
        back = flip(value=1.4, low=1.3, high=1.5, up=False, to=1, why="survival")
        m = mapped(out, back)
        self.assertEqual(fr.flips_text(choice(), SWINGS, m),
                         "below 2.10 s (random rolls: 2.00 s to 2.20 s) Retribution Aura wins: the other order "
                         "is ahead on survival alone, by less than the replay error; below 1.40 s (random rolls: "
                         "1.30 s to 1.50 s) Devotion Aura wins again: it costs the healer less")
        report = dict(assumptions=dict(swings=SWINGS))
        self.assertEqual(fr.inside(report, choice(maps=[m])), ["swing timing from 1.40 s to 2.10 s"])
        self.assertIn("from 1.40 s to 2.10 s</span>", page._matrix_cell(report, choice(maps=[m]), m))

    def test_the_part_of_the_recorded_range_without_trials_is_named(self):
        """Trials from 1.06 s to 6.34 s say nothing about the pulls recorded on either side of them."""
        m = dict(mapped(), covered=[.5, 7.])
        self.assertEqual(fr.flips_text(choice(), SWINGS, m),
                         "no flip from 1.06 s to 6.34 s; the recorded values from 0.50 s to 1.06 s and from 6.34 s to "
                         "7.00 s weren't tested")
        self.assertTrue(fr.flips_text(choice(), SWINGS, dict(m, flips=[flip()])).endswith(
            "makes more threat; the recorded values from 0.50 s to 1.06 s and from 6.34 s to 7.00 s weren't tested"))
        report = dict(assumptions=dict(swings=SWINGS))
        self.assertEqual(fr.not_tested(report, choice(maps=[m])),
                         ["swing timing from 0.50 s to 1.06 s and from 6.34 s to 7.00 s"])
        cell = page._matrix_cell(report, choice(maps=[m]), m)
        self.assertIn("<span>no flip</span><span>from 0.50 s to 1.06 s not tested</span>"
                      "<span>from 6.34 s to 7.00 s not tested</span>", cell)
        self.assertIn("<h3>Recorded values without trials</h3><ul>",
                      page._reached(dict(report, choices=[choice(maps=[m])])))

    def test_a_range_that_was_tested_whole_has_no_such_note(self):
        """Ends that differ by less than the shown digits are the same to the reader."""
        m = dict(mapped(), covered=[1.0599, 6.3401])
        report = dict(assumptions=dict(swings=SWINGS))
        self.assertEqual(fr.flips_text(choice(), SWINGS, m), "no flip from 1.06 s to 6.34 s")
        self.assertEqual(fr.not_tested(report, choice(maps=[m])), [])
        self.assertNotIn("not tested", page._matrix_cell(report, choice(maps=[m]), m))

    def test_a_flip_that_hardly_any_redraw_repeats_says_so(self):
        for end in ("under", "over"):
            rare = flip(low=end, high=end, share=.015)
            self.assertIn("above 4.10 s (in only 2% of the redrawn rolls) Retribution Aura wins",
                          fr.flip_text(rare, choice(), SWINGS, mapped(rare)))
            self.assertNotIn("NaN", page._matrix_cell(dict(assumptions=dict(swings=SWINGS)), choice(), mapped(rare)))

    def test_an_open_interval_is_said_to_be_open(self):
        up, down = flip(low=2.64, high="over"), flip(value=1.5, low="under", high=2.64, up=False)
        self.assertIn("above 4.10 s (random rolls: 2.64 s to over 6.34 s)",
                      fr.flip_text(up, choice(), SWINGS, mapped(up)))
        self.assertIn("below 1.50 s (random rolls: under 1.06 s to 2.64 s)",
                      fr.flip_text(down, choice(), SWINGS, mapped(down)))

    def test_a_change_only_the_error_allows_is_not_called_a_flip(self):
        up = flip(value=None, low=5.2, high="over", to=None, why=None)
        down = dict(up, low="under", high=1.3, up=False)
        self.assertEqual(fr.flips_text(choice(), SWINGS, mapped(up)),
                         "no flip up to 6.34 s, though one above 5.20 s is within the error")
        self.assertEqual(fr.flips_text(choice(), SWINGS, mapped(down)),
                         "no flip down to 1.06 s, though one below 1.30 s is within the error")
        self.assertEqual(fr.flips_text(choice(), SWINGS, mapped(down, up)),
                         "no flip from 1.06 s to 6.34 s, though one below 1.30 s or above 5.20 s is within the error")
        # An interval that starts between the last tested value and its rounding.
        self.assertEqual(fr.flips_text(choice(), SWINGS, mapped(dict(down, high=1.0602))),
                         "no flip down to 1.06 s, though one at 1.06 s is within the error")
        self.assertIn("; no flip up to 6.34 s, though one above 5.20 s is within the error",
                      fr.flips_text(choice(), SWINGS, mapped(flip(value=1.5, low=1.2, high=1.9, up=False), up)))

    def test_a_flip_beside_todays_value_is_said_to_be_there(self):
        """Both would read as today's own number."""
        up, down = flip(value=2.644), flip(value=2.636, up=False)
        self.assertIn("just above today's 2.64 s (random rolls: 3.02 s", fr.flip_text(up, choice(), SWINGS, mapped(up)))
        self.assertIn("just below today's 2.64 s (random rolls: 3.02 s",
                      fr.flip_text(down, choice(), SWINGS, mapped(down)))

    def test_no_flip_is_said_plainly(self):
        self.assertEqual(fr.flips_text(choice(), SWINGS, mapped()), "no flip from 1.06 s to 6.34 s")

    def test_a_value_is_read_with_its_unit(self):
        self.assertEqual(fr.measured(2.64, SWINGS), "2.64 seconds between one enemy's recorded swings")
        self.assertEqual(fr.measured(30, dict(unit="% of your health in the median direct heal", digits=0)),
                         "30% of your health in the median direct heal")

    def test_the_healer_can_be_anyone(self):
        """The JSON takes the words for an assumption from flip_assumptions."""
        words = [f"{a.title} {a.unit} {a.names}" for a in fa.assumptions(None)]
        for text in (*words, *fr.notes(MADE), page.page(MADE)):
            self.assertNotRegex(text, r"(?i)\b(she|hers?)\b")

    def test_the_tie_rule_that_decides_is_named(self):
        orders = ("installed order", "without Holy Strike")
        for made, words in ((choice("aura"), "all three tie and ties go to Retribution Aura"),
                            (choice("order", options=orders), "all three tie and ties go to the installed order"),
                            (choice("seal"), "the gain in threat is no longer above two standard errors")):
            self.assertIn(words, fr.flip_text(flip(why="tie"), made, SWINGS, mapped()))

    def test_the_headline_gives_the_lead_beside_its_error(self):
        self.assertEqual(fr.headline(choice()),
                         "Devotion Aura wins today, as installed. It costs the healer 6.3% less than Retribution Aura "
                         "(two standard errors: 1.5% from random rolls, 1.1% from the measured effects on the group).")
        lead = {k: v for k, v in dict(LEAD, effect_se=0.).items() if k != "pulls_se"}
        self.assertIn("(two standard errors: 1.5% from random rolls).", fr.headline(choice("seal", lead=lead)))

    def test_a_tie_is_called_a_tie(self):
        lead = dict(LEAD, survival=.004, threat=.01, effect_se=0.)
        text = fr.headline(choice("order", "tie", 0, 0, lead, ("installed order", "with Consecration last")))
        self.assertEqual(text, "The installed order wins today. It ties with the order with Consecration last on "
                               "survival, threat and damage, and ties go to the installed order.")

    def test_a_pick_that_is_not_installed_is_explained(self):
        self.assertTrue(fr.headline(choice(installed=0)).endswith("The installed table has Retribution Aura."))
        self.assertTrue(fr.headline(choice(installed=None)).endswith("The installed table names no aura."))
        lead = dict(LEAD, survival=.035, effect_se=0.)
        found = dict(pick="installed order", runs=8, pulls=104)
        made = choice("order", "survival", 1, 0, lead, ("installed order", "with Consecration last"), held=True,
                      whole_runs=found)
        text = fr.headline(made)
        self.assertIn("The order with Consecration last wins today, one pull at a time. It costs the healer 3.5% less "
                      "than the installed order", text)
        self.assertTrue(text.endswith(
            "The installed order stays, because the comparison over whole dungeon runs (run-orders.json: 8 runs with "
            "104 pulls of this size) keeps it. There an order pays for its mana in the pulls after it."), text)

    def test_whole_runs_that_picked_another_order_do_not_keep_the_installed_one(self):
        orders = ("installed order", "with Consecration last")
        found = dict(pick="without Holy Strike", runs=8, pulls=104)
        for picked, reason in ((1, "survival"), (0, "tie")):
            text = fr.headline(choice("order", reason, picked, 0, options=orders, held=False, whole_runs=found))
            self.assertNotIn("stays, because", text)
            self.assertTrue(text.endswith(
                "The comparison over whole dungeon runs (run-orders.json: 8 runs with 104 pulls of this size) picked "
                "the order without Holy Strike, which the next build installs."), text)

    def test_an_order_without_a_comparison_over_whole_runs_says_so(self):
        orders = ("installed order", "with Consecration last")
        self.assertTrue(fr.headline(choice("order", "survival", 1, 0, options=orders)).endswith(
            "The order with Consecration last isn't installed, and run-orders.json holds no comparison of the "
            "installed order over whole dungeon runs."))
        self.assertNotIn("run-orders", fr.headline(choice("order", "tie", 0, 0, options=orders)))

    def test_an_aura_lead_that_would_not_replace_an_order_says_so(self):
        """The auras are chosen without the margin that select gives the installed order, so the note has to appear
        exactly where that rule would have kept the other aura."""
        said = set()
        for cost, threat in ((.404, 607.), (.404, 653.), (.39, 607.), (.404, 720.), (.36, 653.)):
            rows = [dict(survival=.431, value=653., dps=218., survival_se=0.),
                    dict(survival=cost, value=threat, dps=204., survival_se=0.)]
            self.assertIs(le.aura_pick(rows), rows[1])
            text = fr.error_note(TIES, choice(rows=rows))
            self.assertEqual(bool(text), le.select(rows) is rows[0], (cost, threat))
            said.add(bool(text))
        self.assertEqual(said, {True, False})
        text = fr.error_note(TIES, choice(rows=[dict(survival=.431, value=653.), dict(survival=.404, value=607.)]))
        for words in ("below 8%", "live_encounters.TOLERANCE", "live_encounters.aura_pick", "live_encounters.select",
                      "Retribution Aura would stay if it were installed"):
            self.assertIn(words, text)
        rows = [dict(survival=.431, value=653.), dict(survival=.43, value=553.)]
        self.assertEqual(fr.error_note(TIES, choice(reason="threat", picked=0, rows=rows)), "")

    def test_a_seal_lead_stands_beside_the_error_of_the_simulator(self):
        for threat, words in ((.0037, "about 8% (live_encounters.TOLERANCE), 22 times this lead"),
                              (.0321, "about 8% (live_encounters.TOLERANCE), 2.5 times this lead")):
            text = fr.error_note(TIES, choice("seal", "threat", lead=dict(LEAD, threat=threat), options=SEALS))
            self.assertIn(words, text)
            self.assertIn("live_encounters.prepull_pick", text)
            self.assertIn("It doesn't show which seal is better in the game", text)
        self.assertEqual(fr.error_note(TIES, choice("seal", "threat", lead=dict(LEAD, threat=.09), options=SEALS)), "")
        even = fr.error_note(TIES, choice("seal", "tie", 0, 0, dict(LEAD, threat=0.), SEALS))
        self.assertIn("8% (live_encounters.TOLERANCE). ", even)

    def test_the_installed_order_is_listed_with_what_the_trials_leave_out(self):
        order = dict(cast=["Judgement", "Holy Shield", "Consecration"], reserve=True, left_out=[le.ps.HAMMER])
        self.assertEqual(fr.installed_order(choice("order", order=order)),
                         "Installed: Judgement > Holy Shield > Consecration (Holy Shield mana kept). The trials leave "
                         "out Hammer of Wrath, which the build adds after this comparison.")
        self.assertEqual(fr.installed_order(choice("order", order=dict(order, reserve=False, left_out=[]))),
                         "Installed: Judgement > Holy Shield > Consecration.")
        self.assertEqual(fr.installed_order(choice()), "")
        made = next(c for c in MADE["choices"] if c["kind"] == "order")
        self.assertIn(f"\n\n{fr.installed_order(made)}\n\n", fr.markdown(MADE))
        self.assertIn(f">{escape(fr.installed_order(made))}</p>", page.page(MADE))

    def test_the_notes_say_which_aura_the_other_trials_play(self):
        """It explains why one setup has another cost in another section."""
        self.assertIn(f"play the aura that the saved export holds, {MADE['aura']}, whichever aura wins here",
                      " ".join(fr.notes(MADE)))
        self.assertIn("play the aura that the saved export holds, whichever aura wins here",
                      " ".join(fr.notes(dict(MADE, aura=None))))

    def test_an_order_and_an_item_need_no_such_note(self):
        orders = ("installed order", "with Consecration last")
        self.assertEqual(fr.error_note(TIES, choice("order", options=orders)), "")
        self.assertEqual(fr.error_note(TIES, choice("gear", "worth", lead=dict(LEAD, worth=3.))), "")

    def test_an_unsure_pick_says_how_often_the_error_changes_it(self):
        self.assertIn("In 10% of the redrawn rolls another option wins.",
                      fr.headline(choice(sure=.9)))
        self.assertNotIn("redrawn", fr.headline(choice(sure=1.)))

    def test_the_redraws_for_and_against_a_pick_add_up(self):
        """200 redraws give half percents, which both shares round."""
        for lost in range(11, 60):
            made = choice(sure=1 - lost / 200)
            held, other = (int(re.search(r"(\d+)% of the redrawn rolls", text)[1])
                           for text in (fr.unsure(made), fr.headline(made)))
            self.assertEqual(held + other, 100, lost)

    def test_a_seal_gives_its_gain_and_error_to_the_same_digit(self):
        for gain, error, more, twice in (.0187, .003, "1.9%", "0.6%"), (.0037, .0004, "0.37%", "0.08%"):
            lead = dict(LEAD, threat=gain, threat_se=error)
            words = f"{more} more threat net of mana than Seal of Fury (two standard errors: {twice})"
            self.assertIn(words, fr.headline(choice("seal", "threat", lead=lead,
                                                    options=("Seal of Fury", "Seal of the Crusader"))))

    def test_leads_without_a_healer_say_what_they_compare(self):
        """Where lowest health ties, the damage taken decides."""
        lead = dict(threat=.121, threat_se=.004, damage=.1)
        self.assertEqual(fr.survival_lead(dict(lead, lowest=.02, lowest_se=.016, taken=.03)),
                         "+2.0 ± 3.2 points of lowest health, +3.0% in damage taken")
        self.assertEqual(fr.survival_lead(dict(lead, taken=.162, taken_se=.006)), "+16.2% ± 1.2% in damage taken")
        self.assertEqual(fr.threat_lead(lead), "+12.1% ± 0.8%")
        self.assertEqual(fr.threat_lead(dict(lead, threat=.0037, threat_se=.0004)), "+0.37% ± 0.08%")

    HEALER = dict(title="The healer's situation",
                  names={"recorded": "attacked as often as recorded", "none": "no healer"})

    def test_how_often_the_healer_is_attacked_stands_beside_its_setting(self):
        m = dict(share=.0062, settings=[dict(name=n, picked=1, leads=[LEAD, None], reasons=["survival", None])
                                        for n in self.HEALER["names"]])
        _, rows = fr.situation_table(choice(), self.HEALER, m)
        self.assertEqual([r[0] for r in rows], ["Attacked as often as recorded (0.6% of pulls)", "No healer"])

    def test_a_situation_that_changes_the_pick_shows_why(self):
        """Today's pick can lead in threat and tie on survival and still lose, on damage."""
        made = choice("order", "replay error", 0, 0, options=("installed order", "with Consecration last"))
        bare = dict(threat=.031, threat_se=.0045, damage=-.084, lowest=-.001, lowest_se=.0025, taken=.004)
        wins = "The order with Consecration last: "
        for reason, lead, words in (
                ("damage", bare, "survival and threat tie and it deals more damage"),
                ("survival", dict(bare, taken=-.03), "your lowest health ties and you take less damage"),
                ("survival", dict(bare, lowest=-.02), "your lowest health is higher"),
                ("survival", dict(LEAD, survival=-.09), "it costs the healer less")):
            m = dict(share=.0062, settings=[dict(name="none", picked=1, leads=[None, lead], reasons=[reason, None])])
            head, (row,) = fr.situation_table(made, self.HEALER, m)
            self.assertEqual(row[:3], ["No healer", wins + words, "the order with Consecration last"])
            self.assertEqual((head[-1], row[-1]), ("Its lead in damage dealt", fr.damage_lead(lead)))
        seal = dict(threat=-.02, threat_se=.004, damage=-.01, taken=-.03, taken_se=.001)
        m = dict(share=.0062, settings=[dict(name="none", picked=0, leads=[seal, None], reasons=[None, "survival"])])
        head, (row,) = fr.situation_table(choice("seal", "threat", options=SEALS), self.HEALER, m)
        self.assertEqual(row[1], "Seal of Fury: you take less damage")
        self.assertNotIn("Its lead in damage dealt", head)

    def test_a_lead_that_rounds_to_nothing_has_no_minus_sign(self):
        lead = dict(LEAD, survival=-.0002, survival_se=.002, effect_se=0., damage=-.0004)
        self.assertEqual((fr.survival_lead(lead), fr.damage_lead(lead)), ("+0.0% ± 0.4%", "+0.0%"))
        bare = dict(lowest=-.0004, lowest_se=.0045, taken=-.0001)
        self.assertEqual(fr.survival_lead(bare), "+0.0 ± 0.9 points of lowest health, +0.0% in damage taken")


class Summary(unittest.TestCase):
    """What the summary says of three flips: one inside the recorded range, one its error puts there and one outside."""

    def setUp(self):
        names = {"recorded": "attacked as often as recorded", "none": "no healer"}
        self.report = dict(assumptions=dict(swings=SWINGS, seconds=SWINGS, damage=SWINGS,
                                            healer=dict(title="Healer", names=names)))
        flips = dict(swings=[flip(value=3.5), flip(value=1.5, low=1., high=2.5, up=False, reach="interval")],
                     seconds=[flip(value=None, low=3.5, reach="interval")], damage=[flip(value=5., reach="outside")])
        self.choice = choice(maps=[*(dict(mapped(*found), assumption=key) for key, found in flips.items()),
                                   dict(assumption="healer", settings=[dict(name="recorded", picked=1),
                                                                       dict(name="none", picked=0)])])

    def test_each_flip_is_listed_once_by_whether_recorded_pulls_reach_it(self):
        self.assertEqual(fr.inside(self.report, self.choice), ["swing timing above 3.50 s"])
        self.assertEqual(fr.within_error(self.report, self.choice), ["kill time"])

    def test_an_unsure_pick_is_marked_where_its_flips_are_listed(self):
        """A flip of a pick that the trials hardly tell apart says little."""
        for sure, words in ((.47, "in 47% of the redrawn rolls"), (.96, ""), (None, "")):
            self.assertEqual(fr.unsure(dict(self.choice, sure=sure)), words)
        first = MADE["choices"][0]
        report = dict(MADE, choices=[dict(first, sure=.47)])
        pick = fr.capital(fr.named(first["options"][first["picked"]]))
        self.assertIn(f"| {pick} (in 47% of the redrawn rolls) |", fr.markdown(report))
        self.assertIn("The random rolls are drawn again 200 times", fr.markdown(report))
        self.assertIn("</span><span>in 47% of the redrawn rolls</span></td>", page.page(report))
        listed = page._reached(dict(self.report, choices=[dict(self.choice, sure=.47)]))
        self.assertIn("</a> (today's pick holds in 47% of the redrawn rolls): swing timing above 3.50 s</li>", listed)
        self.assertNotIn("redrawn", page._reached(dict(self.report, choices=[self.choice])))

    def test_the_lead_stands_beside_each_pick(self):
        orders = ("installed order", "with Consecration last")
        behind = dict(LEAD, survival=-.038, survival_se=.0084, effect_se=0.)
        for made, words in (
                (choice(), "+6.3% ± 1.9% in survival"),
                (choice("seal", "threat", lead=dict(LEAD, threat=.0037, threat_se=.0008), options=SEALS),
                 "+0.37% ± 0.16% in net threat"),
                (choice("order", "replay error", 0, 0, behind, orders),
                 "-3.8% ± 1.7% in survival, within the replay error"),
                (choice("order", "damage", 0, 0, dict(LEAD, damage=.09), orders), "+9.0% in damage dealt"),
                (choice("order", "tie", 0, 0, options=orders), "a tie"),
                (choice("gear", "worth", lead=dict(LEAD, worth=20.3, worth_low=17.7, worth_high=24.4)),
                 "+20.3 (17.7 to 24.4) points of Stamina")):
            self.assertEqual(fr.today_lead(made), words)
        self.assertIn(f"| {fr.today_lead(MADE['choices'][0])} |", fr.markdown(MADE))
        self.assertIn(f"<span>{fr.today_lead(MADE['choices'][0])}</span>", page.page(MADE))

    def test_a_pick_that_is_not_installed_is_marked(self):
        """Else the summary would read as if another order were installed."""
        orders = dict(options=("installed order", "with Consecration last"))
        other = dict(whole_runs=dict(pick="without Holy Strike", runs=8, pulls=104))
        for made, words in ((choice(), []), (choice(sure=.9), ["in 90% of the redrawn rolls"]),
                            (choice(installed=0), ["not the installed pick"]),
                            (choice("order", picked=1, installed=0, **orders), ["not the installed pick"]),
                            (choice("order", picked=1, installed=0, held=True, sure=.9, **orders),
                             ["in 90% of the redrawn rolls", "whole runs keep the installed order"]),
                            (choice("order", "tie", 0, 0, **orders, **other), ["whole runs picked another order"])):
            self.assertEqual(fr.remarks(made), words)

    def test_a_situation_has_no_range_and_its_own_line(self):
        self.assertEqual(fr.situations(self.report, self.choice), ["no healer: Retribution Aura"])


class Markdown(unittest.TestCase):
    def test_every_choice_assumption_and_gap_is_there(self):
        text = fr.markdown(MADE)
        for c in MADE["choices"]:
            self.assertIn(f"## {c['title']}", text)
        for a in MADE["assumptions"].values():
            self.assertIn(a["title"], text)
        self.assertIn("no complete recorded pull near your level", text)
        self.assertIn("a sample of at most 2 pulls of each size", text)

    def test_the_notes_on_the_error_and_the_two_rules_are_in_both_reports(self):
        made = json.loads(json.dumps(MADE))
        seal = next(c for c in made["choices"] if c["kind"] == "seal")
        seal["leads"][1 - seal["picked"]]["threat"] = .0037
        note = fr.error_note(made, seal)
        self.assertIn(f"\n\n{note}\n\n", fr.markdown(made))
        self.assertIn(f">{escape(note)}</p>", page.page(made))
        for name in ("aura_pick", "select", "prepull_pick", "TOLERANCE"):
            self.assertIn(f"live_encounters.{name}", " ".join(fr.notes(MADE)))
            self.assertTrue(hasattr(le, name), name)
        self.assertIn("a lead of 5% on survival decides between two auras and not between two orders",
                      " ".join(fr.notes(MADE)))
        self.assertIn("only when the installed one costs the healer over 8% more", " ".join(fr.notes(MADE)))
        wider = dict(MADE, ties=dict(survival=.02, threat=.04, damage=.04))
        self.assertIn("a lead of 3% on survival decides between two auras", " ".join(fr.notes(wider)))

    def test_a_seal_table_shows_the_threat_that_its_rule_compares(self):
        """The rule compares threat per pull. A seal that ends the pulls sooner gains less there than per second."""
        for seal in (c for c in MADE["choices"] if c["kind"] == "seal"):
            head, rows = fr.options_table(seal)
            ours, other = (float(rows[k][head.index("Net threat per pull")].replace(",", ""))
                           for k in (seal["picked"], 1 - seal["picked"]))
            self.assertAlmostEqual(ours / other - 1, seal["leads"][1 - seal["picked"]]["threat"], places=3)
            self.assertNotIn("Net threat per s", head)

    def test_the_tables_are_even(self):
        for block in re.findall(r"(?:^\|.*\n)+", fr.markdown(MADE), re.M):
            self.assertEqual(len({line.count("|") for line in block.splitlines()}), 1, block)

    def test_the_pulls_are_counted_by_where_they_come_from(self):
        every = " ".join(fr.intro(dict(MADE, sample=None)))
        self.assertNotIn("sample", every)
        self.assertNotIn("projected", every)
        some = dict(MADE, sample=None, pulls={name: (9, 2) for name in MADE["pulls"]})
        self.assertIn("6 of them are recorded. The others are projected", " ".join(fr.intro(some)))


class Balanced(HTMLParser):
    """Collects the tags, and fails on one that is closed out of order."""
    VOID = {"meta", "br", "line", "rect", "circle", "path", "polyline", "polygon"}

    def __init__(self):
        super().__init__()
        self.open, self.seen, self.numbers = [], [], []

    def handle_starttag(self, tag, attrs):
        self.seen.append((tag, dict(attrs)))
        if tag not in self.VOID:
            self.open.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.seen.append((tag, dict(attrs)))

    def handle_endtag(self, tag):
        if tag not in self.VOID:
            assert self.open and self.open[-1] == tag, (tag, self.open[-3:])
            self.open.pop()


class Page(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = page.page(MADE)
        cls.tags = Balanced()
        cls.tags.feed(cls.text)

    def test_it_stands_alone(self):
        self.assertEqual(self.tags.open, [])
        self.assertNotRegex(self.text, r"https?://")
        self.assertIn("default-src 'none'", self.text)
        for tag, attrs in self.tags.seen:
            self.assertNotIn("src", attrs, tag)
            self.assertTrue(attrs.get("href", "#").startswith("#"), attrs)

    def test_it_has_colors_for_light_and_dark(self):
        self.assertIn("prefers-color-scheme:dark", self.text.replace(" ", ""))
        self.assertIn("color-scheme:light dark", self.text.replace(" ", "").replace("lightdark", "light dark"))

    def test_every_scaled_assumption_of_every_choice_has_a_chart(self):
        charts = [a for tag, a in self.tags.seen if tag == "svg" and "chart" in a.get("class", "")]
        wanted = [m for c in MADE["choices"] for m in c["maps"] if "flips" in m]
        self.assertEqual(len(charts), len(wanted))
        for attrs in charts:
            self.assertTrue(attrs["aria-label"])
            self.assertEqual(attrs["tabindex"], "0")

    def test_the_gray_zone_ends_where_the_rules_do(self):
        """A rule takes its margin from the better option, and a lead is a share of the rival's value."""
        even = dict(survival=.5, survival_se=0., effect_se=0., value=400., dps=150.)
        for part, field, sign, rule in (("survival", "survival", -1, le.safe_rows), ("threat", "value", 1, le.tied)):
            for end, inward in zip(page.tied(part, MADE["ties"][part]), (1e-6, -1e-6), strict=True):
                for lead, left in ((end + inward, 2), (end - inward, 1)):
                    ours = dict(even, **{field: even[field] * (1 + sign * lead)})
                    self.assertEqual(len(rule([even, ours])), left, (part, lead))

    def test_an_orders_legend_gives_the_margin_beyond_the_tie(self):
        """A line can leave the gray zone below zero and the installed order still wins."""
        words = "the installed order stays up to 8% behind on survival alone"
        for c in MADE["choices"]:
            self.assertEqual(words in page._legend(MADE, c, page.drawn(c)), c["kind"] == "order", c["title"])

    def test_every_mark_is_drawn_inside_its_chart(self):
        for svg in re.findall(r"<svg.*?</svg>", self.text, re.S):
            width, height = map(float, re.search(r'viewbox="0 0 ([\d.]+) ([\d.]+)"', svg, re.I).groups())
            self.assertNotRegex(svg, r"nan|inf")
            for name, limit in (("x", width), ("y", height), ("cx", width), ("cy", height), ("x1", width),
                                ("y1", height), ("x2", width), ("y2", height)):
                for value in re.findall(rf'\b{name}="(-?[\d.]+)"', svg):
                    self.assertTrue(0 <= float(value) <= limit, (name, value, limit))

    def test_the_flip_is_drawn_at_its_value(self):
        """A flip half way between two tested values lies half way between their places."""
        scale = page.Scale((1., 3.), (40., 240.))
        self.assertEqual([scale(v) for v in (1., 2., 3.)], [40., 140., 240.])

    def test_the_axis_holds_the_tested_values_and_the_recorded_range(self):
        made = mapped()
        self.assertEqual(page.axis(made), (1.06, 6.34))
        self.assertEqual(page.axis(dict(made, covered=[.7, 7.])), (.7, 7.))
        strip = page._strip(dict(made, covered=[.7, 7.]), page.Scale((.7, 7.), (0., 63.)), 0., [flip(high="over")])
        self.assertIn('x="0.0"', strip[1])
        self.assertIn('width="63.0"', strip[1])
        self.assertIn(f'x2="{10 * (6.34 - .7):.1f}"', strip[2])        # an open interval ends where the tests do

    def test_today_and_the_recorded_range_stand_in_the_caption(self):
        c = MADE["choices"][0]
        m = next(m for m in c["maps"] if m["assumption"] == "damage")
        self.assertIn(fr.today_text(m, MADE["assumptions"]["damage"]), self.text)
        self.assertEqual(fr.today_text(mapped(), SWINGS), "Today 2.64 s, recorded 2.02 s to 3.99 s.")

    def test_labels_keep_apart_and_inside(self):
        self.assertEqual(page.apart([100., 200.], 30, (50, 300)), [100., 200.])
        self.assertEqual(page.apart([100., 110.], 30, (50, 300)), [90., 120.])
        self.assertEqual(page.apart([40., 45.], 30, (50, 300)), [50., 80.])
        self.assertEqual(page.apart([295., 299.], 30, (50, 300)), [270., 300.])
        self.assertEqual(page.apart([60., 62., 64.], 12, (0, 300)), [50., 62., 74.])

    def test_all_numbers_of_a_chart_are_in_a_table_too(self):
        tables = self.text.count("<details")
        self.assertGreaterEqual(tables, len(MADE["choices"]))
        c = MADE["choices"][0]
        shown = [m for m in c["maps"] if "flips" in m][0]["settings"][0]
        self.assertIn(fr.survival_lead(next(x for x in shown["leads"] if x)), self.text)

    def test_names_are_escaped(self):
        made = json.loads(json.dumps(MADE))
        made["choices"][0]["options"][0] = "<b>&\"x\"</script>"
        text = page.page(made)
        self.assertNotIn("<b>&", text)
        self.assertEqual(text.count("</script>"), self.text.count("</script>"))


class Ticks(unittest.TestCase):
    def test_ticks_are_round_and_inside(self):
        for low, high in ((0., 1.), (-.043, .118), (13., 92.), (.9, 6.3), (180., 1100.)):
            made = page.ticks(low, high, 4)
            self.assertTrue(2 <= len(made) <= 6, made)
            self.assertTrue(all(low <= t <= high for t in made), made)
            steps = {round(b - a, 9) for a, b in zip(made, made[1:])}
            self.assertEqual(len(steps), 1)
            step = steps.pop()
            self.assertIn(round(step / 10 ** math.floor(math.log10(step) + 1e-9), 6), (1., 2., 2.5, 5.))


class Again(unittest.TestCase):
    def test_the_reports_can_be_made_again_from_the_json(self):
        with tempfile.TemporaryDirectory() as folder:
            source, out, html = (Path(folder) / name for name in ("maps.json", "maps.md", "maps.html"))
            source.write_text(json.dumps(MADE), encoding="utf-8")
            fr.main([str(source), "--out", str(out), "--html", str(html)])
            self.assertEqual(out.read_text(encoding="utf-8"), fr.markdown(MADE))
            self.assertEqual(html.read_text(encoding="utf-8"), page.page(MADE))


class Reach(unittest.TestCase):
    def test_whether_recorded_pulls_reach_a_flip(self):
        for up, value, low, high, expected in (
                (True, 3.5, 3., 5., "inside"), (True, 4.5, 3., 5., "interval"), (True, None, 3., 5., "interval"),
                (True, 5., 4.2, 5., "outside"), (False, 1.5, 1., 2.5, "interval"), (False, 1.5, 1., 1.8, "outside"),
                (True, 3.5, math.inf, math.inf, "inside"), (True, 4.5, math.inf, math.inf, "outside")):
            self.assertEqual(fm.reach(Flip(up, value, low, high), 2., 4.), expected)

    def test_a_report_with_a_flip_that_hardly_any_redraw_repeats_can_be_written(self):
        """JSON has no infinity, and a run that ends on one would lose all its trials."""
        for end, words in ((math.inf, "over"), (-math.inf, "under")):
            made = fm._flip(Flip(True, 3.5, end, end, 0, "threat", .015), (2., 4.))
            self.assertEqual((made["low"], made["high"], made["reach"]), (words, words, "inside"))
            json.dumps(made, allow_nan=False)
        self.assertEqual(fm._flip(Flip(True, 3.5, 3., math.inf, 0, "threat"), (2., 4.))["high"], "over")


class Assumptions(unittest.TestCase):
    def test_every_assumption_has_a_short_name(self):
        """The summary's columns are narrower than the titles."""
        for a in fa.assumptions({"Fire": .1}):
            self.assertIn(a.key, fr.SHORT)


if __name__ == "__main__":
    unittest.main()
