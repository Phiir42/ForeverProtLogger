"""Replay a finished dungeon with enemies dying from damage in both trials.

    python -m research.dynamic_fights SESSION ZONE [--runs 20] [--out FILE] [--json FILE]

Reads the same local files as adaptive_disagreements. Writes an offline timing comparison.
"""
import argparse
import json
import statistics
from collections import defaultdict
from dataclasses import replace
from pathlib import Path

from model import pull_sim as ps
from pipeline import advice_trials, disagreement_report, enemy_lifetimes, enemy_observations, fpl_common, history_store
from pipeline import play_disagreements as pd
from pipeline import replay_defense, run_predictions
from pipeline.generated import write_atomic
from research.adaptive_disagreements import load_cases


def _supplement(case, row, gap):
    """Keep the native cast window. Append damage and healing on known enemies from history_store.scan."""
    trace = case.trace
    end = trace["length"]
    if row["seconds"] != end:
        return case
    guids = dict(enumerate(trace["targets"]))
    targets = dict(trace["targets"])
    if len({e["unit"] for e in row["enemies"]}) != len(row["enemies"]):
        return case
    for saved in row["enemies"]:
        guid = guids.get(saved["unit"])
        enemy = targets.get(guid)
        if not enemy or enemy["first"] is None or saved["id"] != enemy.get("npc_id"):
            continue
        # History indices follow trace order. An index and creature type alone cannot identify a duplicate.
        unit = history_store.health_record(trace, guid, enemy)
        if unit["hp"] != saved["hp"] or unit["first"] != saved["first"]:
            continue
        hits = list(map(tuple, saved["health_events"]))
        heals = list(map(tuple, saved.get("heals", ())))
        if ([h for h in hits if h[0] <= end] != unit["health_events"]
                or [h for h in heals if h[0] <= end] != unit["heals"]
                or any(h[0] > end + gap + ps.EPS for h in hits + heals)):
            continue
        # Rounding corrections apply to the original events when the encounter is built. The history
        # records no further health samples after the last exchange, so the later amounts need no reversal.
        targets[guid] = dict(enemy, health_events=list(enemy["health_events"]) + [h for h in hits if h[0] > end],
                             heals=list(enemy.get("heals", ())) +
                             [(t, a, guids.get(src)) for t, a, src in heals if t > end])
    return replace(case, trace=dict(trace, targets=targets))


def with_tails(pairs, session, work):
    """Use the history's bounded continuation to include kills after your last hostile exchange."""
    cfg = fpl_common.load_constants()
    data = json.loads((work / "dungeon-history.json").read_text(encoding="utf-8"))
    if data.get("version") != 3 or data.get("guid") != cfg["character"]["guid"]:
        return pairs
    kinds = enemy_observations.load_kinds(work / "enemy-kinds.json", data["guid"])
    rows = defaultdict(list)
    for row in data["sessions"].get(session, {}).get("rows", []):
        rows[row["zone"], row["index"], row["start"]].append(row)
    out = []
    for case, band in pairs:
        matches = rows[case.zone, case.index, case.when]
        if len(matches) == 1:
            case = _supplement(case, matches[0], cfg["pulls"]["gap_s"])
        if kinds:
            # Same extension as enemy_lifetimes.encounter. Only enemies that swung at you get further
            # swings, at the measured cadence and uptime for the creature or the pooled sample.
            profiles = {g: kinds["kinds"].get(str(t.get("npc_id")), kinds) for g, t in case.trace["targets"].items()}
            mobs = tuple(replace(m, speed=profiles[m.guid]["speed"], swing_uptime=profiles[m.guid]["uptime"])
                         if m.guid in profiles else m for m in case.encounter.mobs)
            case = replace(case, encounter=replace(case.encounter, mobs=mobs))
        out.append((case, band))
    return out


