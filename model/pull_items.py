"""Worn item procs the pull simulator rolls: ItemProc records and item_procs, which builds them from the item_effects
records of the worn items' lines. pull_rules re-exports both."""
from dataclasses import dataclass, replace

from model.guardians import GUARDIANS, Guardian


@dataclass(frozen=True)
class ItemProc:
    """An item proc the simulator rolls: on `triggers` ("hit": a landed white swing or Holy Strike, "spell": a landed
    Judgement, Exorcism or Hammer of Wrath, "struck": an enemy swing that reaches you, "hurt": one that does damage, "block": a
    block), with
    `chance` per event and `cooldown` seconds after a proc. It deals `damage` to `targets` enemies (Holy damage
    takes the Holy threat multiplier, other schools the physical one; vs: (creature type, multiplier) pairs), heals
    `heal`, returns `mana`, adds `extra_attacks` to your next swing (as Reckoning's are) or summons `guardian`
    (model/guardians.py) against the enemy hit. A damage over time is dealt at the proc. A timed all-school reduction
    applies to each subsequent hit while active. per_minute says that chance is a rate per minute at the weapon's
    swing time (at_speed)."""
    name: str
    triggers: tuple
    chance: float
    cooldown: float = 0.0
    damage: float = 0.0
    holy: bool = False
    targets: int = 1
    vs: tuple = ()
    heal: float = 0.0
    mana: float = 0.0
    extra_attacks: int = 0
    reduction: float = 0.0
    reduction_seconds: float = 0.0
    guardian: Guardian | None = None
    per_minute: bool = False

    def at_speed(self, factor):
        """The proc with a weapon whose swing time is factor times as long. A proc with a rate per minute rolls more
        often per hit on a slower weapon; one with a chance per event does not change."""
        return replace(self, chance=min(1.0, self.chance * factor)) if self.per_minute else self


SIM_TRIGGERS = {"hit": ("hit",), "attack": ("hit", "spell"), "spell": ("spell",), "struck": ("struck",),
                "block": ("block",)}


def _proc_values(e):
    """Return the effect parameters for ItemProc, or None for an unsupported absorb."""
    amount = e.get("amount") or 0.0
    if e["kind"] == "damage":
        kw = dict(damage=amount, holy=e.get("school") == "Holy", targets=int(e.get("targets") or 1),
                  vs=tuple(sorted((e.get("vs") or {}).items())))
    elif e["kind"] == "absorb":
        # Force of Will (11810) reduces every hit. A fixed pool or a school restriction needs other rules.
        if e.get("school") != "All" or not e.get("absorb_per_hit") or not e.get("seconds"):
            return None
        kw = dict(reduction=e["absorb_per_hit"], reduction_seconds=e["seconds"])
    elif e["kind"] == "heal":
        kw = dict(heal=amount)
    elif e["kind"] == "mana":
        kw = dict(mana=amount)
    elif e["kind"] == "guardian":
        kw = dict(guardian=GUARDIANS[e["product"]])
    else:
        kw = dict(extra_attacks=int(e.get("attacks") or 1))
    return kw


PLAYED_KINDS = ("damage", "heal", "mana", "extra_attacks", "absorb", "guardian")


def item_procs(effects, weapon_speed, defaults=None):
    """ItemProc records for the item_effects records the simulator plays: procs on your hits, spells, the swings
    that reach you and blocks, that deal damage, heal, return mana, give extra attacks or summon a guardian. A proc
    with a rate per minute rolls ppm x weapon_speed / 60 per hit; one whose tooltip gives no rate takes
    item_effects.DEFAULTS."""
    from model import item_effects
    d = {**item_effects.DEFAULTS, **(defaults or {})}
    fallback = dict(hit=d["hit_ppm"] * weapon_speed / 60, attack=d["attack_chance"], spell=d["spell_chance"],
                    struck=d["struck_chance"], block=d["block_chance"])
    out = []
    for e in effects or ():
        triggers = SIM_TRIGGERS.get(e.get("trigger"))
        if not triggers or e["kind"] not in PLAYED_KINDS or e.get("every"):
            continue
        if e.get("per_cast") or e.get("self_share") or e.get("zone_only"):
            continue
        chance = e.get("chance")
        per_minute = chance is None and bool(e.get("ppm") or e["trigger"] == "hit")
        if chance is None and e.get("ppm"):
            chance = e["ppm"] * weapon_speed / 60
        if chance is None:
            chance = fallback[e["trigger"]]
        if triggers == ("struck",) and chance < 1:
            triggers = ("hurt",)     # a full block or a full absorb rolls no proc (item_effects.DEFAULTS, struck_hurts)
        kw = _proc_values(e)
        if kw is None:
            continue
        out.append(ItemProc(name=e["text"].removeprefix("Equip: "), triggers=triggers,
                            chance=min(1.0, chance), per_minute=per_minute,
                            cooldown=e.get("cooldown_s") or 0.0, **kw))
    return tuple(out)
