#!/usr/bin/env python3
"""Separate physical syscall accounting from matched normal-policy annotations."""
from __future__ import annotations
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import shutil


def sha(path: Path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--result', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    result = Path(args.result).resolve()
    snapshot = result / 'policy_snapshot.py'
    if Path(__file__).resolve() != snapshot:
        shutil.copy2(__file__, snapshot)
    prereg = json.loads((result / 'PREREGISTRATION.json').read_text())
    rows = [json.loads(x) for x in (result / 'runs.jsonl').read_text().splitlines() if x.strip()]
    physical = Counter()
    arms = {}
    failures = []
    for row in rows:
        name = row['arm']
        a = arms.setdefault(name, Counter())
        for attempt in row['attempts']:
            outcome = attempt['outcome']
            physical[outcome] += 1
            a[outcome] += 1
            if outcome == 'correct_admission' and attempt['report'].get('close_errno') is not None:
                failures.append(f"{row['run_id']}:{attempt['role']}:{attempt['phase']}:commit_errno")
            if outcome == 'stale_occ_backpressure' and attempt['report'].get('close_errno') != 11:
                failures.append(f"{row['run_id']}:{attempt['role']}:stale_errno")
            if outcome == 'true_refusal' and attempt['report'].get('close_errno') != 13:
                failures.append(f"{row['run_id']}:{attempt['role']}:AST_errno")
            if name == 'no_occ' and attempt['normal_policy_outcome'] == 'stale_occ_backpressure':
                a['normal_policy_missed_stale_occ'] += 1
            if name == 'no_ast' and attempt['normal_policy_outcome'] == 'true_refusal':
                a['normal_policy_missed_AST_refusal'] += 1
        if name == 'no_retry':
            a['explicit_recovery_skipped_not_an_attempt'] += len(row['expected_skipped_recovery'])
            a['skipped_sum_equals_stale_control'] = a['explicit_recovery_skipped_not_an_attempt'] == a['stale_occ_backpressure']
            if not a['skipped_sum_equals_stale_control']:
                failures.append(row['run_id'] + ':skip_vs_stale')
        if row['writer_attempts'] != len(row['attempts']):
            failures.append(row['run_id'] + ':attempt_length')
    totals = Counter(physical)
    totals['writer_attempts'] = sum(row['writer_attempts'] for row in rows)
    for name, values in arms.items():
        for key in ('normal_policy_missed_stale_occ', 'normal_policy_missed_AST_refusal', 'explicit_recovery_skipped_not_an_attempt'):
            totals[key] += values[key]
    checks = []
    def check(name, passed, actual, expected):
        checks.append({'id': name, 'passed': bool(passed), 'actual': actual, 'expected': expected})
    check('physical.partition', dict(physical) == prereg['expected_physical_outcomes'], dict(physical), prereg['expected_physical_outcomes'])
    check('physical.attempts', totals['writer_attempts'] == prereg['expected_writer_attempts']['total'], totals['writer_attempts'], prereg['expected_writer_attempts']['total'])
    check('physical.no_unexpected_errors', not any(k in physical for k in ('false_refusal', 'missed_stale_occ', 'missed_refusal', 'other_error')), dict(physical), 'only registered outcomes')
    normal_actual = {k: totals[k] for k in ('normal_policy_missed_stale_occ', 'normal_policy_missed_AST_refusal', 'explicit_recovery_skipped_not_an_attempt')}
    normal_expected = {'normal_policy_missed_stale_occ': prereg['expected_normal_policy_analysis'].get('missed_stale_occ', 0),
                       'normal_policy_missed_AST_refusal': prereg['expected_normal_policy_analysis'].get('missed_AST_refusal', 0),
                       'explicit_recovery_skipped_not_an_attempt': prereg['expected_normal_policy_analysis'].get('explicit_recovery_skipped_not_an_attempt', 0)}
    check('normal.matched_annotations', normal_actual == normal_expected, normal_actual, normal_expected)
    check('normal.skipped_not_attempts', totals['writer_attempts'] == sum(physical.values()), {'attempts': totals['writer_attempts'], 'physical_sum': sum(physical.values())}, 'equal; skips excluded')
    check('normal.no_occ_only', arms.get('no_occ', {}).get('normal_policy_missed_stale_occ', 0) == normal_actual['normal_policy_missed_stale_occ'], 'no_occ sole source', True)
    check('normal.no_ast_only', arms.get('no_ast', {}).get('normal_policy_missed_AST_refusal', 0) == normal_actual['normal_policy_missed_AST_refusal'], 'no_ast sole source', True)
    check('raw.consistency', not failures, failures, [])
    output = {'schema': 'lease-nonopen-overlap-policy-analysis-v1', 'status': 'passed' if all(c['passed'] for c in checks) else 'failed',
              'evidence_tier': 'matched_normal_policy_annotation_over_mechanism_raw', 'raw_runs': len(rows),
              'raw_runs_sha256': sha(result / 'runs.jsonl'), 'physical_outcomes': dict(physical), 'totals': dict(totals),
              'arms': {k: dict(v) for k, v in arms.items()}, 'checks': checks,
              'checks_passed': sum(c['passed'] for c in checks), 'checks_total': len(checks),
              'interpretation_limit': 'normal-policy values are matched-schedule annotations, not additional executions and not real-Agent outcomes',
              'real_agent': prereg['real_agent']}
    path = Path(args.output)
    path.write_text(json.dumps(output, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': output['status'], 'checks': f"{output['checks_passed']}/{output['checks_total']}",
                      'physical': dict(physical), 'normal': normal_actual, 'sha256': sha(path)}, ensure_ascii=False, indent=2))
    return 0 if output['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
