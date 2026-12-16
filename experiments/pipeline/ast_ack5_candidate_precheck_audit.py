#!/usr/bin/env python3
"""Independent fresh re-execution and audit of an ACK5 precheck attempt."""
from __future__ import annotations

import argparse
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path('/home/user/Doubao/chats/38458499645828354')
BASE = ROOT / 'experiments/results/ast_ack5_candidate_precheck'
CANDIDATE = ROOT / 'experiments/cfs/symbol/symbol_diff_ack5.py'
RUNNER = ROOT / 'experiments/pipeline/ast_ack5_candidate_precheck.py'
BOUNDARY = ROOT / 'experiments/results/ast_ack5_boundary_probe/BOUNDARY_PLAN.json'
STATIC = ROOT / 'experiments/results/ast_ack5_boundary_probe/static_analysis.json'
COMPAT = ROOT / 'experiments/results/ast_indirect_return_ack4_compat.json'
GROUPS = (
    ('ack1', ROOT / 'experiments/results/ast_contract_semantics_ack1'),
    ('ack2', ROOT / 'experiments/results/ast_decorator_semantics_ack2'),
    ('ack3', ROOT / 'experiments/results/ast_nested_factory_ack3'),
)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path: Path):
    return json.loads(path.read_text(encoding='utf-8'))


def evaluate(track: str, expected, symbols: str, returncode, payload) -> bool:
    if not isinstance(payload, dict):
        return False
    if track == 'boundary':
        if expected == 'admit':
            return returncode == 0 and payload.get('decision') == 'admit' and payload.get('conflicts') == []
        if expected == 'deny':
            return ((returncode == 13 and payload.get('decision') == 'deny'
                     and payload.get('conflicts') == [symbols])
                    or (returncode == 2 and payload.get('decision') == 'deny'
                        and bool(payload.get('error'))))
        return ((returncode == 0 and payload.get('decision') == 'admit' and payload.get('conflicts') == [])
                or (returncode == 13 and payload.get('decision') == 'deny'
                    and payload.get('conflicts') == [symbols])
                or (returncode == 2 and payload.get('decision') == 'deny' and bool(payload.get('error'))))
    expected_rc, expected_payload = expected
    return (returncode == expected_rc
            and all(payload.get(key) == value for key, value in expected_payload.items()))


def fresh_direct(case: dict, seed: int) -> dict:
    with tempfile.TemporaryDirectory(prefix='ack5-audit-direct-') as temp:
        old = Path(temp) / 'old.py'
        new = Path(temp) / 'new.py'
        old.write_text(case['before'], encoding='utf-8')
        new.write_text(case['after'], encoding='utf-8')
        try:
            proc = subprocess.run([sys.executable, str(CANDIDATE), str(old), str(new), case['symbols']],
                                  text=True, capture_output=True, timeout=30,
                                  env=dict(os.environ, PYTHONHASHSEED=str(seed)))
            try:
                payload = json.loads(proc.stdout)
                error = None
            except Exception as exc:
                payload = None
                error = f'{type(exc).__name__}: {exc}'
            return {'returncode': proc.returncode, 'payload': payload, 'stdout': proc.stdout,
                    'stderr': proc.stderr, 'parse_error': error}
        except subprocess.TimeoutExpired as exc:
            return {'returncode': None, 'payload': None, 'stdout': exc.stdout or '',
                    'stderr': exc.stderr or '', 'parse_error': 'TimeoutExpired'}


