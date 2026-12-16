#!/usr/bin/env python3
"""ACK4/ACK5 paired non-open, symlink, concurrency and TTL robustness.

All mechanism records execute real LD_PRELOAD writers against the frozen MOA1
C gate. The only arm-dependent input is the external symbol differ. Static
preflight calls are reported separately from gated writes. No stable baseline,
historical matrix, production default or real LLM agent is run or modified.
"""
from __future__ import annotations

import argparse
import base64
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT.parent
sys.path.insert(0, str(ROOT))
from pipeline import lease_crossowner_nonopen_concurrency_ttl as base

SEED = 2026121029
OPERATIONS = ('pwrite', 'writev', 'pwritev', 'pwritev2')
ALIASES = ('direct', 'symlink')
ORDERS = ('AB', 'BA')
MATRICES = ('single', 'concurrent', 'ttl')
CASE_NAMES = (
    'direct-returned-added-parameter',
    'dynamic-key-body-only',
    'dynamic-key-added-parameter',
    'constant-key-alias-added-parameter',
    'constant-key-alias-to-literal',
    'identity-call-body-only',
    'identity-call-added-parameter',
    'parse-error-fails-closed',
)
BOUNDARY_PLAN = ROOT / 'results/ast_ack5_boundary_probe/BOUNDARY_PLAN.json'
MOA1_C = ROOT / 'cfs/symbol/writegate_symbol_crossowner.c'
MOA1_SO = MOA1_C.with_suffix('.so')
ARMS = {
    'ack4': ROOT / 'cfs/symbol/symbol_diff_ack4.py',
    'ack5': ROOT / 'cfs/symbol/symbol_diff_ack5.py',
}
STABLE = ROOT / 'cfs/symbol/symbol_diff.py'
REAL_AGENT = {
    'execution_ready': False, 'cir': None, 'delta': None, 'pi': None,
    'pi_obs': None, 'wall': None, 'tail': None, 'throughput': None,
    'tokens': None, 'uptake': None,
}
EXPECTED_SOURCE_HASHES = {
    str(STABLE): '02ef442de6384dc65b1bb175c3aa80e26de80673766d139f117f2a8ba91729d4',
    str(ARMS['ack4']): '1881a71e6aa3059faea803fb054b09913ff55d804b11cd61fceed79b033630c6',
    str(ARMS['ack5']): 'a45aab2bdb53705a4e3a2a9681feaffbc1e53a9c9684818758a8366762b422f1',
    str(PROJECT / 'paper/main.pdf'): 'cf048cf4db939bf8d89a39ab75c78f22c5e2fc38a5a20744c34b591f2cba3956',
    str(PROJECT / 'paper/main.tex'): 'a427b1b56919ee800813dce9d0d3d83106e5a027da8753f0e379eda2ce6f8bab',
    str(PROJECT / '论文初稿_零配合多Agent写时协调.md'): 'b88916901daee8779a1d26a3452a37e47a41c733c47b83c55e080f4defa7fec4',
}
HISTORICAL_RAW = (
    ROOT / 'results/ast_ack5_formal/attempt01/runs.jsonl',
    ROOT / 'results/lease_nonopen_overlap_ttl_alias/runs.jsonl',
    ROOT / 'results/lease_nonopen_overlapping_interleavings/runs.jsonl',
)


