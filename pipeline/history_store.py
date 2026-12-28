"""Cache dungeon observations by log session and score chronological forecasts."""
from collections import Counter, defaultdict
from datetime import datetime
import json
from pathlib import Path
from statistics import median, mean


from pipeline import locations
from pipeline import history_files
from pipeline import fpl_logs

from pipeline import fpl_sv
from pipeline.fpl_logs import boss_names, boss_sample_exclusion
from pipeline import forecast_accuracy
from pipeline import combatlog_lines
from model import pull_sim as ps
from pipeline import rotation_observations as ro
from pipeline import threat_observations
from pipeline import run_windows
from pipeline.generated import write_atomic

ROOT = locations.WORK
VISIT_EDGE_S = 60          # a log's pull can start this long before the addon's first pull or after its last start


def threat_rate(addons, pull):
    """Use one continuous target segment, never sum across target changes or resets."""
    streams = defaultdict(list)
    for a in addons:
        for offset, values, serial in (threat_observations.parse_threat(a.get("threat")) or {}).get("samples", []):
            t = a["start"] + offset
            if pull["t0"] <= t <= pull["t1"] and values and values["value"] is not None and values["value"] >= 0:
                streams[a["id"], serial].append((t, values["value"]))
    valid = []
    for readings in streams.values():
        elapsed = readings[-1][0]-readings[0][0]
        if elapsed >= 3 and all(b[1] >= a[1] for a,b in zip(readings, readings[1:])):
            valid.append((elapsed, (readings[-1][1]-readings[0][1])/elapsed))
    return max(valid)[1] if valid else None


def health_deltas(enemy, events, heals):
    """Account for measured HP lost above displayed damage, without using the killing timestamp.

    Only compare consecutive samples separated by one known damage batch. Each displayed integer
    can lose up to one point to rounding. A mixed batch cannot identify the player's contribution.
    """
    hp = {h["t"]: h["hp"] for h in enemy.get("health", ())}
    batches = defaultdict(list)
    for i, hit in enumerate(events):
        batches[hit[0]].append(i)
    healing = {t for t, _, _ in heals}
    previous = None
    corrections = []
    for t in sorted(hp.keys() | batches.keys() | healing):
        group = batches.get(t)
        if group and previous and hp.get(t) and t not in healing:
            hits = [events[i] for i in group]
            if len({x[1] for x in hits}) == 1 and all(x[3] < 0 for x in hits):
                gap = previous - hp[t] - sum(x[2] for x in hits)
                if 0 < gap <= len(group):
                    corrections.append((group[-1], gap))
        previous = hp.get(t)
    return corrections


def _target_switches(trace, guid):
    switches = []
    previous = None
    for hit in trace.get("melee", ()):
        if hit["target"] == guid and guid != previous:
            switches.append(hit["t"])
        previous = hit["target"]
    return switches


def _health_events(trace, enemy):
    # Local target indices distinguish identical names without storing combat GUIDs.
    indices = {key: n for n, key in enumerate(trace["targets"])}
    heals = [(t, amount, indices.get(src)) for t, amount, src in enemy.get("heals", ()) if t >= enemy["first"]]
    events = list(enemy.get("health_events", ()))
    corrections = health_deltas(enemy, events, heals)
    for i, gap in corrections:
        t, mine, amount, over = events[i]
        events[i] = (t, mine, amount + gap, over)
    return indices, heals, events, corrections


def special_contacts(trace, guid):
    """Seconds of the enemy's physical special attacks that can give an Ogre Dominance stack
    (rotation_observations.ogre_contact)."""
    return [e["t"] for e in trace.get("incoming_damage", ()) if e["target"] == guid and e.get("ogre_contact")]


