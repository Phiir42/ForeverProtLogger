"""Enchants apart from the items they are on.

Gear scores compare items without their enchants (Chris, 2026-12-16: an item's score must not depend on the enchant
it happens to carry, and an enchant that can go on the new item must not count against the swap). base_item takes an
item record's enchant off; enchant_part returns the enchant alone so enchant_values can score it by itself.

An item record (pipeline/fpl_items.item_record) holds its enchant in several fields: `enchant` (the stats of a fully
or partly read "Enchanted:" line), `enchant_partial` (a line read in part, such as "+7 Stamina and Minor Speed
Increase"), `unscored` (a line with no stats read, such as "Enchanted: Mithril Spike (16-20)"), `effects` (a weapon
enchant's proc, item_effects.ENCHANT_EFFECTS, whose text keeps the "Enchanted:" line) and `mithril_spike` (a shield's
enchant ID compared with constants.yaml gear.mithril_spike_enchant_id).
"""
import re
from pathlib import Path

import yaml

from model import item_effects

CATALOGUE = Path(__file__).resolve().parents[1] / "config" / "enchants.yaml"
ENCHANT_PREFIX = "Enchanted:"
# Mithril Shield Spike's line on the item: "Enchanted: Mithril Spike (16-20)" (enchant 463, constants.yaml).
MITHRIL_SPIKE = re.compile(r"^Enchanted: Mithril (?:Shield )?Spike\b", re.I)
# a slaying enchant: weapon damage against one creature type ("Enchanted: Beastslaying +6")
SLAYING = re.compile(r"^Enchanted: (Beast|Demon|Undead|Elemental|Dragon|Giant)slaying \+(\d+)$")
# Striking: "Enchanted: Weapon Damage +4" (Classic's line; enchants 943, 805, 1897 give +3, +4, +5)
WEAPON_DAMAGE = re.compile(r"^Enchanted: (?:Weapon Damage \+(\d+)|\+(\d+) Weapon Damage)$")


def is_enchant_text(text):
    return isinstance(text, str) and text.startswith(ENCHANT_PREFIX)


def enchant_id(link):
    """The enchant field of an item link or item string (0 when none)."""
    m = re.search(r"item:\d+:(\d*)", link or "")
    return int(m.group(1) or 0) if m else 0


def _texts(r):
    """The item's "Enchanted:" lines, each once, in tooltip order."""
    out = []
    for t in [*(r.get("unscored") or []), *(r.get("enchant_partial") or []),
              *(e.get("text") for e in r.get("effects") or [])]:
        if is_enchant_text(t) and t not in out:
            out.append(t)
    return out


def has_enchant(r):
    return bool(r and (r.get("enchant") or _texts(r) or r.get("mithril_spike") is True or r.get("enchant_name")))


def base_item(r):
    """The item record without its enchant, for item comparisons. A shield without its enchant has no Mithril Spike.
    The enchant itself is kept under "enchant_part" so the comparison notes can name what was left out. An item with
    no enchant is returned as it is."""
    if not has_enchant(r):
        return r
    out: dict[str, object] = dict(r, enchant={})
    part = enchant_part(r)
    if part:
        out["enchant_part"] = part
    out.pop("enchant_partial", None)
    out["unscored"] = [t for t in r.get("unscored") or [] if not is_enchant_text(t)]
    if "effects" in r:
        out["effects"] = [e for e in r.get("effects") or [] if not is_enchant_text(e.get("text"))]
    if r.get("procs"):
        out["procs"] = [t for t in r["procs"] if not is_enchant_text(t)]
    if r.get("equip_loc") == "INVTYPE_SHIELD":
        out["mithril_spike"] = False
    return out


def short_name(text):
    """An "Enchanted:" line as a name: "Enchanted: Mithril Spike (16-20)" -> "Mithril Spike"."""
    t = re.sub(r"^Enchanted: (?:Enchant \w+ - )?", "", text).rstrip(".")
    return re.sub(r" \(\d+-\d+\)$", "", t)


