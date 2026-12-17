"""Recover the starting state and fixed encounter conditions for a rotation comparison."""
from bisect import bisect_right
from typing import NotRequired, TypedDict
from collections import Counter
import math

from pipeline import fpl_buffs

from pipeline import fpl_logvalues

from pipeline import fpl_sections

from pipeline import fpl_sv
from pipeline import rotation_observations as ro


HARD_LOCKS = {11641: "Hex", 11020: "Petrify", 11836: "Freeze Solid"}
SHIELD = "Holy Shield"


def _spent_shields(trace, me):
    """Identify early removals after the player's Holy Shield reached one charge."""
    active = {}
    for aura in trace["aura_events"]:
        if aura["target"] != me or aura["source"] != me or aura["name"] != SHIELD:
            continue
        key = aura["spell_id"]
        event = aura["event"]
        if event in ("applied", "refresh"):
            active[key] = (aura["t"], aura.get("duration"), aura.get("charges"))
        elif key in active:
            start, duration, charges = active[key]
            if event == "removed":
                del active[key]
                if charges == 1 and duration and start < aura["t"] < start + duration:
                    yield start, aura["t"]
            elif event in ("removed_dose", "applied_dose"):
                active[key] = (start, duration, aura.get("charges"))


def aura_windows(trace, names, me):
    """Merged (start, stop) windows, in seconds from the pull's start, while an aura that names accepts was on you. An
    aura still up at the end closes at its expiry or the pull's end."""
    active, windows = {}, []

    def open_aura(aura, start):
        remaining = aura.get("remaining", aura.get("duration"))
        expires = start + remaining if remaining is not None else math.inf
        active[aura["spell_id"], aura["source"]] = start, expires

    def close_aura(aura):
        start, expires = active.pop((aura["spell_id"], aura["source"]), (0, 0))
        stop = min(aura["t"], expires)
        if stop > start:
            windows.append((start, stop))

    def selected(aura):
        return aura["target"] == me and names(aura)

    for aura in trace["carry_in"]["auras"]:
        if selected(aura):
            open_aura(aura, 0)
    for aura in trace["aura_events"]:
        if not selected(aura):
            continue
        if aura["event"] in ("applied", "refresh"):
            close_aura(aura)
            open_aura(aura, aura["t"])
        elif aura["event"] == "removed":
            close_aura(aura)
    for start, expires in active.values():
        stop = min(expires, trace["length"])
        if stop > start:
            windows.append((start, stop))
    merged: list[tuple[float, float]] = []
    for start, stop in sorted(windows):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(stop, merged[-1][1]))
        else:
            merged.append((start, stop))
    return merged


def _start_mana(trace, saved, native, consts, rules):
    # The first current-power block is the only observation at the time the
    # native pull opens. A pre-pull CAST_SUCCESS block precedes its mana spend.
    first = next(iter(trace["mana_readings"]), None)
    previous = trace["pre_pull_mana"]
    near = consts["export"]["start_mana_max_age_s"]
    if first is not None and first["t"] <= near:
        return first["mana"], first["mana_max"], first["t"], "first native player power sample"
    if previous is not None and -previous["t"] <= near:
        spent = _cost(previous, rules) if previous["player_cast"] else 0
        if spent is not None:
            return max(0, previous["mana"]
                       - spent), previous["mana_max"], previous["t"], "last native reading before pull"
    first_max = first["mana_max"] if first else None
    pool = first_max or (native.get("mana") or {}).get("max")
    if pool is None and previous:
        pool = previous["mana_max"]
    if pool is not None and saved.get("start_mana") is not None:
        return round(saved["start_mana"] * pool), pool, None, "exported starting fraction with native mana pool"
    return None, pool, None, "native player power unavailable"


def _spell_power(saved, max_age):
    state = saved.get("spell_power_at_start") or {}
    for observation in state.get("addon") or ():
        age = fpl_sv.saved_num(observation.get("age_s"))
        if (age is None and observation.get("source") == "live") or (age is not None and 0 <= age <= max_age):
            value = fpl_sv.saved_num(observation.get("holy_sp"))
            if value is not None:
                return value, "addon Holy spell power"
    age = fpl_sv.saved_num(state.get("log_age_s"))
    value = fpl_sv.saved_num(state.get("log_sp"))
    if age is not None and 0 <= age <= max_age and value is not None:
        return value, "native player spell power within the start window"
    return None, "no recent player spell power observation"


