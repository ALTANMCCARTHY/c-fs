#!/usr/bin/env python3
"""Preregistered raw-only analysis of same-process AB/BA barrier ablation."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import platform
import statistics
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT.parent
BASE = ROOT / 'results/ast_ack5_interleaved_ablation'
FORMAL = BASE / 'formal01'
OUT = BASE / 'analysis01'
PLAN_PATH = OUT / 'ANALYSIS_PREREGISTRATION.json'
REAL_AGENT = {'execution_ready': False, 'cir': None, 'delta': None, 'pi': None, 'pi_obs': None,
              'wall': None, 'tail': None, 'throughput': None, 'tokens': None, 'uptake': None}
ARM_INDEX = {'ack4': 0, 'ack5': 1}
BASE_METRICS = ['barrier_overlap', 'dispatch_overlap', 'overlap_delta', 'barrier_strict_overlap',
                'dispatch_strict_overlap', 'strict_overlap_delta', 'wall_delta', 'wall_delta_ack4',
                'wall_delta_ack5', 'arm_overhead_did', 'second_minus_first_wall', 'second_minus_first_overlap']


def sha(path: Path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def load_rows(path):
    return [json.loads(line) for line in Path(path).read_text(encoding='utf-8').splitlines() if line.strip()]


def mean(values):
    return float(sum(values) / len(values)) if values else None


def median(values):
    return float(statistics.median(values)) if values else None


def main():
    plan = json.loads(PLAN_PATH.read_text(encoding='utf-8'))
    preaudit = json.loads((OUT / 'ANALYSIS_PREREGISTRATION_AUDIT.json').read_text(encoding='utf-8'))
    formal_plan = json.loads((FORMAL / 'PREREGISTRATION.json').read_text(encoding='utf-8'))
    formal_preaudit = json.loads((FORMAL / 'PREREGISTRATION_AUDIT.json').read_text(encoding='utf-8'))
    summary = json.loads((FORMAL / 'summary.json').read_text(encoding='utf-8'))
    full_audit = json.loads((FORMAL / 'INDEPENDENT_AUDIT.json').read_text(encoding='utf-8'))
    checks = []

    def check(name, actual, expected):
        checks.append({'id': name, 'passed': actual == expected, 'actual': actual, 'expected': expected})

    check('analysis_plan.no_prior_analysis', plan['analysis_executed_before_preregistration'], False)
    check('analysis_plan.preaudit', preaudit['status'], 'passed')
    check('analysis_plan.preaudit_hash', preaudit['analysis_preregistration_sha256'], sha(PLAN_PATH))
    check('analysis_plan.seed', plan['seed'], 2026121034)
    check('formal.preaudit', formal_preaudit['status'], 'passed')
    check('formal.preaudit_hash', formal_preaudit['preregistration_sha256'], sha(FORMAL / 'PREREGISTRATION.json'))
    check('formal.summary', summary['status'], 'passed')
    check('formal.summary_checks', [summary['checks_passed'], summary['checks_total']],
          [summary['checks_total'], summary['checks_total']])
    check('formal.full_audit', full_audit['status'], 'passed')
    check('formal.full_audit_checks', [full_audit['checks_passed'], full_audit['checks_total']],
          [full_audit['checks_total'], full_audit['checks_total']])
    raw_path = FORMAL / 'runs.jsonl'
    check('formal.raw_hash', summary['raw_runs_sha256'], sha(raw_path))
    check('formal.audit_raw_hash', full_audit['raw_runs_sha256'], sha(raw_path))
    check('formal.audit_summary_hash', full_audit['summary_sha256'], sha(FORMAL / 'summary.json'))
    rows = load_rows(raw_path)
    check('raw.count', len(rows), plan['expected']['raw_records'])
    check('raw.plan_order', [r['run_id'] for r in rows], [r['run_id'] for r in formal_plan['plan']])
    check('raw.real_writes', sum(r['writer_attempts'] for r in rows), plan['expected']['real_gated_writes'])
    by_pair = {}
    for index, row in enumerate(rows):
        rid = row['run_id']
        check(f'raw.{rid}.plan_index', row['plan_index'], index)
        check(f'raw.{rid}.outcome', row['outcome_ok'], True)
        check(f'raw.{rid}.infrastructure', row['infrastructure_error'], False)
        check(f'raw.{rid}.evidence', row['evidence_tier'], 'mechanism_real_ld_preload')
        check(f'raw.{rid}.seed', row['seed'], 2026121033)
        check(f'raw.{rid}.agent', row['real_agent'], REAL_AGENT)
        check(f'raw.{rid}.unique_pair_mode', row['schedule_mode'] in by_pair.get(row['pair_id'], {}), False)
        by_pair.setdefault(row['pair_id'], {})[row['schedule_mode']] = row
    check('pairs.count', len(by_pair), plan['expected']['condition_pairs'])

    def observation(row):
        rid = row['run_id']
        parallels = [event for event in row['schedule_events'] if event['kind'] == 'parallel']
        check(f'{rid}.one_parallel', len(parallels), 1)
        event = parallels[0]
        closes = [a for a in event['actions'] if a['kind'] == 'close']
        writes = [a for a in event['actions'] if a['kind'] == 'write' and a.get('chunk') == 2]
        check(f'{rid}.one_close', len(closes), 1)
        check(f'{rid}.one_chunk2', len(writes), 1)
        close_action, write_action = closes[0], writes[0]
        close = row['writer_reports'][close_action['role']]['attempts'][close_action.get('phase', 'initial')]
        write = row['writer_reports'][write_action['role']]['attempts'][write_action.get('phase', 'initial')]
        chunk = next(c for c in write['chunks'] if c['index'] == 2)
        close_interval = [float(close['close_started_epoch']), float(close['close_finished_epoch'])]
        write_interval = [float(chunk['started_epoch']), float(chunk['finished_epoch'])]
        check(f'{rid}.finite_intervals', all(math.isfinite(x) for x in close_interval + write_interval), True)
        check(f'{rid}.interval_order', [close_interval[1] >= close_interval[0], write_interval[1] >= write_interval[0]], [True, True])
        release = None
        if row['schedule_mode'] == 'barrier':
            check(f'{rid}.one_barrier', len(row['barrier_dispatches']), 1)
            barrier = row['barrier_dispatches'][0]
            release = float(barrier['release_epoch'])
            check(f'{rid}.barrier_id', barrier['barrier_id'], f"barrier-{event['event_index']:03d}")
            check(f'{rid}.ready_count', len(barrier['ready']), 2)
            check(f'{rid}.release_after_ready', release >= max(float(r['ready_epoch']) for r in barrier['ready']), True)
            check(f'{rid}.starts_after_release', [close_interval[0] >= release, write_interval[0] >= release], [True, True])
        else:
            check(f'{rid}.no_barrier', len(row['barrier_dispatches']), 0)
            check(f'{rid}.no_action_barrier', [a.get('barrier') for a in event['actions']], [None, None])
        intersection = max(close_interval[0], write_interval[0]) <= min(close_interval[1], write_interval[1])
        strict = max(close_interval[0], write_interval[0]) < min(close_interval[1], write_interval[1])
        return {'run_id': rid, 'schedule_mode': row['schedule_mode'], 'event_index': event['event_index'],
                'close_role': close_action['role'], 'write_role': write_action['role'],
                'close_phase': close_action.get('phase', 'initial'), 'write_phase': write_action.get('phase', 'initial'),
                'close_interval': close_interval, 'write_interval': write_interval, 'release_epoch': release,
                'closed_intersection': intersection, 'strict_intersection': strict, 'wall_ms': float(row['wall_ms'])}

    paired_rows = []
    cell_map = {}
    for pair_id, modes in by_pair.items():
        check(f'{pair_id}.modes', sorted(modes), ['barrier', 'dispatch'])
        barrier_row, dispatch_row = modes['barrier'], modes['dispatch']
        shared_fields = ['cell_id', 'case', 'family', 'n_writers', 'operation', 'scale', 'arm', 'condition_order', 'pair_index']
        for field in shared_fields:
            check(f'{pair_id}.shared.{field}', barrier_row[field], dispatch_row[field])
        order = barrier_row['condition_order']
        expected_positions = {'barrier': 0, 'dispatch': 1} if order == 'AB' else {'dispatch': 0, 'barrier': 1}
        check(f'{pair_id}.positions', {mode: modes[mode]['condition_position'] for mode in modes}, expected_positions)
        barrier, dispatch = observation(barrier_row), observation(dispatch_row)
        position_rows = sorted(modes.values(), key=lambda r: r['condition_position'])
        first_wall, second_wall = float(position_rows[0]['wall_ms']), float(position_rows[1]['wall_ms'])
        first_observation = barrier if barrier_row['condition_position'] == 0 else dispatch
        second_observation = dispatch if first_observation is barrier else barrier
        first_overlap = first_observation['closed_intersection']
        second_overlap = second_observation['closed_intersection']
        record = {field: barrier_row[field] for field in shared_fields}
        record.update(pair_id=pair_id, barrier=barrier, dispatch=dispatch,
                      overlap_delta=int(barrier['closed_intersection']) - int(dispatch['closed_intersection']),
                      strict_overlap_delta=int(barrier['strict_intersection']) - int(dispatch['strict_intersection']),
                      wall_delta_ms=barrier['wall_ms'] - dispatch['wall_ms'],
                      second_minus_first_wall_ms=second_wall - first_wall,
                      second_minus_first_overlap=int(second_overlap) - int(first_overlap))
        paired_rows.append(record)
        cell_map.setdefault(record['cell_id'], {})[record['arm']] = record
    paired_rows.sort(key=lambda r: (r['pair_index'], r['arm']))
    check('cells.count', len(cell_map), plan['expected']['cells'])
    for cell_id, arms in cell_map.items():
        check(f'{cell_id}.arms', sorted(arms), ['ack4', 'ack5'])
        check(f'{cell_id}.shared_order', [arms[a]['condition_order'] for a in ('ack4', 'ack5')],
              [arms['ack4']['condition_order']] * 2)
    paired_path = OUT / 'paired_rows.jsonl'
    paired_path.write_text(''.join(canonical(row) + '\n' for row in paired_rows), encoding='utf-8')
    check('paired.reread_count', len(load_rows(paired_path)), len(paired_rows))

    cell_records = []
    for cell_id, arms in cell_map.items():
        ack4, ack5 = arms['ack4'], arms['ack5']
        both = [ack4, ack5]
        values = {
            'barrier_overlap': mean([int(r['barrier']['closed_intersection']) for r in both]),
            'dispatch_overlap': mean([int(r['dispatch']['closed_intersection']) for r in both]),
            'overlap_delta': mean([r['overlap_delta'] for r in both]),
            'barrier_strict_overlap': mean([int(r['barrier']['strict_intersection']) for r in both]),
            'dispatch_strict_overlap': mean([int(r['dispatch']['strict_intersection']) for r in both]),
            'strict_overlap_delta': mean([r['strict_overlap_delta'] for r in both]),
            'wall_delta': mean([r['wall_delta_ms'] for r in both]),
            'wall_delta_ack4': ack4['wall_delta_ms'],
            'wall_delta_ack5': ack5['wall_delta_ms'],
            'arm_overhead_did': ack5['wall_delta_ms'] - ack4['wall_delta_ms'],
            'second_minus_first_wall': mean([r['second_minus_first_wall_ms'] for r in both]),
            'second_minus_first_overlap': mean([r['second_minus_first_overlap'] for r in both]),
        }
        cell_records.append({'cell_id': cell_id, 'case': ack4['case'], 'condition_order': ack4['condition_order'],
                             'cell_index': ack4.get('cell_index', min(r['pair_index'] for r in both) // 2),
                             'values': values})
    cell_records.sort(key=lambda r: r['cell_id'])
    n_cells = len(cell_records)
    arrays = {name: np.array([r['values'][name] for r in cell_records], dtype=np.float64) for name in BASE_METRICS}
    orders = np.array([r['condition_order'] for r in cell_records])
    cases = sorted({r['case'] for r in cell_records})
    case_groups = []
    for case in cases:
        indices = np.array([i for i, r in enumerate(cell_records) if r['case'] == case], dtype=np.int64)
        check(f'case.cells.{case}', len(indices), plan['expected']['cells_per_case'])
        case_groups.append(indices)
    case_groups = np.stack(case_groups)

    def observed_values(indices=None):
        idx = np.arange(n_cells) if indices is None else np.asarray(indices)
        values = {name: float(array[idx].mean()) for name, array in arrays.items()}
        for metric, base in [('order_wall_delta_contrast', 'wall_delta'),
                             ('order_overlap_delta_contrast', 'overlap_delta')]:
            selected_orders = orders[idx]
            selected = arrays[base][idx]
            values[metric] = float(selected[selected_orders == 'AB'].mean() - selected[selected_orders == 'BA'].mean())
        return values

    observed = observed_values()
    metric_names = plan['endpoints']['metric_names_for_bootstrap']
    check('metrics.names_exact', metric_names, BASE_METRICS + ['order_wall_delta_contrast', 'order_overlap_delta_contrast'])
    check('metrics.observed_finite', all(math.isfinite(observed[name]) for name in metric_names), True)
    seed_sequence = np.random.SeedSequence(plan['randomness']['seed'])
    fixed_seed, case_seed = seed_sequence.spawn(2)
    fixed_rng = np.random.Generator(np.random.PCG64(fixed_seed))
    case_rng = np.random.Generator(np.random.PCG64(case_seed))
    replicates = plan['randomness']['bootstrap_replicates']
    batch_size = plan['randomness']['batch_size']
    fixed_indices = fixed_rng.integers(0, n_cells, size=(replicates, n_cells), dtype=np.int16)
    case_indices = case_rng.integers(0, len(cases), size=(replicates, len(cases)), dtype=np.int8)

    def draws(view):
        result = {name: np.empty(replicates, dtype=np.float64) for name in metric_names}
        for start in range(0, replicates, batch_size):
            stop = min(start + batch_size, replicates)
            if view == 'fixed':
                selected_cells = fixed_indices[start:stop]
            else:
                selected_cells = case_groups[case_indices[start:stop]]
            axes = tuple(range(1, selected_cells.ndim))
            for name in BASE_METRICS:
                result[name][start:stop] = arrays[name][selected_cells].mean(axis=axes)
            selected_orders = orders[selected_cells]
            for name, base in [('order_wall_delta_contrast', 'wall_delta'),
                               ('order_overlap_delta_contrast', 'overlap_delta')]:
                selected = arrays[base][selected_cells]
                ab = selected_orders == 'AB'
                ba = selected_orders == 'BA'
                result[name][start:stop] = ((selected * ab).sum(axis=axes) / ab.sum(axis=axes) -
                                            (selected * ba).sum(axis=axes) / ba.sum(axis=axes))
        return result

    fixed_draws = draws('fixed')
    case_draws = draws('case')
    npz_path = OUT / 'bootstrap_replicates.npz'
    np.savez_compressed(npz_path, fixed_cell_indices=fixed_indices, case_indices=case_indices,
                        cell_ids=np.array([r['cell_id'] for r in cell_records]),
                        case_names=np.array(cases), condition_orders=orders,
                        **{f'fixed__{name}': values for name, values in fixed_draws.items()},
                        **{f'case__{name}': values for name, values in case_draws.items()})
    with np.load(npz_path, allow_pickle=False) as saved:
        check('bootstrap.fixed_indices_reread', np.array_equal(saved['fixed_cell_indices'], fixed_indices), True)
        check('bootstrap.case_indices_reread', np.array_equal(saved['case_indices'], case_indices), True)
        check('bootstrap.cell_ids_reread', saved['cell_ids'].tolist(), [r['cell_id'] for r in cell_records])
        check('bootstrap.case_names_reread', saved['case_names'].tolist(), cases)
        for name in metric_names:
            for view, expected in [('fixed', fixed_draws), ('case', case_draws)]:
                key = f'{view}__{name}'
                check(f'bootstrap.{key}.shape', saved[key].shape, (replicates,))
                check(f'bootstrap.{key}.equal', np.array_equal(saved[key], expected[name]), True)
                check(f'bootstrap.{key}.finite', bool(np.isfinite(saved[key]).all()), True)
    intervals = {}
    for name in metric_names:
        intervals[name] = {'observed': observed[name],
                           'fixed_cell_ci95': [float(x) for x in np.percentile(fixed_draws[name], [2.5, 97.5])],
                           'case_cluster_ci95': [float(x) for x in np.percentile(case_draws[name], [2.5, 97.5])],
                           'descriptive_fixed_design_sensitivity_only': True}

    wall_deltas = [r['wall_delta_ms'] for r in paired_rows]
    position_deltas = [r['second_minus_first_wall_ms'] for r in paired_rows]
    transitions = Counter(f"{int(r['dispatch']['closed_intersection'])}->{int(r['barrier']['closed_intersection'])}"
                          for r in paired_rows)
    main = {
        'condition_pairs': len(paired_rows), 'cells': n_cells,
        'barrier_closed_intersections': sum(r['barrier']['closed_intersection'] for r in paired_rows),
        'dispatch_closed_intersections': sum(r['dispatch']['closed_intersection'] for r in paired_rows),
        'barrier_strict_intersections': sum(r['barrier']['strict_intersection'] for r in paired_rows),
        'dispatch_strict_intersections': sum(r['dispatch']['strict_intersection'] for r in paired_rows),
        'dispatch_to_barrier_transitions': dict(transitions),
        'wall_delta_ms_mean': mean(wall_deltas), 'wall_delta_ms_median': median(wall_deltas),
        'wall_delta_ms_min': min(wall_deltas), 'wall_delta_ms_max': max(wall_deltas),
        'second_minus_first_wall_ms_mean': mean(position_deltas),
        'second_minus_first_wall_ms_median': median(position_deltas),
        'observed_metrics': observed, 'intervals': intervals,
    }
    for order in ('AB', 'BA'):
        selected = [r for r in paired_rows if r['condition_order'] == order]
        deltas = [r['wall_delta_ms'] for r in selected]
        main[f'{order}_pairs'] = len(selected)
        main[f'{order}_wall_delta_ms_mean'] = mean(deltas)
        main[f'{order}_wall_delta_ms_median'] = median(deltas)
        main[f'{order}_overlap_delta_mean'] = mean([r['overlap_delta'] for r in selected])

    stratified = []
    for field in ('arm', 'condition_order', 'family', 'n_writers', 'operation', 'scale', 'case'):
        for value in sorted({r[field] for r in paired_rows}, key=str):
            selected = [r for r in paired_rows if r[field] == value]
            stratified.append({'field': field, 'value': value, 'pairs': len(selected),
                               'barrier_intersections': sum(r['barrier']['closed_intersection'] for r in selected),
                               'dispatch_intersections': sum(r['dispatch']['closed_intersection'] for r in selected),
                               'overlap_delta_mean': mean([r['overlap_delta'] for r in selected]),
                               'wall_delta_ms_mean': mean([r['wall_delta_ms'] for r in selected]),
                               'wall_delta_ms_median': median([r['wall_delta_ms'] for r in selected]),
                               'second_minus_first_wall_ms_mean': mean([r['second_minus_first_wall_ms'] for r in selected])})
    leave_one_out = []
    for excluded in cases:
        indices = np.array([i for i, r in enumerate(cell_records) if r['case'] != excluded], dtype=np.int64)
        leave_one_out.append({'excluded_case': excluded, 'cells': len(indices), 'metrics': observed_values(indices)})
    leave_ranges = {name: {'min': min(r['metrics'][name] for r in leave_one_out),
                           'max': max(r['metrics'][name] for r in leave_one_out)} for name in metric_names}

    rounding = {}
    for digits in (6, 3):
        counts = Counter()
        for row in paired_rows:
            overlaps = {}
            for mode in ('barrier', 'dispatch'):
                obs = row[mode]
                close = [round(x, digits) for x in obs['close_interval']]
                write = [round(x, digits) for x in obs['write_interval']]
                overlaps[mode] = max(close[0], write[0]) <= min(close[1], write[1])
                counts[f'{mode}_intersections'] += int(overlaps[mode])
            counts[f"{int(overlaps['dispatch'])}->{int(overlaps['barrier'])}"] += 1
        rounding[f'{digits}_decimal_digits'] = {'counts': dict(counts), 'unrounded_primary': False}
    report = {
        'schema': 'ack5-interleaved-ablation-paired-analysis-v1',
        'created_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
        'status': 'passed' if all(c['passed'] for c in checks) else 'failed',
        'analysis_preregistration_sha256': sha(PLAN_PATH),
        'analysis_preregistration_audit_sha256': sha(OUT / 'ANALYSIS_PREREGISTRATION_AUDIT.json'),
        'analysis_script_sha256': sha(Path(__file__).resolve()), 'seed': plan['seed'],
        'formal_preregistration_sha256': sha(FORMAL / 'PREREGISTRATION.json'),
        'formal_raw_sha256': sha(raw_path), 'formal_summary_sha256': sha(FORMAL / 'summary.json'),
        'formal_independent_audit_sha256': sha(FORMAL / 'INDEPENDENT_AUDIT.json'),
        'paired_rows_sha256': sha(paired_path), 'bootstrap_npz_sha256': sha(npz_path),
        'main': main, 'stratified': stratified, 'leave_one_case_out': leave_one_out,
        'leave_one_case_out_ranges': leave_ranges, 'timestamp_rounding_sensitivity': rounding,
        'checks': checks, 'checks_passed': sum(c['passed'] for c in checks), 'checks_total': len(checks),
        'real_gated_writes_added': 0, 'ack5_promoted': False, 'population_significance_claimed': False,
        'general_causal_identification_claimed': False, 'real_agent': REAL_AGENT,
        'environment': {'python': sys.version, 'platform': platform.platform(), 'kernel': platform.release(),
                        'numpy': np.__version__},
        'interpretation': 'Finite same-process mechanism contrasts over the preregistered 384 cells. Bootstrap intervals are fixed-design sensitivity analyses, not independent-task population inference or general causal identification.',
    }
    path = OUT / 'PAIRED_ANALYSIS.json'
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': report['status'], 'checks': f"{report['checks_passed']}/{report['checks_total']}",
                      'pairs': len(paired_rows), 'cells': n_cells,
                      'barrier_intersections': main['barrier_closed_intersections'],
                      'dispatch_intersections': main['dispatch_closed_intersections'],
                      'wall_delta_ms_mean': main['wall_delta_ms_mean'],
                      'wall_delta_ms_median': main['wall_delta_ms_median'],
                      'order_wall_delta_contrast': observed['order_wall_delta_contrast'],
                      'analysis_sha256': sha(path), 'paired_rows_sha256': sha(paired_path),
                      'bootstrap_npz_sha256': sha(npz_path), 'new_gated_writes': 0}, ensure_ascii=False, indent=2))
    return 0 if report['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
