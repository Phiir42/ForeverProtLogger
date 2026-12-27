"""Sort the gear in the saved bags and bank into Wear, Keep (with the situation) or Sell, from the score table's
per-encounter swap deltas. The table and the addon's /fpl gear list and tooltip line read the same verdicts."""
import math
import re

from model import enchants, item_effects, model_modes
from model.item_lines import PROFESSION_ONLY

# Band profiles: the item must win all three present to be worn everywhere.
BANDS = ("1 attacker", "2-4 attackers", "5+ attackers")
SHORT = {"1 attacker": "single target", "2-4 attackers": "2-4 mobs", "5+ attackers": "5+ mobs"}
# Off-type armor (the owner's rule, 12-15): gear scores discourage taking other classes' loot, cloth very heavily,
# leather heavily, mail less; cloaks are exempt. The multiples of the swap's error margin an off-type piece must win
# by are a judgement that encodes that order, not a measurement. Mail counts as off-type from level 40, when
# paladins learn plate (game fact).
OFF_TYPE_MARGINS = {"Cloth": 3.0, "Leather": 2.0, "Mail": 1.0}
PLATE_LEVEL = 40
# A set that deals this much more damage (percent, the mean of pulls of 1 and of 2 to 4 enemies) fights about 2% faster
# when questing: each 1% of damage saved 0.8 to 0.9% of the simulated fighting time alone, and 0.7% with a priest (26
# December 2026). The 2% is the difference that counts as equal for survival (model/gear_limits.py).
QUEST_DAMAGE = 2.5
# How far the priced damage difference of two sets can be off beyond the error of its simulations (percent damage), from
# replays of whole sets on 26 and 27 December 2026. The first two are one standard error. With 0.1, 13 of 14 items that
# were not used to set it agreed. With 0.9, the 8 weapons that this rule sells and that had never been simulated agreed,
# and none saved over 1.6% of the fighting time outdoors. A weapon that grants extra attacks can be much better than its
# price: an extra attack counts for about half of its simulated worth, and Flurry Axe saves 3% of the fighting time
# against one enemy outdoors, which neither its price nor its replay in dungeon pulls shows. Such a weapon is sold only
# when its loss covers the worst miss in any replay (Ironfoe).
DAMAGE_ERROR = 0.1
WEAPON_DAMAGE_ERROR = 0.9
EXTRA_ATTACK_MISS = 4.8
# Profession tools the game requires in the bags: a Mining Pick to mine, a Blacksmith Hammer for blacksmithing
# recipes, an Arclight Spanner for engineering recipes, a Skinning Knife to skin (item ids from the game data).
TOOLS = {2901: "mining", 5956: "blacksmithing", 6219: "engineering", 7005: "skinning"}
PROFESSIONS = (("fishing", "fishing"), ("smelt", "smelting"), ("mining", "mining"), ("herbalism", "herbalism"),
               ("skinning", "skinning"), ("blacksmith", "blacksmithing"), ("engineering", "engineering"),
               ("enchanting", "enchanting"), ("leatherworking", "leatherworking"), ("tailoring", "tailoring"),
               ("alchemy", "alchemy"), ("cooking", "cooking"), ("first aid", "first aid"))
# Lightforge pieces and the Protection version of the Soulforge piece that each is traded for. The quest chain starts at
# level 58 with An Earnest Proposition (quest 97411, Mokvar in Orgrimmar), takes the named piece and gives back the
# other one: bracers, then belt and gloves, then boots, legs and shoulders, then helm and chest. Read on 2026-12-24 at
# https://outof.games/realms/forever/quest/97411-an-earnest-proposition/ and
# https://www.warcrafttavern.com/forever/guides/dungeon-set-2-quests/. The pieces themselves score below
# other level 50 to 60 gear.
TRADE_UPS = {16722: "Soulforge Wristguards", 16723: "Soulforge Waistguard", 16724: "Soulforge Handguards",
             16725: "Soulforge Sabatons", 16726: "Soulforge Chestguards", 16727: "Soulforge Faceguard",
             16728: "Soulforge Legguards", 16729: "Soulforge Pauldrons"}
TRADE_UP_LEVEL = 58
# Travel uses that no fight scores: swim speed, run speed out of combat, mount speed, breathing underwater.
UTILITY = ((re.compile(r"swim speed (?:increased|by \d)", re.I), "swimming"),
           (re.compile(r"water breathing|breathe underwater", re.I), "underwater breathing"),
           (re.compile(r"mount(?:ed)? (?:movement )?speed (?:increased|by \d)", re.I), "riding"),
           (re.compile(r"(?:run|movement) speed (?:increased|slightly increased|by \d)", re.I), "running"))


