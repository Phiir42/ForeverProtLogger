"""Stamina-equivalent values of the effect lines the candidate lists know (config/candidates/*.yaml), per encounter.
ItemScores.lua uses them for an item outside the score table whose tooltip line it can't read itself, so a line the
model reads is never shown as "Not counted" in game. Values are linear: each stat or item channel the line gives at
the encounter's rates (item_effects.equivalents) times that profile's weight."""
from pathlib import Path
import re

import item_effects

CANDIDATES = Path(__file__).resolve().parents[1] / "config" / "candidates"
_known = None


def addon_key(line):
    """A line as the game prints it: without Wowhead's "(Proc chance: ...)" tail, single spaces."""
    line = item_effects.WOWHEAD_TAIL.sub("", line.strip())
    return re.sub(r"\s+", " ", line).strip()


def known_lines():
    """[(key, effect records)] for every effect line of the candidate lists the model reads (not "no fight value")."""
    global _known
    if _known is None:
        import yaml
        _known, seen = [], set()
        for path in sorted(CANDIDATES.glob("*.yaml")):
            for it in (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("items") or []:
                for text in it.get("unscored") or []:
                    if text.startswith("Set bonuses of ") or re.match(r"^\(\d\) Set:|^Set:", text):
                        continue
                    line = text if re.match(r"^(?:Equip|Use|Chance on hit):", text) else "Equip: " + text
                    key = addon_key(line)
                    effects = [e for e in item_effects.parse(line) if e["kind"] != "none"]
                    if key in seen or not effects:
                        continue
                    seen.add(key)
                    _known.append((key, item_effects.with_known_rate(effects, it.get("id"), name=it.get("name"))))
    return _known


def values_for(inputs, weights, channels):
    """{line key: Stamina equivalents} for one encounter; a line with a stat or channel that has no weight here is
    left out (the addon then names it as not counted)."""
    r = inputs["ASSUMPTIONS"].get("ITEM_RATES") or item_effects.rates(inputs)
    out = {}
    for key, effects in known_lines():
        total = 0.0
        for stat, v in item_effects.stats_for(effects, r).items():
            w = weights.get(stat) if stat in weights else channels.get(stat)
            if w is None:
                break
            total += v * w
        else:
            out[key] = round(total, 3)
    return out
