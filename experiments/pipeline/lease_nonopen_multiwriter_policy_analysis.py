#!/usr/bin/env python3
"""Derive normal-policy accounting without rewriting arm-relative raw outcomes."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--result', required=True)
    args = parser.parse_args()
    result = Path(args.result).resolve()
    raw_path = result / 'runs.jsonl'
    rows = [json.loads(x) for x in raw_path.read_text().splitlines() if x]
    output = {}
    totals = Counter()
    for arm in ('control', 'control_conflict', 'no_retry', 'no_occ', 'no_ast'):
        selected = [r for r in rows if r['arm'] == arm]
        attempts = [a for r in selected for a in r['attempts']]
        commits = sum(a['report'].get('close_errno') is None for a in attempts)
        stale = sum(a['report'].get('close_errno') == 11 for a in attempts)
        ast_refusals = sum(a['report'].get('close_errno') == 13 for a in attempts)
        other = len(attempts) - commits - stale - ast_refusals
        skipped = sum(bool((r['writer_reports'].get(role, {}).get('retry') or {}).get('skipped'))
                      for r in selected for role in r['close_order'][1:]) if arm == 'no_retry' else 0
        missed_stale = sum(a['phase'].startswith('initial_step_') and a['role'] != r['close_order'][0] and
                           a['report'].get('close_errno') is None
                           for r in selected for a in r['attempts']) if arm == 'no_occ' else 0
        missed_ast = sum(a['phase'].startswith('explicit_retry_step_') and a['role'] == r['close_order'][-1] and
                         a['report'].get('close_errno') is None
                         for r in selected for a in r['attempts']) if arm == 'no_ast' else 0
        output[arm] = {'records': len(selected), 'writer_attempts': len(attempts),
                       'successful_commit_errno_none': commits, 'stale_occ_EAGAIN': stale,
                       'true_AST_EACCES': ast_refusals, 'other_errors': other,
                       'normal_policy_missed_stale_occ': missed_stale,
                       'normal_policy_missed_AST_refusal': missed_ast,
                       'explicit_recovery_skipped_not_an_attempt': skipped}
        totals.update({'records': len(selected), 'writer_attempts': len(attempts),
                       'successful_commit_errno_none': commits, 'stale_occ_EAGAIN': stale,
                       'true_AST_EACCES': ast_refusals, 'other_errors': other,
                       'normal_policy_missed_stale_occ': missed_stale,
                       'normal_policy_missed_AST_refusal': missed_ast,
                       'explicit_recovery_skipped_not_an_attempt': skipped})
    expected = {
        'control': [96, 576, 336, 240, 0, 0, 0, 0, 0],
        'control_conflict': [96, 576, 240, 240, 96, 0, 0, 0, 0],
        'no_retry': [96, 336, 96, 240, 0, 0, 0, 0, 240],
        'no_occ': [96, 576, 576, 0, 0, 0, 240, 0, 0],
        'no_ast': [96, 576, 336, 240, 0, 0, 0, 96, 0],
    }
    keys = ['records', 'writer_attempts', 'successful_commit_errno_none', 'stale_occ_EAGAIN',
            'true_AST_EACCES', 'other_errors', 'normal_policy_missed_stale_occ',
            'normal_policy_missed_AST_refusal', 'explicit_recovery_skipped_not_an_attempt']
    checks = []
    for arm, values in expected.items():
        actual = [output[arm][k] for k in keys]
        checks.append({'id': f'policy.{arm}', 'passed': actual == values, 'actual': actual, 'expected': values})
    checks.append({'id': 'policy.physical_partition', 'passed': totals['writer_attempts'] ==
                   totals['successful_commit_errno_none'] + totals['stale_occ_EAGAIN'] + totals['true_AST_EACCES'] + totals['other_errors'],
                   'actual': dict(totals), 'expected': 'attempts = commits + stale + AST refusals + other'})
    checks.append({'id': 'policy.control_no_injected_failures', 'passed': all(output[a]['normal_policy_missed_stale_occ'] == 0 and
                   output[a]['normal_policy_missed_AST_refusal'] == 0 and output[a]['other_errors'] == 0
                   for a in ('control', 'control_conflict')), 'actual': {a: output[a] for a in ('control', 'control_conflict')}, 'expected': 'no injected misses/errors'})
    report = {'schema': 'lease-nonopen-multiwriter-normal-policy-analysis-v1',
              'status': 'passed' if all(c['passed'] for c in checks) else 'failed',
              'evidence_tier': 'mechanism_derived_from_real_ld_preload_raw',
              'label_note': 'Raw attempt outcomes are arm-relative. This file separately identifies failures relative to the normal control policy.',
              'arms': output, 'totals': dict(totals), 'checks': checks,
              'checks_passed': sum(c['passed'] for c in checks), 'checks_total': len(checks),
              'raw_runs_sha256': sha(raw_path), 'real_agent': {'CIR': None, 'Delta': None, 'Pi': None,
              'Pi_obs': None, 'wall': None, 'tail': None, 'throughput': None, 'tokens': None, 'execution_ready': False}}
    path = result / 'POLICY_ANALYSIS.json'
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'status': report['status'], 'checks': f"{report['checks_passed']}/{report['checks_total']}",
                      'totals': dict(totals), 'sha256': sha(path)}, ensure_ascii=False, indent=2))
    raise SystemExit(0 if report['status'] == 'passed' else 1)


if __name__ == '__main__':
    main()
