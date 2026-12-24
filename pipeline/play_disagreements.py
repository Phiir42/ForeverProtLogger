"""Where your casts and the advice disagreed in a finished dungeon run, what each disagreement was worth in the
replay, and how far the evidence supports it.

Each of the log's pulls is replayed with the casts you made (pull_replay, as the after-run report does), each only
when the replay's mana pays for it: a cast short of mana waits for it until your next press on the same timer, and is
skipped if the mana doesn't come by then (pull_sim.afford_casts). A change that spends mana early therefore pays for
it in the replay with the later casts it can no longer afford, as it would in game. While it plays, the installed
advice (switch_thresholds.Auto over RotationData.lua) is asked what it would cast at each moment you cast something
and at each moment your global cooldown sat ready, in the pull's state at that moment: your mana, cooldowns, seal,
Holy Shield's charges and the enemies alive then. Nothing it answers is cast. A disagreement is a
moment where its answer differs from what you did:

  instead   you cast one spell and the advice another
  idle      your global cooldown (or the spell's own cooldown, off it) was ready, you cast nothing for at least your
            own median reaction time and a global cooldown after it, and the advice casts something
  extra     you cast a spell where the advice casts nothing (it keeps the mana)

Disagreements of the same kind, pull size, spell you cast and spell the advice casts form one pattern. Its value is
measured twice with the same dice. On its own pulls: each pull replayed at its recorded opening mana with your casts,
and with every instance of the pattern in that pull changed to the advice's choice and nothing else (a spell the
change puts on cooldown earlier gives its later cast to the spell it replaced). Over the whole run: every pull of the
run replayed in order with the mana difference carried from one pull to the next (run_mana.Chain: each pull opens at
its recorded mana plus what the change left after regeneration and your logged mana changes between pulls; Wisdom
returns inside them; no drinking), once with your casts and once with the pattern changed in each pull where it
occurs, so the mana it spends or keeps reaches the pulls after it. The whole-run
difference decides the pattern; the one on its own pulls is kept beside it. Observed facts come from the log and are
kept apart from both: what you cast, your mana reading, whether you were swinging at an enemy, the enemies alive, and
casts the advice does not choose (Cleanse, Hammer of Justice, blessings) near the moment.

Each pattern gets one of six verdicts, in this order (the thresholds are judgements named where they are defined):

  equivalent              no measure moves past advice_trials.TOLERANCE and twice its trial noise over the run
  simulator error         the replay values a spell in the pattern differently from your log on the same casts by
                          enough to erase the effect, or the replay of these pulls misses the log by more than the
                          effect, or the advice loses to your choice on its own pulls as well as over the run
  better as you played    the advice is level or better on its own pulls but worse over the run: the mana it spends
                          costs the pulls after it more than it gains, with the rest of your casts as you made them
                          (a cast short of mana is skipped, not replaced with a cheaper one)
  missing information     most instances happened where the log cannot say why you did it: you were not swinging at
                          an enemy (moving or out of reach) or you cast a spell the advice does not choose next to it
  likely improvement      the advice wins over the run and on most pulls where the pattern occurs, and none of the
                          above applies
  cannot conclude         anything else, such as too few instances or pulls that disagree

The whole-run figures assume Chris's habit of not drinking; each pattern also gives the drinking a player who tops
every opening up to run_mana.RESERVE would have needed, and the run's file compares your casts with the advice over
the whole run both ways (run_mana.whole_run).

Patterns are ranked by the owner's objective (lowest health, then damage taken, then threat) and the size of the
effect against its tolerance; the report gives the three largest. It also replays every pull with the advice alone
three ways (pressed at once as the after-run report does, pressed after your median reaction, and not before your
first action), so the after-run figures can be read against fairer play.

This module reads nothing from disk: it is given the run's replayable pulls (recorded_encounters.log_rows) and the
installed orders.

disagreement_report.py writes the files and the report and has the command line; `after_run.py --auto` runs it after
each after-run report and adds the run's section to that report.
"""
import datetime as dt
import math
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import advice_trials as at
from pipeline import rotation_cumulative as rc
from pipeline import run_mana as rm
from pipeline import switch_trials as st
from pipeline.live_encounters import LOW_HEALTH, SAVE_SHARE

ps = at.ps
EPS = 1e-6
QUERY_LEAD = 1e-4       # seconds before a recorded cast at which the advice is asked (the state just before it)
CLIP = 0.06             # seconds; a cooldown this close to ready counts as ready when you cast (the simulator's
                        # forced-cast check allows 0.05 s)
IDLE_STEP = 0.25        # seconds between the checks for a ready global cooldown left unused
MEASURES = ("lowest", "taken", "threat")      # the owner's objective, in order
KINDS = ("instead", "idle", "extra")
MIN_INSTANCES = 3       # a likely improvement, and a place in the top three, needs this many instances over at least
                        # MIN_PULLS pulls (a judgement)
MIN_PULLS = 2
AGREE = 2 / 3           # share of a pattern's pulls that must favour the advice for a likely improvement (a judgement)
FLAGGED = 0.5           # share of instances with a reason the log cannot settle that makes it missing information
SPELL_SAMPLE = 5        # log hits a spell needs before its replay-to-log ratio is used (a judgement)
LEVEL_MISS = 2.0        # the replay of the pattern's pulls missing the log by this many times the effect (a judgement)
MISS_SHARE = 0.25       # ... and by this share of the log's total (a judgement: the per-pull threat error of the
MISS_POINTS = 0.15      # replay is 3.5-8.4% in docs/parser-validation.md), or by this many points of lowest health
LOW_MANA = rm.LOW_MANA
TOP = 3                 # ROADMAP.md milestone 1: the three largest
FORMAT = 3              # run files of an earlier format are redone (format 1 forced casts the mana couldn't pay for;
                        # format 2 priced the mana a pattern spends with a bounded carry instead of the whole run)
