"""The defensive cooldowns and self-heals of the replays, and a recorded pull with their recorded casts taken out.
Shared by defensive_thresholds.py and whole_runs.py."""
from dataclasses import replace

import _paths  # noqa: F401
import pull_replay as replay

ps = replay.ps

DEFENSIVE = (ps.BULWARK, ps.LAY_ON_HANDS, ps.DIVINE_SHIELD, ps.DIVINE_PROTECTION, ps.PROTECTION, ps.HOLY_LIGHT,
             ps.FLASH)
SELF_HEALS = (ps.LAY_ON_HANDS, ps.HOLY_LIGHT, ps.FLASH)


def strip(trace, encounter, start, casts):
    """The pull without the recorded casts of DEFENSIVE, their heals and Lay on Hands' mana, with all of them
    ready and no Forbearance."""
    drains = {c["t"] for c in trace["casts"] if c["name"] == ps.LAY_ON_HANDS}
    heals = tuple((h["t"], h["amount"]) for h in replay.recorded_heals(trace) if h.get("name") not in SELF_HEALS)
    mana = tuple(e for e in encounter.mana_events if e[0] not in drains)
    encounter = replace(encounter, self_heals=heals, mana_events=mana)
    start = replace(start, cooldowns={k: v for k, v in start.cooldowns.items() if k not in DEFENSIVE},
                    forbearance_left=0.0, bulwark_left=0.0, bulwark_pool=0.0)
    return encounter, start, [c for c in casts if c[1] not in DEFENSIVE]
