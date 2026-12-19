"""The export's saved character and its recorded pulls: the snapshot an export names, checked against the save, and
each exported pull paired with its pull in the native combat log."""
import collections
from pathlib import Path
import re

from pipeline import fpl_items
from pipeline import fpl_logs
from pipeline import fpl_logvalues
from pipeline import fpl_sv
from pipeline import combatlog_pulls
from model.run_rejected import RunRejected
def item_key(link):
    """Match Lua's item variant key. Omit display level, specialization and instance owner."""
    if not isinstance(link, str):
        raise ValueError("Missing item link in equipment scan")
    match = re.search(r"\|H(item:[^|]+)\|h", link)
    payload = match[1] if match else link
    if not payload.startswith("item:"):
        raise ValueError("Expected an item hyperlink or item string")
    fields = payload[5:].split(":")
    if not fields[0].isdigit() or int(fields[0]) <= 0:
        raise ValueError("Invalid item ID")
    head = (fields + [""] * 7)[:7]
    parts = [str(int(value or 0)) for value in head]
    tail = [v or "0" for v in fields[10:] if not v.startswith("Player-")]
    while tail and tail[-1] == "0":
        tail.pop()
    return "item:" + ":".join(parts + tail)


def snapshot_equipment(records):
    """Slot -> item variant key for equipped records, the shirt (slot 4) and tabard (slot 19) left out."""
    return {r["slot"]: item_key(r["link"]) for r in records if r["slot"] not in (4, 19)}


def saved_character(data, db, consts):
    """The export's snapshot, its item records and its ranked talents {config_id, nodes}.
    Raises ValueError when the snapshot, level, character, equipped variants or talent ranks don't match."""
    desc = data["snapshot"]
    snaps = fpl_sv.snapshots(db)
    fpl_sv.restore_slimmed(db, snaps)          # an export made before the addon slimmed its snapshot still checks
    if desc.get("filled_for_replay") is not None:       # fpl_export --restored: a replay of the pulls of its day
        fpl_sv.fill_for_replay(db, snaps, next((s for s in snaps if s.get("id") == desc["id"]), {}))
    snap = fpl_sv.pick_snapshot(snaps, desc["id"], restored=True)
    if (not snap.get("complete") or not desc.get("hash") or snap.get("hash") != desc["hash"]
            or snap.get("date") != desc["date"] or fpl_sv.level_of(snap) != desc["level"]
            or snap["header"].get("guid") != consts["character"]["guid"]):
        raise ValueError("Saved character, level or snapshot does not match the model export")
    records = fpl_items.items_section(db, snap, consts, fpl_items.ratings_table(snap, consts)[0])
    from pipeline import defense_observations
    defense_observations.satchel(records, data.get("defense_calibration", {}))
    defense_observations.item_procs(records, data.get("defense_calibration", {}))
    if snapshot_equipment(records["equipped"]) != snapshot_equipment(data["items"]["equipped"]):
        raise ValueError("Equipped item variants differ between the snapshot and model export")
    talents = snap.get("talents") or {}
    nodes = fpl_sv.as_list(talents.get("nodes"))
    if not talents.get("config_id") or not nodes or any(fpl_sv.saved_num(n.get("rank")) is None for n in nodes):
        raise ValueError("Saved talent ranks unavailable for checking the equipped build")
    ranked = {n["node_id"]: dict(rank=n["rank"], entry_id=n["entry_id"]) for n in nodes if n["rank"] > 0}
    return snap, records, dict(config_id=talents["config_id"], nodes=ranked)


def log_id(name):
    """(month, day, two-digit year, hour, minute, second) strings from a native combat log filename."""
    match = fpl_logs.LOG_NAME.fullmatch(Path(name).name)
    if not match:
        raise ValueError(f"Unrecognized native combat log filename: {name}")
    return match.groups()


