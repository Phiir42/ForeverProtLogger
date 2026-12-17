"""Model swap stats for the effect kinds model/item_effect_rules.py adds (its docstring describes each kind)."""
from model import paladin_mods

AP_PER_DPS = 14.0       # the game: 14 attack power add 1 damage per second to a melee swing
# A disarmed NPC that wields a weapon deals 50-70% less melee damage (Wowpedia's vanilla archive, "Disarm"); the low
# end.
DISARM_CUT = 0.5
# Your spell damage's share of your threat: Holy (Consecration, Retribution Aura, Holy Shield, Judgement and Seal of
# Fury, Holy Strike) at Righteous Fury's Holy multiplier 1.9 over other damage, plus Touch of the Grave and Fiery
# Weapon; 0.70 in the 14 December Maraudon log summary (Holy alone 0.65).
SPELL_THREAT_SHARE = 0.70
STAT_KEYS = {"Strength": "STR", "Agility": "AGI", "Stamina": "STA", "Intellect": "INT", "Spirit": "SPI",
             "Armor": "ARMOR"}


def equivalents(effect, r, proc_rate, uptime):
    """Model swap stats for the kinds this module adds, in item_effects' rate terms; {} for any other kind.
    proc_rate and uptime are item_effects.proc_rate (procs or uses a second) and item_effects.uptime."""
    kind = effect["kind"]
    if kind == "mana_cost":
        return {"MP5": effect["percent"] / 100 * r["mana_cost"] * r["spell_casts"] * 5}
    if kind == "school_taken":
        return {"Incoming damage (%)": effect["percent"] * r["mag_shares"].get(effect["school"], 0.0)}
    if kind == "attack_speed":
        if effect["trigger"] not in ("hit", "attack", "use", "struck", "spell", "equip"):
            return {}
        up = 1.0 if effect["trigger"] == "equip" else uptime(effect, r)
        return {"Extra attack chance": effect["percent"] / 100 * up} if up > 0 else {}
    if kind == "spell_taken":
        rate = proc_rate(effect, r)
        if rate <= 0:
            return {}
        covered = min(1.0, (effect.get("targets") or 1) / max(1.0, r.get("n_mobs") or 1))
        up = 1 - pow(2.718281828, -rate * effect["seconds"])
        return {"Threat (%)": effect["percent"] * SPELL_THREAT_SHARE * covered * up}
    if kind == "ability_mod":
        return paladin_mods.equivalents(effect, r)
    if kind == "melee_immune":
        rate = proc_rate(effect, r)
        phys = r.get("phys_dps") or 0.0
        share = phys / (phys + (r.get("magic_dps") or 0.0)) if phys else 0.0
        return {"Incoming damage (%)": -100 * share * (1 - pow(2.718281828,
            -rate * effect["seconds"]))} if rate > 0 else {}
    if kind == "enemy_stun":
        rate = proc_rate(effect, r)
        if rate <= 0 or r.get("boss") or not r.get("n_mobs"):
            return {}
        covered = min(1.0, (effect.get("targets") or 1) / r["n_mobs"])
        if effect.get("only_vs"):
            covered *= r["types"].get(effect["only_vs"], 0.0)
        up = 1 - pow(2.718281828, -rate * effect["seconds"])
        return {"Incoming damage (%)": -100 * covered * up}
    if kind in ("enemy_silence", "enemy_disarm"):
        rate = proc_rate(effect, r)
        if rate <= 0 or r.get("boss") or not r.get("n_mobs"):
            return {}
        phys, magic = r.get("phys_dps") or 0.0, r.get("magic_dps") or 0.0
        if phys + magic <= 0:
            return {}
        covered = min(1.0, (effect.get("targets") or 1) / r["n_mobs"])
        up = 1 - pow(2.718281828, -rate * effect["seconds"])
        if kind == "enemy_silence":
            share = magic / (phys + magic)
        else:
            armed = r["types"].get("Humanoid", 0.0) if r.get("types") else 0.5
            share = DISARM_CUT * armed * phys / (phys + magic)
        return {"Incoming damage (%)": -100 * covered * up * share}
    if kind == "enemy_ap":
        rate = proc_rate(effect, r)
        if rate <= 0 or not r.get("phys_dps") or not r.get("n_mobs"):
            return {}
        per_mob = r["phys_dps"] / r["n_mobs"]
        share = min(1.0, (effect["amount"] / AP_PER_DPS) / max(1e-9, per_mob))
        covered = min(1.0, (effect.get("targets") or 1) / r["n_mobs"])
        up = 1 - pow(2.718281828, -rate * effect["seconds"])
        return {"Incoming damage (%)": -100 * share * covered * up}
    return {}