# The log's damage names and the simulator's damage sources for the same spell.
SOURCES = {"Holy Shield": "holy_shield", "Consecration": "consecration", "Holy Strike": "holy_strike",
           "Seal of Fury": "seal", "Melee": "white", "Retribution Aura": "ret_aura", "Exorcism": "exorcism",
           "Hammer of Wrath": "hammer", "Holy Wrath": "holy_wrath", "Touch of the Grave": "grave"}
JUDGEMENT_PREFIX = "Judgement of"
# The spells whose damage the simulator counts under each source, for naming what a ratio is about.
SOURCE_SPELLS = {"holy_shield": ps.SHIELD, "consecration": ps.GROUND, "holy_strike": ps.STRIKE, "seal": "Seal of Fury",
                 "judgement": ps.JUDGE, "white": "melee swings"}


# ----- asking the advice without casting -----

class _Probe:
    """The pull as the advice reads it, with each cast it makes written down instead of done. A pick's mana is taken
    off the pull's mana until the question ends (Shadow._ask puts it back), so a Judgement off the global cooldown
    leaves the next pick only the mana that would be left after it."""

    def __init__(self, sim):
        self._sim = sim
        self.wanted = []

    def __getattr__(self, name):
        return getattr(self._sim, name)

    def cast(self, name, target=None, forced=False):
        self.wanted.append(name)
        spell = self._sim.spells.get(name)
        if spell is not None and spell.cost > 0:
            self._sim.mana = max(0.0, self._sim.mana - spell.cost)
        return True

    def wait_for_mana(self, price):
        pass

    def wake_at(self, when):
        pass

    def schedule(self, when, kind, arg):
        pass


@dataclass
class Query:
    """What the advice would cast at `t`, in order (the first GCD spell is its choice), with the pull's state."""
    t: float
    wanted: tuple
    gcd_ready: bool
    mana: float
    engaged: int


class Shadow(ps.Priority):
    """A policy that casts nothing and asks `inner` at the given times what it would cast. A Priority with no order of
    its own, so the simulator wakes it as it wakes the orders. A cooldown within CLIP of ready counts as ready, as
    the simulator's check of a recorded cast does."""

    def __init__(self, inner, times):
        super().__init__(())
        self.inner, self.times = inner, sorted(times)
        self.sim = None
        self.probe = _Probe(None)
        self.queries: list[Query] = []
        self.next = 0

    def __call__(self, sim, *, on_choice=None):
        if sim is not self.sim:
            self.sim, self.probe = sim, _Probe(sim)
            for t in self.times:
                sim.wake_at(t)
        while self.next < len(self.times) and self.times[self.next] < sim.now - EPS:
            self.next += 1
        if self.next >= len(self.times) or abs(self.times[self.next] - sim.now) > EPS:
            return
        self.next += 1
        self.queries.append(self._ask(sim))

    def _ask(self, sim):
        now = sim.now
        saved_gcd, saved_ready, saved_mana = sim.gcd_ready, dict(sim.ready), sim.mana
        if now < sim.gcd_ready <= now + CLIP:
            sim.gcd_ready = now
        for family, ready in saved_ready.items():
            if now < ready <= now + CLIP:
                sim.ready[family] = now
        self.probe.wanted = []
        try:
            self.inner(self.probe)
        finally:
            sim.gcd_ready, sim.ready, sim.mana = saved_gcd, saved_ready, saved_mana
        return Query(now, tuple(self.probe.wanted), saved_gcd <= now + CLIP, sim.mana, sim.engaged)


def advice_policy(orders, case):
    return st.Auto(at.policies_for(orders, case.setup, case.encounter), LOW_HEALTH, SAVE_SHARE)


# ----- the recorded casts -----

@dataclass
class Timing:
    """Global cooldown and cooldown facts of the pull's spells."""
    spells: dict
    scale: float
    seal_seconds: float = 30.0

    def gcd(self, name):
        spell = self.spells.get(name)
        return spell.global_cooldown(name, self.scale) if spell is not None and spell.gcd else 0.0

    def family(self, name):
        spell = self.spells.get(name)
        return (spell.family or name) if spell is not None else name

    def cooldown(self, name):
        spell = self.spells.get(name)
        return spell.cooldown if spell is not None else 0.0

    def chosen(self, name):
        """Whether the advice chooses this spell (pull_replay.MODELED and Consecration's ranks): the others are cast
        at their recorded times under the advice too."""
        spell = self.spells.get(name)
        return spell is not None and (name in ps_modeled() or (spell.family or name) == ps.GROUND)


def ps_modeled():
    from pipeline import pull_replay
    return pull_replay.MODELED


def timing(case):
    return Timing(case.setup.spells, ps.gcd_scale(case.setup.char), case.setup.seal_seconds)


def first_gcd(wanted, tm):
    return next((n for n in wanted if tm.gcd(n) > 0), None)


def first_off_gcd(wanted, tm):
    return next((n for n in wanted if tm.gcd(n) == 0), None)


def query_times(case, tm, reaction):
    """The moments the advice is asked: just before each recorded cast, and every IDLE_STEP seconds through the
    pull for unused global cooldowns."""
    length = case.encounter.max_seconds
    times = {round(max(0.0, c[0] - QUERY_LEAD), 6) for c in case.casts if c[0] > QUERY_LEAD}
    steps = int(length / IDLE_STEP)
    times |= {round(k * IDLE_STEP + reaction, 6) for k in range(steps) if k * IDLE_STEP + reaction < length}
    return sorted(times)


