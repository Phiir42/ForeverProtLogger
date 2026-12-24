"""Read the native events and saved spell rules used by the timed rotation model."""
from collections import Counter, defaultdict, deque
from datetime import datetime, timedelta
from pathlib import Path
import re
from typing import NotRequired, TypedDict

from pipeline import fpl_items
from pipeline import fpl_logs
from pipeline import fpl_logvalues
from pipeline import fpl_sv
from pipeline import combatlog_lines
PARTY_FLAGS = 0x2 | 0x4   # unit flags of a party and a raid member
RESOLVE_HEAL = 1324296     # Krol'dok Resolve's heal (config/constants.yaml)
PRIEST_SHIELD = "Power Word: Shield"


CORE = ("Holy Strike", "Holy Shield", "Consecration", "Seal of Fury",
        "Seal of the Crusader", "Judgement", "Swift Judgement")
AURA_NAMES = {"Shieldsworn", PRIEST_SHIELD, "Holy Shield", "Redoubt", "Reckoning", "Light's Fury",
              "Righteous Fury", "Iron Creed",
              "Judgement of the Crusader", "Judgement of Wisdom", "Judgement of Fury",
              "Templar's Bulwark", "Forbearance", "Retribution Aura", "Devotion Aura", "Ogre Dominance"}
# Six of seven Power Word: Shield removals with capacity left were at 30 s (parser validation).
AURA_DURATIONS = {"Shieldsworn": 6, PRIEST_SHIELD: 30,
                  "Light's Fury": 10, "Judgement of the Crusader": 40, "Judgement of Wisdom": 40, "Redoubt": 10,
                  "Templar's Bulwark": 8, "Forbearance": 50, "Iron Creed": 6, "Ogre Dominance": 30}
AURA_EVENTS = {"SPELL_AURA_APPLIED", "SPELL_AURA_REFRESH", "SPELL_AURA_APPLIED_DOSE",
               "SPELL_AURA_REMOVED_DOSE", "SPELL_AURA_REMOVED"}
ENERGIZE_EVENTS = {"SPELL_ENERGIZE", "SPELL_PERIODIC_ENERGIZE"}
SWING_EVENTS = {"SWING_DAMAGE", "SWING_MISSED"}
# 33 native logs: 33,204 exact matches and 1,915 more one millisecond later.
# 25 ms includes the common frame delays and excludes the separate cluster near 100 ms (judgement).
LANDED_DELAY_MS = 25
# Recorded self-directed actions only. Passive heals depend on simulated attacks or gear.
SELF_HEALS = {"Lay on Hands", "Holy Light", "Flash of Light", "Healing Potion", "Wildvine Potion",
              "Lesser Healthstone", "Cannibalize", "Trail Snack"}
HISTORY_S = 600
HAMMER = "Hammer of Wrath"
# Allow pushback beyond the one-second tooltip, but reject stale unmatched starts.
HAMMER_PAIR_LIMIT_S = 2


def _seconds(text, pattern):
    match = re.search(pattern, text, re.IGNORECASE)
    return float(match[1]) if match else None


def _duration(text):
    match = re.search(r"(?:for|over|lasts) (\d+(?:\.\d+)?) (sec|min|hour)", text, re.IGNORECASE)
    if match:
        return float(match[1]) * {"sec": 1, "min": 60, "hour": 3600}[match[2].lower()]
    return None


# Saved Shieldsworn tooltip, spell 1328544. Alcaz had 132 Holy Strike intervals, shortest 5.994 s.
SHIELDSWORN_CD = 4


def replay_spells(snap):
    """Apply Shieldsworn to the base spellbook once. The event simulator applies it in with_saved_talents."""
    spells = spell_rules(snap)
    if "Holy Strike" in spells and "Shieldsworn" in fpl_items.talents(snap):
        strike = spells["Holy Strike"]
        if strike.get("cooldown") is not None:
            spells["Holy Strike"] = dict(strike, cooldown=max(0, strike["cooldown"] - SHIELDSWORN_CD))
    return spells


def _cooldowns(cooldowns):
    cooldown = (fpl_sv.saved_num(cooldowns[0]) / 1000
        if cooldowns and fpl_sv.saved_num(cooldowns[0]) is not None else None)
    gcd = (fpl_sv.saved_num(cooldowns[1]) / 1000
        if len(cooldowns) > 1 and fpl_sv.saved_num(cooldowns[1]) is not None else None)
    return cooldown, gcd


