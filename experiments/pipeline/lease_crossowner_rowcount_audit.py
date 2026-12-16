"""Independent raw-disk audit for row-count versus union-overflow evidence."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline import lease_crossowner_rowcount as rowcount
from pipeline.agent_study_statistics import holm_adjust, task_cluster_sign_flip


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def independent_layout(row: dict, disk_rows: list[dict], union: str) -> bool:
    family, n = rowcount.parse_scenario(row['scenario'])
    extra = family in ('path-priority', 'expired-tail', 'own-tail')
    if len(disk_rows) != n + int(extra) or row['configured_symbol_rows'] != n:
        return False
    size = len(union.encode())
    if family in ('overflow-noncontract', 'overflow-conflict'):
        return size > 1023
    if size != 1023:
        return False
    if family == 'exact-conflict':
        return union.endswith('_helper')
    if family in ('expired-tail', 'own-tail', 'path-priority'):
        return not union.endswith('_helper')
    return True


def independent_semantics(row: dict, rejects: list[dict], client_ast: bool) -> bool:
    expected = rowcount.EXPECTED[row['family']]
    verdicts = row.get('server_verdicts', [])
    if expected == 'correct_admission':
        return not rejects and (client_ast or any(v.get('decision') == 'admit' for v in verdicts))
    if len(rejects) != 1 or rejects[0].get('errno') != 'EACCES':
        return False
    reject = rejects[0]
    if expected == 'true_refusal':
        symbols = reject.get('symbols', '')
        return ((client_ast or any(v.get('decision') == 'deny' for v in verdicts)) and
                reject.get('syscall') == 'close-symbol' and
                reject.get('lease_holder') != 'symbol-union-overflow' and
                symbols == row['active_symbol_union'] and len(symbols.encode()) == 1023 and
                symbols.endswith('_helper'))
    if expected == 'overflow_refusal':
        return (not client_ast and not verdicts and
                reject.get('lease_holder') == 'symbol-union-overflow' and reject.get('symbols') == '*')
    if expected == 'path_refusal':
        return (not client_ast and not verdicts and
                reject.get('lease_holder') == 'path-owner' and reject.get('symbols') == '*')
    return False


def disk_evidence(row: dict) -> tuple[str, dict, list[dict], list[dict], str]:
    base = Path(row['base_path']).read_bytes()
    payload = Path(row['payload_path']).read_bytes()
    final_path = Path(row['target_path'])
    final = final_path.read_bytes() if final_path.exists() else None
    report = json.loads(Path(row['report_path']).read_text(encoding='utf-8'))
    stdout_report = json.loads(Path(row['stdout_path']).read_text(encoding='utf-8'))
    rejects = [json.loads(Path(path).read_text(encoding='utf-8')) for path in row['reject_record_paths']]
    lease_path = Path(row['leases_path'])
    disk_rows = []
    for line in lease_path.read_text(encoding='utf-8').splitlines():
        fields = line.split('\t')
        if len(fields) == 5:
            disk_rows.append({'target': fields[0], 'owner': fields[1], 'expires': int(fields[2]),
                              'token': fields[3], 'symbols': fields[4]})
    expected_rows = [
        {'target': row['write_target_path'], 'owner': item['owner'], 'expires': item['expires'],
         'token': disk_rows[i]['token'] if i < len(disk_rows) else None, 'symbols': item['symbols']}
        for i, item in enumerate(row['lease_rows'])
    ]
    union = ','.join(
        item['symbols'] for item in disk_rows
        if item['owner'] != 'writer' and item['expires'] > row['lease_observed_at'] and item['symbols'] != '*'
    )
    trace, audit = Path(row['trace_path']), Path(row['audit_path'])
    profile_path = Path(row['profile_path']) if row.get('profile_path') else None
    evidence = {
        'base_hash': hashlib.sha256(base).hexdigest() == row['base_sha256'],
        'payload_hash': hashlib.sha256(payload).hexdigest() == row['payload_sha256'],
        'final_hash': ((final is None and row['final_sha256'] is None) or
                       (final is not None and hashlib.sha256(final).hexdigest() == row['final_sha256'])),
        'report': report == row['writer_report'] and stdout_report == report,
        'reject_count': len(rejects) == row['reject_records'],
        'reject_contents': rejects == row['reject_records_parsed'],
        'reject_hashes': all(sha256(Path(row['reject_dir'], name)) == digest
                             for name, digest in row['reject_sha256'].items()),
        'gate_hash': sha256(Path(row['gate_path'])) == row['gate_sha256'],
        'lease_hash': sha256(lease_path) == row['lease_sha256_after'] == row['lease_sha256_before'],
        'lease_rows': disk_rows == expected_rows,
        'union': union == row['active_symbol_union'] and len(union.encode()) == row['active_symbol_union_chars'],
        'layout': independent_layout(row, disk_rows, union),
        'trace_hash': ((not trace.exists() and row['trace_sha256'] is None) or
                       (trace.exists() and sha256(trace) == row['trace_sha256'])),
        'audit_hash': ((not audit.exists() and row['audit_sha256'] is None) or
                       (audit.exists() and sha256(audit) == row['audit_sha256'])),
        'profile_hash': (profile_path is None or
                         (row['profile_sha256'] is None and not profile_path.exists() and
                          rowcount.EXPECTED[row['family']] in ('overflow_refusal', 'path_refusal')) or
                         (row['profile_sha256'] is not None and profile_path.exists() and
                          sha256(profile_path) == row['profile_sha256'])),
        'residual': not [p for p in Path(row['work']).iterdir()
                         if '.cfs-shadow' in p.name or p.name.endswith('.cfs-base') or p.name.endswith('.cfs-refs')],
    }
    denied = any(report.get(key) is not None for key in
                 ('open_errno', 'operation_errno', 'write_errno', 'close_errno')) or bool(rejects)
    infrastructure = bool(row['timeout'] or row['returncode'] != 0 or 'parse_error' in report or
                          report.get('writer_exception') or row['reject_parse_errors'] or final is None)
    expected = rowcount.EXPECTED[row['family']]
    if infrastructure:
        outcome = 'infrastructure_error'
    elif expected == 'correct_admission':
        outcome = 'false_refusal' if denied else ('correct_admission' if final == payload else 'other_error')
    elif final != base:
        outcome = 'missed_refusal'
    elif not denied:
        outcome = 'other_error'
    elif expected == 'true_refusal':
        outcome = 'true_refusal'
    elif expected == 'overflow_refusal':
        outcome = ('overflow_refusal' if any(r.get('lease_holder') == 'symbol-union-overflow' for r in rejects)
                   else 'refusal_without_overflow_marker')
    elif expected == 'path_refusal':
        outcome = ('path_refusal' if any(r.get('lease_holder') == 'path-owner' for r in rejects)
                   else 'refusal_without_path_priority')
    else:
        outcome = 'other_error'
    return outcome, evidence, rejects, disk_rows, union


def outcome_counts(rows: list[dict]) -> dict:
    counts = Counter(row['outcome'] for row in rows)
    result = dict(sorted(counts.items()))
    result['rows'] = len(rows)
    result['infrastructure_errors'] = counts['infrastructure_error']
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, default=ROOT / 'results' / 'lease_crossowner_rowcount')
    parser.add_argument('--development', action='store_true')
    args = parser.parse_args()
    out = args.out.resolve()
    validation_path, raw_path = out / 'validation.json', out / 'runs.jsonl'
    validation = json.loads(validation_path.read_text(encoding='utf-8'))
    rows = [json.loads(line) for line in raw_path.read_text(encoding='utf-8').splitlines() if line.strip()]
    if args.development:
        expected = {
            'seed': 2026120820, 'exact': [64, 65], 'overflow': [65], 'path_filter': [65],
            'gates': ['moa1', 'stable', 'persistent'], 'variants': ['stable', 'persistent'],
            'pairs': 2, 'bootstrap': 100, 'core': 27, 'performance': 16, 'raw': 43,
        }
    else:
        expected = {
            'seed': 2026120820, 'exact': [16, 32, 64, 65, 96, 128],
            'overflow': [65, 96, 128, 256], 'path_filter': [65, 128],
            'gates': list(rowcount.GATES), 'variants': list(rowcount.VARIANTS),
            'pairs': 12, 'bootstrap': 10000, 'core': 182, 'performance': 864, 'raw': 1046,
        }
    checks = []

    def add(name, condition, actual=None, wanted=None):
        checks.append({'id': name, 'passed': bool(condition), 'actual': actual, 'expected': wanted})

    add('validation.status', validation['status'] == 'passed', validation['status'], 'passed')
    shape = [validation['seed'], validation['exact_row_counts'], validation['overflow_row_counts'],
             validation['path_filter_row_counts'], validation['gates'], validation['variants'],
             validation['performance_pairs_per_cell'], validation['raw_runs']]
    wanted_shape = [expected['seed'], expected['exact'], expected['overflow'], expected['path_filter'],
                    expected['gates'], expected['variants'], expected['pairs'], expected['raw']]
    add('validation.formal_shape', shape == wanted_shape, shape, wanted_shape)
    add('raw.sha256', sha256(raw_path) == validation['raw_runs_sha256'], sha256(raw_path), validation['raw_runs_sha256'])
    add('raw.counts', len(rows) == expected['raw'], len(rows), expected['raw'])
    add('raw.unique_ids', len({r['run_id'] for r in rows}) == len(rows), len({r['run_id'] for r in rows}), len(rows))
    add('raw.matrix_counts', dict(Counter(r['matrix'] for r in rows)) ==
        {'core': expected['core'], 'performance': expected['performance']},
        dict(Counter(r['matrix'] for r in rows)), {'core': expected['core'], 'performance': expected['performance']})
    add('raw.core_gate_counts', dict(Counter(r['gate'] for r in rows if r['matrix'] == 'core')) ==
        {gate: expected['core'] // len(expected['gates']) for gate in expected['gates']},
        dict(Counter(r['gate'] for r in rows if r['matrix'] == 'core')), 'balanced core gates')
    add('raw.performance_arm_counts', dict(Counter(r['arm'] for r in rows if r['matrix'] == 'performance')) ==
        {'original': expected['performance'] // 2, 'candidate': expected['performance'] // 2},
        dict(Counter(r['arm'] for r in rows if r['matrix'] == 'performance')), 'balanced timing arms')

    mismatches, evidence_failures, semantic_failures, server_failures = [], [], [], []
    server_cache = {}
    for row in rows:
        outcome, evidence, rejects, disk_rows, union = disk_evidence(row)
        if outcome != row['outcome']:
            mismatches.append({'run_id': row['run_id'], 'raw': row['outcome'], 'audit': outcome})
        if not all(evidence.values()):
            evidence_failures.append({'run_id': row['run_id'],
                                      'checks': {k: v for k, v in evidence.items() if not v}})
        client_ast = Path(row['trace_path']).exists() and Path(row['trace_path']).stat().st_size > 0
        if not independent_semantics(row, rejects, client_ast):
            semantic_failures.append(row['run_id'])
        server_path = row.get('server_events_path')
        recorded = row.get('server_verdicts', [])
        if server_path:
            if server_path not in server_cache:
                server_cache[server_path] = [json.loads(line) for line in Path(server_path).read_text(
                    encoding='utf-8').splitlines() if line.strip()]
            events = server_cache[server_path]
            if any(verdict not in events for verdict in recorded):
                server_failures.append({'run_id': row['run_id'], 'reason': 'recorded verdict absent from server log'})
            if rowcount.EXPECTED[row['family']] in ('overflow_refusal', 'path_refusal') and recorded:
                server_failures.append({'run_id': row['run_id'], 'reason': 'fail-closed case reached AST server'})
            if rowcount.EXPECTED[row['family']] in ('correct_admission', 'true_refusal') and len(recorded) != 1:
                server_failures.append({'run_id': row['run_id'], 'reason': 'missing or duplicate verdict',
                                        'count': len(recorded)})
        elif recorded:
            server_failures.append({'run_id': row['run_id'], 'reason': 'non-socket row has server verdict'})
    add('disk.independent_outcomes', not mismatches, mismatches[:10], [])
    add('disk.byte_report_reject_lease_layout_gate_evidence', not evidence_failures, evidence_failures[:5], [])
    add('disk.scenario_ast_semantics', not semantic_failures, semantic_failures[:10], [])
    add('disk.server_verdict_traceback', not server_failures, server_failures[:10], [])

    core = [r for r in rows if r['matrix'] == 'core']
    performance = [r for r in rows if r['matrix'] == 'performance']
    recomputed = outcome_counts(core)
    expected_core = {
        'correct_admission': 10 * len(expected['gates']), 'true_refusal': 6 * len(expected['gates']),
        'overflow_refusal': 8 * len(expected['gates']), 'path_refusal': 2 * len(expected['gates']),
        'rows': expected['core'], 'infrastructure_errors': 0,
    } if not args.development else {
        'correct_admission': 12, 'true_refusal': 6, 'overflow_refusal': 6,
        'path_refusal': 3, 'rows': 27, 'infrastructure_errors': 0,
    }
    add('counts.core_exact', recomputed == expected_core and recomputed == validation['core_outcomes'],
        recomputed, expected_core)
    per_gate_failures = []
    for gate in expected['gates']:
        recomputed_gate = outcome_counts([r for r in core if r['gate'] == gate])
        if recomputed_gate != validation['per_gate'][gate]:
            per_gate_failures.append(gate)
    add('counts.per_gate_match', not per_gate_failures, per_gate_failures, [])
    add('safety.every_refusal_preserves_base', all(not r['final_changed'] for r in core
                                                    if r['expected'] != 'correct_admission'),
        sum(r['final_changed'] for r in core if r['expected'] != 'correct_admission'), 0)
    above64 = [r for r in core if r['family'].startswith('exact-') and r['configured_symbol_rows'] > 64]
    expected_above64 = (6 * len(expected['gates']) if not args.development else 2 * len(expected['gates']))
    add('safety.above64_exact_byte_not_rowcount_semantics', len(above64) == expected_above64 and
        all(r['outcome_correct'] and r['active_symbol_union_chars'] == 1023 for r in above64),
        outcome_counts(above64), 'all above-64 exact cases correct')
    overflow_rows = [r for r in core if r['expected'] == 'overflow_refusal']
    add('safety.overflow_without_client_or_server_ast',
        all(not r['ast_invoked'] and not r['server_ast_invoked'] for r in overflow_rows),
        [sum(r['ast_invoked'] for r in overflow_rows), sum(r['server_ast_invoked'] for r in overflow_rows)], [0, 0])
    filtered = [r for r in core if r['family'] in ('expired-tail', 'own-tail')]
    add('safety.expired_and_own_tail_filtered', all(
        r['outcome'] == 'correct_admission' and r['active_symbol_union_chars'] == 1023 and
        not r['active_symbol_union'].endswith('_helper') for r in filtered), outcome_counts(filtered), 'all admitted')
    path_rows = [r for r in core if r['family'] == 'path-priority']
    add('safety.path_priority_above64', all(r['outcome'] == 'path_refusal' and
        not r['ast_invoked'] and not r['server_ast_invoked'] for r in path_rows), outcome_counts(path_rows), 'all path refusals')

    performance_failures, raw_p_values = [], {}
    for variant in expected['variants']:
        for n in expected['exact']:
            cell = [r for r in performance if r['variant'] == variant and r['configured_symbol_rows'] == n]
            for block in range(expected['pairs']):
                pair = [r for r in cell if r['block'] == block]
                if (len(pair) != 2 or {r['arm'] for r in pair} != {'original', 'candidate'} or
                        not all(r['outcome'] == 'correct_admission' for r in pair)):
                    performance_failures.append([variant, n, block])
            original = [next(r for r in cell if r['block'] == b and r['arm'] == 'original')['wall_ms']
                        for b in range(expected['pairs'])]
            candidate = [next(r for r in cell if r['block'] == b and r['arm'] == 'candidate')['wall_ms']
                         for b in range(expected['pairs'])]
            deltas = [a - b for a, b in zip(candidate, original)]
            local_seed = expected['seed'] + rowcount.VARIANTS.index(variant) * 1009 + rowcount.EXACT_COUNTS.index(n)
            sign = task_cluster_sign_flip(deltas, resamples=expected['bootstrap'], seed=local_seed)
            key = f'{variant}:n{n}'
            raw_p_values[key] = sign['p_two_sided']
            recorded = validation['performance']['variants'][variant][str(n)]
            if (not math.isclose(recorded['delta']['mean'], statistics.fmean(deltas), rel_tol=0, abs_tol=1e-12) or
                    recorded['sign_flip']['p_two_sided'] != sign['p_two_sided'] or
                    recorded['pairs'] != expected['pairs']):
                performance_failures.append([variant, n, 'recorded-statistics-mismatch'])
    adjustments = holm_adjust(raw_p_values)
    for variant in expected['variants']:
        for n in expected['exact']:
            key = f'{variant}:n{n}'
            if validation['performance']['variants'][variant][str(n)]['holm']['adjusted_p'] != adjustments[key]['adjusted_p']:
                performance_failures.append([variant, n, 'holm-mismatch'])
    add('performance.paired_outcomes_and_raw_statistics', not performance_failures, performance_failures[:10], [])
    add('performance.family_size', validation['performance']['family_size'] ==
        len(expected['variants']) * len(expected['exact']) == len(raw_p_values),
        validation['performance']['family_size'], len(raw_p_values))

    frozen_failures = []
    for label, item in validation['metadata']['asset_hashes'].items():
        if not Path(item['path']).is_file() or sha256(Path(item['path'])) != item['sha256']:
            frozen_failures.append(label)
    add('hashes.all_original_and_candidate_assets_frozen', not frozen_failures, frozen_failures, [])
    candidate_failures = []
    for meta in validation['metadata']['candidate_builds']:
        for kind in ('original_c', 'original_so', 'candidate_c', 'candidate_so'):
            if sha256(Path(meta[kind])) != meta[f'{kind}_sha256']:
                candidate_failures.append(f"{meta['variant']}:{kind}")
        if meta['promoted'] is not False:
            candidate_failures.append(f"{meta['variant']}:promoted")
    add('candidates.v34_hash_and_unpromoted', not candidate_failures and validation['promoted'] is False,
        candidate_failures, [])
    ids = [c['id'] for c in validation['checks']]
    add('validation.unique_check_ids', len(ids) == len(set(ids)), len(ids), len(set(ids)))
    add('validation.check_count_consistency', validation['checks_total'] == len(ids) and
        validation['checks_passed'] == sum(c['passed'] for c in validation['checks']) == validation['checks_total'],
        [validation['checks_passed'], validation['checks_total']], 'all passed')
    metadata = validation['metadata']
    for key, path_key in [('moa1_c_sha256', 'moa1_c'), ('moa1_so_sha256', 'moa1_so'),
                          ('symbol_diff_sha256', 'symbol_diff'), ('driver_sha256', 'driver'),
                          ('preregistration_sha256', 'preregistration'),
                          ('propagation_validation_sha256', 'propagation_validation')]:
        add(f'hash.{key}', sha256(Path(metadata[path_key])) == metadata[key], metadata[key], metadata[key])
    prereg = json.loads(Path(metadata['preregistration']).read_text(encoding='utf-8'))
    add('prereg.seed_and_raw_frozen', prereg['seed'] == expected['seed'] and
        (args.development or prereg['expected_total_raw_runs'] == expected['raw']),
        [prereg['seed'], prereg.get('expected_total_raw_runs')], [expected['seed'], expected['raw']])
    add('prereg.source_validation_hash', metadata['propagation_validation_sha256'] ==
        prereg['source_reference']['propagation_validation_sha256'],
        metadata['propagation_validation_sha256'], prereg['source_reference']['propagation_validation_sha256'])
    add('real_agent.all_null', all(v is None for k, v in validation['real_agent_results'].items()
                                   if k != 'execution_ready') and
        validation['real_agent_results']['execution_ready'] is False,
        validation['real_agent_results'], 'all null and execution not ready')
    add('real_agent.no_agent_execution_claim', 'no LLM agents' in validation['evidence'],
        validation['evidence'], 'mechanism only')

    passed = sum(c['passed'] for c in checks)
    audit = {
        'schema': 'lease-crossowner-rowcount-independent-audit-v1',
        'status': 'passed' if passed == len(checks) else 'failed',
        'checks_passed': passed, 'checks_total': len(checks), 'checks': checks,
        'recomputed_core_outcomes': recomputed, 'validation_sha256': sha256(validation_path),
        'raw_sha256': sha256(raw_path), 'python': sys.version,
        'evidence': 'independent final-byte, writer-report, reject, lease-row, union-layout, AST client/server trace, frozen asset, raw outcome and timing-statistics audit; not LLM-agent evidence',
        'real_agent_results': rowcount.REAL_AGENT_NULL,
    }
    output = out / 'audit.json'
    output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': audit['status'], 'checks_passed': passed, 'checks_total': len(checks),
                      'failed': [c for c in checks if not c['passed']],
                      'recomputed_core': recomputed, 'audit': str(output)}, ensure_ascii=False, indent=2))
    return 0 if audit['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
