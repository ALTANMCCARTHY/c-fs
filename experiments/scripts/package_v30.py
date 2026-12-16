#!/usr/bin/env python3
"""Package and independently audit the v0.30 paper and adversarial experiment."""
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
SOURCE_ZIP = ROOT / 'CMU工作论文_v0.30_源码图件.zip'
EXPERIMENT_ZIP = ROOT / '零配合写时协调_v0.30_实验包.zip'
MEMBER_MANIFEST = ROOT / 'v0.30_ARTIFACT_MANIFEST.jsonl'
MEMBER_AUDIT = ROOT / 'v0.30_artifact_manifest_audit.json'
PACKAGE_AUDIT = ROOT / 'v0.30_package_audit.json'
CHECKSUMS = ROOT / 'v0.30_SHA256SUMS.txt'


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
        ROOT / 'experiments/results/MILESTONE_v30.md',
        ROOT / 'experiments/results/v30_REPRODUCTION_MANIFEST.json',
        ROOT / 'paper/.preview/v30_audit.json', ROOT / 'paper/.preview/v30_visual_review.json',
    }
    source.update(path for path in (ROOT / 'paper/figures').rglob('*') if eligible(path))
    source.update(path for path in (ROOT / 'paper/.preview').glob('v30_final_p*.png') if eligible(path))
    source.update(path for path in (ROOT / 'experiments/campaign/logs').glob('paper-v30-*.log') if eligible(path))
    source.update(path for path in (ROOT / 'experiments/scripts').glob('plot_*.py') if eligible(path))

    experiment = {
        ROOT / 'experiments/README.md', ROOT / 'experiments/TWO_WEEK_PLAN.md',
        ROOT / 'experiments/campaign/AGENT_BASELINE_MATRIX.md',
        ROOT / 'experiments/campaign/daily/2026-12-07.md', ROOT / 'experiments/campaign/daily/2026-12-08.md',
        ROOT / 'experiments/results/MILESTONE_v30.md', ROOT / 'experiments/results/v30_REPRODUCTION_MANIFEST.json',
        ROOT / 'experiments/provenance/SOURCE_REGISTRY.json', ROOT / 'experiments/provenance/ARTIFACT_MANIFEST.jsonl',
        ROOT / 'experiments/provenance/PROVENANCE_AUDIT.json', ROOT / 'experiments/provenance/PROVENANCE.md',
    }
    for directory in ('pipeline', 'tests', 'cfs', 'scripts', 'configs'):
        experiment.update(path for path in (ROOT / 'experiments' / directory).rglob('*') if eligible(path))
    for directory in (
        'results/agent_channel_cd_adversarial', 'results/agent_channel_cd_adversarial_failed_01',
        'results/agent_channel_cd_adversarial_dev_probe', 'results/agent_channel_cd_adversarial_ttl_probe_02',
    ):
        experiment.update(path for path in (ROOT / 'experiments' / directory).rglob('*') if eligible(path))
    for pattern in ('adversarial-cd-*.log', 'adversarial-v30-*.log'):
        experiment.update(path for path in (ROOT / 'experiments/campaign/logs').glob(pattern) if eligible(path))
    experiment.add(ROOT / 'experiments/campaign/logs/full-suite-35.log')
    missing = sorted(str(path) for path in source | experiment if not path.exists())
    if missing:
        raise FileNotFoundError(missing)
    return sorted(source), sorted(experiment)


