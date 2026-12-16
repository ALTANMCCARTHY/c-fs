#!/usr/bin/env python3
"""Package and independently audit the v0.32 paper and MOA1 experiment."""
from __future__ import annotations

import hashlib
import json
import zlib
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from zipfile import ZIP_DEFLATED, ZipFile

import pymupdf

ROOT = Path(__file__).resolve().parents[2]
SOURCE_ZIP = ROOT / 'CMU工作论文_v0.32_源码图件.zip'
EXPERIMENT_ZIP = ROOT / '零配合写时协调_v0.32_实验包.zip'
MEMBER_MANIFEST = ROOT / 'v0.32_ARTIFACT_MANIFEST.jsonl'
MEMBER_AUDIT = ROOT / 'v0.32_artifact_manifest_audit.json'
PACKAGE_AUDIT = ROOT / 'v0.32_package_audit.json'
CHECKSUMS = ROOT / 'v0.32_SHA256SUMS.txt'
DELIVERY_PDF = ROOT / 'CMU工作论文_零配合多Agent写时协调_v0.32.pdf'


def sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def digest_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def eligible(path: Path) -> bool:
    parts = set(path.parts)
    return path.is_file() and '__pycache__' not in parts and 'target_cache' not in parts and 'repo_cache' not in parts and path.suffix != '.pyc'


def collect() -> tuple[list[Path], list[Path]]:
    source = {
        ROOT / 'paper/main.tex', ROOT / 'paper/references.bib', ROOT / 'paper/README.md', ROOT / 'paper/main.pdf',
        ROOT / 'paper/audit_v32.py', ROOT / 'paper/make_fig20_crossowner.py',
        ROOT / '论文初稿_零配合多Agent写时协调.md',
        ROOT / 'experiments/results/MILESTONE_v32.md',
        ROOT / 'experiments/results/v32_REPRODUCTION_MANIFEST.json',
        ROOT / 'paper/.preview/v32_audit.json', ROOT / 'paper/.preview/v32_visual_review.json',
    }
    source.update(path for path in (ROOT / 'paper/figures').rglob('*') if eligible(path))
    source.update(path for path in (ROOT / 'paper/.preview').glob('v32_final_p*.png') if eligible(path))
    source.update(path for path in (ROOT / 'experiments/campaign/logs').glob('paper-v32-*.log') if eligible(path))
    source.update(path for path in (ROOT / 'experiments/campaign/logs').glob('fig20-crossowner-*.log') if eligible(path))
    source.update(path for path in (ROOT / 'experiments/scripts').glob('plot_*.py') if eligible(path))

    experiment = {
        ROOT / 'experiments/README.md', ROOT / 'experiments/TWO_WEEK_PLAN.md',
        ROOT / 'experiments/campaign/AGENT_BASELINE_MATRIX.md',
        ROOT / 'experiments/campaign/queue.json', ROOT / 'experiments/campaign/heartbeat.json',
        ROOT / 'experiments/campaign/recovery.json', ROOT / 'experiments/campaign/research_log.md',
        ROOT / 'experiments/campaign/daily/2026-12-07.md', ROOT / 'experiments/campaign/daily/2026-12-08.md',
        ROOT / 'experiments/results/MILESTONE_v32.md', ROOT / 'experiments/results/v32_REPRODUCTION_MANIFEST.json',
        ROOT / 'experiments/provenance/SOURCE_REGISTRY.json', ROOT / 'experiments/provenance/ARTIFACT_MANIFEST.jsonl',
        ROOT / 'experiments/provenance/PROVENANCE_AUDIT.json', ROOT / 'experiments/provenance/PROVENANCE.md',
    }
    for directory in ('pipeline', 'tests', 'cfs', 'scripts', 'configs'):
        experiment.update(path for path in (ROOT / 'experiments' / directory).rglob('*') if eligible(path))
    for directory in (
        'results/lease_cross_owner_scale', 'results/lease_cross_owner_scale_failed_01',
        'results/lease_cross_owner_scale_dev_01', 'results/lease_cross_owner_scale_dev_02',
    ):
        experiment.update(path for path in (ROOT / 'experiments' / directory).rglob('*') if eligible(path))
    for pattern in (
        'crossowner-*.log', 'full-suite-37.log', 'fig20-crossowner-*.log', 'paper-v32-*.log',
        'lease-v32-manifest-*.log', 'lease-v32-audit-*.log',
    ):
        experiment.update(path for path in (ROOT / 'experiments/campaign/logs').glob(pattern) if eligible(path))
    missing = sorted(str(path) for path in source | experiment if not path.exists())
    if missing:
        raise FileNotFoundError(missing)
    return sorted(source), sorted(experiment)