def spell_rules(snapshot):
    """Highest learned rank by name, including effective mana and base GCD from SavedVariables."""
    talents = fpl_items.talents(snapshot)
    improved_judgement = _seconds(talents.get("Improved Judgement", (0, ""))[1] or "",
                                 r"by (\d+(?:\.\d+)?) sec")
    duty = talents.get("Sacred Duty", (0, ""))[1] or ""
    shield = talents.get("Holy Shield", (0, ""))[1] or ""
    result = {}
    for name, spell in fpl_items.spellbook(snapshot).items():
        if spell.get("passive"):
            continue
        text = fpl_items.spell_text(spell)
        cooldowns = fpl_sv.as_list(spell.get("base_cd"))
        cost = fpl_items.mana_cost(spell)
        cooldown, gcd = _cooldowns(cooldowns)
        if name == "Judgement" and cooldown is not None and improved_judgement:
            cooldown = max(0, cooldown - improved_judgement)
        duration = _duration(text)
        cast_time = _seconds(text, r"(\d+(?:\.\d+)?) sec cast")
        result[name] = dict(name=name, spell_id=spell.get("spell_id"), rank=spell.get("rank") or "",
                            mana_cost=cost, cooldown=cooldown, gcd=gcd, duration=duration,
                            cast_time=cast_time if cast_time is not None else (0 if "Instant" in text else None),
                            tooltip=text)
        if name == "Templar's Bulwark":
            # Base cooldown ignores Sacred Duty. The spell tooltip already includes the talent.
            reduction = _seconds(duty, r"Bulwark spells by (\d+) sec") or 0
            if cooldown is not None:
                result[name]["cooldown"] = max(0, cooldown - reduction)
            result[name]["forbearance"] = _seconds(text, r"Applies Forbearance for (\d+) sec")
        if name == "Holy Shield":
            result[name]["charges"] = _seconds(shield, r"(\d+) charges")
        if name == "Seal of the Crusader":
            result[name]["judgement_duration"] = _seconds(text, r"judge an enemy for (\d+(?:\.\d+)?) sec")
            result[name]["holy_bonus"] = _seconds(text, r"Holy damage taken by up to (\d+(?:\.\d+)?)")
            result[name]["attack_power"] = _seconds(text, r"granting (\d+(?:\.\d+)?) melee attack power")
            result[name]["attack_speed_pct"] = _seconds(text, r"attacks (\d+(?:\.\d+)?)% faster")
        if name == "Seal of Wisdom":
            result[name]["melee_mana"] = _seconds(text, r"melee attack a chance to restore (\d+)")
            result[name]["judgement_mana"] = _seconds(text, r"chance to restore (\d+) mana to the attacker")
            result[name]["judgement_duration"] = _seconds(text, r"judge an enemy for (\d+(?:\.\d+)?) sec")
    return result


def _session(filename):
    name = Path(filename).name
    match = fpl_logs.LOG_NAME.fullmatch(name)
    return match.groups() if match else name


def _unit(guid):
    return guid if guid and guid != "0000000000000000" else None


def _rel(timestamp, start):
    return (timestamp - start).total_seconds()


def _adv_num(e, index):
    if e.adv and e.adv[index] not in ("", "nil"):
        try:
            return combatlog_lines.log_num(e.adv[index])
        except ValueError:
            return None
    return None


def mana_reading(e, me):
    if e.adv and e.adv[combatlog_lines.A_GUID] == me and _adv_num(e, combatlog_lines.A_PTYPE) == 0:
        mana, maximum = _adv_num(e, combatlog_lines.A_POW), _adv_num(e, combatlog_lines.A_POWMAX)
        if mana is not None and maximum and 0 <= mana <= maximum:
            return mana, maximum
    return None, None


def _cast(e, me, ranks):
    mana, maximum = mana_reading(e, me)
    return dict(name=e.spell_name, spell_id=e.spell_id, rank=ranks.get(e.spell_id),
                target=_unit(e.dst), target_name=e.dst_name if _unit(e.dst) else None, mana=mana,
                mana_max=maximum, native_cost=_adv_num(e, combatlog_lines.A_COST) if mana is not None else None)


def _hammer_start(e, me, pending, cast):
    """Record elapsed seconds on a matching success and return the remaining pending start."""
    if e.ev == "COMBAT_LOG_VERSION" or (e.dst == me and e.ev in ("UNIT_DIED", "SPELL_INTERRUPT")):
        return None
    if e.src != me or not e.ev.startswith("SPELL_CAST_"):
        return pending
    if e.ev == "SPELL_CAST_START":
        if e.spell_name != HAMMER:
            return None
        # There is no cast identifier to distinguish overlapping attempts.
        if pending and _rel(e.ts, pending[0]) <= HAMMER_PAIR_LIMIT_S:
            return e.ts, None, None
        return e.ts, e.spell_id, _unit(e.dst)
    if pending and cast and cast["name"] == HAMMER:
        timestamp, spell_id, target = pending
        elapsed = _rel(e.ts, timestamp)
        # Native starts commonly omit the target. Reject conflicting known targets.
        if (cast["spell_id"] == spell_id and 0 < elapsed <= HAMMER_PAIR_LIMIT_S
                and (not target or not cast["target"] or target == cast["target"])):
            cast["cast_elapsed"] = elapsed
    # A success, failure or cancellation consumes the attempt.
    return None


OWN_SHIELDS = ("Light's Fury", "Templar's Bulwark")
TRACKED_SHIELDS = (*OWN_SHIELDS, PRIEST_SHIELD)


def player_absorb(e, me):
    """SPELL_ABSORBED has a three-field attack spell prefix only on non-melee damage."""
    if e.ev != "SPELL_ABSORBED" or e.dst != me:
        return None
    for i in (9, 12):
        if len(e.row) > i + 7 and (e.row[i] or "").startswith("Player-"):
            return e.row[i], e.row[i+5], combatlog_lines.log_num(e.row[i+7]), i == 9
    return None


def shield_absorb(e, me):
    """Only the player's own modeled shields can spend the simulated pools."""
    absorb = player_absorb(e, me)
    if absorb and absorb[0] == me and absorb[1] in OWN_SHIELDS:
        return absorb[1:]
    return None


