"""How to spend the fights of one pull size's stat values: which plan's item scores lie nearest the truth?

    python -m research.value_plans PLAYED ITEMS.json [SCALES.json] [SPLIT]

PLAYED is a `fight_sampling play` folder. Every plan draws from the first SPLIT runs of a pull. The truth is every pull
at its weight over the other runs, so no plan shares a roll with it. ITEMS is a list of {stat: amount} differences of
listed items (names as in fight_sampling.STEPS). SCALES is {band: scale} of the build's weights (the share threat is
divided by); 1 without it.
"""
import json
import sys
from pathlib import Path
import numpy as np

from research.fight_sampling import STEPS

N = len(STEPS)
rng = np.random.default_rng(3)


def load(path):
    with np.load(path) as z:
        d = z["data"][:N + 1]
        assert list(z["names"][1:N + 1]) == list(STEPS)
        return d, z["weight"] / z["weight"].sum(), float(z["mana_value"])


def sums(d, w, value, scale):
    """(survival per point, threat per point) of every stat; d [change][pull][run][field], w weights of its pulls."""
    m = np.einsum("p,cpf->cf", w, d.mean(2))
    cost, rate = m[:, 0], (m[:, 1] - value * m[:, 2]) / m[:, 3]
    step = np.array(list(STEPS.values()), float)
    return 100 * np.log(cost[0] / cost[1:]) / step, 100 * (rate[1:] / rate[0] - 1) / step / scale


def plans(d, w, value, scale, one, few, draws):
    """{plan: [draw][survival, threat][stat]} in Stamina. one: the runs of a drawn pull now; few: of every pull, at the
    same cost."""
    P, R = d.shape[1], d.shape[2]
    order = np.argsort(d[0, :, :, 3].mean(1))
    out = {}

    def add(name, s, t, us, ut):
        out.setdefault(name, []).append(np.stack([s / us, t / ut]))
    for _ in range(draws):
        # As rotation_cumulative._sample_shapes: 24 equal steps of the weight in the order of the fights' length. The
        # place within a step is random here, so that the draws show what another set of pulls would have given.
        at = (np.arange(24) + rng.random(24)) / 24
        pick = order[np.minimum(np.searchsorted(np.cumsum(w[order]), at), P - 1)]
        runs = rng.permutation(R)
        units = {}
        for n in sorted({few, 2 * few, 4 * few}):
            m = np.einsum("p,cp->c", w, d[:2][:, :, runs[-n:], 0].mean(2))
            units[n] = 100 * np.log(m[0] / m[1]) / STEPS["Stamina"]
        for r in sorted({one * 2 // 3, one, min(R, 3 * one)}):
            s, t = sums(d[:, pick][:, :, runs[:r]], np.full(24, 1 / 24), value, scale)
            add(f"24 pulls x {r}", s, t, s[0], s[0])
            for n, unit in units.items():
                add(f"24 pulls x {r}, threat's unit from every pull x {n}", s, t, s[0], unit)
        for n in sorted({few, 2 * few}):
            s, t = sums(d[:, :, runs[:n]], w, value, scale)
            add(f"every pull x {n}", s, t, s[0], s[0])
    return {k: np.array(v) for k, v in out.items()}


def main(data, items, scales=None, split=120):
    split = int(split)
    items = json.loads(Path(items).read_text())
    x = np.array([[i.get(s, 0.) for s in STEPS] for i in items])
    scales = json.loads(Path(scales).read_text()) if scales else {}
    for path in sorted(Path(data).glob("*.npz")):
        band = path.stem.replace("_", " ")
        d, w, value = load(path)
        fine = np.isfinite(d).all((0, 2, 3))
        d, w = d[:, fine], w[fine] / w[fine].sum()
        d, td = d[:, :, :split], d[:, :, split:]
        scale = scales.get(band, 1.)
        s, t = sums(td, w, value, scale)
        # The truth's own error, from its two halves.
        half = [sums(td[:, :, h::2], w, value, scale) for h in (0, 1)]
        true = np.stack([s / s[0], t / s[0]])
        own = abs(half[0][0][0] / half[1][0][0] - 1) / 2
        gold = x @ true.sum(0)
        i, j = np.triu_indices(len(x), 1)
        gap = gold[i] - gold[j]
        P = d.shape[1]
        one = min(d.shape[2], 80 if band.startswith("5+") else 40)      # the build's runs today
        few = max(2, round(24 * one / P))
        print(f"\n## {band}: {P} pulls, today 24 x {one}, truth {td.shape[2]} runs; true unit {s[0]:.3f} "
              f"(halves differ by {own:.0%})\n")
        print("| Plan | Fights a step | Wrong pairs | Given away a pair | Score error (rms) | Spell power's threat: sd, bias |")
        print("|---|---:|---:|---:|---:|---:|")
        for name, got in plans(d, w, value, scale, one, few, 400).items():
            score = got.sum(1) @ x.T
            diff = score[:, i] - score[:, j]
            wrong = diff * gap < 0
            loss = np.where(wrong, abs(gap), 0).mean()
            k = list(STEPS).index("Spell power")
            r = got[:, 1, k] / true[1, k]
            fights = {"24": 24, "ev": P}[name[:2]] * int(name.split(" x ")[1].split(",")[0])
            extra = f" + {P * int(name.rsplit(' ', 1)[1])} for the unit" if "unit" in name else ""
            print(f"| {name} | {fights}{extra} | {wrong.mean():.2%} | {loss:.3f} | "
                  f"{((score - gold) ** 2).mean() ** .5:.2f} | {r.std():.0%}, {r.mean() - 1:+.0%} |")


if __name__ == "__main__":
    main(*sys.argv[1:])
