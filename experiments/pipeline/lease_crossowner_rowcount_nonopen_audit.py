"""Independent raw-disk audit for non-open writes and alias evidence."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline import lease_crossowner_rowcount_nonopen as nonopen
from pipeline import lease_crossowner_rowcount_audit as base_audit
from pipeline import lease_crossowner_rowcount as rowcount
from pipeline.agent_study_statistics import holm_adjust, task_cluster_sign_flip


def sha256(path: Path) -> str:
    return base_audit.sha256(path)


def outcome_counts(rows: list[dict]) -> dict:
    return base_audit.outcome_counts(rows)


def independent_alias(row: dict) -> tuple[bool, dict]:
    operation = row['operation']
    if operation not in ('symlink', 'hardlink'):
        return row['alias_path'] is None and row['alias_sha256'] is None, {'nonalias_fields': True}
    alias = Path(row['alias_path'])
    target = Path(row['write_target_path'])
    final_alias = Path(row['alias_final_path'])
    exists = alias.exists() or alias.is_symlink()
    alias_bytes = alias.read_bytes() if exists else None
    final_alias_bytes = final_alias.read_bytes() if final_alias.exists() else None
    payload = Path(row['payload_path']).read_bytes()
    is_symlink = alias.is_symlink()
    same_inode = exists and os.path.samefile(alias, target)
    evidence = {
        'created': row['alias_created'] and exists,
        'kind': is_symlink == (operation == 'symlink'),
        'same_inode': same_inode == row['alias_same_inode'] and same_inode,
        'link_count': row['alias_link_count'] == (alias.stat().st_nlink if exists else None) and
                      (operation == 'symlink' or alias.stat().st_nlink >= 2),
        'alias_hash': alias_bytes is not None and hashlib.sha256(alias_bytes).hexdigest() == row['alias_sha256'],
        'frozen_alias_hash': final_alias_bytes == alias_bytes,
        'payload_bytes': (alias_bytes == payload) if row['outcome'] in
                         ('correct_admission', 'documented_hardlink_bypass') else True,
    }
    if operation == 'hardlink':
        evidence.update({'no_ast_or_reject': not row['ast_invoked'] and not row['server_ast_invoked'] and
                         row['reject_records'] == 0,
                         'target_payload': Path(row['target_path']).read_bytes() == payload})
    return all(evidence.values()), evidence


def hardlink_disk(row: dict) -> tuple[str, dict, list[dict], list[dict], str]:
    base = Path(row['base_path']).read_bytes()
    payload = Path(row['payload_path']).read_bytes()
    final = Path(row['target_path']).read_bytes()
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
    union = ','.join(item['symbols'] for item in disk_rows
                     if item['owner'] != 'writer' and item['expires'] > row['lease_observed_at'] and item['symbols'] != '*')
    trace, audit = Path(row['trace_path']), Path(row['audit_path'])
    profile_path = Path(row['profile_path']) if row.get('profile_path') else None
    evidence = {
        'base_hash': hashlib.sha256(base).hexdigest() == row['base_sha256'],
        'payload_hash': hashlib.sha256(payload).hexdigest() == row['payload_sha256'],
        'final_hash': hashlib.sha256(final).hexdigest() == row['final_sha256'],
        'final_payload': final == payload,
        'report': report == row['writer_report'] == stdout_report and report.get('write_complete') is True,
        'no_rejects': not rejects and row['reject_records'] == 0 and not row['reject_records_parsed'],
        'gate_hash': sha256(Path(row['gate_path'])) == row['gate_sha256'],
        'lease_hash': sha256(lease_path) == row['lease_sha256_after'] == row['lease_sha256_before'],
        'lease_rows': disk_rows == expected_rows,
        'union': union == row['active_symbol_union'] and len(union.encode()) == row['active_symbol_union_chars'],
        'layout': base_audit.independent_layout(row, disk_rows, union),
        'trace_absent': not trace.exists() and row['trace_sha256'] is None,
        'audit_hash': ((not audit.exists() and row['audit_sha256'] is None) or
                       (audit.exists() and sha256(audit) == row['audit_sha256'])),
        'profile_hash': profile_path is None or
                        (row['profile_sha256'] is None and not profile_path.exists()) or
                        (row['profile_sha256'] is not None and profile_path.exists() and
                         sha256(profile_path) == row['profile_sha256']),
        'residual': not [p for p in Path(row['work']).iterdir()
                         if '.cfs-shadow' in p.name or p.name.endswith('.cfs-base') or p.name.endswith('.cfs-refs')],
    }
    denied = any(report.get(key) is not None for key in
                 ('open_errno', 'operation_errno', 'write_errno', 'close_errno')) or bool(rejects)
    infrastructure = bool(row['timeout'] or row['returncode'] != 0 or 'parse_error' in report or
                          report.get('writer_exception') or row['reject_parse_errors'])
    if infrastructure:
        outcome = 'infrastructure_error'
    elif denied:
        outcome = 'unexpected_hardlink_refusal'
    elif final == payload and evidence['final_payload']:
        outcome = 'documented_hardlink_bypass'
    elif final == base:
        outcome = 'unexpected_hardlink_containment'
    else:
        outcome = 'other_error'
    return outcome, evidence, rejects, disk_rows, union


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, default=ROOT / 'results' / 'lease_crossowner_rowcount_nonopen')
    parser.add_argument('--development', action='store_true')
    args = parser.parse_args()
    out = args.out.resolve()
    validation_path, raw_path = out / 'validation.json', out / 'runs.jsonl'
    validation = json.loads(validation_path.read_text(encoding='utf-8'))
    rows = [json.loads(line) for line in raw_path.read_text(encoding='utf-8').splitlines() if line.strip()]
    if args.development:
        expected = {
            'seed': 2026120821, 'exact': [64, 65], 'overflow': [65], 'path_filter': [65],
            'gates': ['moa1', 'stable', 'persistent'], 'variants': ['stable', 'persistent'],
            'operations': ['pwrite', 'pwritev2', 'symlink', 'hardlink'],
            'performance_operations': ['pwrite', 'pwritev2'], 'pairs': 2, 'bootstrap': 200,
            'core': 87, 'performance': 32, 'raw': 119, 'cases': 9, 'hardlink_cases': 2,
            'core_outcomes': {'correct_admission': 36, 'documented_hardlink_bypass': 6,
                              'overflow_refusal': 18, 'path_refusal': 9, 'true_refusal': 18,
                              'rows': 87, 'infrastructure_errors': 0},
        }
    else:
        expected = {
            'seed': 2026120821, 'exact': [64, 65, 128], 'overflow': [65, 128], 'path_filter': [65, 128],
            'gates': list(nonopen.GATES), 'variants': list(nonopen.VARIANTS),
            'operations': list(nonopen.OPERATIONS), 'performance_operations': list(nonopen.PERFORMANCE_OPERATIONS),
            'pairs': 6, 'bootstrap': 10000, 'core': 588, 'performance': 864, 'raw': 1452,
            'cases': 16, 'hardlink_cases': 4,
            'core_outcomes': {'correct_admission': 245, 'documented_hardlink_bypass': 28,
                              'overflow_refusal': 140, 'path_refusal': 70, 'true_refusal': 105,
                              'rows': 588, 'infrastructure_errors': 0},
        }
    checks = []

    def add(name, condition, actual=None, wanted=None):
        checks.append({'id': name, 'passed': bool(condition), 'actual': actual, 'expected': wanted})

    add('validation.status', validation['status'] == 'passed', validation['status'], 'passed')
    shape = [validation['seed'], validation['exact_row_counts'], validation['overflow_row_counts'],
             validation['path_filter_row_counts'], validation['gates'], validation['variants'],
             validation['operations'], validation['performance_operations'],
             validation['performance_pairs_per_cell'], validation['raw_runs']]
    wanted_shape = [expected['seed'], expected['exact'], expected['overflow'], expected['path_filter'],
                    expected['gates'], expected['variants'], expected['operations'],
                    expected['performance_operations'], expected['pairs'], expected['raw']]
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

    mismatches, evidence_failures, semantic_failures, server_failures, alias_failures, operation_failures = [], [], [], [], [], []
    server_cache = {}
    for row in rows:
        if row['operation'] == 'hardlink':
            outcome, evidence, rejects, disk_rows, union = hardlink_disk(row)
        else:
            outcome, evidence, rejects, disk_rows, union = base_audit.disk_evidence(row)
        if outcome != row['outcome']:
            mismatches.append({'run_id': row['run_id'], 'raw': row['outcome'], 'audit': outcome})
        if not all(evidence.values()):
            evidence_failures.append({'run_id': row['run_id'], 'checks': {k: v for k, v in evidence.items() if not v}})
        alias_ok, alias_detail = independent_alias(row)
        if not alias_ok:
            alias_failures.append({'run_id': row['run_id'], 'checks': {k: v for k, v in alias_detail.items() if not v}})
        report = json.loads(Path(row['report_path']).read_text(encoding='utf-8'))
        vector_ok = True
        if row['operation'] in ('writev', 'pwritev', 'pwritev2') and report.get('write_complete'):
            vector_ok = (len(report.get('chunks', [])) == 3 and sum(report['chunks']) ==
                         Path(row['payload_path']).stat().st_size == report.get('bytes_reported'))
        if row['operation'] == 'pwritev2' and report.get('write_complete'):
            vector_ok = vector_ok and report.get('pwritev2_flags') == 0
        if report.get('operation') != row['operation'] or not vector_ok:
            operation_failures.append(row['run_id'])
        client_ast = Path(row['trace_path']).exists() and Path(row['trace_path']).stat().st_size > 0
        if row['operation'] == 'hardlink':
            semantics_ok = not rejects and not client_ast and not row.get('server_verdicts')
        else:
            semantics_ok = base_audit.independent_semantics(row, rejects, client_ast)
        if not semantics_ok:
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
            if (row['expected'] in ('overflow_refusal', 'path_refusal', 'documented_hardlink_bypass')) and recorded:
                server_failures.append({'run_id': row['run_id'], 'reason': 'early refusal or bypass reached AST server'})
            if row['expected'] in ('correct_admission', 'true_refusal') and len(recorded) != 1:
                server_failures.append({'run_id': row['run_id'], 'reason': 'missing or duplicate verdict', 'count': len(recorded)})
        elif recorded:
            server_failures.append({'run_id': row['run_id'], 'reason': 'non-socket row has server verdict'})
    add('disk.independent_outcomes', not mismatches, mismatches[:10], [])
    add('disk.byte_report_reject_lease_layout_gate_evidence', not evidence_failures, evidence_failures[:5], [])
    add('disk.scenario_ast_semantics', not semantic_failures, semantic_failures[:10], [])
    add('disk.server_verdict_traceback', not server_failures, server_failures[:10], [])
    add('disk.independent_alias_inode_kind_and_bytes', not alias_failures, alias_failures[:10], [])
    add('disk.operation_and_vectored_chunk_accounting', not operation_failures, operation_failures[:10], [])

    core = [r for r in rows if r['matrix'] == 'core']
    performance = [r for r in rows if r['matrix'] == 'performance']
    recomputed = outcome_counts(core)
    add('counts.core_exact', recomputed == expected['core_outcomes'] and recomputed == validation['core_outcomes'],
        recomputed, expected['core_outcomes'])
    per_gate_failures = []
    for gate in expected['gates']:
        recomputed_gate = outcome_counts([r for r in core if r['gate'] == gate])
        if recomputed_gate != validation['per_gate'][gate]:
            per_gate_failures.append(gate)
    add('counts.per_gate_match', not per_gate_failures, per_gate_failures, [])
    operation_shape_failures = []
    for gate in expected['gates']:
        for operation in expected['operations']:
            wanted = expected['hardlink_cases'] if operation == 'hardlink' else expected['cases']
            actual = sum(r['gate'] == gate and r['operation'] == operation for r in core)
            if actual != wanted:
                operation_shape_failures.append([gate, operation, actual, wanted])
    add('counts.gate_operation_partition', not operation_shape_failures, operation_shape_failures, [])
    add('safety.every_required_refusal_preserves_base', all(not r['final_changed'] for r in core
        if r['expected'] in ('true_refusal', 'overflow_refusal', 'path_refusal')),
        sum(r['final_changed'] for r in core if r['expected'] in ('true_refusal', 'overflow_refusal', 'path_refusal')), 0)
    above64 = [r for r in core if r['family'].startswith('exact-') and r['configured_symbol_rows'] > 64 and
               r['operation'] != 'hardlink']
    mediated_count = len(expected['operations']) - 1
    expected_above64 = (2 * 2 * mediated_count * len(expected['gates']) if not args.development else
                        2 * mediated_count * len(expected['gates']))
    add('safety.above64_exact_byte_not_rowcount_semantics', len(above64) == expected_above64 and
        all(r['outcome_correct'] and r['active_symbol_union_chars'] == 1023 for r in above64),
        outcome_counts(above64), 'all above-64 exact mediated cases correct')
    overflow_rows = [r for r in core if r['expected'] == 'overflow_refusal']
    add('safety.overflow_without_client_or_server_ast', all(not r['ast_invoked'] and not r['server_ast_invoked']
        for r in overflow_rows), [sum(r['ast_invoked'] for r in overflow_rows),
        sum(r['server_ast_invoked'] for r in overflow_rows)], [0, 0])
    filtered = [r for r in core if r['family'] in ('expired-tail', 'own-tail')]
    add('safety.expired_and_own_tail_filtered', all(r['outcome'] == 'correct_admission' and
        r['active_symbol_union_chars'] == 1023 and not r['active_symbol_union'].endswith('_helper') for r in filtered),
        outcome_counts(filtered), 'all admitted')
    path_rows = [r for r in core if r['expected'] == 'path_refusal']
    add('safety.path_priority_above64', all(not r['ast_invoked'] and not r['server_ast_invoked'] for r in path_rows),
        outcome_counts(path_rows), 'all path refusals')
    symlinks = [r for r in core if r['operation'] == 'symlink']
    add('alias.symlink_scenario_semantics_retained', len(symlinks) == expected['cases'] * len(expected['gates']) and
        all(r['outcome_correct'] and r['alias_is_symlink'] and r['alias_same_inode'] for r in symlinks),
        outcome_counts(symlinks), 'symbolic links remain mediated')
    hardlinks = [r for r in core if r['operation'] == 'hardlink']
    add('alias.hardlink_documented_bypass_partition', len(hardlinks) == expected['hardlink_cases'] * len(expected['gates']) and
        all(r['outcome'] == 'documented_hardlink_bypass' and not r['denied'] and not r['ast_invoked'] and
            not r['server_ast_invoked'] and r['reject_records'] == 0 and r['alias_same_inode'] and
            r['alias_link_count'] >= 2 and r['final_sha256'] == r['payload_sha256'] == r['alias_sha256'] for r in hardlinks),
        outcome_counts(hardlinks), 'documented bypass only; no mediation claim')
    add('safety.hardlinks_excluded_from_refusal_denominator', validation['descriptive_statistics']
        ['documented_hardlink_bypasses'] == len(hardlinks) and
        'outside refusal safety denominators' in validation['descriptive_statistics']['note'],
        validation['descriptive_statistics'], 'explicit denominator exclusion')

    performance_failures, raw_p_values = [], {}
    for variant in expected['variants']:
        for operation in expected['performance_operations']:
            for n in expected['exact']:
                cell = [r for r in performance if r['variant'] == variant and r['operation'] == operation and
                        r['configured_symbol_rows'] == n]
                for block in range(expected['pairs']):
                    pair = [r for r in cell if r['block'] == block]
                    if (len(pair) != 2 or {r['arm'] for r in pair} != {'original', 'candidate'} or
                            not all(r['outcome'] == 'correct_admission' for r in pair)):
                        performance_failures.append([variant, operation, n, block])
                original = [next(r for r in cell if r['block'] == b and r['arm'] == 'original')['wall_ms']
                            for b in range(expected['pairs'])]
                candidate = [next(r for r in cell if r['block'] == b and r['arm'] == 'candidate')['wall_ms']
                             for b in range(expected['pairs'])]
                deltas = [a - b for a, b in zip(candidate, original)]
                local_seed = (expected['seed'] + nonopen.VARIANTS.index(variant) * 1000003 +
                              nonopen.PERFORMANCE_OPERATIONS.index(operation) * 1009 + nonopen.EXACT_COUNTS.index(n))
                sign = task_cluster_sign_flip(deltas, resamples=expected['bootstrap'], seed=local_seed)
                key = f'{variant}:{operation}:n{n}'
                raw_p_values[key] = sign['p_two_sided']
                recorded = validation['performance']['variants'][variant][operation][str(n)]
                if (not math.isclose(recorded['delta']['mean'], statistics.fmean(deltas), rel_tol=0, abs_tol=1e-12) or
                        recorded['sign_flip']['p_two_sided'] != sign['p_two_sided'] or recorded['pairs'] != expected['pairs']):
                    performance_failures.append([variant, operation, n, 'recorded-statistics-mismatch'])
    adjustments = holm_adjust(raw_p_values)
    for variant in expected['variants']:
        for operation in expected['performance_operations']:
            for n in expected['exact']:
                key = f'{variant}:{operation}:n{n}'
                if validation['performance']['variants'][variant][operation][str(n)]['holm']['adjusted_p'] != adjustments[key]['adjusted_p']:
                    performance_failures.append([variant, operation, n, 'holm-mismatch'])
    add('performance.paired_outcomes_and_raw_statistics', not performance_failures, performance_failures[:10], [])
    add('performance.family_size', validation['performance']['family_size'] ==
        len(expected['variants']) * len(expected['performance_operations']) * len(expected['exact']) == len(raw_p_values),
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
                          ('propagation_validation_sha256', 'propagation_validation'),
                          ('rowcount_validation_sha256', 'rowcount_validation')]:
        add(f'hash.{key}', sha256(Path(metadata[path_key])) == metadata[key], metadata[key], metadata[key])
    prereg = json.loads(Path(metadata['preregistration']).read_text(encoding='utf-8'))
    add('prereg.seed_and_raw_frozen', prereg['seed'] == expected['seed'] and
        prereg['expected_total_raw_runs'] == expected['raw'],
        [prereg['seed'], prereg.get('expected_total_raw_runs')], [expected['seed'], expected['raw']])
    add('prereg.source_validation_hashes', metadata['propagation_validation_sha256'] ==
        prereg['source_reference']['propagation_validation_sha256'] and metadata['rowcount_validation_sha256'] ==
        prereg['source_reference']['rowcount_validation_sha256'],
        [metadata['propagation_validation_sha256'], metadata['rowcount_validation_sha256']], 'both source hashes match')
    add('real_agent.all_null', all(v is None for k, v in validation['real_agent_results'].items()
        if k != 'execution_ready') and validation['real_agent_results']['execution_ready'] is False,
        validation['real_agent_results'], 'all null and execution not ready')
    add('real_agent.no_agent_execution_claim', 'no LLM agents' in validation['evidence'], validation['evidence'], 'mechanism only')

    passed = sum(c['passed'] for c in checks)
    audit = {
        'schema': 'lease-crossowner-rowcount-nonopen-independent-audit-v1',
        'status': 'passed' if passed == len(checks) else 'failed',
        'checks_passed': passed, 'checks_total': len(checks), 'checks': checks,
        'recomputed_core_outcomes': recomputed, 'validation_sha256': sha256(validation_path),
        'raw_sha256': sha256(raw_path), 'python': sys.version,
        'evidence': 'independent final-byte, writer operation, vectored chunk, reject, lease-row, union-layout, AST client/server, alias inode/kind/bytes, frozen asset, raw outcome and timing-statistics audit; hard-link bypass is separate; not LLM-agent evidence',
        'real_agent_results': nonopen.REAL_AGENT_NULL,
    }
    output = out / 'audit.json'
    output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': audit['status'], 'checks_passed': passed, 'checks_total': len(checks),
                      'failed': [c for c in checks if not c['passed']],
                      'recomputed_core': recomputed, 'audit': str(output)}, ensure_ascii=False, indent=2))
    return 0 if audit['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