def other_hits(trace):
    """Reconstruct each non-melee damage timestamp before our shields, after other mitigation."""
    hits: Counter[float] = Counter()
    for event in trace["incoming_damage"]:
        if not event["event"].startswith("SWING") and not event.get("miss_type"):
            hits[event["t"]] += event["amount"]
    for row in trace.get("absorbs", ()):
        if not row["melee"]:
            hits[row["t"]] += row["amount"]
    return tuple(sorted((t, amount) for t, amount in hits.items() if amount > 0))


def split_magic_hits(trace):
    """Separate direct magic from the recorded net stream. Rebuild damage before block exactly once."""
    rest = Counter(dict(other_hits(trace)))
    spells = defaultdict(list)
    own: Counter[tuple[float, str | None]] = Counter()
    for hit in trace["incoming_damage"]:
        if hit["event"].startswith("SWING"):
            continue
        spells[hit["t"], hit.get("target")].append(hit)
    for row in trace.get("absorbs", ()):
        if not row["melee"]:
            own[row["t"], row.get("target")] += row["amount"]
    magic = defaultdict(list)
    for (when, target), hits in spells.items():
        absorbed = own[when, target]
        # The absorb record identifies the attacker, but not which of its simultaneous spells it stopped.
        if absorbed and len(hits) != 1:
            continue
        for hit in hits:
            if hit["event"] not in ("SPELL_DAMAGE", "SPELL_MISSED") or not target:
                continue
            school = hit.get("school")
            if not school or int(school) & 1 or hit.get("miss_type") not in (None, "BLOCK", "ABSORB"):
                continue
            net = absorbed + (0 if hit.get("miss_type") else hit["amount"])
            block = hit["amount"] if hit.get("miss_type") == "BLOCK" else hit.get("blocked") or 0
            if net + block > 0:
                rest[when] -= net
                magic[target].append((when, net + block))
    return tuple(sorted((t, a) for t, a in rest.items() if a > 0)), magic


def fury_grants(trace):
    """One landed seal per subsequent grant. The 100 ms pairing limit is a judgement to reject stale hits."""
    hits = iter(e for e in trace["damage"] if e.get("name") == "Seal of Fury" and e.get("amount", 0) > 0
                and e["event"] == "SPELL_DAMAGE")
    hit = next(hits, None)
    previous = None
    for aura in trace.get("aura_events", ()):
        if aura["name"] != "Light's Fury" or aura["event"] not in ("applied", "refresh") or not aura.get("pool"):
            continue
        while hit and hit["t"] <= aura["t"]:
            previous, hit = hit, next(hits, None)
        if previous and aura["t"] - previous["t"] <= .1:
            yield previous["target"], previous["amount"], aura["pool"]
        previous = None


def _swing(e, target):
    data = dict(target=target, event=e.ev)
    if e.ev == "SWING_MISSED":
        fields = combatlog_lines.miss_fields(e.sfx)
        if combatlog_lines.offhand_miss(e.sfx):
            data["offhand"] = True
        data.update(fields)
        data["blocked"] = fields["amount"] if fields["miss_type"] == "BLOCK" else 0
    else:
        data.update(combatlog_lines.damage_fields(e.sfx))
    return data


def ogre_contact(e):
    """Physical contact for Ogre Dominance. Fully prevented hits can trigger the set."""
    if e.ev not in SWING_EVENTS and not (e.ev in ("SPELL_DAMAGE", "SPELL_MISSED") and e.school == 1):
        return False
    return e.ev.endswith("_DAMAGE") or bool(e.sfx and e.sfx[0] in ("BLOCK", "ABSORB"))


def _damage(e, target, t):
    if e.ev in combatlog_lines.MISS_EVENTS:
        data = combatlog_lines.miss_fields(e.sfx)
    else:
        data = combatlog_lines.damage_fields(e.sfx)
    name = e.spell_name or ("Melee" if e.ev.startswith("SWING_") else e.ev)
    # The damage suffix's third field is overkill: 0 or more on the hit that killed, -1 otherwise.
    overkill = (combatlog_lines.int_or_none(e.sfx[2])
        if e.ev in combatlog_lines.DAMAGE_EVENTS and len(e.sfx) > 2 else None)
    return dict(data, t=t, target=target, event=e.ev, spell_id=e.spell_id, name=name,
                killing=overkill is not None and overkill >= 0)


def _aura(e, rules):
    duration = AURA_DURATIONS.get(e.spell_name, (rules.get(e.spell_name) or {}).get("duration"))
    if e.spell_name == "Forbearance":
        duration = (rules.get("Templar's Bulwark") or {}).get("forbearance") or duration
    event = e.ev.removeprefix("SPELL_AURA_").lower()
    doses = combatlog_lines.int_or_none(e.sfx[1]) if len(e.sfx) > 1 and event.endswith("_dose") else None
    if e.spell_name == "Holy Shield" and event in ("applied", "refresh") and doses is None:
        doses = (rules.get("Holy Shield") or {}).get("charges")
    record = dict(name=e.spell_name, spell_id=e.spell_id, target=e.dst, source=e.src,
                  kind=e.sfx[0] if e.sfx else None, event=event, charges=doses, duration=duration)
    if e.spell_name in TRACKED_SHIELDS and len(e.sfx) > 1:
        record["pool"] = combatlog_lines.log_num(e.sfx[1])
    return record


