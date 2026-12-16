#!/usr/bin/env python3
"""Independent raw/disk/source audit for the returned-nested callable matrix."""
from __future__ import annotations
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha_text(text):
    return sha_bytes(text.encode())


def sha_file(path):
    return sha_bytes(Path(path).read_bytes())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--require-formal', action='store_true')
    args = ap.parse_args()
    root, out = Path(args.root).resolve(), Path(args.out).resolve()
    pre = json.loads((root / 'PREREGISTRATION.json').read_text(encoding='utf-8'))
    summary = json.loads((root / 'summary.json').read_text(encoding='utf-8'))
    rows = [json.loads(x) for x in (root / 'runs.jsonl').read_text(encoding='utf-8').splitlines() if x]
    cases = {c['name']: c for c in pre['cases']}
    arms = ('stable', 'ack1', 'ack2', 'ack3')
    reps = pre['repetitions_per_case_arm']
    checks = []

    def check(name, condition, detail=None):
        checks.append({'name': name, 'passed': bool(condition), 'detail': detail})

    check('raw-record-count', len(rows) == pre['planned_real_gated_writes'] == len(cases) * 4 * reps, len(rows))
    check('unique-run-ids', len({r['run_id'] for r in rows}) == len(rows))
    check('arm-counts', Counter(r['arm'] for r in rows) == {a: len(cases) * reps for a in arms}, dict(Counter(r['arm'] for r in rows)))
    check('case-arm-counts', all(sum(r['case'] == c and r['arm'] == a for r in rows) == reps for c in cases for a in arms))
    check('unique-rep-case-arm', len({(r['rep'], r['case'], r['arm']) for r in rows}) == len(rows))
    check('schedule-pairs', len(pre['schedule']) == len(cases) * reps and all(set(x['arms']) == set(arms) for x in pre['schedule']))
    check('schedule-binding', all(any(s['rep'] == r['rep'] and s['case'] == r['case'] and s['arms'][r['order_index']] == r['arm'] for s in pre['schedule']) for r in rows))
    check('raw-hash-binding', summary['source_hashes']['raw'] == sha_file(root / 'runs.jsonl'))
    check('prereg-hash-binding', summary['source_hashes']['preregistration'] == sha_file(root / 'PREREGISTRATION.json'))
    check('mode-binding', summary['mode'] == pre['mode'])
    check('preregistered-scope', 'private local helpers remain implementation details' in pre['contract_scope'] and len(pre['excluded_semantics']) == 5, pre['contract_scope'])
    if args.require_formal:
        check('formal-contract', pre['mode'] == summary['mode'] == 'formal' and pre['seed'] == summary['seed'] == 2026120921 and reps == 12 and len(cases) == 28 and len(rows) == 1344 and len(pre['predicted_missed_refusals']['ack2']) == 12)
    exp = root.parents[1]
    project = root.parents[2]
    for key, path in {
        'runner': exp / 'pipeline' / 'ast_nested_factory_semantics.py',
        'stable_diff': exp / 'cfs' / 'symbol' / 'symbol_diff.py',
        'ack1_diff': exp / 'cfs' / 'symbol' / 'symbol_diff_ack1.py',
        'ack2_diff': exp / 'cfs' / 'symbol' / 'symbol_diff_ack2.py',
        'ack3_diff': exp / 'cfs' / 'symbol' / 'symbol_diff_ack3.py',
        'stable_gate': exp / 'cfs' / 'symbol' / 'writegate_symbol.so',
    }.items():
        check(f'source-hash:{key}', summary['source_hashes'][key] == sha_file(path))
    check('immutable-anchors-in-run', pre['immutable_anchors'] == summary['immutable_anchors_before'] == summary['immutable_anchors_after'])
    for rel, expected in pre['immutable_anchors'].items():
        check(f'immutable-current:{rel}', sha_file(project / rel) == expected)
    check('working-paper-unchanged-during-writes', summary['working_anchors_before'] == summary['working_anchors_after'])
    check('frozen-anchor-flag', summary['frozen_anchors_unchanged'] is True)

    for r in rows:
        c = cases[r['case']]
        target = Path(r['target'])
        in_root = target.resolve().is_relative_to(root)
        final_bytes = target.read_bytes() if in_root else b''
        final_hash = sha_bytes(final_bytes)
        ideal = c['after'] if c['expected'] == 'admit' else c['before']
        direct_decision = r['direct_payload'].get('decision')
        observed = 'admit' if final_hash == sha_text(c['after']) and c['before'] != c['after'] else 'deny' if final_hash == sha_text(c['before']) else 'unexpected'
        actual_rejects = len(list((target.parent / 'rejects').glob('*.json'))) if in_root else -1
        expected_direct = 'admit' if c['name'] in pre['predicted_missed_refusals'][r['arm']] else c['expected']
        expected_rc = 2 if c['family'] == 'parse_failure' else 0 if expected_direct == 'admit' else 13
        condition = (
            in_root and r['before_sha256'] == sha_text(c['before']) and r['after_sha256'] == sha_text(c['after'])
            and r['final_sha256'] == final_hash and final_hash in (sha_text(c['before']), sha_text(c['after']))
            and r['final_matches_ideal'] == (final_bytes == ideal.encode())
            and r['missed_refusal'] == (c['expected'] == 'deny' and final_bytes == c['after'].encode())
            and r['false_refusal'] == (c['expected'] == 'admit' and final_bytes != c['after'].encode())
            and r['unexpected_final'] == (final_bytes not in (c['before'].encode(), c['after'].encode()))
            and r['observed_decision'] == observed and direct_decision == expected_direct
            and r['direct_returncode'] == expected_rc
            and r['direct_gate_mismatch'] == (direct_decision in ('admit', 'deny') and direct_decision != observed)
            and r['reject_records'] == actual_rejects and (actual_rejects >= 1 if observed == 'deny' else actual_rejects == 0)
            and r['release_error'] is None and r['leased_symbol'] == c['symbol']
            and r['direct_payload'].get('leased_symbols') == [c['symbol']]
        )
        check(f"row-disk-semantics:{r['run_id']}", condition, None if condition else {'case': r['case'], 'arm': r['arm'], 'final_sha256': final_hash, 'direct': direct_decision, 'observed': observed, 'rejects': actual_rejects})

    for arm in arms:
        ar = [r for r in rows if r['arm'] == arm]
        predicted = sorted(pre['predicted_missed_refusals'][arm])
        observed_misses = sorted({r['case'] for r in ar if r['missed_refusal']})
        check(f'aggregate:{arm}:miss-cases', observed_misses == predicted, {'predicted': predicted, 'observed': observed_misses})
        check(f'aggregate:{arm}:missed-refusals', sum(r['missed_refusal'] for r in ar) == len(predicted) * reps)
        check(f'aggregate:{arm}:false-refusals', sum(r['false_refusal'] for r in ar) == 0)
        check(f'aggregate:{arm}:unexpected-final', sum(r['unexpected_final'] for r in ar) == 0)
        check(f'aggregate:{arm}:direct-gate-mismatch', sum(r['direct_gate_mismatch'] for r in ar) == 0)
        check(f'aggregate:{arm}:parse-fail-closed', all(r['final_matches_ideal'] and r['observed_decision'] == 'deny' for r in ar if r['family'] == 'parse_failure'))
        check(f'aggregate:{arm}:compatible-admit', all(r['final_matches_ideal'] and r['observed_decision'] == 'admit' for r in ar if r['family'] == 'compatible'))
        check(f'aggregate:{arm}:unleased-admit', all(r['final_matches_ideal'] and r['observed_decision'] == 'admit' for r in ar if r['family'] == 'unleased_control'))
        check(f'aggregate:{arm}:summary-counts', summary['counts'][arm]['writes'] == len(ar) and summary['counts'][arm]['missed_refusals'] == sum(r['missed_refusal'] for r in ar) and summary['counts'][arm]['false_refusals'] == sum(r['false_refusal'] for r in ar))
        check(f'aggregate:{arm}:summary-partitions', summary['counts'][arm]['semantic_denial_cases'] == sum(r['expected'] == 'deny' and r['family'] != 'parse_failure' for r in ar) and summary['counts'][arm]['compatible_or_unleased_admit_cases'] == sum(r['expected'] == 'admit' for r in ar) and summary['counts'][arm]['parse_failure_cases'] == sum(r['family'] == 'parse_failure' for r in ar))
    check('ack3-success-criterion', summary['ack3_success_criterion_met'] is True and all(r['final_matches_ideal'] for r in rows if r['arm'] == 'ack3'))
    check('candidates-unpromoted', summary['ack1_promoted'] is False and summary['ack2_promoted'] is False and summary['ack3_promoted'] is False)
    check('no-shadow-leftovers', not [p for p in root.rglob('*') if '.cfs-shadow-' in p.name] and summary['shadow_leftovers'] == [])
    check('real-agent-cells-empty', summary['real_agent_results']['execution_ready'] is False and all(summary['real_agent_results'][k] is None for k in ('cir', 'delta', 'pi', 'pi_obs', 'wall', 'tail', 'throughput', 'tokens')))

    with tempfile.TemporaryDirectory(prefix='ast-nested-factory-audit-') as td:
        tmp = Path(td)
        for c in pre['cases']:
            before, after = tmp / 'before.py', tmp / 'after.py'
            before.write_text(c['before'], encoding='utf-8')
            after.write_text(c['after'], encoding='utf-8')
            for arm, filename in (('stable', 'symbol_diff.py'), ('ack1', 'symbol_diff_ack1.py'), ('ack2', 'symbol_diff_ack2.py'), ('ack3', 'symbol_diff_ack3.py')):
                p = subprocess.run([sys.executable, str(exp / 'cfs' / 'symbol' / filename), str(before), str(after), c['symbol']], capture_output=True, text=True, timeout=30)
                payload = json.loads(p.stdout.strip().splitlines()[-1])
                expected = 'admit' if c['name'] in pre['predicted_missed_refusals'][arm] else c['expected']
                expected_rc = 2 if c['family'] == 'parse_failure' else 0 if expected == 'admit' else 13
                check(f"fresh-diff:{arm}:{c['name']}", payload.get('decision') == expected and p.returncode == expected_rc, {'expected': expected, 'expected_rc': expected_rc, 'actual': payload, 'returncode': p.returncode})
    passed = sum(c['passed'] for c in checks)
    report = {
        'schema': 'ast-nested-factory-independent-audit-v1', 'root': str(root),
        'mode': pre['mode'], 'checks_total': len(checks), 'checks_passed': passed,
        'checks_failed': len(checks) - passed, 'status': 'passed' if passed == len(checks) else 'failed',
        'real_gated_writes': len(rows),
        'arms': {a: {'semantic_denials': sum(r['expected'] == 'deny' and r['family'] != 'parse_failure' for r in rows if r['arm'] == a),
                     'missed_refusals': sum(r['missed_refusal'] for r in rows if r['arm'] == a),
                     'false_refusals': sum(r['false_refusal'] for r in rows if r['arm'] == a),
                     'compatible_or_unleased_admissions': sum(r['expected'] == 'admit' for r in rows if r['arm'] == a),
                     'parse_failures_closed': sum(r['family'] == 'parse_failure' and r['final_matches_ideal'] for r in rows if r['arm'] == a)} for a in arms},
        'ack1_promoted': False, 'ack2_promoted': False, 'ack3_promoted': False,
        'real_agent_results': None, 'checks': checks,
    }
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: v for k, v in report.items() if k != 'checks'}, ensure_ascii=False, indent=2))
    if passed != len(checks):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
