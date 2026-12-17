"""Compare simulated outcomes with recorded damage, mana, threat and healing."""
from collections import Counter
import statistics
import re
import typing

from pipeline import forecast_accuracy
from model import pull_sim as ps
from model.pull_sim import FURY, SHIELD
from pipeline.replay_defense import NO_ROLL, hidden_blocks
from pipeline import replay_mana
from pipeline import rotation_observations as observations


# The combat log's name for the damage of each modeled source. Anything else you deal is "other".
SOURCE_OF = {"Melee": "white", "Seal of Fury": "seal", "Judgement of Fury": "judgement", "Holy Strike": "holy_strike",
             "Consecration": "consecration", "Holy Shield": "holy_shield", "Retribution Aura": "ret_aura",
             "Mithril Shield Spike": "shield_spike", ps.HAMMER: "hammer", ps.GRAVE: "grave",
             "Windfury Totem": "party", "Windfury Attack": "party", "Thorns": "party"}
SOURCE_NAMES = dict(white="White swings", seal="Seal of Fury", judgement="Judgement", holy_strike="Holy Strike",
                    consecration="Consecration", holy_shield="Holy Shield", ret_aura="Retribution Aura",
                    shield_spike="Shield spike", hammer=ps.HAMMER, grave=ps.GRAVE, party="Windfury Totem and Thorns",
                    other="Other")
# Absorbs on you that are not Seal of Fury's: a pull with one of them is left out of the absorb comparison.
OTHER_ABSORBS = ("Power Word: Shield", "Templar's Bulwark", "Sacred Shield", "Mana Shield", "Ice Barrier")

def recorded_heals(trace):
    """Only include the pull itself, even when the trace extends past its end."""
    return [h for h in trace.get("self_heals", ()) if h["amount"] > 0 and 0 <= h["t"] <= trace["length"]]


def observed_ogre(trace, effect):
    """Integrate recorded charges over time, including stacks already up at the opening."""
    if effect is None:
        return {}
    last = area = gains = 0
    stacks, expires = effect.stacks, effect.duration - effect.age
    for aura in trace["aura_events"]:
        if aura["name"] != "Ogre Dominance":
            continue
        when = aura["t"]
        area += stacks * max(0, min(when, expires) - last)
        if aura["event"] in ("applied", "applied_dose"):
            gains += 1
        if aura["event"] == "removed":
            stacks = 0
        elif not aura.get("charges"):
            return {}
        else:
            stacks = aura["charges"]
        last, expires = when, when + effect.duration
    return dict(gains=gains, seconds=area + stacks * max(0, min(trace["length"], expires) - last))


def _damage_by_source(trace, setup):
    """(damage dealt by pull_sim source, the same split by Righteous Fury state when it changed in the pull or None)."""
    damage = dict.fromkeys(ps.SOURCES, 0.0)
    by_fury: dict[bool, Counter[str]] | None = {True: Counter(), False: Counter()} if setup.fury_changes else None
    for e in trace["damage"]:
        source = SOURCE_OF.get(e["name"], "other")
        damage[source] += e["amount"]
        if by_fury:
            active = setup.righteous_fury
            for when, on in setup.fury_changes:
                if when <= e["t"]:
                    active = on
            by_fury[active][source] += e["amount"]
    return damage, by_fury


def _early_shield_ends(trace, setup):
    """Holy Shield's last charge is logged as the aura's removal: removals that come before its duration is up."""
    shield_ends, applied = 0, None
    for a in trace["aura_events"]:
        if a["name"] == SHIELD and a["event"] in ("applied", "refresh"):
            applied = a["t"]
        elif a["name"] == SHIELD and a["event"] == "removed":
            if applied is not None and a["t"] - applied < setup.shield_seconds - 0.2:
                shield_ends += 1
            applied = None
    return shield_ends


def _aura_count(trace, name, events):
    return sum(1 for a in trace["aura_events"] if a["name"] == name and a["event"] in events)


def _named_hits(trace, name):
    return sum(1 for e in trace["damage"] if e["name"] == name)


