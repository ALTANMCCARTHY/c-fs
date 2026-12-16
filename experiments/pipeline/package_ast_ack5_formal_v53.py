#!/usr/bin/env python3
"""Package and independently reread the formal ACK5/v0.53 evidence set."""
from __future__ import annotations

import hashlib
import json
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path('/home/user/Doubao/chats/38458499645828354')
FORMAL_REL = 'experiments/results/ast_ack5_formal'
OUT = ROOT / 'ACK5_FORMAL_V53_20261210.zip'
MANIFEST = ROOT / f'{FORMAL_REL}/PACKAGE_MANIFEST.jsonl'
REPORT = ROOT / f'{FORMAL_REL}/PACKAGE_REPORT.json'


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(rel: str):
    return json.loads((ROOT / rel).read_text(encoding='utf-8'))


# Fail closed if the package would mix stale or failed acceptance records.
formal_summary = load(f'{FORMAL_REL}/attempt01/summary.json')
formal_audit = load(f'{FORMAL_REL}/attempt01/audit.json')
statistics_audit = load('experiments/results/ast_ack5_formal_statistics/audit.json')
propagation_report = load('experiments/results/ast_source_propagation_ack5/PROPAGATION_REPORT.json')
propagation_audit = load('experiments/results/ast_source_propagation_ack5/audit.json')
joint_audit = load('paper/audit_v53.json')
visual_review = load('paper/visual_review_v53.json')
precheck_summary = load('experiments/results/ast_ack5_candidate_precheck/attempt04/summary.json')
precheck_audit = load('experiments/results/ast_ack5_candidate_precheck/attempt04/audit.json')
prepackage_gates = {
    'candidate_118': precheck_summary.get('status') == 'passed' and precheck_summary.get('counts', {}).get('passed_acceptance_checks') == 118,
    'candidate_audit_434': precheck_audit.get('status') == 'passed' and precheck_audit.get('checks_passed') == 434,
    'formal_1800': formal_summary.get('status') == 'passed' and formal_summary.get('real_gated_writes') == 1800,
    'formal_audit_1987': formal_audit.get('status') == 'passed' and formal_audit.get('checks_passed') == 1987,
    'statistics_audit_1008': statistics_audit.get('status') == 'passed' and statistics_audit.get('checks_passed') == 1008,
    'propagation_299': propagation_report.get('status') == 'passed' and propagation_report.get('trees', {}).get('ack5', {}).get('suite', {}).get('tests_run') == 299 and propagation_report.get('trees', {}).get('ack5', {}).get('suite', {}).get('passed') is True,
    'propagation_audit_45': propagation_audit.get('status') == 'passed' and propagation_audit.get('checks_passed') == 45,
    'paper_162_visual_12': joint_audit.get('status') == 'passed' and joint_audit.get('checks_passed') == 162 and visual_review.get('status') == 'passed' and visual_review.get('checks_passed') == 12,
}
if not all(prepackage_gates.values()):
    raise RuntimeError(f'prepackage gate failed: {prepackage_gates}')

explicit = [
    'experiments/cfs/symbol/symbol_diff_ack5.py',
    'experiments/pipeline/ast_ack5_candidate_precheck.py',
    'experiments/pipeline/ast_ack5_candidate_precheck_audit.py',
    'experiments/pipeline/ast_ack5_formal_prereg_audit.py',
    'experiments/pipeline/ast_ack5_formal.py',
    'experiments/pipeline/ast_ack5_formal_audit.py',
    'experiments/pipeline/ast_ack5_formal_statistics.py',
    'experiments/pipeline/ast_ack5_formal_statistics_audit.py',
    'experiments/pipeline/ast_source_propagation_ack5.py',
    'experiments/pipeline/ast_source_propagation_ack5_audit.py',
    'experiments/pipeline/audit_cmu_v53.py',
    'experiments/pipeline/package_ast_ack5_formal_v53.py',
    f'{FORMAL_REL}/HANDOFF.md',
    'experiments/results/MILESTONE_v53.md',
    'paper/main.tex',
    'paper/main.pdf',
    'paper/main.bbl',
    'paper/main.log',
    'paper/references.bib',
    'paper/audit_v53.json',
    'paper/visual_review_v53.json',
    'paper/main_v52.tex',
    'paper/main_v52.pdf',
    'experiments/results/chinese_draft_v52.md',
    '论文初稿_零配合多Agent写时协调.md',
]
result_roots = [
    ROOT / 'experiments/results/ast_ack5_candidate_precheck',
    ROOT / f'{FORMAL_REL}/attempt01',
    ROOT / 'experiments/results/ast_ack5_formal_statistics',
    ROOT / 'experiments/results/ast_source_propagation_ack5',
]
preview_roots = [
    ROOT / 'paper/.preview/v53',
    ROOT / 'paper/.preview/v53_build02_abstract_failed',
]
log_root = ROOT / 'experiments/campaign/logs'
files = {}
for base in result_roots + preview_roots:
    for path in sorted(base.rglob('*')):
        if path.is_file():
            files[str(path.relative_to(ROOT))] = path
