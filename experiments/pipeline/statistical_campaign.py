"""Repeated mechanism measurements with checkpointing and distribution summaries.

The goal is not to manufacture significance: concurrency outcomes are largely
deterministic by design, so we report full distributions and raw counts. Timing
results receive median/IQR and a nonparametric bootstrap interval. Every repeat
is appended to JSONL so an interrupted campaign resumes instead of restarting.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import random
import statistics
import subprocess
import sys
import time

from .stress import concurrency, lease_scaling


def bootstrap_ci(values, n_boot=1000, seed=20261207):
    if not values:
        return [None, None]
    if len(values) == 1:
        return [values[0], values[0]]
    rng = random.Random(seed)
    meds = []
    for _ in range(n_boot):
        meds.append(statistics.median(rng.choice(values) for _ in values))
    meds.sort()
    return [meds[int(0.025 * n_boot)], meds[int(0.975 * n_boot)]]


def summarize(rows):
    by_k = {}
    for row in rows:
        for measure in row['lease_scaling']:
            by_k.setdefault(measure['leases'], []).append(measure)
    scaling = []
    for k, vals in sorted(by_k.items()):
        overheads = [v['overhead_us'] for v in vals]
        scaling.append({
            'leases': k,
            'n': len(vals),
            'median_overhead_us': statistics.median(overheads),
            'iqr_overhead_us': [statistics.quantiles(overheads, n=4)[0], statistics.quantiles(overheads, n=4)[2]] if len(vals) >= 4 else None,
            'median_bootstrap_ci95': bootstrap_ci(overheads),
            'min_overhead_us': min(overheads),
            'max_overhead_us': max(overheads),
        })
    lost = {}
    for row in rows:
        for c in row['concurrency']:
            key = (c['n_agents'], c['gated'])
            lost.setdefault(key, []).append(c['lost_updates'])
    concurrency_summary = [
        {'n_agents': k[0], 'gated': k[1], 'n': len(v),
         'lost_updates_min': min(v), 'lost_updates_max': max(v),
         'zero_lost_fraction': sum(x == 0 for x in v) / len(v)}
        for k, v in sorted(lost.items())
    ]
    return {'repeats': len(rows), 'scaling': scaling, 'concurrency': concurrency_summary}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--repeats', type=int, default=30)
    args = ap.parse_args()
    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)
    jsonl = os.path.join(out, 'repeats.jsonl')
    done = set()
    if os.path.exists(jsonl):
        with open(jsonl) as f:
            for line in f:
                try:
                    done.add(json.loads(line)['repeat'])
                except Exception:
                    pass
    rows = []
    for rep in range(args.repeats):
        if rep in done:
            continue
        work = f'/tmp/cfs-statistics/rep-{rep}'
        os.makedirs(work, exist_ok=True)
        started = time.time()
        row = {
            'repeat': rep,
            'started_at': started,
            'concurrency': concurrency(work, agents=(2, 4, 8)),
            'lease_scaling': lease_scaling(work, sizes=(10, 100, 1000, 5000), iters=100),
        }
        row['elapsed_s'] = time.time() - started
        with open(jsonl, 'a') as f:
            f.write(json.dumps(row) + '\n')
        rows.append(row)
        with open(os.path.join(out, 'progress.json'), 'w') as f:
            json.dump({'completed_this_process': len(rows), 'last_repeat': rep,
                       'target_repeats': args.repeats, 'updated_at': time.time()}, f, indent=2)
    all_rows = []
    with open(jsonl) as f:
        for line in f:
            all_rows.append(json.loads(line))
    result = {
        'metadata': {
            'python': sys.version,
            'platform': platform.platform(),
            'gate_sha256': hashlib.sha256(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'cfs', 'writegate_lease.so'), 'rb').read()).hexdigest(),
        },
        'summary': summarize(all_rows),
    }
    with open(os.path.join(out, 'summary.json'), 'w') as f:
        json.dump(result, f, indent=2)
    print(json.dumps(result['summary'], indent=2))


if __name__ == '__main__':
    main()
