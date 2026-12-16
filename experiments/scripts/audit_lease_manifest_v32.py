#!/usr/bin/env python3
"""Independently audit v0.32 result, archive-input and reproduction hashes."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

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
        if not (ROOT / item['path']).is_file() or sha(ROOT / item['path']) != item['sha256']:
            revalidation_errors.append(item['path'])

    for item in reproduction['key_artifacts'].values():
        check_artifact(item)
    for group in ('source_code', 'logs'):
        for name, recorded in reproduction[group].items():
            if not (ROOT / name).is_file() or sha(ROOT / name) != recorded:
                revalidation_errors.append(name)
    for item in reproduction['paper'].values():
        check_artifact(item)
    for item in reproduction['frozen_gates'].values():
        check_artifact(item)
    check_artifact(reproduction['milestone'])
    check_artifact(reproduction['failed_formal_attempt']['summary'])
    for item in reproduction['development_probes'].values():
        check_artifact(item)

    formal = json.loads((RESULT / 'validation.json').read_text())
    independent = json.loads((RESULT / 'audit.json').read_text())
    failed = json.loads((ROOT / 'experiments/results/lease_cross_owner_scale_failed_01/FORMAL_FAILURE_01.json').read_text())
    raw = [json.loads(line) for line in (RESULT / 'runs.jsonl').read_text().splitlines() if line.strip()]
    arms = {}
    for label, arm in (('legacy', 'baseline'), ('moa1', 'crossowner')):
        arm_rows = [row for row in raw if row['arm'] == arm]
        arms[label] = {
            'true_reject': sum(row['expected'] == 'deny' and row['outcome'] == 'true_refusal' for row in arm_rows),
            'miss': sum(row['expected'] == 'deny' and row['outcome'] == 'missed_refusal' for row in arm_rows),
            'false_reject': sum(row['expected'] == 'admit' and row['outcome'] == 'false_refusal' for row in arm_rows),
            'correct_admit': sum(row['expected'] == 'admit' and row['outcome'] == 'correct_admission' for row in arm_rows),
            'infrastructure_error': sum(row['outcome'] == 'infrastructure_error' for row in arm_rows),
        }
    visual = json.loads((ROOT / 'paper/.preview/v32_visual_review.json').read_text())
    pdf_audit = json.loads((ROOT / 'paper/.preview/v32_audit.json').read_text())
    stable_c = ROOT / 'experiments/cfs/symbol/writegate_symbol.c'
    stable_so = ROOT / 'experiments/cfs/symbol/writegate_symbol.so'
    checks = {
        'manifest_rows_unique': len(by_path) == len(rows),
        'no_missing_files': not missing,
        'no_omitted_files': not omitted,
        'all_member_hashes_and_sizes_match': not mismatches,
        'all_rows_not_real_agent': all(row['real_agent_evidence'] is False for row in rows),
        'formal_286': formal['status'] == 'passed' and len(formal['checks']) == 286 and all(row['passed'] for row in formal['checks']),
        'independent_51': independent['status'] == 'passed' and independent['checks_passed'] == independent['checks_total'] == 51,
        'raw_520_and_per_arm_260': len(raw) == 520 and all(sum(row['arm'] == arm for row in raw) == 260 for arm in ('baseline', 'crossowner')),
        'legacy_24_148_0_88': arms['legacy'] == {'true_reject': 24, 'miss': 148, 'false_reject': 0,
                                                  'correct_admit': 88, 'infrastructure_error': 0},
        'moa1_172_0_0_88': arms['moa1'] == {'true_reject': 172, 'miss': 0, 'false_reject': 0,
                                               'correct_admit': 88, 'infrastructure_error': 0},
        'formal01_excluded_46_51': failed['status'] == 'excluded_mutable_ttl_evidence' and
                                    failed['independent_audit_02'] == '46/51 passed' and
                                    failed['excluded_from_final_counts'] is True,
        'stable_gate_unchanged': sha(stable_c) == 'fdc72f16400014dabe682c8cdb12afabe224710a30250367097eea7e1811cae9' and
                                  sha(stable_so) == '3e58d0312216b68aed7f97ab59394dbc479d79bf78dbc634a890a06569a1aab2',
        'reproduction_hashes_match': not revalidation_errors,
        'real_agent_null': all(value is None for value in reproduction['real_agent_results'].values()) and
                           all(value is None for value in reproduction['real_agent_cost_results'].values()),
        'execution_not_ready': reproduction['execution_readiness']['confirmatory_execution_ready'] is False,
        'pdf_and_visual_audits_passed': pdf_audit['passed'] == pdf_audit['total'] == 22 and
                                        visual['status'] == 'passed' and
                                        all(item['pass'] for item in visual['pages_reviewed']) and
                                        visual['standalone_figure_review']['pass'] is True and
                                        [item['page'] for item in visual['pages_reviewed']] == [1, 10, 11, 12, 41, 43, 44],
        'evidence_boundary_explicit': 'no real-Agent result' in reproduction['evidence_boundary'] and
                                      'no zero-overhead claim' in reproduction['evidence_boundary'],
    }
    audit = {
        'schema': 'v32-cross-owner-independent-manifest-audit-v1',
        'status': 'passed' if all(checks.values()) else 'failed',
        'checks': checks,
        'check_counts': {'passed': sum(checks.values()), 'total': len(checks)},
        'manifest_rows': len(rows), 'manifest_sha256': sha(MANIFEST),
        'reproduction_manifest_sha256': sha(REPRO),
        'missing_files': missing, 'omitted_files': omitted,
        'member_mismatches': mismatches, 'reproduction_mismatches': sorted(set(revalidation_errors)),
        'raw_outcome_recount': arms,
        'evidence_scope': 'Independent disk/hash and raw-outcome audit of MOA1 mechanism results; no real-Agent evidence is created.',
        'real_agent_results': reproduction['real_agent_results'],
        'real_agent_cost_results': reproduction['real_agent_cost_results'],
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2, sort_keys=True) + '\n')
    print(json.dumps(audit, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if audit['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
