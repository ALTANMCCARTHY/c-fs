#!/usr/bin/env python3
"""Independent disk reconstruction for v0.40 overlapping-interleaving runs.

The auditor does not import the driver or its expected hashes. It independently
constructs the two schedules from BASE and rereads stage, payload, trace, report,
reject and artifact-inventory files.
"""
from __future__ import annotations
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from pipeline import lease_crossowner_nonopen_concurrency_ttl as common
from pipeline.granularity import BASE


def sha(path: Path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def shab(value: bytes | str):
    return hashlib.sha256(value.encode() if isinstance(value, str) else value).hexdigest()


def jsonl(path: Path):
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


def roles_for_retry(family: str, n: int):
    if family == 'fresh_chain':
        return ('B', 'D') if n == 4 else ('B',)
    return tuple(reversed('ABCD'[:n][1:]))


def schedule(family: str, n: int, arm: str):
    roles = 'ABCD'[:n]
    events = []
    def add(kind, role, phase='initial', chunk=None):
        a = {'kind': kind, 'role': role, 'phase': phase}
        if chunk is not None:
            a['chunk'] = chunk
        events.append(a)
    if family == 'fresh_chain':
        add('open', 'A'); add('write', 'A', chunk=1)
        add('open', 'B'); add('write', 'B', chunk=1); add('write', 'A', chunk=2)
        events.append({'kind': 'parallel', 'actions': [{'kind': 'write', 'role': 'B', 'phase': 'initial', 'chunk': 2},
                                                        {'kind': 'close', 'role': 'A', 'phase': 'initial'}]})
        add('open', 'C'); add('write', 'C', chunk=1)
        if n == 4:
            add('open', 'D'); add('write', 'D', chunk=1)
        add('close', 'B'); add('write', 'C', chunk=2); add('close', 'C')
        if n == 4:
            add('write', 'D', chunk=2); add('close', 'D')
    elif family == 'preopen_reverse_retry':
        for role in roles:
            add('open', role); add('write', role, chunk=1)
        add('write', 'A', chunk=2)
        events.append({'kind': 'parallel', 'actions': [{'kind': 'write', 'role': 'B', 'phase': 'initial', 'chunk': 2},
                                                        {'kind': 'close', 'role': 'A', 'phase': 'initial'}]})
        for role in roles[1:]:
            if role != 'B':
                add('write', role, chunk=2)
            add('close', role)
    else:
        raise ValueError(family)
    if arm != 'no_retry':
        for role in roles_for_retry(family, n):
            add('open', role, 'retry'); add('write', role, 'retry', 1)
            add('write', role, 'retry', 2); add('close', role, 'retry')
    return events


def reconstruct(family: str, n: int, arm: str):
    current = BASE
    opened = {}
    closes = []
    traces = []
    conflict_role = roles_for_retry(family, n)[-1]
    for event in schedule(family, n, arm):
        for a in event['actions'] if event['kind'] == 'parallel' else [event]:
            role, phase = a['role'], a['phase']
            key = role + ':' + phase
            if a['kind'] == 'open':
                marker, addition = ('initial', 1) if phase == 'initial' else ('retry', 2)
                payload = current + f'\ndef {marker}_{role}(x):\n    return x + {addition}\n'
                if phase == 'retry' and arm in ('control_conflict', 'no_ast') and role == conflict_role:
                    payload = payload.replace('def _helper(x):', 'def _helper(x, y):')
                opened[key] = (current, payload)
            elif a['kind'] == 'close':
                base_text, payload = opened[key]
                before = current
                stale = arm != 'no_occ' and base_text != current
                denied = arm == 'control_conflict' and phase == 'retry' and role == conflict_role
                if stale:
                    outcome, error = 'stale_occ_backpressure', 11
                elif denied:
                    outcome, error = 'true_refusal', 13
                else:
                    outcome, error = 'correct_admission', None
                    current = payload
                if not stale and arm != 'no_ast':
                    traces.append((shab(before), shab(payload)))
                closes.append({'role': role, 'phase': phase, 'base': base_text, 'payload': payload,
                               'outcome': outcome, 'errno': error, 'after': current})
    return {'opened': opened, 'closes': closes, 'traces': traces, 'final': current}


def audit_record(row: dict):
    failures = []
    family, n, arm = row['family'], row['n_writers'], row['arm']
    work = Path(row['work'])
    expected = reconstruct(family, n, arm)
    final = work / 'final-target.py'
    if not final.is_file() or final.read_bytes() != expected['final'].encode():
        failures.append('final_snapshot')
    if (work / 'target.py').read_bytes() != expected['final'].encode():
        failures.append('target_content')
    if row['final_sha256'] != shab(expected['final']) or row['expected_final_sha256'] != shab(expected['final']):
        failures.append('final_hashes')
    if row['writer_attempts'] != len(expected['closes']) or len(row['attempts']) != len(expected['closes']):
        failures.append('attempt_count')
    for index, c in enumerate(expected['closes']):
        role, phase = c['role'], c['phase']
        key = role + ':' + phase
        base_file = work / 'control' / f'base-{role}-{phase}.py'
        payload_file = work / 'control' / f'payload-{role}-{phase}.py'
        if not base_file.is_file() or base_file.read_bytes() != c['base'].encode():
            failures.append('base_' + key)
        if not payload_file.is_file() or payload_file.read_bytes() != c['payload'].encode():
            failures.append('payload_' + key)
        stage = work / 'control' / f"stage-{index:02d}-{role}-{phase}.py"
        if not stage.is_file() or stage.read_bytes() != c['after'].encode():
            failures.append(f'stage_{index}')
        report = row['attempt_reports_at_close'].get(role, {}).get(phase, {})
        if report.get('close_errno') != c['errno']:
            failures.append('errno_' + key)
        if report.get('base_sha256') != shab(c['base']) or report.get('payload_sha256') != shab(c['payload']):
            failures.append('report_hashes_' + key)
        if report.get('write_complete') is not True or report.get('bytes_reported') != len(c['payload'].encode()) or len(report.get('chunks', [])) != 2:
            failures.append('write_' + key)
        attempt = row['attempts'][index]
        if attempt['outcome'] != c['outcome'] or attempt['expected_outcome'] != c['outcome']:
            failures.append('outcome_' + key)
        if attempt['role'] != role or attempt['phase'] != phase or attempt['close_index'] != index:
            failures.append('order_' + key)
    for role in 'ABCD'[:n]:
        disk_report = json.loads((work / f'writer-{role}-report.json').read_text())
        if disk_report != row['writer_reports'][role] or disk_report.get('writer_exception') is not None:
            failures.append('final_report_' + role)
    events = json.loads((work / 'schedule-events.json').read_text())
    if events != row['schedule_events']:
        failures.append('event_copy')
    observed_order = [(a['role'], a.get('phase', 'initial')) for e in events for a in e['actions'] if a['kind'] == 'close']
    if observed_order != [(c['role'], c['phase']) for c in expected['closes']]:
        failures.append('disk_close_order')
    if not row['parallel_dispatches'] or not row['required_partial_windows']:
        failures.append('required_overlap_windows')
    if family == 'fresh_chain' and not row['post_commit_opens']:
        failures.append('postcommit_open_missing')
    if family == 'preopen_reverse_retry':
        for key, (base_text, _) in expected['opened'].items():
            if key.endswith(':initial') and base_text != BASE:
                failures.append('preopen_nonbase')
    if not all(x.get('descriptive_only') is True for x in row['actual_interval_intersections']):
        failures.append('clock_overlap_not_descriptive')
    disk_traces = {role: jsonl(work / f'trace-{role}.jsonl') for role in 'ABCD'[:n]}
    if disk_traces != row['trace_rows']:
        failures.append('trace_copy')
    observed_pairs = Counter((x.get('old_sha256'), x.get('new_sha256')) for values in disk_traces.values() for x in values)
    if observed_pairs != Counter(expected['traces']):
        failures.append('trace_pairs')
    rejects, parse_errors = common.rejects(work)
    if rejects != row['reject_records_parsed'] or parse_errors:
        failures.append('reject_copy')
    expected_rejects = Counter()
    for c in expected['closes']:
        if c['errno'] == 11:
            expected_rejects[('EAGAIN', 'close-stale-base', row['writer_pids'][c['role']])] += 1
        elif c['errno'] == 13:
            expected_rejects[('EACCES', 'close-symbol', row['writer_pids'][c['role']])] += 1
    if Counter((x.get('errno'), x.get('syscall'), x.get('pid')) for x in rejects) != expected_rejects:
        failures.append('reject_semantics')
    if sha(work / 'leases.tsv') != row['lease_sha256_after'] or not row['lease_table_unchanged']:
        failures.append('lease_table')
    residuals = [str(p.relative_to(work)) for p in work.rglob('*') if '.cfs-shadow' in p.name or p.name.endswith('.cfs-base') or p.name.endswith('.cfs-refs')]
    if residuals:
        failures.append('residual_gate_files')
    if row['infrastructure_error'] or any(x != 0 for x in row['process_returncodes'].values()):
        failures.append('infrastructure')
    if arm == 'no_ast' and observed_pairs:
        failures.append('no_ast_unexpected_trace')
    if arm == 'no_retry':
        expected_skips = sum(1 for c in reconstruct(family, n, 'control')['closes'] if c['phase'] == 'initial' and c['outcome'] == 'stale_occ_backpressure')
        if len(row['expected_skipped_recovery']) != expected_skips or any(row['writer_reports'][x['role']].get('skipped_recovery') != ['retry'] for x in row['expected_skipped_recovery']):
            failures.append('no_retry_skips')
    for item in row['artifacts']:
        path = Path(item['path'])
        if not path.is_file() or path.stat().st_size != item['bytes'] or sha(path) != item['sha256']:
            failures.append('artifact_inventory')
            break
    return failures


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--result', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    result = Path(args.result).resolve()
    snapshot = result / 'audit_snapshot.py'
    if Path(__file__).resolve() != snapshot:
        shutil.copy2(__file__, snapshot)
    prereg = json.loads((result / 'PREREGISTRATION.json').read_text())
    validation = json.loads((result / 'validation.json').read_text())
    raw_path = result / 'runs.jsonl'
    rows = [json.loads(x) for x in raw_path.read_text().splitlines() if x.strip()]
    details = []
    for row in rows:
        failures = audit_record(row)
        details.append({'run_id': row['run_id'], 'arm': row['arm'], 'family': row['family'],
                        'n_writers': row['n_writers'], 'passed': not failures, 'failures': failures})
    checks = []
    def check(name, passed, actual, expected):
        checks.append({'id': name, 'passed': bool(passed), 'actual': actual, 'expected': expected})
    check('raw.sha256', sha(raw_path) == validation['raw_runs_sha256'], sha(raw_path), validation['raw_runs_sha256'])
    record_counts, attempt_counts, physical = Counter(), Counter(), Counter()
    for row in rows:
        for key in (row['arm'], f"n{row['n_writers']}", row['family'], 'total'):
            record_counts[key] += 1
            attempt_counts[key] += row['writer_attempts']
        physical.update(a['outcome'] for a in row['attempts'])
    check('partition.records', dict(record_counts) == prereg['expected_records'], dict(record_counts), prereg['expected_records'])
    check('partition.attempts', dict(attempt_counts) == prereg['expected_writer_attempts'], dict(attempt_counts), prereg['expected_writer_attempts'])
    check('partition.physical', dict(physical) == prereg['expected_physical_outcomes'], dict(physical), prereg['expected_physical_outcomes'])
    check('validation.passed', validation['status'] == 'passed' and validation['checks_passed'] == validation['checks_total'],
          {'status': validation['status'], 'checks': [validation['checks_passed'], validation['checks_total']]}, 'passed/all')
    check('raw.unique_ids', len({r['run_id'] for r in rows}) == len(rows), len({r['run_id'] for r in rows}), len(rows))
    check('raw.operations', set(r['operation'] for r in rows) == set(prereg['operations']), sorted(set(r['operation'] for r in rows)), sorted(prereg['operations']))
    check('raw.families', set(r['family'] for r in rows) == set(prereg['families']), sorted(set(r['family'] for r in rows)), sorted(prereg['families']))
    for arm in prereg['arms']:
        selected = [d for d in details if d['arm'] == arm]
        check('independent.' + arm, all(d['passed'] for d in selected), [d for d in selected if not d['passed']], [])
    for family in prereg['families']:
        selected = [d for d in details if d['family'] == family]
        check('independent.' + family, all(d['passed'] for d in selected), [d for d in selected if not d['passed']], [])
    check('independent.all_records', all(d['passed'] for d in details), [d for d in details if not d['passed']], [])
    check('raw.evidence_tier', all(r['evidence_tier'] == 'mechanism_real_ld_preload' for r in rows), sorted(set(r['evidence_tier'] for r in rows)), ['mechanism_real_ld_preload'])
    check('raw.clock_descriptive', validation['clock_intersection_descriptive_only'] is True, validation['clock_intersection_descriptive_only'], True)
    check('raw.unpromoted', validation['promoted'] is False, validation['promoted'], False)
    real = validation['real_agent']
    check('real_agent.null', all(real.get(k) is None for k in ('CIR', 'Delta', 'Pi', 'Pi_obs', 'wall', 'tail', 'throughput', 'tokens')) and real['execution_ready'] is False, real, 'all null/false')
    frozen_disk = {p: sha(Path(p)) for p in validation['frozen_after']}
    check('frozen.validation_match', validation['frozen_before'] == validation['frozen_after'], 'before/after', 'identical')
    check('frozen.disk_match', frozen_disk == validation['frozen_after'], frozen_disk, validation['frozen_after'])
    check('driver.snapshot', sha(result / 'driver_snapshot.py') == sha(ROOT / 'pipeline/lease_nonopen_overlapping_interleavings.py'), sha(result / 'driver_snapshot.py'), sha(ROOT / 'pipeline/lease_nonopen_overlapping_interleavings.py'))
    check('auditor.snapshot', sha(snapshot) == sha(Path(__file__).resolve()), sha(snapshot), sha(Path(__file__).resolve()))
    policy = json.loads((result / 'POLICY_ANALYSIS.json').read_text())
    check('policy.normal_vs_physical', policy['status'] == 'passed' and policy['checks_passed'] == policy['checks_total'] and policy['raw_runs_sha256'] == sha(raw_path),
          {'status': policy['status'], 'checks': [policy['checks_passed'], policy['checks_total']]}, 'passed/all/raw-match')
    if not prereg['development']:
        dev_expected = {'01': ('failed', 14, 58), '02': ('failed', 51, 58), '03': ('failed', 46, 58), '04': ('passed', 58, 58)}
        for suffix, expected in dev_expected.items():
            dev = json.loads((result.with_name(result.name + '_dev_' + suffix) / 'validation.json').read_text())
            actual = (dev['status'], dev['checks_passed'], dev['checks_total'])
            check('development.' + suffix, actual == expected, actual, expected)
    audit = {'schema': 'lease-nonopen-overlapping-interleavings-independent-audit-v1',
             'status': 'passed' if all(c['passed'] for c in checks) else 'failed', 'result': str(result),
             'raw_runs': len(rows), 'writer_attempts': sum(r['writer_attempts'] for r in rows),
             'independent_records_passed': sum(d['passed'] for d in details), 'independent_records_total': len(details),
             'checks': checks, 'checks_passed': sum(c['passed'] for c in checks), 'checks_total': len(checks),
             'record_details': details, 'raw_sha256': sha(raw_path), 'validation_sha256': sha(result / 'validation.json'),
             'policy_sha256': sha(result / 'POLICY_ANALYSIS.json'),
             'artifact_members_checked': sum(len(r['artifacts']) for r in rows), 'promoted': False, 'real_agent': real}
    output = Path(args.output)
    output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': audit['status'], 'records': f"{audit['independent_records_passed']}/{audit['independent_records_total']}",
                      'checks': f"{audit['checks_passed']}/{audit['checks_total']}", 'artifacts': audit['artifact_members_checked'],
                      'audit_sha256': sha(output)}, ensure_ascii=False, indent=2))
    return 0 if audit['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
