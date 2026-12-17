"""Buffs: the buff table in constants.yaml, buff text and the stat changes buffs make."""
import collections
import re

from pipeline.fpl_common import Stop
from pipeline.fpl_sv import as_list, lines_of


# ---------------------------------------------------------------------------
# Buffs
# ---------------------------------------------------------------------------
_N = r"(\d+)(?!\d|%|\.\d)"       # a whole number: not a percentage, not the start of a decimal
EFFECT_PATTERNS = [
    (r"\bExperience gained from kills increased by (\d+)%", None),
    (r"(?:Increases|increasing)(?: (?:their|your|the target's))? Stamina by " + _N, "sta"),
    (r"(?:Increases|increasing)(?: (?:their|your|the target's))? Strength by " + _N, "str"),
    (r"(?:Increases|increasing)(?: (?:their|your|the target's))? Agility by " + _N, "agi"),
    (r"(?:Increases|increasing)(?: (?:their|your|the target's))? Intellect by " + _N, "int"),
    (r"(?:Increases|increasing)(?: (?:their|your|the target's))? Spirit by " + _N, "spi"),
    (r"\bStamina (?:is )?increased by " + _N, "sta"),
    (r"\bStrength (?:is )?increased by " + _N, "str"),
    (r"\bAgility (?:is )?increased by " + _N, "agi"),
    (r"\bIntellect (?:is )?increased by " + _N, "int"),
    (r"\bSpirit (?:is )?increased by " + _N, "spi"),
    # one stat by a percentage: "Spirit increased by 15%." (Dark Inspiration) -> spi_pct
    *((rf"\b{word} (?:is )?increased by (\d+)%", key + "_pct")
      for word, key in (("Stamina", "sta"), ("Strength", "str"), ("Agility", "agi"), ("Intellect", "int"),
                        ("Spirit", "spi"))),
    (r"\b[Aa]ll (?:attributes|stats) (?:are )?increased by " + _N, "all_stats"),
    (r"\b(?:[Ii]ncreases (?:all )?stats|[Aa]ll stats increased) by (\d+)%", "stat_mult_pct"),
    (r"\b[Aa]rmor (?:is )?increased by " + _N, "armor"),
    (r"\bIncreases (?:the target's |your )?[Aa]rmor by " + _N, "armor"),
    (r"\bRestores (\d+) [Mm]ana every 5 sec", "mp5"),
    (r"\b(\d+) mana regen every 5 seconds", "mp5"),
    (r"\b[Hh]it ?points by " + _N, "hp"),
    (r"(?<![Rr]anged )\b(?:[Mm]elee )?[Aa]ttack [Pp]ower (?:is )?increased by " + _N, "ap"),
    (r"\b[Ss]pell (?:damage|power) (?:is )?increased by (?:up to )?" + _N, "sp"),
    (r"\b[Cc]ritical strike chance with all spells and attacks (?:is )?increased by (\d+(?:\.\d+)?)%", "crit_pct"),
    # Rallying Cry of the Dragonslayer on Forever: "Increases critical chance of all spells and attacks by 10%,
    # increases Attack Power by 140, and increases spell damage and healing by up to 80."
    (r"\b[Ii]ncreases critical (?:strike )?chance (?:of|with) all spells and attacks by (\d+(?:\.\d+)?)%", "crit_pct"),
    (r"\b[Ii]ncreases spell damage and healing by (?:up to )?" + _N, "sp"),
    (r"\b(\d+)% haste", "haste_pct"),
    (r"\ball resistances (?:are )?increased by " + _N, "resist"),
    # one school: resist_fire, resist_shadow, ... ("resist" alone is all of them)
    *((rf"\b{sch} resistance (?:is )?increased by " + _N, "resist_" + sch.lower())
      for sch in ("Shadow", "Fire", "Frost", "Nature", "Arcane")),
    (r"\b[Ii]ncreases (?:the target's |your |their )?(?:melee )?[Aa]ttack [Pp]ower by " + _N, "ap"),
    (r"\b[Rr]anged [Aa]ttack [Pp]ower (?:is )?increased by " + _N, None),
    (r"\bIncreases (?:the target's |your |their )?[Rr]anged [Aa]ttack [Pp]ower by " + _N, None),
    *((rf"\bIncreases {sch} [Rr]esistance by " + _N, "resist_" + sch.lower())
      for sch in ("Shadow", "Fire", "Frost", "Nature", "Arcane")),
    # a paladin aura's own description: "Gives 30 additional Fire resistance to all party members ..."
    *((r"\bGives " + _N + rf" additional {sch} resistance\b", "resist_" + sch.lower())
      for sch in ("Shadow", "Fire", "Frost", "Nature", "Arcane")),
    (r"\bGives " + _N + r" additional armor\b", "armor"),
    (r"\b[Cc]hance for a melee, ranged,? or spell critical(?: strike)? by (\d+(?:\.\d+)?)%", "crit_pct"),
    (r"\b[Cc]hance to hit (?:with all spells and attacks )?by (\d+(?:\.\d+)?)%", "hit_pct"),
]
MANA_TICK = re.compile(r"Gain (\d+) mana every (\d+(?:\.\d+)?) seconds")
STAT_WORDS = {"stamina": "sta", "strength": "str", "agility": "agi", "intellect": "int", "spirit": "spi",
              "armor": "armor", "all attributes": "all_stats", "all stats": "all_stats", "all resistances": "resist"}
