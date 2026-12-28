"""Finding and reading the combat logs that cover the selected pulls, and matching their pulls."""
import bisect
import collections
import datetime as dt
import glob
import math
import os
import re
import statistics
from typing import TypedDict

from model import biomes
from pipeline.fpl_common import Stop, rnd
from pipeline.fpl_sv import as_list, lines_of, saved_num, unit_stat
from pipeline import combatlog_pulls
from pipeline import combatlog_lines
# ---------------------------------------------------------------------------
# Combat logs
# ---------------------------------------------------------------------------
LOG_NAME = re.compile(r"(?:Archive-)?WoWCombatLog-(\d{2})(\d{2})(\d{2})_(\d{2})(\d{2})(\d{2})\.txt", re.I)


def boss_sample_exclusion(pull):
    """Separate whole-pull replays from single-boss timing and spending samples."""
    encounters = pull.get("_boss_encounters") or []
    if not encounters:
        return None
    if len(encounters) != 1:
        return "Multiple encounters"
    encounter = encounters[0]
    if not encounter.get("kill"):
        return "No confirmed boss kill"
    if pull.get("n_attackers", 0) > 1:
        return "Boss with adds"
    end, kill = pull.get("t_end"), encounter.get("t_end")
    if end is None or kill is None:
        return "Missing encounter boundary"
    if abs(end - kill) > .5:
        return "Pull and kill ended apart"
    return None


def boss_names(encounter):
    """Forever uses different encounter and creature names for NPC 6243."""
    return {"Geilhast", "Gelihast"} if encounter in ("Geilhast", "Gelihast") else {encounter}


def archived_log_end(path):
    """Read backward from the final event because archive copies share a copy-time mtime."""
    with open(path, "rb") as fh:
        pos = fh.seek(0, os.SEEK_END)
        partial = b""
        while pos > 0:
            size = min(pos, 16384)
            pos -= size
            fh.seek(pos)
            lines = (fh.read(size) + partial).split(b"\n")
            partial = lines.pop(0) if pos else b""
            for line in reversed(lines):
                stamp, sep, event = line.partition(b"  ")
                if sep and event.strip():
                    try:
                        return combatlog_lines.parse_time(stamp.decode("utf-8-sig")).timestamp()
                    except (ValueError, OSError, OverflowError):
                        continue
    return None


def find_logs(consts, extra, t_from, t_to):
    """Find overlapping current or archived logs, with current copies preferred."""
    if extra:
        missing = [p for p in extra if not os.path.isfile(p)]
        if missing:
            raise Stop(f"no such combat log: {', '.join(missing)}")
        return list(extra)
    margin = consts["export"]["log_margin_s"]
    by_session = {}
    for key in ("combat_logs_dir", "combat_log_archive"):
        d = consts["paths"].get(key)
        if not d:
            continue
        archived = key == "combat_log_archive"
        pattern = "*WoWCombatLog-*.txt" if archived else "WoWCombatLog-*.txt"
        for path in sorted(glob.glob(os.path.join(d, pattern))):
            name = LOG_NAME.fullmatch(os.path.basename(path))
            if not name:
                continue
            mo, day, year, hh, mi, ss = map(int, name.groups())
            session = (2000 + year, mo, day, hh, mi, ss)
            try:
                start = (dt.datetime(*session) + combatlog_lines.log_shift(path)).timestamp()
                if session in by_session or start > t_to + margin:
                    continue
                end = archived_log_end(path) if archived else os.path.getmtime(path)
            except (ValueError, OSError, OverflowError):
                continue
            if end is not None and end >= t_from - margin:
                by_session[session] = path
    return [by_session[session] for session in sorted(by_session)]


def parse_logs(paths, consts):
    """Pulls from native combat logs with their log name, epoch start (t0) and end (t1) and boss encounters,
    and one parse summary per log."""
    pulls, meta = [], []
    for path in paths:
        pr = combatlog_pulls.Parser(consts, combatant=True)
        got = pr.run(path)
        by_index = {p["index"]: p for p in got}
        for encounter in pr.encounters:
            for index in encounter["pulls"]:
                by_index[index].setdefault("_boss_encounters", []).append(encounter)
        for p in got:
            p["log"] = os.path.basename(path)
            p["t0"] = dt.datetime.fromisoformat(p["start"]).timestamp()
            p["t1"] = p["t0"] + p["duration_s"]
        pulls += got
        meta.append(dict(log=os.path.basename(path), pulls=len(got), header=pr.stats["header"],
                         combatant_errors=pr.stats["combatant_errors"],
                         unexpected_layout=dict(pr.stats["unexpected_layout"]), bad_lines=pr.stats["bad_lines"]))
    return pulls, meta