def money(copper):
    """Vendor price as the game writes it, such as 69s 76c."""
    if copper is None:
        return "vendor price unknown"
    if not copper:
        return "no vendor price"
    gold, rest = divmod(int(copper), 10000)
    silver, cop = divmod(rest, 100)
    return " ".join(f"{v}{u}" for v, u in ((gold, "g"), (silver, "s"), (cop, "c")) if v)


def _lines(item):
    texts = list(item.get("unscored") or ())
    texts += [e.get("text") or "" for e in item.get("effects") or ()]
    return texts


def _profession(item):
    if item.get("item_id") in TOOLS:
        return TOOLS[item["item_id"]]
    if item.get("subclass") == "Fishing Pole":
        return "fishing"
    for text in _lines(item):
        low = text.lower()
        if "crafting time" in low or "increased" in low and any(w in low for w, _ in PROFESSIONS):
            for word, name in PROFESSIONS:
                if word in low:
                    return name
    for effect in item.get("effects") or ():
        if effect.get("reason") == "profession or quest":
            return "profession"
    return None


def _utility(item):
    for text in _lines(item):
        for rx, use in UTILITY:
            if rx.search(text):
                return use
    return None


def _off_type(item, level):
    """The margin multiple an off-type armor piece must win by, or 0 for plate, shields and cloaks."""
    if item.get("cls") != "Armor" or item.get("equip_loc") == "INVTYPE_CLOAK":
        return 0.0
    sub = item.get("subclass")
    if sub == "Mail" and (level or 0) < PLATE_LEVEL:
        return 0.0
    return OFF_TYPE_MARGINS.get(sub, 0.0)


def _short(label):
    return SHORT.get(label, label)


def _wins(scores, profiles, need):
    """Profile labels and scenario labels where the item beats the worn one by more than need x its margin."""
    fights, scenarios, best = [], [], None
    for i, profile in enumerate(profiles):
        row = _row(scores, i)
        if not row or row.get("delta") is None:
            continue
        bar = need * (row.get("margin") or 0.0)
        delta = row["delta"]
        best = delta if best is None else max(best, delta)
        if round(delta, 2) > bar:
            fights.append(profile["label"])
        for effect in row.get("scenarios") or ():
            total = delta + effect["value"]
            if round(total, 2) > bar and round(effect["value"], 2) > 0:
                scenarios.append(re.sub(r"\s*\(.*\)$", "", effect["label"]))
            best = max(best, total)
    return fights, list(dict.fromkeys(scenarios)), best


def _row(scores, i):
    """Profile number i's score row (from 0), from a list or the table's {1: row}."""
    if isinstance(scores, list):
        return scores[i] if i < len(scores) else None
    return (scores or {}).get(i + 1)


def _worn(cache, slot):
    equipped = cache.get("equipped") or {}
    return equipped.get(slot) or equipped.get(str(slot)) or {}


def _fight_names(labels, profiles):
    """The pull sizes by name, then the bosses: one by name, all as "bosses", else how many of them."""
    names = [SHORT[label] for label in BANDS if label in labels]
    bosses = [label for label in labels if label not in BANDS]
    total = sum(p["label"] not in BANDS for p in profiles)
    if bosses:
        names.append(bosses[0] if len(bosses) == 1 else "bosses" if len(bosses) == total else
                     f"{len(bosses)} of {total} bosses")
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _run_slot(entry, profiles, fights, need):
    """The one slot in which a ring or trinket wins all these fights, or None: the better one over the pulls of a run, as
    the item's tooltip picks it (bothSlots in ItemCompare.lua)."""
    if not entry.get("other"):
        return None
    found = []
    pairs = [{row["slot"]: row for part in ("scores", "other") if (row := _row(entry.get(part), i))}
             for i in range(len(profiles))]
    for slot in set().union(*pairs):
        rows = [pair.get(slot) for pair in pairs]
        total = sum((p.get("share") or 0.0) * r["delta"] for p, r in zip(profiles, rows) if r)
        if all(rows) and set(fights) <= set(_wins(rows, profiles, need)[0]):
            found.append((total, -slot))
    return -max(found)[1] if found else None


