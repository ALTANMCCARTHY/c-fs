#!/usr/bin/env python3
"""Build a single ACK5 source+declared-fixture archive without staging another fixture tree."""
from __future__ import annotations

import ast
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT.parent
ALIAS = Path('/tmp/ack5-frozen-fixture-alias-attempt03')
SOURCE_ZIP = ROOT / 'results/ast_source_propagation_ack5/ACK5_INTEGRATED_SOURCE.zip'
FIXTURE_MANIFEST = ROOT / 'results/ast_ack5_cold_reproduction/attempt03/FIXTURE_ALIAS_MANIFEST.jsonl'
RUNNER = ROOT / 'pipeline/ack5_self_contained_runner_v2.py'
README = ROOT / 'pipeline/ack5_self_contained_README_v2.md'
OUT = ROOT / 'results/ast_ack5_self_contained/attempt02'
ZIP_PATH = OUT / 'ACK5_SELF_CONTAINED_COLD.zip'
EXPECTED_SOURCE = 'eae7497076413ad96ba39c613badba2ff719de335a160bea87370b921e979ccb'
EXPECTED_FIXTURE_MANIFEST = 'f3f4408bed0eebeb1c5f859650b9a22316cf2f2bb690397f02a9ee09c2832392'
FROZEN_CURRENT = {
    'experiments/cfs/symbol/symbol_diff.py': '02ef442de6384dc65b1bb175c3aa80e26de80673766d139f117f2a8ba91729d4',
    'experiments/cfs/symbol/symbol_diff_ack5.py': 'a45aab2bdb53705a4e3a2a9681feaffbc1e53a9c9684818758a8366762b422f1',
    'experiments/results/ast_source_propagation_ack5/ACK5_INTEGRATED_SOURCE.zip': EXPECTED_SOURCE,
    'paper/main.pdf': 'd2277801235956646659c37faab232b799cbb1e9fa15d4f178c5dfcdb7883152',
    'paper/main.tex': '1974bc880c145b98536cc5f0b0cf20fb32f83c320d4ac18a6e16f098a1c6dadb',
    '论文初稿_零配合多Agent写时协调.md': '932b491f0dd0145c79d405d29b74c299ed25d4e458b052deca52066b8af7be39',
}
FIXED_ZIP_TIME = (2026, 12, 10, 0, 0, 0)


def now():
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def zip_info(name):
    info = zipfile.ZipInfo(name, FIXED_ZIP_TIME)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.create_system = 3
    info.external_attr = 0o100644 << 16
    return info


def add_file(zf, source, arcname, evidence_class):
    source = Path(source)
    h = hashlib.sha256()
    size = 0
    with source.open('rb') as src, zf.open(zip_info(arcname), 'w', force_zip64=True) as dst:
        for block in iter(lambda: src.read(1024 * 1024), b''):
            h.update(block)
            size += len(block)
            dst.write(block)
    return {'path': arcname, 'bytes': size, 'sha256': h.hexdigest(), 'evidence_class': evidence_class}