def boss_sheet_check(matched, snap, recorded):
    """Compare only bosses linked to selected log pulls with the sheet chosen for this export."""
    stat_names = ("strength", "agility", "stamina", "intellect", "spirit")
    stats = snap.get("stats") or {}
    sheet = {name: unit_stat(stats, i) for i, name in enumerate(stat_names)}
    sheet["armor"] = saved_num(recorded["ARMOR"]["value"])
    rows = {}
    for pull in matched:
        for enc in pull.get("_boss_encounters", []):
            key = (pull["log"], enc["index"])
            if key not in rows:
                player = enc.get("combatant") or {}
                values = dict(player["stats"], armor=player["armor"]) if player else {}
                prev = enc.get("me_at_start") or {}
                rows[key] = dict(log=pull["log"], name=enc["name"], start=enc["start"],
                                 encounter_id=enc["encounter_id"],
                                 selected_log_pulls=[], combatant_stats=values,
                                 difference_from_sheet={k: v - sheet[k] for k, v in values.items()
                                                        if v is not None and sheet.get(k) is not None},
                                 preceding_advanced={k: prev[k] for k in ("hp_max", "mana_max",
                                     "sp", "armor") if k in prev},
                                 advanced_age_s=enc.get("me_at_start_age_s"))
            rows[key]["selected_log_pulls"].append(pull["index"])
    return dict(snapshot_id=snap["id"], sheet=sheet, encounters=sorted(rows.values(), key=lambda r: r["start"]))


def match_pulls(addon_pulls, log_pulls, tol, min_len=0.0, min_cover=0.0):
    """Pairs each addon pull with the combat-log pull that overlaps it most (or None). When an older record has no end
    time or duration, use the closest log pull start within tol seconds. A match is turned down when the
    log pull is shorter than min_len seconds or covers less than min_cover of the addon's pull: a stray swing (while
    mounting up, say), not the fight the addon recorded. Returns (pairs, [(addon pull, log pull, reason)])."""
    out, rejected = [], []
    for a in addon_pulls:
        a0 = a["start"]
        a1 = saved_num(a.get("stop")) or (a0 + (saved_num(a.get("duration")) or 0))
        best, best_ov = None, 0.0
        if a1 <= a0:
            best = min((lp for lp in log_pulls if abs(lp["t0"] - a0) <= tol),
                       key=lambda lp: abs(lp["t0"] - a0), default=None)
        else:
            for lp in log_pulls:
                ov = min(a1, lp["t1"]) - max(a0, lp["t0"])
                if ov > best_ov:
                    best, best_ov = lp, ov
        if best is not None:
            why = None
            if best["duration_s"] < min_len:
                why = (f"the log has only {best['duration_s']:.3g} s of it (log pull {best['index']}), shorter than "
                       f"pulls.min_pull_s {min_len:g} s")
            elif a1 > a0 and best_ov / (a1 - a0) < min_cover:
                why = (f"the log covers only {100 * best_ov / (a1 - a0):.0f}% of the addon's {a1 - a0:.1f} s (log pull "
                       f"{best['index']}), less than export.min_match_cover {100 * min_cover:.0f}%")
            if why:
                rejected.append((a, best, why))
                best = None
        out.append((a, best))
    return out, rejected


def weapon_snapshot_evidence(snap, slot, known):
    """The main-hand identity and a temporary enchant read from a current weapon tooltip."""
    items = [i for i in as_list(snap.get("equipped")) if isinstance(i, dict)]
    main = next((i for i in items if i.get("slot") == slot and i.get("item_id")), None)
    if main is None:
        return None, None, None
    item_id = main["item_id"]
    unique_slot = sum(i.get("item_id") == item_id for i in items) == 1
    gear = (item_id, main.get("unique_id"), main.get("enchant_id"), unique_slot)
    tooltip = [line for line in as_list(main.get("tooltip")) if isinstance(line, dict)]
    timed = [line for line in tooltip if line.get("v_left")]
    if timed:
        if len(timed) == 1 and timed[0].get("l") in known:
            remaining = re.fullmatch(r"\((\d+) (sec(?:ond)?s?|min(?:ute)?s?|hours?|hrs?|days?)\)",
                                     str(timed[0]["v_left"]))
            if remaining:
                quantity, unit = remaining.groups()
                seconds = {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit[0]]
                # Allow one full displayed unit for countdown rounding.
                expires_at = snap["time"] + (int(quantity) + 1) * seconds
                return gear, ("active", timed[0]["l"]), expires_at
        return gear, ("unknown", None), None
    # A complete snapshot can still lack a loaded item tooltip.
    if any(re.fullmatch(r"\d+ - \d+ Damage", line) for line in lines_of(main)):
        return gear, ("none", None), None
    return gear, None, None


def _enchant_candidates(entries, previous_gear):
    sheets = [(gear, state, sid, expiry) for source, gear, state, sid, expiry in entries
              if source == "snapshot tooltip"]
    gears = {gear for gear, _, _, _ in sheets}
    gear = previous_gear if not sheets else (next(iter(gears)) if len(gears) == 1 else None)
    candidates = [(state, "snapshot tooltip", sid, expiry) for g, state, sid, expiry in sheets
                  if g == gear and gear is not None and state is not None]
    candidates += _event_candidates(entries, gear, previous_gear, bool(sheets))
    return gear, candidates


