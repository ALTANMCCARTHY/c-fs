#!/usr/bin/env python3
"""Package and independently audit the v0.31 paper and lease experiment."""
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
SOURCE_ZIP = ROOT / 'CMU工作论文_v0.31_源码图件.zip'
EXPERIMENT_ZIP = ROOT / '零配合写时协调_v0.31_实验包.zip'
MEMBER_MANIFEST = ROOT / 'v0.31_ARTIFACT_MANIFEST.jsonl'
MEMBER_AUDIT = ROOT / 'v0.31_artifact_manifest_audit.json'
PACKAGE_AUDIT = ROOT / 'v0.31_package_audit.json'
CHECKSUMS = ROOT / 'v0.31_SHA256SUMS.txt'
DELIVERY_PDF = ROOT / 'CMU工作论文_零配合多Agent写时协调_v0.31.pdf'


def sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def eligible(path: Path) -> bool:
    parts = set(path.parts)
    return path.is_file() and '__pycache__' not in parts and 'target_cache' not in parts and 'repo_cache' not in parts and path.suffix != '.pyc'


def collect() -> tuple[list[Path], list[Path]]:
    source = {
        ROOT / 'paper/main.tex', ROOT / 'paper/references.bib', ROOT / 'paper/README.md', ROOT / 'paper/main.pdf',
        ROOT / '论文初稿_零配合多Agent写时协调.md',
        ROOT / 'experiments/results/MILESTONE_v31.md',
        ROOT / 'experiments/results/v31_REPRODUCTION_MANIFEST.json',
        ROOT / 'paper/.preview/v31_audit.json', ROOT / 'paper/.preview/v31_visual_review.json',
    }
    source.update(path for path in (ROOT / 'paper/figures').rglob('*') if eligible(path))
    source.update(path for path in (ROOT / 'paper/.preview').glob('v31_final_p*.png') if eligible(path))
    source.update(path for path in (ROOT / 'paper').glob('paper-v31-*.log') if eligible(path))
    source.update(path for path in (ROOT / 'experiments/scripts').glob('plot_*.py') if eligible(path))

    experiment = {
        ROOT / 'experiments/README.md', ROOT / 'experiments/TWO_WEEK_PLAN.md',
        ROOT / 'experiments/campaign/AGENT_BASELINE_MATRIX.md',
        ROOT / 'experiments/campaign/daily/2026-12-07.md', ROOT / 'experiments/campaign/daily/2026-12-08.md',
        ROOT / 'experiments/results/MILESTONE_v31.md', ROOT / 'experiments/results/v31_REPRODUCTION_MANIFEST.json',
        ROOT / 'experiments/provenance/SOURCE_REGISTRY.json', ROOT / 'experiments/provenance/ARTIFACT_MANIFEST.jsonl',
        ROOT / 'experiments/provenance/PROVENANCE_AUDIT.json', ROOT / 'experiments/provenance/PROVENANCE.md',
    }
    for directory in ('pipeline', 'tests', 'cfs', 'scripts', 'configs'):
        experiment.update(path for path in (ROOT / 'experiments' / directory).rglob('*') if eligible(path))
    for directory in (
        'results/lease_acquire_race', 'results/lease_acquire_race_baseline',
        'results/lease_acquire_race_failed_01',
    ):
        experiment.update(path for path in (ROOT / 'experiments' / directory).rglob('*') if eligible(path))
    for pattern in ('lease-acquire-race-*.log', 'lease-v31-manifest-*.log', 'lease-v31-audit-*.log'):
        experiment.update(path for path in (ROOT / 'experiments/campaign/logs').glob(pattern) if eligible(path))
    experiment.add(ROOT / 'experiments/campaign/logs/full-suite-36.log')
    missing = sorted(str(path) for path in source | experiment if not path.exists())
    if missing:
        raise FileNotFoundError(missing)
    return sorted(source), sorted(experiment)


