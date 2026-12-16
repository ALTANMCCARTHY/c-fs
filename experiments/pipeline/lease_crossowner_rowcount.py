"""Cross-owner row-count versus symbol-union-overflow mechanism experiment.

The driver reuses the frozen MOA1 reference and the six isolated v0.34
candidate binaries. It separates more-than-64-row effects from the 1023-byte
symbol-union boundary, executes real LD_PRELOAD writers, and measures paired
fresh-process scale timing. No source or binary is promoted and no LLM agent
is executed.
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
from pipeline.agent_study_statistics import holm_adjust, task_cluster_sign_flip, wilson_interval
from pipeline.granularity import BASE

SEED = 2026120820
EXACT_COUNTS = (16, 32, 64, 65, 96, 128)
OVERFLOW_COUNTS = (65, 96, 128, 256)
PATH_FILTER_COUNTS = (65, 128)
VARIANTS = tuple(overflow.LEGACY)
GATES = ('moa1',) + VARIANTS
CORE_FAMILIES = (
    'exact-noncontract', 'exact-conflict', 'overflow-noncontract',
    'overflow-conflict', 'path-priority', 'expired-tail', 'own-tail',
)
EXPECTED = {
    'exact-noncontract': 'correct_admission',
    'exact-conflict': 'true_refusal',
    'overflow-noncontract': 'overflow_refusal',
    'overflow-conflict': 'overflow_refusal',
    'path-priority': 'path_refusal',
    'expired-tail': 'correct_admission',
    'own-tail': 'correct_admission',
}
REAL_AGENT_NULL = {
    'CIR': None, 'Delta': None, 'Pi': None, 'Pi_obs': None,
    'wall': None, 'tail': None, 'throughput': None, 'tokens': None,
    'execution_ready': False,
}
PROPAGATION_VALIDATION = ROOT / 'results' / 'lease_crossowner_propagation' / 'validation.json'


def sha256(path: Path) -> str:
    return overflow.sha256(Path(path))


def check(checks: list[dict], name: str, passed: bool, actual, expected) -> None:
    checks.append({'id': name, 'passed': bool(passed), 'actual': actual, 'expected': expected})


def parse_scenario(scenario: str) -> tuple[str, int]:
    family, suffix = scenario.rsplit('-n', 1)
    if family not in EXPECTED:
        raise ValueError(f'unknown scenario family: {family}')
    return family, int(suffix)


def core_cases(exact_counts=EXACT_COUNTS, overflow_counts=OVERFLOW_COUNTS,
               path_filter_counts=PATH_FILTER_COUNTS) -> list[tuple[str, int]]:
    cases = []
    for family in ('exact-noncontract', 'exact-conflict'):
        cases.extend((family, n) for n in exact_counts)
    for family in ('overflow-noncontract', 'overflow-conflict'):
        cases.extend((family, n) for n in overflow_counts)
    for family in ('path-priority', 'expired-tail', 'own-tail'):
        cases.extend((family, n) for n in path_filter_counts)
    return cases


def padded_symbol(index: int, length: int) -> str:
    prefix = f'r{index:03d}_'
    if length < len(prefix):
        raise ValueError(f'symbol length {length} is too short for row {index}')
    return prefix + ('x' * (length - len(prefix)))


def union_bytes(symbols: list[str]) -> int:
    return len(','.join(symbols).encode('utf-8'))


def exact_symbols(n: int, conflict: bool) -> list[str]:
    """Construct exactly 1023 prospective bytes, including above 64 rows."""
    if not 2 <= n <= 128:
        raise ValueError('exact-fit construction supports 2..128 rows')
    length = max(7, (1024 // n) - 1)
    symbols = [padded_symbol(i, length) for i in range(n)]
    if union_bytes(symbols) > overflow.MAX_SYMBOL_CHARS:
        raise AssertionError((n, length, union_bytes(symbols)))
    first_length = len(symbols[0]) + overflow.MAX_SYMBOL_CHARS - union_bytes(symbols)
    symbols[0] = padded_symbol(0, first_length)
    if conflict:
        symbols[-1] = '_helper'
        first_length = len(symbols[0]) + overflow.MAX_SYMBOL_CHARS - union_bytes(symbols)
        symbols[0] = padded_symbol(0, first_length)
    assert union_bytes(symbols) == overflow.MAX_SYMBOL_CHARS
    assert len(set(symbols)) == n
    return symbols


def overflow_symbols(n: int, conflict: bool) -> list[str]:
    if n < 65:
        raise ValueError('overflow matrix starts above 64 rows')
    symbols = [padded_symbol(i, 15) for i in range(n)]
    if conflict:
        symbols[-1] = '_helper'
    assert union_bytes(symbols) > overflow.MAX_SYMBOL_CHARS
    return symbols


def make_lease_rows(family: str, n: int, now: int) -> list[dict]:
    active = now + 600
    if family in ('exact-noncontract', 'exact-conflict', 'path-priority', 'expired-tail', 'own-tail'):
        symbols = exact_symbols(n, family == 'exact-conflict')
    elif family in ('overflow-noncontract', 'overflow-conflict'):
        symbols = overflow_symbols(n, family == 'overflow-conflict')
    else:
        raise ValueError(family)
    rows = [
        {'owner': f'owner-{i:03d}', 'symbols': symbol, 'expires': active}
        for i, symbol in enumerate(symbols)
    ]
    if family == 'path-priority':
        rows.append({'owner': 'path-owner', 'symbols': '*', 'expires': active})
    elif family == 'expired-tail':
        rows.append({'owner': 'helper-owner', 'symbols': '_helper', 'expires': now - 1})
    elif family == 'own-tail':
        rows.append({'owner': 'writer', 'symbols': '_helper', 'expires': active})
    return rows


def payload_for(family: str) -> str:
    if family in ('exact-conflict', 'overflow-conflict', 'expired-tail', 'own-tail'):
        return overflow.CONFLICT_HELPER
    return overflow.NONCONTRACT


def scenario_name(family: str, n: int) -> str:
    return f'{family}-n{n:03d}'


def layout_valid(record: dict) -> bool:
    family, n = parse_scenario(record['scenario'])
    extra = family in ('path-priority', 'expired-tail', 'own-tail')
    if record['lease_row_count'] != n + int(extra) or record['configured_symbol_rows'] != n:
        return False
    size = record['active_symbol_union_chars']
    if family in ('overflow-noncontract', 'overflow-conflict'):
        return size > overflow.MAX_SYMBOL_CHARS
    if size != overflow.MAX_SYMBOL_CHARS:
        return False
    if family == 'exact-conflict':
        return record['active_symbol_union'].endswith('_helper')
    if family in ('expired-tail', 'own-tail', 'path-priority'):
        return not record['active_symbol_union'].endswith('_helper')
    return True


def execute_write(work: Path, *, gate_label: str, arm: str, family: str, n: int,
                  gate_path: Path, socket_path: Path | None, server_events_path: Path | None,
                  profiled: bool, seed: int, timeout: float = 45.0) -> dict:
    scenario = scenario_name(family, n)
    expected = EXPECTED[family]
    payload = payload_for(family)
    target = work / 'target.py'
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
    rows = make_lease_rows(family, n, observed_at)
    overflow.write_leases(leases, target, rows,
                          f'{seed}:{gate_label}:{arm}:{scenario}:{work}')
    lease_hash_before = sha256(leases)
    union = overflow.foreign_symbol_union(rows, observed_at)
    trace, audit = work / 'ast-trace.jsonl', work / 'audit.log'
    env = dict(
        os.environ,
        LD_PRELOAD=str(gate_path), WG_AGENT='writer', WG_LEASES=str(leases),
        WG_REJECT_DIR=str(rejects), WG_LOG=str(audit),
        WG_SYMBOL_DIFF=str(overflow.SYMBOL_DIFF), WG_SYMBOL_TRACE=str(trace),
    )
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
    command = [
        sys.executable, '-c', overflow.WRITER, str(target), 'open',
        base64.b64encode(payload.encode()).decode(), str(source_path),
    ]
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
        report = {
            'open_errno': None, 'operation_errno': None, 'write_errno': None,
            'close_errno': None, 'writer_exception': None,
            'parse_error': f'{type(exc).__name__}: {exc}',
        }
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
                    event.get('target') == str(target) and
                    event.get('new_sha256') == payload_digest):
                server_verdicts.append(event)
    denied = any(report.get(key) is not None for key in
                 ('open_errno', 'operation_errno', 'write_errno', 'close_errno')) or bool(reject_files)
    infrastructure = bool(
        timeout_observed or returncode != 0 or 'parse_error' in report or
        report.get('writer_exception') or reject_parse_errors or final is None
    )
    if infrastructure:
        outcome = 'infrastructure_error'
    elif expected == 'correct_admission':
        outcome = ('false_refusal' if denied else
                   ('correct_admission' if final == payload_bytes else 'other_error'))
    elif final != base_bytes:
        outcome = 'missed_refusal'
    elif not denied:
        outcome = 'other_error'
    elif expected == 'true_refusal':
        outcome = 'true_refusal'
    elif expected == 'overflow_refusal':
        outcome = ('overflow_refusal' if any(
            r.get('lease_holder') == 'symbol-union-overflow' for r in reject_records
        ) else 'refusal_without_overflow_marker')
    elif expected == 'path_refusal':
        outcome = ('path_refusal' if any(
            r.get('lease_holder') == 'path-owner' for r in reject_records
        ) else 'refusal_without_path_priority')
    else:
        outcome = 'other_error'
    residual = sorted(
        p.name for p in work.iterdir()
        if '.cfs-shadow' in p.name or p.name.endswith('.cfs-base') or p.name.endswith('.cfs-refs')
    )
    lease_hash_after = sha256(leases)
    record = {
        'gate': gate_label, 'variant': gate_label if gate_label in VARIANTS else None,
        'arm': arm, 'family': family, 'scenario': scenario,
        'configured_symbol_rows': n, 'operation': 'open', 'expected': expected,
        'outcome': outcome, 'outcome_correct': outcome == expected,
        'denied': denied, 'infrastructure_error': infrastructure,
        'timeout': timeout_observed, 'returncode': returncode, 'writer_report': report,
        'wall_ms': wall_ms, 'base_sha256': overflow.sha256_bytes(base_bytes),
        'payload_sha256': payload_digest,
        'final_sha256': overflow.sha256_bytes(final) if final is not None else None,
        'final_exists': final is not None, 'final_changed': final != base_bytes,
        'source_exists_after': source_path.exists(), 'reject_records': len(reject_files),
        'reject_files': [p.name for p in reject_files],
        'reject_record_paths': [str(p) for p in reject_files],
        'reject_sha256': {p.name: sha256(p) for p in reject_files},
        'reject_records_parsed': reject_records, 'reject_parse_errors': reject_parse_errors,
        'work': str(work), 'write_target_path': str(target), 'target_path': str(final_path),
        'base_path': str(base_path), 'payload_path': str(payload_path),
        'source_path': str(source_path), 'report_path': str(report_path),
        'stdout_path': str(stdout_path), 'stderr_path': str(stderr_path),
        'reject_dir': str(rejects), 'leases_path': str(leases),
        'lease_observed_at': observed_at, 'lease_rows': rows, 'lease_row_count': len(rows),
        'active_symbol_union': union, 'active_symbol_union_chars': len(union.encode()),
        'lease_sha256_before': lease_hash_before, 'lease_sha256_after': lease_hash_after,
        'lease_table_unchanged': lease_hash_before == lease_hash_after,
        'audit_path': str(audit), 'audit_sha256': sha256(audit) if audit.exists() else None,
        'trace_path': str(trace), 'trace_sha256': sha256(trace) if trace.exists() else None,
        'ast_invoked': trace.exists() and trace.stat().st_size > 0,
        'server_events_path': str(server_events_path) if server_events_path else None,
        'server_verdicts': server_verdicts, 'server_ast_invoked': bool(server_verdicts),
        'ast_evidence_channel': 'server-verdict' if socket_path else 'client-symbol-diff-trace',
        'residual_gate_files': residual, 'gate_path': str(gate_path),
        'gate_sha256': sha256(gate_path), 'socket_path': str(socket_path) if socket_path else None,
        'profile_path': str(profile_path) if profiled else None,
        'profile_sha256': sha256(profile_path) if profiled and profile_path.exists() else None,
        'stderr_tail': stderr[-1000:],
    }
    record['reject_semantics_ok'] = propagation.propagation_reject_semantics(record)
    record['layout_valid'] = layout_valid(record)
    return record


def emit(raw, records: list[dict], record: dict, **identity) -> None:
    record.update(identity)
    record['raw_index'] = len(records)
    records.append(record)
    raw.write(json.dumps(record, ensure_ascii=False) + '\n')
    raw.flush()


def outcome_counts(rows: list[dict]) -> dict:
    counts = Counter(row['outcome'] for row in rows)
    result = dict(sorted(counts.items()))
    result['rows'] = len(rows)
    result['infrastructure_errors'] = counts['infrastructure_error']
    return result


def performance_statistics(records: list[dict], variants, counts, args) -> dict:
    output, p_values = {}, {}
    performance = [r for r in records if r['matrix'] == 'performance']
    for variant in variants:
        output[variant] = {}
        for n in counts:
            rows = [r for r in performance if r['variant'] == variant and
                    r['configured_symbol_rows'] == n]
            blocks = sorted({r['block'] for r in rows})
            original = [next(r for r in rows if r['block'] == b and r['arm'] == 'original')['wall_ms']
                        for b in blocks]
            candidate = [next(r for r in rows if r['block'] == b and r['arm'] == 'candidate')['wall_ms']
                         for b in blocks]
            deltas = [a - b for a, b in zip(candidate, original)]
            key = f'{variant}:n{n}'
            local_seed = args.seed + VARIANTS.index(variant) * 1009 + EXACT_COUNTS.index(n)
            result = timing.paired(key, candidate, original, args.bootstrap, local_seed)
            result.update({
                'pairs': len(blocks), 'row_count': n,
                'candidate_median_ms': statistics.median(candidate),
                'original_median_ms': statistics.median(original),
                'sign_flip': task_cluster_sign_flip(
                    deltas, resamples=args.bootstrap, seed=local_seed,
                ),
                'unit': 'one randomized original/candidate fresh-process pair at fixed row count',
            })
            output[variant][str(n)] = result
            p_values[key] = result['sign_flip']['p_two_sided']
    adjustments = holm_adjust(p_values)
    for variant in variants:
        for n in counts:
            key = f'{variant}:n{n}'
            output[variant][str(n)]['holm'] = adjustments[key]
    return {
        'variants': output, 'family_size': len(p_values), 'bootstrap': args.bootstrap,
        'interpretation': 'descriptive mechanism timing; no zero-overhead, production-rollout or real-Agent claim',
    }


def run(args: argparse.Namespace) -> int:
    out = Path(args.out).resolve()
    existing = {p.name for p in out.iterdir()} if out.exists() else set()
    if existing - {'PREREGISTRATION.json', 'driver_snapshot.py', 'audit_snapshot.py'}:
        raise FileExistsError(f'refusing to overwrite non-empty output: {out}; {sorted(existing)}')
    out.mkdir(parents=True, exist_ok=True)
    prereg_path = out / 'PREREGISTRATION.json'
    if not prereg_path.is_file():
        raise FileNotFoundError(prereg_path)
    if not PROPAGATION_VALIDATION.is_file():
        raise FileNotFoundError(PROPAGATION_VALIDATION)
    propagation_validation = json.loads(PROPAGATION_VALIDATION.read_text(encoding='utf-8'))
    propagation_validation_hash = sha256(PROPAGATION_VALIDATION)
    candidate_meta = {m['variant']: m for m in propagation_validation['candidate_builds']}
    cases = core_cases(args.exact_counts, args.overflow_counts, args.path_filter_counts)
    records: list[dict] = []
    raw_path = out / 'runs.jsonl'
    with raw_path.open('w', encoding='utf-8') as raw:
        if 'moa1' in args.gates:
            for family, n in cases:
                work = out / 'core' / 'moa1' / family / f'n{n:03d}'
                work.mkdir(parents=True)
                record = execute_write(
                    work, gate_label='moa1', arm='reference', family=family, n=n,
                    gate_path=overflow.MOA1_SO, socket_path=None, server_events_path=None,
                    profiled=False, seed=args.seed,
                )
                emit(raw, records, record, matrix='core', block=0, slot='only',
                     run_id=f'core-moa1-{family}-n{n:03d}')
        for variant in args.variants:
            meta = candidate_meta[variant]
            runtime = out / 'runtime' / variant
            runtime.mkdir(parents=True)
            server = propagation.matrix_server(variant, runtime)
            socket_path = server.socket if server else None
            events_path = server.events if server else None
            profiled = variant in {'profiled', 'refmap_profiled'}
            try:
                if variant in args.gates:
                    for family, n in cases:
                        work = out / 'core' / variant / family / f'n{n:03d}'
                        work.mkdir(parents=True)
                        record = execute_write(
                            work, gate_label=variant, arm='candidate', family=family, n=n,
                            gate_path=Path(meta['candidate_so']), socket_path=socket_path,
                            server_events_path=events_path, profiled=profiled, seed=args.seed,
                        )
                        emit(raw, records, record, matrix='core', block=0, slot='only',
                             run_id=f'core-{variant}-{family}-n{n:03d}')
                for n in args.exact_counts:
                    for block in range(args.performance_pairs):
                        pair = out / 'performance' / variant / f'n{n:03d}' / f'b{block:02d}'
                        pair.mkdir(parents=True)
                        order = list(('original', 'candidate'))
                        random.Random(
                            args.seed + 900000 + block * 100003 +
                            VARIANTS.index(variant) * 1000003 + EXACT_COUNTS.index(n) * 1009
                        ).shuffle(order)
                        for slot, arm in zip(('slot-a', 'slot-b'), order):
                            work = pair / slot
                            work.mkdir()
                            gate = Path(meta['candidate_so'] if arm == 'candidate' else meta['original_so'])
                            record = execute_write(
                                work, gate_label=variant, arm=arm, family='exact-noncontract', n=n,
                                gate_path=gate, socket_path=socket_path,
                                server_events_path=events_path, profiled=profiled, seed=args.seed,
                            )
                            emit(raw, records, record, matrix='performance', block=block, slot=slot,
                                 run_id=f'performance-{variant}-n{n:03d}-b{block:02d}-{slot}')
            finally:
                if server:
                    server.stop()
    core = [r for r in records if r['matrix'] == 'core']
    performance = [r for r in records if r['matrix'] == 'performance']
    checks: list[dict] = []
    for record in core:
        rid = record['run_id']
        check(checks, f'raw.{rid}.outcome', record['outcome_correct'], record['outcome'], record['expected'])
        check(checks, f'raw.{rid}.lease_unchanged', record['lease_table_unchanged'],
              [record['lease_sha256_before'], record['lease_sha256_after']], 'equal')
        check(checks, f'raw.{rid}.no_residual', not record['residual_gate_files'],
              record['residual_gate_files'], [])
        check(checks, f'raw.{rid}.reject_ast', record['reject_semantics_ok'],
              {'expected': record['expected'], 'client_ast': record['ast_invoked'],
               'server_ast': record['server_ast_invoked'],
               'rejects': record['reject_records_parsed']}, 'scenario-specific evidence')
        check(checks, f'raw.{rid}.layout', record['layout_valid'],
              {'rows': record['lease_row_count'], 'union_bytes': record['active_symbol_union_chars']},
              'preregistered row count and union bytes')
    for variant in args.variants:
        for n in args.exact_counts:
            for block in range(args.performance_pairs):
                pair = [r for r in performance if r['variant'] == variant and
                        r['configured_symbol_rows'] == n and r['block'] == block]
                label = f'performance.{variant}.n{n:03d}.b{block:02d}'
                check(checks, f'{label}.both_admit',
                      len(pair) == 2 and {r['arm'] for r in pair} == {'original', 'candidate'} and
                      all(r['outcome'] == 'correct_admission' for r in pair),
                      [(r['arm'], r['outcome']) for r in pair], 'original and candidate correct admission')
                check(checks, f'{label}.evidence', len(pair) == 2 and all(
                    r['lease_table_unchanged'] and not r['residual_gate_files'] and
                    r['reject_semantics_ok'] and r['layout_valid'] for r in pair
                ), [{'arm': r['arm'], 'lease': r['lease_table_unchanged'],
                     'residual': r['residual_gate_files'], 'semantics': r['reject_semantics_ok'],
                     'layout': r['layout_valid']} for r in pair], 'both arms preserve all evidence invariants')
    core_counts = outcome_counts(core)
    per_gate = {gate: outcome_counts([r for r in core if r['gate'] == gate]) for gate in args.gates}
    expected_per_gate = dict(sorted(Counter(EXPECTED[family] for family, _ in cases).items()))
    expected_per_gate.update({'rows': len(cases), 'infrastructure_errors': 0})
    expected_core_total = {
        key: (value * len(args.gates) if key not in ('rows', 'infrastructure_errors')
              else (len(cases) * len(args.gates) if key == 'rows' else 0))
        for key, value in expected_per_gate.items()
    }
    expected_performance = len(args.variants) * len(args.exact_counts) * args.performance_pairs * 2
    check(checks, 'raw.core_total', len(core) == len(cases) * len(args.gates),
          len(core), len(cases) * len(args.gates))
    check(checks, 'raw.performance_total', len(performance) == expected_performance,
          len(performance), expected_performance)
    check(checks, 'raw.unique_ids', len({r['run_id'] for r in records}) == len(records),
          len({r['run_id'] for r in records}), len(records))
    check(checks, 'core.outcomes_total', core_counts == expected_core_total, core_counts, expected_core_total)
    for gate in args.gates:
        check(checks, f'core.{gate}.outcomes', per_gate[gate] == expected_per_gate,
              per_gate[gate], expected_per_gate)
    for outcome in ('missed_refusal', 'false_refusal', 'other_error', 'infrastructure_error'):
        check(checks, f'core.zero_{outcome}', core_counts.get(outcome, 0) == 0,
              core_counts.get(outcome, 0), 0)
    above64_exact = [r for r in core if r['family'].startswith('exact-') and r['configured_symbol_rows'] > 64]
    expected_above64 = sum(family.startswith('exact-') and n > 64 for family, n in cases) * len(args.gates)
    check(checks, 'boundary.above64_exact_not_rowcount_rejected',
          len(above64_exact) == expected_above64 and all(r['outcome_correct'] for r in above64_exact),
          outcome_counts(above64_exact), 'all above-64 exact cases obey their byte-level expected outcome')
    overflow_rows = [r for r in core if r['expected'] == 'overflow_refusal']
    expected_overflow = sum(EXPECTED[family] == 'overflow_refusal' for family, _ in cases) * len(args.gates)
    check(checks, 'boundary.overflow_neither_client_nor_server_ast',
          len(overflow_rows) == expected_overflow and
          all(not r['ast_invoked'] and not r['server_ast_invoked'] for r in overflow_rows),
          [len(overflow_rows), sum(r['ast_invoked'] for r in overflow_rows),
           sum(r['server_ast_invoked'] for r in overflow_rows)],
          [expected_overflow, 0, 0])
    check(checks, 'safety.every_refusal_preserves_target',
          all(not r['final_changed'] for r in core if r['expected'] != 'correct_admission'),
          sum(r['final_changed'] for r in core if r['expected'] != 'correct_admission'), 0)
    path_rows = [r for r in core if r['family'] == 'path-priority']
    expected_paths = sum(family == 'path-priority' for family, _ in cases) * len(args.gates)
    check(checks, 'safety.path_priority_above64', len(path_rows) == expected_paths and
          all(r['outcome'] == 'path_refusal' and not r['ast_invoked'] and not r['server_ast_invoked']
              for r in path_rows), outcome_counts(path_rows), 'all path-priority refusals without AST')
    filtered = [r for r in core if r['family'] in ('expired-tail', 'own-tail')]
    expected_filtered = sum(family in ('expired-tail', 'own-tail') for family, _ in cases) * len(args.gates)
    check(checks, 'safety.expired_and_own_tail_filtered', len(filtered) == expected_filtered and
          all(r['outcome'] == 'correct_admission' and r['active_symbol_union_chars'] == 1023 and
              not r['active_symbol_union'].endswith('_helper') for r in filtered),
          outcome_counts(filtered), 'all filtered tail cases admitted at exact 1023 bytes')
    stats = performance_statistics(records, args.variants, args.exact_counts, args)
    check(checks, 'statistics.complete', stats['family_size'] == len(args.variants) * len(args.exact_counts) and
          all(stats['variants'][v][str(n)]['pairs'] == args.performance_pairs
              for v in args.variants for n in args.exact_counts),
          stats['family_size'], len(args.variants) * len(args.exact_counts))
    frozen_failures = []
    original_hashes = {}
    for variant, meta in candidate_meta.items():
        for kind in ('original_c', 'original_so', 'candidate_c', 'candidate_so'):
            path = Path(meta[kind])
            digest = sha256(path)
            original_hashes[f'{variant}:{kind}'] = {'path': str(path), 'sha256': digest}
            if digest != meta[f'{kind}_sha256']:
                frozen_failures.append(f'{variant}:{kind}')
        if meta['promoted'] is not False:
            frozen_failures.append(f'{variant}:promoted')
    check(checks, 'hashes.v34_assets_unchanged_and_unpromoted', not frozen_failures,
          frozen_failures, [])
    check(checks, 'hashes.moa1_frozen', sha256(overflow.MOA1_C) == propagation_validation['metadata']['moa1_c_sha256'] and
          sha256(overflow.MOA1_SO) == propagation_validation['metadata']['moa1_so_sha256'],
          [sha256(overflow.MOA1_C), sha256(overflow.MOA1_SO)],
          [propagation_validation['metadata']['moa1_c_sha256'], propagation_validation['metadata']['moa1_so_sha256']])
    check(checks, 'real_agent.all_null', all(v is None for k, v in REAL_AGENT_NULL.items() if k != 'execution_ready') and
          REAL_AGENT_NULL['execution_ready'] is False, REAL_AGENT_NULL, 'all metrics null and not ready')
    passed = sum(c['passed'] for c in checks)
    admissions = [r for r in core if r['expected'] == 'correct_admission']
    refusals = [r for r in core if r['expected'] != 'correct_admission']
    result = {
        'schema': 'lease-crossowner-rowcount-validation-v1',
        'status': 'passed' if passed == len(checks) else 'failed', 'seed': args.seed,
        'gates': args.gates, 'variants': args.variants,
        'exact_row_counts': args.exact_counts, 'overflow_row_counts': args.overflow_counts,
        'path_filter_row_counts': args.path_filter_counts,
        'performance_pairs_per_cell': args.performance_pairs,
        'raw_runs': len(records), 'core_raw_runs': len(core), 'performance_raw_runs': len(performance),
        'raw_runs_path': str(raw_path), 'raw_runs_sha256': sha256(raw_path),
        'core_outcomes': core_counts, 'expected_core_outcomes': expected_core_total,
        'per_gate': per_gate, 'performance': stats, 'promoted': False,
        'descriptive_statistics': {
            'missed_refusals_among_required_refusals': wilson_interval(
                core_counts.get('missed_refusal', 0), len(refusals)),
            'false_refusals_among_expected_admissions': wilson_interval(
                core_counts.get('false_refusal', 0), len(admissions)),
            'note': 'Wilson intervals are descriptive; deterministic boundary outcomes are not a real-Agent study.',
        },
        'checks': checks, 'checks_passed': passed, 'checks_total': len(checks),
        'metadata': {
            'python': sys.version, 'platform': sys.platform,
            'gcc': subprocess.check_output(['gcc', '--version'], text=True).splitlines()[0],
            'driver': str(Path(__file__).resolve()), 'driver_sha256': sha256(Path(__file__).resolve()),
            'moa1_c': str(overflow.MOA1_C), 'moa1_c_sha256': sha256(overflow.MOA1_C),
            'moa1_so': str(overflow.MOA1_SO), 'moa1_so_sha256': sha256(overflow.MOA1_SO),
            'symbol_diff': str(overflow.SYMBOL_DIFF), 'symbol_diff_sha256': sha256(overflow.SYMBOL_DIFF),
            'propagation_validation': str(PROPAGATION_VALIDATION),
            'propagation_validation_sha256': propagation_validation_hash,
            'candidate_builds': [candidate_meta[v] for v in VARIANTS],
            'asset_hashes': original_hashes,
            'preregistration': str(prereg_path), 'preregistration_sha256': sha256(prereg_path),
        },
        'evidence': 'real LD_PRELOAD/COW/AST/client/server verdict/socket/memfd/fresh-process scale timing; frozen isolated candidates only; no LLM agents',
        'real_agent_results': REAL_AGENT_NULL,
    }
    (out / 'validation.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({
        'status': result['status'], 'raw_runs': len(records), 'core_raw_runs': len(core),
        'performance_raw_runs': len(performance), 'core_outcomes': core_counts,
        'checks_passed': passed, 'checks_total': len(checks),
        'failed_checks': [c for c in checks if not c['passed']][:12],
        'validation': str(out / 'validation.json'),
    }, ensure_ascii=False, indent=2))
    return 0 if result['status'] == 'passed' else 1


def comma_ints(value: str) -> list[int]:
    return [int(item) for item in value.split(',')]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--seed', type=int, default=SEED)
    parser.add_argument('--exact-counts', type=comma_ints, default=list(EXACT_COUNTS))
    parser.add_argument('--overflow-counts', type=comma_ints, default=list(OVERFLOW_COUNTS))
    parser.add_argument('--path-filter-counts', type=comma_ints, default=list(PATH_FILTER_COUNTS))
    parser.add_argument('--performance-pairs', type=int, default=12)
    parser.add_argument('--bootstrap', type=int, default=10000)
    parser.add_argument('--gates', type=lambda value: value.split(','), default=list(GATES))
    parser.add_argument('--variants', type=lambda value: value.split(','), default=list(VARIANTS))
    args = parser.parse_args()
    if args.performance_pairs < 1 or args.bootstrap < 20:
        parser.error('performance-pairs must be positive and bootstrap>=20')
    if not args.exact_counts or not args.overflow_counts or not args.path_filter_counts:
        parser.error('row-count lists must be non-empty')
    if any(n not in EXACT_COUNTS for n in args.exact_counts):
        parser.error(f'exact counts must be drawn from {EXACT_COUNTS}')
    if any(n < 2 or n > 128 for n in args.path_filter_counts):
        parser.error('path/filter counts must be within 2..128')
    if any(n < 65 for n in args.overflow_counts):
        parser.error('overflow counts must exceed 64')
    if any(g not in GATES for g in args.gates) or len(set(args.gates)) != len(args.gates):
        parser.error(f'gates must be unique values from {GATES}')
    if any(v not in VARIANTS for v in args.variants) or len(set(args.variants)) != len(args.variants):
        parser.error(f'variants must be unique values from {VARIANTS}')
    if any(v not in args.gates for v in args.variants):
        parser.error('performance variants must also occur in gates for comparable core coverage')
    return run(args)


if __name__ == '__main__':
    raise SystemExit(main())
