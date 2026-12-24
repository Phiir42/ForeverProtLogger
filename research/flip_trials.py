"""The inputs of research/flip_maps.py and the trials of one setting of one choice.

The code that makes the installed choices plays them here too: the arms, effects and stopping rule of
live_encounters.aura_check, live_encounters.prepull_check, and live_encounters.measure and select on the variants of the
installed order. With nothing changed these are the build's own trials, on the same pulls and random rolls, and every
other setting uses the same rolls again.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, replace
from functools import cached_property, partial
import json
import math
from pathlib import Path
import re
from statistics import fmean

from model import model_modes
from model import pull_sim as ps
from pipeline import aura_comparison as auras
from pipeline import boss_spells, carried_runs, fpl_common, fpl_sv, healer_observations, lua_data, sampling_errors
from pipeline import live_encounters as le
from pipeline import pull_replay as replay
from pipeline import rotation_cumulative as history
from pipeline import score_tables, survival_cost, talent_history
from research import flip_assumptions, flip_gear, flip_points

BANDS = (*history.PACKS, le.BOSS_BAND)
# The least and the most enemies of a pull of each size.
NUMBERS = {name: (least, most) for least, most, name in healer_observations.BANDS}
AURAS = (le.RETRIBUTION, le.DEVOTION)
# The entry of a sheet's values that names the size whose installed order its pull plays (BySize).
SIZE = "flip maps: size"
# Spells the build adds to an order after the checks played here, so those checks leave them out (rotation_data).
ADDED_LATER = (ps.HAMMER, ps.EXORCISM, ps.HOLY_WRATH, ps.TURN)
# The seeds of the band's checks in live_encounters.late_checks and compare, as multiples of their unit.
AURA_SEED, SEAL_SEED, ORDER_SEED = 5000, 7000, 7000
# Blocks of trials an ability order plays on average, for work(): its closest rivals lie near the tie boundary, where
# aura_comparison.play goes on. Measured on the 339 pulls of the level 54 history: four times the seconds of one block.
ORDER_BLOCKS = 4
# Runs a pull without a healer. aura_comparison.settled ends such a comparison after one block, because the rule then
# has no paired errors, so that block is longer: a judgement, half of prepull_check's runs.
BARE_RUNS = 16


class InputError(ValueError):
    """An input that is missing or that these reports can't use."""


@dataclass(frozen=True)
class Files:
    """The character export, the addon's saved variables, the recorded dungeons and the installed rotation table, with
    the installed score table beside it."""
    export: Path
    saved: Path
    history: Path
    rotation: Path

    @property
    def scores(self):
        return self.rotation.with_name("ItemScoreData.lua")


def find(folder):
    """The Files of an inputs folder as the refresh lays it out, with the newest export."""
    named = [(m[1], int(m[2]), path) for path in Path(folder).glob("*_snap*.json")
             if (m := re.search(r"_(\d{8}_\d{4})_snap(\d+)$", path.stem))]
    if not named:
        raise InputError(f"No character export (*_snap*.json) in {folder}")
    return Files(max(named)[2], Path(folder) / "save-copy" / "ForeverProtLogger.lua",
                 Path(folder) / "dungeon-history.json", Path(folder) / "RotationData.lua")


@dataclass(frozen=True)
class Band:
    """A band's pulls as its checks play them, with what is installed for it. key is the installed (order, reserve)
    without ADDED_LATER, and left_out the spells of ADDED_LATER in it. stride is the unit of the seeds, and armor and
    worn are what Devotion Aura adds and what a worn one has to give back (live_encounters.refine). whole_runs is the
    band's part of whole_runs(), or None. recorded holds the pulls from the log, None when all are: the build also plays
    pulls projected for dungeons without a recording (upcoming_dungeons)."""
    name: str
    cases: list
    key: tuple
    stride: int
    armor: float | None = None
    worn: float | None = None
    aura: str | None = None
    left_out: tuple = ()
    whole_runs: dict | None = None
    recorded: list | None = None