def shadow_queries(case, policy, tm, reaction):
    """[Query] from one run of your recorded casts (the case's seed, the casts the mana pays for) with the advice
    asked along the way."""
    shadow = Shadow(policy, query_times(case, tm, reaction))
    casts = ps.afford_casts(case.casts, case.setup, case.encounter.max_seconds)
    ps.Pull(case.setup, case.encounter, case.start, shadow, casts, case.seed).run()
    return shadow.queries


# ----- finding disagreements -----

@dataclass
class Instance:
    """One disagreement in one pull: the kind, your spell (None when you cast nothing), the advice's spell (None when
    it casts nothing), the second, and the log's facts at that moment."""
    kind: str
    yours: str | None
    advice: str | None
    t: float
    cast_index: int | None = None
    facts: dict = field(default_factory=dict)


def _query_at(queries, t):
    """The query made just before second t."""
    target = round(max(0.0, t - QUERY_LEAD), 6)
    return next((q for q in queries if abs(q.t - target) < 1e-5), None)


def cast_disagreements(case, queries, tm):
    """Instances where you cast a spell on the global cooldown and the advice, asked in the same state, casts
    another or none."""
    out = []
    for k, (t, name, _target) in enumerate(case.casts):
        if tm.gcd(name) <= 0 or not tm.chosen(name):
            continue
        q = _query_at(queries, t)
        if q is None or not q.gcd_ready:
            continue
        pick = first_gcd(q.wanted, tm)
        if pick is not None and tm.family(pick) == tm.family(name):
            continue
        if pick is not None and (tm.spells[pick].cast_time > 0 or tm.spells[name].cast_time > 0):
            continue
        out.append(Instance("extra" if pick is None else "instead", name, pick, t, cast_index=k))
    return out


def idle_disagreements(case, queries, tm, reaction):
    """Instances where a cooldown sat ready and unused. On the global cooldown: it had been ready for at least your
    reaction time, the advice casts a spell, and your next spell on it came at least that spell's global cooldown
    later, so inserting it moves nothing of yours. Off the global cooldown (Judgement): the advice casts it and your
    own next cast of it came more than your reaction time later."""
    gcd_casts = sorted((t, t + tm.gcd(name)) for t, name, _ in case.casts if tm.gcd(name) > 0)
    out: list[Instance] = []
    free_from, off_free = 0.0, dict[str, float]()
    for q in queries:
        if q.engaged <= 0:
            continue
        pick = first_gcd(q.wanted, tm)
        if pick is not None and q.gcd_ready and q.t >= free_from and _gcd_idle(gcd_casts, q.t, tm.gcd(pick), reaction):
            out.append(Instance("idle", None, pick, q.t))
            free_from = q.t + tm.gcd(pick)
        off = first_off_gcd(q.wanted, tm)
        if off is None or not tm.chosen(off) or q.t < off_free.get(tm.family(off), 0.0):
            continue
        own = next((t for t, name, _ in case.casts if tm.family(name) == tm.family(off) and t > q.t - EPS), math.inf)
        if own - q.t > reaction:
            out.append(Instance("idle", None, off, q.t))
            off_free[tm.family(off)] = q.t + max(tm.cooldown(off), reaction)
    return out


def _gcd_idle(gcd_casts, t, gcd, reaction):
    """Whether second t is at least `reaction` past the end of your last global cooldown and `gcd` before your next
    cast on it. gcd_casts holds (cast, end of its global cooldown) in time order."""
    ready = max((end for start, end in gcd_casts if start <= t + EPS), default=0.0)
    nxt = next((start for start, _ in gcd_casts if start > t + EPS), math.inf)
    return t - ready >= reaction - EPS and nxt - t >= gcd - EPS


# ----- what the log says at each moment -----

def log_facts(case, t, setup):
    """Observed facts at second t of the pull, from the log alone."""
    trace = case.trace
    speed = setup.char.get("SPEED") or 2.5
    targets = trace.get("targets", {})
    alive = [g for g, x in targets.items() if x.get("first") is not None and x["first"] <= t <= _gone(x)]
    deaths = [targets[g]["death"] for g in alive if targets[g].get("death") is not None]
    tm = timing(case)
    return dict(mana=_mana_at(trace, t),
                swinging=any(t - speed - 0.5 <= e["t"] <= t + speed + 0.5 for e in trace.get("melee", ())),
                alive=len(alive), attacking=len({e["target"] for e in trace.get("incoming", ())
                                                 if t - 3.0 <= e["t"] <= t + 0.5}),
                utility=sorted({name for c_t, name, _ in case.casts if abs(c_t - t) <= 1.5 and not tm.chosen(name)}),
                enemy_left=round(max(deaths) - t, 1) if deaths else None)


def _gone(target):
    return target["death"] if target.get("death") is not None else (target.get("last") or 0.0)


def _mana_at(trace, t):
    """Your mana share at the last reading at or before second t (the first reading before any), or None."""
    readings = [r for r in trace.get("mana_readings", ()) if r.get("mana") is not None and r.get("mana_max")]
    if not readings:
        return None
    before = [r for r in readings if r["t"] <= t]
    r = before[-1] if before else readings[0]
    return round(r["mana"] / r["mana_max"], 3)


def flags(instance):
    """Reasons in the log at this moment that the replay cannot weigh: you were not in melee range (no swing of
    yours near it) or you cast something the advice doesn't choose (a utility cast). Mana is judged for the whole
    pattern in `verdict`, from the replay's mana and the run's later openings."""
    f = instance.facts
    out = []
    if instance.kind == "idle" and not f.get("swinging"):
        out.append("not swinging")
    if f.get("utility"):
        out.append("other cast")
    return out


# ----- applying a pattern to the recorded casts -----

