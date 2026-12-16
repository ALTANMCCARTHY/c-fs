"""Metrics and statistics for the three-arm study.

CIR = clean-integration rate. Delta = CIR(C-fs) - CIR(Seamlock). Pi and Pi_obs
are cooperation premia. All functions operate on the JSONL run records produced
by runner.py, so the same code serves surrogate validation and real runs.
"""
from __future__ import annotations

import math
import random
from collections import defaultdict


def wilson_interval(successes: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    if n == 0:
        return (float('nan'), float('nan'))
    p = successes / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (center - margin, center + margin)


def cir(records: list[dict], arm: str | None = None) -> dict:
    rows = [r for r in records if arm is None or r['arm'] == arm]
    n = len(rows)
    s = sum(r['cir'] for r in rows)
    lo, hi = wilson_interval(s, n)
    return {'arm': arm, 'n': n, 'successes': s, 'cir': s / n if n else float('nan'),
            'ci95': [lo, hi]}


def delta(records: list[dict], arm_x: str, arm_y: str) -> dict:
    """Point estimate and paired bootstrap CI for CIR(x) - CIR(y)."""
    by_task: dict[tuple, dict] = defaultdict(dict)
    for r in records:
        if r['arm'] in (arm_x, arm_y):
            by_task[(r['task_id'], r['repeat'])][r['arm']] = r['cir']
    pairs = [(v[arm_x], v[arm_y]) for v in by_task.values() if arm_x in v and arm_y in v]
    if not pairs:
        return {'x': arm_x, 'y': arm_y, 'n_pairs': 0, 'delta': float('nan'), 'ci95': [float('nan')] * 2}
    diffs = [x - y for x, y in pairs]
    point = sum(diffs) / len(diffs)
    rng = random.Random(20261205)
    boots = []
    for _ in range(2000):
        sample = [diffs[rng.randrange(len(diffs))] for _ in diffs]
        boots.append(sum(sample) / len(sample))
    boots.sort()
    lo = boots[int(0.025 * len(boots))]
    hi = boots[int(0.975 * len(boots))]
    return {'x': arm_x, 'y': arm_y, 'n_pairs': len(pairs), 'delta': point, 'ci95': [lo, hi]}


def summarize(records: list[dict]) -> dict:
    arms = sorted({r['arm'] for r in records})
    return {
        'n_runs': len(records),
        'per_arm': {a: cir(records, a) for a in arms},
        'delta_cfs_minus_seamlock': delta(records, 'cfs', 'seamlock') if 'cfs' in arms and 'seamlock' in arms else None,
        'delta_seamlock_minus_baseline': delta(records, 'seamlock', 'baseline') if 'seamlock' in arms and 'baseline' in arms else None,
        'delta_chook_minus_cfs': delta(records, 'chook', 'cfs') if 'chook' in arms and 'cfs' in arms else None,
        'evidence': sorted({r.get('evidence', 'unknown') for r in records}),
    }
