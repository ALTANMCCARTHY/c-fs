#!/usr/bin/env python3
"""Independently audit the v0.30 adversarial result and reproduction manifests."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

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


def main() -> int:
    rows = [json.loads(line) for line in MANIFEST.read_text().splitlines() if line.strip()]
    by_path = {row['path']: row for row in rows}
    expected = {
        path.relative_to(ROOT).as_posix(): path
        for path in RESULT.rglob('*') if path.is_file() and path not in {MANIFEST, AUDIT}
    }
    missing = sorted(set(by_path) - set(expected))
    omitted = sorted(set(expected) - set(by_path))
    mismatches = []
    for name, row in by_path.items():
        path = expected.get(name)
        if path is None:
            continue
        actual_hash = sha(path)
        if row['bytes'] != path.stat().st_size or row['sha256'] != actual_hash:
            mismatches.append(name)
    reproduction = json.loads(REPRO.read_text())
    revalidation_errors = []
    for item in reproduction['key_artifacts'].values():
        if sha(ROOT / item['path']) != item['sha256']:
            revalidation_errors.append(item['path'])
    for group in ('source_code', 'logs'):
        for name, recorded in reproduction[group].items():
            if sha(ROOT / name) != recorded:
                revalidation_errors.append(name)
    for item in reproduction['paper'].values():
        if sha(ROOT / item['path']) != item['sha256']:
            revalidation_errors.append(item['path'])
    formal = json.loads((RESULT / 'validation.json').read_text())
    independent = json.loads((RESULT / 'audit.json').read_text())
    normalized = [json.loads(line) for line in (RESULT / 'mechanism-normalized.jsonl').read_text().splitlines() if line.strip()]
    checks = {
        'manifest_rows_unique': len(by_path) == len(rows),
        'no_missing_files': not missing,
        'no_omitted_files': not omitted,
        'all_member_hashes_and_sizes_match': not mismatches,
        'all_rows_not_real_agent': all(row['real_agent_evidence'] is False for row in rows),
        'formal_126': formal['all_checks'] and formal['check_counts'] == {'passed': 126, 'total': 126},
        'independent_36': independent['all_checks'] and independent['check_counts'] == {'passed': 36, 'total': 36},
        'normalized_36_unique_runs': len(normalized) == 36 and len({row['run_id'] for row in normalized}) == 36,
        'reproduction_hashes_match': not revalidation_errors,
        'failure_attempt_excluded': reproduction['failed_formal_attempt']['raw_runs'] == 36 and
                                    reproduction['failed_formal_attempt']['excluded_from_formal_statistics'] is True,
        'real_agent_null': all(value is None for value in reproduction['real_agent_results'].values()) and
                           all(value is None for value in reproduction['real_agent_cost_results'].values()),
        'execution_not_ready': reproduction['execution_readiness']['confirmatory_execution_ready'] is False,
    }
    audit = {
        'schema': 'v30-adversarial-independent-manifest-audit-v1',
        'status': 'passed' if all(checks.values()) else 'failed',
        'checks': checks,
        'check_counts': {'passed': sum(checks.values()), 'total': len(checks)},
        'manifest_rows': len(rows),
        'manifest_sha256': sha(MANIFEST),
        'reproduction_manifest_sha256': sha(REPRO),
        'missing_files': missing, 'omitted_files': omitted,
        'member_mismatches': mismatches, 'reproduction_mismatches': sorted(set(revalidation_errors)),
        'evidence_scope': 'Independent disk/hash audit; does not convert local-process adapter evidence into real-Agent evidence.',
        'real_agent_results': reproduction['real_agent_results'],
        'real_agent_cost_results': reproduction['real_agent_cost_results'],
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2, sort_keys=True) + '\n')
    print(json.dumps(audit, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if audit['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