def weapon_enchant_history(snaps, events, consts):
    """Build one log's main-hand enchant history in epoch time. Equal-time conflicts remain unknown."""
    by_time = _enchant_evidence(snaps, events, consts)
    stamps, history = [], []
    previous_gear, expires_at = None, None
    for stamp, entries in sorted(by_time.items()):
        gear, candidates = _enchant_candidates(entries, previous_gear)
        if not candidates and gear == previous_gear:
            if stamp != expires_at:
                continue
            candidates.append((("unknown", None), "tooltip time elapsed", None, None))
        previous_gear = gear
        choices = {state for state, _, _, _ in candidates}
        if len(choices) == 1:
            # Prefer the native event when it agrees with a simultaneous snapshot.
            (state, name), source, sid, _ = candidates[-1]
            expires_at = max((expiry for _, _, _, expiry in candidates if expiry is not None), default=None)
        else:
            state, name, sid, expires_at = "unknown", None, None, None
            source = "conflicting evidence" if candidates else "gear observation"
        at = dt.datetime.fromtimestamp(stamp).isoformat(timespec="milliseconds")
        observation = dict(state=state, name=name, source=source, at=at, item_id=gear and gear[0])
        if sid is not None:
            observation["snapshot"] = sid
        stamps.append(stamp)
        history.append(observation)
    return stamps, history


def _enchant_evidence(snaps, events, consts):
    """{epoch time: [(source, gear or item ID, state or enchant, snapshot ID, expiry)]} from snapshot tooltips and
    the log's enchant events; a tooltip's expiry time gets an entry of its own."""
    known = set(consts.get("weapon_buffs") or {})
    slot = consts["inventory_slots"]["main_hand"]
    by_time = collections.defaultdict(list)
    for snap in snaps:
        if snap.get("complete") and saved_num(snap.get("time")) is not None:
            gear, state, expiry = weapon_snapshot_evidence(snap, slot, known)
            if snap.get("slim"):              # a restored tooltip lacks the volatile temporary-enchant line
                state, expiry = None, None
            by_time[snap["time"]].append(("snapshot tooltip", gear, state, snap.get("id"), expiry))
            if expiry is not None:
                by_time.setdefault(expiry, [])
    for stamp, action, item_id, enchant in events:
        by_time[stamp].append((action, item_id, enchant, None, None))
    return by_time


def _event_candidates(entries, gear, previous_gear, has_sheets):
    """(state, source, snapshot ID, expiry) candidates from the log events at one time for the worn main hand."""
    candidates = []
    for source, item_id, enchant, _, _ in entries:
        if source == "log start":
            candidates.append((("unknown", None), source, None, None))
        elif source in {"ENCHANT_APPLIED", "ENCHANT_REMOVED"} and gear and gear[0] == item_id:
            if not gear[-1]:
                candidates.append((("unknown", None), "matching item in another slot", None, None))
            elif has_sheets and gear != previous_gear:
                candidates.append((("unknown", None), "simultaneous gear observation", None, None))
            else:
                state = ("active", enchant) if source == "ENCHANT_APPLIED" else ("none", None)
                candidates.append((state, source, None, None))
    return candidates


def weapon_enchant_for_pull(log_pull, addon_pulls, timeline):
    """Main-hand enchant state at a pull's start, its changes during the pull, and the state at each
    addon pull's start. A time before the first observation, or with a change at that exact
    time, reads as unknown."""
    stamps, history = timeline
    def state_at(stamp):
        i = bisect.bisect_right(stamps, stamp) - 1
        if i < 0 or (stamps[i] == stamp and (i == 0 or
                     (history[i]["state"], history[i]["name"], history[i]["item_id"]) !=
                     (history[i-1]["state"], history[i-1]["name"], history[i-1]["item_id"]))):
            return dict(state="unknown", name=None, source="simultaneous observation" if i >= 0 else None)
        return history[i]

    start = log_pull["t0"]
    end = start + log_pull["duration_s"]
    first = bisect.bisect_left(stamps, start)
    last = bisect.bisect_right(stamps, end)
    changes = []
    for i in range(first, last):
        state = history[i]
        old = history[i - 1] if i else {}
        if any(old.get(key) != state.get(key) for key in ("state", "name", "item_id")):
            changes.append(state)
    return dict(start=state_at(start), changes=changes,
                addon_starts=[dict(id=p.get("id"), observation=state_at(p["start"])) for p in addon_pulls])


def record_resolve(pull, event, me, spell, max_delay):
    """Count self-heals in the pull and pair each heal with at most one recent melee block."""
    if not pull["t_start"] <= event.t <= pull["t_end"] or event.dst != me:
        return
    if event.ev in ("SWING_DAMAGE", "SWING_MISSED") and combatlog_lines.is_hostile_npc(event.src, event.src_flags):
        blocked = (combatlog_lines.damage_fields(event.sfx)["blocked"] if event.ev == "SWING_DAMAGE"
                   else event.sfx and event.sfx[0] == "BLOCK")
        if blocked:
            pull["_resolve_blocks"].append(event.t)
        return
    if event.ev != "SPELL_HEAL" or event.src != me or event.spell_id != spell or len(event.sfx) < 4:
        return
    amount, _, over, absorb = event.sfx[:4]
    raw, overheal, absorbed = (0 if v in ("", "nil") else combatlog_lines.int_or_none(v)
                              for v in (amount, over, absorb))
    if any(value is None or value < 0 for value in (raw, overheal, absorbed)):
        return
    effective = max(0, raw - overheal - absorbed)
    totals = pull["_resolve"]
    totals.update(heals=1, raw=raw, overheal=overheal, absorbed=absorbed, effective=effective)
    blocks = pull["_resolve_blocks"]
    if blocks and 0 <= event.t - blocks[-1] <= max_delay:
        blocks.pop()
        totals.update(melee_heals=1, melee_effective=effective)


