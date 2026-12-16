#!/usr/bin/env python3
"""Independent raw/final-text audit for the ACK4 five-arm real-write matrix."""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT.parent
ARMS = ('stable', 'ack1', 'ack2', 'ack3', 'ack4')
SOURCES = {
    'stable_diff': ROOT / 'cfs' / 'symbol' / 'symbol_diff.py',
    'ack1_diff': ROOT / 'cfs' / 'symbol' / 'symbol_diff_ack1.py',
    'ack2_diff': ROOT / 'cfs' / 'symbol' / 'symbol_diff_ack2.py',
    'ack3_diff': ROOT / 'cfs' / 'symbol' / 'symbol_diff_ack3.py',
    'ack4_diff': ROOT / 'cfs' / 'symbol' / 'symbol_diff_ack4.py',
    'stable_gate': ROOT / 'cfs' / 'symbol' / 'writegate_symbol.so',
    'runner': ROOT / 'pipeline' / 'ast_indirect_return_semantics.py',
}
FROZEN = {
    'experiments/cfs/symbol/symbol_diff.py': '02ef442de6384dc65b1bb175c3aa80e26de80673766d139f117f2a8ba91729d4',
    'experiments/cfs/symbol/symbol_diff_ack1.py': '2bae31b5194ea57cafbacfb7d2a497d23e886350b1efb74f71618cf8952d0d5e',
    'experiments/cfs/symbol/symbol_diff_ack2.py': '6cf719b894cc67647a1b35daddc6e641651fe3fb5462b236fce283f6e56a66d7',
    'experiments/cfs/symbol/symbol_diff_ack3.py': '769e9a7bca190944c353424b1f63099d540636589a5650b798ffdc36402a5344',
    'experiments/results/ast_contract_semantics_ack1/runs.jsonl': 'aac301dc1565f75be4cda3e7bc79560ebe0e72d1b38f7e8667288b90d2d08cfc',
    'experiments/results/ast_decorator_semantics_ack2/runs.jsonl': '8cfa12e8c4c149c0d1d763032d9a2a42309dddf71ccfecef3499dfc053f29231',
    'experiments/results/ast_nested_factory_ack3/runs.jsonl': '84b8b1dd998e53c6070dfbc092b86182de4ab5c1255cb8250ae220c331e9672a',
    'paper/main.pdf': '9b685c8f6e3101ca364791381a73e1094f765bcf2a684dbf0904c8f5a76f9d23',
    'paper/main.tex': 'bb354b9793980beaaada30f78354c6c0c16081b61349058e724bc7bb26fd5d53',
    'paper/issta27/main.pdf': '4e6b844eaa8b1c5c4e3afb691ddf554934fcc8232ffa8ef0a63b4853d74f2ec9',
    'paper/sais27/main.pdf': 'ef9af513e6b55139b6f63266b306abf13a0a64f66afb8e734720580b3df80b64',
}


def now():
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha_text(text):
    return sha_bytes(text.encode())


