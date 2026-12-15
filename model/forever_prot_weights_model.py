"""Stat-weight model v2 for Phiir (WoW: Forever Protection Paladin).

Version 3.3, 6 Dec 2026 (level 45 sheet; Reckoning lockout on blocks only, Holy Strike coefficient 0.43). Version 3: Adds mana: each pull, Holy Strike, Holy Shield and Seal of Fury go
on cooldown, then Judgement and Consecration are funded by threat per mana from the starting mana pool plus
Shield Specialization refunds and MP5. Adds Intellect, Spirit, MP5 and spell crit, and per-ability crit sizes.
(v2.2 added the TWO_ROLL test option.) Plain Python + numpy. Run: python forever_prot_weights_model.py
Change CHAR / FIGHT / TALENTS / ASSUMPTIONS as gear, level, talents and patches change, then rerun.
LOG = measured from Phiir's combat log of 5 Dec 2026 (Uldaman, after the 4 Dec tuning, 1,605 s of combat).

Method
- Survival: % change in time to die = ln(HP) - ln(net damage taken per second).
  Incoming swings are simulated so that Holy Shield charges, Redoubt and Reckoning interact;
  expected damage per swing is exact for each state, and only the state path (charges, procs) is sampled
  with fixed random numbers, so finite differences are free of noise.
- Threat: per-second threat from white swings (+ Reckoning extra attacks), Seal of Fury, Judgement of Fury,
  Holy Strike, Consecration, Holy Shield, Retribution Aura, Mithril Shield Spike, plus a constant for
  Touch of the Grave and Windfury Totem. Physical x1.8, Holy x2.7 (Righteous Fury, bonuses assumed to add).
- Weight = (% survival + LAM x % threat) per point, divided by the same for 1 Stamina.
"""
import math
from functools import lru_cache
import numpy as np

# Magic schools that resistance on gear reduces, with the model's stat names. FIGHT['MAG_<S>'] is the school's share
# of the non-swing damage you take (the `mag` term); CHAR['RES_<S>'] your resistance to it as recorded.
RES_SCHOOLS = ('FIRE', 'NATURE', 'FROST', 'SHADOW', 'ARCANE')
RES_STAT = {s: s.capitalize() + ' resistance' for s in RES_SCHOOLS}
RES_BY_STAT = {v: k for k, v in RES_STAT.items()}


def resist_mean(r, attacker_level):
    """Average share of a spell's damage resisted: 0.75 x R / (5 x attacker level), at most 75%. Classic's formula
    [C]; not yet checked on Forever. Level differences and binary spells (whole resists) keep the same average."""
    return min(0.75, 0.75 * max(0.0, r) / (5 * max(1, attacker_level)))

# ---- Character (7 Dec 2026, level 46, Krol'dok gear: Twilight Barrier, Zarmok's Plated Signet, Krol'dok Warplate 3-piece).
#      Sheet (7 Dec, Kings + Fortitude + Divine Spirit + camp: Enchanted Lute, Sharpening Wheel +20 Str, Mana Well 29 MP5):
#      HP 4796, mana 2099, Str 179, Agi 73, Sta 284, Int 81, Spi 126, AP 476, hit 4.5, crit 11.5, spell damage 67, Def 249,
#      dodge 6.3, parry 6.7, block 6 (log: 5.9), armor 4504, main hand 89-112.
#      In Krol'dok (log): HP 5411 with a warlock's Blood Pact, spell power 89 (sheet 67; +22 from a group/dungeon buff, source unidentified).
#      The model uses the in-dungeon HP and spell power, since the fight values come from that run.
CHAR = dict(LEVEL=46, HP=5411, ARMOR=4504, DEF=249, AP=476, SP=89, DODGE=6.3, PARRY=6.7, BLOCK=5.9,
            STR=179, HIT=4.5, CRIT=11.5, EXP=0.0, W_MIN=89, W_MAX=112, SPEED=1.9,
            W_SPEED=None,                 # the main-hand weapon's own swing time, where SPEED has haste in it; None: SPEED
            INT=81, SPI=126, HOLY_CRIT=None,   # % on the Holy school sheet, when present in a character export
            MANA=2099,
            MP5=29.0,                     # camp Mana Well; LOG: 6.6 mana/s inside the five-second rule (29/5 = 5.8)
            RES_FIRE=0, RES_NATURE=0, RES_FROST=0, RES_SHADOW=0, RES_ARCANE=0)   # snapshot UnitResistance (total)
# ---- Fight ----
FIGHT = dict(MOB_LVL=41,         # LOG Krol'dok 6 Dec: median attacker level 41 (Dec 5 Uldaman: 43)
             N_MOBS=5, MOB_SPEED=5.56,  # LOG: 5 attackers per pull, 0.90 swings/s landing on you (Dec 5: 3 mobs, 1.27/s)
             MOB_RAW_HIT=242,    # LOG: median pre-mitigation swing 242 (Dec 5: 164)
             PHYS_SHARE=0.876,   # LOG: non-swing damage (specials + spells) = 34 per incoming swing -> (1-P)/P x 242 = 34
             MOB_ARMOR=1849,     # LOG: median armor of mobs you hit
             BEHIND=0.14,        # LOG 5, 6 and 8 Dec: 13.6%, 13.9%, 13.7% of the swings at you came from outside
                                 # your front 180 degrees (12.3% over 49,798 swings in 22 logs; 9% to 16% by
                                 # log). Those are never dodged, parried or blocked: of 6,130 such swings 0.9%
                                 # were dodged, 0.8% parried and 1.7% blocked, against 6.4%, 6.2% and 24.7%
                                 # from the front.
             # share of the non-swing damage taken (1 - PHYS_SHARE part) by magic school; the rest is physical
             # specials, Holy or untyped. Measured per export; 0 here, so the default output has no resistance weights.
             MAG_FIRE=0.0, MAG_NATURE=0.0, MAG_FROST=0.0, MAG_SHADOW=0.0, MAG_ARCANE=0.0,
             # resistance worn during the logged pulls; None: the same as CHAR's
             LOG_RES_FIRE=None, LOG_RES_NATURE=None, LOG_RES_FROST=None, LOG_RES_SHADOW=None, LOG_RES_ARCANE=None)
