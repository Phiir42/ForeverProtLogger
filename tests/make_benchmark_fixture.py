"""Write tests/fixtures/benchmark from the PC's inputs/auto files: the evidence recorded before the replay fixture's
Maraudon session, which tests/accuracy_benchmark.py predicts the fixture's pulls from.

    python tests/make_benchmark_fixture.py --history inputs/auto/dungeon-history.json \\
        --scan inputs/auto/enemy-scan.json --boss-scan inputs/auto/boss-spell-scan.json \\
        --rotation-data "<AddOns>/ForeverProtLogger/RotationData.lua"

The dungeon history keeps the sessions that start before the fixture's session, and from the fixture's own session
only the pulls inside the fixture's window (replay_fixture.SELECTION). The enemy scan and the boss spell scan keep
the logs before the session. The character's GUID becomes the fixture's anonymised one. The files hold no player
names; other players appear only as healing totals. Each JSON file is written xz-compressed."""
import argparse
import json
import lzma
import os
import shutil

import checkout_paths  # noqa: F401

import replay_fixture
from pipeline import enemy_observations as ep

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "benchmark")
KEY = ep.session_key(replay_fixture.LOG)


def history(path):
    data = json.loads(open(path, encoding="utf-8").read())
    sel = replay_fixture.SELECTION
    sessions = {k: s for k, s in data["sessions"].items() if k < KEY}
    own = data["sessions"][KEY]
    sessions[KEY] = dict(own, rows=[r for r in own["rows"] if sel["since"] <= r["start"][:19] <= sel["until"]])
    return dict(data, guid=replay_fixture.CHARACTER["guid"], sessions=sessions)


def scan(path):
    data = json.loads(open(path, encoding="utf-8").read())
    out = dict(data, logs={k: v for k, v in data["logs"].items() if k < KEY})
    if "guid" in out:
        out["guid"] = replay_fixture.CHARACTER["guid"]
    return out


def boss_scan(path):
    data = json.loads(open(path, encoding="utf-8").read())
    return dict(data, logs={k: v for k, v in data["logs"].items() if (ep.session_key(k) or KEY) < KEY})


def write(name, data):
    with lzma.open(os.path.join(OUT, name + ".xz"), "wt", encoding="utf-8", preset=9) as fh:
        json.dump(data, fh, separators=(",", ":"), sort_keys=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--history", required=True)
    parser.add_argument("--scan", required=True)
    parser.add_argument("--boss-scan", required=True)
    parser.add_argument("--rotation-data", required=True)
    args = parser.parse_args()
    os.makedirs(OUT, exist_ok=True)
    write("dungeon-history.json", history(args.history))
    write("enemy-scan.json", scan(args.scan))
    write("boss-spell-scan.json", boss_scan(args.boss_scan))
    shutil.copyfile(args.rotation_data, os.path.join(OUT, "RotationData.lua"))


if __name__ == "__main__":
    main()