def _absorb_totals(trace):
    """(Light's Fury absorbed, Holy Bulwark absorbed), both None for a timeline without absorb rows."""
    if "absorbs" not in trace:
        return None, None
    totals: Counter[str] = Counter()
    for row in trace["absorbs"]:
        totals[row["name"]] += row["amount"]
    return totals["Light's Fury"], totals[ps.BULWARK]


def _swing_outcomes(trace):
    swings = [e for e in trace["incoming"] if e.get("miss_type") not in NO_ROLL]
    landed = [e for e in swings if e["event"] == "SWING_DAMAGE"]
    missed = Counter(e.get("miss_type") for e in swings if e["event"] == "SWING_MISSED")
    return swings, landed, missed


def observed(trace, setup):
    """What the log shows for one pull, in the simulator's terms."""
    damage, by_fury = _damage_by_source(trace, setup)
    swings, landed, missed = _swing_outcomes(trace)
    refunds = [e for e in trace["mana_changes"] if e["name"] == "Shield Specialization"]
    mana_end, mana_exclusion = forecast_accuracy.ending_mana(trace, setup.char["MANA"])
    absorbed, bulwark = _absorb_totals(trace)
    other_absorb = sorted({a["name"] for a in [*trace["carry_in"]["auras"], *trace["aura_events"]]
                           if a["name"] in OTHER_ABSORBS})
    # A full absorb hides a block. Spike and Holy Shield damage or an isolated
    # Redoubt charge loss can identify it.
    full_blocks = missed.get("BLOCK", 0) + len(hidden_blocks(trace))
    # Reckoning's extra attacks land in the same instant as the swing that releases them.
    times = sorted(e["t"] for e in trace["melee"])
    extra = sum(1 for a, b in zip(times, times[1:]) if b - a < 0.05)
    heals = recorded_heals(trace)
    return dict(
        damage=damage, damage_by_fury=by_fury,
        self_healing=sum(h["amount"] - h["over"] for h in heals) if heals else None,
        resolve=trace.get("resolve", {}) if setup.resolve else None,
        ogre=observed_ogre(trace, setup.ogre),
        melee=sum(e["amount"] for e in landed),
        other=sum(e["amount"] for e in trace["incoming_damage"]
                  if not e["event"].startswith("SWING") and not e.get("miss_type")),
        absorbed=absorbed, bulwark=bulwark,
        blocks=sum(1 for e in landed if e["blocked"]) + full_blocks,
        miss=missed.get("MISS", 0), dodge=missed.get("DODGE", 0), parry=missed.get("PARRY", 0),
        swings_out=len(trace["melee"]), extra_attacks=extra,
        redoubt=_aura_count(trace, "Redoubt", ("applied", "refresh")),
        shield_blocks=_aura_count(trace, SHIELD, ("removed_dose",)) + _early_shield_ends(trace, setup),
        crits=sum(1 for e in swings if e.get("crit")), swings=len(swings),
        refunds=len(refunds), refund_mana=sum(e["amount"] for e in refunds),
        mana_end=mana_end, mana_exclusion=mana_exclusion, other_absorb=other_absorb,
        shield_hits=_named_hits(trace, SHIELD), seal_hits=_named_hits(trace, FURY))


def observed_threat(obs, setup, *, include_other=False):
    """Apply the same aura timeline to recorded damage as to the simulated hits."""
    groups = obs.get("damage_by_fury") or {setup.righteous_fury: obs["damage"]}
    total = 0.0
    for active, amounts in groups.items():
        mult = ps.threat_multipliers(setup, active)
        total += sum(amount * mult[source] for source, amount in amounts.items()
                     if include_other or source in COMPARABLE)
    return total


# Item procs and healing affect the simulated pull. Only compare sources the parser identifies on both sides.
COMPARABLE = tuple(s for s in ps.SOURCES if s in SOURCE_OF.values())


def comparable_total(amounts):
    return sum(amounts.get(s, 0.) for s in COMPARABLE)