# Alcaz Prison at 1.15 haste, 16 December: 9 of 17 Cleanse gaps and 6 of 13 aura gaps below 1.45 s.
HASTED_GCD = frozenset({"Consecration", "Holy Shield", "Seal of Fury", "Seal of the Crusader", "Seal of Wisdom",
                        "Righteous Fury", "Blessing of Kings", "Cleanse", "Devotion Aura", "Retribution Aura",
                        "Hammer of Justice", "Divine Shield"})


def hammer_duration(tooltip, haste):
    """Use measured Hammer timings only for recognized tooltip and pull states."""
    if tooltip in (.87, 1.0) and haste in (1.0, 1.15):
        return .87 if haste == 1.15 else 1.0
    return tooltip


def effective_gcd(name, base, haste):
    """Seconds after this cast. Only Warchief's Blessing has a measured multiplier for these spells."""
    if haste == 1.15 and base == 1.5 and name in HASTED_GCD:
        return base / haste
    return base


def _carry_in(start, casts, auras, energizes, rules, haste=None):
    cooldowns, last_casts = {}, {}
    gcd, last_spend, resolved = 0, None, False
    for timestamp, cast in casts:
        age = _rel(start, timestamp)
        name = cast["name"]
        rule = rules.get(name, {})
        last_casts[name] = -age
        if (rule.get("cooldown") or 0) > age:
            cooldowns[name] = rule["cooldown"] - age
        # Hammer starts the GCD at cast start. Its cooldown and mana spend begin at success.
        gcd_age = age
        if name == HAMMER:
            gcd_age += cast.get("cast_elapsed") or hammer_duration(rule.get("cast_time"), haste) or 0
        left = effective_gcd(name, rule.get("gcd") or 0, haste) - gcd_age
        if left > gcd:
            gcd = left
            resolved = haste is not None or name == "Holy Strike"
        if (cast["native_cost"] or 0) > 0:
            last_spend = -age
    active = []
    for row in auras.values():
        age = _rel(start, row["applied"])
        duration = row["duration"]
        if duration is None or duration > age:
            fields = {k: v for k, v in row.items() if k != "applied"}
            active.append(dict(fields, t=-age, remaining=None if duration is None else duration - age))
    return dict(cooldowns=cooldowns, last_casts=last_casts, gcd=gcd, gcd_resolved=resolved,
                auras=active, last_spend=last_spend,
                last_mana_gains={name: _rel(t, start) for name, t in energizes.items()})


class _Events(TypedDict):
    absorbs: list[dict]
    casts: list[dict]
    before: list[dict]
    incoming: list[dict]
    incoming_damage: list[dict]
    melee: list[dict]
    damage: list[dict]
    aura_events: list[dict]
    mana_changes: list[dict]
    mana_readings: list[dict]
    pre_pull_mana: dict | None
    party_heals: list[dict]
    self_heals: list[dict]
    carry_in: NotRequired[dict]
    player_max_hp: NotRequired[float]
    full_before_swing: NotRequired[bool]
    hp_changes: NotRequired[list[tuple[float, float]]]
    lowest_share: NotRequired[float]
    external_absorbs: NotRequired[dict[str, dict[str, int]]]
    priest_spell_absorbs: NotRequired[list[tuple[float, int]]]
    resolve: NotRequired[dict[str, int]]
    party_hits: NotRequired[dict[str, int]]
    player_deaths: list[dict]


