"""Apply talent changes to an event setup relative to the ranks already on its sheet."""
from dataclasses import replace
import re

from model import pull_sim as ps
from model.pull_healer import sized_for
from pipeline import talent_tree as tt

HOJ = "Improved Hammer of Justice"
GCD = 1.5  # base global cooldown in seconds from the saved spellbook
# Vindication: about 11% of damaging melee attacks applied it, about 1 in 10 resisted (a Wowhead /forever comment on
# spell 9452, 34 fights; unmeasured in Chris's logs); 30 s.
VINDICATION_CHANCE, VINDICATION_SECONDS = 0.10, 30.0
# Seal of Command: 65 mana at rank 1 (Wowhead /forever spell 20375), scaled to the level-51 rank by its Judgement
# (85 to 90 at 51 against 69 to 73 at rank 1); Judgement range from the snapshot's tooltip.
COMMAND_COST, COMMAND_JUDGEMENT = 80.0, (85.0, 90.0)
# Holy Shock and Repentance: Wowhead /forever spells 20473 (225 mana, 10 s) and 20066 (60 mana, 60 s, 6 s).
HOLY_SHOCK_COST, HOLY_SHOCK_COOLDOWN = 225.0, 10.0
# Additional talents offered to the cumulative search with full=True.
FULL_TREE = ("Vengeance", "Eye for an Eye", "Spiritual Focus", "Reverence", "Consecrated Ground", "Healing Light",
             "Champion of the Light", "Purifying Power", "Seal of Command", "Holy Shock", "Repentance",
             "Divine Precision")
REPENTANCE_COST, REPENTANCE_COOLDOWN, REPENTANCE_SECONDS = 60.0, 60.0, 6.0
SEALS = ("SOF_BASE", "C_SOF", "JOF_BASE", "C_JOF")


def number(text, pattern, default):
    m = re.search(pattern, text or "")
    return float(m[1]) if m else default


def sheet_char(ctx, char, ranks):
    """A copy of a character sheet (the model's CHAR keys) with these ranks' sheet effects, against the saved
    ranks'."""
    r0, per, a = ctx.saved, ctx.per, ctx.assumptions
    c = dict(char)

    def gain(name, i=0):
        return per[name][i] * (ranks[name] - r0[name]) if name in per else 0.0

    crit = gain("Conviction")
    c["CRIT"] += crit
    if c.get("HOLY_CRIT") is not None:
        c["HOLY_CRIT"] += crit
    if "Toughness" in per:
        t = per["Toughness"][0] / 100
        items = tt.item_armor(ctx.base)
        if items:
            c["ARMOR"] += t * (ranks["Toughness"] - r0["Toughness"]) * items
        else:
            c["ARMOR"] *= (1 + t * ranks["Toughness"]) / (1 + t * r0["Toughness"])
    defense = gain("Anticipation")
    c["DEF"] += defense
    for k in ("DODGE", "PARRY", "BLOCK"):
        c[k] += 0.04 * defense
    c["PARRY"] += gain("Deflection")
    if "Divine Strength" in per:
        s = per["Divine Strength"][0] / 100
        more = c["STR"] * ((1 + s * ranks["Divine Strength"]) / (1 + s * r0["Divine Strength"]) - 1)
        ap = a["AP_PER_STR"] * more
        c["STR"] += more
        c["AP"] += ap
        # 14 attack power is 1 damage per second of the weapon, at its own swing time (SPEED has haste in it)
        swing = c.get("W_SPEED") or c["SPEED"]
        c["W_MIN"] += ap / 14 * swing
        c["W_MAX"] += ap / 14 * swing
    if "Divine Intellect" in per:
        s = per["Divine Intellect"][0] / 100
        more = c["INT"] * ((1 + s * ranks["Divine Intellect"]) / (1 + s * r0["Divine Intellect"]) - 1)
        c["INT"] += more
        c["MANA"] += a["MANA_PER_INT"] * more
        if c.get("HOLY_CRIT") is not None:
            c["HOLY_CRIT"] += more / a["INT_PER_SPELL_CRIT"]
    return c


