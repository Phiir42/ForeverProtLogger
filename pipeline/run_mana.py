"""A finished dungeon run replayed pull by pull with your mana carried from one pull to the next, for the disagreement
analysis (play_disagreements.py) and for the advice against your play over whole runs.

The one-pull replay opens every pull at the mana the log recorded, so a change that spends more mana in one pull
costs nothing in the pulls after it. Here each pull of a run opens at what the replay of the pull before left, plus
what the gap between them gives (carried_runs.gap_mana): out-of-combat regeneration (MP5 and Mana Spring always,
Spirit once five seconds have passed since the last spend), your logged mana changes between the two pulls (seals,
blessings, Righteous Fury, Cleanse, a pre-pull Consecration, Cannibalize, another paladin's Wisdom) and the run's
gains that neither explains (carried_runs.fit_outside, such as a camp's Mana Well). Inside a pull, Seal and Judgement
of Wisdom return mana as pull_sim models them (rng_wisdom), on your casts or the advice's. The first pull of a run,
and the first after a break of carried_runs.RUN_BREAK_S, opens at its recorded mana. Pulls keep their recorded
start times, lengths and starting state other than mana.

Your casts are replayed only when the carried mana pays for them (pull_sim.afford_casts), so a pull that opens short
loses the casts it can't afford. Drinking is one of two ways to play the openings:

  no drinking   every pull opens at the carried mana (Chris's observed habit: he rarely drinks and recovers with
                Seal and Judgement of Wisdom; the Forever combat log records no drinking, so the logs can't show it)
  drinking      a pull that would open under RESERVE of maximum mana waits to drink up to it at DRINK of maximum a
                second; the wait is downtime, and the pull opens at the reserve

Each trial k of pull i uses the seed the one-pull replay uses (case.seed + k), so two ways of playing meet the same
dice pull by pull, and a carried chain differs from another only through what changed.
"""
import math
import statistics
from dataclasses import dataclass, field, replace

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import carried_runs as cr
from pipeline import pull_alternatives as pa
from pipeline.survival_cost import survival_costs

ps = cr.ps
# Scenario assumptions shared with pull_alternatives and advice_trials, not measured: the Forever combat log records
# no drink aura or drink mana, so drinking can't be measured there (facts: mana.drink_rates).
RESERVE = pa.RESERVE
DRINK = pa.DRINK
# Vendor drinks by (required level, mana, seconds), from Wowhead Forever's item tooltips read 21 December 2026
# (facts: mana.drink_rates): Refreshing Spring Water, Ice Cold Milk, Melon Juice, Sweet Nectar, Moonberry Juice,
# Morning Glory Dew. The tooltip total over the drink's length is used; the buff text says up to 4% more a second.
VENDOR_DRINKS = ((0, 191.0, 18.0), (5, 546.0, 21.0), (15, 1046.0, 24.0), (25, 1679.0, 27.0), (35, 2394.0, 30.0),
                 (45, 3525.0, 30.0))
LOW_MANA = 0.3          # run_review.LOW_MANA: a share of maximum mana under which a pull opens short
SAME = 1e-9             # mana; a chain whose opening equals the base chain's replays that pull as the base did (the
                        # same seed and state); any larger gap could move a cast across its mana cost
MEASURES = ("survival", "lowest", "taken", "threat", "dealt")


@dataclass
class Link:
    """What the carry needs of one recorded pull: its start (epoch seconds), zone, recorded length, setup, the log's
    mana at its start and end (None when unread), and your recorded mana changes since the pull before
    (carried_runs.attach_between)."""
    at: float
    zone: str
    seconds: float
    setup: object
    mana_start: float | None
    mana_end: float | None
    between: tuple = ()
    spent_before: float = -math.inf


def links(cases, changes=()):
    """[Link] for the run's replay cases (simulation_residuals.ReplayCase) in order, with `changes`
    (carried_runs.own_mana of the run's log) attached between them."""
    from pipeline import replay_validation
    out = [Link(at=cr.epoch(c.when), zone=c.zone, seconds=c.trace["length"], setup=c.setup, mana_start=c.start.mana,
                mana_end=replay_validation.observed(c.trace, c.setup)["mana_end"]) for c in cases]
    cr.attach_between(out, list(changes))
    return out


