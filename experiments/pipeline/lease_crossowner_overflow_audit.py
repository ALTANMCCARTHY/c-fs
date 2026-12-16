"""Independent raw-disk audit for MOA1 overflow and propagation candidates."""
from __future__ import annotations

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FORMAL = ROOT / 'results' / 'lease_crossowner_overflow'
EXPECTED = {
    'exact-fit-noncontract': 'correct_admission',
    'exact-fit-tail-conflict': 'true_refusal',
    'overflow-tail-conflict': 'overflow_refusal',
    'overflow-noncontract': 'overflow_refusal',
    'overflow-expired-tail': 'correct_admission',
    'overflow-own-tail': 'correct_admission',
    'path-priority-overflow': 'path_refusal',
}
EXPECTED_UNION = {
    'exact-fit-noncontract': 1023,
    'exact-fit-tail-conflict': 1023,
    'overflow-tail-conflict': 1031,
    'overflow-noncontract': 1087,
    'overflow-expired-tail': 1023,
    'overflow-own-tail': 1023,
    'path-priority-overflow': 1023,
}
VARIANTS = ('stable', 'persistent', 'profiled', 'reuse', 'refmap', 'refmap_profiled')


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def lease_block(text: str) -> str:
    start = text.index('/* Return 0=no conflicting lease')
    end = text.index('static void emit', start)
    return text[start:end]


def without_lease(text: str) -> str:
    return text.replace(lease_block(text), '', 1)


def digest_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def disk_evidence(row: dict) -> tuple[str, dict, list[dict], bytes | None]:
    base = Path(row['base_path']).read_bytes()
    payload = Path(row['payload_path']).read_bytes()
    target_path = Path(row['target_path'])
    final = target_path.read_bytes() if target_path.exists() else None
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
    expected_rows = [{'target': row['write_target_path'], 'owner': item['owner'],
                      'expires': item['expires'], 'token': disk_rows[i]['token'] if i < len(disk_rows) else None,
                      'symbols': item['symbols']} for i, item in enumerate(row['lease_rows'])]
    union = ','.join(item['symbols'] for item in row['lease_rows']
                     if item['owner'] != 'writer' and item['expires'] > row['lease_observed_at'] and
                     item['symbols'] != '*')
    trace = Path(row['trace_path'])
    audit = Path(row['audit_path'])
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
        'trace_hash': ((not trace.exists() and row['trace_sha256'] is None) or
                       (trace.exists() and sha256(trace) == row['trace_sha256'])),
        'audit_hash': ((not audit.exists() and row['audit_sha256'] is None) or
                       (audit.exists() and sha256(audit) == row['audit_sha256'])),
        'residual': not [p for p in Path(row['work']).iterdir()
                         if '.cfs-shadow' in p.name or p.name.endswith('.cfs-base') or p.name.endswith('.cfs-refs')],
    }
    denied = any(report.get(key) is not None for key in
                 ('open_errno', 'operation_errno', 'write_errno', 'close_errno')) or bool(rejects)
    infrastructure = bool(row['timeout'] or row['returncode'] != 0 or 'parse_error' in report or
                          report.get('writer_exception') or row['reject_parse_errors'] or
                          (final is None and row['operation'] != 'unlink'))
    expected = EXPECTED[row['scenario']]
    if infrastructure:
        outcome = 'infrastructure_error'
    elif expected == 'correct_admission':
        if denied:
            outcome = 'false_refusal'
        elif final == payload:
            outcome = 'correct_admission'
        else:
            outcome = 'other_error'
    elif final != base:
        outcome = 'missed_refusal'
    elif not denied:
        outcome = 'other_error'
    elif expected == 'true_refusal':
        outcome = 'true_refusal'
    elif expected == 'overflow_refusal':
        outcome = ('overflow_refusal' if any(r.get('lease_holder') == 'symbol-union-overflow'
                                             for r in rejects) else 'refusal_without_overflow_marker')
    elif expected == 'path_refusal':
        outcome = ('path_refusal' if any(r.get('lease_holder') == 'path-owner'
                                         for r in rejects) else 'refusal_without_path_priority')
    else:
        outcome = 'other_error'
    return outcome, evidence, rejects, final