# ---- Talents (0/24/12, 6 Dec 2026) ----
TALENTS = dict(
    REDOUBT_PROC=0.10,
    HOLY_SHIELD=True, HS_BLOCK=0.30,    # tooltip, against enemies in front of you. LOG 5, 6 and 8 Dec, front swings with
                                        # hidden blocks counted: +19.5+/-3.2, +32.6+/-2.6, +32.4+/-2.8 with Holy
                                        # Shield alone (5 Dec is low) and +53.1, +60.5, +55.0 with Redoubt as well
    HS_INTERVAL=10.0,                   # on cooldown (v3 rotation). LOG Dec 5: you cast it every 22.7 s
    REDOUBT_ANY_SWING=True,             # LOG 6-9 Dec: Redoubt procs on ~10% of ALL melee swings at you: hits 10.3%,
                                        # blocks 9.9%, misses 11.2%, dodges 8.3%, parries 10.7% (n 330-2,713 each);
                                        # False = only on swings that land (the tooltip's "damaging melee hit")
    REDOUBT=0.30,                       # tooltip, rank 5, against enemies in front of you. LOG 5, 6 and 8 Dec, front
                                        # swings with hidden blocks counted: +29.0+/-2.1, +29.7+/-1.7, +29.8+/-1.9.
                                        # Over all swings and the blocks the log shows it reads 19 to 26.
    RECK_BLOCK=0.32, RECK_CRIT=0.80,    # Reckoning 4/5 (level 46): ASSUMED linear from the 3/5 tooltip (24% block, 1.5 s lockout; 60% crit)
    TOUGHNESS=1.06,                     # 3/5
    SHIELD_SPEC=1.30,                   # 2/2, +30% to the shield's own block value only (sheet + log fit, v3.5)
    IMP_RF=0.12,                        # 3/3; LOG: hits land at 0.884 x the armor formula; applied BEFORE block (blocks stop full BV)
    HSTRIKE_THREAT=1.0,                 # Holy Strike's own threat multiplier (Iron Creed: +10% per rank; not taken on 6 Dec)
    TWO_ROLL=False,                     # True = block rolled separately on non-avoided swings (crits blockable).
                                        # LOG: 0 of 256 crits and 0 of 27 crushes taken were blocked across
                                        # 5 logs (~70 expected if two-roll), so the one-roll table stands.
)
# ---- Ability numbers and other assumptions ----
ASSUMPTIONS = dict(
    SHIELD_BV=21,          # Twilight Barrier 21 block. Shield Specialization x1.3 applies to it
    BV_FLAT=19,            # "+X block value of your shield" items: Dragon's Blood Necklace 8 + Zarmok's Plated Signet 11; ALSO x1.3
    BV_OFFSET=-2,          # LOG 6 Dec, exact integer blocks: 37 (Heart 17 + neck 8, Str ~138), 45 (Twilight 21 + 8), 59 (+ Signet 11, same AP).
                           # Signet step +14 = 11 x 1.3 at unchanged AP. Fit: BV = 1.3 x (items) + Str/20 - 2 (37.4 / 44.3 / 58.6; Dec 5 log 38.3).
                           # CHECK: 17 x 1.3 + 8 + Str/20 = 36.6 at Str 129 (sheet: 37) and 37.9 at Str 155 (Dec 5 log median: 38).
                           # Talent on everything (40.9/42.6) or on shield+necklace (39.0/40.2) fits neither.
    RF='mult', RF_ALL=0.80, RF_HOLY=0.90,  # Righteous Fury: all threat +80%, Holy threat "an additional 90%" (tooltip,
                                           # 6 Dec and 8-9 Dec; the 4 Dec tuning raised all threat from 33%).
                                           # RF='add': Holy x (1 + 0.8 + 0.9); 'mult': x (1.8 x 1.9)
                                           # LOG (threat_join.py, 31 Wailing Caverns pulls, 9 Dec): physical 1.805 +/-
                                           # 0.029, Holy 3.463 +/- 0.060 threat per damage, Holy 1.92 x physical:
                                           # 'mult' predicts 1.90, 'add' 1.50.
    SOF_BASE=20.8, C_SOF=0.093,         # LOG fit, n=647 (tooltip 29 already includes spell power)
    JOF_BASE=86.5, C_JOF=0.36,          # LOG fit, n=155 (0.429 x 0.82 = 0.35: the 4 Dec cut hit coefficients)
    JUDGE_CD=11.0, JUDGE_CRIT=4.9,      # LOG: 0.91 casts per 10 s; 4.9% crits
    HSTRIKE_WPN=0.43, HSTRIKE_BASE=24.9, C_HSTRIKE=0.1875, HSTRIKE_CD=14.3,   # rank 6 tooltip: 43% weapon damage + 24.9 + 0.1875 x spell power
    HSTRIKE_NORM_SPEED=2.4,             # LOG: the strike's weapon damage takes attack power / 14 x 2.4 s, whatever the
                                        # weapon's speed (one-handers of 1.9 to 2.6 s; slope on white damage 0.548 +/-
                                        # 0.017 with the 1.9 s sword, 0.543 expected, 0.43 if the weapon's own speed)
    C_HSTRIKE_TARGET=0.4286,            # LOG: Judgement of the Crusader adds 42.9% (3/7) of its value to a Holy Strike at four
                                        # debuff ranks (+15.4 of 35, +24.9 of 58, +39.4 of 92, +54.4 of 127); the other
                                        # Holy abilities gain their spell power coefficient x the value
    CONS_TICK=17.6, C_CONS=0.037, CONS_UPTIME=0.46, CONS_EXTRA_TARGET_TICK=6.0,  # targets beyond the first four
    HSHIELD_DMG=89.634, C_HSHIELD=0.059, HS_THREAT=1.2,   # rank 2 tooltip 94 at 74 SP minus 0.059 x 74; LOG fit (rank 1): 90.6 + 0.059 x SP
    RET=True, RET_BASE=16.4, C_RET=0.056,                                    # LOG fit n=1,515
    OUT5_FRAC=0.102,       # LOG Krol'dok 6 Dec: 10.2% (Dec 5: 15.8%) of pull time was >= 5 s after spending mana. Regen measured 18.8 mana/s there,
                           # exactly 0 inside the rule (1,220 intervals) -> Spirit works in combat outside the five-second rule.
    KROLDOK_HEAL_PER_BLOCK=0.0,          # effective set healing per melee block, measured for the selected zone
    STACKING_STA=0.0,                    # Stamina per stack of a worn bonus that stacks as you take damage (Krol'dok 5/5)
    SPIKE_DMG=18, SPIKE_PER_BLOCK=1.11,  # LOG: Mithril Shield Spike 18 per proc. 5, 6 and 8 Dec: 2,759 procs on 2,481
                                         # blocked swings with hidden blocks counted (1.04, 1.13, 1.14 by log); the
                                         # part above 1 is blocked melee specials, which draw a spike as well
    MURLOC_SHARE=0.,                    # fraction of eligible hits on recognized Murlocs
    CONST_DPS=15.9,                      # LOG: Touch of the Grave 9.4 + Windfury Totem 6.5 damage per s
    OWN_MISS=0.0, MOB_DODGE=1.7, MOB_PARRY=4.0,   # LOG 6 Dec: 0 misses in 527 swings at 4.5% hit; dodged 1.7%, parried 4.0% (Dec 5 at 3% hit: miss 1.6)
    GLANCE=0.093, GLANCE_DMG=0.84,                # LOG: 9.3% glancing at 84% of a normal hit
    JUDGE_MISS=5.2, CONS_MISS=0.5, HSH_MISS=1.3, RET_MISS=0.9,   # LOG; Judgement misses are not covered by Precision
    MELEE_ACTIVE=0.87,                   # LOG: regular swings per combat second / (1 / weapon speed)
    MOVE_FRAC=0.081,                     # LOG 9 Dec: share of pull time you were moving (79 s of 978 s, advanced-log positions)
    MOVE_PCT=100.0,                      # your speed in % of normal run speed from worn items (model_modes.merged sets it)
    ABSORB_EFF=0.56,                     # LOG: Light's Fury absorbed 8.8/s vs 15.7/s seal damage
    # ASSUMED, off by default: the least share of incoming damage counted as getting through. With 0 a fight
    # whose absorbs and block healing cover every hit has no time to death and raises SurvivalRateError. The
    # scripts set FLOOR_SHARE here to score such a fight on threat, damage and mana, with survival stats valued by
    # the share of incoming damage they remove.
    NET_FLOOR=0.0,
    KINGS=1.10,
    LAM=1.0,
    # How a change in damage taken counts as survival. "log": 100 x the change in log(health / damage per second),
    # so 10% less damage taken counts the same in every fight. "health": the same change scaled by the share of
    # health the pull's damage comes to (capped at 1), so cutting damage in a fight that takes 3% of your health
    # counts a thirtieth of cutting it where the pull takes all of it. "danger": the same scaling, but by the
    # damage the enemies would do before armor, avoidance, block and absorbs, so a pull made safe by mitigation
    # still counts in full and only a pull against weak enemies counts less. "danger" is the owner's choice
    # (Chris, 14 December 2026); docs/parser-validation.md has what each gives.
    SURVIVAL_MEASURE="danger",
    # Touch of the Grave (the character is Forsaken; model/pull_rules.py has the measured rules): a 20% chance per
    # landed attack, 15 s apart, to heal. GRAVE_HEAL_EFF is the health one drain restores on average. LOG since
    # 8 December: 395 heals came to 88% of 5% of maximum health (dungeon enemies above the lowest level heal
    # less), and 40% of that was overhealing: 0.05 x 0.88 x 0.60 = 0.026.
    GRAVE=True, GRAVE_CHANCE=0.20, GRAVE_COOLDOWN=15.0, GRAVE_HEAL_EFF=0.026,
    # ---- v3: crit and mana ----
    INT_PER_SPELL_CRIT=54,               # Icy Veins / Warcraft Tavern: 1% spell crit per 54 Int (paladin)
    MANA_PER_INT=15,
    CONS_CRIT_MULT=1.5,                  # LOG: Consecration crits x1.5; seal, Holy Strike, Judgement, white x2.0
    JUDGE_CD_TRUE=8.0, SWIFT_CD=60.0,    # LOG: Judgement every 8.0 s at best (off the GCD); Swift Judgement resets it, 60 s
    HSTRIKE_CD_TRUE=10.0, CONS_CD=8.0, SEAL_DUR=30.0,   # LOG cooldowns; seal duration ASSUMPTION
    COST_J=67, COST_HSTRIKE=17, COST_CONS=320, COST_HSHIELD=135, COST_SEAL=140,   # LOG (Holy Shield rank 2 tooltip 135)
    SS_REFUND=0.04, SS_ICD=3.0,          # LOG: Shield Specialization 84.4 mana per proc at 2,120 max = 4%, max once per 3 s
    MANA_SPRING=0.0,                     # mana/s from a shaman's Mana Spring (LOG: about 1.9 when present)
    T_PULL=37.0,                         # LOG: average combat segment, Dec 5
    PULL_INTERVAL=92.0,                  # LOG: mean start-to-start time between pulls (Zul'Farrak, Dec 9: 17 pulls in 26 min)
    START_MANA=0.60,                     # LOG: mean mana at the first cast of 45 pulls (median 54%; 21 pulls fell below 15%)
    MANA_LIMITED=True,                   # False = v2 behaviour (fixed cast rates)
    # ---- Stat conversions (the Classic values the model has always used; fpl_export.py measures Forever's) ----
    HP_PER_STA=15,                       # health per Stamina (Forever since 1 Dec: 15 above the first 20 points)
    AP_PER_STR=2,                        # melee attack power per Strength
    STR_PER_BV=20,                       # Strength per point of block value
    ARMOR_PER_AGI=2,
    AGI_PER_CRIT=20,                     # Agility per 1% melee crit (Classic level 60)
    AGI_PER_DODGE=20,                    # Agility per 1% dodge (Classic level 60)
    SPI_REGEN=0.1, REGEN_BASE=7.5,       # mana per second outside the five-second rule = REGEN_BASE + SPI_REGEN x Spirit
                                         # (Classic paladin: Spirit/5 + 15 per 2 s tick)
)