@dataclass(frozen=True)
class Drink:
    """How the simulated player drinks between pulls. A pull that would open under `below` of maximum mana is a
    reason to sit: the player drinks through `downtime` of the recorded gap before it (the share of the time between
    the pulls spent standing still, which costs no time; drinking stops at maximum mana), and if the opening is still
    under `below` waits, drinking, until it reaches it. Drinking adds to the gap's regeneration (carried_runs.gap_mana).

    The rate is the best drink in `drinks` ((required level, mana, seconds), from the drink's tooltip) the pull's level
    can use, in mana a second; without one, `share` of maximum mana a second."""
    below: float
    share: float = DRINK
    downtime: float = 0.0
    drinks: tuple = ()

    def rate(self, setup):
        level = setup.char.get("LEVEL", 0)
        usable = [mana / seconds for need, mana, seconds in self.drinks if need <= level]
        return max(usable) if usable else self.share * setup.char["MANA"]


def as_drink(drink):
    """A Drink from a Drink or the older (reserve, share of maximum a second) pair."""
    return drink if isinstance(drink, Drink) else Drink(below=drink[0], share=drink[1])


@dataclass
class Opened:
    """One pull of one trial of a chain: its opening mana, the drinking before it (seconds), what it measured, and
    what it leaves the next pull (Carry)."""
    open: float
    wait: float
    measures: dict
    carry: cr.Carry
    by_source: dict = field(default_factory=dict)


def measure(result, case):
    """The pull's measures from one trial: survival cost in the healer's mana (survival_cost, None without the
    healer), lowest health share, damage taken, threat, damage dealt, mana at the end, whether you died, the pull's
    length and casts skipped or delayed for mana."""
    hp = case.setup.char["HP"]
    cost = survival_costs([result], case.encounter, hp)
    lowest = getattr(result, "lowest_share", None)
    if lowest is None and result.health_min is not None:
        lowest = max(0.0, result.health_min) / hp
    return dict(survival=cost[0] if cost else None, lowest=lowest, taken=result.taken["melee"] + result.taken["other"],
                threat=result.threat, dealt=sum(result.damage_by_source.values()), mana_end=result.mana_end,
                died=result.died_at is not None, seconds=result.seconds,
                skipped=sum(1 for i in result.issues if i[2].startswith("skipped")),
                delayed=sum(1 for i in result.issues if i[2].startswith("delayed")))


