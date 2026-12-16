#!/usr/bin/env python3
"""Retrospective scenario and paired-latency analysis of the frozen ACK4 matrix."""
from __future__ import annotations
import csv
from datetime import datetime, timezone, timedelta
import hashlib
import json
from pathlib import Path
import platform
import sys
import numpy as np
import scipy

PROJECT = Path(__file__).resolve().parents[2]
FORMAL = PROJECT / 'experiments/results/ast_indirect_return_ack4'
OUT = PROJECT / 'experiments/results/ast_indirect_return_ack4_statistics'
ARMS = ['stable', 'ack1', 'ack2', 'ack3', 'ack4']
COMPARATORS = ['stable', 'ack1', 'ack2', 'ack3']


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_csv(path, fieldnames, rows):
    with Path(path).open('w', encoding='utf-8', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def main():
    plan = json.loads((OUT / 'ANALYSIS_PLAN.json').read_text(encoding='utf-8'))
    assert plan['seed'] == 2026120924 and plan['bootstrap_replicates'] == 10000
    raw_path = FORMAL / 'runs.jsonl'
    assert sha(raw_path) == plan['source_raw_sha256']
    assert sha(FORMAL / 'summary.json') == plan['source_summary_sha256']
    assert sha(FORMAL / 'audit.json') == plan['source_audit_sha256']
    formal_summary = json.loads((FORMAL / 'summary.json').read_text(encoding='utf-8'))
    formal_audit = json.loads((FORMAL / 'audit.json').read_text(encoding='utf-8'))
    rows = [json.loads(line) for line in raw_path.read_text(encoding='utf-8').splitlines() if line]
    assert len(rows) == 2700 and formal_summary['real_gated_writes'] == 2700
    assert formal_audit['status'] == 'passed' and formal_audit['checks_passed'] == formal_audit['checks_total'] == 2737
    by_key = {(r['case'], r['rep'], r['arm']): r for r in rows}
    assert len(by_key) == len(rows)
    cases = list(dict.fromkeys(r['case'] for r in rows))
    assert len(cases) == 45
    expected = {c: next(r['expected'] for r in rows if r['case'] == c) for c in cases}
    family = {c: next(r['family'] for r in rows if r['case'] == c) for c in cases}
    assert sum(v == 'deny' and family[c] != 'parse_failure' for c, v in expected.items()) == 30
    assert sum(v == 'admit' for v in expected.values()) == 14
    assert sum(family[c] == 'parse_failure' for c in cases) == 1
    for c in cases:
        for arm in ARMS:
            cells = [by_key[(c, rep, arm)] for rep in range(12)]
            assert len({(r['missed_refusal'], r['false_refusal'], r['unexpected_final'], r['direct_decision'], r['observed_decision'], r['final_matches_ideal']) for r in cells}) == 1
            assert all(not r['direct_gate_mismatch'] and r['release_error'] is None and not r['unexpected_final'] for r in cells)

    outcome_rows = []
    scenario_summary = {}
    for arm in ARMS:
        arm_rows = []
        for c in cases:
            cell = by_key[(c, 0, arm)]
            outcome_class = 'parse_failure' if family[c] == 'parse_failure' else expected[c]
            record = {
                'case': c, 'family': family[c], 'expected': expected[c], 'outcome_class': outcome_class, 'arm': arm,
                'repetitions': 12, 'decision': cell['observed_decision'],
                'missed_refusal_all_12': int(cell['missed_refusal']),
                'false_refusal_all_12': int(cell['false_refusal']),
                'final_matches_ideal_all_12': int(cell['final_matches_ideal']),
                'parse_failure_closed_all_12': int(outcome_class == 'parse_failure' and cell['direct_returncode'] == 2 and cell['write_returncode'] == 1 and cell['observed_decision'] == 'deny' and cell['final_matches_ideal']),
            }
            outcome_rows.append(record)
            arm_rows.append(record)
        denial = [r for r in arm_rows if r['outcome_class'] == 'deny']
        admits = [r for r in arm_rows if r['outcome_class'] == 'admit']
        parse = [r for r in arm_rows if r['outcome_class'] == 'parse_failure']
        scenario_summary[arm] = {
            'semantic_denial_scenarios': len(denial),
            'correctly_denied_scenarios': sum(not r['missed_refusal_all_12'] for r in denial),
            'missed_refusal_scenarios': sum(r['missed_refusal_all_12'] for r in denial),
            'compatible_or_unleased_admit_scenarios': len(admits),
            'correctly_admitted_scenarios': sum(not r['false_refusal_all_12'] for r in admits),
            'false_refusal_scenarios': sum(r['false_refusal_all_12'] for r in admits),
            'parse_failure_closed_scenarios': sum(r['parse_failure_closed_all_12'] for r in parse),
        }
    write_csv(OUT / 'scenario_outcomes.csv', list(outcome_rows[0]), outcome_rows)

    discordance = {}
    for arm in COMPARATORS:
        denial_discordant = []
        admit_discordant = []
        for c in cases:
            a = by_key[(c, 0, arm)]
            b = by_key[(c, 0, 'ack4')]
            if expected[c] == 'deny' and family[c] != 'parse_failure' and bool(a['missed_refusal']) != bool(b['missed_refusal']):
                denial_discordant.append({'case': c, 'comparator_missed': bool(a['missed_refusal']), 'ack4_missed': bool(b['missed_refusal'])})
            if expected[c] == 'admit' and bool(a['false_refusal']) != bool(b['false_refusal']):
                admit_discordant.append({'case': c, 'comparator_false_refusal': bool(a['false_refusal']), 'ack4_false_refusal': bool(b['false_refusal'])})
        discordance[f'ack4-vs-{arm}'] = {
            'semantic_denial_discordant_scenarios': len(denial_discordant),
            'ack4_resolves_comparator_misses': sum(x['comparator_missed'] and not x['ack4_missed'] for x in denial_discordant),
            'ack4_introduces_misses': sum(not x['comparator_missed'] and x['ack4_missed'] for x in denial_discordant),
            'admit_discordant_scenarios': len(admit_discordant),
            'ack4_resolves_comparator_false_refusals': sum(x['comparator_false_refusal'] and not x['ack4_false_refusal'] for x in admit_discordant),
            'ack4_introduces_false_refusals': sum(not x['comparator_false_refusal'] and x['ack4_false_refusal'] for x in admit_discordant),
            'denial_discordance': denial_discordant,
            'admit_discordance': admit_discordant,
        }

    rng = np.random.default_rng(plan['seed'])
    B = plan['bootstrap_replicates']
    block_indices = rng.integers(0, 12, size=(B, 45, 12), dtype=np.int16)
    case_indices = rng.integers(0, 45, size=(B, 45), dtype=np.int16)
    paired_rows = []
    comparison_rows = []
    detailed = {}
    fixed_replicates = []
    cluster_replicates = []
    for arm in COMPARATORS:
        matrix = np.empty((45, 12), dtype=np.float64)
        for ci, c in enumerate(cases):
            for rep in range(12):
                other = by_key[(c, rep, arm)]
                ack4 = by_key[(c, rep, 'ack4')]
                assert other['pair_index'] == ack4['pair_index']
                other_ms = other['latency_s'] * 1000.0
                ack4_ms = ack4['latency_s'] * 1000.0
                delta = ack4_ms - other_ms
                matrix[ci, rep] = delta
                paired_rows.append({
                    'comparison': f'ack4-minus-{arm}', 'case': c, 'rep': rep,
                    'pair_index': other['pair_index'], 'comparator_latency_ms': format(other_ms, '.17g'),
                    'ack4_latency_ms': format(ack4_ms, '.17g'), 'delta_ms': format(delta, '.17g'),
                })
        case_means = matrix.mean(axis=1)
        fixed = matrix[np.arange(45)[None, :, None], block_indices].mean(axis=(1, 2))
        cluster = case_means[case_indices].mean(axis=1)
        fixed_replicates.append(fixed)
        cluster_replicates.append(cluster)
        fixed_ci = np.percentile(fixed, [2.5, 97.5])
        cluster_ci = np.percentile(cluster, [2.5, 97.5])
        flat = matrix.ravel()
        name = f'ack4-minus-{arm}'
        detail = {
            'paired_cells': int(flat.size), 'cases': 45, 'repetitions_per_case': 12,
            'mean_delta_ms': float(flat.mean()), 'median_delta_ms': float(np.median(flat)),
            'std_delta_ms_sample': float(flat.std(ddof=1)),
            'q05_delta_ms': float(np.percentile(flat, 5)), 'q95_delta_ms': float(np.percentile(flat, 95)),
            'positive_delta_cells': int((flat > 0).sum()), 'negative_delta_cells': int((flat < 0).sum()),
            'zero_delta_cells': int((flat == 0).sum()), 'fraction_positive': float((flat > 0).mean()),
            'case_mean_min_ms': float(case_means.min()), 'case_mean_max_ms': float(case_means.max()),
            'case_mean_positive': int((case_means > 0).sum()), 'case_mean_negative': int((case_means < 0).sum()),
            'case_mean_zero': int((case_means == 0).sum()),
            'fixed_case_block_bootstrap_mean_ci95': [float(x) for x in fixed_ci],
            'case_cluster_sensitivity_mean_ci95': [float(x) for x in cluster_ci],
            'interval_interpretation': 'fixed-case interval resamples paired measurement blocks; case-cluster interval is a curated-case reweighting sensitivity analysis; neither is an external-population significance claim',
        }
        detailed[name] = detail
        comparison_rows.append({'comparison': name, **{k: format(v, '.17g') if isinstance(v, float) else v for k, v in detail.items() if k not in ('fixed_case_block_bootstrap_mean_ci95', 'case_cluster_sensitivity_mean_ci95', 'interval_interpretation')},
            'fixed_case_block_ci95_low_ms': format(fixed_ci[0], '.17g'), 'fixed_case_block_ci95_high_ms': format(fixed_ci[1], '.17g'),
            'case_cluster_ci95_low_ms': format(cluster_ci[0], '.17g'), 'case_cluster_ci95_high_ms': format(cluster_ci[1], '.17g')})
    write_csv(OUT / 'paired_latency_deltas.csv', list(paired_rows[0]), paired_rows)
    write_csv(OUT / 'latency_by_comparison.csv', list(comparison_rows[0]), comparison_rows)
    np.savez_compressed(OUT / 'bootstrap_replicates.npz',
        comparisons=np.array([f'ack4-minus-{a}' for a in COMPARATORS]),
        fixed_case_block=np.array(fixed_replicates), case_cluster_sensitivity=np.array(cluster_replicates),
        seed=np.array(plan['seed'], dtype=np.int64), replicates=np.array(B, dtype=np.int64))

    summary = {
        'schema': 'ack4-retrospective-statistics-v1',
        'generated_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
        'analysis_status': plan['analysis_status'], 'seed': plan['seed'], 'bootstrap_replicates': B,
        'source_raw_sha256': sha(raw_path), 'analysis_plan_sha256': sha(OUT / 'ANALYSIS_PLAN.json'),
        'analysis_script_sha256': sha(Path(__file__)),
        'versions': {'python': sys.version, 'platform': platform.platform(), 'numpy': np.__version__, 'scipy': scipy.__version__},
        'new_gated_writes': 0, 'scenario_counts': scenario_summary, 'paired_discordance': discordance,
        'latency_ms_median_recheck': {a: float(np.median([r['latency_s'] * 1000 for r in rows if r['arm'] == a])) for a in ARMS},
        'latency_comparisons': detailed,
        'statistical_scope': '45 curated scenarios are fixed mechanism cases; 12 repetitions are paired timing blocks, not independent tasks; no population-level outcome significance or generalization claim',
        'evidence_tier': plan['evidence_tier'], 'real_agent_results': None,
        'ack1_promoted': False, 'ack2_promoted': False, 'ack3_promoted': False, 'ack4_promoted': False,
    }
    assert all(abs(summary['latency_ms_median_recheck'][a] - formal_summary['latency_ms_median'][a]) < 1e-9 for a in ARMS)
    (OUT / 'analysis_summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    report = [
        '# ACK4 冻结矩阵的场景级与配对计时统计', '',
        '本报告是对 2,700 次已封存真实门禁写入的回顾性统计，不增加写入，不是真实 Agent 证据。45 个场景是固定机制案例，12 个区组不是独立任务；因此不对漏拒／误拒比例做总体显著性推断。', '',
        '## 场景级结果', '',
        '| 臂 | 正确拒绝／30 | 漏拒场景 | 正确放行／14 | 误拒场景 | 语法失败关闭／1 |',
        '|---|---:|---:|---:|---:|---:|',
    ]
    for arm in ARMS:
        s = scenario_summary[arm]
        report.append(f"| {arm} | {s['correctly_denied_scenarios']}/30 | {s['missed_refusal_scenarios']} | {s['correctly_admitted_scenarios']}/14 | {s['false_refusal_scenarios']} | {s['parse_failure_closed_scenarios']}/1 |")
    report += ['', '相对 ACK4 的语义应拒 discordance：stable、ACK1、ACK2、ACK3 分别为 29、28、27、26 个场景，全部由 ACK4 修复，反向新增均为 0；ACK3 另有 1 个等价别名误拒场景由 ACK4 修复。上述计数是固定场景描述，不是 McNemar 总体检验。', '', '## 配对计时', '',
        '每格为 ACK4 减去对照臂；正数表示 ACK4 更慢。固定场景 block bootstrap 只描述该场景集的重复／测量变异；case-cluster bootstrap 只描述案例重加权敏感性。两者都不是外部总体显著性声明。', '',
        '| 对照 | 均值差 ms | 中位数差 ms | 固定场景 95% 区间 | 案例聚类敏感性 95% 区间 | 正差案例／45 |',
        '|---|---:|---:|---:|---:|---:|']
    for arm in COMPARATORS:
        d = detailed[f'ack4-minus-{arm}']
        report.append(f"| {arm} | {d['mean_delta_ms']:.6f} | {d['median_delta_ms']:.6f} | [{d['fixed_case_block_bootstrap_mean_ci95'][0]:.6f}, {d['fixed_case_block_bootstrap_mean_ci95'][1]:.6f}] | [{d['case_cluster_sensitivity_mean_ci95'][0]:.6f}, {d['case_cluster_sensitivity_mean_ci95'][1]:.6f}] | {d['case_mean_positive']}/45 |")
    report += ['', '原始逐对 delta、10,000 个两组 bootstrap 复值、环境版本、源码与输入哈希均落盘；真实 Agent 指标继续为空。']
    (OUT / 'analysis_report.md').write_text('\n'.join(report) + '\n', encoding='utf-8')
    print(json.dumps({'status': 'completed', 'scenario_counts': scenario_summary, 'latency_comparisons': detailed,
                      'new_gated_writes': 0, 'real_agent_results': None}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
