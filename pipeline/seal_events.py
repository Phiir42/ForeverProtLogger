"""Live seal choices for a single enemy, using the same character and healer as the event orders."""
from dataclasses import replace
from itertools import product

from model import ability_formulas as af
from pipeline.enemy_lifetimes import death_duration
from pipeline import live_encounters as le
from model import pull_sim as ps
from pipeline import pull_replay as replay
from model.pull_rules import CRUSADER, FURY, WISDOM, JUDGEMENTS, SEALS

from pipeline.seal_grid import LIVE_BANDS, LIVE_SECONDS, LIVE_MANA_MARGIN


class SealPolicy(ps.Priority):
    """Keep the band's order after the single opening seal and Judgement. State belongs to each trial."""

    def __init__(self, order, reserve, spells, plan):
        base = replay.policy_for(order, reserve, spells)
        self.plan = plan
        self.opening = CRUSADER if plan == "Crusader" else WISDOM if plan != "Fury" else None
        core = tuple(n for n in order if n not in SEALS or n == FURY)
        if FURY not in core:
            core = (*core, FURY)
        self.normal = ps.Priority(core, reserve=base.reserve)
        # RotationAdvice.sealOrder gives the opening seal, its Judgement and the reseal precedence.
        prefix = (self.opening, *JUDGEMENTS, FURY) if self.opening else ()
        super().__init__(tuple(dict.fromkeys((*prefix, *core))), reserve=base.reserve)

    def __call__(self, sim, *, on_choice=None):
        if self.opening and not sim.seal_up(self.opening) and any(n == self.opening for _, n in sim.casts):
            return self.normal(sim, on_choice=on_choice)
        return super().__call__(sim, on_choice=on_choice)

    def wants(self, sim, name, *, check_mana=True):
        if not super().wants(sim, name, check_mana=check_mana):
            return False
        left = sim.enc.max_seconds - sim.now
        if name == self.opening:
            if any(n == name for _, n in sim.casts):
                return False
            # RotationAdvice.lua requires time to judge Crusader and a low mana reading for Late.
            if name == CRUSADER:
                return left >= 15
            if self.plan == "Late":
                return sim.seal_up(FURY) and sim.mana <= .30 * sim.max_mana and left >= 15
        if name == FURY and sim.seal_up(WISDOM):
            if not sim.wisdom_on_target():
                return False
            # Hold and Late keep Wisdom until half mana or the last five seconds (RotationAdvice.lua).
            if self.plan in ("Hold", "Late") and sim.mana < .50 * sim.max_mana and left > 5 + ps.EPS:
                # A switch at five seconds remaining can fall between swings.
                sim.wake_at(sim.enc.max_seconds - 5)
                return False
        return True


def judged(casts, seal, duration):
    """A missed Judgement is still an attempt. Its missing debuff is already reflected in the trial."""
    active, expires = None, 0.0
    for time, name in casts:
        if name in SEALS:
            active, expires = name, time + duration
        elif name in JUDGEMENTS and active == seal and time < expires:
            return True
    return False


def score(case, policy, mana_value, runs, seed, *, prepaid=0):
    sheet, enc, start = case
    results = ps.simulate(sheet, enc, start, policy, runs=runs, seed=seed)
    if policy.opening and not all(judged(r.casts, policy.opening, sheet.seal_seconds) for r in results):
        return None
    cost = ps.run_stats(le.survival_costs(results, enc, sheet.char["HP"]))
    spent = sum(prepaid + start.mana - r.mana_end for r in results)
    seconds = sum(death_duration(r, enc) for r in results)
    return dict(best=policy.plan, survival=cost["mean"], survival_se=cost["se"], spend=spent / runs,
                value=(sum(r.threat for r in results) - mana_value * spent) / seconds,
                dps=sum(sum(r.damage_by_source.values()) for r in results) / seconds)


def pick(case, policies, mana_value, runs, seed):
    rows = [row for p in policies if (row := score(case, p, mana_value, runs, seed)) is not None]
    winner = le.select(rows)
    # The live grid interpolates between readings. Keep the existing one percent mana margin over Fury.
    margin = case[0].char["MANA"] * LIVE_MANA_MARGIN
    return winner["best"] if rows[0]["spend"] - winner["spend"] >= margin else "Fury"


