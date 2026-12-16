#!/usr/bin/env python3
"""Build member-level and reproduction manifests for the v0.32 MOA1 experiment."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
RESULT = ROOT / 'experiments/results/lease_cross_owner_scale'
MANIFEST = RESULT / 'ARTIFACT_MANIFEST.jsonl'
AUDIT = RESULT / 'MANIFEST_AUDIT.json'
REPRO = ROOT / 'experiments/results/v32_REPRODUCTION_MANIFEST.json'


def sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def artifact(path: Path) -> dict:
    return {'path': path.relative_to(ROOT).as_posix(), 'sha256': sha(path)}


def main() -> int:
    formal = json.loads((RESULT / 'validation.json').read_text())
    independent = json.loads((RESULT / 'audit.json').read_text())
    checks = {row['id']: row['passed'] for row in formal['checks']}
    if formal['status'] != 'passed' or len(checks) != 286 or not all(checks.values()):
        raise RuntimeError('formal 286/286 gate is not satisfied')
    if independent['status'] != 'passed' or independent['checks_passed'] != independent['checks_total'] or independent['checks_total'] != 51:
        raise RuntimeError('independent 51/51 gate is not satisfied')

    def entry(path: Path) -> dict:
        return {
            'path': path.relative_to(ROOT).as_posix(),
            'bytes': path.stat().st_size,
            'sha256': sha(path),
            'evidence_tier': 'cross_owner_lease_mechanism_measurement',
            'real_agent_evidence': False,
        }

    rows = [entry(path) for path in sorted(RESULT.rglob('*'))
            if path.is_file() and path not in {MANIFEST, AUDIT}]
    MANIFEST.write_text(''.join(json.dumps(row, sort_keys=True) + '\n' for row in rows))

    source_paths = [
        'experiments/cfs/symbol/writegate_symbol_crossowner.c',
        'experiments/cfs/symbol/writegate_symbol_crossowner.so',
        'experiments/tests/fixtures/crossowner_v31/writegate_symbol.c',
        'experiments/tests/fixtures/crossowner_v31/writegate_symbol.so',
        'experiments/pipeline/lease_cross_owner_scale.py',
        'experiments/pipeline/lease_cross_owner_scale_audit.py',
        'experiments/tests/test_lease_cross_owner_scale.py',
        'experiments/scripts/build_lease_manifest_v32.py',
        'experiments/scripts/audit_lease_manifest_v32.py',
        'experiments/scripts/package_v32.py',
        'paper/make_fig20_crossowner.py',
        'paper/audit_v32.py',
    ]
    log_paths = [
        'experiments/campaign/logs/crossowner-gate-build-01.log',
        'experiments/campaign/logs/crossowner-dev-probe-01.log',
        'experiments/campaign/logs/crossowner-formal-01.log',
        'experiments/campaign/logs/crossowner-audit-01.log',
        'experiments/campaign/logs/crossowner-audit-02.log',
        'experiments/campaign/logs/crossowner-ttl-snapshot-probe-01.log',
        'experiments/campaign/logs/crossowner-formal-02.log',
        'experiments/campaign/logs/crossowner-audit-03.log',
        'experiments/campaign/logs/crossowner-tests-01.log',
        'experiments/campaign/logs/full-suite-37.log',
        'experiments/campaign/logs/fig20-crossowner-build-01.log',
        'experiments/campaign/logs/fig20-crossowner-build-02.log',
        'experiments/campaign/logs/paper-v32-build-01.log',
        'experiments/campaign/logs/paper-v32-build-02.log',
        'experiments/campaign/logs/paper-v32-build-03-full.log',
        'experiments/campaign/logs/paper-v32-build-03.log',
    ]
    missing = [path for path in source_paths + log_paths if not (ROOT / path).is_file()]
    if missing:
        raise FileNotFoundError(missing)

    reproduction = {
        'schema': 'v32-cross-owner-lease-reproduction-manifest-v1',
        'created_at': datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),
        'version': 'v0.32', 'seed': 20261208, 'resamples': 10000,
        'formal_result': {
            'scale_blocks': 12, 'ttl_blocks': 4, 'scales': [1, 2, 4, 8, 16, 32, 64],
            'raw_writes': 520, 'writes_per_arm': 260, 'expected_reject_per_arm': 172,
            'expected_admit_per_arm': 88, 'paired_performance_blocks': 84,
            'legacy': {'true_reject': 24, 'false_reject': 0, 'miss': 148, 'correct_admit': 88,
                       'infrastructure_error': 0, 'miss_rate': 148 / 172},
            'moa1': {'true_reject': 172, 'false_reject': 0, 'miss': 0, 'correct_admit': 88,
                     'infrastructure_error': 0, 'miss_rate': 0.0},
            'paired_miss_rate_difference': formal['analysis']['primary_safety']['effect'],
            'paired_miss_rate_ci95': formal['analysis']['primary_safety']['ci95_percentile'],
            'sign_flip_p': formal['analysis']['primary_safety']['p_two_sided'],
            'validation_checks': '286/286', 'independent_audit_checks': '51/51',
            'dedicated_tests': '8/8', 'full_regression': '189/189',
            'full_regression_seconds': 114.863,
        },
        'key_artifacts': {
            path.name: artifact(path) for path in [
                RESULT / 'PREREGISTRATION.json', RESULT / 'FORMAL_02_PLAN.json',
                RESULT / 'validation.json', RESULT / 'audit.json', RESULT / 'runs.jsonl', MANIFEST,
            ]
        },
        'source_code': {path: sha(ROOT / path) for path in source_paths},
        'logs': {path: sha(ROOT / path) for path in log_paths},
        'frozen_gates': {
            'stable_source': artifact(ROOT / 'experiments/cfs/symbol/writegate_symbol.c'),
            'stable_binary': artifact(ROOT / 'experiments/cfs/symbol/writegate_symbol.so'),
            'moa1_source': artifact(ROOT / 'experiments/cfs/symbol/writegate_symbol_crossowner.c'),
            'moa1_binary': artifact(ROOT / 'experiments/cfs/symbol/writegate_symbol_crossowner.so'),
        },
        'paper': {
            'pdf': {**artifact(ROOT / 'paper/main.pdf'), 'pages': 47},
            'tex': artifact(ROOT / 'paper/main.tex'),
            'chinese': artifact(ROOT / '论文初稿_零配合多Agent写时协调.md'),
            'machine_audit': artifact(ROOT / 'paper/.preview/v32_audit.json'),
            'visual_review': artifact(ROOT / 'paper/.preview/v32_visual_review.json'),
            'figure_png': artifact(ROOT / 'paper/figures/fig20_crossowner_scale.png'),
            'figure_svg': artifact(ROOT / 'paper/figures/fig20_crossowner_scale.svg'),
            'figure_data': artifact(ROOT / 'paper/figures/fig20_crossowner_scale.data.json'),
            'figure_export': artifact(ROOT / 'paper/figures/fig20_crossowner_scale.export.json'),
        },
        'milestone': artifact(ROOT / 'experiments/results/MILESTONE_v32.md'),
        'failed_formal_attempt': {
            'path': 'experiments/results/lease_cross_owner_scale_failed_01',
            'summary': artifact(ROOT / 'experiments/results/lease_cross_owner_scale_failed_01/FORMAL_FAILURE_01.json'),
            'status': 'excluded_mutable_ttl_evidence', 'independent_audit': '46/51',
            'excluded_from_formal_statistics': True, 'raw_directory_preserved': True,
        },
        'development_probes': {
            'probe_01': artifact(ROOT / 'experiments/results/lease_cross_owner_scale_dev_01/probe-runs.jsonl'),
            'probe_02': artifact(ROOT / 'experiments/results/lease_cross_owner_scale_dev_02/probe-runs.jsonl'),
        },
        'manifest_audit_path': AUDIT.relative_to(ROOT).as_posix(),
        'execution_readiness': {'confirmatory_execution_ready': False, 'credentials': False, 'container_runtime': False},
        'real_agent_results': {key: None for key in ('CIR_A', 'CIR_B', 'CIR_C', 'CIR_D', 'Delta', 'Pi', 'Pi_obs')},
        'real_agent_cost_results': {key: None for key in ('wall', 'tail', 'throughput', 'tokens')},
        'evidence_boundary': 'Fresh-gate MOA1 mechanism measurements only. No promotion to stable/persistent/WGR2/refmap, no repository-write fencing, no real-Agent result, and no zero-overhead claim.',
    }
    REPRO.write_text(json.dumps(reproduction, ensure_ascii=False, indent=2, sort_keys=True) + '\n')
    print(json.dumps({'manifest_rows': len(rows), 'manifest': str(MANIFEST), 'reproduction': str(REPRO),
                      'chinese_sha256': reproduction['paper']['chinese']['sha256']}, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
