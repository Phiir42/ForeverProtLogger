"""The gear choice of tools/flip_maps.py: the best item that the installed scores name for a slot against the worn one.

A score adds up what each stat and effect of an item is worth. Here the whole item is put on instead, as
pipeline/item_events.py does it: its stats, weapon and procs go onto the sheet of every recorded pull, and
talent_history.Scorer gives the value of the trials in points of Stamina, the unit of the scores. A value above 0 beats
the worn item, as a score above 0 does (gear_plan.best_per_slot).

A point of Stamina saves a share of what the pulls cost the healer. That share is measured on today's pulls and kept at
every setting. In harder pulls it can lie within the error of the trials: 60 pulls with 2 to 4 attackers from the level
54 history, each with four more enemies, gave 0.01% with a standard error of 0.12% at RUNS runs a pull. A value divided
by that says nothing.
"""
from __future__ import annotations

from collections import Counter
import copy
from dataclasses import dataclass, field, replace
from functools import cached_property
from pathlib import Path
from statistics import stdev
from types import SimpleNamespace

import yaml

from model import enchants, model_modes
from pipeline import candidate_items, fpl_build, gear_plan, gear_trials, item_events, lua_data, recorded_sheet
from pipeline import recordings, score_tables
from pipeline import talent_history as te
from tools import flip_points

# The candidate list of the installed gear plan (fpl_refresh.PLAN_ITEMS).
PLAN = Path(__file__).resolve().parents[1] / "config" / "candidates" / "levels_48_60.yaml"
# Slots whose best item is tested. A judgement: each one adds a quarter to the time of the gear trials.
SLOTS = 3
# Runs a pull of every build. A judgement: on the 339 pulls of the level 54 history the 95% intervals of three swaps
# worth 14 to 20 points of Stamina were 7 points wide.
RUNS = 8
# Runs a pull behind the worth of a point of Stamina: as many as the score build gives its own stat values.
UNIT_RUNS = gear_trials.EVENT_RUNS
OWNED = "Your bags"
BANKED = "Your bank"
WORTH = "worth"
# The builds of a Value: the worn gear, the same on today's pulls alone and there with more Stamina, and the new item.
WORN, TODAY, STAMINA, NEW = BUILDS = "worn", "today", "stamina", "new"
# The measured values whose error is drawn (flip_points.deviations).
DRAWN = ("cost", "net", "seconds", "danger")


@dataclass(frozen=True)
class Swap:
    """A new item in place of the worn one. score and margin are the installed ones, stats, added and removed what
    item_events.ItemEvents takes, weapons the worn and the new weapon, and rates the factors of the worn procs whose
    chance follows the weapon's speed. left_out names what the trials don't play."""
    slot: str
    name: str
    worn: str
    place: str
    score: float
    margin: float | None
    stats: dict
    added: tuple = ()
    removed: tuple = ()
    weapons: tuple | None = None
    rates: dict = field(default_factory=dict)
    left_out: str = ""


# The installed scores


def _numbered(values):
    """(place from 1, value) of a Lua array, which reads as a dict where it has gaps."""
    return values.items() if isinstance(values, dict) else enumerate(values, 1)


def unpacked(table):
    """{item id: {profile's place: score row}} of the candidates in an installed table (gear_payload.pack_catalog)."""
    fields, refs, shared = (table.get(f"catalog_{k}") or () for k in ("fields", "refs", "shared"))

    def row(values):
        return {k: shared[v - 1] if k in refs else v for k, v in zip(fields, values, strict=True) if v is not False}
    return {item: {i: row(r) for i, r in _numbered(entry["packed"]) if isinstance(r, list)}
            for item, entry in (table.get("catalog") or {}).items()}


def _weight(profile):
    """The weight of a profile in gear_plan.mean_score."""
    return profile["enemy_history"]["weight"] if profile.get("enemy_history") else profile["samples"]


def _slot(scores, profiles):
    """The inventory slot whose worn item the scores compare with, by the profiles' weight. A ring has two."""
    slots: Counter = Counter()
    for i, p in enumerate(profiles, 1):
        if i in scores:
            slots[scores[i]["slot"]] += _weight(p)
    return slots.most_common(1)[0][0]