def now() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def shab(data: bytes | str) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def dump(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def check(checks: list[dict], name: str, passed: bool, actual, expected) -> None:
    checks.append({'id': name, 'passed': bool(passed), 'actual': actual, 'expected': expected})


def selected_cases(names: tuple[str, ...]) -> list[dict]:
    source = json.loads(BOUNDARY_PLAN.read_text(encoding='utf-8'))
    by_name = {row['name']: row for row in source['cases']}
    if len(set(names)) != len(names) or any(name not in by_name for name in names):
        raise ValueError('unknown or duplicate case selection')
    rows = []
    for name in names:
        row = dict(by_name[name])
        if row['symbol'] != 'api' or row['expected'] not in ('admit', 'deny'):
            raise ValueError(f'non-scored or non-api case: {name}')
        if row['predicted_ack4_decision'] not in ('admit', 'deny'):
            raise ValueError(f'unknown ACK4 prediction: {name}')
        rows.append(row)
    return rows


def decision_for(arm: str, case: dict) -> str:
    return case['expected'] if arm == 'ack5' else case['predicted_ack4_decision']


def static_preflight(out: Path, cases: list[dict]) -> dict:
    records = []
    root = out / 'static_cases'
    root.mkdir()
    for case in cases:
        before = root / f"{case['name']}.before.py"
        after = root / f"{case['name']}.after.py"
        before.write_text(case['before'], encoding='utf-8')
        after.write_text(case['after'], encoding='utf-8')
        for arm, differ in ARMS.items():
            env = dict(os.environ)
            for key in ('LD_PRELOAD', 'WG_SYMBOL_TRACE', 'WG_LEASES', 'WG_REJECT_DIR'):
                env.pop(key, None)
            proc = subprocess.run(
                [sys.executable, str(differ), str(before), str(after), 'api'],
                text=True, capture_output=True, env=env, check=False, timeout=20)
            try:
                payload = json.loads(proc.stdout)
            except Exception as exc:
                payload = {'parse_error': f'{type(exc).__name__}: {exc}', 'stdout': proc.stdout}
            observed = payload.get('decision')
            expected = decision_for(arm, case)
            expected_rc = 0 if expected == 'admit' else (2 if case['name'] == 'parse-error-fails-closed' else 13)
            records.append({
                'case': case['name'], 'arm': arm, 'differ': str(differ),
                'differ_sha256': sha(differ), 'before_sha256': sha(before),
                'after_sha256': sha(after), 'returncode': proc.returncode,
                'expected_returncode': expected_rc, 'stdout': proc.stdout,
                'stderr': proc.stderr, 'parsed': payload, 'observed': observed,
                'expected': expected, 'passed': observed == expected and proc.returncode == expected_rc,
                'gated_write': False, 'evidence_tier': 'algorithm_level_direct_differ',
            })
    result = {
        'schema': 'ack5-nonopen-static-preflight-v1', 'created_at': now(),
        'seed': SEED, 'records': records,
        'checks_passed': sum(row['passed'] for row in records), 'checks_total': len(records),
        'status': 'passed' if all(row['passed'] for row in records) else 'failed',
        'real_gated_writes': 0, 'real_agent': REAL_AGENT,
    }
    dump(out / 'STATIC_PREFLIGHT.json', result)
    if result['status'] != 'passed':
        raise RuntimeError('static ACK4/ACK5 predictions failed before preregistration')
    return result


def build_plan(cases: list[dict], operations: tuple[str, ...], aliases: tuple[str, ...],
               orders: tuple[str, ...], matrices: tuple[str, ...], blocks: int) -> list[dict]:
    plan = []
    for case in cases:
        for arm in ARMS:
            for operation in operations:
                for block in range(blocks):
                    if 'single' in matrices:
                        for alias in aliases:
                            plan.append({'matrix': 'single', 'case': case['name'], 'arm': arm,
                                         'operation': operation, 'alias_mode': alias, 'block': block})
                    if 'concurrent' in matrices:
                        for order in orders:
                            plan.append({'matrix': 'concurrent', 'case': case['name'], 'arm': arm,
                                         'operation': operation, 'close_order': order, 'block': block})
                    if 'ttl' in matrices:
                        plan.append({'matrix': 'ttl', 'case': case['name'], 'arm': arm,
                                     'operation': operation, 'block': block})
    random.Random(SEED).shuffle(plan)
    for index, row in enumerate(plan):
        suffix = row.get('alias_mode') or row.get('close_order') or 'ttl'
        row['run_id'] = f"{row['matrix']}-{row['case']}-{row['arm']}-{row['operation']}-{suffix}-b{row['block']:02d}"
        row['plan_index'] = index
    return plan


def expected_partitions(plan: list[dict], cases: list[dict]) -> dict:
    by_name = {case['name']: case for case in cases}
    records, attempts, decisions, errors = Counter(), Counter(), Counter(), Counter()
    for row in plan:
        case = by_name[row['case']]
        decision = decision_for(row['arm'], case)
        matrix, arm = row['matrix'], row['arm']
        for key in ('total', matrix, arm, f"case:{row['case']}", f"operation:{row['operation']}"):
            records[key] += 1
        n_attempts = 1 if matrix == 'single' else 3
        scored = 1 if matrix in ('single', 'concurrent') else 2
        for key in ('total', matrix, arm):
            attempts[key] += n_attempts
        decisions[f'{arm}:{decision}'] += scored
        decisions[f'{matrix}:{arm}:{decision}'] += scored
        if case['expected'] == 'deny' and decision == 'admit':
            errors[f'{arm}:missed_refusal'] += scored
            errors[f'{matrix}:{arm}:missed_refusal'] += scored
        if case['expected'] == 'admit' and decision == 'deny':
            errors[f'{arm}:false_refusal'] += scored
            errors[f'{matrix}:{arm}:false_refusal'] += scored
    return {
        'records': dict(records), 'writer_attempts': dict(attempts),
        'scored_decisions': dict(decisions), 'ideal_errors': dict(errors),
        'real_gated_writes': attempts['total'],
        'scored_ideal_decisions': sum(v for k, v in decisions.items() if k.startswith(('ack4:', 'ack5:'))),
    }


WRITER = r'''
import base64, ctypes, errno, hashlib, json, os, sys, time
from pathlib import Path
mode, operation, target_arg, control_arg = sys.argv[1:5]
role, order, alias_mode, expires_arg = sys.argv[5:9]
before = base64.b64decode(sys.argv[9]).decode()
after = base64.b64decode(sys.argv[10]).decode()
target = Path(target_arg)
control = Path(control_arg)
expires = float(expires_arg)
libc = ctypes.CDLL(None, use_errno=True)
for name in ('pwrite', 'writev', 'pwritev', 'pwritev2'):
    getattr(libc, name).restype = ctypes.c_ssize_t
libc.pwrite.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_long]
class IOVec(ctypes.Structure):
    _fields_ = [('iov_base', ctypes.c_void_p), ('iov_len', ctypes.c_size_t)]
def sha(data):
    if isinstance(data, str): data = data.encode()
    return hashlib.sha256(data).hexdigest()
def report_new(path, payload, phase):
    return {'path': str(path), 'phase': phase, 'pid': os.getpid(), 'operation': operation,
            'open_errno': None, 'write_errno': None, 'close_errno': None,
            'writer_exception': None, 'opened': False, 'write_complete': False,
            'bytes_reported': 0, 'chunks': [], 'payload_sha256': sha(payload),
            'open_epoch': None, 'write_finished_epoch': None,
            'close_started_epoch': None, 'close_finished_epoch': None,
            'alias_path': None, 'alias_created': False, 'final_sha256': None}
def pending_open(path, payload, phase, allow_alias=False):
    r = report_new(path, payload, phase)
    open_path = str(path)
    if allow_alias and alias_mode == 'symlink':
        alias = Path(str(path) + f'.{role}.symlink')
        os.symlink(path, alias)
        open_path = str(alias)
        r['alias_path'], r['alias_created'] = open_path, True
    fd = None
    try:
        r['open_epoch'] = time.time()
        fd = os.open(open_path, os.O_WRONLY | os.O_TRUNC | os.O_CLOEXEC)
        r['opened'] = True
        data = payload.encode()
        if operation == 'pwrite':
            buf = ctypes.create_string_buffer(data)
            ctypes.set_errno(0)
            n = libc.pwrite(fd, ctypes.cast(buf, ctypes.c_void_p), len(data), 0)
        else:
            cuts = (len(data) // 3, (2 * len(data)) // 3)
            chunks = [data[:cuts[0]], data[cuts[0]:cuts[1]], data[cuts[1]:]]
            buffers = [ctypes.create_string_buffer(chunk) for chunk in chunks]
            iov = (IOVec * 3)(*[IOVec(ctypes.cast(buf, ctypes.c_void_p), len(chunk))
                                for buf, chunk in zip(buffers, chunks)])
            r['chunks'] = [len(chunk) for chunk in chunks]
            ctypes.set_errno(0)
            if operation == 'writev': n = libc.writev(fd, iov, 3)
            elif operation == 'pwritev': n = libc.pwritev(fd, iov, 3, 0)
            else: n = libc.pwritev2(fd, iov, 3, 0, 0)
        r['bytes_reported'] = int(n) if n >= 0 else 0
        if n < 0: r['write_errno'] = ctypes.get_errno() or errno.EIO
        elif n != len(data): r['write_errno'] = errno.EIO
        else: r['write_complete'] = True
        r['write_finished_epoch'] = time.time()
    except OSError as exc:
        if not r['opened']: r['open_errno'] = exc.errno
        else: r['write_errno'] = exc.errno
    except Exception as exc:
        r['writer_exception'] = type(exc).__name__ + ': ' + str(exc)
    return fd, r
def close_pending(fd, r, canonical, delay=0.0):
    if delay > 0: time.sleep(delay)
    if fd is not None:
        try:
            r['close_started_epoch'] = time.time()
            os.close(fd)
        except OSError as exc:
            r['close_errno'] = exc.errno
        finally:
            r['close_finished_epoch'] = time.time()
            fd = None
    try: r['final_sha256'] = sha(Path(canonical).read_bytes())
    except Exception: pass
    return r
def write_once(path, payload, phase, delay=0.0, allow_alias=False):
    fd, r = pending_open(path, payload, phase, allow_alias)
    return close_pending(fd, r, path, delay)
def wait_file(path, timeout=30.0):
    deadline = time.monotonic() + timeout
    while not Path(path).exists():
        if time.monotonic() > deadline: raise TimeoutError(str(path))
        time.sleep(0.002)
result = {'mode': mode, 'pid': os.getpid(), 'role': role, 'writer_exception': None}
try:
    if mode == 'single':
        result['single'] = write_once(target, after, 'single', allow_alias=True)
    elif mode == 'concurrent':
        initial = before + f'\ndef initial_{role}(x):\n    return x + 1\n'
        fd, initial_report = pending_open(target, initial, 'initial')
        (control / f'ready-{role}').write_text('ready\n')
        for peer in order: wait_file(control / f'ready-{peer}')
        index = order.index(role)
        if index: wait_file(control / f'step-{index-1:02d}-done')
        close_pending(fd, initial_report, target)
        result['initial'] = initial_report
        (control / f'step-{index:02d}-after-initial.py').write_bytes(target.read_bytes())
        if index:
            retry_payload = after + f'\ndef retry_{role}(x):\n    return x + 2\n'
            result['retry'] = write_once(target, retry_payload, 'retry')
            (control / f'step-{index:02d}-after-retry.py').write_bytes(target.read_bytes())
        (control / f'step-{index:02d}-done').write_text('done\n')
        wait_file(control / f'step-{len(order)-1:02d}-done')
        result['final_sha256_observed'] = sha(target.read_bytes())
    elif mode == 'ttl':
        result['early'] = write_once(target / 'early.py', after, 'early')
        delay = max(0.0, expires + 0.35 - time.time())
        result['pending'] = write_once(target / 'pending.py', after, 'pending', delay=delay)
        result['late'] = write_once(target / 'late.py', after, 'late')
    else:
        raise ValueError(mode)
except Exception as exc:
    result['writer_exception'] = type(exc).__name__ + ': ' + str(exc)
print(json.dumps(result))
'''


def collect_rejects(work: Path) -> tuple[list[dict], list[str]]:
    """Read both the singular single-writer and per-role reject directories."""
    output, errors = [], []
    directories = [work / 'rejects', *sorted(work.glob('rejects-*'))]
    for directory in directories:
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob('*.json')):
            try:
                value = json.loads(path.read_text(encoding='utf-8'))
                value['_evidence_path'] = str(path)
                output.append(value)
            except Exception as exc:
                errors.append(f'{path}: {type(exc).__name__}: {exc}')
    return output, errors


