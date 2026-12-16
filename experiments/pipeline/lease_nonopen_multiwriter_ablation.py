#!/usr/bin/env python3
"""Preregistered three/four-writer schedule generalization of OCC/AST ablations.

Only real LD_PRELOAD writer processes are executed. Frozen MOA1 and v0.38
result-directory ablation binaries are reused without promotion. No LLM agent.
"""
from __future__ import annotations
import argparse
from collections import Counter
import base64
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from pipeline import lease_crossowner_nonopen_concurrency_ttl as base
from pipeline.granularity import BASE

SEED = 2026120826
OPERATIONS = ('pwrite', 'writev', 'pwritev', 'pwritev2')
ARMS = ('control', 'control_conflict', 'no_retry', 'no_occ', 'no_ast')
N3_ORDERS = ('BAC', 'BCA', 'ACB', 'CBA', 'CAB', 'ABC')
N4_ORDERS = ('ABCD', 'ABDC', 'ACBD', 'CDBA', 'DACB', 'DBCA')
ABL = ROOT / 'results/lease_nonopen_occ_ttl_ablation'
NO_OCC_SO = ABL / 'ablation_build/no_occ/no_occ.so'
NO_AST_SO = ABL / 'ablation_build/no_ast/no_ast.so'
REAL_AGENT = dict(base.REAL_AGENT_NULL)


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def sha_bytes(data: bytes | str) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def initial_text(role: str, order: str, scenario: str) -> str:
    text = BASE + f'\ndef initial_{role}(x):\n    return x + 1\n'
    if scenario == 'conflict' and role == order[-1]:
        text = text.replace('def _helper(x):', 'def _helper(x, y):')
    return text


def retry_text(latest: str, role: str, order: str, scenario: str) -> str:
    text = latest + f'\ndef retry_{role}(x):\n    return x + 2\n'
    if scenario == 'conflict' and role == order[-1]:
        text = text.replace('def _helper(x):', 'def _helper(x, y):')
    return text


def expected_schedule(arm: str, order: str):
    scenario = 'conflict' if arm in {'control_conflict', 'no_ast'} else 'compatible'
    initial = {role: initial_text(role, order, scenario) for role in order}
    first = order[0]
    latest = initial[first]
    stages = [{'index': 0, 'role': first, 'after_initial': latest, 'after_retry': None}]
    pairs = [(sha_bytes(BASE), sha_bytes(latest))]
    if arm == 'no_occ':
        for index, role in enumerate(order[1:], 1):
            latest = initial[role]
            pairs.append((sha_bytes(stages[-1]['after_retry'] or stages[-1]['after_initial']), sha_bytes(latest)))
            after_initial = latest
            latest = retry_text(latest, role, order, scenario)
            pairs.append((sha_bytes(after_initial), sha_bytes(latest)))
            stages.append({'index': index, 'role': role, 'after_initial': after_initial, 'after_retry': latest})
    else:
        for index, role in enumerate(order[1:], 1):
            after_initial = latest
            if arm == 'no_retry':
                stages.append({'index': index, 'role': role, 'after_initial': after_initial, 'after_retry': latest})
                continue
            candidate = retry_text(latest, role, order, scenario)
            pairs.append((sha_bytes(latest), sha_bytes(candidate)))
            denied = arm == 'control_conflict' and role == order[-1]
            if not denied:
                latest = candidate
            stages.append({'index': index, 'role': role, 'after_initial': after_initial,
                           'after_retry': latest, 'retry_candidate': candidate, 'retry_denied': denied})
    return {'scenario': scenario, 'initial': initial, 'stages': stages, 'final': latest,
            'trace_pairs': [] if arm == 'no_ast' else pairs, 'n_writers': len(order)}