def best(table, spec, data, profiles, level):
    """[(gear_plan row, item record, inventory slot)] of the best item for each slot that you own or can get now, the
    largest score first. What you can get now is the plan's own rule: your level and an open place (NEAR)."""
    catalog = unpacked(table)
    entries = [(it, record, catalog.get(it.get("id")))
               for it, record in zip(spec["items"], candidate_items.records(spec), strict=True)]
    for where, place in (("bags", OWNED), ("bank", BANKED)):
        for record in data["items"].get(where) or ():
            scored = (table.get("items") or {}).get(recordings.item_key(record["link"])) if record.get("link") else None
            if scored:
                entries.append((dict(name=record["name"], place=place, req_level=record.get("req_level")), record,
                                dict(_numbered(scored["scores"]))))
    levels = {p["name"]: p.get("levels") for p in spec.get("places") or ()}
    worn_sets = gear_plan.worn_set_slots(data["items"]["equipped"])
    rows, records = [], {}
    for it, record, scores in entries:
        key = recordings.item_key(record["link"])
        cache = dict(profiles=profiles, items={key: dict(scores=scores or {})})
        for row in gear_plan.plan_rows(cache, dict(items=[it]), [record], set_slots=worn_sets):
            if row["req_level"] <= level and gear_plan.first_level(levels.get(row["place"])) <= level + gear_plan.NEAR:
                rows.append(row)
                records[id(row)] = record, _slot(scores, profiles)
    found = sorted(gear_plan.best_per_slot(rows).values(), key=lambda row: -row["score"])
    return [(row, *records[id(row)]) for row in found]


# Swaps


def _stat_names():
    """The item stats that item_events.sheet_delta can put on a sheet."""
    model = fpl_build.load_model()
    return set(model.stat_steps(model.CHAR, {}, model.TALENTS, model.ASSUMPTIONS))


def _lines(record):
    return [effect["text"] for effect in model_modes.item_effects_of(record)]


def _swing(record):
    return (record or {}).get("weapon") or {}


def _refusal(row, record, worn, sets):
    """Why the trials can't play this swap as a whole, or None."""
    if worn is None:
        return "the slot is empty"
    if row["set_slot"] or record.get("set_id") in sets:
        return "it changes how many pieces of a set you wear, and these trials don't play set bonuses"
    if record.get("unscored"):
        return f"the simulator has no rule for {' '.join(record['unscored'])}"
    if model_modes.has_eye(record) != model_modes.has_eye(worn) or (
            model_modes.land_and_swim(record) != model_modes.land_and_swim(worn)):
        return "these trials don't play its run speed or its bonus against Murlocs"
    if model_modes.complete_weapon(record) != model_modes.complete_weapon(worn):
        return "the damage or speed of one of the weapons is unknown"
    return None


def swap(row, record, slot, equipped):
    """The Swap of a gear plan row. Items are compared without their enchants, as in the scores. Raises ValueError with
    the reason when the trials can't play every part of it: a partial comparison would mislead."""
    worn = next((enchants.base_item(r) for r in equipped if r["slot"] == slot), None)
    refused = _refusal(row, record, worn, {r["set_id"] for r in equipped if r.get("set_id")})
    if refused:
        raise ValueError(refused)
    stats = model_modes.plus(record.get("stats"), worn.get("stats"), sign=[1, -1])
    # The simulator plays no resistances, so the swap is played without them and the report says so.
    resistances = {name: stats.pop(name) for name in list(stats) if name.endswith(" resistance")}
    left_out = ", ".join(f"{abs(v):g} {'more' if v > 0 else 'less'} {name}" for name, v in resistances.items())
    unknown = sorted(set(stats) - _stat_names())
    if unknown:
        raise ValueError(f"the simulator has no rule for {', '.join(unknown)}")
    main_hand = next((r for r in equipped if r["slot"] == 16), None)
    speed = _swing(main_hand).get("speed") or 2.          # as item_events.value
    return Swap(row["slot"], row["name"], worn["name"], row["place"], row["score"], row["margin"], stats,
                item_events.procs_of(_lines(record), _swing(record).get("speed") or speed, record.get("item_id")),
                tuple(p.name for p in item_events.procs_of(_lines(worn), speed, worn.get("item_id"))),
                (worn["weapon"], record["weapon"]) if model_modes.complete_weapon(record) else None, left_out=left_out)