def gate_env(work: Path, arm: str, agent: str, trace: str, rejects: str, audit: str) -> dict:
    reject_dir = work / rejects
    reject_dir.mkdir(exist_ok=True)
    env = dict(os.environ, LD_PRELOAD=str(MOA1_SO), WG_AGENT=agent,
               WG_LEASES=str(work / 'leases.tsv'), WG_REJECT_DIR=str(reject_dir),
               WG_LOG=str(work / audit), WG_SYMBOL_DIFF=str(ARMS[arm]),
               WG_SYMBOL_TRACE=str(work / trace))
    for key in ('WG_DENY', 'WG_SYMBOL_SOCKET', 'WG_SYMBOL_SOCKET_TIMEOUT_MS', 'WG_PROFILE'):
        env.pop(key, None)
    return env


def writer_command(mode: str, operation: str, target: Path, control: Path, role: str,
                   order: str, alias: str, expires: float, case: dict) -> list[str]:
    return [sys.executable, '-c', WRITER, mode, operation, str(target), str(control),
            role, order, alias, str(expires), base64.b64encode(case['before'].encode()).decode(),
            base64.b64encode(case['after'].encode()).decode()]


def observed_decision(report: dict) -> str:
    value = report.get('close_errno')
    return 'admit' if value is None else 'deny' if value == 13 else 'error'


def ideal_outcome(ideal: str, observed: str) -> str:
    if observed == 'error': return 'other_error'
    if observed == ideal: return 'true_refusal' if ideal == 'deny' else 'correct_admission'
    return 'missed_refusal' if ideal == 'deny' else 'false_refusal'


