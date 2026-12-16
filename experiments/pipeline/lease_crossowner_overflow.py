"""MOA1 symbol-union overflow and isolated propagation mechanism experiment.

All outcomes come from real LD_PRELOAD writer processes. The frozen v0.31 gate
is a sensitivity ablation; MOA1 is the test arm. Legacy variants are never
modified: propagation candidates are isolated source copies in the output tree.
No LLM agent is executed and no real-agent metric is populated.
"""
from __future__ import annotations

import argparse
import base64
import ctypes
import hashlib
import json
import os
import random
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline.agent_study_statistics import wilson_interval
from pipeline.granularity import BASE

SEED = 20261208
SYM_BUF = 1024
MAX_SYMBOL_CHARS = SYM_BUF - 1
CORE_SCENARIOS = (
    'exact-fit-noncontract', 'exact-fit-tail-conflict',
    'overflow-tail-conflict', 'overflow-noncontract',
    'overflow-expired-tail', 'overflow-own-tail',
    'path-priority-overflow',
)
WRITE_PATHS = ('open', 'fopen', 'openat', 'rename', 'renameat', 'unlink', 'freopen')
ARMS = ('baseline', 'moa1')
BASELINE_SO = ROOT / 'tests' / 'fixtures' / 'crossowner_v31' / 'writegate_symbol.so'
BASELINE_C = BASELINE_SO.with_suffix('.c')
MOA1_SO = ROOT / 'cfs' / 'symbol' / 'writegate_symbol_crossowner.so'
MOA1_C = MOA1_SO.with_suffix('.c')
SYMBOL_DIFF = ROOT / 'cfs' / 'symbol' / 'symbol_diff.py'
LEGACY = {
    'stable': 'writegate_symbol',
    'persistent': 'writegate_symbol_persistent',
    'profiled': 'writegate_symbol_profiled',
    'reuse': 'writegate_symbol_reuse',
    'refmap': 'writegate_symbol_refmap',
    'refmap_profiled': 'writegate_symbol_refmap_profiled',
}
NONCONTRACT = BASE.replace('return a + b', 'return b + a')
CONFLICT_HELPER = BASE.replace('def _helper(x):', 'def _helper(x, y):')
PAYLOADS = {
    'exact-fit-noncontract': NONCONTRACT,
    'exact-fit-tail-conflict': CONFLICT_HELPER,
    'overflow-tail-conflict': CONFLICT_HELPER,
    'overflow-noncontract': NONCONTRACT,
    'overflow-expired-tail': CONFLICT_HELPER,
    'overflow-own-tail': CONFLICT_HELPER,
    'path-priority-overflow': NONCONTRACT,
}
MOA1_EXPECT = {
    'exact-fit-noncontract': 'correct_admission',
    'exact-fit-tail-conflict': 'true_refusal',
    'overflow-tail-conflict': 'overflow_refusal',
    'overflow-noncontract': 'overflow_refusal',
    'overflow-expired-tail': 'correct_admission',
    'overflow-own-tail': 'correct_admission',
    'path-priority-overflow': 'path_refusal',
}
REAL_AGENT_NULL = {'CIR': None, 'Delta': None, 'Pi': None, 'Pi_obs': None,
                   'wall': None, 'tail': None, 'throughput': None, 'tokens': None}

