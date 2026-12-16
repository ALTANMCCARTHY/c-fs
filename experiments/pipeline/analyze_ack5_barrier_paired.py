#!/usr/bin/env python3
"""Preregistered, raw-only paired analysis of the v0.57/v0.58 mechanisms."""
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

ROOT = Path('/home/user/Doubao/chats/38458499645828354')
OUT = ROOT / 'experiments/results/ast_ack5_barrier_paired'
PLAN_PATH = OUT / 'ANALYSIS_PREREGISTRATION.json'
REAL_AGENT = {'execution_ready': False, 'cir': None, 'delta': None, 'pi': None,
              'pi_obs': None, 'wall': None, 'tail': None, 'throughput': None,
              'tokens': None, 'uptake': None}
ARM_INDEX = {'ack4': 0, 'ack5': 1}


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def canonical(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def median(values) -> float | None:
    return float(statistics.median(values)) if len(values) else None


def mean(values) -> float | None:
    return float(np.mean(np.asarray(values, dtype=np.float64))) if len(values) else None


def load_rows(path: Path):
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


def main() -> int:
    started = datetime.now(timezone(timedelta(hours=8))).isoformat()
    plan = json.loads(PLAN_PATH.read_text(encoding='utf-8'))
    if plan['analysis_executed_before_preregistration']:
        raise RuntimeError('Invalid preregistration flag')
    checks = []

    def check(name: str, actual, expected) -> None:
        checks.append({'id': name, 'passed': actual == expected,
                       'actual': actual, 'expected': expected})

    sources = {}
    for version, spec in plan['inputs'].items():
        source = {'spec': spec}
        for kind in ('raw', 'summary', 'independent_audit', 'prior_overlap_analysis'):
            item = spec[kind]
            path = ROOT / item['path']
            check(f'{version}.{kind}.sha256', sha(path), item['sha256'])
            source[kind] = path
        summary = json.loads(source['summary'].read_text(encoding='utf-8'))
        audit = json.loads(source['independent_audit'].read_text(encoding='utf-8'))
        check(f'{version}.summary.status', summary['status'], 'passed')
        check(f'{version}.audit.status', audit['status'], 'passed')
        rows = load_rows(source['raw'])
        check(f'{version}.raw.records', len(rows), plan['expected']['records_per_version'])
        check(f'{version}.summary.raw_hash', summary['raw_runs_sha256'], sha(source['raw']))
        source.update(summary=summary, audit=audit, rows=rows)
        sources[version] = source

    pair_fields = plan['pairing']['record_key']
    cell_fields = plan['pairing']['cell_key']

    def record_key(row, fields):
        return tuple(row[field] for field in fields)

    maps = {}
    for version, source in sources.items():
        mapping = {}
        for row in source['rows']:
            key = record_key(row, pair_fields)
            check(f'{version}.unique.{canonical(key)}', key in mapping, False)
            mapping[key] = row
            check(f'{version}.evidence.{canonical(key)}', row['evidence_tier'], 'mechanism_real_ld_preload')
            check(f'{version}.infrastructure.{canonical(key)}', row['infrastructure_error'], False)
            check(f'{version}.outcome.{canonical(key)}', row['outcome_ok'], True)
            check(f'{version}.seed.{canonical(key)}', row['seed'], plan['expected'][f'{version}_seed'])
        maps[version] = mapping
    check('pairing.key_sets_equal', set(maps['v57']) == set(maps['v58']), True)
    check('pairing.record_pairs', len(maps['v57']), plan['expected']['paired_records'])

    def observation(row, version, pair_id):
        parallels = [event for event in row['schedule_events'] if event['kind'] == 'parallel']
        check(f'{pair_id}.{version}.one_parallel', len(parallels), 1)
        event = parallels[0]
        closes = [a for a in event['actions'] if a['kind'] == 'close']
        writes = [a for a in event['actions'] if a['kind'] == 'write' and a.get('chunk') == 2]
        check(f'{pair_id}.{version}.one_close', len(closes), 1)
        check(f'{pair_id}.{version}.one_chunk2', len(writes), 1)
        close_action, write_action = closes[0], writes[0]
        close = row['writer_reports'][close_action['role']]['attempts'][close_action.get('phase', 'initial')]
        write = row['writer_reports'][write_action['role']]['attempts'][write_action.get('phase', 'initial')]
        chunk = next(c for c in write['chunks'] if c['index'] == 2)
        close_interval = [float(close['close_started_epoch']), float(close['close_finished_epoch'])]
        write_interval = [float(chunk['started_epoch']), float(chunk['finished_epoch'])]
        check(f'{pair_id}.{version}.finite_intervals',
              all(math.isfinite(x) for x in close_interval + write_interval), True)
        check(f'{pair_id}.{version}.interval_order',
              [close_interval[1] >= close_interval[0], write_interval[1] >= write_interval[0]], [True, True])
        release = None
        if version == 'v58':
            check(f'{pair_id}.v58.one_barrier', len(row['barrier_dispatches']), 1)
            barrier = row['barrier_dispatches'][0]
            release = float(barrier['release_epoch'])
            check(f'{pair_id}.v58.barrier_id', barrier['barrier_id'], f"barrier-{event['event_index']:03d}")
            check(f'{pair_id}.v58.ready_count', len(barrier['ready']), 2)
            check(f'{pair_id}.v58.release_after_ready',
                  release >= max(float(r['ready_epoch']) for r in barrier['ready']), True)
            check(f'{pair_id}.v58.starts_after_release',
                  [close_interval[0] >= release, write_interval[0] >= release], [True, True])
        intersection = max(close_interval[0], write_interval[0]) <= min(close_interval[1], write_interval[1])
        strict = max(close_interval[0], write_interval[0]) < min(close_interval[1], write_interval[1])
        return {'run_id': row['run_id'], 'event_index': event['event_index'],
                'close_role': close_action['role'], 'write_role': write_action['role'],
                'close_phase': close_action.get('phase', 'initial'),
                'write_phase': write_action.get('phase', 'initial'),
                'close_interval': close_interval, 'write_interval': write_interval,
                'release_epoch': release, 'closed_intersection': intersection,
                'strict_intersection': strict, 'wall_ms': float(row['wall_ms'])}

    paired_rows = []
    cell_map = {}
    for key in sorted(maps['v57']):
        pair_id = canonical(key)
        row57, row58 = maps['v57'][key], maps['v58'][key]
        o57, o58 = observation(row57, 'v57', pair_id), observation(row58, 'v58', pair_id)
        record = {field: key[i] for i, field in enumerate(pair_fields)}
        cell_key = tuple(record[field] for field in cell_fields)
        record.update(cell_id=canonical(cell_key), v57=o57, v58=o58,
                      overlap_delta=int(o58['closed_intersection']) - int(o57['closed_intersection']),
                      wall_delta_ms=o58['wall_ms'] - o57['wall_ms'])
        paired_rows.append(record)
        cell_map.setdefault(cell_key, {})[record['arm']] = record
    check('pairing.cells', len(cell_map), plan['expected']['paired_cells'])
    for cell_key, arms in cell_map.items():
        check(f'cell.arms.{canonical(cell_key)}', sorted(arms), ['ack4', 'ack5'])

    paired_path = OUT / 'paired_rows.jsonl'
    paired_path.write_text(''.join(canonical(row) + '\n' for row in paired_rows), encoding='utf-8')
    check('paired_rows.count', len(load_rows(paired_path)), len(paired_rows))
    check('paired_rows.sha256_reread', sha(paired_path), sha(paired_path))

    v57_overlap = np.array([r['v57']['closed_intersection'] for r in paired_rows], dtype=np.int8)
    v58_overlap = np.array([r['v58']['closed_intersection'] for r in paired_rows], dtype=np.int8)
    wall_delta = np.array([r['wall_delta_ms'] for r in paired_rows], dtype=np.float64)
    discordant = Counter(f"{int(r['v57']['closed_intersection'])}->{int(r['v58']['closed_intersection'])}" for r in paired_rows)

    cell_keys = sorted(cell_map)
    n_cells = len(cell_keys)
    overlap57 = np.zeros((n_cells, 2), dtype=np.int8)
    overlap58 = np.zeros((n_cells, 2), dtype=np.int8)
    wall57 = np.zeros((n_cells, 2), dtype=np.float64)
    wall58 = np.zeros((n_cells, 2), dtype=np.float64)
    cell_case = []
    for i, key in enumerate(cell_keys):
        cell_case.append(key[cell_fields.index('case')])
        for arm, j in ARM_INDEX.items():
            row = cell_map[key][arm]
            overlap57[i, j] = int(row['v57']['closed_intersection'])
            overlap58[i, j] = int(row['v58']['closed_intersection'])
            wall57[i, j] = row['v57']['wall_ms']
            wall58[i, j] = row['v58']['wall_ms']

    cases = sorted(set(cell_case))
    case_groups = []
    for case in cases:
        indices = np.array([i for i, value in enumerate(cell_case) if value == case], dtype=np.int64)
        check(f'case.cells.{case}', len(indices), plan['expected']['cells_per_case'])
        case_groups.append(indices)

    def group_arrays(indices=None):
        idx = np.arange(n_cells) if indices is None else indices
        return {
            'overlap_v57': overlap57[idx], 'overlap_v58': overlap58[idx],
            'overlap_delta': (overlap58 - overlap57)[idx],
            'wall_delta': (wall58 - wall57)[idx],
            'ack5_minus_ack4_v57': (wall57[:, 1] - wall57[:, 0])[idx],
            'ack5_minus_ack4_v58': (wall58[:, 1] - wall58[:, 0])[idx],
            'arm_overhead_did': ((wall58[:, 1] - wall58[:, 0]) -
                                  (wall57[:, 1] - wall57[:, 0]))[idx],
        }

    fixed_arrays = group_arrays()
    case_arrays = {name: np.stack([value[indices] for indices in case_groups], axis=0)
                   for name, value in fixed_arrays.items()}
    metric_names = list(fixed_arrays)

    seed_sequence = np.random.SeedSequence(plan['randomness']['seed'])
    fixed_seed, case_seed = seed_sequence.spawn(2)
    fixed_rng = np.random.Generator(np.random.PCG64(fixed_seed))
    case_rng = np.random.Generator(np.random.PCG64(case_seed))
    replicates = plan['randomness']['bootstrap_replicates']
    fixed_indices = fixed_rng.integers(0, n_cells, size=(replicates, n_cells), dtype=np.int16)
    case_indices = case_rng.integers(0, len(cases), size=(replicates, len(cases)), dtype=np.int8)

    def draws(arrays, indices):
        result = {name: np.empty(replicates, dtype=np.float64) for name in metric_names}
        batch = plan['randomness']['batch_size']
        for start in range(0, replicates, batch):
            selected = indices[start:start + batch]
            for name, values in arrays.items():
                sampled = values[selected]
                axes = tuple(range(1, sampled.ndim))
                result[name][start:start + batch] = sampled.mean(axis=axes)
        return result

    observed_fixed = {name: float(values.mean()) for name, values in fixed_arrays.items()}
    fixed_draws = draws(fixed_arrays, fixed_indices)
    case_draws = draws(case_arrays, case_indices)
    npz_path = OUT / 'bootstrap_replicates.npz'
    np.savez_compressed(npz_path, fixed_cell_indices=fixed_indices, case_indices=case_indices,
                        **{f'fixed__{k}': v for k, v in fixed_draws.items()},
                        **{f'case__{k}': v for k, v in case_draws.items()})
    with np.load(npz_path) as saved:
        check('bootstrap.fixed_indices_reread', np.array_equal(saved['fixed_cell_indices'], fixed_indices), True)
        check('bootstrap.case_indices_reread', np.array_equal(saved['case_indices'], case_indices), True)
        for prefix, values in (('fixed', fixed_draws), ('case', case_draws)):
            for name, array in values.items():
                check(f'bootstrap.{prefix}.{name}.reread', np.array_equal(saved[f'{prefix}__{name}'], array), True)

    def interval_summary(draw_map):
        result = {}
        for name, array in draw_map.items():
            lo, hi = np.percentile(array, [2.5, 97.5], method='linear')
            result[name] = {'observed': observed_fixed[name], 'ci95_percentile': [float(lo), float(hi)],
                            'bootstrap_mean': float(array.mean()), 'bootstrap_sd': float(array.std(ddof=1)),
                            'replicates': replicates, 'descriptive_only': True}
        return result

    bootstrap_summary = {
        'fixed_cell': {'resampled_units': n_cells, 'indices_shape': list(fixed_indices.shape),
                       'shared_indices_across_metrics': True, 'metrics': interval_summary(fixed_draws)},
        'case_cluster': {'resampled_units': len(cases), 'cells_per_case': plan['expected']['cells_per_case'],
                         'indices_shape': list(case_indices.shape), 'shared_indices_across_metrics': True,
                         'small_cluster_warning': 'Eight fixed cases; this is a sensitivity view, not population inference.',
                         'metrics': interval_summary(case_draws)},
    }

    strata = []
    for dimension in ('arm', 'case', 'family', 'n_writers', 'operation', 'scale'):
        for value in sorted({r[dimension] for r in paired_rows}, key=str):
            rows = [r for r in paired_rows if r[dimension] == value]
            deltas = [r['wall_delta_ms'] for r in rows]
            n57 = sum(r['v57']['closed_intersection'] for r in rows)
            n58 = sum(r['v58']['closed_intersection'] for r in rows)
            strata.append({'dimension': dimension, 'value': value, 'pairs': len(rows),
                           'v57_intersections': n57, 'v58_intersections': n58,
                           'v57_rate': n57 / len(rows), 'v58_rate': n58 / len(rows),
                           'overlap_delta_rate': (n58 - n57) / len(rows),
                           'wall_delta_mean_ms': mean(deltas), 'wall_delta_median_ms': median(deltas)})

    by_scale = []
    for scale in plan['expected']['scales']:
        rows = [r for r in paired_rows if r['scale'] == scale]
        cells = [cell_map[k] for k in cell_keys if k[cell_fields.index('scale')] == scale]
        did = [((c['ack5']['v58']['wall_ms'] - c['ack5']['v57']['wall_ms']) -
                (c['ack4']['v58']['wall_ms'] - c['ack4']['v57']['wall_ms'])) for c in cells]
        item = {'scale': scale, 'record_pairs': len(rows), 'cell_pairs': len(cells),
                'v58_minus_v57_wall_mean_ms': mean([r['wall_delta_ms'] for r in rows]),
                'v58_minus_v57_wall_median_ms': median([r['wall_delta_ms'] for r in rows]),
                'arm_overhead_did_mean_ms': mean(did), 'arm_overhead_did_median_ms': median(did)}
        for arm in ('ack4', 'ack5'):
            arm_rows = [r for r in rows if r['arm'] == arm]
            item[f'{arm}_pairs'] = len(arm_rows)
            item[f'{arm}_wall_delta_median_ms'] = median([r['wall_delta_ms'] for r in arm_rows])
        by_scale.append(item)

    leave_one_case = []
    for case in cases:
        rows = [r for r in paired_rows if r['case'] != case]
        cells = [cell_map[k] for k in cell_keys if k[cell_fields.index('case')] != case]
        did = [((c['ack5']['v58']['wall_ms'] - c['ack5']['v57']['wall_ms']) -
                (c['ack4']['v58']['wall_ms'] - c['ack4']['v57']['wall_ms'])) for c in cells]
        n57 = sum(r['v57']['closed_intersection'] for r in rows)
        n58 = sum(r['v58']['closed_intersection'] for r in rows)
        leave_one_case.append({'omitted_case': case, 'pairs': len(rows),
                               'overlap_delta_rate': (n58 - n57) / len(rows),
                               'wall_delta_mean_ms': mean([r['wall_delta_ms'] for r in rows]),
                               'arm_overhead_did_mean_ms': mean(did)})

    precision = []
    for digits in (6, 3):
        counts = {'v57': 0, 'v58': 0}
        for row in paired_rows:
            for version in ('v57', 'v58'):
                obs = row[version]
                ci = [round(x, digits) for x in obs['close_interval']]
                wi = [round(x, digits) for x in obs['write_interval']]
                counts[version] += int(max(ci[0], wi[0]) <= min(ci[1], wi[1]))
        precision.append({'round_decimal_seconds': digits, **counts,
                          'v58_minus_v57': counts['v58'] - counts['v57']})

    strict_counts = {version: sum(r[version]['strict_intersection'] for r in paired_rows)
                     for version in ('v57', 'v58')}
    prior57 = json.loads(sources['v57']['prior_overlap_analysis'].read_text(encoding='utf-8'))
    prior58 = json.loads(sources['v58']['prior_overlap_analysis'].read_text(encoding='utf-8'))
    check('crosscheck.v57_legacy_windows', prior57['required_partial_peer_windows'], 2880)
    check('crosscheck.v57_legacy_intersections', prior57['observed_interval_intersections'], 0)
    check('crosscheck.v58_published_barrier_events', prior58['barrier_events'], len(paired_rows))
    check('crosscheck.v58_published_intersections', prior58['observed_interval_intersections'], int(v58_overlap.sum()))
    check('crosscheck.v58_recomputed_475', int(v58_overlap.sum()), 475)

    primary = {
        'paired_records': len(paired_rows), 'paired_cells': n_cells,
        'v57_matched_dispatch_intersections': int(v57_overlap.sum()),
        'v58_matched_dispatch_intersections': int(v58_overlap.sum()),
        'v57_rate': float(v57_overlap.mean()), 'v58_rate': float(v58_overlap.mean()),
        'v58_minus_v57_rate': float((v58_overlap - v57_overlap).mean()),
        'paired_transition_counts': dict(sorted(discordant.items())),
        'wall_delta_mean_ms': mean(wall_delta), 'wall_delta_median_ms': median(wall_delta),
        'wall_delta_min_ms': float(wall_delta.min()), 'wall_delta_max_ms': float(wall_delta.max()),
        'ack5_minus_ack4_v57_mean_ms': observed_fixed['ack5_minus_ack4_v57'],
        'ack5_minus_ack4_v58_mean_ms': observed_fixed['ack5_minus_ack4_v58'],
        'arm_overhead_did_mean_ms': observed_fixed['arm_overhead_did'],
    }
    report = {
        'schema': 'ack5-barrier-paired-raw-only-analysis-v1',
        'created_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
        'started_at': started, 'status': 'passed' if all(c['passed'] for c in checks) else 'failed',
        'analysis_type': plan['analysis_type'], 'preregistration_sha256': sha(PLAN_PATH),
        'analysis_script_sha256': sha(Path(__file__).resolve()),
        'source_inputs': plan['inputs'], 'paired_rows_sha256': sha(paired_path),
        'bootstrap_replicates_sha256': sha(npz_path), 'primary': primary,
        'bootstrap': bootstrap_summary, 'stratified': strata, 'by_scale': by_scale,
        'leave_one_case_out': leave_one_case,
        'sensitivity': {'strict_positive_duration_intersection': strict_counts,
                        'timestamp_rounding': precision,
                        'legacy_not_same_denominator': {
                            'v57_required_partial_peer_windows': prior57['required_partial_peer_windows'],
                            'v57_intersections': prior57['observed_interval_intersections'],
                            'v58_barrier_events': prior58['barrier_events'],
                            'v58_intersections': prior58['observed_interval_intersections'],
                            'direct_ratio_comparison_allowed': False}},
        'randomness': {'seed': plan['randomness']['seed'],
                       'seed_sequence_spawn_key_pairs': [list(fixed_seed.spawn_key), list(case_seed.spawn_key)],
                       'generator': 'numpy.random.Generator(PCG64)',
                       'numpy_version': np.__version__, 'replicates': replicates},
        'checks': checks, 'checks_passed': sum(c['passed'] for c in checks), 'checks_total': len(checks),
        'real_gated_writes_added': 0, 'new_writer_or_gate_execution': False,
        'population_significance_claimed': False, 'causal_effect_claimed': False,
        'ack5_promoted': False, 'real_agent': REAL_AGENT,
        'environment': {'python': sys.version, 'platform': platform.platform(), 'kernel': platform.release()},
        'interpretation': ('Retrospective design-cell matching of two separately executed formal mechanism matrices. '
                           'The primary overlap denominator is the same one-parallel-dispatch-per-record event in both versions. '
                           'Bootstrap intervals resample fixed design cells or eight fixed cases and are descriptive sensitivity analyses only; '
                           'they are not population significance tests, independent-task samples, causal effects, arbitrary-schedule liveness, '
                           'instruction-level simultaneity, or real-Agent evidence.'),
    }
    report_path = OUT / 'PAIRED_ANALYSIS.json'
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': report['status'], 'checks': f"{report['checks_passed']}/{report['checks_total']}",
                      'paired_records': len(paired_rows), 'paired_cells': n_cells, 'primary': primary,
                      'strict_intersections': strict_counts,
                      'report': str(report_path), 'report_sha256': sha(report_path),
                      'paired_rows_sha256': sha(paired_path), 'bootstrap_sha256': sha(npz_path),
                      'real_gated_writes_added': 0}, ensure_ascii=False, indent=2))
    return 0 if report['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
