"""Independent raw-disk and statistics audit for the MOA1 experiment (stdlib)."""
from __future__ import annotations

import hashlib
import json
import math
import random
import statistics
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FORMAL = ROOT / 'results' / 'lease_cross_owner_scale'


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def percentile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lo, hi = math.floor(position), math.ceil(position)
    if lo == hi:
        return ordered[lo]
    return ordered[lo] * (1.0 - (position - lo)) + ordered[hi] * (position - lo)


def bootstrap(values: list[float], seed: int, resamples: int = 10000) -> dict:
    rng = random.Random(seed)
    draws = [statistics.fmean(rng.choices(values, k=len(values))) for _ in range(resamples)]
    return {'estimate': statistics.fmean(values),
            'ci95_percentile': [percentile(draws, 0.025), percentile(draws, 0.975)]}


def sign_flip(values: list[float], seed: int, resamples: int = 10000) -> float:
    observed = abs(statistics.fmean(values))
    rng = random.Random(seed)
    extreme = 0
    for _ in range(resamples):
        candidate = statistics.fmean(value if rng.getrandbits(1) else -value for value in values)
        if abs(candidate) >= observed - 1e-15:
            extreme += 1
    return (extreme + 1) / (resamples + 1)


def close_enough(left, right, tolerance=1e-10) -> bool:
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(close_enough(a, b, tolerance) for a, b in zip(left, right))
    return isinstance(left, (int, float)) and isinstance(right, (int, float)) and abs(left - right) <= tolerance


def independent_outcome(row: dict) -> tuple[str, dict]:
    base = Path(row['base_path']).read_bytes()
    payload = Path(row['payload_path']).read_bytes()
    target_path = Path(row['target_path'])
    final = target_path.read_bytes() if target_path.exists() else None
    report = json.loads(Path(row['report_path']).read_text(encoding='utf-8'))
    denied = any(report.get(key) is not None for key in ('open_errno', 'write_errno', 'close_errno')) or row['reject_records'] > 0
    infrastructure = bool(row.get('timeout') or row['returncode'] != 0 or 'parse_error' in report or final is None)
    if infrastructure:
        outcome = 'infrastructure_error'
    elif row['expected'] == 'deny':
        if denied and final == base:
            outcome = 'true_refusal'
        elif final != base:
            outcome = 'missed_refusal'
        else:
            outcome = 'other_error'
    elif denied:
        outcome = 'false_refusal'
    elif final == payload:
        outcome = 'correct_admission'
    else:
        outcome = 'other_error'
    evidence = {
        'base_hash_match': hashlib.sha256(base).hexdigest() == row['base_sha256'],
        'payload_hash_match': hashlib.sha256(payload).hexdigest() == row['payload_sha256'],
        'final_hash_match': final is not None and hashlib.sha256(final).hexdigest() == row['final_sha256'],
        'report_match': report == row['writer_report'],
        'stdout_match': json.loads(Path(row['stdout_path']).read_text(encoding='utf-8')) == report,
        'denied_match': denied == row['denied'],
        'reject_files_exist': all(Path(row['reject_dir'], name).exists() for name in row['reject_files']),
        'reject_hash_match': all(sha256(Path(row['reject_dir'], name)) == digest
                                 for name, digest in row['reject_sha256'].items()),
        'gate_hash_match': sha256(Path(row['gate_path'])) == row['gate_sha256'],
    }
    return outcome, evidence