class _Pull:
    def __init__(self, saved, native):
        self.saved = saved
        self.start = datetime.fromisoformat(saved["start"])
        self.length = native["duration_s"]
        self.end = self.start + timedelta(seconds=self.length)
        self.targets = dict(native.get("attackers", {}))
        self.sides = native.get("_swing_sides", ())
        self.activity = defaultdict(list)
        self.health_events = defaultdict(list)
        self.other_damage = defaultdict(list)
        self.heals = defaultdict(list)
        self.swings = defaultdict(list)
        self.landed = defaultdict(list)
        self.deaths: dict[str, float] = {}      # each enemy's first death, also in the tail after the pull
        self.events: _Events = dict(
            absorbs=[], casts=[], before=[], incoming=[], incoming_damage=[],
            melee=[], damage=[], aura_events=[],
            mana_changes=[], mana_readings=[], pre_pull_mana=None, party_heals=[], self_heals=[], party_hits={},
            player_deaths=[])

    def begin(self, casts, auras, energizes, last_mana, rules):
        self.events["carry_in"] = _carry_in(self.start, casts, auras, energizes, rules, self.saved.get("haste"))
        self.events["before"] = [dict(row, t=_rel(t, self.start)) for t, row in casts]
        if last_mana:
            self.events["pre_pull_mana"] = dict(last_mana[1], t=_rel(last_mana[0], self.start))

    def record_damage(self, e, me):
        t = _rel(e.ts, self.start)
        if e.ev in ("SPELL_HEAL", "SPELL_PERIODIC_HEAL") and len(e.sfx) >= 3:
            # Advanced log suffix fields 0 and 2 are gross healing and overheal (parser validation).
            net = combatlog_lines.log_num(e.sfx[0]) - combatlog_lines.log_num(e.sfx[2])
            if net > 0:
                self.heals[e.dst].append((t, net, e.src))
        # SWING_DAMAGE_LANDED is a second copy of a swing. Only SWING_DAMAGE belongs in the HP ledger.
        if e.ev in combatlog_lines.DAMAGE_EVENTS:
            amount = combatlog_lines.damage_fields(e.sfx)["amount"]
            overkill = combatlog_lines.int_or_none(e.sfx[2]) if len(e.sfx) > 2 else None
            if overkill is None:
                overkill = -1
            self.health_events[e.dst].append((t, e.src == me, amount, overkill))
            if e.src != me and (e.src or "").startswith(("Player-", "Pet-")):
                self.other_damage[e.dst].append((t, e.src, amount))

    def record_death(self, e, me):
        """An enemy's or a player's death. The group's killing blow and the death it causes often come just after your
        last exchange, which ends the pull. The flag 1 marks Feign Death."""
        t = _rel(e.ts, self.start)
        if not (e.dst or "").startswith("Player-"):
            self.deaths.setdefault(e.dst, t)
        elif not (e.sfx and combatlog_lines.int_or_none(e.sfx[-1])):
            self.events["player_deaths"].append(dict(t=t, target=e.dst, you=e.dst == me))

    def _swings_and_heals(self, e, me, t, order, source_hostile, target_hostile):
        events = self.events
        if e.dst == me and source_hostile and e.ev in SWING_EVENTS:
            events["incoming"].append(dict(_swing(e, e.src), t=t, order=order))
        if e.dst == me and e.ev in ("SPELL_HEAL", "SPELL_PERIODIC_HEAL") and len(e.sfx) >= 3:
            self._heal_on_you(e, me, t)
        if e.src == me and target_hostile and e.ev in SWING_EVENTS:
            events["melee"].append(dict(_swing(e, e.dst), t=t))

    def collect(self, e, me, source_hostile, target_hostile, cast, aura, gain, reading, order):
        """Add event e to this pull's timeline: your health readings and lowest share, absorbs, incoming swings and
        spells with their sizes, health changes on enemies, heals from the party and your casts, auras and mana."""
        t = _rel(e.ts, self.start)
        events = self.events
        if e.adv and e.adv[combatlog_lines.A_GUID] == me:
            self._your_health(e, t)
        absorb = player_absorb(e, me)
        if absorb and source_hostile:
            self._absorb(e, me, t, absorb)
        if cast:
            events["casts"].append(dict(cast, t=t))
        if aura:
            events["aura_events"].append(dict(aura, t=t, order=order))
        if gain:
            events["mana_changes"].append(dict(gain, t=t))
        if reading:
            events["mana_readings"].append(dict(reading, t=t))
        self._swings_and_heals(e, me, t, order, source_hostile, target_hostile)
        damage = e.ev in combatlog_lines.DAMAGE_EVENTS or e.ev in combatlog_lines.MISS_EVENTS
        if target_hostile:
            self.record_damage(e, me)
        if damage:
            self._damage(e, me, t, order, source_hostile, target_hostile)
        if e.ev == "SWING_DAMAGE_LANDED" and e.dst == me and source_hostile:
            self.record_armor(e, me, order)
        self._activity(e, me, t, damage, source_hostile, target_hostile)

    def _full_before_swing(self, e, t, hp, maximum):
        """First reading after one hostile opening swing, with no other observed damage or heal."""
        if e.ev != "SWING_DAMAGE_LANDED" or e.dst != e.adv[combatlog_lines.A_GUID]:
            return False
        if not 0 <= round(t * 1000) <= LANDED_DELAY_MS or hp <= 0:
            return False
        events = self.events
        if len(events["incoming_damage"]) != 1 or events["party_heals"] or events["self_heals"]:
            return False
        hit = events["incoming_damage"][0]
        matches = self.swings.get((e.src, tuple(e.sfx)))
        # In 75 checks against fresh openings, all 75 were within one percentage point of full
        # (parser validation, 17 December). Partial health has a larger error.
        return (hit["t"] == 0 and not hit["killing"] and hit["amount"] > 0 and hp + hit["amount"] == maximum
                and matches is not None and len(matches) == 1 and matches[0] is hit)

    def _your_health(self, e, t):
        """Your maximum health, its changes and the lowest share of it, from the event's advanced fields."""
        events = self.events
        hp, maximum = _adv_num(e, combatlog_lines.A_HP), _adv_num(e, combatlog_lines.A_HPMAX)
        if not (maximum and maximum > 0 and hp is not None and 0 <= hp <= maximum):
            return
        if "player_max_hp" not in events:
            events["player_max_hp"] = maximum
            if self._full_before_swing(e, t, hp, maximum):
                events["full_before_swing"] = True
        caps = events.get("hp_changes")
        if maximum != (caps[-1][1] if caps else events["player_max_hp"]):
            events.setdefault("hp_changes", []).append((t, maximum))
        events["lowest_share"] = min(events.get("lowest_share", 1), hp / maximum)

    def _absorb(self, e, me, t, absorb):
        """An absorb on a hostile hit on you: external ones as totals, your own shields one by one."""
        events = self.events
        source, name, value, melee = absorb
        if source != me:
            # External absorbs explain replay error but cannot predict the next shield.
            totals = events.setdefault("external_absorbs", {}).setdefault(name, dict(melee=0, other=0))
            totals["melee" if melee else "other"] += value
            if name == PRIEST_SHIELD and not melee:
                events.setdefault("priest_spell_absorbs", []).append((t, value))
        elif name in OWN_SHIELDS:
            events["absorbs"].append(dict(t=t, name=name, amount=value, melee=melee, target=e.src))

    def _heal_on_you(self, e, me, t):
        """Your own self-heals and Resolve heals, and heals from a party or raid member."""
        events = self.events
        if e.src == me:
            if e.spell_name in SELF_HEALS:
                events["self_heals"].append(dict(t=t, name=e.spell_name, amount=combatlog_lines.log_num(e.sfx[0]),
                                                 over=combatlog_lines.log_num(e.sfx[2])))
            if e.ev == "SPELL_HEAL" and e.spell_id == RESOLVE_HEAL and len(e.sfx) >= 4:
                amount, over, absorbed = (combatlog_lines.log_num(e.sfx[i]) for i in (0, 2, 3))
                heals = events.setdefault("resolve", dict(count=0, gross=0, effective=0))
                heals["count"] += 1
                heals["gross"] += amount
                heals["effective"] += max(0, amount - over - absorbed)
        elif e.src.startswith("Player-") and (combatlog_lines.flag(e.src_flags) or 0) & PARTY_FLAGS:
            # A party or raid member's heal on you: the pull had a healer (incoming_healing.py).
            events["party_heals"].append(dict(t=t, src=e.src, amount=combatlog_lines.log_num(e.sfx[0]),
                                              over=combatlog_lines.log_num(e.sfx[2])))

    def _damage(self, e, me, t, order, source_hostile, target_hostile):
        """A damage or miss event: your hits on enemies, and enemy hits on you with their school and contact."""
        events = self.events
        if e.src == me and target_hostile:
            hit = _damage(e, e.dst, t)
            if hit["name"] in ("Holy Shield", "Mithril Shield Spike"):
                hit["order"] = order
            events["damage"].append(hit)
        other_player = e.dst != me and (e.dst or "").startswith("Player-")
        if source_hostile and other_player and e.ev in combatlog_lines.DAMAGE_EVENTS:
            # Enemy damage on other players, by player: whether enemies attacked the healer (Encounter.healer_attacked).
            hits = events["party_hits"]
            hits[e.dst] = hits.get(e.dst, 0) + combatlog_lines.damage_fields(e.sfx)["amount"]
        if e.dst == me and source_hostile:
            hit = dict(_damage(e, e.src, t), order=order)
            if e.ev in ("SPELL_DAMAGE", "SPELL_MISSED") and not hit.get("school"):
                hit["school"] = e.school
            if e.ev not in SWING_EVENTS and ogre_contact(e):
                hit["ogre_contact"] = True
            events["incoming_damage"].append(hit)
            if e.ev == "SWING_DAMAGE":
                self.swings[e.src, tuple(e.sfx)].append(hit)

    def _activity(self, e, me, t, damage, source_hostile, target_hostile):
        """When each enemy was active, died and what health it showed, for the enemy timelines."""
        if damage or e.ev == "SPELL_CAST_SUCCESS":
            if target_hostile:
                self.activity[e.dst].append((t, "activity", None))
                if e.src == me:
                    self.targets.setdefault(e.dst, dict(name=e.dst_name, npc_id=combatlog_lines.npc_id(e.dst)))
            if source_hostile:
                self.activity[e.src].append((t, "activity", None))
        if e.ev == "UNIT_DIED" and _unit(e.dst):
            self.activity[e.dst].append((t, "death", None))
            self.record_death(e, me)
        if e.adv and (e.adv[combatlog_lines.A_GUID] in (e.src, e.dst)) and (source_hostile or target_hostile):
            guid = e.adv[combatlog_lines.A_GUID]
            hp, maximum = _adv_num(e, combatlog_lines.A_HP), _adv_num(e, combatlog_lines.A_HPMAX)
            observed_target = (guid == e.src and source_hostile) or (guid == e.dst and target_hostile)
            if observed_target and maximum and hp is not None and 0 <= hp <= maximum:
                self.activity[guid].append((t, "health", (hp, maximum)))

    def record_armor(self, e, me, order):
        armor = (combatlog_lines.int_or_none(e.adv[combatlog_lines.A_ARMOR])
            if e.adv and e.adv[combatlog_lines.A_GUID] == me else None)
        self.landed[e.src, tuple(e.sfx)].append((_rel(e.ts, self.start), order, armor))

    def _match_swings(self):
        # Only the landed copy has the defender's armor. Do not guess between duplicate swings.
        for key, hits in self.swings.items():
            matches = defaultdict(list)
            for t, order, armor in self.landed.get(key, ()):
                possible = [h for h in hits if h["order"] < order
                            and 0 <= round((t - h["t"]) * 1000) <= LANDED_DELAY_MS]
                for h in possible:
                    matches[h["order"]].append(armor if len(possible) == 1 else None)
            for h in hits:
                readings = matches[h["order"]]
                if len(readings) == 1 and readings[0] is not None and readings[0] >= 0:
                    h["defender_armor"] = readings[0]
        swings = self.events["incoming"]
        hits = [h for h in self.events["incoming_damage"] if h["event"] in SWING_EVENTS]
        if len(swings) == len(self.sides) and all(h["target"] == g for h, (g, _) in zip(swings, self.sides)):
            for swing, (_, behind) in zip(swings, self.sides):
                swing["behind"] = behind
        if len(hits) == len(swings):
            for swing, hit in zip(swings, hits):
                swing["defender_armor"] = hit.get("defender_armor")

    def finish(self):
        """The pull's timeline: matches each incoming swing to its landed copy to read the defender's armor, then
        returns the events with the targets and the pull's log and index."""
        self._match_swings()
        targets = {}
        for guid, info in self.targets.items():
            activity = self.activity[guid]
            times = [t for t, kind, _ in activity if kind == "activity"]
            targets[guid] = dict(health_events=self.health_events[guid], heals=self.heals[guid],
                                 other_damage=self.other_damage[guid],
                                 name=info.get("name"), npc_id=info.get("npc_id"), level=info.get("level"),
                                 armor=info.get("armor"), first=min(times, default=None), last=max(times, default=None),
                                 death=next((t for t, k, _ in activity if k == "death"), None),
                                 died=self.deaths.get(guid),
                                 health=[dict(t=t, hp=hp, max_hp=maximum) for t, kind, sample in activity
                                         if kind == "health" for hp, maximum in (sample,)])
            creature = (self.saved.get("creature_types") or {}).get(guid)
            if creature:
                targets[guid]["creature_type"] = creature
        return dict(self.events, targets=targets, log=self.saved["log"], index=self.saved["index"],
                    start=self.saved["start"], length=self.length, zone=self.saved["zone"])


