"""Paired alternatives for an ordered recording, with a separate mana balance in every run."""
from decimal import Decimal

import numpy as np

import encounter_trials as et
import rotation_conditions as rc
import rotation_theory as rt
from pull_chain import recovery_gap
from seal_planner import projected

RUNS = 512
RESERVE = .40
DRINK = .05


def _opening_delay(native):
    """Minimum remaining spirit delay in seconds at the start of the recorded pull."""
    if native.get("out5_s") is None or "spends" not in native or "duration_s" not in native:
        return 0
    # The parser counts seconds outside the five-second rule over the entire pull.
    # Subtract the known intervals after payments to isolate the opening interval.
    # If the first payment precedes recovery, the delay is known only up to that payment.
    times = (*native["spends"], native["duration_s"])
    later = sum(max(0, end - start - 5) for start, end in zip(times, times[1:]))
    return min(5, max(0, round(times[0] - (native["out5_s"] - later), 3)))


def gap(previous, current):
    return recovery_gap(previous, current, died=(previous or {}).get("died"),
                        last_spend=current.get("last_spend"), delay=current.get("initial_spirit_delay", 0))


def recover(balance, cap, seconds, passive, spirit, spirit_delay=5):
    """Return the next starting balance and additional seconds to reach the common floor."""
    available = np.minimum(cap, balance + passive*seconds + spirit*np.maximum(0, seconds-spirit_delay))
    missing = np.maximum(0, RESERVE*cap - available)
    return available+missing, missing/(cap*DRINK)


def paired(values):
    margin = 1.96*values.std(ddof=1)/np.sqrt(len(values))
    return f"{values.mean():+.2f} ± {margin:.2f}"


def run(ch, delta, sequence, counts, plan, n=RUNS):
    threat, wait, balance = np.zeros((3,n))
    death = np.zeros(n, bool)
    previous_dead = np.zeros(n, bool)
    combat = elapsed = 0
    for index, (saved, measured, pause, buff_mp5) in enumerate(sequence):
        duration = saved["length"]
        fight = {**{k:ch.fight[k] for k in rt.FIGHT_KEYS}, **measured,
                 "T_PULL":duration, "rotation_delta":delta}
        rules, ev = projected(ch, fight, saved.get("haste") or 1)
        a = ev["assumptions"]
        ev = dict(ev, passive_mana=ev["passive_mana"] + buff_mp5 / 5)
        cap = rules.max_mana
        # The export stores a decimal fraction. A 0.57 start at 100 mana must pay a 57-mana cast.
        opening = float(Decimal(str(cap)) * Decimal(str(saved["start_mana"])))
        opening_delay = saved.get("initial_spirit_delay", 0)
        if pause is None:
            balance = np.full(n, opening)
            delay = opening_delay
        else:
            balance, extra = recover(balance, cap, pause, ev["passive_mana"], rules.spirit_mana_per_second, delay)
            delay = np.maximum(0, delay-pause-extra)
            # Preserve the paired run indices. Only trials that died on the
            # immediately preceding pull need a fresh starting balance.
            if previous_dead.any():
                balance[previous_dead] = opening
                delay[previous_dead] = opening_delay
                extra[previous_dead] = 0
            wait += extra
            elapsed += pause
        choice = plan if plan in et.adaptive.plans(rules, measured["N_MOBS"]) else "Downrank"
        oil = ((saved.get("weapon_enchant") or {}).get("start") or {}).get("name") == "Shadow Oil"
        stack = (a["STACKING_STA"]+delta.get("Stacking Stamina",0))*a["HP_PER_STA"]*a["KINGS"]
        trial = et.simulate(rules, ev, duration, balance/cap, (), counts, stack, oil,
                            n=n, seed=et.SEED+index, plan=choice, spirit_delay=delay, starting_mana=balance)
        delay = trial["spirit_delay"]
        threat += trial["tps"]*duration
        previous_dead = trial["dead"]
        death |= previous_dead
        balance = trial["mana"]
        combat += duration
        elapsed += duration
    return dict(tps=threat/combat, rate=threat/(elapsed+wait), wait=wait, death=death, end=balance)


