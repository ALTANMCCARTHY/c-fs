#!/usr/bin/env python3
"""Scenario accounting and finite-benchmark timing uncertainty for ACK5 formal raw.

No new gated writes. Latency comparisons use only the 35 interleaved boundary
cases shared by ACK3/ACK4/ACK5. Repeated blocks are deterministic robustness,
not independent tasks or population-level statistical significance.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import csv
import hashlib
import json
from pathlib import Path
import statistics

import numpy as np

ROOT = Path('/home/user/Doubao/chats/38458499645828354')
FORMAL = ROOT / 'experiments/results/ast_ack5_formal/attempt01'
OUT = ROOT / 'experiments/results/ast_ack5_formal_statistics'
SEED = 2026120928
BOOTSTRAP = 10000


def now() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=False)
    pre = json.loads((FORMAL / 'PREREGISTRATION.json').read_text())
    formal_summary = json.loads((FORMAL / 'summary.json').read_text())
    formal_audit = json.loads((FORMAL / 'audit.json').read_text())
    rows = [json.loads(x) for x in (FORMAL / 'runs.jsonl').read_text().splitlines() if x]
    if not (len(rows) == 1800 and formal_summary['status'] == formal_audit['status'] == 'passed'):
        raise SystemExit('passed formal raw required')
    raw_sha = sha(FORMAL / 'runs.jsonl')
    scenario_rows = []
    for (track, case_id, arm) in sorted({(r['track'], r['case_id'], r['arm']) for r in rows}):
        selected = [r for r in rows if r['track'] == track and r['case_id'] == case_id and r['arm'] == arm]
        assert len(selected) == 12
        expected = selected[0]['expected']
        family = selected[0]['family']
        scenario_rows.append({
            'track': track, 'case_id': case_id, 'arm': arm, 'expected': expected, 'family': family,
            'writes': len(selected),
            'missed_refusals': sum(r['missed_refusal'] for r in selected),
            'false_refusals': sum(r['false_refusal'] for r in selected),
            'correct_nonparse_denial': int(expected == 'deny' and family != 'parse_failure'
                                           and all(not r['missed_refusal'] for r in selected)),
            'correct_admit': int(expected == 'admit' and all(not r['false_refusal'] for r in selected)),
            'unknown': int(expected == 'unknown'),
            'parse_closed': int(family == 'parse_failure'
                                and all(r['direct_returncode'] == 2 and r['observed_decision'] == 'deny' for r in selected)),
        })
    with (OUT / 'scenario_outcomes.csv').open('x', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=list(scenario_rows[0]))
        writer.writeheader()
        writer.writerows(scenario_rows)

    cases = sorted({r['case_id'] for r in rows if r['track'] == 'boundary'})
    assert len(cases) == 35
    pair_rows = []
    matrices = {}
    for comparator in ('ack3', 'ack4'):
        name = 'ack5-vs-' + comparator
        matrix = np.zeros((35, 12), dtype=float)
        for i, case_id in enumerate(cases):
            for rep in range(12):
                a5 = next(r for r in rows if r['track'] == 'boundary' and r['case_id'] == case_id
                          and r['rep'] == rep and r['arm'] == 'ack5')
                other = next(r for r in rows if r['track'] == 'boundary' and r['case_id'] == case_id
                             and r['rep'] == rep and r['arm'] == comparator)
                delta_ms = (a5['latency_s'] - other['latency_s']) * 1000
                matrix[i, rep] = delta_ms
                pair_rows.append({'comparison': name, 'case_id': case_id, 'rep': rep,
                                  'ack5_latency_ms': a5['latency_s'] * 1000,
                                  'comparator_latency_ms': other['latency_s'] * 1000,
                                  'delta_ms': delta_ms})
        matrices[name] = matrix
    with (OUT / 'paired_latency_deltas.csv').open('x', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=list(pair_rows[0]))
        writer.writeheader()
        writer.writerows(pair_rows)

    rng = np.random.default_rng(SEED)
    arrays = {}
    comparisons = {}
    for name, matrix in matrices.items():
        block_indices = rng.integers(0, 12, size=(BOOTSTRAP, 12))
        fixed = np.array([matrix[:, idx].mean() for idx in block_indices], dtype=float)
        case_indices = rng.integers(0, 35, size=(BOOTSTRAP, 35))
        clustered = np.array([matrix[idx, :].mean() for idx in case_indices], dtype=float)
        arrays[name + '__fixed_case_block'] = fixed
        arrays[name + '__case_cluster_sensitivity'] = clustered
        flat = matrix.ravel()
        case_means = matrix.mean(axis=1)
        comparisons[name] = {
            'paired_cells': int(flat.size), 'cases': 35, 'repetitions_per_case': 12,
            'mean_delta_ms': float(flat.mean()), 'median_delta_ms': float(np.median(flat)),
            'case_mean_positive': int((case_means > 0).sum()),
            'case_mean_negative': int((case_means < 0).sum()),
            'case_mean_zero': int((case_means == 0).sum()),
            'fixed_case_block_bootstrap_mean_ci95': [float(x) for x in np.percentile(fixed, [2.5, 97.5])],
            'case_cluster_sensitivity_mean_ci95': [float(x) for x in np.percentile(clustered, [2.5, 97.5])],
        }
    np.savez_compressed(OUT / 'bootstrap_replicates.npz', **arrays)

    scenario_counts = {}
    for arm in ('ack3', 'ack4', 'ack5'):
        selected = [r for r in scenario_rows if r['track'] == 'boundary' and r['arm'] == arm]
        scenario_counts[arm] = {
            'semantic_nonparse_denial_scenarios': sum(r['expected'] == 'deny' and r['family'] != 'parse_failure' for r in selected),
            'correctly_denied_scenarios': sum(r['correct_nonparse_denial'] for r in selected),
            'admit_scenarios': sum(r['expected'] == 'admit' for r in selected),
            'correctly_admitted_scenarios': sum(r['correct_admit'] for r in selected),
            'unknown_scenarios': sum(r['unknown'] for r in selected),
            'parse_closed_scenarios': sum(r['parse_closed'] for r in selected),
        }
    frozen = [r for r in scenario_rows if r['track'] == 'frozen_compat']
    scenario_counts['ack5_frozen_compat'] = {
        'cases': len(frozen), 'correctly_denied_scenarios': sum(r['correct_nonparse_denial'] for r in frozen),
        'correctly_admitted_scenarios': sum(r['correct_admit'] for r in frozen),
        'parse_closed_scenarios': sum(r['parse_closed'] for r in frozen),
        'missed_refusal_scenarios': sum(r['missed_refusals'] > 0 for r in frozen),
        'false_refusal_scenarios': sum(r['false_refusals'] > 0 for r in frozen),
    }
    paired_discordance = {}
    for comparator in ('ack3', 'ack4'):
        name = 'ack5-vs-' + comparator
        deny = admit = reverse_deny = reverse_admit = 0
        for case_id in cases:
            a5 = next(r for r in scenario_rows if r['case_id'] == case_id and r['arm'] == 'ack5')
            other = next(r for r in scenario_rows if r['case_id'] == case_id and r['arm'] == comparator)
            if a5['expected'] == 'deny' and a5['family'] != 'parse_failure':
                deny += int(a5['correct_nonparse_denial'] and not other['correct_nonparse_denial'])
                reverse_deny += int(other['correct_nonparse_denial'] and not a5['correct_nonparse_denial'])
            if a5['expected'] == 'admit':
                admit += int(a5['correct_admit'] and not other['correct_admit'])
                reverse_admit += int(other['correct_admit'] and not a5['correct_admit'])
        paired_discordance[name] = {
            'denial_scenarios_repaired': deny, 'denial_regressions': reverse_deny,
            'admit_scenarios_repaired': admit, 'admit_regressions': reverse_admit,
        }
    summary = {
        'schema': 'ack5-formal-scenario-statistics-v1', 'generated_at': now(), 'seed': SEED,
        'bootstrap_replicates': BOOTSTRAP, 'new_gated_writes': 0,
        'source_raw_sha256': raw_sha, 'source_preregistration_sha256': sha(FORMAL / 'PREREGISTRATION.json'),
        'source_formal_summary_sha256': sha(FORMAL / 'summary.json'),
        'source_formal_audit_sha256': sha(FORMAL / 'audit.json'),
        'analysis_script_sha256': sha(Path(__file__)),
        'scenario_rows': len(scenario_rows), 'paired_latency_rows': len(pair_rows),
        'scenario_counts': scenario_counts, 'paired_discordance': paired_discordance,
        'latency_comparisons': comparisons,
        'statistical_scope': 'finite controlled-scenario accounting and deterministic repeated-block timing uncertainty; not independent tasks, population estimates, population McNemar tests or agent outcomes',
        'evidence_tier': 'retrospective algorithmic analysis of formal real-write raw; no new mechanism writes, surrogate runs or real-Agent evidence',
        'ack5_promoted': False, 'real_agent_results': None,
    }
    (OUT / 'ANALYSIS_PLAN.json').write_text(json.dumps({
        'schema': 'ack5-formal-statistics-plan-v1', 'created_at': now(), 'seed': SEED,
        'bootstrap_replicates': BOOTSTRAP, 'comparisons': ['ack5-vs-ack3', 'ack5-vs-ack4'],
        'source_raw_sha256': raw_sha, 'source_preregistration_sha256': sha(FORMAL / 'PREREGISTRATION.json'),
        'new_gated_writes': 0, 'analysis_script_sha256': sha(Path(__file__)),
        'statistical_scope': summary['statistical_scope'], 'real_agent_results': None,
    }, ensure_ascii=False, indent=2) + '\n')
    summary['analysis_plan_sha256'] = sha(OUT / 'ANALYSIS_PLAN.json')
    summary['bootstrap_npz_sha256'] = sha(OUT / 'bootstrap_replicates.npz')
    (OUT / 'analysis_summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
