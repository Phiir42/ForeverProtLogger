"""Read-only study: is scoring in Stamina the best internal unit? Changes nothing in the checkout.
python outcome.py STEP --repo SRC --inputs EXPORT --history H --out DIR --meas k0.json k1.json ... [--sv S --logs L.. --candidates C --runs 40 --pick 3 --fixture]
STEP table  : gear table from each measurement file (no simulation); three ways of averaging over encounters
STEP direct : paired simulation of whole swaps and sets against the summed stat values, same random streams
Seed set k adds k * 1_000_000_007 to every simulation seed, as planned-480/seeded.py does."""
import argparse, json, math, os, pickle, sys, time, statistics as st, collections
from dataclasses import replace
from pathlib import Path
ap = argparse.ArgumentParser(); ap.add_argument('step'); ap.add_argument('--repo', type=Path, required=True)
for n in ('inputs', 'history', 'out', 'sv', 'candidates'): ap.add_argument('--' + n, type=Path, required=n in ('inputs', 'history', 'out'))
ap.add_argument('--logs', nargs='+'); ap.add_argument('--meas', nargs='+', type=Path, default=[]); ap.add_argument('--runs', type=int, default=40)
ap.add_argument('--pick', type=int, default=3); ap.add_argument('--fixture', action='store_true'); ap.add_argument('--offsets', type=int, nargs='+')
OFF = 1_000_000_007

def setup(a):
    sys.path[:0] = [str(a.repo), str(a.repo / 'pipeline')]
    import yaml
    from model import model_modes, gear_sets, event_weights
    from pipeline import fpl_common, fpl_sv, score_tables, candidate_items, rotation_cumulative as rc, gear_trials as gt, fpl_build
    data = model_modes.load_inputs(a.inputs); consts = fpl_common.load_constants()
    if a.fixture: consts['character'] = {**consts['character'], 'name': 'Tank', 'guid': 'Player-0001-00000001', 'log_name': 'Tank-Realm-Normal-US'}
    db = fpl_sv.load_sv(a.sv or data.get('saved_variables') or consts['paths']['saved_variables'])
    sessions = rc.planning_sessions(a.history, consts['character']['guid'])
    spec = yaml.safe_load(a.candidates.read_text(encoding='utf-8')) if a.candidates else {}
    return dict(data=data, consts=consts, db=db, sessions=sessions, spec=spec, cands=candidate_items.records(spec) if spec.get('items') else [])

def seeded(k):
    from pipeline import sim_pool
    real = getattr(sim_pool, '_real_many', sim_pool.simulate_many); sim_pool._real_many = real
    sim_pool.simulate_many = (lambda trials: real((*t[:6], t[6] + k * OFF, *t[7:]) for t in trials)) if k else real

def tables(C, a, ev):
    """The build's table, with each profile's swaps, inputs and set plans kept."""
    from model import model_modes, gear_sets, encounter_scores
    from pipeline import score_tables, fpl_build, gear_plan
    model = fpl_build.load_model(); PRO = []; cur = {}
    ev0, rk0, sp0 = model_modes.evaluate_gear, gear_sets._rank_plans, score_tables._ProfileTables.score
    def ev_(m, data, d, pulls, **k):
        r = ev0(m, data, d, pulls, **k)
        if not k.get('options_only'): cur.update(rows=r['rows'], d=d, pulls=pulls, model=m)
        return r
    def rk_(m, data, inputs, pulls, inventory, worn):
        r = rk0(m, data, inputs, pulls, inventory, worn); cur.update(plans=r[0][0], pd=inputs, worn=worn, pdata=data); return r
    def sp_(self, label, *x):
        cur.clear(); out = sp0(self, label, *x); PRO.append(dict(cur, label=label)); return out
    model_modes.evaluate_gear, gear_sets._rank_plans, score_tables._ProfileTables.score = ev_, rk_, sp_
    try:
        blocks = {b: (model.block_response(**r['measured']), len(r['measured']['samples']), r['pulls']) for b, r in ev['blocks'].items()}; inv = {}
        cache = score_tables.build(C['data'], C['db'], C['consts'], a.logs, False, extra_bags=C['cands'], inventory=inv, sessions=C['sessions'], block_samples=blocks, event_weights=ev['weights'])
    finally: model_modes.evaluate_gear, gear_sets._rank_plans, score_tables._ProfileTables.score = ev0, rk0, sp0
    rows = gear_plan.plan_rows(cache, C['spec'], C['cands'], None, gear_plan.worn_set_slots(C['data']['items']['equipped'])) if C['cands'] else []
    return cache, rows, PRO, inv, blocks

