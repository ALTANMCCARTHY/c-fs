"""Non-open concurrent-close and TTL mechanism robustness.

Real LD_PRELOAD writers execute pwrite/writev/pwritev/pwritev2. Ordered
compatible and conflicting concurrent closes separate stale OCC EAGAIN from
AST admission/refusal. TTL cases separate pre-expiry refusal, a pending writer
whose close crosses expiry, and post-expiry unleased passthrough. Candidate
binaries remain isolated; no LLM agent or real-agent metric is produced.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import random
import statistics
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline import analyze_ast_cost as timing
from pipeline import lease_crossowner_overflow as overflow
from pipeline import lease_crossowner_propagation as propagation
from pipeline import lease_crossowner_rowcount_nonopen as nonopen
from pipeline.agent_study_statistics import holm_adjust, task_cluster_sign_flip
from pipeline.granularity import BASE

SEED = 2026120822
OPERATIONS = ('pwrite', 'writev', 'pwritev', 'pwritev2')
SCENARIOS = ('compatible', 'conflict')
ORDERS = ('AB', 'BA')
VARIANTS = tuple(overflow.LEGACY)
GATES = ('moa1',) + VARIANTS
PROPAGATION_VALIDATION = nonopen.PROPAGATION_VALIDATION
NONOPEN_VALIDATION = ROOT / 'results' / 'lease_crossowner_rowcount_nonopen' / 'validation.json'
REAL_AGENT_NULL = dict(nonopen.REAL_AGENT_NULL)

TTL_WRITER = r'''
import base64, ctypes, errno, hashlib, json, os, sys, time
from pathlib import Path
mode, operation, encoded_base = sys.argv[1:4]
BASE = base64.b64decode(encoded_base).decode()
libc = ctypes.CDLL(None, use_errno=True)
for name in ('pwrite', 'writev', 'pwritev', 'pwritev2'):
    getattr(libc, name).restype = ctypes.c_ssize_t
libc.pwrite.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_long]
class IOVec(ctypes.Structure):
    _fields_ = [('iov_base', ctypes.c_void_p), ('iov_len', ctypes.c_size_t)]

def sha(data):
    if isinstance(data, str): data = data.encode()
    return hashlib.sha256(data).hexdigest()

def conflict(text):
    return text.replace('def _helper(x):', 'def _helper(x, y):')

def initial_text(role, scenario, order):
    text = BASE + f'\ndef initial_{role}(x):\n    return x + 1\n'
    return conflict(text) if scenario == 'conflict' and role == order[1] else text

def retry_text(latest, role, scenario):
    text = latest + f'\ndef retry_{role}(x):\n    return x + 2\n'
    return conflict(text) if scenario == 'conflict' else text

def write_once(path, payload, delay_before_close=0.0):
    report = {'phase': None, 'pid': os.getpid(), 'operation': operation,
              'open_errno': None, 'write_errno': None, 'close_errno': None,
              'writer_exception': None, 'opened': False, 'write_complete': False,
              'bytes_reported': 0, 'chunks': [], 'payload_sha256': sha(payload),
              'open_epoch': None, 'write_finished_epoch': None,
              'close_started_epoch': None, 'final_sha256': None,
              'deadline_missed': False}
    fd = None
    try:
        report['open_epoch'] = time.time()
        fd = os.open(path, os.O_WRONLY | os.O_TRUNC | os.O_CLOEXEC)
        report['opened'] = True
        data = payload.encode()
        if operation == 'pwrite':
            buf = ctypes.create_string_buffer(data)
            ctypes.set_errno(0)
            n = libc.pwrite(fd, ctypes.cast(buf, ctypes.c_void_p), len(data), 0)
            report['bytes_reported'] = int(n) if n >= 0 else 0
            if n < 0: report['write_errno'] = ctypes.get_errno() or errno.EIO
            elif n != len(data): report['write_errno'] = errno.EIO
            else: report['write_complete'] = True
        else:
            cuts = (len(data) // 3, (2 * len(data)) // 3)
            chunks = [data[:cuts[0]], data[cuts[0]:cuts[1]], data[cuts[1]:]]
            buffers = [ctypes.create_string_buffer(chunk) for chunk in chunks]
            iov = (IOVec * len(chunks))(*[
                IOVec(ctypes.cast(buf, ctypes.c_void_p), len(chunk))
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
        if delay_before_close > 0: time.sleep(delay_before_close)
        report['close_started_epoch'] = time.time()
        os.close(fd)
        fd = None
    except OSError as exc:
        if not report['opened']: report['open_errno'] = exc.errno
        elif report['close_started_epoch'] is not None: report['close_errno'] = exc.errno
        elif report['write_errno'] is None: report['write_errno'] = exc.errno
    except Exception as exc:
        report['writer_exception'] = type(exc).__name__ + ': ' + str(exc)
    finally:
        if fd is not None and report['close_started_epoch'] is None:
            try:
                report['close_started_epoch'] = time.time()
                os.close(fd)
            except OSError as exc: report['close_errno'] = exc.errno
        try: report['final_sha256'] = sha(Path(path).read_bytes())
        except Exception: pass
    return report

def wait_file(path, timeout=20.0):
    deadline = time.monotonic() + timeout
    while not Path(path).exists():
        if time.monotonic() > deadline: raise TimeoutError('barrier: ' + str(path))
        time.sleep(0.002)

def snapshot(source, destination):
    Path(destination).write_bytes(Path(source).read_bytes())

if mode == 'ttl':
    prefix, expires = sys.argv[4], float(sys.argv[5])
    payload = conflict(BASE)
    early = write_once(str(prefix) + '/early.py', payload)
    delay = max(0.0, expires + 0.35 - time.time())
    pending = write_once(str(prefix) + '/pending.py', payload, delay)
    pending['deadline_missed'] = not (pending['write_finished_epoch'] is not None and
                                     pending['write_finished_epoch'] < expires and
                                     pending['close_started_epoch'] is not None and
                                     pending['close_started_epoch'] >= expires)
    late = write_once(str(prefix) + '/late.py', payload)
    for phase, row in (('early_refusal', early), ('pending_cross_expiry', pending),
                       ('late_unleased', late)):
        row['phase'] = phase
    print(json.dumps({'mode': mode, 'pid': os.getpid(), 'expires': expires,
                      'early': early, 'pending': pending, 'late': late}))
else:
    raise ValueError(mode)
'''


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def sha_bytes(data: bytes | str) -> str:
    if isinstance(data, str):
        data = data.encode()
    return hashlib.sha256(data).hexdigest()


def check(checks: list[dict], name: str, passed: bool, actual, expected) -> None:
    checks.append({'id': name, 'passed': bool(passed), 'actual': actual, 'expected': expected})


def role_initial(role: str, scenario: str, order: str) -> str:
    text = BASE + f'\ndef initial_{role}(x):\n    return x + 1\n'
    if scenario == 'conflict' and role == order[1]:
        text = text.replace('def _helper(x):', 'def _helper(x, y):')
    return text


def role_retry(latest: str, role: str, scenario: str) -> str:
    text = latest + f'\ndef retry_{role}(x):\n    return x + 2\n'
    return text.replace('def _helper(x):', 'def _helper(x, y):') if scenario == 'conflict' else text


def write_lease_rows(path: Path, rows: list[tuple[Path, str, int, str]], prefix: str) -> None:
    with path.open('w', encoding='utf-8') as handle:
        for index, (target, owner, expires, symbols) in enumerate(rows):
            token = hashlib.sha256(f'{prefix}:{index}:{owner}:{symbols}'.encode()).hexdigest()[:24]
            handle.write(f'{target}\t{owner}\t{expires}\t{token}\t{symbols}\n')
        handle.flush()
        os.fsync(handle.fileno())


def gate_env(work: Path, gate: Path, agent: str, socket_path: Path | None,
             profiled: bool, trace_name: str, reject_name: str, audit_name: str) -> dict:
    rejects = work / reject_name
    rejects.mkdir(exist_ok=True)
    trace, audit = work / trace_name, work / audit_name
    env = dict(os.environ, LD_PRELOAD=str(gate), WG_AGENT=agent,
               WG_LEASES=str(work / 'leases.tsv'), WG_REJECT_DIR=str(rejects),
               WG_LOG=str(audit), WG_SYMBOL_DIFF=str(overflow.SYMBOL_DIFF),
               WG_SYMBOL_TRACE=str(trace))
    env.pop('WG_DENY', None)
    if socket_path is None:
        env.pop('WG_SYMBOL_SOCKET', None)
        env.pop('WG_SYMBOL_SOCKET_TIMEOUT_MS', None)
    else:
        env['WG_SYMBOL_SOCKET'] = str(socket_path)
        env['WG_SYMBOL_SOCKET_TIMEOUT_MS'] = '5000'
    if profiled:
        env['WG_PROFILE'] = str(work / f'{agent}.profile.jsonl')
    else:
        env.pop('WG_PROFILE', None)
    return env


def jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


def rejects(work: Path) -> tuple[list[dict], list[str]]:
    output, errors = [], []
    for directory in sorted(work.glob('rejects-*')):
        for path in sorted(directory.glob('*.json')):
            try:
                row = json.loads(path.read_text(encoding='utf-8'))
                row['_evidence_path'] = str(path)
                output.append(row)
            except Exception as exc:
                errors.append(f'{path}: {type(exc).__name__}: {exc}')
    return output, errors


def artifact_inventory(work: Path) -> list[dict]:
    return [{'path': str(p), 'relative_path': str(p.relative_to(work)),
             'bytes': p.stat().st_size, 'sha256': sha256(p)}
            for p in sorted(work.rglob('*')) if p.is_file()]


def residuals(work: Path) -> list[str]:
    return [str(p.relative_to(work)) for p in work.rglob('*')
            if '.cfs-shadow' in p.name or p.name.endswith('.cfs-base') or p.name.endswith('.cfs-refs')]


def parse_report(stdout: str) -> dict:
    try:
        value = json.loads(stdout)
        if not isinstance(value, dict):
            raise ValueError('writer report is not an object')
        return value
    except Exception as exc:
        return {'parse_error': f'{type(exc).__name__}: {exc}'}


def server_verdicts(path: Path | None, pids: set[int]) -> list[dict]:
    if path is None:
        return []
    return [row for row in jsonl(path)
            if row.get('event') in ('verdict', 'verdict_error') and row.get('client_pid') in pids]


def run_concurrent(work: Path, *, gate_label: str, variant: str | None, arm: str,
                   operation: str, scenario: str, order: str, gate: Path,
                   socket_path: Path | None, server_events_path: Path | None,
                   profiled: bool, seed: int, timeout: float = 60.0) -> dict:
    work.mkdir(parents=True)
    target = work / 'target.py'
    target.write_text(BASE, encoding='utf-8')
    (work / 'base.py').write_text(BASE, encoding='utf-8')
    control = work / 'control'
    control.mkdir()
    now = int(time.time())
    leases = work / 'leases.tsv'
    write_lease_rows(leases, [(target, 'api-owner', now + 600, 'api'),
                              (target, 'helper-owner', now + 600, '_helper')],
                     f'{seed}:{gate_label}:{arm}:{operation}:{scenario}:{order}:{work}')
    lease_before = sha256(leases)
    envs = {role: gate_env(work, gate, f'writer-{role}', socket_path, profiled,
                           f'trace-{role}.jsonl', f'rejects-{role}', f'audit-{role}.log')
            for role in 'AB'}
    command = [sys.executable, '-c', CONCURRENT_WRITER, operation,
               base64.b64encode(BASE.encode()).decode(), str(target)]
    started = time.perf_counter_ns()
    processes = {role: subprocess.Popen(command + [role, scenario, order, str(control)],
                                        cwd=work, env=envs[role], stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, text=True) for role in 'AB'}
    timed_out = False
    try:
        outputs = {role: processes[role].communicate(timeout=timeout) for role in ('A', 'B')}
    except subprocess.TimeoutExpired:
        timed_out = True
        for proc in processes.values():
            proc.kill()
        outputs = {role: processes[role].communicate() for role in ('A', 'B')}
    wall_ms = (time.perf_counter_ns() - started) / 1e6
    reports = {}
    for role in 'AB':
        stdout, stderr = outputs[role]
        (work / f'writer-{role}.stdout').write_text(stdout, encoding='utf-8')
        (work / f'writer-{role}.stderr').write_text(stderr, encoding='utf-8')
        reports[role] = parse_report(stdout)
        (work / f'writer-{role}-report.json').write_text(json.dumps(reports[role], indent=2), encoding='utf-8')
    first, second = order[0], order[1]
    initial = {role: role_initial(role, scenario, order) for role in 'AB'}
    retry = role_retry(initial[first], second, scenario)
    final_bytes = target.read_bytes() if target.exists() else None
    if final_bytes is not None:
        (work / 'final-target.py').write_bytes(final_bytes)
    first_path, stale_path = control / 'first-committed.py', control / 'after-stale.py'
    first_bytes = first_path.read_bytes() if first_path.exists() else None
    stale_bytes = stale_path.read_bytes() if stale_path.exists() else None
    expected_final = retry if scenario == 'compatible' else initial[first]
    traces = {role: jsonl(work / f'trace-{role}.jsonl') for role in 'AB'}
    events = server_verdicts(server_events_path, {proc.pid for proc in processes.values()})
    reject_rows, reject_errors = rejects(work)
    expected_ast_hashes = {sha_bytes(initial[first]), sha_bytes(retry)}
    trace_hashes = {row.get('new_sha256') for rows in traces.values() for row in rows}
    event_hashes = {row.get('new_sha256') for row in events}
    observed_hashes = event_hashes if socket_path is not None else trace_hashes
    ast_ok = observed_hashes == expected_ast_hashes and sha_bytes(initial[second]) not in observed_hashes
    eagain_rows = [row for row in reject_rows if row.get('errno') == 'EAGAIN']
    eacces_rows = [row for row in reject_rows if row.get('errno') == 'EACCES']
    stale_reject_ok = (len(eagain_rows) == 1 and
                       eagain_rows[0].get('syscall') == 'close-stale-base' and
                       eagain_rows[0].get('pid') == processes[second].pid)
    if scenario == 'compatible':
        ast_ok = ast_ok and not eacces_rows and all(row.get('decision') == 'admit' for row in events)
    else:
        ast_ok = ast_ok and len(eacces_rows) == 1 and eacces_rows[0].get('syscall') == 'close-symbol'
        if events:
            ast_ok = ast_ok and sorted(row.get('decision') for row in events) == ['admit', 'deny']
    ast_ok = ast_ok and stale_reject_ok and len(reject_rows) == len(eagain_rows) + len(eacces_rows)
    attempts = []
    first_report = reports[first].get('initial', {})
    second_report = reports[second].get('initial', {})
    retry_report = reports[second].get('retry', {})
    first_ok = (first_report.get('close_errno') is None and first_bytes == initial[first].encode())
    attempts.append({'role': first, 'phase': 'first_initial', 'expected_outcome': 'correct_admission',
                     'outcome': 'correct_admission' if first_ok else 'false_refusal',
                     'payload_sha256': sha_bytes(initial[first]), 'report': first_report})
    stale_ok = (second_report.get('close_errno') == 11 and stale_bytes == initial[first].encode() and
                sha_bytes(initial[second]) not in observed_hashes)
    attempts.append({'role': second, 'phase': 'second_stale_initial',
                     'expected_outcome': 'stale_occ_backpressure',
                     'outcome': 'stale_occ_backpressure' if stale_ok else 'missed_stale_occ',
                     'payload_sha256': sha_bytes(initial[second]), 'report': second_report})
    if scenario == 'compatible':
        retry_ok = retry_report.get('close_errno') is None and final_bytes == retry.encode()
        retry_outcome = 'correct_admission' if retry_ok else 'false_refusal'
    else:
        retry_ok = retry_report.get('close_errno') == 13 and final_bytes == initial[first].encode()
        retry_outcome = 'true_refusal' if retry_ok else ('missed_refusal' if retry_report.get('close_errno') is None else 'other_error')
    attempts.append({'role': second, 'phase': 'second_explicit_retry',
                     'expected_outcome': 'correct_admission' if scenario == 'compatible' else 'true_refusal',
                     'outcome': retry_outcome, 'payload_sha256': sha_bytes(retry), 'report': retry_report})
    infrastructure = bool(timed_out or any(p.returncode != 0 for p in processes.values()) or
                          any('parse_error' in r or r.get('writer_exception') for r in reports.values()) or
                          reject_errors or final_bytes is None or first_bytes is None or stale_bytes is None)
    record = {'matrix': f'concurrent_{scenario}', 'gate': gate_label, 'variant': variant, 'arm': arm,
              'operation': operation, 'scenario': scenario, 'close_order': order,
              'work': str(work), 'write_target_path': str(target),
              'final_path': str(work / 'final-target.py') if final_bytes is not None else None,
              'final_sha256': sha_bytes(final_bytes) if final_bytes is not None else None,
              'expected_final_sha256': sha_bytes(expected_final),
              'first_committed_sha256': sha_bytes(first_bytes) if first_bytes is not None else None,
              'after_stale_sha256': sha_bytes(stale_bytes) if stale_bytes is not None else None,
              'attempts': attempts, 'writer_attempts': 3, 'wall_ms': wall_ms,
              'writer_reports': reports, 'process_returncodes': {r: processes[r].returncode for r in 'AB'},
              'writer_pids': {r: processes[r].pid for r in 'AB'}, 'timeout': timed_out,
              'ast_evidence_channel': 'server-verdict' if socket_path else 'client-symbol-diff-trace',
              'trace_rows': traces, 'server_verdicts': events,
              'expected_ast_payload_hashes': sorted(expected_ast_hashes),
              'ast_semantics_ok': ast_ok, 'reject_records_parsed': reject_rows,
              'reject_parse_errors': reject_errors,
              'reject_semantics_ok': (len(eagain_rows) == 1 and len(eacces_rows) == (0 if scenario == 'compatible' else 1) and
                                      len(reject_rows) == len(eagain_rows) + len(eacces_rows) and stale_reject_ok and
                                      all(row.get('syscall') == 'close-symbol' for row in eacces_rows)),
              'ordering_ok': first_bytes == initial[first].encode() and stale_bytes == initial[first].encode() and
                             final_bytes == expected_final.encode(),
              'lease_sha256_before': lease_before, 'lease_sha256_after': sha256(leases),
              'lease_table_unchanged': lease_before == sha256(leases),
              'residual_gate_files': residuals(work), 'gate_path': str(gate), 'gate_sha256': sha256(gate),
              'socket_path': str(socket_path) if socket_path else None,
              'server_events_path': str(server_events_path) if server_events_path else None,
              'infrastructure_error': infrastructure, 'evidence_tier': 'mechanism_real_ld_preload'}
    record['outcome_ok'] = (not infrastructure and ast_ok and record['ordering_ok'] and
                            record['reject_semantics_ok'] and
                            all(a['outcome'] == a['expected_outcome'] for a in attempts))
    record['artifacts'] = artifact_inventory(work)
    return record


def run_ttl(work: Path, *, gate_label: str, variant: str | None, arm: str,
            operation: str, gate: Path, socket_path: Path | None,
            server_events_path: Path | None, profiled: bool, seed: int,
            ttl_seconds: int, timeout: float = 45.0) -> dict:
    work.mkdir(parents=True)
    targets = {phase: work / f'{phase}.py' for phase in ('early', 'pending', 'late')}
    for target in targets.values():
        target.write_text(BASE, encoding='utf-8')
    (work / 'base.py').write_text(BASE, encoding='utf-8')
    payload = BASE.replace('def _helper(x):', 'def _helper(x, y):')
    (work / 'payload.py').write_text(payload, encoding='utf-8')
    expires = int(time.time()) + ttl_seconds
    leases = work / 'leases.tsv'
    write_lease_rows(leases, [(target, 'helper-owner', expires, '_helper') for target in targets.values()],
                     f'{seed}:{gate_label}:{arm}:ttl:{operation}:{work}')
    lease_before = sha256(leases)
    env = gate_env(work, gate, 'writer-ttl', socket_path, profiled,
                   'trace-ttl.jsonl', 'rejects-ttl', 'audit-ttl.log')
    command = [sys.executable, '-c', TTL_WRITER, 'ttl', operation,
               base64.b64encode(BASE.encode()).decode(), str(work), str(expires)]
    started = time.perf_counter_ns()
    try:
        proc = subprocess.run(command, cwd=work, env=env, capture_output=True, text=True, timeout=timeout)
        timed_out = False
        stdout, stderr, returncode = proc.stdout, proc.stderr, proc.returncode
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        stdout = exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or '')
        stderr = exc.stderr.decode() if isinstance(exc.stderr, bytes) else (exc.stderr or '')
        returncode = None
    wall_ms = (time.perf_counter_ns() - started) / 1e6
    (work / 'writer-ttl.stdout').write_text(stdout, encoding='utf-8')
    (work / 'writer-ttl.stderr').write_text(stderr, encoding='utf-8')
    report = parse_report(stdout)
    (work / 'writer-ttl-report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    final_bytes = {}
    for phase, target in targets.items():
        data = target.read_bytes() if target.exists() else None
        final_bytes[phase] = data
        if data is not None:
            (work / f'final-{phase}.py').write_bytes(data)
    traces = jsonl(work / 'trace-ttl.jsonl')
    pids = {report['pid']} if isinstance(report.get('pid'), int) else set()
    events = server_verdicts(server_events_path, pids)
    reject_rows, reject_errors = rejects(work)
    early = report.get('early', {})
    pending = report.get('pending', {})
    late = report.get('late', {})
    early_ok = early.get('close_errno') == 13 and final_bytes['early'] == BASE.encode()
    # Development probes established open-time lease capture: a foreign lease
    # active at open remains binding at close even if its TTL expires meanwhile.
    pending_ok = (pending.get('close_errno') == 13 and final_bytes['pending'] == BASE.encode() and
                  pending.get('write_finished_epoch', 1e99) < expires and
                  pending.get('close_started_epoch', 0) >= expires and not pending.get('deadline_missed'))
    late_ok = (late.get('close_errno') is None and final_bytes['late'] == payload.encode() and
               late.get('open_epoch', 0) >= expires)
    attempts = [
        {'phase': 'early_refusal', 'expected_outcome': 'true_refusal',
         'outcome': 'true_refusal' if early_ok else ('missed_refusal' if early.get('close_errno') is None else 'other_error'),
         'payload_sha256': sha_bytes(payload), 'report': early},
        {'phase': 'pending_cross_expiry', 'expected_outcome': 'true_refusal',
         'outcome': 'true_refusal' if pending_ok else ('missed_refusal' if pending.get('close_errno') is None else 'other_error'),
         'payload_sha256': sha_bytes(payload), 'report': pending},
        {'phase': 'late_unleased', 'expected_outcome': 'correct_admission',
         'outcome': 'correct_admission' if late_ok else 'false_refusal',
         'payload_sha256': sha_bytes(payload), 'report': late},
    ]
    payload_hash = sha_bytes(payload)
    early_trace = any(row.get('new_sha256') == payload_hash and
                      row.get('old_path') == str(targets['early']) for row in traces)
    early_event = any(row.get('new_sha256') == payload_hash and row.get('decision') == 'deny' and
                      row.get('target') == str(targets['early']) for row in events)
    early_ast = early_event if socket_path else early_trace
    pending_trace = any(row.get('new_sha256') == payload_hash and
                        row.get('old_path') == str(targets['pending']) for row in traces)
    pending_event = any(row.get('new_sha256') == payload_hash and row.get('decision') == 'deny' and
                        row.get('target') == str(targets['pending']) for row in events)
    pending_ast = pending_event if socket_path else pending_trace
    late_hashes = [row.get('new_sha256') for row in events
                   if row.get('target') == str(targets['late'])] if socket_path else \
                  [row.get('new_sha256') for row in traces
                   if row.get('old_path') == str(targets['late'])]
    ast_ok = early_ast and pending_ast and not late_hashes
    reject_ok = (len(reject_rows) == 2 and all(row.get('errno') == 'EACCES' and
                 row.get('syscall') == 'close-symbol' for row in reject_rows) and
                 {row.get('path') for row in reject_rows} == {str(targets['early']), str(targets['pending'])})
    infrastructure = bool(timed_out or returncode != 0 or 'parse_error' in report or
                          report.get('writer_exception') or reject_errors or
                          any(value is None for value in final_bytes.values()))
    record = {'matrix': 'ttl', 'gate': gate_label, 'variant': variant, 'arm': arm,
              'operation': operation, 'scenario': 'ttl', 'work': str(work),
              'targets': {k: str(v) for k, v in targets.items()},
              'final_sha256': {k: sha_bytes(v) if v is not None else None for k, v in final_bytes.items()},
              'expected_final_sha256': {'early': sha_bytes(BASE), 'pending': sha_bytes(BASE), 'late': sha_bytes(payload)},
              'attempts': attempts, 'writer_attempts': 3, 'wall_ms': wall_ms,
              'ttl_seconds': ttl_seconds, 'expires': expires, 'writer_report': report,
              'process_returncode': returncode, 'timeout': timed_out,
              'ast_evidence_channel': 'server-verdict' if socket_path else 'client-symbol-diff-trace',
              'trace_rows': traces, 'server_verdicts': events, 'ast_semantics_ok': ast_ok,
              'pending_ast_observed': any(row.get('new_sha256') == payload_hash and
                                          (row.get('target') == str(targets['pending']) or
                                           row.get('old_path') == str(targets['pending']))
                                          for row in (events if socket_path else traces)),
              'reject_records_parsed': reject_rows, 'reject_parse_errors': reject_errors,
              'reject_semantics_ok': reject_ok,
              'ttl_timing_ok': early.get('close_started_epoch', 1e99) < expires and pending_ok and late_ok,
              'lease_sha256_before': lease_before, 'lease_sha256_after': sha256(leases),
              'lease_table_unchanged': lease_before == sha256(leases),
              'residual_gate_files': residuals(work), 'gate_path': str(gate), 'gate_sha256': sha256(gate),
              'socket_path': str(socket_path) if socket_path else None,
              'server_events_path': str(server_events_path) if server_events_path else None,
              'infrastructure_error': infrastructure, 'evidence_tier': 'mechanism_real_ld_preload'}
    record['outcome_ok'] = (not infrastructure and ast_ok and reject_ok and record['ttl_timing_ok'] and
                            all(a['outcome'] == a['expected_outcome'] for a in attempts))
    record['artifacts'] = artifact_inventory(work)
    return record


# Separate process source keeps the concurrent barrier protocol explicit.
CONCURRENT_WRITER = r'''
import base64, ctypes, errno, hashlib, json, os, sys, time
from pathlib import Path
operation, encoded_base, target = sys.argv[1:4]
role, scenario, order, control = sys.argv[4:8]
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
    return conflict(text) if scenario == 'conflict' and role == order[1] else text
def retry_text(latest):
    text = latest + f'\ndef retry_{role}(x):\n    return x + 2\n'
    return conflict(text) if scenario == 'conflict' else text
def wait_file(path, timeout=25.0):
    deadline = time.monotonic() + timeout
    while not Path(path).exists():
        if time.monotonic() > deadline: raise TimeoutError('barrier: ' + str(path))
        time.sleep(0.002)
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
def snapshot(destination): Path(destination).write_bytes(Path(target).read_bytes())
def write_complete(payload):
    fd, report = pending_open(payload)
    close_pending(fd, report)
    return report
result = {'mode': 'concurrent', 'pid': os.getpid(), 'role': role, 'scenario': scenario,
          'close_order': order, 'retry': None, 'writer_exception': None}
try:
    fd, initial = pending_open(initial_text())
    (control / f'{order}-ready-{role}').write_text('ready\n')
    wait_file(control / f'{order}-ready-A')
    wait_file(control / f'{order}-ready-B')
    first, second = order[0], order[1]
    if role == second: wait_file(control / f'{order}-first-close-done')
    close_pending(fd, initial)
    result['initial'] = initial
    if role == first:
        snapshot(control / 'first-committed.py')
        (control / f'{order}-first-close-done').write_text('done\n')
    else:
        snapshot(control / 'after-stale.py')
        latest = Path(target).read_text(encoding='utf-8')
        result['retry'] = write_complete(retry_text(latest))
        (control / f'{order}-retry-done').write_text('done\n')
    if role == first: wait_file(control / f'{order}-retry-done')
    result['final_sha256_observed'] = sha(Path(target).read_bytes())
except Exception as exc:
    result['writer_exception'] = type(exc).__name__ + ': ' + str(exc)
print(json.dumps(result))
'''

def emit(raw, records: list[dict], record: dict, **identity) -> None:
    record.update(identity)
    record['raw_index'] = len(records)
    records.append(record)
    raw.write(json.dumps(record, ensure_ascii=False) + '\n')
    raw.flush()


def performance_statistics(records: list[dict], args) -> dict:
    output, p_values = {}, {}
    rows = [r for r in records if r['matrix'] == 'concurrent_compatible' and r['variant'] in args.variants]
    for variant in args.variants:
        output[variant] = {}
        for operation in args.operations:
            output[variant][operation] = {}
            for order in args.close_orders:
                selected = [r for r in rows if r['variant'] == variant and r['operation'] == operation and
                            r['close_order'] == order]
                blocks = sorted({r['block'] for r in selected})
                candidate = [next(r for r in selected if r['block'] == b and r['arm'] == 'candidate')['wall_ms']
                             for b in blocks]
                original = [next(r for r in selected if r['block'] == b and r['arm'] == 'original')['wall_ms']
                            for b in blocks]
                deltas = [a - b for a, b in zip(candidate, original)]
                key = f'{variant}:{operation}:{order}'
                local_seed = args.seed + VARIANTS.index(variant) * 1000003 + OPERATIONS.index(operation) * 1009 + ORDERS.index(order)
                result = timing.paired(key, candidate, original, args.bootstrap, local_seed)
                result.update({'pairs': len(blocks), 'operation': operation, 'close_order': order,
                               'candidate_median_ms': statistics.median(candidate),
                               'original_median_ms': statistics.median(original),
                               'sign_flip': task_cluster_sign_flip(deltas, resamples=args.bootstrap, seed=local_seed),
                               'unit': 'one randomized original/candidate ordered-concurrent-close pair'})
                output[variant][operation][order] = result
                p_values[key] = result['sign_flip']['p_two_sided']
    adjustments = holm_adjust(p_values)
    for variant in args.variants:
        for operation in args.operations:
            for order in args.close_orders:
                key = f'{variant}:{operation}:{order}'
                output[variant][operation][order]['holm'] = adjustments[key]
    return {'variants': output, 'family_size': len(p_values), 'bootstrap': args.bootstrap,
            'interpretation': 'mechanism timing only; stale OCC and explicit retry included; no real-Agent or zero-overhead claim'}


def run(args: argparse.Namespace) -> int:
    out = Path(args.out).resolve()
    existing = {p.name for p in out.iterdir()} if out.exists() else set()
    if existing - {'PREREGISTRATION.json', 'driver_snapshot.py', 'audit_snapshot.py'}:
        raise FileExistsError(f'refusing to overwrite non-empty output: {out}; {sorted(existing)}')
    out.mkdir(parents=True, exist_ok=True)
    prereg_path = out / 'PREREGISTRATION.json'
    prereg = json.loads(prereg_path.read_text(encoding='utf-8'))
    if prereg['seed'] != SEED or args.seed != SEED:
        raise ValueError('fixed seed mismatch')
    propagation_validation = json.loads(PROPAGATION_VALIDATION.read_text(encoding='utf-8'))
    nonopen_validation_hash = sha256(NONOPEN_VALIDATION)
    candidate_meta = {m['variant']: m for m in propagation_validation['candidate_builds']}
    records: list[dict] = []
    raw_path = out / 'runs.jsonl'
    with raw_path.open('w', encoding='utf-8') as raw:
        if 'moa1' in args.gates:
            for operation in args.operations:
                for scenario in args.scenarios:
                    for order in args.close_orders:
                        for block in range(args.moa1_blocks):
                            work = out / 'reference-moa1' / operation / scenario / order / f'b{block:02d}'
                            record = run_concurrent(work, gate_label='moa1', variant=None, arm='reference',
                                                    operation=operation, scenario=scenario, order=order,
                                                    gate=overflow.MOA1_SO, socket_path=None,
                                                    server_events_path=None, profiled=False, seed=args.seed)
                            emit(raw, records, record, block=block, slot='only',
                                 run_id=f'moa1-{operation}-{scenario}-{order}-b{block:02d}')
        for variant in args.variants:
            meta = candidate_meta[variant]
            runtime = out / 'runtime' / variant
            runtime.mkdir(parents=True)
            server = propagation.matrix_server(variant, runtime)
            socket_path = server.socket if server else None
            events_path = server.events if server else None
            profiled = variant in {'profiled', 'refmap_profiled'}
            try:
                for operation in args.operations:
                    for scenario, blocks in (('compatible', args.compatible_blocks), ('conflict', args.conflict_blocks)):
                        if scenario not in args.scenarios:
                            continue
                        for order in args.close_orders:
                            for block in range(blocks):
                                pair = out / variant / operation / scenario / order / f'b{block:02d}'
                                pair.mkdir(parents=True)
                                arm_order = list(('original', 'candidate'))
                                random.Random(args.seed + block * 100003 + VARIANTS.index(variant) * 1000003 +
                                              OPERATIONS.index(operation) * 1009 + ORDERS.index(order) * 101 +
                                              SCENARIOS.index(scenario) * 17).shuffle(arm_order)
                                # The unpropagated original is a known cross-owner
                                # sensitivity ablation, not a primary safety arm.
                                # Keep it in compatible paired timing only.
                                if scenario == 'conflict':
                                    arm_order = ['candidate']
                                slots = ('slot-a', 'slot-b') if scenario == 'compatible' else ('slot-a',)
                                for slot, arm in zip(slots, arm_order):
                                    gate = Path(meta['candidate_so'] if arm == 'candidate' else meta['original_so'])
                                    record = run_concurrent(pair / slot, gate_label=variant, variant=variant, arm=arm,
                                                            operation=operation, scenario=scenario, order=order,
                                                            gate=gate, socket_path=socket_path,
                                                            server_events_path=events_path, profiled=profiled, seed=args.seed)
                                    emit(raw, records, record, block=block, slot=slot,
                                         run_id=f'{variant}-{operation}-{scenario}-{order}-b{block:02d}-{slot}')
                    for block in range(args.ttl_repeats):
                        work = out / variant / operation / 'ttl' / f'b{block:02d}'
                        record = run_ttl(work, gate_label=variant, variant=variant, arm='candidate',
                                         operation=operation, gate=Path(meta['candidate_so']),
                                         socket_path=socket_path, server_events_path=events_path,
                                         profiled=profiled, seed=args.seed, ttl_seconds=args.ttl_seconds)
                        emit(raw, records, record, block=block, slot='only',
                             run_id=f'{variant}-{operation}-ttl-b{block:02d}')
            finally:
                if server:
                    server.stop()
        if 'moa1' in args.gates:
            for operation in args.operations:
                for block in range(args.ttl_repeats):
                    work = out / 'reference-moa1' / operation / 'ttl' / f'b{block:02d}'
                    record = run_ttl(work, gate_label='moa1', variant=None, arm='reference', operation=operation,
                                     gate=overflow.MOA1_SO, socket_path=None, server_events_path=None,
                                     profiled=False, seed=args.seed, ttl_seconds=args.ttl_seconds)
                    emit(raw, records, record, block=block, slot='only',
                         run_id=f'moa1-{operation}-ttl-b{block:02d}')
    checks: list[dict] = []
    for record in records:
        rid = record['run_id']
        check(checks, f'raw.{rid}.outcome', record['outcome_ok'], record['outcome_ok'], True)
        check(checks, f'raw.{rid}.lease_unchanged', record['lease_table_unchanged'],
              [record['lease_sha256_before'], record['lease_sha256_after']], 'equal')
        check(checks, f'raw.{rid}.no_residual', not record['residual_gate_files'], record['residual_gate_files'], [])
        check(checks, f'raw.{rid}.reject_semantics', record['reject_semantics_ok'],
              record['reject_records_parsed'], 'scenario-specific rejects')
        check(checks, f'raw.{rid}.ast_semantics', record['ast_semantics_ok'],
              {'channel': record['ast_evidence_channel'], 'server': len(record['server_verdicts']),
               'traces': sum(len(v) for v in record['trace_rows'].values()) if record['matrix'].startswith('concurrent') else len(record['trace_rows'])},
              'expected AST payloads and no stale/late AST')
        for attempt in record['attempts']:
            phase = attempt['phase']
            check(checks, f'raw.{rid}.{phase}.outcome', attempt['outcome'] == attempt['expected_outcome'],
                  attempt['outcome'], attempt['expected_outcome'])
            report = attempt['report']
            check(checks, f'raw.{rid}.{phase}.write_complete', bool(report.get('write_complete')),
                  {'write_complete': report.get('write_complete'), 'write_errno': report.get('write_errno'),
                   'bytes': report.get('bytes_reported'), 'chunks': report.get('chunks')}, True)
        if record['matrix'] == 'ttl':
            check(checks, f'raw.{rid}.ttl_timing', record['ttl_timing_ok'],
                  {'expires': record['expires'], 'early': record['writer_report'].get('early', {}),
                   'pending': record['writer_report'].get('pending', {}),
                   'late_open': record['writer_report'].get('late', {}).get('open_epoch')},
                  'early < expiry; pending write < expiry <= close; late open >= expiry')
        else:
            check(checks, f'raw.{rid}.ordering', record['ordering_ok'],
                  {'first': record['first_committed_sha256'], 'stale': record['after_stale_sha256'],
                   'final': record['final_sha256'], 'expected_final': record['expected_final_sha256']},
                  'ordered first commit, stale rejection, expected retry/final')
    performance = performance_statistics(records, args)
    attempt_counts = Counter(a['outcome'] for r in records for a in r['attempts'])
    expected_attempt_counts = Counter(a['expected_outcome'] for r in records for a in r['attempts'])
    check(checks, 'global.attempt_partition', attempt_counts == expected_attempt_counts,
          dict(attempt_counts), dict(expected_attempt_counts))
    check(checks, 'global.zero_infrastructure', not any(r['infrastructure_error'] for r in records),
          sum(r['infrastructure_error'] for r in records), 0)
    check(checks, 'global.zero_false_refusal', attempt_counts['false_refusal'] == 0,
          attempt_counts['false_refusal'], 0)
    check(checks, 'global.zero_missed_refusal', attempt_counts['missed_refusal'] == 0,
          attempt_counts['missed_refusal'], 0)
    check(checks, 'global.zero_missed_stale_occ', attempt_counts['missed_stale_occ'] == 0,
          attempt_counts['missed_stale_occ'], 0)
    expected_performance_family = len(args.variants) * len(args.operations) * len(args.close_orders)
    check(checks, 'global.performance_family', performance['family_size'] == expected_performance_family,
          performance['family_size'], expected_performance_family)
    frozen_ok = True
    for variant in args.variants:
        meta = candidate_meta[variant]
        for field in ('candidate_so', 'original_so'):
            if sha256(Path(meta[field])) != meta[field + '_sha256']:
                frozen_ok = False
    check(checks, 'global.frozen_candidate_and_original_hashes', frozen_ok, frozen_ok, True)
    check(checks, 'global.no_candidate_promotion', all(not candidate_meta[v]['promoted'] for v in args.variants),
          {v: candidate_meta[v]['promoted'] for v in args.variants}, 'all false')
    check(checks, 'global.real_agent_null', all(v is None for k, v in REAL_AGENT_NULL.items() if k != 'execution_ready') and
          REAL_AGENT_NULL['execution_ready'] is False, REAL_AGENT_NULL, 'all metrics null; not ready')
    counts = dict(sorted(attempt_counts.items()))
    counts['rows'] = sum(attempt_counts.values())
    counts['infrastructure_errors'] = sum(r['infrastructure_error'] for r in records)
    validation = {'schema': 'lease-crossowner-nonopen-concurrency-ttl-validation-v1',
                  'status': 'passed' if all(c['passed'] for c in checks) else 'failed',
                  'seed': args.seed, 'gates': list(args.gates), 'variants': list(args.variants),
                  'operations': list(args.operations), 'close_orders': list(args.close_orders),
                  'compatible_blocks': args.compatible_blocks, 'conflict_blocks': args.conflict_blocks,
                  'ttl_repeats': args.ttl_repeats, 'moa1_blocks': args.moa1_blocks,
                  'raw_runs': len(records), 'writer_attempts': sum(r['writer_attempts'] for r in records),
                  'raw_runs_path': str(raw_path), 'raw_runs_sha256': sha256(raw_path),
                  'attempt_outcomes': counts, 'expected_attempt_outcomes': dict(sorted(expected_attempt_counts.items())),
                  'performance': performance,
                  'pending_ast_observations': dict(Counter(str(r.get('pending_ast_observed')) for r in records if r['matrix'] == 'ttl')),
                  'preregistration_path': str(prereg_path), 'preregistration_sha256': sha256(prereg_path),
                  'propagation_validation_path': str(PROPAGATION_VALIDATION),
                  'propagation_validation_sha256': sha256(PROPAGATION_VALIDATION),
                  'nonopen_validation_path': str(NONOPEN_VALIDATION),
                  'nonopen_validation_sha256': nonopen_validation_hash,
                  'candidate_builds': [candidate_meta[v] for v in args.variants],
                  'promoted': False, 'real_agent': REAL_AGENT_NULL,
                  'environment': {'python': sys.version, 'platform': sys.platform},
                  'evidence': 'real LD_PRELOAD non-open concurrent close and TTL writes; stale OCC distinct from AST; no LLM agents',
                  'checks': checks}
    validation['checks_passed'] = sum(c['passed'] for c in checks)
    validation['checks_total'] = len(checks)
    (out / 'validation.json').write_text(json.dumps(validation, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(json.dumps({k: validation[k] for k in ('status', 'raw_runs', 'writer_attempts', 'attempt_outcomes',
                                                 'checks_passed', 'checks_total')}, ensure_ascii=False))
    return 0 if validation['status'] == 'passed' else 1


def comma(value: str) -> list[str]:
    return value.split(',') if value else []


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', required=True)
    parser.add_argument('--seed', type=int, default=SEED)
    parser.add_argument('--gates', type=comma, default=list(GATES))
    parser.add_argument('--variants', type=comma, default=list(VARIANTS))
    parser.add_argument('--operations', type=comma, default=list(OPERATIONS))
    parser.add_argument('--scenarios', type=comma, default=list(SCENARIOS))
    parser.add_argument('--close-orders', type=comma, default=list(ORDERS))
    parser.add_argument('--compatible-blocks', type=int, default=6)
    parser.add_argument('--conflict-blocks', type=int, default=2)
    parser.add_argument('--ttl-repeats', type=int, default=2)
    parser.add_argument('--moa1-blocks', type=int, default=1)
    parser.add_argument('--ttl-seconds', type=int, default=2)
    parser.add_argument('--bootstrap', type=int, default=10000)
    args = parser.parse_args()
    if args.seed != SEED:
        parser.error(f'seed is frozen at {SEED}')
    if not args.gates or any(g not in GATES for g in args.gates):
        parser.error('invalid gates')
    if not args.variants or any(v not in VARIANTS for v in args.variants) or len(set(args.variants)) != len(args.variants):
        parser.error('invalid variants')
    if not args.operations or any(o not in OPERATIONS for o in args.operations) or len(set(args.operations)) != len(args.operations):
        parser.error('invalid operations')
    if not args.scenarios or any(s not in SCENARIOS for s in args.scenarios):
        parser.error('invalid scenarios')
    if not args.close_orders or any(o not in ORDERS for o in args.close_orders):
        parser.error('invalid close orders')
    if min(args.compatible_blocks, args.conflict_blocks, args.ttl_repeats, args.moa1_blocks) < 1 or args.bootstrap < 100:
        parser.error('blocks/repeats must be positive and bootstrap >=100')
    return run(args)


if __name__ == '__main__':
    raise SystemExit(main())
