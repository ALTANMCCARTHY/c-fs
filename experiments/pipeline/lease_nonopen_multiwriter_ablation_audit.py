#!/usr/bin/env python3
"""Independent audit of v0.39 multiwriter raw artifacts.

This auditor does not import the experiment driver or consume its expected payload
hashes as truth. It reconstructs content from the public BASE fixture and rereads
all final/stage/trace artifacts from disk.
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
from pipeline.granularity import BASE


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def shab(data: bytes | str) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def jsonl(path: Path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


def independent_initial(role: str, order: str, conflict: bool) -> str:
    value = BASE + f'\ndef initial_{role}(x):\n    return x + 1\n'
    return value.replace('def _helper(x):', 'def _helper(x, y):') if conflict and role == order[-1] else value


def independent_retry(latest: str, role: str, order: str, conflict: bool) -> str:
    value = latest + f'\ndef retry_{role}(x):\n    return x + 2\n'
    return value.replace('def _helper(x):', 'def _helper(x, y):') if conflict and role == order[-1] else value


def independent_schedule(arm: str, order: str):
    conflict = arm in ('control_conflict', 'no_ast')
    initial = {role: independent_initial(role, order, conflict) for role in order}
    stages = []
    pairs = []
    latest = initial[order[0]]
    stages.append((latest, None))
    pairs.append((shab(BASE), shab(latest)))
    for index, role in enumerate(order[1:], 1):
        if arm == 'no_occ':
            before = latest
            latest = initial[role]
            pairs.append((shab(before), shab(latest)))
            after_initial = latest
            candidate = independent_retry(latest, role, order, conflict)
            pairs.append((shab(latest), shab(candidate)))
            latest = candidate
            stages.append((after_initial, latest))
        elif arm == 'no_retry':
            stages.append((latest, latest))
        else:
            after_initial = latest
            candidate = independent_retry(latest, role, order, conflict)
            pairs.append((shab(latest), shab(candidate)))
            if not (arm == 'control_conflict' and role == order[-1]):
                latest = candidate
            stages.append((after_initial, latest))
    if arm == 'no_ast':
        pairs = []
    return {'initial': initial, 'stages': stages, 'final': latest, 'pairs': pairs}


def audit_record(record: dict):
    failures = []
    arm, order = record['arm'], record['close_order']
    n = len(order)
    expected = independent_schedule(arm, order)
    work = Path(record['work'])
    target = work / 'target.py'
    final = work / 'final-target.py'
    if not final.is_file() or final.read_bytes() != expected['final'].encode():
        failures.append('final_content')
    if not target.is_file() or target.read_bytes() != expected['final'].encode():
        failures.append('target_content')
    if record.get('final_sha256') != shab(expected['final']):
        failures.append('recorded_final_hash')
    if record.get('expected_final_sha256') != shab(expected['final']):
        failures.append('driver_expected_hash')
    for index, (after_initial, after_retry) in enumerate(expected['stages']):
        p = work / 'control' / f'step-{index:02d}-after-initial.py'
        if not p.is_file() or p.read_bytes() != after_initial.encode():
            failures.append(f'stage_{index}_initial')
        q = work / 'control' / f'step-{index:02d}-after-retry.py'
        if index == 0:
            if q.exists():
                failures.append('first_unexpected_retry_snapshot')
        elif not q.is_file() or q.read_bytes() != after_retry.encode():
            failures.append(f'stage_{index}_retry')
    # Content markers independently test loss/refusal semantics, beyond hash equality.
    final_text = expected['final'] if failures else final.read_text(encoding='utf-8')
    for role in order[1:-1] if arm == 'no_occ' else []:
        if f'def initial_{role}(' in final_text or f'def retry_{role}(' in final_text:
            failures.append(f'no_occ_intermediate_survived_{role}')
    if arm == 'no_occ':
        if f'def initial_{order[0]}(' in final_text:
            failures.append('no_occ_first_survived')
        if f'def initial_{order[-1]}(' not in final_text or f'def retry_{order[-1]}(' not in final_text:
            failures.append('no_occ_last_missing')
    if arm == 'no_retry':
        if any(f'def retry_{role}(' in final_text for role in order):
            failures.append('no_retry_unexpected_retry')
    if arm == 'control_conflict':
        if f'def retry_{order[-1]}(' in final_text or 'def _helper(x, y):' in final_text:
            failures.append('control_conflict_committed')
    if arm == 'no_ast':
        if f'def retry_{order[-1]}(' not in final_text or 'def _helper(x, y):' not in final_text:
            failures.append('no_ast_conflict_missing')
    reports = record['writer_reports']
    for index, role in enumerate(order):
        initial = reports.get(role, {}).get('initial', {})
        expected_errno = None if arm == 'no_occ' or index == 0 else 11
        if initial.get('close_errno') != expected_errno:
            failures.append(f'initial_errno_{role}')
        if initial.get('payload_sha256') != shab(expected['initial'][role]):
            failures.append(f'initial_payload_{role}')
        retry = reports.get(role, {}).get('retry')
        if index == 0:
            if retry is not None:
                failures.append('first_retry_not_null')
        elif arm == 'no_retry':
            if not retry or retry.get('skipped') is not True:
                failures.append(f'retry_not_skipped_{role}')
        else:
            if not retry:
                failures.append(f'retry_missing_{role}')
                continue
            expected_errno = 13 if arm == 'control_conflict' and role == order[-1] else None
            if retry.get('close_errno') != expected_errno:
                failures.append(f'retry_errno_{role}')
            after_initial = expected['stages'][index][0]
            candidate = independent_retry(after_initial, role, order, arm in ('control_conflict', 'no_ast'))
            if retry.get('payload_sha256') != shab(candidate):
                failures.append(f'retry_payload_{role}')
    disk_traces = {role: jsonl(work / f'trace-{role}.jsonl') for role in order}
    if disk_traces != record['trace_rows']:
        failures.append('raw_trace_copy_mismatch')
    observed = Counter((row.get('old_sha256'), row.get('new_sha256')) for rows in disk_traces.values() for row in rows)
    if observed != Counter(expected['pairs']):
        failures.append('independent_trace_pairs')
    expected_rejects = {'EAGAIN': 0 if arm == 'no_occ' else n - 1,
                        'EACCES': 1 if arm == 'control_conflict' else 0}
    rows = record['reject_records_parsed']
    actual_rejects = Counter(row.get('errno') for row in rows)
    if actual_rejects != Counter({k: v for k, v in expected_rejects.items() if v}):
        failures.append('reject_counts')
    if any(row.get('syscall') != ('close-stale-base' if row.get('errno') == 'EAGAIN' else 'close-symbol') for row in rows):
        failures.append('reject_syscalls')
    if len(record['attempts']) != (n if arm == 'no_retry' else 2 * n - 1):
        failures.append('attempt_count')
    if any(a['outcome'] != a['expected_outcome'] for a in record['attempts']):
        failures.append('attempt_outcomes')
    if not record['lease_table_unchanged'] or sha(work / 'leases.tsv') != record['lease_sha256_after']:
        failures.append('lease_table')
    residuals = [str(p.relative_to(work)) for p in work.rglob('*')
                 if '.cfs-shadow' in p.name or p.name.endswith('.cfs-base') or p.name.endswith('.cfs-refs')]
    if residuals:
        failures.append('residual_gate_files')
    if record['infrastructure_error'] or any(v != 0 for v in record['process_returncodes'].values()):
        failures.append('infrastructure')
    # Reread every inventoried artifact, not only the files used for semantic checks.
    for item in record['artifacts']:
        p = Path(item['path'])
        if not p.is_file() or p.stat().st_size != item['bytes'] or sha(p) != item['sha256']:
            failures.append('artifact_inventory')
            break
    return failures


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--result', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    result = Path(args.result).resolve()
    snapshot = result / 'audit_snapshot.py'
    if Path(__file__).resolve() != snapshot:
        shutil.copy2(__file__, snapshot)
    prereg = json.loads((result / 'PREREGISTRATION.json').read_text(encoding='utf-8'))
    validation = json.loads((result / 'validation.json').read_text(encoding='utf-8'))
    raw_path = result / 'runs.jsonl'
    records = [json.loads(line) for line in raw_path.read_text(encoding='utf-8').splitlines() if line.strip()]
    details = []
    for record in records:
        failures = audit_record(record)
        details.append({'run_id': record['run_id'], 'arm': record['arm'], 'n_writers': record['n_writers'],
                        'operation': record['operation'], 'close_order': record['close_order'],
                        'passed': not failures, 'failures': failures})
    checks = []
    def check(name, passed, actual, expected):
        checks.append({'id': name, 'passed': bool(passed), 'actual': actual, 'expected': expected})
    check('raw.sha256', sha(raw_path) == validation['raw_runs_sha256'], sha(raw_path), validation['raw_runs_sha256'])
    arm_records = Counter(r['arm'] for r in records)
    arm_attempts = Counter()
    n_records = Counter()
    n_attempts = Counter()
    for r in records:
        arm_attempts[r['arm']] += r['writer_attempts']
        n_records[f"n{r['n_writers']}"] += 1
        n_attempts[f"n{r['n_writers']}"] += r['writer_attempts']
    actual_records = dict(arm_records) | {'total': len(records)} | dict(n_records)
    actual_attempts = dict(arm_attempts) | {'total': sum(r['writer_attempts'] for r in records)} | dict(n_attempts)
    check('partition.records', actual_records == prereg['expected_records'], actual_records, prereg['expected_records'])
    check('partition.attempts', actual_attempts == prereg['expected_writer_attempts'], actual_attempts, prereg['expected_writer_attempts'])
    check('validation.passed', validation['status'] == 'passed' and validation['checks_passed'] == validation['checks_total'],
          {'status': validation['status'], 'checks': [validation['checks_passed'], validation['checks_total']]}, 'passed/all')
    check('raw.unique_ids', len({r['run_id'] for r in records}) == len(records), len({r['run_id'] for r in records}), len(records))
    check('raw.operations', set(r['operation'] for r in records) == set(prereg['operations']), sorted(set(r['operation'] for r in records)), sorted(prereg['operations']))
    for n in (3, 4):
        actual_orders = sorted(set(r['close_order'] for r in records if r['n_writers'] == n))
        check(f'schedule.n{n}', actual_orders == sorted(prereg['orders'][str(n)]), actual_orders, sorted(prereg['orders'][str(n)]))
    for arm in prereg['arms']:
        selected = [d for d in details if d['arm'] == arm]
        check(f'independent.{arm}', all(d['passed'] for d in selected),
              [d for d in selected if not d['passed']], [])
    check('independent.all_records', all(d['passed'] for d in details), [d for d in details if not d['passed']], [])
    check('raw.evidence_tier', all(r['evidence_tier'] == 'mechanism_real_ld_preload' for r in records), sorted(set(r['evidence_tier'] for r in records)), ['mechanism_real_ld_preload'])
    check('raw.unpromoted', validation['promoted'] is False, validation['promoted'], False)
    real = validation['real_agent']
    check('real_agent.null', all(real.get(k) is None for k in ('CIR', 'Delta', 'Pi', 'Pi_obs', 'wall', 'tail', 'throughput', 'tokens')) and real['execution_ready'] is False, real, 'all null/false')
    frozen_match = validation['frozen_before'] == validation['frozen_after']
    frozen_disk = {p: sha(Path(p)) for p in validation['frozen_after']}
    check('frozen.validation_match', frozen_match, {'before': validation['frozen_before'], 'after': validation['frozen_after']}, 'identical')
    check('frozen.disk_match', frozen_disk == validation['frozen_after'], frozen_disk, validation['frozen_after'])
    check('driver.snapshot', sha(result / 'driver_snapshot.py') == sha(Path(__file__).with_name('lease_nonopen_multiwriter_ablation.py')), sha(result / 'driver_snapshot.py'), sha(Path(__file__).with_name('lease_nonopen_multiwriter_ablation.py')))
    check('auditor.snapshot', sha(snapshot) == sha(Path(__file__).resolve()), sha(snapshot), sha(Path(__file__).resolve()))
    dev01 = result.with_name(result.name + '_dev_01')
    dev02 = result.with_name(result.name + '_dev_02')
    if not prereg['development']:
        v1 = json.loads((dev01 / 'validation.json').read_text(encoding='utf-8'))
        v2 = json.loads((dev02 / 'validation.json').read_text(encoding='utf-8'))
        check('development.failure_retained', v1['status'] == 'failed' and v1['raw_runs'] == 20 and v1['writer_attempts'] == 110,
              {'status': v1['status'], 'runs': v1['raw_runs'], 'attempts': v1['writer_attempts']}, 'failed/20/110')
        check('development.corrected_pass', v2['status'] == 'passed' and v2['checks_passed'] == v2['checks_total'] == 107,
              {'status': v2['status'], 'checks': [v2['checks_passed'], v2['checks_total']]}, 'passed/107/107')
        policy = json.loads((result / 'POLICY_ANALYSIS.json').read_text(encoding='utf-8'))
        check('policy.normal_vs_ablated', policy['status'] == 'passed' and policy['checks_passed'] == policy['checks_total'] and
              policy['raw_runs_sha256'] == sha(raw_path) and policy['totals']['normal_policy_missed_stale_occ'] == 240 and
              policy['totals']['normal_policy_missed_AST_refusal'] == 96 and
              policy['totals']['explicit_recovery_skipped_not_an_attempt'] == 240,
              {'status': policy['status'], 'totals': policy['totals']}, 'passed; 240/96/240 injected outcomes')
    audit = {'schema': 'lease-nonopen-multiwriter-independent-audit-v1', 'status': 'passed' if all(c['passed'] for c in checks) else 'failed',
             'result': str(result), 'raw_runs': len(records), 'writer_attempts': actual_attempts['total'],
             'independent_records_passed': sum(d['passed'] for d in details), 'independent_records_total': len(details),
             'checks': checks, 'checks_passed': sum(c['passed'] for c in checks), 'checks_total': len(checks),
             'record_details': details, 'raw_sha256': sha(raw_path), 'validation_sha256': sha(result / 'validation.json'),
             'artifact_members_checked': sum(len(r['artifacts']) for r in records),
             'promoted': False, 'real_agent': real}
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': audit['status'], 'independent_records': f"{audit['independent_records_passed']}/{audit['independent_records_total']}",
                      'checks': f"{audit['checks_passed']}/{audit['checks_total']}", 'raw_sha256': audit['raw_sha256'],
                      'audit_sha256': sha(output)}, ensure_ascii=False, indent=2))
    return 0 if audit['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
