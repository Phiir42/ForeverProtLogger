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
    if kind == "ability_mod":
        return paladin_mods.equivalents(effect, r)
    by_rate = _BY_RATE.get(kind)
    if by_rate is None:
        return {}
    rate = proc_rate(effect, r)
    return by_rate(effect, r, rate) if rate > 0 else {}


def _uptime(rate, seconds):
    """The share of time an effect lasting seconds is up when it starts rate times a second (Poisson)."""
    return 1 - pow(2.718281828, -rate * seconds)


def _spell_taken(effect, r, rate):
    covered = min(1.0, (effect.get("targets") or 1) / max(1.0, r.get("n_mobs") or 1))
    return {"Threat (%)": effect["percent"] * SPELL_THREAT_SHARE * covered * _uptime(rate, effect["seconds"])}


def _melee_immune(effect, r, rate):
    phys = r.get("phys_dps") or 0.0
    share = phys / (phys + (r.get("magic_dps") or 0.0)) if phys else 0.0
    return {"Incoming damage (%)": -100 * share * _uptime(rate, effect["seconds"])}


def _enemy_stun(effect, r, rate):
    if r.get("boss") or not r.get("n_mobs"):
        return {}
    covered = min(1.0, (effect.get("targets") or 1) / r["n_mobs"])
    if effect.get("only_vs"):
        covered *= r["types"].get(effect["only_vs"], 0.0)
    return {"Incoming damage (%)": -100 * covered * _uptime(rate, effect["seconds"])}


def _enemy_silence_disarm(effect, r, rate):
    if r.get("boss") or not r.get("n_mobs"):
        return {}
    phys, magic = r.get("phys_dps") or 0.0, r.get("magic_dps") or 0.0
    if phys + magic <= 0:
        return {}
    covered = min(1.0, (effect.get("targets") or 1) / r["n_mobs"])
    up = _uptime(rate, effect["seconds"])
    if effect["kind"] == "enemy_silence":
        share = magic / (phys + magic)
    else:
        # Humanoids carry weapons. Of the enemies whose type isn't known (inside dungeons only Undead and Demons are
        # counted, creature_targets.history_shares), half are taken to.
        types = r.get("types") or {}
        armed = types.get("Humanoid", 0.0) + 0.5 * max(0.0, 1 - sum(types.values()))
        share = DISARM_CUT * armed * phys / (phys + magic)
    return {"Incoming damage (%)": -100 * covered * up * share}


def _enemy_ap(effect, r, rate):
    if not r.get("phys_dps") or not r.get("n_mobs"):
        return {}
    per_mob = r["phys_dps"] / r["n_mobs"]
    share = min(1.0, (effect["amount"] / AP_PER_DPS) / max(1e-9, per_mob))
    covered = min(1.0, (effect.get("targets") or 1) / r["n_mobs"])
    return {"Incoming damage (%)": -100 * share * covered * _uptime(rate, effect["seconds"])}


def _helper(effect, r, rate):
    """A summoned creature's damage per second of pull, with no threat of yours, for its time inside the pull."""
    return {"Guardian damage per s": effect["dps"] * min(effect["seconds"], r["t_pull"]) * rate}


# Swap stats of the kinds valued from their proc or use rate, given a positive rate.
_BY_RATE = dict(spell_taken=_spell_taken, melee_immune=_melee_immune, enemy_stun=_enemy_stun,
                enemy_silence=_enemy_silence_disarm, enemy_disarm=_enemy_silence_disarm, enemy_ap=_enemy_ap,
                helper=_helper)
