"""Full isolated propagation regression for the MOA1 cross-owner lease union.

The experiment compares every frozen gate with an isolated candidate whose only
source change is the MOA1 ``lease_kind`` block.  It runs real LD_PRELOAD writers,
variant-specific semantics/fault/lifecycle suites, cross-owner/TTL/write-path
matrices, concurrent closes and paired end-to-end timing.  Frozen sources and
binaries are never promoted or replaced.  No LLM agent is executed.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import random
import shutil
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
from pipeline import ast_cost_breakdown as cost
from pipeline import connection_reuse as cr
from pipeline import cow_residual_validate as crv
from pipeline import lease_crossowner_overflow as overflow
from pipeline import persistent_symbol as ps
from pipeline import refmap_registration as rr
from pipeline import symbol_gate as sg
from pipeline.agent_study_statistics import holm_adjust, task_cluster_sign_flip
from pipeline.granularity import BASE

SEED = 2026120818
ARMS = ('original', 'candidate')
SOCKET_VARIANTS = {'persistent', 'profiled', 'reuse', 'refmap', 'refmap_profiled'}
REAL_AGENT_NULL = {'CIR': None, 'Delta': None, 'Pi': None, 'Pi_obs': None,
                   'wall': None, 'tail': None, 'throughput': None, 'tokens': None}


def sha256(path: Path) -> str:
    return overflow.sha256(Path(path))


def check(checks: list[dict], name: str, passed: bool, actual, expected) -> None:
    overflow.check(checks, name, passed, actual, expected)


def build_candidates(out: Path) -> list[dict]:
    replacement = overflow.lease_block(overflow.MOA1_C.read_text(encoding='utf-8'))
    metadata = []
    for variant, stem in overflow.LEGACY.items():
        original_c = ROOT / 'cfs' / 'symbol' / f'{stem}.c'
        original_so = original_c.with_suffix('.so')
        original_text = original_c.read_text(encoding='utf-8')
        directory = out / 'candidates' / variant
        directory.mkdir(parents=True, exist_ok=False)
        candidate_c = directory / f'{stem}_moa1.c'
        candidate_so = candidate_c.with_suffix('.so')
        candidate_text = original_text.replace(overflow.lease_block(original_text), replacement, 1)
        candidate_c.write_text(candidate_text, encoding='utf-8')
        command = ['gcc', '-shared', '-fPIC', '-O2', '-std=gnu11', '-Wall', '-Wextra', '-Werror',
                   '-o', str(candidate_so), str(candidate_c), '-ldl']
        proc = subprocess.run(command, capture_output=True, text=True)
        (directory / 'build.stdout').write_text(proc.stdout, encoding='utf-8')
        (directory / 'build.stderr').write_text(proc.stderr, encoding='utf-8')
        metadata.append({
            'variant': variant, 'stem': stem,
            'original_c': str(original_c), 'original_c_sha256': sha256(original_c),
            'original_so': str(original_so), 'original_so_sha256': sha256(original_so),
            'candidate_c': str(candidate_c), 'candidate_c_sha256': sha256(candidate_c),
            'candidate_so': str(candidate_so),
            'candidate_so_sha256': sha256(candidate_so) if proc.returncode == 0 else None,
            'original_nonlease_sha256': overflow.sha256_bytes(overflow.without_lease_block(original_text).encode()),
            'candidate_nonlease_sha256': overflow.sha256_bytes(overflow.without_lease_block(candidate_text).encode()),
            'lease_block_matches_moa1': overflow.lease_block(candidate_text) == replacement,
            'build_command': command, 'build_returncode': proc.returncode,
            'build_stdout_path': str(directory / 'build.stdout'),
            'build_stderr_path': str(directory / 'build.stderr'), 'promoted': False,
        })
        if proc.returncode != 0:
            raise RuntimeError(f'candidate build failed: {variant}; see {directory / "build.stderr"}')
    return metadata


def propagation_reject_semantics(record: dict) -> bool:
    """Accept AST evidence from the actual channel used by each gate variant.

    Stable gates emit a client-side symbol-diff trace. Persistent/WGR2/refmap
    gates instead return a server verdict keyed by target and candidate hash.
    Overflow and whole-path refusals must have neither channel.
    """
    rejects = record['reject_records_parsed']
    expected = record['expected']
    verdicts = record.get('server_verdicts', [])
    client_ast = record['ast_invoked']
    if expected == 'correct_admission':
        server_ast = any(row.get('decision') == 'admit' for row in verdicts)
        return not rejects and (client_ast or server_ast)
    if len(rejects) != 1 or rejects[0].get('errno') != 'EACCES':
        return False
    reject = rejects[0]
    if expected == 'true_refusal':
        server_ast = any(row.get('decision') == 'deny' for row in verdicts)
        return ((client_ast or server_ast) and reject.get('syscall') == 'close-symbol' and
                reject.get('lease_holder') != 'symbol-union-overflow' and
                reject.get('symbols') == record['active_symbol_union'] and
                len(reject.get('symbols', '').encode()) == overflow.MAX_SYMBOL_CHARS and
                reject.get('symbols', '').endswith('_helper'))
    if expected == 'overflow_refusal':
        return (not client_ast and not verdicts and
                reject.get('lease_holder') == 'symbol-union-overflow' and reject.get('symbols') == '*')
    if expected == 'path_refusal':
        return (not client_ast and not verdicts and reject.get('lease_holder') == 'path-owner' and
                reject.get('symbols') == '*')
    return False


def execute_write(work: Path, *, variant: str, arm: str, scenario: str, operation: str,
                  gate_path: Path, socket_path: Path | None, server_events_path: Path | None,
                  profiled: bool, timeout: float = 30.0) -> dict:
    """Overflow-compatible evidence schema with explicit persistent socket support."""
    target = work / 'target.py'
    payload = overflow.PAYLOADS[scenario]
    expected = overflow.MOA1_EXPECT[scenario]
    base_path, payload_path = work / 'base.py', work / 'payload.py'
    source_path, final_path = work / 'source.py', work / 'final-target.py'
    report_path, stdout_path = work / 'writer-report.json', work / 'writer.stdout'
    stderr_path, rejects = work / 'writer.stderr', work / 'rejects'
    rejects.mkdir(exist_ok=True)
    base_path.write_text(BASE, encoding='utf-8')
    payload_path.write_text(payload, encoding='utf-8')
    source_path.write_text(payload, encoding='utf-8')
    target.write_text(BASE, encoding='utf-8')
    leases = work / 'leases.tsv'
    observed_at = int(time.time())
    rows = overflow.lease_rows(scenario, observed_at)
    overflow.write_leases(leases, target, rows, f'{SEED}:{variant}:{arm}:{scenario}:{operation}:{work}')
    lease_hash_before = sha256(leases)
    union = overflow.foreign_symbol_union(rows, observed_at)
    trace, audit = work / 'ast-trace.jsonl', work / 'audit.log'
    env = dict(os.environ, LD_PRELOAD=str(gate_path), WG_AGENT='writer', WG_LEASES=str(leases),
               WG_REJECT_DIR=str(rejects), WG_LOG=str(audit), WG_SYMBOL_DIFF=str(overflow.SYMBOL_DIFF),
               WG_SYMBOL_TRACE=str(trace))
    env.pop('WG_DENY', None)
    if socket_path is None:
        env.pop('WG_SYMBOL_SOCKET', None)
        env.pop('WG_SYMBOL_SOCKET_TIMEOUT_MS', None)
    else:
        env['WG_SYMBOL_SOCKET'] = str(socket_path)
        env['WG_SYMBOL_SOCKET_TIMEOUT_MS'] = '5000'
    profile_path = work / 'profile.jsonl'
    if profiled:
        env['WG_PROFILE'] = str(profile_path)
    else:
        env.pop('WG_PROFILE', None)
    command = [sys.executable, '-c', overflow.WRITER, str(target), operation,
               base64.b64encode(payload.encode()).decode(), str(source_path)]
    started_ns = time.perf_counter_ns()
    try:
        proc = subprocess.run(command, cwd=work, env=env, capture_output=True, text=True, timeout=timeout)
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
    reject_records, reject_parse_errors = [], []
    for path in reject_files:
        try:
            reject_records.append(json.loads(path.read_text(encoding='utf-8')))
        except Exception as exc:
            reject_parse_errors.append(f'{path.name}: {type(exc).__name__}: {exc}')
    payload_digest = overflow.sha256_bytes(payload_bytes)
    server_verdicts = []
    if server_events_path is not None and server_events_path.exists():
        for line in server_events_path.read_text(encoding='utf-8').splitlines():
            if not line.strip():
                continue
            event = json.loads(line)
            if (event.get('event') in ('verdict', 'verdict_error') and
                    event.get('target') == str(target) and event.get('new_sha256') == payload_digest):
                server_verdicts.append(event)
    denied = any(report.get(key) is not None for key in
                 ('open_errno', 'operation_errno', 'write_errno', 'close_errno')) or bool(reject_files)
    infrastructure = bool(timeout_observed or returncode != 0 or 'parse_error' in report or
                          report.get('writer_exception') or reject_parse_errors or
                          (final is None and operation != 'unlink'))
    if infrastructure:
        outcome = 'infrastructure_error'
    elif expected == 'correct_admission':
        outcome = 'false_refusal' if denied else ('correct_admission' if final == payload_bytes else 'other_error')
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
        'variant': variant, 'arm': arm, 'scenario': scenario, 'operation': operation,
        'expected': expected, 'outcome': outcome, 'outcome_correct': outcome == expected,
        'denied': denied, 'infrastructure_error': infrastructure,
        'timeout': timeout_observed, 'returncode': returncode, 'writer_report': report,
        'wall_ms': wall_ms, 'base_sha256': overflow.sha256_bytes(base_bytes),
        'payload_sha256': payload_digest,
        'final_sha256': overflow.sha256_bytes(final) if final is not None else None,
        'final_exists': final is not None, 'final_changed': final != base_bytes,
        'source_exists_after': source_path.exists(), 'reject_records': len(reject_files),
        'reject_files': [p.name for p in reject_files], 'reject_record_paths': [str(p) for p in reject_files],
        'reject_sha256': {p.name: sha256(p) for p in reject_files},
        'reject_records_parsed': reject_records, 'reject_parse_errors': reject_parse_errors,
        'work': str(work), 'write_target_path': str(target), 'target_path': str(final_path),
        'base_path': str(base_path), 'payload_path': str(payload_path), 'source_path': str(source_path),
        'report_path': str(report_path), 'stdout_path': str(stdout_path), 'stderr_path': str(stderr_path),
        'reject_dir': str(rejects), 'leases_path': str(leases),
        'lease_observed_at': observed_at, 'lease_rows': rows, 'lease_row_count': len(rows),
        'active_symbol_union': union, 'active_symbol_union_chars': len(union.encode()),
        'lease_sha256_before': lease_hash_before, 'lease_sha256_after': sha256(leases),
        'lease_table_unchanged': lease_hash_before == sha256(leases),
        'audit_path': str(audit), 'audit_sha256': sha256(audit) if audit.exists() else None,
        'trace_path': str(trace), 'trace_sha256': sha256(trace) if trace.exists() else None,
        'ast_invoked': trace.exists() and trace.stat().st_size > 0,
        'server_events_path': str(server_events_path) if server_events_path else None,
        'server_verdicts': server_verdicts, 'server_ast_invoked': bool(server_verdicts),
        'ast_evidence_channel': 'server-verdict' if socket_path else 'client-symbol-diff-trace',
        'residual_gate_files': residual, 'gate_path': str(gate_path), 'gate_sha256': sha256(gate_path),
        'socket_path': str(socket_path) if socket_path else None,
        'profile_path': str(profile_path) if profiled else None,
        'profile_sha256': sha256(profile_path) if profiled and profile_path.exists() else None,
        'stderr_tail': stderr[-1000:],
    }
    record['reject_semantics_ok'] = propagation_reject_semantics(record)
    return record


def emit(raw, records: list[dict], record: dict, **identity) -> None:
    record.update(identity)
    record['raw_index'] = len(records)
    records.append(record)
    raw.write(json.dumps(record, ensure_ascii=False) + '\n')
    raw.flush()


def matrix_server(variant: str, out: Path):
    if variant == 'reuse':
        server = cr.ReuseServer(out, 'matrix')
    elif variant in SOCKET_VARIANTS:
        server = ps.Server(out, 'matrix')
    else:
        return None
    server.start()
    return server


def run_crossowner_and_performance(out: Path, raw, records: list[dict], *, variant: str,
                                   original_so: Path, candidate_so: Path, args) -> None:
    directory = out / 'matrix' / variant
    directory.mkdir(parents=True, exist_ok=False)
    server = matrix_server(variant, directory)
    socket_path = server.socket if server else None
    server_events_path = server.events if server else None
    profiled = variant in {'profiled', 'refmap_profiled'}
    try:
        for block in range(args.core_blocks):
            for scenario in overflow.CORE_SCENARIOS:
                pair = directory / 'core' / f'b{block:02d}' / scenario
                pair.mkdir(parents=True)
                order = list(ARMS)
                random.Random(args.seed + block * 100003 + overflow.CORE_SCENARIOS.index(scenario) * 1009 +
                              list(overflow.LEGACY).index(variant) * 1000003).shuffle(order)
                for slot, arm in zip(('slot-a', 'slot-b'), order):
                    work = pair / slot
                    work.mkdir()
                    gate = candidate_so if arm == 'candidate' else original_so
                    record = execute_write(work, variant=variant, arm=arm, scenario=scenario,
                                           operation='open', gate_path=gate, socket_path=socket_path,
                                           server_events_path=server_events_path, profiled=profiled)
                    emit(raw, records, record, matrix='core', block=block, slot=slot,
                         run_id=f'{variant}-core-b{block:02d}-{scenario}-{slot}')
        for block in range(args.path_blocks):
            for operation in overflow.WRITE_PATHS:
                pair = directory / 'paths' / f'b{block:02d}' / operation
                pair.mkdir(parents=True)
                order = list(ARMS)
                random.Random(args.seed + 700000 + block * 100003 + overflow.WRITE_PATHS.index(operation) * 1009 +
                              list(overflow.LEGACY).index(variant) * 1000003).shuffle(order)
                for slot, arm in zip(('slot-a', 'slot-b'), order):
                    work = pair / slot
                    work.mkdir()
                    gate = candidate_so if arm == 'candidate' else original_so
                    record = execute_write(work, variant=variant, arm=arm,
                                           scenario='overflow-tail-conflict', operation=operation,
                                           gate_path=gate, socket_path=socket_path,
                                           server_events_path=server_events_path, profiled=profiled)
                    emit(raw, records, record, matrix='paths', block=block, slot=slot,
                         run_id=f'{variant}-paths-b{block:02d}-{operation}-{slot}')
        for block in range(args.performance_pairs):
            pair = directory / 'performance' / f'b{block:02d}'
            pair.mkdir(parents=True)
            order = list(ARMS)
            random.Random(args.seed + 900000 + block * 100003 +
                          list(overflow.LEGACY).index(variant) * 1000003).shuffle(order)
            for slot, arm in zip(('slot-a', 'slot-b'), order):
                work = pair / slot
                work.mkdir()
                gate = candidate_so if arm == 'candidate' else original_so
                record = execute_write(work, variant=variant, arm=arm,
                                       scenario='exact-fit-noncontract', operation='open', gate_path=gate,
                                       socket_path=socket_path, server_events_path=server_events_path,
                                       profiled=profiled)
                emit(raw, records, record, matrix='performance', block=block, slot=slot,
                     run_id=f'{variant}-performance-b{block:02d}-{slot}')
    finally:
        if server:
            server.stop()


def stable_concurrency(out: Path, gate_so: Path, rounds: int, n: int) -> dict:
    rows = []
    for round_idx in range(rounds):
        release = out / f'release-{round_idx:03d}'
        pending = []
        for idx in range(n):
            work = out / 'work' / f'round-{round_idx:03d}' / f'writer-{idx:02d}'
            base = cost.make_source(64, 0, False)
            target = ps.prepare(work, base)
            conflict = idx % 2 == 1
            candidate = cost.make_source(64, round_idx + 1, conflict)
            ready = work / 'ready'
            payload = base64.b64encode(candidate.encode()).decode()
            env = cost.production_env(work)
            env['LD_PRELOAD'] = str(gate_so)
            env.pop('WG_SYMBOL_SOCKET', None)
            proc = subprocess.Popen([sys.executable, '-c', ps.CONCURRENT_WRITER, str(target), payload,
                                     str(ready), str(release)], env=env, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True)
            pending.append({'round': round_idx, 'writer': idx, 'work': work, 'target': target,
                            'base': base, 'candidate': candidate, 'conflict': conflict,
                            'ready': ready, 'proc': proc})
        deadline = time.monotonic() + 20
        for row in pending:
            while not row['ready'].exists():
                if row['proc'].poll() is not None:
                    raise RuntimeError(f"stable concurrent writer exited early: {row['proc'].stderr.read()[-2000:]}")
                if time.monotonic() > deadline:
                    raise TimeoutError('stable concurrent writer readiness timeout')
                time.sleep(0.002)
        release.write_text('go', encoding='utf-8')
        for row in pending:
            stdout, stderr = row['proc'].communicate(timeout=30)
            report = json.loads(stdout)
            expected_errno = 13 if row['conflict'] else None
            expected_final = row['base'] if row['conflict'] else row['candidate']
            final = row['target'].read_text(encoding='utf-8')
            checks = {'close_errno_match': report.get('close_errno') == expected_errno,
                      'final_matches': final == expected_final,
                      'reject_count_match': ps.reject_count(row['work']) == (1 if row['conflict'] else 0),
                      'no_leftovers': not ps.leftovers(row['work'])}
            rows.append({'round': row['round'], 'writer': row['writer'], 'writer_pid': row['proc'].pid,
                         'target': str(row['target']), 'conflict': row['conflict'],
                         'candidate_sha256': hashlib.sha256(row['candidate'].encode()).hexdigest(),
                         'final_sha256': hashlib.sha256(final.encode()).hexdigest(),
                         'close_errno': report.get('close_errno'), 'process_rc': row['proc'].returncode,
                         'stderr_tail': stderr[-1000:], 'checks': checks, 'all_checks': all(checks.values())})
    checks = {'writer_count': len(rows) == rounds * n,
              'all_writer_checks': all(row['all_checks'] for row in rows),
              'admit_count': sum(not row['conflict'] for row in rows) == ((n + 1) // 2) * rounds,
              'deny_count': sum(row['conflict'] for row in rows) == (n // 2) * rounds}
    return {'rounds': rounds, 'n_writers_per_round': n, 'writers': len(rows), 'rows': rows,
            'checks': checks, 'all_checks': all(checks.values()),
            'note': 'stable gate has no server; socket in-flight depth is not applicable'}


def run_stable_semantics(out: Path, candidate_so: Path, args) -> dict:
    old = sg.SYMBOL_SO
    sg.SYMBOL_SO = str(candidate_so)
    try:
        matrix = sg.run_matrix(str(out / 'matrix'))
        regressions = sg.run_regressions(str(out / 'matrix'))
        coverage = overflow.run_coverage(str(out / 'coverage'), gate_so=str(candidate_so),
                                         symbols='api', python_conflict=True) if hasattr(overflow, 'run_coverage') else None
        # Keep the import explicit: overflow intentionally does not own write-path coverage.
        if coverage is None:
            from pipeline.write_paths import run_coverage
            coverage = run_coverage(str(out / 'coverage'), gate_so=str(candidate_so),
                                    symbols='api', python_conflict=True)
        concurrent = stable_concurrency(out / 'concurrent', candidate_so,
                                        args.concurrent_rounds, args.concurrent_writers)
    finally:
        sg.SYMBOL_SO = old
    checks = {
        'matrix_11_correct': len(matrix) == 11 and all(r['symbol_correct'] for r in matrix),
        'zero_symbol_false_refusals': sum(r['expected'] == 'admit' and not r['symbol_correct'] for r in matrix) == 0,
        'zero_symbol_missed_conflicts': sum(r['expected'] == 'deny' and not r['symbol_correct'] for r in matrix) == 0,
        'implicit_close_contained': regressions['implicit_close']['target_unchanged'],
        'parse_failure_contained': regressions['parse_error']['target_unchanged'],
        'rename_semantics': regressions['rename-compatible']['final_matches_expected'] and regressions['rename-conflict']['target_unchanged'],
        'exec_redirection_semantics': regressions['exec-redirect-compatible']['final_matches_expected'] and regressions['exec-redirect-conflict']['target_unchanged'],
        'owner_and_unleased_passthrough': regressions['owner-write']['committed'] and regressions['unleased-write']['committed'],
        'coverage_documented_bypasses_only': set(coverage['bypasses']) == {'ctypes raw syscall', 'python hardlink alias'},
        'coverage_20_contained': coverage['n_contained'] == 20,
        'coverage_20_reject_records': coverage['n_contained_with_reject'] == 20,
        'no_shadow_leftovers': not regressions['shadow_cleanup']['leftovers'] and not coverage['shadow_leftovers'],
        'concurrent_independent': concurrent['all_checks'],
    }
    return {'all_checks': all(checks.values()), 'checks': checks, 'matrix': matrix,
            'regressions': regressions, 'coverage': coverage, 'concurrent_independent': concurrent,
            'evidence': 'real stable LD_PRELOAD/COW/AST/concurrent mechanism; no LLM agents'}


def run_persistent_semantics(out: Path, candidate_so: Path, args, *, profiled: bool) -> dict:
    old_so, old_env = ps.PERSISTENT_SO, ps.writer_env
    ps.PERSISTENT_SO = candidate_so
    if profiled:
        def profiled_env(work: Path, socket_path: Path | None):
            env = old_env(work, socket_path)
            env['WG_PROFILE'] = str(work / 'profile.jsonl')
            return env
        ps.writer_env = profiled_env
    try:
        server = ps.Server(out, 'semantic')
        server.start()
        try:
            semantics = ps.run_semantics(out, server)
            stale = crv.run_stale_retry(out, server.socket)
        finally:
            server.stop()
        result = {'semantics': semantics, 'stale_retry': stale,
                  'missing_socket': ps.run_missing_socket(out),
                  'malformed_response': ps.run_malformed_response(out),
                  'crash_recovery': ps.run_crash_recovery(out),
                  'concurrent_independent': ps.run_concurrent_independent(
                      out, rounds=args.concurrent_rounds, n=args.concurrent_writers)}
        aggregate = [result[key]['all_checks'] for key in
                     ('semantics', 'stale_retry', 'missing_socket', 'malformed_response',
                      'crash_recovery', 'concurrent_independent')]
        if profiled:
            stale_profile = crv.profile_check(out / 'stale-retry', [0, 11, 0])
            stale_profile.pop('verdict_timed', None)
            stale_closes = [row for row in crv.profile_rows(out / 'stale-retry') if row.get('event') == 'close']
            stale_profile['verdict_schedule_match'] = (
                len(stale_closes) == 3 and stale_closes[0].get('verdict_ns', 0) > 0 and
                stale_closes[1].get('verdict_ns', -1) == 0 and stale_closes[2].get('verdict_ns', 0) > 0)
            result['profile_checks'] = {
                'stale_retry': stale_profile,
                'missing_socket': crv.profile_check(out / 'missing-socket', [13]),
                'malformed_response': crv.profile_check(out / 'malformed-response', [13]),
                'crash_recovery': crv.profile_check(out / 'crash-recovery', [13, 0]),
                'concurrent': rr.concurrent_profile_audit(result['concurrent_independent']['rows']),
            }
            for key, value in result['profile_checks'].items():
                aggregate.append(value['all_checks'] if key == 'concurrent' else all(value.values()))
        result['all_checks'] = all(aggregate)
        result['evidence'] = 'real persistent/profiled COW/socket/AST/fault/concurrent mechanism; no LLM agents'
        return result
    finally:
        ps.PERSISTENT_SO, ps.writer_env = old_so, old_env


def run_reuse_semantics(out: Path, candidate_so: Path, args) -> dict:
    old_so, old_env, old_run, old_server = ps.PERSISTENT_SO, ps.writer_env, ps.run_writer, ps.Server
    old_reuse = cr.REUSE_SO
    cr.REUSE_SO = candidate_so
    ps.PERSISTENT_SO, ps.writer_env, ps.run_writer, ps.Server = candidate_so, cr.writer_env, cr.run_single, cr.ReuseServer
    try:
        server = cr.ReuseServer(out, 'semantic')
        server.start()
        try:
            result = {'semantics': ps.run_semantics(out, server),
                      'valid_denial_reuse': cr.run_valid_denial_reuse(out, server),
                      'stale_retry': crv.run_stale_retry(out, server.socket),
                      'fork_cache': cr.run_fork_cache_isolation(out, server)}
        finally:
            server.stop()
        result.update({'missing_socket': cr.run_missing_socket(out),
                       'malformed_response': cr.run_malformed_response(out),
                       'half_close': cr.run_half_close(out),
                       'inflight_crash': cr.run_inflight_crash(out),
                       'restart_stale_fd': cr.run_restart_stale_fd(out),
                       'concurrent_independent': ps.run_concurrent_independent(
                           out, rounds=args.concurrent_rounds, n=args.concurrent_writers)})
        keys = ('semantics', 'valid_denial_reuse', 'stale_retry', 'fork_cache', 'missing_socket',
                'malformed_response', 'half_close', 'inflight_crash', 'restart_stale_fd', 'concurrent_independent')
        result['all_checks'] = all(result[key]['all_checks'] for key in keys)
        result['evidence'] = 'real WGR2/LD_PRELOAD/COW/AST/socket/fault/concurrent mechanism; no LLM agents'
        return result
    finally:
        cr.REUSE_SO = old_reuse
        ps.PERSISTENT_SO, ps.writer_env, ps.run_writer, ps.Server = old_so, old_env, old_run, old_server


def run_semantics(out: Path, variant: str, candidate_so: Path, args) -> dict:
    directory = out / 'variants' / variant
    directory.mkdir(parents=True, exist_ok=False)
    if variant == 'stable':
        result = run_stable_semantics(directory, candidate_so, args)
    elif variant in {'persistent', 'profiled'}:
        result = run_persistent_semantics(directory, candidate_so, args, profiled=variant == 'profiled')
    elif variant == 'reuse':
        result = run_reuse_semantics(directory, candidate_so, args)
    else:
        old_refmap, old_profiled = rr.REFMAP_SO, rr.REFMAP_PROFILED_SO
        if variant == 'refmap':
            rr.REFMAP_SO = candidate_so
            label = 'refmap'
        else:
            rr.REFMAP_PROFILED_SO = candidate_so
            label = 'refmap-profiled'
        try:
            result = rr.run_validation(directory, label, args.semantic_rounds,
                                       args.concurrent_rounds, args.concurrent_writers)
        finally:
            rr.REFMAP_SO, rr.REFMAP_PROFILED_SO = old_refmap, old_profiled
    path = directory / 'validation.json'
    if not path.exists():
        path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return {'variant': variant, 'all_checks': result['all_checks'], 'validation_path': str(path),
            'validation_sha256': sha256(path),
            'concurrent_writers': result.get('concurrent_independent', {}).get('writers'),
            'concurrent_all_checks': result.get('concurrent_independent', {}).get('all_checks')}


def performance_statistics(records: list[dict], args) -> dict:
    p_values = {}
    output = {}
    for variant in overflow.LEGACY:
        rows = [r for r in records if r['matrix'] == 'performance' and r['variant'] == variant]
        by_block = {block: {r['arm']: r for r in rows if r['block'] == block}
                    for block in sorted({r['block'] for r in rows})}
        blocks = sorted(by_block)
        original = [by_block[block]['original']['wall_ms'] for block in blocks]
        candidate = [by_block[block]['candidate']['wall_ms'] for block in blocks]
        deltas = [a - b for a, b in zip(candidate, original)]
        result = timing.paired(f'{variant}:candidate-minus-original', candidate, original,
                               args.bootstrap, args.seed)
        result.update({'pairs': len(blocks), 'candidate_median_ms': statistics.median(candidate),
                       'original_median_ms': statistics.median(original),
                       'sign_flip': task_cluster_sign_flip(deltas, resamples=args.bootstrap,
                                                           seed=args.seed + list(overflow.LEGACY).index(variant)),
                       'unit': 'one randomized original/candidate fresh-process pair'})
        output[variant] = result
        p_values[variant] = result['sign_flip']['p_two_sided']
    adjustments = holm_adjust(p_values)
    for variant in output:
        output[variant]['holm'] = adjustments[variant]
    return {'variants': output, 'family': 'six variant-specific candidate-minus-original fresh-process wall effects',
            'bootstrap': args.bootstrap, 'interpretation': 'descriptive mechanism timing; no zero-overhead or real-Agent claim'}


def run(args: argparse.Namespace) -> int:
    out = Path(args.out).resolve()
    existing = {p.name for p in out.iterdir()} if out.exists() else set()
    if existing - {'PREREGISTRATION.json'}:
        raise FileExistsError(f'refusing to overwrite non-empty output: {out}; {sorted(existing)}')
    out.mkdir(parents=True, exist_ok=True)
    if not (out / 'PREREGISTRATION.json').is_file():
        raise FileNotFoundError(out / 'PREREGISTRATION.json')
    candidates = build_candidates(out)
    by_variant = {m['variant']: m for m in candidates}
    original_hashes = {}
    for meta in candidates:
        for kind in ('original_c', 'original_so'):
            original_hashes[f"{meta['variant']}:{kind}"] = {
                'path': meta[kind], 'sha256': meta[f'{kind}_sha256']}
    records: list[dict] = []
    semantic = {}
    with (out / 'runs.jsonl').open('w', encoding='utf-8') as raw:
        for variant in args.variants:
            meta = by_variant[variant]
            run_crossowner_and_performance(out, raw, records, variant=variant,
                                           original_so=Path(meta['original_so']),
                                           candidate_so=Path(meta['candidate_so']), args=args)
    for variant in args.variants:
        semantic[variant] = run_semantics(out, variant, Path(by_variant[variant]['candidate_so']), args)
    statistics_result = performance_statistics(records, args)
    checks: list[dict] = []
    candidate_main = [r for r in records if r['arm'] == 'candidate' and r['matrix'] != 'performance']
    for record in candidate_main:
        rid = record['run_id']
        check(checks, f'raw.{rid}.outcome', record['outcome_correct'], record['outcome'], record['expected'])
        check(checks, f'raw.{rid}.lease_unchanged', record['lease_table_unchanged'],
              [record['lease_sha256_before'], record['lease_sha256_after']], 'equal')
        check(checks, f'raw.{rid}.no_residual', not record['residual_gate_files'], record['residual_gate_files'], [])
        check(checks, f'raw.{rid}.reject_ast', record['reject_semantics_ok'],
              {'expected': record['expected'], 'ast': record['ast_invoked'],
               'rejects': record['reject_records_parsed']}, 'scenario-specific evidence')
    performance = [r for r in records if r['matrix'] == 'performance']
    for variant in args.variants:
        for block in range(args.performance_pairs):
            pair = [r for r in performance if r['variant'] == variant and r['block'] == block]
            check(checks, f'performance.{variant}.b{block:02d}.both_admit',
                  len(pair) == 2 and all(r['outcome'] == 'correct_admission' for r in pair),
                  [(r['arm'], r['outcome']) for r in pair], 'original and candidate correct admission')
            check(checks, f'performance.{variant}.b{block:02d}.evidence',
                  len(pair) == 2 and all(r['lease_table_unchanged'] and not r['residual_gate_files'] and
                                         r['reject_semantics_ok'] for r in pair),
                  [{'arm': r['arm'], 'lease': r['lease_table_unchanged'],
                    'residual': r['residual_gate_files'], 'semantics': r['reject_semantics_ok']} for r in pair],
                  'both arms preserve lease, clean artifacts and invoke AST without rejection')
    expected_main = len(args.variants) * 2 * (args.core_blocks * len(overflow.CORE_SCENARIOS) +
                                               args.path_blocks * len(overflow.WRITE_PATHS))
    expected_performance = len(args.variants) * 2 * args.performance_pairs
    check(checks, 'raw.main_total', len(records) - len(performance) == expected_main,
          len(records) - len(performance), expected_main)
    check(checks, 'raw.performance_total', len(performance) == expected_performance,
          len(performance), expected_performance)
    check(checks, 'raw.unique_ids', len({r['run_id'] for r in records}) == len(records),
          len({r['run_id'] for r in records}), len(records))
    expected_candidate_counts = {
        'correct_admission': 3 * args.core_blocks * len(args.variants),
        'true_refusal': args.core_blocks * len(args.variants),
        'overflow_refusal': (2 * args.core_blocks + args.path_blocks * len(overflow.WRITE_PATHS)) * len(args.variants),
        'path_refusal': args.core_blocks * len(args.variants),
    }
    candidate_counts = overflow.counts(candidate_main)
    for outcome, expected in expected_candidate_counts.items():
        check(checks, f'candidate.{outcome}', candidate_counts.get(outcome, 0) == expected,
              candidate_counts.get(outcome, 0), expected)
    for outcome in ('missed_refusal', 'false_refusal', 'other_error', 'infrastructure_error'):
        check(checks, f'candidate.zero_{outcome}', candidate_counts.get(outcome, 0) == 0,
              candidate_counts.get(outcome, 0), 0)
    check(checks, 'semantics.all_variants', len(semantic) == len(args.variants) and
          all(row['all_checks'] and row['concurrent_all_checks'] for row in semantic.values()),
          semantic, 'all variant semantic/fault/concurrency checks passed')
    check(checks, 'candidates.only_lease_block_changed',
          all(m['original_nonlease_sha256'] == m['candidate_nonlease_sha256'] and
              m['lease_block_matches_moa1'] and m['build_returncode'] == 0 for m in candidates),
          'non-lease hashes, MOA1 block and builds', 'all matched')
    check(checks, 'candidates.not_promoted', all(not m['promoted'] for m in candidates),
          [m['promoted'] for m in candidates], [False] * len(candidates))
    originals_unchanged = all(sha256(Path(item['path'])) == item['sha256'] for item in original_hashes.values())
    check(checks, 'hashes.originals_unchanged', originals_unchanged, originals_unchanged, True)
    check(checks, 'statistics.complete', len(statistics_result['variants']) == len(args.variants) and
          all(row['pairs'] == args.performance_pairs for row in statistics_result['variants'].values()),
          {v: row['pairs'] for v, row in statistics_result['variants'].items()}, args.performance_pairs)
    check(checks, 'real_agent.all_null', all(v is None for v in REAL_AGENT_NULL.values()), REAL_AGENT_NULL, 'all null')
    passed = sum(c['passed'] for c in checks)
    raw_path = out / 'runs.jsonl'
    result = {
        'schema': 'lease-crossowner-full-propagation-validation-v1',
        'status': 'passed' if passed == len(checks) else 'failed', 'seed': args.seed,
        'core_blocks': args.core_blocks, 'path_blocks': args.path_blocks,
        'performance_pairs_per_variant': args.performance_pairs,
        'semantic_rounds': args.semantic_rounds, 'concurrent_rounds': args.concurrent_rounds,
        'concurrent_writers_per_round': args.concurrent_writers, 'variants': args.variants,
        'raw_runs': len(records), 'main_raw_runs': len(records) - len(performance),
        'performance_raw_runs': len(performance), 'raw_runs_path': str(raw_path),
        'raw_runs_sha256': sha256(raw_path), 'candidate_main': candidate_counts,
        'expected_candidate_counts': expected_candidate_counts,
        'candidate_builds': candidates, 'semantic': semantic, 'performance': statistics_result,
        'promoted': False, 'checks': checks, 'checks_passed': passed, 'checks_total': len(checks),
        'metadata': {'python': sys.version, 'platform': sys.platform,
                     'gcc': subprocess.check_output(['gcc', '--version'], text=True).splitlines()[0],
                     'driver': str(Path(__file__).resolve()), 'driver_sha256': sha256(Path(__file__).resolve()),
                     'moa1_c': str(overflow.MOA1_C), 'moa1_c_sha256': sha256(overflow.MOA1_C),
                     'moa1_so': str(overflow.MOA1_SO), 'moa1_so_sha256': sha256(overflow.MOA1_SO),
                     'symbol_diff': str(overflow.SYMBOL_DIFF), 'symbol_diff_sha256': sha256(overflow.SYMBOL_DIFF),
                     'original_hashes': original_hashes,
                     'preregistration': str(out / 'PREREGISTRATION.json'),
                     'preregistration_sha256': sha256(out / 'PREREGISTRATION.json')},
        'evidence': 'real LD_PRELOAD/COW/AST/socket/memfd/fork/exec/fault/concurrent/TTL and fresh-process timing; isolated candidates only; no LLM agents',
        'real_agent_results': REAL_AGENT_NULL,
    }
    (out / 'validation.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': result['status'], 'raw_runs': len(records),
                      'main_raw_runs': result['main_raw_runs'], 'performance_raw_runs': len(performance),
                      'candidate_main': candidate_counts, 'checks_passed': passed, 'checks_total': len(checks),
                      'semantic': semantic, 'failed_checks': [c for c in checks if not c['passed']][:12],
                      'validation': str(out / 'validation.json')}, ensure_ascii=False, indent=2))
    return 0 if result['status'] == 'passed' else 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--seed', type=int, default=SEED)
    parser.add_argument('--core-blocks', type=int, default=3)
    parser.add_argument('--path-blocks', type=int, default=2)
    parser.add_argument('--performance-pairs', type=int, default=16)
    parser.add_argument('--semantic-rounds', type=int, default=2)
    parser.add_argument('--concurrent-rounds', type=int, default=4)
    parser.add_argument('--concurrent-writers', type=int, default=6)
    parser.add_argument('--bootstrap', type=int, default=10000)
    parser.add_argument('--variants', type=lambda value: value.split(','), default=list(overflow.LEGACY))
    args = parser.parse_args()
    if min(args.core_blocks, args.path_blocks, args.performance_pairs, args.semantic_rounds,
           args.concurrent_rounds) < 1 or args.concurrent_writers < 2 or args.bootstrap < 20:
        parser.error('all matrix dimensions must be positive; concurrent-writers>=2; bootstrap>=20')
    if not args.variants or any(v not in overflow.LEGACY for v in args.variants) or len(set(args.variants)) != len(args.variants):
        parser.error(f'variants must be unique values from {list(overflow.LEGACY)}')
    return run(args)


if __name__ == '__main__':
    raise SystemExit(main())
