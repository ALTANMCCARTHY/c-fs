#!/usr/bin/env python3
"""Independent structural audit of a frozen ACK5 formal preregistration.

This auditor performs no differential and no gated write. It independently
reconstructs cases, predictions, schedule, counts and source hashes before any
formal execution is authorized.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import random

PROJECT = Path('/home/user/Doubao/chats/38458499645828354')
ROOT = PROJECT / 'experiments'
SEED = 2026120927
REPS = 12
RUNNER = ROOT / 'pipeline/ast_ack5_formal.py'
ARMS = {
    'ack3': ROOT / 'cfs/symbol/symbol_diff_ack3.py',
    'ack4': ROOT / 'cfs/symbol/symbol_diff_ack4.py',
    'ack5': ROOT / 'cfs/symbol/symbol_diff_ack5.py',
}
BOUNDARY_PLAN = ROOT / 'results/ast_ack5_boundary_probe/BOUNDARY_PLAN.json'
BOUNDARY_RAW = ROOT / 'results/ast_ack5_boundary_probe/runs.jsonl'
BOUNDARY_SUMMARY = ROOT / 'results/ast_ack5_boundary_probe/summary.json'
BOUNDARY_AUDIT = ROOT / 'results/ast_ack5_boundary_probe/audit.json'
ACK4_PREREG = ROOT / 'results/ast_indirect_return_ack4/PREREGISTRATION.json'
ACK4_RAW = ROOT / 'results/ast_indirect_return_ack4/runs.jsonl'
ACK4_SUMMARY = ROOT / 'results/ast_indirect_return_ack4/summary.json'
ACK4_AUDIT = ROOT / 'results/ast_indirect_return_ack4/audit.json'
PRECHECK_PLAN = ROOT / 'results/ast_ack5_candidate_precheck/attempt04/PRECHECK_PLAN.json'
PRECHECK_RAW = ROOT / 'results/ast_ack5_candidate_precheck/attempt04/runs.jsonl'
PRECHECK_SUMMARY = ROOT / 'results/ast_ack5_candidate_precheck/attempt04/summary.json'
PRECHECK_AUDIT = ROOT / 'results/ast_ack5_candidate_precheck/attempt04/audit.json'
CORE_METHOD = ROOT / 'pipeline/symbol_gate.py'
CORE_TESTS = ROOT / 'tests/test_symbol_gate.py'
PACKAGE_REPORT = ROOT / 'results/ast_ack5_candidate_precheck/PACKAGE_REPORT.json'
ZIP_PATH = PROJECT / 'ACK5_CANDIDATE_V52_20261209.zip'
MANIFEST = ROOT / 'results/ast_ack5_candidate_precheck/PACKAGE_MANIFEST.jsonl'


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path: Path):
    return json.loads(path.read_text(encoding='utf-8'))


def loadl(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding='utf-8').splitlines() if x]


def main(out: Path) -> int:
    pre_path = out / 'PREREGISTRATION.json'
    audit_path = out / 'PREREGISTRATION_AUDIT.json'
    if audit_path.exists():
        raise SystemExit('refusing to overwrite preregistration audit')
    pre = load(pre_path)
    checks = []

    def check(name: str, passed: bool, **detail) -> None:
        checks.append({'name': name, 'passed': bool(passed), **detail})

    digest = sha(pre_path)
    recorded = (out / 'PREREGISTRATION.sha256').read_text().split()[0]
    check('freeze-hash-binding', digest == recorded, preregistration_sha256=digest)
    check('no-formal-execution-before-audit', not any((out / name).exists() for name in
          ('runs.jsonl', 'summary.json', 'FAILED.txt', 'core_regression.json')), new_gated_writes=0)
    check('formal-seed-and-state', pre['schema'] == 'ack5-formal-preregistration-v1'
          and pre['mode'] == 'formal' and pre['status'] == 'frozen_before_any_formal_gated_write'
          and pre['seed'] == SEED and pre['repetitions_per_case'] == REPS)
    check('arms-and-tracks', set(pre['arms']) == {'ack3', 'ack4', 'ack5'}
          and pre['track_arms'] == {'boundary': ['ack3', 'ack4', 'ack5'], 'frozen_compat': ['ack5']}
          and all(Path(pre['arms'][a]).resolve() == ARMS[a] for a in ARMS))

    boundary = load(BOUNDARY_PLAN)['cases']
    frozen = load(ACK4_PREREG)['cases']
    source_cases = [('boundary:' + c['name'], 'boundary', c) for c in boundary]
    source_cases += [('frozen_compat:' + c['name'], 'frozen_compat', c) for c in frozen]
    pre_cases = {c['id']: c for c in pre['cases']}
    mapping_ok = len(pre_cases) == len(source_cases) == 80
    for case_id, track, source in source_cases:
        c = pre_cases.get(case_id)
        mapping_ok = mapping_ok and c is not None and c['track'] == track
        if c is not None:
            mapping_ok = mapping_ok and all(c[k] == source[k] for k in
                ('name', 'symbol', 'before', 'after', 'expected', 'family'))
    check('frozen-case-mapping-80', mapping_ok, boundary=len(boundary), frozen_compat=len(frozen))
    composition = Counter((c['track'], 'parse' if c['family'] == 'parse_failure' else c['expected'])
                          for c in pre['cases'])
    check('case-composition', composition == Counter({
        ('boundary', 'admit'): 15, ('boundary', 'deny'): 14, ('boundary', 'parse'): 1,
        ('boundary', 'unknown'): 5, ('frozen_compat', 'deny'): 30,
        ('frozen_compat', 'admit'): 14, ('frozen_compat', 'parse'): 1,
    }), actual={str(k): v for k, v in composition.items()})
    check('unknown-not-scored-contract', 'exclude from missed/false/ideal scoring' in pre['unknown_rule']
          and sum(c['expected'] == 'unknown' for c in pre['cases']) == 5)

    rng = random.Random(SEED)
    expected_schedule = []
    ordered_cases = [pre_cases[case_id] for case_id, _, _ in source_cases]
    for rep in range(REPS):
        shuffled = list(ordered_cases)
        rng.shuffle(shuffled)
        for c in shuffled:
            arms = list(pre['track_arms'][c['track']])
            if len(arms) > 1:
                rng.shuffle(arms)
            expected_schedule.append({'rep': rep, 'case_id': c['id'], 'arms': arms})
    for index, item in enumerate(expected_schedule):
        item['pair_index'] = index
    check('independent-schedule-reconstruction', pre['schedule'] == expected_schedule
          and len(expected_schedule) == 960)
    arm_counts = Counter(a for item in expected_schedule for a in item['arms'])
    cells = Counter((item['rep'], item['case_id'], a) for item in expected_schedule for a in item['arms'])
    check('planned-writes-and-cells', pre['planned_real_gated_writes'] == 1800
          and pre['planned_by_arm'] == {'ack3': 420, 'ack4': 420, 'ack5': 960}
          and arm_counts == Counter({'ack5': 960, 'ack3': 420, 'ack4': 420})
          and len(cells) == 1800 and set(cells.values()) == {1},
          actual=dict(arm_counts))

    boundary_raw = loadl(BOUNDARY_RAW)
    precheck_raw = loadl(PRECHECK_RAW)
    ack4_raw = loadl(ACK4_RAW)
    expected_predictions = {a: {} for a in ARMS}
    for c in boundary:
        case_id = 'boundary:' + c['name']
        for arm in ('ack3', 'ack4'):
            row = next(r for r in boundary_raw if r['arm'] == arm and r['case'] == c['name'])
            expected_predictions[arm][case_id] = {
                'decision': row['direct_decision'], 'returncode': row['direct_returncode'],
                'basis': 'frozen v0.51 development direct observation'}
        row = next(r for r in precheck_raw if r['track'] == 'boundary' and r['id'] == c['name'])
        expected_predictions['ack5'][case_id] = {
            'decision': row['payload'].get('decision'), 'returncode': row['returncode'],
            'basis': 'frozen v0.52 candidate precheck direct observation'}
    for c in frozen:
        case_id = 'frozen_compat:' + c['name']
        rows = [r for r in ack4_raw if r['arm'] == 'ack4' and r['case'] == c['name']]
        first = rows[0]
        expected_predictions['ack5'][case_id] = {
            'decision': first['direct_decision'], 'returncode': first['direct_returncode'],
            'basis': 'frozen ACK4 formal direct observation; exact ACK5 compatibility target'}
        check('frozen-direct-stable:' + case_id, len(rows) == 12 and all(
            r['direct_decision'] == first['direct_decision']
            and r['direct_returncode'] == first['direct_returncode'] for r in rows))
    check('direct-predictions-exactly-frozen', pre['predicted_direct'] == expected_predictions)

    for arm in ARMS:
        misses = sorted({r['case'] for r in boundary_raw if r['arm'] == arm and r['missed_refusal']})
        false = sorted({r['case'] for r in boundary_raw if r['arm'] == arm and r['false_refusal']})
        check('predicted-error-cases:' + arm,
              pre['predicted_missed_refusal_case_names'][arm] == misses
              and pre['predicted_false_refusal_case_names'][arm] == false,
              missed=misses, false_refusals=false)
        expected_miss_count = 0 if arm == 'ack5' else len(misses)
        expected_false_count = 0 if arm == 'ack5' else len(false)
        check('predicted-error-counts:' + arm,
              pre['predicted_missed_refusal_cases'][arm] == expected_miss_count
              and pre['predicted_false_refusal_cases'][arm] == expected_false_count)

    paths = {
        'runner': RUNNER, 'ack3': ARMS['ack3'], 'ack4': ARMS['ack4'], 'ack5': ARMS['ack5'],
        'gate': ROOT / 'cfs/symbol/writegate_symbol.so', 'boundary_plan': BOUNDARY_PLAN,
        'boundary_raw': BOUNDARY_RAW, 'boundary_summary': BOUNDARY_SUMMARY,
        'boundary_audit': BOUNDARY_AUDIT, 'ack4_preregistration': ACK4_PREREG,
        'ack4_raw': ACK4_RAW, 'ack4_summary': ACK4_SUMMARY, 'ack4_audit': ACK4_AUDIT,
        'precheck_plan': PRECHECK_PLAN, 'precheck_raw': PRECHECK_RAW,
        'precheck_summary': PRECHECK_SUMMARY, 'precheck_audit': PRECHECK_AUDIT,
        'core_method': CORE_METHOD, 'core_tests': CORE_TESTS, 'v52_package_report': PACKAGE_REPORT,
    }
    actual_hashes = {name: sha(path) for name, path in paths.items()}
    check('source-hashes-current', pre['source_hashes'] == actual_hashes)
    check('immutable-anchors-current', all(sha(PROJECT / rel) == h for rel, h in pre['immutable_anchors'].items())
          and pre['immutable_anchors']['experiments/cfs/symbol/symbol_diff_ack5.py'] == actual_hashes['ack5'])
    check('working-paper-anchors', pre['working_anchors_before'] == {
        'paper/main.pdf': '74c8ff68bd26c5bad0b4964b5e82a0f2aea324bdbcd611abd7eee569b4002f95',
        'paper/main.tex': '2b68def0bcd8e044fb899ae97a688a8170401e4e43608ae8fdae5f699e664f07',
        '论文初稿_零配合多Agent写时协调.md': '2b274a00df63a4df57cc128e11502438af6bc09376b22ace707d8070b69e5475',
    } and all(sha(PROJECT / rel) == h for rel, h in pre['working_anchors_before'].items()))
    check('submission-candidates-unchanged', all(sha(PROJECT / rel) == h for rel, h in pre['submission_anchors'].items()))

    candidate_summary = load(PRECHECK_SUMMARY)
    candidate_audit = load(PRECHECK_AUDIT)
    check('candidate-precheck-118-and-434', candidate_summary['status'] == 'passed'
          and candidate_summary['counts']['passed_acceptance_checks'] == 118
          and candidate_audit['status'] == 'passed' and candidate_audit['checks_passed'] == 434
          and candidate_audit['candidate_sha256'] == actual_hashes['ack5'])
    package = load(PACKAGE_REPORT)
    check('v52-package-report-disk-consistency', package['zip_bytes'] == ZIP_PATH.stat().st_size
          and package['zip_sha256'] == sha(ZIP_PATH) == 'a3483002c60ea03c0acd508d1d0eca7c1e861ff591636cd5f66e91c7b7984e6f'
          and package['manifest_sha256'] == sha(MANIFEST) == '341471840b84a6d22a9535265f77f39fa4dafb1de9cec8aea0775b1aeeae75c2'
          and package['members_including_manifest'] == 69 and package['payload_members'] == 68
          and package['member_reread_passed'] == package['member_reread_total'] == 68)
    check('success-is-not-promotion', pre['promotion_authority'] is False
          and pre['real_agent_authority'] is False and '960 ACK5 writes' in pre['ack5_success_criterion'])
    check('real-agent-null', pre['real_agent_results'] is None)
    check('evidence-tier', 'real LD_PRELOAD mechanism writes' in pre['evidence']
          and 'not surrogate, replay, simulation or real-Agent evidence' in pre['evidence'])
    check('no-inferential-overclaim', 'not independent tasks or population-inferential samples' in pre['statistical_scope'])

    failed = [c['name'] for c in checks if not c['passed']]
    audit = {
        'schema': 'ack5-formal-preregistration-independent-audit-v1',
        'generated_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
        'status': 'passed' if not failed else 'failed', 'checks_total': len(checks),
        'checks_passed': len(checks) - len(failed), 'failed': failed, 'checks': checks,
        'preregistration_sha256': digest, 'auditor_sha256': sha(Path(__file__)),
        'runner_sha256': actual_hashes['runner'], 'planned_real_gated_writes': 1800,
        'new_gated_writes': 0, 'direct_differential_runs': 0,
        'execution_authorized': not failed, 'real_agent_results': None,
        'evidence': 'independent structural preregistration audit only; zero differential or gated writes',
    }
    audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: v for k, v in audit.items() if k != 'checks'}, ensure_ascii=False, indent=2))
    return 0 if not failed else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', required=True)
    args = parser.parse_args()
    raise SystemExit(main(Path(args.out).resolve()))
