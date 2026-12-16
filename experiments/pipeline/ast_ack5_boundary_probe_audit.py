#!/usr/bin/env python3
"""Independent raw/disk/fresh-differential audit for the ACK5 boundary probe."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile


def now():
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', required=True)
    ap.add_argument('--out', required=True)
    args = ap.parse_args()
    root = Path(args.root).resolve()
    plan = load(root / 'BOUNDARY_PLAN.json')
    static = load(root / 'static_analysis.json')
    summary = load(root / 'summary.json')
    rows = [json.loads(x) for x in (root / 'runs.jsonl').read_text(encoding='utf-8').splitlines() if x]
    cases = {c['name']: c for c in plan['cases']}
    case_list = plan['cases']
    checks = []

    def check(name, passed, detail=None):
        checks.append({'name': name, 'passed': bool(passed), 'detail': detail})

    check('plan_schema', plan['schema'] == 'ack5-decidable-boundary-probe-plan-v1')
    check('seed', plan['seed'] == summary['seed'] == 2026120925)
    check('development_only', plan['mode'] == 'development_boundary_probe' and not plan['ack5_preregistered'] and not summary['ack5_preregistered'])
    check('case_count', len(case_list) == len(cases) == static['cases'] == summary['cases'] == 35)
    check('planned_writes', plan['planned_real_gated_writes'] == summary['real_gated_writes'] == len(rows) == 70)
    check('arms', list(plan['arms']) == list(summary['arms']) == ['ack3', 'ack4'])
    check('static_passed', static['status'] == 'passed' and static['classifier_checks_passed'] == static['ack4_prediction_checks_passed'] == 35)
    check('static_plan_hash', static['plan_sha256'] == sha(root / 'BOUNDARY_PLAN.json'))
    check('static_before_writes', static['generated_at'] <= min(r['timestamp'] for r in rows))
    check('no_failure_marker', not (root / 'FAILED.txt').exists())
    check('source_hashes', all(summary['source_hashes'][key] == sha(root / filename) for key, filename in [
        ('plan', 'BOUNDARY_PLAN.json'), ('static_analysis', 'static_analysis.json'), ('raw', 'runs.jsonl')]))
    check('runner_hash', summary['source_hashes']['runner'] == sha(Path(__file__).with_name('ast_ack5_boundary_probe.py')))
    check('frozen_anchors', summary['frozen_anchors_unchanged'] and summary['immutable_anchors_before'] == summary['immutable_anchors_after'] == plan['immutable_anchors'])
    check('no_shadow', summary['shadow_leftovers'] == [] and not [p for p in root.rglob('*') if '.cfs-shadow-' in p.name])
    check('execution_clean', summary['probe_execution_clean'])
    check('real_agent_null', summary['real_agent_results'] == {
        'execution_ready': False, 'cir': None, 'delta': None, 'pi': None, 'pi_obs': None,
        'wall': None, 'tail': None, 'throughput': None, 'tokens': None})
    check('recommendation', summary['recommendation'] == 'proceed_to_bounded_ACK5_development_not_formal_preregistration')

    rng = random.Random(plan['seed'])
    shuffled = list(case_list)
    rng.shuffle(shuffled)
    expected_schedule = []
    for index, c in enumerate(shuffled):
        arms = ['ack3', 'ack4']
        rng.shuffle(arms)
        expected_schedule.append((index, c['name'], arms))
    check('schedule_exact', [(x['pair_index'], x['case'], x['arms']) for x in plan['schedule']] == expected_schedule)
    expected_order = [(idx, order, cname, arm) for idx, cname, arms in expected_schedule for order, arm in enumerate(arms)]
    actual_order = [(r['pair_index'], r['order_index'], r['case'], r['arm']) for r in rows]
    check('raw_order_exact', actual_order == expected_order)
    check('unique_run_ids', len({r['run_id'] for r in rows}) == len(rows))

    spec = importlib.util.spec_from_file_location('ack5probe', Path(__file__).with_name('ast_ack5_boundary_probe.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    static_by_case = {r['case']: r for r in static['rows']}
    fresh_classifier = 0
    for c in case_list:
        symbol = 'api' if c['family'] == 'unleased_control' else c['symbol']
        before = module.classify(c['before'], symbol)
        after = module.classify(c['after'], symbol)
        labels = sorted(set(before['labels']) | set(after['labels']))
        sr = static_by_case[c['name']]
        check(f"fresh_classifier:{c['name']}", labels == sr['observed_labels'] and set(c['required_labels']) <= set(labels), labels)
        fresh_classifier += 1

    fresh_direct = 0
    raw_valid = 0
    with tempfile.TemporaryDirectory(prefix='ack5-boundary-audit-') as td:
        tmp = Path(td)
        for c in case_list:
            for arm, differ in plan['arms'].items():
                work = tmp / f"{fresh_direct:03d}"
                work.mkdir()
                old, new = work / 'old.py', work / 'new.py'
                old.write_text(c['before'], encoding='utf-8')
                new.write_text(c['after'], encoding='utf-8')
                proc = subprocess.run([sys.executable, differ, str(old), str(new), c['symbol']],
                                      capture_output=True, text=True, cwd=work, timeout=30)
                try:
                    payload = json.loads(proc.stdout.strip().splitlines()[-1])
                except Exception:
                    payload = {'unparsed_stdout': proc.stdout}
                matching = [r for r in rows if r['case'] == c['name'] and r['arm'] == arm]
                check(f"fresh_direct_unique:{c['name']}:{arm}", len(matching) == 1)
                if len(matching) == 1:
                    r = matching[0]
                    check(f"fresh_direct:{c['name']}:{arm}",
                          proc.returncode == r['direct_returncode'] and payload.get('decision') == r['direct_decision']
                          and payload.get('decision') == r['observed_decision'],
                          {'returncode': proc.returncode, 'decision': payload.get('decision')})
                fresh_direct += 1

    for r in rows:
        c = cases[r['case']]
        name = r['run_id']
        target = Path(r['target'])
        final = target.read_text(encoding='utf-8')
        candidate = target.with_name('candidate.py').read_text(encoding='utf-8')
        expected_hash = hashlib.sha256(final.encode()).hexdigest()
        observed = 'admit' if final == c['after'] and c['before'] != c['after'] else 'deny' if final == c['before'] else 'unexpected'
        known = c['expected'] in ('admit', 'deny')
        ideal = c['after'] if c['expected'] == 'admit' else c['before'] if c['expected'] == 'deny' else None
        valid = True
        fields = {
            'before': hashlib.sha256(c['before'].encode()).hexdigest() == r['before_sha256'],
            'after': hashlib.sha256(c['after'].encode()).hexdigest() == r['after_sha256'] and candidate == c['after'],
            'final': expected_hash == r['final_sha256'],
            'observed': observed == r['observed_decision'],
            'known': known == r['semantic_scored'],
            'ideal': r['final_matches_ideal'] == (final == ideal if known else None),
            'miss': r['missed_refusal'] == (known and c['expected'] == 'deny' and final == c['after']),
            'false': r['false_refusal'] == (known and c['expected'] == 'admit' and final != c['after']),
            'unexpected': r['unexpected_final'] == (final not in (c['before'], c['after'])),
            'release': r['release_error'] is None,
            'mismatch': not r['direct_gate_mismatch'],
            'no_unexpected': not r['unexpected_final'],
        }
        valid = all(fields.values())
        raw_valid += int(valid)
        check(f"raw_disk:{name}", valid, fields if not valid else None)

    for arm in ('ack3', 'ack4'):
        ar = [r for r in rows if r['arm'] == arm]
        expected_counts = {
            'writes': len(ar),
            'semantic_denies': sum(r['expected'] == 'deny' for r in ar),
            'semantic_admits': sum(r['expected'] == 'admit' for r in ar),
            'semantic_unknown': sum(r['expected'] == 'unknown' for r in ar),
            'missed_refusals': sum(r['missed_refusal'] for r in ar),
            'false_refusals': sum(r['false_refusal'] for r in ar),
            'unexpected_final': sum(r['unexpected_final'] for r in ar),
            'direct_gate_mismatches': sum(r['direct_gate_mismatch'] for r in ar),
            'release_errors': sum(r['release_error'] is not None for r in ar),
            'parse_failures_closed': sum(r['family'] == 'parse_failure' and r['observed_decision'] == 'deny' for r in ar),
            'outside_documented_scope': sum(r['outside_ack4_documented_scope'] for r in ar),
        }
        check(f'counts:{arm}', summary['counts'][arm] == expected_counts, expected_counts)

    ack4 = [r for r in rows if r['arm'] == 'ack4']
    misses = sorted({r['case'] for r in ack4 if r['missed_refusal']})
    false = sorted({r['case'] for r in ack4 if r['false_refusal']})
    unknown = {r['case']: r['observed_decision'] for r in ack4 if r['expected'] == 'unknown'}
    check('ack4_miss_set', misses == summary['ack4_missed_refusal_cases'] and len(misses) == 8, misses)
    check('ack4_false_set', false == summary['ack4_false_refusal_cases'] and len(false) == 5, false)
    check('ack4_unknown_set', unknown == summary['ack4_unknown_observations'] and len(unknown) == 5, unknown)
    check('unknown_not_scored', all(r['final_matches_ideal'] is None and not r['missed_refusal'] and not r['false_refusal'] for r in rows if r['expected'] == 'unknown'))

    passed = sum(c['passed'] for c in checks)
    report = {
        'schema': 'ack5-boundary-probe-independent-audit-v1', 'generated_at': now(),
        'status': 'passed' if passed == len(checks) else 'failed',
        'checks_passed': passed, 'checks_total': len(checks),
        'raw_rows': len(rows), 'raw_disk_rows_recomputed': raw_valid,
        'fresh_classifier_rechecks': fresh_classifier,
        'fresh_direct_differentials': fresh_direct,
        'new_gated_writes_during_audit': 0,
        'ack4_missed_refusal_cases': misses, 'ack4_false_refusal_cases': false,
        'ack4_unknown_observations': unknown,
        'failed_checks': [c for c in checks if not c['passed']],
        'checks': checks,
        'source_hashes': {
            'audit_script': sha(Path(__file__)), 'runner': summary['source_hashes']['runner'],
            'plan': sha(root / 'BOUNDARY_PLAN.json'), 'static': sha(root / 'static_analysis.json'),
            'raw': sha(root / 'runs.jsonl'), 'summary': sha(root / 'summary.json'),
        },
        'evidence': 'independent raw/disk/hash/count audit with fresh direct differentials and deterministic classifier rechecks; no gated writes, no real-Agent evidence',
        'real_agent_results': None,
    }
    Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: v for k, v in report.items() if k not in ('checks', 'failed_checks')}, ensure_ascii=False, indent=2))
    if report['status'] != 'passed':
        print(json.dumps(report['failed_checks'], ensure_ascii=False, indent=2))
        raise SystemExit(1)


if __name__ == '__main__':
    main()