def common_record(work: Path, row: dict, case: dict, leases: Path, lease_before: str) -> dict:
    return {
        'schema': 'ack5-nonopen-mechanism-record-v1', 'run_id': row['run_id'],
        'plan_index': row['plan_index'], 'matrix': row['matrix'], 'case': row['case'],
        'arm': row['arm'], 'operation': row['operation'], 'block': row['block'],
        'ideal_decision': case['expected'], 'arm_expected_decision': decision_for(row['arm'], case),
        'boundary': case['boundary'], 'outside_ack4_documented_scope': case['outside_ack4_documented_scope'],
        'work': str(work), 'lease_sha256_before': lease_before,
        'lease_sha256_after': sha(leases), 'lease_table_unchanged': lease_before == sha(leases),
        'residual_gate_files': base.residuals(work), 'gate_path': str(MOA1_SO),
        'gate_sha256': sha(MOA1_SO), 'differ_path': str(ARMS[row['arm']]),
        'differ_sha256': sha(ARMS[row['arm']]), 'seed': SEED,
        'evidence_tier': 'mechanism_real_ld_preload', 'real_agent': REAL_AGENT,
    }


def run_single(work: Path, row: dict, case: dict) -> dict:
    work.mkdir(parents=True)
    target = work / 'target.py'
    target.write_text(case['before'], encoding='utf-8')
    (work / 'before.py').write_text(case['before'], encoding='utf-8')
    (work / 'after.py').write_text(case['after'], encoding='utf-8')
    control = work / 'control'
    control.mkdir()
    leases = work / 'leases.tsv'
    base.write_lease_rows(leases, [(target, 'api-owner', int(time.time()) + 600, 'api')],
                          f"{SEED}:{row['run_id']}")
    before_lease = sha(leases)
    env = gate_env(work, row['arm'], 'writer-single', 'trace.jsonl', 'rejects', 'audit.log')
    started = time.perf_counter_ns()
    proc = subprocess.run(writer_command('single', row['operation'], target, control, 'S', 'S',
                                        row['alias_mode'], '0', case), cwd=work, env=env,
                          text=True, capture_output=True, timeout=45, check=False)
    wall_ms = (time.perf_counter_ns() - started) / 1e6
    (work / 'writer.stdout').write_text(proc.stdout, encoding='utf-8')
    (work / 'writer.stderr').write_text(proc.stderr, encoding='utf-8')
    report = base.parse_report(proc.stdout)
    dump(work / 'writer-report.json', report)
    attempt = report.get('single', {})
    observed = observed_decision(attempt)
    expected = decision_for(row['arm'], case)
    final = target.read_bytes()
    (work / 'final-target.py').write_bytes(final)
    expected_final = case['after'] if expected == 'admit' else case['before']
    traces = base.jsonl(work / 'trace.jsonl')
    rejects, reject_errors = collect_rejects(work)
    expected_pairs = Counter({(shab(case['before']), shab(case['after'])): 1})
    observed_pairs = Counter((r.get('old_sha256'), r.get('new_sha256')) for r in traces)
    trace_ok = observed_pairs == expected_pairs
    reject_ok = (not reject_errors and len(rejects) == (1 if expected == 'deny' else 0)
                 and all(r.get('errno') == 'EACCES' and r.get('syscall') == 'close-symbol' for r in rejects))
    alias_path = Path(str(target) + '.S.symlink')
    alias_ok = ((alias_path.is_symlink() and os.path.samefile(alias_path, target)
                 and attempt.get('alias_created') is True) if row['alias_mode'] == 'symlink'
                else not alias_path.is_symlink() and attempt.get('alias_path') is None)
    final_ok = final == expected_final.encode()
    decision_ok = observed == expected
    infrastructure = bool(proc.returncode != 0 or report.get('writer_exception') or
                          attempt.get('writer_exception') or 'parse_error' in report or reject_errors)
    record = common_record(work, row, case, leases, before_lease)
    record.update({
        'alias_mode': row['alias_mode'], 'writer_attempts': 1, 'wall_ms': wall_ms,
        'process_returncode': proc.returncode, 'writer_report': report,
        'observed_decision': observed, 'ideal_outcome': ideal_outcome(case['expected'], observed),
        'expected_final_sha256': shab(expected_final), 'final_sha256': shab(final),
        'trace_rows': traces, 'trace_semantics_ok': trace_ok,
        'reject_records_parsed': rejects, 'reject_parse_errors': reject_errors,
        'reject_semantics_ok': reject_ok, 'alias_semantics_ok': alias_ok,
        'ordering_ok': final_ok, 'write_semantics_ok': attempt.get('write_complete') is True,
        'decision_semantics_ok': decision_ok, 'infrastructure_error': infrastructure,
        'scored_attempts': 1,
    })
    record['outcome_ok'] = all((decision_ok, final_ok, trace_ok, reject_ok, alias_ok,
                                record['write_semantics_ok'], record['lease_table_unchanged'],
                                not record['residual_gate_files'], not infrastructure))
    record['artifacts'] = base.artifact_inventory(work)
    return record


