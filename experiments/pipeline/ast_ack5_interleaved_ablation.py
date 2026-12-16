#!/usr/bin/env python3
"""Same-process AB/BA writer-barrier ablation and order-effect controls.

Each fixed case/family/writer-count/operation/lease-scale cell executes both
ACK4 and ACK5, and each arm executes barrier and immediate-dispatch records in
balanced AB/BA order. All 1,536 records are driven by one Python process. The only
schedule difference is the ready/release handshake at the declared parallel
close/final-chunk event. Timestamp intersection is measured, never assumed.
This finite mechanism experiment does not establish arbitrary-schedule causal
effects, source promotion or real LLM Agent effectiveness.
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
import statistics
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT.parent
sys.path.insert(0, str(ROOT))
from pipeline import lease_crossowner_nonopen_concurrency_ttl as base
from pipeline import lease_nonopen_overlapping_interleavings as schedules

SEED = 2026121033
OPERATIONS = ('pwrite', 'writev', 'pwritev', 'pwritev2')
FAMILIES = ('fresh_chain', 'preopen_reverse_retry')
N_VALUES = (3, 4)
SCALES = (1, 16, 64)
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
ARMS = {'ack4': ROOT / 'cfs/symbol/symbol_diff_ack4.py',
        'ack5': ROOT / 'cfs/symbol/symbol_diff_ack5.py'}
STABLE = ROOT / 'cfs/symbol/symbol_diff.py'
REAL_AGENT = {'execution_ready': False, 'cir': None, 'delta': None, 'pi': None,
              'pi_obs': None, 'wall': None, 'tail': None, 'throughput': None,
              'tokens': None, 'uptake': None}
EXPECTED_SOURCE_HASHES = {
    str(STABLE): '02ef442de6384dc65b1bb175c3aa80e26de80673766d139f117f2a8ba91729d4',
    str(ARMS['ack4']): '1881a71e6aa3059faea803fb054b09913ff55d804b11cd61fceed79b033630c6',
    str(ARMS['ack5']): 'a45aab2bdb53705a4e3a2a9681feaffbc1e53a9c9684818758a8366762b422f1',
    str(PROJECT / 'paper/main.pdf'): 'f443ca4f5b81f54e2bd07b3b0626048708472b01ff157b1fb64fa4485a197210',
    str(PROJECT / 'paper/main.tex'): 'b4a7caaf154daebc023fed09ca7dc8a21def36e45669803e44259c11e79a22be',
    str(PROJECT / '论文初稿_零配合多Agent写时协调.md'): '87b00ea61eaac84a38f2c419c9dc6cd55f7d46b409965a68f093539ff0bf3223',
}
HISTORICAL_RAW = (
    ROOT / 'results/ast_ack5_nonopen_robustness/formal01/runs.jsonl',
    ROOT / 'results/lease_nonopen_overlapping_interleavings/runs.jsonl',
    ROOT / 'results/ast_ack5_adversarial_scale/formal02/runs.jsonl',
    ROOT / 'results/ast_ack5_barrier_overlap/formal01/runs.jsonl',
)


def now() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def shab(data: bytes | str) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def dump(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def check(checks: list[dict], name: str, passed: bool, actual, expected) -> None:
    checks.append({'id': name, 'passed': bool(passed), 'actual': actual, 'expected': expected})


def transform_latest(value: str, case_name: str) -> str:
    """Apply the frozen lexical case to the latest committed source."""
    if case_name == 'parse-error-fails-closed':
        return 'def api(:\n'
    if case_name in {'direct-returned-added-parameter', 'dynamic-key-added-parameter',
                     'constant-key-alias-added-parameter', 'identity-call-added-parameter'}:
        return value.replace('def inner(x):', 'def inner(x, y):', 1)
    if case_name in {'dynamic-key-body-only', 'identity-call-body-only'}:
        return value.replace('        return x\n', '        return x + 0\n', 1)
    if case_name == 'constant-key-alias-to-literal':
        return value.replace("    key = 'fn'\n", '', 1).replace(
            'return {key: inner}', "return {'fn': inner}", 1)
    raise ValueError(case_name)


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
        if transform_latest(row['before'], name) != row['after']:
            raise ValueError(f'latest-source transform does not reproduce frozen case: {name}')
        rows.append(row)
    return rows


def decision_for(arm: str, case: dict) -> str:
    return case['expected'] if arm == 'ack5' else case['predicted_ack4_decision']


def initial_payload(latest: str, role: str) -> str:
    return latest + f'\ndef initial_{role}(x):\n    return x + 1\n'


def retry_payload(latest: str, role: str, case: dict, conflict: bool) -> str:
    value = transform_latest(latest, case['name']) if conflict else latest
    return value + f'\ndef retry_{role}(x):\n    return x + 2\n'


def ideal_outcome(ideal: str, observed: str) -> str:
    if ideal == 'deny':
        return 'true_refusal' if observed == 'deny' else 'missed_refusal'
    return 'false_refusal' if observed == 'deny' else 'correct_admission'


def simulate(family: str, n: int, arm: str, case: dict) -> dict:
    events = schedules.make_events(family, n, 'control')
    conflict_role = schedules.conflict_role(family, n)
    current = case['before']
    opened: dict[tuple[str, str], dict] = {}
    closes: list[dict] = []
    traces: list[tuple[str, str]] = []
    for event in events:
        actions = event['actions'] if event['kind'] == 'parallel' else [event]
        for action in actions:
            role, phase = action['role'], action.get('phase', 'initial')
            key = (role, phase)
            if action['kind'] == 'open':
                conflict = phase == 'retry' and role == conflict_role
                payload = (initial_payload(current, role) if phase == 'initial'
                           else retry_payload(current, role, case, conflict))
                opened[key] = {'base': current, 'payload': payload, 'conflict': conflict}
            elif action['kind'] == 'close':
                attempt = opened[key]
                before = current
                stale = attempt['base'] != current
                conflict = attempt['conflict']
                expected_decision = decision_for(arm, case) if conflict else 'admit'
                if stale:
                    outcome, errno = 'stale_occ_backpressure', 11
                else:
                    outcome = ideal_outcome(case['expected'], expected_decision) if conflict else 'correct_admission'
                    errno = 13 if expected_decision == 'deny' else None
                    if expected_decision == 'admit':
                        current = attempt['payload']
                    traces.append((shab(before), shab(attempt['payload'])))
                closes.append({'close_index': len(closes), 'role': role, 'phase': phase,
                               'base_sha256': shab(attempt['base']),
                               'payload_sha256': shab(attempt['payload']),
                               'outcome': outcome, 'errno': errno, 'after': current,
                               'conflict': conflict, 'expected_decision': expected_decision})
    return {'family': family, 'n_writers': n, 'arm': arm, 'case': case['name'],
            'events': events, 'opened': {f'{r}:{p}': v for (r, p), v in opened.items()},
            'closes': closes, 'trace_pairs': traces, 'final': current,
            'conflict_role': conflict_role}


def build_plan(cases: list[dict], operations: tuple[str, ...], families: tuple[str, ...],
               ns: tuple[int, ...], scales: tuple[int, ...]) -> list[dict]:
    cells = []
    for case in cases:
        for family in families:
            for n in ns:
                for operation in operations:
                    for scale in scales:
                        cell_id = (f"cell-{case['name']}-{family}-n{n}-{operation}-s{scale:02d}")
                        cells.append({'case': case['name'], 'family': family, 'n_writers': n,
                                      'operation': operation, 'scale': scale, 'cell_id': cell_id})
    rng = random.Random(SEED)
    condition_order, arm_order = {}, {}
    for case in cases:
        group = [cell for cell in cells if cell['case'] == case['name']]
        if len(group) % 2:
            raise ValueError('AB/BA and arm-order balancing requires an even number of cells per case')
        condition_slots = list(group)
        rng.shuffle(condition_slots)
        arm_slots = list(group)
        rng.shuffle(arm_slots)
        half = len(group) // 2
        for index, cell in enumerate(condition_slots):
            condition_order[cell['cell_id']] = 'AB' if index < half else 'BA'
        for index, cell in enumerate(arm_slots):
            arm_order[cell['cell_id']] = ('ack4', 'ack5') if index < half else ('ack5', 'ack4')
    rng.shuffle(cells)
    plan = []
    pair_index = 0
    for cell_index, cell in enumerate(cells):
        order = condition_order[cell['cell_id']]
        arms = arm_order[cell['cell_id']]
        for arm_position, arm in enumerate(arms):
            pair_id = f"{cell['cell_id']}-{arm}"
            for condition_position, code in enumerate(order):
                row = dict(cell, arm=arm, pair_id=pair_id, pair_index=pair_index,
                           cell_index=cell_index, arm_position=arm_position,
                           condition_order=order, condition_position=condition_position,
                           schedule_mode='barrier' if code == 'A' else 'dispatch')
                row['run_id'] = (f"interleaved-{len(plan):03d}-{cell['cell_id']}-{arm}-"
                                 f"{row['schedule_mode']}")
                row['plan_index'] = len(plan)
                plan.append(row)
            pair_index += 1
    return plan


def expected_partitions(plan: list[dict], cases: list[dict]) -> dict:
    by_name = {case['name']: case for case in cases}
    records, attempts, physical, decisions, errors = (Counter() for _ in range(5))
    for row in plan:
        case = by_name[row['case']]
        expected = simulate(row['family'], row['n_writers'], row['arm'], case)
        dimensions = [row['arm'], row['family'], f"n{row['n_writers']}",
                      f"scale:{row['scale']}", f"case:{row['case']}",
                      f"operation:{row['operation']}", f"mode:{row['schedule_mode']}",
                      f"order:{row['condition_order']}"]
        for key in ['total', *dimensions]:
            records[key] += 1
        for key in ['total', row['arm'], row['family'], f"n{row['n_writers']}", f"scale:{row['scale']}"]:
            attempts[key] += len(expected['closes'])
        for close in expected['closes']:
            physical[close['outcome']] += 1
            physical[f"{row['arm']}:{close['outcome']}"] += 1
            if close['conflict']:
                decision = close['expected_decision']
                for key in (f"{row['arm']}:{decision}", f"{row['family']}:{row['arm']}:{decision}",
                            f"scale:{row['scale']}:{row['arm']}:{decision}"):
                    decisions[key] += 1
                if close['outcome'] in ('missed_refusal', 'false_refusal'):
                    for key in (f"{row['arm']}:{close['outcome']}",
                                f"{row['family']}:{row['arm']}:{close['outcome']}",
                                f"scale:{row['scale']}:{row['arm']}:{close['outcome']}"):
                        errors[key] += 1
    return {'records': dict(records), 'writer_attempts': dict(attempts),
            'physical_outcomes': dict(physical), 'scored_decisions': dict(decisions),
            'ideal_errors': dict(errors), 'real_gated_writes': attempts['total'],
            'scored_ideal_decisions': len(plan)}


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
            proc = subprocess.run([sys.executable, str(differ), str(before), str(after), 'api'],
                                  text=True, capture_output=True, env=env, check=False, timeout=20)
            try:
                payload = json.loads(proc.stdout)
            except Exception as exc:
                payload = {'parse_error': f'{type(exc).__name__}: {exc}', 'stdout': proc.stdout}
            observed = payload.get('decision')
            expected = decision_for(arm, case)
            expected_rc = 0 if expected == 'admit' else (2 if case['name'] == 'parse-error-fails-closed' else 13)
            records.append({'case': case['name'], 'arm': arm, 'differ': str(differ),
                            'differ_sha256': sha(differ), 'before_sha256': sha(before),
                            'after_sha256': sha(after), 'returncode': proc.returncode,
                            'expected_returncode': expected_rc, 'stdout': proc.stdout,
                            'stderr': proc.stderr, 'parsed': payload, 'observed': observed,
                            'expected': expected,
                            'passed': observed == expected and proc.returncode == expected_rc,
                            'gated_write': False, 'evidence_tier': 'algorithm_level_direct_differ'})
    result = {'schema': 'ack5-interleaved-ablation-static-preflight-v1', 'created_at': now(),
              'seed': SEED, 'records': records,
              'checks_passed': sum(row['passed'] for row in records), 'checks_total': len(records),
              'status': 'passed' if all(row['passed'] for row in records) else 'failed',
              'real_gated_writes': 0, 'real_agent': REAL_AGENT}
    dump(out / 'STATIC_PREFLIGHT.json', result)
    if result['status'] != 'passed':
        raise RuntimeError('static ACK4/ACK5 predictions failed before preregistration')
    return result


WRITER = r'''
import base64, ctypes, errno, hashlib, json, os, sys, time
from pathlib import Path
operation, target, control, role, conflict_role, encoded_case = sys.argv[1:7]
case = json.loads(base64.b64decode(encoded_case).decode())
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
def transform(value):
    name = case['name']
    if name == 'parse-error-fails-closed': return 'def api(:\n'
    if name in {'direct-returned-added-parameter','dynamic-key-added-parameter','constant-key-alias-added-parameter','identity-call-added-parameter'}:
        return value.replace('def inner(x):', 'def inner(x, y):', 1)
    if name in {'dynamic-key-body-only','identity-call-body-only'}:
        return value.replace('        return x\n', '        return x + 0\n', 1)
    if name == 'constant-key-alias-to-literal':
        return value.replace("    key = 'fn'\n", '', 1).replace(
            'return {key: inner}', "return {'fn': inner}", 1)
    raise ValueError(name)
def wait_file(path, timeout=60.0):
    deadline = time.monotonic() + timeout
    while not Path(path).exists():
        if time.monotonic() > deadline: raise TimeoutError('command: ' + str(path))
        time.sleep(0.001)
def put_json(path, value):
    path = Path(path)
    temporary = path.with_name(path.name + f'.tmp-{os.getpid()}')
    temporary.write_text(json.dumps(value))
    os.replace(temporary, path)
def barrier_wait(cmd, phase):
    barrier = cmd.get('barrier')
    if barrier is None: return
    ready = {'barrier': barrier, 'role': role, 'phase': phase, 'pid': os.getpid(),
             'ready_epoch': time.time(), 'kind': cmd['kind']}
    put_json(control / f'{barrier}-{role}-{phase}.ready.json', ready)
    wait_file(control / f'{barrier}.go.json')
def make_payload(latest, phase):
    if phase == 'retry' and role == conflict_role: latest = transform(latest)
    marker = 'initial' if phase == 'initial' else 'retry'
    add = 1 if phase == 'initial' else 2
    return latest + f'\ndef {marker}_{role}(x):\n    return x + {add}\n'
attempts = {}
result = {'mode': 'ack5_interleaved_ablation', 'role': role, 'pid': os.getpid(),
          'attempts': attempts, 'writer_exception': None, 'final_sha256_observed': None}
def command_open(phase):
    latest = Path(target).read_text(encoding='utf-8')
    payload = make_payload(latest, phase)
    a = {'phase': phase, 'base_sha256': sha(latest), 'payload_sha256': sha(payload),
         'payload_bytes': len(payload.encode()), 'pid': os.getpid(), 'open_errno': None,
         'write_errno': None, 'close_errno': None, 'opened': False, 'write_complete': False,
         'bytes_reported': 0, 'chunks': [], 'open_epoch': time.time(), 'close_started_epoch': None,
         'close_finished_epoch': None, 'writer_exception': None}
    attempts[phase] = a
    Path(control / f'base-{role}-{phase}.py').write_text(latest, encoding='utf-8')
    Path(control / f'payload-{role}-{phase}.py').write_text(payload, encoding='utf-8')
    try:
        a['_fd'] = os.open(target, os.O_WRONLY | os.O_TRUNC | os.O_CLOEXEC)
        a['opened'] = True
        a['_data'] = payload.encode()
        cut = len(a['_data']) // 2
        a['_parts'] = [a['_data'][:cut], a['_data'][cut:]]
        a['_offset'] = 0
    except OSError as exc:
        a['open_errno'] = exc.errno
        a['_fd'] = None
def command_write(phase, index):
    a = attempts[phase]
    if a.get('_fd') is None: return
    part = a['_parts'][index - 1]
    offset = a['_offset']
    started = time.time()
    try:
        if operation == 'pwrite':
            buf = ctypes.create_string_buffer(part)
            ctypes.set_errno(0)
            n = libc.pwrite(a['_fd'], ctypes.cast(buf, ctypes.c_void_p), len(part), offset)
        else:
            cuts = (len(part) // 3, (2 * len(part)) // 3)
            pieces = [part[:cuts[0]], part[cuts[0]:cuts[1]], part[cuts[1]:]]
            buffers = [ctypes.create_string_buffer(piece) for piece in pieces]
            iov = (IOVec * 3)(*[IOVec(ctypes.cast(buf, ctypes.c_void_p), len(piece))
                                for buf, piece in zip(buffers, pieces)])
            ctypes.set_errno(0)
            if operation == 'writev': n = libc.writev(a['_fd'], iov, 3)
            elif operation == 'pwritev': n = libc.pwritev(a['_fd'], iov, 3, offset)
            else: n = libc.pwritev2(a['_fd'], iov, 3, offset, 0)
        if n < 0:
            a['write_errno'] = ctypes.get_errno() or errno.EIO
            actual = 0
        else:
            actual = int(n)
            a['bytes_reported'] += actual
            a['_offset'] += actual
            if actual != len(part): a['write_errno'] = errno.EIO
    except Exception as exc:
        a['writer_exception'] = type(exc).__name__ + ': ' + str(exc)
        actual = 0
    a['chunks'].append({'index': index, 'offset': offset, 'requested': len(part), 'reported': actual,
                        'started_epoch': started, 'finished_epoch': time.time()})
    a['write_complete'] = (a['bytes_reported'] == a['payload_bytes'] and a['write_errno'] is None
                           and len(a['chunks']) == 2)
def command_close(phase):
    a = attempts[phase]
    if a.get('_fd') is None: return
    a['close_started_epoch'] = time.time()
    try: os.close(a['_fd'])
    except OSError as exc: a['close_errno'] = exc.errno
    a['close_finished_epoch'] = time.time()
    a['_fd'] = None
def public_attempt(a): return {k: v for k, v in a.items() if not k.startswith('_')}
seq = 0
try:
    while True:
        path = control / f'cmd-{role}-{seq:03d}.json'
        wait_file(path)
        cmd = json.loads(path.read_text())
        kind, phase = cmd['kind'], cmd.get('phase', 'initial')
        if kind == 'open': command_open(phase)
        elif kind == 'write':
            barrier_wait(cmd, phase)
            command_write(phase, cmd['chunk'])
        elif kind == 'close':
            barrier_wait(cmd, phase)
            command_close(phase)
        elif kind == 'finish':
            result['final_sha256_observed'] = sha(Path(target).read_bytes())
            put_json(control / f'ack-{role}-{seq:03d}.json', {'seq': seq, 'kind': kind, 'ok': True})
            break
        else: raise ValueError(kind)
        ack = {'seq': seq, 'kind': kind, 'phase': phase, 'ok': True, 'ack_epoch': time.time(),
               'attempt': public_attempt(attempts[phase]) if phase in attempts else None}
        put_json(control / f'ack-{role}-{seq:03d}.json', ack)
        seq += 1
except Exception as exc:
    result['writer_exception'] = type(exc).__name__ + ': ' + str(exc)
result['attempts'] = {phase: public_attempt(a) for phase, a in attempts.items()}
print(json.dumps(result))
'''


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


def write_json_atomic(path: Path, value: dict) -> None:
    temporary = path.with_name(path.name + f'.tmp-{os.getpid()}')
    temporary.write_text(json.dumps(value), encoding='utf-8')
    os.replace(temporary, path)


def collect_rejects(work: Path) -> tuple[list[dict], list[str]]:
    output, errors = [], []
    for directory in [work / 'rejects', *sorted(work.glob('rejects-*'))]:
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


def run_record(work: Path, row: dict, case: dict) -> dict:
    family, n, arm, operation, scale = (row[k] for k in ('family', 'n_writers', 'arm', 'operation', 'scale'))
    schedule_mode = row['schedule_mode']
    work.mkdir(parents=True)
    target = work / 'target.py'
    target.write_text(case['before'], encoding='utf-8')
    (work / 'before.py').write_text(case['before'], encoding='utf-8')
    (work / 'after.py').write_text(case['after'], encoding='utf-8')
    control = work / 'control'
    control.mkdir()
    expected = simulate(family, n, arm, case)
    expires = int(time.time()) + 900
    leases = work / 'leases.tsv'
    lease_rows = [(target, f'scale-owner-{i:03d}', expires, f'unused_{i:03d}')
                  for i in range(scale - 1)] + [(target, 'api-owner', expires, 'api')]
    base.write_lease_rows(leases, lease_rows, f"{SEED}:{row['run_id']}")
    lease_before = sha(leases)
    roles = 'ABCD'[:n]
    envs = {role: gate_env(work, arm, f'writer-{role}', f'trace-{role}.jsonl',
                           f'rejects-{role}', f'audit-{role}.log') for role in roles}
    encoded_case = base64.b64encode(json.dumps(case, sort_keys=True).encode()).decode()
    command = [sys.executable, '-c', WRITER, operation, str(target), str(control)]
    started = time.perf_counter_ns()
    processes = {role: subprocess.Popen(command + [role, expected['conflict_role'], encoded_case],
                                       cwd=work, env=envs[role], stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, text=True) for role in roles}
    seqs = Counter()
    reports: dict[str, dict] = {role: {} for role in roles}
    live: dict[tuple[str, str], str] = {}
    event_log, close_windows, parallel_dispatches, post_commit_opens = [], [], [], []
    barrier_dispatches = []
    commit_count = 0
    timed_out = False
    dispatch_error = None

    def send(action: dict):
        role = action['role']
        seq = seqs[role]
        seqs[role] += 1
        cmd = dict(action, seq=seq)
        write_json_atomic(control / f'cmd-{role}-{seq:03d}.json', cmd)
        return role, seq, action

    def await_ack(handle, timeout=60):
        role, seq, action = handle
        path = control / f'ack-{role}-{seq:03d}.json'
        deadline = time.monotonic() + timeout
        while not path.exists():
            if time.monotonic() > deadline:
                raise TimeoutError(str(path))
            if processes[role].poll() is not None and not path.exists():
                raise RuntimeError(f'writer {role} exited before {path.name}')
            time.sleep(0.001)
        ack = json.loads(path.read_text(encoding='utf-8'))
        phase = action.get('phase', 'initial')
        if ack.get('attempt') is not None:
            reports[role][phase] = ack['attempt']
        return ack

    def await_barrier_ready(barrier_id, actions, timeout=60):
        deadline = time.monotonic() + timeout
        ready = []
        for action in actions:
            role, phase = action['role'], action.get('phase', 'initial')
            path = control / f'{barrier_id}-{role}-{phase}.ready.json'
            while not path.exists():
                if time.monotonic() > deadline:
                    raise TimeoutError(str(path))
                if processes[role].poll() is not None and not path.exists():
                    raise RuntimeError(f'writer {role} exited before {path.name}')
                time.sleep(0.001)
            payload = json.loads(path.read_text(encoding='utf-8'))
            if payload.get('pid') != processes[role].pid:
                raise RuntimeError(f'barrier pid mismatch: {path.name}')
            ready.append(payload)
        return ready

    try:
        for event_index, event in enumerate(expected['events']):
            actions = event['actions'] if event['kind'] == 'parallel' else [event]
            barrier_id = (f'barrier-{event_index:03d}'
                          if event['kind'] == 'parallel' and schedule_mode == 'barrier' else None)
            if barrier_id is not None:
                for action in actions:
                    action['barrier'] = barrier_id
            for close_action in [a for a in actions if a['kind'] == 'close']:
                peers = [{'role': r, 'phase': p} for (r, p), state in live.items()
                         if state == 'partial' and r != close_action['role']]
                close_windows.append({'event_index': event_index, 'close_role': close_action['role'],
                                      'close_phase': close_action.get('phase', 'initial'),
                                      'partial_peers': peers, 'parallel': event['kind'] == 'parallel',
                                      'barrier_id': barrier_id})
            if event['kind'] == 'parallel':
                parallel_dispatches.append({'event_index': event_index, 'barrier_id': barrier_id, 'actions': actions})
            handles = [send(action) for action in actions]
            if barrier_id is not None:
                ready = await_barrier_ready(barrier_id, actions)
                release_epoch = time.time()
                write_json_atomic(control / f'{barrier_id}.go.json',
                                  {'barrier': barrier_id, 'release_epoch': release_epoch, 'ready_count': len(ready)})
                barrier_dispatches.append({'event_index': event_index, 'barrier_id': barrier_id,
                                           'actions': actions, 'ready': ready, 'release_epoch': release_epoch})
            acks = [await_ack(handle) for handle in handles]
            event_log.append({'event_index': event_index, 'kind': event['kind'], 'actions': actions,
                              'ack_epochs': {f"{h[0]}:{h[1]}": a['ack_epoch']
                                             for h, a in zip(handles, acks)}})
            for action in actions:
                role, phase = action['role'], action.get('phase', 'initial')
                key = (role, phase)
                if action['kind'] == 'open':
                    live[key] = 'opened'
                    if commit_count:
                        post_commit_opens.append({'event_index': event_index, 'role': role, 'phase': phase,
                                                  'commit_count_before_open': commit_count})
                elif action['kind'] == 'write':
                    live[key] = 'partial' if action['chunk'] == 1 else 'written'
                elif action['kind'] == 'close':
                    report = reports[role][phase]
                    if report.get('close_errno') is None:
                        commit_count += 1
                    close_index = sum(a['kind'] == 'close' for e in event_log for a in e['actions']) - 1
                    (control / f'stage-{close_index:02d}-{role}-{phase}.py').write_bytes(target.read_bytes())
                    live[key] = 'closed'
        finish_handles = [send({'kind': 'finish', 'role': role, 'phase': 'initial'}) for role in roles]
        for handle in finish_handles:
            await_ack(handle)
        outputs = {role: processes[role].communicate(timeout=30) for role in roles}
    except (subprocess.TimeoutExpired, TimeoutError, RuntimeError, KeyError, OSError, ValueError) as exc:
        timed_out = True
        dispatch_error = type(exc).__name__ + ': ' + str(exc)
        for proc in processes.values():
            if proc.poll() is None:
                proc.kill()
        outputs = {role: processes[role].communicate() for role in roles}
    wall_ms = (time.perf_counter_ns() - started) / 1e6
    final_reports = {}
    for role in roles:
        stdout, stderr = outputs[role]
        (work / f'writer-{role}.stdout').write_text(stdout, encoding='utf-8')
        (work / f'writer-{role}.stderr').write_text(stderr, encoding='utf-8')
        final_reports[role] = base.parse_report(stdout)
        dump(work / f'writer-{role}-report.json', final_reports[role])
    final_bytes = target.read_bytes() if target.exists() else None
    if final_bytes is not None:
        (work / 'final-target.py').write_bytes(final_bytes)
    dump(work / 'schedule-events.json', {'events': event_log})

    attempts, open_ok, write_ok, stages_ok = [], True, True, True
    for close in expected['closes']:
        role, phase = close['role'], close['phase']
        report = reports.get(role, {}).get(phase, {})
        observed_errno = report.get('close_errno')
        errno_ok = observed_errno == close['errno']
        observed_decision = 'admit' if observed_errno is None else 'deny' if observed_errno == 13 else 'error'
        attempts.append({'role': role, 'phase': phase, 'close_index': close['close_index'],
                         'conflict': close['conflict'], 'expected_outcome': close['outcome'],
                         'outcome': close['outcome'] if errno_ok else 'other_error',
                         'expected_decision': close['expected_decision'],
                         'observed_decision': observed_decision, 'expected_errno': close['errno'],
                         'observed_errno': observed_errno, 'payload_sha256': close['payload_sha256'],
                         'report': report})
        expected_open = expected['opened'][f'{role}:{phase}']
        open_ok = open_ok and report.get('base_sha256') == shab(expected_open['base']) and report.get('payload_sha256') == shab(expected_open['payload'])
        write_ok = write_ok and report.get('write_complete') is True and report.get('bytes_reported') == len(expected_open['payload'].encode()) and len(report.get('chunks', [])) == 2
        stage = control / f"stage-{close['close_index']:02d}-{role}-{phase}.py"
        stages_ok = stages_ok and stage.is_file() and stage.read_bytes() == close['after'].encode()
    observed_close_order = [(a['role'], a.get('phase', 'initial')) for e in event_log for a in e['actions'] if a['kind'] == 'close']
    expected_close_order = [(c['role'], c['phase']) for c in expected['closes']]
    order_ok = observed_close_order == expected_close_order and len(attempts) == len(expected['closes'])
    attempts_ok = all(a['outcome'] == a['expected_outcome'] for a in attempts)
    traces = {role: base.jsonl(work / f'trace-{role}.jsonl') for role in roles}
    observed_pairs = Counter((r.get('old_sha256'), r.get('new_sha256')) for rows in traces.values() for r in rows)
    expected_pairs = Counter(expected['trace_pairs'])
    trace_ok = observed_pairs == expected_pairs
    reject_rows, reject_errors = collect_rejects(work)
    expected_reject_pid = Counter()
    for close in expected['closes']:
        if close['errno'] == 11:
            expected_reject_pid[('EAGAIN', 'close-stale-base', processes[close['role']].pid)] += 1
        elif close['errno'] == 13:
            expected_reject_pid[('EACCES', 'close-symbol', processes[close['role']].pid)] += 1
    observed_reject_pid = Counter((r.get('errno'), r.get('syscall'), r.get('pid')) for r in reject_rows)
    reject_ok = observed_reject_pid == expected_reject_pid and not reject_errors
    final_ok = final_bytes == expected['final'].encode()
    required_windows = [w for w in close_windows if w['partial_peers']]
    if schedule_mode == 'barrier':
        barrier_ok = (bool(barrier_dispatches) and len(barrier_dispatches) == len(parallel_dispatches) and
                      all(len(b['ready']) == len(b['actions']) and
                          (control / f"{b['barrier_id']}.go.json").is_file() for b in barrier_dispatches))
    else:
        barrier_ok = (not barrier_dispatches and
                      all(a.get('barrier') is None for d in parallel_dispatches for a in d['actions']) and
                      not list(control.glob('barrier-*.ready.json')) and
                      not list(control.glob('barrier-*.go.json')))
    overlap_ok = bool(required_windows) and bool(parallel_dispatches) and barrier_ok
    if family == 'fresh_chain':
        overlap_ok = overlap_ok and bool(post_commit_opens)
    else:
        overlap_ok = overlap_ok and all(v['base'] == case['before'] for k, v in expected['opened'].items() if k.endswith(':initial'))
    infrastructure = bool(timed_out or any(p.returncode != 0 for p in processes.values()) or
                          any('parse_error' in r or r.get('writer_exception') for r in final_reports.values()) or
                          reject_errors or final_bytes is None)
    conflict_attempt = next(a for a in attempts if a['conflict'])
    semantic_ok = all((open_ok, write_ok, stages_ok, order_ok, attempts_ok, trace_ok,
                       reject_ok, final_ok, overlap_ok))
    record = {'schema': 'ack5-interleaved-ablation-record-v1', **row,
              'work': str(work), 'write_target_path': str(target),
              'ideal_decision': case['expected'], 'arm_expected_decision': decision_for(arm, case),
              'boundary': case['boundary'], 'outside_ack4_documented_scope': case['outside_ack4_documented_scope'],
              'lease_rows': scale, 'lease_expires': expires, 'lease_sha256_before': lease_before,
              'lease_sha256_after': sha(leases), 'lease_table_unchanged': lease_before == sha(leases),
              'writer_attempts': len(attempts), 'scored_attempts': 1, 'wall_ms': wall_ms,
              'attempts': attempts, 'writer_reports': final_reports,
              'process_returncodes': {r: processes[r].returncode for r in roles},
              'writer_pids': {r: processes[r].pid for r in roles},
              'timeout': timed_out, 'dispatch_error': dispatch_error,
              'schedule_events': event_log, 'close_windows': close_windows,
              'required_partial_windows': required_windows, 'parallel_dispatches': parallel_dispatches,
              'barrier_dispatches': barrier_dispatches, 'barrier_semantics_ok': barrier_ok,
              'post_commit_opens': post_commit_opens, 'overlap_semantics_ok': overlap_ok,
              'open_semantics_ok': open_ok, 'write_semantics_ok': write_ok,
              'stage_semantics_ok': stages_ok, 'close_order_ok': order_ok,
              'attempt_semantics_ok': attempts_ok, 'trace_rows': traces,
              'observed_trace_pairs': sorted(observed_pairs), 'expected_trace_pairs': sorted(expected_pairs),
              'trace_semantics_ok': trace_ok, 'reject_records_parsed': reject_rows,
              'reject_parse_errors': reject_errors, 'reject_semantics_ok': reject_ok,
              'ordering_ok': final_ok, 'expected_final_sha256': shab(expected['final']),
              'final_sha256': shab(final_bytes) if final_bytes is not None else None,
              'observed_decision': conflict_attempt['observed_decision'],
              'ideal_outcome': ideal_outcome(case['expected'], conflict_attempt['observed_decision'])
                               if conflict_attempt['observed_decision'] in ('admit', 'deny') else 'other_error',
              'residual_gate_files': base.residuals(work), 'gate_path': str(MOA1_SO),
              'gate_sha256': sha(MOA1_SO), 'differ_path': str(ARMS[arm]),
              'differ_sha256': sha(ARMS[arm]), 'seed': SEED,
              'infrastructure_error': infrastructure, 'evidence_tier': 'mechanism_real_ld_preload',
              'real_agent': REAL_AGENT}
    record['decision_semantics_ok'] = conflict_attempt['observed_decision'] == decision_for(arm, case)
    record['outcome_ok'] = (semantic_ok and record['decision_semantics_ok'] and not infrastructure
                            and record['lease_table_unchanged'] and not record['residual_gate_files'])
    record['artifacts'] = base.artifact_inventory(work)
    return record


def frozen_paths() -> tuple[Path, ...]:
    return tuple(dict.fromkeys([STABLE, *ARMS.values(), MOA1_C, MOA1_SO, BOUNDARY_PLAN,
                                Path(__file__).resolve(), Path(schedules.__file__).resolve(),
                                Path(base.__file__).resolve(), PROJECT / 'paper/main.pdf',
                                PROJECT / 'paper/main.tex', PROJECT / '论文初稿_零配合多Agent写时协调.md',
                                *HISTORICAL_RAW]))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', required=True)
    parser.add_argument('--init-prereg', action='store_true')
    parser.add_argument('--development', action='store_true')
    parser.add_argument('--cases', default=','.join(CASE_NAMES))
    parser.add_argument('--operations', default=','.join(OPERATIONS))
    parser.add_argument('--families', default=','.join(FAMILIES))
    parser.add_argument('--n-values', default='3,4')
    parser.add_argument('--scales', default='1,16,64')
    args = parser.parse_args()
    out = Path(args.out).resolve()
    if args.init_prereg:
        out.mkdir(parents=True, exist_ok=False)
        shutil.copy2(__file__, out / 'driver_snapshot.py')
        cases = selected_cases(tuple(args.cases.split(',')))
        operations = tuple(args.operations.split(','))
        families = tuple(args.families.split(','))
        ns = tuple(int(x) for x in args.n_values.split(','))
        scales = tuple(int(x) for x in args.scales.split(','))
        if (not operations or any(x not in OPERATIONS for x in operations) or
            not families or any(x not in FAMILIES for x in families) or
            not ns or any(x not in N_VALUES for x in ns) or
            not scales or any(x not in SCALES for x in scales)):
            raise ValueError('unsupported matrix configuration')
        full = (tuple(c['name'] for c in cases) == CASE_NAMES and operations == OPERATIONS and
                families == FAMILIES and ns == N_VALUES and scales == SCALES)
        if not args.development and not full:
            raise ValueError('formal run requires the full preregistered matrix')
        for path, expected in EXPECTED_SOURCE_HASHES.items():
            if sha(Path(path)) != expected:
                raise RuntimeError(f'frozen source/paper anchor mismatch: {path}')
        static = static_preflight(out, cases)
        plan = build_plan(cases, operations, families, ns, scales)
        partitions = expected_partitions(plan, cases)
        prereg = {'schema': 'ack5-interleaved-ablation-preregistration-v1', 'created_at': now(),
                  'development': args.development, 'seed': SEED, 'cases': cases,
                  'case_names': [c['name'] for c in cases], 'operations': list(operations),
                  'families': list(families), 'n_values': list(ns), 'scales': list(scales),
                  'arms': {name: str(path) for name, path in ARMS.items()},
                  'source_hashes': {str(path): sha(path) for path in frozen_paths()},
                  'static_preflight_sha256': sha(out / 'STATIC_PREFLIGHT.json'),
                  'static_direct_differ_calls': static['checks_total'], 'plan': plan,
                  'plan_sha256': shab(json.dumps(plan, sort_keys=True)), 'expected': partitions,
                  'semantics': {
                      'schedule': 'A=barrier publishes ready and awaits one controller release; B=dispatch sends the same actions without ready/release. No artificial post-release delay is used.',
                      'design': '384 fixed cells; each cell runs ACK4 and ACK5, and each arm runs A/B or B/A. Condition order and arm order are independently balanced within every case; all 1536 records share one driver process.',
                      'primary_endpoints': 'Within-pair barrier-minus-dispatch closed interval intersection and wall-clock difference; AB-versus-BA and second-minus-first order contrasts are descriptive finite-design sensitivity analyses.',
                      'scale': 'same-target active foreign rows carry unrelated symbols first and the api claim last; 1/16/64 rows test union scanning without overflow',
                      'conflict': 'only the last scheduled explicit retry applies the selected lexical case; all other edits append compatible markers',
                      'occ': 'stale initial closes return EAGAIN and are excluded from AST ideal-error scoring; explicit retry is scored once',
                      'ack4_errors': 'ACK4 missed/false refusals are preregistered differential outcomes, not driver failures',
                      'timing': 'wall times are descriptive paired observations, not independent tasks or population inference'},
                  'not_claimed': ['stable baseline rerun', 'historical interleaving matrix rerun',
                                  'arbitrary schedules', 'hard-link bypass repair', 'automatic merge',
                                  'general starvation freedom', 'population significance',
                                  'general causal identification beyond this finite same-process design',
                                  'source promotion', 'real LLM Agent effectiveness'],
                  'promoted': False, 'real_agent': REAL_AGENT,
                  'environment': {'python': sys.version, 'platform': platform.platform(),
                                  'kernel': platform.release(), 'libc': platform.libc_ver(),
                                  'gcc': subprocess.run(['gcc', '--version'], text=True, capture_output=True).stdout.splitlines()[0]}}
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
        audit = json.loads((out / 'PREREGISTRATION_AUDIT.json').read_text(encoding='utf-8'))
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
            record = run_record(work, row, case)
            records.append(record)
            raw.write(json.dumps(record, ensure_ascii=False) + '\n')
            raw.flush()
            if (index + 1) % 10 == 0 or index + 1 == len(prereg['plan']):
                print(f"PROGRESS {index+1}/{len(prereg['plan'])} ok={sum(r['outcome_ok'] for r in records)}", flush=True)
    checks = []
    for record in records:
        rid = record['run_id']
        check(checks, f'raw.{rid}.outcome', record['outcome_ok'],
              {'open': record['open_semantics_ok'], 'write': record['write_semantics_ok'],
               'stages': record['stage_semantics_ok'], 'order': record['close_order_ok'],
               'traces': record['trace_semantics_ok'], 'rejects': record['reject_semantics_ok'],
               'overlap': record['overlap_semantics_ok'], 'barrier': record['barrier_semantics_ok'],
               'decision': record['decision_semantics_ok'],
               'final': record['ordering_ok']}, 'all preregistered semantics true')
        check(checks, f'raw.{rid}.lease', record['lease_table_unchanged'], record['lease_table_unchanged'], True)
        check(checks, f'raw.{rid}.residual', not record['residual_gate_files'], record['residual_gate_files'], [])
        check(checks, f'raw.{rid}.infrastructure', not record['infrastructure_error'],
              {'error': record['infrastructure_error'], 'dispatch': record['dispatch_error']}, False)
        check(checks, f'raw.{rid}.differ_hash', record['differ_sha256'] == sha(ARMS[record['arm']]),
              record['differ_sha256'], sha(ARMS[record['arm']]))
    actual_records = Counter()
    actual_attempts = Counter()
    observed_physical = Counter()
    observed_decisions = Counter()
    observed_errors = Counter()
    for r in records:
        dimensions = [r['arm'], r['family'], f"n{r['n_writers']}", f"scale:{r['scale']}",
                      f"case:{r['case']}", f"operation:{r['operation']}",
                      f"mode:{r['schedule_mode']}", f"order:{r['condition_order']}"]
        for key in ['total', *dimensions]:
            actual_records[key] += 1
        for key in ['total', r['arm'], r['family'], f"n{r['n_writers']}", f"scale:{r['scale']}"]:
            actual_attempts[key] += r['writer_attempts']
        for attempt in r['attempts']:
            observed_physical[attempt['outcome']] += 1
            observed_physical[f"{r['arm']}:{attempt['outcome']}"] += 1
        observed_decisions[f"{r['arm']}:{r['observed_decision']}"] += 1
        observed_decisions[f"{r['family']}:{r['arm']}:{r['observed_decision']}"] += 1
        observed_decisions[f"scale:{r['scale']}:{r['arm']}:{r['observed_decision']}"] += 1
        if r['ideal_outcome'] in ('missed_refusal', 'false_refusal'):
            for key in (f"{r['arm']}:{r['ideal_outcome']}",
                        f"{r['family']}:{r['arm']}:{r['ideal_outcome']}",
                        f"scale:{r['scale']}:{r['arm']}:{r['ideal_outcome']}"):
                observed_errors[key] += 1
    expected = prereg['expected']
    check(checks, 'global.record_partition', dict(actual_records) == expected['records'], dict(actual_records), expected['records'])
    check(checks, 'global.writer_attempt_partition', dict(actual_attempts) == expected['writer_attempts'], dict(actual_attempts), expected['writer_attempts'])
    check(checks, 'global.physical_partition', dict(observed_physical) == expected['physical_outcomes'], dict(observed_physical), expected['physical_outcomes'])
    check(checks, 'global.scored_decision_partition', dict(observed_decisions) == expected['scored_decisions'], dict(observed_decisions), expected['scored_decisions'])
    check(checks, 'global.ideal_error_partition', dict(observed_errors) == expected['ideal_errors'], dict(observed_errors), expected['ideal_errors'])
    check(checks, 'global.ack5_zero_missed_false', not any(k.startswith('ack5:') for k in observed_errors), dict(observed_errors), 'no ACK5 missed/false refusal')
    frozen_after = {str(path): sha(path) for path in frozen_paths()}
    check(checks, 'global.frozen_unchanged', frozen_after == frozen_before == prereg['source_hashes'],
          {'before': frozen_before, 'after': frozen_after}, 'all frozen inputs unchanged')
    check(checks, 'global.partial_window_every_record', all(r['required_partial_windows'] for r in records), 'all records', True)
    check(checks, 'global.parallel_dispatch_every_record', all(r['parallel_dispatches'] for r in records), 'all records', True)
    check(checks, 'global.barrier_handshake_every_barrier_record',
          all(r['barrier_semantics_ok'] and len(r['barrier_dispatches']) == 1
              for r in records if r['schedule_mode'] == 'barrier'), 'all barrier records', True)
    check(checks, 'global.no_handshake_every_dispatch_record',
          all(r['barrier_semantics_ok'] and not r['barrier_dispatches']
              for r in records if r['schedule_mode'] == 'dispatch'), 'all dispatch records', True)
    actual_order = [r['run_id'] for r in records]
    expected_order = [r['run_id'] for r in prereg['plan']]
    check(checks, 'global.plan_order', actual_order == expected_order, actual_order, expected_order)
    actual_pairs = len({r['pair_id'] for r in records})
    expected_pairs = 384 * len(ARMS) if not prereg['development'] else len(prereg['plan']) // 2
    check(checks, 'global.pair_count', actual_pairs == expected_pairs, actual_pairs, expected_pairs)
    actual_cells = len({r['cell_id'] for r in records})
    expected_cells = 384 if not prereg['development'] else len(prereg['plan']) // 4
    check(checks, 'global.cell_count', actual_cells == expected_cells, actual_cells, expected_cells)
    actual_pair_sizes = sorted(Counter(r['pair_id'] for r in records).values())
    expected_pair_sizes = [2] * (len(records) // 2)
    check(checks, 'global.two_records_per_pair', actual_pair_sizes == expected_pair_sizes,
          actual_pair_sizes, expected_pair_sizes)
    check(checks, 'global.fresh_postcommit_open', all(r['post_commit_opens'] for r in records if r['family'] == 'fresh_chain'), 'all fresh_chain records', True)
    check(checks, 'global.real_agent_null', all(v is None for k, v in REAL_AGENT.items() if k != 'execution_ready') and REAL_AGENT['execution_ready'] is False, REAL_AGENT, 'all null/false')
    timing = []
    for arm in ARMS:
        for scale in prereg['scales']:
            selected = [r['wall_ms'] for r in records if r['arm'] == arm and r['scale'] == scale]
            timing.append({'arm': arm, 'scale': scale, 'records': len(selected),
                           'wall_ms_median': statistics.median(selected),
                           'wall_ms_min': min(selected), 'wall_ms_max': max(selected),
                           'descriptive_only': True})
    summary = {'schema': 'ack5-interleaved-ablation-summary-v1',
               'started_from_preregistration': prereg['created_at'], 'completed_at': now(),
               'status': 'passed' if all(c['passed'] for c in checks) else 'failed',
               'development': prereg['development'], 'seed': SEED, 'raw_records': len(records),
               'real_gated_writes': sum(r['writer_attempts'] for r in records),
               'static_direct_differ_calls': prereg['static_direct_differ_calls'],
               'record_partition': dict(actual_records), 'writer_attempt_partition': dict(actual_attempts),
               'physical_outcomes': dict(observed_physical), 'observed_scored_decisions': dict(observed_decisions),
               'observed_ideal_errors': dict(observed_errors), 'expected': expected,
               'descriptive_timing': timing, 'raw_runs_path': str(raw_path),
               'raw_runs_sha256': sha(raw_path), 'preregistration_sha256': sha(out / 'PREREGISTRATION.json'),
               'static_preflight_sha256': sha(out / 'STATIC_PREFLIGHT.json'), 'checks': checks,
               'checks_passed': sum(c['passed'] for c in checks), 'checks_total': len(checks),
               'frozen_before': frozen_before, 'frozen_after': frozen_after,
               'source_hashes': {name: sha(path) for name, path in ARMS.items()},
               'ack5_promoted': False, 'stable_default_modified': False,
               'historical_matrices_rerun': False, 'population_significance_claimed': False,
               'real_agent': REAL_AGENT, 'environment': prereg['environment'],
               'evidence': 'same-process AB/BA real LD_PRELOAD mechanism ablation with ACK4/ACK5 differs; no LLM agents',
               'scope': '384 fixed cells, 768 condition pairs and 1536 records; finite schedules and sequential driver order only, not arbitrary schedules, general causal identification or production promotion'}
    dump(out / 'summary.json', summary)
    print(json.dumps({'status': summary['status'], 'raw_records': len(records),
                      'real_gated_writes': summary['real_gated_writes'],
                      'checks': f"{summary['checks_passed']}/{summary['checks_total']}",
                      'observed_ideal_errors': dict(observed_errors),
                      'raw_sha256': summary['raw_runs_sha256'],
                      'summary_sha256': sha(out / 'summary.json')}, ensure_ascii=False, indent=2))
    return 0 if summary['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