def _tracked_aura(e, me):
    personal = (e.dst == me and (e.spell_name in AURA_NAMES or e.spell_name.startswith("Seal of ")
                                 or e.sfx and e.sfx[0] == "DEBUFF")
                and (e.spell_name != "Ogre Dominance" or e.src == me))
    personal_judgement = e.src == me and e.spell_name.startswith("Judgement of ")
    # The same cast puts a separate, identically named buff on the player.
    stun = (e.src == me and e.dst != me and e.spell_name == "Hammer of Justice"
            and e.sfx and e.sfx[0] == "DEBUFF")
    return personal or personal_judgement or stun


def _track_aura(e, me, rules, auras):
    """(aura row or None, auras) after event e: your auras, your Judgements and your Hammer of Justice stuns.
    auras maps (name, target, source) to the aura row and is replaced when a new seal clears the old one."""
    aura = None
    if e.ev in AURA_EVENTS and e.spell_name:
        if _tracked_aura(e, me):
            aura = _aura(e, rules)
            key = e.spell_name, e.dst, e.src
            if aura["event"] == "removed":
                auras.pop(key, None)
            elif e.spell_name == "Ogre Dominance":
                # A dose restarts the 30 s duration, even without a second refresh record.
                if aura["event"] == "applied":
                    aura["charges"] = 1
                elif aura["event"] == "refresh":
                    aura["charges"] = auras.get(key, {}).get("charges")
                auras[key] = dict(aura, applied=e.ts)
            elif aura["event"].endswith("_dose"):
                if key in auras:
                    auras[key]["charges"] = aura["charges"]
            else:
                if e.dst == me and e.spell_name.startswith("Seal of "):
                    auras = {k: v for k, v in auras.items() if not k[0].startswith("Seal of ")}
                auras[key] = dict(aura, applied=e.ts)
    return aura, auras


