"""Compare the pull simulator's Emerald Dragon Whelp (Dragon's Call) with wowsims/forever's EV-0021 log, and show what
wowsims' own spell timing (every slot cast) predicts against the same log.

Usage: python -m research.whelp_check [--summons 2000]

One summon is played per pull: the proc is made sure on the first landed hit and its cooldown longer than the pull,
against one enemy that cannot die, so every summon lasts its full 15 s as EV-0021's 16 clean summons did. The enemy
is level 57 with 3,000 armor; EV-0021 does not give its enemies' armor (its glancing reads 57 to 58).
"""
import argparse
from dataclasses import replace
from statistics import mean

from model import forever_prot_weights_model as m
from model import guardians as gd
from model import item_effects
from model import pull_sim as ps

LINE = "Chance on hit: Calls forth an Emerald Dragon Whelp to protect you in battle for a short period of time."
LOG = dict(spits=2.31, swings=2.94, damage=665.0)       # EV-0021, clean full summons of the level 57 log


def sheet(guardian):
    a = dict(m.ASSUMPTIONS, OWN_MISS=0.0, MOB_DODGE=0.0, MOB_PARRY=0.0)
    procs = ps.item_procs(item_effects.with_known_rate(item_effects.parse(LINE), 10847), 2.5)
    procs = tuple(replace(p, chance=1.0, cooldown=10 ** 4, guardian=guardian) for p in procs)
    return ps.Setup(char=dict(m.CHAR, HP=10 ** 6), talents=dict(m.TALENTS), values=a, spells={},
                    table=ps.fixed_table(a), item_procs=procs)


def summons(guardian, n, level=57, armor=3000.0):
    enc = ps.Encounter(mobs=(ps.Mob(level=level, armor=armor, hp=10 ** 8, swing=100.0),), max_seconds=40)
    results = [ps.Pull(sheet(guardian), enc, ps.Start(mana=10 ** 4), seed=s).run() for s in range(n)]
    return dict(spits=mean(r.counts.get("guardian_spits", 0) for r in results),
                swings=mean(r.counts.get("guardian_swings", 0) for r in results),
                damage=mean(r.damage_by_source["guardian"] for r in results))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--summons", type=int, default=2000)
    args = p.parse_args(argv)
    ours = summons(gd.EMERALD_DRAGON_WHELP, args.summons)
    theirs = summons(replace(gd.EMERALD_DRAGON_WHELP, spit_share=1.0), args.summons)
    print("| A full summon | EV-0021 log | This simulator | Every slot cast (wowsims' timing) |")
    print("|---|---:|---:|---:|")
    for key, label in (("spits", "Acid Spits"), ("swings", "Swings"), ("damage", "Damage")):
        print(f"| {label} | {LOG[key]:g} | {ours[key]:.2f} | {theirs[key]:.2f} |")


if __name__ == "__main__":
    main()
