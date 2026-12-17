"""Write tests/fixtures/replay/ from a local combat log and SavedVariables file.

The fixture holds one window of a combat log and a SavedVariables file cut down to the snapshots and addon pulls
that window needs, with every player's GUID and name replaced (you become Tank-Realm, the group Party1-Realm to
PartyN-Realm) and pet names replaced by "Pet". Both files are gzipped. tests/test_replay_fixture.py exports the
window's last pull and replays it on the simulator.

    python tests/make_replay_fixture.py --log WoWCombatLog-121426_214428.txt --sv ForeverProtLogger.lua
        --date 12/14/2026 --start 23:48:26 --end 23:58:58 --snapshots 186 187 188 189 216

The window should start 10 minutes (rotation_observations.HISTORY_S) before the pull, so that the auras and casts
the pull starts with are in it.
"""
import argparse
import gzip
import os
import re

import checkout_paths  # noqa: F401

from pipeline import fpl_common
from pipeline import fpl_sv
from pipeline import generated

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "replay")
PLAYER = re.compile(r"Player-\d+-[0-9A-F]{8}")
PET = re.compile(r'(Pet-[0-9A-F-]+),"([^"]+)"')


def window(path, date, start, end):
    """The log's header line, the last zone or map change before start, and the lines from start to end."""
    with open(path, encoding="utf-8") as fh:
        lines = fh.read().split("\n")
    kept, zone = [lines[0]], None
    for line in lines[1:]:
        if not line.startswith(date + " "):
            continue
        clock = line.split(" ", 2)[1]
        if clock < start:
            if "ZONE_CHANGE" in line or "MAP_CHANGE" in line:
                zone = line
        elif clock < end:
            kept.append(line)
    if zone:
        kept.insert(1, zone)
    return "\n".join(kept) + "\n"


def replacements(text, me, my_name):
    """(old, new) pairs that replace every player's GUID and log name, you first, and every pet's name."""
    players = [me] + sorted(set(PLAYER.findall(text)) - {me})
    pairs = []
    for i, guid in enumerate(players):
        label = "Tank" if guid == me else f"Party{i}"
        found = re.search(re.escape(guid) + r',"([^"]+)"', text)
        if found:
            name, realm = found.group(1).split("-")[:2]
            pairs += [(found.group(1), f"{label}-Realm-Normal-US"), (f"{name}-{realm}", f"{label}-Realm"),
                      (f"{name} {realm}", f"{label} Realm"), (realm, "Realm")]
        pairs.append((guid, f"Player-0001-{i + 1:08X}"))
    pairs += [(f'{pet},"{name}"', f'{pet},"Pet"') for pet, name in set(PET.findall(text))]
    return pairs + [(my_name, "Tank")]


def anonymised(text, pairs):
    for old, new in pairs:
        text = text.replace(old, new)
    return text


def lua_keys(value):
    """value with every dict key a string, unless all its keys are integers (generated.lua sorts keys)."""
    if isinstance(value, dict):
        same = value and all(isinstance(k, int) for k in value)
        return {(k if same else str(k)): lua_keys(v) for k, v in value.items()}
    if isinstance(value, list):
        return [lua_keys(v) for v in value]
    return value


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--log", required=True)
    ap.add_argument("--sv", required=True)
    ap.add_argument("--date", required=True, help="the log's date as it prints it, e.g. 12/14/2026")
    ap.add_argument("--start", required=True, help="first local clock time kept, e.g. 23:48:26")
    ap.add_argument("--end", required=True, help="first local clock time left out")
    ap.add_argument("--snapshots", type=int, nargs="+", required=True)
    args = ap.parse_args()
    character = fpl_common.load_constants()["character"]
    text = window(args.log, args.date, args.start, args.end)
    pairs = replacements(text, character["guid"], character["name"])
    db = fpl_sv.load_sv(args.sv)
    first = fpl_sv.epoch_of(_iso(args.date, args.start))
    last = fpl_sv.epoch_of(_iso(args.date, args.end))
    small = dict(schema_version=db["schema_version"], addon_version=db["addon_version"], buff_info=db["buff_info"],
                 settings=db["settings"], next_id=db["next_id"],
                 snapshots=[s for s in fpl_sv.snapshots(db) if s["id"] in args.snapshots],
                 pulls=[p for p in fpl_sv.recorded_pulls(db) if first <= (p.get("start") or 0) <= last])
    os.makedirs(OUT, exist_ok=True)
    with gzip.open(os.path.join(OUT, os.path.basename(args.log) + ".gz"), "wt", encoding="utf-8", newline="\n") as fh:
        fh.write(anonymised(text, pairs))
    with gzip.open(os.path.join(OUT, "ForeverProtLogger.lua.gz"), "wt", encoding="utf-8", newline="\n") as fh:
        fh.write("ForeverProtLoggerDB = " + anonymised(generated.lua(lua_keys(small)), pairs) + "\n")


def _iso(date, clock):
    month, day, year = date.split("/")
    return f"{year}-{int(month):02d}-{int(day):02d}T{clock}"


if __name__ == "__main__":
    main()