def _cost(reading, rules):
    native_cost = reading["native_cost"]
    if native_cost == 0:
        return 0
    rule = rules.get(reading["name"]) or {}
    if rule.get("spell_id") == reading["spell_id"]:
        return rule.get("mana_cost")
    return None


def _mana_evidence(trace, rules, start, five_seconds):
    """(regen, budget) for one pull's mana readings. regen has the seconds, samples and mana gained between readings
    inside and outside the five-second rule; budget has the ending mana, known spend, logged gains, unknown costs, pool
    changes and the mana no logged event explains."""
    readings = trace["mana_readings"]
    log_gains = trace["mana_changes"]
    scan = _ManaScan(trace, rules, five_seconds)
    before_first = sum(e["amount"] for e in log_gains if readings and e["order"] <= readings[0]["order"])
    after_last = sum(e["amount"] for e in log_gains if readings and e["order"] > readings[-1]["order"])
    for previous, current in zip(readings, readings[1:]):
        scan.step(previous, current)
    regen = scan.regen
    for row in regen.values():
        row["per_second"] = row["mana"] / row["seconds"] if row["seconds"] else None
    gain_totals: Counter[str] = Counter()
    for e in log_gains:
        gain_totals[e["name"]] += e["amount"]
    end = readings[-1]["mana"] if readings else None
    observed_gains = sum(gain_totals.values()) - before_first - after_last
    needed = end - start + scan.spends - observed_gains if start is not None and end is not None else None
    budget = dict(end_mana=end, known_spend=scan.spends, logged_gains=gain_totals, unknown_costs=scan.unknown,
                  pool_changes=scan.changes, unaccounted=needed, uncapped_pair_unaccounted=scan.missing,
                  uncapped_pairs=scan.covered, outside_five_seconds=scan.out5,
                  player_sample_span=readings[-1]["t"] - readings[0]["t"] if readings else 0)
    return regen, budget


class _Regen(TypedDict):
    seconds: float
    samples: int
    mana: float
    positive_steps: Counter[float]
    per_second: NotRequired[float | None]


class _ManaScan:
    """_mana_evidence's sums over consecutive mana readings: regeneration inside and outside the five-second rule,
    known spend, unknown costs, pool changes, and the mana logged events don't explain between uncapped readings."""

    def __init__(self, trace, rules, five_seconds):
        readings = trace["mana_readings"]
        self.rules, self.five_seconds = rules, five_seconds
        self.log_gains = trace["mana_changes"]
        self.gain_orders = [e["order"] for e in self.log_gains]
        self.regen: dict[str, _Regen] = {
            k: dict(seconds=0.0, samples=0, mana=0, positive_steps=Counter()) for k in ("inside", "outside")
        }
        self.last_spend = trace["carry_in"]["last_spend"]
        self.last_known_inside = None if self.last_spend is None or not readings else self.last_spend + five_seconds
        self.out5 = 0
        self.spends = 0
        self.unknown: Counter[str] = Counter()
        self.changes = []
        self.missing, self.covered = 0, 0

    def step(self, previous, current):
        five_seconds = self.five_seconds
        duration = current["t"] - previous["t"]
        delta = current["mana"] - previous["mana"]
        cost = _cost(previous, self.rules) if previous["player_cast"] else 0
        if previous["player_cast"] and previous["native_cost"]:
            self.last_spend = previous["t"]
            self.last_known_inside = previous["t"] + five_seconds
        known_inside = self.last_known_inside
        start_outside = max(previous["t"], known_inside) if known_inside is not None else previous["t"]
        self.out5 += max(0, current["t"] - start_outside)
        if cost is None:
            self.unknown[previous["name"]] += 1
        else:
            self.spends += cost
        lo = bisect_right(self.gain_orders, previous["order"])
        hi = bisect_right(self.gain_orders, current["order"])
        gains = sum(e["amount"] for e in self.log_gains[lo:hi])
        same_pool = previous["mana_max"] == current["mana_max"]
        if not same_pool:
            self.changes.append((current["t"], current["mana_max"]))
        uncapped = previous["mana"] < previous["mana_max"] and current["mana"] < current["mana_max"]
        if same_pool and uncapped and cost is not None:
            self.missing += delta + cost - gains
            self.covered += 1
        if same_pool and uncapped and duration > 0 and delta >= 0 and cost == 0 and lo == hi:
            self.add_regen(previous, current, duration, delta)

    def add_regen(self, previous, current, duration, delta):
        """Count a gain between readings with no cast and no logged gain as regeneration inside or outside the
        five-second rule; a pair that crosses the rule's end counts as neither."""
        last_spend, five_seconds = self.last_spend, self.five_seconds
        if last_spend is None or previous["t"] >= last_spend + five_seconds:
            kind = "outside"
        elif current["t"] <= last_spend + five_seconds:
            kind = "inside"
        else:
            return
        item = self.regen[kind]
        item["seconds"] += duration
        item["samples"] += 1
        item["mana"] += delta
        if delta:
            item["positive_steps"][delta] += 1