class Chain:
    """The run's cases played in order with the mana carried. Runs split where carried_runs.split_runs splits."""

    def __init__(self, cases, run_links, outside=None):
        self.cases, self.links = list(cases), list(run_links)
        self.first = set()
        last = None
        for i, link in enumerate(self.links):
            if last is None or link.at - last > cr.RUN_BREAK_S or link.zone != self.links[i - 1].zone:
                self.first.add(i)
            last = link.at + link.seconds
        if outside is None:
            # Gaps into a run's first pull (a break or another dungeon) are not gaps the carry crosses.
            checks = [None if i in self.first else c for i, c in enumerate(cr.gap_check(self.links))]
            outside = cr.fit_outside(self.links, checks)
        self.outside = outside
        self.trials = min((c.runs for c in self.cases), default=0)

    def gap(self, i, carry):
        """The mana pull i opens with after `carry` from the pull before, through carried_runs.gap_mana."""
        case, link = self.cases[i], self.links[i]
        return cr.gap_mana(case.setup, carry.mana, min(carry.ended, link.at), carry.spent, link.between, link.at,
                           self.outside)

    def opening(self, i, carry, ref, drink):
        """(mana, seconds of drinking) pull i opens with. The first pull of a run opens at its recorded mana. Carried
        absolutely (ref None), a later pull opens at what the gap gives after `carry`. Anchored (ref: the reference
        chain's Carry from the same pull of the same trial), it opens at its recorded mana plus the difference the gap
        leaves between the two carries, within 0 and maximum mana."""
        case = self.cases[i]
        top = case.setup.char["MANA"]
        if carry is None or i in self.first:
            mana = case.start.mana
        elif ref is None:
            mana = self.gap(i, carry)
        else:
            mana = min(top, max(0.0, case.start.mana + self.gap(i, carry) - self.gap(i, ref)))
        wait = 0.0
        if drink is not None and carry is not None and i not in self.first:
            drink = as_drink(drink)
            if mana < drink.below * top:
                rate = drink.rate(case.setup)
                # The recorded gap: a simulated death ends the pull early, but the party's pace is the log's.
                before = self.links[i - 1]
                downtime = max(0.0, self.links[i].at - before.at - before.seconds)
                mana = min(top, mana + rate * drink.downtime * downtime)
                if mana < drink.below * top:
                    wait, mana = (drink.below * top - mana) / rate, drink.below * top
        return mana, wait

    def play(self, casts=None, policies=None, drink=None, base=None, edited=(), anchor=None, absolute=False):
        """[[Opened] per pull] per trial. casts: {pull position: casts} replacing your recorded casts there;
        policies: {pull position: policy} that play those pulls with the case's casts the advice doesn't choose
        (ReplayCase.unmodeled_casts) unless casts names others; drink: None or (reserve, rate).

        Openings are anchored to the log by default: anchor is the chain of your casts without drinking (the one
        play() returns with no arguments), and each later pull opens at its recorded mana plus the mana difference
        this chain carries against that one, so the replay's own error of mana inside a pull (validated in check)
        cancels and only the change carries. Without anchor every pull opens at its recorded mana (that chain is the
        one-pull replay) unless drinking lifts it. absolute: carry the replay's own mana instead (check).

        base: an earlier play() with the same drink and anchor, whose pull is reused where the opening is within
        SAME of its own (the same) and the pull is not in `edited` (nor in casts or policies)."""
        casts, policies = casts or {}, policies or {}
        changed = set(edited) | set(casts) | set(policies)
        out = []
        for k in range(self.trials):
            carry, row = None, []
            for i, case in enumerate(self.cases):
                if absolute:
                    mana, wait = self.opening(i, carry, None, drink)
                elif anchor is None:
                    mana, wait = self.opening(i, carry, carry, drink)
                else:
                    ref = anchor[k][i - 1].carry if i else None
                    mana, wait = self.opening(i, carry, ref, drink)
                if base is not None and i not in changed and abs(base[k][i].open - mana) <= SAME:
                    opened = base[k][i]
                else:
                    opened = self._one(i, k, mana, wait, casts, policies)
                row.append(opened)
                carry = opened.carry
            out.append(row)
        return out

    def _one(self, i, k, mana, wait, casts, policies):
        case, link = self.cases[i], self.links[i]
        policy = policies.get(i)
        own = casts.get(i, case.unmodeled_casts(case.setup.spells) if policy is not None else case.casts)
        sim = ps.Pull(case.setup, case.encounter, replace(case.start, mana=mana), policy,
                      ps.afford_casts(own, case.setup, case.encounter.max_seconds), case.seed + k)
        result = sim.run()
        carry = cr.Carry(mana=result.mana_end, ended=link.at + result.seconds, spent=link.at + sim.last_spend)
        return Opened(mana, wait, measure(result, case), carry, dict(result.threat_by_source))


# ----- comparing chains -----

def totals(played, cases, pulls=None):
    """Per trial, the chain's totals over `pulls` (positions; all by default): survival cost, damage taken, threat,
    damage dealt, deaths, casts skipped and delayed for mana, drinking seconds, time (pull lengths and drinking), the
    mean and least lowest health over the pulls where you acted, and the pulls that opened under LOW_MANA of maximum
    or empty."""
    pulls = range(len(cases)) if pulls is None else pulls
    out = []
    for row in played:
        t: dict[str, float] = dict(survival=0.0, taken=0.0, threat=0.0, dealt=0.0, deaths=0, skipped=0, delayed=0,
                                   wait=0.0, low=0, empty=0, time=0.0)
        lows, rated = [], False
        for i in pulls:
            o, top = row[i], cases[i].setup.char["MANA"]
            m = o.measures
            for key in ("taken", "threat", "dealt", "skipped", "delayed"):
                t[key] += m[key]
            if m["survival"] is not None:
                t["survival"] += m["survival"]
                rated = True
            t["deaths"] += m["died"]
            t["wait"] += o.wait
            t["time"] += m["seconds"] + o.wait
            t["low"] += o.open < LOW_MANA * top
            t["empty"] += o.open < 1.0
            if m["lowest"] is not None and cases[i].casts:
                lows.append(m["lowest"])
        out.append(dict(t, survival=t["survival"] if rated else None, lowest=statistics.fmean(lows) if lows else None,
                        least=min(lows) if lows else None))
    return out


