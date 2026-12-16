#!/usr/bin/env python3
"""v0.41 staggered-open chunked writes with TTL and symbolic-link aliases.

Real LD_PRELOAD processes test early, pending-cross-expiry and late-open lease
boundaries through direct paths or per-writer symbolic links. The v0.40 causal
schedule is reused, but its frozen matrix is not rerun. No LLM agent is involved.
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
import random
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from pipeline import lease_crossowner_nonopen_concurrency_ttl as base
from pipeline.granularity import BASE

SEED = 2026120830
OPERATIONS = ('pwrite', 'pwritev2')
ARMS = ('control', 'control_conflict', 'no_ast')
FAMILIES = ('fresh_chain', 'preopen_reverse_retry')
ALIASES = ('direct', 'symlink')
TTL_PHASES = ('early', 'pending', 'late')
ABL = ROOT / 'results/lease_nonopen_occ_ttl_ablation'
NO_AST_SO = ABL / 'ablation_build/no_ast/no_ast.so'
REAL_AGENT = dict(base.REAL_AGENT_NULL)


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def shab(data: bytes | str) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def write_json_atomic(path: Path, value: dict):
    temporary = path.with_name(path.name + f'.tmp-{os.getpid()}')
    temporary.write_text(json.dumps(value), encoding='utf-8')
    os.replace(temporary, path)


def retry_roles(family: str, n: int) -> tuple[str, ...]:
    roles = 'ABCD'[:n]
    return (('B', 'D') if n == 4 else ('B',)) if family == 'fresh_chain' else tuple(reversed(roles[1:]))


def conflict_role(family: str, n: int) -> str:
    return retry_roles(family, n)[-1]


def make_events(family: str, n: int, arm: str, ttl_phase: str) -> list[dict]:
    roles = 'ABCD'[:n]
    e: list[dict] = []
    def action(kind: str, role: str, phase: str = 'initial', chunk: int | None = None):
        value = {'kind': kind, 'role': role, 'phase': phase}
        if chunk is not None:
            value['chunk'] = chunk
        return value
    def full_retry(role: str):
        if ttl_phase == 'late' and role == conflict_role(family, n):
            e.append(action('wait', role, 'retry'))
        e.extend([action('open', role, 'retry'), action('write', role, 'retry', 1),
                  action('write', role, 'retry', 2)])
        if ttl_phase == 'pending' and role == conflict_role(family, n):
            e.append(action('wait', role, 'retry'))
        e.append(action('close', role, 'retry'))
    if family == 'fresh_chain':
        e.extend([action('open', 'A'), action('write', 'A', chunk=1),
                  action('open', 'B'), action('write', 'B', chunk=1), action('write', 'A', chunk=2),
                  {'kind': 'parallel', 'actions': [action('write', 'B', chunk=2), action('close', 'A')]},
                  action('open', 'C'), action('write', 'C', chunk=1)])
        if n == 4:
            e.extend([action('open', 'D'), action('write', 'D', chunk=1)])
        e.append(action('close', 'B'))
        e.extend([action('write', 'C', chunk=2), action('close', 'C')])
        if n == 4:
            e.extend([action('write', 'D', chunk=2), action('close', 'D')])
    elif family == 'preopen_reverse_retry':
        for role in roles:
            e.extend([action('open', role), action('write', role, chunk=1)])
        e.append(action('write', 'A', chunk=2))
        e.append({'kind': 'parallel', 'actions': [action('write', 'B', chunk=2), action('close', 'A')]})
        for role in roles[1:]:
            if role != 'B':
                e.append(action('write', role, chunk=2))
            e.append(action('close', role))
    else:
        raise ValueError(family)
    if arm != 'no_retry':
        for role in retry_roles(family, n):
            full_retry(role)
    return e


def initial_payload(latest: str, role: str) -> str:
    return latest + f'\ndef initial_{role}(x):\n    return x + 1\n'


def retry_payload(latest: str, role: str, family: str, n: int, arm: str) -> str:
    value = latest + f'\ndef retry_{role}(x):\n    return x + 2\n'
    if arm in {'control_conflict', 'no_ast'} and role == conflict_role(family, n):
        value = value.replace('def _helper(x):', 'def _helper(x, y):')
    return value


def simulate(family: str, n: int, arm: str, ttl_phase: str, _control: dict | None = None) -> dict:
    if arm != 'control' and _control is None:
        reference_arm = 'control_conflict' if arm == 'no_ast' else 'control'
        _control = simulate(family, n, reference_arm, ttl_phase)
    current = BASE
    opened: dict[tuple[str, str], dict] = {}
    closes: list[dict] = []
    traces: list[tuple[str, str]] = []
    close_index = 0
    for event in make_events(family, n, arm, ttl_phase):
        actions = event['actions'] if event['kind'] == 'parallel' else [event]
        for a in actions:
            key = (a['role'], a['phase'])
            if a['kind'] == 'open':
                payload = (initial_payload(current, a['role']) if a['phase'] == 'initial'
                           else retry_payload(current, a['role'], family, n, arm))
                opened[key] = {'base': current, 'payload': payload}
            elif a['kind'] == 'close':
                attempt = opened[key]
                before = current
                stale = arm != 'no_occ' and attempt['base'] != current
                denied = (arm == 'control_conflict' and ttl_phase != 'late' and
                          a['phase'] == 'retry' and a['role'] == conflict_role(family, n))
                if stale:
                    outcome, errno = 'stale_occ_backpressure', 11
                elif denied:
                    outcome, errno = 'true_refusal', 13
                else:
                    outcome, errno = 'correct_admission', None
                    current = attempt['payload']
                expired_conflict_open = (ttl_phase == 'late' and a['phase'] == 'retry' and
                                         a['role'] == conflict_role(family, n))
                if not stale and arm != 'no_ast' and not expired_conflict_open:
                    traces.append((shab(before), shab(attempt['payload'])))
                normal = outcome
                if _control is not None:
                    normal = next(c['outcome'] for c in _control['closes'] if c['role'] == a['role'] and c['phase'] == a['phase'])
                closes.append({'close_index': close_index, 'role': a['role'], 'phase': a['phase'],
                               'base_sha256': shab(attempt['base']), 'payload_sha256': shab(attempt['payload']),
                               'outcome': outcome, 'errno': errno, 'after': current,
                               'normal_policy_outcome': normal})
                close_index += 1
    skipped = []
    if arm == 'no_retry':
        skipped = [{'role': c['role'], 'phase': c['phase']} for c in _control['closes']
                   if c['phase'] == 'initial' and c['outcome'] == 'stale_occ_backpressure']
    return {'family': family, 'n_writers': n, 'arm': arm, 'ttl_phase': ttl_phase,
            'events': make_events(family, n, arm, ttl_phase),
            'opened': {f'{r}:{p}': v for (r, p), v in opened.items()}, 'closes': closes,
            'trace_pairs': traces, 'final': current, 'conflict_role': conflict_role(family, n),
            'skipped_recovery': skipped}


def build_plan(operations: tuple[str, ...], families: tuple[str, ...], ns: tuple[int, ...], blocks: int,
               aliases: tuple[str, ...], ttl_phases: tuple[str, ...], arms: tuple[str, ...]) -> list[dict]:
    plan = [{'family': family, 'n_writers': n, 'arm': arm, 'operation': operation, 'block': block,
             'alias_mode': alias, 'ttl_phase': ttl_phase}
            for family in families for n in ns for arm in arms for operation in operations
            for alias in aliases for ttl_phase in ttl_phases for block in range(blocks)]
    random.Random(SEED).shuffle(plan)
    return plan


def expected_partitions(plan: list[dict]):
    records, attempts, physical, normal = Counter(), Counter(), Counter(), Counter()
    for p in plan:
        expected = simulate(p['family'], p['n_writers'], p['arm'], p['ttl_phase'])
        dimensions = [p['arm'], f"n{p['n_writers']}", p['family'], p['operation'],
                      p['alias_mode'], p['ttl_phase']]
        for key in dimensions + ['total']:
            records[key] += 1
        for key in dimensions + ['total']:
            attempts[key] += len(expected['closes'])
        for c in expected['closes']:
            physical[c['outcome']] += 1
            if p['arm'] == 'no_ast' and c['normal_policy_outcome'] == 'true_refusal':
                normal['missed_AST_refusal'] += 1
        normal['explicit_recovery_skipped_not_an_attempt'] += len(expected['skipped_recovery'])
    return records, attempts, physical, normal


def make_prereg(operations: tuple[str, ...], families: tuple[str, ...], ns: tuple[int, ...], blocks: int,
                aliases: tuple[str, ...], ttl_phases: tuple[str, ...], arms: tuple[str, ...],
                ttl_seconds: int, development: bool) -> dict:
    plan = build_plan(operations, families, ns, blocks, aliases, ttl_phases, arms)
    records, attempts, physical, normal = expected_partitions(plan)
    return {
        'schema': 'lease-nonopen-overlap-ttl-alias-preregistration-v1', 'version': '0.41',
        'development': development, 'seed': SEED, 'operations': list(operations), 'families': list(families),
        'n_values': list(ns), 'blocks': blocks, 'arms': list(arms), 'aliases': list(aliases),
        'ttl_phases': list(ttl_phases), 'ttl_seconds': ttl_seconds,
        'plan_sha256': shab(json.dumps(plan, sort_keys=True)),
        'expected_records': dict(records), 'expected_writer_attempts': dict(attempts),
        'expected_physical_outcomes': dict(physical), 'expected_normal_policy_analysis': dict(normal),
        'semantics': {
            'early': 'the designated retry opens, writes and closes before lease expiry; the conflict is refused',
            'pending': 'the designated retry opens and finishes both chunks before expiry, then waits and closes at/after expiry; open-time lease capture still refuses',
            'late': 'the designated retry waits before open and opens at/after expiry; it is unleased and commits without an AST trace',
            'symlink': 'every writer opens its own symbolic link to the canonical target; inode identity and final target bytes are checked',
            'no_ast': 'OCC remains; the conflicting retry bypasses AST before client tracing; normal-policy misses exclude late expired-lease admissions',
            'parallel': 'one close and one peer final chunk are dispatched concurrently; measured clock intersection remains descriptive'
        },
        'frozen_inputs': {
            'v40_raw_sha256': '9b2410df25b1314e02743bfbfb108492b9fc686ac8403ab14c4ad122b7633888',
            'v37_raw_sha256': '6737a23f81b9f35261156295e0404adf4f9e2df0f6d71af26ad2e32fb9f23ac8',
            'v36_raw_sha256': '794cdb8692836eb9202246236ad5ed4610eb97fb629827c90a6b5f4e9186dd16',
            'no_ast_so': str(NO_AST_SO)},
        'excluded_development': ['results/lease_nonopen_overlap_ttl_alias_dev_01'],
        'not_claimed': ['new baseline TTL or hard-link coverage', 'arbitrary schedules', 'general starvation freedom',
                        'real LLM agent effectiveness', 'performance or instruction-level simultaneity'],
        'promoted': False, 'real_agent': REAL_AGENT,
    }


WRITER = r'''
import ctypes, errno, hashlib, json, os, sys, time
from pathlib import Path
operation, target, control, role, scenario, conflict_role = sys.argv[1:7]
alias_mode, expires = sys.argv[7], int(sys.argv[8])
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
def wait_file(path, timeout=45.0):
    deadline = time.monotonic() + timeout
    while not Path(path).exists():
        if time.monotonic() > deadline: raise TimeoutError('command: ' + str(path))
        time.sleep(0.001)
def put_json(path, value):
    path = Path(path)
    temporary = path.with_name(path.name + f'.tmp-{os.getpid()}')
    temporary.write_text(json.dumps(value))
    os.replace(temporary, path)
def make_payload(latest, phase):
    marker = 'initial' if phase == 'initial' else 'retry'
    add = 1 if phase == 'initial' else 2
    value = latest + f'\ndef {marker}_{role}(x):\n    return x + {add}\n'
    if phase == 'retry' and scenario == 'conflict' and role == conflict_role:
        value = value.replace('def _helper(x):', 'def _helper(x, y):')
    return value
attempts = {}
result = {'mode': 'overlap_ttl_alias', 'role': role, 'pid': os.getpid(), 'attempts': attempts,
          'writer_exception': None, 'final_sha256_observed': None, 'ttl_waits': [],
          'alias_path': None, 'alias_created': False}
open_target = target
if alias_mode == 'symlink':
    alias = Path(target + f'.{role}.symlink')
    os.symlink(target, alias)
    open_target = str(alias)
    result['alias_path'] = open_target
    result['alias_created'] = True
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
        a['_fd'] = os.open(open_target, os.O_WRONLY | os.O_TRUNC | os.O_CLOEXEC)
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
    a['write_complete'] = a['bytes_reported'] == a['payload_bytes'] and a['write_errno'] is None and len(a['chunks']) == 2
def command_close(phase):
    a = attempts[phase]
    if a.get('_fd') is None: return
    a['close_started_epoch'] = time.time()
    try:
        os.close(a['_fd'])
    except OSError as exc:
        a['close_errno'] = exc.errno
    a['close_finished_epoch'] = time.time()
    a['_fd'] = None
def public_attempt(a):
    return {k: v for k, v in a.items() if not k.startswith('_')}
seq = 0
try:
    while True:
        path = control / f'cmd-{role}-{seq:03d}.json'
        wait_file(path)
        cmd = json.loads(path.read_text())
        kind, phase = cmd['kind'], cmd.get('phase', 'initial')
        if kind == 'open': command_open(phase)
        elif kind == 'write': command_write(phase, cmd['chunk'])
        elif kind == 'close': command_close(phase)
        elif kind == 'wait':
            started = time.time()
            if expires > started: time.sleep(expires - started)
            result['ttl_waits'].append({'phase': phase, 'started_epoch': started,
                                        'finished_epoch': time.time(), 'expires': expires})
        elif kind == 'skip_retry': result.setdefault('skipped_recovery', []).append(phase)
        elif kind == 'finish':
            result['final_sha256_observed'] = sha(Path(target).read_bytes())
            put_json(control / f'ack-{role}-{seq:03d}.json', {'seq': seq, 'kind': kind, 'ok': True})
            break
        else: raise ValueError(kind)
        ack = {'seq': seq, 'kind': kind, 'phase': phase, 'ok': True,
               'ack_epoch': time.time(), 'attempt': public_attempt(attempts[phase]) if phase in attempts else None}
        put_json(control / f'ack-{role}-{seq:03d}.json', ack)
        seq += 1
except Exception as exc:
    result['writer_exception'] = type(exc).__name__ + ': ' + str(exc)
result['attempts'] = {phase: public_attempt(a) for phase, a in attempts.items()}
print(json.dumps(result))
'''


def run_record(work: Path, family: str, n: int, arm: str, operation: str, gate: Path, block: int,
               alias_mode: str, ttl_phase: str, ttl_seconds: int):
    work.mkdir(parents=True)
    target = work / 'target.py'
    target.write_text(BASE, encoding='utf-8')
    (work / 'base.py').write_text(BASE, encoding='utf-8')
    control = work / 'control'
    control.mkdir()
    expected = simulate(family, n, arm, ttl_phase)
    now = int(time.time())
    expires = now + (900 if ttl_phase == 'early' else ttl_seconds)
    leases = work / 'leases.tsv'
    base.write_lease_rows(leases, [(target, 'api-owner', expires, 'api'),
                                   (target, 'helper-owner', expires, '_helper')],
                          f'{SEED}:{family}:{n}:{arm}:{operation}:{alias_mode}:{ttl_phase}:{block}')
    lease_before = sha(leases)
    roles = 'ABCD'[:n]
    scenario = 'conflict' if arm in {'control_conflict', 'no_ast'} else 'compatible'
    envs = {role: base.gate_env(work, gate, f'writer-{role}', None, False,
                                f'trace-{role}.jsonl', f'rejects-{role}', f'audit-{role}.log') for role in roles}
    command = [sys.executable, '-c', WRITER, operation, str(target), str(control)]
    started = time.perf_counter_ns()
    processes = {role: subprocess.Popen(command + [role, scenario, expected['conflict_role'], alias_mode, str(expires)],
                                        cwd=work, env=envs[role], stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, text=True) for role in roles}
    seqs = Counter()
    reports: dict[str, dict] = {role: {} for role in roles}
    live: dict[tuple[str, str], str] = {}
    event_log: list[dict] = []
    close_windows: list[dict] = []
    parallel_dispatches: list[dict] = []
    post_commit_opens: list[dict] = []
    commit_count = 0
    timed_out = False
    dispatch_error = None

    def send(a: dict):
        role = a['role']
        seq = seqs[role]
        seqs[role] += 1
        cmd = dict(a, seq=seq)
        write_json_atomic(control / f'cmd-{role}-{seq:03d}.json', cmd)
        return role, seq, a

    def await_ack(handle, timeout=45):
        role, seq, a = handle
        path = control / f'ack-{role}-{seq:03d}.json'
        deadline = time.monotonic() + timeout
        while not path.exists():
            if time.monotonic() > deadline:
                raise TimeoutError(str(path))
            if processes[role].poll() is not None and not path.exists():
                raise RuntimeError(f'writer {role} exited before {path.name}')
            time.sleep(0.001)
        ack = json.loads(path.read_text(encoding='utf-8'))
        phase = a.get('phase', 'initial')
        if ack.get('attempt') is not None:
            reports[role][phase] = ack['attempt']
        return ack

    try:
        for event_index, event in enumerate(expected['events']):
            actions = event['actions'] if event['kind'] == 'parallel' else [event]
            close_actions = [a for a in actions if a['kind'] == 'close']
            for c in close_actions:
                peers = [{'role': r, 'phase': p} for (r, p), state in live.items()
                         if state == 'partial' and r != c['role']]
                close_windows.append({'event_index': event_index, 'close_role': c['role'],
                                      'close_phase': c['phase'], 'partial_peers': peers,
                                      'parallel': event['kind'] == 'parallel'})
            if event['kind'] == 'parallel':
                parallel_dispatches.append({'event_index': event_index,
                                            'actions': [{k: v for k, v in a.items() if k != 'seq'} for a in actions]})
            handles = [send(a) for a in actions]
            acks = [await_ack(h) for h in handles]
            event_log.append({'event_index': event_index, 'kind': event['kind'], 'actions': actions,
                              'ack_epochs': {f"{h[0]}:{h[1]}": a['ack_epoch'] for h, a in zip(handles, acks)}})
            for a, ack in zip(actions, acks):
                role, phase = a['role'], a.get('phase', 'initial')
                key = (role, phase)
                if a['kind'] == 'open':
                    live[key] = 'opened'
                    if commit_count:
                        post_commit_opens.append({'event_index': event_index, 'role': role, 'phase': phase,
                                                  'commit_count_before_open': commit_count})
                elif a['kind'] == 'write':
                    live[key] = 'partial' if a['chunk'] == 1 else 'written'
                elif a['kind'] == 'close':
                    report = reports[role][phase]
                    if report.get('close_errno') is None:
                        commit_count += 1
                    snapshot = control / f"stage-{len([x for x in event_log for y in x['actions'] if y['kind'] == 'close'])-1:02d}-{role}-{phase}.py"
                    snapshot.write_bytes(target.read_bytes())
                    live[key] = 'closed'
        if arm == 'no_retry':
            for skipped in expected['skipped_recovery']:
                role = skipped['role']
                # A receive-only command records the deliberate skip without a close attempt.
                seq = seqs[role]
                seqs[role] += 1
                write_json_atomic(control / f'cmd-{role}-{seq:03d}.json', {'kind': 'skip_retry', 'phase': 'retry', 'seq': seq})
                deadline = time.monotonic() + 45
                ack_path = control / f'ack-{role}-{seq:03d}.json'
                while not ack_path.exists() and time.monotonic() < deadline:
                    time.sleep(0.001)
                if not ack_path.exists():
                    raise TimeoutError(str(ack_path))
        finish_handles = [send({'kind': 'finish', 'role': role, 'phase': 'initial'}) for role in roles]
        for h in finish_handles:
            await_ack(h)
        outputs = {role: processes[role].communicate(timeout=20) for role in roles}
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
        (work / f'writer-{role}-report.json').write_text(json.dumps(final_reports[role], indent=2), encoding='utf-8')
    final_bytes = target.read_bytes() if target.exists() else None
    if final_bytes is not None:
        (work / 'final-target.py').write_bytes(final_bytes)
    (work / 'schedule-events.json').write_text(json.dumps(event_log, indent=2), encoding='utf-8')

    attempts, open_ok, write_ok, stages_ok = [], True, True, True
    for c in expected['closes']:
        role, phase = c['role'], c['phase']
        report = reports.get(role, {}).get(phase, {})
        errno_observed = report.get('close_errno')
        passed = errno_observed == c['errno']
        outcome = c['outcome'] if passed else ('other_error' if errno_observed not in (None, 11, 13) else
                 'missed_stale_occ' if c['outcome'] == 'stale_occ_backpressure' and errno_observed is None else
                 'missed_refusal' if c['outcome'] == 'true_refusal' and errno_observed is None else 'false_refusal')
        attempts.append({'role': role, 'phase': phase, 'close_index': c['close_index'],
                         'expected_outcome': c['outcome'], 'outcome': outcome,
                         'normal_policy_outcome': c['normal_policy_outcome'],
                         'payload_sha256': c['payload_sha256'], 'report': report})
        expected_open = expected['opened'][f'{role}:{phase}']
        open_ok = open_ok and report.get('base_sha256') == shab(expected_open['base']) and report.get('payload_sha256') == shab(expected_open['payload'])
        write_ok = write_ok and report.get('write_complete') is True and report.get('bytes_reported') == len(expected_open['payload'].encode()) and len(report.get('chunks', [])) == 2
        stage = control / f"stage-{c['close_index']:02d}-{role}-{phase}.py"
        stages_ok = stages_ok and stage.is_file() and stage.read_bytes() == c['after'].encode()
    observed_close_order = [(a['role'], a.get('phase', 'initial')) for e in event_log for a in e['actions'] if a['kind'] == 'close']
    expected_close_order = [(c['role'], c['phase']) for c in expected['closes']]
    order_ok = observed_close_order == expected_close_order and len(attempts) == len(expected['closes'])
    attempts_ok = all(a['outcome'] == a['expected_outcome'] for a in attempts)
    traces = {role: base.jsonl(work / f'trace-{role}.jsonl') for role in roles}
    observed_pairs = Counter((row.get('old_sha256'), row.get('new_sha256')) for rows in traces.values() for row in rows)
    expected_pairs = Counter(expected['trace_pairs'])
    trace_ok = observed_pairs == expected_pairs
    reject_rows, reject_errors = base.rejects(work)
    expected_reject_pid = Counter()
    for c in expected['closes']:
        if c['errno'] == 11:
            expected_reject_pid[('EAGAIN', 'close-stale-base', processes[c['role']].pid)] += 1
        elif c['errno'] == 13:
            expected_reject_pid[('EACCES', 'close-symbol', processes[c['role']].pid)] += 1
    observed_reject_pid = Counter((r.get('errno'), r.get('syscall'), r.get('pid')) for r in reject_rows)
    reject_ok = observed_reject_pid == expected_reject_pid and not reject_errors
    skipped_ok = True
    if arm == 'no_retry':
        skipped_ok = all(final_reports[c['role']].get('skipped_recovery') == ['retry'] for c in expected['skipped_recovery'])
    final_ok = final_bytes == expected['final'].encode()
    required_windows = [w for w in close_windows if w['partial_peers']]
    overlap_ok = bool(required_windows) and bool(parallel_dispatches)
    if family == 'fresh_chain':
        overlap_ok = overlap_ok and bool(post_commit_opens)
    else:
        overlap_ok = overlap_ok and all(v['base'] == BASE for k, v in expected['opened'].items() if k.endswith(':initial'))
    actual_intervals = []
    for dispatch in parallel_dispatches:
        close_action = next(a for a in dispatch['actions'] if a['kind'] == 'close')
        write_action = next(a for a in dispatch['actions'] if a['kind'] == 'write')
        cr = reports.get(close_action['role'], {}).get(close_action.get('phase', 'initial'), {})
        wr = reports.get(write_action['role'], {}).get(write_action.get('phase', 'initial'), {})
        chunk = next((c for c in wr.get('chunks', []) if c['index'] == write_action['chunk']), {})
        values = (cr.get('close_started_epoch'), cr.get('close_finished_epoch'), chunk.get('started_epoch'), chunk.get('finished_epoch'))
        intersect = None
        if all(v is not None for v in values):
            intersect = max(values[0], values[2]) <= min(values[1], values[3])
        actual_intervals.append({'close_role': close_action['role'], 'write_role': write_action['role'],
                                 'clock_interval_intersection': intersect, 'descriptive_only': True})
    alias_evidence = []
    for role in roles:
        alias = Path(str(target) + f'.{role}.symlink')
        if alias_mode == 'symlink':
            ok = (alias.is_symlink() and alias.exists() and os.path.samefile(alias, target) and
                  final_reports[role].get('alias_path') == str(alias) and final_reports[role].get('alias_created') is True)
        else:
            ok = not alias.is_symlink() and final_reports[role].get('alias_path') is None
        alias_evidence.append({'role': role, 'path': str(alias) if alias_mode == 'symlink' else None,
                               'is_symlink': alias.is_symlink(), 'same_target_inode': os.path.samefile(alias, target) if alias.is_symlink() else None,
                               'ok': ok})
    alias_ok = all(x['ok'] for x in alias_evidence)
    conflict = reports.get(expected['conflict_role'], {}).get('retry', {})
    waits = final_reports.get(expected['conflict_role'], {}).get('ttl_waits', [])
    if ttl_phase == 'early':
        ttl_ok = (not waits and conflict.get('close_started_epoch') is not None and
                  conflict['close_started_epoch'] < expires)
    elif ttl_phase == 'pending':
        ttl_ok = (len(waits) == 1 and waits[0]['started_epoch'] < expires <= waits[0]['finished_epoch'] and
                  conflict.get('open_epoch', expires) < expires and
                  all(c.get('finished_epoch', expires) < expires for c in conflict.get('chunks', [])) and
                  conflict.get('close_started_epoch', 0) >= expires)
    else:
        ttl_ok = (len(waits) == 1 and waits[0]['finished_epoch'] >= expires and
                  conflict.get('open_epoch', 0) >= expires)
    infrastructure = bool(timed_out or any(p.returncode != 0 for p in processes.values()) or
                          any('parse_error' in r or r.get('writer_exception') for r in final_reports.values()) or
                          reject_errors or final_bytes is None)
    semantic_ok = all((open_ok, write_ok, stages_ok, order_ok, attempts_ok, trace_ok, reject_ok,
                       skipped_ok, final_ok, overlap_ok, alias_ok, ttl_ok))
    record = {
        'matrix': 'overlap_ttl_alias', 'family': family, 'arm': arm, 'ablation': arm,
        'operation': operation, 'n_writers': n, 'block': block, 'alias_mode': alias_mode,
        'ttl_phase': ttl_phase, 'expires': expires, 'ttl_waits': waits,
        'alias_evidence': alias_evidence, 'alias_semantics_ok': alias_ok, 'ttl_timing_ok': ttl_ok,
        'work': str(work),
        'write_target_path': str(target), 'final_path': str(work / 'final-target.py') if final_bytes is not None else None,
        'final_sha256': shab(final_bytes) if final_bytes is not None else None,
        'expected_final_sha256': shab(expected['final']), 'attempts': attempts, 'writer_attempts': len(attempts),
        'wall_ms': wall_ms, 'writer_reports': final_reports, 'attempt_reports_at_close': reports,
        'process_returncodes': {r: processes[r].returncode for r in roles},
        'writer_pids': {r: processes[r].pid for r in roles}, 'timeout': timed_out, 'dispatch_error': dispatch_error,
        'schedule_events': event_log, 'close_windows': close_windows, 'required_partial_windows': required_windows,
        'parallel_dispatches': parallel_dispatches, 'actual_interval_intersections': actual_intervals,
        'post_commit_opens': post_commit_opens, 'overlap_semantics_ok': overlap_ok,
        'open_semantics_ok': open_ok, 'write_semantics_ok': write_ok, 'stage_semantics_ok': stages_ok,
        'close_order_ok': order_ok, 'attempt_semantics_ok': attempts_ok, 'skipped_recovery_ok': skipped_ok,
        'trace_rows': traces, 'observed_trace_pairs': sorted(observed_pairs), 'expected_trace_pairs': sorted(expected_pairs),
        'trace_semantics_ok': trace_ok, 'ast_observation_channel': 'ablation_disabled_before_client_trace' if arm == 'no_ast' else 'client-symbol-diff-trace',
        'reject_records_parsed': reject_rows, 'reject_parse_errors': reject_errors, 'reject_semantics_ok': reject_ok,
        'expected_reject_pid': sorted(expected_reject_pid), 'ordering_ok': final_ok, 'ablation_ok': semantic_ok,
        'expected_skipped_recovery': expected['skipped_recovery'], 'lease_sha256_before': lease_before,
        'lease_sha256_after': sha(leases), 'lease_table_unchanged': lease_before == sha(leases),
        'residual_gate_files': base.residuals(work), 'gate_path': str(gate), 'gate_sha256': sha(gate),
        'socket_path': None, 'server_events_path': None, 'server_verdicts': [],
        'infrastructure_error': infrastructure, 'evidence_tier': 'mechanism_real_ld_preload'
    }
    record['outcome_ok'] = semantic_ok and not infrastructure and record['lease_table_unchanged'] and not record['residual_gate_files']
    record['artifacts'] = base.artifact_inventory(work)
    return record


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', required=True)
    parser.add_argument('--operations', default=','.join(OPERATIONS))
    parser.add_argument('--families', default=','.join(FAMILIES))
    parser.add_argument('--n-values', default='3')
    parser.add_argument('--blocks', type=int, default=1)
    parser.add_argument('--aliases', default=','.join(ALIASES))
    parser.add_argument('--ttl-phases', default=','.join(TTL_PHASES))
    parser.add_argument('--arms', default=','.join(ARMS))
    parser.add_argument('--ttl-seconds', type=int, default=6)
    parser.add_argument('--seed', type=int, default=SEED)
    parser.add_argument('--init-prereg', action='store_true')
    parser.add_argument('--development', action='store_true')
    args = parser.parse_args()
    if args.seed != SEED or args.ttl_seconds < 2:
        raise ValueError('fixed seed or TTL mismatch')
    operations = tuple(args.operations.split(','))
    families = tuple(args.families.split(','))
    ns = tuple(int(x) for x in args.n_values.split(','))
    aliases = tuple(args.aliases.split(','))
    ttl_phases = tuple(args.ttl_phases.split(','))
    arms = tuple(args.arms.split(','))
    if (not operations or any(x not in OPERATIONS for x in operations) or
        any(x not in FAMILIES for x in families) or ns != (3,) or
        not aliases or any(x not in ALIASES for x in aliases) or
        not ttl_phases or any(x not in TTL_PHASES for x in ttl_phases) or
        not arms or any(x not in ARMS for x in arms) or args.blocks != 1):
        raise ValueError('unsupported v0.41 matrix')
    out = Path(args.out).resolve()
    if args.init_prereg:
        out.mkdir(parents=True, exist_ok=True)
        prereg = make_prereg(operations, families, ns, args.blocks, aliases, ttl_phases, arms,
                             args.ttl_seconds, args.development)
        (out / 'PREREGISTRATION.json').write_text(json.dumps(prereg, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(json.dumps({'preregistration': str(out / 'PREREGISTRATION.json'), 'records': prereg['expected_records'],
                          'attempts': prereg['expected_writer_attempts'], 'physical': prereg['expected_physical_outcomes'],
                          'normal_policy': prereg['expected_normal_policy_analysis']}, ensure_ascii=False, indent=2))
        return 0
    allowed = {'PREREGISTRATION.json', 'driver_snapshot.py'}
    existing = {p.name for p in out.iterdir()} if out.exists() else set()
    if existing - allowed:
        raise FileExistsError(f'refusing non-empty output: {sorted(existing - allowed)}')
    out.mkdir(parents=True, exist_ok=True)
    if Path(__file__).resolve() != out / 'driver_snapshot.py':
        shutil.copy2(__file__, out / 'driver_snapshot.py')
    prereg = json.loads((out / 'PREREGISTRATION.json').read_text(encoding='utf-8'))
    plan = build_plan(operations, families, ns, args.blocks, aliases, ttl_phases, arms)
    records_expected, attempts_expected, physical_expected, normal_expected = expected_partitions(plan)
    require_prereg = (prereg['seed'] == SEED and prereg['operations'] == list(operations) and
                      prereg['families'] == list(families) and prereg['n_values'] == list(ns) and
                      prereg['blocks'] == args.blocks and prereg['arms'] == list(arms) and
                      prereg['aliases'] == list(aliases) and prereg['ttl_phases'] == list(ttl_phases) and
                      prereg['ttl_seconds'] == args.ttl_seconds and
                      prereg['plan_sha256'] == shab(json.dumps(plan, sort_keys=True)) and
                      prereg['expected_records'] == dict(records_expected) and
                      prereg['expected_writer_attempts'] == dict(attempts_expected) and
                      prereg['expected_physical_outcomes'] == dict(physical_expected) and
                      prereg['expected_normal_policy_analysis'] == dict(normal_expected))
    if not require_prereg:
        raise ValueError('preregistration matrix mismatch')
    frozen_paths = [base.overflow.MOA1_C, base.overflow.MOA1_SO, NO_AST_SO,
                    ABL / 'ablation_build/no_ast/no_ast.c']
    frozen_before = {str(p): sha(p) for p in frozen_paths}
    records = []
    raw_path = out / 'runs.jsonl'
    with raw_path.open('w', encoding='utf-8') as raw:
        for p in plan:
            gate = NO_AST_SO if p['arm'] == 'no_ast' else base.overflow.MOA1_SO
            work = (out / p['family'] / p['arm'] / p['operation'] / p['alias_mode'] /
                    p['ttl_phase'] / f"b{p['block']:02d}")
            record = run_record(work, p['family'], p['n_writers'], p['arm'], p['operation'], gate,
                                p['block'], p['alias_mode'], p['ttl_phase'], args.ttl_seconds)
            record['run_id'] = (f"{p['family']}-{p['arm']}-{p['operation']}-{p['alias_mode']}-"
                                f"{p['ttl_phase']}-b{p['block']:02d}")
            record['raw_index'] = len(records)
            records.append(record)
            raw.write(json.dumps(record, ensure_ascii=False) + '\n')
            raw.flush()
    frozen_after = {str(p): sha(p) for p in frozen_paths}
    checks = []
    for r in records:
        rid = r['run_id']
        base.check(checks, f'raw.{rid}.semantic', r['ablation_ok'], {
            'open': r['open_semantics_ok'], 'write': r['write_semantics_ok'], 'stages': r['stage_semantics_ok'],
            'order': r['close_order_ok'], 'traces': r['trace_semantics_ok'], 'rejects': r['reject_semantics_ok'],
            'attempts': r['attempt_semantics_ok'], 'overlap': r['overlap_semantics_ok'],
            'alias': r['alias_semantics_ok'], 'ttl': r['ttl_timing_ok'], 'final': r['ordering_ok']}, 'all true')
        base.check(checks, f'raw.{rid}.lease', r['lease_table_unchanged'], r['lease_table_unchanged'], True)
        base.check(checks, f'raw.{rid}.residual', not r['residual_gate_files'], r['residual_gate_files'], [])
        base.check(checks, f'raw.{rid}.infrastructure', not r['infrastructure_error'], {'error': r['infrastructure_error'], 'dispatch': r['dispatch_error']}, False)
        base.check(checks, f'raw.{rid}.returncodes', all(x == 0 for x in r['process_returncodes'].values()), r['process_returncodes'], 'all zero')
    actual_records, actual_attempts, actual_physical, actual_normal = expected_partitions([
        {'family': r['family'], 'n_writers': r['n_writers'], 'arm': r['arm'], 'operation': r['operation'],
         'alias_mode': r['alias_mode'], 'ttl_phase': r['ttl_phase']} for r in records])
    observed_physical = Counter(a['outcome'] for r in records for a in r['attempts'])
    base.check(checks, 'global.record_partition', dict(actual_records) == prereg['expected_records'], dict(actual_records), prereg['expected_records'])
    base.check(checks, 'global.attempt_partition', dict(actual_attempts) == prereg['expected_writer_attempts'], dict(actual_attempts), prereg['expected_writer_attempts'])
    base.check(checks, 'global.physical_partition', dict(observed_physical) == prereg['expected_physical_outcomes'], dict(observed_physical), prereg['expected_physical_outcomes'])
    base.check(checks, 'global.frozen_unchanged', frozen_before == frozen_after, {'before': frozen_before, 'after': frozen_after}, 'identical')
    base.check(checks, 'global.parallel_dispatch_every_record', all(r['parallel_dispatches'] for r in records), 'all records', True)
    base.check(checks, 'global.partial_window_every_record', all(r['required_partial_windows'] for r in records), 'all records', True)
    base.check(checks, 'global.alias_every_record', all(r['alias_semantics_ok'] for r in records), 'all records', True)
    base.check(checks, 'global.ttl_every_record', all(r['ttl_timing_ok'] for r in records), 'all records', True)
    base.check(checks, 'global.fresh_postcommit_open', all(r['post_commit_opens'] for r in records if r['family'] == 'fresh_chain'), 'all fresh_chain records', True)
    base.check(checks, 'global.real_agent_null', all(v is None for k, v in REAL_AGENT.items() if k != 'execution_ready') and REAL_AGENT['execution_ready'] is False, REAL_AGENT, 'all null/false')
    validation = {
        'schema': 'lease-nonopen-overlap-ttl-alias-validation-v1', 'status': 'passed' if all(c['passed'] for c in checks) else 'failed',
        'development': prereg['development'], 'seed': SEED, 'operations': list(operations), 'families': list(families),
        'n_values': list(ns), 'blocks': args.blocks, 'arms': list(arms), 'aliases': list(aliases),
        'ttl_phases': list(ttl_phases), 'ttl_seconds': args.ttl_seconds,
        'raw_runs': len(records), 'writer_attempts': sum(r['writer_attempts'] for r in records),
        'record_partition': dict(actual_records), 'attempt_partition': dict(actual_attempts), 'physical_outcomes': dict(observed_physical),
        'normal_policy_analysis_expected': dict(actual_normal), 'raw_runs_path': str(raw_path), 'raw_runs_sha256': sha(raw_path),
        'checks': checks, 'checks_passed': sum(c['passed'] for c in checks), 'checks_total': len(checks),
        'parallel_dispatch_records': sum(bool(r['parallel_dispatches']) for r in records),
        'partial_window_records': sum(bool(r['required_partial_windows']) for r in records),
        'postcommit_open_records': sum(bool(r['post_commit_opens']) for r in records),
        'symlink_records': sum(r['alias_mode'] == 'symlink' for r in records),
        'pending_cross_expiry_records': sum(r['ttl_phase'] == 'pending' and r['ttl_timing_ok'] for r in records),
        'late_open_records': sum(r['ttl_phase'] == 'late' and r['ttl_timing_ok'] for r in records),
        'actual_clock_intersection_records': sum(any(x['clock_interval_intersection'] for x in r['actual_interval_intersections']) for r in records),
        'clock_intersection_descriptive_only': True, 'frozen_before': frozen_before, 'frozen_after': frozen_after,
        'promoted': False, 'real_agent': REAL_AGENT,
        'environment': {'python': sys.version.split()[0], 'platform': platform.platform(), 'kernel': platform.release(),
                        'gcc': subprocess.run(['gcc', '--version'], text=True, capture_output=True).stdout.splitlines()[0]},
        'evidence': 'real LD_PRELOAD staggered-open chunked writes with TTL and symbolic-link aliases; no LLM agents'
    }
    (out / 'validation.json').write_text(json.dumps(validation, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': validation['status'], 'raw_runs': len(records), 'attempts': validation['writer_attempts'],
                      'checks': f"{validation['checks_passed']}/{validation['checks_total']}", 'physical': dict(observed_physical),
                      'pending': validation['pending_cross_expiry_records'], 'late': validation['late_open_records'],
                      'raw_sha256': validation['raw_runs_sha256'], 'validation_sha256': sha(out / 'validation.json')}, ensure_ascii=False, indent=2))
    return 0 if validation['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