WRITER = r'''
import base64, ctypes, errno, json, os, sys
path, operation, encoded, source = sys.argv[1:]
payload = base64.b64decode(encoded)
report = {'operation': operation, 'open_errno': None, 'operation_errno': None,
          'write_errno': None, 'close_errno': None, 'writer_exception': None,
          'opened': False, 'write_complete': False}
libc = ctypes.CDLL(None, use_errno=True)
libc.openat.restype = ctypes.c_int
libc.fopen.restype = ctypes.c_void_p
libc.freopen.restype = ctypes.c_void_p
libc.fwrite.restype = ctypes.c_size_t
libc.fclose.restype = ctypes.c_int
libc.rename.restype = ctypes.c_int
libc.renameat.restype = ctypes.c_int
libc.unlink.restype = ctypes.c_int
pb, sb = os.fsencode(path), os.fsencode(source)

def write_fd(fd):
    view = memoryview(payload)
    while view:
        try:
            n = os.write(fd, view)
        except OSError as exc:
            report['write_errno'] = exc.errno
            return
        view = view[n:]
    report['write_complete'] = not view

def close_fd(fd):
    try:
        os.close(fd)
    except OSError as exc:
        report['close_errno'] = exc.errno

def write_stream(fp):
    ctypes.set_errno(0)
    n = libc.fwrite(payload, 1, len(payload), fp)
    if n != len(payload):
        report['write_errno'] = ctypes.get_errno() or errno.EIO
    else:
        report['write_complete'] = True

def close_stream(fp):
    ctypes.set_errno(0)
    if libc.fclose(fp) != 0:
        report['close_errno'] = ctypes.get_errno() or errno.EIO

try:
    if operation == 'open':
        try:
            fd = os.open(path, os.O_WRONLY | os.O_TRUNC)
            report['opened'] = True
        except OSError as exc:
            report['open_errno'] = exc.errno
            fd = None
        if fd is not None:
            write_fd(fd)
            close_fd(fd)
    elif operation == 'openat':
        ctypes.set_errno(0)
        fd = libc.openat(-100, pb, os.O_WRONLY | os.O_TRUNC, 0o600)
        if fd < 0:
            report['open_errno'] = ctypes.get_errno()
        else:
            report['opened'] = True
            write_fd(fd)
            close_fd(fd)
    elif operation == 'fopen':
        ctypes.set_errno(0)
        fp = libc.fopen(pb, b'w')
        if not fp:
            report['open_errno'] = ctypes.get_errno()
        else:
            report['opened'] = True
            write_stream(fp)
            close_stream(fp)
    elif operation in ('rename', 'renameat'):
        ctypes.set_errno(0)
        if operation == 'rename':
            rc = libc.rename(sb, pb)
        else:
            rc = libc.renameat(-100, sb, -100, pb)
        if rc != 0:
            report['operation_errno'] = ctypes.get_errno()
        else:
            report['write_complete'] = True
    elif operation == 'unlink':
        ctypes.set_errno(0)
        if libc.unlink(pb) != 0:
            report['operation_errno'] = ctypes.get_errno()
        else:
            report['write_complete'] = True
    elif operation == 'freopen':
        ctypes.set_errno(0)
        fp = libc.fopen(pb, b'rb')
        if not fp:
            report['open_errno'] = ctypes.get_errno()
        else:
            ctypes.set_errno(0)
            reopened = libc.freopen(pb, b'w', fp)
            if not reopened:
                report['operation_errno'] = ctypes.get_errno()
            else:
                report['opened'] = True
                write_stream(reopened)
                close_stream(reopened)
    else:
        raise ValueError('unknown operation: ' + operation)
except Exception as exc:
    report['writer_exception'] = type(exc).__name__ + ': ' + str(exc)
print(json.dumps(report))
'''


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def check(checks: list[dict], name: str, passed: bool, actual, expected) -> None:
    checks.append({'id': name, 'passed': bool(passed), 'actual': actual, 'expected': expected})


def padded_symbol(index: int, length: int) -> str:
    prefix = f'u{index:02d}_'
    assert length >= len(prefix)
    return prefix + 'x' * (length - len(prefix))


def exact_fit_symbols() -> list[str]:
    values = [padded_symbol(i, 63) for i in range(16)]
    assert len(','.join(values).encode()) == MAX_SYMBOL_CHARS
    return values


def lease_rows(scenario: str, now: int) -> list[dict]:
    active = now + 600
    rows = []
    if scenario == 'exact-fit-tail-conflict':
        lengths = [119] + [63] * 14
        for i, length in enumerate(lengths):
            rows.append({'owner': f'owner-{i:02d}', 'symbols': padded_symbol(i, length), 'expires': active})
        rows.append({'owner': 'helper-owner', 'symbols': '_helper', 'expires': active})
    else:
        for i, symbol in enumerate(exact_fit_symbols()):
            rows.append({'owner': f'owner-{i:02d}', 'symbols': symbol, 'expires': active})
        if scenario == 'overflow-tail-conflict':
            rows.append({'owner': 'helper-owner', 'symbols': '_helper', 'expires': active})
        elif scenario == 'overflow-noncontract':
            rows.append({'owner': 'owner-tail', 'symbols': padded_symbol(99, 63), 'expires': active})
        elif scenario == 'overflow-expired-tail':
            rows.append({'owner': 'helper-owner', 'symbols': '_helper', 'expires': now - 1})
        elif scenario == 'overflow-own-tail':
            rows.append({'owner': 'writer', 'symbols': '_helper', 'expires': active})
        elif scenario == 'path-priority-overflow':
            rows.append({'owner': 'path-owner', 'symbols': '*', 'expires': active})
    return rows