def health_record(trace, guid, enemy):
    """The per-enemy fields the replay needs from one pull: health readings with their corrections, heals, the swings
    aimed at you (times, sides, unarmored bases), target switches and other hits."""
    maxima = {x["max_hp"] for x in enemy.get("health", ()) if x.get("max_hp")}
    swings = [e for e in trace.get("incoming", ()) if e["target"] == guid]
    bases = [e["base"] for e in swings if e["event"] == "SWING_DAMAGE" and e.get("base")]
    switches = _target_switches(trace, guid)
    indices, heals, events, corrections = _health_events(trace, enemy)
    other, magic = ro.split_magic_hits({k: [e for e in trace.get(k, ()) if e["target"] == guid]
                                        for k in ("incoming_damage", "absorbs")})
    return dict(unit=indices[guid], heals=heals, health_events=events, corrections=corrections,
                hp=next(iter(maxima)) if len(maxima) == 1 else None,
                sides=[e.get("behind") for e in swings],
                swing_bases=[e.get("base") or None for e in swings],
                # Swings that rolled on the hit table and the misses among them (enemy_profiles).
                offhand=any(e.get("offhand") for e in swings),
                rolls=sum(1 for e in swings if e.get("miss_type") not in ("IMMUNE", "EVADE")),
                misses=sum(1 for e in swings if e.get("miss_type") == "MISS"),
                first=enemy["first"], focus=switches[0] if switches else None, switches=switches,
                level=enemy.get("level"),
                swing_times=[e["t"] for e in swings], raw=mean(bases) if bases else None,
                contacts=special_contacts(trace, guid),
                other=other, magic=magic.get(guid, ()))


def _boss_kills(p, trace):
    """Seconds from pull start to each boss kill, by the one enemy GUID the kill names. An encounter end cannot
    distinguish two creatures with the same boss name, so such a kill is left out."""
    kills = defaultdict(list)
    for encounter in p.get("_boss_encounters", []):
        end_time = encounter.get("t_end")
        if not encounter.get("kill") or end_time is None or end_time > p["t_end"] + .1:
            continue
        names = boss_names(encounter["name"])
        matches = [guid for guid, unit in trace["targets"].items()
                   if unit["name"] in names and unit["first"] is not None
                   and p["t_start"] + unit["first"] <= end_time]
        if len(matches) == 1:
            kills[matches[0]].append(end_time - p["t_start"])
    return kills


def _enemy_row(trace, guid, enemy, kills):
    """An enemy's history row: health record, life, armor, damage to you and the spell damage it took."""
    incoming = [e for e in trace["incoming_damage"] if e["target"] == guid
                and e["event"] in combatlog_lines.DAMAGE_EVENTS]
    outgoing = [e for e in trace["damage"] if e["target"] == guid and e["event"] in combatlog_lines.DAMAGE_EVENTS]
    stop = enemy["death"]
    if stop is None and len(kills[guid]) == 1:
        stop = kills[guid][0]
    life = None if stop is None or stop < enemy["first"] else stop-enemy["first"]
    resisted = Counter(e["name"] for e in trace["damage"] if e["target"] == guid
                       and e.get("miss_type") == "RESIST")
    schools: defaultdict[str, Counter[str]] = defaultdict(Counter)
    for e in outgoing:
        if e["school"] != 1:
            schools[str(e["school"])].update(damage=e["amount"], resisted=e["resisted"])
    return dict(**health_record(trace, guid, enemy),
                id=enemy["npc_id"], name=enemy["name"], life=life, died=enemy.get("died"), armor=enemy["armor"],
                hits=len(incoming), damage=sum(e["amount"] for e in incoming),
                peak=max((e["amount"] for e in incoming), default=0),
                spells=Counter(e["name"] for e in incoming), schools=schools, resisted=resisted)