_STAT = r"(?:" + "|".join(STAT_WORDS) + r")"
_STAT_LIST = rf"({_STAT}(?:(?:,? and |, )" + _STAT + r")+)"
# "Stamina and Spirit increased by 12", "Strength, Agility and Stamina are increased by 5",
# "Increases Stamina and Spirit by 12"
MULTI_STAT = (
    re.compile(r"\bIncreases (?:your |their |the target's )?" + _STAT_LIST + r" by " + _N, re.I),
    re.compile(r"\b" + _STAT_LIST + r" (?:are |is )?increased by " + _N, re.I),
)
# the tail of "Increases Stamina by 12 and Spirit by 12", "Increases armor by 285, all attributes by 8 and ..."
AND_STAT = re.compile(r"(?:,? and |, )(?:(?:their|your) )?(" + _STAT + r") by " + _N, re.I)
NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
DURATION = re.compile(r"\d+(?:\.\d+)? ?(?:sec|min|hour|hr|day)", re.I)


def parse_effects(text, spans=None):
    """Stat effects named in a buff's text. Collect spans for understood effects when requested."""
    eff: dict[str, float] = {}
    text = text or ""
    conflicts, ends = set(), set()
    candidates = []

    def take(m, key, v):
        if spans is not None:
            candidates.append((key, m.span()))
        if key in conflicts:
            return
        if key is not None:
            if key in eff and eff[key] != v:
                conflicts.add(key)
                del eff[key]
                return
            eff[key] = v
        ends.add(m.end())

    for m in MANA_TICK.finditer(text):
        if float(m.group(2)) > 0:
            take(m, "mana_per_s", int(m.group(1)) / float(m.group(2)))
    for pat in MULTI_STAT:
        for m in pat.finditer(text):
            for w in re.split(r",? and |, ", m.group(1).lower()):
                take(m, STAT_WORDS[w], int(m.group(2)))
    for pattern, key in EFFECT_PATTERNS:
        for m in re.finditer(pattern, text):
            v = float(m.group(1))
            take(m, key, int(v) if v.is_integer() else v)
    for m in AND_STAT.finditer(text):
        if m.start() in ends:
            take(m, STAT_WORDS[m.group(1).lower()], int(m.group(2)))
    if "stat_mult_pct" in eff:
        eff["stat_mult"] = round(1 + eff.pop("stat_mult_pct") / 100, 4)
    if spans is not None:
        spans.extend(span for key, span in candidates if key not in conflicts)
    return eff


def unread_numbers(text):
    """Numbers in a buff's text that no pattern read (durations aside): a text the export only half understands."""
    spans: list[tuple[int, int]] = []
    parse_effects(text, spans)
    out = []
    for m in NUMBER.finditer(text or ""):
        if any(a <= m.start() and m.end() <= b for a, b in spans) or DURATION.match(text, m.start()):
            continue
        out.append(m.group(0))
    return out


def camp_parts(text):
    """'Name: effect' parts of the Camp Benefits tooltip."""
    parts = []
    for seg in re.split(r"(?:\\r\\n|\r\n|\n|\\n)+", text or ""):
        seg = seg.strip()
        m = re.match(r"^([A-Z][A-Za-z' ]+): (.+)$", seg)
        if m:
            parts.append((m.group(1).strip(), m.group(2)))
    return parts


def aura_text(aura, buff_info):
    """Description of an aura from its tooltip or buff_info, without spell ID and time-left lines."""
    info = buff_info.get(aura.get("spell_id")) or buff_info.get(str(aura.get("spell_id"))) or {}
    lines = lines_of(aura)[1:] or lines_of(info)[1:]
    lines = [ln for ln in lines if not re.match(r"^(Spell ID: \d+|.*remaining$)", ln)]
    return " ".join(lines) or aura.get("desc") or info.get("desc") or ""


