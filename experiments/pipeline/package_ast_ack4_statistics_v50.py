#!/usr/bin/env python3
"""Create and independently reread the ACK4 retrospective-statistics and v0.50 evidence snapshot."""
from __future__ import annotations
from datetime import datetime, timezone, timedelta
import hashlib
import json
from pathlib import Path
import zipfile

PROJECT = Path(__file__).resolve().parents[2]
FORMAL = PROJECT / 'experiments/results/ast_indirect_return_ack4'
STATISTICS = PROJECT / 'experiments/results/ast_indirect_return_ack4_statistics'
OUT = PROJECT / 'ACK4_STATISTICS_V50_20261209.zip'
REREAD = STATISTICS / 'ZIP_REREAD.json'
PREFIX = 'ACK4_STATISTICS_V50'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def tier(rel):
    if 'ast_indirect_return_dev' in rel:
        return 'development_mechanism'
    if '/ast_indirect_return_ack4/runs' in rel or rel.endswith('ast_indirect_return_ack4/runs.jsonl'):
        return 'formal_mechanism_measurement'
    if 'source_propagation' in rel:
        return 'isolated_default_source_propagation_not_promotion'
    if 'ast_indirect_return_ack4_statistics' in rel or 'ast_ack4_statistics' in rel:
        return 'retrospective_statistics_of_frozen_mechanism_not_new_writes'
    if 'compat' in rel or 'regression' in rel or 'scope_checks' in rel:
        return 'direct_compatibility_scope_or_regression'
    if rel.endswith('audit.json') or '/logs/' in rel or 'visual_review' in rel or 'geometry' in rel:
        return 'audit_or_build_evidence'
    if rel.startswith('paper/') or rel.startswith('论文'):
        return 'working_paper_not_submission_candidate'
    if rel.startswith('experiments/cfs') or rel.startswith('experiments/pipeline') or rel.startswith('experiments/tests'):
        return 'source_snapshot'
    return 'research_handoff'


def load(rel):
    return json.loads((PROJECT / rel).read_text(encoding='utf-8'))


