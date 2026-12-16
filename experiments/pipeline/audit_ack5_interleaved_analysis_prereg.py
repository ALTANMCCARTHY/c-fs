#!/usr/bin/env python3
"""Independently audit the frozen v0.60 analysis plan without reading formal raw results."""
from datetime import datetime, timedelta, timezone
from collections import Counter
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT.parent
OUT = ROOT / 'results/ast_ack5_interleaved_ablation/analysis01'
FORMAL = ROOT / 'results/ast_ack5_interleaved_ablation/formal01'
METRICS = ['barrier_overlap', 'dispatch_overlap', 'overlap_delta', 'barrier_strict_overlap',
           'dispatch_strict_overlap', 'strict_overlap_delta', 'wall_delta', 'wall_delta_ack4',
           'wall_delta_ack5', 'arm_overhead_did', 'second_minus_first_wall',
           'second_minus_first_overlap', 'order_wall_delta_contrast', 'order_overlap_delta_contrast']


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def main():
    plan_path = OUT / 'ANALYSIS_PREREGISTRATION.json'
    plan = json.loads(plan_path.read_text(encoding='utf-8'))
    formal = json.loads((FORMAL / 'PREREGISTRATION.json').read_text(encoding='utf-8'))
    audit = json.loads((FORMAL / 'PREREGISTRATION_AUDIT.json').read_text(encoding='utf-8'))
    checks = []

    def add(name, actual, expected):
        checks.append({'id': name, 'passed': actual == expected, 'actual': actual, 'expected': expected})

    add('schema', plan['schema'], 'ack5-interleaved-ablation-analysis-preregistration-v1')
    add('no_prior_analysis', plan['analysis_executed_before_preregistration'], False)
    add('generator_did_not_read_results', plan['formal_results_read_by_this_generator'], False)
    add('seed', plan['seed'], 2026121034)
    add('formal_seed', formal['seed'], 2026121033)
    add('formal_prereg_hash', plan['inputs']['formal_preregistration']['sha256'], sha(FORMAL / 'PREREGISTRATION.json'))
    add('formal_audit_hash', plan['inputs']['formal_preregistration_audit']['sha256'], sha(FORMAL / 'PREREGISTRATION_AUDIT.json'))
    add('formal_audit_status', audit['status'], 'passed')
    add('formal_audit_checks', [audit['checks_passed'], audit['checks_total']], [92, 92])
    add('raw_hash_deferred', plan['inputs']['formal_raw']['sha256'], None)
    add('raw_records', len(formal['plan']), 1536)
    add('writes', formal['expected']['real_gated_writes'], 8448)
    add('cells', len({r['cell_id'] for r in formal['plan']}), 384)
    add('pairs', len({r['pair_id'] for r in formal['plan']}), 768)
    add('unique_runs', len({r['run_id'] for r in formal['plan']}), 1536)
    add('mode_counts', dict(Counter(r['schedule_mode'] for r in formal['plan'])), {'barrier': 768, 'dispatch': 768})
    add('order_counts', dict(Counter(r['condition_order'] for r in formal['plan'])), {'AB': 768, 'BA': 768})
    add('pair_sizes', sorted(Counter(r['pair_id'] for r in formal['plan']).values()), [2] * 768)
    add('cell_sizes', sorted(Counter(r['cell_id'] for r in formal['plan']).values()), [4] * 384)
    add('case_cells', sorted(Counter(r['case'] for r in {x['cell_id']: x for x in formal['plan']}.values()).values()), [48] * 8)
    add('expected_exact', plan['expected'], {'raw_records': 1536, 'condition_pairs': 768, 'cells': 384,
        'cells_per_case': 48, 'arms_per_cell': 2, 'records_per_pair': 2, 'real_gated_writes': 8448,
        'analysis_new_gated_writes': 0})
    add('metric_names', plan['endpoints']['metric_names_for_bootstrap'], METRICS)
    add('primary', plan['endpoints']['primary'], ['overlap_delta', 'wall_delta'])
    add('bootstrap_replicates', plan['randomness']['bootstrap_replicates'], 10000)
    add('batch_size', plan['randomness']['batch_size'], 250)
    add('two_pcg64_streams', plan['randomness']['generator'], 'NumPy SeedSequence -> two PCG64 streams')
    add('all_metrics_shared_indices', plan['randomness']['shared_indices'],
        'one fixed-cell index matrix and one case index matrix shared by all 14 metrics')
    for path, expected in plan['source_hashes'].items():
        add(f'source.{Path(path).name}.{len(path)}', sha(path), expected)
    add('generator_snapshot_in_sources', str(ROOT / 'pipeline/preregister_ack5_interleaved_analysis.py') in plan['source_hashes'], True)
    add('no_promotion', plan['ack5_promoted'], False)
    add('real_agent', plan['real_agent'], {'execution_ready': False, 'cir': None, 'delta': None, 'pi': None,
        'pi_obs': None, 'wall': None, 'tail': None, 'throughput': None, 'tokens': None, 'uptake': None})
    add('only_prereg_output_yet', sorted(p.name for p in OUT.iterdir()), ['ANALYSIS_PREREGISTRATION.json'])
    report = {'schema': 'ack5-interleaved-ablation-analysis-preregistration-audit-v1',
              'created_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
              'status': 'passed' if all(c['passed'] for c in checks) else 'failed',
              'analysis_preregistration_sha256': sha(plan_path), 'auditor_script_sha256': sha(Path(__file__).resolve()),
              'checks': checks, 'checks_passed': sum(c['passed'] for c in checks), 'checks_total': len(checks),
              'formal_raw_read': False, 'new_gated_writes': 0, 'real_agent_results': None}
    path = OUT / 'ANALYSIS_PREREGISTRATION_AUDIT.json'
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': report['status'], 'checks': f"{report['checks_passed']}/{report['checks_total']}",
                      'sha256': sha(path), 'formal_raw_read': False, 'new_gated_writes': 0}, ensure_ascii=False, indent=2))
    return 0 if report['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
