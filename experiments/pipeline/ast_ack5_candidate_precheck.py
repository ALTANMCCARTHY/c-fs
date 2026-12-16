#!/usr/bin/env python3
"""Freeze and execute bounded ACK5 prechecks without changing stable sources."""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import os
import platform
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path('/home/user/Doubao/chats/38458499645828354')
ATTEMPT = int(os.environ.get('ACK5_PRECHECK_ATTEMPT', '1'))
RESULT = ROOT / f'experiments/results/ast_ack5_candidate_precheck/attempt{ATTEMPT:02d}'
PLAN = RESULT / 'PRECHECK_PLAN.json'
RAW = RESULT / 'runs.jsonl'
SUMMARY = RESULT / 'summary.json'
CORE_REPORT = RESULT / 'core_regression.json'
CORE_LOG = RESULT / 'core_regression.log'
CANDIDATE = ROOT / 'experiments/cfs/symbol/symbol_diff_ack5.py'
BOUNDARY_PLAN = ROOT / 'experiments/results/ast_ack5_boundary_probe/BOUNDARY_PLAN.json'
BOUNDARY_STATIC = ROOT / 'experiments/results/ast_ack5_boundary_probe/static_analysis.json'
ACK4_RAW = ROOT / 'experiments/results/ast_indirect_return_ack4/runs.jsonl'
COMPAT_REPORT = ROOT / 'experiments/results/ast_indirect_return_ack4_compat.json'
COMPAT_GROUPS = (
    ('ack1', ROOT / 'experiments/results/ast_contract_semantics_ack1'),
    ('ack2', ROOT / 'experiments/results/ast_decorator_semantics_ack2'),
    ('ack3', ROOT / 'experiments/results/ast_nested_factory_ack3'),
)
CORE_METHOD = ROOT / 'experiments/pipeline/ast_ack4_core_regression.py'
CORE_TESTS = ROOT / 'experiments/tests/test_symbol_gate.py'
SEED = 2026120926
SOURCE_PATHS = {
    'stable': ROOT / 'experiments/cfs/symbol/symbol_diff.py',
    **{f'ack{i}': ROOT / f'experiments/cfs/symbol/symbol_diff_ack{i}.py' for i in range(1, 5)},
}
SOURCE_IDS = {
    'stable': '02ef442de6384dc65b1bb175c3aa80e26de80673766d139f117f2a8ba91729d4',
    'ack1': '2bae31b5194ea57cafbacfb7d2a497d23e886350b1efb74f71618cf8952d0d5e',
    'ack2': '6cf719b894cc67647a1b35daddc6e641651fe3fb5462b236fce283f6e56a66d7',
    'ack3': '769e9a7bca190944c353424b1f63099d540636589a5650b798ffdc36402a5344',
    'ack4': '1881a71e6aa3059faea803fb054b09913ff55d804b11cd61fceed79b033630c6',
}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def now() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def dump(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def load(path: Path):
    return json.loads(path.read_text(encoding='utf-8'))


def source_hashes() -> dict:
    return {
        'runner': sha(Path(__file__)), 'candidate': sha(CANDIDATE),
        'boundary_plan': sha(BOUNDARY_PLAN), 'boundary_static': sha(BOUNDARY_STATIC),
        'ack4_raw': sha(ACK4_RAW), 'compat_report': sha(COMPAT_REPORT),
        **{f'{group}_preregistration': sha(path / 'PREREGISTRATION.json')
           for group, path in COMPAT_GROUPS},
        'core_method': sha(CORE_METHOD), 'core_tests': sha(CORE_TESTS),
        **{name: sha(path) for name, path in SOURCE_PATHS.items()},
    }


def direct_cases() -> list[dict]:
    boundary = load(BOUNDARY_PLAN)
    static = load(BOUNDARY_STATIC)
    static_by_id = {row['case']: row for row in static['rows']}
    rows = []
    for case in boundary['cases']:
        name = case['name']
        rows.append({
            'track': 'boundary', 'id': name, 'before': case['before'], 'after': case['after'],
            'symbols': case['symbol'], 'expected': None if case['expected'] == 'unknown' else case['expected'],
            'outside_ack4_documented_scope': case['outside_ack4_documented_scope'],
            'boundary': static_by_id[name]['boundary'],
            'ack4_returncode': static_by_id[name]['ack4_direct_returncode'],
        })
    compatibility = load(COMPAT_REPORT)
    expected = {(row['source_matrix'], row['case']): row['ack4'] for row in compatibility['rows']}
    for group, directory in COMPAT_GROUPS:
        preregistration = load(directory / 'PREREGISTRATION.json')
        for case in preregistration['cases']:
            direct = expected[(group, case['name'])]
            rows.append({
                'track': 'compatibility', 'id': f"{group}:{case['name']}",
                'before': case['before'], 'after': case['after'], 'symbols': case['symbol'],
                'expected_returncode': direct['returncode'],
                'expected_payload': {key: direct[key] for key in
                                     ['decision', 'changed_symbols', 'conflicts']},
            })
    return rows


def freeze() -> int:
    RESULT.mkdir(parents=True, exist_ok=True)
    if PLAN.exists():
        raise SystemExit('refusing to overwrite frozen precheck plan')
    random.seed(SEED)
    hashes = source_hashes()
    frozen = {name: hashes[name] for name in SOURCE_IDS}
    if frozen != SOURCE_IDS:
        raise SystemExit(json.dumps({'status': 'failed', 'reason': 'frozen source hash mismatch',
                                     'expected': SOURCE_IDS, 'actual': frozen}))
    plan = {
        'schema': 'ack5-bounded-candidate-precheck-v1', 'attempt': ATTEMPT,
        'created_at': now(), 'seed': SEED, 'status': 'frozen_before_candidate_execution',
        'candidate_execution_started': False,
        'design': {'direct_boundary_cases': 35, 'semantic_denies': 15, 'semantic_admits': 15,
                   'semantic_unknown': 5, 'direct_compatibility_cases': 72,
                   'direct_candidate_runs': 107, 'existing_core_unittest_methods': 11,
                   'total_acceptance_checks': 118, 'direct_or_formal_matrix_gated_writes': 0,
                   'core_temporary_gate_fixtures': True},
        'subsets': ['unique local constant-string dict-key aliases',
                    'all bindings resolve to the same nested definition',
                    'unique local synchronous unary identity wrappers',
                    'explicit set and starred-set members',
                    'final dynamic dict-key membership exposure'],
        'unpack_rules': ['front positions before first star', 'negative positions after last star',
                         'membership between stars', 'no guaranteed dict entry before a later unpack',
                         'skip known entries overwritten by later duplicate or dynamic keys'],
        'unknown_rule': 'unknown rows are recorded but excluded from missed/false-refusal scores',
        'fail_closed_rule': 'returncode=2 with decision=deny and an error is a valid parse/IO failure, including semantic-deny controls',
        'compatibility_rule': 'exact ACK4 returncode/decision/changed/conflicts on 17+27+28 frozen preregistration cases and the ACK4 compatibility report',
        'core_rule': 'run the existing test_symbol_gate suite with process-local ACK5 injection and temporary CFS fixtures',
        'promotion_authority': False, 'formal_preregistration_authority': False,
        'real_agent_authority': False, 'new_formal_gated_write_authority': False,
        'source_hashes': hashes,
        'environment': {'python': platform.python_version(), 'platform': platform.platform()},
        'real_agent_results': None,
    }
    dump(PLAN, plan)
    print(json.dumps({'status': 'frozen', 'attempt': ATTEMPT, 'plan': str(PLAN),
                      'plan_sha256': sha(PLAN), 'candidate_sha256': sha(CANDIDATE),
                      'direct_runs': 107, 'core_unittests': 11}, indent=2))
    return 0


def invoke(case: dict) -> dict:
    env = dict(os.environ, PYTHONHASHSEED=str(SEED))
    with tempfile.TemporaryDirectory(prefix='ack5-direct-') as temp:
        old = Path(temp) / 'before.py'
        new = Path(temp) / 'after.py'
        old.write_text(case['before'], encoding='utf-8')
        new.write_text(case['after'], encoding='utf-8')
        try:
            proc = subprocess.run([sys.executable, str(CANDIDATE), str(old), str(new), case['symbols']],
                                  text=True, capture_output=True, env=env, timeout=30)
            row = {'returncode': proc.returncode, 'stdout': proc.stdout, 'stderr': proc.stderr}
            try:
                row['payload'] = json.loads(proc.stdout)
                row['parse_error'] = None
            except Exception as exc:
                row['payload'] = None
                row['parse_error'] = f'{type(exc).__name__}: {exc}'
            return row
        except subprocess.TimeoutExpired as exc:
            return {'returncode': None, 'stdout': exc.stdout or '', 'stderr': exc.stderr or '',
                    'payload': None, 'parse_error': 'TimeoutExpired'}


def evaluate(case: dict, result: dict) -> bool:
    payload = result['payload']
    if not isinstance(payload, dict):
        return False
    if case['track'] == 'boundary':
        if case['expected'] == 'deny':
            return ((result['returncode'] == 13 and payload.get('decision') == 'deny'
                     and payload.get('conflicts') == [case['symbols']])
                    or (result['returncode'] == 2 and payload.get('decision') == 'deny'
                        and bool(payload.get('error'))))
        if case['expected'] == 'admit':
            return (result['returncode'] == 0 and payload.get('decision') == 'admit'
                    and payload.get('conflicts') == [])
        return ((result['returncode'] == 0 and payload.get('decision') == 'admit'
                 and payload.get('conflicts') == [])
                or (result['returncode'] == 13 and payload.get('decision') == 'deny'
                    and payload.get('conflicts') == [case['symbols']])
                or (result['returncode'] == 2 and payload.get('decision') == 'deny'
                    and bool(payload.get('error'))))
    return (result['returncode'] == case['expected_returncode']
            and all(payload.get(key) == value for key, value in case['expected_payload'].items()))


def run_core() -> dict:
    experiments = ROOT / 'experiments'
    if str(experiments) not in sys.path:
        sys.path.insert(0, str(experiments))
    from pipeline import symbol_gate, write_paths
    from tests import test_symbol_gate
    with tempfile.TemporaryDirectory(prefix='ack5-core-regression-') as temp:
        candidate_symbol = Path(temp) / 'cfs/symbol'
        candidate_symbol.mkdir(parents=True)
        shutil.copyfile(CANDIDATE, candidate_symbol / 'symbol_diff.py')
        symbol_gate.SYMBOL_DIFF = str(CANDIDATE)
        write_paths.CFS_DIR = str(Path(temp) / 'cfs')
        stream = io.StringIO()
        suite = unittest.TestLoader().loadTestsFromModule(test_symbol_gate)
        with redirect_stdout(stream), redirect_stderr(stream):
            result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
    CORE_LOG.write_text(stream.getvalue(), encoding='utf-8')
    core_passed = (result.wasSuccessful() and result.testsRun == 11 and not result.skipped
                   and not result.failures and not result.errors)
    report = {
        'schema': 'ack5-core-symbol-regression-v1', 'tests_run': result.testsRun,
        'failures': len(result.failures), 'errors': len(result.errors), 'skipped': len(result.skipped),
        'passed': core_passed, 'candidate_sha256': sha(CANDIDATE),
        'gate_sha256': sha(Path(symbol_gate.SYMBOL_SO)), 'core_tests_sha256': sha(CORE_TESTS),
        'injection': 'process-local symbol_gate.SYMBOL_DIFF plus temporary write_paths.CFS_DIR; no stable source changed',
        'evidence_tier': 'existing temporary gate fixtures, separate from 107 direct differential runs and not a formal matrix',
        'real_agent_results': None, 'ack5_promoted': False,
    }
    dump(CORE_REPORT, report)
    return report


def run() -> int:
    plan = load(PLAN)
    plan_hash = sha(PLAN)
    hashes = source_hashes()
    if hashes != plan['source_hashes']:
        raise SystemExit('precheck plan/source hash mismatch')
    matrix = direct_cases()
    if len(matrix) != 107 or Counter(row['track'] for row in matrix) != {'boundary': 35, 'compatibility': 72}:
        raise SystemExit('direct precheck matrix shape mismatch')
    if any(path.exists() for path in [RAW, SUMMARY, CORE_REPORT, CORE_LOG]):
        raise SystemExit('refusing to overwrite an existing precheck attempt')
    random.seed(SEED)
    rows = []
    for case in matrix:
        result = invoke(case)
        row = {**case, **result, 'plan_sha256': plan_hash, 'candidate_sha256': hashes['candidate']}
        row['passed'] = evaluate(case, result)
        rows.append(row)
        print(json.dumps({'track': row['track'], 'id': row['id'],
                          'returncode': row['returncode'], 'passed': row['passed']}))
    with RAW.open('x', encoding='utf-8') as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + '\n')
    core = run_core()
    boundary = [row for row in rows if row['track'] == 'boundary']
    denies = [row for row in boundary if row['expected'] == 'deny']
    admits = [row for row in boundary if row['expected'] == 'admit']
    unknown = [row for row in boundary if row['expected'] is None]
    compatibility = [row for row in rows if row['track'] == 'compatibility']
    direct_passed = sum(row['passed'] for row in rows)
    core_checks_passed = core['tests_run'] - core['failures'] - core['errors'] if core['passed'] else 0
    summary = {
        'schema': 'ack5-bounded-candidate-precheck-result-v1', 'attempt': ATTEMPT,
        'generated_at': now(), 'status': 'passed' if direct_passed == 107 and core['passed'] else 'failed',
        'seed': SEED, 'plan_sha256': plan_hash, 'candidate_sha256': hashes['candidate'],
        'counts': {'total_acceptance_checks': 118,
                   'passed_acceptance_checks': direct_passed + core_checks_passed,
                   'direct_total': len(rows), 'direct_passed': direct_passed,
                   'boundary': len(boundary), 'semantic_denies': len(denies),
                   'semantic_admits': len(admits), 'semantic_unknown': len(unknown),
                   'missed_refusals': sum(not row['passed'] for row in denies),
                   'false_refusals': sum(not row['passed'] for row in admits),
                   'unknown_not_scored': len(unknown), 'compatibility': len(compatibility),
                   'compatibility_passed': sum(row['passed'] for row in compatibility),
                   'core_tests': core['tests_run'], 'core_passed': core_checks_passed,
                   'direct_execution_or_parse_errors': sum(row['payload'] is None for row in rows),
                   'direct_or_formal_matrix_gated_writes': 0,
                   'core_temporary_gate_fixtures': True},
        'boundary_deltas_from_ack4': {
            'decision_changed': sum(row['returncode'] != row['ack4_returncode'] for row in boundary),
            'deny_to_admit': sum(row['ack4_returncode'] == 13 and row['returncode'] == 0 for row in boundary),
            'admit_to_deny': sum(row['ack4_returncode'] == 0 and row['returncode'] == 13 for row in boundary)},
        'core_regression': {'report': CORE_REPORT.name, 'log': CORE_LOG.name,
                            'sha256': sha(CORE_REPORT), 'log_sha256': sha(CORE_LOG)},
        'evidence_tier': '107 static/direct differentials plus 11 existing temporary gate fixture tests; no formal matrix, surrogate or real-Agent result',
        'new_formal_matrix': False, 'ack5_preregistered': False, 'ack5_promoted': False,
        'real_agent_results': None, 'source_hashes': hashes,
        'environment': {'python': platform.python_version(), 'platform': platform.platform()},
    }
    dump(SUMMARY, summary)
    print(json.dumps({'status': summary['status'], 'counts': summary['counts'],
                      'raw_sha256': sha(RAW), 'summary_sha256': sha(SUMMARY),
                      'core_report_sha256': sha(CORE_REPORT)}, indent=2))
    return 0 if summary['status'] == 'passed' else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=['freeze', 'run'])
    args = parser.parse_args()
    raise SystemExit(freeze() if args.mode == 'freeze' else run())
