#!/usr/bin/env python3
"""Independently audit the v0.31 lease result and reproduction manifests."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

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
        if path is not None and (row['bytes'] != path.stat().st_size or row['sha256'] != sha(path)):
            mismatches.append(name)

    reproduction = json.loads(REPRO.read_text())
    revalidation_errors = []

    def check_artifact(item: dict) -> None:
        if sha(ROOT / item['path']) != item['sha256']:
            revalidation_errors.append(item['path'])

    for item in reproduction['key_artifacts'].values():
        check_artifact(item)
    for group in ('source_code', 'logs'):
        for name, recorded in reproduction[group].items():
            if sha(ROOT / name) != recorded:
                revalidation_errors.append(name)
    for item in reproduction['paper'].values():
        check_artifact(item)
    check_artifact(reproduction['milestone'])
    check_artifact(reproduction['legacy_baseline']['summary'])
    check_artifact(reproduction['failed_formal_attempt']['summary'])
    check_artifact(reproduction['failed_formal_attempt']['diagnostic'])

    formal = json.loads((RESULT / 'validation.json').read_text())
    independent = json.loads((RESULT / 'audit.json').read_text())
    failed_audit = json.loads((RESULT / 'audit_failed_01.json').read_text())
    baseline = json.loads((ROOT / 'experiments/results/lease_acquire_race_baseline/baseline.json').read_text())
    failed = json.loads((ROOT / 'experiments/results/lease_acquire_race_failed_01/FORMAL_FAILURE_01.json').read_text())
    workers = [json.loads(line) for line in (RESULT / 'concurrent-runs.jsonl').read_text().splitlines() if line.strip()]
    baseline_workers = [json.loads(line) for line in (ROOT / 'experiments/results/lease_acquire_race_baseline/concurrent-runs.jsonl').read_text().splitlines() if line.strip()]
    checks = {
        'manifest_rows_unique': len(by_path) == len(rows),
        'no_missing_files': not missing,
        'no_omitted_files': not omitted,
        'all_member_hashes_and_sizes_match': not mismatches,
        'all_rows_not_real_agent': all(row['real_agent_evidence'] is False for row in rows),
        'formal_136': formal['status'] == 'passed' and formal['checks_passed'] == formal['checks_total'] == 136,
        'independent_42': independent['status'] == 'passed' and independent['checks_passed'] == independent['checks_total'] == 42,
        'raw_288_workers': len(workers) == 288 and all(row.get('status') == 'completed' and row.get('returncode') == 0 for row in workers),
        'raw_288_unique_tokens': len({row['token'] for row in workers}) == 288,
        'legacy_9_completed_183_fnf': len(baseline_workers) == 192 and
                                      baseline['concurrent']['completed'] == 9 and
                                      baseline['concurrent']['errors'] == 183 and
                                      sum(row.get('error_type') == 'FileNotFoundError' for row in baseline_workers) == 183,
        'formal01_excluded_27_21': failed['completed_worker_receipts'] == 27 and
                                    failed['missing_worker_receipts_at_cancellation'] == 21 and
                                    failed['status'] == 'infrastructure_timeout_and_cancelled' and
                                    failed['excluded_from_formal_counts'] is True and
                                    failed['validation_json_written'] is False,
        'failed_audit_preserved_41_42': failed_audit['checks_passed'] == 41 and failed_audit['checks_total'] == 42 and
                                        failed_audit['status'] == 'failed',
        'reproduction_hashes_match': not revalidation_errors,
        'real_agent_null': all(value is None for value in reproduction['real_agent_results'].values()) and
                           all(value is None for value in reproduction['real_agent_cost_results'].values()),
        'execution_not_ready': reproduction['execution_readiness']['confirmatory_execution_ready'] is False,
        'evidence_boundary_explicit': 'lease-table' in reproduction['evidence_boundary'] and
                                      'power-loss durability' in reproduction['evidence_boundary'],
    }
    audit = {
        'schema': 'v31-lease-independent-manifest-audit-v1',
        'status': 'passed' if all(checks.values()) else 'failed',
        'checks': checks,
        'check_counts': {'passed': sum(checks.values()), 'total': len(checks)},
        'manifest_rows': len(rows), 'manifest_sha256': sha(MANIFEST),
        'reproduction_manifest_sha256': sha(REPRO),
        'missing_files': missing, 'omitted_files': omitted,
        'member_mismatches': mismatches, 'reproduction_mismatches': sorted(set(revalidation_errors)),
        'evidence_scope': 'Independent disk/hash audit of lease mechanism results; no real-Agent evidence is created.',
        'real_agent_results': reproduction['real_agent_results'],
        'real_agent_cost_results': reproduction['real_agent_cost_results'],
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2, sort_keys=True) + '\n')
    print(json.dumps(audit, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if audit['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