def _replaced(cache, entry, fights, need):
    """The worn item to take off. When a ring or trinket has no single one to replace in all its fights, each worn item
    with the fights it is replaced in."""
    profiles, scores = cache.get("profiles") or [], entry["scores"]
    if name := _worn(cache, _run_slot(entry, profiles, fights, need)).get("name"):
        return f"replaces {name}"
    by_name: dict[str | None, list[str]] = {}
    for i, profile in enumerate(profiles):
        if profile["label"] in fights:
            name = _worn(cache, (_row(scores, i) or {}).get("slot")).get("name")
            by_name.setdefault(name, []).append(profile["label"])
    if None in by_name or not by_name:
        return "beats worn gear"
    if len(by_name) == 1:
        return f"replaces {next(iter(by_name))}"
    return "replaces " + ", ".join(f"{name} on {_fight_names(labels, profiles)}" for name, labels in by_name.items())


def _enchants(item, cache):
    """(worn weapon, its enchant, the item's own enchant) for a weapon that takes an enchant off you, or None."""
    if item.get("equip_loc") not in model_modes.WEAPON_LOCS:
        return None
    info, worn = cache.get("enchants") or {}, _worn(cache, 16)
    lost, own = worn.get("enchant"), enchants.enchant_part(item) or {}
    name = (info.get(lost) or {}).get("name")
    return (worn, (lost, name), (own.get("key"), own.get("name"))) if name and name != own.get("name") else None


def _as_enchanted(item, cache, scores):
    """The item's score rows with the weapon enchant you would lose taken off and its own put on, or None when nothing is
    lost or a value is missing. The scores compare weapons without enchants, and an enchant stays on the old weapon."""
    found = _enchants(item, cache)
    if not found:
        return None
    _, (lost, _), (own, _) = found
    rows = []
    for i, profile in enumerate(cache.get("profiles") or []):
        row, worth = _row(scores, i), profile.get("enchants") or {}
        loss, gain = (worth.get(key, {}).get("value") if key else 0.0 for key in (lost, own))
        if loss is None or gain is None:
            return None
        rows.append(row and dict(row, delta=None if row.get("delta") is None else row["delta"] - loss + gain))
    return rows


def _assumes(item, cache, fights, counted=False):
    """What the item's scores count on in these fights and leave out: uses of a long cooldown, and a lost weapon enchant,
    which is counted when _as_enchanted could value it."""
    notes = []
    pulls = [round(1 / use[0]) for p in cache.get("profiles") or [] if p["label"] in fights and p.get("effect_rates")
             if (use := item_effects.long_use(item, p["effect_rates"]))]
    if pulls:
        few, many = min(pulls), max(pulls)
        notes.append(f"counts on a use in about 1 in {few}" + (f" to {many}" if many > few else "") + " pulls")
    if found := _enchants(item, cache):
        worn, (_, lost), (_, own) = found
        notes.append(enchants.lost_note(worn.get("name"), lost, item.get("name"), own, counted))
    return notes


def _in_balanced_set(cache, key):
    """Whether a saved balanced or survival set uses the item. Threat, damage and mana sets alone don't count:
    the advice ranks survival first, and those sets often trade it away."""
    uses = (cache.get("loadouts") or {}).get(key) if key else None
    return any(", balanced set" in d or ", survival set" in d for d in (uses or {}).get("details") or ())


def _combat_use(item, cache, entry, level):
    """Which fights warrant keeping or wearing this scored item, if any. entry is its row of the table's items."""
    profiles, need = cache.get("profiles") or [], _off_type(item, level)
    fights, scenarios, _best = _wins(entry["scores"], profiles, need)
    bands = [label for label in BANDS if any(p["label"] == label for p in profiles)]
    everywhere = bands and all(label in fights for label in bands) or fights and not bands
    enchanted = _as_enchanted(item, cache, entry["scores"]) if everywhere else None
    if enchanted is not None and not set(bands or fights) <= set(_wins(enchanted, profiles, need)[0]):
        worn, (_, lost), _ = _enchants(item, cache)
        return "Keep", f"replaces {worn['name']} once it has {lost} too"
    if everywhere:
        notes = _assumes(item, cache, fights, enchanted is not None)
        return "Wear", "; ".join([_replaced(cache, entry, fights, need), *notes])
    if fights:
        return "Keep", "; ".join([", ".join(_short(label) for label in fights), *_assumes(item, cache, fights)])
    if scenarios:
        return "Keep", ", ".join(scenarios)
    return None


