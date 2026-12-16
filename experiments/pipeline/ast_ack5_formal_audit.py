#!/usr/bin/env python3
"""Independent raw/final-text/fresh-differential audit for ACK5 formal matrix."""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

PROJECT = Path('/home/user/Doubao/chats/38458499645828354')
ROOT = PROJECT / 'experiments'
sys.path.insert(0, str(ROOT))
RUNNER = ROOT / 'pipeline/ast_ack5_formal.py'
PREREG_AUDITOR = ROOT / 'pipeline/ast_ack5_formal_prereg_audit.py'
ARMS = {
    'ack3': ROOT / 'cfs/symbol/symbol_diff_ack3.py',
    'ack4': ROOT / 'cfs/symbol/symbol_diff_ack4.py',
    'ack5': ROOT / 'cfs/symbol/symbol_diff_ack5.py',
}
GATE = ROOT / 'cfs/symbol/writegate_symbol.so'


def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha_text(text: str) -> str:
    return sha_bytes(text.encode())


def sha(path: Path) -> str:
    return sha_bytes(path.read_bytes())


def load(path: Path):
    return json.loads(path.read_text(encoding='utf-8'))


def loadl(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding='utf-8').splitlines() if x]


def fresh_direct(arm: str, case: dict, seed: int) -> dict:
    with tempfile.TemporaryDirectory(prefix='ack5-formal-audit-direct-') as temp:
        old, new = Path(temp) / 'old.py', Path(temp) / 'new.py'
        old.write_text(case['before'], encoding='utf-8')
        new.write_text(case['after'], encoding='utf-8')
        proc = subprocess.run([sys.executable, str(ARMS[arm]), str(old), str(new), case['symbol']],
                              capture_output=True, text=True, timeout=30,
                              env=dict(os.environ, PYTHONHASHSEED=str(seed)))
        try:
            payload = json.loads(proc.stdout.strip().splitlines()[-1])
            parse_error = None
        except Exception as exc:
            payload = {'unparsed_stdout': proc.stdout}
            parse_error = f'{type(exc).__name__}: {exc}'
        return {'returncode': proc.returncode, 'payload': payload, 'stdout': proc.stdout,
                'stderr': proc.stderr, 'parse_error': parse_error}