def run_concurrent(work: Path, row: dict, case: dict) -> dict:
    work.mkdir(parents=True)
    target = work / 'target.py'
    target.write_text(case['before'], encoding='utf-8')
    (work / 'before.py').write_text(case['before'], encoding='utf-8')
    (work / 'after.py').write_text(case['after'], encoding='utf-8')
    control = work / 'control'
    control.mkdir()
    leases = work / 'leases.tsv'
    base.write_lease_rows(leases, [(target, 'api-owner', int(time.time()) + 600, 'api')],
                          f"{SEED}:{row['run_id']}")
    before_lease = sha(leases)
    order = row['close_order']
    envs = {role: gate_env(work, row['arm'], f'writer-{role}', f'trace-{role}.jsonl',
                           f'rejects-{role}', f'audit-{role}.log') for role in 'AB'}
    started = time.perf_counter_ns()
    processes = {role: subprocess.Popen(writer_command('concurrent', row['operation'], target, control,
                                                       role, order, 'direct', '0', case),
                                       cwd=work, env=envs[role], text=True,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE) for role in 'AB'}
    timed_out = False
    try:
        outputs = {role: processes[role].communicate(timeout=60) for role in 'AB'}
    except subprocess.TimeoutExpired:
        timed_out = True
        for proc in processes.values():
            if proc.poll() is None: proc.kill()
        outputs = {role: processes[role].communicate() for role in 'AB'}
    wall_ms = (time.perf_counter_ns() - started) / 1e6
    reports = {}
    for role, (stdout, stderr) in outputs.items():
        (work / f'writer-{role}.stdout').write_text(stdout, encoding='utf-8')
        (work / f'writer-{role}.stderr').write_text(stderr, encoding='utf-8')
        reports[role] = base.parse_report(stdout)
        dump(work / f'writer-{role}-report.json', reports[role])
    first, second = order[0], order[1]
    first_initial = case['before'] + f'\ndef initial_{first}(x):\n    return x + 1\n'
    second_initial = case['before'] + f'\ndef initial_{second}(x):\n    return x + 1\n'
    retry = case['after'] + f'\ndef retry_{second}(x):\n    return x + 2\n'
    expected = decision_for(row['arm'], case)
    final = target.read_bytes()
    (work / 'final-target.py').write_bytes(final)
    first_path = control / 'step-00-after-initial.py'
    stale_path = control / 'step-01-after-initial.py'
    first_bytes = first_path.read_bytes() if first_path.exists() else None
    stale_bytes = stale_path.read_bytes() if stale_path.exists() else None
    expected_final = retry if expected == 'admit' else first_initial
    traces = {role: base.jsonl(work / f'trace-{role}.jsonl') for role in 'AB'}
    expected_pairs = Counter({(shab(case['before']), shab(first_initial)): 1,
                              (shab(first_initial), shab(retry)): 1})
    observed_pairs = Counter((r.get('old_sha256'), r.get('new_sha256'))
                             for rows in traces.values() for r in rows)
    trace_ok = observed_pairs == expected_pairs
    rejects, reject_errors = collect_rejects(work)
    eagain = [r for r in rejects if r.get('errno') == 'EAGAIN']
    eacces = [r for r in rejects if r.get('errno') == 'EACCES']
    reject_ok = (not reject_errors and len(eagain) == 1 and len(eacces) == (1 if expected == 'deny' else 0)
                 and len(rejects) == len(eagain) + len(eacces)
                 and eagain[0].get('syscall') == 'close-stale-base'
                 and eagain[0].get('pid') == processes[second].pid
                 and all(r.get('syscall') == 'close-symbol' and r.get('pid') == processes[second].pid for r in eacces))
    first_report = reports[first].get('initial', {})
    stale_report = reports[second].get('initial', {})
    retry_report = reports[second].get('retry', {})
    observed = observed_decision(retry_report)
    attempts = [
        {'phase': 'first_initial', 'expected': 'admit', 'observed': observed_decision(first_report),
         'outcome': 'correct_admission' if first_report.get('close_errno') is None else 'other_error'},
        {'phase': 'second_stale_initial', 'expected_errno': 11,
         'observed_errno': stale_report.get('close_errno'),
         'outcome': 'stale_occ_backpressure' if stale_report.get('close_errno') == 11 else 'other_error'},
        {'phase': 'second_explicit_retry', 'expected': expected, 'observed': observed,
         'ideal_outcome': ideal_outcome(case['expected'], observed)},
    ]
    decision_ok = observed == expected
    stage_ok = first_bytes == first_initial.encode() and stale_bytes == first_initial.encode()
    final_ok = final == expected_final.encode()
    infrastructure = bool(timed_out or any(p.returncode != 0 for p in processes.values()) or
                          any(r.get('writer_exception') or 'parse_error' in r for r in reports.values()) or
                          reject_errors or first_bytes is None or stale_bytes is None)
    record = common_record(work, row, case, leases, before_lease)
    record.update({
        'close_order': order, 'writer_attempts': 3, 'scored_attempts': 1, 'wall_ms': wall_ms,
        'writer_reports': reports, 'process_returncodes': {r: processes[r].returncode for r in 'AB'},
        'writer_pids': {r: processes[r].pid for r in 'AB'}, 'attempts': attempts,
        'observed_decision': observed, 'ideal_outcome': ideal_outcome(case['expected'], observed),
        'expected_final_sha256': shab(expected_final), 'final_sha256': shab(final),
        'trace_rows': traces, 'expected_trace_pairs': sorted(expected_pairs),
        'observed_trace_pairs': sorted(observed_pairs), 'trace_semantics_ok': trace_ok,
        'reject_records_parsed': rejects, 'reject_parse_errors': reject_errors,
        'reject_semantics_ok': reject_ok, 'stage_semantics_ok': stage_ok,
        'ordering_ok': final_ok, 'decision_semantics_ok': decision_ok,
        'write_semantics_ok': all(r.get('write_complete') is True for r in (first_report, stale_report, retry_report)),
        'infrastructure_error': infrastructure,
    })
    record['outcome_ok'] = all((decision_ok, final_ok, stage_ok, trace_ok, reject_ok,
                                record['write_semantics_ok'], record['lease_table_unchanged'],
                                not record['residual_gate_files'], not infrastructure,
                                attempts[0]['outcome'] == 'correct_admission',
                                attempts[1]['outcome'] == 'stale_occ_backpressure'))
    record['artifacts'] = base.artifact_inventory(work)
    return record