def main():
    summary = load('experiments/results/ast_indirect_return_ack4/summary.json')
    audit = load('experiments/results/ast_indirect_return_ack4/audit.json')
    dev_audit = load('experiments/results/ast_indirect_return_dev_01/audit.json')
    compat = load('experiments/results/ast_indirect_return_ack4_compat.json')
    scope = load('experiments/results/ast_indirect_return_ack4_scope_checks.json')
    core = load('experiments/results/ast_indirect_return_ack4_core_regression.json')
    full4 = load('experiments/results/ast_indirect_return_ack4_full_regression.json')
    regression_audit = load('experiments/results/ast_indirect_return_ack4_regression_audit.json')
    prop3 = load('experiments/results/ast_source_propagation_ack3/PROPAGATION_REPORT.json')
    prop3_audit = load('experiments/results/ast_source_propagation_ack3/audit.json')
    prop4 = load('experiments/results/ast_source_propagation_ack4/PROPAGATION_REPORT.json')
    prop4_audit = load('experiments/results/ast_source_propagation_ack4/audit.json')
    paper_audit = load('paper/audit_v50.json')
    visual = load('paper/visual_review_v50.json')
    stats = load('experiments/results/ast_indirect_return_ack4_statistics/analysis_summary.json')
    stats_audit = load('experiments/results/ast_indirect_return_ack4_statistics/audit.json')
    expected = {'stable': 348, 'ack1': 336, 'ack2': 324, 'ack3': 312, 'ack4': 0}
    assert summary['real_gated_writes'] == 2700 and summary['seed'] == 2026120923
    assert {a: summary['counts'][a]['missed_refusals'] for a in expected} == expected
    assert all(summary['counts'][a]['writes'] == 540 and summary['counts'][a]['compatible_or_unleased_admit_cases'] == 168 for a in expected)
    assert summary['counts']['ack3']['false_refusals'] == 12
    assert all(summary['counts'][a]['false_refusals'] == 0 for a in ('stable', 'ack1', 'ack2', 'ack4'))
    assert audit['status'] == 'passed' and audit['checks_passed'] == audit['checks_total'] == 2737 and audit['fresh_differential_passed'] == 225
    assert dev_audit['status'] == 'passed'
    assert compat['compatibility_checks'] == compat['compatibility_passed'] == 72
    assert scope['matrix_direct_checks'] == scope['matrix_direct_passed'] == 225 and scope['boundary_observations_passed'] == 10
    assert core['tests_run'] == 11 and core['passed']
    assert full4['tests_run'] == 299 and full4['passed'] and regression_audit['checks_passed'] == regression_audit['checks_total'] == 15
    assert prop3['trees']['stable']['c_build_count'] == 0 and prop3['trees']['ack3']['c_build_count'] == 8
    assert prop3_audit['checks_passed'] == prop3_audit['checks_total'] == 39
    assert prop4['trees']['ack4']['c_build_count'] == 8 and prop4_audit['checks_passed'] == prop4_audit['checks_total'] == 35
    assert paper_audit['checks_passed'] == paper_audit['checks_total'] == 131 and paper_audit['checks_failed'] == 0
    assert visual['status'] == 'passed' and visual['checks_passed'] == visual['checks_total'] == 12
    assert stats['seed'] == 2026120924 and stats['bootstrap_replicates'] == 10000 and stats['new_gated_writes'] == 0
    assert stats['scenario_counts']['ack4']['correctly_denied_scenarios'] == 30 and stats['scenario_counts']['ack4']['correctly_admitted_scenarios'] == 14
    assert stats['paired_discordance']['ack4-vs-ack3']['ack4_resolves_comparator_misses'] == 26
    assert stats['latency_comparisons']['ack4-minus-ack3']['mean_delta_ms'] == 5.272260631466418
    assert stats['real_agent_results'] is None and stats['ack4_promoted'] is False
    assert stats_audit['status'] == 'passed' and stats_audit['checks_passed'] == stats_audit['checks_total'] == 41

    dirs = [
        'experiments/results/ast_indirect_return_ack4',
        'experiments/results/ast_indirect_return_dev_01',
        'experiments/results/ast_source_propagation_ack3',
        'experiments/results/ast_source_propagation_ack3_failed_01',
        'experiments/results/ast_source_propagation_ack4',
        'experiments/results/ast_indirect_return_ack4_statistics',
    ]
    files = [
        'experiments/pipeline/ast_indirect_return_semantics.py',
        'experiments/pipeline/ast_indirect_return_semantics_audit.py',
        'experiments/pipeline/ast_ack4_compat.py',
        'experiments/pipeline/ast_ack4_scope_checks.py',
        'experiments/pipeline/ast_ack4_core_regression.py',
        'experiments/pipeline/ast_ack4_full_regression.py',
        'experiments/pipeline/ast_ack4_regression_audit.py',
        'experiments/pipeline/ast_source_propagation.py',
        'experiments/pipeline/ast_source_propagation_audit.py',
        'experiments/pipeline/ast_source_propagation_ack4.py',
        'experiments/pipeline/ast_source_propagation_ack4_audit.py',
        'experiments/pipeline/package_ast_indirect_return_ack4.py',
        'experiments/pipeline/ast_ack4_statistics.py',
        'experiments/pipeline/ast_ack4_statistics_audit.py',
        'experiments/pipeline/package_ast_ack4_statistics_v50.py',
        'experiments/pipeline/symbol_gate.py', 'experiments/pipeline/write_paths.py',
        'experiments/pipeline/granularity.py',
        'experiments/cfs/symbol/symbol_diff.py',
        'experiments/cfs/symbol/symbol_diff_ack1.py',
        'experiments/cfs/symbol/symbol_diff_ack2.py',
        'experiments/cfs/symbol/symbol_diff_ack3.py',
        'experiments/cfs/symbol/symbol_diff_ack4.py',
        'experiments/cfs/symbol/symbol_lease_table.py',
        'experiments/cfs/symbol/writegate_symbol.so', 'experiments/cfs/writegate_lease.so',
        'experiments/cfs/lease_table.py', 'experiments/tests/test_symbol_gate.py',
        'experiments/results/ast_contract_semantics_ack1/PREREGISTRATION.json',
        'experiments/results/ast_contract_semantics_ack1/runs.jsonl',
        'experiments/results/ast_contract_semantics_ack1/summary.json',
        'experiments/results/ast_contract_semantics_ack1/audit.json',
        'experiments/results/ast_decorator_semantics_ack2/PREREGISTRATION.json',
        'experiments/results/ast_decorator_semantics_ack2/runs.jsonl',
        'experiments/results/ast_decorator_semantics_ack2/summary.json',
        'experiments/results/ast_decorator_semantics_ack2/audit.json',
        'experiments/results/ast_nested_factory_ack3/PREREGISTRATION.json',
        'experiments/results/ast_nested_factory_ack3/runs.jsonl',
        'experiments/results/ast_nested_factory_ack3/summary.json',
        'experiments/results/ast_nested_factory_ack3/audit.json',
        'experiments/results/ast_indirect_return_ack4_compat.json',
        'experiments/results/ast_indirect_return_ack4_scope_checks.json',
        'experiments/results/ast_indirect_return_ack4_core_regression.json',
        'experiments/results/ast_indirect_return_ack4_full_regression.json',
        'experiments/results/ast_indirect_return_ack4_full_regression.log',
        'experiments/results/ast_indirect_return_ack4_regression_audit.json',
        'experiments/results/MILESTONE_v49.md', 'experiments/results/MILESTONE_v50.md',
        'paper/main.pdf', 'paper/main.tex', 'paper/references.bib', 'paper/main.bbl',
        'paper/main_v48.pdf', 'paper/main_v48.tex', 'experiments/results/chinese_draft_v48.md',
        'paper/main_v49.pdf', 'paper/main_v49.tex', 'experiments/results/chinese_draft_v49.md',
        'paper/audit_v49.py', 'paper/audit_v49.json', 'paper/visual_review_v49.json',
        'paper/audit_v50.py', 'paper/audit_v50.json', 'paper/visual_review_v50.json',
        'paper/render_v50.py', 'paper/finalize_visual_v50.py', 'paper/.preview/v50/render_manifest.json',
        'paper/.preview/v49_geometry.json', 'paper/.preview/v50_geometry.json',
        'paper/paper-v49-build-04.log', 'paper/paper-v50-build-03.log',
        '论文初稿_零配合多Agent写时协调.md',
    ]
    log_names = [
        'ast-indirect-return-dev-01.log', 'ast-indirect-return-dev-audit-01.log',
        'ast-indirect-return-formal-01.log', 'ast-indirect-return-formal-audit-01.log',
        'ast-ack4-compat-01.log', 'ast-ack4-scope-prechecks-01.log',
        'ast-ack4-core-regression-01.log', 'ast-ack4-full-regression-01.log',
        'ast-ack4-regression-02.log', 'ast-ack4-regression-audit-01.log',
        'ast-ack4-regression-audit-02.log', 'ast-source-propagation-01.log',
        'ast-source-propagation-02.log', 'ast-source-propagation-audit-01.log',
        'ast-source-propagation-audit-02.log', 'ast-source-propagation-audit-03.log',
        'ast-source-propagation-audit-04.log', 'ast-source-propagation-ack4-01.log',
        'ast-source-propagation-ack4-audit-01.log', 'paper-v49-bibtex-01.log',
        'paper-v49-build-01.log', 'paper-v49-build-02.log', 'paper-v49-build-03.log',
        'paper-v49-build-04.log', 'paper-v49-joint-audit-01.log', 'paper-v49-joint-audit-02.log',
        'ast-ack4-statistics-01.log', 'ast-ack4-statistics-02.log', 'ast-ack4-statistics-audit-01.log',
        'paper-v50-build-01.log', 'paper-v50-build-02.log', 'paper-v50-build-03.log',
        'paper-v50-render-01.log', 'paper-v50-visual-01.log',
        'paper-v50-joint-audit-01.log', 'paper-v50-joint-audit-02.log',
    ]
    files.extend('experiments/campaign/logs/' + n for n in log_names)
    paths = set(files)
    for d in dirs:
        paths.update(str(p.relative_to(PROJECT)) for p in (PROJECT / d).rglob('*') if p.is_file() and p.name != 'ZIP_REREAD.json')
    paths.update(str(p.relative_to(PROJECT)) for p in (PROJECT / 'paper/.preview/v49').glob('*.png'))
    paths.update(str(p.relative_to(PROJECT)) for p in (PROJECT / 'paper/.preview/v50').glob('*.png'))
    missing = sorted(rel for rel in paths if not (PROJECT / rel).is_file())
    if missing:
        raise SystemExit(f'missing bundle inputs: {missing}')
    rows = []
    for rel in sorted(paths):
        data = (PROJECT / rel).read_bytes()
        rows.append({'path': rel, 'bytes': len(data), 'sha256': sha(data), 'evidence_tier': tier(rel)})
    manifest = {
        'schema': 'ack4-retrospective-statistics-v50-evidence-bundle-v1',
        'created_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
        'payload_members': len(rows), 'payload_bytes': sum(r['bytes'] for r in rows),
        'development_real_gated_writes': 80, 'formal_real_gated_writes': 2700,
        'development_independent_audit': f"{dev_audit['checks_passed']}/{dev_audit['checks_total']}",
        'formal_independent_audit': f"{audit['checks_passed']}/{audit['checks_total']}",
        'formal_fresh_differential': '225/225; no additional gated writes',
        'backward_compatibility': '72/72', 'lexical_scope_checks': '225/225 plus 10/10 boundaries',
        'core_regression': '11/11', 'ack4_full_campaign_regression': '299/299',
        'ack3_isolated_default_source_propagation': 'stable 299/299, candidate 299/299, C rebuilds stable=0 candidate=8, probes 4/4, audit 39/39',
        'ack4_isolated_default_source_propagation': 'candidate 299/299, C rebuilds=8, probes 6/6, audit 35/35; stable control reused',
        'paper_audit': '131/131', 'visual_review': '12/12',
        'retrospective_statistics': 'seed=2026120924; 225 scenario rows; 2160 paired deltas; two 4x10000 bootstrap arrays; independent audit 41/41; no new gated writes',
        'ack4_minus_ack3_latency': 'mean +5.272260631466418 ms; median +2.5570980014890665 ms; fixed-case CI95 [1.538439579669473, 9.313833249576012] ms; case-cluster sensitivity CI95 [1.5281189387828649, 9.343426985282752] ms',
        'population_significance_claimed': False,
        'ack1_promoted': False, 'ack2_promoted': False, 'ack3_promoted': False, 'ack4_promoted': False,
        'stable_project_promoted': False,
        'self_contained_reproduction_claim': False,
        'scope': 'source/raw/log/paper evidence snapshot plus retrospective statistics of frozen mechanism raw; candidate-tree propagation only; no population significance claim; not a submission archive or real-agent evidence',
        'real_agent_results': None, 'members': rows,
    }
    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2) + '\n').encode()
    sums = ''.join(f"{r['sha256']}  {r['path']}\n" for r in rows).encode()
    if OUT.exists():
        raise SystemExit('refusing to overwrite existing bundle')
    with zipfile.ZipFile(OUT, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for r in rows:
            info = zipfile.ZipInfo(f"{PREFIX}/project/{r['path']}", date_time=(2026, 12, 9, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            z.writestr(info, (PROJECT / r['path']).read_bytes())
        for name, data in ((f'{PREFIX}/BUNDLE_MANIFEST.json', manifest_bytes), (f'{PREFIX}/SHA256SUMS.txt', sums)):
            info = zipfile.ZipInfo(name, date_time=(2026, 12, 9, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            z.writestr(info, data)
    mismatches = []
    with zipfile.ZipFile(OUT) as z:
        crc = z.testzip()
        names = z.namelist()
        for r in rows:
            name = f"{PREFIX}/project/{r['path']}"
            data = z.read(name)
            if data != (PROJECT / r['path']).read_bytes() or sha(data) != r['sha256']:
                mismatches.append(name)
        manifest_ok = json.loads(z.read(f'{PREFIX}/BUNDLE_MANIFEST.json'))['members'] == rows
        sums_ok = z.read(f'{PREFIX}/SHA256SUMS.txt') == sums
    report = {
        'zip': str(OUT), 'zip_sha256': sha(OUT.read_bytes()), 'zip_bytes': OUT.stat().st_size,
        'members': len(names), 'payload_members': len(rows), 'crc_failure': crc,
        'member_mismatches': mismatches, 'manifest_reread': manifest_ok, 'sums_reread': sums_ok,
        'status': 'passed' if crc is None and not mismatches and manifest_ok and sums_ok else 'failed',
        'ack1_promoted': False, 'ack2_promoted': False, 'ack3_promoted': False, 'ack4_promoted': False,
        'stable_project_promoted': False, 'self_contained_reproduction_claim': False,
        'real_agent_results': None,
    }
    REREAD.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report['status'] != 'passed':
        raise SystemExit(1)


if __name__ == '__main__':
    main()