PACKS = ('1 attacker', '2-4 attackers', '5+ attackers')
def band_of(label): return label if label in PACKS else 'Single boss'

def spearman(x, y):
    r = lambda v: {i: n for n, i in enumerate(sorted(range(len(v)), key=lambda i: v[i]))}
    a, b = r(x), r(y); n = len(x); return 1 - 6 * sum((a[i] - b[i]) ** 2 for i in range(n)) / (n * (n * n - 1))

def table(a, C):
    from pipeline import gear_plan as gp, live_encounters as le, gear_trials as gt, rotation_cumulative as rc, enemy_lifetimes as el
    MODES = ('mean', 'percent', 'cost'); R = []; COST = {}
    for n, f in enumerate(a.meas):
        ev = json.loads(f.read_text(encoding='utf-8'))['measurements']; W = ev['weights']
        if not COST:
            ch = gt.rt.Character(C['data'], C['db'], C['consts']); cum = ev['cumulative']; w = rc.weigh(C['sessions'], ch.char['LEVEL']); _, bands = le.orders(ch, C['sessions'], cum)
            for b in W:
                s, fi, ba = le.finite_setup(ch, w, b); c = bands[b]['choice']; cases = [(1., le.healed(el.dynamic_case(ba, fi, x))) for x in s['shapes']]
                m = le.measure(cases, (tuple(c['priority']), c['reserve']), cum['mana_value'], a.runs, 0); COST[b] = {k: m[k] for k in ('survival', 'healer_mana', 'lowest', 'group_taken', 'died', 'threat', 'value', 'dps', 'seconds', 'spend', 'taken')}
        t = time.time(); cache, rows, PRO, _, _ = tables(C, a, ev); P = cache['profiles']
        w = [p['enemy_history']['weight'] if p.get('enemy_history') else p['samples'] for p in P]; B = [band_of(p['label']) for p in P]
        D = [W[b]['stamina_log_cost'] * W[b]['scale'] if b in W else None for b in B]
        mult = dict(mean=[1.] * len(P), percent=D, cost=[W[b]['stamina_log_cost'] * COST[b]['survival'] if b in W else None for b in B])
        if n == 0: print('profiles', [(p['label'], round(x, 1), 'measured' if d else 'rate model') for p, x, d in zip(P, w, D)], 'build', round(time.time() - t), 's')
        print('seed set', n, 'one Stamina, % survival cost x danger scale', {b: (round(W[b]['stamina_log_cost'], 3), round(W[b]['scale'], 3)) for b in W}, flush=True)
        if any(d is None for d in D): print('  profiles without measurements are left out of the comparison'); 
        use = [i for i, d in enumerate(D) if d is not None]
        def agg(vals, mode):
            g = [(vals[i], w[i] * mult[mode][i]) for i in use if vals[i] is not None]
            return sum(v * x for v, x in g) / sum(x for _, x in g) if g else None
        if n == 0:
            for m in MODES:
                tot = sum(w[i] * mult[m][i] for i in use); print('  share of the average', m, {P[i]['label']: round(100 * w[i] * mult[m][i] / tot) for i in use})
        items = []
        for r in rows:
            e = cache['items'][next(k for k, x in cache['items'].items() if x['name'] == r['name'])]; mg = [(e['scores'].get(i + 1) or {}).get('margin') for i in range(len(P))]
            sv = [(e['scores'].get(i + 1) or {}).get('survival') for i in range(len(P))]
            items.append(dict(r, vals=r['by_profile'], agg={m: agg(r['by_profile'], m) for m in MODES}, mar={m: agg(mg, m) for m in MODES}, surv=sv))
        R.append(dict(items=items, w=w, labels=[p['label'] for p in P], cache_items={k: v for k, v in cache['items'].items()}, places=C['spec'].get('places') or [], level=cache['level'], D=D))
    def facts(run, m):
        it = [i for i in run['items'] if i['agg'][m] is not None]; f = {}
        for i in it:
            k = i['name'], i['place']; f['sign', k] = i['agg'][m] > 0; f['listed above 0.5', k] = i['agg'][m] > .5; mr = i['mar'][m] or 0
            f['beyond its margin', k] = 0 if abs(i['agg'][m]) <= mr else math.copysign(1, i['agg'][m])
        rr = [dict(i, score=i['agg'][m]) for i in it]
        by = collections.defaultdict(list)
        for r in rr:
            if not r['off_type']: by[r['slot']].append(r)
        for s, v in by.items(): f['best item in slot', s] = max(v, key=lambda r: r['score'])['name']
        steps = {(r['name'], r['place']) for r in gp.progression(rr)}
        for i in it: f['on the upgrade order', (i['name'], i['place'])] = (i['name'], i['place']) in steps
        ps = sorted(gp.place_summaries(rr, run['places'], run['level']), key=lambda p: -p['total'])
        for n, p in enumerate(ps): f['place rank', p['name']] = n + 1
        return f
    print('\ndecisions that differ (of n): current average against the other two, and the current average between seed sets')
    F = [{m: facts(r, m) for m in MODES} for r in R]; groups = sorted({k[0] for k in F[0]['mean']})
    for g in groups:
        ks = [k for k in F[0]['mean'] if k[0] == g]; d = lambda x, y: sum(x.get(k) != y.get(k) for k in ks)
        print(f"  {g} ({len(ks)}):", {m: [d(f['mean'], f[m]) for f in F] for m in MODES[1:]}, 'seed sets', {m: [d(F[i][m], F[j][m]) for i in range(len(F)) for j in range(i)] for m in MODES}, flush=True)
    for m in MODES[1:]: print('  rank correlation with the current average,', m, [round(spearman([i['agg']['mean'] for i in r['items']], [i['agg'][m] for i in r['items']]), 4) for r in R])
    keyed = [{(i['name'], i['place']): i for i in r['items']} for r in R]; common = [k for k in keyed[0] if all(k in q for q in keyed)]
    for m in MODES:
        sd = [st.stdev([q[k]['agg'][m] for q in keyed]) / max(st.fmean([q[k]['mar'][m] or 0 for q in keyed]), 1e-9) for k in common if len(keyed) > 1 and (keyed[0][k]['mar'][m] or 0) > .2]
        if sd: print('  spread between seed sets over margin,', m, 'median', round(st.median(sd), 3), 'rms', round(math.sqrt(st.fmean(x * x for x in sd)), 3))
    print('\nitems whose sign, 0.5 listing or slot winner differs from the current average in every seed set')
    for m in MODES[1:]:
        print(' ', m)
        for g in ('sign', 'listed above 0.5', 'best item in slot'):
            for k in [k for k in F[0]['mean'] if k[0] == g and all(k in f['mean'] and k in f[m] and f['mean'][k] != f[m][k] for f in F)]:
                if g == 'best item in slot': print('   ', k[1], 'now', [f['mean'][k] for f in F], '->', [f[m][k] for f in F]); continue
                q = [x[k[1]] for x in keyed]; print('   ', g, k[1], q[0]['slot'], q[0]['off_type'] or '', 'now', [round(i['agg']['mean'], 2) for i in q], '->', [round(i['agg'][m], 2) for i in q], '±', round(q[0]['mar']['mean'] or 0, 1), 'by fight', [None if v is None else round(v, 1) for v in q[0]['vals']])
    g = [(max(abs(q[k]['agg'][m] - q[k]['agg']['mean']) for q in keyed) / max(keyed[0][k]['mar']['mean'] or 0, .5), m, k[0]) for k in common for m in MODES[1:]]
    for m in MODES[1:]:
        v = sorted(x for x, mm, _ in g if mm == m); print('  largest shift over margin', m, 'median', round(st.median(v), 2), 'p90', round(v[int(.9 * len(v))], 2), 'over one margin', sum(x > 1 for x in v), 'of', len(v))
    # per-fight disagreement, which no average can show
    lab = R[0]['labels']; its = R[0]['items']; print('  items with a gain beyond the margin in one fight and a loss beyond it in another:', sum(1 for k in common if (lambda z: max(z) > 0 > min(z))([0 if v is None or abs(v) <= (keyed[0][k]['mar']['mean'] or 0) else math.copysign(1, v) for v in keyed[0][k]['vals']])), 'of', len(common))
    pickle.dump(dict(R=R, COST=COST), open(a.out / 'table.pkl', 'wb')); print('reference outcomes per band', json.dumps({b: {k: round(v, 4) for k, v in c.items()} for b, c in COST.items()}))