@dataclass(frozen=True)
class World:
    """Everything the trials read. seal and opening are the installed seals before a trash pull and before a boss, gear
    the items to test (flip_gear.load). gaps says why a band, its recorded range or an item is missing, and sample is
    the most pulls a band may play, None for all of them."""
    bands: dict
    mana_value: float
    assumptions: list
    seal: str = ps.FURY
    opening: str | None = None
    gaps: dict | None = None
    sample: int | None = None
    level: int | None = None
    gear: flip_gear.Gear | None = None

    @cached_property
    def by_key(self):
        return {a.key: a for a in self.assumptions}

    @property
    def aura(self):
        """The aura that the saved export holds, which every trial but the aura's own plays, or None."""
        band = next(iter(self.bands.values()))
        return le.RETRIBUTION if band.cases[0][1][0].values.get("RET") else le.DEVOTION if band.worn else None

    def assumption(self, key):
        return self.by_key[key]


@dataclass(frozen=True)
class Choice:
    """One choice of the installed advice: its options as the reader sees them and the place of the installed one. swap
    is the item that a gear choice tests."""
    kind: str
    bands: tuple
    title: str
    options: tuple
    installed: int | None
    swap: flip_gear.Swap | None = None

    @property
    def key(self):
        return f"{self.kind}: {self.swap.slot if self.swap else ' + '.join(self.bands)}"


@dataclass(frozen=True)
class Job:
    """One band's trials for one setting. Without an assumption: the recorded pulls as they are."""
    kind: str
    band: str
    assumption: str = ""
    x: float | str | None = None


# Inputs


@contextmanager
def _beside(folder):
    """Read three files the build takes from its own inputs/auto from the inputs folder instead: the simulated values of
    ability modifiers, the shares of time under conditions and the refreshed boss spells."""
    before = boss_spells.AUTO
    fpl_common.load_ability_mods(str(folder / "ability-modifiers.json"))
    fpl_common.load_conditions(str(folder / "conditions-on-you.json"))
    boss_spells.AUTO = folder / "boss-spells.json"
    boss_spells.clear_cache()
    try:
        yield
    finally:
        boss_spells.AUTO = before
        boss_spells.clear_cache()
        fpl_common.load_ability_mods()
        fpl_common.load_conditions()


def _stride(summary):
    """The unit of a band's seeds in live_encounters.refine."""
    return 2 * len(summary["shapes"]) * le.TRIALS + le.CONFIRM_RUNS


