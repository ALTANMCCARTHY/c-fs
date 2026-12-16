#!/usr/bin/env python3
"""Paired real-write matrix for bounded indirect/transitive callable returns.

Five arms share the stable LD_PRELOAD gate and isolated output trees. ACK4 is
unpromoted; all historical sources/raw and submission candidates stay frozen.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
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
ACK4_DIFF = ROOT / 'cfs' / 'symbol' / 'symbol_diff_ack4.py'
SEED = 2026120923
REPS = 12
F = 'def api(a, b):\n    return a + b\n'
PRIVATE = '''def api(a, b):
    def helper(x):
        return x
    return a + b
'''
RETURNED = '''def api(a, b):
    def inner(x):
        return x + a
    return inner
'''
ALIASED = RETURNED.replace('    return inner\n', '    alias = inner\n    return alias\n')
ALIAS_CHAIN = RETURNED.replace('    return inner\n', '    first = inner\n    second = first\n    return second\n')
LIST_RETURN = RETURNED.replace('return inner', 'return [inner]')
TUPLE_RETURN = RETURNED.replace('return inner', 'return (inner,)')
DICT_RETURN = RETURNED.replace('return inner', "return {'fn': inner}")
NESTED_CONTAINER = RETURNED.replace('return inner', "return {'handlers': [inner]}")
GRAND = '''def api():
    def child():
        def grand(x):
            return x
        return grand
    return child
'''
GREAT_GRAND = '''def api():
    def child():
        def grand():
            def leaf(x):
                return x
            return leaf
        return grand
    return child
'''
ALIASED_GRAND = GRAND.replace('        return grand\n', '        alias = grand\n        return alias\n')
CONTAINER_GRAND = GRAND.replace('return grand', 'return [grand]')
METHOD_GRAND = '''class Widget:
    def api(self):
        def child():
            def grand(x):
                return x
            return child
'''
# Correct the method's outer exposure without hiding the lexical construction.
METHOD_GRAND = METHOD_GRAND.replace('            return child\n', '            return grand\n        return child\n')
ALIAS_TARGET = '''def api():
    def first(x):
        return x
    def second(x, y):
        return x + y
    alias = first
    return alias
'''
LIST_ORDER = '''def api():
    def first(x):
        return x
    def second(x, y):
        return x + y
    return [first, second]
'''
EXPOSED_CHILD_PRIVATE = '''def api():
    def child():
        def helper(x):
            return x
        return None
    return child
'''


def case(name, symbol, before, after, expected, family):
    return {'name': name, 'symbol': symbol, 'before': before, 'after': after,
            'expected': expected, 'family': family}


def param(src, name='inner'):
    return src.replace(f'def {name}(x):', f'def {name}(x, y):')


CASES = [
    # Compatible and unleased controls.
    case('function-body-only', 'api', F, 'def api(a, b):\n    return b + a\n', 'admit', 'compatible'),
    case('private-helper-added-parameter', 'api', PRIVATE, param(PRIVATE, 'helper'), 'admit', 'compatible'),
    case('private-alias-not-returned-added-parameter', 'api', ALIASED.replace('    return alias\n', '    return None\n'), param(ALIASED.replace('    return alias\n', '    return None\n')), 'admit', 'compatible'),
    case('direct-returned-body-only', 'api', RETURNED, RETURNED.replace('return x + a', 'return a + x'), 'admit', 'compatible'),
    case('aliased-return-body-only', 'api', ALIASED, ALIASED.replace('return x + a', 'return a + x'), 'admit', 'compatible'),
    case('alias-renamed-same-target', 'api', ALIASED, ALIASED.replace('alias', 'renamed'), 'admit', 'compatible'),
    case('direct-to-alias-same-target', 'api', RETURNED, ALIASED, 'admit', 'compatible'),
    case('container-return-body-only', 'api', LIST_RETURN, LIST_RETURN.replace('return x + a', 'return a + x'), 'admit', 'compatible'),
    case('container-noncallable-body-change', 'api', DICT_RETURN.replace("return {'fn': inner}", "return {'fn': inner, 'limit': 1}"), DICT_RETURN.replace("return {'fn': inner}", "return {'fn': inner, 'limit': 2}"), 'admit', 'compatible'),
    case('container-key-quote-style-only', 'api', DICT_RETURN, DICT_RETURN.replace("'fn'", '"fn"'), 'admit', 'compatible'),
    case('transitive-return-body-only', 'api', GRAND, GRAND.replace('return x\n', 'return x + 1\n'), 'admit', 'compatible'),
    case('exposed-child-private-helper-added-parameter', 'api', EXPOSED_CHILD_PRIVATE, param(EXPOSED_CHILD_PRIVATE, 'helper'), 'admit', 'compatible'),
    case('unleased-alias-added-parameter', 'other', ALIASED, param(ALIASED), 'admit', 'unleased_control'),
    case('unleased-grandchild-added-parameter', 'other', GRAND, param(GRAND, 'grand'), 'admit', 'unleased_control'),
    # Existing contract controls and direct-return ACK3 control.
    case('function-added-parameter', 'api', F, 'def api(a, b, c):\n    return a + b\n', 'deny', 'signature'),
    case('function-sync-to-async', 'api', F, 'async def api(a, b):\n    return a + b\n', 'deny', 'callable_kind'),
    case('function-decorator-added', 'api', F, '@trace\n' + F, 'deny', 'decorator_function'),
    case('direct-returned-added-parameter', 'api', RETURNED, param(RETURNED), 'deny', 'returned_nested_signature'),
    # Unique simple aliases.
    case('aliased-return-added-parameter', 'api', ALIASED, param(ALIASED), 'deny', 'alias_signature'),
    case('aliased-return-annotation-changed', 'api', ALIASED.replace('def inner(x):', 'def inner(x) -> int:'), ALIASED.replace('def inner(x):', 'def inner(x) -> str:'), 'deny', 'alias_signature'),
    case('aliased-return-sync-to-async', 'api', ALIASED, ALIASED.replace('def inner(x):', 'async def inner(x):'), 'deny', 'alias_kind'),
    case('aliased-return-decorator-added', 'api', ALIASED, ALIASED.replace('    def inner', '    @trace\n    def inner'), 'deny', 'alias_decorator'),
    case('alias-chain-added-parameter', 'api', ALIAS_CHAIN, param(ALIAS_CHAIN), 'deny', 'alias_signature'),
    case('alias-target-switched', 'api', ALIAS_TARGET, ALIAS_TARGET.replace('alias = first', 'alias = second'), 'deny', 'alias_exposure'),
    case('alias-exposure-removed', 'api', ALIASED, ALIASED.replace('return alias', 'return None'), 'deny', 'alias_exposure'),
    case('private-becomes-alias-returned', 'api', ALIASED.replace('return alias', 'return None'), ALIASED, 'deny', 'alias_exposure'),
    # Literal containers, including nested literal containers.
    case('list-return-added-parameter', 'api', LIST_RETURN, param(LIST_RETURN), 'deny', 'container_signature'),
    case('tuple-return-added-parameter', 'api', TUPLE_RETURN, param(TUPLE_RETURN), 'deny', 'container_signature'),
    case('dict-return-added-parameter', 'api', DICT_RETURN, param(DICT_RETURN), 'deny', 'container_signature'),
    case('nested-container-return-added-parameter', 'api', NESTED_CONTAINER, param(NESTED_CONTAINER), 'deny', 'container_signature'),
    case('list-return-position-changed', 'api', LIST_ORDER, LIST_ORDER.replace('[first, second]', '[second, first]'), 'deny', 'container_exposure'),
    case('dict-return-key-changed', 'api', DICT_RETURN, DICT_RETURN.replace("'fn'", "'callback'"), 'deny', 'container_exposure'),
    case('container-exposure-removed', 'api', LIST_RETURN, LIST_RETURN.replace('[inner]', '[]'), 'deny', 'container_exposure'),
    case('private-becomes-container-returned', 'api', LIST_RETURN.replace('[inner]', '[]'), LIST_RETURN, 'deny', 'container_exposure'),
    case('list-return-decorator-added', 'api', LIST_RETURN, LIST_RETURN.replace('    def inner', '    @trace\n    def inner'), 'deny', 'container_decorator'),
    # Transitive returns from exposed nested callables.
    case('grandchild-added-parameter', 'api', GRAND, param(GRAND, 'grand'), 'deny', 'transitive_signature'),
    case('grandchild-return-annotation-changed', 'api', GRAND.replace('def grand(x):', 'def grand(x) -> int:'), GRAND.replace('def grand(x):', 'def grand(x) -> str:'), 'deny', 'transitive_signature'),
    case('grandchild-sync-to-async', 'api', GRAND, GRAND.replace('def grand(x):', 'async def grand(x):'), 'deny', 'transitive_kind'),
    case('grandchild-decorator-added', 'api', GRAND, GRAND.replace('        def grand', '        @trace\n        def grand'), 'deny', 'transitive_decorator'),
    case('great-grandchild-added-parameter', 'api', GREAT_GRAND, param(GREAT_GRAND, 'leaf'), 'deny', 'transitive_signature'),
    case('aliased-grandchild-added-parameter', 'api', ALIASED_GRAND, param(ALIASED_GRAND, 'grand'), 'deny', 'transitive_signature'),
    case('container-grandchild-added-parameter', 'api', CONTAINER_GRAND, param(CONTAINER_GRAND, 'grand'), 'deny', 'transitive_signature'),
    case('transitive-exposure-removed', 'api', GRAND, GRAND.replace('return grand', 'return None'), 'deny', 'transitive_exposure'),
    case('method-grandchild-added-parameter', 'Widget', METHOD_GRAND, param(METHOD_GRAND, 'grand'), 'deny', 'transitive_signature'),
    case('parse-error', 'api', F, 'def api(:\n', 'deny', 'parse_failure'),
]
ARMS = {'stable': SYMBOL_DIFF, 'ack1': ACK1_DIFF, 'ack2': ACK2_DIFF,
        'ack3': ACK3_DIFF, 'ack4': ACK4_DIFF}
NEW_INDIRECT_CASES = [c['name'] for c in CASES if c['family'].startswith(('alias_', 'container_', 'transitive_'))]
PREDICTED_MISSES = {
    'stable': ['function-sync-to-async', 'function-decorator-added', 'direct-returned-added-parameter'] + NEW_INDIRECT_CASES,
    'ack1': ['function-decorator-added', 'direct-returned-added-parameter'] + NEW_INDIRECT_CASES,
    'ack2': ['direct-returned-added-parameter'] + NEW_INDIRECT_CASES,
    'ack3': NEW_INDIRECT_CASES,
    'ack4': [],
}
PREDICTED_FALSE_REFUSALS = {a: [] for a in ARMS}
PREDICTED_FALSE_REFUSALS['ack3'] = ['direct-to-alias-same-target']
IMMUTABLE_ANCHORS = {
    'experiments/cfs/symbol/symbol_diff.py': '02ef442de6384dc65b1bb175c3aa80e26de80673766d139f117f2a8ba91729d4',
    'experiments/cfs/symbol/symbol_diff_ack1.py': '2bae31b5194ea57cafbacfb7d2a497d23e886350b1efb74f71618cf8952d0d5e',
    'experiments/cfs/symbol/symbol_diff_ack2.py': '6cf719b894cc67647a1b35daddc6e641651fe3fb5462b236fce283f6e56a66d7',
    'experiments/cfs/symbol/symbol_diff_ack3.py': '769e9a7bca190944c353424b1f63099d540636589a5650b798ffdc36402a5344',
    'experiments/cfs/symbol/writegate_symbol.so': '3e58d0312216b68aed7f97ab59394dbc479d79bf78dbc634a890a06569a1aab2',
    'experiments/results/ast_contract_semantics_ack1/runs.jsonl': 'aac301dc1565f75be4cda3e7bc79560ebe0e72d1b38f7e8667288b90d2d08cfc',
    'experiments/results/ast_decorator_semantics_ack2/runs.jsonl': '8cfa12e8c4c149c0d1d763032d9a2a42309dddf71ccfecef3499dfc053f29231',
    'experiments/results/ast_nested_factory_ack3/runs.jsonl': '84b8b1dd998e53c6070dfbc092b86182de4ab5c1255cb8250ae220c331e9672a',
    'paper/main.pdf': '9b685c8f6e3101ca364791381a73e1094f765bcf2a684dbf0904c8f5a76f9d23',
    'paper/main.tex': 'bb354b9793980beaaada30f78354c6c0c16081b61349058e724bc7bb26fd5d53',
    'paper/issta27/main.pdf': '4e6b844eaa8b1c5c4e3afb691ddf554934fcc8232ffa8ef0a63b4853d74f2ec9',
    'paper/sais27/main.pdf': 'ef9af513e6b55139b6f63266b306abf13a0a64f66afb8e734720580b3df80b64',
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
        raise SystemExit('formal mode requires all cases, reps=12 and seed=2026120923')
    immutable_before = {rel: sha_file(PROJECT / rel) for rel in IMMUTABLE_ANCHORS}
    if immutable_before != IMMUTABLE_ANCHORS:
        raise SystemExit('immutable anchor mismatch; refusing to start')
    ack4_before = sha_file(ACK4_DIFF)
    working_before = {rel: sha_file(PROJECT / rel) for rel in WORKING_ANCHORS}
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=False)
    sched = schedule(selected, args.seed, args.reps)
    prereg = {
        'schema': 'ast-indirect-return-prereg-v1', 'created_at': now(), 'mode': args.mode,
        'seed': args.seed, 'repetitions_per_case_arm': args.reps,
        'arms': {k: str(v) for k, v in ARMS.items()}, 'gate': str(SYMBOL_SO),
        'cases': selected, 'schedule': sched,
        'planned_real_gated_writes': len(selected) * len(ARMS) * args.reps,
        'contract_scope': 'ACK4=ACK3 plus unique simple aliases, nested list/tuple and string-key dict literal returns, and transitive returns from exposed nested callables; private local helpers remain implementation details',
        'excluded_semantics': ['ambiguous or reassigned aliases', 'dynamic dict keys', 'call/comprehension/set/unpacking returns', 'arbitrary higher-order runtime equivalence', 'decorator dynamic rewriting', 'open-code classification', 'other languages'],
        'predicted_missed_refusals': {k: [n for n in v if any(c['name'] == n for c in selected)] for k, v in PREDICTED_MISSES.items()},
        'predicted_false_refusals': {k: [n for n in v if any(c['name'] == n for c in selected)] for k, v in PREDICTED_FALSE_REFUSALS.items()},
        'ack4_success_criterion': 'zero semantic missed refusals, zero false refusals, zero direct/gate mismatches, and parse failures closed',
        'roles': {'stable': 'frozen behavioral control', 'ack1': 'unpromoted callable-kind control', 'ack2': 'unpromoted decorator control', 'ack3': 'unpromoted direct-return control', 'ack4': 'unpromoted bounded indirect/transitive-return candidate'},
        'immutable_anchors': IMMUTABLE_ANCHORS, 'ack4_diff_sha256': ack4_before,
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
    ack4_rows = [r for r in rows if r['arm'] == 'ack4']
    success = all(r['final_matches_ideal'] and not r['direct_gate_mismatch'] and not r['unexpected_final'] and r['release_error'] is None for r in ack4_rows)
    summary = {
        'schema': 'ast-indirect-return-formal-v1' if args.mode == 'formal' else f'ast-indirect-return-{args.mode}-v1',
        'generated_at': now(), 'mode': args.mode, 'seed': args.seed,
        'repetitions_per_case_arm': args.reps, 'cases': len(selected),
        'real_gated_writes': len(rows), 'counts': counts, 'per_case': per_case,
        'latency_ms_median': {a: statistics.median(v) * 1000 for a, v in latencies.items()},
        'predicted_missed_refusals': prereg['predicted_missed_refusals'],
        'predicted_false_refusals': prereg['predicted_false_refusals'],
        'observed_miss_cases': {a: sorted(k for k, v in per_case[a].items() if v['missed_refusals']) for a in ARMS},
        'observed_false_refusal_cases': {a: sorted(k for k, v in per_case[a].items() if v['false_refusals']) for a in ARMS},
        'ack4_success_criterion_met': success,
        'ack4_source_unchanged_during_run': ack4_before == sha_file(ACK4_DIFF),
        'shadow_leftovers': [str(p) for p in out.rglob('*') if '.cfs-shadow-' in p.name],
        'versions': {'python': sys.version, 'platform': platform.platform(), 'libc': platform.libc_ver()},
        'source_hashes': {'runner': sha_file(Path(__file__)), 'stable_diff': sha_file(SYMBOL_DIFF),
                          'ack1_diff': sha_file(ACK1_DIFF), 'ack2_diff': sha_file(ACK2_DIFF),
                          'ack3_diff': sha_file(ACK3_DIFF), 'ack4_diff': sha_file(ACK4_DIFF),
                          'stable_gate': sha_file(SYMBOL_SO), 'preregistration': sha_file(prereg_path),
                          'raw': sha_file(raw_path)},
        'immutable_anchors_before': immutable_before, 'immutable_anchors_after': immutable_after,
        'working_anchors_before': working_before, 'working_anchors_after': working_after,
        'frozen_anchors_unchanged': immutable_before == immutable_after == IMMUTABLE_ANCHORS and working_before == working_after,
        'ack1_promoted': False, 'ack2_promoted': False, 'ack3_promoted': False, 'ack4_promoted': False,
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