def _run_trinket(item, cache):
    """The part of an item in the trinkets for a whole run, if it has one. A pair for survival alone counts as a best set
    (_in_balanced_set), but its third trinket is in no set."""
    plans = cache.get("run_trinkets") or {}
    if any(worn["item"] == item.get("item_id") for worn in (plans.get("balanced") or {}).get("wear") or ()):
        return "Wear", "one of the two trinkets for a whole run"
    for goal in ("balanced", "survival"):
        plan = plans.get(goal) or {}
        if plan.get("fill") and plan["fill"]["item"] == item.get("item_id"):
            return "Keep", f"wear it while {plan['use']['name']} cools down"
    return None


def _combined(rows, goal):
    """(gap, its error, what counts as equal) over [(weight, profile, goals)], for the average pull. Pulls of
    different sizes were simulated apart, so their errors add in quadrature. Bosses share one simulation, and an item's proc
    rate is wrong by the same amount everywhere, so those add up in full."""
    total = sum(weight for weight, *_ in rows)
    gap = sum(weight * goals[goal]["gap"] for weight, _, goals in rows) / total
    rate = sum(weight * goals[goal]["rate"] for weight, _, goals in rows) / total
    apart: dict[str, float] = {}
    for weight, profile, goals in rows:
        band = profile["label"] if profile["label"] in BANDS else "boss"
        apart[band] = apart.get(band, 0.0) + weight * goals[goal]["se"] / total
    equal = sum(weight * profile["regret"]["equal"] for weight, profile, _ in rows) / total
    return gap, math.hypot(*apart.values(), rate), equal


def _extra_attacks(item):
    """Whether an effect of the item gives extra attacks, or attack speed, which is priced as extra attacks
    (model/item_effect_values.py)."""
    return any(effect["kind"] in ("extra_attacks", "attack_speed") or "Extra attack chance" in (effect.get("stats") or {})
               for effect in model_modes.item_effects_of(item))


def _may_cost(rows, item):
    """The first activity in which the best set without the item could be worse than the best one with it by more than
    counts as equal, within two standard errors of that difference, or None. It reads "undecided" when only the error
    says so. rows is [(profile, goals)]."""
    weapon = item.get("equip_loc") in model_modes.WEAPON_LOCS
    model_error = WEAPON_DAMAGE_ERROR if weapon else DAMAGE_ERROR
    miss = EXTRA_ATTACK_MISS if weapon and _extra_attacks(item) else None

    def over(chosen, goals, limit=None):
        """Whether the difference is over the limit (True), could be (False), or is surely not (None)."""
        found = None
        chosen = [row for row in chosen if row[0] > 0]
        for goal in goals if chosen else ():
            if all(goal in found for *_, found in chosen):
                gap, error, equal = _combined(chosen, goal)
                doubt = 2 * error
                if limit:
                    equal = limit
                    doubt = doubt + miss if miss else 2 * math.hypot(error, model_error)
                if gap + doubt > equal:
                    found = found or gap > equal
        return found

    shared = [(profile.get("share") or 0.0, profile, goals) for profile, goals in rows]
    apart = {name: [(1.0, *row) for row in rows if chosen(row[0]["label"])]
             for name, chosen in (("boss", lambda label: label not in BANDS), ("pack", lambda label: label == BANDS[2]),
                                  ("small", lambda label: label in BANDS[:2]))}
    # One set serves a whole dungeon run. Bosses and big pulls are also judged alone: a set for either is worth carrying.
    for name, chosen in (("whole dungeon runs", shared), ("bosses", apart["boss"]), ("5+ mobs", apart["pack"])):
        if (sure := over(chosen, ("balanced", "survival"))) is not None:
            return f"may be better for {name}" if sure else f"undecided for {name}"
    # Questing is a matter of killing speed.
    if (sure := over(apart["small"], ("damage",), QUEST_DAMAGE)) is not None:
        return "may kill faster in small pulls" if sure else "undecided if it kills faster in small pulls"
    return None


