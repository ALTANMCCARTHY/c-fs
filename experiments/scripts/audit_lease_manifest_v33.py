#!/usr/bin/env python3
"""Independently audit v0.33 result, reproduction and frozen-variant hashes."""
from __future__ import annotations
import hashlib
import json
from collections import Counter
from pathlib import Path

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


def main() -> int:
    rows = [json.loads(line) for line in MANIFEST.read_text().splitlines() if line.strip()]
    by_path = {row['path']: row for row in rows}
    expected = {path.relative_to(ROOT).as_posix(): path for path in RESULT.rglob('*')
                if path.is_file() and path not in {MANIFEST, AUDIT}}
    missing = sorted(set(by_path) - set(expected))
    omitted = sorted(set(expected) - set(by_path))
    mismatches = [name for name, row in by_path.items()
                  if name in expected and (row['bytes'] != expected[name].stat().st_size or
                                           row['sha256'] != sha(expected[name]))]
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
    for group in ('paper', 'frozen_gates', 'frozen_variants'):
        for item in reproduction[group].values():
            check_artifact(item)
    check_artifact(reproduction['milestone'])
    for item in reproduction['development_probes'].values():
        check_artifact(item)

    formal = json.loads((RESULT / 'validation.json').read_text())
    independent = json.loads((RESULT / 'audit.json').read_text())
    raw = [json.loads(line) for line in (RESULT / 'runs.jsonl').read_text().splitlines() if line.strip()]
    prop = [json.loads(line) for line in (RESULT / 'propagation-runs.jsonl').read_text().splitlines() if line.strip()]
    moa1 = [row for row in raw if row['arm'] == 'moa1']
    outcome_counts = dict(sorted(Counter(row['outcome'] for row in moa1).items()))
    outcome_counts.update(rows=len(moa1), infrastructure_errors=sum(row['outcome'] == 'infrastructure_error' for row in moa1))
    dev01 = json.loads((ROOT / 'experiments/results/lease_crossowner_overflow_dev_01/validation.json').read_text())
    dev02 = json.loads((ROOT / 'experiments/results/lease_crossowner_overflow_dev_02/validation.json').read_text())
    visual = json.loads((ROOT / 'paper/.preview/v33_visual_review.json').read_text())
    pdf_audit = json.loads((ROOT / 'paper/.preview/v33_audit.json').read_text())
    full_log = (ROOT / 'experiments/campaign/logs/full-suite-38.log').read_text()
    candidate_errors = []
    for meta in formal['propagation']['candidates']:
        for key, path_key in [('original_c_sha256', 'original_c'), ('original_so_sha256', 'original_so'),
                              ('candidate_c_sha256', 'candidate_c'), ('candidate_so_sha256', 'candidate_so')]:
            if sha(Path(meta[path_key])) != meta[key]:
                candidate_errors.append([meta['variant'], key])
        if meta['build_returncode'] != 0 or meta['promoted'] is not False or meta['original_nonlease_sha256'] != meta['candidate_nonlease_sha256']:
            candidate_errors.append([meta['variant'], 'build/promotion/nonlease'])
    expected_counts = {'correct_admission': 36, 'overflow_refusal': 52, 'path_refusal': 12,
                       'true_refusal': 12, 'rows': 112, 'infrastructure_errors': 0}
    checks = {
        'manifest_rows_unique': len(by_path) == len(rows),
        'no_missing_files': not missing,
        'no_omitted_files': not omitted,
        'all_member_hashes_and_sizes_match': not mismatches,
        'all_rows_not_real_agent': all(row['real_agent_evidence'] is False for row in rows),
        'formal_495': formal['status'] == 'passed' and formal['checks_passed'] == formal['checks_total'] == 495 and
                      all(row['passed'] for row in formal['checks']),
        'independent_38': independent['status'] == 'passed' and independent['checks_passed'] == independent['checks_total'] == 38,
        'raw_224_and_per_arm_112': len(raw) == 224 and all(sum(row['arm'] == arm for row in raw) == 112 for arm in ('baseline', 'moa1')),
        'moa1_exact_outcomes': outcome_counts == expected_counts,
        'propagation_12_correct': len(prop) == 12 and all(row['outcome_correct'] and row['reject_semantics_ok'] for row in prop),
        'candidate_hash_build_and_nonlease': not candidate_errors,
        'original_variants_unchanged': all(sha(Path(item['path'])) == item['sha256']
                                           for item in formal['metadata']['original_legacy_hashes'].values()),
        'dev01_c11_failure_preserved': dev01['status'] == 'failed' and
                                       all(m['build_returncode'] == 1 for m in dev01['propagation']['candidates']) and
                                       all('-std=c11' in m['build_command'] for m in dev01['propagation']['candidates']),
        'dev02_gnu11_103': dev02['status'] == 'passed' and dev02['checks_passed'] == dev02['checks_total'] == 103,
        'reproduction_hashes_match': not revalidation_errors,
        'reproduction_candidates_match_formal': reproduction['propagation_candidates']['candidates'] == formal['propagation']['candidates'] and
                                                reproduction['propagation_candidates']['promoted'] is False,
        'real_agent_null': all(value is None for value in reproduction['real_agent_results'].values()) and
                           all(value is None for value in reproduction['real_agent_cost_results'].values()),
        'execution_not_ready': reproduction['execution_readiness']['confirmatory_execution_ready'] is False,
        'pdf_and_visual_audits_passed': pdf_audit['passed'] == pdf_audit['total'] == 32 and
                                        visual['status'] == 'passed' and all(item['pass'] for item in visual['pages_reviewed']) and
                                        visual['standalone_figure_review']['pass'] is True and
                                        [item['page'] for item in visual['pages_reviewed']] == [1, 11, 12, 13, 14, 42, 44, 45],
        'full_regression_197': 'Ran 197 tests in 128.049s' in full_log,
        'evidence_boundary_explicit': 'no real-Agent result' in reproduction['evidence_boundary'] and
                                      'no full propagation regression' in reproduction['evidence_boundary'] and
                                      'no zero-overhead claim' in reproduction['evidence_boundary'],
    }
    audit = {
        'schema': 'v33-overflow-independent-manifest-audit-v1',
        'status': 'passed' if all(checks.values()) else 'failed',
        'checks': checks, 'check_counts': {'passed': sum(checks.values()), 'total': len(checks)},
        'manifest_rows': len(rows), 'manifest_sha256': sha(MANIFEST),
        'reproduction_manifest_sha256': sha(REPRO),
        'missing_files': missing, 'omitted_files': omitted, 'member_mismatches': mismatches,
        'reproduction_mismatches': sorted(set(revalidation_errors)), 'candidate_errors': candidate_errors,
        'raw_outcome_recount': outcome_counts,
        'evidence_scope': 'Independent disk/hash/raw-outcome audit of MOA1 overflow and isolated candidates; no real-Agent evidence is created.',
        'real_agent_results': reproduction['real_agent_results'],
        'real_agent_cost_results': reproduction['real_agent_cost_results'],
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2, sort_keys=True) + '\n')
    print(json.dumps(audit, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if audit['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