def run_ttl(work: Path, row: dict, case: dict, ttl_seconds: int) -> dict:
    work.mkdir(parents=True)
    targets = {phase: work / f'{phase}.py' for phase in ('early', 'pending', 'late')}
    for target in targets.values(): target.write_text(case['before'], encoding='utf-8')
    (work / 'before.py').write_text(case['before'], encoding='utf-8')
    (work / 'after.py').write_text(case['after'], encoding='utf-8')
    control = work / 'control'
    control.mkdir()
    expires = int(time.time()) + ttl_seconds
    leases = work / 'leases.tsv'
    base.write_lease_rows(leases, [(target, 'api-owner', expires, 'api') for target in targets.values()],
                          f"{SEED}:{row['run_id']}")
    before_lease = sha(leases)
    env = gate_env(work, row['arm'], 'writer-ttl', 'trace.jsonl', 'rejects', 'audit.log')
    started = time.perf_counter_ns()
    proc = subprocess.run(writer_command('ttl', row['operation'], work, control, 'T', 'T',
                                        'direct', str(expires), case), cwd=work, env=env,
                          text=True, capture_output=True, timeout=45, check=False)
    wall_ms = (time.perf_counter_ns() - started) / 1e6
    (work / 'writer.stdout').write_text(proc.stdout, encoding='utf-8')
    (work / 'writer.stderr').write_text(proc.stderr, encoding='utf-8')
    report = base.parse_report(proc.stdout)
    dump(work / 'writer-report.json', report)
    expected = decision_for(row['arm'], case)
    attempts, finals, decisions_ok = [], {}, True
    for phase in ('early', 'pending', 'late'):
        data = targets[phase].read_bytes()
        finals[phase] = data
        (work / f'final-{phase}.py').write_bytes(data)
        phase_expected = 'admit' if phase == 'late' else expected
        observed = observed_decision(report.get(phase, {}))
        decisions_ok = decisions_ok and observed == phase_expected
        expected_data = case['after'] if phase_expected == 'admit' else case['before']
        attempts.append({'phase': phase, 'expected': phase_expected, 'observed': observed,
                         'ideal_outcome': ('correct_admission' if phase == 'late'
                                           else ideal_outcome(case['expected'], observed)),
                         'final_ok': data == expected_data.encode(), 'report': report.get(phase, {})})
    traces = base.jsonl(work / 'trace.jsonl')
    trace_ok = True
    for phase in ('early', 'pending'):
        trace_ok = trace_ok and any(r.get('old_path') == str(targets[phase]) and
                                    r.get('old_sha256') == shab(case['before']) and
                                    r.get('new_sha256') == shab(case['after']) for r in traces)
    trace_ok = trace_ok and not any(r.get('old_path') == str(targets['late']) for r in traces) and len(traces) == 2
    rejects, reject_errors = collect_rejects(work)
    expected_reject_paths = {str(targets[p]) for p in ('early', 'pending')} if expected == 'deny' else set()
    reject_ok = (not reject_errors and len(rejects) == len(expected_reject_paths)
                 and {r.get('path') for r in rejects} == expected_reject_paths
                 and all(r.get('errno') == 'EACCES' and r.get('syscall') == 'close-symbol' for r in rejects))
    early, pending, late = (report.get(p, {}) for p in ('early', 'pending', 'late'))
    ttl_ok = (early.get('close_started_epoch', 1e99) < expires and
              pending.get('write_finished_epoch', 1e99) < expires <= pending.get('close_started_epoch', 0) and
              late.get('open_epoch', 0) >= expires)
    infrastructure = bool(proc.returncode != 0 or report.get('writer_exception') or
                          'parse_error' in report or reject_errors)
    record = common_record(work, row, case, leases, before_lease)
    record.update({
        'writer_attempts': 3, 'scored_attempts': 2, 'wall_ms': wall_ms,
        'process_returncode': proc.returncode, 'writer_report': report,
        'expires': expires, 'ttl_seconds': ttl_seconds, 'attempts': attempts,
        'observed_decisions': {p: observed_decision(report.get(p, {})) for p in ('early', 'pending', 'late')},
        'trace_rows': traces, 'trace_semantics_ok': trace_ok,
        'reject_records_parsed': rejects, 'reject_parse_errors': reject_errors,
        'reject_semantics_ok': reject_ok, 'ttl_timing_ok': ttl_ok,
        'ordering_ok': all(a['final_ok'] for a in attempts),
        'decision_semantics_ok': decisions_ok,
        'write_semantics_ok': all(report.get(p, {}).get('write_complete') is True for p in ('early', 'pending', 'late')),
        'infrastructure_error': infrastructure,
    })
    record['outcome_ok'] = all((decisions_ok, record['ordering_ok'], trace_ok, reject_ok, ttl_ok,
                                record['write_semantics_ok'], record['lease_table_unchanged'],
                                not record['residual_gate_files'], not infrastructure))
    record['artifacts'] = base.artifact_inventory(work)
    return record


