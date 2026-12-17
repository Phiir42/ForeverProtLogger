"""Group logged pulls and name the matching export and combat log windows."""

import datetime as dt
import re

from pipeline import fpl_sv
from pipeline.refresh_types import Run

RUN_GAP_S = 3600          # pulls further apart than this belong to different runs
MIN_PULLS = 5


def runs(db: dict) -> list[Run]:
    """Pulls grouped into runs, newest first: instance, first and last pull start, level, logged pulls. A run is the
    pulls of one dungeon instance, or the outdoor pulls of one zone (instance holds the zone's name and outdoor is
    set), with no gap longer than RUN_GAP_S and no level-up."""
    out = []
    latest: dict[tuple[str, bool], Run] = {}
    for p in sorted(fpl_sv.recorded_pulls(db), key=lambda p: p["start"]):
        inst = p.get("instance")
        name = inst.get("name") if isinstance(inst, dict) else None
        outdoor = not name
        if outdoor:
            name = None if p.get("in_instance") else p.get("zone")
        if not name:
            continue
        logged = 1 if p.get("logging") is True else 0     # the addon's reading; the log itself decides in the export
        # A pull outside between two wings of a dungeon does not end the dungeon's run.
        last = latest.get((name, outdoor))
        if last and p["start"] - last["until"] <= RUN_GAP_S and last["level"] == p.get("level"):
            last["until"], last["pulls"] = p["start"], last["pulls"] + logged
        else:
            latest[name, outdoor] = dict(instance=name, since=p["start"], until=p["start"], level=p.get("level"),
                                         pulls=logged, outdoor=outdoor)
            out.append(latest[name, outdoor])
    return sorted((r for r in out if r["pulls"] >= MIN_PULLS), key=lambda r: r["since"], reverse=True)


def local(epoch, pad=0):
    """Local time text (YYYY-MM-DDTHH:MM:SS) of an epoch, plus pad seconds, as the exporters'
    --since and --until take it."""
    return dt.datetime.fromtimestamp(epoch + pad).strftime("%Y-%m-%dT%H:%M:%S")


def slug(run):
    """File name stem for a run: instance name in letters and digits, then its start as _YYYYMMDD_HHMM."""
    return re.sub(r"[^A-Za-z0-9]+", "_",
                  run["instance"]).strip("_") + dt.datetime.fromtimestamp(run["since"]).strftime("_%Y%m%d_%H%M")