def sampled(pulls, count):
    """`count` of the pulls, evenly spread over the history, or all of them."""
    if not count or count >= len(pulls):
        return pulls
    return [pulls[i * len(pulls) // count] for i in range(count)]


def _from_the_log(weighted, projected, name, finite):
    """Whether each of a band's cases is a recorded pull. qualifying_cases only hands a pull's weight through, so the
    answer can stand in its place."""
    return [own for own, _ in le.qualifying_cases([(p["session"] not in projected, p) for _, p in weighted], name,
                                                  *finite)]


def whole_runs(rotation, installed):
    """{band: dict(pick, runs, pulls)} of the comparison of orders over whole dungeon runs (run_orders), for the bands
    where it started from the installed order. pick is what sets its order apart from that one (order_name), and the
    next build installs it (live_encounters.refine)."""
    picks = carried_runs.whole_run_picks(rotation, installed)
    if not picks:
        return {}
    saved = json.loads(rotation.with_name(carried_runs.RUN_ORDERS).read_text(encoding="utf-8"))["bands"]
    return {name: dict(pick=order_name(pick, installed[name]), runs=saved[name].get("runs"),
                       pulls=saved[name].get("pulls")) for name, pick in picks.items()}


def bands(ch, weighted, installed, auras_on, over_runs, projected=(), sample=None):
    """({band: Band}, {band: what is missing}) from the weighted history, the installed table and whole_runs().
    projected holds the keys of the sessions made up for dungeons without a recording."""
    out, gaps = {}, {}
    justice, armor = le.justice_spell(ch), le.devotion_armor(ch)
    for name in BANDS:
        finite = le.finite_setup(ch, weighted, name)
        cases = le.qualifying_cases(weighted, name, *finite) if finite else []
        if not cases:
            gaps[name] = f"{name}: no complete recorded pull near your level"
            continue
        if name not in installed:
            gaps[name] = f"{name}: no installed order in the rotation table"
            continue
        summary, _, base = finite
        whole, reserve = installed[name]
        order = tuple(n for n in whole if n not in ADDED_LATER)
        if ps.JUSTICE in order and justice:
            cases = le.stunning_cases(cases, justice)
        unknown = [n for n in order if n not in cases[0][1][0].spells]
        if unknown:
            gaps[name] = f"{name}: the installed order holds {', '.join(unknown)}, which the export lacks"
            continue
        own = [c for c, known in zip(cases, _from_the_log(weighted, projected, name, finite), strict=True) if known]
        if not own:
            gaps[name] = f"{name}: only projected pulls near your level, so the recorded ranges are theirs"
        out[name] = Band(name, sampled(cases, sample), (order, reserve), _stride(summary), armor,
                         le.worn_devotion(ch, base), auras_on.get(name), tuple(n for n in whole if n not in order),
                         (over_runs or {}).get(name), own)
    return out, gaps


def installed_seals(table):
    """(the seal before a trash pull, the seal before a boss) of a rotation table: rotation_table.prepull_entry names
    the first only where it is not Seal of Fury, and rotation_data.event_opening gives the second."""
    boss = next((p for p in table.get("profiles") or () if p.get("label") == le.BOSS_BAND), {})
    return table.get("prepull_seal") or ps.FURY, (boss.get("opening") or {}).get("seal")


def load(files, mana_value=None, sample=None, gear=True):
    """The World of these files. mana_value is the threat a point of mana is worth, by default the one the build wrote
    into rotation-comparison.md beside the rotation table. sample limits each band to that many pulls. gear=False leaves
    the items out."""
    for path, what in ((files.export, "character export"), (files.saved, "copy of the saved variables"),
                       (files.history, "dungeon history"), (files.rotation, "rotation table")):
        if not path.is_file():
            raise InputError(f"There is no {what} at {path}")
    installed = le.installed_orders(files.rotation)
    if not installed:
        raise InputError(f"{files.rotation} holds no installed order for any band")
    report = files.rotation.with_name("rotation-comparison.md")
    mana_value = mana_value or talent_history.mana_value(report)
    if not mana_value:
        raise InputError(f"{report} gives no threat per point of mana. Pass it with --mana-value")
    consts = fpl_common.load_constants()
    guid = consts["character"]["guid"]
    table = lua_data.read_table(files.rotation, "FPLRotationData")
    with _beside(files.history.parent):
        ch = le.rt.Character(model_modes.load_inputs(files.export), fpl_sv.load_sv(files.saved), consts)
        sessions = history.planning_sessions(files.history, guid)
        if not sessions:
            raise InputError(f"{files.history} holds no dungeon of this character")
        found, gaps = bands(ch, history.weigh(sessions, ch.char["LEVEL"]), installed,
                            {p.get("label"): p.get("aura") for p in table["profiles"]},
                            whole_runs(files.rotation, installed),
                            {key for key, s in sessions.items() if s.get("projected")}, sample)
        errors = flip_assumptions.proc_errors(ch)
        if not found:
            raise InputError("Nothing to compare. " + ". ".join(gaps.values()))
        items, left = (flip_gear.load(files, sessions, mana_value, partial(sampled, count=sample)) if gear
                       else (None, {}))
    seal, opening = installed_seals(table)
    return World(found, mana_value, flip_assumptions.assumptions(errors), seal, opening, {**gaps, **left}, sample,
                 ch.char["LEVEL"], items)


# Choices


def order_keys(band):
    """The installed (order, reserve) first, then the rivals the build tries (live_encounters.variants), with Hammer of
    Justice at the place it has in the installed order, which tables built before 24 December 2026 can hold."""
    order, reserve = band.key
    spells = band.cases[0][1][0].spells
    if ps.JUSTICE not in order:
        return list(dict.fromkeys(le.variants(order, reserve, spells)))
    bare = tuple(n for n in order if n != ps.JUSTICE)
    place = next((p for p in le.JUSTICE_PLACES if le.with_justice(bare, p) == order), "last")
    return list(dict.fromkeys([band.key, *((le.with_justice(o, place), keep)
                                           for o, keep in le.variants(bare, reserve, spells))]))


def order_name(key, installed):
    """What sets an order apart from the installed one."""
    (order, reserve), (base, kept) = key, installed
    parts = [f"without {n}" for n in base if n not in order]
    for n in (n for n in order if n not in base):
        i = order.index(n)
        parts.append(f"with {n} last" if i == len(order) - 1 else f"with {n} before {order[i + 1]}")
    if set(order) == set(base) and order != base:
        i = next(i for i, (a, b) in enumerate(zip(order, base)) if a != b)
        parts.append(f"{order[i]} before {order[i + 1]}")
    if reserve != kept and ps.GROUND in order:
        parts.append("mana kept for Holy Shield" if reserve else "no mana kept for Holy Shield")
    return ", ".join(parts) or "installed order"


def _place(options, installed):
    return options.index(installed) if installed in options else None


def choices(world):
    """Every Choice the recorded pulls can answer."""
    out = [Choice("aura", (b.name,), f"Aura, {b.name}", AURAS, _place(AURAS, b.aura))
           for b in world.bands.values() if b.armor and b.worn is not None]
    seals = flip_points.Checks.options
    trash = tuple(name for name in world.bands if name != le.BOSS_BAND)
    if trash:
        out.append(Choice("seal", trash, "Seal before a trash pull", seals, _place(seals, world.seal)))
    if le.BOSS_BAND in world.bands:
        out.append(Choice("seal", (le.BOSS_BAND,), "Seal before a boss pull", seals, _place(seals, world.opening)))
    out += [Choice("order", (b.name,), f"Ability order, {b.name}",
                   tuple(order_name(key, b.key) for key in order_keys(b)), 0) for b in world.bands.values()]
    if world.gear:
        names = tuple(name for name in world.bands if name in world.gear.events.bands)
        out += [Choice("gear", names, f"Gear, {s.slot}", (s.worn, s.name), 1, s) for s in world.gear.swaps]
    return out


# The order of a changed pull


class BySize(ps.Priority):
    """Hands each pull to the order that its sheet names, so that live_encounters.measure plays pulls of several sizes
    in one call and each keeps its random rolls. A Priority without an order of its own, so that the simulator wakes it
    as it wakes those."""

    def __init__(self, orders):
        super().__init__(())
        self.orders = orders

    def __call__(self, sim):
        self.orders[sim.setup.values[SIZE]](sim)


def sizes(bands, name, cases, today):
    """For each pull the band whose installed order it plays. A setting that changes its number of enemies gives it the
    order for the new number, as the addon shows it then (RotationProfile.lua). A boss pull keeps the boss order, as in
    the build, and a pull keeps its own where `bands` holds no order for the new number."""
    out = []
    for (_, (_, enc, _)), (_, (_, before, _)) in zip(cases, today, strict=True):
        size = score_tables.count_band(len(enc.mobs))
        moved = name != le.BOSS_BAND and len(enc.mobs) != len(before.mobs) and size in bands
        out.append(size if moved else name)
    return out


def _equipped(cases, played, spells):
    """The cases with the spells of the orders they play. The order for one attacker can hold a stun that the sheets of
    larger pulls lack."""
    return [(w, (replace(sheet, spells={**spells[size], **sheet.spells}, values={**sheet.values, SIZE: size}), enc,
                 start)) for (w, (sheet, enc, start)), size in zip(cases, played, strict=True)]


def _apart(cases, played):
    """{size: all the pulls, of which only those of that size have a weight}. The others stay, because the place of a
    pull in the list sets its random rolls."""
    return {size: [(w if own == size else 0., case) for (w, case), own in zip(cases, played, strict=True)]
            for size in dict.fromkeys(played)}


# Trials


def _between(samples, field, error):
    """The matrix of an error of the difference between each two options, 0 on the diagonal."""
    out = [[0.] * len(samples) for _ in samples]
    for i, a in enumerate(samples):
        for j in range(i):
            out[i][j] = out[j][i] = sampling_errors.difference(a, samples[j], field)[error] or 0.
    return tuple(map(tuple, out))


def _dealt(sample):
    """Each run's share of a sample's damage per second, as sampling_errors.Sample.influence gives that of the net
    threat."""
    seconds = math.fsum(w * r[1] for w, runs in sample.cases for r in runs)
    rate = sample.row()["dps"]
    return [[w * (r[4] - rate * r[1]) / seconds for r in runs] for w, runs in sample.cases]


def measured(rule, arms, seed, mana_value, finish, policy=None):
    """flip_points.Rows of the arms, one (cases, (order, reserve)) per option, on the same pulls and random rolls. A
    comparison near its tie boundary plays more trials (aura_comparison.play). finish(rows) adds effect_se to each.
    policy plays the pulls in place of the arms' orders."""
    cases = arms[0][0]
    size = auras.BLOCK_RUNS if all(enc.healer for _, (_, enc, _) in cases) else BARE_RUNS

    def block(arm, k):
        return le.measure(*arm, mana_value, size, seed + k * len(cases) * size, policy=policy, paired=True)
    with sampling_errors.recording() as recorder:
        sampling_errors.start_band("flip maps")
        rows, blocks = auras.play(arms, block, le.pooled, finish)
        samples = [sampling_errors.pooled_sample([recorder.sample_of(b[i]) for b in blocks]) for i in range(len(arms))]
    picked = rule(rows)
    scored = rows[0]["survival"] is not None
    cost_se = tuple(tuple(0. if a is b or not scored else survival_cost.roll_se(a, b) for b in rows) for a in rows)
    return flip_points.Rows(
        rule, tuple({k: v for k, v in r.items() if k != "paired_costs"} for r in rows), cost_se,
        _between(samples, "value", "se_paired"),
        tuple(map(tuple, flip_points.deviations([s.influence("survival") for s in samples]))) if scored else (),
        tuple(map(tuple, flip_points.deviations([s.influence("value") for s in samples]))) if scored else (),
        tuple(map(tuple, flip_points.deviations([_dealt(s) for s in samples]))) if scored else (),
        _between(samples, "survival", "se_pulls") if scored else (), runs=len(blocks) * size,
        decided=next(i for i, r in enumerate(rows) if r is picked))


def _aura(world, band, cases, counted, played):
    """aura_check's two arms on the changed pulls. What each aura does for the rest of the group is counted on the cases
    of Assumption.effects."""
    policy = None
    if set(played) != {band.name}:
        spells = {size: world.bands[size].cases[0][1][0].spells for size in played}
        cases = _equipped(cases, played, spells)
        policy = BySize({size: replay.policy_for(*world.bands[size].key, spells[size]) for size in spells})
    effects = ((0, True), (band.armor, False))
    read = [auras.arm(counted, band.worn, *effect) for effect in effects]
    arms = [[(w, (sheet, replace(enc, aura_saved=other.aura_saved), start))
             for (w, (sheet, enc, start)), (_, (_, other, _)) in zip(auras.arm(cases, band.worn, *effect), arm)]
            for effect, arm in zip(effects, read)]

    def finish(rows):
        for (armor, ret), arm, row in zip(effects, read, rows, strict=True):
            row["effect_se"] = auras.uncertainty(arm, armor, ret, row, rows[0])
            row["saved"] = (math.fsum(w * auras.saved_on_others(enc, armor) for w, (_, enc, _) in arm)
                            / math.fsum(w for w, _ in arm))
    return measured(le.aura_pick, [(arm, band.key) for arm in arms], band.stride * AURA_SEED, world.mana_value, finish,
                    policy)


def _order(world, band, cases, _counted, _played):
    """The installed order against its rivals on the recorded pulls, with the seed of live_encounters.compare's
    tie-break, which plays those pulls too."""
    def finish(rows):
        for row in rows:
            row["effect_se"] = 0.
    seed = band.stride + le.CONFIRM_RUNS * (ORDER_SEED - 1)
    return measured(le.select, [(cases, key) for key in order_keys(band)], seed, world.mana_value, finish)


def _seal(world, band, cases, _counted, played):
    """One band's part of the seal before the pull, with a check for each order that its pulls play."""
    cases = _equipped(cases, played, {size: world.bands[size].cases[0][1][0].spells for size in played})
    checks = [dict(le.prepull_check(part, world.bands[size].key, world.mana_value, band.stride * SEAL_SEED),
                   pulls=played.count(size)) for size, part in _apart(cases, played).items()]
    return flip_points.Checks(tuple(checks)).pooled()


def _gear(world, band, cases, _counted, played):
    """One band's trials of the worn gear and of every item."""
    today = cases is world.gear.cases(band.name)
    # Events.run leaves out of an order what the first pull of the list can't cast, so all of them get its spells.
    spells = {size: world.gear.cases(size)[0][1][0].spells for size in played}
    sized = {size: _equipped(part, [size] * len(part), spells) for size, part in _apart(cases, played).items()}
    return flip_gear.play(world.gear, band.name, sized, today)


KINDS = {"aura": _aura, "seal": _seal, "order": _order, "gear": _gear}


def can_play(kind, x):
    """Whether a choice has an answer at a setting. An item's value counts what a pull costs the healer, so without a
    healer it has none."""
    return kind != "gear" or x != "none"


def applied(world, kind, name, key, x):
    """A band's cases at a setting of an assumption. An ability order is the installed one for one size of pulls, so
    where that order is the choice the pulls keep the size."""
    cases = world.gear.cases(name) if kind == "gear" else world.bands[name].cases
    if kind == "order" and key == "enemies" and name in NUMBERS:
        return flip_assumptions.enemy_count(cases, x, NUMBERS[name])
    return world.assumption(key).apply(cases, x)


def changed(world, kind, name, key, x):
    """applied(), or None where the setting changes none of the pulls."""
    out = applied(world, kind, name, key, x)
    return None if out == applied(world, kind, name, key, world.assumption(key).today) else out


def play(world, job):
    """The trials of one job: Rows for an aura or an order, one band's part of a seal or of the gear. The gear plays the
    same pulls on the sheets of its own trials, which hold a few more spells (talent_history.Events)."""
    band = world.bands[job.band]
    today = cases = counted = world.gear.cases(job.band) if job.kind == "gear" else band.cases
    if job.assumption:
        cases = applied(world, job.kind, job.band, job.assumption, job.x)
        counted = world.assumption(job.assumption).effects(today, job.x)
    known = [name for name in world.bands if job.kind != "gear" or name in world.gear.events.bands]
    return KINDS[job.kind](world, band, cases, counted, sizes(known, job.band, cases, today))


def joined(choice, parts, today):
    """The result of a choice from its bands' parts at a setting and today."""
    if choice.kind == "gear":
        return flip_gear.joined(choice.swap.name, parts, today)
    return flip_points.Checks(tuple(parts)) if choice.kind == "seal" else parts[0]


def work(world, job):
    """About how long a job takes, for the order in which jobs start: enemy seconds times trials."""
    cases = (changed(world, job.kind, job.band, job.assumption, job.x) if job.assumption
             else world.bands[job.band].cases)
    trials = {"aura": 2 * auras.BLOCK_RUNS, "seal": 2 * le.CHECK_BLOCKS * le.CHECK_RUNS,
              "order": ORDER_BLOCKS * auras.BLOCK_RUNS * len(order_keys(world.bands[job.band])),
              "gear": flip_gear.RUNS * (1 + len(world.gear.swaps)) if world.gear else 0}[job.kind]
    if job.kind == "gear" and not job.assumption:
        trials += 2 * flip_gear.UNIT_RUNS
    if job.x == "none" and job.kind == "aura":
        trials *= BARE_RUNS // auras.BLOCK_RUNS
    seconds = fmean(max((m.party.end if m.party else m.leave or enc.max_seconds) for m in enc.mobs) * len(enc.mobs)
                    for _, (_, enc, _) in cases or world.bands[job.band].cases)
    return trials * seconds * len(world.bands[job.band].cases)
