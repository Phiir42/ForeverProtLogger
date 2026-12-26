"""Forever biomes: which area types a zone or dungeon belongs to (config/biomes.yaml), for items whose effect is
stronger in, or only works in, some biomes (model/item_effects.py)."""
from pathlib import Path
import re

BIOMES_PATH = Path(__file__).resolve().parents[1] / "config" / "biomes.yaml"
_biomes = None


def _load():
    global _biomes
    if _biomes is None:
        import yaml
        _biomes = {k.casefold(): tuple(b.casefold() for b in v) for k, v in
                   (yaml.safe_load(BIOMES_PATH.read_text(encoding="utf-8")).get("zones") or {}).items()}
    return _biomes


def biomes_of(zone):
    """The Forever biomes of a zone or dungeon name (config/biomes.yaml), lower case; empty when unknown."""
    return _load().get((zone or "").casefold(), ())


# Other names item tooltips use for a biome: the candidate lists' Wowhead Forever texts of Mark of Tyranny,
# Defender's Grip Stabilizer and The Lion Horn of Stormwind say "Strongholds and Cities".
ALIASES = {"strongholds and cities": "stronghold or city", "underground": "cavernous or underground",
           "cavernous": "cavernous or underground"}


def zone_in(name):
    """A zone or dungeon that has a tooltip's biome, or None when config/biomes.yaml lists none."""
    return next((zone for zone, found in sorted(_load().items()) if in_biome(name, found)), None)


def in_biome(name, biomes):
    """True when a tooltip's biome is one of biomes (from biomes_of). A tooltip naming two biomes ("Wasteland and
    Haunted") counts in either."""
    n = (name or "").casefold().removeprefix("the ")
    n = ALIASES.get(n, n)
    if n in biomes:
        return True
    known = {b for bs in _load().values() for b in bs}
    if n in known:
        return False
    return any(ALIASES.get(p, p) in biomes for p in re.split(r" and | or ", n))


def kroldok_heal(zone):
    """Which size of Krol'dok Battlegear's block heal a zone has ("Healing is doubled in Strongholds and Cities"):
    "doubled", "plain", or None for a zone that config/biomes.yaml doesn't list."""
    found = biomes_of(zone)
    if not found:
        return None
    return "doubled" if in_biome("Strongholds and Cities", found) else "plain"