def _native_timelines(path, pulls, me, ranks, rules, tail=0):
    """Read the combat log at path once and pass each event to the pulls it falls in (with a tail of tail seconds after
    each pull's end), carrying your casts, auras and mana gains from before each pull as its starting state. Raises
    ValueError when the log ends before a pull."""
    reader = _TimelineReader(pulls, me, ranks, rules, tail)
    stats = dict(events=Counter(), unexpected_layout=Counter(), bad_lines=0)
    for order, e in enumerate(combatlog_lines.iter_events(path, stats)):
        if reader.done():
            break
        reader.add(order, e)
    if reader.next_pull is not None:
        raise ValueError(f"Native log ends before pull #{reader.next_pull.saved['index']}: {path}")


class _TimelineReader:
    """_native_timelines's state: your recent casts, auras and mana gains (the carry-in state of the next pull), the
    pulls in progress (active), those ended less than a tail ago (ended), and the next pull to begin."""

    def __init__(self, pulls, me, ranks, rules, tail):
        self.me, self.ranks, self.rules, self.tail = me, ranks, rules, tail
        self.casts: deque[tuple[datetime, dict]] = deque()
        self.auras, self.energizes = {}, {}
        self.pending_hammer = None
        self.last_mana = None
        self.upcoming = iter(sorted(pulls, key=lambda p: p.start))
        self.next_pull = next(self.upcoming, None)
        self.active, self.ended = [], []
        self.armor_tail = LANDED_DELAY_MS / 1000
        self.longest_tail = max(tail, self.armor_tail)

    def done(self):
        return self.next_pull is None and not self.active and not self.ended

    def add(self, order, e):
        me = self.me
        history_start = e.ts - timedelta(seconds=HISTORY_S)
        while self.casts and self.casts[0][0] < history_start:
            self.casts.popleft()
        self._close_pulls(order, e)
        while self.next_pull is not None and e.ts >= self.next_pull.start:
            self.next_pull.begin(self.casts, self.auras, self.energizes, self.last_mana, self.rules)
            if e.ts <= self.next_pull.end:
                self.active.append(self.next_pull)
            self.next_pull = next(self.upcoming, None)
        cast, reading = self._own_cast(order, e)
        gain = None
        if e.dst == me and e.ev in ENERGIZE_EVENTS and len(e.sfx) >= 3 and combatlog_lines.int_or_none(e.sfx[2]) == 0:
            gain = dict(name=e.spell_name, spell_id=e.spell_id, source=e.src,
                        amount=combatlog_lines.log_num(e.sfx[0]), order=order,
                        overflow=combatlog_lines.log_num(e.sfx[1]))
            self.energizes[e.spell_name] = e.ts
        aura = self._aura(e)
        if self.active:
            hostile_source = combatlog_lines.is_hostile_npc(e.src, e.src_flags)
            hostile_target = combatlog_lines.is_hostile_npc(e.dst, e.dst_flags)
            for pull in self.active:
                pull.collect(e, me, hostile_source, hostile_target, cast, aura, gain, reading, order)

    def _close_pulls(self, order, e):
        """Move pulls past their end to ended. A delayed armor copy can follow the final swing. The party's killing
        blow can also follow the player's last exchange. Neither extends combat or crosses into the next pull."""
        for p in self.active:
            if e.ts > p.end:
                self.ended.append(p)
        if not self.ended:
            return
        self.active = [p for p in self.active if e.ts <= p.end]
        self.ended = [p for p in self.ended if (e.ts - p.end).total_seconds() <= self.longest_tail
                      and (self.next_pull is None or e.ts < self.next_pull.start)]
        for p in self.ended:
            delay = (e.ts - p.end).total_seconds()
            if delay <= self.tail and e.dst in p.targets:
                p.record_damage(e, self.me)
            if delay <= self.tail and e.ev == "UNIT_DIED":
                p.record_death(e, self.me)
            if (delay <= self.armor_tail and e.ev == "SWING_DAMAGE_LANDED" and e.dst == self.me
                    and combatlog_lines.is_hostile_npc(e.src, e.src_flags)):
                p.record_armor(e, self.me, order)

    def _own_cast(self, order, e):
        """(your cast in e or None, the mana reading in e or None); keeps casts and the last mana reading."""
        me = self.me
        mana, maximum = mana_reading(e, me)
        cast = (_cast(e, me, self.ranks) if e.ev == "SPELL_CAST_SUCCESS" and e.src == me and e.spell_id is not None
                else None)
        if self.pending_hammer or e.ev == "SPELL_CAST_START":
            self.pending_hammer = _hammer_start(e, me, self.pending_hammer, cast)
        if cast:
            if e.spell_name == "Templar's Bulwark" and e.adv and e.adv[combatlog_lines.A_GUID] == me:
                cast["max_hp"] = _adv_num(e, combatlog_lines.A_HPMAX)
            cast["order"] = order
            self.casts.append((e.ts, cast))
        reading = (dict(mana=mana, mana_max=maximum, event=e.ev, spell_id=e.spell_id, order=order,
                        name=e.spell_name, player_cast=cast is not None, native_cost=cast and cast["native_cost"])
                   if mana is not None else None)
        if reading:
            if _adv_num(e, combatlog_lines.A_HP) == 0 and (_adv_num(e, combatlog_lines.A_HPMAX) or 0) > 0:
                reading["zero_health"] = True
            self.last_mana = (e.ts, reading)
        return cast, reading

    def _aura(self, e):
        """The aura change in e (_track_aura), with absorbs taken off shield pools and a dead unit's auras dropped."""
        aura, self.auras = _track_aura(e, self.me, self.rules, self.auras)
        absorb = player_absorb(e, self.me)
        if absorb:
            source, name, amount, _ = absorb
            row = self.auras.get((name, self.me, source))
            if row and "pool" in row:
                row["pool"] = max(0, row["pool"] - amount)
        if e.ev == "UNIT_DIED":
            self.auras = {k: v for k, v in self.auras.items() if k[1] != e.dst}
        return aura