MEASURES = (
    ("Modeled threat", None, lambda r: comparable_total(r.threat_by_source)),
    ("Damage dealt", lambda o: comparable_total(o["damage"]), lambda r: comparable_total(r.damage_by_source)),
    *((SOURCE_NAMES[s], (lambda o, s=s: o["damage"][s]), (lambda r, s=s: r.damage_by_source[s])) for s in COMPARABLE),
    ("Melee damage taken", lambda o: o["melee"], lambda r: r.taken["melee"]),
    ("Effective healing from recorded self-heals", lambda o: o["self_healing"],
     lambda r: r.healing.get("self", 0) - r.healing.get("self_over", 0)),
    ("Resolve heals", lambda o: o["resolve"].get("count", 0) if o["resolve"] is not None else None,
     lambda r: r.healing.get("resolve_procs", 0)),
    ("Resolve gross healing", lambda o: o["resolve"].get("gross", 0) if o["resolve"] is not None else None,
     lambda r: r.healing.get("resolve", 0)),
    ("Resolve effective healing", lambda o: o["resolve"].get("effective", 0) if o["resolve"] is not None else None,
     lambda r: r.healing.get("resolve", 0) - r.healing.get("resolve_over", 0)),
    ("Ogre Dominance gains", lambda o: o["ogre"].get("gains"), lambda r: r.counts.get("ogre_gains", 0)),
    ("Ogre Dominance stack-seconds", lambda o: o["ogre"].get("seconds"), lambda r: r.counts.get("ogre_seconds", 0)),
    ("Your white swings", lambda o: o["swings_out"], lambda r: r.counts["swings_out"]),
    ("Reckoning attacks", lambda o: o["extra_attacks"], lambda r: r.counts["extra_attacks"]),
    ("Blocks", lambda o: o["blocks"], lambda r: r.counts["block"]),
    ("Enemy misses", lambda o: o["miss"], lambda r: r.counts["miss"]),
    ("Dodges", lambda o: o["dodge"], lambda r: r.counts["dodge"]),
    ("Parries", lambda o: o["parry"], lambda r: r.counts["parry"]),
    ("Crits taken", lambda o: o["crits"], lambda r: r.counts["crit"]),
    ("Redoubt procs", lambda o: o["redoubt"], lambda r: r.counts["redoubt"]),
    ("Holy Shield blocks", lambda o: o["shield_blocks"], lambda r: r.counts["shield_blocks"]),
    ("Absorbed by Light's Fury", lambda o: o["absorbed"], lambda r: r.taken["absorbed"]),
    ("Absorbed by Templar's Bulwark", lambda o: o["bulwark"], lambda r: r.taken["bulwark"]),
    ("Shield Specialization refunds", lambda o: o["refunds"], lambda r: r.counts["refunds"]),
    ("Mana at the end", lambda o: o["mana_end"], lambda r: r.mana_end),
)


def compare(obs, results, setup, encounter, start):
    """Per measure: the log's value and the simulated mean, standard deviation and 5th-95th percentile range."""
    rows = {}
    for label, seen, run in MEASURES:
        if seen is None:  # Modeled threat also needs the character setup.
            value = observed_threat(obs, setup)
        else:
            value = seen(obs)
        samples = [run(r) for r in results]
        stats = ps.run_stats(samples)
        # A single observed fight is one draw. Compare each simulated draw to the mean of all the others.
        if len(samples) > 1:
            stats["expected_absolute_error"] = sum(abs(x - stats["mean"]) for x in samples) / (len(samples) - 1)
        rows[label] = dict(log=value, **stats)
    return rows


SAME_SESSION = 6 * 3600   # a snapshot taken up to this long before a pull counts as that pull's sheet (judgement)


def _measure_summary(rows):
    log, sim = sum(r["log"] for r in rows), sum(r["mean"] for r in rows)
    errors = [abs(r["mean"] - r["log"]) for r in rows]
    inside = sum(1 for r in rows if r["p5"] - 1e-9 <= r["log"] <= r["p95"] + 1e-9)
    # how far the log is from the simulated mean, in simulated standard deviations (1 if the spread is right)
    z = [(r["log"] - r["mean"]) / r["sd"] for r in rows if r["sd"] > 0]
    expected = None
    if log and all("expected_absolute_error" in r for r in rows):
        expected = sum(r["expected_absolute_error"] for r in rows) / log
    return dict(pulls=len(rows), log=log, sim=sim, expected_error=expected,
                      bias=(sim / log - 1) if log else None,
                      error=sum(errors) / log if log else None, inside=inside / len(rows),
                      z_rms=(sum(v * v for v in z) / len(z)) ** 0.5 if z else None)


