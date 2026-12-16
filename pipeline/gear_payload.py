"""Project the PC gear report onto the fields used by ItemScores.lua and RotationBuffs.lua."""


def _profile(profile):
    row = {k: v for k, v in profile.items()
           if k not in ("fight", "enemy_history", "stat_sample", "survival_floor", "fallback",
                        "pulls", "median_seconds")}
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
    for key, uses in payload.get("loadouts", {}).items():
        if contributions and key in contributions:
            uses["summary"] += ". " + contributions[key]
    return payload
