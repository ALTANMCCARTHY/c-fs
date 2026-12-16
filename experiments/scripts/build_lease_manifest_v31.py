#!/usr/bin/env python3
"""Build member-level and reproduction manifests for the v0.31 lease experiment."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
RESULT = ROOT / 'experiments/results/lease_acquire_race'
MANIFEST = RESULT / 'ARTIFACT_MANIFEST.jsonl'
AUDIT = RESULT / 'MANIFEST_AUDIT.json'
REPRO = ROOT / 'experiments/results/v31_REPRODUCTION_MANIFEST.json'


def sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def entry(path: Path) -> dict:
    return {
        'path': path.relative_to(ROOT).as_posix(),
        'bytes': path.stat().st_size,
        'sha256': sha(path),
        'evidence_tier': 'lease_mechanism_measurement',
        'real_agent_evidence': False,
    }


def main() -> int:
    formal = json.loads((RESULT / 'validation.json').read_text())
    independent = json.loads((RESULT / 'audit.json').read_text())
    if formal['status'] != 'passed' or formal['checks_passed'] != formal['checks_total'] or formal['checks_total'] != 136:
        raise RuntimeError('formal 136/136 gate is not satisfied')
    if independent['status'] != 'passed' or independent['checks_passed'] != independent['checks_total'] or independent['checks_total'] != 42:
        raise RuntimeError('independent 42/42 gate is not satisfied')
    rows = [entry(path) for path in sorted(RESULT.rglob('*'))
            if path.is_file() and path not in {MANIFEST, AUDIT}]
    MANIFEST.write_text(''.join(json.dumps(row, sort_keys=True) + '\n' for row in rows))

    def artifact(path: Path) -> dict:
        return {'path': path.relative_to(ROOT).as_posix(), 'sha256': sha(path)}

    source_paths = [
        'experiments/cfs/symbol/symbol_lease_table.py',
        'experiments/pipeline/symbol_gate.py',
        'experiments/pipeline/write_paths.py',
        'experiments/pipeline/lease_acquire_race.py',
        'experiments/pipeline/lease_acquire_race_audit.py',
        'experiments/tests/test_lease_acquire_race.py',
        'experiments/tests/fixtures/legacy_symbol_lease_table.py',
        'experiments/scripts/build_lease_manifest_v31.py',
        'experiments/scripts/audit_lease_manifest_v31.py',
        'experiments/scripts/package_v31.py',
    ]
    log_paths = [
        'experiments/campaign/logs/lease-acquire-race-baseline-01.log',
        'experiments/campaign/logs/lease-acquire-race-formal-01.log',
        'experiments/campaign/logs/lease-acquire-race-formal-02.log',
        'experiments/campaign/logs/lease-acquire-race-audit-01.log',
        'experiments/campaign/logs/lease-acquire-race-audit-02.log',
        'experiments/campaign/logs/lease-acquire-race-tests-01.log',
        'experiments/campaign/logs/full-suite-36.log',
        'paper/paper-v31-build-00-wrong-directory.log',
        'paper/paper-v31-build-01.log',
        'paper/paper-v31-build-02.log',
    ]
    reproduction = {
        'schema': 'v31-lease-mechanism-reproduction-manifest-v1',
        'created_at': datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),
        'version': 'v0.31', 'seed': 20261208,
        'formal_result': {
            'blocks': 12, 'workers_per_block': 24, 'workers': 288,
            'completed': 288, 'worker_errors': 0, 'unique_tokens': 288,
            'validation_checks': '136/136', 'independent_audit_checks': '42/42',
            'dedicated_tests': '8/8', 'full_regression': '181/181',
            'full_regression_seconds': 112.161,
        },
        'legacy_baseline': {
            'path': 'experiments/results/lease_acquire_race_baseline',
            'summary': artifact(ROOT / 'experiments/results/lease_acquire_race_baseline/baseline.json'),
            'blocks': 8, 'workers': 192, 'completed': 9,
            'file_not_found_errors': 183,
        },
        'key_artifacts': {
            path.name: artifact(path) for path in [
                RESULT / 'PREREGISTRATION.json', RESULT / 'FORMAL_02_PLAN.json',
                RESULT / 'validation.json', RESULT / 'audit.json',
                RESULT / 'concurrent-runs.jsonl', RESULT / 'audit_failed_01.json', MANIFEST,
            ]
        },
        'source_code': {path: sha(ROOT / path) for path in source_paths},
        'logs': {path: sha(ROOT / path) for path in log_paths},
        'paper': {
            'pdf': {**artifact(ROOT / 'paper/main.pdf'), 'pages': 45},
            'tex': artifact(ROOT / 'paper/main.tex'),
            'chinese': artifact(ROOT / '论文初稿_零配合多Agent写时协调.md'),
            'machine_audit': artifact(ROOT / 'paper/.preview/v31_audit.json'),
            'visual_review': artifact(ROOT / 'paper/.preview/v31_visual_review.json'),
        },
        'milestone': artifact(ROOT / 'experiments/results/MILESTONE_v31.md'),
        'failed_formal_attempt': {
            'path': 'experiments/results/lease_acquire_race_failed_01',
            'summary': artifact(ROOT / 'experiments/results/lease_acquire_race_failed_01/FORMAL_FAILURE_01.json'),
            'diagnostic': artifact(ROOT / 'experiments/results/lease_acquire_race_failed_01/FSYNC_DIAGNOSTIC.json'),
            'completed_receipts': 27, 'missing_receipts': 21,
            'validation_json_written': False, 'excluded_from_formal_statistics': True,
        },
        'failed_independent_audit': {
            'path': 'experiments/results/lease_acquire_race/audit_failed_01.json',
            'checks': '41/42', 'cause': 'auditor scratch/archive path normalization only',
            'formal_tsv_or_validation_changed': False,
        },
        'manifest_audit_path': AUDIT.relative_to(ROOT).as_posix(),
        'execution_readiness': {'confirmatory_execution_ready': False, 'credentials': False, 'container_runtime': False},
        'real_agent_results': {key: None for key in ('CIR_A', 'CIR_B', 'CIR_C', 'CIR_D', 'Delta', 'Pi', 'Pi_obs')},
        'real_agent_cost_results': {key: None for key in ('wall', 'tail', 'throughput', 'tokens')},
        'evidence_boundary': 'Lease mechanism measurements only. Fencing is scoped to lease-table compare-and-renew/delete; no repository-write fencing, power-loss durability or real-Agent result is claimed.',
    }
    REPRO.write_text(json.dumps(reproduction, ensure_ascii=False, indent=2, sort_keys=True) + '\n')
    print(json.dumps({'manifest_rows': len(rows), 'manifest': str(MANIFEST), 'reproduction': str(REPRO)}, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
