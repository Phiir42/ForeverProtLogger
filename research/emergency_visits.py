r"""When should the emergency cues come? Whole recorded visits, with one pull at a time going wrong.

    python -m research.emergency_visits --work <folder with the history, export and rotation> --trials 16
        [--shares 0.2 0.25 | --kits installed "hands 30% with 12+"]

--shares moves the Lay on Hands cue for every pull. --kits plays the named cues of KITS, whose shares follow what the addon
can read in a pull: the enemies fighting you, which spells are cooling down and whether the healer is dead.

A cue that comes early saves you more often in a pull that goes wrong, but Lay on Hands may still be cooling down from a
pull that did not need it. research/adversity.py leaves that out, because its pulls start with everything ready.
cooldown_planner.py has it, but its healer never fails and you answer every cue in half a second. This study plays
the planner's visits with the installed cues and the potion cue, cooldowns carried, at a chosen reaction time. Every pull
with 5 or more enemies or a boss is also played once from the same start with each trouble. That play leads nowhere, so
troubles don't add up over the visit."""
import argparse
from dataclasses import dataclass, replace
import functools
import math
from pathlib import Path
from statistics import fmean

from pipeline import carried_runs, fpl_common, run_predictions, run_trials, sim_pool
from research import adversity as ad, cooldown_planner as cp, cooldown_spends as cs, cooldown_visits as cv

ps = cs.ps
SHARES = (.2, .25, .3, .35, .4, .5)
POTION_SHARE = .30      # ItemCues.lua, HEALTH_SHARE
LEAST = 5
TROUBLES = (
    ad.BY_KEY["dead"], ad.BY_KEY["hard"], ad.BY_KEY["adds"],
    ad.Trouble("together", "Adds, 20% harder hits, healer away for 8 s", healer_out=(ad.ANYWHERE, 8.), adds=.5, damage=1.2),
    ad.Trouble("swarm", "Twice as many enemies, healer away for 8 s", healer_out=(ad.ANYWHERE, 8.), adds=1.),
)


@dataclass(frozen=True)
class Varied(cs.Rule):
    """A Rule whose share follows the state of the pull. The first that holds counts: `dead` once the healer is dead,
    `spent` (names, then the share) while none of its spells and items can be used (cooling down, Forbearance or none
    left), the last of `crowd` whose number of enemies is fighting you, then the Rule's own limits. answer: seconds until
    you press this cue, None for the planner's."""
    dead: float | None = None
    spent: tuple = ()
    crowd: tuple = ()
    answer: float | None = None


class Cues(cs.Planner):
    """The Planner that also plays Varied rules."""

    def _limit(self, sim, rule):
        if not isinstance(rule, Varied):
            return super()._limit(sim, rule)
        away = getattr(sim.healer, "away", None)
        if rule.dead is not None and away and away[0] <= sim.now and away[1] >= ad.FOREVER:
            return rule.dead
        if rule.spent and all(self._spent(sim, name) for name in rule.spent[:-1]):
            return rule.spent[-1]
        crowd = [share for enemies, share in rule.crowd if sim.engaged >= enemies]
        return crowd[-1] if crowd else super()._limit(sim, rule)

    def _due(self, sim, i, rule):
        usual, answer = self.reaction, getattr(rule, "answer", None)
        self.reaction = usual if answer is None else answer
        try:
            return super()._due(sim, i, rule)
        finally:
            self.reaction = usual

    def _spent(self, sim, name):
        """Cooling down, under Forbearance or none left. The global cooldown and a cast under way don't count."""
        key = self.spends[name].key if name in self.spends else ""
        if key:
            return self.left.get(name, 1) < 1 or sim.ready.get(key, 0.) > sim.now + cs.EPS
        ready = sim.ready.get(sim.spells[name].family or name, 0.) if name in sim.spells else math.inf
        return max(ready, sim.forbearance_end if name in ps.FORBEARANCE_SPELLS else 0.) > sim.now + cs.EPS