def insert_after(order, name, anchors):
    """The order with name put in after the first of the anchors it has, or first."""
    for anchor in anchors:
        if anchor in order:
            at = order.index(anchor) + 1
            return order[:at] + (name,) + order[at:]
    return (name,) + order


def shifted(table, melee, spell, crit=0.0):
    """A hit table function with your misses lowered: melee off every miss (sheet hit), spell off the Holy
    spells' (Judgement, Consecration, Holy Shield, Retribution Aura). crit is added to Judgement's chance, which the
    table holds. The others read the sheet's crit."""
    rows: dict[float, dict[str, float]] = {}

    def out(level):
        row = rows.get(level)
        if row is None:
            row = dict(table(level))
            row["own_miss"] = max(0.0, row["own_miss"] - melee)
            for key in ("judge_miss", "cons_miss", "hsh_miss", "ret_miss"):
                row[key] = max(0.0, row[key] - melee - spell)
            if crit:
                row["judge_crit"] = max(0.0, row["judge_crit"] + crit)
            rows[level] = row
        return row
    return out


def _spell_costs(spells, cost, ground):
    """Apply the two talent discounts to the spells on this build's copy of the sheet."""
    for name, s in spells.items():
        # Benediction covers instant spells. Holy Conduit's saved rank text names four spells.
        factor = cost if not s.cast_time and s.heal is None else 1.
        if (s.family or name) in (ps.GROUND, ps.HOLY_WRATH, ps.EXORCISM, ps.HAMMER):
            factor *= ground
        spells[name] = replace(s, cost=s.cost * factor)


class _Ranks:
    """A build's talent ranks against the saved ones, for the talents the tree has."""

    def __init__(self, ctx, ranks):
        self.saved, self.nodes, self.ranks = ctx.saved, ctx.nodes, ranks

    def rank(self, name):
        return self.ranks.get(name, 0) if name in self.nodes else 0

    def moved(self, name):
        return name in self.nodes and self.rank(name) != self.saved.get(name, 0)

    def share(self, name):          # rank over the saved rank, for a saved talent whose effect scales with rank
        return self.rank(name) / self.saved[name] if self.saved.get(name) else float(self.rank(name) > 0)


