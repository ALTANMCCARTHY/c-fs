#!/usr/bin/env python3
"""Freeze the v0.59 retrospective raw-only analysis before new contrasts run."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import platform
import sys

ROOT = Path('/home/user/Doubao/chats/38458499645828354')
OUT = ROOT / 'experiments/results/ast_ack5_barrier_paired'
ANALYZER = ROOT / 'experiments/pipeline/analyze_ack5_barrier_paired.py'
PLAN = OUT / 'ANALYSIS_PREREGISTRATION.json'


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def entry(relative):
    path = ROOT / relative
    return {'path': relative, 'bytes': path.stat().st_size, 'sha256': sha(path)}


def main():
    if PLAN.exists():
        raise FileExistsError(f'Frozen plan already exists: {PLAN}')
    for name in ('PAIRED_ANALYSIS.json', 'paired_rows.jsonl', 'bootstrap_replicates.npz'):
        if (OUT / name).exists():
            raise FileExistsError(f'Analysis output predates preregistration: {OUT / name}')
    inputs = {
        'v57': {
            'raw': entry('experiments/results/ast_ack5_adversarial_scale/formal02/runs.jsonl'),
            'summary': entry('experiments/results/ast_ack5_adversarial_scale/formal02/summary.json'),
            'independent_audit': entry('experiments/results/ast_ack5_adversarial_scale/formal02/INDEPENDENT_AUDIT.json'),
            'prior_overlap_analysis': entry('experiments/results/ast_ack5_adversarial_scale/formal02/OVERLAP_TIMING_ANALYSIS.json'),
        },
        'v58': {
            'raw': entry('experiments/results/ast_ack5_barrier_overlap/formal01/runs.jsonl'),
            'summary': entry('experiments/results/ast_ack5_barrier_overlap/formal01/summary.json'),
            'independent_audit': entry('experiments/results/ast_ack5_barrier_overlap/formal01/INDEPENDENT_AUDIT.json'),
            'prior_overlap_analysis': entry('experiments/results/ast_ack5_barrier_overlap/formal01/OVERLAP_TIMING_ANALYSIS.json'),
        },
    }
    plan = {
        'schema': 'ack5-barrier-paired-analysis-preregistration-v1',
        'created_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
        'analysis_type': 'retrospective_raw_only_preregistered_before_new_matched_dispatch_contrast',
        'analysis_executed_before_preregistration': False,
        'new_gated_writes_permitted': 0,
        'new_writer_gate_differ_or_model_execution_permitted': False,
        'inputs': inputs,
        'analysis_script_sha256': sha(ANALYZER),
        'pairing': {
            'record_key': ['case', 'family', 'n_writers', 'arm', 'operation', 'scale'],
            'cell_key': ['case', 'family', 'n_writers', 'operation', 'scale'],
            'arm_order': ['ack4', 'ack5'],
            'ordering': 'lexicographic sorted cell keys, then ack4/ack5',
            'meaning': 'Matched design cells from two separate executions, not independent tasks or literal repeated physical episodes.',
        },
        'event_selection': {
            'per_record': 'Exactly one schedule_events item with kind=parallel.',
            'close_action': 'The single close action in that event.',
            'write_action': 'The single write action with chunk=2 in that event.',
            'intervals': 'Writer-reported close_started/finished_epoch and chunk-2 started/finished_epoch.',
            'primary_overlap': 'Closed interval intersection: max(starts) <= min(ends).',
            'strict_sensitivity': 'Strict positive-duration intersection: max(starts) < min(ends).',
            'v58_barrier_checks': 'Exactly one barrier; two ready records; release after ready; both operations start after release.',
            'denominator': 768,
        },
        'primary_estimands': [
            'v57 and v58 matched-dispatch intersection counts and rates over 768 record pairs',
            'paired v58-minus-v57 intersection-rate contrast and four transition counts',
            'paired v58-minus-v57 wall-clock mean and median in milliseconds',
            'within-version ACK5-minus-ACK4 wall-clock contrast and between-version difference-in-differences',
        ],
        'secondary_estimands': [
            'Stratification by arm, case, schedule family, writer count, API and lease scale',
            'Scale-specific paired wall-clock and arm-overhead contrasts',
            'Leave-one-case-out sensitivity over eight fixed cases',
            'Strict-intersection and 1 microsecond/1 millisecond decimal rounding sensitivity',
            'Historical 0/2880 required-partial-window result retained only as a different-denominator context',
        ],
        'randomness': {
            'seed': 2026121032,
            'generator': 'NumPy Generator(PCG64), two SeedSequence.spawn child streams',
            'bootstrap_replicates': 10000,
            'batch_size': 250,
            'fixed_cell_view': '10000 x 384 integer indices; resample design cells with both arms; shared across all metrics',
            'case_cluster_view': '10000 x 8 integer indices; resample eight cases with all 48 cells and both arms; shared across all metrics',
            'interval': '2.5/97.5 percentile, linear interpolation',
            'arrays_retained': 'All indices and all metric draws in compressed NPZ with SHA-256',
        },
        'expected': {
            'records_per_version': 768,
            'paired_records': 768,
            'paired_cells': 384,
            'cells_per_case': 48,
            'cases': 8,
            'scales': [1, 16, 64],
            'v57_seed': 2026121030,
            'v58_seed': 2026121031,
            'v58_published_intersections_crosscheck': 475,
        },
        'acceptance': {
            'all_input_hashes_match': True,
            'exact_one_to_one_key_match': True,
            'all_checks_pass': True,
            'v58_recomputed_overlap_must_match_published_475': True,
            'required_v57_overlap_or_direction': None,
            'minimum_overlap_or_wall_effect_required': False,
            'population_p_value_or_significance_required': False,
        },
        'boundaries': {
            'population_significance_claimed': False,
            'causal_effect_claimed': False,
            'instruction_level_simultaneity_claimed': False,
            'arbitrary_schedule_liveness_claimed': False,
            'ack5_promotion_permitted': False,
            'real_agent_metrics': 'blocked/null; no credentials or Docker/Podman; never inferred from mechanism rows',
            'legacy_denominator_warning': 'v57 0/2880 required partial-peer windows and v58 475/768 barrier events are not directly comparable; only the new matched-dispatch 768/768 view shares the denominator.',
        },
        'environment_at_preregistration': {'python': sys.version, 'platform': platform.platform(), 'kernel': platform.release()},
    }
    PLAN.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': 'frozen', 'plan': str(PLAN), 'sha256': sha(PLAN),
                      'analysis_script_sha256': plan['analysis_script_sha256'],
                      'seed': plan['randomness']['seed'], 'new_gated_writes': 0}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
