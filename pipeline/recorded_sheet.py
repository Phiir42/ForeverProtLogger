"""The character sheet a replay of a recorded pull uses, from the snapshots around it: the snapshot whose Spirit
regeneration applies, crit buffs the sheet does not show, the Iron Creed rank, the worn items' procs and set
bonuses, and the weapon of the day."""
from dataclasses import replace

from pipeline import fpl_items
from pipeline import fpl_logvalues
from pipeline import fpl_sv
from model import pull_sim as ps
from pipeline.replay_validation import SAME_SESSION
from pipeline import rotation_conditions

IRON_CREED = "Iron Creed"


def regen_sheet(snaps, start):
    """(snapshot, kind) whose Spirit regeneration a replay of the pull starting at `start` (local ISO time) uses.
    kind "before": the newest snapshot with a readable GetManaRegen taken at most SAME_SESSION seconds before
    the pull. kind "nearest": no such snapshot, so the one closest in time on either side. (None, None) when no
    snapshot has a time and a readable rate. The measured Spirit rate after the five-second rule matched the
    nearest earlier snapshot's GetManaRegen within 1% (docs/parser-validation.md, "Spirit regeneration timing")."""
    usable = [s for s in snaps if s.get("time") and rotation_conditions.spirit_income(s) is not None]
    if not usable:
        return None, None
    t = fpl_sv.epoch_of(str(start))
    earlier = [s for s in usable if t - SAME_SESSION <= s["time"] <= t]
    if earlier:
        return max(earlier, key=lambda s: s["time"]), "before"
    return min(usable, key=lambda s: abs(s["time"] - t)), "nearest"


def recorded_crit(setup, snapshot, when, pulls, sheet_buffs=()):
    """The pull's crit chances when a crit buff was up at the pull's start and the sheet doesn't show it, or the sheet
    shows one that was gone. Rallying Cry at combat entry takes the crit of the snapshot of the time, when that
    snapshot has it too. Otherwise a buff of sheet_buffs (the export's removed buffs, with effects) that every
    pull started without takes its crit_pct off CRIT and HOLY_CRIT: a world buff that ended within a run left
    the 15 December Maraudon pulls after midnight 6% high on damage dealt (docs/parser-validation.md)."""
    ids = [fpl_logvalues.pull_buff_ids(p) for p in pulls]
    if not pulls or any(x is None for x in ids):
        return setup
    # Spell 22888 adds ten crit points (Forever tooltip, constants.yaml).
    buffs = fpl_sv.as_list((snapshot or {}).get("auras"))
    if (snapshot and 0 <= when - snapshot["time"] <= SAME_SESSION and all(22888 in x for x in ids)
            and any(a.get("spell_id") == 22888 for a in buffs if isinstance(a, dict))):
        stats = snapshot.get("stats") or {}
        crit = fpl_sv.saved_num(stats.get("GetCritChance"))
        holy = fpl_sv.saved_num(fpl_sv.lua_array_value(stats.get("GetSpellCritChance"), 2))
        if any(n is None or not 0 <= n <= 100 for n in (crit, holy)):
            return setup
        return _with_crit(setup, crit, holy)
    gone = sum(b["effects"]["crit_pct"] for b in sheet_buffs
               if b.get("spell_id") is not None and (b.get("effects") or {}).get("crit_pct")
               and all(b["spell_id"] not in x for x in ids))
    if not gone:
        return setup
    holy = setup.char.get("HOLY_CRIT")
    return _with_crit(setup, max(0.0, setup.char["CRIT"] - gone), None if holy is None else max(0.0, holy - gone))


def _with_crit(setup, crit, holy):
    char = dict(setup.char, CRIT=crit, HOLY_CRIT=holy)
    table = ps.formula_table(char["LEVEL"], char["HIT"], crit, char.get("EXP") or 0.0)
    return replace(setup, char=char, table=table)


def recorded_creed(snapshot, when):
    """A rank of zero needs a complete accounting of spent points, including on trimmed saves."""
    if not snapshot or not 0 <= when - snapshot["time"] <= SAME_SESSION:
        return None
    tree = snapshot.get("talents") or {}
    if tree.get("staged") or tree.get("unnamed") or not tree.get("points"):
        return None
    ranks = {}
    for node in fpl_sv.as_list(tree.get("nodes")):
        if not isinstance(node, dict):
            return None
        name, rank = node.get("name"), node.get("rank")
        if not isinstance(name, str) or not name or name in ranks or type(rank) is not int or rank < 0:
            return None
        ranks[name] = rank
    if sum(ranks.values()) != tree["points"] or ranks.get(IRON_CREED, 0) > 3:
        return None
    return ranks.get(IRON_CREED, 0)


