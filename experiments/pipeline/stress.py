"""Concurrency, lease-table scaling and TTL experiments (real gate, real processes).

Three questions, all measurable without any LLM:
  1. Under concurrent writes by N non-owner agents, is the invariant preserved,
     and how many updates are lost with and without the gate?
  2. How does the per-write gate cost scale with lease-table size?
  3. Does a lease actually expire on schedule?
"""
from __future__ import annotations

import concurrent.futures as cf
import json
import os
import statistics
import subprocess
import sys
import time

CFS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'cfs')
sys.path.insert(0, CFS_DIR)
import lease_table  # noqa: E402

GATE_SO = os.path.join(CFS_DIR, 'writegate_lease.so')
# Workloads run on tmpfs by default so that gate cost is not swamped by the
# backing store of the home directory; override with CFS_STRESS_SCRATCH.
SCRATCH = os.environ.get('CFS_STRESS_SCRATCH', '/tmp/cfs-stress')


def _env(work: str, agent: str, gated: bool) -> dict:
    env = dict(os.environ, WG_AGENT=agent, WG_LEASES=os.path.join(work, 'leases.tsv'),
               WG_REJECT_DIR=os.path.join(work, 'rejects'),
               WG_LOG=os.path.join(work, 'audit.log'))
    if gated:
        env['LD_PRELOAD'] = GATE_SO
    return env


def _write(work: str, target: str, agent: str, content: str, gated: bool) -> dict:
    code = f"open({target!r}, 'w').write({content!r})"
    t0 = time.perf_counter()
    proc = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True,
                          env=_env(work, agent, gated))
    return {'agent': agent, 'ok': proc.returncode == 0,
            'latency_s': time.perf_counter() - t0}


def concurrency(work: str, agents=(2, 3, 4, 6, 8)) -> list[dict]:
    rows = []
    for n in agents:
        for gated in (False, True):
            sub = os.path.join(work, f'n{n}-g{int(gated)}')
            os.makedirs(sub, exist_ok=True)
            os.makedirs(os.path.join(sub, 'rejects'), exist_ok=True)
            lease_table.LEASE_FILE = os.path.join(sub, 'leases.tsv')
            lease_table.LOCK_FILE = lease_table.LEASE_FILE + '.lock'
            target = os.path.join(sub, 'shared.py')
            with open(target, 'w') as f:
                f.write('seed')
            if gated:
                lease_table.acquire(target, 'A', ttl=600)
            with cf.ThreadPoolExecutor(max_workers=n) as ex:
                results = list(ex.map(lambda i: _write(sub, target, f'B{i}', f'agent-{i}', gated), range(n)))
            with open(target) as f:
                final = f.read()
            admitted = [r for r in results if r['ok']]
            lost = max(0, len(admitted) - 1) if final.startswith('agent-') or not gated else 0
            if gated:
                # A refused write must never have landed; the seed must survive.
                lost = 0 if final == 'seed' else -1
            rejects = len([f for f in os.listdir(os.path.join(sub, 'rejects')) if f.endswith('.json')])
            rows.append({'n_agents': n, 'gated': gated, 'admitted': len(admitted),
                         'refused': len(results) - len(admitted), 'final': final,
                         'lost_updates': lost, 'reject_records': rejects})
            if gated:
                lease_table.release(target, 'A')
    return rows


def lease_scaling(work: str, sizes=(10, 100, 1000, 5000), iters=150) -> list[dict]:
    rows = []
    for k in sizes:
        sub = os.path.join(work, f'k{k}')
        os.makedirs(sub, exist_ok=True)
        os.makedirs(os.path.join(sub, 'rejects'), exist_ok=True)
        lease_table.LEASE_FILE = os.path.join(sub, 'leases.tsv')
        lease_table.LOCK_FILE = lease_table.LEASE_FILE + '.lock'
        for i in range(k):
            lease_table.acquire(os.path.join(sub, f'other{i}.py'), f'X{i}', ttl=3600)
        target = os.path.join(sub, 'target.py')
        with open(target, 'w') as f:
            f.write('x')
        code = (f"import time\n"
                f"ts=[]\n"
                f"for i in range({iters}):\n"
                f"    t=time.perf_counter()\n"
                f"    open({target!r}, 'w').write('y')\n"
                f"    ts.append(time.perf_counter()-t)\n"
                f"import statistics\n"
                f"print(statistics.mean(ts)*1e6, statistics.stdev(ts)*1e6)\n")
        row = {'leases': k}
        for gated in (False, True):
            proc = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True,
                                  env=_env(sub, 'W', gated))
            mean, sd = proc.stdout.split()
            row['on_us' if gated else 'off_us'] = float(mean)
            row['on_sd' if gated else 'off_sd'] = float(sd)
        row['overhead_us'] = row['on_us'] - row['off_us']
        row['ratio'] = row['on_us'] / row['off_us']
        rows.append(row)
    return rows


def ttl(work: str) -> dict:
    sub = os.path.join(work, 'ttl')
    os.makedirs(sub, exist_ok=True)
    os.makedirs(os.path.join(sub, 'rejects'), exist_ok=True)
    lease_table.LEASE_FILE = os.path.join(sub, 'leases.tsv')
    lease_table.LOCK_FILE = lease_table.LEASE_FILE + '.lock'
    target = os.path.join(sub, 'leased.py')
    with open(target, 'w') as f:
        f.write('a')
    lease_table.acquire(target, 'A', ttl=2)
    early = _write(sub, target, 'B', 'b-early', True)
    time.sleep(2.3)
    late = _write(sub, target, 'B', 'b-late', True)
    with open(target) as f:
        final = f.read()
    return {'early_admitted': early['ok'], 'late_admitted': late['ok'], 'final': final,
            'ttl_seconds': 2, 'late_after_seconds': 2.3}


def main():
    out = os.path.join(os.path.dirname(CFS_DIR), 'results', 'stress')
    os.makedirs(out, exist_ok=True)
    work = SCRATCH
    os.makedirs(work, exist_ok=True)
    result = {'scratch': work, 'concurrency': concurrency(work), 'lease_scaling': lease_scaling(work), 'ttl': ttl(work),
              'evidence': 'process-level stress against the real LD_PRELOAD gate'}
    with open(os.path.join(out, 'stress.json'), 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