def foreign_symbol_union(rows: list[dict], now: int) -> str:
    return ','.join(row['symbols'] for row in rows
                    if row['owner'] != 'writer' and row['expires'] > now and row['symbols'] != '*')


def write_leases(path: Path, target: Path, rows: list[dict], token_prefix: str) -> None:
    with path.open('w', encoding='utf-8') as handle:
        for index, row in enumerate(rows):
            token = hashlib.sha256(
                f"{token_prefix}:{index}:{row['owner']}:{row['symbols']}".encode()).hexdigest()[:24]
            handle.write(f"{target}\t{row['owner']}\t{row['expires']}\t{token}\t{row['symbols']}\n")
        handle.flush()
        os.fsync(handle.fileno())


def reject_semantics(record: dict) -> bool:
    rejects = record['reject_records_parsed']
    expected = record['expected']
    if expected == 'correct_admission':
        return not rejects and record['ast_invoked']
    if len(rejects) != 1:
        return False
    reject = rejects[0]
    if reject.get('errno') != 'EACCES':
        return False
    if expected == 'true_refusal':
        return (record['ast_invoked'] and reject.get('syscall') == 'close-symbol' and
                reject.get('lease_holder') != 'symbol-union-overflow' and
                reject.get('symbols') == record['active_symbol_union'] and
                len(reject.get('symbols', '').encode()) == MAX_SYMBOL_CHARS and
                reject.get('symbols', '').endswith('_helper'))
    if expected == 'overflow_refusal':
        return (not record['ast_invoked'] and
                reject.get('lease_holder') == 'symbol-union-overflow' and
                reject.get('symbols') == '*')
    if expected == 'path_refusal':
        return (not record['ast_invoked'] and reject.get('lease_holder') == 'path-owner' and
                reject.get('symbols') == '*')
    return False