def resolve_check(pulls, snaps, worn_sets, config):
    """Use one recorded zone with a confirmed active set to calibrate healing per incoming melee block. A zone with too
    few blocks gets the typical healing for its size of the heal (config typical_per_block) and measured False: without
    a price, a set search counts the loss of the bonus as nothing."""
    sid, pieces = config["set_id"], config["pieces"]
    equipped = any(s["set_id"] == sid and s["pieces"] >= pieces for s in worn_sets)
    known = {s["id"] for s in snaps
             if s.get("complete") and sum(i.get("set_id") == sid for i in as_list(s.get("equipped"))
                 if isinstance(i, dict)) >= pieces}
    total: collections.Counter[str] = collections.Counter()
    zones: collections.defaultdict[str, collections.Counter[str]] = collections.defaultdict(collections.Counter)
    for pull in pulls:
        totals = pull.get("_resolve")
        if totals is None:
            continue
        total.update(totals)
        if pull.get("_snapshot") in known:
            z = zones[pull["zone"]]
            z.update(totals)
            # Heals are paired with the blocks the log shows, so a block hidden by a full absorb stays out here too.
            z.update(pulls=1, blocks=sum(oc.get(k, 0) for oc in pull["incoming_melee"].values()
                                         for k in ("block_partial", "block_full", "crit_blocked")))
    eligible = [(zone, t) for zone, t in zones.items() if t["blocks"]]
    value = None
    if len({p["zone"] for p in pulls}) == 1 and len(eligible) == 1:
        _, t = eligible[0]
        if t["blocks"] >= config["min_blocks"] and t["melee_heals"]:
            value = t["melee_effective"] / t["blocks"]
    measured = value is not None
    recorded = {p["zone"] for p in pulls}
    if not measured and len(recorded) == 1:
        value = config["typical_per_block"].get(biomes.kroldok_heal(*recorded))
    return dict(equipped=equipped, all_heals=dict(total), by_zone=dict(zones), healing_per_block=rnd(value, 3),
                measured=measured)


AURA_UP = ("SPELL_AURA_APPLIED", "SPELL_AURA_REFRESH", "SPELL_AURA_APPLIED_DOSE")


class TargetAuras:
    """The auras on each NPC through a log, from any caster: {guid: {(spell id, caster guid): name}}. Feed it every
    event in order. A log restart (COMBAT_LOG_VERSION) and a unit's death (UNIT_DIED) clear what it holds. NPCs are
    followed whatever their reaction flags, so an aura that went up before a mob turned hostile still counts.

    A dying mob's auras are logged as removed before the killing blow: SPELL_AURA_REMOVED for each, PARTY_KILL, the
    blow itself (dealt with the auras up), then UNIT_DIED. The auras removed within DYING_WINDOW seconds before a
    PARTY_KILL therefore stay on the mob until it dies."""

    DYING_WINDOW = 0.05

    def __init__(self):
        self.on: collections.defaultdict[str, dict[tuple[int, str], str]] = collections.defaultdict(dict)
        self.removed = {}       # guid -> [(t, key, name)]: the latest removals, within DYING_WINDOW of each other
        self.dying = {}         # guid -> {key: name}: auras removed just before a PARTY_KILL

    def update(self, e):
        """Take the next log event. Returns whether it is one the tracker reads: a log restart, a death, a kill, or an
        aura event on an NPC."""
        if e.ev == "COMBAT_LOG_VERSION":
            for held in (self.on, self.removed, self.dying):
                held.clear()
        elif e.ev == "UNIT_DIED":
            for held in (self.on, self.removed, self.dying):
                held.pop(e.dst, None)
        elif e.ev == "PARTY_KILL":
            self.dying[e.dst] = {key: name for t, key, name in self.removed.pop(e.dst, ())
                                 if e.t - t <= self.DYING_WINDOW}
        elif e.ev.startswith("SPELL_AURA") and e.spell_id is not None and e.dst.startswith(("Creature-", "Vehicle-")):
            held = self.on[e.dst]
            if e.ev == "SPELL_AURA_REMOVED":
                # a removal whose caster doesn't match the application's takes every copy of that aura
                gone = [(e.spell_id, e.src)] if (e.spell_id, e.src) in held else [k for k in held if k[0] == e.spell_id]
                recent = [r for r in self.removed.get(e.dst, ()) if e.t - r[0] <= self.DYING_WINDOW]
                self.removed[e.dst] = recent + [(e.t, key, held.pop(key)) for key in gone]
            elif e.ev in AURA_UP:
                held[(e.spell_id, e.src)] = e.spell_name
        else:
            return False
        return True

    def held(self, guid):
        """{(spell id, caster guid): name} on this unit now."""
        dying = self.dying.get(guid)
        return {**dying, **self.on.get(guid, {})} if dying else self.on.get(guid, {})

    def ids(self, guid):
        return {sid for sid, _ in self.held(guid)}

    def names(self, guid):
        return set(self.held(guid).values())