def main(attempt: int) -> int:
    result_dir = BASE / f'attempt{attempt:02d}'
    plan_path = result_dir / 'PRECHECK_PLAN.json'
    raw_path = result_dir / 'runs.jsonl'
    summary_path = result_dir / 'summary.json'
    core_path = result_dir / 'core_regression.json'
    core_log_path = result_dir / 'core_regression.log'
    audit_path = result_dir / 'audit.json'
    audit_core_log_path = result_dir / 'core_regression_audit.log'
    if audit_path.exists() or audit_core_log_path.exists():
        raise SystemExit('refusing to overwrite an existing audit')
    plan = load(plan_path)
    summary = load(summary_path)
    core = load(core_path)
    raw = [json.loads(line) for line in raw_path.read_text().splitlines() if line.strip()]
    checks = []

    def check(name: str, ok: bool, detail) -> None:
        checks.append({'check': name, 'pass': bool(ok), 'detail': detail})

    check('plan_and_candidate_hashes', plan['source_hashes']['candidate'] == sha(CANDIDATE)
          and plan['source_hashes']['runner'] == sha(RUNNER)
          and summary['plan_sha256'] == sha(plan_path)
          and summary['candidate_sha256'] == sha(CANDIDATE),
          {'plan_sha256': sha(plan_path), 'candidate_sha256': sha(CANDIDATE), 'runner_sha256': sha(RUNNER)})
    check('raw_summary_core_hashes', summary['source_hashes'] == plan['source_hashes']
          and summary['core_regression']['sha256'] == sha(core_path)
          and summary['core_regression']['log_sha256'] == sha(core_log_path)
          and core['candidate_sha256'] == sha(CANDIDATE),
          {'raw_sha256': sha(raw_path), 'summary_sha256': sha(summary_path),
           'core_sha256': sha(core_path), 'core_log_sha256': sha(core_log_path)})
    check('raw_shape_and_hashes', len(raw) == 107
          and sum(row['track'] == 'boundary' for row in raw) == 35
          and sum(row['track'] == 'compatibility' for row in raw) == 72
          and all(row['plan_sha256'] == sha(plan_path) and row['candidate_sha256'] == sha(CANDIDATE) for row in raw),
          {'rows': len(raw), 'boundary': 35, 'compatibility': 72})

    boundary_plan = load(BOUNDARY)
    static = load(STATIC)
    boundary_cases = {case['name']: case for case in boundary_plan['cases']}
    static_cases = {case['case']: case for case in static['rows']}
    compat = load(COMPAT)
    compat_expected = {(row['source_matrix'], row['case']): row['ack4'] for row in compat['rows']}
    frozen_cases = {}
    for group, directory in GROUPS:
        prereg = load(directory / 'PREREGISTRATION.json')
        for case in prereg['cases']:
            frozen_cases[f"{group}:{case['name']}"] = (case, compat_expected[(group, case['name'])])

    for index, row in enumerate(raw):
        prefix = f'{index:03d}:{row["track"]}:{row["id"]}'
        if row['track'] == 'boundary':
            source = boundary_cases[row['id']]
            expected = None if source['expected'] == 'unknown' else source['expected']
            mapping_ok = (row['before'] == source['before'] and row['after'] == source['after']
                          and row['symbols'] == source['symbol'] and row['expected'] == expected
                          and row['ack4_returncode'] == static_cases[row['id']]['ack4_direct_returncode']
                          and row['outside_ack4_documented_scope'] == source['outside_ack4_documented_scope'])
        else:
            source, direct = frozen_cases[row['id']]
            expected = (direct['returncode'], {key: direct[key] for key in
                                               ['decision', 'changed_symbols', 'conflicts']})
            mapping_ok = (row['before'] == source['before'] and row['after'] == source['after']
                          and row['symbols'] == source['symbol']
                          and row['expected_returncode'] == expected[0]
                          and row['expected_payload'] == expected[1])
        check(prefix + ':frozen_mapping', mapping_ok, True)
        recomputed = evaluate(row['track'], expected, row['symbols'], row['returncode'], row['payload'])
        check(prefix + ':raw_semantics', recomputed and row['passed'] is True,
              {'returncode': row['returncode'], 'payload': row['payload']})
        fresh = fresh_direct(row, plan['seed'])
        normalized_fresh = {'returncode': fresh['returncode'], 'payload': fresh['payload'],
                            'stdout': fresh['stdout'], 'stderr': fresh['stderr'],
                            'parse_error': fresh['parse_error']}
        normalized_raw = {key: row[key] for key in normalized_fresh}
        check(prefix + ':fresh_reproducibility', normalized_fresh == normalized_raw,
              {'fresh_returncode': fresh['returncode'], 'raw_returncode': row['returncode'],
               'fresh_parse_error': fresh['parse_error']})
        fresh_ok = evaluate(row['track'], expected, row['symbols'], fresh['returncode'], fresh['payload'])
        check(prefix + ':fresh_semantics', fresh_ok,
              {'returncode': fresh['returncode'], 'payload': fresh['payload']})

    boundary_rows = [row for row in raw if row['track'] == 'boundary']
    denies = [row for row in boundary_rows if row['expected'] == 'deny']
    admits = [row for row in boundary_rows if row['expected'] == 'admit']
    unknown = [row for row in boundary_rows if row['expected'] is None]
    compat_rows = [row for row in raw if row['track'] == 'compatibility']
    counts = summary['counts']
    expected_counts = {
        'total_acceptance_checks': 118, 'passed_acceptance_checks': 118,
        'direct_total': 107, 'direct_passed': 107, 'boundary': 35,
        'semantic_denies': 15, 'semantic_admits': 15, 'semantic_unknown': 5,
        'missed_refusals': 0, 'false_refusals': 0, 'unknown_not_scored': 5,
        'compatibility': 72, 'compatibility_passed': 72,
        'core_tests': 11, 'core_passed': 11, 'direct_execution_or_parse_errors': 0,
        'direct_or_formal_matrix_gated_writes': 0, 'core_temporary_gate_fixtures': True,
    }
    check('summary_authoritative_counts', counts == expected_counts and summary['status'] == 'passed'
          and all(row['passed'] for row in raw)
          and len(denies) == 15 and len(admits) == 15 and len(unknown) == 5
          and len(compat_rows) == 72,
          {'actual': counts, 'expected': expected_counts})
    check('evidence_tier_and_real_agent_null', summary['new_formal_matrix'] is False
          and summary['ack5_preregistered'] is False and summary['ack5_promoted'] is False
          and summary['real_agent_results'] is None and core['real_agent_results'] is None,
          {'new_formal_matrix': False, 'ack5_preregistered': False,
           'ack5_promoted': False, 'real_agent_results': None})

    experiments = ROOT / 'experiments'
    if str(experiments) not in sys.path:
        sys.path.insert(0, str(experiments))
    from pipeline import symbol_gate, write_paths
    from tests import test_symbol_gate
    with tempfile.TemporaryDirectory(prefix='ack5-audit-core-') as temp:
        candidate_symbol = Path(temp) / 'cfs/symbol'
        candidate_symbol.mkdir(parents=True)
        shutil.copyfile(CANDIDATE, candidate_symbol / 'symbol_diff.py')
        symbol_gate.SYMBOL_DIFF = str(CANDIDATE)
        write_paths.CFS_DIR = str(Path(temp) / 'cfs')
        stream = io.StringIO()
        suite = unittest.TestLoader().loadTestsFromModule(test_symbol_gate)
        with redirect_stdout(stream), redirect_stderr(stream):
            fresh_core = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
    audit_core_log_path.write_text(stream.getvalue(), encoding='utf-8')
    check('existing_core_log_and_fresh_core_regression', core['tests_run'] == 11 and core['passed'] is True
          and 'Ran 11 tests' in core_log_path.read_text() and 'OK' in core_log_path.read_text()
          and fresh_core.testsRun == 11 and fresh_core.wasSuccessful()
          and not fresh_core.failures and not fresh_core.errors and not fresh_core.skipped,
          {'existing_core': '11/11', 'fresh_tests': fresh_core.testsRun,
           'fresh_failures': len(fresh_core.failures), 'fresh_errors': len(fresh_core.errors),
           'audit_core_log_sha256': sha(audit_core_log_path)})

    failed = [row['check'] for row in checks if not row['pass']]
    audit = {
        'schema': 'ack5-bounded-candidate-precheck-independent-audit-v1', 'attempt': attempt,
        'generated_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
        'status': 'passed' if not failed else 'failed',
        'checks_total': len(checks), 'checks_passed': len(checks) - len(failed), 'failed': failed,
        'checks': checks, 'fresh_direct_differential_runs': 107,
        'fresh_core_regression_tests': fresh_core.testsRun,
        'direct_or_formal_matrix_gate_write_count': 0, 'core_temporary_gate_fixtures': True,
        'plan_sha256': sha(plan_path), 'candidate_sha256': sha(CANDIDATE),
        'raw_sha256': sha(raw_path), 'summary_sha256': sha(summary_path),
        'core_report_sha256': sha(core_path), 'core_log_sha256': sha(core_log_path),
        'core_audit_log_sha256': sha(audit_core_log_path),
        'real_agent_results': None, 'ack5_preregistered': False, 'ack5_promoted': False,
        'evidence_tier': 'fresh static/direct differential plus fresh existing temporary gate fixture tests; no new formal matrix or real-Agent evidence',
    }
    audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({key: value for key, value in audit.items() if key != 'checks'}, ensure_ascii=False, indent=2))
    return 0 if not failed else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('attempt', type=int)
    args = parser.parse_args()
    raise SystemExit(main(args.attempt))
