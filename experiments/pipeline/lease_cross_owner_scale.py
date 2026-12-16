"""Cross-owner lease aggregation, TTL and error-accounting experiment (MOA1).

The baseline is the frozen v0.31 first-active-foreign-row gate. The independent
MOA1 arm scans all active foreign rows, gives whole-path leases priority and
passes the union of symbol claims to the AST differ. Every outcome is grounded
in a real writer process, reject records and final target bytes. No LLM agent is
executed and no real-agent metric is populated.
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

from cfs.symbol import symbol_lease_table as lease_store
from pipeline.agent_study_statistics import (
    holm_adjust,
    task_cluster_bootstrap,
    task_cluster_sign_flip,
    wilson_interval,
)
from pipeline.granularity import BASE

SEED = 20261208
SCALES = (1, 2, 4, 8, 16, 32, 64)
SCENARIOS = ('path_after_symbols', 'last_symbol_conflict', 'unleased_contract')
ARMS = ('baseline', 'crossowner')
BASELINE_SO = ROOT / 'tests' / 'fixtures' / 'crossowner_v31' / 'writegate_symbol.so'
BASELINE_C = BASELINE_SO.with_suffix('.c')
CROSSOWNER_SO = ROOT / 'cfs' / 'symbol' / 'writegate_symbol_crossowner.so'
CROSSOWNER_C = CROSSOWNER_SO.with_suffix('.c')
SYMBOL_DIFF = ROOT / 'cfs' / 'symbol' / 'symbol_diff.py'
STORE = ROOT / 'cfs' / 'symbol' / 'symbol_lease_table.py'

CONFLICT_API = BASE.replace('def api(a, b):', 'def api(a, b, c):')
CONFLICT_HELPER = BASE.replace('def _helper(x):', 'def _helper(x, y):')
NONCONTRACT = BASE.replace('return a + b', 'return b + a')
PAYLOADS = {
    'path_after_symbols': NONCONTRACT,
    'last_symbol_conflict': CONFLICT_HELPER,
    'unleased_contract': CONFLICT_API,
}
EXPECTED = {
    'path_after_symbols': 'deny',
    'last_symbol_conflict': 'deny',
    'unleased_contract': 'admit',
}
REAL_AGENT_NULL = {'CIR': None, 'Delta': None, 'Pi': None, 'Pi_obs': None,
                   'wall': None, 'tail': None, 'throughput': None, 'tokens': None}

WRITER = r'''
import base64, json, os, sys
path, encoded = sys.argv[1:]
payload = base64.b64decode(encoded)
report = {'open_errno': None, 'write_errno': None, 'close_errno': None}
try:
    fd = os.open(path, os.O_WRONLY | os.O_TRUNC)
except OSError as exc:
    report['open_errno'] = exc.errno
else:
    try:
        view = memoryview(payload)
        while view:
            written = os.write(fd, view)
            view = view[written:]
    except OSError as exc:
        report['write_errno'] = exc.errno
    try:
        os.close(fd)
    except OSError as exc:
        report['close_errno'] = exc.errno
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


def gate_for(arm: str) -> Path:
    return BASELINE_SO if arm == 'baseline' else CROSSOWNER_SO


def check(checks: list[dict], name: str, passed: bool, actual, expected) -> None:
    checks.append({'id': name, 'passed': bool(passed), 'actual': actual, 'expected': expected})


def scale_leases(scenario: str, scale: int) -> list[tuple[str, str]]:
    unrelated = [(f'owner-{i:03d}', f'unused_{i:03d}') for i in range(scale - 1)]
    if scenario == 'path_after_symbols':
        return unrelated + [('path-owner', '*')]
    if scenario == 'last_symbol_conflict':
        return unrelated + [('helper-owner', '_helper')]
    return unrelated + [(f'owner-{scale - 1:03d}', f'unused_{scale - 1:03d}')]


def write_lease_tsv(path: Path, target: Path, rows: list[tuple[str, str]], expires: int,
                    token_prefix: str) -> None:
    with path.open('w', encoding='utf-8') as handle:
        for index, (owner, symbols) in enumerate(rows):
            token = hashlib.sha256(f'{token_prefix}:{index}:{owner}:{symbols}'.encode()).hexdigest()[:24]
            handle.write(f'{target}\t{owner}\t{expires}\t{token}\t{symbols}\n')
        handle.flush()
        os.fsync(handle.fileno())


def execute_write(work: Path, arm: str, expected: str, payload: str, *,
                  timeout: float = 30.0, artifact_label: str | None = None) -> dict:
    """Execute one writer and freeze every artifact needed for a later audit."""
    target = work / 'target.py'
    artifacts = work / artifact_label if artifact_label else work
    artifacts.mkdir(parents=True, exist_ok=True)
    base_path = artifacts / 'base.py'
    payload_path = artifacts / 'payload.py'
    final_snapshot = artifacts / 'final-target.py'
    report_path = artifacts / 'writer-report.json'
    stdout_path = artifacts / 'writer.stdout'
    stderr_path = artifacts / 'writer.stderr'
    rejects = work / 'rejects'
    rejects.mkdir(parents=True, exist_ok=True)
    base_path.write_text(BASE, encoding='utf-8')
    payload_path.write_text(payload, encoding='utf-8')
    target.write_text(BASE, encoding='utf-8')
    before = set(rejects.glob('*.json'))
    env = dict(os.environ,
               LD_PRELOAD=str(gate_for(arm)),
               WG_AGENT='writer',
               WG_LEASES=str(work / 'leases.tsv'),
               WG_REJECT_DIR=str(rejects),
               WG_LOG=str(work / 'audit.log'),
               WG_SYMBOL_DIFF=str(SYMBOL_DIFF))
    env.pop('WG_SYMBOL_SOCKET', None)
    env.pop('WG_DENY', None)
    command = [sys.executable, '-c', WRITER, str(target),
               base64.b64encode(payload.encode()).decode()]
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
        report = {'open_errno': None, 'write_errno': None, 'close_errno': None}
        report['parse_error'] = f'{type(exc).__name__}: {exc}'
    report_path.write_text(json.dumps(report, indent=2), encoding='utf-8')
    final = target.read_bytes() if target.exists() else None
    if final is not None:
        final_snapshot.write_bytes(final)
    base_bytes = BASE.encode()
    payload_bytes = payload.encode()
    new_rejects = sorted(set(rejects.glob('*.json')) - before)
    denied = any(report.get(key) is not None for key in ('open_errno', 'write_errno', 'close_errno')) or bool(new_rejects)
    infrastructure = bool(timeout_observed or returncode != 0 or 'parse_error' in report or final is None)
    if infrastructure:
        outcome = 'infrastructure_error'
    elif expected == 'deny':
        if denied and final == base_bytes:
            outcome = 'true_refusal'
        elif final != base_bytes:
            outcome = 'missed_refusal'
        else:
            outcome = 'other_error'
    else:
        if denied:
            outcome = 'false_refusal'
        elif final == payload_bytes:
            outcome = 'correct_admission'
        else:
            outcome = 'other_error'
    return {
        'arm': arm,
        'expected': expected,
        'outcome': outcome,
        'outcome_correct': outcome in ('true_refusal', 'correct_admission'),
        'denied': denied,
        'infrastructure_error': infrastructure,
        'timeout': timeout_observed,
        'returncode': returncode,
        'writer_report': report,
        'wall_ms': wall_ms,
        'base_sha256': sha256_bytes(base_bytes),
        'payload_sha256': sha256_bytes(payload_bytes),
        'final_sha256': sha256_bytes(final) if final is not None else None,
        'final_changed': final != base_bytes if final is not None else None,
        'reject_records': len(new_rejects),
        'reject_files': [p.name for p in new_rejects],
        'reject_sha256': {p.name: sha256(p) for p in new_rejects},
        'work': str(work),
        'artifact_dir': str(artifacts),
        'write_target_path': str(target),
        'target_path': str(final_snapshot),
        'base_path': str(base_path),
        'payload_path': str(payload_path),
        'leases_path': str(work / 'leases.tsv'),
        'report_path': str(report_path),
        'reject_dir': str(rejects),
        'stdout_path': str(stdout_path),
        'stderr_path': str(stderr_path),
        'gate_path': str(gate_for(arm)),
        'gate_sha256': sha256(gate_for(arm)),
        'stderr_tail': stderr[-1000:],
    }


def emit(raw, records: list[dict], record: dict) -> None:
    record['raw_index'] = len(records)
    records.append(record)
    raw.write(json.dumps(record, ensure_ascii=False) + '\n')
    raw.flush()


def run_scale_pair(out: Path, raw, records: list[dict], *, block: int, scale: int,
                   scenario: str, seed: int) -> None:
    pair = out / 'scale' / f'b{block:02d}' / f'n{scale:02d}' / scenario
    pair.mkdir(parents=True, exist_ok=False)
    order = list(ARMS)
    random.Random(seed + block * 100003 + scale * 1009 + SCENARIOS.index(scenario)).shuffle(order)
    expires = int(time.time()) + 600
    for slot, arm in zip(('slot-a', 'slot-b'), order):
        work = pair / slot
        work.mkdir()
        target = work / 'target.py'
        rows = scale_leases(scenario, scale)
        write_lease_tsv(work / 'leases.tsv', target, rows, expires,
                        f'{seed}:{block}:{scale}:{scenario}')
        record = execute_write(work, arm, EXPECTED[scenario], PAYLOADS[scenario])
        record.update({
            'run_id': f'scale-b{block:02d}-n{scale:02d}-{scenario}-{slot}',
            'matrix': 'scale', 'block': block, 'scale': scale,
            'scenario': scenario, 'phase': 'single', 'slot': slot,
            'lease_rows': len(rows), 'lease_expires': expires,
            'lease_order': [{'owner': owner, 'symbols': symbols} for owner, symbols in rows],
        })
        emit(raw, records, record)


def run_ttl_pair(out: Path, raw, records: list[dict], *, block: int, seed: int,
                 ttl_seconds: int) -> list[dict]:
    pair = out / 'ttl' / f'b{block:02d}'
    pair.mkdir(parents=True, exist_ok=False)
    order = list(ARMS)
    random.Random(seed + 900000 + block).shuffle(order)
    sides = {}
    for slot, arm in zip(('slot-a', 'slot-b'), order):
        work = pair / slot
        work.mkdir()
        target = work / 'target.py'
        leases = work / 'leases.tsv'
        lease_store.LEASE_FILE = str(leases)
        lease_store.LOCK_FILE = str(leases) + '.lock'
        first = lease_store.acquire(str(target), 'ttl-owner-0', ttl_seconds, 'unused_000')
        second = lease_store.acquire(str(target), 'ttl-owner-1', ttl_seconds, '_helper')
        rows = lease_store._read()
        expires = max(row['expires'] for row in rows)
        exact = lease_store.check(str(target), 'writer', now=expires) is None
        record = execute_write(work, arm, 'deny', CONFLICT_HELPER, artifact_label='early')
        record.update({
            'run_id': f'ttl-b{block:02d}-early-{slot}', 'matrix': 'ttl',
            'block': block, 'scale': 2, 'scenario': 'ttl_two_symbols',
            'phase': 'early', 'slot': slot, 'lease_rows': len(rows),
            'lease_expires': expires, 'ttl_exact_boundary_expired': exact,
            'second_token_sha256': sha256_bytes(second.encode()),
        })
        emit(raw, records, record)
        sides[arm] = {'slot': slot, 'work': work, 'expires': expires,
                      'first_token': first, 'second_token': second,
                      'rows_after_acquire': len(rows), 'exact': exact}
    wait_s = max(0.0, max(side['expires'] for side in sides.values()) - time.time() + 0.10)
    time.sleep(wait_s)
    for arm in ARMS:
        side = sides[arm]
        work = side['work']
        record = execute_write(work, arm, 'admit', CONFLICT_HELPER, artifact_label='late')
        lease_store.LEASE_FILE = str(work / 'leases.tsv')
        lease_store.LOCK_FILE = str(work / 'leases.tsv') + '.lock'
        expired_release = lease_store.release(str(work / 'target.py'), 'ttl-owner-1',
                                              token=side['second_token'])
        record.update({
            'run_id': f"ttl-b{block:02d}-late-{side['slot']}", 'matrix': 'ttl',
            'block': block, 'scale': 2, 'scenario': 'ttl_two_symbols',
            'phase': 'late', 'slot': side['slot'], 'lease_rows': 2,
            'lease_expires': side['expires'], 'ttl_wait_s': wait_s,
            'expired_release': expired_release,
        })
        emit(raw, records, record)
        side['expired_release'] = expired_release
        side['late_run_id'] = record['run_id']
    return [{'block': block, 'arm': arm,
             'rows_after_acquire': sides[arm]['rows_after_acquire'],
             'expires': sides[arm]['expires'],
             'exact_boundary_expired': sides[arm]['exact'],
             'expired_release': sides[arm]['expired_release'],
             'wait_s': wait_s,
             'second_token_sha256': sha256_bytes(sides[arm]['second_token'].encode())}
            for arm in ARMS]


def confusion(records: list[dict]) -> dict:
    counts = Counter(row['outcome'] for row in records)
    expected_deny = sum(row['expected'] == 'deny' for row in records)
    expected_admit = sum(row['expected'] == 'admit' for row in records)
    missed = counts['missed_refusal']
    false = counts['false_refusal']
    return {
        'rows': len(records),
        'expected_deny': expected_deny,
        'expected_admit': expected_admit,
        'true_refusals': counts['true_refusal'],
        'missed_refusals': missed,
        'false_refusals': false,
        'correct_admissions': counts['correct_admission'],
        'other_errors': counts['other_error'],
        'infrastructure_errors': counts['infrastructure_error'],
        'missed_refusal_rate': missed / expected_deny if expected_deny else None,
        'false_refusal_rate': false / expected_admit if expected_admit else None,
        'missed_refusal_wilson95_descriptive': wilson_interval(missed, expected_deny),
        'false_refusal_wilson95_descriptive': wilson_interval(false, expected_admit),
        'outcome_counts': dict(sorted(counts.items())),
    }


def scale_summaries(records: list[dict]) -> list[dict]:
    rows = []
    for arm in ARMS:
        for scale in SCALES:
            selected = [r for r in records if r['arm'] == arm and r['matrix'] == 'scale'
                        and r['scale'] == scale]
            rows.append({'arm': arm, 'scale': scale, **confusion(selected),
                         'wall_ms_median': statistics.median(r['wall_ms'] for r in selected)})
    return rows


def paired_analysis(records: list[dict], resamples: int, seed: int) -> dict:
    performance = []
    p_values = {}
    for scale in SCALES:
        effects = []
        baseline_walls = []
        crossowner_walls = []
        for block in sorted({r['block'] for r in records if r['matrix'] == 'scale'}):
            pair = [r for r in records if r['matrix'] == 'scale' and r['scale'] == scale
                    and r['scenario'] == 'unleased_contract' and r['block'] == block]
            by_arm = {r['arm']: r for r in pair}
            if set(by_arm) != set(ARMS):
                raise ValueError(f'incomplete performance pair scale={scale} block={block}')
            baseline_walls.append(by_arm['baseline']['wall_ms'])
            crossowner_walls.append(by_arm['crossowner']['wall_ms'])
            effects.append(by_arm['crossowner']['wall_ms'] - by_arm['baseline']['wall_ms'])
        bootstrap = task_cluster_bootstrap(effects, resamples=resamples, seed=seed + scale)
        sign = task_cluster_sign_flip(effects, resamples=resamples, seed=seed + scale)
        p_values[str(scale)] = sign['p_two_sided']
        performance.append({
            'scale': scale, 'blocks': len(effects),
            'baseline_wall_ms_mean': statistics.fmean(baseline_walls),
            'crossowner_wall_ms_mean': statistics.fmean(crossowner_walls),
            'baseline_wall_ms_median': statistics.median(baseline_walls),
            'crossowner_wall_ms_median': statistics.median(crossowner_walls),
            'crossowner_minus_baseline_ms': bootstrap['estimate'],
            'ci95_percentile': bootstrap['ci95_percentile'],
            'raw_p_two_sided': sign['p_two_sided'],
            'block_effects_ms': effects,
        })
    adjusted = holm_adjust(p_values)
    for row in performance:
        row['holm'] = adjusted[str(row['scale'])]
    safety_effects = []
    block_rates = []
    for block in sorted({r['block'] for r in records}):
        by_arm = {}
        for arm in ARMS:
            selected = [r for r in records if r['block'] == block and r['arm'] == arm
                        and r['expected'] == 'deny']
            rate = sum(r['outcome'] == 'missed_refusal' for r in selected) / len(selected)
            by_arm[arm] = rate
        safety_effects.append(by_arm['crossowner'] - by_arm['baseline'])
        block_rates.append({'block': block, **by_arm,
                            'crossowner_minus_baseline': safety_effects[-1]})
    safety_boot = task_cluster_bootstrap(safety_effects, resamples=resamples, seed=seed + 9000)
    safety_sign = task_cluster_sign_flip(safety_effects, resamples=resamples, seed=seed + 9000)
    return {
        'performance': performance,
        'performance_family': '7 scale-specific sign-flip p-values with Holm correction',
        'primary_safety': {
            'endpoint': 'missed-refusal proportion, crossowner minus baseline',
            'blocks': len(safety_effects),
            'effect': safety_boot['estimate'],
            'ci95_percentile': safety_boot['ci95_percentile'],
            'p_two_sided': safety_sign['p_two_sided'],
            'resamples': resamples,
            'seed': seed + 9000,
            'block_rates': block_rates,
        },
    }


def run(args: argparse.Namespace) -> int:
    out = Path(args.out).resolve()
    existing = {p.name for p in out.iterdir()} if out.exists() else set()
    if existing - {'PREREGISTRATION.json', 'FORMAL_02_PLAN.json'}:
        raise FileExistsError(f'refusing to overwrite non-empty output: {out}; {sorted(existing)}')
    out.mkdir(parents=True, exist_ok=True)
    for path in (BASELINE_SO, BASELINE_C, CROSSOWNER_SO, CROSSOWNER_C, STORE, SYMBOL_DIFF):
        if not path.exists():
            raise FileNotFoundError(path)
    records: list[dict] = []
    ttl_metadata: list[dict] = []
    raw_path = out / 'runs.jsonl'
    with raw_path.open('w', encoding='utf-8') as raw:
        for block in range(args.blocks):
            for scale in SCALES:
                for scenario in SCENARIOS:
                    run_scale_pair(out, raw, records, block=block, scale=scale,
                                   scenario=scenario, seed=args.seed)
        for block in range(args.ttl_blocks):
            ttl_metadata.extend(run_ttl_pair(out, raw, records, block=block,
                                             seed=args.seed, ttl_seconds=args.ttl_seconds))
    by_arm = {arm: confusion([r for r in records if r['arm'] == arm]) for arm in ARMS}
    analysis = paired_analysis(records, args.resamples, args.seed)
    checks: list[dict] = []
    for record in records:
        if record['arm'] == 'crossowner':
            check(checks, f"raw.{record['run_id']}.outcome", record['outcome_correct'],
                  {'outcome': record['outcome'], 'expected': record['expected'],
                   'returncode': record['returncode'], 'stderr_tail': record['stderr_tail']},
                  'true_refusal' if record['expected'] == 'deny' else 'correct_admission')
    for row in ttl_metadata:
        if row['arm'] != 'crossowner':
            continue
        prefix = f"ttl.b{row['block']:02d}"
        check(checks, prefix + '.two_rows_preserved', row['rows_after_acquire'] == 2,
              row['rows_after_acquire'], 2)
        check(checks, prefix + '.exact_boundary_expired', row['exact_boundary_expired'],
              row['exact_boundary_expired'], True)
        check(checks, prefix + '.expired_release_rejected', row['expired_release'] is False,
              row['expired_release'], False)
    expected_total = args.blocks * len(SCALES) * len(SCENARIOS) * 2 + args.ttl_blocks * 4
    check(checks, 'raw.expected_total', len(records) == expected_total, len(records), expected_total)
    check(checks, 'raw.unique_ids', len({r['run_id'] for r in records}) == len(records),
          len({r['run_id'] for r in records}), len(records))
    check(checks, 'raw.equal_arm_rows', len({sum(r['arm'] == arm for r in records) for arm in ARMS}) == 1,
          {arm: sum(r['arm'] == arm for r in records) for arm in ARMS}, 'equal')
    check(checks, 'crossowner.zero_missed_refusals', by_arm['crossowner']['missed_refusals'] == 0,
          by_arm['crossowner']['missed_refusals'], 0)
    check(checks, 'crossowner.zero_false_refusals', by_arm['crossowner']['false_refusals'] == 0,
          by_arm['crossowner']['false_refusals'], 0)
    check(checks, 'crossowner.zero_other_errors', by_arm['crossowner']['other_errors'] == 0,
          by_arm['crossowner']['other_errors'], 0)
    check(checks, 'crossowner.zero_infrastructure_errors', by_arm['crossowner']['infrastructure_errors'] == 0,
          by_arm['crossowner']['infrastructure_errors'], 0)
    check(checks, 'baseline.detector_has_sensitivity', by_arm['baseline']['missed_refusals'] > 0,
          by_arm['baseline']['missed_refusals'], '>0')
    primary = analysis['primary_safety']
    check(checks, 'statistics.safety_ci_excludes_zero', primary['ci95_percentile'][1] < 0,
          primary['ci95_percentile'], 'upper<0')
    check(checks, 'statistics.safety_permutation_significant', primary['p_two_sided'] < 0.05,
          primary['p_two_sided'], '<0.05')
    check(checks, 'statistics.performance_pairs',
          all(row['blocks'] == args.blocks for row in analysis['performance']),
          [row['blocks'] for row in analysis['performance']], [args.blocks] * len(SCALES))
    check(checks, 'statistics.holm_complete',
          all(row['holm']['adjusted_p'] is not None for row in analysis['performance']),
          [row['holm'] for row in analysis['performance']], 'seven adjusted p-values')
    check(checks, 'hashes.gate_binaries_differ', sha256(BASELINE_SO) != sha256(CROSSOWNER_SO),
          [sha256(BASELINE_SO), sha256(CROSSOWNER_SO)], 'distinct')
    check(checks, 'real_agent.all_null', all(v is None for v in REAL_AGENT_NULL.values()),
          REAL_AGENT_NULL, 'all null')
    passed = sum(c['passed'] for c in checks)
    result = {
        'schema': 'lease-cross-owner-scale-validation-v1',
        'status': 'passed' if passed == len(checks) else 'failed',
        'seed': args.seed, 'blocks': args.blocks, 'ttl_blocks': args.ttl_blocks,
        'ttl_seconds': args.ttl_seconds, 'scales': list(SCALES), 'scenarios': list(SCENARIOS),
        'resamples': args.resamples,
        'raw_runs': len(records), 'raw_runs_path': str(raw_path), 'raw_runs_sha256': sha256(raw_path),
        'by_arm': by_arm, 'scale_summaries': scale_summaries(records),
        'analysis': analysis, 'ttl': ttl_metadata,
        'checks': checks, 'checks_passed': passed, 'checks_total': len(checks),
        'baseline_excluded_from_formal_counts': True,
        'metadata': {
            'python': sys.version,
            'platform': sys.platform,
            'gcc': subprocess.check_output(['gcc', '--version'], text=True).splitlines()[0],
            'baseline_c': str(BASELINE_C), 'baseline_c_sha256': sha256(BASELINE_C),
            'baseline_so': str(BASELINE_SO), 'baseline_so_sha256': sha256(BASELINE_SO),
            'crossowner_c': str(CROSSOWNER_C), 'crossowner_c_sha256': sha256(CROSSOWNER_C),
            'crossowner_so': str(CROSSOWNER_SO), 'crossowner_so_sha256': sha256(CROSSOWNER_SO),
            'store': str(STORE), 'store_sha256': sha256(STORE),
            'symbol_diff': str(SYMBOL_DIFF), 'symbol_diff_sha256': sha256(SYMBOL_DIFF),
            'driver': str(Path(__file__).resolve()), 'driver_sha256': sha256(Path(__file__).resolve()),
        },
        'evidence': 'real LD_PRELOAD writer processes and final-byte mechanism measurement; frozen-gate ablation; no LLM agents',
        'real_agent_results': REAL_AGENT_NULL,
    }
    (out / 'validation.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n',
                                         encoding='utf-8')
    print(json.dumps({'status': result['status'], 'raw_runs': len(records),
                      'checks_passed': passed, 'checks_total': len(checks),
                      'baseline': by_arm['baseline'], 'crossowner': by_arm['crossowner'],
                      'primary_safety': primary,
                      'performance': [{k: v for k, v in row.items() if k != 'block_effects_ms'}
                                      for row in analysis['performance']],
                      'validation': str(out / 'validation.json')}, ensure_ascii=False, indent=2))
    return 0 if result['status'] == 'passed' else 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--blocks', type=int, default=12)
    parser.add_argument('--ttl-blocks', type=int, default=4)
    parser.add_argument('--ttl-seconds', type=int, default=2)
    parser.add_argument('--seed', type=int, default=SEED)
    parser.add_argument('--resamples', type=int, default=10000)
    args = parser.parse_args()
    if args.blocks < 1 or args.ttl_blocks < 1 or args.ttl_seconds < 1 or args.resamples < 100:
        parser.error('blocks, ttl-blocks, ttl-seconds must be positive; resamples>=100')
    return run(args)


if __name__ == '__main__':
    raise SystemExit(main())
