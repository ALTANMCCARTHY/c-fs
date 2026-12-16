#!/usr/bin/env python3
"""Independent recomputation of ACK5 scenario/timing analysis; zero writes."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import csv
import hashlib
import json
from pathlib import Path

import numpy as np

ROOT = Path('/home/user/Doubao/chats/38458499645828354')
FORMAL = ROOT / 'experiments/results/ast_ack5_formal/attempt01'
OUT = ROOT / 'experiments/results/ast_ack5_formal_statistics'
RUNNER = ROOT / 'experiments/pipeline/ast_ack5_formal_statistics.py'


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_csv(path: Path) -> list[dict]:
    with path.open(newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def main() -> int:
    plan = json.loads((OUT / 'ANALYSIS_PLAN.json').read_text())
    summary = json.loads((OUT / 'analysis_summary.json').read_text())
    rows = [json.loads(x) for x in (FORMAL / 'runs.jsonl').read_text().splitlines() if x]
    scenarios = load_csv(OUT / 'scenario_outcomes.csv')
    pairs = load_csv(OUT / 'paired_latency_deltas.csv')
    arrays = np.load(OUT / 'bootstrap_replicates.npz')
    checks = []

    def check(name: str, passed: bool, **detail) -> None:
        checks.append({'name': name, 'passed': bool(passed), **detail})

    raw_sha = sha(FORMAL / 'runs.jsonl')
    check('source-binding', plan['source_raw_sha256'] == summary['source_raw_sha256'] == raw_sha
          and plan['source_preregistration_sha256'] == summary['source_preregistration_sha256'] == sha(FORMAL / 'PREREGISTRATION.json')
          and summary['source_formal_summary_sha256'] == sha(FORMAL / 'summary.json')
          and summary['source_formal_audit_sha256'] == sha(FORMAL / 'audit.json'))
    check('design-and-no-new-writes', plan['seed'] == summary['seed'] == 2026120928
          and plan['bootstrap_replicates'] == summary['bootstrap_replicates'] == 10000
          and plan['new_gated_writes'] == summary['new_gated_writes'] == 0)
    check('script-hashes', plan['analysis_script_sha256'] == summary['analysis_script_sha256'] == sha(RUNNER)
          and summary['analysis_plan_sha256'] == sha(OUT / 'ANALYSIS_PLAN.json')
          and summary['bootstrap_npz_sha256'] == sha(OUT / 'bootstrap_replicates.npz'))
    check('scenario-shape', len(scenarios) == summary['scenario_rows'] == 150
          and sum(r['track'] == 'boundary' for r in scenarios) == 105
          and sum(r['track'] == 'frozen_compat' for r in scenarios) == 45)
    recomputed_scenarios = []
    for row in scenarios:
        selected = [r for r in rows if r['track'] == row['track'] and r['case_id'] == row['case_id'] and r['arm'] == row['arm']]
        expected = selected[0]['expected']
        family = selected[0]['family']
        values = {
            'writes': len(selected),
            'missed_refusals': sum(r['missed_refusal'] for r in selected),
            'false_refusals': sum(r['false_refusal'] for r in selected),
            'correct_nonparse_denial': int(expected == 'deny' and family != 'parse_failure' and all(not r['missed_refusal'] for r in selected)),
            'correct_admit': int(expected == 'admit' and all(not r['false_refusal'] for r in selected)),
            'unknown': int(expected == 'unknown'),
            'parse_closed': int(family == 'parse_failure' and all(r['direct_returncode'] == 2 and r['observed_decision'] == 'deny' for r in selected)),
        }
        recomputed_scenarios.append((row, selected, values))
        check('scenario:' + row['arm'] + ':' + row['case_id'], len(selected) == 12
              and all(int(row[k]) == v for k, v in values.items()), expected=values)
    expected_counts = {
        'ack3': (14, 1, 15, 12, 5, 1), 'ack4': (14, 6, 15, 10, 5, 1),
        'ack5': (14, 14, 15, 15, 5, 1),
    }
    for arm, values in expected_counts.items():
        selected = [r for r in scenarios if r['track'] == 'boundary' and r['arm'] == arm]
        actual = (
            sum(r['expected'] == 'deny' and r['family'] != 'parse_failure' for r in selected),
            sum(int(r['correct_nonparse_denial']) for r in selected),
            sum(r['expected'] == 'admit' for r in selected),
            sum(int(r['correct_admit']) for r in selected),
            sum(int(r['unknown']) for r in selected),
            sum(int(r['parse_closed']) for r in selected),
        )
        reported = summary['scenario_counts'][arm]
        check('scenario-counts:' + arm, actual == values
              and (reported['semantic_nonparse_denial_scenarios'], reported['correctly_denied_scenarios'],
                   reported['admit_scenarios'], reported['correctly_admitted_scenarios'],
                   reported['unknown_scenarios'], reported['parse_closed_scenarios']) == values,
              actual=actual)
    frozen = [r for r in scenarios if r['track'] == 'frozen_compat']
    frozen_reported = summary['scenario_counts']['ack5_frozen_compat']
    check('frozen-compatibility-counts', len(frozen) == 45
          and sum(int(r['correct_nonparse_denial']) for r in frozen) == 30
          and sum(int(r['correct_admit']) for r in frozen) == 14
          and sum(int(r['parse_closed']) for r in frozen) == 1
          and all(int(r['missed_refusals']) == int(r['false_refusals']) == 0 for r in frozen)
          and frozen_reported['correctly_denied_scenarios'] == 30
          and frozen_reported['correctly_admitted_scenarios'] == 14
          and frozen_reported['parse_closed_scenarios'] == 1)
    check('latency-shape', len(pairs) == summary['paired_latency_rows'] == 840
          and sum(r['comparison'] == 'ack5-vs-ack3' for r in pairs) == 420
          and sum(r['comparison'] == 'ack5-vs-ack4' for r in pairs) == 420)

    rng = np.random.default_rng(2026120928)
    for name, repairs in (('ack5-vs-ack3', (13, 3)), ('ack5-vs-ack4', (8, 5))):
        comparator = name.rsplit('-', 1)[-1]
        cases = sorted({r['case_id'] for r in pairs if r['comparison'] == name})
        matrix = np.zeros((35, 12))
        for i, case_id in enumerate(cases):
            for rep in range(12):
                cell = next(r for r in pairs if r['comparison'] == name and r['case_id'] == case_id and int(r['rep']) == rep)
                a5 = next(r for r in rows if r['track'] == 'boundary' and r['case_id'] == case_id and r['rep'] == rep and r['arm'] == 'ack5')
                other = next(r for r in rows if r['track'] == 'boundary' and r['case_id'] == case_id and r['rep'] == rep and r['arm'] == comparator)
                expected_delta = (a5['latency_s'] - other['latency_s']) * 1000
                matrix[i, rep] = expected_delta
                check('cell:' + name + ':' + case_id + ':' + str(rep),
                      abs(float(cell['delta_ms']) - expected_delta) < 1e-12
                      and abs(float(cell['ack5_latency_ms']) - a5['latency_s'] * 1000) < 1e-12
                      and abs(float(cell['comparator_latency_ms']) - other['latency_s'] * 1000) < 1e-12)
        block_indices = rng.integers(0, 12, size=(10000, 12))
        fixed = np.array([matrix[:, idx].mean() for idx in block_indices])
        case_indices = rng.integers(0, 35, size=(10000, 35))
        clustered = np.array([matrix[idx, :].mean() for idx in case_indices])
        fixed_key, cluster_key = name + '__fixed_case_block', name + '__case_cluster_sensitivity'
        check('bootstrap:' + name, fixed_key in arrays and cluster_key in arrays
              and np.array_equal(arrays[fixed_key], fixed) and np.array_equal(arrays[cluster_key], clustered))
        reported = summary['latency_comparisons'][name]
        case_means = matrix.mean(axis=1)
        check('point-estimates:' + name, reported['paired_cells'] == 420 and reported['cases'] == 35
              and reported['repetitions_per_case'] == 12
              and reported['mean_delta_ms'] == float(matrix.mean())
              and reported['median_delta_ms'] == float(np.median(matrix))
              and reported['case_mean_positive'] == int((case_means > 0).sum())
              and reported['case_mean_negative'] == int((case_means < 0).sum())
              and reported['case_mean_zero'] == int((case_means == 0).sum()))
        check('intervals:' + name, reported['fixed_case_block_bootstrap_mean_ci95'] == [float(x) for x in np.percentile(fixed, [2.5, 97.5])]
              and reported['case_cluster_sensitivity_mean_ci95'] == [float(x) for x in np.percentile(clustered, [2.5, 97.5])])
        discordance = summary['paired_discordance'][name]
        deny = admit = reverse_deny = reverse_admit = 0
        for case_id in cases:
            a5 = next(r for r in scenarios if r['case_id'] == case_id and r['arm'] == 'ack5')
            other = next(r for r in scenarios if r['case_id'] == case_id and r['arm'] == comparator)
            if a5['expected'] == 'deny' and a5['family'] != 'parse_failure':
                deny += int(int(a5['correct_nonparse_denial']) and not int(other['correct_nonparse_denial']))
                reverse_deny += int(int(other['correct_nonparse_denial']) and not int(a5['correct_nonparse_denial']))
            if a5['expected'] == 'admit':
                admit += int(int(a5['correct_admit']) and not int(other['correct_admit']))
                reverse_admit += int(int(other['correct_admit']) and not int(a5['correct_admit']))
        check('discordance:' + name, (deny, admit) == repairs
              and reverse_deny == reverse_admit == 0
              and discordance['denial_scenarios_repaired'] == deny
              and discordance['admit_scenarios_repaired'] == admit
              and discordance['denial_regressions'] == discordance['admit_regressions'] == 0)
    check('evidence-and-real-agent-null', 'not independent tasks' in summary['statistical_scope']
          and 'no new mechanism writes' in summary['evidence_tier']
          and summary['ack5_promoted'] is False and summary['real_agent_results'] is None
          and plan['real_agent_results'] is None)
    failed = [c['name'] for c in checks if not c['passed']]
    audit = {
        'schema': 'ack5-formal-statistics-independent-audit-v1',
        'generated_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
        'status': 'passed' if not failed else 'failed', 'checks_total': len(checks),
        'checks_passed': len(checks) - len(failed), 'failed': failed, 'checks': checks,
        'new_gated_writes': 0, 'source_raw_sha256': raw_sha,
        'analysis_plan_sha256': sha(OUT / 'ANALYSIS_PLAN.json'),
        'analysis_summary_sha256': sha(OUT / 'analysis_summary.json'),
        'bootstrap_npz_sha256': sha(OUT / 'bootstrap_replicates.npz'),
        'audit_script_sha256': sha(Path(__file__)), 'ack5_promoted': False, 'real_agent_results': None,
    }
    (OUT / 'audit.json').write_text(json.dumps(audit, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({k: v for k, v in audit.items() if k != 'checks'}, ensure_ascii=False, indent=2))
    return 0 if not failed else 1


if __name__ == '__main__':
    raise SystemExit(main())