def playable(found, equipped, scored=None):
    """(the first SLOTS swaps of best() that the trials can play, {key: why another one before them is left out}).
    scored names the worn item of each slot that the installed scores compare with."""
    swaps: list[Swap] = []
    left = {}
    for row, record, slot in found:
        if len(swaps) == SLOTS:
            break
        try:
            made = swap(row, record, slot, equipped)
            against = (scored or {}).get(slot, made.worn)
            if against != made.worn:
                raise ValueError(f"the installed score compares it with {against}, and this export wears {made.worn}")
            swaps.append(made)
        except ValueError as error:
            reason = str(error).replace(".: ", ": ").rstrip(".")
            left[f"gear: {row['name']}"] = (
                f"Gear, {row['slot']}: these trials can't play {row['name']} (installed score {row['score']:.1f}). "
                f"{reason[:1].upper()}{reason[1:]}")
    return tuple(swaps), left


def _rates(snapshot, new):
    """{worn proc that stays: its chance at the new weapon's speed over that at the worn one's}, where they differ."""
    before, after = (recorded_sheet.worn_item_procs(snapshot, w["speed"]) for w in new.weapons)
    return {a.name: b.chance / a.chance for a, b in zip(before, after, strict=True)
            if a.chance != b.chance and a.name not in new.removed}


# Trials


class Events(item_events.ItemEvents):
    """item_events.ItemEvents that can also change the weapon. new is the Swap that `swap` was taken from."""
    new: Swap | None = None

    def build_case(self, sheet, enc, ranks, stamina=0.):
        sheet, enc = super().build_case(sheet, enc, ranks, stamina)
        if self.new and self.new.weapons:
            sheet = replace(sheet, char=model_modes.weapon_char(sheet.char, *self.new.weapons), item_procs=tuple(
                replace(p, chance=min(1., p.chance * self.new.rates.get(p.name, 1.))) for p in sheet.item_procs))
        return sheet, enc


@dataclass(frozen=True)
class Gear:
    """The pulls and installed orders of talent_history.Events, the saved talents, the weight of threat against survival
    and the swaps to test."""
    events: Events
    ranks: dict
    lam: float
    swaps: tuple

    def cases(self, band):
        return self.events.bands[band]["cases"]


def load(files, sessions, mana_value, sample):
    """(the Gear of the installed scores or None, {key: what is left out and why})."""
    if not files.scores.is_file():
        return None, {"gear": f"Gear: there is no score table at {files.scores.name} in the inputs folder"}
    # The arguments of item_events.value.
    ctx = te.tp.make_context(files.export, files.saved, te.tp.MOBS, None, None, te.tp.STEP, False, None, 1.0)
    table = lua_data.read_table(files.scores, "FPLGearScores")
    level, equipped = ctx.base.char["LEVEL"], ctx.base.data["items"]["equipped"]
    enemies = score_tables.history_enemies(sessions, level)
    profiles = [dict(p, enemy_history=enemies.get(p["label"])) for p in table["profiles"]]
    spec = yaml.safe_load(PLAN.read_text(encoding="utf-8"))
    swaps, left = playable(best(table, spec, ctx.base.data, profiles, level), equipped,
                           {slot: worn["name"] for slot, worn in _numbered(table.get("equipped") or ())})
    if not swaps:
        return None, left or {"gear": "Gear: no item you own or can get now scores above the worn one"}
    swaps = tuple(replace(s, rates=_rates(ctx.base.snap, s)) if s.weapons else s for s in swaps)
    events = Events(ctx, files.history, files.rotation, RUNS, boss=True)
    events.mana_value = mana_value
    for band in events.bands.values():
        band["cases"] = sample(band["cases"])
    return Gear(events, dict(ctx.saved), ctx.lam, swaps), left


def _pooled(rows, mana_value):
    """(one row for all pulls, {value: the runs' shares of it per pull}) of talent_history.Events.run_order's rows. A
    pull's share of the danger scale is its raw damage over your health, which talent_history.summary caps after adding
    the pulls up."""
    total = sum(r["weight"] for r in rows)
    runs = dict(cost=[r["cost"] for r in rows],
                net=[[t - mana_value * s for t, s in zip(r["threat"], r["spend"], strict=True)] for r in rows],
                seconds=[r["seconds"] for r in rows],
                danger=[[r["raw"] / r["hp"] * s for s in r["seconds"]] for r in rows],
                dealt=[r["dealt"] for r in rows], taken=[r["taken"] for r in rows])
    shares = {k: [[r["weight"] / total * x / len(pull) for x in pull] for r, pull in zip(rows, pulls, strict=True)]
              for k, pulls in runs.items()}
    row = dict({k: sum(map(sum, pulls)) for k, pulls in shares.items()}, weight=total, order=rows[0]["order"])
    return row, {k: shares[k] for k in DRAWN}