ALL_STATS = ("Strength", "Agility", "Stamina", "Intellect", "Spirit")


def stats_name(stats):
    """"+7 Strength", or "+4 All Stats" when the five base stats are equal."""
    if set(stats) >= set(ALL_STATS) and len({stats[k] for k in ALL_STATS}) == 1:
        stats = {"All Stats": stats["Strength"], **{k: v for k, v in stats.items() if k not in ALL_STATS}}
    return ", ".join(f"+{v:g} {k}" for k, v in stats.items())


def _weapon_bonus(r, texts):
    """Damage per swing against one creature type and against all targets."""
    slaying = next(((m.group(1), int(m.group(2))) for m in map(SLAYING.match, texts) if m), None)
    damage = r.get("enchant_weapon_damage") or next((int(m.group(1) or m.group(2))
                                                    for m in map(WEAPON_DAMAGE.match, texts) if m), None)
    return slaying, damage


def enchant_part(r):
    """The item's enchant alone, or None: dict(key, id, name, slot, equip_loc, item, stats, effects, texts, spike,
    slaying, weapon_damage, partial). key is the enchant ID from the link as a string when there is one (the addon
    looks values up by it; a string so the table's keys sort), else the name. slaying is (creature type, damage) for
    a slaying enchant, weapon_damage the damage a Striking enchant adds to every swing."""
    if not has_enchant(r):
        return None
    texts = _texts(r)
    eid = enchant_id(r.get("link"))
    spike = r.get("mithril_spike") is True or any(MITHRIL_SPIKE.match(t) for t in texts)
    name = r.get("enchant_name") or (short_name(texts[0]) if texts else stats_name(r.get("enchant") or {})) \
        or "Mithril Spike"
    slaying, damage = _weapon_bonus(r, texts)
    return dict(key=str(eid) if eid else name, id=eid or None, name=name, slot=r.get("slot"),
                equip_loc=r.get("equip_loc"), item=r.get("name"), stats=dict(r.get("enchant") or {}),
                effects=[e for e in r.get("effects") or [] if is_enchant_text(e.get("text"))],
                texts=texts, spike=spike, slaying=slaying, weapon_damage=damage,
                partial=list(r.get("enchant_partial") or []))


def lost_note(worn, lost, new, own, counted=False):
    """What a weapon swap does to your enchants: the enchant name lost with the worn item, and own, the new item's
    enchant name or None. counted says that the swap's value includes it. None when nothing is lost."""
    if not lost or lost == own:
        return None
    start = "counts" if counted else "not counted:"
    lose, gain = ("losing", "gaining") if counted else ("you lose", "gain")
    return f"{start} {lose} {lost} on {worn}" + (f" and {gain} {own} on {new}" if own else "")


def load_catalog(path=CATALOGUE):
    """config/enchants.yaml's entries (written by pipeline/enchant_catalog.py)."""
    return yaml.safe_load(path.read_text(encoding="utf-8")) or []


def catalog_records(level=None, path=CATALOGUE):
    """Item-like records of the catalogue for enchant_part: an "item:0:<id>" link, the enchant's stats, its proc
    effects (item_effects), Mithril Spike and weapon damage, and the slots it goes on (catalog_slots). With level,
    without the enchants that need a higher character level."""
    out = []
    for e in load_catalog(path):
        if level is not None and e.get("level", 0) > level:
            continue
        text = f"Enchanted: {e['effect']}" if e.get("effect") else None
        out.append(dict(name=e["name"], link=f"item:0:{e['id']}", enchant_name=e["name"],
                        enchant=dict(e.get("stats") or {}), effects=item_effects.parse(text) if text else [],
                        unscored=[], catalog_slots=e["slots"], mithril_spike=bool(e.get("spike")),
                        enchant_weapon_damage=e.get("weapon_damage")))
    return out