def apply(casts, instances, tm, length):
    """The recorded casts with every instance changed to the advice's choice, in time order:

      instead  the advice's spell goes in at that moment and yours and everything after it on the global cooldown
               moves later by its global cooldown, until a gap in your casts takes up the delay; a later cast of the
               advice's spell that this puts on cooldown goes (the two swapped places)
      idle     the advice's spell goes into the unused moment, and a later cast of it that this puts on cooldown
               goes (you cast it earlier instead); so does your own next cast of a seal that this keeps up
      extra    your spell goes, leaving its global cooldown unused

    A later cast that a change puts on cooldown moves to its ready time (pushing the casts after it the same way).
    Casts that were already outside the simulator's timing in the recording are kept as they were, so the change
    alone separates the two replays. Casts pushed past the end of the pull go."""
    return apply_counted(casts, instances, tm, length)[0]


def apply_counted(casts, instances, tm, length):
    """(apply's casts, [instances that took effect]). An instance takes no effect when an earlier one of the same
    pattern already removed the cast it replaces, when its spell is dropped because the earlier one put it on
    cooldown, or when it asks for the seal an earlier one already put up: the advice was asked in the recording, which
    never has that seal, so it asks again at every global cooldown. Only those that take effect count toward the
    pattern."""
    marks = _legal_marks(casts, tm)
    out = [[t, name, target, not marks[i], i] for i, (t, name, target) in enumerate(casts)]
    tried: list[tuple[Instance, tuple[str, int] | None]] = []
    for k, inst in enumerate(sorted(instances, key=lambda i: i.t)):
        mark = ("advice", k)
        at = next((c[0] for c in out if c[4] == inst.cast_index), inst.t) if inst.kind == "instead" else inst.t
        if _seal_already_up(out, inst.advice, at, tm):
            continue
        if inst.kind == "extra":
            if any(c[4] == inst.cast_index for c in out):
                out = [c for c in out if c[4] != inst.cast_index]
                tried.append((inst, None))
            continue
        if inst.kind == "idle":
            out.append([inst.t, inst.advice, None, False, mark])
        else:
            at_cast = next((c for c in out if c[4] == inst.cast_index), None)
            if at_cast is None:
                continue
            out.append([at_cast[0], inst.advice, None, False, mark])
            at_cast[0] += QUERY_LEAD     # yours now follows the advice's spell
        tried.append((inst, mark))
        out = _push(sorted(out, key=lambda c: c[0]), tm, length, tm.family(inst.advice))
        out = _without_late_seal(out, mark, tm)
    present = {c[4] for c in out}
    return [tuple(c[:3]) for c in out], [inst for inst, mark in tried if mark is None or mark in present]


def _seal_already_up(casts, seal, t, tm):
    """Whether `seal`, asked for at second t, was put up by an earlier instance and still holds: the last seal in
    `casts` (apply_counted's, in time order) before t is the same one, added by the edit, less than its duration ago.
    A Judgement leaves the seal up. False when `seal` is another spell or None."""
    if seal not in ps.SEALS:
        return False
    last = next((c for c in reversed(casts) if c[0] <= t + EPS and c[1].startswith("Seal of ")), None)
    return (last is not None and last[1] == seal and isinstance(last[4], tuple)
            and t < last[0] + tm.seal_seconds - EPS)


def _without_late_seal(casts, mark, tm):
    """casts without your own next seal when it is the seal that the change `mark` put up and that still holds: you
    cast it earlier instead. The seal then ends that much earlier than in the recording."""
    added = next((c for c in casts if c[4] == mark), None)
    if added is None or added[1] not in ps.SEALS:
        return casts
    late = next((c for c in casts if c[0] > added[0] and c[1].startswith("Seal of ")), None)
    if late is None or late[1] != added[1] or late[0] >= added[0] + tm.seal_seconds - EPS:
        return casts
    return [c for c in casts if c is not late]


def _legal_marks(casts, tm):
    """For each recorded cast, whether it respects its family's cooldown and the global cooldown (within CLIP)
    given the casts before it."""
    ready: dict[str, float] = {}
    gcd_ready, out = -math.inf, []
    for t, name, _ in casts:
        fam, gcd = tm.family(name), tm.gcd(name)
        ok = ready.get(fam, -math.inf) <= t + CLIP and not (gcd and gcd_ready > t + CLIP)
        out.append(ok)
        if tm.cooldown(name):
            ready[fam] = t + tm.cooldown(name)
        if gcd:
            gcd_ready = t + gcd
    return out


def _push(casts, tm, length, drop):
    """casts ([t, name, target, kept, id] in time order) with each cast moved to the first moment its family's
    cooldown and, on the global cooldown, the global cooldown allow; a cast of family `drop` that is on cooldown
    goes instead. Kept casts stay where they are."""
    ready: dict[str, float] = {}
    gcd_ready, out = -math.inf, []
    for c in casts:
        t, name = c[0], c[1]
        fam, gcd = tm.family(name), tm.gcd(name)
        if not c[3]:
            on_cooldown = ready.get(fam, -math.inf) > t + CLIP
            if on_cooldown and fam == drop:
                drop = None
                continue
            t = max(t, ready.get(fam, -math.inf) if on_cooldown else t, gcd_ready if gcd and gcd_ready > t + CLIP
                    else t)
            if t > length:
                continue
        out.append([t, name, c[2], c[3], c[4]])
        if tm.cooldown(name):
            ready[fam] = t + tm.cooldown(name)
        if gcd:
            gcd_ready = t + gcd
    return sorted(out, key=lambda c: c[0])


# ----- replaying -----