def mechanism_semantics(row: dict, rejects: list[dict]) -> bool:
    trace = Path(row['trace_path'])
    invoked = trace.exists() and trace.stat().st_size > 0
    expected = EXPECTED[row['scenario']]
    if expected == 'correct_admission':
        return not rejects and invoked
    if len(rejects) != 1 or rejects[0].get('errno') != 'EACCES':
        return False
    reject = rejects[0]
    if expected == 'true_refusal':
        symbols = reject.get('symbols', '')
        return (invoked and reject.get('syscall') == 'close-symbol' and
                reject.get('lease_holder') != 'symbol-union-overflow' and
                symbols == row['active_symbol_union'] and len(symbols.encode()) == 1023 and
                symbols.endswith('_helper'))
    if expected == 'overflow_refusal':
        return (not invoked and reject.get('lease_holder') == 'symbol-union-overflow' and
                reject.get('symbols') == '*')
    if expected == 'path_refusal':
        return not invoked and reject.get('lease_holder') == 'path-owner' and reject.get('symbols') == '*'
    return False


def outcome_counts(rows: list[dict]) -> dict:
    counts = Counter(row['outcome'] for row in rows)
    result = dict(sorted(counts.items()))
    result['rows'] = len(rows)
    result['infrastructure_errors'] = counts['infrastructure_error']
    return result


