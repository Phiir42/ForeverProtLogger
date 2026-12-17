"""Item text lines the gear scores read outside the stat parser: lasting movement and swim speed, and the
Cursed Murloc Eye's damage line."""
import collections
import re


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


def has_eye(item):
    return bool(item and item.get("item_id") == 273840 and EYE_LINE in (item.get("unscored") or []))


def eye_note(share):
    return f"Assumes 2 Shadow per hit or tick, 8 vs Murlocs ({share:.0%} of hits)"