def main():
    if OUT.exists():
        raise SystemExit('output directory already exists; refusing to overwrite: ' + str(OUT))
    OUT.mkdir(parents=True)
    report_path = OUT / 'BUILD_REPORT.json'
    report = {
        'schema': 'ack5-self-contained-bundle-build-v2', 'started_at': now(), 'attempt': 2,
        'status': 'in_progress', 'seed': None, 'randomization': 'deterministic packaging; no stochastic experiment',
        'source_zip': str(SOURCE_ZIP), 'source_zip_sha256_expected': EXPECTED_SOURCE,
        'fixture_root': str(ALIAS), 'fixture_manifest': str(FIXTURE_MANIFEST),
        'new_formal_matrix_writes': 0, 'ack5_promoted': False, 'real_agent_results': None,
        'frozen_anchors_before': {rel: sha(PROJECT / rel) for rel in FROZEN_CURRENT},
    }
    def save():
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    save()
    try:
        if report['frozen_anchors_before'] != FROZEN_CURRENT:
            raise RuntimeError('current frozen anchor mismatch before packaging')
        prior_path = OUT.parent / 'attempt01/cold_run/COLD_RUN_REPORT.json'
        prior = json.loads(prior_path.read_text())
        if (prior.get('status'), prior.get('suite', {}).get('tests_run'), prior.get('suite', {}).get('failed_markers')) != ('failed', 233, 49):
            raise RuntimeError('attempt01 failure is absent or has an unexpected terminal state')
        report['prior_attempt01'] = {
            'status': prior['status'], 'tests_run': prior['suite']['tests_run'],
            'failed_markers': prior['suite']['failed_markers'],
            'cold_report_sha256': sha(prior_path),
            'root_cause': 'source overlay without full frozen-runtime materialization; missing results/configs/assets/provenance/repository metadata',
            'erased_or_rewritten': False,
        }
        ast.parse(RUNNER.read_text())
        if sha(SOURCE_ZIP) != EXPECTED_SOURCE or sha(FIXTURE_MANIFEST) != EXPECTED_FIXTURE_MANIFEST:
            raise RuntimeError('source ZIP or fixture manifest anchor mismatch')
        fixture_rows = [json.loads(x) for x in FIXTURE_MANIFEST.read_text().splitlines() if x]
        if len(fixture_rows) != 132262 or sum(r['bytes'] for r in fixture_rows) != 735086065:
            raise RuntimeError('fixture manifest count or byte total mismatch')
        credential_pattern = re.compile(r'(^|/)(\.env|\.netrc|\.npmrc|\.pypirc|credentials?|secrets?|id_rsa|id_ed25519|.*(?:cookie|token|password|passwd|api[_-]?key).*)$', re.I)
        credential_paths = [r['path'] for r in fixture_rows if credential_pattern.search(r['path'])]
        if credential_paths:
            raise RuntimeError('credential-like fixture paths refused: ' + repr(credential_paths[:20]))
        report['credential_path_precheck'] = {'pattern': credential_pattern.pattern, 'hits': credential_paths, 'passed': True}
        payload = []
        with zipfile.ZipFile(ZIP_PATH, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as zf:
            payload.append(add_file(zf, SOURCE_ZIP, 'source/ACK5_INTEGRATED_SOURCE.zip', 'frozen_integrated_source_archive'))
            for index, row in enumerate(fixture_rows, 1):
                rel = PurePosixPath(row['path'])
                if rel.is_absolute() or '..' in rel.parts:
                    raise RuntimeError('unsafe fixture path: ' + row['path'])
                src = ALIAS / row['path']
                if not src.is_file():
                    raise FileNotFoundError(src)
                packaged = add_file(zf, src, 'fixtures/' + row['path'], 'frozen_fixture_not_new_result')
                if packaged['bytes'] != row['bytes'] or packaged['sha256'] != row['sha256']:
                    raise RuntimeError('fixture source changed while packaging: ' + row['path'])
                payload.append(packaged)
                if index % 20000 == 0:
                    print(json.dumps({'fixture_files_packaged': index, 'of': len(fixture_rows)}), flush=True)
            payload.append(add_file(zf, FIXTURE_MANIFEST, 'FIXTURE_ALIAS_MANIFEST.jsonl', 'frozen_fixture_hash_ledger'))
            payload.append(add_file(zf, RUNNER, 'run_cold.py', 'standalone_cold_orchestration'))
            payload.append(add_file(zf, README, 'README.md', 'scope_and_execution_instructions'))
            manifest = {
                'schema': 'ack5-self-contained-source-fixture-bundle-v2', 'created_at': now(), 'attempt': 2,
                'runtime_materialization': 'full frozen runtime followed by ACK5 source overlay',
                'source_zip_sha256': EXPECTED_SOURCE, 'source_zip_members': 233,
                'fixture_files': len(fixture_rows), 'fixture_bytes': sum(r['bytes'] for r in fixture_rows),
                'fixture_manifest_sha256': EXPECTED_FIXTURE_MANIFEST,
                'original_project_mountpoint': str(PROJECT),
                'payload_files': len(payload), 'payload_bytes': sum(r['bytes'] for r in payload),
                'requirements': ['Linux user/mount namespaces', 'Python 3', 'GCC', 'recorded mountpoint must exist'],
                'source_only_self_contained_claimed': False,
                'evidence_boundary': 'source plus declared frozen fixtures; not source-only, promotion, a new formal matrix, or real-Agent evidence',
                'ack5_promoted': False, 'real_agent_results': None, 'files': payload,
            }
            manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2) + '\n').encode()
            with zf.open(zip_info('ACK5_SELF_CONTAINED_MANIFEST.json'), 'w', force_zip64=True) as dst:
                dst.write(manifest_bytes)
        (OUT / 'ACK5_SELF_CONTAINED_MANIFEST.json').write_bytes(manifest_bytes)
        shutil.copyfile(__file__, OUT / 'builder_snapshot.py')
        shutil.copyfile(RUNNER, OUT / 'cold_runner_snapshot.py')
        shutil.copyfile(README, OUT / 'README.md')
        with zipfile.ZipFile(ZIP_PATH) as zf:
            names = zf.namelist()
            if len(names) != len(payload) + 1 or len(set(names)) != len(names):
                raise RuntimeError('ZIP membership or duplicate-name check failed')
            if zf.read('ACK5_SELF_CONTAINED_MANIFEST.json') != manifest_bytes:
                raise RuntimeError('packaged manifest byte mismatch')
        report.update(status='built_pending_cold_validation', zip=str(ZIP_PATH),
                      zip_bytes=ZIP_PATH.stat().st_size, zip_sha256=sha(ZIP_PATH),
                      zip_members=len(payload) + 1, payload_files=len(payload),
                      manifest_sha256=hashlib.sha256(manifest_bytes).hexdigest(),
                      fixture_files=len(fixture_rows), fixture_bytes=sum(r['bytes'] for r in fixture_rows),
                      frozen_anchors_after={rel: sha(PROJECT / rel) for rel in FROZEN_CURRENT})
        report['frozen_anchors_unchanged'] = report['frozen_anchors_after'] == FROZEN_CURRENT
        if not report['frozen_anchors_unchanged']:
            raise RuntimeError('current frozen anchors changed during packaging')
        report['completed_at'] = now()
        save()
        print(json.dumps({k: report[k] for k in ('status', 'zip', 'zip_bytes', 'zip_sha256', 'zip_members',
                                                  'payload_files', 'fixture_files', 'manifest_sha256', 'completed_at')}, indent=2))
        return 0
    except Exception as exc:
        report.update(status='failed', completed_at=now(), error=f'{type(exc).__name__}: {exc}')
        save()
        raise


if __name__ == '__main__':
    raise SystemExit(main())