def main() -> int:
    validation_path = FORMAL / 'validation.json'
    raw_path = FORMAL / 'runs.jsonl'
    prop_path = FORMAL / 'propagation-runs.jsonl'
    validation = json.loads(validation_path.read_text(encoding='utf-8'))
    rows = [json.loads(line) for line in raw_path.read_text(encoding='utf-8').splitlines() if line]
    prop = [json.loads(line) for line in prop_path.read_text(encoding='utf-8').splitlines() if line]
    checks = []

    def add(name, condition, actual=None, expected=None):
        checks.append({'id': name, 'passed': bool(condition), 'actual': actual, 'expected': expected})

    add('validation.status', validation['status'] == 'passed', validation['status'], 'passed')
    add('validation.shape', (validation['seed'], validation['blocks'], validation['path_blocks'],
                             validation['symbol_buffer_bytes'], validation['maximum_symbol_chars']) ==
        (20261208, 12, 4, 1024, 1023),
        [validation['seed'], validation['blocks'], validation['path_blocks']], '12 core, 4 path blocks, 1024-byte buffer')
    add('raw.sha256', sha256(raw_path) == validation['raw_runs_sha256'], sha256(raw_path), validation['raw_runs_sha256'])
    add('propagation.sha256', sha256(prop_path) == validation['propagation_runs_sha256'],
        sha256(prop_path), validation['propagation_runs_sha256'])
    add('raw.counts', len(rows) == 224 and len(prop) == 12, [len(rows), len(prop)], [224, 12])
    add('raw.unique_ids', len({r['run_id'] for r in rows + prop}) == 236,
        len({r['run_id'] for r in rows + prop}), 236)
    add('raw.matrix_counts', dict(Counter(r['matrix'] for r in rows)) == {'core': 168, 'paths': 56},
        dict(Counter(r['matrix'] for r in rows)), {'core': 168, 'paths': 56})
    add('raw.arm_counts', dict(Counter(r['arm'] for r in rows)) == {'baseline': 112, 'moa1': 112},
        dict(Counter(r['arm'] for r in rows)), {'baseline': 112, 'moa1': 112})
    add('paths.complete', dict(Counter(r['operation'] for r in rows if r['matrix'] == 'paths')) ==
        {name: 8 for name in ('open', 'fopen', 'openat', 'rename', 'renameat', 'unlink', 'freopen')},
        dict(Counter(r['operation'] for r in rows if r['matrix'] == 'paths')), '7 paths x 8')

    mismatches, evidence_failures, semantic_failures, union_failures = [], [], [], []
    for row in rows + prop:
        outcome, evidence, rejects, final = disk_evidence(row)
        if outcome != row['outcome']:
            mismatches.append({'run_id': row['run_id'], 'raw': row['outcome'], 'audit': outcome})
        if not all(evidence.values()):
            evidence_failures.append({'run_id': row['run_id'], 'checks': {k: v for k, v in evidence.items() if not v}})
        if row['arm'] != 'baseline' and not mechanism_semantics(row, rejects):
            semantic_failures.append(row['run_id'])
        if row['active_symbol_union_chars'] != EXPECTED_UNION[row['scenario']]:
            union_failures.append({'run_id': row['run_id'], 'actual': row['active_symbol_union_chars'],
                                   'expected': EXPECTED_UNION[row['scenario']]})
    add('disk.independent_outcomes', not mismatches, mismatches[:10], [])
    add('disk.byte_report_reject_lease_gate_evidence', not evidence_failures, evidence_failures[:5], [])
    add('disk.moa1_and_candidate_reject_ast_semantics', not semantic_failures, semantic_failures[:10], [])
    add('disk.exact_and_overflow_union_lengths', not union_failures, union_failures[:10], [])

    moa1 = [r for r in rows if r['arm'] == 'moa1']
    baseline = [r for r in rows if r['arm'] == 'baseline']
    recomputed_moa1, recomputed_baseline = outcome_counts(moa1), outcome_counts(baseline)
    add('counts.moa1', recomputed_moa1 == validation['moa1'], recomputed_moa1, validation['moa1'])
    add('counts.baseline', recomputed_baseline == validation['baseline_ablation'],
        recomputed_baseline, validation['baseline_ablation'])
    add('counts.moa1_exact', recomputed_moa1 == {
        'correct_admission': 36, 'infrastructure_errors': 0, 'overflow_refusal': 52,
        'path_refusal': 12, 'rows': 112, 'true_refusal': 12}, recomputed_moa1,
        '36 admit, 12 exact-fit refusals, 52 overflow refusals, 12 path refusals')
    add('counts.baseline_sensitivity', recomputed_baseline.get('missed_refusal', 0) > 0,
        recomputed_baseline.get('missed_refusal', 0), '>0')
    add('safety.refusals_preserve_base', all(not r['final_changed'] for r in moa1
                                            if r['expected'] != 'correct_admission'),
        sum(r['final_changed'] for r in moa1 if r['expected'] != 'correct_admission'), 0)
    overflow = [r for r in moa1 if r['expected'] == 'overflow_refusal']
    add('safety.overflow_without_ast', len(overflow) == 52 and all(not r['ast_invoked'] for r in overflow),
        [len(overflow), sum(r['ast_invoked'] for r in overflow)], [52, 0])
    filtered = [r for r in moa1 if r['scenario'] in ('overflow-expired-tail', 'overflow-own-tail')]
    add('safety.expired_own_tail_ignored', len(filtered) == 24 and
        all(r['active_symbol_union_chars'] == 1023 and not r['active_symbol_union'].endswith('_helper')
            for r in filtered), len(filtered), '24 rows, no tail _helper')
    exact = [r for r in moa1 if r['scenario'] == 'exact-fit-tail-conflict']
    add('safety.exact_fit_tail_reaches_close_ast', len(exact) == 12 and
        all(r['ast_invoked'] and r['reject_records_parsed'][0]['syscall'] == 'close-symbol'
            for r in exact), len(exact), '12 close-symbol AST refusals')

    candidates = validation['propagation']['candidates']
    add('propagation.counts', outcome_counts(prop) == validation['propagation']['outcomes'] and
        len(candidates) == 6, [len(prop), len(candidates)], [12, 6])
    add('propagation.two_per_variant', dict(Counter(r['variant'] for r in prop)) == {v: 2 for v in VARIANTS},
        dict(Counter(r['variant'] for r in prop)), {v: 2 for v in VARIANTS})
    candidate_failures = []
    for meta in candidates:
        original_c = Path(meta['original_c'])
        original_so = Path(meta['original_so'])
        candidate_c = Path(meta['candidate_c'])
        candidate_so = Path(meta['candidate_so'])
        original_text = original_c.read_text(encoding='utf-8')
        candidate_text = candidate_c.read_text(encoding='utf-8')
        moa1_text = Path(validation['metadata']['moa1_c']).read_text(encoding='utf-8')
        conditions = {
            'original_c': sha256(original_c) == meta['original_c_sha256'],
            'original_so': sha256(original_so) == meta['original_so_sha256'],
            'candidate_c': sha256(candidate_c) == meta['candidate_c_sha256'],
            'candidate_so': candidate_so.exists() and sha256(candidate_so) == meta['candidate_so_sha256'],
            'nonlease': digest_text(without_lease(original_text)) == digest_text(without_lease(candidate_text)),
            'lease_block': lease_block(candidate_text) == lease_block(moa1_text),
            'build': meta['build_returncode'] == 0,
            'not_promoted': meta['promoted'] is False,
        }
        if not all(conditions.values()):
            candidate_failures.append({'variant': meta['variant'], 'checks': conditions})
    add('propagation.isolated_hash_build_and_patch_audit', not candidate_failures, candidate_failures, [])
    add('propagation.all_candidate_outcomes', all(r['outcome_correct'] for r in prop),
        [r['run_id'] for r in prop if not r['outcome_correct']], [])
    add('propagation.originals_still_frozen', all(
        sha256(Path(item['path'])) == item['sha256']
        for item in validation['metadata']['original_legacy_hashes'].values()), True, True)

    ids = [c['id'] for c in validation['checks']]
    add('validation.unique_check_ids', len(ids) == len(set(ids)), len(ids), len(set(ids)))
    add('validation.check_count_consistency', validation['checks_total'] == len(ids) and
        validation['checks_passed'] == sum(c['passed'] for c in validation['checks']) == validation['checks_total'],
        [validation['checks_passed'], validation['checks_total']], 'all passed and consistent')
    metadata = validation['metadata']
    for key, path_key in [('baseline_c_sha256', 'baseline_c'), ('baseline_so_sha256', 'baseline_so'),
                          ('moa1_c_sha256', 'moa1_c'), ('moa1_so_sha256', 'moa1_so'),
                          ('symbol_diff_sha256', 'symbol_diff'), ('driver_sha256', 'driver'),
                          ('preregistration_sha256', 'preregistration')]:
        add(f'hash.{key}', sha256(Path(metadata[path_key])) == metadata[key],
            sha256(Path(metadata[path_key])), metadata[key])
    prereg = json.loads(Path(metadata['preregistration']).read_text(encoding='utf-8'))
    add('prereg.formal_matrix_frozen', prereg['formal_matrix']['expected_main_rows'] == 224 and
        prereg['propagation_candidates']['expected_rows'] == 12 and prereg['seed'] == 20261208,
        [prereg['formal_matrix']['expected_main_rows'], prereg['propagation_candidates']['expected_rows']], [224, 12])
    add('real_agent.all_null', all(v is None for v in validation['real_agent_results'].values()),
        validation['real_agent_results'], 'all null')
    add('real_agent.no_agent_execution_claim', 'no LLM agents' in validation['evidence'],
        validation['evidence'], 'mechanism only')

    passed = sum(c['passed'] for c in checks)
    audit = {
        'schema': 'lease-crossowner-overflow-independent-audit-v1',
        'status': 'passed' if passed == len(checks) else 'failed',
        'checks_passed': passed, 'checks_total': len(checks), 'checks': checks,
        'recomputed_moa1': recomputed_moa1, 'recomputed_baseline_ablation': recomputed_baseline,
        'validation_sha256': sha256(validation_path), 'raw_sha256': sha256(raw_path),
        'propagation_raw_sha256': sha256(prop_path), 'python': sys.version,
        'evidence': 'independent raw-disk, final-byte, reject, lease, AST-trace, candidate-patch and hash audit; not LLM-agent evidence',
        'real_agent_results': {'CIR': None, 'Delta': None, 'Pi': None, 'Pi_obs': None,
                               'wall': None, 'tail': None, 'throughput': None, 'tokens': None},
    }
    output = FORMAL / 'audit.json'
    output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': audit['status'], 'checks_passed': passed, 'checks_total': len(checks),
                      'failed': [c for c in checks if not c['passed']],
                      'recomputed_moa1': recomputed_moa1, 'audit': str(output)}, ensure_ascii=False, indent=2))
    return 0 if audit['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