def build_attempts(arm: str, expected: dict, reports: dict, stage_ok: bool):
    order = ''.join(s['role'] for s in expected['stages'])
    attempts = []
    for step in expected['stages']:
        role, index = step['role'], step['index']
        report = reports.get(role, {}).get('initial', {})
        if arm == 'no_occ' or index == 0:
            expected_outcome = 'correct_admission'
            passed = report.get('close_errno') is None
            outcome = 'correct_admission' if passed else 'false_refusal'
        else:
            expected_outcome = 'stale_occ_backpressure'
            passed = report.get('close_errno') == 11
            outcome = 'stale_occ_backpressure' if passed else 'missed_stale_occ'
        attempts.append({'role': role, 'phase': f'initial_step_{index}', 'expected_outcome': expected_outcome,
                         'outcome': outcome, 'payload_sha256': sha_bytes(expected['initial'][role]), 'report': report})
        if index == 0 or arm == 'no_retry':
            continue
        retry = reports.get(role, {}).get('retry') or {}
        candidate = step.get('retry_candidate')
        if arm == 'no_occ':
            candidate = step['after_retry']
        denied = arm == 'control_conflict' and role == order[-1]
        expected_outcome = 'true_refusal' if denied else 'correct_admission'
        if denied:
            passed = retry.get('close_errno') == 13
            outcome = 'true_refusal' if passed else ('missed_refusal' if retry.get('close_errno') is None else 'other_error')
        else:
            passed = retry.get('close_errno') is None
            outcome = 'correct_admission' if passed else 'false_refusal'
        attempts.append({'role': role, 'phase': f'explicit_retry_step_{index}', 'expected_outcome': expected_outcome,
                         'outcome': outcome, 'payload_sha256': sha_bytes(candidate), 'report': retry})
    return attempts


WRITER = r'''
import base64, ctypes, errno, hashlib, json, os, sys, time
from pathlib import Path
operation, encoded_base, target = sys.argv[1:4]
role, scenario, order, control, retry_mode = sys.argv[4:9]
BASE = base64.b64decode(encoded_base).decode()
control = Path(control)
libc = ctypes.CDLL(None, use_errno=True)
for name in ('pwrite', 'writev', 'pwritev', 'pwritev2'):
    getattr(libc, name).restype = ctypes.c_ssize_t
libc.pwrite.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_long]
class IOVec(ctypes.Structure):
    _fields_ = [('iov_base', ctypes.c_void_p), ('iov_len', ctypes.c_size_t)]
def sha(data):
    if isinstance(data, str): data = data.encode()
    return hashlib.sha256(data).hexdigest()
def conflict(text): return text.replace('def _helper(x):', 'def _helper(x, y):')
def initial_text():
    text = BASE + f'\ndef initial_{role}(x):\n    return x + 1\n'
    return conflict(text) if scenario == 'conflict' and role == order[-1] else text
def retry_text(latest):
    text = latest + f'\ndef retry_{role}(x):\n    return x + 2\n'
    return conflict(text) if scenario == 'conflict' and role == order[-1] else text
def wait_file(path, timeout=30.0):
    deadline = time.monotonic() + timeout
    while not Path(path).exists():
        if time.monotonic() > deadline: raise TimeoutError('barrier: ' + str(path))
        time.sleep(0.002)
def snapshot(destination): Path(destination).write_bytes(Path(target).read_bytes())
def pending_open(payload):
    report = {'pid': os.getpid(), 'operation': operation, 'open_errno': None,
              'write_errno': None, 'close_errno': None, 'writer_exception': None,
              'opened': False, 'write_complete': False, 'bytes_reported': 0,
              'chunks': [], 'payload_sha256': sha(payload), 'open_epoch': time.time(),
              'write_finished_epoch': None, 'close_started_epoch': None, 'final_sha256': None}
    fd = None
    try:
        fd = os.open(target, os.O_WRONLY | os.O_TRUNC | os.O_CLOEXEC)
        report['opened'] = True
        data = payload.encode()
        if operation == 'pwrite':
            buf = ctypes.create_string_buffer(data)
            ctypes.set_errno(0)
            n = libc.pwrite(fd, ctypes.cast(buf, ctypes.c_void_p), len(data), 0)
        else:
            cuts = (len(data) // 3, (2 * len(data)) // 3)
            chunks = [data[:cuts[0]], data[cuts[0]:cuts[1]], data[cuts[1]:]]
            buffers = [ctypes.create_string_buffer(chunk) for chunk in chunks]
            iov = (IOVec * len(chunks))(*[IOVec(ctypes.cast(buf, ctypes.c_void_p), len(chunk))
                                           for buf, chunk in zip(buffers, chunks)])
            report['chunks'] = [len(chunk) for chunk in chunks]
            ctypes.set_errno(0)
            if operation == 'writev': n = libc.writev(fd, iov, len(iov))
            elif operation == 'pwritev': n = libc.pwritev(fd, iov, len(iov), 0)
            else: n = libc.pwritev2(fd, iov, len(iov), 0, 0)
        report['bytes_reported'] = int(n) if n >= 0 else 0
        if n < 0: report['write_errno'] = ctypes.get_errno() or errno.EIO
        elif n != len(data): report['write_errno'] = errno.EIO
        else: report['write_complete'] = True
        report['write_finished_epoch'] = time.time()
    except OSError as exc:
        if not report['opened']: report['open_errno'] = exc.errno
        else: report['write_errno'] = exc.errno
    except Exception as exc:
        report['writer_exception'] = type(exc).__name__ + ': ' + str(exc)
    return fd, report
def close_pending(fd, report):
    if fd is None: return
    try:
        report['close_started_epoch'] = time.time()
        os.close(fd)
    except OSError as exc: report['close_errno'] = exc.errno
    try: report['final_sha256'] = sha(Path(target).read_bytes())
    except Exception: pass
def write_complete(payload):
    fd, report = pending_open(payload)
    close_pending(fd, report)
    return report
result = {'mode': 'multiwriter', 'pid': os.getpid(), 'role': role, 'scenario': scenario,
          'close_order': order, 'retry': None, 'writer_exception': None}
try:
    fd, initial = pending_open(initial_text())
    (control / f'ready-{role}').write_text('ready\n')
    for peer in order: wait_file(control / f'ready-{peer}')
    index = order.index(role)
    if index: wait_file(control / f'step-{index-1:02d}-done')
    close_pending(fd, initial)
    result['initial'] = initial
    snapshot(control / f'step-{index:02d}-after-initial.py')
    if index:
        if retry_mode == 'no_retry':
            result['retry'] = {'skipped': True, 'writer_exception': None}
        else:
            latest = Path(target).read_text(encoding='utf-8')
            result['retry'] = write_complete(retry_text(latest))
        snapshot(control / f'step-{index:02d}-after-retry.py')
    (control / f'step-{index:02d}-done').write_text('done\n')
    wait_file(control / f'step-{len(order)-1:02d}-done')
    result['final_sha256_observed'] = sha(Path(target).read_bytes())
except Exception as exc:
    result['writer_exception'] = type(exc).__name__ + ': ' + str(exc)
print(json.dumps(result))
'''