def encounter(case):
    """A finite encounter or an exclusion. Keep cast target indices and the replay's swing armor aligned."""
    original, trace = case.encounter, case.trace
    targets = trace["targets"]
    if not targets or len(original.mobs) != len(targets) or {m.guid for m in original.mobs} != set(targets):
        return None, "missing enemy in the replay or log"
    if any(hit.get("target") not in targets for k in ("incoming_damage", "absorbs") for hit in trace.get(k, ())):
        return None, "incoming damage without a matching enemy"
    # recorded_pull excludes swings that could not roll on the attack table.
    trace = dict(trace, incoming=[e for e in trace.get("incoming", ())
                                  if e.get("miss_type") not in replay_defense.NO_ROLL])
    units = []
    for mob in original.mobs:
        enemy = targets[mob.guid]
        if enemy.get("first") is None:
            return None, "missing first enemy contact"
        unit = history_store.health_record(trace, mob.guid, enemy)
        reason = enemy_lifetimes.exclusion(unit)
        if reason:
            return None, reason
        hits = unit["health_events"]
        if hits[0][0] < mob.arrive or any(b[0] < a[0] for a, b in zip(hits, hits[1:])):
            return None, "invalid damage timeline"
        if enemy_lifetimes.replay_death(unit) != hits[-1][0]:
            return None, "damage and healing do not reproduce a kill"
        units.append(unit)
    index = {u["unit"]: i for i, u in enumerate(units)}
    mobs = tuple(enemy_lifetimes.finite(replace(m, killed_by_swing=False), u, index)
                 for m, u in zip(original.mobs, units, strict=True))
    # The recorded spell damage now belongs to each enemy and stops with it. Leaving the aggregate
    # stream on the encounter would apply every hit twice and let dead enemies keep attacking.
    return replace(original, mobs=mobs, other_hits=(), replay_to_end=False,
                   max_seconds=enemy_lifetimes.limit_for(mobs)), None


class _Window(pd.NotBefore):
    """Study assumption for both plans. Start no new cast beyond the last recorded exchange."""

    def __init__(self, case, orders, reaction):
        auto = pd.advice_policy(orders, case)
        super().__init__(advice_trials.Delayed(auto, reaction), pd.first_action(case))
        self.end = case.trace["length"]

    def __call__(self, sim, *, on_choice=None):
        if sim.now <= self.end:
            super().__call__(sim)


class _Fight(ps.Pull):
    """Keep the replay's Retribution Aura responses when a melee ability moves to its attacker's timeline."""

    def _answer(self, source, before):
        # Pull._other_damage only answers unattributed damage. Apply its rule to a living source after
        # spell block and absorbs. Undo the stun delay to match the log time (datetime microseconds).
        if (self.melee_specials and self.ret_on and self.died_at is None and self.state[source] == 1
                and self.taken["other"] > before
                and self.melee_specials.get(round(self.now - self.delay[source], 6)) == source):
            self._retaliate(source, self.rng_special_ret.random())

    def _other_damage(self, arg, when):
        before = self.taken["other"]
        super()._other_damage(arg, when)
        if arg[0] is not None:
            self._answer(arg[0], before)

    def _magic_hit(self, i, amount, rolls):
        before = self.taken["other"]
        super()._magic_hit(i, amount, rolls)
        self._answer(i, before)


def _play(case, enc, orders, reaction, casts):
    if casts is None:
        # The advice decides about Hammer of Wrath, and leaves it out of every group order. A finite target makes it
        # usable by an order that has it, so his own cast is never forced at its logged time.
        chosen = {ps.HAMMER} | {name for policy in pd.advice_policy(orders, case).p.values() for name in policy.order}
        casts_to_keep = [c for c in case.unmodeled_casts(case.setup.spells) if c[1] not in chosen]
    else:
        casts_to_keep = casts
    end = case.trace["length"]
    queued = ps.afford_casts([c for c in casts_to_keep if c[0] <= end], case.setup, end)
    # Each seed needs its own policy. Delayed remembers the last wake it scheduled.
    return [_Fight(case.setup, enc, case.start, _Window(case, orders, reaction) if casts is None else None,
                   queued, case.seed + k).run() for k in range(case.runs)]


MEASURES = ("seconds", "enemy_seconds", "swings", "casts", "taken", "lowest", "threat", "dealt", "mana_end")


def _measures(result):
    return dict(seconds=result.seconds, enemy_seconds=result.enemy_seconds, swings=result.counts["swings_in"],
                casts=len(result.casts), taken=result.taken["melee"] + result.taken["other"],
                lowest=result.lowest_share, threat=result.threat, dealt=sum(result.damage_by_source.values()),
                mana_end=result.mana_end)


