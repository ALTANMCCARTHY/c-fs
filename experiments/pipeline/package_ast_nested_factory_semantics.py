#!/usr/bin/env python3
"""Create and independently reread the ACK3/v0.48 evidence snapshot."""
from __future__ import annotations
from datetime import datetime, timezone, timedelta
import hashlib
import json
from pathlib import Path
import zipfile

PROJECT = Path(__file__).resolve().parents[2]
FORMAL = PROJECT / 'experiments/results/ast_nested_factory_ack3'
OUT = PROJECT / 'ACK3_NESTED_FACTORY_SEMANTICS_20261209.zip'
REREAD = FORMAL / 'ZIP_REREAD.json'
PREFIX = 'ACK3_NESTED_FACTORY_SEMANTICS'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def tier(rel):
    if 'ast_nested_factory_dev' in rel:
        return 'development_mechanism'
    if '/ast_nested_factory_ack3/runs' in rel or rel.endswith('ast_nested_factory_ack3/runs.jsonl'):
        return 'formal_mechanism_measurement'
    if 'compat' in rel or 'regression' in rel or 'scope_checks' in rel:
        return 'direct_compatibility_scope_or_regression'
    if rel.endswith('audit.json') or '/logs/' in rel or 'visual_review' in rel or 'v48_audit' in rel or 'geometry' in rel:
        return 'audit_or_build_evidence'
    if rel.startswith('paper/') or rel.startswith('论文'):
        return 'working_paper_not_submission_candidate'
    if rel.startswith('experiments/cfs') or rel.startswith('experiments/pipeline') or rel.startswith('experiments/tests'):
        return 'source_snapshot'
    return 'research_handoff'


def load(rel):
    return json.loads((PROJECT / rel).read_text(encoding='utf-8'))


