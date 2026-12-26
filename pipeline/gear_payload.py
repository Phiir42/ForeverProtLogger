"""Project the PC gear report onto the fields used by ItemScores.lua and RotationBuffs.lua."""
import json


def _profile(profile):
    row = {k: v for k, v in profile.items()
           if k not in ("fight", "enemy_history", "stat_sample", "survival_floor", "fallback",
                        "pulls", "median_seconds", "regret")}
    if "add_auras" in row:
        row["add_auras"] = {n: {k: v for k, v in phase.items() if k not in ("swings", "seconds")}
                            for n, phase in row["add_auras"].items()}
    gear = row.get("gear")
    if gear and gear.get("objectives"):
        # /fpl gear prints the prepared lines. Only covered_pulls affects its suggestion
        # to check survival when a balanced comparison has no finite value.
        row["gear"] = {k: gear[k] for k in ("tested", "exact", "excluded") if k in gear}
        row["gear"]["objectives"] = {
            goal: {k: choice[k] for k in ("lines", "covered_pulls") if k in choice}
            for goal, choice in gear["objectives"].items()
        }
    return row


def _compact(value):
    if isinstance(value, list):
        return [_compact(v) for v in value]
    if not isinstance(value, dict):
        return value
    # A positional Lua constructor preallocates the array. Keep explicit keys
    # for missing scores and equipment slots so no index can shift.
    if value and all(type(k) is int and 1 <= k <= len(value) for k in value):
        return [_compact(value[i]) for i in range(1, len(value) + 1)]
    return {k: _compact(v) for k, v in value.items() if v or k not in ("scenarios", "caveats")}


def for_addon(cache, contributions=None):
    """Keep the full score objects available for the PC report and gear comparisons."""
    out = cache.copy()
    for group in ("profiles", "extra_sets"):
        if group in out:
            out[group] = [_profile(p) for p in out[group]]
    payload = _compact(out)
    if payload.get("catalog"):
        payload.update(pack_catalog(payload["catalog"]))
    for key, uses in payload.get("loadouts", {}).items():
        if contributions and key in contributions:
            uses["summary"] += ". " + contributions[key]
    return payload


def pack_catalog(catalog):
    """The catalog with each score row as an array of its values in catalog_fields order, false where a row lacks
    the field, and each table value (caveats, scenarios) stored once in catalog_shared and named by its index there.
    ItemEstimate.lua unpacks an entry when a tooltip reads it. The rows of a ring or trinket for its other slot (other)
    are packed the same way under packed_other. A row of named fields takes about 450 bytes of Lua
    memory and an array row about 140; on 16 December 2026 the catalog held 3,950 rows (1.8 MB)."""
    fields, shared, index = [], [], {}
    for entry in catalog.values():
        for row in _all_rows(entry):
            fields += [k for k in row if k not in fields]
    fields.sort()
    refs = sorted({k for entry in catalog.values() for row in _all_rows(entry)
                   for k, v in row.items() if isinstance(v, (list, dict))})

    def ref(value):
        key = json.dumps(value, sort_keys=True)
        if key not in index:
            shared.append(value)
            index[key] = len(shared)
        return index[key]

    def pack(row):
        return [False if row.get(k) is None else ref(row[k]) if k in refs else row[k] for k in fields]

    packed = {}
    for item_id, entry in catalog.items():
        rest = {k: v for k, v in entry.items() if k not in ("scores", "other")}
        for name, place in (("scores", "packed"), ("other", "packed_other")):
            scores = entry.get(name)
            if isinstance(scores, list):
                rest[place] = [pack(r) if isinstance(r, dict) else r for r in scores]
            elif isinstance(scores, dict):
                rest[place] = {i: pack(r) if isinstance(r, dict) else r for i, r in scores.items()}
        packed[item_id] = rest
    return {"catalog": packed, "catalog_fields": fields, "catalog_refs": {k: True for k in refs},
            "catalog_shared": shared}


def _all_rows(entry):
    return [*_rows(entry.get("scores")), *_rows(entry.get("other"))]


def _rows(scores):
    rows = scores.values() if isinstance(scores, dict) else scores or []
    return [r for r in rows if isinstance(r, dict)]
