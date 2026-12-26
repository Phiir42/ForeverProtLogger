"""Stamina-equivalent values of item effect lines, per encounter, for the in-game estimate of items outside the score
table. The lines are those of the candidate lists (config/candidates/*.yaml) and of every catalog item near your level
(config/items/forever_items.json.gz, model/item_catalog.py). ItemScores.lua uses the values for a tooltip line it can't
read itself, so a line the model reads is never shown as "Not counted" in game; line_reasons() gives the reason for each
line the model gives no fight value, which the estimate prints in place of "Not counted". Values are linear: each stat
or item channel the line gives at the encounter's rates (item_effects.equivalents) times that profile's weight."""
from pathlib import Path
import re

from model import item_catalog
from model import item_effects
from model import paladin_mods

CANDIDATES = Path(__file__).resolve().parents[1] / "config" / "candidates"
_known: dict = {}


def addon_key(line):
    """A line as the game prints it: without Wowhead's "(Proc chance: ...)" tail or the "(15s cooldown)" that a
    candidate list adds for the model, single spaces."""
    line = item_effects.WOWHEAD_TAIL.sub("", line.strip())
    line = item_effects.INLINE_COOLDOWN.sub("", line)
    return re.sub(r"\s+", " ", line).strip()


def _candidate_lines():
    """[(line, item id, item name)] for the effect lines of the candidate lists."""
    import yaml
    out = []
    for path in sorted(CANDIDATES.glob("*.yaml")):
        for it in (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("items") or []:
            for text in it.get("unscored") or []:
                if text.startswith("Set bonuses of ") or re.match(r"^\(\d\) Set:|^Set:", text):
                    continue
                line = text if re.match(r"^(?:Equip|Use|Chance on hit):", text) else "Equip: " + text
                out.append((line, it.get("id"), it.get("name")))
    return out


def _catalog_lines(level):
    """[(line, item id, item name)] for the effect lines of the catalog items near level. Set bonuses are left out:
    they count only with the whole set worn, which the estimate of one item does not price."""
    if level is None:
        return []
    return [(line, it["id"], it["name"]) for it in item_catalog.items_near(level)
            for line in (*(it.get("lines") or ()), *item_catalog.conditional_lines(it))]


def _read(level, judge=True):
    """(known, reasons): [(key, effect records)] for every line the model reads, and {key: reason} for the lines it
    gives no fight value."""
    slot = (level, judge, paladin_mods.loads())
    if slot not in _known:
        known, reasons, seen = [], {}, set()
        for line, item_id, name in _candidate_lines() + _catalog_lines(level):
            key = addon_key(line)
            if key in seen:
                continue
            seen.add(key)
            parsed = item_effects.parse(line)
            effects = [e for e in parsed if e["kind"] != "none"]
            why = (judge and effects and all(e["kind"] == "ability_mod" for e in effects)
                   and paladin_mods.reason(effects))
            if why:
                reasons[key] = why
            elif effects:
                known.append((key, item_effects.with_known_rate(effects, item_id, name=name)))
            elif parsed:
                reasons[key] = parsed[0].get("reason") or "no fight value"
        _known[slot] = (known, reasons)
    return _known[slot]


def known_lines(level=None, judge=True):
    """[(key, effect records)] for every effect line the model reads (not "no fight value") of the candidate lists
    and, given your level, of the catalog items near it."""
    return _read(level, judge)[0]


def line_reasons(level=None):
    """{key: reason} for the lines of the same items that the model gives no fight value."""
    return _read(level)[1]


def level_of(inputs):
    return (inputs.get("CHAR") or {}).get("LEVEL")


def errors_for(inputs, weights, channels, errors):
    """The expected error of each line's value (values_for) in Stamina equivalents, as a list in the order of known_lines:
    the errors of the weights it is priced with (encounter_scores.weight_errors), of its proc rate
    (item_effects.rate_sd) and of the simulator's dice (paladin_mods.dice_error), taken as independent. A line without
    a value has 0."""
    r = inputs["ASSUMPTIONS"].get("ITEM_RATES") or item_effects.rates(inputs)
    out = []
    for _, effects in known_lines(level_of(inputs)):
        total = sum((errors.get(stat, 0.0) * v) ** 2 for stat, v in item_effects.stats_for(effects, r).items())
        for e in effects:
            worth = sum(v * (weights.get(stat, channels.get(stat)) or 0.0)
                        for stat, v in item_effects.equivalents(e, r).items())
            dice = (weights.get("Stamina") or 0.0) * paladin_mods.dice_error(e, r)
            total += (worth * item_effects.rate_sd(e)) ** 2 + dice ** 2
        out.append(round(total ** 0.5, 1))
    return out


def line_index(level=None):
    """{line key: its place, from 1, in the lists of errors_for}, once for all encounters."""
    return {key: i for i, (key, _) in enumerate(known_lines(level), start=1)}


def values_for(inputs, weights, channels):
    """{line key: Stamina equivalents} for one encounter; a line with a stat or channel that has no weight here is
    left out (the addon then names it as not counted)."""
    r = inputs["ASSUMPTIONS"].get("ITEM_RATES") or item_effects.rates(inputs)
    out = {}
    for key, effects in known_lines(level_of(inputs)):
        total = 0.0
        for stat, v in item_effects.stats_for(effects, r).items():
            w = weights.get(stat) if stat in weights else channels.get(stat)
            if w is None:
                break
            total += v * w
        else:
            out[key] = round(total, 3)
    return out