def write_zip(path: Path, members: list[Path]) -> None:
    with ZipFile(path, 'w', compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for member in members:
            archive.write(member, member.relative_to(ROOT).as_posix())


def tier(name: str) -> str:
    if 'lease_acquire_race_failed_01' in name:
        return 'archived_failed_formal_attempt_excluded'
    if 'lease_acquire_race_baseline' in name or 'legacy_symbol_lease_table.py' in name:
        return 'frozen_legacy_baseline_comparator'
    if 'results/lease_acquire_race/' in name:
        return 'lease_mechanism_measurement'
    if name.startswith('paper/') or name.endswith('.md'):
        return 'paper_or_research_record'
    return 'code_configuration_log_or_provenance'


def main() -> int:
    source_members, experiment_members = collect()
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
                    'bytes': len(data), 'crc32': f'{info.CRC:08x}', 'sha256': hashlib.sha256(data).hexdigest(),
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
                if row is None or row['bytes'] != len(data) or row['sha256'] != hashlib.sha256(data).hexdigest() or row['crc32'] != f'{info.CRC:08x}':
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
        'schema': 'v31-archive-member-manifest-audit-v1',
        'status': 'passed' if all(member_checks.values()) else 'failed', 'checks': member_checks,
        'check_counts': {'passed': sum(member_checks.values()), 'total': len(member_checks)},
        'rows': len(rows), 'errors': member_errors, 'manifest_sha256': sha(MEMBER_MANIFEST),
    }
    MEMBER_AUDIT.write_text(json.dumps(member_audit, ensure_ascii=False, indent=2, sort_keys=True) + '\n')

    with ZipFile(EXPERIMENT_ZIP) as archive:
        formal = json.loads(archive.read('experiments/results/lease_acquire_race/validation.json'))
        independent = json.loads(archive.read('experiments/results/lease_acquire_race/audit.json'))
        result_manifest_audit = json.loads(archive.read('experiments/results/lease_acquire_race/MANIFEST_AUDIT.json'))
        reproduction = json.loads(archive.read('experiments/results/v31_REPRODUCTION_MANIFEST.json'))
        baseline = json.loads(archive.read('experiments/results/lease_acquire_race_baseline/baseline.json'))
        failure = json.loads(archive.read('experiments/results/lease_acquire_race_failed_01/FORMAL_FAILURE_01.json'))
        failed_audit = json.loads(archive.read('experiments/results/lease_acquire_race/audit_failed_01.json'))
        raw_workers = [json.loads(line) for line in archive.read('experiments/results/lease_acquire_race/concurrent-runs.jsonl').decode().splitlines() if line.strip()]
        names = set(archive.namelist())
    pdf = pymupdf.open(ROOT / 'paper/main.pdf')
    pdf_audit = json.loads((ROOT / 'paper/.preview/v31_audit.json').read_text())
    visual = json.loads((ROOT / 'paper/.preview/v31_visual_review.json').read_text())
    semantic_checks = {
        'formal_136_in_archive': formal['status'] == 'passed' and formal['checks_passed'] == formal['checks_total'] == 136,
        'independent_42_in_archive': independent['status'] == 'passed' and independent['checks_passed'] == independent['checks_total'] == 42,
        'result_manifest_audit_passed': result_manifest_audit['status'] == 'passed',
        'raw_288_workers_unique_tokens': len(raw_workers) == 288 and all(row.get('status') == 'completed' and row.get('returncode') == 0 for row in raw_workers) and len({row['token'] for row in raw_workers}) == 288,
        'legacy_baseline_preserved': baseline['concurrent']['worker_processes'] == 192 and baseline['concurrent']['completed'] == 9 and baseline['concurrent']['errors'] == 183,
        'failed_attempt_preserved_excluded': failure['completed_worker_receipts'] == 27 and failure['missing_worker_receipts_at_cancellation'] == 21 and failure['excluded_from_formal_counts'] is True and failure['validation_json_written'] is False,
        'failed_audit_preserved': failed_audit['checks_passed'] == 41 and failed_audit['checks_total'] == 42 and failed_audit['status'] == 'failed',
        'formal_and_failed_raw_directories_present': any(name.startswith('experiments/results/lease_acquire_race/concurrent/') for name in names) and any(name.startswith('experiments/results/lease_acquire_race_failed_01/concurrent/') for name in names),
        'real_agent_results_null': all(value is None for value in reproduction['real_agent_results'].values()) and all(value is None for value in reproduction['real_agent_cost_results'].values()),
        'execution_not_ready': reproduction['execution_readiness']['confirmatory_execution_ready'] is False,
        'pdf_45_pages': len(pdf) == 45,
        'pdf_audit_19_passed': pdf_audit['passed'] == pdf_audit['total'] == 19 and all(item['pass'] for item in pdf_audit['checks']),
        'visual_review_passed': visual['overall_pass'] is True and [item['page'] for item in visual['pages']] == [1, 10, 40, 41, 42],
        'member_audit_passed': member_audit['status'] == 'passed',
    }
    package_audit = {
        'schema': 'v31-package-semantic-audit-v1', 'status': 'passed' if all(semantic_checks.values()) else 'failed',
        'checks': semantic_checks, 'check_counts': {'passed': sum(semantic_checks.values()), 'total': len(semantic_checks)},
        'archives': {
            archive_id: {'path': path.name, 'members': len(source_members) if archive_id == 'source' else len(experiment_members),
                         'bytes': path.stat().st_size, 'sha256': sha(path)}
            for archive_id, path in archives.items()
        },
        'evidence_boundary': 'Packages contain lease mechanism, frozen legacy/failure and paper records; no real-Agent result is present.',
        'audited_at': datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),
    }
    PACKAGE_AUDIT.write_text(json.dumps(package_audit, ensure_ascii=False, indent=2, sort_keys=True) + '\n')
    checksum_paths = [
        DELIVERY_PDF, ROOT / 'paper/main.tex', ROOT / 'paper/references.bib',
        ROOT / '论文初稿_零配合多Agent写时协调.md', ROOT / 'experiments/results/MILESTONE_v31.md',
        ROOT / 'experiments/results/v31_REPRODUCTION_MANIFEST.json',
        ROOT / 'experiments/results/lease_acquire_race/validation.json',
        ROOT / 'experiments/results/lease_acquire_race/audit.json',
        ROOT / 'experiments/results/lease_acquire_race_baseline/baseline.json',
        ROOT / 'experiments/results/lease_acquire_race_failed_01/FORMAL_FAILURE_01.json',
        ROOT / 'experiments/results/lease_acquire_race/ARTIFACT_MANIFEST.jsonl',
        ROOT / 'experiments/results/lease_acquire_race/MANIFEST_AUDIT.json',
        ROOT / 'paper/.preview/v31_audit.json', ROOT / 'paper/.preview/v31_visual_review.json',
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
