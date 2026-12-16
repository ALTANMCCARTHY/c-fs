#!/usr/bin/env python3
"""Build a member-level manifest for the formal v0.30 adversarial C/D result."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
RESULT = ROOT / 'experiments/results/agent_channel_cd_adversarial'
MANIFEST = RESULT / 'ARTIFACT_MANIFEST.jsonl'
AUDIT = RESULT / 'MANIFEST_AUDIT.json'
REPRO = ROOT / 'experiments/results/v30_REPRODUCTION_MANIFEST.json'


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
        'evidence_tier': 'deterministic_local_process_adapter_plus_real_mechanism',
        'real_agent_evidence': False,
    }


def main() -> int:
    formal = json.loads((RESULT / 'validation.json').read_text())
    independent = json.loads((RESULT / 'audit.json').read_text())
    if formal['check_counts'] != {'passed': 126, 'total': 126} or not formal['all_checks']:
        raise RuntimeError('formal 126/126 gate is not satisfied')
    if independent['check_counts'] != {'passed': 36, 'total': 36} or not independent['all_checks']:
        raise RuntimeError('independent 36/36 gate is not satisfied')
    rows = [entry(path) for path in sorted(RESULT.rglob('*'))
            if path.is_file() and path not in {MANIFEST, AUDIT}]
    MANIFEST.write_text(''.join(json.dumps(row, sort_keys=True) + '\n' for row in rows))
    relative = lambda name: (RESULT / name).relative_to(ROOT).as_posix()
    source_paths = [
        'experiments/pipeline/agent_channel_cd_adversarial.py',
        'experiments/pipeline/agent_channel_cd_adversarial_audit.py',
        'experiments/tests/fixtures/matched_cd_adversarial_adapter.py',
        'experiments/tests/test_agent_channel_cd_adversarial.py',
        'experiments/pipeline/confirmatory_runner.py',
        'experiments/pipeline/agent_channel_adapters.py',
        'experiments/pipeline/agent_channel_live.py',
        'experiments/pipeline/agent_channel_cd.py',
    ]
    log_paths = [
        'experiments/campaign/logs/adversarial-cd-formal-01.log',
        'experiments/campaign/logs/adversarial-cd-formal-02.log',
        'experiments/campaign/logs/adversarial-cd-audit-01.log',
        'experiments/campaign/logs/full-suite-35.log',
        'experiments/campaign/logs/paper-v30-build-05.log',
    ]
    reproduction = {
        'schema': 'v30-adversarial-reproduction-manifest-v1',
        'created_at': datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),
        'version': 'v0.30', 'seed': 20261207, 'blocks': 12,
        'scenarios': ['stale_occ', 'concurrent_close', 'ttl', 'verdict_error'],
        'formal_result': {
            'runs': 36, 'local_processes': 72, 'source_events': 288,
            'requests': 144, 'verdicts_normal': 126, 'verdict_errors': 18,
            'traces': 144, 'matched_comparisons': 24, 'mechanism_mismatches': 0,
            'local_stale_eagain': 27, 'posthoc_reads': 48,
            'no_behavior_change_receipts': 48,
            'validation_checks': '126/126', 'independent_audit_checks': '36/36',
        },
        'key_artifacts': {
            name: {'path': relative(name), 'sha256': sha(RESULT / name)}
            for name in ('validation.json', 'audit.json', 'mechanism-normalized.jsonl', 'ARTIFACT_MANIFEST.jsonl')
        },
        'source_code': {path: sha(ROOT / path) for path in source_paths},
        'logs': {path: sha(ROOT / path) for path in log_paths},
        'paper': {
            'pdf': {'path': 'paper/main.pdf', 'sha256': sha(ROOT / 'paper/main.pdf'), 'pages': 44},
            'tex': {'path': 'paper/main.tex', 'sha256': sha(ROOT / 'paper/main.tex')},
            'chinese': {'path': '论文初稿_零配合多Agent写时协调.md', 'sha256': sha(ROOT / '论文初稿_零配合多Agent写时协调.md')},
        },
        'failed_formal_attempt': {
            'path': 'experiments/results/agent_channel_cd_adversarial_failed_01',
            'summary': 'experiments/results/agent_channel_cd_adversarial_failed_01/FORMAL_FAILURE_01.json',
            'summary_sha256': sha(ROOT / 'experiments/results/agent_channel_cd_adversarial_failed_01/FORMAL_FAILURE_01.json'),
            'raw_runs': 36, 'excluded_from_formal_statistics': True,
        },
        'manifest_audit_path': AUDIT.relative_to(ROOT).as_posix(),
        'execution_readiness': {'confirmatory_execution_ready': False, 'credentials': False, 'container_runtime': False},
        'real_agent_results': {key: None for key in ('CIR_A', 'CIR_B', 'CIR_C', 'CIR_D', 'Delta', 'Pi', 'Pi_obs')},
        'real_agent_cost_results': {key: None for key in ('wall', 'tail', 'throughput', 'tokens')},
        'evidence_boundary': 'Mechanism/local-process adapter only. Posthoc reads are not Agent uptake; stale EAGAIN is not a server AST verdict; TTL passthrough adds no verdict.',
    }
    REPRO.write_text(json.dumps(reproduction, ensure_ascii=False, indent=2, sort_keys=True) + '\n')
    print(json.dumps({'manifest_rows': len(rows), 'manifest': str(MANIFEST), 'reproduction': str(REPRO)}, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