ITEMS = {
    "Revelosh's Armguards of the Physician": {'Armor': 115, 'Stamina': 9, 'Intellect': 5, 'Spell power': 3},
    "Berserker Shackles (+5 Str enchant)":   {'Armor': 109, 'Strength': 12, 'Defense': 6},
    "Rockshard Pauldrons":                   {'Armor': 209, 'Strength': 3, 'Spell power': 12},
    "Herod's Shoulder":                      {'Armor': 196, 'Stamina': 15, 'Attack power': 12},
}

_STREAMS, _SIMS = {}, {}


def _stream(n_mobs, speed, T=100000.0, seed=20261206):
    key = (n_mobs, speed, T, seed)
    if key not in _STREAMS:
        rng = np.random.default_rng(seed)
        ts = []
        for _ in range(n_mobs):
            n = int(T / speed * 1.1) + 10
            iv = speed * (1 + rng.uniform(-0.05, 0.05, n))
            tt = rng.uniform(0, speed) + np.concatenate([[0.0], np.cumsum(iv[:-1])])
            ts.append(tt[tt < T])
        t = np.sort(np.concatenate(ts))
        u = rng.random((4, len(t)))     # rows fill in order, so the first three are the same with or without the fourth
        _STREAMS[key] = (t.tolist(), u[0].tolist(), u[1].tolist(), u[2].tolist(), u[3].tolist(), T)
    return _STREAMS[key]