def lost_record(p, trace):
    """What a pull you died in needs, beyond its history row, to study safety, the healer or a cooldown rule after the
    game has deleted the log: your health at the start, the damage and heals on you, your casts (also in the 10 minutes
    before, which say what was on cooldown), your debuffs, and who died when. Group members are numbers."""
    members: dict[str, int] = {}

    def member(guid):
        return members.setdefault(guid, len(members))
    enemies = {guid: n for n, guid in enumerate(trace["targets"])}
    healers = Counter(h["src"] for h in trace["party_heals"])
    for guid, _ in healers.most_common():           # 0 is the member who healed you most often
        member(guid)
    return dict(
        max_hp=trace.get("player_max_hp"), start_hp=(p.get("health") or {}).get("start"),
        hits=[(h["t"], h["amount"], enemies.get(h["target"])) for h in trace["incoming_damage"]
              if h["event"] in combatlog_lines.DAMAGE_EVENTS],
        heals=[(h["t"], h["amount"], h["over"], member(h["src"])) for h in trace["party_heals"]],
        self_heals=[(h["t"], h["name"], h["amount"], h["over"]) for h in trace["self_heals"]],
        casts=[(c["t"], c["name"]) for c in trace["casts"]], before=[(c["t"], c["name"]) for c in trace["before"]],
        auras=[(a["t"], a["name"], a["event"]) for a in trace["aura_events"] if a["target"] not in enemies],
        party_hits=[(member(guid), amount) for guid, amount in trace["party_hits"].items()],
        deaths=[(d["t"], None if d["you"] else member(d["target"])) for d in trace["player_deaths"]])


def _supplemental(trace):
    """Recorded damage absent from the cast simulator. Diagnostics only, never grant a future execute."""
    supplemental: Counter[str] = Counter()
    for hit in trace["damage"]:
        if hit.get("name") in ("Touch of the Grave", "Hammer of Wrath") and not hit.get("miss_type"):
            supplemental[hit["name"]] += hit["amount"]
    return supplemental


def observation(p, trace):
    """One dungeon history row for a pull: its zone, profile label, length, mana at start and end, and each enemy's
    health record, life, armor, damage to you and resisted spells."""
    start, end, cap = forecast_accuracy.mana_bounds(p, trace)
    mobs = max(1, p["n_attackers"])
    bosses = sorted({e["name"] for e in p.get("_boss_encounters", [])})
    label = " + ".join(bosses) or ("Solo" if mobs == 1 else "2–4" if mobs <= 4 else "5+")
    kills = _boss_kills(p, trace)
    enemies = [_enemy_row(trace, guid, enemy, kills) for guid, enemy in trace["targets"].items()
               if enemy.get("npc_id") and enemy["first"] is not None]
    # Enemy level by swing, swings aimed at the player and the median swing before armor: the fight the
    # rotation formulas should assume (rotation_cumulative).
    levels = [a["level"] for a in p.get("attackers", {}).values() if a.get("level") and a["level"] > 0
              for _ in range(max(1, a.get("swings") or 0))]
    raw = [row[1] for row in p.get("incoming_landed", []) if row[1]]
    arcs = {side: sum((Counter(group) for group in states.values()), Counter())
            for side, states in (p.get("incoming_arc") or {}).items()}
    grants = list(ro.fury_grants(trace))
    died = bool((p.get("health") or {}).get("died"))
    return dict(died=died, **(dict(lost=lost_record(p, trace)) if died else {}),
                supplemental=_supplemental(trace), arcs=arcs,
                lf=dict(n=len(grants), damage=sum(d for _, d, _ in grants), shield=sum(a for _, _, a in grants)),
                other_hits=ro.other_hits(trace), start=p["start"], index=p["index"], zone=p["zone"],
                profile=label, seconds=p["duration_s"],
                boss_exclusion=boss_sample_exclusion(p), level=median(levels) if levels else None,
                swings=len(p.get("incoming_swing_times", [])), raw=median(raw) if raw else None,
                t0=p["t0"], t1=p["t1"], duration_s=p["duration_s"],
                damage=sum(e["amount"] for e in trace["incoming_damage"]
                           if e["event"] in combatlog_lines.DAMAGE_EVENTS),
                threat=None, cap=cap, mana=start, end=end, enemies=enemies)


