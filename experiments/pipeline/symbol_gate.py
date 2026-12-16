"""End-to-end validation of the copy-on-write symbol gate."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import statistics
import subprocess
import sys
import time

from .granularity import BASE, SCENARIOS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SYMBOL_DIR = os.path.join(ROOT, 'cfs', 'symbol')
SYMBOL_SO = os.path.join(SYMBOL_DIR, 'writegate_symbol.so')
SYMBOL_DIFF = os.path.join(SYMBOL_DIR, 'symbol_diff.py')
PATH_SO = os.path.join(ROOT, 'cfs', 'writegate_lease.so')
sys.path.insert(0, SYMBOL_DIR)
import symbol_lease_table  # noqa: E402


def _lease(path, owner='A', symbols='api', ttl=600):
    symbol_lease_table.LEASE_FILE = os.path.join(os.path.dirname(path), 'leases.tsv')
    symbol_lease_table.LOCK_FILE = symbol_lease_table.LEASE_FILE + '.lock'
    return symbol_lease_table.acquire(path, owner, ttl, symbols)


def _release(path, token, owner='A'):
    return symbol_lease_table.release(path, owner, token=token)


def _env(work, gate, agent='B'):
    return dict(os.environ, WG_AGENT=agent, WG_LEASES=os.path.join(work, 'leases.tsv'),
                WG_REJECT_DIR=os.path.join(work, 'rejects'),
                WG_LOG=os.path.join(work, 'audit.log'),
                WG_SYMBOL_DIFF=SYMBOL_DIFF, LD_PRELOAD=gate)


def _write(work, target, content, gate, agent='B', explicit=True):
    if explicit:
        code = f"with open({target!r}, 'w', encoding='utf-8') as f:\n    f.write({content!r})"
    else:
        code = f"open({target!r}, 'w', encoding='utf-8').write({content!r})"
    t0 = time.perf_counter()
    p = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True,
                       env=_env(work, gate, agent), cwd=work)
    return {'returncode': p.returncode, 'latency_s': time.perf_counter() - t0,
            'stderr': p.stderr[-1000:]}


def _fresh(work):
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(os.path.join(work, 'rejects'), exist_ok=True)
    return work


def _reject_count(work):
    d = os.path.join(work, 'rejects')
    return len([f for f in os.listdir(d) if f.endswith('.json')]) if os.path.isdir(d) else 0


def run_matrix(out):
    rows = []
    for idx, (name, new_src, expected) in enumerate(SCENARIOS):
        row = {'scenario': name, 'expected': expected}
        for arm, gate, symbols in (('symbol', SYMBOL_SO, 'api'), ('path', PATH_SO, '*')):
            work = os.path.join(out, f's{idx}-{arm}')
            _fresh(work)
            target = os.path.join(work, 'contract.py')
            with open(target, 'w') as f:
                f.write(BASE)
            lease_token = _lease(target, symbols=symbols)
            result = _write(work, target, new_src, gate)
            with open(target) as f:
                final = f.read()
            correct_final = final == (new_src if expected == 'admit' and arm == 'symbol' else BASE)
            row[arm] = {
                'returncode': result['returncode'],
                'final_matches_expected': correct_final,
                'target_changed': final != BASE,
                'reject_records': _reject_count(work),
                'stderr_tail': result['stderr'].strip().splitlines()[-1:] if result['stderr'] else [],
            }
            _release(target, lease_token)
        row['symbol_correct'] = ((row['symbol']['target_changed'] if expected == 'admit'
                                  else not row['symbol']['target_changed'])
                                 and row['symbol']['final_matches_expected'])
        row['path_correct'] = (not row['path']['target_changed'] if expected == 'deny'
                               else not row['path']['target_changed'])
        rows.append(row)
    return rows


def run_regressions(out):
    results = {}
    # A caller that ignores the implicit close result must still not change the target.
    work = os.path.join(out, 'implicit-close')
    _fresh(work)
    target = os.path.join(work, 'contract.py')
    with open(target, 'w') as f:
        f.write(BASE)
    lease_token = _lease(target, symbols='api')
    conflict = BASE.replace('def api(a, b):', 'def api(a, b, c):')
    r = _write(work, target, conflict, SYMBOL_SO, explicit=False)
    with open(target) as f:
        final = f.read()
    results['implicit_close'] = {'returncode': r['returncode'], 'target_unchanged': final == BASE,
                                 'reject_records': _reject_count(work)}
    _release(target, lease_token)

    # Parse failure fails closed.
    work = os.path.join(out, 'parse-error')
    _fresh(work)
    target = os.path.join(work, 'contract.py')
    with open(target, 'w') as f:
        f.write(BASE)
    lease_token = _lease(target, symbols='api')
    r = _write(work, target, 'def api(:\n', SYMBOL_SO)
    with open(target) as f:
        final = f.read()
    results['parse_error'] = {'returncode': r['returncode'], 'target_unchanged': final == BASE,
                              'reject_records': _reject_count(work)}
    _release(target, lease_token)

    # Atomic rename is checked before commit.
    for name, new_src in (('rename-compatible', BASE + '\n# ok\n'),
                          ('rename-conflict', conflict)):
        work = os.path.join(out, name)
        _fresh(work)
        target = os.path.join(work, 'contract.py')
        candidate = os.path.join(work, 'candidate.py')
        with open(target, 'w') as f:
            f.write(BASE)
        with open(candidate, 'w') as f:
            f.write(new_src)
        lease_token = _lease(target, symbols='api')
        code = f"import os; os.replace({candidate!r}, {target!r})"
        p = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True,
                           env=_env(work, SYMBOL_SO), cwd=work)
        with open(target) as f:
            final = f.read()
        results[name] = {'returncode': p.returncode, 'final_matches_expected': final == new_src,
                         'target_unchanged': final == BASE, 'candidate_exists': os.path.exists(candidate),
                         'reject_records': _reject_count(work)}
        _release(target, lease_token)

    # A shell writer may inherit a shadow fd across fork/exec. Both the
    # conflicting and compatible directions must reach a final verdict.
    for name, new_src in (('exec-redirect-compatible', BASE.replace('return a + b', 'return b + a')),
                          ('exec-redirect-conflict', conflict)):
        work = os.path.join(out, name)
        _fresh(work)
        target = os.path.join(work, 'contract.py')
        with open(target, 'w') as f:
            f.write(BASE)
        lease_token = _lease(target, symbols='api')
        b64 = base64.b64encode(new_src.encode()).decode()
        p = subprocess.run(['bash', '-c', f'printf %s {b64} | base64 -d > {target}'],
                           capture_output=True, text=True, env=_env(work, SYMBOL_SO), cwd=work)
        with open(target) as f:
            final = f.read()
        results[name] = {'returncode': p.returncode,
                         'final_matches_expected': final == new_src,
                         'target_unchanged': final == BASE,
                         'reject_records': _reject_count(work)}
        _release(target, lease_token)

    # Owner writes and unleased writes remain untouched by mediation.
    for name, agent, leased in (('owner-write', 'A', True), ('unleased-write', 'B', False)):
        work = os.path.join(out, name)
        _fresh(work)
        target = os.path.join(work, 'contract.py')
        with open(target, 'w') as f:
            f.write(BASE)
        if leased:
            lease_token = _lease(target, symbols='api')
        new_src = BASE.replace('def api(a, b):', 'def api(a, b, c):')
        r = _write(work, target, new_src, SYMBOL_SO, agent=agent)
        with open(target) as f:
            final = f.read()
        results[name] = {'returncode': r['returncode'], 'committed': final == new_src,
                         'reject_records': _reject_count(work)}
        if leased:
            _release(target, lease_token)

    # No stale shadow files may remain after commit or refusal.
    leftovers = []
    for dp, _, fn in os.walk(out):
        leftovers += [os.path.join(dp, f) for f in fn if '.cfs-shadow-' in f]
    results['shadow_cleanup'] = {'leftovers': leftovers}
    return results


def benchmark(out, iterations=40):
    work = os.path.join(out, 'benchmark')
    _fresh(work)
    target = os.path.join(work, 'contract.py')
    with open(target, 'w') as f:
        f.write(BASE)
    lease_token = _lease(target, symbols='api')
    compatible = BASE.replace('return a + b', 'return b + a')
    rows = {}
    for arm, gate in (('no-gate', None), ('symbol-gate', SYMBOL_SO)):
        env = _env(work, gate, 'B') if gate else dict(os.environ)
        code = ("import json, time\n"
                f"ts=[]\nfor i in range({iterations}):\n"
                "    t=time.perf_counter()\n"
                f"    with open({target!r}, 'w') as f: f.write({compatible!r})\n"
                "    ts.append((time.perf_counter()-t)*1e3)\n"
                "print(json.dumps(ts))")
        p = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True,
                           env=env, cwd=work)
        if p.returncode:
            raise RuntimeError(p.stderr)
        values = [float(x) for x in json.loads(p.stdout)]
        ordered = sorted(values)
        rows[arm] = {'mean_ms': statistics.mean(values), 'sd_ms': statistics.stdev(values),
                     'median_ms': statistics.median(values),
                     'iqr_ms': [ordered[len(ordered)//4], ordered[(3*len(ordered))//4]],
                     'iterations': iterations, 'raw_ms': values}
    rows['added_ms'] = rows['symbol-gate']['mean_ms'] - rows['no-gate']['mean_ms']
    rows['added_median_ms'] = rows['symbol-gate']['median_ms'] - rows['no-gate']['median_ms']
    _release(target, lease_token)
    return rows


def main():
    out = os.path.abspath(os.environ.get('CFS_SYMBOL_OUT', os.path.join(ROOT, 'results', 'symbol_gate')))
    os.makedirs(out, exist_ok=True)
    matrix = run_matrix(out)
    regressions = run_regressions(out)
    bench = benchmark(out)
    def file_hash(path):
        with open(path, 'rb') as hf:
            return hashlib.sha256(hf.read()).hexdigest()
    summary = {
        'metadata': {'python': sys.version, 'platform': sys.platform,
                     'symbol_so_sha256': file_hash(SYMBOL_SO), 'symbol_diff_sha256': file_hash(SYMBOL_DIFF)},
        'n_scenarios': len(matrix),
        'symbol_correct': sum(r['symbol_correct'] for r in matrix),
        'symbol_false_refusals': sum(r['expected'] == 'admit' and not r['symbol_correct'] for r in matrix),
        'symbol_missed_conflicts': sum(r['expected'] == 'deny' and not r['symbol_correct'] for r in matrix),
        'path_false_refusals': sum(r['expected'] == 'admit' and r['path']['returncode'] != 0 for r in matrix),
        'regressions': regressions,
        'benchmark': bench,
        'matrix': matrix,
        'evidence': 'real LD_PRELOAD COW shadow + real AST parsing; no LLM agents',
    }
    with open(os.path.join(out, 'symbol_gate.json'), 'w', encoding='utf-8') as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print(json.dumps({k: v for k, v in summary.items() if k != 'matrix'}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