def run_record(work: Path, arm: str, operation: str, order: str, gate: Path, block: int):
    work.mkdir(parents=True)
    target = work / 'target.py'
    target.write_text(BASE, encoding='utf-8')
    (work / 'base.py').write_text(BASE, encoding='utf-8')
    control = work / 'control'
    control.mkdir()
    expected = expected_schedule(arm, order)
    scenario = expected['scenario']
    now = int(time.time())
    leases = work / 'leases.tsv'
    base.write_lease_rows(leases, [(target, 'api-owner', now + 900, 'api'),
                                   (target, 'helper-owner', now + 900, '_helper')],
                          f'{SEED}:{arm}:{operation}:{order}:{work}')
    lease_before = sha(leases)
    envs = {role: base.gate_env(work, gate, f'writer-{role}', None, False,
                                f'trace-{role}.jsonl', f'rejects-{role}', f'audit-{role}.log') for role in order}
    command = [sys.executable, '-c', WRITER, operation, base64.b64encode(BASE.encode()).decode(), str(target)]
    retry_mode = 'no_retry' if arm == 'no_retry' else 'retry'
    started = time.perf_counter_ns()
    processes = {role: subprocess.Popen(command + [role, scenario, order, str(control), retry_mode],
                                        cwd=work, env=envs[role], stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, text=True) for role in order}
    timed_out = False
    try:
        outputs = {role: processes[role].communicate(timeout=75) for role in order}
    except subprocess.TimeoutExpired:
        timed_out = True
        for proc in processes.values(): proc.kill()
        outputs = {role: processes[role].communicate() for role in order}
    wall_ms = (time.perf_counter_ns() - started) / 1e6
    reports = {}
    for role in order:
        stdout, stderr = outputs[role]
        (work / f'writer-{role}.stdout').write_text(stdout, encoding='utf-8')
        (work / f'writer-{role}.stderr').write_text(stderr, encoding='utf-8')
        reports[role] = base.parse_report(stdout)
        (work / f'writer-{role}-report.json').write_text(json.dumps(reports[role], indent=2), encoding='utf-8')
    final_bytes = target.read_bytes() if target.exists() else None
    if final_bytes is not None:
        (work / 'final-target.py').write_bytes(final_bytes)
    stage_results = []
    for step in expected['stages']:
        index = step['index']
        initial_path = control / f'step-{index:02d}-after-initial.py'
        initial_ok = initial_path.is_file() and initial_path.read_bytes() == step['after_initial'].encode()
        retry_path = control / f'step-{index:02d}-after-retry.py'
        if index == 0:
            retry_ok = not retry_path.exists() and step['after_retry'] is None
        else:
            retry_ok = retry_path.is_file() and retry_path.read_bytes() == step['after_retry'].encode()
        stage_results.append({'index': index, 'role': step['role'], 'after_initial_ok': initial_ok,
                              'after_retry_ok': retry_ok,
                              'after_initial_sha256': sha(initial_path) if initial_path.exists() else None,
                              'after_retry_sha256': sha(retry_path) if retry_path.exists() else None,
                              'expected_after_initial_sha256': sha_bytes(step['after_initial']),
                              'expected_after_retry_sha256': sha_bytes(step['after_retry']) if step['after_retry'] is not None else None})
    stage_ok = all(s['after_initial_ok'] and s['after_retry_ok'] for s in stage_results)
    traces = {role: base.jsonl(work / f'trace-{role}.jsonl') for role in order}
    observed_pairs = Counter((row.get('old_sha256'), row.get('new_sha256')) for rows in traces.values() for row in rows)
    expected_pairs = Counter(expected['trace_pairs'])
    trace_ok = observed_pairs == expected_pairs
    reject_rows, reject_errors = base.rejects(work)
    eagain = [r for r in reject_rows if r.get('errno') == 'EAGAIN']
    eacces = [r for r in reject_rows if r.get('errno') == 'EACCES']
    expected_eagain = 0 if arm == 'no_occ' else len(order) - 1
    expected_eacces = 1 if arm == 'control_conflict' else 0
    reject_ok = (len(eagain) == expected_eagain and len(eacces) == expected_eacces and
                 len(reject_rows) == expected_eagain + expected_eacces and
                 all(r.get('syscall') == 'close-stale-base' for r in eagain) and
                 all(r.get('syscall') == 'close-symbol' for r in eacces) and
                 {r.get('pid') for r in eagain} == ({processes[r].pid for r in order[1:]} if expected_eagain else set()) and
                 (not expected_eacces or eacces[0].get('pid') == processes[order[-1]].pid))
    retry_shape_ok = True
    for step in expected['stages'][1:]:
        retry = reports.get(step['role'], {}).get('retry') or {}
        if arm == 'no_retry':
            retry_shape_ok = retry_shape_ok and retry.get('skipped') is True
        elif arm == 'control_conflict' and step['role'] == order[-1]:
            retry_shape_ok = retry_shape_ok and retry.get('close_errno') == 13
        else:
            retry_shape_ok = retry_shape_ok and retry.get('close_errno') is None
    attempts = build_attempts(arm, expected, reports, stage_ok)
    attempts_ok = all(a['outcome'] == a['expected_outcome'] for a in attempts)
    final_ok = final_bytes == expected['final'].encode()
    infrastructure = bool(timed_out or any(p.returncode != 0 for p in processes.values()) or
                          any('parse_error' in r or r.get('writer_exception') for r in reports.values()) or
                          reject_errors or final_bytes is None)
    semantic_ok = stage_ok and trace_ok and reject_ok and retry_shape_ok and attempts_ok and final_ok
    record = {'matrix': 'multiwriter_ablation', 'arm': arm, 'ablation': arm, 'operation': operation,
              'scenario': scenario, 'close_order': order, 'n_writers': len(order), 'block': block,
              'work': str(work), 'write_target_path': str(target),
              'final_path': str(work / 'final-target.py') if final_bytes is not None else None,
              'final_sha256': sha_bytes(final_bytes) if final_bytes is not None else None,
              'expected_final_sha256': sha_bytes(expected['final']),
              'attempts': attempts, 'writer_attempts': len(attempts), 'wall_ms': wall_ms,
              'writer_reports': reports, 'process_returncodes': {r: processes[r].returncode for r in order},
              'writer_pids': {r: processes[r].pid for r in order}, 'timeout': timed_out,
              'trace_rows': traces, 'observed_trace_pairs': sorted(observed_pairs),
              'expected_trace_pairs': sorted(expected_pairs), 'trace_semantics_ok': trace_ok,
              'ast_observation_channel': 'ablation_disabled_before_client_trace' if arm == 'no_ast' else 'client-symbol-diff-trace',
              'reject_records_parsed': reject_rows, 'reject_parse_errors': reject_errors,
              'reject_semantics_ok': reject_ok, 'expected_rejects': {'EAGAIN': expected_eagain, 'EACCES': expected_eacces},
              'stage_results': stage_results, 'stage_semantics_ok': stage_ok,
              'retry_shape_ok': retry_shape_ok, 'attempt_semantics_ok': attempts_ok,
              'ordering_ok': final_ok, 'ablation_ok': semantic_ok,
              'lease_sha256_before': lease_before, 'lease_sha256_after': sha(leases),
              'lease_table_unchanged': lease_before == sha(leases),
              'residual_gate_files': base.residuals(work), 'gate_path': str(gate), 'gate_sha256': sha(gate),
              'socket_path': None, 'server_events_path': None, 'server_verdicts': [],
              'infrastructure_error': infrastructure, 'evidence_tier': 'mechanism_real_ld_preload'}
    record['outcome_ok'] = semantic_ok and not infrastructure and record['lease_table_unchanged'] and not record['residual_gate_files']
    record['artifacts'] = base.artifact_inventory(work)
    return record


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', required=True)
    parser.add_argument('--operations', default=','.join(OPERATIONS))
    parser.add_argument('--n3-orders', default=','.join(N3_ORDERS))
    parser.add_argument('--n4-orders', default=','.join(N4_ORDERS))
    parser.add_argument('--blocks', type=int, default=2)
    parser.add_argument('--seed', type=int, default=SEED)
    args = parser.parse_args()
    if args.seed != SEED:
        raise ValueError('fixed seed mismatch')
    operations = tuple(args.operations.split(','))
    orders = {3: tuple(args.n3_orders.split(',')), 4: tuple(args.n4_orders.split(','))}
    if not operations or any(op not in OPERATIONS for op in operations):
        raise ValueError('unsupported operation')
    if any(len(order) != n or set(order) != set('ABCD'[:n]) for n, values in orders.items() for order in values):
        raise ValueError('invalid close order')
    out = Path(args.out).resolve()
    allowed = {'PREREGISTRATION.json', 'driver_snapshot.py'}
    existing = {p.name for p in out.iterdir()} if out.exists() else set()
    if existing - allowed:
        raise FileExistsError(f'refusing non-empty output: {sorted(existing - allowed)}')
    out.mkdir(parents=True, exist_ok=True)
    if Path(__file__).resolve() != out / 'driver_snapshot.py':
        shutil.copy2(__file__, out / 'driver_snapshot.py')
    prereg = json.loads((out / 'PREREGISTRATION.json').read_text(encoding='utf-8'))
    require_prereg = (prereg['seed'] == SEED and prereg['operations'] == list(operations) and
                      prereg['blocks'] == args.blocks and prereg['orders']['3'] == list(orders[3]) and
                      prereg['orders']['4'] == list(orders[4]) and prereg['arms'] == list(ARMS))
    if not require_prereg:
        raise ValueError('preregistration schedule mismatch')
    frozen_paths = [base.overflow.MOA1_C, base.overflow.MOA1_SO, NO_OCC_SO, NO_AST_SO,
                    ABL / 'ablation_build/no_occ/no_occ.c', ABL / 'ablation_build/no_ast/no_ast.c']
    frozen_before = {str(p): sha(p) for p in frozen_paths}
    records = []
    raw_path = out / 'runs.jsonl'
    with raw_path.open('w', encoding='utf-8') as raw:
        for n in (3, 4):
            for arm in ARMS:
                gate = NO_OCC_SO if arm == 'no_occ' else NO_AST_SO if arm == 'no_ast' else base.overflow.MOA1_SO
                for operation in operations:
                    for order in orders[n]:
                        for block in range(args.blocks):
                            record = run_record(out / arm / f'n{n}' / operation / order / f'b{block:02d}',
                                                arm, operation, order, gate, block)
                            record['run_id'] = f'{arm}-n{n}-{operation}-{order}-b{block:02d}'
                            record['raw_index'] = len(records)
                            records.append(record)
                            raw.write(json.dumps(record, ensure_ascii=False) + '\n')
                            raw.flush()
    frozen_after = {str(p): sha(p) for p in frozen_paths}
    checks = []
    for r in records:
        rid = r['run_id']
        base.check(checks, f'raw.{rid}.semantic', r['ablation_ok'], {
            'stages': r['stage_semantics_ok'], 'traces': r['trace_semantics_ok'],
            'rejects': r['reject_semantics_ok'], 'retry': r['retry_shape_ok'],
            'attempts': r['attempt_semantics_ok'], 'final': r['ordering_ok']}, 'all true')
        base.check(checks, f'raw.{rid}.lease', r['lease_table_unchanged'], r['lease_table_unchanged'], True)
        base.check(checks, f'raw.{rid}.residual', not r['residual_gate_files'], r['residual_gate_files'], [])
        base.check(checks, f'raw.{rid}.infrastructure', not r['infrastructure_error'], r['infrastructure_error'], False)
        base.check(checks, f'raw.{rid}.returncodes', all(x == 0 for x in r['process_returncodes'].values()), r['process_returncodes'], 'all zero')
    arm_records = Counter(r['arm'] for r in records)
    n_records = Counter(f"n{r['n_writers']}" for r in records)
    arm_attempts = Counter()
    n_attempts = Counter()
    for r in records:
        arm_attempts[r['arm']] += r['writer_attempts']
        n_attempts[f"n{r['n_writers']}"] += r['writer_attempts']
    actual_records = dict(arm_records) | {'total': len(records)} | dict(n_records)
    actual_attempts = dict(arm_attempts) | {'total': sum(r['writer_attempts'] for r in records)} | dict(n_attempts)
    base.check(checks, 'global.record_partition', actual_records == prereg['expected_records'], actual_records, prereg['expected_records'])
    base.check(checks, 'global.attempt_partition', actual_attempts == prereg['expected_writer_attempts'], actual_attempts, prereg['expected_writer_attempts'])
    base.check(checks, 'global.frozen_unchanged', frozen_before == frozen_after, {'before': frozen_before, 'after': frozen_after}, 'identical')
    base.check(checks, 'global.no_occ_lost_intermediate', all(r['stage_semantics_ok'] and r['final_sha256'] == r['expected_final_sha256'] for r in records if r['arm'] == 'no_occ'), 'all no_occ stage/final relations', True)
    base.check(checks, 'global.no_ast_conflict_commit', all(r['ordering_ok'] and not [x for x in r['reject_records_parsed'] if x.get('errno') == 'EACCES'] for r in records if r['arm'] == 'no_ast'), 'all no_ast conflicts commit', True)
    base.check(checks, 'global.control_conflict_refused', all(len([x for x in r['reject_records_parsed'] if x.get('errno') == 'EACCES']) == 1 for r in records if r['arm'] == 'control_conflict'), 'one EACCES per record', True)
    base.check(checks, 'global.real_agent_null', all(v is None for k, v in REAL_AGENT.items() if k != 'execution_ready') and REAL_AGENT['execution_ready'] is False, REAL_AGENT, 'all null/false')
    validation = {
        'schema': 'lease-nonopen-multiwriter-ablation-validation-v1', 'status': 'passed' if all(c['passed'] for c in checks) else 'failed',
        'development': prereg['development'], 'seed': SEED, 'operations': list(operations), 'blocks': args.blocks,
        'orders': {str(n): list(values) for n, values in orders.items()}, 'raw_runs': len(records),
        'writer_attempts': actual_attempts['total'], 'arm_records': dict(arm_records), 'arm_attempts': dict(arm_attempts),
        'n_records': dict(n_records), 'n_attempts': dict(n_attempts), 'raw_runs_path': str(raw_path),
        'raw_runs_sha256': sha(raw_path), 'checks': checks, 'checks_passed': sum(c['passed'] for c in checks),
        'checks_total': len(checks), 'frozen_before': frozen_before, 'frozen_after': frozen_after,
        'promoted': False, 'real_agent': REAL_AGENT,
        'environment': {'python': sys.version.split()[0], 'platform': platform.platform(), 'kernel': platform.release(),
                        'gcc': subprocess.run(['gcc', '--version'], text=True, capture_output=True).stdout.splitlines()[0]},
        'evidence': 'real LD_PRELOAD three/four-writer mechanism schedules only; no LLM agents'}
    (out / 'validation.json').write_text(json.dumps(validation, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': validation['status'], 'raw_runs': len(records), 'attempts': actual_attempts['total'],
                      'checks': f"{validation['checks_passed']}/{validation['checks_total']}",
                      'arm_records': dict(arm_records), 'arm_attempts': dict(arm_attempts),
                      'raw_sha256': validation['raw_runs_sha256'], 'validation_sha256': sha(out / 'validation.json')}, ensure_ascii=False, indent=2))
    return 0 if validation['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