def scan(path, cfg, zones):
    pulls, _ = fpl_logs.parse_logs([str(path)], cfg)
    names = zones | {p["zone"] for p in pulls if p.get("_boss_encounters") and p.get("zone")}
    selected = [p for p in pulls if p.get("zone") in names and p["duration_s"] >= cfg["pulls"]["min_pull_s"]
                and p.get("n_attackers")]
    if not selected:
        return []
    traces = ro.extract_timelines([(p,p) for p in selected], cfg, [str(path)], damage_tail=cfg["pulls"]["gap_s"])
    rows = [observation(p, traces[p["log"],p["index"]]) for p in selected]
    ordered = sorted(zip(rows, selected), key=lambda pair: pair[0]["t0"])
    contacts = [[row["t0"] + hit["t"] for hit in traces[p["log"], p["index"]]["incoming_damage"] if ogre_contact(hit)]
                for row, p in ordered]
    for (row, _), opening in zip(ordered, ogre_openings([row["t0"] for row, _ in ordered], contacts)):
        row["ogre_open"] = opening
    return rows


# Krol'dok Battlegear's five-piece bonus, Ogre Dominance: a physical contact gives a stack at most every
# defense_observations.OGRE_ICD_MS, each stack refreshes all of them for 30 s, up to 20 (tooltip; the pull_rules.Ogre
# defaults). On 89 dungeon pulls worn with five pieces, 85 opened with exactly the count a chain from the preceding
# pull's last trigger predicted, and the mean error in average stacks per pull was 0.245, against 1.792 from a zero
# start (archive validation/2026-12-14.md, "Stamina when replacing the fifth set piece"). That check chained only
# within one zone and broke the chain at a pull without contact; ogre_openings chains every scanned pull of a log and
# lets stacks under 30 s old cross a pull without contact, which that count does not validate. Pulls the scan leaves
# out (shorter than min_pull_s, no attackers, other zones) add no contacts, so the opening after one can be low.
OGRE_SECONDS, OGRE_CAP = ps.Ogre.duration, ps.Ogre.cap


def ogre_contact(hit):
    """A trace hit on you that can give an Ogre Dominance stack: a melee swing that landed or was fully blocked or
    absorbed, or a physical spell that rotation_observations.ogre_contact marked."""
    if hit.get("ogre_contact"):
        return True
    if hit["event"] == "SWING_DAMAGE":
        return True
    return hit["event"] == "SWING_MISSED" and hit.get("miss_type") in ("BLOCK", "ABSORB")


def ogre_openings(starts, contacts):
    """(stacks, seconds since the last gain or refresh) of Ogre Dominance as each pull starts, carried from the
    contacts before it in the same log, whether or not the set was worn. starts: each pull's start (epoch seconds);
    contacts: each pull's contact times (epoch seconds). A pull's damage tail can overlap the next pull, so the
    contacts of all pulls form one stream."""
    from pipeline.defense_observations import OGRE_ICD_MS
    times = iter(sorted({round(t, 3) for group in contacts for t in group}))
    pending = next(times, None)
    stacks, last, ready = 0, None, None
    out = []
    for start in starts:
        while pending is not None and pending < start:
            if ready is None or pending >= ready:
                if last is None or pending - last >= OGRE_SECONDS:
                    stacks = 0
                stacks = min(OGRE_CAP, stacks + 1)
                last, ready = pending, pending + OGRE_ICD_MS / 1000
            pending = next(times, None)
        age = None if last is None else start - last
        out.append((stacks, round(age, 3)) if age is not None and age < OGRE_SECONDS else (0, 0.0))
    return out


def scores(rows):
    """{(zone, metric): [(predicted, observed)]} for seconds, damage taken, threat and ending mana. Each pull is
    predicted by the median of the earlier pulls of the same zone and profile."""
    history: defaultdict[tuple, list[float]] = defaultdict(list)
    pairs: defaultdict[tuple, list[tuple[float, float]]] = defaultdict(list)
    for row in sorted(rows, key=lambda r:r["start"]):
        key = row["zone"], row["profile"]
        for metric in ("seconds", "damage", "threat", "end"):
            actual = row[metric]
            if actual is None:
                continue
            prior = history[key, metric]
            value = actual
            if metric == "end":
                if not row["cap"] or row["mana"] is None:
                    continue
                value = (row["mana"]-actual)/row["cap"]
            if prior:
                predicted = median(prior)
                if metric == "end":
                    predicted = max(0,min(row["cap"], row["mana"]-predicted*row["cap"]))
                pairs[row["zone"],metric].append((predicted, actual))
            prior.append(value)
    return pairs