def target_effects_config(consts):
    """constants.yaml's target_effects: the listed auras by spell ID and by name, and the rounding tolerance."""
    te = consts.get("target_effects") or {}
    auras = {int(k): v.get("name") for k, v in (te.get("auras") or {}).items()}
    names = set(te.get("by_name") or ()) | {consts["names"]["crusader_debuff"]}
    return dict(ids=auras, names=names, tol=te.get("tolerance", 3), frac=te.get("tolerance_frac", 0.05))


class _Listed(TypedDict):
    hits: int
    differ_from_base: int
    abilities: collections.Counter[str]


def target_effects_check(matched, top=8):
    """What the target left out of the damage values, over the matched log pulls: hits on mobs under a listed aura
    (and how many of those differ from the base, which shows the aura was up), hits whose damage differed from the
    base by more than rounding on mobs without a listed aura (with the auras those mobs had), and hits kept without a
    base figure."""
    listed: collections.defaultdict[str, _Listed] = collections.defaultdict(
        lambda: dict(hits=0, differ_from_base=0, abilities=collections.Counter()))
    changed, no_base = 0, 0
    by_ability: collections.Counter[str] = collections.Counter()
    auras: collections.Counter[str] = collections.Counter()
    for lp in matched:
        te = lp.get("_target_effects") or {}
        for ability, names, differs in te.get("listed") or ():
            row = listed[" + ".join(names)]
            row["hits"] += 1
            row["differ_from_base"] += bool(differs)
            row["abilities"][ability] += 1
        for ability, full, base, names in te.get("changed") or ():
            changed += 1
            by_ability[ability] += 1
            auras.update(names)
        no_base += te.get("no_base") or 0
    out: dict
    out = dict(listed={k: dict(v, abilities=dict(v["abilities"].most_common())) for k, v in sorted(listed.items())},
               changed=dict(hits=changed, abilities=dict(by_ability.most_common()),
                            auras_on_those_mobs=dict(auras.most_common(top))),
               no_base=no_base)
    parts = [f"{v['hits']} on mobs under {k} ({v['differ_from_base']} of them away from the log's base)"
             for k, v in out["listed"].items()]
    if changed:
        parts.append(f"{changed} whose damage was away from the log's base on mobs without a listed aura (auras on "
                     f"those mobs: {', '.join(f'{k} {n}' for k, n in auras.most_common(top)) or 'none'})")
    out["note"] = ("hits left out of the damage values: " + "; ".join(parts)) if parts else None
    return out


def listed_target_auras(tgt, guid, cfg):
    """Names of the listed damage-changing auras on this unit (empty when none)."""
    found = {cfg["ids"][sid] or str(sid) for sid in tgt.ids(guid) if sid in cfg["ids"]}
    return found | (tgt.names(guid) & cfg["names"])


def changed_on_target(d, cfg):
    """For a non-crit hit's damage fields: None when the log gives no base figure; else whether the damage dealt, with
    partial resists, blocks and absorbs added back, is further from the base than whole-number rounding explains.
    The base is the damage before the target's own modifiers (Shield Wall on the mob leaves it whole)."""
    if not d["base"]:
        return None
    full = (d["amount"] or 0) + (d["resisted"] or 0) + (d["blocked"] or 0) + (d["absorbed"] or 0)
    return abs(full - d["base"]) > max(cfg["tol"], cfg["frac"] * d["base"])


def _ap_readings(snaps):
    """Partial UnitAttackPower readings cannot establish a log offset."""
    for sheet in snaps:
        if not sheet.get("complete") or not sheet.get("time"):
            continue
        fields = as_list((sheet.get("stats") or {}).get("UnitAttackPower"))
        if len(fields) == 3 and all(saved_num(x) is not None for x in fields):
            yield sheet, sum(fields)


def _main_hand_id(sheet, slot):
    return next((i.get("item_id") for i in as_list(sheet.get("equipped"))
                 if isinstance(i, dict) and i.get("slot") == slot), None)


def weapon_offsets(points, best, slot):
    """Repeated log minus sheet attack power for each main hand in one log."""
    nearest: dict[float, tuple[float, int | None, float | None]] = {}
    for index, (distance, offset, stamp) in best.items():
        # Count one log timestamp once, even across a swap. Equidistant,
        # conflicting snapshots do not identify the equipment at that instant.
        item = _main_hand_id(points[index], slot)
        if stamp not in nearest or distance < nearest[stamp][0]:
            nearest[stamp] = (distance, item, offset)
        elif distance == nearest[stamp][0] and (item, offset) != nearest[stamp][1:]:
            nearest[stamp] = (distance, None, None)
    grouped: collections.defaultdict[int, collections.Counter[float | None]]
    grouped = collections.defaultdict(collections.Counter)
    for _, item, offset in nearest.values():
        if item is not None:
            grouped[item][offset] += 1
    found = {}
    for item, offsets in grouped.items():
        value, n = offsets.most_common(1)[0]
        total = sum(offsets.values())
        # Conservative judgement: three independent matches and a strict majority.
        # In Maraudon the two swords gave different offsets, 209 and 300.
        if n >= 3 and 2 * n > total:
            found[item] = dict(item_id=item, offset=value, matches=n, readings=total)
    return found


