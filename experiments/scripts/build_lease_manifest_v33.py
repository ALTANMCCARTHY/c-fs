#!/usr/bin/env python3
"""Build member-level and reproduction manifests for v0.33 overflow evidence."""
from __future__ import annotations
import hashlib
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
RESULT = ROOT / 'experiments/results/lease_crossowner_overflow'
MANIFEST = RESULT / 'ARTIFACT_MANIFEST.jsonl'
AUDIT = RESULT / 'MANIFEST_AUDIT.json'
REPRO = ROOT / 'experiments/results/v33_REPRODUCTION_MANIFEST.json'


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
    if formal['status'] != 'passed' or formal['checks_passed'] != 495 or formal['checks_total'] != 495:
        raise RuntimeError('formal 495/495 gate is not satisfied')
    if independent['status'] != 'passed' or independent['checks_passed'] != 38 or independent['checks_total'] != 38:
        raise RuntimeError('independent 38/38 gate is not satisfied')

    def entry(path: Path) -> dict:
        relative = path.relative_to(ROOT).as_posix()
        tier = ('isolated_propagation_candidate_mechanism' if '/propagation/' in relative
                else 'moa1_union_overflow_mechanism_measurement')
        return {'path': relative, 'bytes': path.stat().st_size, 'sha256': sha(path),
                'evidence_tier': tier, 'real_agent_evidence': False}

    rows = [entry(path) for path in sorted(RESULT.rglob('*'))
            if path.is_file() and path not in {MANIFEST, AUDIT}]
    MANIFEST.write_text(''.join(json.dumps(row, sort_keys=True) + '\n' for row in rows))

    source_paths = [
        'experiments/cfs/symbol/writegate_symbol_crossowner.c',
        'experiments/cfs/symbol/writegate_symbol_crossowner.so',
        'experiments/tests/fixtures/crossowner_v31/writegate_symbol.c',
        'experiments/tests/fixtures/crossowner_v31/writegate_symbol.so',
        'experiments/pipeline/lease_crossowner_overflow.py',
        'experiments/pipeline/lease_crossowner_overflow_audit.py',
        'experiments/tests/test_lease_crossowner_overflow.py',
        'experiments/scripts/build_lease_manifest_v33.py',
        'experiments/scripts/audit_lease_manifest_v33.py',
        'experiments/scripts/package_v33.py',
        'paper/audit_v33.py',
    ]
    log_paths = [
        'experiments/campaign/logs/overflow-dev-01.log',
        'experiments/campaign/logs/overflow-dev-02.log',
        'experiments/campaign/logs/overflow-formal-01.log',
        'experiments/campaign/logs/overflow-audit-01.log',
        'experiments/campaign/logs/overflow-tests-01.log',
        'experiments/campaign/logs/full-suite-38.log',
        'experiments/campaign/logs/paper-v33-build-01.log',
        'experiments/campaign/logs/paper-v33-build-02.log',
        'experiments/campaign/logs/paper-v33-audit-02.log',
    ]
    missing = [path for path in source_paths + log_paths if not (ROOT / path).is_file()]
    if missing:
        raise FileNotFoundError(missing)
    frozen_variants = {}
    for name, item in formal['metadata']['original_legacy_hashes'].items():
        frozen_variants[name] = {'path': item['path'], 'sha256': item['sha256']}
    reproduction = {
        'schema': 'v33-moa1-overflow-reproduction-manifest-v1',
        'created_at': datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),
        'version': 'v0.33', 'seed': 20261208,
        'formal_result': {
            'core_blocks': 12, 'path_blocks': 4, 'symbol_buffer_bytes': 1024,
            'exact_fit_symbol_bytes': 1023, 'overflow_tail_symbol_bytes': 1031,
            'overflow_noncontract_symbol_bytes': 1087,
            'main_raw_writes': 224, 'main_writes_per_arm': 112,
            'isolated_candidate_writes': 12, 'total_real_writes': 236,
            'write_paths': formal['write_paths'],
            'moa1': formal['moa1'], 'baseline_sensitivity_ablation': formal['baseline_ablation'],
            'validation_checks': '495/495', 'independent_audit_checks': '38/38',
            'dedicated_tests': '8/8', 'full_regression': '197/197', 'full_regression_seconds': 128.049,
            'performance_endpoint': None,
        },
        'key_artifacts': {path.name: artifact(path) for path in [
            RESULT / 'PREREGISTRATION.json', RESULT / 'validation.json', RESULT / 'audit.json',
            RESULT / 'runs.jsonl', RESULT / 'propagation-runs.jsonl', MANIFEST,
        ]},
        'source_code': {path: sha(ROOT / path) for path in source_paths},
        'logs': {path: sha(ROOT / path) for path in log_paths},
        'frozen_gates': {
            'stable_source': artifact(ROOT / 'experiments/cfs/symbol/writegate_symbol.c'),
            'stable_binary': artifact(ROOT / 'experiments/cfs/symbol/writegate_symbol.so'),
            'moa1_source': artifact(ROOT / 'experiments/cfs/symbol/writegate_symbol_crossowner.c'),
            'moa1_binary': artifact(ROOT / 'experiments/cfs/symbol/writegate_symbol_crossowner.so'),
        },
        'frozen_variants': frozen_variants,
        'propagation_candidates': {
            'promoted': False, 'writes': 12, 'variants': [c['variant'] for c in formal['propagation']['candidates']],
            'boundary': formal['propagation']['boundary'],
            'candidates': formal['propagation']['candidates'],
        },
        'paper': {
            'pdf': {**artifact(ROOT / 'paper/main.pdf'), 'pages': 48},
            'tex': artifact(ROOT / 'paper/main.tex'),
            'chinese': artifact(ROOT / '论文初稿_零配合多Agent写时协调.md'),
            'machine_audit': artifact(ROOT / 'paper/.preview/v33_audit.json'),
            'visual_review': artifact(ROOT / 'paper/.preview/v33_visual_review.json'),
            'figure_png': artifact(ROOT / 'paper/figures/fig20_crossowner_scale.png'),
            'figure_svg': artifact(ROOT / 'paper/figures/fig20_crossowner_scale.svg'),
            'figure_data': artifact(ROOT / 'paper/figures/fig20_crossowner_scale.data.json'),
            'figure_export': artifact(ROOT / 'paper/figures/fig20_crossowner_scale.export.json'),
        },
        'milestone': artifact(ROOT / 'experiments/results/MILESTONE_v33.md'),
        'development_probes': {
            'probe_01_strict_c11_failed': artifact(ROOT / 'experiments/results/lease_crossowner_overflow_dev_01/validation.json'),
            'probe_02_gnu11_passed_103': artifact(ROOT / 'experiments/results/lease_crossowner_overflow_dev_02/validation.json'),
        },
        'manifest_audit_path': AUDIT.relative_to(ROOT).as_posix(),
        'execution_readiness': {'confirmatory_execution_ready': False, 'credentials': False, 'container_runtime': False},
        'real_agent_results': {key: None for key in ('CIR_A', 'CIR_B', 'CIR_C', 'CIR_D', 'Delta', 'Pi', 'Pi_obs')},
        'real_agent_cost_results': {key: None for key in ('wall', 'tail', 'throughput', 'tokens')},
        'evidence_boundary': 'MOA1 real-writer boundary measurements and isolated propagation mechanism probes only. No promotion to stable/persistent/WGR2/refmap, no full propagation regression, no repository-write fencing, no real-Agent result, and no zero-overhead claim.',
    }
    REPRO.write_text(json.dumps(reproduction, ensure_ascii=False, indent=2, sort_keys=True) + '\n')
    print(json.dumps({'manifest_rows': len(rows), 'manifest': str(MANIFEST), 'reproduction': str(REPRO),
                      'chinese_sha256': reproduction['paper']['chinese']['sha256']}, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