def summarize(pulls):
    """Per measure over the replayed pulls: totals, the simulation's bias, the typical error of one pull and the
    share of pulls whose logged value is inside the simulated 5th-95th percentile range."""
    out = {}
    for label, _, _ in MEASURES:
        rows = [p["rows"][label] for p in pulls if "rows" in p and p["rows"][label]["log"] is not None]
        if not rows:
            continue
        out[label] = _measure_summary(rows)
    return out


def party_healing_lines(controlled):
    """Use the same pulls in all three columns for each measure."""
    groups: dict[str, list[list[float]]] = {
        "Lowest health (percentage points)": [], "Effective self-healing (health)": [],
    }
    for pull in controlled:
        fixed = pull["swing_check"]
        party = fixed.get("party")
        if not party:
            continue
        health = pull.get("health") or {}
        if health.get("log_min") is not None:
            values = health["simulated_min"]["mean"], fixed["lowest"], party["lowest"]
            groups["Lowest health (percentage points)"].append([100 * abs(v - health["log_min"]) for v in values])
        heals = pull["rows"]["Effective healing from recorded self-heals"]
        if heals["log"] is not None:
            values = heals["mean"], fixed["self_healing"], party["self_healing"]
            groups["Effective self-healing (health)"].append([abs(v - heals["log"]) for v in values])
    if not any(groups.values()):
        return []
    lines = ["", "### Party healing and overheal", "",
             "Mean absolute error per pull. The last column uses recorded party heal times and gross amounts "
             "instead of the reactive healer. The simulation still calculates overheal and stops healing after death. "
             "The lowest logged health can miss a dip between readings.", "",
             "| Measure | Pulls | Normal replay | Fixed swings | Fixed swings and party heals |",
             "|---|---:|---:|---:|---:|"]
    for label, errors in groups.items():
        if errors:
            cells = " | ".join(f"{statistics.mean(values):.2f}" for values in zip(*errors))
            lines.append(f"| {label} | {len(errors)} | {cells} |")
    return lines


def weapon_lines(pulls):
    checked = [p for p in pulls if "weapon_check" in p]
    if not checked:
        return ["", "No matched weapon ranges for the weapon check."]
    lines = ["", "### Weapon damage without recorded hit sizes", "",
             f"{len(checked)} of {len(pulls)} pulls had a matched weapon. Both passes use the same seeds, "
             "recorded casts, enemy defenses and movement. The second uses the weapon tooltip and opening "
             "attack power without centering on the pull's landed swings. Attack power calibration can use "
             "other readings in this log.", "",
             "| Measure | Log | Normal replay | Weapon formula | Mean absolute error, normal | Mean "
             "absolute error, formula |",
             "|---|---:|---:|---:|---:|---:|"]
    for label in checked[0]["weapon_check"]["means"]:
        rows = [(p["rows"][label]["log"], p["rows"][label]["mean"], p["weapon_check"]["means"][label])
                for p in checked]
        totals = [sum(series) for series in zip(*rows)]
        errors = [statistics.mean(abs(row[i] - row[0]) for row in rows) for i in (1, 2)]
        lines.append(f"| {label} | " + " | ".join(f"{x:,.2f}" for x in totals + errors) + " |")
    return lines + [""]


