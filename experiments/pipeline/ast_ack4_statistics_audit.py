#!/usr/bin/env python3
"""Independent reread and recomputation audit for ACK4 retrospective statistics."""
from __future__ import annotations
import csv
from datetime import datetime, timezone, timedelta
import hashlib
import json
from pathlib import Path
import numpy as np

PROJECT = Path(__file__).resolve().parents[2]
FORMAL = PROJECT / 'experiments/results/ast_indirect_return_ack4'
OUT = PROJECT / 'experiments/results/ast_indirect_return_ack4_statistics'
ARMS = ['stable', 'ack1', 'ack2', 'ack3', 'ack4']
COMPARATORS = ['stable', 'ack1', 'ack2', 'ack3']


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    checks = []
    def check(name, passed, detail=None):
        checks.append({'name': name, 'passed': bool(passed), 'detail': detail})

    plan = json.loads((OUT / 'ANALYSIS_PLAN.json').read_text(encoding='utf-8'))
    summary = json.loads((OUT / 'analysis_summary.json').read_text(encoding='utf-8'))
    formal_summary = json.loads((FORMAL / 'summary.json').read_text(encoding='utf-8'))
    formal_audit = json.loads((FORMAL / 'audit.json').read_text(encoding='utf-8'))
    anchor_paths = {
        'raw': FORMAL / 'runs.jsonl', 'formal_summary': FORMAL / 'summary.json',
        'formal_audit': FORMAL / 'audit.json', 'plan': OUT / 'ANALYSIS_PLAN.json',
        'analysis_script': PROJECT / 'experiments/pipeline/ast_ack4_statistics.py',
        'stable_diff': PROJECT / 'experiments/cfs/symbol/symbol_diff.py',
        'ack1_diff': PROJECT / 'experiments/cfs/symbol/symbol_diff_ack1.py',
        'ack2_diff': PROJECT / 'experiments/cfs/symbol/symbol_diff_ack2.py',
        'ack3_diff': PROJECT / 'experiments/cfs/symbol/symbol_diff_ack3.py',
        'ack4_diff': PROJECT / 'experiments/cfs/symbol/symbol_diff_ack4.py',
        'paper_pdf': PROJECT / 'paper/main.pdf', 'paper_tex': PROJECT / 'paper/main.tex',
    }
    before = {k: sha(p) for k, p in anchor_paths.items()}
    check('frozen-source-hashes', before['raw'] == plan['source_raw_sha256'] == '4551b291d26e04a94bcb24ebfc21667dc73928e3c21aac9abeb8a41068d658cd' and before['formal_summary'] == plan['source_summary_sha256'] and before['formal_audit'] == plan['source_audit_sha256'])
    check('analysis-plan-and-script-binding', summary['analysis_plan_sha256'] == before['plan'] and summary['analysis_script_sha256'] == before['analysis_script'])
    check('analysis-seed-and-replicates', plan['seed'] == summary['seed'] == 2026120924 and plan['bootstrap_replicates'] == summary['bootstrap_replicates'] == 10000)
    check('formal-independent-audit-anchor', formal_audit['status'] == 'passed' and formal_audit['checks_passed'] == formal_audit['checks_total'] == 2737 and formal_audit['fresh_differential_passed'] == 225)

    rows = [json.loads(x) for x in (FORMAL / 'runs.jsonl').read_text(encoding='utf-8').splitlines() if x]
    cells = {(r['case'], r['rep'], r['arm']): r for r in rows}
    cases = list(dict.fromkeys(r['case'] for r in rows))
    check('raw-shape-and-unique-cells', len(rows) == len(cells) == 2700 and len(cases) == 45 and len({r['run_id'] for r in rows}) == 2700)
    family = {c: next(r['family'] for r in rows if r['case'] == c) for c in cases}
    expected = {c: next(r['expected'] for r in rows if r['case'] == c) for c in cases}
    check('scenario-composition', sum(expected[c] == 'deny' and family[c] != 'parse_failure' for c in cases) == 30 and sum(expected[c] == 'admit' for c in cases) == 14 and sum(family[c] == 'parse_failure' for c in cases) == 1)
    deterministic = True
    for c in cases:
        for arm in ARMS:
            group = [cells[(c, rep, arm)] for rep in range(12)]
            deterministic &= len({(r['missed_refusal'], r['false_refusal'], r['unexpected_final'], r['direct_decision'], r['observed_decision'], r['final_matches_ideal']) for r in group}) == 1
            deterministic &= all(not r['direct_gate_mismatch'] and r['release_error'] is None and not r['unexpected_final'] for r in group)
    check('twelve-repetition-determinism-and-gate-consistency', deterministic)

    recomputed_counts = {}
    for arm in ARMS:
        selected = [cells[(c, 0, arm)] for c in cases]
        denial = [r for r in selected if r['expected'] == 'deny' and r['family'] != 'parse_failure']
        admits = [r for r in selected if r['expected'] == 'admit']
        parse = [r for r in selected if r['family'] == 'parse_failure']
        recomputed_counts[arm] = {
            'semantic_denial_scenarios': len(denial),
            'correctly_denied_scenarios': sum(not r['missed_refusal'] for r in denial),
            'missed_refusal_scenarios': sum(r['missed_refusal'] for r in denial),
            'compatible_or_unleased_admit_scenarios': len(admits),
            'correctly_admitted_scenarios': sum(not r['false_refusal'] for r in admits),
            'false_refusal_scenarios': sum(r['false_refusal'] for r in admits),
            'parse_failure_closed_scenarios': sum(r['direct_returncode'] == 2 and r['write_returncode'] == 1 and r['observed_decision'] == 'deny' and r['final_matches_ideal'] for r in parse),
        }
    check('scenario-count-recomputation', summary['scenario_counts'] == recomputed_counts, recomputed_counts)
    check('write-count-scenario-count-consistency', all(recomputed_counts[a]['missed_refusal_scenarios'] * 12 == formal_summary['counts'][a]['missed_refusals'] and recomputed_counts[a]['false_refusal_scenarios'] * 12 == formal_summary['counts'][a]['false_refusals'] for a in ARMS))
    expected_discordance = {'stable': 29, 'ack1': 28, 'ack2': 27, 'ack3': 26}
    for arm in COMPARATORS:
        d = summary['paired_discordance'][f'ack4-vs-{arm}']
        check(f'denial-discordance-{arm}', d['semantic_denial_discordant_scenarios'] == expected_discordance[arm] and d['ack4_resolves_comparator_misses'] == expected_discordance[arm] and d['ack4_introduces_misses'] == 0)
        expected_admit = 1 if arm == 'ack3' else 0
        check(f'admit-discordance-{arm}', d['admit_discordant_scenarios'] == expected_admit and d['ack4_resolves_comparator_false_refusals'] == expected_admit and d['ack4_introduces_false_refusals'] == 0)

    with (OUT / 'scenario_outcomes.csv').open(encoding='utf-8', newline='') as f:
        outcome_csv = list(csv.DictReader(f))
    check('scenario-csv-shape-and-values', len(outcome_csv) == 225 and all(int(r['repetitions']) == 12 for r in outcome_csv) and sum(int(r['missed_refusal_all_12']) for r in outcome_csv if r['arm'] == 'ack4') == 0 and sum(int(r['false_refusal_all_12']) for r in outcome_csv if r['arm'] == 'ack3') == 1)
    with (OUT / 'paired_latency_deltas.csv').open(encoding='utf-8', newline='') as f:
        paired_csv = list(csv.DictReader(f))
    check('paired-latency-csv-shape', len(paired_csv) == 2160 and all(abs((float(r['ack4_latency_ms']) - float(r['comparator_latency_ms'])) - float(r['delta_ms'])) < 1e-9 for r in paired_csv))

    rng = np.random.default_rng(plan['seed'])
    B = plan['bootstrap_replicates']
    block_indices = rng.integers(0, 12, size=(B, 45, 12), dtype=np.int16)
    case_indices = rng.integers(0, 45, size=(B, 45), dtype=np.int16)
    npz = np.load(OUT / 'bootstrap_replicates.npz')
    check('bootstrap-archive-metadata', list(npz['comparisons']) == [f'ack4-minus-{a}' for a in COMPARATORS] and npz['fixed_case_block'].shape == (4, B) and npz['case_cluster_sensitivity'].shape == (4, B) and int(npz['seed']) == plan['seed'] and int(npz['replicates']) == B)
    for ai, arm in enumerate(COMPARATORS):
        matrix = np.empty((45, 12), dtype=np.float64)
        for ci, c in enumerate(cases):
            for rep in range(12):
                other = cells[(c, rep, arm)]
                ack4 = cells[(c, rep, 'ack4')]
                if other['pair_index'] != ack4['pair_index']:
                    raise AssertionError('pair index mismatch')
                matrix[ci, rep] = (ack4['latency_s'] - other['latency_s']) * 1000.0
        case_means = matrix.mean(axis=1)
        fixed = matrix[np.arange(45)[None, :, None], block_indices].mean(axis=(1, 2))
        cluster = case_means[case_indices].mean(axis=1)
        check(f'bootstrap-fixed-recompute-{arm}', np.array_equal(fixed, npz['fixed_case_block'][ai]))
        check(f'bootstrap-cluster-recompute-{arm}', np.array_equal(cluster, npz['case_cluster_sensitivity'][ai]))
        d = summary['latency_comparisons'][f'ack4-minus-{arm}']
        flat = matrix.ravel()
        desc_ok = (d['mean_delta_ms'] == float(flat.mean()) and d['median_delta_ms'] == float(np.median(flat)) and
                   d['std_delta_ms_sample'] == float(flat.std(ddof=1)) and d['positive_delta_cells'] == int((flat > 0).sum()) and
                   d['negative_delta_cells'] == int((flat < 0).sum()) and d['case_mean_positive'] == int((case_means > 0).sum()))
        check(f'latency-descriptives-recompute-{arm}', desc_ok)
        interval_ok = d['fixed_case_block_bootstrap_mean_ci95'] == [float(x) for x in np.percentile(fixed, [2.5, 97.5])] and d['case_cluster_sensitivity_mean_ci95'] == [float(x) for x in np.percentile(cluster, [2.5, 97.5])]
        check(f'interval-recompute-{arm}', interval_ok)
    medians = {a: float(np.median([r['latency_s'] * 1000 for r in rows if r['arm'] == a])) for a in ARMS}
    check('formal-median-latency-recheck', all(abs(medians[a] - formal_summary['latency_ms_median'][a]) < 1e-9 and summary['latency_ms_median_recheck'][a] == medians[a] for a in ARMS))
    check('no-new-writes-or-agent-claims', summary['new_gated_writes'] == 0 and summary['real_agent_results'] is None and plan['new_gated_writes'] == 0 and plan['real_agent_results'] is None)
    check('candidates-not-promoted', all(summary[k] is False for k in ('ack1_promoted', 'ack2_promoted', 'ack3_promoted', 'ack4_promoted')))
    report_text = (OUT / 'analysis_report.md').read_text(encoding='utf-8')
    check('statistical-boundary-text', '不是独立任务' in report_text and '不对漏拒／误拒比例做总体显著性推断' in report_text and '都不是外部总体显著性声明' in report_text)
    after = {k: sha(p) for k, p in anchor_paths.items()}
    check('anchors-unchanged-during-audit', after == before)

    result = {
        'schema': 'ack4-retrospective-statistics-independent-audit-v1',
        'generated_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
        'status': 'passed' if all(c['passed'] for c in checks) else 'failed',
        'checks_passed': sum(c['passed'] for c in checks), 'checks_total': len(checks),
        'checks': checks, 'anchor_hashes': after,
        'output_hashes': {p.name: sha(p) for p in sorted(OUT.iterdir()) if p.is_file() and p.name not in ('audit.json',)},
        'audit_script_sha256': sha(Path(__file__)),
        'new_gated_writes': 0, 'real_agent_results': None,
        'evidence': 'independent recomputation from frozen raw and exact bootstrap replication; no new gated writes; not real-agent evidence',
    }
    (OUT / 'audit.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': result['status'], 'checks_passed': result['checks_passed'], 'checks_total': result['checks_total'], 'failed': [c for c in checks if not c['passed']], 'real_agent_results': None}, ensure_ascii=False, indent=2))
    if result['status'] != 'passed':
        raise SystemExit(1)


if __name__ == '__main__':
    main()