def write_zip(path: Path, members: list[Path]) -> None:
    with ZipFile(path, 'w', compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for member in members:
            archive.write(member, member.relative_to(ROOT).as_posix())


def tier(name: str) -> str:
    if 'lease_cross_owner_scale_failed_01' in name:
        return 'archived_failed_formal_attempt_excluded'
    if 'lease_cross_owner_scale_dev_' in name:
        return 'development_probe_not_formal'
    if 'crossowner_v31' in name:
        return 'frozen_legacy_gate_comparator'
    if 'results/lease_cross_owner_scale/' in name:
        return 'cross_owner_lease_mechanism_measurement'
    if name.startswith('paper/') or name.endswith('.md'):
        return 'paper_or_research_record'
    return 'code_configuration_log_or_provenance'


def main() -> int:
    source_members, experiment_members = collect()
    if sha(DELIVERY_PDF) != sha(ROOT / 'paper/main.pdf'):
        raise RuntimeError('versioned delivery PDF does not match paper/main.pdf')
    write_zip(SOURCE_ZIP, source_members)
    write_zip(EXPERIMENT_ZIP, experiment_members)
    archives = {'source': SOURCE_ZIP, 'experiment': EXPERIMENT_ZIP}
    rows = []
    for archive_id, path in archives.items():
        with ZipFile(path) as archive:
            names = [info.filename for info in archive.infolist() if not info.is_dir()]
            if len(names) != len(set(names)):
                raise RuntimeError(f'duplicate members in {path.name}')
            for info in archive.infolist():
                if info.is_dir():
                    continue
                data = archive.read(info.filename)
                rows.append({
                    'archive_id': archive_id, 'archive': path.name, 'member': info.filename,
                    'bytes': len(data), 'crc32': f'{info.CRC:08x}', 'sha256': digest_bytes(data),
                    'evidence_tier': tier(info.filename), 'real_agent_evidence': False,
                })
    MEMBER_MANIFEST.write_text(''.join(json.dumps(row, ensure_ascii=False, sort_keys=True) + '\n' for row in rows))
    manifest_rows = [json.loads(line) for line in MEMBER_MANIFEST.read_text().splitlines() if line.strip()]
    expected = {(row['archive_id'], row['member']): row for row in manifest_rows}
    member_errors = []
    actual_keys = set()
    for archive_id, path in archives.items():
        with ZipFile(path) as archive:
            for info in archive.infolist():
                if info.is_dir():
                    continue
                key = (archive_id, info.filename)
                actual_keys.add(key)
                row = expected.get(key)
                data = archive.read(info.filename)
                if row is None or row['bytes'] != len(data) or row['sha256'] != digest_bytes(data) or row['crc32'] != f'{info.CRC:08x}':
                    member_errors.append(list(key))
                if zlib.crc32(data) != info.CRC:
                    member_errors.append([*key, 'crc'])
    member_checks = {
        'manifest_rows_unique': len(expected) == len(manifest_rows),
        'member_set_exact': actual_keys == set(expected),
        'all_member_hashes_sizes_crc_match': not member_errors,
        'all_members_not_real_agent': all(row['real_agent_evidence'] is False for row in manifest_rows),
        'source_member_count_matches': len(source_members) == sum(row['archive_id'] == 'source' for row in rows),
        'experiment_member_count_matches': len(experiment_members) == sum(row['archive_id'] == 'experiment' for row in rows),
    }
    member_audit = {
        'schema': 'v32-archive-member-manifest-audit-v1',
        'status': 'passed' if all(member_checks.values()) else 'failed', 'checks': member_checks,
        'check_counts': {'passed': sum(member_checks.values()), 'total': len(member_checks)},
        'rows': len(rows), 'errors': member_errors, 'manifest_sha256': sha(MEMBER_MANIFEST),
    }
    MEMBER_AUDIT.write_text(json.dumps(member_audit, ensure_ascii=False, indent=2, sort_keys=True) + '\n')

    with ZipFile(EXPERIMENT_ZIP) as archive:
        def load(name: str):
            return json.loads(archive.read(name))
        formal = load('experiments/results/lease_cross_owner_scale/validation.json')
        independent = load('experiments/results/lease_cross_owner_scale/audit.json')
        result_manifest_audit = load('experiments/results/lease_cross_owner_scale/MANIFEST_AUDIT.json')
        reproduction = load('experiments/results/v32_REPRODUCTION_MANIFEST.json')
        failure = load('experiments/results/lease_cross_owner_scale_failed_01/FORMAL_FAILURE_01.json')
        queue = load('experiments/campaign/queue.json')
        recovery = load('experiments/campaign/recovery.json')
        raw = [json.loads(line) for line in archive.read('experiments/results/lease_cross_owner_scale/runs.jsonl').decode().splitlines() if line.strip()]
        stable_c = archive.read('experiments/cfs/symbol/writegate_symbol.c')
        stable_so = archive.read('experiments/cfs/symbol/writegate_symbol.so')
        names = set(archive.namelist())
    with ZipFile(SOURCE_ZIP) as archive:
        chinese = archive.read('论文初稿_零配合多Agent写时协调.md').decode()
    pdf = pymupdf.open(ROOT / 'paper/main.pdf')
    pdf_audit = json.loads((ROOT / 'paper/.preview/v32_audit.json').read_text())
    visual = json.loads((ROOT / 'paper/.preview/v32_visual_review.json').read_text())
    tasks_by_id = {item['id']: item for item in queue['tasks']}
    status_counts = {status: sum(item['status'] == status for item in queue['tasks']) for status in ('completed', 'in_progress', 'pending')}
    semantic_checks = {
        'formal_286_in_archive': formal['status'] == 'passed' and len(formal['checks']) == 286 and all(row['passed'] for row in formal['checks']),
        'independent_51_in_archive': independent['status'] == 'passed' and independent['checks_passed'] == independent['checks_total'] == 51,
        'result_manifest_audit_passed': result_manifest_audit['status'] == 'passed',
        'raw_520_and_outcomes': len(raw) == 520 and
            sum(row['arm'] == 'baseline' and row['outcome'] == 'missed_refusal' for row in raw) == 148 and
            sum(row['arm'] == 'crossowner' and row['outcome'] == 'missed_refusal' for row in raw) == 0 and
            sum(row['arm'] == 'crossowner' and row['outcome'] == 'true_refusal' for row in raw) == 172 and
            sum(row['outcome'] == 'false_refusal' for row in raw) == 0 and
            sum(row['outcome'] == 'infrastructure_error' for row in raw) == 0,
        'failed_attempt_preserved_excluded': failure['status'] == 'excluded_mutable_ttl_evidence' and
            failure['independent_audit_02'] == '46/51 passed' and
            failure['excluded_from_final_counts'] is True and
            any(name.startswith('experiments/results/lease_cross_owner_scale_failed_01/') for name in names),
        'stable_gate_unchanged': digest_bytes(stable_c) == 'fdc72f16400014dabe682c8cdb12afabe224710a30250367097eea7e1811cae9' and
            digest_bytes(stable_so) == '3e58d0312216b68aed7f97ab59394dbc479d79bf78dbc634a890a06569a1aab2',
        'real_agent_results_null': all(value is None for value in reproduction['real_agent_results'].values()) and
            all(value is None for value in reproduction['real_agent_cost_results'].values()) and
            recovery['real_agent']['cir'] is None and recovery['real_agent']['execution_ready'] is False,
        'execution_not_ready': reproduction['execution_readiness']['confirmatory_execution_ready'] is False,
        'pdf_47_pages': len(pdf) == 47,
        'pdf_audit_22_passed': pdf_audit['passed'] == pdf_audit['total'] == 22 and all(item['pass'] for item in pdf_audit['checks']),
        'visual_review_passed': visual['status'] == 'passed' and all(item['pass'] for item in visual['pages_reviewed']) and
            visual['standalone_figure_review']['pass'] is True and
            [item['page'] for item in visual['pages_reviewed']] == [1, 10, 11, 12, 41, 43, 44],
        'chinese_v32_and_null': '版本：v0.32' in chinese and '真实 Agent 的 CIR' in chinese and
            '全部留空' in chinese and 'execution_ready=false' in chinese,
        'campaign_queue_49_0_1': status_counts == {'completed': 49, 'in_progress': 0, 'pending': 1} and
            tasks_by_id['lease-cross-owner-scale-error-accounting']['status'] == 'completed' and
            tasks_by_id['symbol-crossowner-overflow-failclosed']['status'] == 'pending',
        'member_audit_passed': member_audit['status'] == 'passed',
    }
    package_audit = {
        'schema': 'v32-package-semantic-audit-v1', 'status': 'passed' if all(semantic_checks.values()) else 'failed',
        'checks': semantic_checks, 'check_counts': {'passed': sum(semantic_checks.values()), 'total': len(semantic_checks)},
        'archives': {
            archive_id: {'path': path.name, 'members': len(source_members) if archive_id == 'source' else len(experiment_members),
                         'bytes': path.stat().st_size, 'sha256': sha(path)}
            for archive_id, path in archives.items()
        },
        'evidence_boundary': 'Packages contain MOA1 mechanism, frozen legacy/failure, development probes and paper records; no real-Agent result is present.',
        'audited_at': datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),
    }
    PACKAGE_AUDIT.write_text(json.dumps(package_audit, ensure_ascii=False, indent=2, sort_keys=True) + '\n')
    checksum_paths = [
        DELIVERY_PDF, ROOT / 'paper/main.tex', ROOT / 'paper/references.bib',
        ROOT / '论文初稿_零配合多Agent写时协调.md', ROOT / 'experiments/results/MILESTONE_v32.md',
        ROOT / 'experiments/results/v32_REPRODUCTION_MANIFEST.json',
        ROOT / 'experiments/results/lease_cross_owner_scale/validation.json',
        ROOT / 'experiments/results/lease_cross_owner_scale/audit.json',
        ROOT / 'experiments/results/lease_cross_owner_scale/runs.jsonl',
        ROOT / 'experiments/results/lease_cross_owner_scale/PREREGISTRATION.json',
        ROOT / 'experiments/results/lease_cross_owner_scale/FORMAL_02_PLAN.json',
        ROOT / 'experiments/results/lease_cross_owner_scale_failed_01/FORMAL_FAILURE_01.json',
        ROOT / 'experiments/results/lease_cross_owner_scale/ARTIFACT_MANIFEST.jsonl',
        ROOT / 'experiments/results/lease_cross_owner_scale/MANIFEST_AUDIT.json',
        ROOT / 'experiments/cfs/symbol/writegate_symbol_crossowner.c',
        ROOT / 'experiments/cfs/symbol/writegate_symbol_crossowner.so',
        ROOT / 'experiments/tests/fixtures/crossowner_v31/writegate_symbol.c',
        ROOT / 'experiments/tests/fixtures/crossowner_v31/writegate_symbol.so',
        ROOT / 'paper/figures/fig20_crossowner_scale.png',
        ROOT / 'paper/figures/fig20_crossowner_scale.svg',
        ROOT / 'paper/figures/fig20_crossowner_scale.data.json',
        ROOT / 'paper/figures/fig20_crossowner_scale.export.json',
        ROOT / 'paper/.preview/v32_audit.json', ROOT / 'paper/.preview/v32_visual_review.json',
        ROOT / 'experiments/campaign/research_log.md', ROOT / 'experiments/campaign/daily/2026-12-08.md',
        SOURCE_ZIP, EXPERIMENT_ZIP, MEMBER_MANIFEST, MEMBER_AUDIT, PACKAGE_AUDIT,
    ]
    CHECKSUMS.write_text(''.join(f'{sha(path)}  {path.relative_to(ROOT).as_posix()}\n' for path in checksum_paths))
    checksum_errors = []
    for line in CHECKSUMS.read_text().splitlines():
        recorded, name = line.split('  ', 1)
        if sha(ROOT / name) != recorded:
            checksum_errors.append(name)
    result = {
        'status': 'passed' if member_audit['status'] == package_audit['status'] == 'passed' and not checksum_errors else 'failed',
        'source_members': len(source_members), 'experiment_members': len(experiment_members), 'manifest_rows': len(rows),
        'member_audit': member_audit['check_counts'], 'package_audit': package_audit['check_counts'],
        'checksum_readback': {'passed': len(checksum_paths) - len(checksum_errors), 'total': len(checksum_paths), 'errors': checksum_errors},
        'source_zip_sha256': sha(SOURCE_ZIP), 'experiment_zip_sha256': sha(EXPERIMENT_ZIP),
        'checksums': str(CHECKSUMS),
    }
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
