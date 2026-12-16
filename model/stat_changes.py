"""Convert gear stats to changes in the character sheet for paired comparisons."""

# Magic schools that resistance on gear reduces, with the model's stat names. FIGHT['MAG_<S>'] is the school's share
# of the non-swing damage you take (the `mag` term); CHAR['RES_<S>'] your resistance to it as recorded.
RES_SCHOOLS = ('FIRE', 'NATURE', 'FROST', 'SHADOW', 'ARCANE')
RES_STAT = {s: s.capitalize() + ' resistance' for s in RES_SCHOOLS}
RES_BY_STAT = {v: k for k, v in RES_STAT.items()}


def stat_steps(c, f, t, a):
    """Sheet change per item point and finite difference step used by both models."""
    kings, SS = a['KINGS'], t['SHIELD_SPEC']
    return {
        'Stamina': ({'HP': a['HP_PER_STA'] * kings}, 10),
        'Defense': ({'DEF': 1}, 5),
        'Armor': ({'ARMOR': t['TOUGHNESS']}, 100),
        'Spell power': ({'SP': 1}, 10),
        'Attack power': ({'AP': 1}, 20),
        'Strength': ({'AP': a['AP_PER_STR'] * kings, 'BV': kings / a['STR_PER_BV']}, 10),
        'Agility': ({'ARMOR': a['ARMOR_PER_AGI'] * kings, 'DODGE': kings / a['AGI_PER_DODGE'],
                     'CRIT': kings / a['AGI_PER_CRIT']}, 10),
        'Hit (1%)': ({'HIT': 1}, 1),
        'Expertise (1%)': ({'EXP': 1}, 1),
        'Crit (1%)': ({'CRIT': 1, 'SCRIT': 1} if c.get('HOLY_CRIT') is not None else {'CRIT': 1}, 1),
        'Dodge (1%)': ({'DODGE': 1}, 1),
        'Parry (1%)': ({'PARRY': 1}, 1),
        'Block (1%)': ({'BLOCK': 1}, 1),
        'Block value': ({'BV': SS}, 10),  # any "+X block value (of your shield)" item, x1.3 from Shield Specialization
        'Intellect': ({'INT': kings, 'MANA': a['MANA_PER_INT'] * kings}, 10),
        'Spirit': ({'SPI': kings}, 10),  # regen only outside the five-second rule (OUT5_FRAC of pull time)
        'MP5': ({'MP5': 1}, 5),
        'Spell crit (1%)': ({'SCRIT': 1}, 1),          # spell-only crit, e.g. "+1% crit with spells"
        # a resistance gets a weight only where its school hits you (a swap can still carry any of them)
        **{RES_STAT[sch]: ({'RES_' + sch: 1}, 10) for sch in RES_SCHOOLS
           if f.get('MAG_' + sch) or sch in f.get('swing_mix', {}).get('damage', {})},
    }
