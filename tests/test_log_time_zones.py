"""Combat logs written in another time zone than this PC's: the laptop logged in Pacific time on 27 December 2026 while
the desktop built in Eastern time, and the saved pulls' times then matched other fights of the same hour. The expected
times are fixed to UTC, so the tests hold in every time zone."""
import datetime as dt
import os
import tempfile
import unittest

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline import combatlog_lines
from pipeline import debuff_lines
from pipeline import fpl_common
from pipeline import fpl_logs
from pipeline import recorded_encounters

# 23:50:55 Eastern time and 20:50:55 Pacific time on 27 December 2026.
MOMENT = dt.datetime(2026, 12, 28, 4, 50, 55, 581000, tzinfo=dt.timezone.utc).timestamp()
EASTERN, PACIFIC, PARIS = "12/27/2026 23:50:55.581-5", "12/27/2026 20:50:55.581-8", "12/28/2026 05:50:55.581+1"
ME, MOB = "Player-6925-003DB1F8", "Creature-0-51709-230-1-8890-0000000001"


class LogTimeZones(unittest.TestCase):
    def test_every_reader_gives_the_same_moment_for_the_same_time_in_any_zone(self):
        for stamp in (EASTERN, PACIFIC, PARIS):
            with self.subTest(stamp):
                self.assertAlmostEqual(combatlog_lines.parse_time(stamp).timestamp(), MOMENT, places=3)
                self.assertAlmostEqual(recorded_encounters._epoch(stamp), MOMENT, places=3)
                self.assertAlmostEqual(debuff_lines._seconds(stamp), MOMENT, places=3)

    def test_a_saved_pull_finds_its_own_fight_in_a_log_from_either_zone(self):
        for name, offset in (("Eastern", -5), ("Pacific", -8)):
            with self.subTest(name), tempfile.TemporaryDirectory() as d:
                zone = dt.timezone(dt.timedelta(hours=offset))

                def line(seconds, body):
                    t = dt.datetime.fromtimestamp(MOMENT + seconds, zone)
                    return f"{t.month}/{t.day}/{t:%Y %H:%M:%S}.{t.microsecond // 1000:03d}{offset}  {body}\n"

                def swing(seconds):
                    return line(seconds, f'SWING_DAMAGE,{MOB},"Mob",0x10a48,0x0,{ME},"Me",0x511,0x0,'
                                         f'{MOB},0000000000000000,100,100,0,0,0,0,0,0,-1,0,0,0,1.0,2.0,230,1.0,51,'
                                         f'100,100,-1,1,0,0,0,nil,nil,nil')
                start = dt.datetime.fromtimestamp(MOMENT - 600, zone)
                path = os.path.join(d, f"WoWCombatLog-{start:%m%d%y_%H%M%S}.txt")
                with open(path, "w", encoding="utf-8") as fh:
                    # The second fight is three hours later: 23:50 on a Pacific clock.
                    fh.write(line(-600, "COMBAT_LOG_VERSION,22,ADVANCED_LOG_ENABLED,1,BUILD_VERSION,1.60.0,PROJECT_ID,2"))
                    fh.writelines(swing(s) for s in (0, 2, 4, 6, 10800, 10802, 10804))
                os.utime(path, (MOMENT + 10900,) * 2)
                consts = fpl_common.load_constants()
                consts = dict(consts, paths=dict(combat_logs_dir=d), character=dict(consts["character"], guid=ME))
                self.assertEqual(fpl_logs.find_logs(consts, None, MOMENT, MOMENT + 6), [path])
                pulls, _ = fpl_logs.parse_logs([path], consts)
                pairs, _ = fpl_logs.match_pulls([dict(id=1, start=MOMENT, stop=MOMENT + 6)], pulls, 3.0)
                self.assertAlmostEqual(pairs[0][1]["t0"], MOMENT, places=2)
                self.assertAlmostEqual(pairs[0][1]["duration_s"], 6, places=2)    # the later fight lasts 4 s

    def test_only_a_log_from_another_zone_is_read_again(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "log.txt")
            here = dt.datetime(2026, 12, 27, 20).astimezone().utcoffset().total_seconds() / 3600
            marks = []
            for offset in (here, here - 3):
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(f"12/27/2026 20:08:17.820{offset:+g}  COMBAT_LOG_VERSION,22\n")
                marks.append(combatlog_lines.shift_mark(path))
            self.assertEqual(marks, [[], ["clock+3"]])
            with open(path, "w", encoding="utf-8"):
                pass
            self.assertEqual(combatlog_lines.shift_mark(path), [])


if __name__ == "__main__":
    unittest.main()