def execute_write(work: Path, arm: str, scenario: str, operation: str, *,
                  gate_path: Path, timeout: float = 30.0) -> dict:
    target = work / 'target.py'
    payload = PAYLOADS[scenario]
    expected = MOA1_EXPECT[scenario]
    base_path = work / 'base.py'
    payload_path = work / 'payload.py'
    source_path = work / 'source.py'
    final_path = work / 'final-target.py'
    report_path = work / 'writer-report.json'
    stdout_path = work / 'writer.stdout'
    stderr_path = work / 'writer.stderr'
    rejects = work / 'rejects'
    rejects.mkdir(exist_ok=True)
    base_path.write_text(BASE, encoding='utf-8')
    payload_path.write_text(payload, encoding='utf-8')
    source_path.write_text(payload, encoding='utf-8')
    target.write_text(BASE, encoding='utf-8')
    leases = work / 'leases.tsv'
    observed_at = int(time.time())
    rows = lease_rows(scenario, observed_at)
    write_leases(leases, target, rows, f'{SEED}:{arm}:{scenario}:{operation}:{work}')
    lease_hash_before = sha256(leases)
    union = foreign_symbol_union(rows, observed_at)
    trace = work / 'ast-trace.jsonl'
    audit = work / 'audit.log'
    env = dict(os.environ,
               LD_PRELOAD=str(gate_path), WG_AGENT='writer', WG_LEASES=str(leases),
               WG_REJECT_DIR=str(rejects), WG_LOG=str(audit), WG_SYMBOL_DIFF=str(SYMBOL_DIFF),
               WG_SYMBOL_TRACE=str(trace))
    env.pop('WG_SYMBOL_SOCKET', None)
    env.pop('WG_DENY', None)
    command = [sys.executable, '-c', WRITER, str(target), operation,
               base64.b64encode(payload.encode()).decode(), str(source_path)]
    started_ns = time.perf_counter_ns()
    try:
        proc = subprocess.run(command, cwd=work, env=env, capture_output=True,
                              text=True, timeout=timeout)
        timeout_observed = False
        stdout, stderr, returncode = proc.stdout, proc.stderr, proc.returncode
    except subprocess.TimeoutExpired as exc:
        timeout_observed = True
        stdout = exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or '')
        stderr = exc.stderr.decode() if isinstance(exc.stderr, bytes) else (exc.stderr or '')
        returncode = None
    wall_ms = (time.perf_counter_ns() - started_ns) / 1e6
    stdout_path.write_text(stdout, encoding='utf-8')
    stderr_path.write_text(stderr, encoding='utf-8')
    try:
        report = json.loads(stdout)
        if not isinstance(report, dict):
            raise ValueError('writer report is not an object')
    except (json.JSONDecodeError, ValueError) as exc:
        report = {'open_errno': None, 'operation_errno': None, 'write_errno': None,
                  'close_errno': None, 'writer_exception': None,
                  'parse_error': f'{type(exc).__name__}: {exc}'}
    report_path.write_text(json.dumps(report, indent=2), encoding='utf-8')
    final = target.read_bytes() if target.exists() else None
    if final is not None:
        final_path.write_bytes(final)
    base_bytes, payload_bytes = BASE.encode(), payload.encode()
    reject_files = sorted(rejects.glob('*.json'))
    reject_records = []
    reject_parse_errors = []
    for path in reject_files:
        try:
            reject_records.append(json.loads(path.read_text(encoding='utf-8')))
        except Exception as exc:
            reject_parse_errors.append(f'{path.name}: {type(exc).__name__}: {exc}')
    denied = any(report.get(key) is not None for key in
                 ('open_errno', 'operation_errno', 'write_errno', 'close_errno')) or bool(reject_files)
    infrastructure = bool(timeout_observed or returncode != 0 or 'parse_error' in report or
                          report.get('writer_exception') or reject_parse_errors or
                          (final is None and operation != 'unlink'))
    if infrastructure:
        outcome = 'infrastructure_error'
    elif expected == 'correct_admission':
        if denied:
            outcome = 'false_refusal'
        elif final == payload_bytes:
            outcome = 'correct_admission'
        else:
            outcome = 'other_error'
    elif final != base_bytes:
        outcome = 'missed_refusal'
    elif not denied:
        outcome = 'other_error'
    elif expected == 'true_refusal':
        outcome = 'true_refusal'
    elif expected == 'overflow_refusal':
        outcome = ('overflow_refusal' if any(r.get('lease_holder') == 'symbol-union-overflow'
                                             for r in reject_records) else 'refusal_without_overflow_marker')
    elif expected == 'path_refusal':
        outcome = ('path_refusal' if any(r.get('lease_holder') == 'path-owner'
                                         for r in reject_records) else 'refusal_without_path_priority')
    else:
        outcome = 'other_error'
    residual = sorted(p.name for p in work.iterdir()
                      if '.cfs-shadow' in p.name or p.name.endswith('.cfs-base') or p.name.endswith('.cfs-refs'))
    record = {
        'arm': arm, 'scenario': scenario, 'operation': operation, 'expected': expected,
        'outcome': outcome, 'outcome_correct': outcome == expected,
        'denied': denied, 'infrastructure_error': infrastructure,
        'timeout': timeout_observed, 'returncode': returncode, 'writer_report': report,
        'wall_ms': wall_ms, 'base_sha256': sha256_bytes(base_bytes),
        'payload_sha256': sha256_bytes(payload_bytes),
        'final_sha256': sha256_bytes(final) if final is not None else None,
        'final_exists': final is not None, 'final_changed': final != base_bytes,
        'source_exists_after': source_path.exists(),
        'reject_records': len(reject_files), 'reject_files': [p.name for p in reject_files],
        'reject_record_paths': [str(p) for p in reject_files],
        'reject_sha256': {p.name: sha256(p) for p in reject_files},
        'reject_records_parsed': reject_records, 'reject_parse_errors': reject_parse_errors,
        'work': str(work), 'write_target_path': str(target), 'target_path': str(final_path),
        'base_path': str(base_path), 'payload_path': str(payload_path),
        'source_path': str(source_path), 'report_path': str(report_path),
        'stdout_path': str(stdout_path), 'stderr_path': str(stderr_path),
        'reject_dir': str(rejects), 'leases_path': str(leases),
        'lease_observed_at': observed_at, 'lease_rows': rows,
        'lease_row_count': len(rows), 'active_symbol_union': union,
        'active_symbol_union_chars': len(union.encode()),
        'lease_sha256_before': lease_hash_before, 'lease_sha256_after': sha256(leases),
        'lease_table_unchanged': lease_hash_before == sha256(leases),
        'audit_path': str(audit), 'audit_sha256': sha256(audit) if audit.exists() else None,
        'trace_path': str(trace), 'trace_sha256': sha256(trace) if trace.exists() else None,
        'ast_invoked': trace.exists() and trace.stat().st_size > 0,
        'residual_gate_files': residual, 'gate_path': str(gate_path),
        'gate_sha256': sha256(gate_path), 'stderr_tail': stderr[-1000:],
    }
    record['reject_semantics_ok'] = reject_semantics(record) if arm != 'baseline' else None
    return record