def frozen_paths() -> tuple[Path, ...]:
    return tuple(dict.fromkeys([STABLE, *ARMS.values(), MOA1_C, MOA1_SO, BOUNDARY_PLAN,
                                PROJECT / 'paper/main.pdf', PROJECT / 'paper/main.tex',
                                PROJECT / '论文初稿_零配合多Agent写时协调.md', *HISTORICAL_RAW]))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', required=True)
    parser.add_argument('--init-prereg', action='store_true')
    parser.add_argument('--development', action='store_true')
    parser.add_argument('--cases', default=','.join(CASE_NAMES))
    parser.add_argument('--operations', default=','.join(OPERATIONS))
    parser.add_argument('--aliases', default=','.join(ALIASES))
    parser.add_argument('--orders', default=','.join(ORDERS))
    parser.add_argument('--matrices', default=','.join(MATRICES))
    parser.add_argument('--blocks', type=int, default=1)
    parser.add_argument('--ttl-seconds', type=int, default=2)
    args = parser.parse_args()
    out = Path(args.out).resolve()
    if args.init_prereg:
        out.mkdir(parents=True, exist_ok=False)
        shutil.copy2(__file__, out / 'driver_snapshot.py')
        cases = selected_cases(tuple(args.cases.split(',')))
        operations = tuple(args.operations.split(','))
        aliases = tuple(args.aliases.split(','))
        orders = tuple(args.orders.split(','))
        matrices = tuple(args.matrices.split(','))
        if (not operations or any(x not in OPERATIONS for x in operations) or
            not aliases or any(x not in ALIASES for x in aliases) or
            not orders or any(x not in ORDERS or len(x) != 2 or set(x) != set('AB') for x in orders) or
            not matrices or any(x not in MATRICES for x in matrices) or args.blocks != 1 or args.ttl_seconds < 2):
            raise ValueError('unsupported matrix configuration')
        full = (tuple(c['name'] for c in cases) == CASE_NAMES and operations == OPERATIONS and
                aliases == ALIASES and orders == ORDERS and matrices == MATRICES)
        if not args.development and not full:
            raise ValueError('formal run requires the full preregistered matrix')
        for path, expected in EXPECTED_SOURCE_HASHES.items():
            if sha(Path(path)) != expected:
                raise RuntimeError(f'frozen source/paper anchor mismatch: {path}')
        static = static_preflight(out, cases)
        plan = build_plan(cases, operations, aliases, orders, matrices, args.blocks)
        partitions = expected_partitions(plan, cases)
        prereg = {
            'schema': 'ack5-nonopen-robustness-preregistration-v1', 'created_at': now(),
            'development': args.development, 'seed': SEED, 'cases': cases,
            'case_names': [c['name'] for c in cases], 'operations': list(operations),
            'aliases': list(aliases), 'orders': list(orders), 'matrices': list(matrices),
            'blocks': args.blocks, 'ttl_seconds': args.ttl_seconds,
            'arms': {name: str(path) for name, path in ARMS.items()},
            'source_hashes': {str(path): sha(path) for path in frozen_paths()},
            'static_preflight_sha256': sha(out / 'STATIC_PREFLIGHT.json'),
            'static_direct_differ_calls': static['checks_total'],
            'plan': plan, 'plan_sha256': shab(json.dumps(plan, sort_keys=True)),
            'expected': partitions,
            'semantics': {
                'single': 'one mediated open and one pwrite/vectored write; symlink resolves to the canonical leased target',
                'concurrent': 'two pending writers open on the same before-image; first commits, second receives stale OCC EAGAIN, then retries on the committed image',
                'ttl': 'early and pending-cross-expiry retain the open-time lease; late opens after expiry and is unleased',
                'scoring': 'ACK4 uses its frozen predicted decision; ACK5 uses the preregistered ideal decision; missed/false refusal are separately scored against ideal',
                'parse_failure': 'parse-error-fails-closed expects differ exit 2 in static preflight and EACCES at gated close',
            },
            'not_claimed': ['stable baseline rerun', 'historical non-open matrix rerun', 'arbitrary schedules',
                            'hard-link bypass repair', 'automatic merge', 'general starvation freedom',
                            'source promotion', 'real LLM Agent effectiveness'],
            'promoted': False, 'real_agent': REAL_AGENT,
            'environment': {'python': sys.version, 'platform': platform.platform(),
                            'kernel': platform.release(), 'libc': platform.libc_ver(),
                            'gcc': subprocess.run(['gcc', '--version'], text=True, capture_output=True).stdout.splitlines()[0]},
        }
        dump(out / 'PREREGISTRATION.json', prereg)
        print(json.dumps({'status': 'preregistered', 'out': str(out), 'records': len(plan),
                          'real_gated_writes': partitions['real_gated_writes'],
                          'static_preflight': f"{static['checks_passed']}/{static['checks_total']}",
                          'expected': partitions, 'preregistration_sha256': sha(out / 'PREREGISTRATION.json')},
                         ensure_ascii=False, indent=2))
        return 0

    prereg = json.loads((out / 'PREREGISTRATION.json').read_text(encoding='utf-8'))
    allowed = {'PREREGISTRATION.json', 'STATIC_PREFLIGHT.json', 'PREREGISTRATION_AUDIT.json',
               'driver_snapshot.py', 'static_cases'}
    existing = {p.name for p in out.iterdir()}
    if existing - allowed:
        raise FileExistsError(f'refusing non-empty output: {sorted(existing - allowed)}')
    if (prereg['seed'] != SEED or prereg['plan_sha256'] != shab(json.dumps(prereg['plan'], sort_keys=True)) or
        prereg['static_preflight_sha256'] != sha(out / 'STATIC_PREFLIGHT.json')):
        raise ValueError('preregistration/static-preflight hash mismatch')
    if {str(path): sha(path) for path in frozen_paths()} != prereg['source_hashes']:
        raise RuntimeError('frozen input changed between preregistration and execution')
    if not prereg['development']:
        audit_path = out / 'PREREGISTRATION_AUDIT.json'
        audit = json.loads(audit_path.read_text(encoding='utf-8'))
        if (audit.get('status') != 'passed' or audit.get('phase') != 'preregistration' or
            audit.get('preregistration_sha256') != sha(out / 'PREREGISTRATION.json') or
            audit.get('real_gated_writes') != 0 or not audit.get('fresh_static_differentials_completed')):
            raise RuntimeError('a passing independent preregistration audit is required before formal writes')
    cases = selected_cases(tuple(prereg['case_names']))
    if cases != prereg['cases']:
        raise ValueError('case bytes differ from preregistration')
    frozen_before = {str(path): sha(path) for path in frozen_paths()}
    records = []
    raw_path = out / 'runs.jsonl'
    with raw_path.open('x', encoding='utf-8') as raw:
        for index, row in enumerate(prereg['plan']):
            work = out / 'work' / f"{index:03d}-{row['run_id']}"
            case = next(c for c in cases if c['name'] == row['case'])
            if row['matrix'] == 'single':
                record = run_single(work, row, case)
            elif row['matrix'] == 'concurrent':
                record = run_concurrent(work, row, case)
            else:
                record = run_ttl(work, row, case, prereg['ttl_seconds'])
            records.append(record)
            raw.write(json.dumps(record, ensure_ascii=False) + '\n')
            raw.flush()
            if (index + 1) % 10 == 0 or index + 1 == len(prereg['plan']):
                print(f"PROGRESS {index+1}/{len(prereg['plan'])} ok={sum(r['outcome_ok'] for r in records)}", flush=True)
    checks = []
    for record in records:
        rid = record['run_id']
        check(checks, f'raw.{rid}.outcome', record['outcome_ok'], {
            'decision': record['decision_semantics_ok'], 'ordering': record['ordering_ok'],
            'traces': record['trace_semantics_ok'], 'rejects': record['reject_semantics_ok'],
            'writes': record['write_semantics_ok']}, 'all preregistered semantics true')
        check(checks, f'raw.{rid}.lease', record['lease_table_unchanged'], record['lease_table_unchanged'], True)
        check(checks, f'raw.{rid}.residual', not record['residual_gate_files'], record['residual_gate_files'], [])
        check(checks, f'raw.{rid}.infrastructure', not record['infrastructure_error'], record['infrastructure_error'], False)
        check(checks, f'raw.{rid}.differ_hash', record['differ_sha256'] == sha(ARMS[record['arm']]),
              record['differ_sha256'], sha(ARMS[record['arm']]))
    actual_records = Counter(r['matrix'] for r in records)
    actual_arms = Counter(r['arm'] for r in records)
    actual_attempts = Counter()
    observed_decisions = Counter()
    observed_errors = Counter()
    for r in records:
        for key in ('total', r['matrix'], r['arm']): actual_attempts[key] += r['writer_attempts']
        if r['matrix'] == 'ttl':
            for a in r['attempts'][:2]:
                observed_decisions[f"{r['arm']}:{a['observed']}"] += 1
                observed_decisions[f"{r['matrix']}:{r['arm']}:{a['observed']}"] += 1
                if a['ideal_outcome'] in ('missed_refusal', 'false_refusal'):
                    observed_errors[f"{r['arm']}:{a['ideal_outcome']}"] += 1
                    observed_errors[f"{r['matrix']}:{r['arm']}:{a['ideal_outcome']}"] += 1
        else:
            observed_decisions[f"{r['arm']}:{r['observed_decision']}"] += 1
            observed_decisions[f"{r['matrix']}:{r['arm']}:{r['observed_decision']}"] += 1
            if r['ideal_outcome'] in ('missed_refusal', 'false_refusal'):
                observed_errors[f"{r['arm']}:{r['ideal_outcome']}"] += 1
                observed_errors[f"{r['matrix']}:{r['arm']}:{r['ideal_outcome']}"] += 1
    expected = prereg['expected']
    for key, value in expected['records'].items():
        if key == 'total': actual = len(records)
        elif key in MATRICES: actual = actual_records[key]
        elif key in ARMS: actual = actual_arms[key]
        elif key.startswith('case:'): actual = sum(r['case'] == key[5:] for r in records)
        elif key.startswith('operation:'): actual = sum(r['operation'] == key[10:] for r in records)
        else: actual = -1
        check(checks, f'global.record_partition.{key}', actual == value, actual, value)
    check(checks, 'global.writer_attempt_partition', dict(actual_attempts) == expected['writer_attempts'],
          dict(actual_attempts), expected['writer_attempts'])
    check(checks, 'global.scored_decision_partition', dict(observed_decisions) == expected['scored_decisions'],
          dict(observed_decisions), expected['scored_decisions'])
    check(checks, 'global.ideal_error_partition', dict(observed_errors) == expected['ideal_errors'],
          dict(observed_errors), expected['ideal_errors'])
    check(checks, 'global.ack5_zero_missed_false', not any(k.startswith('ack5:') for k in observed_errors),
          dict(observed_errors), 'no ACK5 missed/false refusal')
    frozen_after = {str(path): sha(path) for path in frozen_paths()}
    check(checks, 'global.frozen_unchanged', frozen_after == frozen_before == prereg['source_hashes'],
          {'before': frozen_before, 'after': frozen_after}, 'all frozen inputs unchanged')
    check(checks, 'global.symlink_every_selected_record', all(r.get('alias_semantics_ok', True) for r in records),
          'all direct/symlink records', True)
    check(checks, 'global.pending_cross_expiry', all(r['ttl_timing_ok'] for r in records if r['matrix'] == 'ttl'),
          sum(r['matrix'] == 'ttl' for r in records), 'all TTL records')
    check(checks, 'global.real_agent_null', all(v is None for k, v in REAL_AGENT.items() if k != 'execution_ready')
          and REAL_AGENT['execution_ready'] is False, REAL_AGENT, 'all null/false')
    summary = {
        'schema': 'ack5-nonopen-robustness-summary-v1', 'started_from_preregistration': prereg['created_at'],
        'completed_at': now(), 'status': 'passed' if all(c['passed'] for c in checks) else 'failed',
        'development': prereg['development'], 'seed': SEED, 'raw_records': len(records),
        'real_gated_writes': sum(r['writer_attempts'] for r in records),
        'static_direct_differ_calls': prereg['static_direct_differ_calls'],
        'matrix_records': dict(actual_records), 'arm_records': dict(actual_arms),
        'writer_attempt_partition': dict(actual_attempts), 'observed_scored_decisions': dict(observed_decisions),
        'observed_ideal_errors': dict(observed_errors), 'expected': expected,
        'raw_runs_path': str(raw_path), 'raw_runs_sha256': sha(raw_path),
        'preregistration_sha256': sha(out / 'PREREGISTRATION.json'),
        'static_preflight_sha256': sha(out / 'STATIC_PREFLIGHT.json'),
        'checks': checks, 'checks_passed': sum(c['passed'] for c in checks), 'checks_total': len(checks),
        'frozen_before': frozen_before, 'frozen_after': frozen_after,
        'source_hashes': {name: sha(path) for name, path in ARMS.items()},
        'ack5_promoted': False, 'stable_default_modified': False,
        'historical_matrices_rerun': False, 'real_agent': REAL_AGENT,
        'environment': prereg['environment'],
        'evidence': 'paired real LD_PRELOAD mechanism writes using ACK4/ACK5 differs; no LLM agents',
        'scope': 'selected decidable ACK5 boundary cases through single non-open, symlink, two-writer concurrent close and early/pending/late TTL; not arbitrary schedules or production promotion',
    }
    dump(out / 'summary.json', summary)
    print(json.dumps({'status': summary['status'], 'raw_records': len(records),
                      'real_gated_writes': summary['real_gated_writes'],
                      'checks': f"{summary['checks_passed']}/{summary['checks_total']}",
                      'observed_ideal_errors': dict(observed_errors),
                      'raw_sha256': summary['raw_runs_sha256'], 'summary_sha256': sha(out / 'summary.json')},
                     ensure_ascii=False, indent=2))
    return 0 if summary['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