def play(gear, band, sized, today=True):
    """{size: the trials of its pulls} of the worn gear and of every swap, on the same pulls and random rolls. sized
    holds the pulls recorded in the band for each size they have at a setting (flip_trials.sizes). Today's pulls also
    give the unit of the values: the worn gear with and without STAMINA_STEP more Stamina, on UNIT_RUNS rolls."""
    swaps = {WORN: (None, 0.), **{s.name: (s, 0.) for s in gear.swaps}}
    parts = {}
    for size, cases in sized.items():
        out = parts[size] = dict(lam=gear.lam, runs=gear.events.runs, rows={}, draws={})
        _trials(gear, (band, size), cases, gear.events.runs, swaps, out)
        if today:
            _trials(gear, (band, size), cases, UNIT_RUNS,
                    {TODAY: (None, 0.), STAMINA: (None, gear.events.stamina_hp)}, out)
    return parts


def _trials(gear, names, cases, runs, builds, out):
    """Play {build: (Swap, health added)} and put each build's pooled rows and their draws into out. names are the band
    in which the pulls were recorded and the one whose orders they play."""
    recorded, band = names
    events = copy.copy(gear.events)
    events.bands, events.runs = {band: dict(events.bands[band], cases=cases)}, runs
    made = {}
    for key, (new, health) in builds.items():
        events.new, events.swap = new, (new.stats, new.added, new.removed) if new else None
        made[key] = [_pooled(rows, events.mana_value) for rows in events.run(gear.ranks, stamina=health)[band]]
    keys = [(build, i, k) for build, orders in made.items() for i in range(len(orders)) for k in DRAWN]
    # Trials of other bands, and of the unit, are unrelated to these. The group sets their draws apart.
    drawn = dict(zip(keys, flip_points.deviations([made[build][i][1][k] for build, i, k in keys], f"{runs} {recorded}"),
                     strict=True))
    for build, orders in made.items():
        out["rows"][build] = tuple(row for row, _ in orders)
        out["draws"][build] = tuple({k: drawn[build, i, k] for k in DRAWN} for i in range(len(orders)))


def _together(parts, build):
    """(the pooled rows of a build, one for every order, their draws) over all the parts with pulls of one size."""
    rows, draws = [], []
    for made in zip(*(zip(p["rows"][build], p["draws"][build], strict=True) for p in parts), strict=True):
        total = sum(row["weight"] for row, _ in made)
        shares = [row["weight"] / total for row, _ in made]
        rows.append({k: v if k == "order" else total if k == "weight" else
                     sum(share * row[k] for share, (row, _) in zip(shares, made, strict=True))
                     for k, v in made[0][0].items()})
        draws.append({k: [sum(share * x for share, x in zip(shares, column, strict=True))
                          for column in zip(*(errors[k] for _, errors in made), strict=True)] for k in DRAWN})
    return tuple(rows), tuple(draws)


def joined(name, parts, today):
    """The Value of one swap from its bands' parts at a setting and today. Pulls of one size count together, whatever
    size they were recorded with, and in the Stamina that is worth as much there as today."""
    bands, draws = [], []
    for size in dict.fromkeys(size for part in parts for size in part):
        made = [part[size] for part in parts if size in part]
        unit = [part[size] for part in today if size in part]
        found = {build: _together(source, key) for build, source, key in (
            (WORN, made, WORN), (NEW, made, name), (TODAY, unit, TODAY), (STAMINA, unit, STAMINA))}
        bands.append(dict({build: rows for build, (rows, _) in found.items()}, band=size))
        draws.append({build: errors for build, (_, errors) in found.items()})
    first = next(iter(parts[0].values()))
    return Value(tuple(bands), tuple(draws), first["lam"], first["runs"])


def _emptied(band):
    """A size without its pulls."""
    return {k: v if k == "band" else tuple(dict(row, weight=0.) for row in v) for k, v in band.items()}


def _read(row):
    """A pooled row as talent_history.summary takes it: one pull with one run."""
    return [dict(weight=row["weight"], cost=[max(row["cost"], 1e-9)], threat=[row["net"]], spend=[0.],
                 seconds=[row["seconds"]], dealt=[row["dealt"]], taken=[row["taken"]],
                 raw=row["danger"] / row["seconds"], hp=1., order=row["order"])]