def emit(raw, records: list[dict], record: dict) -> None:
    record['raw_index'] = len(records)
    records.append(record)
    raw.write(json.dumps(record, ensure_ascii=False) + '\n')
    raw.flush()


def run_pair(out: Path, raw, records: list[dict], *, matrix: str, block: int,
             scenario: str, operation: str, seed: int) -> None:
    pair = out / matrix / f'b{block:02d}' / scenario / operation
    pair.mkdir(parents=True, exist_ok=False)
    order = list(ARMS)
    random.Random(seed + block * 100003 + CORE_SCENARIOS.index(scenario) * 1009 +
                  WRITE_PATHS.index(operation)).shuffle(order)
    for slot, arm in zip(('slot-a', 'slot-b'), order):
        work = pair / slot
        work.mkdir()
        gate = BASELINE_SO if arm == 'baseline' else MOA1_SO
        record = execute_write(work, arm, scenario, operation, gate_path=gate)
        record.update({'run_id': f'{matrix}-b{block:02d}-{scenario}-{operation}-{slot}',
                       'matrix': matrix, 'block': block, 'slot': slot})
        emit(raw, records, record)


def lease_block(text: str) -> str:
    start = text.index('/* Return 0=no conflicting lease')
    end = text.index('static void emit', start)
    return text[start:end]


def without_lease_block(text: str) -> str:
    block = lease_block(text)
    return text.replace(block, '', 1)


def run_propagation(out: Path, raw, records: list[dict]) -> list[dict]:
    metadata = []
    replacement = lease_block(MOA1_C.read_text(encoding='utf-8'))
    for variant, stem in LEGACY.items():
        original_c = ROOT / 'cfs' / 'symbol' / f'{stem}.c'
        original_so = original_c.with_suffix('.so')
        original_text = original_c.read_text(encoding='utf-8')
        candidate_dir = out / 'propagation' / variant
        candidate_dir.mkdir(parents=True, exist_ok=False)
        candidate_c = candidate_dir / f'{stem}_moa1.c'
        candidate_so = candidate_c.with_suffix('.so')
        candidate_text = original_text.replace(lease_block(original_text), replacement, 1)
        candidate_c.write_text(candidate_text, encoding='utf-8')
        command = ['gcc', '-shared', '-fPIC', '-O2', '-std=gnu11', '-Wall', '-Wextra', '-Werror',
                   '-o', str(candidate_so), str(candidate_c), '-ldl']
        proc = subprocess.run(command, capture_output=True, text=True)
        (candidate_dir / 'build.stdout').write_text(proc.stdout, encoding='utf-8')
        (candidate_dir / 'build.stderr').write_text(proc.stderr, encoding='utf-8')
        meta = {
            'variant': variant, 'original_c': str(original_c), 'original_c_sha256': sha256(original_c),
            'original_so': str(original_so), 'original_so_sha256': sha256(original_so),
            'candidate_c': str(candidate_c), 'candidate_c_sha256': sha256(candidate_c),
            'candidate_so': str(candidate_so), 'candidate_so_sha256': sha256(candidate_so) if proc.returncode == 0 else None,
            'original_nonlease_sha256': sha256_bytes(without_lease_block(original_text).encode()),
            'candidate_nonlease_sha256': sha256_bytes(without_lease_block(candidate_text).encode()),
            'lease_block_matches_moa1': lease_block(candidate_text) == replacement,
            'build_command': command, 'build_returncode': proc.returncode,
            'build_stdout_path': str(candidate_dir / 'build.stdout'),
            'build_stderr_path': str(candidate_dir / 'build.stderr'),
            'promoted': False,
        }
        metadata.append(meta)
        if proc.returncode != 0:
            continue
        for scenario in ('exact-fit-tail-conflict', 'overflow-tail-conflict'):
            work = candidate_dir / 'work' / scenario
            work.mkdir(parents=True)
            record = execute_write(work, f'propagated-{variant}', scenario, 'open', gate_path=candidate_so)
            record.update({'run_id': f'propagation-{variant}-{scenario}', 'matrix': 'propagation',
                           'block': 0, 'slot': 'candidate', 'variant': variant,
                           'candidate_c': str(candidate_c), 'candidate_so': str(candidate_so)})
            emit(raw, records, record)
    return metadata


