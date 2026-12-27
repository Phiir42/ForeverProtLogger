"""Pull simulations spread over worker processes, with the results of running them in order.

ps.simulate runs Pull(setup, encounter, start, policy, casts, seed + k) for k below runs, and each run is
independent of the others. A batch of such calls is cut into pieces of consecutive seeds, the pieces run on a pool
of worker processes, and the results come back in the order the calls and seeds were given, so every caller sees
the same lists as before. The pool uses spawn on every platform (the PC is Windows, and the refresh runs other
steps in threads, where fork is unsafe), is made once per process and is reused.

FPL_SIM_WORKERS, or else `compute: {workers: 4}` in config/local.yaml, sets the number of workers; 1 runs everything in this process.
"""
import atexit
import math
import multiprocessing
import os
from concurrent.futures import ProcessPoolExecutor

from model import pull_sim as ps
from pipeline import child_process, game_paths

# A batch with fewer runs than this stays in this process: sending it costs more than it saves.
MIN_PARALLEL_RUNS = 40
# Pieces per worker, so that a slow piece doesn't leave the other workers idle at the end of a batch.
PIECES_PER_WORKER = 4

_pool: ProcessPoolExecutor | None = None


def limit() -> int | None:
    """The number of worker processes that was asked for: FPL_SIM_WORKERS, else config/local.yaml's, else None."""
    env = os.environ.get("FPL_SIM_WORKERS")
    return max(1, int(env)) if env else game_paths.workers()


def workers() -> int:
    """Worker processes: the limit, else one fewer than the CPUs, at most 8."""
    return limit() or max(1, min(8, (os.cpu_count() or 2) - 1))


def _get_pool(n: int) -> ProcessPoolExecutor:
    global _pool
    if _pool is None:
        _pool = ProcessPoolExecutor(n, mp_context=multiprocessing.get_context("spawn"),
                                    initializer=child_process.end_with_parent)
        atexit.register(_pool.shutdown, cancel_futures=True)
    return _pool


def _piece(job):
    setup, encounter, start, policy, casts, first, count = job
    return [ps.Pull(setup, encounter, start, policy, casts, first + k).run() for k in range(count)]


def simulate_many(calls) -> list[list[ps.Result]]:
    """ps.simulate for each (setup, encounter, start, policy, casts, runs, seed) in calls, in order."""
    calls = [(s, e, st, p, tuple(c), runs, seed) for s, e, st, p, c, runs, seed in calls]
    total = sum(call[5] for call in calls)
    n = workers()
    if n == 1 or total < MIN_PARALLEL_RUNS:
        return [ps.simulate(s, e, st, p, c, runs=runs, seed=seed) for s, e, st, p, c, runs, seed in calls]
    size = max(1, math.ceil(total / (n * PIECES_PER_WORKER)))
    pieces, owner = [], []
    for i, (s, e, st, p, c, runs, seed) in enumerate(calls):
        for first in range(0, runs, size):
            pieces.append((s, e, st, p, c, seed + first, min(size, runs - first)))
            owner.append(i)
    # The longest pieces start first, so that none of them starts last while the other workers wait. A run's time grows
    # with its enemies (rank correlation 0.93 on 198 Maraudon pulls).
    order = sorted(range(len(pieces)), key=lambda j: -pieces[j][6] * (1 + len(pieces[j][1].mobs)))
    done = dict(zip(order, _get_pool(n).map(_piece, [pieces[j] for j in order])))
    out: list[list[ps.Result]] = [[] for _ in calls]
    for j, i in enumerate(owner):
        out[i].extend(done[j])
    return out