def _pull_buffs(addon_pulls, saved, buff_info, consts):
    ids = saved.get("addon_ids") or ()
    observations = [pull for pull in addon_pulls if pull.get("id") in ids]
    names = [fpl_sections.pull_buff_names(pull, buff_info, consts) for pull in observations]
    names = [row for row in names if row is not None]
    return names[0] if names and all(row == names[0] for row in names) else None


def blessing_mp5(buffs, snapshot, buff_info, addon_pulls):
    """Restore the removed world buff only on confirmed non-raid pulls."""
    name = "Warchief's Blessing"
    if not buffs or name not in buffs or not addon_pulls:
        return 0
    if any(not isinstance(p.get("instance"), dict) or p["instance"].get("type") != "party" for p in addon_pulls):
        return 0
    for aura in fpl_sv.as_list(snapshot.get("auras")):
        if aura.get("name") == name:
            rate = fpl_buffs.parse_effects(fpl_buffs.aura_text(aura, buff_info)).get("mp5")
            if rate is not None:
                return rate
    # A later sheet can lose the world buff. Match the saved tooltip to each pull's actual buff ID.
    sid = 16609
    if all(sid in (fpl_logvalues.pull_buff_ids(p) or ()) for p in addon_pulls):
        info = buff_info.get(sid) or buff_info.get(str(sid)) or {}
        if info.get("name") == name:
            return fpl_buffs.parse_effects(fpl_buffs.aura_text({"spell_id": sid}, buff_info)).get("mp5", 0)
    return 0


def _camp_rate(buffs, snapshot, buff_info, regen):
    if buffs is not None and "Camp Benefits" not in buffs:
        return 0, "addon start shows no Camp Benefits"
    for aura in fpl_sv.as_list(snapshot.get("auras")):
        if aura.get("name") == "Camp Benefits":
            text = fpl_buffs.aura_text(aura, buff_info)
            for name, description in fpl_buffs.camp_parts(text):
                if name == "Mana Well":
                    rate = fpl_buffs.parse_effects(description).get("mp5")
                    if rate is not None:
                        observed = regen["inside"]["positive_steps"].get(rate, 0) > 0
                        if buffs is not None or observed:
                            return rate / 5, "saved Mana Well tooltip and pull aura or measured passive ticks"
    return None, "no attributed Mana Well mana"


def _righteous_fury(trace, buffs, consts):
    name = consts["names"]["righteous_fury"]
    start = None
    source = "no start observation"
    if buffs is not None:
        start, source = name in buffs, "addon pull buffs"
    if any(aura["name"] == name for aura in trace["carry_in"]["auras"]):
        if start is not False:
            start, source = True, "native aura carry-in"
    changes = []
    me = consts["character"]["guid"]
    for aura in trace["aura_events"]:
        if aura["name"] == name and aura["target"] == me and aura["event"] in ("applied", "removed"):
            changes.append((aura["t"], aura["event"] == "applied"))
    if start is None and changes:
        # A native removal only occurs while the aura was active.
        _, present = changes[0]
        if not present:
            start, source = True, "before first native Righteous Fury removal"
    return dict(start=start, source=source, changes=changes)


def spirit_income(snapshot):
    """GetManaRegen reports total and casting mana per second, including passive income in both."""
    rates = fpl_sv.as_list((snapshot.get("stats") or {}).get("GetManaRegen"))
    if len(rates) >= 2:
        total, casting = map(fpl_sv.saved_num, rates[:2])
        if total is not None and casting is not None and total >= casting >= 0:
            return total - casting
    return None