class UnknownBuffs(Stop):
    """Stop that lists active buffs missing from the buff table or whose text the export can't fully read."""
    def __init__(self, items, known=()):
        self.items, self.known = items, list(known)        # the snapshot's other auras, classified
        rows = []
        for u in items:
            what = f"spell {u['spell_id']}" if u.get("spell_id") is not None else "weapon enchant"
            rows.append(f"  - {what} {u['name']}{(' ' + u['rank']) if u.get('rank') else ''}"
                        f" (from {u.get('source')}): {u['why']}\n      text: {u['text'][:200]!r}\n"
                        f"      the text reads as: {u['parsed'] or 'nothing'}")
        super().__init__("active buffs that aren't in constants.yaml's buff table (buffs:, or weapon_buffs: for "
                         "oils and stones), or whose text the export can't fully read; add them (kind and effects) "
                         "and rerun:\n" + "\n".join(rows))


def _camp_problem(want, got, ptxt):
    """Describe the parts of a camp tooltip that disagree with the saved effect list."""
    missing = [k for k in want if k not in got]
    extra = [k for k in got if k not in want]
    left = unread_numbers(ptxt)
    if missing or extra or left:
        why = "; ".join(x for x in (f"couldn't read {missing} from the text" if missing else "",
                                    f"the text also names {extra}, which camp: doesn't list" if extra else "",
                                    f"numbers {left} in the text weren't read" if left else "") if x)
        return why
    return None


def _camp_effects(a, text, rec, camp_tab, unknown):
    """classify_auras for Camp Benefits: each part's effects from its text, checked against constants.yaml camp:."""
    sid, name = a.get("spell_id"), a.get("name")
    tot: collections.Counter[str] = collections.Counter()
    parts = camp_parts(text)
    for part, ptxt in parts:
        if part.lower().startswith("gained the following"):
            continue
        want = camp_tab.get(part)
        got = parse_effects(ptxt)
        if want is None:
            unknown.append(dict(spell_id=sid, name=f"{name}: {part}", rank=None, source=a.get("source"),
                                text=ptxt, parsed=got, why="camp part not in constants.yaml camp:"))
            continue
        why = _camp_problem(want, got, ptxt)
        if why:
            unknown.append(dict(spell_id=sid, name=f"{name}: {part}", rank=None, source=a.get("source"),
                                text=ptxt, parsed=got, why=why))
            continue
        for k in want:
            if k == "stat_mult":
                tot[k] = tot.get(k, 1.0) * got[k] if k in tot else got[k]
            else:
                tot[k] += got[k]
        rec["parts"].append(dict(name=part, effects={k: got[k] for k in want}))
    if not rec["parts"]:
        unknown.append(dict(spell_id=sid, name=name, rank=None, source=a.get("source"), text=text,
                            parsed={}, why="Camp Benefits without readable parts"))
    rec["effects"], rec["value_source"] = dict(tot), "tooltip"


def _table_effects(a, ent, text, rec):
    """classify_auras for a buff with constants.yaml values: scaled by stacks, with the tooltip's number where it
    states one."""
    eff = dict(ent.get("effects") or {})
    if ent.get("per_stack"):
        # The aura tooltip shows the total bonus. Only table values are per stack.
        stacks = a.get("stacks")
        if type(stacks) not in (int, float) or not stacks > 0:
            stacks = 1
        eff = {k: v * stacks for k, v in eff.items()}
        rec["notes"].append(f"{stacks:g} stack{'s' if stacks != 1 else ''}")
    got = parse_effects(text)
    used = False
    for k in list(eff):
        if k in got:
            if abs(got[k] - eff[k]) > 1e-9:
                rec["notes"].append(f"tooltip {k} {got[k]} differs from the table's {eff[k]}: using the tooltip")
            eff[k] = got[k]
            used = True
    if used:
        rec["value_source"] = "tooltip"
    rec["effects"] = eff


def _weapon_buffs(snap, consts, known, unknown):
    """classify_auras for weapon oils and stones."""
    # Oils and stones on the weapons: the tooltip line names them; their values come from constants.yaml.
    wtab = consts.get("weapon_buffs") or {}
    for it in as_list(snap.get("equipped")):
        if not isinstance(it, dict):
            continue
        for ln in as_list(it.get("tooltip")):
            if not (isinstance(ln, dict) and ln.get("v_left") and isinstance(ln.get("l"), str)):
                continue
            ent, where = wtab.get(ln["l"]), f"{it.get('name')} (slot {it.get('slot')})"
            if ent is None:
                unknown.append(dict(spell_id=None, name=ln["l"], rank=None, source=where,
                                    text=f"{ln['l']} {ln['v_left']}",
                                    parsed={}, why="an oil or stone on the weapon that isn't in "
                                    "constants.yaml's weapon_buffs"))
                continue
            known.append(dict(spell_id=None, name=ln["l"], rank=None, kind=ent.get("kind", "consumable"), mine=True,
                              source=where, effects=dict(ent.get("effects") or {}), value_source="constants.yaml",
                              notes=[f"{ln['v_left']} left"] + ([ent["note"]] if ent.get("note") else []), parts=[]))


