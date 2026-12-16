#!/usr/bin/env python3
"""Freeze v0.60 same-process AB/BA raw-only statistical analysis before reading formal results."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT.parent
OUT = ROOT / 'results/ast_ack5_interleaved_ablation/analysis01'
FORMAL = ROOT / 'results/ast_ack5_interleaved_ablation/formal01'
SEED = 2026121034
METRICS = [
    'barrier_overlap', 'dispatch_overlap', 'overlap_delta',
    'barrier_strict_overlap', 'dispatch_strict_overlap', 'strict_overlap_delta',
    'wall_delta', 'wall_delta_ack4', 'wall_delta_ack5', 'arm_overhead_did',
    'second_minus_first_wall', 'second_minus_first_overlap',
    'order_wall_delta_contrast', 'order_overlap_delta_contrast',
]


def now():
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def sha(path: Path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def main():
    OUT.mkdir(parents=True, exist_ok=False)
    prereg_path = FORMAL / 'PREREGISTRATION.json'
    audit_path = FORMAL / 'PREREGISTRATION_AUDIT.json'
    formal = json.loads(prereg_path.read_text(encoding='utf-8'))
    audit = json.loads(audit_path.read_text(encoding='utf-8'))
    assert formal['seed'] == 2026121033 and len(formal['plan']) == 1536
    assert formal['expected']['real_gated_writes'] == 8448
    assert audit['status'] == 'passed' and audit['checks_passed'] == audit['checks_total'] == 92
    assert audit['preregistration_sha256'] == sha(prereg_path)
    cells = {row['cell_id'] for row in formal['plan']}
    pairs = {row['pair_id'] for row in formal['plan']}
    assert len(cells) == 384 and len(pairs) == 768
    paths = [prereg_path, audit_path, FORMAL / 'driver_snapshot.py', FORMAL / 'STATIC_PREFLIGHT.json',
             ROOT / 'pipeline/ast_ack5_interleaved_ablation.py',
             ROOT / 'pipeline/ast_ack5_interleaved_ablation_audit.py',
             PROJECT / 'paper/main.pdf', PROJECT / 'paper/main.tex',
             PROJECT / '论文初稿_零配合多Agent写时协调.md', Path(__file__).resolve()]
    plan = {
        'schema': 'ack5-interleaved-ablation-analysis-preregistration-v1',
        'created_at': now(), 'analysis_executed_before_preregistration': False,
        'formal_results_read_by_this_generator': False, 'seed': SEED,
        'inputs': {
            'formal_preregistration': {'path': str(prereg_path.relative_to(PROJECT)), 'sha256': sha(prereg_path)},
            'formal_preregistration_audit': {'path': str(audit_path.relative_to(PROJECT)), 'sha256': sha(audit_path)},
            'formal_raw': {'path': str((FORMAL / 'runs.jsonl').relative_to(PROJECT)),
                           'sha256': None, 'reason': 'formal run is still executing; final hash is bound by the post-run summary and independent audit'},
        },
        'source_hashes': {str(path): sha(path) for path in paths},
        'expected': {'raw_records': 1536, 'condition_pairs': 768, 'cells': 384,
                     'cells_per_case': 48, 'arms_per_cell': 2, 'records_per_pair': 2,
                     'real_gated_writes': 8448, 'analysis_new_gated_writes': 0},
        'pairing': {
            'pair_key': ['pair_id'], 'cell_key': ['cell_id'],
            'record_identity': ['cell_id', 'pair_id', 'arm', 'schedule_mode', 'condition_order', 'condition_position'],
            'condition': 'A=barrier and B=dispatch; AB means barrier first, BA means dispatch first',
            'event': 'the unique parallel event; exactly one close and one chunk-2 write',
        },
        'endpoints': {
            'primary': ['overlap_delta', 'wall_delta'],
            'order': ['order_wall_delta_contrast', 'order_overlap_delta_contrast',
                      'second_minus_first_wall', 'second_minus_first_overlap'],
            'secondary': ['barrier_overlap', 'dispatch_overlap', 'barrier_strict_overlap',
                          'dispatch_strict_overlap', 'strict_overlap_delta', 'wall_delta_ack4',
                          'wall_delta_ack5', 'arm_overhead_did'],
            'definitions': {
                'overlap_delta': 'barrier closed-interval intersection minus dispatch intersection within each pair',
                'wall_delta': 'barrier wall_ms minus dispatch wall_ms within each pair',
                'arm_overhead_did': 'wall_delta_ack5 minus wall_delta_ack4 within each cell',
                'second_minus_first_wall': 'condition_position=1 wall_ms minus condition_position=0 wall_ms within each pair',
                'order_wall_delta_contrast': 'mean wall_delta in AB cells minus mean wall_delta in BA cells',
                'order_overlap_delta_contrast': 'mean overlap_delta in AB cells minus mean overlap_delta in BA cells',
            },
            'metric_names_for_bootstrap': METRICS,
        },
        'randomness': {'seed': SEED, 'generator': 'NumPy SeedSequence -> two PCG64 streams',
                       'bootstrap_replicates': 10000, 'batch_size': 250,
                       'fixed_cell_view': 'resample 384 cells with replacement and retain both arms',
                       'case_cluster_view': 'resample eight cases with replacement; each contributes 48 cells',
                       'shared_indices': 'one fixed-cell index matrix and one case index matrix shared by all 14 metrics'},
        'sensitivity': ['unrounded timestamps primary', 'six-decimal and three-decimal timestamp reread',
                        'stratification by arm/order/family/n/operation/scale/case',
                        'leave-one-case-out observed ranges'],
        'acceptance': ['1536 raw rows and 768 paired rows pass all structural checks',
                       'both bootstrap views and all 14 x 2 x 10000 estimates are persisted and reread',
                       'independent auditor rereads raw and recomputes indices and estimates',
                       'no gate, writer, differ, model or historical formal matrix is executed by analysis'],
        'not_claimed': ['population significance', 'independent task sampling', 'general causal identification',
                        'instruction-level simultaneity', 'arbitrary-schedule liveness', 'source promotion',
                        'real LLM Agent effectiveness'],
        'ack5_promoted': False,
        'real_agent': {'execution_ready': False, 'cir': None, 'delta': None, 'pi': None, 'pi_obs': None,
                       'wall': None, 'tail': None, 'throughput': None, 'tokens': None, 'uptake': None},
        'environment': {'python': sys.version},
    }
    path = OUT / 'ANALYSIS_PREREGISTRATION.json'
    path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': 'preregistered', 'analysis': str(path), 'sha256': sha(path),
                      'metrics': len(METRICS), 'bootstrap_estimates': 14 * 2 * 10000,
                      'new_gated_writes': 0, 'formal_results_read': False}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