def mean_of(trials, key):
    values = [t[key] for t in trials if t[key] is not None]
    return statistics.fmean(values) if values else None


def paired(a, b, key):
    """Mean and two standard errors of a - b over paired trials (None when a measure is missing)."""
    d = [x[key] - y[key] for x, y in zip(a, b) if x[key] is not None and y[key] is not None]
    if not d:
        return None, None
    return statistics.fmean(d), (2 * statistics.stdev(d) / math.sqrt(len(d)) if len(d) > 1 else math.inf)


def touched(played, base):
    """Positions of the pulls whose opening or measures differ from the base chain in any trial."""
    out = []
    for i in range(len(base[0]) if base else 0):
        if any(row[i] is not brow[i] and (row[i].open != brow[i].open or row[i].measures != brow[i].measures)
               for row, brow in zip(played, base)):
            out.append(i)
    return out


def effect(played, base, cases, own, first=None):
    """A changed chain against the base chain over the whole run: the change in each measure summed over the pulls
    it touched, two standard errors over paired trials, the base's totals over those pulls, the part on later pulls
    (outside `own`, the pulls the change was made in), the change in pulls opened under LOW_MANA or empty, in casts
    skipped for mana and in drinking seconds a drinking player would have needed (_drink_need; `first`: the
    chain's run starts, by default the first pull), and the change in threat by source summed over the run.
    Lowest health is the changes over the touched pulls summed and divided by the pulls in `own`, so a survival
    effect on later pulls adds to it at the scale of the pattern's own pulls."""
    pulls = touched(played, base)
    a, b = totals(played, cases, pulls), totals(base, cases, pulls)
    later = [i for i in pulls if i not in own]
    la, lb = totals(played, cases, later), totals(base, cases, later)
    eff, noise = {}, {}
    for key in ("survival", "taken", "threat", "dealt", "low", "empty", "skipped"):
        eff[key], noise[key] = paired(a, b, key)
    eff["lowest"], noise["lowest"] = _lowest_change(played, base, cases, pulls, own)
    eff["mana_end"] = 0.0
    sources: dict = {}
    for row, brow in zip(played, base):
        for i in pulls:
            for s in set(row[i].by_source) | set(brow[i].by_source):
                sources[s] = sources.get(s, 0.0) + (row[i].by_source.get(s, 0.0) - brow[i].by_source.get(s, 0.0))
    n = max(1, len(played))
    first = {0} if first is None else first
    shortfall = statistics.fmean(_drink_need(row, cases, first) - _drink_need(brow, cases, first)
                                 for row, brow in zip(played, base))
    return dict(pulls=len(pulls), later=len(later), effect=_rounded(eff), noise=_rounded(noise),
                base={k: _round(mean_of(b, k)) for k in ("survival", "lowest", "taken", "threat", "dealt")},
                later_effect={k: _round(paired(la, lb, k)[0]) for k in ("survival", "taken", "threat")},
                drink_s=round(shortfall, 1), by_source={s: v / n for s, v in sources.items() if v})


def _lowest_change(played, base, cases, pulls, own):
    """Mean and two standard errors over paired trials of the summed change in lowest health over `pulls` (where you
    acted and both have a reading), divided by the pulls in `own` where you acted; (None, None) without one."""
    counted = [i for i in pulls if cases[i].casts]
    mine = [i for i in own if cases[i].casts]       # touched or not, as the pull-level mean counts them
    per_trial = []
    for row, brow in zip(played, base):
        d = [row[i].measures["lowest"] - brow[i].measures["lowest"] for i in counted
             if row[i].measures["lowest"] is not None and brow[i].measures["lowest"] is not None]
        if d:
            per_trial.append(dict(x=sum(d) / max(1, len(mine)), y=0.0))
    if not per_trial:
        return None, None
    return paired(per_trial, [dict(x=0.0)] * len(per_trial), "x")