def write_zip(path: Path, members: list[Path]) -> None:
    with ZipFile(path, 'w', compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for member in members:
            archive.write(member, member.relative_to(ROOT).as_posix())


def tier(name: str) -> str:
    if 'adversarial_failed_01' in name:
        return 'archived_failed_formal_attempt_excluded'
    if 'agent_channel_cd_adversarial_dev_probe' in name or 'ttl_probe_02' in name:
        return 'development_probe_excluded'
    if 'results/agent_channel_cd_adversarial/' in name:
        return 'deterministic_local_process_adapter_plus_real_mechanism'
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
        'schema': 'v30-archive-member-manifest-audit-v1',
        'status': 'passed' if all(member_checks.values()) else 'failed', 'checks': member_checks,
        'check_counts': {'passed': sum(member_checks.values()), 'total': len(member_checks)},
        'rows': len(rows), 'errors': member_errors, 'manifest_sha256': sha(MEMBER_MANIFEST),
    }
    MEMBER_AUDIT.write_text(json.dumps(member_audit, ensure_ascii=False, indent=2, sort_keys=True) + '\n')

    with ZipFile(EXPERIMENT_ZIP) as archive:
        formal = json.loads(archive.read('experiments/results/agent_channel_cd_adversarial/validation.json'))
        independent = json.loads(archive.read('experiments/results/agent_channel_cd_adversarial/audit.json'))
        result_manifest_audit = json.loads(archive.read('experiments/results/agent_channel_cd_adversarial/MANIFEST_AUDIT.json'))
        failure = json.loads(archive.read('experiments/results/agent_channel_cd_adversarial_failed_01/FORMAL_FAILURE_01.json'))
        names = set(archive.namelist())
    pdf = pymupdf.open(ROOT / 'CMU工作论文_零配合多Agent写时协调_v0.30.pdf')
    pdf_audit = json.loads((ROOT / 'paper/.preview/v30_audit.json').read_text())
    visual = json.loads((ROOT / 'paper/.preview/v30_visual_review.json').read_text())
    semantic_checks = {
        'formal_126_in_archive': formal['all_checks'] and formal['check_counts'] == {'passed': 126, 'total': 126},
        'independent_36_in_archive': independent['all_checks'] and independent['check_counts'] == {'passed': 36, 'total': 36},
        'result_manifest_audit_passed': result_manifest_audit['status'] == 'passed',
        'failed_attempt_preserved': failure['runs_present'] == 36 and failure['validation_json_written'] is False and 'excluded from formal equivalence statistics' in failure['raw_evidence_policy'],
        'formal_attempt_has_raw_runs': any(name.startswith('experiments/results/agent_channel_cd_adversarial/runs/') for name in names),
        'failed_attempt_has_raw_runs': any(name.startswith('experiments/results/agent_channel_cd_adversarial_failed_01/runs/') for name in names),
        'real_agent_results_null': all(value is None for value in formal['real_agent_results'].values()) and all(value is None for value in formal['real_agent_cost_results'].values()),
        'execution_not_ready': formal['execution_readiness']['confirmatory_execution_ready'] is False,
        'pdf_44_pages': len(pdf) == 44,
        'pdf_audit_passed': pdf_audit['status'] == 'passed' and all(pdf_audit['checks'].values()),
        'visual_review_passed': visual['status'] == 'passed' and visual['reviewed_pages'] == [1, 35, 39, 40, 41],
        'member_audit_passed': member_audit['status'] == 'passed',
    }
    package_audit = {
        'schema': 'v30-package-semantic-audit-v1', 'status': 'passed' if all(semantic_checks.values()) else 'failed',
        'checks': semantic_checks, 'check_counts': {'passed': sum(semantic_checks.values()), 'total': len(semantic_checks)},
        'archives': {
            archive_id: {'path': path.name, 'members': len(source_members) if archive_id == 'source' else len(experiment_members),
                         'bytes': path.stat().st_size, 'sha256': sha(path)}
            for archive_id, path in archives.items()
        },
        'evidence_boundary': 'Packages contain mechanism/local-process adapter, development/failure and paper records; no real-Agent result is present.',
        'audited_at': datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),
    }
    PACKAGE_AUDIT.write_text(json.dumps(package_audit, ensure_ascii=False, indent=2, sort_keys=True) + '\n')
    checksum_paths = [
        ROOT / 'CMU工作论文_零配合多Agent写时协调_v0.30.pdf', ROOT / 'paper/main.tex', ROOT / 'paper/references.bib',
        ROOT / '论文初稿_零配合多Agent写时协调.md', ROOT / 'experiments/results/MILESTONE_v30.md',
        ROOT / 'experiments/results/v30_REPRODUCTION_MANIFEST.json',
        ROOT / 'experiments/results/agent_channel_cd_adversarial/validation.json',
        ROOT / 'experiments/results/agent_channel_cd_adversarial/audit.json',
        ROOT / 'experiments/results/agent_channel_cd_adversarial/ARTIFACT_MANIFEST.jsonl',
        ROOT / 'experiments/results/agent_channel_cd_adversarial/MANIFEST_AUDIT.json',
        ROOT / 'paper/.preview/v30_audit.json', ROOT / 'paper/.preview/v30_visual_review.json',
        SOURCE_ZIP, EXPERIMENT_ZIP, MEMBER_MANIFEST, MEMBER_AUDIT, PACKAGE_AUDIT,
    ]
    CHECKSUMS.write_text(''.join(f'{sha(path)}  {path.relative_to(ROOT).as_posix()}\n' for path in checksum_paths))
    result = {
        'status': 'passed' if member_audit['status'] == package_audit['status'] == 'passed' else 'failed',
        'source_members': len(source_members), 'experiment_members': len(experiment_members), 'manifest_rows': len(rows),
        'member_audit': member_audit['check_counts'], 'package_audit': package_audit['check_counts'],
        'source_zip_sha256': sha(SOURCE_ZIP), 'experiment_zip_sha256': sha(EXPERIMENT_ZIP),
        'checksums': str(CHECKSUMS),
    }
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
