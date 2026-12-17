"""Translate the calibrated character and encounter into expected effects per timed action."""
import re

from model import model_modes


def crusader_bonus(spells):
    """Holy damage bonus from the learned Seal of the Crusader tooltip."""
    tip = (spells.get("Seal of the Crusader") or {}).get("tooltip") or ""
    match = re.search(r"increasing Holy damage taken by up to (\d+)", tip)
    return int(match[1]) if match else 0


def calibrate(model, data, encounter, spells, *, mana=None, spell_power=None):
    """Run the stat-weight model with Holy Shield off, on, and with the Crusader bonus.

    Returns (RotationRules fields, direct per-cast values, the intermediate evidence).
    """
    state, _, _ = model_modes.merged(model, data, "buff_independent")
    c, a = state["CHAR"].copy(), state["ASSUMPTIONS"]
    if mana is not None:
        c["MANA"] = mana
    if spell_power is not None:
        c["SP"] = spell_power
    crusader_power = crusader_bonus(spells)

    def baseline(shield, bonus=0):
        return model.model(c=c, f=state["FIGHT"], t=state["TALENTS"], a=a, only_stamina_weight=True,
                           threat_only=True,
                           **encounter, MANA_LIMITED=False, HOLY_SHIELD=shield, target_holy=bonus)

    off = baseline(False)
    shield_known = bool(state["TALENTS"]["HOLY_SHIELD"] and "Holy Shield" in spells)
    on = baseline(shield_known) if shield_known else off
    judged = baseline(False, crusader_power) if crusader_power else off
    judged_on = baseline(shield_known, crusader_power) if crusader_power and shield_known else judged
    if "sheet" in off:
        c.update(off["sheet"])
    i0, i1, ij = (r["info"] for r in (off, on, judged))
    procs = i1["hs_procs_per_s"]
    contact_rate = i1["hs_up"] * i1["swings_in_per_s"]
    conditional_block = procs / contact_rate if contact_rate else 0.0

    def melee(result):
        return result["parts"]["white"] + result["info"].get("eye_melee_tps", 0.)

    def passive(result):
        return melee(result) + sum(result["parts"][name] for name in ("ret_aura", "shield_spike", "other"))

    def refund(rate):
        # Expected successful mana returns after the three-second internal cooldown.
        return rate / (1 + a["SS_ICD"] * rate) * a["SS_REFUND"] * c["MANA"]

    extra_refund = refund(i1["blocks_per_s"]) - refund(i0["blocks_per_s"])
    holy = (1 + a["RF_ALL"] + a["RF_HOLY"] if a["RF"] == "add" else (1 + a["RF_ALL"]) * (1 + a["RF_HOLY"]))
    shield_proc = (on["parts"]["holy_shield"] + passive(on) - passive(off)) / procs if procs else 0.0
    # Net damage with Fury absorptions removed. Passive Resolve healing stays in both calculations.
    base_damage = i0["net_dtps"] + i0["absorb"]
    shield_saved = (base_damage - i1["net_dtps"] - i1["absorb"]) / procs if procs else 0.0
    fields = dict(
        max_mana=c["MANA"], base_threat_per_second=passive(off), base_damage_per_second=base_damage,
        base_mana_per_second=c["MP5"] / 5 + refund(i0["blocks_per_s"]) + state["ASSUMPTIONS"]["MANA_SPRING"],
        spirit_mana_per_second=a["REGEN_BASE"] + a["SPI_REGEN"] * c["SPI"],
        fury_duration=a["SEAL_DUR"], fury_threat_per_second=off["parts"]["seal"],
        fury_prevention_per_second=i0["absorb"],
        crusader_fury_threat_per_second=judged["parts"]["seal"] - off["parts"]["seal"],
        crusader_fury_prevention_per_second=ij["absorb"] - i0["absorb"],
        shield_procs_per_second=contact_rate and conditional_block * i1["swings_in_per_s"],
        shield_threat_per_proc=shield_proc, shield_prevention_per_proc=shield_saved,
        shield_fury_threat_per_proc=(on["parts"]["seal"] - off["parts"]["seal"]) / procs if procs else 0.0,
        shield_fury_prevention_per_proc=(i1["absorb"] - i0["absorb"]) / procs if procs else 0.0,
        # Crusader's bonus on the seal hits of those Reckoning swings
        shield_crusader_fury_threat_per_proc=((judged_on["parts"]["seal"] - judged["parts"]["seal"])
                                              - (on["parts"]["seal"] - off["parts"]["seal"])) / procs if procs else 0.0,
        shield_crusader_fury_prevention_per_proc=((judged_on["info"]["absorb"] - ij["absorb"])
                                                  - (i1["absorb"] - i0["absorb"])) / procs if procs else 0.0,
        shield_crusader_threat_per_proc=(1 - a["HSH_MISS"] / 100) * a["C_HSHIELD"] * crusader_power
        * holy * a["HS_THREAT"],
        consecration_primary_threat_per_tick=i0["cons_primary_per_tick"],
        consecration_extra_threat_per_tick=i0["cons_extra_per_tick"],
        consecration_threat_per_tick=(min(encounter["N_MOBS"], 4) * i0["cons_primary_per_tick"]
                                     + max(encounter["N_MOBS"] - 4, 0) * i0["cons_extra_per_tick"]),
        consecration_crusader_threat_per_tick=ij["cons_primary_per_tick"] - i0["cons_primary_per_tick"],
    )
    direct = {
        "Judgement": (i0["judgement_per_cast"], ij["judgement_per_cast"] - i0["judgement_per_cast"]),
        "Holy Strike": (i0["holy_strike_per_cast"], ij["holy_strike_per_cast"] - i0["holy_strike_per_cast"]),
    }
    direct["Swift Judgement"] = direct["Judgement"]
    # Hammer of Wrath crits on the Holy spell crit chance for twice the damage: 8 crits in 68 casts, all at 2.0
    # times (docs/parser-validation.md, "Touch of the Grave and Hammer of Wrath").
    holy_crit = c["HOLY_CRIT"] if c.get("HOLY_CRIT") is not None else c["CRIT"] + c["INT"] / a["INT_PER_SPELL_CRIT"]
    evidence = dict(crusader_power=crusader_power, conditional_block=conditional_block, holy_threat=holy,
                    incoming=i0, talents=state["TALENTS"], assumptions=a,
                    swings=i0["swings_out"], landing=i0["landing"], judge_landing=i0["judge_landing"],
                    extra_swings=(i1["reck_per_s"] - i0["reck_per_s"]) / i1["hs_up"] if i1["hs_up"] else 0,
                    execute_multiplier=holy * (1 - max(0.0, a["JUDGE_MISS"]) / 100) * (1 + holy_crit / 100),
                    base_block=i0["blocks_per_s"] / i0["swings_in_per_s"] if i0["swings_in_per_s"] else 0,
                    white_threat_per_second=melee(off),
                    refund_fraction=a["SS_REFUND"], passive_mana=c["MP5"] / 5,
                    swing_threat=melee(off) + off["parts"]["seal"],
                    extra_refund_per_proc=extra_refund / procs if procs else 0,
                    shield_damage_threat_per_proc=on["parts"]["holy_shield"] / procs if procs else 0,
                    blocks_per_second=(i0["blocks_per_s"], i1["blocks_per_s"]),
                    refund=refund,
                    extra_refund_per_active_second=extra_refund / i1["hs_up"] if i1["hs_up"] else 0)
    return fields, direct, evidence
