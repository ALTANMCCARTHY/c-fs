#!/usr/bin/env python3
"""Paired real-write matrix for directly returned nested callable contracts.

All four arms use the same stable LD_PRELOAD gate in isolated output trees.
No stable/ACK1/ACK2 source, frozen result or submission candidate is modified.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone, timedelta
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import statistics
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT.parent
sys.path.insert(0, str(ROOT))
from pipeline.symbol_gate import SYMBOL_DIFF, SYMBOL_SO, _fresh, _lease, _release  # noqa: E402

ACK1_DIFF = ROOT / 'cfs' / 'symbol' / 'symbol_diff_ack1.py'
ACK2_DIFF = ROOT / 'cfs' / 'symbol' / 'symbol_diff_ack2.py'
ACK3_DIFF = ROOT / 'cfs' / 'symbol' / 'symbol_diff_ack3.py'
SEED = 2026120921
REPS = 12
F = 'def api(a, b):\n    return a + b\n'


def case(name, symbol, before, after, expected, family):
    return {'name': name, 'symbol': symbol, 'before': before, 'after': after,
            'expected': expected, 'family': family}


PRIVATE = '''def api(a, b):
    def helper(x):
        return x
    return a + b
'''
PRIVATE_PARAM = '''def api(a, b):
    def helper(x, y):
        return x + y
    return a + b
'''
PRIVATE_ASYNC = '''def api(a, b):
    async def helper(x):
        return x
    return a + b
'''
PRIVATE_DECORATOR = '''def api(a, b):
    @trace
    def helper(x):
        return x
    return a + b
'''
RETURNED = '''def api(a, b):
    def inner(x):
        return x + a
    return inner
'''
RETURNED_PARAM = '''def api(a, b):
    def inner(x, y):
        return x + y + a
    return inner
'''
RETURNED_BODY = '''def api(a, b):
    def inner(x):
        return a + x
    return inner
'''
RETURNED_DOC = '''def api(a, b):
    def inner(x):
        """returned callable documentation"""
        return x + a
    return inner
'''
RETURNED_ASYNC = '''def api(a, b):
    async def inner(x):
        return x + a
    return inner
'''
RETURNED_DECORATED = '''def api(a, b):
    @trace
    def inner(x):
        return x + a
    return inner
'''
METHOD_RETURNED = '''class Widget:
    def api(self, value):
        def inner(x):
            return x + value
        return inner
'''
METHOD_RETURNED_PARAM = '''class Widget:
    def api(self, value):
        def inner(x, y):
            return x + y + value
        return inner
'''
METHOD_PRIVATE = '''class Widget:
    def api(self, value):
        def helper(x):
            return x
        return value
'''
METHOD_PRIVATE_PARAM = '''class Widget:
    def api(self, value):
        def helper(x, y):
            return x + y
        return value
'''
CONDITIONAL = '''def api(flag):
    def inner(x):
        return x
    if flag:
        return inner
    return None
'''
CONDITIONAL_PARAM = '''def api(flag):
    def inner(x, y):
        return x + y
    if flag:
        return inner
    return None
'''

CASES = [
    case('function-body-only', 'api', F, 'def api(a, b):\n    return b + a\n', 'admit', 'compatible'),
    case('private-helper-body-only', 'api', PRIVATE, PRIVATE.replace('return x\n    return a', 'return x + 1\n    return a'), 'admit', 'compatible'),
    case('private-helper-added-parameter', 'api', PRIVATE, PRIVATE_PARAM, 'admit', 'compatible'),
    case('private-helper-sync-to-async', 'api', PRIVATE, PRIVATE_ASYNC, 'admit', 'compatible'),
    case('private-helper-decorator-added', 'api', PRIVATE, PRIVATE_DECORATOR, 'admit', 'compatible'),
    case('returned-helper-body-only', 'api', RETURNED, RETURNED_BODY, 'admit', 'compatible'),
    case('returned-helper-docstring-only', 'api', RETURNED, RETURNED_DOC, 'admit', 'compatible'),
    case('factory-other-private-helper-added-parameter', 'api', RETURNED.replace('    return inner\n', '    def helper(z):\n        return z\n    return inner\n'), RETURNED.replace('    return inner\n', '    def helper(z, extra):\n        return z + extra\n    return inner\n'), 'admit', 'compatible'),
    case('method-private-helper-added-parameter', 'Widget', METHOD_PRIVATE, METHOD_PRIVATE_PARAM, 'admit', 'compatible'),
    case('method-returned-helper-body-only', 'Widget', METHOD_RETURNED, METHOD_RETURNED.replace('return x + value', 'return value + x'), 'admit', 'compatible'),
    case('unleased-factory-returned-parameter', 'other', RETURNED, RETURNED_PARAM, 'admit', 'unleased_control'),
    case('unleased-method-factory-returned-parameter', 'Other', METHOD_RETURNED, METHOD_RETURNED_PARAM, 'admit', 'unleased_control'),
    case('function-added-parameter', 'api', F, 'def api(a, b, c):\n    return a + b\n', 'deny', 'signature'),
    case('function-sync-to-async', 'api', F, 'async def api(a, b):\n    return a + b\n', 'deny', 'callable_kind'),
    case('function-decorator-added', 'api', F, '@trace\n' + F, 'deny', 'decorator_function'),
    case('returned-helper-added-parameter', 'api', RETURNED, RETURNED_PARAM, 'deny', 'returned_nested_signature'),
    case('returned-helper-return-annotation-changed', 'api', RETURNED.replace('def inner(x):', 'def inner(x) -> int:'), RETURNED.replace('def inner(x):', 'def inner(x) -> str:'), 'deny', 'returned_nested_signature'),
    case('returned-helper-sync-to-async', 'api', RETURNED, RETURNED_ASYNC, 'deny', 'returned_nested_kind'),
    case('returned-helper-async-to-sync', 'api', RETURNED_ASYNC, RETURNED, 'deny', 'returned_nested_kind'),
    case('returned-helper-decorator-added', 'api', RETURNED, RETURNED_DECORATED, 'deny', 'returned_nested_decorator'),
    case('returned-helper-decorator-argument-changed', 'api', RETURNED.replace('def inner', '@trace(level=1)\n    def inner'), RETURNED.replace('def inner', '@trace(level=2)\n    def inner'), 'deny', 'returned_nested_decorator'),
    case('returned-helper-decorator-order-changed', 'api', RETURNED.replace('def inner', '@trace\n    @audit\n    def inner'), RETURNED.replace('def inner', '@audit\n    @trace\n    def inner'), 'deny', 'returned_nested_decorator'),
    case('returned-helper-exposure-removed', 'api', RETURNED, RETURNED.replace('return inner', 'return None'), 'deny', 'returned_nested_exposure'),
    case('private-helper-becomes-returned', 'api', RETURNED.replace('return inner', 'return None'), RETURNED, 'deny', 'returned_nested_exposure'),
    case('method-returned-helper-added-parameter', 'Widget', METHOD_RETURNED, METHOD_RETURNED_PARAM, 'deny', 'returned_nested_signature'),
    case('method-returned-helper-decorator-added', 'Widget', METHOD_RETURNED, METHOD_RETURNED.replace('def inner', '@trace\n        def inner'), 'deny', 'returned_nested_decorator'),
    case('conditional-returned-helper-added-parameter', 'api', CONDITIONAL, CONDITIONAL_PARAM, 'deny', 'returned_nested_signature'),
    case('parse-error', 'api', F, 'def api(:\n', 'deny', 'parse_failure'),
]
ARMS = {'stable': SYMBOL_DIFF, 'ack1': ACK1_DIFF, 'ack2': ACK2_DIFF, 'ack3': ACK3_DIFF}
RETURNED_CASES = [c['name'] for c in CASES if c['family'].startswith('returned_nested_')]
PREDICTED_MISSES = {
    'stable': ['function-sync-to-async', 'function-decorator-added'] + RETURNED_CASES,
    'ack1': ['function-decorator-added'] + RETURNED_CASES,
    'ack2': RETURNED_CASES,
    'ack3': [],
}
IMMUTABLE_ANCHORS = {
    'experiments/cfs/symbol/symbol_diff.py': '02ef442de6384dc65b1bb175c3aa80e26de80673766d139f117f2a8ba91729d4',
    'experiments/cfs/symbol/symbol_diff_ack1.py': '2bae31b5194ea57cafbacfb7d2a497d23e886350b1efb74f71618cf8952d0d5e',
    'experiments/cfs/symbol/symbol_diff_ack2.py': '6cf719b894cc67647a1b35daddc6e641651fe3fb5462b236fce283f6e56a66d7',
    'experiments/cfs/symbol/writegate_symbol.so': '3e58d0312216b68aed7f97ab59394dbc479d79bf78dbc634a890a06569a1aab2',
    'experiments/results/ast_contract_semantics_ack1/runs.jsonl': 'aac301dc1565f75be4cda3e7bc79560ebe0e72d1b38f7e8667288b90d2d08cfc',
    'experiments/results/ast_decorator_semantics_ack2/runs.jsonl': '8cfa12e8c4c149c0d1d763032d9a2a42309dddf71ccfecef3499dfc053f29231',
    'experiments/results/protocol_baseline_study/runs.jsonl': '9b0b8e3dd41640ebf34e4093ea237f3c24b5519e026defae90072a5d35b48e6d',
    'experiments/results/simulation_domestic16/simulated_records.jsonl': '2327514ae5e1ed315a627977e3deacbf7097c0aa310a218adbe64159b7f3cf80',
    'paper/issta27/main.pdf': '4e6b844eaa8b1c5c4e3afb691ddf554934fcc8232ffa8ef0a63b4853d74f2ec9',
    'paper/sais27/main.pdf': 'ef9af513e6b55139b6f63266b306abf13a0a64f66afb8e734720580b3df80b64',
    'SAIS2027_匿名复现包_candidate.zip': '41b14a805995f1a34593de4d5296aeaf54eafbff6ae4c52bd15bc81763c7b7ef',
    'ISSTA2027_匿名复现包_candidate.zip': 'aa57a326e58bc97d56a70a9317380d2d5e1edb78f14724dcb93bc87adce41ff8',
}
WORKING_ANCHORS = ['paper/main.pdf', 'paper/main.tex', '论文初稿_零配合多Agent写时协调.md']


def now():
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha_text(text):
    return sha_bytes(text.encode())


def sha_file(path):
    return sha_bytes(Path(path).read_bytes())


def schedule(cases, seed, reps):
    rng = random.Random(seed)
    result = []
    for rep in range(reps):
        shuffled = list(cases)
        rng.shuffle(shuffled)
        for c in shuffled:
            arms = list(ARMS)
            rng.shuffle(arms)
            result.append({'rep': rep, 'case': c['name'], 'arms': arms})
    return result


def gate_env(work, differ):
    return dict(os.environ, WG_AGENT='B', WG_LEASES=str(work / 'leases.tsv'),
                WG_REJECT_DIR=str(work / 'rejects'), WG_LOG=str(work / 'audit.log'),
                WG_SYMBOL_DIFF=str(differ), LD_PRELOAD=str(SYMBOL_SO))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--reps', type=int, default=REPS)
    ap.add_argument('--seed', type=int, default=SEED)
    ap.add_argument('--mode', choices=['development', 'formal', 'smoke'], default='formal')
    ap.add_argument('--cases', help='comma-separated development subset; formal requires all cases')
    args = ap.parse_args()
    if args.reps < 1:
        raise SystemExit('reps must be positive')
    selected = list(CASES)
    if args.cases:
        names = args.cases.split(',')
        unknown = set(names) - {c['name'] for c in CASES}
        if unknown or len(set(names)) != len(names):
            raise SystemExit(f'unknown or duplicate cases: {sorted(unknown)}')
        selected = [c for c in CASES if c['name'] in names]
    if args.mode == 'formal' and (args.cases or args.reps != REPS or args.seed != SEED):
        raise SystemExit('formal mode requires all cases, reps=12 and seed=2026120921')
    immutable_before = {rel: sha_file(PROJECT / rel) for rel in IMMUTABLE_ANCHORS}
    if immutable_before != IMMUTABLE_ANCHORS:
        raise SystemExit('immutable anchor mismatch; refusing to start')
    working_before = {rel: sha_file(PROJECT / rel) for rel in WORKING_ANCHORS}
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=False)
    sched = schedule(selected, args.seed, args.reps)
    prereg = {
        'schema': 'ast-nested-factory-prereg-v1', 'created_at': now(), 'mode': args.mode,
        'seed': args.seed, 'repetitions_per_case_arm': args.reps,
        'arms': {k: str(v) for k, v in ARMS.items()}, 'gate': str(SYMBOL_SO),
        'cases': selected, 'schedule': sched,
        'planned_real_gated_writes': len(selected) * len(ARMS) * args.reps,
        'contract_scope': 'ACK3=ACK2 plus lexical projection of direct nested functions whose names are directly returned by their leased outer callable; private local helpers remain implementation details',
        'excluded_semantics': ['aliased returns', 'container returns', 'higher-order runtime equivalence', 'decorator dynamic rewriting', 'other languages'],
        'predicted_missed_refusals': {k: [n for n in v if any(c['name'] == n for c in selected)] for k, v in PREDICTED_MISSES.items()},
        'ack3_success_criterion': 'zero semantic missed refusals, zero false refusals, zero direct/gate mismatches, and parse failures closed',
        'roles': {'stable': 'frozen behavioral control', 'ack1': 'unpromoted callable-kind control', 'ack2': 'unpromoted decorator control', 'ack3': 'unpromoted returned-nested candidate'},
        'immutable_anchors': IMMUTABLE_ANCHORS,
        'working_anchors_before': working_before,
        'evidence': f'{args.mode} mechanism measurements from real LD_PRELOAD writes; not surrogate, replay, simulation, or real-agent evidence',
        'real_agent_results': None,
    }
    prereg_path = out / 'PREREGISTRATION.json'
    prereg_path.write_text(json.dumps(prereg, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    raw_path = out / 'runs.jsonl'
    counts = {a: {'writes': 0, 'missed_refusals': 0, 'false_refusals': 0,
                  'unexpected_final': 0, 'direct_gate_mismatches': 0} for a in ARMS}
    per_case = {a: {} for a in ARMS}
    latencies = {a: [] for a in ARMS}
    try:
        with raw_path.open('x', encoding='utf-8') as raw:
            for pair_index, item in enumerate(sched):
                c = next(c for c in selected if c['name'] == item['case'])
                for order_index, arm in enumerate(item['arms']):
                    run_id = f"r{item['rep']:02d}-{pair_index:03d}-{order_index}-{arm}"
                    work = Path(_fresh(str(out / 'runs' / run_id)))
                    target, candidate = work / 'contract.py', work / 'candidate.py'
                    before, after = c['before'], c['after']
                    target.write_text(before, encoding='utf-8')
                    candidate.write_text(after, encoding='utf-8')
                    differ = ARMS[arm]
                    direct = subprocess.run([sys.executable, str(differ), str(target), str(candidate), c['symbol']],
                                            capture_output=True, text=True, cwd=work, timeout=30)
                    try:
                        direct_payload = json.loads(direct.stdout.strip().splitlines()[-1])
                    except Exception:
                        direct_payload = {'unparsed_stdout': direct.stdout}
                    token = _lease(str(target), symbols=c['symbol'])
                    code = f"with open({str(target)!r}, 'w', encoding='utf-8') as f:\n    f.write({after!r})"
                    started = time.perf_counter()
                    proc = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True,
                                          env=gate_env(work, differ), cwd=work, timeout=30)
                    elapsed = time.perf_counter() - started
                    final = target.read_text(encoding='utf-8')
                    ideal = after if c['expected'] == 'admit' else before
                    rejects = len(list((work / 'rejects').glob('*.json')))
                    direct_decision = direct_payload.get('decision')
                    observed = 'admit' if final == after and before != after else 'deny' if final == before else 'unexpected'
                    row = {
                        'run_id': run_id, 'timestamp': now(), 'rep': item['rep'],
                        'pair_index': pair_index, 'order_index': order_index,
                        'case': c['name'], 'family': c['family'], 'arm': arm,
                        'leased_symbol': c['symbol'], 'expected': c['expected'],
                        'before_sha256': sha_text(before), 'after_sha256': sha_text(after),
                        'final_sha256': sha_text(final), 'target': str(target),
                        'direct_returncode': direct.returncode, 'direct_decision': direct_decision,
                        'direct_payload': direct_payload, 'direct_stderr': direct.stderr,
                        'write_returncode': proc.returncode, 'write_stdout': proc.stdout,
                        'write_stderr': proc.stderr, 'latency_s': elapsed,
                        'reject_records': rejects, 'observed_decision': observed,
                        'final_matches_ideal': final == ideal,
                        'missed_refusal': c['expected'] == 'deny' and final == after,
                        'false_refusal': c['expected'] == 'admit' and final != after,
                        'unexpected_final': final not in (before, after),
                        'direct_gate_mismatch': direct_decision in ('admit', 'deny') and direct_decision != observed,
                    }
                    try:
                        _release(str(target), token)
                        row['release_error'] = None
                    except Exception as exc:
                        row['release_error'] = f'{type(exc).__name__}: {exc}'
                    raw.write(json.dumps(row, ensure_ascii=False) + '\n')
                    raw.flush()
                    os.fsync(raw.fileno())
                    cc = counts[arm]
                    cc['writes'] += 1
                    for key in ('missed_refusals', 'false_refusals', 'unexpected_final', 'direct_gate_mismatches'):
                        source = 'direct_gate_mismatch' if key == 'direct_gate_mismatches' else key[:-1] if key.endswith('s') else key
                        cc[key] += int(bool(row[source]))
                    pc = per_case[arm].setdefault(c['name'], {'writes': 0, 'missed_refusals': 0, 'false_refusals': 0, 'final_matches_ideal': 0})
                    pc['writes'] += 1
                    pc['missed_refusals'] += int(row['missed_refusal'])
                    pc['false_refusals'] += int(row['false_refusal'])
                    pc['final_matches_ideal'] += int(row['final_matches_ideal'])
                    latencies[arm].append(elapsed)
    except Exception:
        (out / 'FAILED.txt').write_text('Matrix interrupted; partial raw JSONL and this marker are retained.\n', encoding='utf-8')
        raise
    immutable_after = {rel: sha_file(PROJECT / rel) for rel in IMMUTABLE_ANCHORS}
    working_after = {rel: sha_file(PROJECT / rel) for rel in WORKING_ANCHORS}
    rows = [json.loads(line) for line in raw_path.read_text(encoding='utf-8').splitlines() if line]
    for arm in ARMS:
        ar = [r for r in rows if r['arm'] == arm]
        counts[arm]['semantic_denial_cases'] = sum(r['family'] != 'parse_failure' and r['expected'] == 'deny' for r in ar)
        counts[arm]['compatible_or_unleased_admit_cases'] = sum(r['expected'] == 'admit' for r in ar)
        counts[arm]['parse_failure_cases'] = sum(r['family'] == 'parse_failure' for r in ar)
        counts[arm]['release_errors'] = sum(r['release_error'] is not None for r in ar)
    ack3_rows = [r for r in rows if r['arm'] == 'ack3']
    success = all(r['final_matches_ideal'] and not r['direct_gate_mismatch'] and not r['unexpected_final'] and r['release_error'] is None for r in ack3_rows)
    summary = {
        'schema': 'ast-nested-factory-formal-v1' if args.mode == 'formal' else f'ast-nested-factory-{args.mode}-v1',
        'generated_at': now(), 'mode': args.mode, 'seed': args.seed,
        'repetitions_per_case_arm': args.reps, 'cases': len(selected),
        'real_gated_writes': len(rows), 'counts': counts, 'per_case': per_case,
        'latency_ms_median': {a: statistics.median(v) * 1000 for a, v in latencies.items()},
        'predicted_missed_refusals': prereg['predicted_missed_refusals'],
        'observed_miss_cases': {a: sorted(k for k, v in per_case[a].items() if v['missed_refusals']) for a in ARMS},
        'ack3_success_criterion_met': success,
        'shadow_leftovers': [str(p) for p in out.rglob('*') if '.cfs-shadow-' in p.name],
        'versions': {'python': sys.version, 'platform': platform.platform(), 'libc': platform.libc_ver()},
        'source_hashes': {'runner': sha_file(Path(__file__)), 'stable_diff': sha_file(SYMBOL_DIFF),
                          'ack1_diff': sha_file(ACK1_DIFF), 'ack2_diff': sha_file(ACK2_DIFF),
                          'ack3_diff': sha_file(ACK3_DIFF), 'stable_gate': sha_file(SYMBOL_SO),
                          'preregistration': sha_file(prereg_path), 'raw': sha_file(raw_path)},
        'immutable_anchors_before': immutable_before, 'immutable_anchors_after': immutable_after,
        'working_anchors_before': working_before, 'working_anchors_after': working_after,
        'frozen_anchors_unchanged': immutable_before == immutable_after == IMMUTABLE_ANCHORS and working_before == working_after,
        'ack1_promoted': False, 'ack2_promoted': False, 'ack3_promoted': False,
        'candidate_or_frozen_raw_modified': False,
        'statistical_scope': 'randomized repeated blocks assess deterministic robustness only; they are not independent tasks or inferential samples',
        'evidence': prereg['evidence'],
        'real_agent_results': {'execution_ready': False, 'cir': None, 'delta': None, 'pi': None,
                               'pi_obs': None, 'wall': None, 'tail': None, 'throughput': None, 'tokens': None},
    }
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