def simulate(m, d, p, c, b0, n_mobs, speed, tal, behind=0.0, physical=1.0):
    """Per-swing average chances (hit, crit, block, block with Holy Shield up), swing rate, Reckoning procs/s.

    behind is the share of the swings that come from outside your front 180 degrees. Such a swing can miss or
    crit, and is never dodged, parried or blocked."""
    key = (round(m, 7), round(d, 7), round(p, 7), round(c, 7), round(b0, 7), n_mobs, speed, tuple(sorted(tal.items())),
           round(behind, 7), physical)
    if key in _SIMS:
        return _SIMS[key]
    t, u1, u2, u3, u4, T = _stream(n_mobs, speed)
    front = 1.0 - behind
    c_behind = min(c, 1.0 - m)
    hs_on, hsb, rb, hint = tal['HOLY_SHIELD'], tal['HS_BLOCK'], tal['REDOUBT'], tal['HS_INTERVAL']
    any_swing = tal.get('REDOUBT_ANY_SWING', True)
    red_chance = tal.get('REDOUBT_PROC', .10)
    rkb, rkc = tal['RECK_BLOCK'], tal['RECK_CRIT']
    avoid = m + d + p
    hs_ch, hs_next, hs_exp = 0, 0.0, -1.0
    red_left, red_end = 0, -1.0
    reck_ready, reck = -1.0, 0
    two = tal.get('TWO_ROLL', False)
    S_hit = S_crit = S_blk = S_bcrit = S_hs = S_red = S_hsup = 0.0
    for i in range(len(t)):
        if two:
            ti = t[i]
            if hs_on:
                while hs_next <= ti:
                    hs_ch, hs_exp = 4, hs_next + 10.0
                    hs_next += hint
                if ti > hs_exp:
                    hs_ch = 0
            red_on = red_left > 0 and ti <= red_end
            B = physical * min(1.0, b0 + (hsb if hs_ch > 0 else 0.0) + (rb if red_on else 0.0))
            h = 1.0 - avoid - c                      # first roll: miss / dodge / parry / crit / hit
            # second roll: block on anything not avoided
            S_hit += front * h * (1 - B) + behind * (1.0 - m - c_behind)
            S_crit += front * c * (1 - B) + behind * c_behind
            S_blk += front * h * B; S_bcrit += front * c * B
            if hs_ch > 0:
                S_hs += front * (1 - avoid) * B; S_hsup += 1
            if red_on:
                S_red += 1
            u = u1[i]
            if u4[i] < behind:
                if u >= m and u - m < c_behind and u3[i] < rkc:
                    reck += 1
                if (u >= m or any_swing) and rb > 0 and u2[i] < red_chance:
                    red_left, red_end = 5, ti + 10.0
                continue
            if u < avoid:
                if any_swing and rb > 0 and u2[i] < red_chance:
                    red_left, red_end = 5, ti + 10.0
                continue
            v = (u - avoid) / (1 - avoid)
            blocked = v < B
            w = v / B if blocked else (v - B) / (1 - B)
            crit = w < c / (1 - avoid)
            if blocked:
                if hs_ch > 0:
                    hs_ch -= 1
                if red_on:
                    red_left -= 1
            if rb > 0 and u2[i] < red_chance:
                red_left, red_end = 5, ti + 10.0
            if blocked and u3[i] < rkb and ti >= reck_ready:   # tooltip: the 1.5 s lockout applies to blocks only
                reck += 1
                reck_ready = ti + 1.5
            elif crit and u3[i] < rkc:
                reck += 1
            continue
        ti = t[i]
        if hs_on:
            while hs_next <= ti:
                hs_ch, hs_exp = 4, hs_next + 10.0
                hs_next += hint
            if ti > hs_exp:
                hs_ch = 0
        red_on = red_left > 0 and ti <= red_end
        B = b0 + (hsb if hs_ch > 0 else 0.0) + (rb if red_on else 0.0)
        if avoid > 1.0:
            raise ValueError('attack table overflow')
        # one-roll table, Classic order: miss, dodge, parry, block, crit, hit; at high block, block pushes crits off
        B = min(B, 1.0 - avoid)
        ci = min(c, 1.0 - avoid - B)
        if physical < 1:
            # Only physical swings can consume block charges or push crits off
            # the table. Average the two tables before drawing the outcome.
            ci = physical * ci + (1 - physical) * min(c, 1.0 - avoid)
            B *= physical
        h = 1.0 - avoid - ci - B
        S_hit += front * h + behind * (1.0 - m - c_behind)
        S_crit += front * ci + behind * c_behind
        S_blk += front * B
        if hs_ch > 0:
            S_hs += front * B; S_hsup += 1
        if red_on:
            S_red += 1
        u = u1[i]
        if u4[i] < behind:                               # from behind: miss, crit or hit
            if u >= m and u - m < c_behind and u3[i] < rkc:
                reck += 1
            if (u >= m or any_swing) and rb > 0 and u2[i] < red_chance:
                red_left, red_end = 5, ti + 10.0
            continue
        if u < avoid:
            if any_swing and rb > 0 and u2[i] < red_chance:
                red_left, red_end = 5, ti + 10.0
            continue
        u -= avoid
        if u < B:
            if hs_ch > 0:
                hs_ch -= 1
            if red_on:
                red_left -= 1
            if u3[i] < rkb and ti >= reck_ready:     # tooltip: the 1.5 s lockout applies to blocks only
                reck += 1
                reck_ready = ti + 1.5
        elif u < B + ci:
            if u3[i] < rkc:
                reck += 1
        if rb > 0 and u2[i] < red_chance:
            red_left, red_end = 5, ti + 10.0
    n = len(t)
    out = dict(hit=S_hit / n, crit=S_crit / n, blk=S_blk / n, bcrit=S_bcrit / n, hs=S_hs / n, red_up=S_red / n,
               hs_up=S_hsup / n, rate=n / T, reck=reck / T)
    _SIMS[key] = out
    return out


# Enemies did not crit while the character was below level 40: 26 crits in 36,460 swings (0.07%) in the logs of
# 7 to 29 November at character levels 19 to 39, 4 of them in 637 swings from enemies of level 40 and up. At level
# 41 on 1 December, before the class tuning of 4 December, they crit 3.3% of 5,253 swings, so the change came with
# the character's level. Level 40 itself has no swings in the logs; it is put with the levels above by judgement.
ENEMY_CRIT_LEVEL = 40
LOW_LEVEL_ENEMY_CRIT = 26 / 36460 * 100     # percent


def enemy_crit(defense, enemy_level, level):
    """Percent chance that an enemy's swing crits you: Classic's 5 less 0.04 per point of your defense above the
    enemy's weapon skill (5 x its level), and LOW_LEVEL_ENEMY_CRIT while you are below ENEMY_CRIT_LEVEL."""
    if level < ENEMY_CRIT_LEVEL:
        return LOW_LEVEL_ENEMY_CRIT
    return max(0.0, 5 - 0.04 * (defense - 5 * enemy_level))


def physical_share(armor, attacker_level):
    """Fraction passing armor. 145 unblocked normal hits on Ghamoo-ra across three logs confirm the 75% cap."""
    return 1 - min(0.75, armor / (armor + armor_constant(attacker_level)))


def armor_constant(attacker_level):
    """K in armor / (armor + K): 400 + 85 x the attacker's level (5,500 at 60, 5,755 at 63).

    LOG: swings taken from attackers of levels 15 to 47 and white swings dealt at levels 39 to 48 fit it within
    1%. Above 48 nothing is logged yet; the in-game talent planner's figure against a level 63 attacker (6,294
    armor for 52.24%) gives K = 5,754, which this formula also gives (5,755)."""
    return 400 + 85 * attacker_level


FLOOR_SHARE = 0.10   # NET_FLOOR for a fight that raised SurvivalRateError: a tenth of incoming damage gets through


class SurvivalRateError(ValueError):
    """The incoming and recovery rates do not define a finite time to death."""


# Krol'dok Battlegear's 5-piece bonus ("Taking damage has a high chance to increase your Stamina by 1 for 30 sec,
# stacking up to 20 times"). LOG: 161 stacks gained in 699 s of pulls on 9 December (40 pulls, both logs with the
# full set), 0.23 a second. The default estimate excludes stacks from earlier pulls.
STACKS_PER_S, STACK_CAP = 0.23, 20


def mean_stacks(t_pull, rate=STACKS_PER_S, cap=STACK_CAP):
    """Average stacks over a pull of t_pull seconds that start at 0 and grow at rate a second up to cap."""
    x = rate * t_pull
    return x / 2 if x <= cap else cap - cap * cap / (2 * x)


def block_response(samples, reference_hit, reference_value):
    """Effective block damage and fraction triggering Retribution Aura on a simulated block.

    Scale the same swings for each armor change. The rate model already subtracts seal absorbs.
    Add back the equipped shield's simulated absorb so only the change in overlap counts here.
    The available pool at each swing stays fixed, ignoring carryover changes between swings.
    """
    if not samples or reference_hit <= 0:
        raise ValueError("Block samples need a positive reference hit")
    hits, pools = np.asarray(samples, dtype=float).T
    factors = hits / reference_hit
    absorbed = np.minimum(np.maximum(0, hits - reference_value), pools).mean()

    @lru_cache(maxsize=4096)
    def response(hit, value):
        left = np.maximum(0, factors * hit - value)
        # 663 of 663 damaging swings and none of 211 fully stopped swings (pull_sim.Pull._mob_swing).
        return float(np.maximum(0, left - pools).mean() + absorbed), float((left > pools).mean())

    return response