def _drink_need(row, cases, first):
    """Seconds a drinking player would have spent topping the openings of the chain up to RESERVE at DRINK. The mana
    a drink adds is carried to the next opening (within maximum mana) until a run starts again (`first`), where the
    pull opens as recorded and nobody drinks, as in Chain.opening. The carried mana assumes the pull spends the same
    after the drink, so it is an estimate; the drinking replay (Chain.play with drink) is the measurement."""
    total = extra = 0.0
    for i, (o, c) in enumerate(zip(row, cases)):
        if i in first:
            extra = 0.0
            continue
        top = c.setup.char["MANA"]
        mana = min(top, o.open + extra)
        need = max(0.0, RESERVE * top - mana)
        total += need / (DRINK * top)
        extra = mana + need - o.open
    return total


def _round(v, places=4):
    return None if v is None else (round(v, places) if math.isfinite(v) else None)


def _rounded(d):
    return {k: _round(v) for k, v in d.items()}


def check(played, chain):
    """Your casts' chain carried absolutely (Chain.play(absolute=True)) against the log's opening mana on the pulls
    after each run's first with a mana reading, and the gap model alone (from the log's ending mana of the pull
    before): {pulls, carry: (mean error, mean absolute error), gap: (...), outside: (mana once per gap, per second)}.
    The carry's error is the replay's mana inside the pulls; the anchored chains cancel it."""
    errors, gaps = [], []
    checks = cr.gap_check(chain.links, chain.outside)
    for i, link in enumerate(chain.links):
        if i in chain.first or link.mana_start is None:
            continue
        errors.append(statistics.fmean(row[i].open for row in played) - link.mana_start)
        if checks[i] is not None:
            gaps.append(checks[i][1] - checks[i][0])

    def pair(v):
        return [round(statistics.fmean(v), 1), round(statistics.fmean(abs(x) for x in v), 1)] if v else [None, None]
    tops = [link.setup.char["MANA"] for link in chain.links]
    return dict(pulls=len(errors), carry=pair(errors), gap=pair(gaps),
                top=round(statistics.fmean(tops)) if tops else None,
                outside=[round(chain.outside[0], 1), round(chain.outside[1], 2)], runs=len(chain.first))


WAYS = ("yours", "advice after your reaction", "advice from your first action")
DRINKS = (("no drinking", None), ("drinking", (RESERVE, DRINK)))


def whole_run(chain, make_policies, base=None):
    """{drinking: {way: per-trial totals}} for your casts and the advice two ways (make_policies(way) gives the
    {position: policy} of each advice way), each played with no drinking and with drinking, anchored to your casts'
    chain without drinking (base, played here when not given)."""
    base = chain.play() if base is None else base
    out = {}
    for label, drink in DRINKS:
        row = {}
        for way in WAYS:
            if way == "yours":
                played = base if drink is None else chain.play(drink=drink, anchor=base)
            else:
                played = chain.play(policies=make_policies(way), drink=drink, anchor=base)
            row[way] = totals(played, chain.cases)
        out[label] = row
    return out


def whole_run_summary(ways):
    """The whole-run ways as stored in a run file: per drinking and way, the mean totals, and the advice's change
    against your casts with two standard errors over paired trials."""
    out = {}
    for label, row in ways.items():
        yours = row["yours"]
        entry = {}
        for way, trials in row.items():
            means = {k: _round(mean_of(trials, k)) for k in trials[0]} if trials else {}
            if way != "yours":
                means["vs_yours"] = {k: [_round(x) for x in paired(trials, yours, k)]
                                     for k in ("survival", "lowest", "least", "taken", "threat", "dealt", "wait",
                                               "time", "low", "empty", "deaths")}
            entry[way] = means
        out[label] = entry
    return out