def dashboard(rows, records, wisdom, defense, validation=None, diagnostics=()):
    """accuracy.md: how well historical medians predicted each zone's pulls, the proc forecasts across all logs, and
    the live advisor's saved forecasts against what happened."""
    pairs = scores(rows)
    lines = ["# Dungeon prediction accuracy", "",
             f"{len(rows):,} native pulls across {len(set(r['zone'] for r in rows))} zones. "
             "[Enemy profiles](enemy-profiles.md) · [Wisdom](wisdom-validation.md) · "
             "[Defensive effects](defense-validation.md)", "",
             "Each historical forecast uses earlier pulls from the same zone and boss or attacker band. "
             "Ending mana uses the median net fraction spent. Threat uses the longest nondecreasing target segment "
             "of at least three seconds in native API units per second. Positive bias means overprediction. "
             "Missing observations are excluded. These historical medians are baselines for the simulator.", "",
             "| Dungeon | Pulls | Metric | Pairs | Predicted | Observed | Bias | Mean absolute error |",
             "|---|---:|---|---:|---:|---:|---:|---:|"]
    for zone,n in sorted(Counter(r["zone"] for r in rows).items()):
        for key,label in (("seconds","Seconds"),("damage","Damage taken"),("end","Ending mana"),
                          ("threat","Target threat/s")):
            vals = pairs[zone,key]
            stats = "— | — | — | —"
            if vals:
                x,y = zip(*vals)
                stats = f"{mean(x):.1f} | {mean(y):.1f} | {mean(x)-mean(y):+.1f} | {mean(abs(a-b) for a,b in vals):.1f}"
            lines.append(f"| {zone} | {n} | {label} | {len(vals)} | {stats} |")
    lines += ["", "## Proc forecasts across all logs", "",
              "Each rate uses the opportunities in the evaluated sessions. Wisdom starts with theory. "
              "Other effects require at least one earlier session with eligible opportunities.", "",
              "| Effect | Opportunities | Expected | Observed |", "|---|---:|---:|---:|"]
    totals: defaultdict[str, Counter[str]] = defaultdict(Counter)
    for check in wisdom.get("checks", []):
        totals[check["effect"]+" Wisdom / "+check["trigger"]].update(n=check["n"], pred=check["expected"],
            hits=check["hits"])
    from pipeline import defense_observations
    for _, key, n, expected, hits in defense_observations.summarize(defense.get("sessions", {}))[1]:
        totals[key].update(n=n, pred=expected, hits=hits)
    for key, v in sorted(totals.items()):
        lines.append(f"| {key} | {v['n']} | {v['pred']/v['n']:.1%} | {v['hits']/v['n']:.1%} |")
    lines += ["", "## Live advisor", "", "Only forecasts saved during play with observed outcomes count.", "",
              "| Metric | Pairs | Bias | Mean absolute error |","|---|---:|---:|---:|"]
    for key in ("duration","revised","mana","planMana","lifetime","lead"):
        errors = forecast_accuracy.errors(records,key)
        stats = f"{mean(errors):+.1f} | {mean(map(abs,errors)):.1f}" if errors else "— | —"
        lines.append(f"| {key} | {len(errors)} | {stats} |")
    lines.extend(forecast_accuracy.lead_report(records))
    lines.extend(forecast_accuracy.read_report(records))
    if diagnostics:
        lines.extend(forecast_accuracy.recent_readings(diagnostics))
    if validation is not None:
        lines.extend(forecast_accuracy.validation_report(validation))
    return "\n".join(lines)+"\n"