def _reset_pulls(matched, resolve):
    """scan_logs' empty per-pull collections, and the pulls by log file name."""
    by_log = collections.defaultdict(list)
    for lp in matched:
        lp["_absorbed"], lp["_hits"], lp["_swings"], lp["_taken"] = 0, collections.defaultdict(list), [], []
        lp["_target_effects"] = dict(listed=[], changed=[], no_base=0)
        lp.pop("_mana_first", None)
        if resolve:
            lp["_resolve_blocks"] = collections.deque(maxlen=8)
            lp["_resolve"] = collections.Counter()
        by_log[lp["log"]].append(lp)
    return by_log


def _my_auras(e, me, enchant_events, weapon_buffs, rf_spell_id, creed_name, creed_s, rf_observation, creed_until):
    """scan_logs for an event on you: weapon enchant events, and the Righteous Fury observation and Iron Creed's end
    time, returned updated."""
    if (enchant_events is not None and e.ev in {"ENCHANT_APPLIED", "ENCHANT_REMOVED"} and len(e.row) >= 12
            and e.row[9] in weapon_buffs):
        item_id = combatlog_lines.int_or_none(e.row[10])
        if item_id is not None:
            enchant_events.append((e.ts.timestamp(), e.ev, item_id, e.row[9]))
    if e.ev == "UNIT_DIED":
        rf_observation, creed_until = (e.ts.timestamp(), False), 0.0
    elif e.src == me and e.spell_id == rf_spell_id:
        if e.ev in ("SPELL_AURA_APPLIED", "SPELL_AURA_REFRESH", "SPELL_AURA_REMOVED"):
            rf_observation = (e.ts.timestamp(), e.ev != "SPELL_AURA_REMOVED")
    elif creed_name and e.spell_name == creed_name:
        if e.ev in ("SPELL_AURA_APPLIED", "SPELL_AURA_REFRESH"):
            creed_until = e.ts.timestamp() + creed_s
        elif e.ev == "SPELL_AURA_REMOVED":
            creed_until = 0.0
    return rf_observation, creed_until


def _light_fury_absorb(row, absorb_name, me):
    """The amount a SPELL_ABSORBED row credits to Light's Fury on you, else 0."""
    # ..., absorber GUID, name, flags, raid flags, absorb spell id, name, school, amount
    for j in range(9, len(row) - 2):
        if row[j] == absorb_name and row[j - 5] == me:
            try:
                return int(float(row[j + 2]))
            except ValueError:
                return 0
    return 0


def _record_hit(w, e, tgt, te_cfg, sp_now, ap_now):
    """scan_logs for your ability's damage on a hostile NPC: a non-crit hit goes into _hits unless an aura listed in
    target_effects is on the target or the hit differs from its base figure (_target_effects)."""
    d = combatlog_lines.damage_fields(e.sfx)
    if d["crit"] or not d["amount"] or sp_now is None:
        return
    listed = listed_target_auras(tgt, e.dst, te_cfg)
    changed = changed_on_target(d, te_cfg)
    if listed:
        w["_target_effects"]["listed"].append((e.spell_name, tuple(sorted(listed)), bool(changed)))
        return
    if changed:
        full = d["amount"] + (d["resisted"] or 0) + (d["blocked"] or 0) + (d["absorbed"] or 0)
        w["_target_effects"]["changed"].append((e.spell_name, full, d["base"],
                                                tuple(sorted(tgt.names(e.dst)))))
        return
    if changed is None:
        w["_target_effects"]["no_base"] += 1
    w["_hits"][e.spell_name].append((sp_now, d["base"] if d["base"] is not None else d["amount"],
                                     d["amount"], ap_now))


def _record_taken(w, e, me, segment_start, lvl, rf_observation, creed_until, damage_swings, landed_armor):
    """scan_logs for an enemy swing on you inside the pull: a whole hit (SWING_DAMAGE) and your armor at it
    (SWING_DAMAGE_LANDED's advanced fields) are kept under the same key, to be paired after the log."""
    if not w["t_start"] <= e.t <= w["t_end"]:
        return
    key = (segment_start, e.t, e.src, e.dst, tuple(e.sfx))
    if e.ev == "SWING_DAMAGE":
        d = combatlog_lines.damage_fields(e.sfx)
        if d["base"] and d["amount"] > 0 and lvl.get(e.src) and not (
                d["resisted"] or d["blocked"] or d["absorbed"] or d["crit"] or
                d["crushing"] or d["glancing"]):
            damage_swings[key].append((w, d["amount"], d["base"], lvl[e.src],
                                       e.ts.timestamp(), rf_observation,
                                       e.ts.timestamp() <= creed_until))
    elif e.adv and e.adv[combatlog_lines.A_GUID] == me:
        armor = combatlog_lines.int_or_none(e.adv[combatlog_lines.A_ARMOR])
        if armor is not None and armor >= 0:
            landed_armor[key].append(armor)