def _status(result, size):
    if result.died_at is not None:
        return "deaths"
    if len(result.deaths) != size or {i for _, i, died in result.deaths if died} != set(range(size)):
        return "unfinished"
    return None


def compare(enc, recorded, alternative, reason=None):
    """One estimate per measure, conditional on both trials surviving to the last kill on the same seed."""
    mobs = enc.mobs if enc else ()
    logged = max((m.party.end for m in mobs), default=None)
    sides = [dict(deaths=0, unfinished=0, shorter=0, longer=0, **dict.fromkeys(MEASURES)) for _ in range(2)]
    pairs = []
    times = []
    for a, b in zip(recorded, alternative, strict=True):
        statuses = [_status(r, len(mobs)) for r in (a, b)]
        for key, side in zip(statuses, sides):
            if key:
                side[key] += 1
        if any(statuses):
            continue
        pairs.append((_measures(a), _measures(b)))
        times.append([{i: t for t, i, _ in r.deaths} for r in (a, b)])
        for r, side in zip((a, b), sides):
            side["shorter"] += r.seconds < logged - ps.EPS
            side["longer"] += r.seconds > logged + ps.EPS
    effects, noise = dict.fromkeys(MEASURES), dict.fromkeys(MEASURES)
    for key in MEASURES:
        known = [(a[key], b[key]) for a, b in pairs if a[key] is not None and b[key] is not None]
        if not known:
            continue
        for i, side in enumerate(sides):
            side[key] = statistics.fmean(p[i] for p in known)
        changes = [b - a for a, b in known]
        effects[key] = statistics.fmean(changes)
        if len(changes) > 1:
            # Twice the standard error of paired differences, as in adaptive_disagreements.estimate.
            noise[key] = 2 * statistics.stdev(changes) / len(changes) ** .5
    enemies = [dict(slot=i, hp=m.hp, logged_s=m.party.end,
                    recorded_s=statistics.fmean(a[i] for a, _ in times) if times else None,
                    alternative_s=statistics.fmean(b[i] for _, b in times) if times else None)
               for i, m in enumerate(mobs)]
    return dict(trials=len(recorded), paired=len(pairs), logged_s=logged, enemies=enemies,
                reason=reason or (None if pairs else "No paired kills"),
                recorded=sides[0], alternative=sides[1], effect=effects, noise=noise)


def viewer_row(case, band, orders, reaction, *, casts=None):
    """Compare the recorded casts with Auto from first action, or with the supplied edited casts."""
    enc, reason = encounter(case)
    if not reason and not pd.engaged(case):
        reason = "no recorded action or incoming attack"
    if reason:
        row = compare(None, [], [], reason)
    else:
        base = _play(case, enc, orders, reaction, case.casts)
        alt = _play(case, enc, orders, reaction, casts)
        row = compare(enc, base, alt)
    return dict(index=case.index, band=band, window_s=case.trace["length"], **row)


def _mean(values):
    known = [v for v in values if v is not None]
    return statistics.fmean(known) if known else None


def document(pairs, orders):
    """Summarize the selected run. Each comparable pull has equal weight regardless of surviving seeds."""
    if not pairs:
        raise fpl_common.Stop("No replayable pulls in that run.")
    reaction = pd.run_reaction([case for case, _ in pairs])
    pulls = [viewer_row(case, band, orders, reaction) for case, band in pairs]
    kept = [p for p in pulls if p["paired"]]
    summary = dict(compared=len(kept), trials=sum(p["trials"] for p in pulls), paired=sum(p["paired"] for p in pulls),
                   last_kill_mae_s=_mean(abs(p["recorded"]["seconds"] - p["logged_s"]) for p in kept),
                   after_window=sum(p["logged_s"] > p["window_s"] for p in kept),
                   effect={k: _mean(p["effect"][k] for p in kept) for k in MEASURES})
    for side in ("recorded", "alternative"):
        summary[side] = {k: sum(p[side][k] for p in pulls) for k in ("deaths", "unfinished", "shorter", "longer")}
    return dict(reaction_s=reaction, pulls=pulls, summary=summary)