BULWARK, HANDS, POTION = ps.BULWARK, ps.LAY_ON_HANDS, cs.HEALING_POTION
# A second emergency heal that shares no cooldown with potions, as a warlock's Healthstone or a Whipper Root Tuber of
# Classic (700 to 900 health, 2 minutes; ASSUMED for Forever). Only the kits that name it use it.
SECOND = cs.Spend("Second heal", cooldown=120., key="second heal", heal=800.)
# {name: the cues that differ from the installed ones: a share for every pull, or what Varied adds to the installed share}
# Lay on Hands is installed at 25% since 25 December 2026. The records before then were made with 20%.
KITS = {
    "installed": {},
    "hands 20%": {HANDS: .2},
    "hands 30%": {HANDS: .3},
    "hands 30% with 8+": {HANDS: dict(crowd=((8, .3),))},
    "hands 20%, 30% with 8+": {HANDS: dict(limits=(.2,) * 3, crowd=((8, .3),))},
    "hands 30% with 12+": {HANDS: dict(crowd=((12, .3),))},
    "hands 40% with 12+": {HANDS: dict(crowd=((12, .4),))},
    "hands 30% once the healer is dead": {HANDS: dict(dead=.3)},
    "hands 30% while Bulwark can't be cast": {HANDS: dict(spent=(BULWARK, .3))},
    "hands 30% while Bulwark and the potion can't be used": {HANDS: dict(spent=(BULWARK, POTION, .3))},
    "hands answered after 0.7 s": {HANDS: dict(answer=.7)},
    "hands answered after 1 s": {HANDS: dict(answer=1.)},
    "Bulwark 50%": {BULWARK: .5},
    "Bulwark 85%": {BULWARK: .85},
    "Bulwark 50% up to 4 enemies": {BULWARK: dict(limits=(.5, .5, .7))},
    "Bulwark never up to 4 enemies": {BULWARK: dict(limits=(None, None, .7))},
    "Bulwark 85% with 8+": {BULWARK: dict(crowd=((8, .85),))},
    "Bulwark 50% with 12+": {BULWARK: dict(crowd=((12, .5),))},
    "Bulwark 40% while hands can't be cast": {BULWARK: dict(spent=(HANDS, .4))},
    "Bulwark on bosses only": {BULWARK: dict(where="boss")},
    "hands on bosses only": {HANDS: dict(where="boss")},
    "hands 15%, 25% once the potion can't be used": {HANDS: dict(limits=(.15,) * 3, spent=(POTION, .25))},
    "potion 40%": {POTION: .4},
    "potion 40%, hands 15% until it is used": {POTION: .4, HANDS: dict(limits=(.15,) * 3, spent=(POTION, .25))},
    "second heal 30%": {SECOND.name: .3},
    "second heal 45%": {SECOND.name: .45},
    "potion 40% with 8+": {POTION: dict(crowd=((8, .4),))},
    "potion 50% with 8+": {POTION: dict(crowd=((8, .5),))},
}


def rules(share):
    """The installed cues and the healing potion's, with Lay on Hands under `share` of health; None: never. Or the cues
    of KITS by name."""
    cues = cs.ladder()
    cues[POTION] = cs.Rule(POTION, (POTION_SHARE,) * 3)
    if isinstance(share, str):
        for name, change in KITS[share].items():
            old = cues.get(name) or cs.Rule(name, (None,) * 3)
            cues[name] = (Varied(**{**vars(old), **change}) if isinstance(change, dict)
                          else replace(old, limits=(change,) * 3))
    elif share is None:
        del cues[ps.LAY_ON_HANDS]
    else:
        cues[ps.LAY_ON_HANDS] = replace(cues[ps.LAY_ON_HANDS], limits=(share,) * 3)
    return tuple(cues[n] for n in (*cs.ORDER, SECOND.name) if n in cues)


@functools.lru_cache(maxsize=16)
def _in_trouble(v):
    """{trouble: the visit's pulls with it}"""
    pulls = cp._study.visits[v].pulls
    cases = [(1., (p.setup, p.encounter, p.start)) for p in pulls]
    return {t.key: [replace(p, encounter=enc) for p, (_, (_, enc, _)) in zip(pulls, ad.troubled(cases, t))]
            for t in TROUBLES}


def _length(pull):
    return max(m.party.end if m.party else m.leave or 30. for m in pull.encounter.mobs)


def _visit(job):
    """One trial of one visit with one share and reaction: (the visit's totals, [(pull, trouble, died, cost, whether
    Lay on Hands was ready)])."""
    v, share, reaction, trial = job
    study = cp._study
    visit, kit, spends = study.visits[v], rules(share), study.spends
    carry, left = None, {n: s.stock for n, s in spends.items() if s.stock is not None}
    total = dict(cost=0., died=0, threat=0., hands=0, potions=0, seconds=0.)
    branches = []
    for i, pull in enumerate(visit.pulls):
        start, seed = cs.opening(visit, i, carry), cs.seed_of(visit, trial, i, study.seed + cp.SEEDS * v)

        def planner(left=left, i=i, pull=pull):
            made = cs.policy(pull, i, study.orders, kit, spends, left=left)
            made.reaction = reaction
            made.__class__ = Cues
            return made
        if pull.encounter.healer is not None and (pull.boss or len(pull.encounter.mobs) >= LEAST):
            ready = start.cooldowns.get(ps.LAY_ON_HANDS, 0.) <= 0.
            length = _length(pull)
            for t in TROUBLES:
                def made(setup, enc, start, policy, casts, seed, t=t, length=length):
                    return ad.TroubledPull(setup, enc, start, policy, seed, t, length, casts)
                got, _ = cs.play_pull(_in_trouble(v)[t.key][i], start, planner(), seed, made)
                branches.append((i, t.key, got.died, got.cost, ready))
        mine = planner()
        got, carry = cs.play_pull(pull, start, mine, seed)
        left = mine.left
        total["cost"] += got.cost
        total["died"] += got.died
        total["threat"] += got.threat
        total["seconds"] += got.seconds
        total["hands"] += sum(name == HANDS for _, name, _ in got.uses)
        total["potions"] += sum(name == POTION for _, name, _ in got.uses)
    return total, branches


