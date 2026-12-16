#!/usr/bin/env python3
"""Independent preregistration and post-run audit for same-process AB/BA ablation."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pipeline import lease_nonopen_overlapping_interleavings as schedules

SEED = 2026121033
OPS = ('pwrite', 'writev', 'pwritev', 'pwritev2')
FAMILIES = ('fresh_chain', 'preopen_reverse_retry')
NS = (3, 4)
SCALES = (1, 16, 64)
CASE_NAMES = ['direct-returned-added-parameter', 'dynamic-key-body-only',
              'dynamic-key-added-parameter', 'constant-key-alias-added-parameter',
              'constant-key-alias-to-literal', 'identity-call-body-only',
              'identity-call-added-parameter', 'parse-error-fails-closed']
ARMS = {'ack4': ROOT / 'cfs/symbol/symbol_diff_ack4.py',
        'ack5': ROOT / 'cfs/symbol/symbol_diff_ack5.py'}
REAL_AGENT_KEYS = ('cir', 'delta', 'pi', 'pi_obs', 'wall', 'tail', 'throughput', 'tokens', 'uptake')


def now() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def shab(data: bytes | str) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def add(checks: list[dict], name: str, actual, expected) -> None:
    checks.append({'id': name, 'passed': actual == expected, 'actual': actual, 'expected': expected})


def transform(value: str, name: str) -> str:
    if name == 'parse-error-fails-closed':
        return 'def api(:\n'
    if name in {'direct-returned-added-parameter', 'dynamic-key-added-parameter',
                'constant-key-alias-added-parameter', 'identity-call-added-parameter'}:
        return value.replace('def inner(x):', 'def inner(x, y):', 1)
    if name in {'dynamic-key-body-only', 'identity-call-body-only'}:
        return value.replace('        return x\n', '        return x + 0\n', 1)
    if name == 'constant-key-alias-to-literal':
        return value.replace("    key = 'fn'\n", '', 1).replace(
            'return {key: inner}', "return {'fn': inner}", 1)
    raise ValueError(name)


def decision(arm: str, case: dict) -> str:
    return case['expected'] if arm == 'ack5' else case['predicted_ack4_decision']


def outcome(ideal: str, observed: str) -> str:
    if ideal == 'deny':
        return 'true_refusal' if observed == 'deny' else 'missed_refusal'
    return 'false_refusal' if observed == 'deny' else 'correct_admission'


def independent_simulate(family: str, n: int, arm: str, case: dict) -> dict:
    events = schedules.make_events(family, n, 'control')
    conflict_role = schedules.conflict_role(family, n)
    current = case['before']
    opened, closes, traces = {}, [], []
    for event in events:
        for action in (event['actions'] if event['kind'] == 'parallel' else [event]):
            role, phase = action['role'], action.get('phase', 'initial')
            key = (role, phase)
            if action['kind'] == 'open':
                conflict = phase == 'retry' and role == conflict_role
                if phase == 'initial':
                    payload = current + f'\ndef initial_{role}(x):\n    return x + 1\n'
                else:
                    latest = transform(current, case['name']) if conflict else current
                    payload = latest + f'\ndef retry_{role}(x):\n    return x + 2\n'
                opened[key] = {'base': current, 'payload': payload, 'conflict': conflict}
            elif action['kind'] == 'close':
                attempt = opened[key]
                before = current
                stale = attempt['base'] != current
                expected_decision = decision(arm, case) if attempt['conflict'] else 'admit'
                if stale:
                    expected_outcome, expected_errno = 'stale_occ_backpressure', 11
                else:
                    expected_outcome = outcome(case['expected'], expected_decision) if attempt['conflict'] else 'correct_admission'
                    expected_errno = 13 if expected_decision == 'deny' else None
                    if expected_decision == 'admit':
                        current = attempt['payload']
                    traces.append((shab(before), shab(attempt['payload'])))
                closes.append({'close_index': len(closes), 'role': role, 'phase': phase,
                               'base_sha256': shab(attempt['base']),
                               'payload_sha256': shab(attempt['payload']),
                               'outcome': expected_outcome, 'errno': expected_errno,
                               'after': current, 'conflict': attempt['conflict'],
                               'expected_decision': expected_decision})
    return {'events': events, 'opened': {f'{r}:{p}': v for (r, p), v in opened.items()},
            'closes': closes, 'trace_pairs': traces, 'final': current,
            'conflict_role': conflict_role}


def independent_plan(prereg: dict) -> list[dict]:
    cells = []
    for case in prereg['cases']:
        for family in FAMILIES:
            for n in NS:
                for op in OPS:
                    for scale in SCALES:
                        cell_id = f"cell-{case['name']}-{family}-n{n}-{op}-s{scale:02d}"
                        cells.append({'case': case['name'], 'family': family, 'n_writers': n,
                                      'operation': op, 'scale': scale, 'cell_id': cell_id})
    rng = random.Random(SEED)
    condition_order, arm_order = {}, {}
    for case in prereg['cases']:
        group = [cell for cell in cells if cell['case'] == case['name']]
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
        for arm_position, arm in enumerate(arm_order[cell['cell_id']]):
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


def independent_partitions(plan: list[dict], cases: list[dict]) -> dict:
    by_name = {case['name']: case for case in cases}
    records, attempts, physical, decisions, errors = (Counter() for _ in range(5))
    for row in plan:
        expected = independent_simulate(row['family'], row['n_writers'], row['arm'], by_name[row['case']])
        dimensions = [row['arm'], row['family'], f"n{row['n_writers']}",
                      f"scale:{row['scale']}", f"case:{row['case']}", f"operation:{row['operation']}",
                      f"mode:{row['schedule_mode']}", f"order:{row['condition_order']}"]
        for key in ['total', *dimensions]:
            records[key] += 1
        for key in ['total', row['arm'], row['family'], f"n{row['n_writers']}", f"scale:{row['scale']}"]:
            attempts[key] += len(expected['closes'])
        for close in expected['closes']:
            physical[close['outcome']] += 1
            physical[f"{row['arm']}:{close['outcome']}"] += 1
            if close['conflict']:
                observed = close['expected_decision']
                for key in (f"{row['arm']}:{observed}", f"{row['family']}:{row['arm']}:{observed}",
                            f"scale:{row['scale']}:{row['arm']}:{observed}"):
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


def fresh_static(prereg: dict, checks: list[dict]) -> list[dict]:
    records = []
    with tempfile.TemporaryDirectory(prefix='ack5-adversarial-prereg-audit-', dir='/home/user') as temp:
        root = Path(temp)
        for case in prereg['cases']:
            before = root / f"{case['name']}.before.py"
            after = root / f"{case['name']}.after.py"
            before.write_text(case['before'], encoding='utf-8')
            after.write_text(case['after'], encoding='utf-8')
            for arm in ('ack4', 'ack5'):
                expected = decision(arm, case)
                expected_rc = 0 if expected == 'admit' else 2 if case['name'] == 'parse-error-fails-closed' else 13
                env = dict(os.environ)
                for key in ('LD_PRELOAD', 'WG_SYMBOL_TRACE', 'WG_LEASES', 'WG_REJECT_DIR'):
                    env.pop(key, None)
                proc = subprocess.run([sys.executable, str(ARMS[arm]), str(before), str(after), 'api'],
                                      text=True, capture_output=True, env=env, timeout=20, check=False)
                try:
                    payload = json.loads(proc.stdout)
                except Exception:
                    payload = {}
                actual = {'decision': payload.get('decision'), 'returncode': proc.returncode}
                wanted = {'decision': expected, 'returncode': expected_rc}
                add(checks, f"fresh_static.{case['name']}.{arm}", actual, wanted)
                records.append({'case': case['name'], 'arm': arm, 'actual': actual,
                                'stdout': proc.stdout, 'stderr': proc.stderr,
                                'differ_sha256': sha(ARMS[arm]), 'gated_write': False})
    return records


def common_prereg(out: Path, prereg: dict, checks: list[dict], fresh: bool) -> list[dict]:
    add(checks, 'prereg.schema', prereg['schema'], 'ack5-interleaved-ablation-preregistration-v1')
    add(checks, 'prereg.seed', prereg['seed'], SEED)
    add(checks, 'prereg.development', prereg['development'], False)
    add(checks, 'prereg.case_names', prereg['case_names'], CASE_NAMES)
    add(checks, 'prereg.operations', prereg['operations'], list(OPS))
    add(checks, 'prereg.families', prereg['families'], list(FAMILIES))
    add(checks, 'prereg.n_values', prereg['n_values'], list(NS))
    add(checks, 'prereg.scales', prereg['scales'], list(SCALES))
    add(checks, 'prereg.promoted', prereg['promoted'], False)
    add(checks, 'prereg.real_agent', {k: prereg['real_agent'][k] for k in REAL_AGENT_KEYS},
        {k: None for k in REAL_AGENT_KEYS})
    for case in prereg['cases']:
        add(checks, f"prereg.transform.{case['name']}", transform(case['before'], case['name']), case['after'])
    recomputed = independent_plan(prereg)
    add(checks, 'prereg.plan_exact', prereg['plan'], recomputed)
    add(checks, 'prereg.plan_sha256', prereg['plan_sha256'], shab(json.dumps(recomputed, sort_keys=True)))
    add(checks, 'prereg.expected_exact', prereg['expected'], independent_partitions(recomputed, prereg['cases']))
    add(checks, 'prereg.total_records', len(recomputed), 1536)
    add(checks, 'prereg.total_gated_writes', prereg['expected']['real_gated_writes'], 8448)
    add(checks, 'prereg.total_scored_decisions', prereg['expected']['scored_ideal_decisions'], 1536)
    add(checks, 'prereg.total_cells', len({r['cell_id'] for r in recomputed}), 384)
    add(checks, 'prereg.total_pairs', len({r['pair_id'] for r in recomputed}), 768)
    add(checks, 'prereg.mode_partition', dict(Counter(r['schedule_mode'] for r in recomputed)),
        {'barrier': 768, 'dispatch': 768})
    add(checks, 'prereg.order_partition', dict(Counter(r['condition_order'] for r in recomputed)),
        {'AB': 768, 'BA': 768})
    add(checks, 'prereg.unique_run_ids', len({r['run_id'] for r in recomputed}), len(recomputed))
    add(checks, 'prereg.two_rows_per_pair', sorted(Counter(r['pair_id'] for r in recomputed).values()),
        [2] * 768)
    for case_name in CASE_NAMES:
        cells = {r['cell_id']: r for r in recomputed if r['case'] == case_name}
        add(checks, f'prereg.case_cells.{case_name}', len(cells), 48)
        add(checks, f'prereg.case_condition_balance.{case_name}',
            dict(Counter(r['condition_order'] for r in cells.values())), {'AB': 24, 'BA': 24})
        first_arms = [next(r for r in recomputed if r['cell_id'] == cell_id and
                           r['condition_position'] == 0)['arm'] for cell_id in cells]
        add(checks, f'prereg.case_arm_balance.{case_name}', dict(Counter(first_arms)),
            {'ack4': 24, 'ack5': 24})
    add(checks, 'prereg.static_sha256', prereg['static_preflight_sha256'], sha(out / 'STATIC_PREFLIGHT.json'))
    static = json.loads((out / 'STATIC_PREFLIGHT.json').read_text(encoding='utf-8'))
    add(checks, 'prereg.static_status', static['status'], 'passed')
    add(checks, 'prereg.static_count', static['checks_total'], 16)
    add(checks, 'prereg.static_all_ungated', sorted({r['gated_write'] for r in static['records']}), [False])
    for path, expected in prereg['source_hashes'].items():
        add(checks, f'prereg.source.{Path(path).name}.{len(path)}', sha(Path(path)), expected)
    add(checks, 'prereg.driver_snapshot', sha(out / 'driver_snapshot.py'),
        sha(ROOT / 'pipeline/ast_ack5_interleaved_ablation.py'))
    return fresh_static(prereg, checks) if fresh else []


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


def physical_rejects(work: Path) -> list[dict]:
    rows = []
    for directory in [work / 'rejects', *sorted(work.glob('rejects-*'))]:
        if directory.is_dir():
            for path in sorted(directory.glob('*.json')):
                value = json.loads(path.read_text(encoding='utf-8'))
                value['_path'] = str(path)
                rows.append(value)
    return rows


def observed_outcome(close: dict, case: dict, errno: int | None) -> str:
    if errno == 11:
        return 'stale_occ_backpressure'
    if errno not in (None, 13):
        return 'other_error'
    observed = 'deny' if errno == 13 else 'admit'
    return outcome(case['expected'], observed) if close['conflict'] else (
        'false_refusal' if observed == 'deny' else 'correct_admission')


def audit_full(out: Path, prereg: dict, checks: list[dict]) -> dict:
    preaudit = json.loads((out / 'PREREGISTRATION_AUDIT.json').read_text(encoding='utf-8'))
    add(checks, 'full.prereg_audit_status', preaudit['status'], 'passed')
    add(checks, 'full.prereg_audit_phase', preaudit['phase'], 'preregistration')
    add(checks, 'full.prereg_audit_hash_binding', preaudit['preregistration_sha256'], sha(out / 'PREREGISTRATION.json'))
    add(checks, 'full.prereg_audit_zero_writes', preaudit['real_gated_writes'], 0)
    summary = json.loads((out / 'summary.json').read_text(encoding='utf-8'))
    raw_path = out / 'runs.jsonl'
    rows = read_jsonl(raw_path)
    add(checks, 'full.raw_count', len(rows), 1536)
    add(checks, 'full.raw_plan_order', [r['run_id'] for r in rows], [r['run_id'] for r in prereg['plan']])
    add(checks, 'full.raw_sha256', summary['raw_runs_sha256'], sha(raw_path))
    add(checks, 'full.summary_status', summary['status'], 'passed')
    add(checks, 'full.summary_checks', [summary['checks_passed'], summary['checks_total']],
        [summary['checks_total'], summary['checks_total']])
    add(checks, 'full.summary_real_writes', summary['real_gated_writes'], 8448)
    add(checks, 'full.summary_no_history_rerun', summary['historical_matrices_rerun'], False)
    add(checks, 'full.summary_no_stable_modification', summary['stable_default_modified'], False)
    add(checks, 'full.summary_no_promotion', summary['ack5_promoted'], False)
    add(checks, 'full.summary_no_population_claim', summary['population_significance_claimed'], False)
    plan_by_id = {r['run_id']: r for r in prereg['plan']}
    cases = {c['name']: c for c in prereg['cases']}
    observed_decisions, observed_errors, observed_physical, attempts = (Counter() for _ in range(4))
    record_partition = Counter()
    barrier_counts = Counter()
    barrier_observations = []
    artifact_files = 0
    for row in rows:
        rid = row['run_id']
        plan = plan_by_id[rid]
        case = cases[row['case']]
        expected = independent_simulate(row['family'], row['n_writers'], row['arm'], case)
        work = Path(row['work'])
        add(checks, f'raw.{rid}.plan',
            {k: row[k] for k in ('plan_index', 'family', 'n_writers', 'case', 'arm', 'operation', 'scale',
                                  'cell_id', 'pair_id', 'schedule_mode', 'condition_order',
                                  'condition_position', 'arm_position')},
            {k: plan[k] for k in ('plan_index', 'family', 'n_writers', 'case', 'arm', 'operation', 'scale',
                                  'cell_id', 'pair_id', 'schedule_mode', 'condition_order',
                                  'condition_position', 'arm_position')})
        for key in ('total', row['arm'], row['family'], f"n{row['n_writers']}", f"scale:{row['scale']}",
                    f"case:{row['case']}", f"operation:{row['operation']}", f"mode:{row['schedule_mode']}",
                    f"order:{row['condition_order']}"):
            record_partition[key] += 1
        add(checks, f'raw.{rid}.frozen', [row['gate_sha256'], row['differ_sha256']],
            [prereg['source_hashes'][str(ROOT / 'cfs/symbol/writegate_symbol_crossowner.so')], sha(ARMS[row['arm']])])
        add(checks, f'raw.{rid}.attempt_count', row['writer_attempts'], len(expected['closes']))
        for key in ('total', row['arm'], row['family'], f"n{row['n_writers']}", f"scale:{row['scale']}"):
            attempts[key] += row['writer_attempts']
        lease_lines = (work / 'leases.tsv').read_text(encoding='utf-8').splitlines()
        tail_columns = lease_lines[-1].split('\t')
        add(checks, f'raw.{rid}.lease',
            {'rows': len(lease_lines), 'unchanged_hash': sha(work / 'leases.tsv'),
             'columns': len(tail_columns), 'tail_path': tail_columns[0],
             'tail_owner': tail_columns[1] if len(tail_columns) > 1 else None,
             'tail_symbol': tail_columns[4] if len(tail_columns) > 4 else None},
            {'rows': row['scale'], 'unchanged_hash': row['lease_sha256_before'],
             'columns': 5, 'tail_path': row['write_target_path'],
             'tail_owner': 'api-owner', 'tail_symbol': 'api'})
        residual = [str(p.relative_to(work)) for p in work.rglob('*')
                    if '.cfs-shadow' in p.name or p.name.endswith('.cfs-base') or p.name.endswith('.cfs-refs')]
        add(checks, f'raw.{rid}.residual', residual, [])
        mismatches, listed = [], set()
        for item in row['artifacts']:
            path = Path(item['path'])
            listed.add(path.resolve())
            if not path.is_file() or path.stat().st_size != item['bytes'] or sha(path) != item['sha256']:
                mismatches.append(str(path))
        current = {p.resolve() for p in work.rglob('*') if p.is_file()}
        add(checks, f'raw.{rid}.artifact_rehash',
            {'mismatches': mismatches, 'missing_from_inventory': sorted(map(str, current - listed))},
            {'mismatches': [], 'missing_from_inventory': []})
        artifact_files += len(row['artifacts'])
        roles = 'ABCD'[:row['n_writers']]
        reports = {role: json.loads((work / f'writer-{role}-report.json').read_text(encoding='utf-8')) for role in roles}
        actual_close, actual_open, actual_write, actual_stages, actual_physical = [], [], [], [], []
        for close in expected['closes']:
            role, phase = close['role'], close['phase']
            report = reports[role]['attempts'][phase]
            errno_observed = report.get('close_errno')
            actual_close.append(errno_observed)
            actual_physical.append(observed_outcome(close, case, errno_observed))
            actual_open.append([report.get('base_sha256'), report.get('payload_sha256')])
            actual_write.append([report.get('write_complete'), report.get('bytes_reported'), len(report.get('chunks', []))])
            stage = work / f"control/stage-{close['close_index']:02d}-{role}-{phase}.py"
            actual_stages.append(sha(stage) if stage.is_file() else None)
            observed_physical[actual_physical[-1]] += 1
            observed_physical[f"{row['arm']}:{actual_physical[-1]}"] += 1
            if close['conflict']:
                observed = 'admit' if errno_observed is None else 'deny' if errno_observed == 13 else 'error'
                for key in (f"{row['arm']}:{observed}", f"{row['family']}:{row['arm']}:{observed}",
                            f"scale:{row['scale']}:{row['arm']}:{observed}"):
                    observed_decisions[key] += 1
                physical_outcome = actual_physical[-1]
                if physical_outcome in ('missed_refusal', 'false_refusal'):
                    for key in (f"{row['arm']}:{physical_outcome}",
                                f"{row['family']}:{row['arm']}:{physical_outcome}",
                                f"scale:{row['scale']}:{row['arm']}:{physical_outcome}"):
                        observed_errors[key] += 1
        add(checks, f'raw.{rid}.close_errno', actual_close, [c['errno'] for c in expected['closes']])
        add(checks, f'raw.{rid}.open_hashes', actual_open,
            [[c['base_sha256'], c['payload_sha256']] for c in expected['closes']])
        expected_write = [[True, len(expected['opened'][f"{c['role']}:{c['phase']}"]['payload'].encode()), 2]
                          for c in expected['closes']]
        add(checks, f'raw.{rid}.write_complete', actual_write, expected_write)
        add(checks, f'raw.{rid}.stage_hashes', actual_stages, [shab(c['after']) for c in expected['closes']])
        source_payload_mismatches = []
        for key, opened in expected['opened'].items():
            role, phase = key.split(':')
            for kind, field in (('base', 'base'), ('payload', 'payload')):
                path = work / f'control/{kind}-{role}-{phase}.py'
                if not path.is_file() or path.read_text(encoding='utf-8') != opened[field]:
                    source_payload_mismatches.append(str(path))
        add(checks, f'raw.{rid}.source_payload_bytes', source_payload_mismatches, [])
        add(checks, f'raw.{rid}.final', sha(work / 'target.py'), shab(expected['final']))
        schedule = json.loads((work / 'schedule-events.json').read_text(encoding='utf-8'))['events']
        actual_order = [(a['role'], a.get('phase', 'initial')) for e in schedule for a in e['actions'] if a['kind'] == 'close']
        add(checks, f'raw.{rid}.close_order', actual_order, [(c['role'], c['phase']) for c in expected['closes']])
        traces = [r for p in work.glob('trace-*.jsonl') for r in read_jsonl(p)]
        add(checks, f'raw.{rid}.trace_pairs', sorted(Counter((t['old_sha256'], t['new_sha256']) for t in traces).items()),
            sorted(Counter(expected['trace_pairs']).items()))
        rejects = physical_rejects(work)
        expected_rejects = Counter()
        for close in expected['closes']:
            if close['errno'] == 11:
                expected_rejects[('EAGAIN', 'close-stale-base', reports[close['role']]['pid'])] += 1
            elif close['errno'] == 13:
                expected_rejects[('EACCES', 'close-symbol', reports[close['role']]['pid'])] += 1
        observed_reject_rows = sorted([list(key) + [count] for key, count in Counter(
            (r.get('errno'), r.get('syscall'), r.get('pid')) for r in rejects).items()])
        expected_reject_rows = sorted([list(key) + [count] for key, count in expected_rejects.items()])
        add(checks, f'raw.{rid}.reject_partition', observed_reject_rows, expected_reject_rows)
        add(checks, f'raw.{rid}.partial_window', bool(row['required_partial_windows']) and bool(row['parallel_dispatches']), True)
        parallel, barriers = row['parallel_dispatches'], row['barrier_dispatches']
        mode = row['schedule_mode']
        barrier_structure = (len(parallel) == 1 and
                             ((mode == 'barrier' and len(barriers) == 1) or
                              (mode == 'dispatch' and len(barriers) == 0)))
        barrier_ready_release = mode == 'dispatch'
        barrier_post_release_starts = mode == 'dispatch'
        barrier_error = None
        if barrier_structure:
            try:
                dispatch = parallel[0]
                event_index = dispatch['event_index']
                barrier_id = f'barrier-{event_index:03d}'
                actions = dispatch['actions']
                barrier_structure = (len(actions) == 2 and
                                     sum(a['kind'] == 'close' for a in actions) == 1 and
                                     sum(a['kind'] == 'write' and a.get('chunk') == 2 for a in actions) == 1)
                operation_intervals = {}
                for action in actions:
                    attempt = reports[action['role']]['attempts'][action.get('phase', 'initial')]
                    if action['kind'] == 'close':
                        interval = [attempt['close_started_epoch'], attempt['close_finished_epoch']]
                    else:
                        chunk = next(c for c in attempt['chunks'] if c['index'] == 2)
                        interval = [chunk['started_epoch'], chunk['finished_epoch']]
                    operation_intervals[action['kind']] = interval
                release = None
                if mode == 'barrier':
                    barrier = barriers[0]
                    barrier_structure = (barrier_structure and
                                         dispatch['barrier_id'] == barrier['barrier_id'] == barrier_id and
                                         len(barrier['ready']) == 2 and
                                         all(a.get('barrier') == barrier_id for a in actions))
                    disk_ready = []
                    for action, recorded_ready in zip(actions, barrier['ready']):
                        role, phase = action['role'], action.get('phase', 'initial')
                        ready_path = work / f'control/{barrier_id}-{role}-{phase}.ready.json'
                        ready = json.loads(ready_path.read_text(encoding='utf-8'))
                        disk_ready.append(ready)
                        if ready != recorded_ready or ready['pid'] != reports[role]['pid'] or ready['kind'] != action['kind']:
                            raise RuntimeError(f'ready record mismatch: {ready_path}')
                    go_path = work / f'control/{barrier_id}.go.json'
                    go = json.loads(go_path.read_text(encoding='utf-8'))
                    release = go['release_epoch']
                    barrier_ready_release = (go['ready_count'] == 2 and release == barrier['release_epoch'] and
                                             release >= max(r['ready_epoch'] for r in disk_ready))
                    barrier_post_release_starts = all(interval[0] >= release for interval in operation_intervals.values())
                else:
                    barrier_structure = (barrier_structure and
                                         all(a.get('barrier') is None for a in actions) and
                                         not list((work / 'control').glob('barrier-*.ready.json')) and
                                         not list((work / 'control').glob('barrier-*.go.json')))
                intersection = max(operation_intervals['close'][0], operation_intervals['write'][0]) <= min(
                    operation_intervals['close'][1], operation_intervals['write'][1])
                strict_intersection = max(operation_intervals['close'][0], operation_intervals['write'][0]) < min(
                    operation_intervals['close'][1], operation_intervals['write'][1])
                barrier_counts['events'] += 1
                barrier_counts['intersections'] += int(intersection)
                barrier_counts['strict_intersections'] += int(strict_intersection)
                for key in (f"mode:{mode}", f"order:{row['condition_order']}", row['arm'], row['family'],
                            f"n{row['n_writers']}", f"scale:{row['scale']}", f"operation:{row['operation']}",
                            f"case:{row['case']}"):
                    barrier_counts[f'{key}:events'] += 1
                    barrier_counts[f'{key}:intersections'] += int(intersection)
                    barrier_counts[f'{key}:strict_intersections'] += int(strict_intersection)
                barrier_observations.append({'run_id': rid, 'cell_id': row['cell_id'], 'pair_id': row['pair_id'],
                                             'schedule_mode': mode, 'condition_order': row['condition_order'],
                                             'condition_position': row['condition_position'],
                                             'barrier_id': barrier_id if mode == 'barrier' else None,
                                             'release_epoch': release, 'close_interval': operation_intervals['close'],
                                             'write_interval': operation_intervals['write'],
                                             'interval_intersection': intersection,
                                             'strict_intersection': strict_intersection, 'wall_ms': row['wall_ms']})
            except Exception as exc:
                barrier_error = type(exc).__name__ + ': ' + str(exc)
        add(checks, f'raw.{rid}.barrier',
            {'raw_flag': row['barrier_semantics_ok'], 'mode': mode, 'structure': barrier_structure,
             'ready_release': barrier_ready_release, 'post_release_starts': barrier_post_release_starts,
             'error': barrier_error},
            {'raw_flag': True, 'mode': mode, 'structure': True, 'ready_release': True,
             'post_release_starts': True, 'error': None})
        if row['family'] == 'fresh_chain':
            add(checks, f'raw.{rid}.postcommit_open', bool(row['post_commit_opens']), True)
        add(checks, f'raw.{rid}.infrastructure', row['infrastructure_error'], False)
    add(checks, 'full.record_partition', dict(record_partition), prereg['expected']['records'])
    add(checks, 'full.summary_record_partition', summary['record_partition'], prereg['expected']['records'])
    add(checks, 'full.attempt_partition', dict(attempts), prereg['expected']['writer_attempts'])
    add(checks, 'full.physical_partition', dict(observed_physical), prereg['expected']['physical_outcomes'])
    add(checks, 'full.decision_partition', dict(observed_decisions), prereg['expected']['scored_decisions'])
    add(checks, 'full.error_partition', dict(observed_errors), prereg['expected']['ideal_errors'])
    add(checks, 'full.ack5_zero_errors', {k: v for k, v in observed_errors.items() if k.startswith('ack5:')}, {})
    add(checks, 'full.barrier_events_recomputed', [barrier_counts['events'], len(barrier_observations)], [len(rows), len(rows)])
    add(checks, 'full.mode_events', {mode: barrier_counts[f'mode:{mode}:events'] for mode in ('barrier', 'dispatch')},
        {'barrier': 768, 'dispatch': 768})
    add(checks, 'full.order_events', {order: barrier_counts[f'order:{order}:events'] for order in ('AB', 'BA')},
        {'AB': 768, 'BA': 768})
    add(checks, 'full.pair_count', len({row['pair_id'] for row in rows}), 768)
    add(checks, 'full.cell_count', len({row['cell_id'] for row in rows}), 384)
    for path, expected_hash in prereg['source_hashes'].items():
        add(checks, f'full.frozen.{Path(path).name}.{len(path)}', sha(Path(path)), expected_hash)
    add(checks, 'full.real_agent_null', {k: summary['real_agent'][k] for k in REAL_AGENT_KEYS},
        {k: None for k in REAL_AGENT_KEYS})
    return {'artifact_files_rehashed': artifact_files,
            'independent_observed_decisions': dict(observed_decisions),
            'independent_observed_errors': dict(observed_errors),
            'independent_physical_outcomes': dict(observed_physical),
            'independent_writer_attempts': dict(attempts),
            'independent_interval_observations': {'counts': dict(barrier_counts), 'observations': barrier_observations,
                                                  'positive_intersection_required': False,
                                                  'interpretation': 'Writer-reported closed operation-window intersection in barrier and immediate-dispatch records; not instruction-level simultaneity or general causal identification.'}}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--phase', choices=('preregistration', 'full'), required=True)
    args = ap.parse_args()
    out = Path(args.out).resolve()
    prereg = json.loads((out / 'PREREGISTRATION.json').read_text(encoding='utf-8'))
    checks = []
    fresh = common_prereg(out, prereg, checks, fresh=args.phase == 'preregistration')
    if args.phase == 'preregistration':
        add(checks, 'prereg.no_gated_output_yet', sorted(p.name for p in out.iterdir()),
            ['PREREGISTRATION.json', 'STATIC_PREFLIGHT.json', 'driver_snapshot.py', 'static_cases'])
        details = {'fresh_static_records': fresh,
                   'fresh_static_differentials_completed': len(fresh) == 16 and all(
                       c['passed'] for c in checks if c['id'].startswith('fresh_static.'))}
        filename = 'PREREGISTRATION_AUDIT.json'
    else:
        details = audit_full(out, prereg, checks)
        details['fresh_static_differentials_completed'] = False
        filename = 'INDEPENDENT_AUDIT.json'
    report = {'schema': f'ack5-interleaved-ablation-independent-{args.phase}-audit-v1',
              'phase': args.phase, 'created_at': now(),
              'status': 'passed' if all(c['passed'] for c in checks) else 'failed',
              'preregistration_sha256': sha(out / 'PREREGISTRATION.json'),
              'static_preflight_sha256': sha(out / 'STATIC_PREFLIGHT.json'),
              'real_gated_writes': 0, 'audit_script_sha256': sha(Path(__file__).resolve()), 'checks': checks,
              'checks_passed': sum(c['passed'] for c in checks), 'checks_total': len(checks),
              'real_agent': {'execution_ready': False, **{k: None for k in REAL_AGENT_KEYS}},
              'production_or_gate_modified': False, **details}
    if args.phase == 'full':
        report['raw_runs_sha256'] = sha(out / 'runs.jsonl')
        report['summary_sha256'] = sha(out / 'summary.json')
    (out / filename).write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': report['status'], 'phase': args.phase,
                      'checks': f"{report['checks_passed']}/{report['checks_total']}",
                      'report': str(out / filename), 'sha256': sha(out / filename),
                      'real_gated_writes': 0,
                      **{k: v for k, v in details.items() if k != 'fresh_static_records'}},
                     ensure_ascii=False, indent=2))
    return 0 if report['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
