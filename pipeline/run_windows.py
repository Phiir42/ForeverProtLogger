"""Group logged pulls and name the matching export and combat log windows."""

import datetime as dt
import re
from collections import Counter
from statistics import median_low

from pipeline import fpl_sv
from pipeline.refresh_types import Run

RUN_GAP_S = 3600          # pulls further apart than this belong to different runs
MIN_PULLS = 5
SMALL_GROUP = 2           # A dungeon visited by this many players or fewer is not a full group's: one other player's
                          # damage makes enemies live longer, so the visit doesn't measure full-group advice.


def group_size(pulls: list[dict]) -> int | None:
    """The players in the group over these saved pulls, you included, or None when no pull recorded its party (addon
    versions before the recovery record). The middle pull decides, because a member who is loading or far away can be
    missing from one pull's list."""
    parties = [p["recovery"].get("party") for p in pulls if isinstance(p.get("recovery"), dict)]
    sizes = [1 + sum(1 for member in party.split(";") if member) for party in parties if isinstance(party, str)]
    return median_low(sizes) if sizes else None


def partner_class(pulls: list[dict]) -> str | None:
    """The class of the one other player in most of these pulls, such as PRIEST, or None in any other group."""
    if group_size(pulls) != 2:
        return None
    parties = [str((p.get("recovery") or {}).get("party") or "").split(";") for p in pulls]
    classes = Counter(party[0].split(" ")[2] for party in parties if len(party) == 1 and len(party[0].split(" ")) > 2)
    return classes.most_common(1)[0][0] if classes else None


def small(group: int | None) -> bool:
    return group is not None and group <= SMALL_GROUP


def runs(db: dict) -> list[Run]:
    """The visits with MIN_PULLS or more logged pulls."""
    return [r for r in visits(db) if r["pulls"] >= MIN_PULLS]


def visits(db: dict) -> list[Run]:
    """Pulls grouped into runs, newest first: instance, first and last pull start, level, logged pulls, group. A run is the
    pulls of one dungeon instance, or the outdoor pulls of one zone (instance holds the zone's name and outdoor is
    set), with no gap longer than RUN_GAP_S and no level-up."""
    out = []
    members: dict[int, list[dict]] = {}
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
        members.setdefault(id(latest[name, outdoor]), []).append(p)
    for run in out:
        run["group"], run["partner"] = group_size(members[id(run)]), partner_class(members[id(run)])
    return sorted(out, key=lambda r: r["since"], reverse=True)


def local(epoch, pad=0):
    """Local time text (YYYY-MM-DDTHH:MM:SS) of an epoch, plus pad seconds, as the exporters'
    --since and --until take it."""
    return dt.datetime.fromtimestamp(epoch + pad).strftime("%Y-%m-%dT%H:%M:%S")


def slug(run):
    """File name stem for a run: instance name in letters and digits, then its start as _YYYYMMDD_HHMM."""
    return re.sub(r"[^A-Za-z0-9]+", "_",
                  run["instance"]).strip("_") + dt.datetime.fromtimestamp(run["since"]).strftime("_%Y%m%d_%H%M")