def _aura_record(a, ent, sid, name):
    kind = ent.get("kind")
    if kind == "class_buff":
        kind = "self" if a.get("mine") else "group"
    rec = dict(spell_id=sid, name=name, rank=a.get("rank"), kind=kind, mine=a.get("mine"), source=a.get("source"),
               effects={}, value_source="constants.yaml", notes=[], parts=[])
    return rec


def _unknown_aura(a, table, name, sid, text, unknown):
    same = [k for k, e in table.items() if e.get("name") == name]
    unknown.append(dict(spell_id=sid, name=name, rank=a.get("rank"), source=a.get("source"), text=text,
                        parsed=parse_effects(text),
                        why=(f"this rank isn't in the table (have spell IDs {same})"
                             if same else "not in the table")))


def classify_auras(snap, consts, buff_info):
    """Every helpful aura on the snapshot with its kind and effects; raises UnknownBuffs listing unknown ones."""
    table = consts.get("buffs") or {}
    by_name = {}
    for kind, names in (consts.get("buffs_by_name") or {}).items():
        for n in names:
            by_name[n] = kind
    camp_tab = consts.get("camp") or {}
    known = []
    unknown: list[dict] = []
    for a in as_list(snap.get("auras")):
        if not isinstance(a, dict) or (a.get("filter") or "HELPFUL") != "HELPFUL":
            continue
        sid, name = a.get("spell_id"), a.get("name")
        text = aura_text(a, buff_info)
        ent = table.get(sid)
        if ent is None and by_name.get(name) == "consumable":
            # every food has a Well Fed of its own spell ID: the name is matched and the stats come from its text
            ent = dict(kind="consumable", effects="tooltip")
        if ent is None and name in by_name:
            known.append(_named_aura(a, by_name[name], text))
            continue
        if ent is None:
            _unknown_aura(a, table, name, sid, text, unknown)
            continue
        rec = _aura_record(a, ent, sid, name)
        eff = ent.get("effects")
        if eff == "camp":
            _camp_effects(a, text, rec, camp_tab, unknown)
        elif eff == "tooltip":
            if not _tooltip_effects(a, text, rec, unknown):
                continue
        else:
            _table_effects(a, ent, text, rec)
        known.append(rec)
    _weapon_buffs(snap, consts, known, unknown)
    if unknown:
        raise UnknownBuffs(unknown, known)
    return known


def _named_aura(a, kind, text):
    """The record of an aura matched by name in buffs_by_name: your own paladin aura keeps the stats its text names
    (the aura values take it off); another paladin's aura is a group buff with whatever stats its text names."""
    notes = []
    eff, vs = {}, None
    if kind == "self" and a.get("mine") and a.get("name").endswith(" Aura"):
        eff = parse_effects(text)
        vs = "tooltip" if eff else None
    elif kind == "self" and not a.get("mine"):
        kind, eff = "group", parse_effects(text)
        vs = "tooltip" if eff else None
        notes.append(f"cast by {a.get('source') or 'someone else'}, not you")
        left = unread_numbers(text)
        if left:
            notes.append(f"numbers {left} in its text aren't stats the model uses")
    return dict(spell_id=a.get("spell_id"), name=a.get("name"), rank=a.get("rank"), kind=kind, mine=a.get("mine"),
                source=a.get("source"), effects=eff, value_source=vs, notes=notes, parts=[])


def _tooltip_effects(a, text, rec, unknown):
    """Read rec's effects from the aura's tooltip; when it names none or leaves numbers unread, add the aura to
    unknown and return False."""
    got, left = parse_effects(text), unread_numbers(text)
    if not got or left:
        why = ("its values are read from the tooltip, and it has none the export can read" if not got else
               f"its values are read from the tooltip, and the numbers {left} in it weren't read")
        unknown.append(dict(spell_id=a.get("spell_id"), name=a.get("name"), rank=a.get("rank"),
                            source=a.get("source"), text=text, parsed=got, why=why))
        return False
    rec["effects"], rec["value_source"] = got, "tooltip"
    return True


def buff_sum(auras, key):
    return sum(b["effects"].get(key, 0) for b in auras)


def stat_mult(auras, stat=None):
    """Product of the stat_mult effects of auras; with stat (sta str agi int spi), also that stat's own percent
    buffs (spi_pct 15 -> x1.15)."""
    m = 1.0
    for b in auras:
        m *= b["effects"].get("stat_mult", 1.0)
        if stat:
            m *= 1 + b["effects"].get(stat + "_pct", 0) / 100
    return m