def _unsure(item, cache, key):
    """Why selling an item that wins no fight could still cost something, or None. Its loss is certain only when the
    difference between whole sets says so (model/gear_regret.py), also in the areas and against the creatures that its
    effects count on, and for a weapon also with the enchant of the worn one. An item whose effect has no simulated value
    is no certain loss either. In a table without any such difference the scores alone decide."""
    found: dict[tuple | None, list] = {}
    for profile in cache.get("profiles") or []:
        costs = (profile.get("regret") or {}).get("items")
        for situation, goals in costs.get(key) or ((None, None),) if costs else ():
            found.setdefault(situation, []).append((profile, goals))
    doubts: list[str] = []
    for situation, rows in found.items():
        kind, name = situation or (None, None)
        where = {None: "", "area": f" in {name} areas", "creature": f" against {name} enemies",
                 "enchant": f" once it has {name} too"}[kind]
        if any(goals is None for _, goals in rows):
            return f"not fully scored{where}"
        if doubt := _may_cost(rows, item):
            doubts.append(doubt + where)
    # A likely gain says more than a doubt.
    return min(doubts, key=lambda doubt: doubt.startswith("undecided"), default=None)


def trade_ups(cache, inventory):
    """{item id: why to keep it} for each piece of TRADE_UPS whose reward isn't worn or in the bags or bank. The addon
    reads it too, so that a piece on a loot roll shows the reason before a bag scan."""
    owned = {item.get("name") for item in (cache.get("equipped") or {}).values()}
    owned.update(item.get("name") for source in ("bags", "bank") for item in inventory.get(source) or ())
    return {item_id: f"a level {TRADE_UP_LEVEL} quest trades it for {reward}"
            for item_id, reward in TRADE_UPS.items() if reward not in owned}


def verdict(item, cache, key):
    """(verdict, why) for one saved bag or bank item: Wear, Keep or Sell, and the situation or vendor price."""
    if profession := PROFESSION_ONLY.get(item.get("item_id")):
        return "Keep", profession
    level = cache.get("level")
    why_not = item.get("why_not") or ""
    req = item.get("req_level") or 0
    if why_not.startswith("requires level") and req <= 60:
        return "Keep", f"level {req}"
    profession = _profession(item)
    utility = _utility(item)
    entry = (cache.get("items") or {}).get(key) or {} if key else {}
    scores = entry.get("scores")
    if item.get("usable") and scores:
        use = _run_trinket(item, cache) or _combat_use(item, cache, entry, level)
        if use:
            return use
    if _in_balanced_set(cache, key):
        return "Keep", "part of a best set (/fpl gear)"
    if traded := (cache.get("trade_ups") or {}).get(item.get("item_id")):
        return "Keep", traded
    if utility:
        return "Keep", utility
    if profession:
        return "Keep", profession
    if item.get("usable") and not scores:
        return "Keep", "not scored yet"
    if doubt := _unsure(item, cache, key):
        return "Keep", doubt
    return "Sell", money(item.get("sell_price"))


def verdicts(cache, inventory, key_for):
    """{item key: {name, verdict, why, sell}} for every saved bag and bank item with a readable link."""
    out = {}
    for source in ("bags", "bank"):
        for item in inventory.get(source) or ():
            try:
                key = key_for(item.get("link"))
            except ValueError:
                continue
            if key in out:
                continue
            kind, why = verdict(item, cache, key)
            out[key] = {"name": item.get("name") or str(item.get("item_id")), "verdict": kind, "why": why,
                        "where": source}
            if item.get("sell_price") is not None:
                out[key]["sell"] = int(item["sell_price"])
    return out


def lines(found):
    """Markdown section listing the verdicts, Wear first, with the total vendor value of the Sell items."""
    if not found:
        return []
    order = {"Wear": 0, "Keep": 1, "Sell": 2}
    rows = sorted(found.values(), key=lambda v: (order[v["verdict"]], v["name"]))
    total = sum(v.get("sell") or 0 for v in rows if v["verdict"] == "Sell")
    out = ["", "## Bags and bank: wear, keep or sell", "",
           "Wear: the item beats the worn one in every pull size. Keep: it wins only in the named fights or "
           "situations, is a profession tool, a travel item, part of a best set, or needs a higher level, or its loss "
           "isn't certain. Sell: it wins no fight, and your best set without it is as good as the best one with it over a "
           "whole run, on bosses and on 5+ mobs (within 2% survival cost) and kills as fast in small pulls (within "
           "2.5% damage), with two standard errors to spare. The PC can't price extra attacks well enough for that, so nearly "
           "every weapon that grants them and wins no fight reads Keep, undecided. To count as a win, off-type armor (cloth, leather, "
           "mail) must win by 3, 2 or 1 times its error margin.", "", "| Item | Where | Verdict | Why |", "|---|---|---|---|"]
    out += [f"| {v['name']} | {v['where']} | {v['verdict']} | {v['why']} |" for v in rows]
    if total:
        out += ["", f"Selling every Sell item brings {money(total)}."]
    return out