def _totals(results, max_hp):
    m = st.measures(results, max_hp)
    sources: Counter = Counter()
    for r in results:
        sources.update(r.threat_by_source)
    n = len(results)
    return dict(lowest=m["lowest"], taken=m["taken"], threat=m["threat"], dealt=m["dealt"], mana_end=m["mana_end"],
                by_source={k: v / n for k, v in sources.items() if v},
                runs=[dict(lowest=(max(0.0, r.health_min) / max_hp) if r.health_min is not None else None,
                           taken=r.taken["melee"] + r.taken["other"], threat=r.threat, mana_end=r.mana_end)
                      for r in results],
                issues=sum(len(r.issues) for r in results) / n,
                skipped=sum(1 for r in results for i in r.issues if i[2].startswith("skipped")) / n,
                delayed=sum(1 for r in results for i in r.issues if i[2].startswith("delayed")) / n)


def replay(case, casts=None, policy=None):
    """(totals, results) of the case's trials with `casts` (your recorded casts by default), each cast only when
    the replay's mana pays for it (pull_sim.afford_casts): skipped and delayed count those it couldn't, per trial."""
    if casts is None:
        casts = case.casts
    results = ps.simulate(case.setup, case.encounter, case.start, policy, casts=casts, runs=case.runs, seed=case.seed,
                          afford=True)
    return _totals(results, case.setup.char["HP"]), results


class NotBefore(ps.Priority):
    """Plays `inner` from second `t0` on: a player who cannot act before the moment of their own first action
    (pulling, walking in). A Priority with no order of its own, as switch_thresholds.Switch."""

    def __init__(self, inner, t0):
        super().__init__(())
        self.inner, self.t0, self.woke = inner, t0, None

    def __call__(self, sim, *, on_choice=None):
        if sim.now + EPS < self.t0:
            if self.woke is not sim:
                self.woke = sim
                sim.wake_at(self.t0)
            return
        self.inner(sim)


def engaged(case):
    """Whether you did anything in the pull or anything hit you: some pulls in the history are an enemy that never
    reached you (a 5 s window with no swing, cast or hit)."""
    trace = case.trace
    return bool(case.casts or trace.get("melee") or trace.get("incoming"))


def first_action(case):
    times = [c[0] for c in case.casts] + [e["t"] for e in case.trace.get("melee", ())]
    return min(times) if times else 0.0


def advice_ways(case, orders, reaction):
    """The pull with the advice alone, three ways: at once, after your reaction, and not before your first action."""
    fixed = case.unmodeled_casts(case.setup.spells)
    instant, _ = replay(case, fixed, advice_policy(orders, case))
    delayed, _ = replay(case, fixed, at.Delayed(advice_policy(orders, case), reaction))
    later, _ = replay(case, fixed, NotBefore(at.Delayed(advice_policy(orders, case), reaction), first_action(case)))
    keep = ("lowest", "taken", "threat", "mana_end")
    return {name: {k: way[k] for k in keep} for name, way in
            (("instant", instant), ("delayed", delayed), ("from first action", later))}


# ----- one pull -----

def observed(case):
    """The log's values of the pull, as holdout_trials.log_row_for reads them, and its damage by simulator source."""
    from pipeline import replay_validation
    obs = replay_validation.observed(case.trace, case.setup)
    return dict(threat=replay_validation.observed_threat(obs, case.setup, include_other=True),
                taken=obs["melee"] + obs["other"], lowest=case.low, blocks=obs["blocks"],
                swings=obs["swings"], damage={k: v for k, v in obs["damage"].items() if v})


def simulated_damage(results):
    total: Counter = Counter()
    for r in results:
        total.update(r.damage_by_source)
    n = len(results)
    return {k: v / n for k, v in total.items() if v}, sum(r.counts["block"] for r in results) / n


def _diff(new, base):
    out = {}
    for k in ("taken", "threat", "dealt", "mana_end"):
        out[k] = new[k] - base[k]
    out["lowest"] = None if new["lowest"] is None or base["lowest"] is None else new["lowest"] - base["lowest"]
    return out


def _run_diffs(new, base):
    """Per-trial differences (same seed) of lowest, taken, threat and mana at the end."""
    out = []
    for a, b in zip(new["runs"], base["runs"]):
        out.append({k: (None if a[k] is None or b[k] is None else a[k] - b[k]) for k in a})
    return out


def pattern_effects(case, instances, tm, base):
    """[(key, record, casts)] for each pattern in one pull: the pull's casts with only that pattern changed, replayed
    with the same dice as `base`, and those casts."""
    groups = defaultdict(list)
    for inst in instances:
        groups[(inst.kind, inst.yours, inst.advice)].append(inst)
    out = []
    for key, group in sorted(groups.items(), key=lambda kv: tuple(str(x) for x in kv[0])):
        edited, group = apply_counted(case.casts, group, tm, case.encounter.max_seconds)
        if not group:
            continue
        new, _ = replay(case, edited)
        out.append((key, dict(n=len(group), effect=_diff(new, base), trials=_run_diffs(new, base),
                              by_source={s: new["by_source"].get(s, 0.0) - base["by_source"].get(s, 0.0)
                                         for s in set(new["by_source"]) | set(base["by_source"])},
                              skipped=new["skipped"] - base["skipped"], delayed=new["delayed"] - base["delayed"],
                              instances=[dict(t=round(i.t, 2), **i.facts) for i in group]), edited))
    return out