# Two blocks of four trials per cell are a build-time judgement. Only alternatives get a second seed check.
def grid(sheet, fight, choice, boss, mana_value, runs=2 * le.TRIALS):
    """Each cell fixes remaining time, mana and active Fury. Recheck challengers on independent seeds."""
    policies = [SealPolicy(choice["priority"], choice["reserve"], sheet.spells, "Fury")]
    if boss and CRUSADER in sheet.spells:
        policies.append(SealPolicy(choice["priority"], choice["reserve"], sheet.spells, "Crusader"))
    if WISDOM in sheet.spells and (sheet.wisdom_seal_mana or sheet.wisdom_judged_mana):
        policies.extend(SealPolicy(choice["priority"], choice["reserve"], sheet.spells, name)
                        for name in ("Wisdom", "Hold", "Late"))
    low = replace(sheet, wisdom_seal_mana=sheet.wisdom_seal_mana / 2,
                  wisdom_judged_mana=sheet.wisdom_judged_mana / 2)
    rows = []
    for up, pct, seconds in product((False, True), LIVE_BANDS, LIVE_SECONDS):
        _, enc, start = le.healed(replay.described_pull(sheet, fight, 1, seconds, pct / 100))
        enc = replace(enc, mobs=(replace(enc.mobs[0], boss=boss),))
        start = replace(start, seal=FURY if up else None)
        # Reuse draws across nearby cells so that changing mana does not also change the enemy rolls.
        # RotationAdvice.sealOrder requires an affordable seal, Judgement and (unless holding) reseal now.
        judges = [sheet.spells[j].cost for j in JUDGEMENTS if j in sheet.spells]
        allowed = [policies[0]]
        for policy in policies[1:]:
            if not judges or (policy.plan == "Crusader" and seconds < 15):
                continue
            if policy.plan == "Late" and not (up and pct <= 30 and seconds >= 15):
                continue
            reseal = 0 if policy.plan in ("Hold", "Late") else sheet.spells[FURY].cost
            if start.mana >= sheet.spells[policy.opening].cost + min(judges) + reseal:
                allowed.append(policy)
        best = pick((sheet, enc, start), allowed, mana_value, runs, 0) if len(allowed) > 1 else "Fury"
        stable = best == "Fury" or pick((sheet, enc, start), allowed, mana_value, runs, runs) == best
        if stable and best not in ("Fury", "Crusader"):
            stable = pick((low, enc, start), allowed, mana_value, runs, 0) == best
        if stable and best != "Fury":
            # Recheck the proposed swap against Fury. Seven of nine Crusader choices on snapshot 249
            # reverted to Fury over 40 independent trials (archive validation/2026-12-16.md).
            pair = [p for p in allowed if p.plan in ("Fury", best)]
            stable = pick((sheet, enc, start), pair, mana_value, le.CONFIRM_RUNS, 2 * runs) == best
        rows.append(dict(up=up, percent=pct, seconds=seconds, best=best, stable=stable))
    return rows


def single_target(ch, band, seconds):
    """Event character and one target from the cumulative band at the given duration."""
    fight = dict(ch.fight, **band["fight"])
    fight.update(MOB_ARMOR=af.mob_armor(fight["MOB_LVL"]), N_MOBS=1, T_PULL=seconds)
    return replay.event_setup(ch, fight), fight


def history_grids(ch, cumulative, profiles):
    plans = {}
    for label in ("1 attacker", "Single boss"):
        band = (cumulative or {}).get("bands", {}).get(label)
        if not band:
            continue
        sheet, fight = single_target(ch, band, band["seconds"])
        if FURY not in sheet.spells or not any(n in sheet.spells for n in JUDGEMENTS):
            continue
        choice = profiles.get(label) or le.choice(band)
        rows = grid(sheet, fight, choice, label == "Single boss", cumulative["mana_value"])
        plans[label] = dict(live_rows=rows, pulls=band["pulls"], mana=sheet.char["MANA"])
    return plans


def precast(sheet, mana, seal):
    """Pay for one seal one global cooldown before contact. Keeping active Fury has no new cost."""
    if seal is None:
        return ps.Start(mana=mana, seal=FURY)
    spell = sheet.spells[seal]
    lead = spell.global_cooldown(seal, ps.gcd_scale(sheet.char))
    return ps.Start(mana=mana - spell.cost, seal=seal, seal_left=sheet.seal_seconds - lead, since_spend=lead)


def boss_opener(sheet, fight, choice, seconds, mana_value, runs=le.CONFIRM_RUNS, seed=0):
    """Compare paying for Crusader with paying for Fury and keeping Fury at each readable mana step."""
    spells = sheet.spells
    if CRUSADER not in choice["priority"] or not {FURY, CRUSADER, ps.JUDGE} <= spells.keys():
        return dict(seal=FURY)
    _, enc, _ = le.healed(replay.described_pull(sheet, fight, 1, seconds))
    enc = replace(enc, mobs=(replace(enc.mobs[0], boss=True),))
    # The seal was already cast before contact. Removing Crusader from the order prevents a second setup.
    policy = SealPolicy(choice["priority"], choice["reserve"], spells, "Fury")
    cost = max(spells[n].cost for n in (FURY, CRUSADER)) + spells[ps.JUDGE].cost
    points, held = {}, {}
    # RotationPanel.opener reads the two adjacent five-percent points, with and without active Fury.
    for pct in range(5, 101, 5):
        mana = sheet.char["MANA"] * pct / 100
        if mana < cost:
            continue
        # Use the same two independent batches as the event order search. A tie keeps Fury.
        winners = []
        for offset in (0, runs):
            rows = []
            for seal in (FURY, None, CRUSADER):
                start = precast(sheet, mana, seal)
                row = score((sheet, enc, start), policy, mana_value, runs, seed + offset, prepaid=mana - start.mana)
                rows.append(dict(row, seal=seal or FURY))
            winners.append([le.select([base, rows[2]])["seal"] for base in rows[:2]])
        points[pct], held[pct] = [a if a == b else FURY for a, b in zip(*winners)]
    return dict(seal=points.get(100, FURY), seconds=seconds, by_mana=points, with_fury=held)