def worn_item_procs(snapshot, weapon_speed, worn=None):
    """ItemProc records for the procs on the worn items' tooltips (model/item_effects.py). Set bonus lines are left
    to their own rules (Krol'dok Resolve, Ogre Dominance), and lines other code reads (EQUIP_LINES stats) give no
    proc records anyway. worn, when given, is (item ids, enchant ids) by inventory slot from a COMBATANT_INFO: an item's
    lines count only when that slot held the item, and its enchant line only when the slot held the same enchant."""
    from model import item_effects
    effects = []
    items, enchants = worn or (None, None)
    for it in fpl_sv.as_list((snapshot or {}).get("equipped")):
        if not isinstance(it, dict):
            continue
        slot = (it.get("slot") or 0) - 1
        held = items is None or (0 <= slot < len(items) and items[slot] == it.get("item_id"))
        # An enchant stays with its slot's enchant id: the same Fiery Weapon on an earlier sword still procs.
        enchanted = enchants is None or (0 <= slot < len(enchants) and enchants[slot] == (it.get("enchant_id") or 0))
        for ln in fpl_sv.as_list(it.get("tooltip")):
            text = ln.get("l") if isinstance(ln, dict) else None
            if not isinstance(text, str) or "Set:" in text:
                continue
            if text.startswith(("Equip:", "Chance on hit")) and held:
                effects += item_effects.with_known_rate(item_effects.parse(text), it.get("item_id"))
            elif text.startswith("Enchanted:") and enchanted:
                # Fiery Weapon rolls on landed swings, Holy Strike and Seal of Fury.
                # Leave compound enchants such as Crusader to gear scoring until timed Strength is modeled.
                enchant = item_effects.parse(text)
                if len(enchant) == 1 and enchant[0]["kind"] == "damage":
                    effects.extend(enchant)
    return ps.item_procs(effects, weapon_speed)


def set_pieces(snapshot, config):
    if not snapshot or not config:
        return 0
    return sum(it.get("set_id") == config["set_id"] for it in fpl_sv.as_list(snapshot.get("equipped"))
               if isinstance(it, dict))


def recorded_ogre(snapshot, trace, config):
    """Five-piece tooltip. An isolated refresh cannot establish the starting dose."""
    from pipeline.defense_observations import OGRE_ICD_MS
    if set_pieces(snapshot, config) < 5:
        return None
    for aura in trace["carry_in"]["auras"]:
        if aura["name"] == "Ogre Dominance":
            if not aura.get("charges"):
                return None
            return ps.Ogre(OGRE_ICD_MS / 1000, aura["charges"], -aura["t"])
    return ps.Ogre(OGRE_ICD_MS / 1000)


def recorded_resolve(snapshot, zone, config):
    """Replay the four-piece bonus only on a confirmed set and a measured zone."""
    from pipeline.defense_observations import RESOLVE_ICD_MS
    if not config or set_pieces(snapshot, config) < config["pieces"]:
        return None
    # Noncritical heals were all 44 in these two zones (290 of 290). The tooltip's
    # 14-22 range fits the other three (788 heals including crits). Krol'dok itself was mixed.
    # Alcaz Prison had 338 unmodified noncrits at 44 and six at 22 during Mortal Strike.
    if zone in ("Zul'Farrak", "Blackfathom Deeps", "Alcaz Prison"):
        return ps.Resolve(44, 44, RESOLVE_ICD_MS / 1000)
    if zone in ("Wailing Caverns", "The Hinterlands", "Stranglethorn Vale"):
        return ps.Resolve(14, 22, RESOLVE_ICD_MS / 1000)
    return None


def recorded_block_value(snapshot, when):
    """The last complete same-session sheet before the pull. Later gear can change the shield or flat bonus."""
    if not snapshot or not snapshot.get("time") or not 0 <= when - snapshot["time"] <= SAME_SESSION:
        return None
    value = fpl_sv.saved_num((snapshot.get("stats") or {}).get("GetShieldBlock"))
    return value if value is not None and 0 < value < float("inf") else None


def historical_strike(setup, bases, trace):
    """Use a single observed Holy Strike rank for the pull. Keep the export if the rank is ambiguous."""
    ids = {c.get("spell_id") for c in trace["casts"] if c["name"] == ps.STRIKE}
    if len(ids) != 1 or None in ids or ps.STRIKE not in setup.spells:
        return setup
    row = next((r for r in bases.get(ps.STRIKE, {}).values() if r.get("spell_id") in ids), None)
    if not row:
        return setup
    # The tooltip cost includes the player's discount. The combat event reports cost before talents.
    spells = dict(setup.spells)
    if row.get("mana") is not None:
        spells[ps.STRIKE] = replace(spells[ps.STRIKE], cost=row["mana"])
    values = dict(setup.values, HSTRIKE_BASE=row["holy"], HSTRIKE_WPN=row["weapon"])
    return replace(setup, spells=spells, values=values)


def historical_weapon(setup, sheet, consts):
    """Use the matched main hand's base speed and damage range before applying pull buffs."""
    if not sheet:
        return setup
    ratings, _ = fpl_items.ratings_table(sheet, consts)
    weapon = fpl_items.main_hand(sheet, consts, ratings)
    if not weapon or not weapon.get("speed") or any(weapon.get(k) is None for k in ("min", "max")):
        return setup
    # UnitAttackPower's first field excludes buffs. The opening log reading
    # replaces it in recorded_pull unless Crusader would be counted twice.
    ap = fpl_sv.as_list((sheet.get("stats") or {}).get("UnitAttackPower"))
    power = fpl_sv.saved_num(ap[0]) if ap else None
    if power is None:
        power = setup.char["AP"]
    bonus = power * weapon["speed"] / consts["conversions"]["AP_PER_DPS"]
    # The old weapon can have a different enchant. Proc chances use its unhasted speed.
    char = dict(setup.char, AP=power, W_SPEED=weapon["speed"],
                W_MIN=weapon["min"] + bonus, W_MAX=weapon["max"] + bonus)
    return replace(setup, char=char, item_procs=worn_item_procs(sheet, weapon["speed"]))