def stat_steps(c, f, t, a):
    """Sheet change per item point and finite difference step used by both models."""
    kings, SS = a['KINGS'], t['SHIELD_SPEC']
    return {
        'Stamina': ({'HP': a['HP_PER_STA'] * kings}, 10),
        'Defense': ({'DEF': 1}, 5),
        'Armor': ({'ARMOR': t['TOUGHNESS']}, 100),
        'Spell power': ({'SP': 1}, 10),
        'Attack power': ({'AP': 1}, 20),
        'Strength': ({'AP': a['AP_PER_STR'] * kings, 'BV': kings / a['STR_PER_BV']}, 10),
        'Agility': ({'ARMOR': a['ARMOR_PER_AGI'] * kings, 'DODGE': kings / a['AGI_PER_DODGE'], 'CRIT': kings / a['AGI_PER_CRIT']}, 10),
        'Hit (1%)': ({'HIT': 1}, 1),
        'Expertise (1%)': ({'EXP': 1}, 1),
        'Crit (1%)': ({'CRIT': 1, 'SCRIT': 1} if c.get('HOLY_CRIT') is not None else {'CRIT': 1}, 1),
        'Dodge (1%)': ({'DODGE': 1}, 1),
        'Parry (1%)': ({'PARRY': 1}, 1),
        'Block (1%)': ({'BLOCK': 1}, 1),
        'Block value': ({'BV': SS}, 10),    # any "+X block value (of your shield)" item, x1.3 from Shield Specialization
        'Intellect': ({'INT': kings, 'MANA': a['MANA_PER_INT'] * kings}, 10),
        'Spirit': ({'SPI': kings}, 10),                 # regen only outside the five-second rule (OUT5_FRAC of pull time)
        'MP5': ({'MP5': 1}, 5),
        'Spell crit (1%)': ({'SCRIT': 1}, 1),          # spell-only crit, e.g. "+1% crit with spells"
        # a resistance gets a weight only where its school hits you (a swap can still carry any of them)
        **{RES_STAT[sch]: ({'RES_' + sch: 1}, 10) for sch in RES_SCHOOLS
           if f.get('MAG_' + sch) or sch in f.get('swing_mix', {}).get('damage', {})},
    }