class TalentEffects:
    """Relative talent changes on recorded and described fights."""

    def __init__(self, ctx, spread=False):
        self.ctx, self.spread = ctx, spread
        strike = ctx.nodes.get("Shieldsworn")
        self.sworn_seconds = number(strike and strike["text"], r"cooldown of your Holy Strike ability by (\d+) sec",
                                    4.0)

    def changed(self, ranks):
        r0 = self.ctx.saved
        return {n: ranks[n] - r0[n] for n in ranks if ranks[n] != r0.get(n, 0)}

    def build_case(self, sheet, enc, ranks, stamina=0.0):
        """(sheet, encounter) for one pull with the ranks' effects, against the saved ranks'. The healer's heals keep
        the size they have on the given sheet."""
        enc = replace(enc, healer=sized_for(enc.healer, sheet.char["HP"]))
        ctx, per, r0 = self.ctx, self.ctx.per, self.ctx.saved
        diff = self.changed(ranks)
        char = sheet_char(ctx, sheet.char, ranks) if diff else dict(sheet.char)
        if stamina:
            char["HP"] += stamina
        values, talents, spells = dict(sheet.values), dict(sheet.talents), dict(sheet.spells)
        fields = {}

        def scaled(name, i=0):      # (1 + per-rank percent x rank) over the saved rank's
            s = per[name][i] / 100
            return (1 + s * ranks[name]) / (1 + s * r0[name])

        def cut(name, i=0):         # (1 - per-rank percent x rank) over the saved rank's
            s = per[name][i] / 100
            return (1 - s * ranks[name]) / (1 - s * r0[name])

        if "Iron Creed" in diff:
            talents["HSTRIKE_THREAT"] = talents["HSTRIKE_THREAT"] * scaled("Iron Creed")
            fields["iron_creed"] = per["Iron Creed"][1] / 100 * ranks["Iron Creed"]
        if "Sacred Arbiter" in diff:
            fields["strike_damage"] = sheet.strike_damage * scaled("Sacred Arbiter")
        if "Improved Seals" in diff:
            for key in SEALS:
                values[key] = values[key] * scaled("Improved Seals")
        if "Shieldsworn" in diff and ps.STRIKE in spells:
            fields["shieldsworn"] = bool(ranks["Shieldsworn"])
            s = spells[ps.STRIKE]
            change = self.sworn_seconds * diff["Shieldsworn"]
            spells[ps.STRIKE] = replace(s, cooldown=max(s.gcd, s.cooldown - change))
        if "Sanctified Judgement" in diff:
            # Forever spell 1311074 gives 33%, 66%, 100% and 20%, 40%, 60% of the judged seal cost.
            r = ranks["Sanctified Judgement"]
            fields["judgement_return"] = ((0., .33, .66, 1.)[r], min(1.0, per["Sanctified Judgement"][0] * r / 100))
        if HOJ in diff and ps.JUSTICE in spells:
            s = spells[ps.JUSTICE]
            spells[ps.JUSTICE] = replace(s, cooldown=max(0.0, s.cooldown - diff[HOJ] * self.rank_value(
                HOJ, r"by (\d+) sec", 5.0)))
        cost = cut("Benediction") if "Benediction" in diff else 1.0
        ground = cut("Holy Conduit") if "Holy Conduit" in diff else 1.0
        if cost != 1.0 or ground != 1.0:
            _spell_costs(spells, cost, ground)
        if "Improved Judgement" in diff and ps.JUDGE in spells:
            s = spells[ps.JUDGE]
            spells[ps.JUDGE] = replace(s,
                                       cooldown=s.cooldown - per["Improved Judgement"][0] * diff["Improved Judgement"])
        talents, values, spells, fields, char, enc = self.full_tree(sheet, enc, ranks, talents, values, spells, fields,
                                                                   char)
        sheet = replace(sheet, char=char, values=values, talents=talents, spells=spells, **fields)
        return sheet, enc

    def rank_value(self, name, pattern, default):
        """A talent's number per rank from its rank text (the saved rank's text, or rank 1's at rank 0)."""
        node = self.ctx.nodes.get(name)
        if node is None:
            return default
        return number(node["text"], pattern, default * max(1, node["rank"])) / max(1, node["rank"])

    def full_tree(self, sheet, enc, ranks, talents, values, spells, fields, char):
        """Additional changes relative to the saved ranks, including Protection talents a
        build leaves out and the Holy and Retribution talents the saved build lacks."""
        tree = _Ranks(self.ctx, ranks)
        self._protection_changes(tree, sheet, talents, values, spells, fields)
        self._shared_talents(tree, sheet, spells, fields, char)
        enc = self._holy_and_retribution(tree, enc, spells, fields, char)
        return talents, values, spells, fields, char, enc

    def _protection_changes(self, tree, sheet, talents, values, spells, fields):
        """Protection talents whose rank differs from the saved build, and the spells of those left out."""
        if tree.moved("Redoubt"):
            # Its proc chance scales with rank (10% at 5/5); the block bonus scaled instead keeps the mean block.
            talents["REDOUBT"] = talents["REDOUBT"] * tree.share("Redoubt")
        if tree.moved("Reckoning"):
            talents["RECK_BLOCK"] = talents["RECK_BLOCK"] * tree.share("Reckoning")
            talents["RECK_CRIT"] = talents["RECK_CRIT"] * tree.share("Reckoning")
        if tree.moved("Improved Righteous Fury"):
            talents["IMP_RF"] = self.rank_value("Improved Righteous Fury", r"reduced by (\d+)%", 4.0) / 100 \
                * tree.rank("Improved Righteous Fury")
        if tree.moved("Shield Specialization"):
            per = self.rank_value("Shield Specialization", r"absorbed by your shield by (\d+)%", 15.0) / 100
            talents["SHIELD_SPEC"] = 1 + per * tree.rank("Shield Specialization")
            values["SS_REFUND"] = values["SS_REFUND"] * tree.share("Shield Specialization")
        if tree.moved("Sacred Duty"):
            back = tree.saved.get("Sacred Duty", 0) - tree.rank("Sacred Duty")
            cd = self.rank_value("Sacred Duty", r"spells by (\d+) sec", 30.0)
            forb = self.rank_value("Sacred Duty", r"Forbearance by (\d+) sec", 5.0)
            for name in (ps.BULWARK, "Divine Shield", "Divine Protection"):
                if name in spells:
                    spells[name] = replace(spells[name], cooldown=spells[name].cooldown + cd * back)
            fields["forbearance_seconds"] = sheet.forbearance_seconds + forb * back
        for name, spell in (("Templar's Bulwark", ps.BULWARK), ("Holy Shield", ps.SHIELD),
                            ("Swift Judgement", ps.SWIFT)):
            if name in tree.nodes and not tree.rank(name):
                spells.pop(spell, None)
        if "Holy Shield" in tree.nodes and not tree.rank("Holy Shield"):
            talents["HOLY_SHIELD"] = False

    def _shared_talents(self, tree, sheet, spells, fields, char):
        """Hit, procs and mana talents any build may take."""
        melee = spell = 0.0
        if tree.moved("Precision"):
            melee = self.rank_value("Precision", r"hit by (\d+)%", 1.0) \
                * (tree.rank("Precision") - tree.saved["Precision"])
            char["HIT"] = char["HIT"] + melee
        if tree.rank("Divine Precision"):
            spell = self.rank_value("Divine Precision", r"Holy spells by (\d+)%", 2.0) * tree.rank("Divine Precision")
        crit = char["CRIT"] - sheet.char["CRIT"]
        if melee or spell or crit:
            fields["table"] = shifted(sheet.table, melee / 100, spell / 100, crit / 100)
        if tree.rank("Vindication"):
            fields["vindication"] = (VINDICATION_CHANCE, self.rank_value("Vindication", r"Power by (\d+)", 58.0)
                                     * tree.rank("Vindication"), VINDICATION_SECONDS, self.spread)
        if tree.rank("Vengeance"):
            fields["vengeance"] = (self.rank_value("Vengeance", r"dealt by (\d+)%", 1.0) / 100 * tree.rank("Vengeance"),
                                   5, 30.0)
        if tree.rank("Eye for an Eye"):
            fields["crit_reflect"] = self.rank_value("Eye for an Eye", r"cause (\d+)%", 5.0) / 100 \
                * tree.rank("Eye for an Eye")
        if tree.rank("Spiritual Focus"):
            fields["focus_chance"] = self.rank_value("Spiritual Focus", r"a (\d+)% chance", 14.0) / 100 \
                * tree.rank("Spiritual Focus")
        if tree.rank("Reverence"):
            fields["casting_regen"] = self.rank_value("Reverence", r"Allows (\d+)%", 15.0) / 100 \
                * tree.rank("Reverence")
        if tree.rank("Consecrated Ground"):
            fields["ground_bonus"] = self.rank_value("Consecrated Ground", r"(\d+)% increased", 5.0) / 100 \
                * tree.rank("Consecrated Ground")

    def _holy_and_retribution(self, tree, enc, spells, fields, char):
        """Holy and Retribution talents the saved build lacks; returns enc, with creature types for Repentance."""
        nodes = self.ctx.nodes
        # The spells added here are instant, and their constants are the costs before Benediction.
        instant = 1 - self.rank_value("Benediction", r"by (\d+)%", 2.0) / 100 * tree.rank("Benediction")
        if tree.rank("Healing Light"):
            more = 1 + self.rank_value("Healing Light", r"by (\d+)%", 4.0) / 100 * tree.rank("Healing Light")
            for name in (ps.HOLY_LIGHT, ps.FLASH):
                if name in spells and spells[name].heal:
                    lo, hi = spells[name].heal
                    spells[name] = replace(spells[name], heal=(lo * more, hi * more))
        if tree.rank("Champion of the Light"):
            r = tree.rank("Champion of the Light")
            char["SP"] = char["SP"] + self.rank_value("Champion of the Light", r"(\d+)% of your Intellect", 12.0) \
                / 100 * r * char["INT"]
            if ps.HAMMER in spells:
                cut = self.rank_value("Champion of the Light", r"Hammer of Wrath by ([\d.]+) sec", 0.2) * r
                spells[ps.HAMMER] = replace(spells[ps.HAMMER], cast_time=max(0.0, spells[ps.HAMMER].cast_time - cut))
        if tree.rank("Purifying Power"):
            cut = self.rank_value("Purifying Power", r"Holy Wrath spells by (\d+)%",
                                  17.0) / 100 * tree.rank("Purifying Power")
            for name in (ps.EXORCISM, ps.HOLY_WRATH):
                if name in spells:
                    spells[name] = replace(spells[name], cooldown=spells[name].cooldown * (1 - cut))
        if tree.rank("Seal of Command"):
            spells[ps.COMMAND] = ps.Spell(cost=COMMAND_COST * instant, gcd=GCD)
            seals = 1 + self.rank_value("Improved Seals", r"Seals and Judgements by (\d+)%", 3.0) / 100 \
                * tree.rank("Improved Seals")
            share = self.rank_value("Seal of Command", r"equal to (\d+)%", 70.0) / 100
            fields["command"] = (ps.COMMAND_PPM, *(seals * x for x in (share, *COMMAND_JUDGEMENT)))
        if tree.rank("Holy Shock"):
            low, high = (number(nodes["Holy Shock"]["text"], p, d) for p, d in ((r"causing (\d+) to", 161.0),
                                                                                (r"to (\d+) Holy damage", 172.0)))
            spells[ps.HOLY_SHOCK] = ps.Spell(cost=HOLY_SHOCK_COST * instant, cooldown=HOLY_SHOCK_COOLDOWN, gcd=GCD,
                                             holy_range=(low, high))
        if tree.rank("Repentance"):
            spells[ps.REPENTANCE] = ps.Spell(cost=REPENTANCE_COST * instant, cooldown=REPENTANCE_COOLDOWN, gcd=GCD,
                                             flee_seconds=REPENTANCE_SECONDS)
            # Upper bound: the pulls carry no creature types, so every enemy counts as a Humanoid.
            enc = replace(enc, mobs=tuple(m if m.creature_type else replace(m, creature_type="Humanoid")
                                          for m in enc.mobs))
        return enc

    def orders_for(self, b, spells):
        """The band's orders a build can play: the base orders without spells it lacks, then with Seal of Command
        in place of Seal of Fury, Holy Shock after Holy Shield and Repentance first where it has them."""
        out = []
        for order in b["orders"]:
            order = tuple(n for n in order if n in spells)
            if order not in out:
                out.append(order)
        if ps.COMMAND in spells:
            out += [tuple(ps.COMMAND if n == ps.FURY else n for n in o) for o in out if ps.FURY in o]
        if ps.HOLY_SHOCK in spells:
            out += [insert_after(o, ps.HOLY_SHOCK, (ps.SHIELD, ps.SWIFT, ps.JUDGE)) for o in out]
        if ps.REPENTANCE in spells:
            out += [(ps.REPENTANCE,) + o for o in out]
        return out