def main(out: Path) -> int:
    pre_path = out / 'PREREGISTRATION.json'
    pre_audit_path = out / 'PREREGISTRATION_AUDIT.json'
    raw_path = out / 'runs.jsonl'
    summary_path = out / 'summary.json'
    core_path = out / 'core_regression.json'
    core_log_path = out / 'core_regression.log'
    audit_path = out / 'audit.json'
    audit_core_log_path = out / 'core_regression_audit.log'
    if audit_path.exists() or audit_core_log_path.exists():
        raise SystemExit('refusing to overwrite existing formal audit')
    pre, pre_audit = load(pre_path), load(pre_audit_path)
    rows, summary, core = loadl(raw_path), load(summary_path), load(core_path)
    cases = {c['id']: c for c in pre['cases']}
    checks = []

    def check(name: str, passed: bool, **detail) -> None:
        checks.append({'name': name, 'passed': bool(passed), **detail})

    check('frozen-preregistration-binding', sha(pre_path) == pre_audit['preregistration_sha256']
          == summary['preregistration_sha256'] == (out / 'PREREGISTRATION.sha256').read_text().split()[0]
          and pre_audit['status'] == 'passed' and pre_audit['execution_authorized'] is True)
    check('prereg-audit-hash-binding', sha(pre_audit_path) == summary['preregistration_audit_sha256'])
    check('raw-and-core-hash-binding', sha(raw_path) == summary['raw_sha256']
          and core['log_sha256'] == sha(core_log_path)
          and summary['core_regression'] == core)
    check('execution-completed-without-failure-marker', not (out / 'FAILED.txt').exists())
    check('raw-shape', len(rows) == pre['planned_real_gated_writes'] == 1800
          and len({r['run_id'] for r in rows}) == 1800
          and len({(r['rep'], r['case_id'], r['arm']) for r in rows}) == 1800)
    check('summary-counts-and-status', summary['status'] == 'passed'
          and summary['real_gated_writes'] == 1800 and summary['ack5_success_criterion_met'] is True
          and summary['execution_clean'] is True)
    check('no-promotion', all(summary[k] is False for k in
          ('ack1_promoted', 'ack2_promoted', 'ack3_promoted', 'ack4_promoted', 'ack5_promoted')))
    check('real-agent-null-everywhere', pre['real_agent_results'] is None
          and pre_audit['real_agent_results'] is None and core['real_agent_results'] is None
          and summary['real_agent_results']['execution_ready'] is False
          and all(v is None for k, v in summary['real_agent_results'].items() if k != 'execution_ready')
          and all(r['real_agent_results'] is None for r in rows))
    check('frozen-source-and-paper-anchors', summary['source_hashes'] == pre['source_hashes']
          and summary['source_hashes']['runner'] == sha(RUNNER)
          and summary['source_hashes']['ack5'] == sha(ARMS['ack5'])
          and summary['source_hashes']['gate'] == sha(GATE)
          and summary['immutable_anchors_before'] == summary['immutable_anchors_after'] == pre['immutable_anchors']
          and summary['working_anchors_before'] == summary['working_anchors_after']
          and summary['submission_anchors_before'] == summary['submission_anchors_after'] == pre['submission_anchors']
          and summary['frozen_anchors_unchanged'] is True)
    check('current-anchor-reread', all(sha(PROJECT / rel) == h for rel, h in pre['immutable_anchors'].items())
          and all(sha(PROJECT / rel) == h for rel, h in pre['working_anchors_before'].items())
          and all(sha(PROJECT / rel) == h for rel, h in pre['submission_anchors'].items()))
    check('no-shadow-leftovers', summary['shadow_leftovers'] == []
          and not any('.cfs-shadow-' in p.name for p in out.rglob('*')))
    schedule = {(item['rep'], item['pair_index'], item['case_id']): item for item in pre['schedule']}
    aggregate = {arm: Counter() for arm in ARMS}
    per_case = {arm: {} for arm in ARMS}
    first_direct = {}
    for r in rows:
        c = cases[r['case_id']]
        prediction = pre['predicted_direct'][r['arm']][c['id']]
        target = Path(r['target'])
        final = target.read_text(encoding='utf-8')
        known = c['expected'] in ('admit', 'deny')
        ideal = c['after'] if c['expected'] == 'admit' else c['before'] if c['expected'] == 'deny' else None
        observed = ('admit' if final == c['after'] and c['before'] != c['after'] else
                    'deny' if final == c['before'] else 'unexpected')
        expected_final = c['after'] if prediction['decision'] == 'admit' else c['before']
        item = schedule[(r['rep'], r['pair_index'], r['case_id'])]
        row_checks = {
            'target-under-output': target.is_relative_to(out),
            'before-after-unique': c['before'] != c['after'],
            'before-hash': sha_text(c['before']) == r['before_sha256'],
            'after-hash': sha_text(c['after']) == r['after_sha256'],
            'final-hash-and-text': sha_text(final) == r['final_sha256'],
            'schedule': item['arms'][r['order_index']] == r['arm'],
            'track-and-symbol': r['track'] == c['track'] and r['leased_symbol'] == c['symbol'],
            'direct-prereg-decision': r['direct_decision'] == prediction['decision']
                                      and r['direct_returncode'] == prediction['returncode']
                                      and r['direct_payload'].get('decision') == prediction['decision']
                                      and not r['prereg_decision_mismatch'],
            'direct-clean': r['direct_parse_error'] is None and r['direct_stderr'] == '',
            'final-matches-direct': final == expected_final,
            'observed': observed == prediction['decision'] == r['observed_decision'],
            'direct-gate-match': not r['direct_gate_mismatch'],
            'no-unexpected-final': final in (c['before'], c['after']) and not r['unexpected_final'],
            'write-rc': r['write_returncode'] in (0, 1, 13),
            'release': r['release_error'] is None,
            'miss-accounted': r['missed_refusal'] == (known and c['expected'] == 'deny' and final == c['after']),
            'false-accounted': r['false_refusal'] == (known and c['expected'] == 'admit' and final != c['after']),
            'reject-accounting': r['reject_records'] >= 1 if observed == 'deny' else r['reject_records'] == 0,
            'ideal-accounted': r['final_matches_ideal'] == (final == ideal) if known else r['final_matches_ideal'] is None,
            'real-agent-null': r['real_agent_results'] is None,
            'latency-finite': math.isfinite(r['latency_s']) and r['latency_s'] > 0,
        }
        if r['arm'] == 'ack5':
            row_checks['ack5-known-ideal'] = (final == ideal and r['final_matches_ideal'] is True) if known else r['final_matches_ideal'] is None
            row_checks['ack5-no-scored-errors'] = not r['missed_refusal'] and not r['false_refusal']
        if c['family'] == 'parse_failure':
            row_checks['parse-fail-closed'] = prediction['returncode'] == 2 and prediction['decision'] == 'deny' and final == c['before']
        check('raw:' + r['run_id'], all(row_checks.values()),
              failed=[k for k, v in row_checks.items() if not v])
        first_direct.setdefault((r['arm'], r['case_id']), r)
        a = aggregate[r['arm']]
        a['writes'] += 1
        a['semantic_nonparse_denies'] += int(r['expected'] == 'deny' and r['family'] != 'parse_failure')
        a['semantic_admits'] += int(r['expected'] == 'admit')
        a['semantic_unknown'] += int(r['expected'] == 'unknown')
        a['parse_failure_cases'] += int(r['family'] == 'parse_failure')
        a['parse_failures_closed'] += int(r['family'] == 'parse_failure' and observed == 'deny' and r['direct_returncode'] == 2)
        a['missed_refusals'] += int(r['missed_refusal'])
        a['false_refusals'] += int(r['false_refusal'])
        a['unexpected_final'] += int(r['unexpected_final'])
        a['prereg_decision_mismatches'] += int(r['prereg_decision_mismatch'])
        a['direct_gate_mismatches'] += int(r['direct_gate_mismatch'])
        a['release_errors'] += int(r['release_error'] is not None)
        a['outside_ack4_documented_scope'] += int(r['outside_ack4_documented_scope'])
        pc = per_case[r['arm']].setdefault(r['case_id'], Counter())
        pc['writes'] += 1
        pc['missed_refusals'] += int(r['missed_refusal'])
        pc['false_refusals'] += int(r['false_refusal'])
        pc['known_final_matches_ideal'] += int(r['final_matches_ideal'] is True)
        pc['unknown_null'] += int(r['final_matches_ideal'] is None)

    expected_counts = {
        'ack3': {'writes': 420, 'semantic_nonparse_denies': 168, 'semantic_admits': 180,
                 'semantic_unknown': 60, 'parse_failure_cases': 12, 'parse_failures_closed': 12,
                 'missed_refusals': 156, 'false_refusals': 36, 'unexpected_final': 0,
                 'prereg_decision_mismatches': 0, 'direct_gate_mismatches': 0,
                 'release_errors': 0, 'outside_ack4_documented_scope': 372},
        'ack4': {'writes': 420, 'semantic_nonparse_denies': 168, 'semantic_admits': 180,
                 'semantic_unknown': 60, 'parse_failure_cases': 12, 'parse_failures_closed': 12,
                 'missed_refusals': 96, 'false_refusals': 60, 'unexpected_final': 0,
                 'prereg_decision_mismatches': 0, 'direct_gate_mismatches': 0,
                 'release_errors': 0, 'outside_ack4_documented_scope': 372},
        'ack5': {'writes': 960, 'semantic_nonparse_denies': 528, 'semantic_admits': 348,
                 'semantic_unknown': 60, 'parse_failure_cases': 24, 'parse_failures_closed': 24,
                 'missed_refusals': 0, 'false_refusals': 0, 'unexpected_final': 0,
                 'prereg_decision_mismatches': 0, 'direct_gate_mismatches': 0,
                 'release_errors': 0, 'outside_ack4_documented_scope': 372},
    }
    for arm in ARMS:
        actual = dict(aggregate[arm])
        check('aggregate:' + arm, actual == expected_counts[arm] == summary['counts'][arm],
              actual=actual, expected=expected_counts[arm])
        check('per-case:' + arm, len(per_case[arm]) == (35 if arm in ('ack3', 'ack4') else 80)
              and all(dict(v) == summary['per_case'][arm][k] and v['writes'] == 12
                      for k, v in per_case[arm].items()))
        misses = sorted({r['case_id'] for r in rows if r['arm'] == arm and r['missed_refusal']})
        false = sorted({r['case_id'] for r in rows if r['arm'] == arm and r['false_refusal']})
        expected_misses = ['boundary:' + x for x in pre['predicted_missed_refusal_case_names'][arm]]
        expected_false = ['boundary:' + x for x in pre['predicted_false_refusal_case_names'][arm]]
        check('observed-error-cases:' + arm, misses == sorted(expected_misses) == summary['observed_miss_cases'][arm]
              and false == sorted(expected_false) == summary['observed_false_refusal_cases'][arm])
        for case_id, observations in summary['unknown_observations'][arm].items():
            predicted = pre['predicted_direct'][arm][case_id]['decision']
            check('unknown-observation:' + arm + ':' + case_id, observations == [predicted])

    fresh = []
    for (arm, case_id), raw in sorted(first_direct.items()):
        result = fresh_direct(arm, cases[case_id], pre['seed'])
        prediction = pre['predicted_direct'][arm][case_id]
        exact = (result['returncode'] == raw['direct_returncode'] == prediction['returncode']
                 and result['payload'] == raw['direct_payload']
                 and result['payload'].get('decision') == prediction['decision']
                 and result['stdout'] == raw['direct_stdout'] and result['stderr'] == raw['direct_stderr'] == ''
                 and result['parse_error'] is None)
        fresh.append({'arm': arm, 'case_id': case_id, 'passed': exact,
                      'returncode': result['returncode'], 'payload': result['payload'],
                      'stderr': result['stderr'], 'parse_error': result['parse_error']})
        check('fresh-direct:' + arm + ':' + case_id, exact,
              returncode=result['returncode'], decision=result['payload'].get('decision'))
    check('fresh-direct-complete-150', len(fresh) == 150 and all(r['passed'] for r in fresh))

    from pipeline import symbol_gate, write_paths
    from tests import test_symbol_gate
    with tempfile.TemporaryDirectory(prefix='ack5-formal-audit-core-') as temp:
        candidate_symbol = Path(temp) / 'cfs/symbol'
        candidate_symbol.mkdir(parents=True)
        shutil.copyfile(ARMS['ack5'], candidate_symbol / 'symbol_diff.py')
        symbol_gate.SYMBOL_DIFF = str(ARMS['ack5'])
        write_paths.CFS_DIR = str(Path(temp) / 'cfs')
        stream = io.StringIO()
        suite = unittest.TestLoader().loadTestsFromModule(test_symbol_gate)
        with redirect_stdout(stream), redirect_stderr(stream):
            core_result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
    audit_core_log_path.write_text(stream.getvalue(), encoding='utf-8')
    check('core-regression-11-original-and-fresh', core['tests_run'] == 11 and core['passed'] is True
          and core['candidate_sha256'] == sha(ARMS['ack5']) and 'Ran 11 tests' in core_log_path.read_text()
          and core_result.testsRun == 11 and core_result.wasSuccessful()
          and not core_result.failures and not core_result.errors and not core_result.skipped)

    failed = [c['name'] for c in checks if not c['passed']]
    audit = {
        'schema': 'ack5-formal-independent-audit-v1',
        'generated_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
        'status': 'passed' if not failed else 'failed', 'checks_total': len(checks),
        'checks_passed': len(checks) - len(failed), 'failed': failed, 'checks': checks,
        'real_gated_writes_audited': len(rows), 'fresh_direct_differential_runs': len(fresh),
        'fresh_direct': fresh, 'fresh_core_regression_tests': core_result.testsRun,
        'formal_gate_writes_added_by_audit': 0, 'temporary_core_fixture': True,
        'preregistration_sha256': sha(pre_path), 'preregistration_audit_sha256': sha(pre_audit_path),
        'raw_sha256': sha(raw_path), 'summary_sha256': sha(summary_path),
        'core_report_sha256': sha(core_path), 'core_log_sha256': sha(core_log_path),
        'core_audit_log_sha256': sha(audit_core_log_path),
        'runner_sha256': sha(RUNNER), 'prereg_auditor_sha256': sha(PREREG_AUDITOR),
        'auditor_sha256': sha(Path(__file__)), 'ack5_promoted': False,
        'real_agent_results': None,
        'evidence': 'independent audit of 1800 formal real LD_PRELOAD writes, 150 fresh direct differentials and 11 temporary core fixture tests; zero additional formal writes; not real-Agent evidence',
    }
    audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: v for k, v in audit.items() if k not in ('checks', 'fresh_direct')}, ensure_ascii=False, indent=2))
    return 0 if not failed else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', required=True)
    args = parser.parse_args()
    raise SystemExit(main(Path(args.out).resolve()))
