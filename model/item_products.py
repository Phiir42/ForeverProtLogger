"""What items' use effects summon or create, from Wowhead's Forever tooltips and spell pages
(nether.wowhead.com/forever/tooltip/item/<id>, www.wowhead.com/forever/spell=<id>, read 15 December 2026).

item_effects.parse looks a "Use: Summons a <name>" line up here by name, so the effect is valued as what it
produces instead of as nothing. Each entry is one of:

- weapon: an item you equip in place of your main hand for `lasts_s` seconds. item_effects records it as kind
  "summon_weapon"; model_modes values it as a main-hand swap, used only while it beats your own main hand.
- effects: what a summoned creature does, as item_effects records (kind damage and the rest) for one summon.

Add an entry when a new summoning or creating item turns up; item_effects.parse marks a summon it can't find here
as "summoned or created item not in item_products" so the coverage report lists it.
"""

from typing import NotRequired, TypedDict

from model.item_judgements import HELPER_DPS


class Product(TypedDict):
    lasts_s: float
    item_id: NotRequired[int]
    weapon: NotRequired[dict[str, float]]
    lines: NotRequired[tuple[str, ...]]
    effects: NotRequired[tuple[dict[str, object], ...]]


PRODUCTS: dict[str, Product] = {
    # Signet of Expertise (8703): "Use: Summons a Hammer of Expertise. (3 Hrs Cooldown)", spell 11209, a 10 s cast.
    # Hammer of Expertise (8708), item level 50, Unique, "Duration: 1 hour", Main Hand Mace, 54 - 101 Damage,
    # Speed 2.10, no stats. Its proc, Forging Strike (spell 1317432), has no published rate.
    "Hammer of Expertise": dict(
        item_id=8708,
        lasts_s=3600.0,
        weapon=dict(min=54, max=101, speed=2.1),
        lines=("Chance on hit: Deal 112 Fire damage. Deals 3 times as much damage to Earth Elementals, "
               "Fire Elementals, and Mountain Giants.",),
    ),
    # Cannonball Runner (13382): "Use: Summons a Scarlet Cannon that fires at targets, dealing 85 to 139 Holy damage.
    # This effect deals 2 times as much damage to Undead enemies. (5 Min Cooldown)". Summon Scarlet Cannon (spell 6251)
    # lasts 10 seconds; the creature (Crimson Cannon, npc 11199) casts Cannon Fire (spell 17501): 1 second cast, no
    # cooldown, 85 to 139 Holy damage in a 5 yard radius. Ten casts a summon at one per second; the radius is
    # counted as 4 targets, the same judgement as other ground effects in item_effects.
    "Scarlet Cannon": dict(
        lasts_s=10.0,
        effects=(dict(kind="damage", amount=112.0 * 10, school="Holy", targets=4, over_s=10.0),),
    ),
    # Gnomish Battle Chicken (10725, level 41) and Vanquished Tentacle of C'Thun (21579, level 60). Neither creature's
    # damage is known. Assumed: the measured level 57 creature's (item_judgements.HELPER_DPS), 0.7 of it for the chicken.
    "Battle Chicken": dict(
        lasts_s=90.0,
        effects=(dict(kind="helper", dps=0.7 * HELPER_DPS, seconds=90.0, judged_sd=0.7),),
    ),
    "Vanquished Tentacle": dict(
        lasts_s=30.0,
        effects=(dict(kind="helper", dps=HELPER_DPS, seconds=30.0, judged_sd=0.7),),
    ),
}