def scan_logs(paths, matched, consts, snaps, weapon_events=None):
    """Attach evidence missing from the parsed pulls and return AP readings near snapshots.

    _hits pairs spell power and attack power with unmodified noncritical hits on hostile NPCs.
    _target_effects separates aura changes, unexplained changes and hits with no base damage.
    _swings pairs attack power with ordinary white hits for attack-power calibration.
    _taken pairs incoming swings with armor, attacker level and the Righteous Fury and Iron Creed auras.
    _absorbed sums Light's Fury absorbs. _mana_first records mana, cap and seconds from the pull start.
    The optional weapon_events dictionary receives enchant events.
    """
    cfg = _ScanConfig(consts, snaps)
    by_log = _reset_pulls(matched, cfg.resolve)
    offsets = {}
    for path in paths:
        base = os.path.basename(path)
        enchant_events = weapon_events.setdefault(base, []) if weapon_events is not None else None
        wins = sorted(by_log.get(base, []), key=lambda p: p["t_start"])
        scan = _OneLog(cfg, wins, enchant_events)
        stats = dict(bad_lines=0, events=collections.Counter(), unexpected_layout=collections.Counter())
        for e in combatlog_lines.iter_events(path, stats):
            scan.add(e)
        scan.finish()
        offsets[base] = [x[1] for x in scan.best.values()]
        calibration = weapon_offsets(cfg.points, scan.best, cfg.slot)
        for pull in wins:
            pull["_weapon_offset"] = calibration.get(cfg.weapons.get(pull.get("_snapshot")))
    return offsets


class _ScanConfig:
    """The constants scan_logs reads, and the snapshots' attack power readings by time."""

    def __init__(self, consts, snaps):
        self.me, names = consts["character"]["guid"], consts["names"]
        self.margin = consts["export"]["window_margin_s"]
        self.absorb_name, self.window = consts["seal_absorb"], consts["export"]["ap_calibration_window_s"]
        self.rf_spell_id = names["righteous_fury_spell_id"]
        self.creed_name, self.creed_s = names.get("iron_creed_aura"), consts["export"]["iron_creed_s"]
        self.wanted = set(consts.get("abilities") or {}) | {consts.get("shield_spike")}
        self.resolve = consts.get("kroldok_resolve")
        self.te_cfg = target_effects_config(consts)
        readings = sorted(_ap_readings(snaps), key=lambda pair: pair[0]["time"])
        self.points = [s for s, _ in readings]
        self.snap_t = [s["time"] for s in self.points]
        self.snap_ap = [ap for _, ap in readings]
        self.slot = consts["inventory_slots"]["main_hand"]
        self.weapons = {s["id"]: _main_hand_id(s, self.slot) for s in self.points if s.get("id") is not None}
        self.weapon_buffs = consts.get("weapon_buffs") or {}


