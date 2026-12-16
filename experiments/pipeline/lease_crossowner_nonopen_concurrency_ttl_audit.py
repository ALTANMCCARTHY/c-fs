"""Independent disk/raw audit for non-open concurrent-close and TTL evidence."""
from __future__ import annotations

import argparse
import hashlib
import json
import statistics
from collections import Counter
from pathlib import Path

EXPECTED_ATTEMPTS = {'correct_admission': 1328, 'stale_occ_backpressure': 688, 'true_refusal': 216}
EXPECTED_MATRICES = {'concurrent_compatible': 584, 'concurrent_conflict': 104, 'ttl': 56}
EXPECTED_ARMS = {'original': 288, 'candidate': 432, 'reference': 24}
PREVIOUS_NONOPEN_SHA256 = 'df39ec5c6097bccb6d9460f887a661ef7da99313db18e835f8c4102306e4b861'
PROPAGATION_SHA256 = 'a96ec04121f670e43e6cdde1448076bc4e931cb1aefb27d32d43b5544a9fb7b5'


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(out: Path) -> dict:
    out = out.resolve()
    validation_path = out / 'validation.json'
    raw_path = out / 'runs.jsonl'
    prereg_path = out / 'PREREGISTRATION.json'
    validation = json.loads(validation_path.read_text(encoding='utf-8'))
    prereg = json.loads(prereg_path.read_text(encoding='utf-8'))
    records = [json.loads(line) for line in raw_path.read_text(encoding='utf-8').splitlines() if line]
    checks: list[dict] = []

    def check(name: str, passed: bool, actual, expected) -> None:
        checks.append({'id': name, 'passed': bool(passed), 'actual': actual, 'expected': expected})

    attempts = [a | {'run_id': r['run_id'], 'matrix': r['matrix']}
                for r in records for a in r['attempts']]
    outcomes = Counter(a['outcome'] for a in attempts)
    matrices = Counter(r['matrix'] for r in records)
    arms = Counter(r['arm'] for r in records)
    operations = Counter(r['operation'] for r in records)
    variants = Counter(r['variant'] if r['variant'] is not None else 'moa1' for r in records)
    check('schema_and_status', validation['schema'] == 'lease-crossowner-nonopen-concurrency-ttl-validation-v1' and
          validation['status'] == 'passed', [validation['schema'], validation['status']], 'v1/passed')
    check('fixed_seed', validation['seed'] == prereg['seed'] == 2026120822,
          [validation['seed'], prereg['seed']], 2026120822)
    check('prereg_hash', sha256(prereg_path) == validation['preregistration_sha256'],
          sha256(prereg_path), validation['preregistration_sha256'])
    check('raw_hash', sha256(raw_path) == validation['raw_runs_sha256'], sha256(raw_path), validation['raw_runs_sha256'])
    check('raw_record_count', len(records) == validation['raw_runs'] == 744,
          [len(records), validation['raw_runs']], 744)
    check('writer_attempt_count', len(attempts) == validation['writer_attempts'] == 2232,
          [len(attempts), validation['writer_attempts']], 2232)
    check('matrix_partition', matrices == Counter(EXPECTED_MATRICES), dict(matrices), EXPECTED_MATRICES)
    check('arm_partition', arms == Counter(EXPECTED_ARMS), dict(arms), EXPECTED_ARMS)
    check('operation_balance', operations == Counter({op: 186 for op in ('pwrite', 'writev', 'pwritev', 'pwritev2')}),
          dict(operations), '186 per operation')
    check('variant_balance', variants == Counter({v: 120 for v in
          ('stable', 'persistent', 'profiled', 'reuse', 'refmap', 'refmap_profiled')} | {'moa1': 24}),
          dict(variants), '120 per isolated variant; 24 MOA1')
    check('primary_outcomes', all(outcomes[k] == v for k, v in EXPECTED_ATTEMPTS.items()),
          {k: outcomes[k] for k in EXPECTED_ATTEMPTS}, EXPECTED_ATTEMPTS)
    check('no_error_outcomes', not ({'false_refusal', 'missed_refusal', 'missed_stale_occ', 'other_error'} & set(outcomes)),
          {k: outcomes[k] for k in ('false_refusal', 'missed_refusal', 'missed_stale_occ', 'other_error')}, 'all zero/absent')
    check('no_infrastructure_error', not any(r['infrastructure_error'] for r in records),
          sum(bool(r['infrastructure_error']) for r in records), 0)
    check('every_attempt_write_complete', all(a['report'].get('write_complete') for a in attempts),
          sum(not a['report'].get('write_complete') for a in attempts), 0)
    check('all_record_outcomes_ok', all(r['outcome_ok'] for r in records),
          sum(not r['outcome_ok'] for r in records), 0)
    check('lease_tables_unchanged', all(r['lease_table_unchanged'] and
          r['lease_sha256_before'] == r['lease_sha256_after'] for r in records), 'all records', 'unchanged')
    check('no_gate_residuals', all(not r['residual_gate_files'] for r in records),
          [r['run_id'] for r in records if r['residual_gate_files']][:20], [])
    check('formal_validation_checks', validation['checks_passed'] == validation['checks_total'] and
          all(c['passed'] for c in validation['checks']), [validation['checks_passed'], validation['checks_total']], 'equal/all true')

    stale_rows, ast_refusal_rows, reject_path_errors = [], [], []
    trace_errors, server_errors, ordering_errors, ttl_errors = [], [], [], []
    for r in records:
        reject_rows = r['reject_records_parsed']
        stale_rows.extend(row for row in reject_rows if row.get('errno') == 'EAGAIN')
        ast_refusal_rows.extend(row for row in reject_rows if row.get('errno') == 'EACCES')
        for row in reject_rows:
            path = Path(row['_evidence_path'])
            if not path.is_file() or str(path).startswith(str(out)) is False:
                reject_path_errors.append([r['run_id'], str(path)])
        first, stale, retry = r['attempts']
        if r['matrix'].startswith('concurrent'):
            expected_hashes = {first['payload_sha256'], retry['payload_sha256']}
            traces = [row for rows in r['trace_rows'].values() for row in rows]
            events = r['server_verdicts']
            observed = events if r['socket_path'] else traces
            if len(observed) != 2 or {row.get('new_sha256') for row in observed} != expected_hashes or \
                    stale['payload_sha256'] in {row.get('new_sha256') for row in observed}:
                trace_errors.append(r['run_id'])
            if r['socket_path']:
                decisions = sorted(row.get('decision') for row in events)
                required = ['admit', 'admit'] if r['scenario'] == 'compatible' else ['admit', 'deny']
                if decisions != required:
                    server_errors.append([r['run_id'], decisions, required])
            required_rejects = (1, 0) if r['scenario'] == 'compatible' else (1, 1)
            actual_rejects = (sum(row.get('errno') == 'EAGAIN' and row.get('syscall') == 'close-stale-base'
                                  for row in reject_rows),
                              sum(row.get('errno') == 'EACCES' and row.get('syscall') == 'close-symbol'
                                  for row in reject_rows))
            if actual_rejects != required_rejects:
                reject_path_errors.append([r['run_id'], actual_rejects, required_rejects])
            expected_final = retry['payload_sha256'] if r['scenario'] == 'compatible' else first['payload_sha256']
            if not (r['first_committed_sha256'] == r['after_stale_sha256'] == first['payload_sha256'] and
                    r['final_sha256'] == expected_final and first['report'].get('close_errno') is None and
                    stale['report'].get('close_errno') == 11 and
                    retry['report'].get('close_errno') == (None if r['scenario'] == 'compatible' else 13)):
                ordering_errors.append(r['run_id'])
        else:
            traces = r['trace_rows']
            events = r['server_verdicts']
            observed = events if r['socket_path'] else traces
            targets = r['targets']
            early, pending, late = r['attempts']
            early_observed = [row for row in observed if row.get('target') == targets['early'] or
                              row.get('old_path') == targets['early']]
            pending_observed = [row for row in observed if row.get('target') == targets['pending'] or
                                row.get('old_path') == targets['pending']]
            late_observed = [row for row in observed if row.get('target') == targets['late'] or
                             row.get('old_path') == targets['late']]
            if len(early_observed) != 1 or len(pending_observed) != 1 or late_observed:
                trace_errors.append(r['run_id'])
            if r['socket_path'] and any(row.get('decision') != 'deny' for row in early_observed + pending_observed):
                server_errors.append(r['run_id'])
            expires = r['expires']
            if not (early['report'].get('close_errno') == 13 and
                    pending['report'].get('close_errno') == 13 and late['report'].get('close_errno') is None and
                    early['report'].get('close_started_epoch', 1e99) < expires and
                    pending['report'].get('write_finished_epoch', 1e99) < expires <=
                    pending['report'].get('close_started_epoch', 0) and
                    late['report'].get('open_epoch', 0) >= expires):
                ttl_errors.append(r['run_id'])
            base = Path(r['work']) / 'base.py'
            payload = Path(r['work']) / 'payload.py'
            if not (base.is_file() and payload.is_file() and
                    r['final_sha256']['early'] == r['final_sha256']['pending'] == sha256(base) and
                    r['final_sha256']['late'] == sha256(payload)):
                ttl_errors.append(r['run_id'] + ':final')
            if len(reject_rows) != 2 or {row.get('path') for row in reject_rows} != {targets['early'], targets['pending']}:
                reject_path_errors.append(r['run_id'])
    check('stale_reject_total', len(stale_rows) == 688 and all(row.get('syscall') == 'close-stale-base' for row in stale_rows),
          len(stale_rows), 688)
    check('ast_refusal_total', len(ast_refusal_rows) == 216 and
          all(row.get('syscall') == 'close-symbol' for row in ast_refusal_rows), len(ast_refusal_rows), 216)
    check('reject_record_paths', not reject_path_errors, reject_path_errors[:20], [])
    check('ast_payload_linkage', not trace_errors, trace_errors[:20], [])
    check('server_decision_linkage', not server_errors, server_errors[:20], [])
    check('concurrent_ordering_and_errno', not ordering_errors, ordering_errors[:20], [])
    check('ttl_boundary_and_final_bytes', not ttl_errors, ttl_errors[:20], [])
    check('pending_ttl_all_ast_refused', all(r.get('pending_ast_observed') for r in records if r['matrix'] == 'ttl'),
          Counter(str(r.get('pending_ast_observed')) for r in records if r['matrix'] == 'ttl'), '56 true')

    artifact_errors, artifact_members = [], 0
    for r in records:
        work = Path(r['work'])
        listed = r['artifacts']
        artifact_members += len(listed)
        rels = [a['relative_path'] for a in listed]
        actual_files = sorted(str(p.relative_to(work)) for p in work.rglob('*') if p.is_file())
        if sorted(rels) != actual_files or len(rels) != len(set(rels)):
            artifact_errors.append([r['run_id'], 'member-set'])
        for a in listed:
            path = Path(a['path'])
            try:
                if path.parent != work and work not in path.parents:
                    raise ValueError('outside work')
                if not path.is_file() or path.stat().st_size != a['bytes'] or sha256(path) != a['sha256']:
                    artifact_errors.append([r['run_id'], a['relative_path']])
            except Exception as exc:
                artifact_errors.append([r['run_id'], a['relative_path'], type(exc).__name__])
    check('per_run_artifact_hashes_and_completeness', not artifact_errors,
          {'errors': artifact_errors[:20], 'members': artifact_members}, 'zero errors; complete current member sets')

    gate_errors = []
    metas = {m['variant']: m for m in validation['candidate_builds']}
    for r in records:
        if r['variant'] is None:
            continue
        meta = metas[r['variant']]
        key = 'candidate_so' if r['arm'] == 'candidate' else 'original_so'
        if r['gate_sha256'] != meta[key + '_sha256'] or sha256(Path(r['gate_path'])) != meta[key + '_sha256']:
            gate_errors.append(r['run_id'])
    check('frozen_original_and_candidate_gate_hashes', not gate_errors, gate_errors[:20], [])
    check('no_candidate_promotion', not validation['promoted'] and all(not m['promoted'] for m in metas.values()),
          [validation['promoted']] + [m['promoted'] for m in metas.values()], 'all false')
    check('previous_nonopen_hash', validation['nonopen_validation_sha256'] == PREVIOUS_NONOPEN_SHA256 and
          sha256(Path(validation['nonopen_validation_path'])) == PREVIOUS_NONOPEN_SHA256,
          validation['nonopen_validation_sha256'], PREVIOUS_NONOPEN_SHA256)
    check('propagation_hash', validation['propagation_validation_sha256'] == PROPAGATION_SHA256 and
          sha256(Path(validation['propagation_validation_path'])) == PROPAGATION_SHA256,
          validation['propagation_validation_sha256'], PROPAGATION_SHA256)

    performance = validation['performance']
    cells = [(v, op, order, cell) for v, ops in performance['variants'].items()
             for op, orders in ops.items() for order, cell in orders.items()]
    cell_errors = []
    for variant, op, order, cell in cells:
        selected = [r for r in records if r['matrix'] == 'concurrent_compatible' and
                    r['variant'] == variant and r['operation'] == op and r['close_order'] == order]
        blocks = sorted({r['block'] for r in selected})
        candidate = [next(r for r in selected if r['block'] == b and r['arm'] == 'candidate')['wall_ms'] for b in blocks]
        original = [next(r for r in selected if r['block'] == b and r['arm'] == 'original')['wall_ms'] for b in blocks]
        if not (len(candidate) == len(original) == cell['pairs'] == 6 and
                abs(statistics.median(candidate) - cell['candidate_median_ms']) < 1e-9 and
                abs(statistics.median(original) - cell['original_median_ms']) < 1e-9 and
                abs((statistics.mean(candidate) - statistics.mean(original)) - cell['delta']['mean']) < 1e-9 and
                cell['sign_flip']['resamples'] == 10000 and 0 <= cell['holm']['adjusted_p'] <= 1):
            cell_errors.append([variant, op, order])
    check('performance_48_cells', len(cells) == performance['family_size'] == 48,
          [len(cells), performance['family_size']], 48)
    check('performance_raw_recomputation', not cell_errors, cell_errors[:20], [])
    check('performance_resamples_and_holm', performance['bootstrap'] == 10000 and
          all(cell['sign_flip']['resamples'] == 10000 and cell['holm']['raw_p'] == cell['sign_flip']['p_two_sided']
              for _, _, _, cell in cells), 'all cells', '10000/raw p matched')
    nonzero_ci = [f'{v}:{op}:{o}' for v, op, o, c in cells
                  if c['mean_delta_95ci'][0] * c['mean_delta_95ci'][1] > 0]
    raw_significant = [f'{v}:{op}:{o}' for v, op, o, c in cells if c['sign_flip']['p_two_sided'] < 0.05]
    holm_significant = [f'{v}:{op}:{o}' for v, op, o, c in cells if c['holm']['adjusted_p'] < 0.05]
    check('real_agent_boundary', all(value is None for key, value in validation['real_agent'].items()
          if key != 'execution_ready') and validation['real_agent']['execution_ready'] is False,
          validation['real_agent'], 'all null; execution_ready=false')

    result = {'schema': 'lease-crossowner-nonopen-concurrency-ttl-independent-audit-v1',
              'status': 'passed' if all(c['passed'] for c in checks) else 'failed',
              'raw_runs': len(records), 'writer_attempts': len(attempts),
              'outcomes': dict(sorted(outcomes.items())), 'matrices': dict(sorted(matrices.items())),
              'reject_records': {'EAGAIN': len(stale_rows), 'EACCES': len(ast_refusal_rows)},
              'artifact_members_checked': artifact_members,
              'performance': {'cells': len(cells), 'pairs_per_cell': 6, 'resamples': 10000,
                              'nonzero_mean_ci': nonzero_ci, 'raw_sign_flip_p_lt_0_05': raw_significant,
                              'holm_p_lt_0_05': holm_significant},
              'real_agent': validation['real_agent'],
              'validation_sha256': sha256(validation_path), 'raw_runs_sha256': sha256(raw_path),
              'preregistration_sha256': sha256(prereg_path), 'checks': checks}
    result['checks_passed'] = sum(c['passed'] for c in checks)
    result['checks_total'] = len(checks)
    (out / 'audit.json').write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(json.dumps({k: result[k] for k in ('status', 'raw_runs', 'writer_attempts', 'artifact_members_checked',
                                             'checks_passed', 'checks_total')}))
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', required=True)
    args = parser.parse_args()
    return 0 if run(Path(args.out))['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