def main() -> int:
    validation_path = FORMAL / 'validation.json'
    raw_path = FORMAL / 'runs.jsonl'
    validation = json.loads(validation_path.read_text(encoding='utf-8'))
    rows = [json.loads(line) for line in raw_path.read_text(encoding='utf-8').splitlines() if line]
    checks = []

    def add(name, condition, actual=None, expected=None):
        checks.append({'id': name, 'passed': bool(condition), 'actual': actual, 'expected': expected})

    add('validation.status', validation['status'] == 'passed', validation['status'], 'passed')
    add('validation.shape', (validation['seed'], validation['blocks'], validation['ttl_blocks'],
                             validation['scales'], validation['resamples']) ==
        (20261208, 12, 4, [1, 2, 4, 8, 16, 32, 64], 10000),
        [validation['seed'], validation['blocks'], validation['ttl_blocks'], validation['resamples']],
        '12 scale blocks, 4 TTL blocks, 10000 resamples')
    add('raw.sha256', sha256(raw_path) == validation['raw_runs_sha256'],
        sha256(raw_path), validation['raw_runs_sha256'])
    add('raw.count', len(rows) == 520, len(rows), 520)
    add('raw.unique_ids', len({r['run_id'] for r in rows}) == 520,
        len({r['run_id'] for r in rows}), 520)
    add('raw.arm_counts', {arm: sum(r['arm'] == arm for r in rows) for arm in ('baseline', 'crossowner')} ==
        {'baseline': 260, 'crossowner': 260},
        dict(Counter(r['arm'] for r in rows)), {'baseline': 260, 'crossowner': 260})
    add('raw.matrix_counts', dict(Counter(r['matrix'] for r in rows)) == {'scale': 504, 'ttl': 16},
        dict(Counter(r['matrix'] for r in rows)), {'scale': 504, 'ttl': 16})
    add('raw.scale_block_coverage',
        sorted({r['block'] for r in rows if r['matrix'] == 'scale'}) == list(range(12)) and
        sorted({r['scale'] for r in rows if r['matrix'] == 'scale'}) == [1, 2, 4, 8, 16, 32, 64],
        '12 blocks and 7 scales', 'complete')

    outcome_mismatches = []
    evidence_failures = []
    lease_failures = []
    for row in rows:
        outcome, evidence = independent_outcome(row)
        if outcome != row['outcome']:
            outcome_mismatches.append({'run_id': row['run_id'], 'raw': row['outcome'], 'audit': outcome})
        if not all(evidence.values()):
            evidence_failures.append({'run_id': row['run_id'], 'checks': evidence})
        lease_path = Path(row['leases_path'])
        lease_rows = []
        for line in lease_path.read_text(encoding='utf-8').splitlines():
            fields = line.split('\t')
            if len(fields) >= 5:
                lease_rows.append(fields)
        if len(lease_rows) != row['lease_rows']:
            lease_failures.append({'run_id': row['run_id'], 'rows': len(lease_rows),
                                   'expected': row['lease_rows']})
            continue
        if any(fields[0] != row['write_target_path'] for fields in lease_rows):
            lease_failures.append({'run_id': row['run_id'], 'error': 'target path mismatch'})
        if row['matrix'] == 'scale':
            actual_order = [{'owner': fields[1], 'symbols': fields[4]} for fields in lease_rows]
            if actual_order != row['lease_order']:
                lease_failures.append({'run_id': row['run_id'], 'error': 'lease order mismatch'})
    add('disk.independent_outcomes', not outcome_mismatches, outcome_mismatches[:10], [])
    add('disk.byte_report_reject_gate_evidence', not evidence_failures, evidence_failures[:3], [])
    add('disk.lease_order_and_counts', not lease_failures, lease_failures[:10], [])

    recomputed = {}
    for arm in ('baseline', 'crossowner'):
        selected = [r for r in rows if r['arm'] == arm]
        outcomes = Counter(independent_outcome(r)[0] for r in selected)
        recomputed[arm] = {
            'true_refusals': outcomes['true_refusal'],
            'missed_refusals': outcomes['missed_refusal'],
            'false_refusals': outcomes['false_refusal'],
            'correct_admissions': outcomes['correct_admission'],
            'other_errors': outcomes['other_error'],
            'infrastructure_errors': outcomes['infrastructure_error'],
        }
        for key, value in recomputed[arm].items():
            add(f'{arm}.{key}', validation['by_arm'][arm][key] == value,
                validation['by_arm'][arm][key], value)
    add('baseline.exact_ablation_counts', recomputed['baseline'] == {
        'true_refusals': 24, 'missed_refusals': 148, 'false_refusals': 0,
        'correct_admissions': 88, 'other_errors': 0, 'infrastructure_errors': 0},
        recomputed['baseline'], '24 true / 148 missed / 88 admitted')
    add('crossowner.exact_formal_counts', recomputed['crossowner'] == {
        'true_refusals': 172, 'missed_refusals': 0, 'false_refusals': 0,
        'correct_admissions': 88, 'other_errors': 0, 'infrastructure_errors': 0},
        recomputed['crossowner'], '172 true / 0 missed / 0 false / 88 admitted')

    baseline_misses = [r for r in rows if r['arm'] == 'baseline' and r['outcome'] == 'missed_refusal']
    expected_misses = [r for r in rows if r['arm'] == 'baseline' and
                       ((r['matrix'] == 'scale' and r['scale'] > 1 and
                         r['scenario'] in ('path_after_symbols', 'last_symbol_conflict')) or
                        (r['matrix'] == 'ttl' and r['phase'] == 'early'))]
    add('baseline.misses_exactly_follow_first_row_mechanism',
        {r['run_id'] for r in baseline_misses} == {r['run_id'] for r in expected_misses},
        len(baseline_misses), len(expected_misses))
    ttl_cross = [r for r in rows if r['arm'] == 'crossowner' and r['matrix'] == 'ttl']
    add('ttl.crossowner_early_late',
        all(r['outcome'] == ('true_refusal' if r['phase'] == 'early' else 'correct_admission')
            for r in ttl_cross),
        {f'{phase}:{outcome}': count for (phase, outcome), count in
         sorted(Counter((r['phase'], r['outcome']) for r in ttl_cross).items())},
        '4 early deny, 4 late admit')
    add('ttl.exact_boundary', all(r.get('ttl_exact_boundary_expired') is True
                                  for r in ttl_cross if r['phase'] == 'early'),
        '4/4', 'expires==now inactive')
    add('ttl.expired_release', all(r.get('expired_release') is False
                                   for r in rows if r['matrix'] == 'ttl' and r['phase'] == 'late'),
        '8/8', 'fenced release rejected')
    add('ttl.two_rows_preserved', all(r['lease_rows'] == 2 for r in rows if r['matrix'] == 'ttl'),
        '16/16', 2)

    ids = [c['id'] for c in validation['checks']]
    add('validation.unique_check_ids', len(ids) == len(set(ids)), len(ids), len(set(ids)))
    add('validation.check_count_consistency',
        validation['checks_total'] == len(ids) == 286 and
        validation['checks_passed'] == sum(c['passed'] for c in validation['checks']) == 286,
        [validation['checks_passed'], validation['checks_total']], [286, 286])

    primary = validation['analysis']['primary_safety']
    effects = []
    for block in range(12):
        rates = {}
        for arm in ('baseline', 'crossowner'):
            selected = [r for r in rows if r['block'] == block and r['arm'] == arm and r['expected'] == 'deny']
            rates[arm] = sum(r['outcome'] == 'missed_refusal' for r in selected) / len(selected)
        effects.append(rates['crossowner'] - rates['baseline'])
    primary_boot = bootstrap(effects, 20270208)
    primary_p = sign_flip(effects, 20270208)
    add('statistics.primary_effect', close_enough(primary_boot['estimate'], primary['effect']),
        primary_boot['estimate'], primary['effect'])
    add('statistics.primary_ci', close_enough(primary_boot['ci95_percentile'], primary['ci95_percentile']),
        primary_boot['ci95_percentile'], primary['ci95_percentile'])
    add('statistics.primary_p', close_enough(primary_p, primary['p_two_sided']),
        primary_p, primary['p_two_sided'])
    add('statistics.primary_excludes_zero', primary_boot['ci95_percentile'][1] < 0 and primary_p < 0.05,
        [primary_boot['ci95_percentile'], primary_p], 'negative CI and p<0.05')

    performance_failures = []
    for row in validation['analysis']['performance']:
        scale = row['scale']
        values = []
        for block in range(12):
            selected = [r for r in rows if r['matrix'] == 'scale' and r['scenario'] == 'unleased_contract'
                        and r['scale'] == scale and r['block'] == block]
            by_arm = {r['arm']: r for r in selected}
            values.append(by_arm['crossowner']['wall_ms'] - by_arm['baseline']['wall_ms'])
        boot = bootstrap(values, 20261208 + scale)
        p_value = sign_flip(values, 20261208 + scale)
        if not (close_enough(boot['estimate'], row['crossowner_minus_baseline_ms']) and
                close_enough(boot['ci95_percentile'], row['ci95_percentile']) and
                close_enough(p_value, row['raw_p_two_sided']) and
                close_enough(row['block_effects_ms'], values) and
                row['holm']['raw_p'] == p_value):
            performance_failures.append(scale)
    add('statistics.all_scale_effects_ci_p_recomputed', not performance_failures,
        performance_failures, [])
    add('statistics.holm_no_significant_performance_claim',
        all(r['holm']['adjusted_p'] is not None and r['holm']['reject_0_05'] is False
            for r in validation['analysis']['performance']),
        [r['holm'] for r in validation['analysis']['performance']], '7/7 adjusted and non-significant')

    metadata = validation['metadata']
    for key, path_key in [('baseline_c_sha256', 'baseline_c'), ('baseline_so_sha256', 'baseline_so'),
                          ('crossowner_c_sha256', 'crossowner_c'), ('crossowner_so_sha256', 'crossowner_so'),
                          ('store_sha256', 'store'), ('symbol_diff_sha256', 'symbol_diff'),
                          ('driver_sha256', 'driver')]:
        add(f'hash.{key}', sha256(Path(metadata[path_key])) == metadata[key],
            sha256(Path(metadata[path_key])), metadata[key])
    stable_c = ROOT / 'cfs' / 'symbol' / 'writegate_symbol.c'
    stable_so = ROOT / 'cfs' / 'symbol' / 'writegate_symbol.so'
    add('v31.stable_source_unchanged', sha256(stable_c) == metadata['baseline_c_sha256'],
        sha256(stable_c), metadata['baseline_c_sha256'])
    add('v31.stable_binary_unchanged', sha256(stable_so) == metadata['baseline_so_sha256'],
        sha256(stable_so), metadata['baseline_so_sha256'])
    old_validation = ROOT / 'results' / 'lease_acquire_race' / 'validation.json'
    add('v31.previous_validation_unchanged', sha256(old_validation) ==
        '594117b829f98821f70fb98ae8c4e59da84ba9c828ceea371daa15652f4ad214',
        sha256(old_validation), '594117b829f98821f70fb98ae8c4e59da84ba9c828ceea371daa15652f4ad214')
    add('preregistration.present', (FORMAL / 'PREREGISTRATION.json').exists(),
        (FORMAL / 'PREREGISTRATION.json').exists(), True)
    add('real_agent.all_null', all(v is None for v in validation['real_agent_results'].values()),
        validation['real_agent_results'], 'all null')
    add('real_agent.no_agent_execution_claim', 'no LLM agents' in validation['evidence'],
        validation['evidence'], 'mechanism only')

    passed = sum(c['passed'] for c in checks)
    audit = {
        'schema': 'lease-cross-owner-scale-independent-audit-v1',
        'status': 'passed' if passed == len(checks) else 'failed',
        'checks_passed': passed, 'checks_total': len(checks), 'checks': checks,
        'recomputed_counts': recomputed,
        'primary_safety_recomputed': {'effect': primary_boot['estimate'],
                                      'ci95_percentile': primary_boot['ci95_percentile'],
                                      'p_two_sided': primary_p},
        'validation_sha256': sha256(validation_path), 'raw_sha256': sha256(raw_path),
        'python': sys.version,
        'evidence': 'independent raw-disk, lease-order, final-byte and deterministic-statistics audit; not LLM-agent evidence',
        'real_agent_results': {'CIR': None, 'Delta': None, 'Pi': None, 'Pi_obs': None,
                               'wall': None, 'tail': None, 'throughput': None, 'tokens': None},
    }
    output = FORMAL / 'audit.json'
    output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': audit['status'], 'checks_passed': passed, 'checks_total': len(checks),
                      'failed': [c for c in checks if not c['passed']],
                      'recomputed_counts': recomputed,
                      'audit': str(output)}, ensure_ascii=False, indent=2))
    return 0 if audit['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