class _OneLog:
    """scan_logs's state over one log: your latest attack and spell power, target auras, enemy levels, your
    Righteous Fury and Iron Creed state, the pull window reached (i), and the closest log reading to each snapshot
    (best: {snapshot index: (seconds apart, log AP - snapshot AP, time)})."""

    def __init__(self, cfg, wins, enchant_events):
        self.cfg, self.wins, self.enchant_events = cfg, wins, enchant_events
        self.i, self.sp_now, self.ap_now, self.tgt, self.best, self.lvl = 0, None, None, TargetAuras(), {}, {}
        self.rf_observation, self.segment_start, self.creed_until = None, None, 0.0
        self.damage_swings, self.landed_armor = collections.defaultdict(list), collections.defaultdict(list)

    def add(self, e):
        cfg, me = self.cfg, self.cfg.me
        if e.ev == "COMBAT_LOG_VERSION":
            self.rf_observation, self.creed_until = None, 0.0
            self.segment_start = e.ts.timestamp()
            if self.enchant_events is not None:
                self.enchant_events.append((self.segment_start, "log start", None, None))
            self.lvl.clear()
        elif e.dst == me:
            self.rf_observation, self.creed_until = _my_auras(
                e, me, self.enchant_events, cfg.weapon_buffs, cfg.rf_spell_id, cfg.creed_name, cfg.creed_s,
                self.rf_observation, self.creed_until)
        if e.ev == "ENVIRONMENTAL_DAMAGE":
            return
        if e.adv and e.adv[combatlog_lines.A_GUID] == me:
            self._reading(e)
        elif (e.adv and e.adv[combatlog_lines.A_GUID].startswith(("Creature-", "Vehicle-"))
              and combatlog_lines.log_num(e.adv[combatlog_lines.A_LEVEL])):
            self.lvl[e.adv[combatlog_lines.A_GUID]] = combatlog_lines.log_num(e.adv[combatlog_lines.A_LEVEL])
        self.tgt.update(e)
        wins = self.wins
        while self.i < len(wins) and e.t > wins[self.i]["t_end"] + cfg.margin:
            self.i += 1
        if self.i < len(wins) and e.t >= wins[self.i]["t_start"] - cfg.margin:
            self._pull_event(wins[self.i], e)

    def _reading(self, e):
        """Your attack and spell power from the advanced fields, kept as the reading nearest each snapshot."""
        cfg = self.cfg
        self.ap_now, self.sp_now = (saved_num(combatlog_lines.log_num(e.adv[combatlog_lines.A_AP])),
                                    saved_num(combatlog_lines.log_num(e.adv[combatlog_lines.A_SP])))
        t = e.ts.timestamp()
        j = bisect.bisect_left(cfg.snap_t, t)
        for k in (j - 1, j):
            if 0 <= k < len(cfg.snap_t) and abs(cfg.snap_t[k] - t) <= cfg.window and self.ap_now is not None:
                if k not in self.best or abs(cfg.snap_t[k] - t) < self.best[k][0]:
                    self.best[k] = (abs(cfg.snap_t[k] - t), self.ap_now - cfg.snap_ap[k], t)

    @staticmethod
    def _first_mana(w, e, me):
        if e.adv and e.adv[combatlog_lines.A_GUID] == me and "_mana_first" not in w and e.t >= w["t_start"] \
                and combatlog_lines.log_num(e.adv[combatlog_lines.A_PTYPE]) == 0 \
                and combatlog_lines.log_num(e.adv[combatlog_lines.A_POWMAX]):
            w["_mana_first"] = (combatlog_lines.log_num(e.adv[combatlog_lines.A_POW]),
                                combatlog_lines.log_num(e.adv[combatlog_lines.A_POWMAX]),
                                round(e.t - w["t_start"], 3))


    def _pull_event(self, w, e):
        """An event inside pull w's window: Resolve, starting mana, absorbs, swings taken, your hits and swings."""
        cfg, me = self.cfg, self.cfg.me
        if cfg.resolve:
            record_resolve(w, e, me, cfg.resolve["spell_id"], cfg.resolve["match_s"])
        self._first_mana(w, e, me)
        if e.ev == "SPELL_ABSORBED" and e.dst == me:
            w["_absorbed"] += _light_fury_absorb(e.row, cfg.absorb_name, me)
        elif e.ev in ("SWING_DAMAGE",
                      "SWING_DAMAGE_LANDED") and e.dst == me and combatlog_lines.is_hostile_npc(e.src, e.src_flags):
            _record_taken(w, e, me, self.segment_start, self.lvl, self.rf_observation, self.creed_until,
                          self.damage_swings, self.landed_armor)
        elif e.src != me:
            return
        elif e.ev in ("SPELL_DAMAGE", "SPELL_PERIODIC_DAMAGE", "DAMAGE_SHIELD") and e.spell_name in cfg.wanted \
                and combatlog_lines.is_hostile_npc(e.dst, e.dst_flags):
            _record_hit(w, e, self.tgt, cfg.te_cfg, self.sp_now, self.ap_now)
        elif e.ev == "SWING_DAMAGE" and self.ap_now is not None:
            d = combatlog_lines.damage_fields(e.sfx)
            if d["base"] and not (d["crit"] or d["glancing"] or d["crushing"]):
                w["_swings"].append((self.ap_now, d["base"]))

    def finish(self):
        """Pair each swing taken with its landed armor reading."""
        for key, swings in self.damage_swings.items():
            for (w, amount, base_hit, level, stamp, observed, creed), armor in zip(swings,
                                                                                  self.landed_armor.get(key, ())):
                w["_taken"].append((amount, base_hit, armor, level, stamp, observed, key[0], creed))


def ap_offsets(matched, snap_offsets, consts):
    """Per log: how far the log's attack power is above the game's (UnitAttackPower, which UnitDamage and the
    snapshots use). From log readings next to a snapshot when there are any, else from white swings: a plain
    swing's pre-armor size averages the weapon's mean damage + attack power / 14 x weapon speed."""
    per_dps, out = consts["conversions"]["AP_PER_DPS"], {}
    for log in sorted({lp["log"] for lp in matched}):
        r: dict = {}
        offs = snap_offsets.get(log) or []
        if offs:
            r["snapshots"] = dict(median=statistics.median(offs), readings=offs)
        vals = []
        for lp in matched:
            w = lp.get("_weapon")
            if lp["log"] != log or not (w and w.get("speed")):
                continue
            vals += [ap - (b - (w["min"] + w["max"]) / 2) * per_dps / w["speed"] for ap, b in lp.get("_swings") or []]
        if len(vals) >= consts["export"]["min_swings_ap"]:
            r["swings"] = dict(offset=round(statistics.mean(vals), 1),
                               se=round(statistics.stdev(vals) / math.sqrt(len(vals)), 1), n=len(vals))
        if "snapshots" in r:
            r["used"], r["from"] = r["snapshots"]["median"], "snapshots"
        elif "swings" in r:
            r["used"], r["from"] = r["swings"]["offset"], "swings"
        else:
            r["used"], r["from"] = None, None
        out[log] = r
    return out