def match_recordings(data, consts, paths=None):
    """(saved pull, native pull) pairs for the export's pulls that have starting mana and a length.
    Raises ValueError when a log is missing or a native pull's start, zone, length (within 2 ms) or
    attacker count differs from the export.

    An export written under an older rule for which units a pull contains (selection.pull_rules below
    combatlog_pulls.PULL_RULES, or absent) is paired by log and start time, and the saved pull in the pair is a
    copy with the log's index, length and attacker count. The export's values measured over all pulls stay as
    written."""
    selected = [p for p in data["per_pull"] if not p.get("skip") and p.get("start_mana") is not None
                and p.get("length", 0) > 0]
    if not selected:
        raise RunRejected("No matched pulls with both starting mana and duration")
    times = [fpl_sv.epoch_of(p["start"]) for p in selected]
    wanted = {log_id(p["log"]) for p in selected}
    found = {}
    for path in fpl_logs.find_logs(consts, paths, min(times), max(times)):
        session = log_id(path)
        if session in wanted:
            if session in found:
                raise ValueError(f"Two native files supplied for the same session: {path}")
            found[session] = path
    if wanted - found.keys():
        raise ValueError("Missing native log for this export. Supply its file with --logs.")
    raw, _ = fpl_logs.parse_logs(found.values(), consts)
    by_id = {(log_id(p["log"]), p["index"]): p for p in raw}
    older = (data.get("selection") or {}).get("pull_rules", 1) < combatlog_pulls.PULL_RULES
    by_start = {(log_id(p["log"]), p["start"]): p for p in raw} if older else {}
    observations = []
    for saved in selected:
        now = by_start.get((log_id(saved["log"]), saved["start"]))
        if now and now["zone"] == saved["zone"] and (log_id(now["log"]), now["index"]) in by_id:
            saved = dict(saved, index=now["index"], length=now["duration_s"], n_attackers=now["n_attackers"])
        native = by_id.pop((log_id(saved["log"]), saved["index"]), None)
        if (not native or native["start"] != saved["start"] or native["zone"] != saved["zone"]
                or abs(native["duration_s"] - saved["length"]) > 0.002
                or native["n_attackers"] != saved["n_attackers"]):
            raise ValueError(f"Native pull differs from export: {saved['log']} #{saved['index']}"
                             + (". The export was written under an older rule for which units a pull contains."
                                " Export the run again." if older else ""))
        if not 0 <= saved["start_mana"] <= 1:
            raise ValueError(f"Invalid starting mana for native pull #{saved['index']}")
        observations.append((saved, native))
    return observations


def pooled_zone(data):
    """The zone of the export's own run when fpl_refresh.pool added pulls of other runs to it, else None."""
    return (data.get("selection") or {}).get("pooled_zone")


BANDS = ("1 attacker", "2-4 attackers", "5+ attackers")     # the trash profiles; every other group is a boss


def encounter_groups(observations, zone=None):
    """(zone, [(label, pairs)]): one group per named boss, then packs of 1, 2-4 and 5+ attackers.
    Pulls with two boss names or no attackers are left out. All pairs must share one zone, unless zone names the
    one that the per-zone calibrations and the tables' heading use for pulls pooled from several."""
    zones = {p["zone"] for _, p in observations} if zone is None else {zone}
    if len(zones) != 1:
        raise RunRejected("Use a single-instance export to retain its combat calibration")
    bosses, packs = collections.defaultdict(list), collections.defaultdict(list)
    for pair in observations:
        native = pair[1]
        names = {e["name"] for e in native.get("_boss_encounters", [])}
        if len(names) == 1:
            bosses[names.pop()].append(pair)
        elif not names:
            count = native["n_attackers"]
            if count == 1:
                packs["1 attacker"].append(pair)
            elif count >= 2:
                packs["2-4 attackers" if count <= 4 else "5+ attackers"].append(pair)
    groups = sorted(bosses.items())
    groups.extend((k, packs[k]) for k in BANDS if packs[k])
    if not groups:
        raise RunRejected("No named boss or incoming attackers in this export")
    return zones.pop(), groups


def use_band(label):
    """item_effects.USE_BANDS name of a profile label: "1", "2-4" or "5+" for a pack band, "boss" otherwise. The
    label, not N_MOBS, gives the band: N_MOBS is the mean number attacking you at once (4 on the 5+ profile)."""
    return {"1 attacker": "1", "2-4 attackers": "2-4", "5+ attackers": "5+"}.get(label, "boss")


def encounter_inputs(group, consts, label=None):
    """FIGHT inputs measured from a group's native pulls, the keys left unmeasured, and (start mana, length)
    samples. N_MOBS is the rounded mean attacker count, at least 1. With the group's label, BOSS_PROFILE is 1 for
    a boss and 0 for a pack band, so long-cooldown uses count as ready only on bosses, and ZONE is the pulls' zone
    (biome item effects)."""
    native = [p for _, p in group]
    measured = fpl_logvalues.log_values(native, consts, {})
    values = {k: measured.get(k) for k in ("MOB_LVL", "MOB_SPEED", "MOB_RAW_HIT", "PHYS_SHARE", "MOB_ARMOR", "BEHIND",
                                            "CONS_UPTIME", "OUT5_FRAC", "MAG_FIRE", "MAG_NATURE", "MAG_FROST",
                                            "MAG_SHADOW", "MAG_ARCANE")}
    values["FEARED_S"] = fpl_logvalues.fear_values(native).get("FEARED_S")
    values["CONST_DPS"] = measured["CONST_DPS_self"]
    values["MURLOC_SHARE"] = measured.get("MURLOC_SHARE", 0.)
    values["N_MOBS"] = max(1, round(measured["N_MOBS_mean"]))
    if label is not None:
        values["BOSS_PROFILE"] = 0.0 if label in BANDS else 1.0
        values["USE_BAND"] = use_band(label)
        values["ZONE"] = group[0][1].get("zone") or ""
    fallback = [k for k, v in values.items() if v is None]
    samples = [(p["start_mana"], p["length"]) for p, _ in group]
    return {k: v for k, v in values.items() if v is not None}, fallback, samples