def describe(data, db, consts, matched, *, traces=None):
    ch, counts = et.character(data, db, consts)
    previous = None
    sequence = []
    addons = {p["id"]:p for p in rt.gear.fe.recorded_pulls(db)}
    info = db.get("buff_info", {})
    for saved, native in sorted(matched, key=lambda pair:pair[0]["start"]):
        measured, _, _ = rt.gear.encounter_inputs([(saved,native)],consts)
        pulls = [addons[k] for k in saved["addon_ids"] if k in addons]
        buffs = rc._pull_buffs(pulls,saved,info,consts)
        buff_mp5 = rc.blessing_mp5(buffs,ch.snap,info,pulls)
        if buffs and "Camp Benefits" in buffs:
            # Use only the start aura and the saved Mana Well tooltip as evidence.
            camp, _ = rc._camp_rate(buffs, ch.snap, info, {"inside": {"positive_steps": {}}})
            buff_mp5 += 5 * (camp or 0)
        trace = (traces or {}).get((saved["log"], saved["index"]), {})
        last = (trace.get("carry_in") or {}).get("last_spend")
        delay = _opening_delay(native) if last is None else max(0, 5 + last)
        saved = dict(saved, died=native.get("health", {}).get("died", False),
                     last_spend=last, initial_spirit_delay=delay)
        sequence.append((saved, measured, gap(previous, saved), buff_mp5))
        previous = saved
    choices = [(name, clone, delta, "Retry Fury") for name, clone, delta in et.variants(ch)]
    for strategy in ("Delay","Downrank","Judge Wisdom","Hold Wisdom","Late Wisdom"):
        choices.append(("Equipped", ch, {}, strategy))
    chains = sum(pause is None for _,_,pause,_ in sequence)
    lines = ["", "## Dungeon alternatives", "",
             f"{len(sequence)} matched pulls in {chains} continuous sequence{'s' if chains != 1 else ''}. Each setup runs {RUNS} times "
             "with paired attack rolls. Enemy statistics, target counts, haste, fight lengths and gaps come "
             "from each recorded pull, with model defaults for missing statistics. This simulation uses "
             "new cast decisions, including on pulls where recorded cast replay failed.",
             "", "Each sequence starts at the recorded mana percentage. The last recorded payment sets the opening "
             "spirit delay. If its time is missing, the model uses the minimum delay implied by time outside "
             "the five-second rule. Mana and its timer carry forward. "
             "Recorded deaths and payments identified between pulls start new sequences. Gaps allow passive recovery "
             "and spirit five seconds after payment. Passive recovery includes confirmed Mana Well and Warchief's "
             "Blessing income. Extra drinking assumes a net 5% of maximum mana per second until 40%. "
             "Health and cooldowns reset each pull. A simulated death stops threat for that pull. That trial uses "
             "the next recorded opening state without extra drinking or a resurrection penalty. "
             "Death risk counts runs with any death without external healing. Wisdom plans use Downrank "
             "when Wisdom is unavailable or the pull has multiple attackers. Gear and talent variants use Retry Fury.",
             "", "Elapsed TPS includes gaps and extra drinking. Positive seconds saved mean less extra drinking "
             "than equipped Retry Fury. Intervals describe 95% Monte Carlo uncertainty in paired means. "
             "Recorded gaps already include any actual rests. No change to clear time is inferred.", "",
             "| Setup | Plan | Combat TPS | Elapsed TPS | Δ elapsed TPS | Extra drink (s) | Seconds saved | "
             "Any death | Final mana |", "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for index,(name,clone,delta,plan) in enumerate(choices):
        result = run(clone,delta,sequence,counts,plan)
        if not index:
            base = result
        change = paired(result["rate"]-base["rate"]) if index else "—"
        saved = paired(base["wait"]-result["wait"]) if index else "—"
        lines.append(f"| {name} | {plan} | {result['tps'].mean():.1f} | {result['rate'].mean():.1f} | "
                     f"{change} | {result['wait'].mean():.1f} | {saved} | {result['death'].mean():.1%} | "
                     f"{result['end'].mean():.0f} |")
    return "\n".join(lines)+"\n"