def counts(records: list[dict]) -> dict:
    outcome_counts = Counter(row['outcome'] for row in records)
    result = dict(sorted(outcome_counts.items()))
    result['rows'] = len(records)
    result['infrastructure_errors'] = outcome_counts['infrastructure_error']
    return result


def run(args: argparse.Namespace) -> int:
    out = Path(args.out).resolve()
    existing = {p.name for p in out.iterdir()} if out.exists() else set()
    if existing - {'PREREGISTRATION.json'}:
        raise FileExistsError(f'refusing to overwrite non-empty output: {out}; {sorted(existing)}')
    out.mkdir(parents=True, exist_ok=True)
    for path in (BASELINE_SO, BASELINE_C, MOA1_SO, MOA1_C, SYMBOL_DIFF):
        if not path.exists():
            raise FileNotFoundError(path)
    original_hashes = {}
    for variant, stem in LEGACY.items():
        for suffix in ('.c', '.so'):
            path = ROOT / 'cfs' / 'symbol' / f'{stem}{suffix}'
            original_hashes[f'{variant}{suffix}'] = {'path': str(path), 'sha256': sha256(path)}
    records: list[dict] = []
    raw_path = out / 'runs.jsonl'
    with raw_path.open('w', encoding='utf-8') as raw:
        for block in range(args.blocks):
            for scenario in CORE_SCENARIOS:
                run_pair(out, raw, records, matrix='core', block=block,
                         scenario=scenario, operation='open', seed=args.seed)
        for block in range(args.path_blocks):
            for operation in WRITE_PATHS:
                run_pair(out, raw, records, matrix='paths', block=block,
                         scenario='overflow-tail-conflict', operation=operation, seed=args.seed + 700000)
    propagation_records: list[dict] = []
    propagation_metadata: list[dict] = []
    if args.propagation:
        with (out / 'propagation-runs.jsonl').open('w', encoding='utf-8') as raw:
            propagation_metadata = run_propagation(out, raw, propagation_records)
    moa1 = [r for r in records if r['arm'] == 'moa1']
    baseline = [r for r in records if r['arm'] == 'baseline']
    moa1_counts, baseline_counts = counts(moa1), counts(baseline)
    checks: list[dict] = []
    for record in moa1:
        rid = record['run_id']
        check(checks, f'raw.{rid}.outcome', record['outcome_correct'],
              {'outcome': record['outcome'], 'report': record['writer_report'],
               'stderr_tail': record['stderr_tail']}, record['expected'])
        check(checks, f'raw.{rid}.lease_unchanged', record['lease_table_unchanged'],
              [record['lease_sha256_before'], record['lease_sha256_after']], 'equal')
        check(checks, f'raw.{rid}.no_residual_shadow', not record['residual_gate_files'],
              record['residual_gate_files'], [])
        check(checks, f'raw.{rid}.reject_and_ast_semantics', record['reject_semantics_ok'],
              {'expected': record['expected'], 'rejects': record['reject_records_parsed'],
               'ast_invoked': record['ast_invoked']}, 'scenario-specific fail-closed evidence')
    for record in propagation_records:
        rid = record['run_id']
        check(checks, f'propagation.{rid}.outcome', record['outcome_correct'],
              record['outcome'], record['expected'])
        check(checks, f'propagation.{rid}.evidence', record['reject_semantics_ok'] and
              record['lease_table_unchanged'] and not record['residual_gate_files'],
              {'reject_semantics': record['reject_semantics_ok'],
               'lease_unchanged': record['lease_table_unchanged'],
               'residual': record['residual_gate_files']}, 'all true')
    expected_main = (args.blocks * len(CORE_SCENARIOS) + args.path_blocks * len(WRITE_PATHS)) * 2
    expected_counts = {
        'correct_admission': 3 * args.blocks,
        'true_refusal': args.blocks,
        'overflow_refusal': 2 * args.blocks + args.path_blocks * len(WRITE_PATHS),
        'path_refusal': args.blocks,
    }
    check(checks, 'raw.expected_total', len(records) == expected_main, len(records), expected_main)
    check(checks, 'raw.unique_ids', len({r['run_id'] for r in records}) == len(records),
          len({r['run_id'] for r in records}), len(records))
    check(checks, 'raw.arm_balance', len(moa1) == len(baseline) == expected_main // 2,
          {'baseline': len(baseline), 'moa1': len(moa1)}, expected_main // 2)
    for outcome, expected in expected_counts.items():
        check(checks, f'moa1.{outcome}', moa1_counts.get(outcome, 0) == expected,
              moa1_counts.get(outcome, 0), expected)
    for outcome in ('missed_refusal', 'false_refusal', 'other_error', 'infrastructure_error'):
        check(checks, f'moa1.zero_{outcome}', moa1_counts.get(outcome, 0) == 0,
              moa1_counts.get(outcome, 0), 0)
    check(checks, 'baseline.detector_sensitivity', baseline_counts.get('missed_refusal', 0) > 0,
          baseline_counts.get('missed_refusal', 0), '>0')
    exact = [r for r in moa1 if r['scenario'] == 'exact-fit-tail-conflict']
    check(checks, 'boundary.exact_fit_1023', len(exact) == args.blocks and
          all(r['active_symbol_union_chars'] == MAX_SYMBOL_CHARS for r in exact),
          sorted({r['active_symbol_union_chars'] for r in exact}), [MAX_SYMBOL_CHARS])
    overflow = [r for r in moa1 if r['expected'] == 'overflow_refusal']
    check(checks, 'boundary.overflow_union_above_1023', len(overflow) == expected_counts['overflow_refusal'] and
          all(r['active_symbol_union_chars'] > MAX_SYMBOL_CHARS for r in overflow),
          sorted({r['active_symbol_union_chars'] for r in overflow}), '>1023')
    filtered = [r for r in moa1 if r['scenario'] in ('overflow-expired-tail', 'overflow-own-tail')]
    check(checks, 'boundary.expired_and_own_tail_filtered', len(filtered) == 2 * args.blocks and
          all(r['active_symbol_union_chars'] == MAX_SYMBOL_CHARS and
              not r['active_symbol_union'].endswith('_helper') for r in filtered),
          [(r['scenario'], r['active_symbol_union_chars']) for r in filtered], '1023 without tail _helper')
    check(checks, 'boundary.overflow_never_invokes_ast', all(not r['ast_invoked'] for r in overflow),
          sum(r['ast_invoked'] for r in overflow), 0)
    refusals = [r for r in moa1 if r['expected'] != 'correct_admission']
    check(checks, 'safety.every_refusal_preserves_target', all(not r['final_changed'] for r in refusals),
          sum(r['final_changed'] for r in refusals), 0)
    if args.propagation:
        check(checks, 'propagation.expected_rows', len(propagation_records) == 2 * len(LEGACY),
              len(propagation_records), 2 * len(LEGACY))
        check(checks, 'propagation.all_builds_pass', len(propagation_metadata) == len(LEGACY) and
              all(m['build_returncode'] == 0 for m in propagation_metadata),
              [m['build_returncode'] for m in propagation_metadata], [0] * len(LEGACY))
        check(checks, 'propagation.only_lease_block_changed',
              all(m['original_nonlease_sha256'] == m['candidate_nonlease_sha256'] and
                  m['lease_block_matches_moa1'] for m in propagation_metadata),
              'non-lease hashes and MOA1 block', 'all unchanged and matched')
        check(checks, 'propagation.not_promoted', all(not m['promoted'] for m in propagation_metadata),
              [m['promoted'] for m in propagation_metadata], [False] * len(LEGACY))
    original_unchanged = all(sha256(Path(item['path'])) == item['sha256']
                             for item in original_hashes.values())
    check(checks, 'hashes.original_legacy_files_unchanged', original_unchanged,
          original_unchanged, True)
    check(checks, 'real_agent.all_null', all(v is None for v in REAL_AGENT_NULL.values()),
          REAL_AGENT_NULL, 'all null')
    passed = sum(c['passed'] for c in checks)
    prop_raw = out / 'propagation-runs.jsonl'
    result = {
        'schema': 'lease-crossowner-overflow-validation-v1',
        'status': 'passed' if passed == len(checks) else 'failed',
        'seed': args.seed, 'blocks': args.blocks, 'path_blocks': args.path_blocks,
        'symbol_buffer_bytes': SYM_BUF, 'maximum_symbol_chars': MAX_SYMBOL_CHARS,
        'core_scenarios': list(CORE_SCENARIOS), 'write_paths': list(WRITE_PATHS),
        'raw_runs': len(records), 'raw_runs_path': str(raw_path), 'raw_runs_sha256': sha256(raw_path),
        'propagation_runs': len(propagation_records),
        'propagation_runs_path': str(prop_raw) if args.propagation else None,
        'propagation_runs_sha256': sha256(prop_raw) if args.propagation else None,
        'moa1': moa1_counts, 'baseline_ablation': baseline_counts,
        'expected_moa1_counts': expected_counts,
        'descriptive_statistics': {
            'missed_refusals_among_required_refusals': wilson_interval(
                moa1_counts.get('missed_refusal', 0), len(refusals)),
            'false_refusals_among_expected_admissions': wilson_interval(
                moa1_counts.get('false_refusal', 0), expected_counts['correct_admission']),
            'note': 'Wilson intervals are descriptive; deterministic boundary outcomes are not a timing or agent study.',
        },
        'propagation': {'candidates': propagation_metadata, 'outcomes': counts(propagation_records),
                        'promoted': False,
                        'boundary': 'isolated compile and two-case mechanism probes; full propagation regression remains separate'},
        'checks': checks, 'checks_passed': passed, 'checks_total': len(checks),
        'metadata': {
            'python': sys.version, 'platform': sys.platform,
            'gcc': subprocess.check_output(['gcc', '--version'], text=True).splitlines()[0],
            'baseline_c': str(BASELINE_C), 'baseline_c_sha256': sha256(BASELINE_C),
            'baseline_so': str(BASELINE_SO), 'baseline_so_sha256': sha256(BASELINE_SO),
            'moa1_c': str(MOA1_C), 'moa1_c_sha256': sha256(MOA1_C),
            'moa1_so': str(MOA1_SO), 'moa1_so_sha256': sha256(MOA1_SO),
            'symbol_diff': str(SYMBOL_DIFF), 'symbol_diff_sha256': sha256(SYMBOL_DIFF),
            'driver': str(Path(__file__).resolve()), 'driver_sha256': sha256(Path(__file__).resolve()),
            'original_legacy_hashes': original_hashes,
            'preregistration': str(out / 'PREREGISTRATION.json'),
            'preregistration_sha256': sha256(out / 'PREREGISTRATION.json') if (out / 'PREREGISTRATION.json').exists() else None,
        },
        'evidence': 'real LD_PRELOAD writer processes, final bytes, rejects and AST invocation traces; isolated propagation candidates only; no LLM agents',
        'real_agent_results': REAL_AGENT_NULL,
    }
    (out / 'validation.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': result['status'], 'raw_runs': len(records),
                      'propagation_runs': len(propagation_records),
                      'checks_passed': passed, 'checks_total': len(checks),
                      'moa1': moa1_counts, 'baseline_ablation': baseline_counts,
                      'failed_checks': [c for c in checks if not c['passed']][:10],
                      'validation': str(out / 'validation.json')}, ensure_ascii=False, indent=2))
    return 0 if result['status'] == 'passed' else 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--blocks', type=int, default=12)
    parser.add_argument('--path-blocks', type=int, default=4)
    parser.add_argument('--seed', type=int, default=SEED)
    parser.add_argument('--propagation', action=argparse.BooleanOptionalAction, default=True)
    args = parser.parse_args()
    if args.blocks < 1 or args.path_blocks < 1:
        parser.error('blocks and path-blocks must be positive')
    return run(args)


if __name__ == '__main__':
    raise SystemExit(main())
