#!/usr/bin/env python3
"""Independent reread and recomputation for the paired v0.59 raw-only analysis."""
from datetime import datetime, timedelta, timezone
import ast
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
REPORT_PATH = OUT / 'PAIRED_ANALYSIS.json'
PAIRED_PATH = OUT / 'paired_rows.jsonl'
NPZ_PATH = OUT / 'bootstrap_replicates.npz'
AUDIT_PATH = OUT / 'INDEPENDENT_AUDIT.json'


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def load_jsonl(path):
    return [json.loads(x) for x in path.read_text(encoding='utf-8').splitlines() if x.strip()]


def canonical(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def main():
    plan = json.loads(PLAN_PATH.read_text(encoding='utf-8'))
    report = json.loads(REPORT_PATH.read_text(encoding='utf-8'))
    paired = load_jsonl(PAIRED_PATH)
    checks = []

    def check(name, condition, actual=None, expected=None):
        checks.append({'id': name, 'passed': bool(condition), 'actual': actual, 'expected': expected})

    def close(name, actual, expected, tolerance=1e-12):
        check(name, math.isclose(float(actual), float(expected), rel_tol=0, abs_tol=tolerance), actual, expected)

    check('report.status', report['status'] == 'passed', report['status'], 'passed')
    check('report.internal_checks', report['checks_passed'] == report['checks_total'] and
          all(x['passed'] for x in report['checks']), f"{report['checks_passed']}/{report['checks_total']}", 'all passed')
    check('report.check_ids_unique', len({x['id'] for x in report['checks']}) == len(report['checks']))
    check('plan.before_report', plan['created_at'] < report['created_at'], report['created_at'], 'after preregistration')
    check('plan.hash_binding', report['preregistration_sha256'] == sha(PLAN_PATH))
    analyzer = ROOT / 'experiments/pipeline/analyze_ack5_barrier_paired.py'
    check('analyzer.hash_binding', report['analysis_script_sha256'] == plan['analysis_script_sha256'] == sha(analyzer))
    check('paired_rows.hash_binding', report['paired_rows_sha256'] == sha(PAIRED_PATH))
    check('bootstrap.hash_binding', report['bootstrap_replicates_sha256'] == sha(NPZ_PATH))

    source_rows = {}
    for version, spec in plan['inputs'].items():
        for kind in ('raw', 'summary', 'independent_audit', 'prior_overlap_analysis'):
            path = ROOT / spec[kind]['path']
            check(f'{version}.{kind}.unchanged', sha(path) == spec[kind]['sha256'])
        rows = load_jsonl(ROOT / spec['raw']['path'])
        check(f'{version}.count', len(rows) == 768, len(rows), 768)
        source_rows[version] = rows

    fields = plan['pairing']['record_key']
    maps = {}
    for version, rows in source_rows.items():
        maps[version] = {tuple(row[f] for f in fields): row for row in rows}
        check(f'{version}.unique_keys', len(maps[version]) == len(rows))
    check('key_sets.equal', set(maps['v57']) == set(maps['v58']))
    actual_by_key = {tuple(row[f] for f in fields): row for row in paired}
    check('paired.key_set', set(actual_by_key) == set(maps['v57']))
    check('paired.count', len(paired) == len(actual_by_key) == 768)

    def independently_observe(row):
        events = [e for e in row['schedule_events'] if e['kind'] == 'parallel']
        if len(events) != 1:
            raise AssertionError('parallel event count')
        event = events[0]
        close_action = [a for a in event['actions'] if a['kind'] == 'close']
        write_action = [a for a in event['actions'] if a['kind'] == 'write' and a.get('chunk') == 2]
        if len(close_action) != 1 or len(write_action) != 1:
            raise AssertionError('parallel action count')
        ca, wa = close_action[0], write_action[0]
        cr = row['writer_reports'][ca['role']]['attempts'][ca.get('phase', 'initial')]
        wr = row['writer_reports'][wa['role']]['attempts'][wa.get('phase', 'initial')]
        chunk = [c for c in wr['chunks'] if c['index'] == 2]
        if len(chunk) != 1:
            raise AssertionError('chunk count')
        ci = [float(cr['close_started_epoch']), float(cr['close_finished_epoch'])]
        wi = [float(chunk[0]['started_epoch']), float(chunk[0]['finished_epoch'])]
        closed = max(ci[0], wi[0]) <= min(ci[1], wi[1])
        strict = max(ci[0], wi[0]) < min(ci[1], wi[1])
        release = None
        if row['schema'] == 'ack5-barrier-overlap-record-v1':
            barrier = row['barrier_dispatches']
            if len(barrier) != 1:
                raise AssertionError('barrier count')
            release = float(barrier[0]['release_epoch'])
            if not (ci[0] >= release and wi[0] >= release):
                raise AssertionError('post-release operation')
        return {'run_id': row['run_id'], 'event_index': event['event_index'],
                'close_role': ca['role'], 'write_role': wa['role'],
                'close_phase': ca.get('phase', 'initial'), 'write_phase': wa.get('phase', 'initial'),
                'close_interval': ci, 'write_interval': wi, 'release_epoch': release,
                'closed_intersection': closed, 'strict_intersection': strict,
                'wall_ms': float(row['wall_ms'])}

    expected_rows = []
    for key in sorted(maps['v57']):
        actual = actual_by_key[key]
        expected = {f: key[i] for i, f in enumerate(fields)}
        cell_key = tuple(expected[f] for f in plan['pairing']['cell_key'])
        expected['cell_id'] = canonical(cell_key)
        for version in ('v57', 'v58'):
            obs = independently_observe(maps[version][key])
            expected[version] = obs
            check(f'row.{canonical(key)}.{version}', canonical(actual[version]) == canonical(obs))
        expected['overlap_delta'] = int(expected['v58']['closed_intersection']) - int(expected['v57']['closed_intersection'])
        expected['wall_delta_ms'] = expected['v58']['wall_ms'] - expected['v57']['wall_ms']
        check(f'row.{canonical(key)}.deltas',
              actual['overlap_delta'] == expected['overlap_delta'] and
              math.isclose(actual['wall_delta_ms'], expected['wall_delta_ms'], rel_tol=0, abs_tol=1e-12))
        expected_rows.append(expected)

    cell_fields = plan['pairing']['cell_key']
    cell_keys = sorted({tuple(row[f] for f in cell_fields) for row in expected_rows})
    cell_lookup = {key: {} for key in cell_keys}
    for row in expected_rows:
        cell_lookup[tuple(row[f] for f in cell_fields)][row['arm']] = row
    check('cells.count', len(cell_keys) == 384 and all(set(x) == {'ack4', 'ack5'} for x in cell_lookup.values()))
    n = len(cell_keys)
    o57 = np.array([[int(cell_lookup[k][a]['v57']['closed_intersection']) for a in ('ack4', 'ack5')] for k in cell_keys], dtype=np.int8)
    o58 = np.array([[int(cell_lookup[k][a]['v58']['closed_intersection']) for a in ('ack4', 'ack5')] for k in cell_keys], dtype=np.int8)
    w57 = np.array([[cell_lookup[k][a]['v57']['wall_ms'] for a in ('ack4', 'ack5')] for k in cell_keys], dtype=np.float64)
    w58 = np.array([[cell_lookup[k][a]['v58']['wall_ms'] for a in ('ack4', 'ack5')] for k in cell_keys], dtype=np.float64)
    arrays = {'overlap_v57': o57, 'overlap_v58': o58, 'overlap_delta': o58 - o57,
              'wall_delta': w58 - w57, 'ack5_minus_ack4_v57': w57[:, 1] - w57[:, 0],
              'ack5_minus_ack4_v58': w58[:, 1] - w58[:, 0],
              'arm_overhead_did': (w58[:, 1] - w58[:, 0]) - (w57[:, 1] - w57[:, 0])}

    primary = report['primary']
    check('primary.v57_overlap', int(o57.sum()) == primary['v57_matched_dispatch_intersections'] == 0)
    check('primary.v58_overlap', int(o58.sum()) == primary['v58_matched_dispatch_intersections'] == 475)
    transitions = {}
    for a, b in zip(o57.ravel(), o58.ravel()):
        transitions[f'{int(a)}->{int(b)}'] = transitions.get(f'{int(a)}->{int(b)}', 0) + 1
    check('primary.transitions', transitions == primary['paired_transition_counts'], transitions)
    close('primary.wall_mean', (w58 - w57).mean(), primary['wall_delta_mean_ms'])
    close('primary.wall_median', statistics.median((w58 - w57).ravel()), primary['wall_delta_median_ms'])
    close('primary.did', arrays['arm_overhead_did'].mean(), primary['arm_overhead_did_mean_ms'])

    ss = np.random.SeedSequence(plan['randomness']['seed'])
    s1, s2 = ss.spawn(2)
    fixed_indices = np.random.Generator(np.random.PCG64(s1)).integers(0, n, size=(10000, n), dtype=np.int16)
    case_indices = np.random.Generator(np.random.PCG64(s2)).integers(0, 8, size=(10000, 8), dtype=np.int8)
    cases = sorted({k[0] for k in cell_keys})
    check('cases.expected_order', cases == sorted({row['case'] for row in expected_rows}))
    groups = [np.array([i for i, key in enumerate(cell_keys) if key[0] == case], dtype=np.int64) for case in cases]
    check('cases.cells_per_case', all(len(g) == 48 for g in groups))
    case_arrays = {name: np.stack([value[g] for g in groups]) for name, value in arrays.items()}

    def independent_draws(values, indices):
        answer = {name: [] for name in values}
        for draw in indices:
            for name, array in values.items():
                sample = array[draw]
                answer[name].append(float(sample.mean()))
        return {name: np.asarray(vals, dtype=np.float64) for name, vals in answer.items()}

    with np.load(NPZ_PATH) as saved:
        check('npz.fixed_indices', np.array_equal(saved['fixed_cell_indices'], fixed_indices))
        check('npz.case_indices', np.array_equal(saved['case_indices'], case_indices))
        for label, values, indices in (('fixed', arrays, fixed_indices), ('case', case_arrays, case_indices)):
            recomputed = independent_draws(values, indices)
            for name, draws in recomputed.items():
                stored = saved[f'{label}__{name}']
                check(f'npz.{label}.{name}.all_10000', np.allclose(stored, draws, rtol=0, atol=1e-12))
                lo, hi = np.percentile(draws, [2.5, 97.5], method='linear')
                view = 'fixed_cell' if label == 'fixed' else 'case_cluster'
                reported = report['bootstrap'][view]['metrics'][name]
                close(f'ci.{label}.{name}.lo', reported['ci95_percentile'][0], lo)
                close(f'ci.{label}.{name}.hi', reported['ci95_percentile'][1], hi)
                close(f'observed.{label}.{name}', reported['observed'], arrays[name].mean())

    strict = {version: sum(row[version]['strict_intersection'] for row in expected_rows) for version in ('v57', 'v58')}
    check('sensitivity.strict', strict == report['sensitivity']['strict_positive_duration_intersection'], strict)
    for item in report['sensitivity']['timestamp_rounding']:
        digits = item['round_decimal_seconds']
        counts = {'v57': 0, 'v58': 0}
        for row in expected_rows:
            for version in ('v57', 'v58'):
                ci = [round(x, digits) for x in row[version]['close_interval']]
                wi = [round(x, digits) for x in row[version]['write_interval']]
                counts[version] += int(max(ci[0], wi[0]) <= min(ci[1], wi[1]))
        check(f'sensitivity.round.{digits}', counts['v57'] == item['v57'] and counts['v58'] == item['v58'], counts)

    tree = ast.parse(analyzer.read_text(encoding='utf-8'))
    imports = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name.split('.')[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module.split('.')[0])
    prohibited = {'subprocess', 'ctypes', 'socket', 'os', 'requests', 'docker'}
    check('analyzer.no_execution_or_network_imports', not (imports & prohibited), sorted(imports))
    check('evidence.no_new_writes', report['real_gated_writes_added'] == 0 and not report['new_writer_or_gate_execution'])
    check('evidence.no_population_claim', not report['population_significance_claimed'])
    check('evidence.no_causal_claim', not report['causal_effect_claimed'])
    check('evidence.ack5_unpromoted', not report['ack5_promoted'])
    real = report['real_agent']
    check('evidence.real_agent_null', real['execution_ready'] is False and
          all(real.get(k) is None for k in ('cir', 'delta', 'pi', 'pi_obs', 'wall', 'tail', 'throughput', 'tokens', 'uptake')))
    check('evidence.legacy_denominator_blocked',
          report['sensitivity']['legacy_not_same_denominator']['direct_ratio_comparison_allowed'] is False)

    audit = {
        'schema': 'ack5-barrier-paired-independent-audit-v1',
        'created_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
        'status': 'passed' if all(x['passed'] for x in checks) else 'failed',
        'preregistration_sha256': sha(PLAN_PATH), 'analysis_sha256': sha(REPORT_PATH),
        'paired_rows_sha256': sha(PAIRED_PATH), 'bootstrap_replicates_sha256': sha(NPZ_PATH),
        'analysis_script_sha256': sha(analyzer), 'auditor_script_sha256': sha(Path(__file__).resolve()),
        'raw_records_independently_reread': sum(len(x) for x in source_rows.values()),
        'paired_records_independently_recomputed': len(expected_rows),
        'bootstrap_draws_independently_recomputed': 2 * 7 * 10000,
        'bootstrap_indices_independently_regenerated': int(fixed_indices.size + case_indices.size),
        'checks': checks, 'checks_passed': sum(x['passed'] for x in checks), 'checks_total': len(checks),
        'primary_recomputed': {'v57': int(o57.sum()), 'v58': int(o58.sum()),
                               'wall_delta_median_ms': float(statistics.median((w58 - w57).ravel())),
                               'arm_overhead_did_mean_ms': float(arrays['arm_overhead_did'].mean())},
        'new_gated_writes': 0, 'population_significance_claimed': False, 'causal_effect_claimed': False,
        'ack5_promoted': False, 'real_agent': report['real_agent'],
        'environment': {'python': sys.version, 'numpy': np.__version__, 'platform': platform.platform()},
    }
    AUDIT_PATH.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': audit['status'], 'checks': f"{audit['checks_passed']}/{audit['checks_total']}",
                      'raw_records_reread': audit['raw_records_independently_reread'],
                      'bootstrap_draws_recomputed': audit['bootstrap_draws_independently_recomputed'],
                      'primary': audit['primary_recomputed'], 'report': str(AUDIT_PATH),
                      'sha256': sha(AUDIT_PATH), 'new_gated_writes': 0}, ensure_ascii=False, indent=2))
    return 0 if audit['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