def main():
    summary = load('experiments/results/ast_nested_factory_ack3/summary.json')
    audit = load('experiments/results/ast_nested_factory_ack3/audit.json')
    dev_audit = load('experiments/results/ast_nested_factory_dev_01/audit.json')
    compat = load('experiments/results/ast_nested_factory_ack3_compat.json')
    scope = load('experiments/results/ast_nested_factory_ack3_scope_checks.json')
    core = load('experiments/results/ast_nested_factory_ack3_core_regression.json')
    full2 = load('experiments/results/ast_decorator_semantics_ack2_full_regression.json')
    full3 = load('experiments/results/ast_nested_factory_ack3_full_regression.json')
    paper_audit = load('paper/audit_v48.json')
    visual = load('paper/visual_review_v48.json')
    expected = {'stable': 168, 'ack1': 156, 'ack2': 144, 'ack3': 0}
    assert summary['real_gated_writes'] == 1344 and summary['seed'] == 2026120921
    assert {a: summary['counts'][a]['missed_refusals'] for a in expected} == expected
    assert all(summary['counts'][a]['writes'] == 336 and summary['counts'][a]['false_refusals'] == 0 and summary['counts'][a]['compatible_or_unleased_admit_cases'] == 144 for a in expected)
    assert audit['status'] == 'passed' and audit['checks_failed'] == 0 and dev_audit['status'] == 'passed'
    assert compat['compatibility_checks'] == compat['compatibility_passed'] == 44
    assert scope['checks_total'] == scope['checks_passed'] == 13 and core['tests_run'] == 11 and core['passed']
    assert full2['tests_run'] == full3['tests_run'] == 299 and full2['passed'] and full3['passed']
    assert paper_audit['checks_failed'] == 0 and visual['status'] == 'passed'

    dirs = ['experiments/results/ast_nested_factory_ack3', 'experiments/results/ast_nested_factory_dev_01']
    files = [
        'experiments/pipeline/ast_nested_factory_semantics.py',
        'experiments/pipeline/ast_nested_factory_semantics_audit.py',
        'experiments/pipeline/ast_ack3_compat.py',
        'experiments/pipeline/ast_ack3_scope_checks.py',
        'experiments/pipeline/ast_ack3_core_regression.py',
        'experiments/pipeline/ast_candidate_full_regression.py',
        'experiments/pipeline/package_ast_nested_factory_semantics.py',
        'experiments/pipeline/symbol_gate.py', 'experiments/pipeline/write_paths.py',
        'experiments/pipeline/granularity.py',
        'experiments/cfs/symbol/symbol_diff.py',
        'experiments/cfs/symbol/symbol_diff_ack1.py',
        'experiments/cfs/symbol/symbol_diff_ack2.py',
        'experiments/cfs/symbol/symbol_diff_ack3.py',
        'experiments/cfs/symbol/symbol_lease_table.py',
        'experiments/cfs/symbol/writegate_symbol.so', 'experiments/cfs/writegate_lease.so',
        'experiments/cfs/lease_table.py', 'experiments/tests/test_symbol_gate.py',
        'experiments/results/ast_contract_semantics_ack1/PREREGISTRATION.json',
        'experiments/results/ast_contract_semantics_ack1/runs.jsonl',
        'experiments/results/ast_contract_semantics_ack1/summary.json',
        'experiments/results/ast_contract_semantics_ack1/audit.json',
        'experiments/results/ast_contract_semantics_ack1/HANDOFF.md',
        'experiments/results/ast_decorator_semantics_ack2/PREREGISTRATION.json',
        'experiments/results/ast_decorator_semantics_ack2/runs.jsonl',
        'experiments/results/ast_decorator_semantics_ack2/summary.json',
        'experiments/results/ast_decorator_semantics_ack2/audit.json',
        'experiments/results/ast_decorator_semantics_ack2/HANDOFF.md',
        'experiments/results/ast_nested_factory_formal_launch.json',
        'experiments/results/ast_nested_factory_ack3_compat.json',
        'experiments/results/ast_nested_factory_ack3_scope_checks.json',
        'experiments/results/ast_nested_factory_ack3_core_regression.json',
        'experiments/results/ast_decorator_semantics_ack2_full_regression.json',
        'experiments/results/ast_nested_factory_ack3_full_regression.json',
        'experiments/results/MILESTONE_v48.md',
        'paper/main.pdf', 'paper/main.tex', 'paper/references.bib', 'paper/main.bbl',
        'paper/main_v47.pdf', 'paper/main_v47.tex', 'experiments/results/chinese_draft_v47.md',
        'paper/audit_v48.py', 'paper/audit_v48.json', 'paper/visual_review_v48.json',
        'paper/.preview/v48_geometry.json', 'paper/.preview/v48/render.json',
        '论文初稿_零配合多Agent写时协调.md',
        'experiments/campaign/logs/ast-nested-factory-dev-01.log',
        'experiments/campaign/logs/ast-nested-factory-dev-audit-01.log',
        'experiments/campaign/logs/ast-nested-factory-formal-01.log',
        'experiments/campaign/logs/ast-nested-factory-audit-01.log',
        'experiments/campaign/logs/ast-ack3-compat-01.log',
        'experiments/campaign/logs/ast-ack3-scope-checks-01.log',
        'experiments/campaign/logs/ast-ack3-scope-checks-02.log',
        'experiments/campaign/logs/ast-ack3-core-regression-01.log',
        'experiments/campaign/logs/ast-ack2-full-regression-01.log',
        'experiments/campaign/logs/ast-ack3-full-regression-01.log',
        'experiments/campaign/logs/paper-v48-build-01.log',
    ]
    files.extend(str(p.relative_to(PROJECT)) for p in (PROJECT / 'paper').glob('paper-v48-build-*.log'))
    files.extend(str(p.relative_to(PROJECT)) for p in (PROJECT / 'paper').glob('paper-v48-audit-*.log'))
    paths = set(files)
    for d in dirs:
        paths.update(str(p.relative_to(PROJECT)) for p in (PROJECT / d).rglob('*') if p.is_file() and p.name != 'ZIP_REREAD.json')
    paths.update(str(p.relative_to(PROJECT)) for p in (PROJECT / 'paper/.preview/v48').glob('*.png'))
    missing = sorted(rel for rel in paths if not (PROJECT / rel).is_file())
    if missing:
        raise SystemExit(f'missing bundle inputs: {missing}')
    rows = []
    for rel in sorted(paths):
        data = (PROJECT / rel).read_bytes()
        rows.append({'path': rel, 'bytes': len(data), 'sha256': sha(data), 'evidence_tier': tier(rel)})
    manifest = {
        'schema': 'ack3-nested-factory-evidence-bundle-v1',
        'created_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
        'payload_members': len(rows), 'payload_bytes': sum(r['bytes'] for r in rows),
        'development_real_gated_writes': 48, 'formal_real_gated_writes': 1344,
        'development_independent_audit': f"{dev_audit['checks_passed']}/{dev_audit['checks_total']}",
        'formal_independent_audit': f"{audit['checks_passed']}/{audit['checks_total']}",
        'backward_compatibility': '44/44', 'lexical_scope_checks': '13/13',
        'core_regression': '11/11', 'ack2_full_campaign_regression': '299/299',
        'ack3_full_campaign_regression': '299/299',
        'full_propagation_completed': False,
        'paper_audit': f"{paper_audit['checks_passed']}/{paper_audit['checks_total']}",
        'visual_review': f"{visual['checks_passed']}/{visual['checks_total']}",
        'ack1_promoted': False, 'ack2_promoted': False, 'ack3_promoted': False,
        'self_contained_reproduction_claim': False,
        'scope': 'source/raw/log/paper evidence snapshot; not a submission archive, not full source propagation and not real-agent evidence',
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
        'ack1_promoted': False, 'ack2_promoted': False, 'ack3_promoted': False,
        'full_propagation_completed': False, 'real_agent_results': None,
    }
    REREAD.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report['status'] != 'passed':
        raise SystemExit(1)


if __name__ == '__main__':
    main()