def paired(mine, base):
    """(mean of mine, mean change, two standard errors) over the keys, each a mean over trials."""
    d = [fmean(mine[k]) - fmean(base[k]) for k in base]
    change = fmean(d)
    error = 2 * math.sqrt(math.fsum((x - change) ** 2 for x in d) / max(1, len(d) - 1) / len(d))
    return fmean(fmean(x) for x in mine.values()), change, error


def compare(study, shares, reactions, workers=1):
    """{(reaction, share): {"visits": {measure: {visit: values}}, trouble: {(visit, pull): values of died, cost, ready}}}"""
    ways = [(r, s) for r in reactions for s in shares]
    jobs = [(v, s, r, k) for r, s in ways for v in study.scored for k in range(study.trials)]
    with cp.Pool(study, workers) as pool:
        done = pool.run(_visit, jobs, lambda job: len(study.visits[job[0]].pulls))
    out = {way: {t: {} for t in ("visits", *(t.key for t in TROUBLES))} for way in ways}
    for n, (v, s, r, _) in enumerate(jobs):
        total, branches = done[n]
        for k, x in total.items():
            out[r, s]["visits"].setdefault(k, {}).setdefault(v, []).append(x)
        for i, key, died, cost, ready in branches:
            for name, x in (("died", died), ("cost", cost), ("ready", ready)):
                out[r, s][key].setdefault(name, {}).setdefault((v, i), []).append(x)
    return out


def named(share):
    return share if isinstance(share, str) else "never" if share is None else f"{share:.0%}"


def report(found, shares):
    def cell(got, scale=1., digits=2):
        return f"{scale * got[0]:.{digits}f} | {scale * got[1]:+.{digits}f} ± {scale * got[2]:.{digits}f}"
    for reaction in dict.fromkeys(r for r, _ in found):
        base = found[reaction, shares[0]]
        yield f"## You press a cue after {reaction:g} s"
        yield ""
        yield (f"Whole visits ({len(base['visits']['cost'])}) without trouble. Changes are against {named(shares[0])}, ± two "
               "standard errors over visits. Cost in pools of the healer's mana.")
        yield ""
        yield ("| Under | Cost a visit | Change | Deaths a visit | Change | Threat a visit | Lay on Hands a visit | "
               "Potions a visit |")
        yield "|---|---:|---:|---:|---:|---:|---:|---:|"
        for share in shares:
            mine = found[reaction, share]["visits"]
            yield (f"| {named(share)} | {cell(paired(mine['cost'], base['visits']['cost']))} | "
                   f"{cell(paired(mine['died'], base['visits']['died']))} | "
                   f"{paired(mine['threat'], base['visits']['threat'])[1]:+,.0f} | "
                   f"{fmean(fmean(x) for x in mine['hands'].values()):.2f} | "
                   f"{fmean(fmean(x) for x in mine['potions'].values()):.2f} |")
        for t in TROUBLES:
            yield ""
            yield f"{t.title}: {len(base[t.key]['died'])} pulls, each in its place in the visit. Deaths per 100."
            yield ""
            yield "| Under | Deaths | Change | Cost | Change | Lay on Hands ready |"
            yield "|---|---:|---:|---:|---:|---:|"
            for share in shares:
                mine = found[reaction, share][t.key]
                yield (f"| {named(share)} | {cell(paired(mine['died'], base[t.key]['died']), 100)} | "
                       f"{cell(paired(mine['cost'], base[t.key]['cost']))} | "
                       f"{fmean(fmean(x) for x in mine['ready'].values()):.0%} |")
        yield ""


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--work", type=Path, default=run_predictions.WORK)
    p.add_argument("--sv", type=Path)
    p.add_argument("--log", type=Path, action="append")
    p.add_argument("--trials", type=int, default=16)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--last", type=int)
    p.add_argument("--shares", type=float, nargs="+", default=SHARES)
    p.add_argument("--kits", nargs="+", choices=list(KITS), help="play these cues instead of --shares; the first is the base")
    p.add_argument("--reactions", type=float, nargs="+", default=(1.5, .5, 3.))
    p.add_argument("--raised", type=float, help="you and the enemies six levels higher, hits this many times as large")
    p.add_argument("--workers", type=int, default=sim_pool.workers())
    a = p.parse_args(argv)
    saved = a.work / "save-copy" / "ForeverProtLogger.lua"
    sv = a.sv or (saved if saved.is_file() else fpl_common.load_constants()["paths"]["saved_variables"])
    visits, template = cp.read(str(a.work), str(sv), a.workers, a.log)
    orders = run_trials.installed(carried_runs.rotation_input(a.work))
    char = template.base.char
    if a.raised:
        visits = [cv.raised(v, a.raised) for v in visits if v.pulls]
        char = {**char, "LEVEL": char["LEVEL"] + cv.SIX_LEVELS["LEVEL"]}
    study = cp.study_of(visits, {**cs.available(template.base.snap), SECOND.name: SECOND}, orders, char, a.trials,
                        last=a.last, seed=a.seed)
    shares = a.kits or [*a.shares, None]
    print("\n".join(report(compare(study, shares, a.reactions, a.workers), shares)))


if __name__ == "__main__":
    main()