def profiles(rows):
    """One entry per (zone, NPC ID) over all rows: times seen, deaths, median life and armor, spells it hit you with,
    damage by school, resists and the three enemies most often pulled with it."""
    groups = defaultdict(list)
    companions: defaultdict[tuple[str, int], Counter[str]] = defaultdict(Counter)
    for row in rows:
        for mob in row["enemies"]:
            key = row["zone"], mob["id"]
            groups[key].append(mob)
            companions[key].update(other["name"] for other in row["enemies"] if other is not mob)
    result = []
    for (zone,npc), group in sorted(groups.items()):
        hits: Counter[str] = Counter()
        resisted: Counter[str] = Counter()
        health: Counter[tuple[int, int]] = Counter()
        schools: defaultdict[str, Counter[str]] = defaultdict(Counter)
        for mob in group:
            hits.update(mob["spells"])
            if mob.get("level") and mob.get("hp"):
                health[mob["level"], mob["hp"]] += 1
            resisted.update(mob["resisted"])
            for school, amounts in mob["schools"].items():
                schools[school].update(amounts)
        life = [m["life"] for m in group if m["life"] is not None]
        armor = [m["armor"] for m in group if m["armor"] is not None]
        result.append(dict(zone=zone, npc=npc, name=group[-1]["name"], seen=len(group), deaths=len(life),
                           life=median(life) if life else None, armor=median(armor) if armor else None,
                           health=[(lv, hp, n) for (lv, hp), n in sorted(health.items())],
                           hits=hits, peak=max(m["peak"] for m in group),
                           schools=schools, resisted=resisted,
                           damage=sum(m["damage"] for m in group), companions=companions[zone,npc].most_common(3)))
    return result


def describe_profiles(entries):
    lines = ["# Enemy profiles", "",
             "Grouped by zone and NPC ID. Lifetime is median seconds from first contact to a recorded death "
             "or matching boss kill. "
             "Damage and peak hit are taken by the player. Resisted amounts are from outgoing damage events "
             "with full resists listed separately. They do not measure a resistance stat. Companions share a pull.", ""]
    previous = None
    for e in entries:
        if previous != e["zone"]:
            previous = e["zone"]
            lines += ["", f"## {previous}", "",
                      "| Enemy (ID) | Level / max HP (count) | Seen | Deaths | Lifetime | Mean damage | Peak | "
                      "Incoming hits | School resistance (resisted / dealt + resisted) | Companions |",
                      "|---|---|---:|---:|---:|---:|---:|---|---|---|"]
        life = f"{e['life']:.1f}s" if e["life"] is not None else "—"
        hits = ", ".join(f"{name} ×{n}" for name,n in e["hits"].most_common()) or "—"
        names = {"2":"Holy", "4":"Fire", "8":"Nature", "16":"Frost", "32":"Shadow", "64":"Arcane"}
        res = ", ".join(f"{names.get(k,k)} {v['resisted']}/{v['resisted']+v['damage']}"
                        for k,v in sorted(e["schools"].items()) if v["damage"]+v["resisted"]) or "—"
        if e["resisted"]:
            res += " / full resists " + ", ".join(f"{k} ×{n}" for k,n in e["resisted"].most_common())
        pairs = ", ".join(f"{lv} / {hp} ({n})" for lv, hp, n in e["health"]) or "Unknown"
        pack = ", ".join(f"{name} ×{n}" for name,n in e["companions"]) or "—"
        lines.append(f"| {e['name']} ({e['npc']}) | {pairs} | {e['seen']} | {e['deaths']} | {life} | "
                     f"{e['damage']/e['seen']:.1f} | {e['peak']} | {hits} | {res} | {pack} |")
    return "\n".join(lines)+"\n"


