"""Item text lines the gear scores read outside the stat parser: lasting movement and swim speed, and the
Cursed Murloc Eye's damage line."""
import collections
import re


# Owner's gear rule. The Forever tooltip for Smelting Pants lists faster smelting.
PROFESSION_ONLY = {5199: "smelting"}


# whole lines only, so that a condition ("Mounted movement speed", "while stealthed") leaves the line unscored
MOVEMENT = (
    (re.compile(r"Equip: (?:Movement|Run) speed (increased|reduced) by (\d+)%\.?", re.I), "Movement speed (%)"),
    (re.compile(r"Equip: Swim speed (increased|reduced) by (\d+)%\.?", re.I), "Swim speed (%)"),
    # the boot enchant Minor Speed, alone or after a stat: 4% on Forever (Wowhead Forever spell 13890, read
    # 2026-12-16; Classic gave 8%)
    (re.compile(r"Enchanted: (?:\+\d+ \w+ and )?(Minor) Speed(?: Increase)?", re.I), "Movement speed (%)"),
)


def movement_line(text):
    """{stat: points of %} for a lasting movement or swim speed line (an "Equip:" line or an enchant), or None. A
    use or proc that lasts some seconds isn't one."""
    for rx, stat in MOVEMENT:
        m = rx.fullmatch(text.strip())
        if m:
            if m.group(1).lower() == "minor":
                return {stat: 4.0}
            return {stat: float(m.group(2)) * (-1 if m.group(1).lower() == "reduced" else 1)}
    return None


def movement_stats(r):
    """An item's movement and swim speed changes, from its unscored lines and a partly read enchant."""
    tot: collections.Counter[str] = collections.Counter()
    for t in ((r or {}).get("unscored") or []) + ((r or {}).get("enchant_partial") or []):
        for k, v in (movement_line(t) or {}).items():
            tot[k] += v
    return tot


EYE_LINE = "Equip: Spells and attacks deal 2 Shadow damage. Deals 4 times as much damage to Murlocs."


# The eye's Shadow damage per eligible hit (EYE_LINE): 2, and 4 times as much against Murlocs. The simulator prices
# one point of it on each eligible hit (EYE_HIT, gear_trials.ITEM_RATES); a profile's eye is that price times
# eye_damage at the profile's share of hits on Murlocs (fpl_logvalues MURLOC_SHARE).
EYE_DAMAGE, EYE_MURLOC_FACTOR = 2.0, 4.0
EYE_HIT = "Cursed Murloc Eye hit"


def eye_damage(share):
    """Mean Shadow damage per eligible hit of one eye when share of those hits are on Murlocs."""
    return EYE_DAMAGE * (1 + (EYE_MURLOC_FACTOR - 1) * share)


def has_eye(item):
    return bool(item and item.get("item_id") == 273840 and EYE_LINE in (item.get("unscored") or []))


def eye_note(share):
    return f"Assumes 2 Shadow per hit or tick, 8 vs Murlocs ({share:.0%} of hits)"