def strike_windows(trace, casts, conditions):
    """Holy Strike's legal windows: from first melee contact, outside disarms (it needs a weapon; unarmed swings still
    establish contact). None when there was no contact. An empty tuple would mean unrestricted, so a pull disarmed
    throughout gets one zero-length window, which admits no cast."""
    contact = [x["t"] for x in trace["melee"]] + [t for t, name, *_ in casts if name == "Holy Strike"]
    if not contact:
        return None
    start = min(contact)
    disarms = conditions.get("disarm_windows", ())
    armed = []
    for left, right in disarms:
        if start < left:
            armed.append((start, left))
        start = max(start, right)
    if not disarms or disarms[-1][1] < trace["length"]:
        armed.append((start, trace["length"] + 0.001))
    return tuple(armed) or ((0, 0),)


def conditions(trace, saved, native, historical_snapshot, consts, *, addon_pulls=(), buff_info=None,
               regen_snapshot=None):
    """Read fixed restrictions and measured resources without assuming a mana residual is a refund."""
    buff_info = buff_info or {}
    rules = ro.spell_rules(historical_snapshot)
    me = consts["character"]["guid"]
    start, max_mana, start_time, mana_source = _start_mana(trace, saved, native, consts, rules)
    recent = max(3.0, consts["export"]["start_mana_max_age_s"])
    spell_power, spell_source = _spell_power(saved, recent)
    regen, budget = _mana_evidence(trace, rules, start, consts["pulls"]["five_second_rule_s"])
    buffs = _pull_buffs(addon_pulls, saved, buff_info, consts)
    # Camp Benefits can expire or change its contents before the export. A slim snapshot
    # without an aura list still needs the reference sheet and the usual pull evidence.
    camp_sheet = regen_snapshot if (regen_snapshot or {}).get("auras") is not None else historical_snapshot
    camp_rate, camp_source = _camp_rate(buffs, camp_sheet, buff_info, regen)
    blessing = blessing_mp5(buffs, historical_snapshot, buff_info, addon_pulls)
    # A slimmed snapshot can retain regeneration even when its spellbook is unavailable.
    source = regen_snapshot or historical_snapshot
    spirit_rate = spirit_income(source)
    if spirit_rate is None and source is not historical_snapshot:
        source = historical_snapshot
        spirit_rate = spirit_income(source)
    camp_amount = (camp_rate or 0) * budget["player_sample_span"]
    spirit_amount = (spirit_rate or 0) * budget["outside_five_seconds"]
    unaccounted = budget["unaccounted"]
    world_amount = blessing / 5 * budget["player_sample_span"]
    budget.update(spirit_snapshot=source.get("id") if spirit_rate is not None else None,
                  expected_camp_mana=camp_amount, expected_spirit_mana=spirit_amount,
                  expected_blessing_mana=world_amount,
                  residual=None if unaccounted is None else unaccounted - camp_amount - spirit_amount - world_amount)
    shield_windows = aura_windows(trace, lambda a: a["name"] == SHIELD and a["source"] == me, me)
    shield_refunds = []
    for gain in trace["mana_changes"]:
        if gain["name"] != "Shield Specialization" or gain["source"] != me:
            continue
        row = dict(gain)
        # The last block can log the aura removal next to its mana refund.
        row["holy_shield_active"] = any(a - 0.025 <= row["t"] <= b + 0.025 for a, b in shield_windows)
        shield_refunds.append(row)
    blocked = aura_windows(trace, lambda a: a["spell_id"] in HARD_LOCKS and a["kind"] == "DEBUFF", me)
    disarms = consts["names"].get("disarm_auras", ("Disarm",))
    disarmed = aura_windows(trace, lambda a: a["name"] in disarms and a["kind"] == "DEBUFF", me)
    return dict(blocked_windows=blocked, disarm_windows=disarmed, shield_windows=shield_windows,
                spent_shields=list(_spent_shields(trace, me)),
                start_mana=start, max_mana=max_mana,
                start_mana_time=start_time, mana_source=mana_source, spell_power=spell_power,
                spell_power_source=spell_source,
                righteous_fury=_righteous_fury(trace, buffs, consts), regen=regen, mana_budget=budget,
                camp_mana_per_second=camp_rate, camp_mp5=5 * (camp_rate or 0), camp_source=camp_source,
                snapshot_spirit_mana_per_second=spirit_rate, blessing_mp5=blessing,
                shield_refunds=dict(events=shield_refunds, amounts=Counter(r["amount"] for r in shield_refunds)))