def rescaled(ev):
    """The same measurements with each band's Stamina division undone: scores become utility points, danger scale x % survival cost + % threat."""
    ev = json.loads(json.dumps(ev))
    for W in ev['weights'].values():
        d = W['stamina_log_cost'] * W['scale']
        for k in ('survival', 'threat'): W[k] = {n: v * d for n, v in W[k].items()}
        for k in ('curves', 'weapon'):
            if W.get(k): W[k] = {n: [(p[0], p[1] * d, p[2] * d) for p in v] for n, v in W[k].items()}
        for k in ('auras', 'bonuses'):
            if W.get(k): W[k] = {n: [x * d for x in v] for n, v in W[k].items()}
        if W.get('bare_hands'): W['bare_hands'] = [x * d for x in W['bare_hands']]
        W['stamina_log_cost'] /= d
    return ev

def equiv(a, C):
    """Rebuild with and without the division. Inside one fight every sign, chosen set, mana limit and verdict should be the same."""
    from pipeline import inventory_verdicts as iv
    from pipeline.recordings import item_key
    from model import gear_sets as gs
    for n, f in enumerate(a.meas):
        ev = json.loads(f.read_text(encoding='utf-8'))['measurements']; W = ev['weights']; got = []
        for e in (ev, rescaled(ev)):
            cache, rows, PRO, inv, _ = tables(C, a, e); got.append((cache, PRO, iv.verdicts(cache, inv, item_key)))
        (c0, P0, v0), (c1, P1, v1) = got; same = lambda k: sum(c0['items'][i][k] == c1['items'][i][k] for i in c0['items'])
        print('seed set', n); vv = lambda v: {k: (x.get('verdict') if isinstance(x, dict) else x) for k, x in (v.items() if isinstance(v, dict) else enumerate(v))}
        x, y = vv(v0), vv(v1); print('  owned verdicts equal', sum(x[k] == y.get(k) for k in x), 'of', len(x), list(x.values())[:3])
        for i, p in enumerate(c0['profiles']):
            b = band_of(p['label']); d = W[b]['stamina_log_cost'] * W[b]['scale'] if b in W else None
            if not d: continue
            z = [(e['scores'].get(i + 1), c1['items'][k]['scores'].get(i + 1)) for k, e in c0['items'].items()]; z = [(q, r) for q, r in z if q and r]
            sg = sum((q['delta'] > 0) == (r['delta'] > 0) for q, r in z); mr = sum((abs(q['delta']) > (q.get('margin') or 0)) == (abs(r['delta']) > (r.get('margin') or 0)) for q, r in z)
            big = [r['delta'] / q['delta'] / d for q, r in z if abs(q['delta']) > 1]; bm = [r['margin'] / q['margin'] / d for q, r in z if (q.get('margin') or 0) > .5]
            q0, q1 = P0[i].get('plans') or [], P1[i].get('plans') or []; ch = lambda q, g: sorted((o['slot'], o['i']) for o in max(q, key=lambda t: gs.rank(g, t))[0]) if q else None
            fl = lambda q: {tuple(sorted((o['slot'], o['i']) for o in t[0])): gs.meets_floor('mana', t[1]) for t in q}; m0, m1 = fl(q0), fl(q1); both = m0.keys() & m1.keys()
            print('  ', p['label'], 'one Stamina =', round(d, 4), 'utility points; items', len(z), 'same sign', sg, 'same side of margin', mr, 'score ratio/d', (round(min(big), 5), round(max(big), 5)) if big else None, 'margin ratio/d', (round(min(bm), 4), round(max(bm), 4)) if bm else None,
                  'sets equal', {g: ch(q0, g) == ch(q1, g) for g in gs.GOALS}, 'mana limit equal', sum(m0[k] == m1[k] for k in both), 'of', len(both), 'plans', len(m0), len(m1), flush=True)