def model(c=CHAR, f=FIGHT, t=TALENTS, a=ASSUMPTIONS, swaps=None, only_stamina_weight=False, threat_only=False,
          swaps_only=False, rotation_delta=None, target_holy=0.0, **override):
    """swaps: optional {key: {stat name: change}}, net stat changes (an item swap) evaluated in one step, so a
    loss below a cap (hit) counts; the result then also has 'swaps': {key: dict(value, ln_ttd, threat)}, value in
    Stamina-equivalents (survival + LAM x threat, as the weights). Swap-only callers can request just the
    Stamina weight used for normalization. "Shield spike damage" changes damage per spike proc. threat_only (the
    rotation simulator) also runs when absorbs and healing cover all modeled damage; its survival values are then
    meaningless. swaps_only returns swap outcomes including DPS, net damage and mana, without evaluating the sheet c
    itself: a weapon swap passes the other weapon's sheet, which is a valid state only with the swap's stats.
    target_holy is the value of Judgement of the Crusader on the target ("increasing Holy damage taken by up to
    N"), 0 without the debuff."""
    a = {**a, **{k: v for k, v in override.items() if k in a}}
    f = {**f, **{k: v for k, v in override.items() if k in f}}
    t = {**t, **{k: v for k, v in override.items() if k in t}}
    c = {**c, **{k: v for k, v in override.items() if k in c}}
    s, W_AVG, kings, SS = c['SPEED'], (c['W_MIN'] + c['W_MAX']) / 2, a['KINGS'], t['SHIELD_SPEC']
    ws = c.get('W_SPEED') or s          # haste shortens the time between swings, not the damage of one
    mob_skill = f['MOB_LVL'] * 5
    mix = f.get('swing_mix', {})
    physical = mix.get('physical', 1.0)
    # Keep the profile's mean raw swing. A boss and its adds can have very
    # different hit sizes, so the damage share need not equal the attempt share.
    physical_raw = f['MOB_RAW_HIT'] * (1 - sum(mix.get('damage', {}).values())) / physical if physical else 0.0
    arm_out = physical_share(f['MOB_ARMOR'], c['LEVEL'])
    holy = 1 + a['RF_ALL'] + a['RF_HOLY'] if a['RF'] == 'add' else (1 + a['RF_ALL']) * (1 + a['RF_HOLY'])
    phys = 1 + a['RF_ALL']
    MA = a['MELEE_ACTIVE']
    base = dict(HP=c['HP'], ARMOR=c['ARMOR'], DEF=c['DEF'], DODGE=c['DODGE'], PARRY=c['PARRY'], BLOCK=c['BLOCK'],
                BV=(a['SHIELD_BV'] + a['BV_FLAT']) * SS + c['STR'] / a['STR_PER_BV'] + a['BV_OFFSET'], SP=c['SP'], AP=c['AP'], HIT=c['HIT'], CRIT=c['CRIT'],
                EXP=c['EXP'], INT=c['INT'], SPI=c['SPI'], MANA=c['MANA'], MP5=c['MP5'], SCRIT=0.0,
                SPIKE_DMG=a['SPIKE_DMG'], EYE=a.get('CURSED_EYE', 0))
    base['RESOLVE'] = a.get('KROLDOK_HEAL_PER_BLOCK', 0)
    base['HEAL_PS'] = 0.0                 # healing per second from use effects (a swap's change only)
    base['RET_ON'] = 1.0 if a['RET'] else 0.0     # Retribution Aura up (the swap "Retribution Aura" turns it on)
    base['XA'] = 0.0                      # extra attacks per regular swing (a swap's "Extra attack chance" only)
    base['MOVE'] = 0.0                    # movement speed change from a swap, in points of %; moving takes
                                          # MOVE_PCT / (MOVE_PCT + MOVE) as long
    # Item effects (model/item_effects.py), a swap's change only: proc damage per second by school, a change to
    # incoming damage and to all threat in percent, and armor taken off the enemies.
    base['IDMG_PHYS'] = base['IDMG_HOLY'] = base['IDMG_MAGIC'] = 0.0
    base['INC_PCT'] = base['THREAT_PCT'] = base['ENEMY_ARMOR'] = 0.0
    for sch in RES_SCHOOLS:
        base['RES_' + sch] = c.get('RES_' + sch) or 0
    # the logged magic damage passed the resistance worn then (FIGHT LOG_RES_<S>), else the recorded one
    kept0 = {sch: 1 - resist_mean(base['RES_' + sch] if f.get('LOG_RES_' + sch) is None else f['LOG_RES_' + sch],
                                  f['MOB_LVL']) for sch in RES_SCHOOLS}
    T_P = a['T_PULL']
    # Compare both sides at the same stack count. A fixed count describes a gear scenario.
    stacks = a.get('FIXED_STACKS')
    if stacks is None:
        stacks = mean_stacks(T_P)
    base['HP'] += a['HP_PER_STA'] * kings * a.get('STACKING_STA', 0.0) * stacks

    def fixed_budget(st, sr):
        """(mana the pull has, mana all of Holy Shield's casts and the seal's uptime would cost)."""
        blocks = sr['rate'] * (sr['blk'] + sr['bcrit'])
        ss_procs = blocks / (1 + a['SS_ICD'] * blocks)
        spirit_regen = (a['REGEN_BASE'] + a['SPI_REGEN'] * st['SPI']) * a['OUT5_FRAC']
        income = ss_procs * a['SS_REFUND'] * st['MANA'] + st['MP5'] / 5 + a['MANA_SPRING'] + spirit_regen
        avail = a['START_MANA'] * st['MANA'] + income * T_P
        fixed = ((T_P / t['HS_INTERVAL'] if t['HOLY_SHIELD'] else 0.0) * a['COST_HSHIELD']
                 + T_P / a['SEAL_DUR'] * a['COST_SEAL'])
        return avail, fixed

    def evaluate(st):
        """Score one stat sheet against the fight. Returns (100 times the log of time to death, threat per second,
        threat per second by source, damage per second by source before threat multipliers, info), where info holds the
        incoming damage, mana and per-cast values that the reports and the rotation simulator read."""
        dd = st['DEF'] - mob_skill
        adj = 0.04 * (st['DEF'] - mob_skill) - 0.04 * (c['DEF'] - c['LEVEL'] * 5)
        # each chance stays at 0 or above when the enemies are far above you
        table = (max(0.0, 5 + 0.04 * dd) / 100, max(0.0, st['DODGE'] + adj) / 100, max(0.0, st['PARRY'] + adj) / 100,
                 enemy_crit(st['DEF'], f['MOB_LVL'], c['LEVEL']) / 100, max(0.0, st['BLOCK'] + adj) / 100,
                 f['N_MOBS'], f['MOB_SPEED'])
        behind = f.get('BEHIND') or 0.0
        sr = sr_on = simulate(*table, t, behind, physical)
        kept = 1.0      # share of Holy Shield casts and seal uptime the mana pays for
        if a['MANA_LIMITED'] and t['HOLY_SHIELD']:
            # Holy Shield up for only the share the mana pays for: its blocks, procs, Reckoning swings and refunds too.
            # Its blocks bring refunds, so the share is the largest one whose own refunds still leave it paid for.
            sr_off = simulate(*table, dict(t, HOLY_SHIELD=False), behind, physical)

            def blend(k):
                return {key: k * sr_on[key] + (1 - k) * sr_off[key] for key in sr_on}

            def surplus(k):
                avail, fixed = fixed_budget(st, blend(k))
                return avail - k * fixed

            if surplus(1.0) < 0:
                lo, hi = 0.0, 1.0
                for _ in range(40):
                    mid = (lo + hi) / 2
                    lo, hi = (mid, hi) if surplus(mid) >= 0 else (lo, mid)
                kept = lo
                sr = blend(kept)
        elif a['MANA_LIMITED']:
            avail, fixed = fixed_budget(st, sr)
            kept = min(1.0, max(0.0, avail) / fixed) if fixed else 1.0
        dh, de = st['HIT'] - c['HIT'], st['EXP'] - c['EXP']
        l = max(0.0, 1 - (max(0.0, a['OWN_MISS'] - dh) + max(0.0, a['MOB_DODGE'] - de) + max(0.0, a['MOB_PARRY'] - de)) / 100)
        lj = max(0.0, 1 - max(0.0, a['JUDGE_MISS'] - dh) / 100)
        lc = max(0.0, 1 - max(0.0, a['CONS_MISS'] - dh) / 100)
        lh, lr = 1 - a['HSH_MISS'] / 100, 1 - a['RET_MISS'] / 100
        # White swings: GLANCE and the sheet's crit are shares of all swings (one roll), so per swing the damage is
        # landed + crits (x2) - glancing blows' lost share
        glanced = min(a['GLANCE'], l)
        white_table = l - glanced * (1 - a['GLANCE_DMG']) + min(st['CRIT'] / 100, l - glanced)
        if c.get('HOLY_CRIT') is None:
            spell_pct = st['CRIT'] + st['INT'] / a['INT_PER_SPELL_CRIT']  # historical reference model
        else:
            spell_pct = c['HOLY_CRIT'] + (st['INT'] - c['INT']) / a['INT_PER_SPELL_CRIT']
        spell_crit = (spell_pct + st['SCRIT']) / 100
        cs = 1 + spell_crit                                          # seal, Holy Strike: x2 crits (LOG)
        cc = 1 + (a['CONS_CRIT_MULT'] - 1) * spell_crit              # Consecration: x1.5 crits (LOG)
        cj = 1 + max(0.0, a['JUDGE_CRIT'] + (st['CRIT'] - c['CRIT'])) / 100  # Judgement: own low crit rate, gear crit adds
        # survival
        D = physical_raw * physical_share(st['ARMOR'], f['MOB_LVL'])
        rf = 1 - t['IMP_RF']
        Dr = rf * D                                    # Imp. RF reduces the hit first; the block then removes full BV (LOG)
        r = sr['rate']
        blocked, answers = max(0.0, Dr - st['BV']), 1.0
        critical, crit_answers = max(0.0, 2 * Dr - st['BV']), 1.0
        if physical and f.get("block_response"):
            blocked, answers = f["block_response"](Dr, st["BV"])
            if sr["bcrit"]:
                critical, crit_answers = f["block_response"](2 * Dr, st["BV"])
        swing_in = r * (sr['hit'] * Dr + sr['crit'] * 2 * Dr + sr['blk'] * blocked + sr['bcrit'] * critical)
        if physical < 1:
            # Replace the armor-adjusted contribution of unblocked elemental
            # swings. A critical hit deals twice the damage of a normal hit.
            miss, dodge, parry, crit = table[:4]
            front = 1 - miss - dodge - parry
            landed = ((1 - behind) * (front + min(crit, front))
                      + behind * (1 - miss + min(crit, 1 - miss)))
            elemental = sum(share * (1 - resist_mean(st.get('RES_' + school, 0), f['MOB_LVL']))
                            for school, share in mix['damage'].items())
            swing_in += r * landed * (rf * f['MOB_RAW_HIT'] * elemental - Dr * (1 - physical))
        aura_hits = sr['hit'] + sr['crit'] + sr['blk'] * answers + sr['bcrit'] * crit_answers
        mag = r * f['MOB_RAW_HIT'] * (1 - f['PHYS_SHARE']) / f['PHYS_SHARE']
        # the logged magic damage passed the resistance worn during the pulls; today's scales its school's share
        mag *= 1 - sum((f.get('MAG_' + sch) or 0) * (1 - (1 - resist_mean(st['RES_' + sch], f['MOB_LVL'])) / kept0[sch])
                       for sch in RES_SCHOOLS)
        # mag is the non-swing damage that landed in the logs, so Improved Righteous Fury has already reduced it
        gross = (swing_in + mag) * (1 + st['INC_PCT'] / 100)
        # Judgement of the Crusader adds to each Holy hit as spell power on the caster would (LOG: Judgement +44.4,
        # seal +10.2, Consecration tick +5.0, Holy Shield +8.2 at 127), except Holy Strike (C_HSTRIKE_TARGET) and
        # Retribution Aura (no gain)
        sp_t = st['SP'] + target_holy
        seal = a['SOF_BASE'] + a['C_SOF'] * sp_t
        blocks = r * (sr['blk'] + sr['bcrit'])
        heal = blocks * st['RESOLVE']
        # damage per second by source
        w = W_AVG + (st['AP'] - c['AP']) / 14 * ws
        ao = physical_share(max(0.0, f['MOB_ARMOR'] + st['ENEMY_ARMOR']), c['LEVEL']) if st['ENEMY_ARMOR'] else arm_out
        e = sr['reck']
        # time spent moving between mobs is time without swings; a speed change stretches or shrinks it
        # a speed gain can't take swings above one per weapon swing (MELEE_ACTIVE itself can be, over short pulls)
        ma = min(max(MA, 1.0), max(0.0, MA - a['MOVE_FRAC'] * (a['MOVE_PCT'] / max(1.0, a['MOVE_PCT'] + st['MOVE']) - 1)))
        swings = ma / s * (1 + st['XA']) + e      # XA: extra attacks per regular swing from an item's proc
        # damage per cast of the mana-gated abilities
        per_j = lj * cj * (a['JOF_BASE'] + a['C_JOF'] * sp_t)
        # the weapon's own damage plus attack power at the normalized swing time (UnitDamage has it at the weapon's)
        w_strike = w + st['AP'] / 14 * (a['HSTRIKE_NORM_SPEED'] - ws)
        per_h = l * cs * (a['HSTRIKE_WPN'] * w_strike + a['HSTRIKE_BASE'] + a['C_HSTRIKE'] * st['SP']
                          + a['C_HSTRIKE_TARGET'] * target_holy)
        n_full = min(f['N_MOBS'], 4)
        per_c = lc * cc * 8 * (n_full * (a['CONS_TICK'] + a['C_CONS'] * sp_t)
                               + (f['N_MOBS'] - n_full) * a.get('CONS_EXTRA_TARGET_TICK', 6.0))
        if a['MANA_LIMITED']:
            # Casts available in one pull, everything on cooldown
            max_j = T_P / a['JUDGE_CD_TRUE'] + T_P / a['SWIFT_CD']
            max_h = 0.0 if c.get('UNARMED') else T_P / a['HSTRIKE_CD_TRUE']      # Holy Strike needs a melee weapon
            max_c = T_P / a['CONS_CD']
            n_hs = T_P / t['HS_INTERVAL'] if t['HOLY_SHIELD'] else 0.0
            n_seal = T_P / a['SEAL_DUR']
            # Mana: starting pool + Shield Specialization refunds (4% of max per block, once per 3 s) + MP5 + Mana Spring
            ss_procs = blocks / (1 + a['SS_ICD'] * blocks)
            spirit_regen = (a['REGEN_BASE'] + a['SPI_REGEN'] * st['SPI']) * a['OUT5_FRAC']   # outside the five-second rule only
            income = ss_procs * a['SS_REFUND'] * st['MANA'] + st['MP5'] / 5 + a['MANA_SPRING'] + spirit_regen
            avail = a['START_MANA'] * st['MANA'] + income * T_P
            # Fixed spend first (Holy Shield, Seal), then the rest by threat per mana. Without the mana for all of
            # Holy Shield and the seal, both run for the share it pays for (kept, from funded_share).
            avail -= kept * (n_hs * a['COST_HSHIELD'] + n_seal * a['COST_SEAL'])
            # by threat per mana: Holy Strike's damage carries Iron Creed's threat bonus
            cast_threat = dict(holy_strike=t['HSTRIKE_THREAT'], judgement=1.0, consecration=1.0)
            casts = {}
            for name, per, cost, mx in sorted([('holy_strike', per_h, a['COST_HSTRIKE'], max_h),
                                               ('judgement', per_j, a['COST_J'], max_j),
                                               ('consecration', per_c, a['COST_CONS'], max_c)],
                                              key=lambda x: -x[1] * cast_threat[x[0]] / x[2]):
                n = max(0.0, min(mx, avail / cost))
                casts[name] = n
                avail -= n * cost
            rate = {k: v / T_P for k, v in casts.items()}
            mana_info = dict(mana_income=income, cons_casts_frac=casts['consecration'] / max_c,
                             judge_casts_frac=casts['judgement'] / max_j, mana_left=max(0.0, avail),
                             shield_and_seal_kept=kept)
        else:
            rate = dict(judgement=1 / a['JUDGE_CD'], holy_strike=0.0 if c.get('UNARMED') else 1 / a['HSTRIKE_CD'],
                        consecration=a['CONS_UPTIME'] / 8)
            mana_info = {}
        # Touch of the Grave's heal: a drain comes GRAVE_COOLDOWN after the last plus the wait for a 20% roll on
        # the landed attacks (white swings, Holy Strike, Judgement).
        instants = (swings + rate['holy_strike']) * l + rate['judgement'] * lj
        grave_heal = (a['GRAVE_HEAL_EFF'] * st['HP'] / (a['GRAVE_COOLDOWN'] + 1 / (a['GRAVE_CHANCE'] * instants))
                      if a.get('GRAVE') and instants > 0 else 0.0)
        heal += grave_heal
        # ABSORB_EFF is the absorbed share of all Seal of Fury damage (crits and Reckoning swings included)
        absorb = min(a['ABSORB_EFF'] * kept * swings * l * seal * cs, gross)
        net = max(gross - absorb - heal - st['HEAL_PS'], a.get('NET_FLOOR', 0.0) * gross)
        if net <= 0 and not threat_only:
            raise SurvivalRateError("Absorbs and healing cover the modeled incoming damage. Time to death and "
                                    "survival weights cannot be calculated for this scenario.")
        # threat_only: the rotation simulator reads threat and per-cast values, not survival.
        ln_ttd = 100 * (math.log(st['HP']) - math.log(max(net, 1e-9)))
        dmg = dict(
            white=swings * w * ao * white_table,
            seal=kept * swings * l * seal * cs,
            judgement=rate['judgement'] * per_j,
            holy_strike=rate['holy_strike'] * per_h,
            consecration=rate['consecration'] * per_c,
            holy_shield=r * sr['hs'] * lh * (a['HSHIELD_DMG'] + a['C_HSHIELD'] * sp_t),
            ret_aura=st['RET_ON'] * r * aura_hits * lr * (a['RET_BASE'] + a['C_RET'] * st['SP']),
            shield_spike=blocks * a['SPIKE_PER_BLOCK'] * st['SPIKE_DMG'],
            other=a['CONST_DPS'])
        mult = dict(white=phys, seal=holy, judgement=holy, holy_strike=holy * t['HSTRIKE_THREAT'], consecration=holy,
                    holy_shield=holy * a['HS_THREAT'], ret_aura=holy, shield_spike=phys, other=phys)
        if st['IDMG_PHYS'] or st['IDMG_HOLY'] or st['IDMG_MAGIC']:
            # Item procs: physical damage passes the enemies' armor; Holy takes both of Righteous Fury's bonuses and
            # other schools the all-damage one, as Touch of the Grave (threat_multipliers in pull_rules.py).
            dmg['item_effects'] = st['IDMG_PHYS'] * ao + st['IDMG_HOLY'] + st['IDMG_MAGIC']
            parts_extra = st['IDMG_PHYS'] * ao * phys + st['IDMG_HOLY'] * holy + st['IDMG_MAGIC'] * phys
        else:
            parts_extra = 0.0
        eye = st['EYE'] * (2 + 6 * a.get('MURLOC_SHARE', 0.))
        if eye:
            # One flat Shadow hit per landed attack or offensive spell tick.
            # Crit and glancing multipliers affect only the triggering hit.
            hits = ((swings + rate['holy_strike']) * l + rate['judgement'] * lj
                    + rate['consecration'] * 8 * f['N_MOBS'] * lc)
            dmg['cursed_eye'] = eye * hits
            mult['cursed_eye'] = phys
        parts = {k: v * mult[k] for k, v in dmg.items() if k != 'item_effects'}
        if parts_extra:
            parts['item_effects'] = parts_extra
        if st['THREAT_PCT']:
            parts = {k: v * (1 + st['THREAT_PCT'] / 100) for k, v in parts.items()}
        # Damage per second the enemies would do before armor, avoidance, block and absorbs: how dangerous the
        # enemies are, apart from the player's mitigation. The SURVIVAL_MEASURE "danger" option scales by it.
        raw = r * f['MOB_RAW_HIT'] + mag
        info = dict(net_dtps=net, raw_dtps=raw, absorb=absorb, grave_heal=grave_heal, block_avg=sr['blk'] + sr['bcrit'], hs_up=sr['hs_up'], hs_procs_per_s=r * sr['hs'],
                    redoubt_up=sr['red_up'], reck_per_s=e, blocks_per_s=blocks, swings_in_per_s=r, dps=sum(dmg.values()),
                    **mana_info)
        # The rotation simulator schedules individual casts and ground ticks on its own clock.
        info.update(swings_out=swings, landing=l, judge_landing=lj,
                    incoming_table=table, behind_share=behind, physical_hit=Dr, magic_dps=mag, block_value=st["BV"],
                    regular_swings=swings-e, health=st["HP"], resolve=st["RESOLVE"],
                    absorb_per_swing=a["ABSORB_EFF"] * seal * cs,
                    judgement_per_cast=per_j * holy, holy_strike_per_cast=per_h * mult['holy_strike'],
                    cons_primary_per_tick=lc * cc * (a['CONS_TICK'] + a['C_CONS'] * sp_t) * holy,
                    cons_extra_per_tick=lc * cc * a.get('CONS_EXTRA_TARGET_TICK', 6.0) * holy)
        if eye:
            info['eye_melee_tps'] = swings * l * eye * phys
            info['judgement_per_cast'] += lj * eye * phys
            info['holy_strike_per_cast'] += l * eye * phys
            info['cons_primary_per_tick'] += lc * eye * phys
            info['cons_extra_per_tick'] += lc * eye * phys
        return ln_ttd, sum(parts.values()), parts, dmg, info

    if rotation_delta is not None:
        swaps_only, swaps = True, {"rotation": rotation_delta}
    L0, T0, parts0, dmg0, info0 = (None,) * 5 if swaps_only else evaluate(base)
    STATS = stat_steps(c, f, t, a)
    # Per point of a stat, what the event simulation adds to this model's survival (ln_ttd units) and threat (%)
    # on the same enemy (pipeline/gear_comparison.event_corrections). Empty for a fight it has not measured.
    survival_fix, threat_fix = f.get('event_survival') or {}, f.get('event_threat') or {}
    scale = 1.0
    measure = a.get('SURVIVAL_MEASURE', 'log')
    if measure != 'log' and info0 is not None:
        lost = info0['net_dtps'] if measure == 'health' else info0['raw_dtps']
        scale = min(1.0, lost * T_P / base['HP'])
    eff = {}
    for name, (delta, k) in ({} if swaps_only else STATS).items():
        if only_stamina_weight and name != 'Stamina':
            continue
        st = dict(base)
        for key, v in delta.items():
            st[key] += v * k
        L1, T1, _, _, _ = evaluate(st)
        L1 += k * survival_fix.get(name, 0.0)
        T1 *= 1 + k * threat_fix.get(name, 0.0) / 100
        eff[name] = (scale * (L1 - L0) / k, 100 * (T1 / T0 - 1) / k)
    if swaps_only:
        res = {}
    else:
        sv = eff['Stamina'][0]
        w_surv = {k: x / sv for k, (x, y) in eff.items()}
        w_thr = {k: y / sv for k, (x, y) in eff.items()}
        weights = {k: w_surv[k] + a['LAM'] * w_thr[k] for k in eff}
        res = dict(weights=weights, w_surv=w_surv, w_thr=w_thr, eff=eff, threat=T0, ln_ttd=L0, parts=parts0, dmg=dmg0,
                   info=info0, survival_scale=scale)
    for key, change in (swaps or {}).items():
        st = dict(base)
        fix_l = fix_t = 0.0
        for name, amount in change.items():
            if name == 'Cursed Murloc Eye':
                st['EYE'] += amount
                continue
            if name == 'Shield spike damage':
                st['SPIKE_DMG'] += amount
                continue
            if name == "Krol'dok Resolve healing":
                st['RESOLVE'] += amount
                continue
            if name == 'Extra attack chance':     # per swing, as a fraction: Flurry Axe, Ironfoe and the like
                st['XA'] += amount
                continue
            if name == 'Use healing per s':
                st['HEAL_PS'] += amount
                continue
            item_channel = ITEM_CHANNELS.get(name)
            if item_channel:
                st[item_channel] += amount
                continue
            if name == 'Health':
                st['HP'] += amount
                continue
            if name == 'Retribution Aura':
                st['RET_ON'] += amount
                continue
            # swim speed counts as movement speed: a caller passes it only for a fight in water (model_modes.in_water)
            if name in ('Movement speed (%)', 'Swim speed (%)'):
                st['MOVE'] += amount
                continue
            # Stamina per stack of a bonus that stacks while you take damage: its average over this pull's length
            if name == 'Stacking Stamina':
                for skey, v in STATS['Stamina'][0].items():
                    st[skey] += v * amount * stacks
                continue
            # a use effect's amount per pull, spread over this pull's length (T_PULL)
            if name == 'Use healing per pull':
                st['HEAL_PS'] += amount / T_P
                continue
            if name == 'Use mana per pull':
                st['MP5'] += amount / T_P * 5
                continue
            sch = RES_BY_STAT.get(name)
            if sch is not None and name not in STATS:
                st['RES_' + sch] += amount
                continue
            if name not in STATS:
                raise ValueError(f"swap {key!r}: unknown stat {name!r}")
            for skey, v in STATS[name][0].items():
                st[skey] += v * amount
            fix_l += amount * survival_fix.get(name, 0.0)
            fix_t += amount * threat_fix.get(name, 0.0)
        L1, T1, swap_parts, _, swap_info = evaluate(st)
        L1 += fix_l
        T1 *= 1 + fix_t / 100
        if rotation_delta is not None:
            return dict(parts=swap_parts, info=swap_info, sheet=st)
        res.setdefault('swaps', {})[key] = dict(
            ln_ttd=L1, threat=T1, dps=swap_info["dps"], net_dtps=swap_info["net_dtps"],
            mana_left=min(st["MANA"], swap_info["mana_left"]) if "mana_left" in swap_info else None
        ) if swaps_only else dict(
            value=(scale * (L1 - L0) + a['LAM'] * 100 * (T1 / T0 - 1)) / sv, survival=scale * (L1 - L0) / sv,
            ln_ttd=L1, threat=T1)
    return res


