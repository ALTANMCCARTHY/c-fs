#!/usr/bin/env python3
"""Independent raw and numerical reread for v0.60; never imports the analyzer."""
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import statistics

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
FORMAL = ROOT / 'results/ast_ack5_interleaved_ablation/formal01'
OUT = ROOT / 'results/ast_ack5_interleaved_ablation/analysis01'
BASE_METRICS = ['barrier_overlap', 'dispatch_overlap', 'overlap_delta', 'barrier_strict_overlap',
                'dispatch_strict_overlap', 'strict_overlap_delta', 'wall_delta', 'wall_delta_ack4',
                'wall_delta_ack5', 'arm_overhead_did', 'second_minus_first_wall', 'second_minus_first_overlap']
METRICS = BASE_METRICS + ['order_wall_delta_contrast', 'order_overlap_delta_contrast']


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def rows(path):
    return [json.loads(line) for line in Path(path).read_text(encoding='utf-8').splitlines() if line.strip()]


def mean(values):
    return float(sum(values) / len(values)) if values else None


def main():
    report = json.loads((OUT / 'PAIRED_ANALYSIS.json').read_text(encoding='utf-8'))
    plan = json.loads((OUT / 'ANALYSIS_PREREGISTRATION.json').read_text(encoding='utf-8'))
    paired = rows(OUT / 'paired_rows.jsonl')
    raw = rows(FORMAL / 'runs.jsonl')
    summary = json.loads((FORMAL / 'summary.json').read_text(encoding='utf-8'))
    full_audit = json.loads((FORMAL / 'INDEPENDENT_AUDIT.json').read_text(encoding='utf-8'))
    checks = []

    def add(name, actual, expected):
        checks.append({'id': name, 'passed': actual == expected, 'actual': actual, 'expected': expected})

    add('analysis.status', report['status'], 'passed')
    add('analysis.checks', [report['checks_passed'], report['checks_total']],
        [report['checks_total'], report['checks_total']])
    add('analysis.plan_hash', report['analysis_preregistration_sha256'], sha(OUT / 'ANALYSIS_PREREGISTRATION.json'))
    add('analysis.plan_audit_hash', report['analysis_preregistration_audit_sha256'],
        sha(OUT / 'ANALYSIS_PREREGISTRATION_AUDIT.json'))
    add('analysis.script_hash', report['analysis_script_sha256'],
        sha(ROOT / 'pipeline/analyze_ack5_interleaved_ablation.py'))
    add('analysis.raw_hash', report['formal_raw_sha256'], sha(FORMAL / 'runs.jsonl'))
    add('analysis.summary_hash', report['formal_summary_sha256'], sha(FORMAL / 'summary.json'))
    add('analysis.full_audit_hash', report['formal_independent_audit_sha256'], sha(FORMAL / 'INDEPENDENT_AUDIT.json'))
    add('analysis.paired_hash', report['paired_rows_sha256'], sha(OUT / 'paired_rows.jsonl'))
    add('analysis.npz_hash', report['bootstrap_npz_sha256'], sha(OUT / 'bootstrap_replicates.npz'))
    add('formal.summary_status', summary['status'], 'passed')
    add('formal.full_audit_status', full_audit['status'], 'passed')
    add('raw.count', len(raw), 1536)
    add('paired.count', len(paired), 768)
    add('raw.real_writes', sum(r['writer_attempts'] for r in raw), 8448)
    add('raw.no_infrastructure_errors', sum(bool(r['infrastructure_error']) for r in raw), 0)
    add('raw.outcome_ok', sum(bool(r['outcome_ok']) for r in raw), 1536)

    raw_by_pair = {}
    for row in raw:
        raw_by_pair.setdefault(row['pair_id'], {})[row['schedule_mode']] = row
    add('raw.pair_count', len(raw_by_pair), 768)
    add('raw.cell_count', len({r['cell_id'] for r in raw}), 384)

    def extract(row):
        event = next(e for e in row['schedule_events'] if e['kind'] == 'parallel')
        close_action = next(a for a in event['actions'] if a['kind'] == 'close')
        write_action = next(a for a in event['actions'] if a['kind'] == 'write' and a.get('chunk') == 2)
        close = row['writer_reports'][close_action['role']]['attempts'][close_action.get('phase', 'initial')]
        write = row['writer_reports'][write_action['role']]['attempts'][write_action.get('phase', 'initial')]
        chunk = next(c for c in write['chunks'] if c['index'] == 2)
        ci = [float(close['close_started_epoch']), float(close['close_finished_epoch'])]
        wi = [float(chunk['started_epoch']), float(chunk['finished_epoch'])]
        release = None
        if row['schedule_mode'] == 'barrier':
            barrier = row['barrier_dispatches'][0]
            release = float(barrier['release_epoch'])
            assert len(row['barrier_dispatches']) == 1 and len(barrier['ready']) == 2
            assert release >= max(float(r['ready_epoch']) for r in barrier['ready'])
            assert min(ci[0], wi[0]) >= release
        else:
            assert not row['barrier_dispatches'] and all(a.get('barrier') is None for a in event['actions'])
        closed = max(ci[0], wi[0]) <= min(ci[1], wi[1])
        strict = max(ci[0], wi[0]) < min(ci[1], wi[1])
        return {'run_id': row['run_id'], 'schedule_mode': row['schedule_mode'], 'event_index': event['event_index'],
                'close_role': close_action['role'], 'write_role': write_action['role'],
                'close_phase': close_action.get('phase', 'initial'), 'write_phase': write_action.get('phase', 'initial'),
                'close_interval': ci, 'write_interval': wi, 'release_epoch': release,
                'closed_intersection': closed, 'strict_intersection': strict, 'wall_ms': float(row['wall_ms'])}

    independent_pairs = []
    cell_map = {}
    shared_fields = ['cell_id', 'case', 'family', 'n_writers', 'operation', 'scale', 'arm', 'condition_order', 'pair_index']
    for pair_id, modes in raw_by_pair.items():
        assert set(modes) == {'barrier', 'dispatch'}
        br, dr = modes['barrier'], modes['dispatch']
        assert all(br[k] == dr[k] for k in shared_fields)
        b, d = extract(br), extract(dr)
        ordered = sorted(modes.values(), key=lambda r: r['condition_position'])
        first, second = (b, d) if ordered[0]['schedule_mode'] == 'barrier' else (d, b)
        pair = {k: br[k] for k in shared_fields}
        pair.update(pair_id=pair_id, barrier=b, dispatch=d,
                    overlap_delta=int(b['closed_intersection']) - int(d['closed_intersection']),
                    strict_overlap_delta=int(b['strict_intersection']) - int(d['strict_intersection']),
                    wall_delta_ms=b['wall_ms'] - d['wall_ms'],
                    second_minus_first_wall_ms=second['wall_ms'] - first['wall_ms'],
                    second_minus_first_overlap=int(second['closed_intersection']) - int(first['closed_intersection']))
        independent_pairs.append(pair)
        cell_map.setdefault(pair['cell_id'], {})[pair['arm']] = pair
    independent_pairs.sort(key=lambda r: (r['pair_index'], r['arm']))
    add('paired.full_independent_reconstruction', independent_pairs, paired)

    cells = []
    for cell_id, arms in cell_map.items():
        assert set(arms) == {'ack4', 'ack5'}
        a4, a5 = arms['ack4'], arms['ack5']
        both = [a4, a5]
        vals = {
            'barrier_overlap': mean([int(r['barrier']['closed_intersection']) for r in both]),
            'dispatch_overlap': mean([int(r['dispatch']['closed_intersection']) for r in both]),
            'overlap_delta': mean([r['overlap_delta'] for r in both]),
            'barrier_strict_overlap': mean([int(r['barrier']['strict_intersection']) for r in both]),
            'dispatch_strict_overlap': mean([int(r['dispatch']['strict_intersection']) for r in both]),
            'strict_overlap_delta': mean([r['strict_overlap_delta'] for r in both]),
            'wall_delta': mean([r['wall_delta_ms'] for r in both]),
            'wall_delta_ack4': a4['wall_delta_ms'], 'wall_delta_ack5': a5['wall_delta_ms'],
            'arm_overhead_did': a5['wall_delta_ms'] - a4['wall_delta_ms'],
            'second_minus_first_wall': mean([r['second_minus_first_wall_ms'] for r in both]),
            'second_minus_first_overlap': mean([r['second_minus_first_overlap'] for r in both]),
        }
        cells.append({'cell_id': cell_id, 'case': a4['case'], 'condition_order': a4['condition_order'], 'values': vals})
    cells.sort(key=lambda r: r['cell_id'])
    add('cells.count', len(cells), 384)
    arrays = {name: np.array([r['values'][name] for r in cells], dtype=np.float64) for name in BASE_METRICS}
    orders = np.array([r['condition_order'] for r in cells])
    cases = sorted({r['case'] for r in cells})
    groups = np.stack([np.array([i for i, r in enumerate(cells) if r['case'] == case], dtype=np.int64) for case in cases])
    add('case_cells_shape', groups.shape, (8, 48))

    def observed(indices=None):
        idx = np.arange(len(cells)) if indices is None else np.asarray(indices)
        result = {name: float(array[idx].mean()) for name, array in arrays.items()}
        for metric, base in [('order_wall_delta_contrast', 'wall_delta'), ('order_overlap_delta_contrast', 'overlap_delta')]:
            selected, selected_orders = arrays[base][idx], orders[idx]
            result[metric] = float(selected[selected_orders == 'AB'].mean() - selected[selected_orders == 'BA'].mean())
        return result

    observed_main = observed()
    add('observed.metrics', report['main']['observed_metrics'], observed_main)
    sequence = np.random.SeedSequence(2026121034)
    s1, s2 = sequence.spawn(2)
    fixed_rng = np.random.Generator(np.random.PCG64(s1))
    case_rng = np.random.Generator(np.random.PCG64(s2))
    fixed_indices = fixed_rng.integers(0, len(cells), size=(10000, len(cells)), dtype=np.int16)
    case_indices = case_rng.integers(0, len(cases), size=(10000, len(cases)), dtype=np.int8)
    fixed_draws = {name: np.empty(10000, dtype=np.float64) for name in METRICS}
    case_draws = {name: np.empty(10000, dtype=np.float64) for name in METRICS}
    for start in range(0, 10000, 250):
        stop = min(start + 250, 10000)
        for view, selected_cells, target in [('fixed', fixed_indices[start:stop], fixed_draws),
                                             ('case', groups[case_indices[start:stop]], case_draws)]:
            axes = tuple(range(1, selected_cells.ndim))
            for name in BASE_METRICS:
                target[name][start:stop] = arrays[name][selected_cells].mean(axis=axes)
            selected_orders = orders[selected_cells]
            for name, base in [('order_wall_delta_contrast', 'wall_delta'), ('order_overlap_delta_contrast', 'overlap_delta')]:
                values = arrays[base][selected_cells]
                ab, ba = selected_orders == 'AB', selected_orders == 'BA'
                target[name][start:stop] = ((values * ab).sum(axis=axes) / ab.sum(axis=axes) -
                                            (values * ba).sum(axis=axes) / ba.sum(axis=axes))
    with np.load(OUT / 'bootstrap_replicates.npz', allow_pickle=False) as saved:
        add('npz.fixed_indices', np.array_equal(saved['fixed_cell_indices'], fixed_indices), True)
        add('npz.case_indices', np.array_equal(saved['case_indices'], case_indices), True)
        add('npz.cell_ids', saved['cell_ids'].tolist(), [r['cell_id'] for r in cells])
        add('npz.case_names', saved['case_names'].tolist(), cases)
        add('npz.orders', saved['condition_orders'].tolist(), orders.tolist())
        for name in METRICS:
            add(f'npz.fixed.{name}', np.array_equal(saved[f'fixed__{name}'], fixed_draws[name]), True)
            add(f'npz.case.{name}', np.array_equal(saved[f'case__{name}'], case_draws[name]), True)
    intervals = {name: {'observed': observed_main[name],
                        'fixed_cell_ci95': [float(x) for x in np.percentile(fixed_draws[name], [2.5, 97.5])],
                        'case_cluster_ci95': [float(x) for x in np.percentile(case_draws[name], [2.5, 97.5])],
                        'descriptive_fixed_design_sensitivity_only': True} for name in METRICS}
    wall = [r['wall_delta_ms'] for r in independent_pairs]
    position = [r['second_minus_first_wall_ms'] for r in independent_pairs]
    transitions = Counter(f"{int(r['dispatch']['closed_intersection'])}->{int(r['barrier']['closed_intersection'])}" for r in independent_pairs)
    main_expected = {'condition_pairs': 768, 'cells': 384,
        'barrier_closed_intersections': sum(r['barrier']['closed_intersection'] for r in independent_pairs),
        'dispatch_closed_intersections': sum(r['dispatch']['closed_intersection'] for r in independent_pairs),
        'barrier_strict_intersections': sum(r['barrier']['strict_intersection'] for r in independent_pairs),
        'dispatch_strict_intersections': sum(r['dispatch']['strict_intersection'] for r in independent_pairs),
        'dispatch_to_barrier_transitions': dict(transitions), 'wall_delta_ms_mean': mean(wall),
        'wall_delta_ms_median': float(statistics.median(wall)), 'wall_delta_ms_min': min(wall), 'wall_delta_ms_max': max(wall),
        'second_minus_first_wall_ms_mean': mean(position), 'second_minus_first_wall_ms_median': float(statistics.median(position)),
        'observed_metrics': observed_main, 'intervals': intervals}
    for order in ('AB', 'BA'):
        selected = [r for r in independent_pairs if r['condition_order'] == order]
        deltas = [r['wall_delta_ms'] for r in selected]
        main_expected[f'{order}_pairs'] = len(selected)
        main_expected[f'{order}_wall_delta_ms_mean'] = mean(deltas)
        main_expected[f'{order}_wall_delta_ms_median'] = float(statistics.median(deltas))
        main_expected[f'{order}_overlap_delta_mean'] = mean([r['overlap_delta'] for r in selected])
    add('main.full_recompute', report['main'], main_expected)

    stratified = []
    for field in ('arm', 'condition_order', 'family', 'n_writers', 'operation', 'scale', 'case'):
        for value in sorted({r[field] for r in independent_pairs}, key=str):
            selected = [r for r in independent_pairs if r[field] == value]
            stratified.append({'field': field, 'value': value, 'pairs': len(selected),
                'barrier_intersections': sum(r['barrier']['closed_intersection'] for r in selected),
                'dispatch_intersections': sum(r['dispatch']['closed_intersection'] for r in selected),
                'overlap_delta_mean': mean([r['overlap_delta'] for r in selected]),
                'wall_delta_ms_mean': mean([r['wall_delta_ms'] for r in selected]),
                'wall_delta_ms_median': float(statistics.median([r['wall_delta_ms'] for r in selected])),
                'second_minus_first_wall_ms_mean': mean([r['second_minus_first_wall_ms'] for r in selected])})
    add('stratified.full_recompute', report['stratified'], stratified)
    leave = []
    for excluded in cases:
        indices = np.array([i for i, r in enumerate(cells) if r['case'] != excluded], dtype=np.int64)
        leave.append({'excluded_case': excluded, 'cells': len(indices), 'metrics': observed(indices)})
    ranges = {name: {'min': min(r['metrics'][name] for r in leave), 'max': max(r['metrics'][name] for r in leave)} for name in METRICS}
    add('leave_one_out.full_recompute', report['leave_one_case_out'], leave)
    add('leave_one_out.ranges', report['leave_one_case_out_ranges'], ranges)
    rounding = {}
    for digits in (6, 3):
        counts = Counter()
        for pair in independent_pairs:
            values = {}
            for mode in ('barrier', 'dispatch'):
                obs = pair[mode]
                ci = [round(x, digits) for x in obs['close_interval']]
                wi = [round(x, digits) for x in obs['write_interval']]
                values[mode] = max(ci[0], wi[0]) <= min(ci[1], wi[1])
                counts[f'{mode}_intersections'] += int(values[mode])
            counts[f"{int(values['dispatch'])}->{int(values['barrier'])}"] += 1
        rounding[f'{digits}_decimal_digits'] = {'counts': dict(counts), 'unrounded_primary': False}
    add('rounding.full_recompute', report['timestamp_rounding_sensitivity'], rounding)
    add('no_new_writes', report['real_gated_writes_added'], 0)
    add('no_promotion', report['ack5_promoted'], False)
    add('no_population_claim', report['population_significance_claimed'], False)
    add('no_general_causal_claim', report['general_causal_identification_claimed'], False)
    add('real_agent_null', all(v is None for k, v in report['real_agent'].items() if k != 'execution_ready') and
        report['real_agent']['execution_ready'] is False, True)
    output = {'schema': 'ack5-interleaved-ablation-independent-analysis-audit-v1',
              'created_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
              'status': 'passed' if all(c['passed'] for c in checks) else 'failed',
              'analysis_sha256': sha(OUT / 'PAIRED_ANALYSIS.json'), 'auditor_script_sha256': sha(Path(__file__).resolve()),
              'raw_records_reread': len(raw), 'paired_rows_reread': len(paired),
              'random_indices_recomputed': int(fixed_indices.size + case_indices.size),
              'bootstrap_estimates_recomputed': 2 * len(METRICS) * 10000,
              'checks': checks, 'checks_passed': sum(c['passed'] for c in checks), 'checks_total': len(checks),
              'new_gated_writes': 0, 'real_agent_results': None}
    path = OUT / 'INDEPENDENT_AUDIT.json'
    path.write_text(json.dumps(output, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': output['status'], 'checks': f"{output['checks_passed']}/{output['checks_total']}",
                      'raw_records_reread': len(raw), 'paired_rows_reread': len(paired),
                      'bootstrap_estimates_recomputed': output['bootstrap_estimates_recomputed'],
                      'sha256': sha(path), 'new_gated_writes': 0}, ensure_ascii=False, indent=2))
    return 0 if output['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