def kind(r):
    loc, t = r['item'].get('equip_loc') or '', r['total']; names = set(t)
    if 'Stacking Stamina' in names: return 'Krol\'dok five-piece bonus'
    if r.get('set_gain') or r.get('set_loss'): return 'other set bonus'
    if 'WEAPON' in loc: return 'weapon'
    if loc == 'INVTYPE_SHIELD': return 'shield'
    if any(n.startswith(('Item ', 'Proc', 'Use ', 'Absorb', 'Extra', 'Guardian', 'Threat', 'Incoming', 'Enemy armor')) for n in names): return 'proc or use effect'
    if loc == 'INVTYPE_TRINKET': return 'trinket'
    if any(n.startswith(('Hit', 'Expertise')) for n in names): return 'hit or expertise'
    return 'plain stats'

def direct(a, C):
    from model import event_weights as ew, model_modes as mm, gear_sets as gs
    from pipeline import live_encounters as le, gear_trials as gt, rotation_cumulative as rc, enemy_lifetimes as el, gear_plan as gp
    ps = le.ps; EV = [json.loads(f.read_text(encoding='utf-8'))['measurements'] for f in a.meas]; ks = a.offsets or list(range(len(EV)))
    ch = gt.rt.Character(C['data'], C['db'], C['consts']); cache, rows, PRO, _, _ = tables(C, a, EV[0]); cum = EV[0]['cumulative']; w = rc.weigh(C['sessions'], ch.char['LEVEL']); _, bands = le.orders(ch, C['sessions'], cum)
    score = {r['name']: r['score'] for r in rows}; OUT = []; done = set(); MAR = {}
    for i, p in enumerate(PRO):
        b = band_of(p['label'])
        if b in done or b not in EV[0]['weights'] or 'rows' not in p: continue
        MAR[b] = {e['name']: (e['scores'].get(i + 1) or {}).get('margin') for e in cache['items'].values()}; HW = (cache['profiles'][i].get('enemy_history') or {}).get('weight') or cache['profiles'][i]['samples']
        done.add(b); s, f, base = le.finite_setup(ch, w, b); c = bands[b]['choice']; key = tuple(c['priority']), c['reserve']
        cases = [(1., le.healed(el.dynamic_case(base, f, x))) for x in s['shapes']]; steps = ch.model.stat_steps(base.char, {}, base.talents, base.values); ogre = [x.get('ogre') for x in s['shapes']]
        V = {}
        opts = [r for r in p['rows'] if r['item'].get('_replacement_slot') is None and r.get('delta') is not None]
        for r in opts:
            r['k'] = kind(r); r['m'] = 0
        owned = [r for r in opts if not r['item'].get('_hypothetical')]; cand = {}
        for r in opts:
            if r['item'].get('_hypothetical') and (r['item']['name'] not in cand or r['delta'] > cand[r['item']['name']]['delta']): cand[r['item']['name']] = r
        cand = list(cand.values()); chosen = {}
        def add(rs, tag):
            for r in rs: chosen.setdefault((r['item']['name'], r['slot']), dict(r=r, tags=[]))['tags'].append(tag)
        add(owned, 'owned'); add(sorted((r for r in cand if r['item'].get('subclass') not in ('Cloth', 'Leather', 'Mail')), key=lambda r: -score.get(r['item']['name'], -99))[:10], 'top of the upgrade list')
        by = collections.defaultdict(list)
        for r in cand: by[r['k']].append(r)
        for k, v in by.items():
            v.sort(key=lambda r: r['item']['name']); add(v[::max(1, len(v) // a.pick)][:a.pick], 'sample of ' + k)
        add(sorted(cand, key=lambda r: abs(r['delta']))[:2 * a.pick], 'close'); add(sorted(cand, key=lambda r: -abs(r['delta']))[:2 * a.pick], 'large')
        for (n, slot), x in chosen.items():
            r = x['r']; wc = None
            if r['item'].get('equip_loc') in mm.WEAPON_LOCS and r['item'].get('weapon') and r['old'] and r['old'].get('weapon'): wc = mm.weapon_char(p['d']['CHAR'], r['old']['weapon'], r['item']['weapon'])
            if r.get('summon'): continue
            V[f"{n} @{slot}"] = (r['k'], r['total'], wc, x['tags'], p['d'])
        plans = [(q, m) for q, m in p.get('plans') or [] if m.get('measured')]
        sc = gs._MeasuredPlans(p['model'], p['pdata'], p['pd'], p['worn'], {}, {None: p['pd']['CHAR']}, p['pulls'], gs.GOALS) if plans else None
        pick = {}
        for goal in ('balanced', 'survival', 'threat', 'damage', 'mana'):
            top = sorted((z for z in plans if gs.meets_floor(goal, z[1])), key=lambda z: gs.rank(goal, z), reverse=True)[:8 if goal == 'balanced' else 1]
            for n, (q, m) in enumerate(top): pick.setdefault(tuple(sorted((o['slot'], o['i']) for o in q)), (q, []))[1].append(f'{goal} #{n + 1}')
        for q, tags in pick.values():
            for wk, g in sc._weapon_groups([q]).items():
                V['SET ' + ' + '.join(sorted(o['item']['name'] for o in q))] = ('set', g[0], sc.chars[wk] if wk is not None else None, tags, p['pd'])
        def build(cs, change, wc, d, W, part):
            """(cases with the swap, cases of its reference, stats left to the summed values)"""
            new, ref, left = cs, cs, {}
            each = lambda q, fn: [(x, (fn(sheet), enc, start)) for x, (sheet, enc, start) in q]
            if wc is not None:
                dm, sp = ew.weapon_change(d['CHAR'], wc); new = each(new, lambda z: gt.weapon_sheet(z, dm, sp))
            for name, amount in change.items():
                if name in steps: new = each(new, lambda z: gt.changed(z, steps[name][0], amount)); continue
                if name == gt.STACKING:
                    def wear(q, amt): return [(x, (replace(z, ogre=ps.Ogre(OGRE, int((o or (0, 0.))[0]), float((o or (0, 0.))[1]), health=z.values['HP_PER_STA'] * z.values['KINGS'] * amt)), e, y)) for (x, (z, e, y)), o in zip(q, ogre)]
                    if amount > 0: new = wear(new, amount)
                    else: ref = wear(ref, -amount)
                    continue
                pr = ew._as_measured(name, amount, d, W['survival'])
                if pr and pr[0] in steps: new = each(new, lambda z: gt.changed(z, steps[pr[0]][0], pr[1])); continue
                if pr and pr[0] in gt.ITEM_RATES:
                    kk, stp = gt.ITEM_RATES[pr[0]]; add_ = lambda q, v: each(q, lambda z: replace(z, values=dict(z.values, **{kk: z.values.get(kk, 0.) + v})))
                    if pr[1] * stp > 0: new = add_(new, pr[1])
                    else: ref = add_(ref, -pr[1])
                    continue
                if name == 'Use mana per pull':
                    m_ = lambda q, v: [(x, (z, e, replace(y, item_mana=y.item_mana + v))) for x, (z, e, y) in q]
                    if amount > 0: new = m_(new, amount)
                    else: ref = m_(ref, -amount)
                    continue
                left[name] = amount
            return new, ref, left
        from pipeline.defense_observations import OGRE_ICD_MS
        OGRE = OGRE_ICD_MS / 1000
        t0 = time.time(); calls = 0
        for k, ev in zip(ks, EV):
            seeded(k); W = ev['weights'].get(b)
            if not W: continue
            meas = lambda q: le.measure(q, key, cum['mana_value'], a.runs, 0, paired=True)
            R0 = meas(cases); print('  seed set', k, 'reference threat, stored and now', round(W['reference']['threat'], 6), round(R0['threat'], 6)); keep = ('survival', 'survival_se', 'healer_mana', 'lowest', 'group_taken', 'died', 'threat', 'value', 'dps', 'taken', 'seconds', 'spend')
            for n, (kd, change, wc, tags, d) in V.items():
                di = dict(d, event_weights=W); sv = {}
                try: lin = ew.swaps(p['model'], di, p['pulls'], {0: change}, {0: wc} if wc is not None else {}, sv, gs._missing_trial)[0]
                except gs._IncompleteTrials: continue
                new, ref, left = build(cases, change, wc, d, W, None); r0 = R0 if ref is cases else meas(ref)
                try: r1 = meas(new)
                except ValueError as e: OUT.append(dict(band=b, k=k, name=n, kind=kd, error=str(e)[:80])); continue
                calls += 1; rest = {}
                if left: rv = {}; rest = dict(v=ew.swaps(p['model'], di, p['pulls'], {0: left}, {}, rv, gs._missing_trial)[0], s=rv.get(0, 0.))
                g = W['stamina_log_cost']; q = W['scale']
                S = 100 * math.log(r0['survival'] / r1['survival']); T = 100 * (r1['value'] / r0['value'] - 1)
                dif = [(x, [m - n_ for m, n_ in zip(v1, v0)]) for (x, v1), (_, v0) in zip(r1['paired_costs'], r0['paired_costs'])]
                se = math.sqrt(sum((x * ps.run_stats(z)['se']) ** 2 for x, z in dif)) / sum(x for x, _ in dif)
                OUT.append(dict(band=b, k=k, name=n, kind=kd, tags=tags, hw=HW, margin=MAR[b].get(n.split(' @')[0]),  nstats=len(change), hit=change.get('Hit (1%)', 0), left=sorted(left), slc=g, scale=q,
                    lin_S=sv[0] * g - rest.get('s', 0) * g, lin_T=(lin - sv[0]) * g * q - (rest.get('v', 0) - rest.get('s', 0)) * g * q, S=S, T=T, rest=rest.get('v', 0),
                    se_S=100 * se / r1['survival'], ref={x: r0[x] for x in keep}, new={x: r1[x] for x in keep}, sta=change.get('Stamina', 0), change={x: v for x, v in change.items()}))
        n = len(V); print(b, n, 'swaps and sets', calls, 'comparisons', round(time.time() - t0), 's,', round((time.time() - t0) / max(calls, 1), 2), 's each; pulls', s['pulls'], flush=True)
        pickle.dump(OUT, open(a.out / 'direct.pkl', 'wb'))

def andirect(a, C=None):
    """Summary of direct.pkl. Scores are in Stamina, all converted with the mean divisor over the seed sets, so unit noise is not counted as a gap."""
    O = [r for r in pickle.load(open(a.out / 'direct.pkl', 'rb')) if 'S' in r]; G = collections.defaultdict(list); D = {}
    for b in {r['band'] for r in O}: D[b] = st.fmean({r['k']: r['slc'] * r['scale'] for r in O if r['band'] == b}.values())
    for r in O: G[r['band'], r['name']].append(r)
    R = {}
    for (b, n), v in G.items():
        d = D[b]; own = [r['slc'] * r['scale'] for r in v]
        lin = [(r['lin_S'] * r['scale'] + r['lin_T'] + r['rest'] * o) / d for r, o in zip(v, own)]; dr = [(r['S'] * r['scale'] + r['T'] + r['rest'] * o) / d for r, o in zip(v, own)]; gap = [y - x for x, y in zip(lin, dr)]
        se = lambda q: st.stdev(q) / math.sqrt(len(q)) if len(q) > 1 else 0.
        r = v[0]; R[b, n] = dict(kind=r['kind'], tags=r['tags'], lin=st.fmean(lin), dir=st.fmean(dr), gap=st.fmean(gap), se=se(gap), sl=se(lin), sd=se(dr), margin=r['margin'], hw=r['hw'], sta=r['sta'], left=r['left'], S=st.fmean(x['S'] for x in v), T=st.fmean(x['T'] for x in v),
            lS=st.fmean(x['lin_S'] for x in v), lT=st.fmean(x['lin_T'] for x in v), pse=st.fmean(x['se_S'] for x in v) * v[0]['scale'] / d, dl=[round(x, 2) for x in lin], dd=[round(x, 2) for x in dr], new=v[0]['new'], ref=v[0]['ref'])
    # noise of one gap from the pooled seed variance per kind and band, since three seed sets give a poor SE each
    P = collections.defaultdict(list)
    for (b, n), x in R.items(): P[b, x['kind']].append(x['se'] ** 2)
    pooled = {k: math.sqrt(st.fmean(v)) for k, v in P.items()}
    rev = lambda x, z: x['lin'] * x['dir'] < 0 and abs(x['dir']) > 2 * max(x['sd'], z) and abs(x['lin']) > 2 * max(x['sl'], z)
    def line(rows, label):
        e = [pooled[b, x['kind']] for (b, _), x in rows]; X = [x for _, x in rows]; true = max(0., st.fmean(x['gap'] ** 2 for x in X) - st.fmean(q * q for q in e))
        m = [x for x in X if x['margin']]
        print(f"  {label:34s} n {len(X):3d}  median size {st.median(abs(x['lin']) for x in X):6.1f}  mean gap {st.fmean(x['gap'] for x in X):6.2f}  rms gap {math.sqrt(st.fmean(x['gap'] ** 2 for x in X)):6.2f}  noise {math.sqrt(st.fmean(q * q for q in e)):5.2f}  systematic {math.sqrt(true):5.2f}  gap>2 noise {sum(abs(x['gap']) > 2 * q for x, q in zip(X, e)):3d}  gap>margin {sum(abs(x['gap']) > x['margin'] for x in m)}/{len(m)}  sign differs {sum(x['lin'] * x['dir'] < 0 for x in X)}  beyond noise {sum(rev(x, q) for x, q in zip(X, e))}", flush=True)
    print('one Stamina in utility points', {b: round(d, 4) for b, d in D.items()}, 'seed sets', sorted({r['k'] for r in O}))
    for b in D: line([kv for kv in R.items() if kv[0][0] == b], b)
    for k in sorted({x['kind'] for x in R.values()}): line([kv for kv in R.items() if kv[1]['kind'] == k], k)
    line([kv for kv in R.items() if kv[1]['kind'] != 'set'], 'all single swaps')
    print('largest gaps and every sign difference: lin -> direct, gap +- noise, margin')
    big = sorted(R.items(), key=lambda kv: -abs(kv[1]['gap']))[:25]; sg = [kv for kv in R.items() if kv[1]['lin'] * kv[1]['dir'] < 0]
    for (b, n), x in big + [kv for kv in sg if kv not in big]: print(f"  {b:15s} {n[:110]:60s} {x['kind']:18s} {x['lin']:7.1f} -> {x['dir']:7.1f} gap {x['gap']:6.1f} ± {pooled[b, x['kind']]:.1f} margin {x['margin'] and round(x['margin'], 1)} surv% {x['lS']:.2f}->{x['S']:.2f} threat% {x['lT']:.2f}->{x['T']:.2f} sta {x['sta']:.0f}", 'REVERSED' if rev(x, pooled[b, x['kind']]) else '')
    print('owned items'); 
    for (b, n), x in sorted(R.items(), key=lambda kv: kv[0][1]):
        if 'owned' in x['tags']: print(f"  {n[:60]:50s} {b:15s} {x['lin']:7.1f} -> {x['dir']:7.1f} ± {pooled[b, x['kind']]:.1f} margin {x['margin'] and round(x['margin'], 1)}", 'left to stat values: ' + ', '.join(x['left']) if x['left'] else '')
    print('sets: rank by summed values against direct')
    for b in D:
        q = [(n, x) for (bb, n), x in R.items() if bb == b and x['kind'] == 'set']
        if not q: continue
        for n, x in sorted(q, key=lambda t: -t[1]['lin']):
            fl = lambda S, T: (T >= -1 and S + 100 * math.log1p(.02) >= 0)
            print(f"  {b:15s} {x['lin']:7.1f} -> {x['dir']:7.1f} ± {pooled[b, 'set']:.1f} surv% {x['lS']:.2f}->{x['S']:.2f} threat% {x['lT']:.2f}->{x['T']:.2f} mana limit {fl(x['lS'], x['lT'])}->{fl(x['S'], x['T'])} {','.join(x['tags'])} {n[4:]}")
        bal = [t for t in q if any(g.startswith('balanced') for g in t[1]['tags'])]
        if bal: L = max(bal, key=lambda t: t[1]['lin']); X = max(bal, key=lambda t: t[1]['dir']); print('   best balanced by sums loses', round(X[1]['dir'] - L[1]['dir'], 1), 'Stamina directly;  same set', L[0] == X[0])
    names = {n for b, n in R if all((c, n) in R for c in D)}; print('upgrade list, items simulated in every fight: average now -> direct')
    H = {b: next(x['hw'] for (c, n), x in R.items() if c == b) for b in D}; av = lambda n, f: sum(H[b] * R[b, n][f] for b in D) / sum(H.values())
    for n in sorted(names, key=lambda n: -av(n, 'lin')): print(f"  {n[:60]:50s} {av(n, 'lin'):7.1f} -> {av(n, 'dir'):7.1f} ± {math.sqrt(sum((H[b] * pooled[b, R[b, n]['kind']]) ** 2 for b in D)) / sum(H.values()):.1f}  {R[next(iter(D)), n]['kind']}")

if __name__ == '__main__':
    a = ap.parse_args(); a.out.mkdir(parents=True, exist_ok=True); C = None if a.step == 'andirect' else setup(a); globals()[a.step](a, C)
