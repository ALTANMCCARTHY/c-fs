"""Audit measured retry-matrix counts against schedule-level combinatorics.

The empirical rows come from real gate executions. The identities in this file
are algorithm-level consequences of releasing closes serially, allowing at most
one compatible commit per round, and replaying every missing edit. They are kept
in a separate artifact and are not Agent-level evidence.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--results', type=Path, default=ROOT / 'results' / 'retry_matrix')
    args = ap.parse_args()
    root = args.results.resolve()
    rows = [json.loads(x) for x in (root / 'raw.jsonl').read_text().splitlines() if x]
    summary = json.loads((root / 'summary.json').read_text())
    trace = json.loads((root / 'trace_validation.json').read_text())
    mismatches = []
    for r in rows:
        n, arm = r['n'], r['arm']
        m = n - 1 if arm == 'mixed_conflict' else n
        if arm == 'serial_compatible':
            expected_attempts, expected_eagain = m, 0
        else:
            expected_attempts = m * (m + 1) // 2
            expected_eagain = m * (m - 1) // 2
        expected = {
            'compatible_attempts': expected_attempts,
            'compatible_eagain': expected_eagain,
            'compatible_committed': m,
            'compatible_semantic_false_refusals': 0,
            'compatible_unexpected_close_errors': 0,
            'starved_compatible_writers': 0,
            'rounds_used': n,
        }
        if arm == 'mixed_conflict':
            expected.update(conflict_attempts=n, conflict_eacces=n,
                            conflict_eagain=0, conflict_close_successes=0)
        for field, value in expected.items():
            if r[field] != value:
                mismatches.append({'arm': arm, 'n': n, 'repeat': r['repeat'],
                                   'field': field, 'measured': r[field], 'expected': value})
        if arm == 'serial_compatible' and any(w['attempts'] != 1 for w in r['writer_rows']):
            mismatches.append({'arm': arm, 'n': n, 'repeat': r['repeat'], 'field': 'serial writer attempts'})
        if arm == 'concurrent_pinned':
            for idx, writer in enumerate(r['writer_rows']):
                expected_writer_attempts = n if idx == 0 else idx
                if writer['attempts'] != expected_writer_attempts:
                    mismatches.append({'arm': arm, 'n': n, 'repeat': r['repeat'], 'writer': idx,
                                       'field': 'pinned schedule attempts', 'measured': writer['attempts'],
                                       'expected': expected_writer_attempts})

    audit = {
        'schema': 1,
        'completed_repeats': len(rows),
        'attempt_events_validated': trace['trace_count'],
        'all_trace_hashes_and_verdict_records_validated': trace['all_hashes_and_verdict_records_validated'],
        'measured_totals': {
            'compatible_writer_instances': sum(r['compatible_writer_instances'] for r in rows),
            'compatible_committed': sum(r['compatible_committed'] for r in rows),
            'compatible_attempts': sum(r['compatible_attempts'] for r in rows),
            'compatible_occ_eagain': sum(r['compatible_eagain'] for r in rows),
            'compatible_semantic_eacces': sum(r['compatible_semantic_false_refusals'] for r in rows),
            'compatible_unexpected_close_errors': sum(r['compatible_unexpected_close_errors'] for r in rows),
            'starved_compatible_writers_within_N': sum(r['starved_compatible_writers'] for r in rows),
            'all_compatible_committed_repeats': sum(r['all_compatible_committed'] for r in rows),
            'conflict_writer_instances': sum(r['conflict_writer_instances'] for r in rows),
            'conflict_attempts': sum(r['conflict_attempts'] for r in rows),
            'conflict_eacces': sum(r['conflict_eacces'] for r in rows),
            'conflict_successful_closes': sum(r['conflict_close_successes'] for r in rows),
            'conflict_never_committed_repeats': sum(bool(r['conflict_never_committed']) for r in rows),
        },
        'schedule_identity_mismatches': mismatches,
        'schedule_identities': {
            'serial': 'M compatible writers require M total attempts and zero stale EAGAIN.',
            'concurrent': 'M compatible writers require M(M+1)/2 attempts and M(M-1)/2 stale EAGAIN because exactly one new edit commits per released round.',
            'mixed_conflict': 'The conflict writer is released first and receives EACCES on every one of N attempts; the remaining M=N-1 compatible writers follow the concurrent identity.',
            'pinned': 'Writer 0 is always last and uses N attempts; writer i>0 uses i attempts in this deterministic order.',
        },
        'statistical_scope': 'Ten repeats per N/arm. Each 10/10 all-compatible repeat success has Wilson 95% interval approximately [0.6915, 1.0]; this does not establish general starvation freedom.',
        'evidence_separation': {
            'mechanism_measured': 'close errno, structured refusal records, per-writer attempts, final target bytes and hashes',
            'algorithm_level': 'the combinatorial identities above, conditional on this serialized-release retry controller',
            'not_measured': 'automatic merging, arbitrary edit operations, general liveness, starvation freedom, real LLM Agent CIR/Delta/Pi/Pi_obs',
        },
        'input_sha256': {
            'summary.json': digest(root / 'summary.json'),
            'raw.jsonl': digest(root / 'raw.jsonl'),
            'attempts.jsonl': digest(root / 'attempts.jsonl'),
            'traces.jsonl': digest(root / 'traces.jsonl'),
            'trace_validation.json': digest(root / 'trace_validation.json'),
        },
        'analyzer_sha256': digest(Path(__file__).resolve()),
    }
    if mismatches:
        raise RuntimeError('schedule identity mismatches: ' + json.dumps(mismatches[:20]))
    (root / 'audit.json').write_text(json.dumps(audit, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(audit, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