for pattern in ('ack5-v53-*.log', 'paper-v53-*.log'):
    for path in sorted(log_root.glob(pattern)):
        if path.is_file():
            files[str(path.relative_to(ROOT))] = path
for rel in explicit:
    path = ROOT / rel
    if not path.is_file():
        raise FileNotFoundError(rel)
    files[rel] = path

rows = []
for rel in sorted(files):
    path = files[rel]
    if rel.startswith(f'{FORMAL_REL}/attempt01/') and (rel.endswith('/runs.jsonl') or '/runs/' in rel or '/disks/' in rel):
        tier = 'formal_real_gated_mechanism_raw'
    elif rel.startswith('experiments/results/ast_ack5_formal_statistics/'):
        tier = 'retrospective_statistics_of_frozen_mechanism_raw'
    elif rel.startswith('experiments/results/ast_source_propagation_ack5/'):
        tier = 'isolated_default_source_and_fixture_regression'
    elif rel.startswith('experiments/results/ast_ack5_candidate_precheck/'):
        tier = 'candidate_direct_differential_or_temporary_fixture'
    elif rel.endswith('audit.json') or 'audit-' in rel or 'audit_v53' in rel or 'visual_review' in rel:
        tier = 'independent_or_joint_audit'
    elif rel.startswith('paper/') or rel.startswith('论文'):
        tier = 'working_paper_or_visual_evidence'
    elif 'failed' in rel.lower() or (path.suffix == '.log' and 'Traceback' in path.read_text(encoding='utf-8', errors='ignore')[:20000]):
        tier = 'retained_failure_or_diagnostic'
    else:
        tier = 'source_plan_or_execution_log'
    rows.append({'path': rel, 'bytes': path.stat().st_size, 'sha256': sha(path), 'evidence_tier': tier})
MANIFEST.write_text(''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in rows), encoding='utf-8')

with zipfile.ZipFile(OUT, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
    for row in rows:
        archive.write(files[row['path']], row['path'])
    archive.write(MANIFEST, str(MANIFEST.relative_to(ROOT)))

verification = []
with zipfile.ZipFile(OUT) as archive:
    bad_crc = archive.testzip()
    if bad_crc is not None:
        raise RuntimeError(f'CRC failure: {bad_crc}')
    names = archive.namelist()
    if len(names) != len(rows) + 1 or len(set(names)) != len(names):
        raise RuntimeError('member count or uniqueness mismatch')
    for row in rows:
        data = archive.read(row['path'])
        actual = hashlib.sha256(data).hexdigest()
        verification.append({'path': row['path'], 'passed': len(data) == row['bytes'] and actual == row['sha256']})
    manifest_rel = str(MANIFEST.relative_to(ROOT))
    manifest_reread = hashlib.sha256(archive.read(manifest_rel)).hexdigest() == sha(MANIFEST)

failed = [row for row in verification if not row['passed']]
report = {
    'schema': 'ack5-formal-v53-package-report-v1',
    'generated_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
    'zip': OUT.name,
    'zip_sha256': sha(OUT),
    'zip_bytes': OUT.stat().st_size,
    'payload_members': len(rows),
    'members_including_manifest': len(rows) + 1,
    'manifest_sha256': sha(MANIFEST),
    'manifest_reread_passed': manifest_reread,
    'member_reread_passed': len(verification) - len(failed),
    'member_reread_total': len(verification),
    'failed_members': failed,
    'prepackage_gates': prepackage_gates,
    'paper_pdf_sha256': sha(ROOT / 'paper/main.pdf'),
    'paper_tex_sha256': sha(ROOT / 'paper/main.tex'),
    'chinese_sha256': sha(ROOT / '论文初稿_零配合多Agent写时协调.md'),
    'paper_joint_audit': '162/162',
    'paper_joint_audit_sha256': sha(ROOT / 'paper/audit_v53.json'),
    'paper_targeted_visual': '12/12',
    'formal_real_gated_writes': 1800,
    'formal_independent_audit': '1987/1987',
    'statistics_independent_audit': '1008/1008',
    'statistics_new_gated_writes': 0,
    'isolated_propagation_suite': '299/299',
    'isolated_propagation_probes': '18/18',
    'isolated_propagation_audit': '45/45',
    'ack5_candidate_created': True,
    'ack5_formal_preregistration_created': True,
    'ack5_promoted': False,
    'self_contained_cold_reproduction_claimed': False,
    'real_agent_results': None,
    'status': 'passed' if not failed and manifest_reread else 'failed',
}
REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
print(json.dumps({k: report[k] for k in ('zip', 'zip_sha256', 'zip_bytes', 'members_including_manifest', 'member_reread_passed', 'member_reread_total', 'manifest_reread_passed', 'status')}, ensure_ascii=False, indent=2))
if report['status'] != 'passed':
    raise SystemExit(1)