def analyse_pull(case, orders, band, reaction):
    """(record, {pattern key: edited casts}) of one replayed pull: the record holds identity, log values, your casts'
    replay, the advice three ways and each pattern's effect at the pull's recorded opening mana."""
    tm = timing(case)
    base, results = replay(case)
    log = observed(case)
    damage, blocks = simulated_damage(results)
    mana = log_facts(case, 0.0, case.setup)["mana"]
    record = dict(**case.identity(), band=band, mobs=len(case.encounter.mobs), seconds=round(case.trace["length"], 1),
                  engaged=engaged(case), mana_start=mana, mana_max=case.setup.char.get("MANA"),
                  log_values={k: log[k] for k in ("threat", "taken", "lowest")},
                  replay={k: base[k] for k in ("threat", "taken", "lowest", "mana_end", "skipped", "delayed")},
                  damage=dict(log=log["damage"], replay=damage), blocks=dict(log=log["blocks"], replay=blocks),
                  casts=dict(Counter(name for _, name, _ in case.casts)), patterns={},
                  advice=advice_ways(case, orders, reaction))
    edits: dict[str, list] = {}
    if not record["engaged"]:
        return record, edits
    queries = shadow_queries(case, advice_policy(orders, case), tm, reaction)
    instances = cast_disagreements(case, queries, tm) + idle_disagreements(case, queries, tm, reaction)
    for inst in instances:
        inst.facts = log_facts(case, inst.t, case.setup)
    for key, effect, edited in pattern_effects(case, instances, tm, base):
        name = "|".join(str(k) for k in key)
        record["patterns"][name] = dict(effect, base={k: base[k] for k in MEASURES})
        edits[name] = edited
    return record, edits


# ----- one run -----

def run_reaction(cases):
    """Your median reaction over the run's pulls (advice_trials.reaction per pull), 0 when no pull gives one."""
    waits = [w for w in (at.reaction(c.casts, c.setup) for c in cases) if w is not None]
    return statistics.median(waits) if waits else 0.0


def collect_cases(template, log, zone, sessions, runs):
    """The run's replayable pulls (recorded_encounters.log_rows) with their bands from the dungeon history."""
    from pipeline import recorded_encounters as lsr
    cases: list = []
    lsr.log_rows(template, log, {zone}, sessions, runs, row_for=cases.append)
    rows = {r["start"]: r for s in sessions.values() for r in s.get("rows", []) if r.get("zone") == zone}
    return [(c, rc.band_of(rows[c.when]) if c.when in rows else st.band_of_count(len(c.encounter.mobs)))
            for c in sorted(cases, key=lambda c: c.when)]


def analyse_run(cases, orders, zone, session, level, changes=()):
    """The run's file: every pull's record, the spell checks, the patterns with their verdicts priced over the whole
    run with your mana carried (run_mana.Chain; changes: carried_runs.own_mana of the run's log), the carry against
    the log's opening mana, and your casts against the advice over the whole run with and without drinking."""
    reaction = run_reaction([c for c, _ in cases])
    analysed = [analyse_pull(c, orders, band, reaction) for c, band in cases]
    pulls = [record for record, _ in analysed]
    ratios = spell_ratios(pulls)
    plain = [c for c, _ in cases]
    chain = rm.Chain(plain, rm.links(plain, changes))
    base = chain.play()
    patterns = summarise(pulls, ratios, run_effects(chain, base, cases, analysed))
    whole = rm.whole_run(chain, lambda way: way_policies(plain, orders, reaction, way), base)
    return dict(format=FORMAT, zone=zone, session=session, level=level, reaction=round(reaction, 3),
                written=dt.datetime.now().isoformat(timespec="seconds"), pulls=pulls, spell_ratios=ratios,
                block_ratio=block_ratio(pulls), patterns=patterns,
                carry_check=rm.check(chain.play(absolute=True), chain), whole_run=rm.whole_run_summary(whole))


def run_effects(chain, base, cases, analysed):
    """{(band, pattern key): run_mana.effect} of each pattern: the whole run replayed with your mana carried and the
    pattern's edited casts in each pull where it occurs, against the run with your casts, on the same dice."""
    edits: defaultdict[tuple, dict[int, list]] = defaultdict(dict)
    for i, ((_, band), (_, pull_edits)) in enumerate(zip(cases, analysed)):
        for key, casts in pull_edits.items():
            edits[(band, key)][i] = casts
    return {name: rm.effect(chain.play(casts=by_pull, base=base, anchor=base), base, chain.cases, set(by_pull),
                            chain.first)
            for name, by_pull in edits.items()}


def way_policies(cases, orders, reaction, way):
    """{position: policy} of an advice way of run_mana.WAYS on the pulls where you did something: the advice after
    your reaction, or also not before your first action in the pull."""
    out = {}
    for i, case in enumerate(cases):
        if not engaged(case):
            continue
        policy = at.Delayed(advice_policy(orders, case), reaction)
        out[i] = NotBefore(policy, first_action(case)) if way == rm.WAYS[2] else policy
    return out


def spell_ratios(pulls):
    """{source: {log, replay, ratio}} over the run's engaged pulls: damage of each source in your casts' replay over
    the log's, for sources with SPELL_SAMPLE or more log hits worth of damage in at least SPELL_SAMPLE pulls."""
    log: Counter = Counter()
    sim: Counter = Counter()
    seen: Counter = Counter()
    for p in pulls:
        if not p["engaged"]:
            continue
        log.update(p["damage"]["log"])
        sim.update(p["damage"]["replay"])
        seen.update(k for k, v in p["damage"]["log"].items() if v)
    return {s: dict(log=round(log[s]), replay=round(sim[s]), ratio=round(sim[s] / log[s], 3))
            for s in sorted(log) if log[s] > 0 and seen[s] >= SPELL_SAMPLE}


def block_ratio(pulls):
    log = sum(p["blocks"]["log"] for p in pulls if p["engaged"])
    sim = sum(p["blocks"]["replay"] for p in pulls if p["engaged"])
    return dict(log=log, replay=round(sim, 1), ratio=round(sim / log, 3) if log else None)


# ----- patterns over the run -----