def _update_sessions(cfg, zones, sessions):
    for filename in fpl_logs.find_logs(cfg,None,0,4102444800):
        path = Path(filename)
        match = fpl_logs.LOG_NAME.fullmatch(path.name)
        assert match is not None  # find_logs returns matching filenames.
        stamp = "".join(match.groups())
        key = datetime.strptime(stamp,"%m%d%y%H%M%S").isoformat()
        stat = path.stat()
        fingerprint = [stat.st_size, stat.st_mtime_ns, sorted(zones), "boss-boundaries-1", "fight-conditions-1",
                       "absorbs-1", "health-2", "geometry-4", "swing-outcomes-2", "spell-block-1", "mana-boundaries-1",
                       # A session whose log is gone keeps its rows; those have no special contacts (Mob.contacts).
                       "special-contacts-1", "ogre-carry-1", "outcome-1", *combatlog_lines.shift_mark(path)]
        previous = sessions.get(key,{})
        if previous.get("fingerprint") == fingerprint:
            continue
        rows = scan(path,cfg,zones)
        # The addon's pulls that gave the group (mark_groups) can be gone from the save by now.
        groups = {r["start"]: r["group"] for r in previous.get("rows", ()) if "group" in r}
        for row in rows:
            if row["start"] in groups:
                row["group"] = groups[row["start"]]
        after = path.stat()
        if [after.st_size,after.st_mtime_ns] == fingerprint[:2]:
            sessions[key] = dict(fingerprint=fingerprint,rows=rows)


def mark_groups(rows, visits):
    """Give each pull of a dungeon visit the addon recorded `group`, the players in it, you included, and `partner`, the
    class of the other player in a group of two. The rows keep both after the addon drops the visit's pulls. rotation_cumulative.full_groups leaves small groups out of the advice."""
    for visit in visits:
        if visit["outdoor"] or visit["group"] is None:
            continue
        for row in rows:
            if visit["since"] - VISIT_EDGE_S <= row.get("t0", 0) <= visit["until"] + VISIT_EDGE_S:
                row["group"], row["partner"] = visit["group"], visit["partner"]


def refresh(cfg, db, sv, root=ROOT):
    """Rescan the combat logs that changed and write, under root, dungeon-history.json (version 3), enemy-
    profiles.json and .md, forecast-validation.json and accuracy.md. Threat per second comes from the addon's pulls
    matched to each row. Returns the rows."""
    from pipeline import defense_observations
    from pipeline import wisdom_observations
    guid = cfg["character"]["guid"]
    cache = root/"dungeon-history.json"
    old = history_files.read(cache)
    sessions = old.get("sessions", {}) if old.get("guid") == guid and old.get("version") == 3 else {}
    addons = [a for a in fpl_sv.recorded_pulls(db) if isinstance(a.get("instance"),dict)
              and a["instance"].get("type") in ("party","raid") and a["instance"].get("name")]
    zones = {a["instance"]["name"] for a in addons} | {r["zone"] for s in sessions.values() for r in s["rows"]}
    _update_sessions(cfg, zones, sessions)
    for session in sessions.values():
        # Archived logs may no longer be available to verify the final cost.
        if "mana-boundaries-1" not in session["fingerprint"]:
            for row in session["rows"]:
                row["end"] = None
    rows = [r for s in sessions.values() for r in s["rows"]]
    # A character save may provide target samples after the native file has stopped growing.
    pairs, _ = fpl_logs.match_pulls(addons, rows, cfg["export"]["match_tolerance_s"],
                                    min_cover=cfg["export"]["min_match_cover"])
    matches = defaultdict(list)
    for a,p in pairs:
        if p and a["instance"]["name"] == p["zone"]:
            matches[id(p)].append(a)
    for row in rows:
        if id(row) in matches:
            value = threat_rate(matches[id(row)], row)
            if value is not None:
                row["threat"] = value
    mark_groups(rows, run_windows.visits(db))
    state = dict(version=3,guid=guid,sessions=sessions)
    history_files.write_json(cache,state,json.dumps(state,allow_nan=False)+"\n")
    entries = profiles(rows)
    write_atomic(root/"enemy-profiles.json",json.dumps(dict(guid=guid,enemies=entries),allow_nan=False)+"\n")
    write_atomic(root/"enemy-profiles.md",describe_profiles(entries))
    records, diagnostics = forecast_accuracy.live_data(sv, guid)
    validation = forecast_accuracy.validate(records, sessions)
    write_atomic(root/"forecast-validation.json", json.dumps(dict(guid=guid, **validation), allow_nan=False)+"\n")
    write_atomic(root/"accuracy.md", dashboard(rows, records, wisdom_observations.load(guid, root),
                                               defense_observations.load(guid, root), validation, diagnostics))
    return rows