def extract_timelines(observations, consts, paths=None, *, spellbook_snapshots=(), damage_tail=0):
    """Extract player-only casts and preserve native timings and state for each matched pull.

    observations are the (export row, native parser row) pairs already checked
    by build_item_scores.match_recordings. Results use (export log, index)
    keys. The extraction uses native boundaries and only pre-start events for
    carry-in. Missing pre-start aura or target evidence stays missing. Hammer
    of Wrath successes with a unique matching start include cast_elapsed in
    seconds. The cast's t remains its success time relative to pull start.
    """
    groups, by_key = defaultdict(list), {}
    for saved, native in observations:
        key = (saved["log"], saved["index"])
        if key in by_key:
            raise ValueError(f"Duplicate observation: {key[0]} #{key[1]}")
        pull = _Pull(saved, native)
        groups[_session(saved["log"])].append(pull)
        by_key[key] = pull
    if not by_key:
        return {}
    times = [p.start.timestamp() for p in by_key.values()]
    files = {}
    for path in fpl_logs.find_logs(consts, paths, min(times), max(times)):
        session = _session(path)
        if session in groups:
            if session in files:
                raise ValueError(f"Multiple native logs for rotation session: {Path(path).name}")
            files[session] = path
    if files.keys() != groups.keys():
        raise ValueError("The native log for at least one selected rotation pull is missing")
    snapshots = tuple(spellbook_snapshots)
    ranks = fpl_logvalues.spell_ranks(snapshots)
    rules = replay_spells(snapshots[-1]) if snapshots else {}
    for session, pulls in groups.items():
        _native_timelines(files[session], pulls, consts["character"]["guid"], ranks, rules, damage_tail)
    return {key: pull.finish() for key, pull in by_key.items()}