def validation_lines(result, name):
    """Report lines comparing the pull simulator with the log for the replayed pulls: what the replay takes from the
    log, then per measure and per pull the simulated mean and 5th to 95th percentile against the recorded value."""
    values = "ability_formulas.py" if result["formulas"] else "the export's log values"
    done = [p for p in result["pulls"] if "rows" in p]
    sessions = result.get("history_sessions", 0)
    dual = sum(p.get("dual_wielders", 0) for p in done)
    weapons = (f"Off-hand flags and miss rates from {sessions} other sessions identify {dual} dual wielders here."
               if sessions else "No independent history available. All enemies use the one-weapon miss rate.")
    lines = [f"# Pull simulator against the log: {result['zone'] or name}", "",
             f"{len(done)} recorded pulls of snapshot #{result['snapshot']} (level {result['level']:g}), each replayed "
             f"{result['runs']} times. Ability damage from {values}.", "",
             weapons, "",
             "Taken from the log: the enemies, their levels, armor, arrival and death, the times of their swings "
             "and the size of their hits before armor, your casts, the stretches without your melee, who stood in "
             "Consecration, mana from outside and blocks of special attacks. The simulation rolls ordinary swings, "
             "including hits, misses, critical hits and blocks. It models procs, absorbs and mana refunds.", "",
             "Damage and modeled threat compare the same named damage sources on both sides. "
             "Item procs and healing still affect the fight but are outside those totals.", "",
             "| Measure | Log, comparable pulls | Simulated | Bias | Typical error per pull | Simulated "
             "variation | Pulls inside the 5-95% range |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    for label, s in result["summary"].items():
        variation = f"{s['expected_error']:.1%}" if s.get("expected_error") is not None else "n/a"
        bias = f"{s['bias']:+.1%}" if s["bias"] is not None else "n/a"
        error = f"{s['error']:.1%}" if s["error"] is not None else "n/a"
        lines.append(f"| {label} | {s['log']:,.0f} | {s['sim']:,.0f} | {bias} | {error} | {variation} | "
                     f"{s['inside']:.0%} of {s['pulls']} |")
    lines += ["", "Bias is the simulated total against the log's. The typical error is the sum over pulls of the "
              "distance between the simulated mean and the log, as a share of the log's total. "
              "Simulated variation uses the same "
              "denominator and compares each replay with the mean of the remaining replays. A pull's logged "
              "value should be inside the simulated 5-95% range about 90% of the time.", "",
              "## Each pull", "",
              "| Pull | Seconds | Enemies | Threat, log | Threat, simulated (5-95%) | Melee taken, log | "
              "Melee taken, simulated (5-95%) | Mana at the end, log | Mana, simulated (5-95%) |",
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for p in result["pulls"]:
        if "rows" not in p:
            lines.append(f"| {p['index']} | | | {p['skipped']} | | | | | |")
            continue
        t, m, e = (p["rows"][k] for k in ("Modeled threat", "Melee damage taken", "Mana at the end"))

        def cell(r):
            return f"{r['mean']:,.0f} ({r['p5']:,.0f}-{r['p95']:,.0f})"
        mana = f"{e['log']:,.0f}" if e["log"] is not None else "n/a"
        lines.append(f"| {p['index']} | {p['seconds']:.0f} | {p['enemies']} | {t['log']:,.0f} | {cell(t)} | "
                     f"{m['log']:,.0f} | {cell(m)} | {mana} | {cell(e)} |")
    lines += _absorb_lines(done)
    controlled = [p for p in done if "swing_check" in p]
    lines += _swing_check_lines(controlled)
    lines += party_healing_lines(controlled)
    lines += _sheet_lines(result, done)
    lines += _issue_lines(done)
    return lines


def _absorb_lines(done):
    """Shields from other players, Power Word: Shield, melee damage by absorb coverage, creature types and blocked
    special attacks."""
    lines = []
    lines += _shield_lines(done)
    lines += _type_and_special_lines(done)
    return lines


def _priest_absorbs(done):
    lines = []
    priest = [p for p in done if p.get("priest_absorbed") is not None]
    if priest:
        total = sum(sum(p["external_absorbs"].get(observations.PRIEST_SHIELD, {}).values()) for p in priest)
        predicted = sum(p["priest_absorbed"] for p in priest)
        lines += ["", f"Power Word: Shield on {len(priest)} pulls with known grants absorbed {total:,.0f} "
                  f"damage in the log and {predicted:,.0f} in the replay."]
    return lines


def _external_shields(external):
    lines = []
    if external:
        lines += ["", "### Shields from other players", "",
                  "The log reports damage after these shields. The replay models Power Word: Shield "
                  "only with a recorded grant or a known opening balance.",
                  "", "| Shield | Pulls | Melee absorbed | Other damage absorbed |", "|---|---:|---:|---:|"]
        for name in sorted({n for p in external for n in p["external_absorbs"]}):
            values = [p["external_absorbs"][name] for p in external if name in p["external_absorbs"]]
            lines.append(f"| {name} | {len(values)} | {sum(v['melee'] for v in values):,.0f} | "
                         f"{sum(v['other'] for v in values):,.0f} |")
    return lines


def _shield_lines(done):
    """Shields from other players, Power Word: Shield's absorbs in the log and the replay, and melee damage taken by
    the absorb coverage seen in the pull."""
    lines = []
    external = [p for p in done if p.get("external_absorbs")]
    lines.extend(_external_shields(external))
    lines.extend(_priest_absorbs(done))
    if external or any(p.get("other_absorbs") for p in done):
        lines += ["", "### Melee damage by absorb coverage", "",
                  "| Bulwark or other shield observed | Pulls | Log | Simulated | Bias | Typical "
                  "error | Simulated variation |",
                  "|---|---:|---:|---:|---:|---:|---:|"]
        for label, group in (
            ("Other player", external),
            ("Own or unattributed", [p for p in done if p.get("other_absorbs") and not p.get("external_absorbs")]),
            ("None observed", [p for p in done if not (p.get("other_absorbs") or p.get("external_absorbs"))]),
        ):
            row = summarize(group).get("Melee damage taken")
            if row and row["log"] and row["expected_error"] is not None:
                lines.append(f"| {label} | {len(group)} | {row['log']:,.0f} | {row['sim']:,.0f} | "
                             f"{row['bias']:+.1%} | {row['error']:.1%} | {row['expected_error']:.1%} |")
    return lines


def _type_and_special_lines(done):
    """Creature types recorded and blocked special attacks."""
    lines = []
    kinds: Counter[str] = Counter()
    for p in done:
        kinds.update(p.get("creature_types", {}))
    if kinds:
        enemies = sum(p["enemies"] for p in done)
        lines += ["", f"Creature types recorded for {sum(kinds.values())} of {enemies} replay enemies. "
                  f"English labels identified {kinds['Undead']} undead and {kinds['Demon']} demons. "
                  "Missing types remain unknown."]
    specials = sum(p.get("special_blocks", 0) for p in done)
    if specials:
        lines += ["", f"The replay uses {specials} recorded blocks of special attacks for charge use, refunds "
                  "and damage responses. The Blocks row counts ordinary swings. The Holy Shield blocks "
                  "row includes both."]
    return lines


def _swing_check_lines(controlled):
    """The second replay that fixes recorded enemy swing outcomes, against the normal replay."""
    lines: list[str] = []
    if not controlled:
        return lines
    fixed = sum(p["swing_check"]["fixed"] for p in controlled)
    unknown = sum(p["swing_check"]["unknown"] for p in controlled)
    contacts = sum(p["swing_check"].get("contacts", 0) for p in controlled)
    unblocked = sum(p["swing_check"].get("unblocked", 0) for p in controlled)
    lines += ["", "### Recorded enemy swing outcomes", "",
              f"The second replay fixes {fixed} outcomes and rolls {unknown} uncertain ones. "
              f"Of these, {contacts} full absorbs require contact but leave the block roll open. "
              f"For {unblocked} isolated absorbs with no spike response in a pull with a spike, "
              "the diagnostic assumes no block. It uses recorded critical flags and rolls for unresolved "
              "crushing blows. "
              "It still models mitigation, absorbs and procs. This checks damage after the hit table, "
              "not whether the predicted hit chances are right.", "",
              "| Measure | Pulls | Log | Normal replay | Fixed outcomes | Mean absolute error, normal "
              "| Mean absolute error, fixed |",
              "|---|---:|---:|---:|---:|---:|---:|"]
    for label, key in (("Melee damage taken", "melee"), ("Blocks", "blocks"), ("Holy Shield blocks", "shield_blocks"),
                       ("Shield Specialization refunds", "refunds"), ("Shield spike", "spike"),
                       ("Holy Shield", "shield"),
                       ("Effective healing from recorded self-heals", "self_healing"),
                       ("Ogre Dominance stack-seconds", "ogre_seconds")):
        matches = [(p["rows"][label], p["swing_check"][key]) for p in controlled
                   if key in p["swing_check"] and p["rows"][label]["log"] is not None]
        if not matches:
            continue
        normal = statistics.mean(abs(r["mean"] - r["log"]) for r, _ in matches)
        check = statistics.mean(abs(v - r["log"]) for r, v in matches)
        lines.append(f"| {label} | {len(matches)} | {sum(r['log'] for r, _ in matches):,.0f} | "
                     f"{sum(r['mean'] for r, _ in matches):,.1f} | {sum(v for _, v in matches):,.1f} | "
                     f"{normal:.2f} | {check:.2f} |")
    return lines


def _sheet_lines(result, done):
    """How the replay set the character: Ogre Dominance, lowest health, ending mana, weapon, crit, Iron Creed, Spirit
    regeneration and the fixed-return mana check."""
    lines = []
    lines += _ogre_and_health_lines(done)
    lines += _mana_and_weapon_lines(result, done)
    lines += _snapshot_value_lines(done)
    lines += _regen_lines(done)
    lines += replay_mana.exit_lines(done)
    return lines


def trial_lowest_stats(results):
    # The validation replay tracks health in every trial.
    return lowest_stats([typing.cast(float, r.lowest_share) for r in results])


def cast_issues(results):
    return Counter(f"{name}: {re.sub(r'^[0-9]+ mana short$', 'mana short', what)}"
                   for r in results for _, name, what in r.issues)


def lowest_stats(values: list[float]) -> dict[str, float]:
    """Compare each trial's minimum to the mean of the other trials on the same pull."""
    stats = ps.run_stats(values)
    if len(values) > 1:
        # x minus the mean of the other n-1 trials is n/(n-1) times x minus the full mean.
        stats["trial_error"] = sum(abs(x - stats["mean"]) for x in values) / (len(values) - 1)
    return stats


def _health_errors(paired):
    gaps = [h["simulated_min"]["mean"] - h["log_min"] for h in paired]
    lines = [f"Mean absolute difference from the log: {100 * statistics.mean(map(abs, gaps)):.2f} percentage "
             f"points of maximum health. Mean simulated minus logged minimum was {100 * statistics.mean(gaps):+.2f} "
             "points."]
    if not all("trial_error" in h["simulated_min"] for h in paired):
        return lines
    spread = statistics.mean(h["simulated_min"]["trial_error"] for h in paired)
    lines.append(f"Each trial differed from the mean of the other trials on its pull by {100 * spread:.2f} "
                 "points on average in absolute terms. This measures simulated variation within pulls.")
    return lines


def _health_outliers(done):
    lines = []
    for p in done:
        h = p.get("health")
        if not h or h["log_min"] is None or "trial_error" not in h["simulated_min"]:
            continue
        stats, low = h["simulated_min"], h["log_min"]
        if not stats["p5"] <= low <= stats["p95"]:
            lines.append(f"- {p['log']} pull {p['index']} reached {100 * low:.1f}% health. "
                         f"The simulated 5th to 95th percentiles were {100 * stats['p5']:.1f}% "
                         f"to {100 * stats['p95']:.1f}%.")
    return lines


def _opening_swing_lines(done):
    extra = [p for p in done if p.get("opening_swing")]
    if not extra:
        return []
    lines = ["", "Separate checks where the first landed swing implies full opening health. "
             "These pulls lack a recent opening reading and stay out of the error above."]
    for p in extra:
        h = p["opening_swing"]
        lines.append(f"- {p['log']} pull {p['index']}, starting at {h['maximum']} HP. "
                     f"Lowest recorded {100 * h['log_min']:.1f}%, "
                     f"simulated mean {100 * h['simulated_min']['mean']:.1f}%.")
    return lines


def _ogre_and_health_lines(done):
    """Ogre Dominance stack-seconds and lowest health against the log."""
    lines = []
    stacking = [p for p in done if p.get("opening_ogre") is not None and p["seconds"] > 0
                and p["rows"]["Ogre Dominance stack-seconds"]["log"] is not None]
    if stacking:
        rows = [(p["rows"]["Ogre Dominance stack-seconds"], p["seconds"]) for p in stacking]
        error = statistics.mean(abs(r["mean"] - r["log"]) / seconds for r, seconds in rows)
        carry = sum(p["opening_ogre"] > 0 for p in stacking)
        lines += ["", f"Ogre Dominance was active at the start of {carry} of {len(stacking)} comparable pulls. "
                  "Stack-seconds count each active stack for each second it lasts. "
                  f"Mean absolute error in average stacks per pull was {error:.2f}. "
                  "The health replay still uses recorded maximum health."]
    health = [p["health"] for p in done if p.get("health")]
    paired = [h for h in health if h["log_min"] is not None]
    if health:
        lines += ["", f"Lowest health compared on {len(paired)} of {len(health)} pulls. The log's lowest reading "
                  "can miss a dip between samples. The simulation checks after every hit."]
        if paired:
            lines.extend(_health_errors(paired))
            lines.extend(_health_outliers(done))
        for reason, n in sorted(Counter(h["exclusion"] for h in health if h["exclusion"]).items()):
            lines.append(f"- {reason} ({n} pulls)")
    lines.extend(_opening_swing_lines(done))
    return lines


def _mana_and_weapon_lines(result, done):
    """Ending-mana exclusions and the weapon matched to the saved equipment."""
    lines = []
    excluded = Counter(p["mana_exclusion"] for p in done if p.get("mana_exclusion"))
    if excluded:
        lines += ["", "Ending mana uses direct readings in the last second after costs and gains. "
                  "Excluded from ending mana only: " + ", ".join(f"{k} ({v})"
                      for k, v in sorted(excluded.items())) + "."]
    equipped = sum(p.get("weapon_snapshot") is not None for p in done)
    if equipped:
        lines += ["", f"Matched the weapon's base speed and damage range to the saved equipment on {equipped} pulls. "
                  "With eight or more landed swings, the recorded mean sets the center of that range."]
    if result.get("check_weapon"):
        lines += weapon_lines(done)
    return lines


def _snapshot_value_lines(done):
    """Crit, block value and Iron Creed taken from the preceding snapshot."""
    lines = []
    buffed = sum(p.get("crit_snapshot") is not None for p in done)
    if buffed:
        lines += ["", f"Recorded melee and Holy crit with Rallying Cry on {buffed} pulls."]
    blocks = sum(p.get("block_value") is not None for p in done)
    if blocks:
        lines += ["", f"Block value from the preceding snapshot on {blocks} pulls. "
                  f"The export formula supplied the other {len(done) - blocks}."]
    ranks = Counter(p.get("creed_rank") for p in done)
    fallback = ranks.pop(None, 0)
    if ranks:
        counts = ", ".join(f"rank {r} on {n}" for r, n in sorted(ranks.items()))
        lines += ["", f"Iron Creed from the preceding snapshot ({counts}). "
                  f"{fallback} pulls used the export rank without a confirmed prior rank."]
    return lines


def _regen_lines(done):
    """Where Spirit regeneration came from, and the fixed-return mana check."""
    lines = []
    kinds = Counter((p.get("regen") or {}).get("kind") for p in done)
    lines += ["", f"Spirit regeneration from the snapshot taken before each pull on {kinds['before']} pulls, from the "
              f"nearest snapshot in time on {kinds['nearest']} with none in the {SAME_SESSION // 3600} hours before, "
              f"and from the export's sheet on {kinds[None]}."]
    checks = [(p["fixed_refund_mana"], p["rows"]["Mana at the end"]["log"]) for p in done
              if "fixed_refund_mana" in p and p["rows"]["Mana at the end"]["log"] is not None]
    total = sum(log for _, log in checks)
    if total:
        error = sum(abs(fixed - log) for fixed, log in checks) / total
        lines += ["", f"With recorded net Shield Specialization and Wisdom returns, absolute ending mana error "
                  f"is {error:.1%} across {len(checks)} pulls. This diagnostic holds return amounts and times fixed."]
    return lines


def _issue_lines(done):
    """Exits from replay_mana, recorded casts the simulated state refused, and notes."""
    lines = []
    issues: Counter[str] = Counter()
    for p in done:
        for k, v in p["issues"].items():
            issues[k] += v
    if issues:
        lines += ["", "Recorded casts the simulated state did not allow, per replay of all pulls: "
                  + "; ".join(f"{k} {v:.1f}" for k, v in issues.most_common()) + "."]
    notes = [f"pull {p['index']}: {n}" for p in done for n in p["notes"]]
    if notes:
        lines += ["", "Notes: " + "; ".join(notes) + "."]
    return lines