def _number(x):
    return "-" if x is None else f"{x:.2f}"


def _change(row, key):
    value, noise = row["effect"][key], row["noise"][key]
    if value is None:
        return "-"
    scale = 100 if key == "lowest" else 1
    return f"{value * scale:+.2f}" + (f" ± {noise * scale:.2f}" if noise is not None else "")


def report(doc):
    pulls, summary = doc["pulls"], doc["summary"]
    lines = ["# Fight length with your casts and Auto", "",
             f"{summary['compared']} of {len(pulls)} replayable pulls have paired kills. "
             f"Both trials finished alive on {summary['paired']} of {summary['trials']} simulated pairs. "
             f"The last logged killing blow came after your last exchange on {summary['after_window']} "
             "of the compared pulls.", "",
             f"Auto starts at your first action with a reaction delay of {doc['reaction_s']:.3f} s after the global "
             "cooldown. Both sides open at the recorded mana and start no new casts after your last "
             "exchange. Swings, active effects and modeled healing continue. Each enemy receives the recorded hits "
             "from others, then their average effective damage per second on that enemy if it lives longer.", "",
             "Only trials where both plans kill every tracked enemy and survive contribute to paired means. "
             "Player deaths and unfinished fights count over all trials. Shorter and longer compare each paired "
             "kill with the last logged killing blow.", "",
             "| Plan | Player deaths | Unfinished | Shorter | Longer |",
             "|---|---:|---:|---:|---:|"]
    for name, key in (("Your casts", "recorded"), ("Auto", "alternative")):
        s = summary[key]
        lines.append(f"| {name} | {s['deaths']} | {s['unfinished']} | {s['shorter']} | {s['longer']} |")
    if summary["compared"]:
        lines += ["", f"The mean absolute error in the final kill time with your casts was "
                  f"{_number(summary['last_kill_mae_s'])} s. Each pull counts once. "
                  f"Auto changed mean duration by {summary['effect']['seconds']:+.2f} s and damage taken "
                  f"by {summary['effect']['taken']:+.2f} per compared pull."]
    lines += ["", "Changes are Auto minus your casts. The ± values give twice the standard error over paired "
              "rolls. They omit model error. A dash means unavailable. Health is the change in percentage points "
              "at the lowest point of the pull.", "",
              "| Pull | Paired / tried | Logged kill (s) | Your casts (s) | Auto (s) | Change (s) | "
              "Swings at you | Damage taken | Health | Threat | Damage dealt | Ending mana | Exclusion |",
              "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|"]
    for row in pulls:
        fields = [str(row["index"]), f"{row['paired']} / {row['trials']}", _number(row["logged_s"]),
                  _number(row["recorded"]["seconds"]), _number(row["alternative"]["seconds"])]
        fields += [_change(row, k) for k in ("seconds", "swings", "taken", "lowest", "threat", "dealt", "mana_end")]
        lines.append("| " + " | ".join(fields + [row["reason"] or ""]) + " |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("session")
    parser.add_argument("zone")
    parser.add_argument("--work", type=Path, default=run_predictions.WORK, help="history, export and rotation folder")
    parser.add_argument("--runs", type=int, default=disagreement_report.RUNS, help="paired trials per pull")
    parser.add_argument("--out", type=Path, help="write the Markdown report here instead of printing it")
    parser.add_argument("--json", type=Path, help="also write per-enemy and paired estimates as JSON")
    args = parser.parse_args(argv)
    if args.runs < 1:
        parser.error("--runs must be positive")
    if args.out and args.json and args.out.resolve() == args.json.resolve():
        parser.error("Use distinct paths for --out and --json.")
    try:
        pairs, orders, _ = load_cases(args.session, args.zone, args.work, args.runs)
        doc = document(with_tails(pairs, args.session, args.work), orders)
        if args.out:
            write_atomic(args.out, report(doc))
        else:
            print(report(doc), end="")
        if args.json:
            write_atomic(args.json, json.dumps(doc, allow_nan=False, indent=2) + "\n")
    except (fpl_common.Stop, OSError, ValueError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