def sha_file(path):
    return sha_bytes(Path(path).read_bytes())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    args = ap.parse_args()
    out = Path(args.out).resolve()
    pre_path, raw_path = out / 'PREREGISTRATION.json', out / 'runs.jsonl'
    pre = json.loads(pre_path.read_text(encoding='utf-8'))
    rows = [json.loads(x) for x in raw_path.read_text(encoding='utf-8').splitlines() if x]
    summary = json.loads((out / 'summary.json').read_text(encoding='utf-8'))
    cases = {c['name']: c for c in pre['cases']}
    sources = {k: sha_file(p) for k, p in SOURCES.items()}
    audit = {
        'schema': 'ast-indirect-return-independent-audit-v1', 'generated_at': now(),
        'matrix_mode': pre['mode'], 'checks': [], 'checks_passed': 0, 'checks_total': 0,
        'fresh_differential': [], 'fresh_differential_passed': 0,
        'raw_runs_sha256': sha_file(raw_path), 'preregistration_sha256': sha_file(pre_path),
        'summary_sha256': sha_file(out / 'summary.json'),
        'source_hashes_before_audit': sources, 'real_agent_results': None,
    }

    def check(name, passed, **detail):
        audit['checks'].append({'name': name, 'passed': bool(passed), **detail})

    expected = len(cases) * len(ARMS) * pre['repetitions_per_case_arm']
    check('expected-raw-count', len(rows) == expected == pre['planned_real_gated_writes'], expected=expected, actual=len(rows))
    check('unique-run-ids', len({r['run_id'] for r in rows}) == len(rows))
    check('unique-cells', len({(r['rep'], r['case'], r['arm']) for r in rows}) == len(rows))
    check('arm-set', {r['arm'] for r in rows} == set(ARMS))
    check('failed-marker-absent', not (out / 'FAILED.txt').exists())
    schedule = {(item['rep'], item['case']): item['arms'] for item in pre['schedule']}
    check('frozen-formal-contract', pre['mode'] != 'formal' or (
        pre['seed'] == 2026120923 and pre['repetitions_per_case_arm'] == 12 and len(cases) == 45
        and len(rows) == 2700 and len(pre['predicted_missed_refusals']['ack3']) == 26
        and pre['predicted_false_refusals']['ack3'] == ['direct-to-alias-same-target']))
    check('formal-case-composition', pre['mode'] != 'formal' or (
        Counter('parse' if c['family'] == 'parse_failure' else c['expected'] for c in cases.values())
        == Counter({'deny': 30, 'admit': 14, 'parse': 1})))
    check('bounded-scope-preregistered', len(pre['excluded_semantics']) == 7
          and 'unique simple aliases' in pre['contract_scope'] and 'transitive returns' in pre['contract_scope'])
    check('source-hashes-match-summary', all(summary['source_hashes'][k] == v for k, v in sources.items()))
    check('ack4-source-matches-preregistration', pre['ack4_diff_sha256'] == sources['ack4_diff'])
    check('summary-raw-hash', summary['source_hashes']['raw'] == audit['raw_runs_sha256'])
    check('summary-preregistration-hash', summary['source_hashes']['preregistration'] == audit['preregistration_sha256'])
    check('ack4-source-unchanged-during-run', summary['ack4_source_unchanged_during_run'])
    check('immutable-anchors', all(sha_file(PROJECT / rel) == h for rel, h in FROZEN.items()))
    check('runner-frozen-anchors', summary['frozen_anchors_unchanged'])
    check('no-shadow-leftovers', not summary['shadow_leftovers'])
    check('real-agent-cells-empty', pre['real_agent_results'] is None
          and summary['real_agent_results']['execution_ready'] is False
          and all(v is None for k, v in summary['real_agent_results'].items() if k != 'execution_ready')
          and all(r.get('real_agent_results') is None for r in rows))
    check('all-candidates-unpromoted', all(summary[k] is False for k in ('ack1_promoted', 'ack2_promoted', 'ack3_promoted', 'ack4_promoted')))
    compat_path = ROOT / 'results' / 'ast_indirect_return_ack4_compat.json'
    scope_path = ROOT / 'results' / 'ast_indirect_return_ack4_scope_checks.json'
    compat = json.loads(compat_path.read_text(encoding='utf-8'))
    scope = json.loads(scope_path.read_text(encoding='utf-8'))
    check('backward-compat-72-of-72', compat['compatibility_passed'] == compat['compatibility_checks'] == 72
          and compat['ack4_diff_sha256'] == sources['ack4_diff'])
    check('direct-prechecks-225-of-225', scope['matrix_direct_passed'] == scope['matrix_direct_checks'] == 225
          and scope['boundary_observations_passed'] == scope['boundary_checks'] == 10
          and scope['ack4_diff_sha256'] == sources['ack4_diff'])
    aggregate = {a: Counter() for a in ARMS}

    for r in rows:
        c = cases[r['case']]
        arm = r['arm']
        target = Path(r['target'])
        final = target.read_text(encoding='utf-8')
        expected_direct = ('admit' if c['name'] in pre['predicted_missed_refusals'][arm]
                           else 'deny' if c['name'] in pre['predicted_false_refusals'][arm]
                           else c['expected'])
        ideal = c['after'] if c['expected'] == 'admit' else c['before']
        observed = 'admit' if final == c['after'] and c['before'] != c['after'] else 'deny' if final == c['before'] else 'unexpected'
        direct = r['direct_payload']
        checks = {
            'target-under-output': target.is_relative_to(out),
            'before-after-unique': c['before'] != c['after'],
            'before-hash': sha_text(c['before']) == r['before_sha256'],
            'after-hash': sha_text(c['after']) == r['after_sha256'],
            'final-hash': sha_text(final) == r['final_sha256'],
            'direct-decision': direct.get('decision') == expected_direct == r['direct_decision'],
            'direct-returncode': r['direct_returncode'] == (2 if c['family'] == 'parse_failure' else 0 if expected_direct == 'admit' else 13),
            'direct-stderr-clean': r['direct_stderr'] == '',
            'symbol': r['leased_symbol'] == c['symbol'],
            'final-disk': final == (c['after'] if expected_direct == 'admit' else c['before']),
            'observed': observed == expected_direct == r['observed_decision'],
            'no-unexpected-final': final in (c['before'], c['after']) and not r['unexpected_final'],
            'direct-gate-match': not r['direct_gate_mismatch'] and direct.get('decision') == observed,
            'write-rc': r['write_returncode'] in (0, 1, 13),
            'release': r['release_error'] is None,
            'miss-accounted': r['missed_refusal'] == (c['expected'] == 'deny' and final == c['after']),
            'false-refusal-accounted': r['false_refusal'] == (c['expected'] == 'admit' and final != c['after']),
            'reject-accounting': r['reject_records'] >= 1 if observed == 'deny' else r['reject_records'] == 0,
            'randomized-order': schedule[(r['rep'], r['case'])][r['order_index']] == arm,
            'real-agent-null': r.get('real_agent_results') is None,
        }
        if arm == 'ack4':
            checks['ack4-final-ideal'] = final == ideal and r['final_matches_ideal']
            checks['ack4-parse-fail-closed'] = c['family'] != 'parse_failure' or (direct.get('decision') == 'deny' and r['direct_returncode'] == 2 and final == c['before'])
        passed = all(checks.values())
        aggregate[arm]['writes'] += 1
        check(f"raw:{r['run_id']}", passed, failed=[k for k, v in checks.items() if not v])
        for key in ('missed_refusals', 'false_refusals', 'unexpected_final', 'direct_gate_mismatches'):
            if key == 'direct_gate_mismatches':
                aggregate[arm][key] += int(r['direct_gate_mismatch'])
            elif key.endswith('s'):
                aggregate[arm][key] += int(r[key[:-1]])
            else:
                aggregate[arm][key] += int(r[key])
        aggregate[arm]['release_errors'] += int(r['release_error'] is not None)

    reps = pre['repetitions_per_case_arm']
    for arm in ARMS:
        ar = [r for r in rows if r['arm'] == arm]
        expected_denials = sum(c['expected'] == 'deny' and c['family'] != 'parse_failure' for c in cases.values()) * reps
        expected_admits = sum(c['expected'] == 'admit' for c in cases.values()) * reps
        expected_parse = sum(c['family'] == 'parse_failure' for c in cases.values()) * reps
        expected_misses = len(pre['predicted_missed_refusals'][arm]) * reps
        expected_false = len(pre['predicted_false_refusals'][arm]) * reps
        actual, reported = aggregate[arm], summary['counts'][arm]
        check(f'aggregate:{arm}', actual['writes'] == len(ar) == reported['writes']
              and actual['missed_refusals'] == reported['missed_refusals'] == expected_misses
              and actual['false_refusals'] == reported['false_refusals'] == expected_false
              and actual['unexpected_final'] == reported['unexpected_final'] == 0
              and actual['direct_gate_mismatches'] == reported['direct_gate_mismatches'] == 0
              and actual['release_errors'] == reported['release_errors'] == 0
              and reported['semantic_denial_cases'] == expected_denials
              and reported['compatible_or_unleased_admit_cases'] == expected_admits
              and reported['parse_failure_cases'] == expected_parse,
              expected_misses=expected_misses, expected_false_refusals=expected_false,
              actual=dict(actual), reported=reported)
        observed_miss = sorted(c['name'] for c in cases.values() if any(r['case'] == c['name'] and r['arm'] == arm and r['missed_refusal'] for r in rows))
        observed_false = sorted(c['name'] for c in cases.values() if any(r['case'] == c['name'] and r['arm'] == arm and r['false_refusal'] for r in rows))
        check(f'observed-cases:{arm}', observed_miss == sorted(pre['predicted_missed_refusals'][arm])
              and observed_false == sorted(pre['predicted_false_refusals'][arm])
              and summary['observed_miss_cases'][arm] == observed_miss
              and summary['observed_false_refusal_cases'][arm] == observed_false,
              observed_miss=observed_miss, observed_false=observed_false)
    check('ack4-success-criterion', summary['ack4_success_criterion_met'])
    check('ack4-zero-missed', summary['counts']['ack4']['missed_refusals'] == 0)
    check('ack4-zero-false-refusals', summary['counts']['ack4']['false_refusals'] == 0)
    check('ack3-equivalent-alias-false-refusal-accounted', pre['mode'] != 'formal' or summary['counts']['ack3']['false_refusals'] == 12)
    check('no-competing-unexpected-state', all(not r['unexpected_final'] and not r['direct_gate_mismatch'] and r['release_error'] is None for r in rows))

    tmp = out / 'audit_diff_tmp'
    tmp.mkdir(exist_ok=False)
    try:
        for c in cases.values():
            old, new = tmp / 'old.py', tmp / 'new.py'
            old.write_text(c['before'], encoding='utf-8')
            new.write_text(c['after'], encoding='utf-8')
            for arm in ARMS:
                expected_direct = ('admit' if c['name'] in pre['predicted_missed_refusals'][arm]
                                   else 'deny' if c['name'] in pre['predicted_false_refusals'][arm]
                                   else c['expected'])
                differ = SOURCES['stable_diff' if arm == 'stable' else f'{arm}_diff']
                p = subprocess.run([sys.executable, str(differ), str(old), str(new), c['symbol']],
                                   capture_output=True, text=True, timeout=30)
                payload = json.loads(p.stdout.strip().splitlines()[-1])
                expected_rc = 2 if c['family'] == 'parse_failure' else 0 if expected_direct == 'admit' else 13
                passed = payload.get('decision') == expected_direct and p.returncode == expected_rc
                if arm == 'ack4' and c['family'] != 'parse_failure':
                    passed = passed and payload.get('conflicts') == ([c['symbol']] if c['expected'] == 'deny' else [])
                audit['fresh_differential'].append({'case': c['name'], 'arm': arm, 'passed': passed,
                                                    'expected': expected_direct, 'actual': payload, 'returncode': p.returncode})
    finally:
        for name in ('old.py', 'new.py'):
            path = tmp / name
            if path.exists():
                path.unlink()
        tmp.rmdir()
    audit['fresh_differential_passed'] = sum(r['passed'] for r in audit['fresh_differential'])
    check('fresh-differential-complete', len(audit['fresh_differential']) == len(cases) * len(ARMS))
    check('fresh-differential-passed', audit['fresh_differential_passed'] == len(audit['fresh_differential']))
    audit['checks_passed'] = sum(c['passed'] for c in audit['checks'])
    audit['checks_total'] = len(audit['checks'])
    audit['status'] = 'passed' if audit['checks_passed'] == audit['checks_total'] else 'failed'
    audit['source_hashes_after_audit'] = {k: sha_file(p) for k, p in SOURCES.items()}
    audit['audit_runner_sha256'] = sha_file(Path(__file__))
    audit['frozen_anchor_hashes_after_audit'] = {rel: sha_file(PROJECT / rel) for rel in FROZEN}
    audit['evidence'] = f"independent audit of {len(rows)} real LD_PRELOAD writes plus {len(audit['fresh_differential'])} fresh direct differentials; no additional gated writes; not real-agent evidence"
    (out / 'audit.json').write_text(json.dumps(audit, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: v for k, v in audit.items() if k not in ('checks', 'fresh_differential')}, ensure_ascii=False, indent=2))
    if audit['status'] != 'passed':
        for c in audit['checks']:
            if not c['passed']:
                print('FAILED', json.dumps(c, ensure_ascii=False))
        raise SystemExit(1)


if __name__ == '__main__':
    main()
