"""Complete item tooltips that the game returned before their spell text had loaded.

On some logins the client returns an item's tooltip before the spell descriptions it quotes are cached: each set bonus
line reads a bare "Set:" and Equip, Use and Chance on hit lines that quote a spell are missing, while lines built from
the item's stats are present. The addon retries only on "Retrieving item information", so such a snapshot is stored as
complete. In the save copies of 20 December, 16 snapshots from 12 to 19 December (addon 0.5.60 to 0.5.150) had blank
set lines, all of them logins (10 of 26 logins among the whole snapshots 230 to 310), and the refresh built the
installed tables from 3 of the 9 snapshots it used since 16 December.

complete_item gives each such item the lines of the most complete text the addon archived for the same item (its
item string without the link level and specialization, which change at a level-up or respec), and fills bare set lines
the archive can't from the item catalog's set bonuses. The game's set line colours stay: they say which bonuses are on.
"""
import collections
import copy
import re

from model import item_catalog
from pipeline.fpl_sv import archived_texts, as_list

BARE_SET = re.compile(r"^(\(\d+\) )?Set:\s*$")
SET_LINE = re.compile(r"^(?:\((\d+)\) )?Set: (.+)$")
EFFECT_PREFIXES = ("Equip:", "Use:", "Chance on hit")


def item_key(item_string):
    """The item string without the link level and specialization fields (9 and 10 after "item:")."""
    if not isinstance(item_string, str):
        return None
    fields = item_string.split(":")
    for i in (9, 10):
        if i < len(fields):
            fields[i] = ""
    return ":".join(fields)


def _texts(lines):
    return [ln.get("l") for ln in as_list(lines) if isinstance(ln, dict) and isinstance(ln.get("l"), str)]


def _effects(texts):
    return [t for t in texts if t.startswith(EFFECT_PREFIXES)]


def _set_bodies(texts):
    return [m.group(2) for m in map(SET_LINE.match, texts) if m]


def _completeness(texts):
    """Larger is more complete: no bare set lines, then more effect lines, more set texts, more characters."""
    return (not any(BARE_SET.match(t) for t in texts), len(_effects(texts)), len(_set_bodies(texts)),
            sum(len(t) for t in texts))


def archive_index(db):
    """Archived item texts by item_key."""
    index = collections.defaultdict(list)
    for e in archived_texts(db, "item")[0]:
        key = item_key(e.get("item_string"))
        if key:
            index[key].append(e)
    return index


def _best(entries, k):
    """The most complete archived text, the one seen nearest to snapshot k on a tie."""
    def near(e):
        return 0 if k is None else min(abs(e["first"] - k), abs(e["last"] - k))
    return max(entries, key=lambda e: (_completeness(_texts(e.get("lines"))), -near(e)), default=None)


def _fill_sets(lines, bodies, counts=None):
    """Give the bare set lines the texts of bodies, matched by position among all the set lines (the tooltip lists a
    set's bonuses in piece order, as the archive and the catalog do); counts holds each bonus's piece count. Returns
    the number filled, 0 when the counts of set lines differ."""
    sets = [ln for ln in lines if BARE_SET.match(ln["l"]) or SET_LINE.match(ln["l"])]
    if not bodies or len(bodies) != len(sets):
        return 0
    filled = 0
    for i, (ln, body) in enumerate(zip(sets, bodies)):
        bare = BARE_SET.match(ln["l"])
        if bare:
            n = counts[i] if counts else None
            ln["l"] = f"{bare.group(1) or (f'({n}) ' if n else '')}Set: {body}"
            filled += 1
    return filled


def _shape(text):
    """An effect line with its numbers taken out: an archived line of the same shape is the same effect."""
    return re.sub(r"\d+(?:\.\d+)?", "#", text)


def set_texts(items, index, k=None, catalog=None):
    """{set_id: (source, bonus texts, piece counts or None)} for the sets of items, one source per set, so every
    piece gets the same lines and the set's bonuses count once: the game's text from a piece whose tooltip or
    archived text has every set line, else the item catalog's bonuses with their piece counts."""
    out: dict[object, tuple] = {}
    for item in items:
        sid = item.get("set_id") if isinstance(item, dict) else None
        if not sid:
            continue
        best = _best(index.get(item_key(item.get("item_string")), []), k)
        for source, texts in (("tooltip", _texts(item.get("tooltip"))),
                              ("archive", _texts(best.get("lines")) if best else [])):
            bodies = _set_bodies(texts)
            if bodies and not any(BARE_SET.match(t) for t in texts):
                if sid not in out or out[sid][0] == "catalog" or len(bodies) > len(out[sid][1]):
                    out[sid] = ("archive", bodies, None)
        if sid not in out:
            s = (catalog or item_catalog.read())["sets"].get(str(sid))
            if s:
                bonuses = sorted(s["bonuses"])
                out[sid] = ("catalog", [text for _, text in bonuses], [n for n, _ in bonuses])
    return out


def complete_item(item, index, k=None, sets=None, catalog=None):
    """A copy of item with its missing tooltip text filled, or item itself when nothing is missing. sets is
    set_texts of every item read with it (default: of item alone). The copy's tooltip_filled says how many lines came
    from the archive or the catalog."""
    tip = [ln for ln in as_list(item.get("tooltip")) if isinstance(ln, dict) and isinstance(ln.get("l"), str)]
    texts = [ln["l"] for ln in tip]
    if not texts:
        return item
    best = _best(index.get(item_key(item.get("item_string")), []), k)
    good = _texts(best.get("lines")) if best else []
    shapes = {_shape(t) for t in _effects(texts)}
    missing = [t for t in _effects(good) if _shape(t) not in shapes]
    bare = any(BARE_SET.match(t) for t in texts)
    if not missing and not bare:
        return item
    out = copy.deepcopy(item)
    lines = copy.deepcopy(tip)
    filled: collections.Counter[str] = collections.Counter()
    sid = item.get("set_id")
    if bare and sid:
        sets = sets if sets is not None and sid in sets else set_texts([item], index, k, catalog)
        if sid in sets:
            source, bodies, counts = sets[sid]
            filled[source] += _fill_sets(lines, bodies, counts)
    out["tooltip"] = lines + [dict(l=t) for t in missing]
    filled["archive"] += len(missing)
    if +filled:
        out["tooltip_filled"] = dict(+filled)
    return out