def _tolerance(measure, base):
    """The smallest effect that counts, as advice_trials.TOLERANCE: points of health, or a share of the pulls' total."""
    return at.TOLERANCE[measure] if measure == "lowest" else at.TOLERANCE[measure] * max(abs(base), 1.0)


def _noise(entries, measure):
    """Two standard errors of the pattern's summed (lowest: mean) effect from the trials' paired differences."""
    per_trial = defaultdict(list)
    for e in entries:
        for j, d in enumerate(e["trials"]):
            if d.get(measure) is not None:
                per_trial[j].append(d[measure])
    sums = [statistics.fmean(v) if measure == "lowest" else sum(v) for v in per_trial.values() if v]
    return 2 * statistics.stdev(sums) / math.sqrt(len(sums)) if len(sums) > 1 else math.inf


def _effects(entries, pulls_of):
    """Summed effects of one pattern (lowest: the mean over pulls with a reading), its pulls' totals in your casts'
    replay and in the log."""
    eff: dict[str, float] = defaultdict(float)
    base: dict[str, float] = defaultdict(float)
    log: dict[str, float] = defaultdict(float)
    lows, log_lows, base_lows = [], [], []
    for e in entries:
        p = pulls_of[e["pull"]]
        for m in ("taken", "threat", "dealt", "mana_end"):
            eff[m] += e["effect"][m]
        for m in ("taken", "threat"):
            base[m] += p["replay"][m]
            log[m] += p["log_values"][m] or 0.0
        if e["effect"]["lowest"] is not None:
            lows.append(e["effect"]["lowest"])
            if p["log_values"]["lowest"] is not None and p["replay"]["lowest"] is not None:
                log_lows.append(p["log_values"]["lowest"])
                base_lows.append(p["replay"]["lowest"])
    eff["lowest"] = statistics.fmean(lows) if lows else 0.0
    miss = dict(taken=abs(base["taken"] - log["taken"]), threat=abs(base["threat"] - log["threat"]),
                lowest=statistics.fmean(abs(a - b) for a, b in zip(base_lows, log_lows)) if log_lows else None)
    return dict(eff), dict(base), dict(miss, totals=dict(log))


def corrected_threat(entries, ratios):
    """The pattern's threat effect with each source's change scaled by the log's damage over the replay's on the
    run's own casts: what the change would be worth if the simulator valued each spell as the log shows."""
    total = 0.0
    for e in entries:
        for source, change in e["by_source"].items():
            r = ratios.get(source, {}).get("ratio")
            total += change / r if r else change
    return total


def deciding(eff, base, noise):
    """(measure, effect) of the first measure in the owner's order whose effect passes its tolerance and twice the
    trial noise, positive when the advice did better; None when none does."""
    for m in MEASURES:
        if eff.get(m) is None:
            continue
        value = eff[m] if m != "taken" else -eff[m]
        if abs(eff[m]) >= _tolerance(m, base.get(m) or 0.0) and abs(eff[m]) > (math.inf if noise.get(m) is None
                                                                               else noise[m]):
            return m, value
    return None


def summarise(pulls, ratios, runs=None):
    """[pattern] over the run with effects, noise, evidence and verdict, most consequential first. runs: {(band,
    pattern key): run_mana.effect}, the pattern over the whole run with your mana carried, which decides it where
    given; the effect on its own pulls at their recorded opening mana is kept beside it."""
    runs = runs or {}
    pulls_of = {p["index"]: p for p in pulls}
    run_base = {m: sum(p["replay"][m] for p in pulls if p["engaged"]) for m in ("taken", "threat")}
    grouped = defaultdict(list)
    for p in pulls:
        for key, rec in p.get("patterns", {}).items():
            grouped[(p["band"], key)].append(dict(rec, pull=p["index"]))
    out = []
    for (band, key), entries in grouped.items():
        kind, yours, advice = (None if x == "None" else x for x in key.split("|"))
        eff, base, miss = _effects(entries, pulls_of)
        log_total = miss.pop("totals")
        noise = {m: _noise(entries, m) for m in MEASURES}
        run = runs.get((band, key))
        item = dict(band=band, kind=kind, yours=yours, advice=advice, pulls=len(entries),
                    instances=sum(e["n"] for e in entries), effect={k: round(v, 4) for k, v in eff.items()},
                    base={k: round(v, 1) for k, v in base.items()}, noise={k: round(v, 4) for k, v in noise.items()},
                    log_miss=miss, log_total=log_total, corrected_threat=round(corrected_threat(entries, ratios), 1),
                    run=run, skipped=round(sum(e.get("skipped", 0.0) for e in entries), 2),
                    delayed=round(sum(e.get("delayed", 0.0) for e in entries), 2),
                    examples=_examples(entries, pulls_of))
        item["pull_decided"] = deciding(eff, base, noise)
        if run is not None:
            item["decided"] = deciding(run["effect"], run["base"], run["noise"])
            item["corrected_threat"] = round(corrected_threat([run], ratios), 1)
        else:
            item["decided"] = item["pull_decided"]
        item["agree"] = _agreement(entries, item["decided"])
        item["flagged"] = _flagged(entries, item)
        item["verdict"], item["why"] = verdict(item, ratios)
        item["weight"] = weight(item, run_base)
        out.append(item)
    return sorted(out, key=consequence)


def _examples(entries, pulls_of):
    """The pull where the pattern did the most for the advice on threat, with its moments."""
    best = max(entries, key=lambda e: e["effect"]["threat"] - e["effect"]["taken"])
    p = pulls_of[best["pull"]]
    return dict(pull=p["index"], start=p["start"], seconds=p["seconds"], mobs=p["mobs"],
                effect={k: (round(v, 4) if v is not None else None) for k, v in best["effect"].items()},
                instances=best["instances"][:6])


