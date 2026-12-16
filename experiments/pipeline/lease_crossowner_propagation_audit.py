"""Independent raw-disk audit for full MOA1 propagation regression."""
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
from pipeline import lease_crossowner_overflow as overflow
from pipeline import lease_crossowner_overflow_audit as raw_audit
from pipeline.agent_study_statistics import holm_adjust, task_cluster_sign_flip

VARIANTS = tuple(overflow.LEGACY)


def sha256(path: Path) -> str:
    return raw_audit.sha256(Path(path))


def independent_semantics(row: dict, rejects: list[dict]) -> bool:
    verdicts = row.get('server_verdicts', [])
    client_ast = Path(row['trace_path']).exists() and Path(row['trace_path']).stat().st_size > 0
    expected = row['expected']
    if expected == 'correct_admission':
        return not rejects and (client_ast or any(v.get('decision') == 'admit' for v in verdicts))
    if len(rejects) != 1 or rejects[0].get('errno') != 'EACCES':
        return False
    reject = rejects[0]
    if expected == 'true_refusal':
        server_ast = any(v.get('decision') == 'deny' for v in verdicts)
        symbols = reject.get('symbols', '')
        return ((client_ast or server_ast) and reject.get('syscall') == 'close-symbol' and
                reject.get('lease_holder') != 'symbol-union-overflow' and
                symbols == row['active_symbol_union'] and len(symbols.encode()) == 1023 and
                symbols.endswith('_helper'))
    if expected == 'overflow_refusal':
        return (not client_ast and not verdicts and reject.get('lease_holder') == 'symbol-union-overflow' and
                reject.get('symbols') == '*')
    if expected == 'path_refusal':
        return (not client_ast and not verdicts and reject.get('lease_holder') == 'path-owner' and
                reject.get('symbols') == '*')
    return False


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, default=ROOT / 'results' / 'lease_crossowner_propagation')
    parser.add_argument('--development', action='store_true')
    args = parser.parse_args()
    out = args.out.resolve()
    validation_path, raw_path = out / 'validation.json', out / 'runs.jsonl'
    validation = json.loads(validation_path.read_text(encoding='utf-8'))
    rows = [json.loads(line) for line in raw_path.read_text(encoding='utf-8').splitlines() if line.strip()]
    expected = {'seed': 2026120818, 'core': 3, 'paths': 2, 'performance': 16,
                'concurrent_rounds': 4, 'concurrent_writers': 6, 'raw': 612}
    if args.development:
        expected = {'seed': 2026120818, 'core': 1, 'paths': 1, 'performance': 2,
                    'concurrent_rounds': 1, 'concurrent_writers': 4, 'raw': 192}
    checks = []
    def add(name, condition, actual=None, wanted=None):
        checks.append({'id': name, 'passed': bool(condition), 'actual': actual, 'expected': wanted})

    add('validation.status', validation['status'] == 'passed', validation['status'], 'passed')
    add('validation.formal_shape', (validation['seed'], validation['core_blocks'], validation['path_blocks'],
                                    validation['performance_pairs_per_variant'], validation['concurrent_rounds'],
                                    validation['concurrent_writers_per_round'], validation['raw_runs']) ==
        (expected['seed'], expected['core'], expected['paths'], expected['performance'],
         expected['concurrent_rounds'], expected['concurrent_writers'], expected['raw']),
        [validation['seed'], validation['core_blocks'], validation['path_blocks'], validation['raw_runs']], expected)
    add('raw.sha256', sha256(raw_path) == validation['raw_runs_sha256'], sha256(raw_path), validation['raw_runs_sha256'])
    add('raw.counts', len(rows) == expected['raw'], len(rows), expected['raw'])
    add('raw.unique_ids', len({r['run_id'] for r in rows}) == len(rows), len({r['run_id'] for r in rows}), len(rows))
    matrix_expected = {'core': 6 * expected['core'] * 7 * 2,
                       'paths': 6 * expected['paths'] * 7 * 2,
                       'performance': 6 * expected['performance'] * 2}
    add('raw.matrix_counts', dict(Counter(r['matrix'] for r in rows)) == matrix_expected,
        dict(Counter(r['matrix'] for r in rows)), matrix_expected)
    add('raw.arm_counts', dict(Counter(r['arm'] for r in rows)) == {'original': expected['raw'] // 2,
                                                                      'candidate': expected['raw'] // 2},
        dict(Counter(r['arm'] for r in rows)), 'balanced')
    add('raw.variant_counts', dict(Counter(r['variant'] for r in rows)) ==
        {v: expected['raw'] // 6 for v in VARIANTS}, dict(Counter(r['variant'] for r in rows)), 'balanced')
    add('paths.complete', dict(Counter(r['operation'] for r in rows if r['matrix'] == 'paths')) ==
        {name: 6 * expected['paths'] * 2 for name in overflow.WRITE_PATHS},
        dict(Counter(r['operation'] for r in rows if r['matrix'] == 'paths')), 'seven paths x variants x blocks x arms')

    mismatches, evidence_failures, semantic_failures, union_failures, server_failures = [], [], [], [], []
    for row in rows:
        outcome, evidence, rejects, final = raw_audit.disk_evidence(row)
        if outcome != row['outcome']:
            mismatches.append({'run_id': row['run_id'], 'raw': row['outcome'], 'audit': outcome})
        if not all(evidence.values()):
            evidence_failures.append({'run_id': row['run_id'],
                                      'checks': {k: v for k, v in evidence.items() if not v}})
        if (row['arm'] == 'candidate' or row['matrix'] == 'performance') and not independent_semantics(row, rejects):
            semantic_failures.append(row['run_id'])
        if row['active_symbol_union_chars'] != raw_audit.EXPECTED_UNION[row['scenario']]:
            union_failures.append(row['run_id'])
        server_path = row.get('server_events_path')
        recorded_verdicts = row.get('server_verdicts', [])
        if server_path:
            events = [json.loads(line) for line in Path(server_path).read_text(encoding='utf-8').splitlines() if line.strip()]
            for verdict in recorded_verdicts:
                if verdict not in events:
                    server_failures.append({'run_id': row['run_id'], 'reason': 'recorded verdict absent from final server log'})
            if row['expected'] in ('overflow_refusal', 'path_refusal') and row['arm'] == 'candidate' and recorded_verdicts:
                server_failures.append({'run_id': row['run_id'], 'reason': 'fail-closed overflow/path reached AST server'})
            if ((row['arm'] == 'candidate' and row['expected'] in ('correct_admission', 'true_refusal')) or
                    row['matrix'] == 'performance') and len(recorded_verdicts) != 1:
                server_failures.append({'run_id': row['run_id'], 'reason': 'missing or duplicate target/payload verdict',
                                        'count': len(recorded_verdicts)})
        elif recorded_verdicts:
            server_failures.append({'run_id': row['run_id'], 'reason': 'stable row has unexpected server verdict'})
    add('disk.independent_outcomes', not mismatches, mismatches[:10], [])
    add('disk.byte_report_reject_lease_gate_evidence', not evidence_failures, evidence_failures[:5], [])
    add('disk.candidate_and_performance_ast_semantics', not semantic_failures, semantic_failures[:10], [])
    add('disk.exact_and_overflow_union_lengths', not union_failures, union_failures[:10], [])
    add('disk.server_verdict_traceback', not server_failures, server_failures[:10], [])

    candidate_main = [r for r in rows if r['arm'] == 'candidate' and r['matrix'] != 'performance']
    recomputed = raw_audit.outcome_counts(candidate_main)
    expected_candidate = {
        'correct_admission': 3 * expected['core'] * 6,
        'true_refusal': expected['core'] * 6,
        'overflow_refusal': (2 * expected['core'] + expected['paths'] * 7) * 6,
        'path_refusal': expected['core'] * 6,
        'rows': (expected['core'] * 7 + expected['paths'] * 7) * 6,
        'infrastructure_errors': 0,
    }
    add('counts.candidate_exact', recomputed == expected_candidate and recomputed == validation['candidate_main'],
        recomputed, expected_candidate)
    add('safety.every_candidate_refusal_preserves_base', all(not r['final_changed'] for r in candidate_main
                                                            if r['expected'] != 'correct_admission'),
        sum(r['final_changed'] for r in candidate_main if r['expected'] != 'correct_admission'), 0)
    overflow_rows = [r for r in candidate_main if r['expected'] == 'overflow_refusal']
    add('safety.overflow_neither_client_nor_server_ast', all(not r['ast_invoked'] and not r['server_ast_invoked']
                                                              for r in overflow_rows),
        [sum(r['ast_invoked'] for r in overflow_rows), sum(r['server_ast_invoked'] for r in overflow_rows)], [0, 0])
    filtered = [r for r in candidate_main if r['scenario'] in ('overflow-expired-tail', 'overflow-own-tail')]
    add('safety.expired_and_own_tail_filtered', len(filtered) == 12 * expected['core'] and
        all(r['active_symbol_union_chars'] == 1023 and not r['active_symbol_union'].endswith('_helper') for r in filtered),
        len(filtered), 12 * expected['core'])
    exact = [r for r in candidate_main if r['scenario'] == 'exact-fit-tail-conflict']
    add('safety.exact_fit_reaches_ast', len(exact) == 6 * expected['core'] and
        all((r['ast_invoked'] or r['server_ast_invoked']) and r['reject_records_parsed'][0]['syscall'] == 'close-symbol'
            for r in exact), len(exact), 6 * expected['core'])

    performance_failures = []
    raw_p_values = {}
    recomputed_stats = {}
    for variant in VARIANTS:
        variant_rows = [r for r in rows if r['matrix'] == 'performance' and r['variant'] == variant]
        for block in range(expected['performance']):
            pair = [r for r in variant_rows if r['block'] == block]
            if len(pair) != 2 or {r['arm'] for r in pair} != {'original', 'candidate'} or not all(r['outcome'] == 'correct_admission' for r in pair):
                performance_failures.append([variant, block])
        original = [next(r for r in variant_rows if r['block'] == block and r['arm'] == 'original')['wall_ms']
                    for block in range(expected['performance'])]
        candidate = [next(r for r in variant_rows if r['block'] == block and r['arm'] == 'candidate')['wall_ms']
                     for block in range(expected['performance'])]
        deltas = [a - b for a, b in zip(candidate, original)]
        sign = task_cluster_sign_flip(deltas, resamples=100 if args.development else 10000,
                                      seed=expected['seed'] + VARIANTS.index(variant))
        raw_p_values[variant] = sign['p_two_sided']
        recomputed_stats[variant] = {'mean_delta': statistics.fmean(deltas), 'sign': sign}
        recorded = validation['performance']['variants'][variant]
        if (not math.isclose(recorded['delta']['mean'], statistics.fmean(deltas), rel_tol=0, abs_tol=1e-12) or
                recorded['sign_flip']['p_two_sided'] != sign['p_two_sided']):
            performance_failures.append([variant, 'recorded-statistics-mismatch'])
    adjustments = holm_adjust(raw_p_values)
    for variant in VARIANTS:
        if validation['performance']['variants'][variant]['holm']['adjusted_p'] != adjustments[variant]['adjusted_p']:
            performance_failures.append([variant, 'holm-mismatch'])
    add('performance.paired_outcomes_and_statistics', not performance_failures, performance_failures[:10], [])

    semantic = validation['semantic']
    semantic_failures = []
    for variant in VARIANTS:
        item = semantic.get(variant, {})
        path = Path(item.get('validation_path', '/nonexistent'))
        if (not item.get('all_checks') or not item.get('concurrent_all_checks') or
                item.get('concurrent_writers') != expected['concurrent_rounds'] * expected['concurrent_writers'] or
                not path.is_file() or sha256(path) != item.get('validation_sha256')):
            semantic_failures.append(variant)
        disk_result = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
        if not disk_result.get('all_checks'):
            semantic_failures.append(variant + ':disk-all-checks')
    add('semantics.six_variant_disk_validations', not semantic_failures, semantic_failures, [])
    add('semantics.concurrent_total', sum(item['concurrent_writers'] for item in semantic.values()) ==
        6 * expected['concurrent_rounds'] * expected['concurrent_writers'],
        sum(item['concurrent_writers'] for item in semantic.values()),
        6 * expected['concurrent_rounds'] * expected['concurrent_writers'])

    candidate_failures = []
    for meta in validation['candidate_builds']:
        original_text = Path(meta['original_c']).read_text(encoding='utf-8')
        candidate_text = Path(meta['candidate_c']).read_text(encoding='utf-8')
        conditions = {
            'original_c': sha256(Path(meta['original_c'])) == meta['original_c_sha256'],
            'original_so': sha256(Path(meta['original_so'])) == meta['original_so_sha256'],
            'candidate_c': sha256(Path(meta['candidate_c'])) == meta['candidate_c_sha256'],
            'candidate_so': sha256(Path(meta['candidate_so'])) == meta['candidate_so_sha256'],
            'nonlease': raw_audit.digest_text(raw_audit.without_lease(original_text)) == raw_audit.digest_text(raw_audit.without_lease(candidate_text)),
            'lease_block': raw_audit.lease_block(candidate_text) == raw_audit.lease_block(Path(validation['metadata']['moa1_c']).read_text(encoding='utf-8')),
            'build': meta['build_returncode'] == 0, 'not_promoted': meta['promoted'] is False,
        }
        if not all(conditions.values()):
            candidate_failures.append({'variant': meta['variant'], 'checks': conditions})
    add('candidates.isolated_patch_build_and_hashes', len(validation['candidate_builds']) == 6 and not candidate_failures,
        candidate_failures, [])
    add('candidates.originals_still_frozen', all(sha256(Path(item['path'])) == item['sha256']
                                                  for item in validation['metadata']['original_hashes'].values()), True, True)
    ids = [c['id'] for c in validation['checks']]
    add('validation.unique_check_ids', len(ids) == len(set(ids)), len(ids), len(set(ids)))
    add('validation.check_count_consistency', validation['checks_total'] == len(ids) and
        validation['checks_passed'] == sum(c['passed'] for c in validation['checks']) == validation['checks_total'],
        [validation['checks_passed'], validation['checks_total']], 'all passed')
    metadata = validation['metadata']
    for key, path_key in [('moa1_c_sha256', 'moa1_c'), ('moa1_so_sha256', 'moa1_so'),
                          ('symbol_diff_sha256', 'symbol_diff'), ('driver_sha256', 'driver'),
                          ('preregistration_sha256', 'preregistration')]:
        add(f'hash.{key}', sha256(Path(metadata[path_key])) == metadata[key], metadata[key], metadata[key])
    prereg = json.loads(Path(metadata['preregistration']).read_text(encoding='utf-8'))
    dimensions = prereg.get('formal_dimensions', prereg.get('development_dimensions', {}))
    add('prereg.dimensions_frozen', dimensions.get('expected_total_raw_runs') == expected['raw'] and
        prereg['seed'] == expected['seed'], dimensions.get('expected_total_raw_runs'), expected['raw'])
    add('real_agent.all_null', all(v is None for v in validation['real_agent_results'].values()),
        validation['real_agent_results'], 'all null')
    add('real_agent.no_agent_execution_claim', 'no LLM agents' in validation['evidence'], validation['evidence'], 'mechanism only')

    passed = sum(c['passed'] for c in checks)
    audit = {
        'schema': 'lease-crossowner-full-propagation-independent-audit-v1',
        'status': 'passed' if passed == len(checks) else 'failed',
        'checks_passed': passed, 'checks_total': len(checks), 'checks': checks,
        'recomputed_candidate_main': recomputed, 'validation_sha256': sha256(validation_path),
        'raw_sha256': sha256(raw_path), 'python': sys.version,
        'evidence': 'independent final-byte, writer-report, reject, lease, AST client/server trace, candidate patch, semantic artifact, raw outcome and timing-statistics audit; not LLM-agent evidence',
        'real_agent_results': {'CIR': None, 'Delta': None, 'Pi': None, 'Pi_obs': None,
                               'wall': None, 'tail': None, 'throughput': None, 'tokens': None},
    }
    output = out / 'audit.json'
    output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': audit['status'], 'checks_passed': passed, 'checks_total': len(checks),
                      'failed': [c for c in checks if not c['passed']],
                      'recomputed_candidate_main': recomputed, 'audit': str(output)}, ensure_ascii=False, indent=2))
    return 0 if audit['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
