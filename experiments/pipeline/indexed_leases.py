"""Correctness and paired same-process scaling test for indexed lease lookup.

The child process always has the real LD_PRELOAD gate loaded. It interleaves
three modes within one process and randomizes their order per repetition:
  off      WG_AGENT empty (no lease lookup)
  linear   legacy full-table TSV scan
  indexed  hashed bucket lookup via WG_LEASE_INDEX
This avoids the cross-process on/off noise in the earlier scaling experiment.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path

from cfs.indexed_lease_table import IndexedLeaseStore

ROOT = Path(__file__).resolve().parents[1]
GATE_SO = ROOT / 'cfs' / 'writegate_lease.so'

CHILD = r'''
import gc, json, os, random, sys, time
target, index, reps, seed, inner = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5])
rng = random.Random(seed)
gc.disable()
os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
rows = []
def one(mode, rep, warmup=False):
    if mode == 'off':
        os.environ['WG_AGENT'] = ''
    else:
        os.environ['WG_AGENT'] = 'W'
    if mode == 'indexed':
        os.environ['WG_LEASE_INDEX'] = index
    else:
        os.environ.pop('WG_LEASE_INDEX', None)
    t0 = time.perf_counter_ns()
    for _ in range(inner):
        with open(target, 'w') as f:
            f.write('y')
    dt = (time.perf_counter_ns() - t0) / inner
    if not warmup:
        rows.append({'rep': rep, 'mode': mode, 'latency_ns': dt, 'inner_writes': inner})
for i in range(25):
    for mode in ('off', 'linear', 'indexed'):
        one(mode, -1, True)
for rep in range(reps):
    order = ['off', 'linear', 'indexed']
    rng.shuffle(order)
    for mode in order:
        one(mode, rep)
print(json.dumps({'affinity': sorted(os.sched_getaffinity(0)), 'rows': rows}))
'''


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def writer(target: Path, leases: Path, index: Path | None, agent: str, content: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, LD_PRELOAD=str(GATE_SO), WG_AGENT=agent, WG_LEASES=str(leases),
               WG_REJECT_DIR=str(target.parent / 'rejects'))
    env.pop('WG_LOG', None)
    if index is None:
        env.pop('WG_LEASE_INDEX', None)
    else:
        env['WG_LEASE_INDEX'] = str(index)
    return subprocess.run([sys.executable, '-c', f"open({str(target)!r}, 'w').write({content!r})"],
                          env=env, capture_output=True, text=True)


def correctness(work: Path) -> dict:
    work.mkdir(parents=True, exist_ok=True)
    (work / 'rejects').mkdir(exist_ok=True)
    leases = work / 'leases.tsv'
    index_dir = work / 'index'
    store = IndexedLeaseStore(str(index_dir))
    target = work / 'target.py'
    target.write_text('base')
    other = work / 'other.py'
    now = int(time.time())
    records = [
        {'path': str(target), 'owner': 'A', 'expires': now + 600, 'token': 't-target'},
        {'path': str(other), 'owner': 'X', 'expires': now + 600, 'token': 't-other'},
    ]
    store.bulk_load(records)
    with leases.open('w') as f:
        for r in records:
            f.write(f"{r['path']}\t{r['owner']}\t{r['expires']}\t{r['token']}\n")
    out = {}
    for mode, idx in [('linear', None), ('indexed', index_dir)]:
        target.write_text('base')
        denied = writer(target, leases, idx, 'B', 'bad')
        denied_unchanged = target.read_text() == 'base'
        owned = writer(target, leases, idx, 'A', 'owner-ok')
        out[mode] = {'nonowner_rc': denied.returncode, 'nonowner_target_unchanged': denied_unchanged,
                     'owner_rc': owned.returncode, 'owner_content': target.read_text()}
    expired = work / 'expired.py'
    expired.write_text('base')
    store.acquire(str(expired), 'A', ttl=2)
    with leases.open('a') as f:
        f.write(f'{expired}\tA\t{int(time.time()) + 2}\tt-expire\n')
    early = {}
    for mode, idx in [('linear', None), ('indexed', index_dir)]:
        p = writer(expired, leases, idx, 'B', 'early')
        early[mode] = p.returncode
    time.sleep(2.25)
    late = {}
    for mode, idx in [('linear', None), ('indexed', index_dir)]:
        p = writer(expired, leases, idx, 'B', f'late-{mode}')
        late[mode] = {'rc': p.returncode, 'content': expired.read_text()}
    out['ttl'] = {'ttl_seconds': 2, 'early_rc': early, 'late': late}
    return out


def quantiles(values: list[float]) -> dict:
    s = sorted(values)
    return {'n': len(s), 'median_us': statistics.median(s) / 1000,
            'iqr_us': [(s[len(s)//4]) / 1000, (s[(3*len(s))//4]) / 1000],
            'p95_us': s[min(len(s)-1, int(0.95*len(s)))] / 1000,
            'mean_us': statistics.mean(s) / 1000}


def bootstrap_median(values: list[float], seed: int, n=4000) -> list[float]:
    rng = random.Random(seed)
    nval = len(values)
    meds = [statistics.median([values[rng.randrange(nval)] for _ in range(nval)]) for _ in range(n)]
    meds.sort()
    return [meds[int(0.025*n)] / 1000, meds[int(0.975*n)] / 1000]


def run(out: Path, scratch: Path, sizes: list[int], reps: int) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    if scratch.exists():
        shutil.rmtree(scratch)
    scratch.mkdir(parents=True)
    result = {
        'metadata': {'python': sys.version, 'platform': sys.platform,
                     'gate_sha256': sha256(GATE_SO), 'seed': 20261207,
                     'repetitions_per_mode': reps, 'inner_writes_per_block': 9, 'scratch': str(scratch),
                     'design': 'same-process randomized mode order; 25 warmups per mode; one pinned CPU; GC disabled; 9 writes per paired block'},
        'correctness': correctness(scratch / 'correctness'),
        'scaling': [],
    }
    raw_path = out / 'raw_latencies.jsonl'
    with raw_path.open('w') as raw:
        for k in sizes:
            work = scratch / f'k{k}'
            work.mkdir()
            (work / 'rejects').mkdir()
            now = int(time.time())
            records = [{'path': str(work / f'other{i}.py'), 'owner': f'X{i}',
                        'expires': now + 7200, 'token': f't{i}'} for i in range(k)]
            leases = work / 'leases.tsv'
            with leases.open('w') as f:
                for r in records:
                    f.write(f"{r['path']}\t{r['owner']}\t{r['expires']}\t{r['token']}\n")
            index = work / 'index'
            store = IndexedLeaseStore(str(index))
            buckets = store.bulk_load(records)
            target = work / 'target.py'
            target.write_text('x')
            env = dict(os.environ, LD_PRELOAD=str(GATE_SO), WG_LEASES=str(leases),
                       WG_REJECT_DIR=str(work / 'rejects'))
            env.pop('WG_LOG', None)
            p = subprocess.run([sys.executable, '-c', CHILD, str(target), str(index), str(reps), str(20261207+k), '9'],
                               env=env, capture_output=True, text=True)
            if p.returncode:
                raise RuntimeError(f'benchmark k={k} failed: {p.stderr[-2000:]}')
            payload = json.loads(p.stdout)
            rows = payload['rows']
            affinity = payload['affinity']
            by_mode = {m: [None] * reps for m in ('off', 'linear', 'indexed')}
            for r in rows:
                by_mode[r['mode']][r['rep']] = r['latency_ns']
                raw.write(json.dumps({'leases': k, **r}) + '\n')
            if any(any(v is None for v in a) for a in by_mode.values()):
                raise RuntimeError('missing paired observation')
            entry = {'leases': k, 'index_buckets': buckets, 'child_cpu_affinity': affinity,
                     'modes': {m: quantiles(by_mode[m]) for m in by_mode}}
            for name, a, b in [('linear_minus_off', 'linear', 'off'),
                               ('indexed_minus_off', 'indexed', 'off'),
                               ('linear_minus_indexed', 'linear', 'indexed')]:
                diffs = [x-y for x, y in zip(by_mode[a], by_mode[b])]
                entry[name] = {'median_us': statistics.median(diffs)/1000,
                               'bootstrap_ci95_us': bootstrap_median(diffs, 20261207+k)}
            result['scaling'].append(entry)
            print(json.dumps(entry), flush=True)
    result['raw_latencies'] = str(raw_path)
    result['evidence'] = 'mechanism microbenchmark using real LD_PRELOAD gate; not an LLM-agent result'
    (out / 'indexed_leases.json').write_text(json.dumps(result, ensure_ascii=False, indent=2))
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=str(ROOT / 'results' / 'indexed_leases'))
    ap.add_argument('--scratch', default='/tmp/cfs-indexed-bench')
    ap.add_argument('--sizes', default='10,100,1000,5000,20000')
    ap.add_argument('--reps', type=int, default=160)
    a = ap.parse_args()
    run(Path(a.out), Path(a.scratch), [int(x) for x in a.sizes.split(',')], a.reps)


if __name__ == '__main__':
    main()