def _agreement(entries, decided):
    """Share of the pattern's pulls with a reading whose own effect on the deciding measure favours the advice; a
    pull the change leaves unchanged counts as not favouring it."""
    if decided is None:
        return None
    m = decided[0]
    signs = [e["effect"][m] for e in entries if e["effect"][m] is not None]
    if not signs:
        return None
    good = sum((s < 0) if m == "taken" else (s > 0) for s in signs)
    return round(good / len(signs), 3)


def _flagged(entries, item):
    """{reason: instances} and their share of all instances, for reasons the log cannot settle."""
    reasons: Counter = Counter()
    flagged = 0
    for e in entries:
        for inst in e["instances"]:
            inst_flags = flags(Instance(item["kind"], item["yours"], item["advice"], inst["t"], facts=inst))
            reasons.update(inst_flags)
            flagged += bool(inst_flags)
    return dict(reasons=dict(reasons), share=round(flagged / max(1, item["instances"]), 3))


BETTER_YOURS = "better as you played"


def measured(item):
    """(effect, base) that decide the pattern: over the whole run with your mana carried when the item has it, else
    on its own pulls."""
    run = item.get("run")
    return (run["effect"], run["base"]) if run else (item["effect"], item["base"])


def verdict(item, ratios):
    """(verdict, reason) for one pattern, in the order of the module docstring."""
    decided = item["decided"]
    run = item.get("run")
    where = "over the whole run with your mana carried" if run else "on its pulls"
    if decided is None:
        return "equivalent", f"no measure moves past its tolerance and twice the trial noise {where}"
    measure, value = decided
    eff, base = measured(item)
    if measure == "threat":
        corrected = item["corrected_threat"]
        if abs(corrected) < _tolerance("threat", base["threat"]) or corrected * eff["threat"] < 0:
            return "simulator error", ("valued as your log values each spell on the same casts, the threat change "
                                       f"is {corrected:+.0f} instead of {eff['threat']:+.0f}")
    if _misses(item, measure):
        return "simulator error", (f"the replay of your casts in these pulls misses the log's {measure} by "
                                   f"{_amount(measure, item['log_miss'][measure])}, more than {LEVEL_MISS:g} times "
                                   "the effect")
    if value < 0:
        pull = item.get("pull_decided")
        if run and (pull is None or pull[1] > 0):
            return BETTER_YOURS, (f"the advice is {'level' if pull is None else 'better'} on the {item['pulls']} "
                                  f"pulls where it differs, but carried through the run its {_measure_name(measure)} "
                                  f"is {_amount(measure, abs(eff[measure]))} worse: what it spends there leaves "
                                  f"{run['later']} later pulls with other mana, and {eff.get('skipped') or 0:+.0f} "
                                  "of your casts go unpaid (your other casts replay as recorded; in game you might "
                                  "cast something cheaper instead)")
        return "simulator error", "the advice loses to your choice in its own replay"
    if item["flagged"]["share"] >= FLAGGED:
        reasons = ", ".join(f"{k} {v}" for k, v in sorted(item["flagged"]["reasons"].items()))
        return "missing information", (f"{item['flagged']['share']:.0%} of the instances have a reason the log "
                                       f"cannot settle ({reasons})")
    if item["instances"] >= MIN_INSTANCES and item["pulls"] >= MIN_PULLS and (item["agree"] or 0) >= AGREE:
        return "likely improvement", (f"the advice does better {where}, and on {item['agree']:.0%} of the "
                                      f"{item['pulls']} pulls where it differs")
    return "cannot conclude", (f"{item['instances']} instances in {item['pulls']} pulls, the advice better on "
                               f"{(item['agree'] or 0):.0%} of them")


def _measure_name(measure):
    return {"lowest": "lowest health", "taken": "damage taken"}.get(measure, measure)


def _misses(item, measure):
    """Whether the replay of your casts misses the log on the pattern's pulls by more than MISS_SHARE of the log's
    total (MISS_POINTS of health for lowest) and by more than LEVEL_MISS times the pattern's effect on those pulls.
    Both sides are on the pattern's own pulls, the only ones where the log can be set against the change, even when
    the whole run decides the verdict."""
    miss = item["log_miss"].get(measure)
    if miss is None or miss <= LEVEL_MISS * abs(item["effect"][measure]):
        return False
    if measure == "lowest":
        return miss > MISS_POINTS
    return miss > MISS_SHARE * max(item["log_total"].get(measure, 0.0), 1.0)


def _amount(measure, value):
    return f"{100 * value:.0f} pts" if measure == "lowest" else f"{value:,.0f}"


def weight(item, run_base):
    """(tier, size) of a pattern for the run: the first measure in the owner's order whose effect passes its
    tolerance against the whole run's total (tier 0 lowest health, 1 damage taken, 2 threat, 3 none), and that
    effect over its tolerance (for tier 3 the largest of the three)."""
    eff, _ = measured(item)
    sizes = [abs(eff[m] or 0.0) / _tolerance(m, run_base.get(m, 0.0)) for m in MEASURES]
    tier = next((k for k, size in enumerate(sizes) if size >= 1), len(MEASURES))
    return [tier, round(sizes[tier] if tier < len(MEASURES) else max(sizes), 3)]


def consequence(item):
    """Sort key: the equivalent patterns last, and before them the patterns with fewer than MIN_INSTANCES instances
    or MIN_PULLS pulls, which one pull's chance can decide; within each group by weight for the run, lowest health
    first, then damage taken, then threat, the largest first within each."""
    tier, size = item["weight"]
    thin = item["instances"] < MIN_INSTANCES or item["pulls"] < MIN_PULLS
    return (item["decided"] is None, thin, tier, -size)