# Swap names for item effects (model/item_effects.py) and the sheet key each changes.
ITEM_CHANNELS = {'Item physical damage per s': 'IDMG_PHYS', 'Item Holy damage per s': 'IDMG_HOLY',
                 'Item magic damage per s': 'IDMG_MAGIC', 'Incoming damage (%)': 'INC_PCT', 'Threat (%)': 'THREAT_PCT',
                 'Enemy armor': 'ENEMY_ARMOR'}


def score(weights, items=ITEMS):
    return {n: sum(weights.get(k, 0) * v for k, v in st.items()) for n, st in items.items()}


# BEHIND for a single target: LOG, 7.8% of the 4,890 swings taken with one attacker came from behind you.
SCENARIOS = [('3-mob pull', {}), ('single target', dict(N_MOBS=1, CONS_UPTIME=0.0, BEHIND=0.08)),
             ('survival only', dict(LAM=0.0)), ('threat double', dict(LAM=2.0))]

if __name__ == '__main__':
    import sys
    if len(sys.argv) > 1:          # --inputs, --char, --per-pull, --gear: see model_modes.py
        import model_modes
        sys.exit(model_modes.main(sys.argv[1:], sys.modules[__name__]))
    for label, kw in SCENARIOS:
        m = model(**kw)
        print(label, {k: round(float(v), 2) for k, v in m['weights'].items()})
        print('   ', {k: round(float(v), 1) for k, v in score(m['weights']).items()})