@dataclass(frozen=True)
class Value:
    """One setting of a gear choice, the worn item first and the new one second. bands holds for each size of pulls the
    pooled rows of the BUILDS, one for every order the build plays there, and draws the error of each of their DRAWN
    values in every draw."""
    bands: tuple
    draws: tuple = ()
    lam: float = 1.
    runs: int = 0

    @cached_property
    def _scored(self):
        """(the value in points of Stamina, the worn and the new build's rows in the orders the value takes)."""
        new, worn = ({b["band"]: [_read(row) for row in b[build]] for b in self.bands} for build in (NEW, WORN))
        try:
            # The worn gear with more Stamina, which saves the same share of the cost as on today's pulls.
            scorer = te.Scorer(SimpleNamespace(mana_value=0.), {
                b["band"]: [_read(dict(row, cost=row["cost"] * more["cost"] / today["cost"]))
                            for row, more, today in zip(b[WORN], b[STAMINA], b[TODAY], strict=True)]
                for b in self.bands}, self.lam)
            found = scorer.bands(new, worn)
            total = scorer(new, worn)
        except ZeroDivisionError:       # the pulls hurt nobody, so Stamina has no value to compare with
            return 0., [b[WORN][0] for b in self.bands], [b[NEW][0] for b in self.bands]
        return total, [b[WORN][scorer.reference(b["band"], worn)] for b in self.bands], [
            next(row for row in b[NEW] if row["order"] == found[b["band"]]["order"]) for b in self.bands]

    def value(self):
        return self._scored[0]

    def pick(self, near=0):
        return int(self.value() > 0)

    @cached_property
    def rows(self):
        """Each item over the bands: rates over the seconds they cover, everything else by the pulls' weight."""
        out = []
        for worth, rows in zip((0., self.value()), self._scored[1:], strict=True):
            weight = sum(r["weight"] for r in rows)
            mean = {k: sum(r["weight"] * r[k] for r in rows) / weight
                    for k in ("cost", "net", "dealt", "taken", "seconds")}
            out.append(dict(worth=worth, survival=mean["cost"], taken=mean["taken"], seconds=mean["seconds"],
                            value=mean["net"] / mean["seconds"], dps=mean["dealt"] / mean["seconds"]))
        return tuple(out)

    def drawn(self, draw):
        """This setting with one draw's errors."""
        return Value(tuple(
            dict(b, **{build: tuple(dict(row, **{k: row[k] + error[k][draw] for k in DRAWN})
                                    for row, error in zip(b[build], errors[build], strict=True))
                       for build in BUILDS})
            for b, errors in zip(self.bands, self.draws, strict=True)), lam=self.lam, runs=self.runs)

    def between(self, other, t):
        """A setting without runs a share t of the way to another one. A size that only one of them holds gains or loses
        its weight on the way."""
        ours, theirs = ({b["band"]: b for b in found.bands} for found in (self, other))
        return Value(tuple(flip_points.blend(ours.get(size) or _emptied(theirs[size]),
                                             theirs.get(size) or _emptied(ours[size]), t)
                           for size in dict.fromkeys((*ours, *theirs))), lam=self.lam)

    def sure(self):
        return flip_points.confirmed(self) if self.draws else None

    def reasons(self, near=0):
        return [WORTH, None] if self.pick() else [None, WORTH]

    def _lead(self, of):
        ours, theirs = self.rows[of], self.rows[1 - of]
        share = flip_points.share_of
        return dict(worth=ours["worth"] - theirs["worth"],
                    survival=share(theirs["survival"] - ours["survival"], theirs["survival"]),
                    threat=share(ours["value"] - theirs["value"], theirs["value"]),
                    damage=share(ours["dps"] - theirs["dps"], theirs["dps"]))

    def leads(self, of):
        """flip_points.Rows.leads for the two items, with the lead in points of Stamina that decides (worth) and the
        ends of its 95% interval."""
        lead = self._lead(of)
        moved = [self.drawn(draw)._lead(of) for draw in range(flip_points.DRAWS)] if self.draws else [lead] * 2
        lead.update({f"{k}_se": stdev(m[k] for m in moved) for k in ("survival", "threat")}, effect_se=0.)
        lead["worth_low"], lead["worth_high"] = flip_points.interval(m["worth"] for m in moved)
        return [lead if i != of else None for i in range(2)]
