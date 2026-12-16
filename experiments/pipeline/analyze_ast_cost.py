"""Block-aware analysis for the AST cost breakdown; does not alter raw logs."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import random
import statistics


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def quantile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * q
    lo = int(math.floor(position))
    hi = int(math.ceil(position))
    if lo == hi:
        return ordered[lo]
    return ordered[lo] * (hi - position) + ordered[hi] * (position - lo)


def describe(values: list[float]) -> dict:
    return {'n': len(values), 'mean': statistics.mean(values),
            'sd': statistics.stdev(values) if len(values) > 1 else 0.0,
            'median': statistics.median(values), 'q25': quantile(values, .25),
            'q75': quantile(values, .75), 'min': min(values), 'max': max(values)}


def bootstrap(values: list[float], statistic: str, iterations: int, seed: str) -> list[float]:
    rng = random.Random(seed)
    n = len(values)
    estimates = []
    for _ in range(iterations):
        sample = [values[rng.randrange(n)] for _ in range(n)]
        estimates.append(statistics.mean(sample) if statistic == 'mean' else statistics.median(sample))
    return [quantile(estimates, .025), quantile(estimates, .975)]


def paired(label: str, left: list[float], right: list[float], iterations: int, seed: int) -> dict:
    if len(left) != len(right) or not left:
        raise ValueError(f'unpaired or empty series: {label}')
    delta = [a - b for a, b in zip(left, right)]
    return {'label': label, 'left_median': statistics.median(left),
            'right_median': statistics.median(right), 'delta': describe(delta),
            'mean_delta_95ci': bootstrap(delta, 'mean', iterations, f'{seed}:{label}:mean'),
            'median_delta_95ci': bootstrap(delta, 'median', iterations, f'{seed}:{label}:median'),
            'cluster_unit': 'one randomized paired block'}


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


def analyze(out: Path, bootstrap_iterations: int = 5000, seed: int = 20261207) -> dict:
    fresh = read_jsonl(out / 'fresh.jsonl')
    runs = read_jsonl(out / 'write_runs.jsonl')
    config = json.loads((out / 'run_config.json').read_text())
    sizes = config['sizes']
    fresh_summary = {}
    fresh_pairs = [
        ('preload_empty_delta', 'preloaded_empty_ms', 'clean_empty_ms'),
        ('import_ast_delta', 'preloaded_import_ast_ms', 'preloaded_empty_ms'),
        ('preload_full_admit_delta', 'preloaded_admit_ms', 'clean_admit_ms'),
        ('full_admit_minus_preloaded_empty', 'preloaded_admit_ms', 'preloaded_empty_ms'),
        ('full_admit_minus_warm_admit', 'preloaded_admit_ms', None),
        ('full_deny_minus_warm_deny', 'preloaded_deny_ms', None),
        ('deny_minus_admit', 'preloaded_deny_ms', 'preloaded_admit_ms'),
    ]
    for size in sizes:
        rows = [r for r in fresh if r['size'] == size]
        block = {'n_blocks': len(rows), 'source_bytes': describe([r['source_bytes'] for r in rows]),
                 'arms_ms': {}, 'warm_admit_phases_ms': {}, 'warm_deny_phases_ms': {}, 'paired_deltas_ms': {}}
        for arm in ('clean_empty', 'preloaded_empty', 'preloaded_import_ast', 'clean_admit',
                    'preloaded_admit', 'preloaded_deny'):
            block['arms_ms'][arm] = describe([r[arm + '_ms'] for r in rows])
        for kind in ('admit', 'deny'):
            phases = rows[0][f'warm_{kind}']['phases_ms']
            for phase in phases:
                block[f'warm_{kind}_phases_ms'][phase] = describe(
                    [r[f'warm_{kind}']['phases_ms'][phase] for r in rows])
            for combined, members in {'read_total_ms': ('read_old_ms', 'read_new_ms'),
                                      'parse_total_ms': ('parse_old_ms', 'parse_new_ms'),
                                      'extract_total_ms': ('extract_old_ms', 'extract_new_ms')}.items():
                block[f'warm_{kind}_phases_ms'][combined] = describe(
                    [sum(r[f'warm_{kind}']['phases_ms'][m] for m in members) for r in rows])
        for label, left_key, right_key in fresh_pairs:
            left = [r[left_key] for r in rows]
            if right_key:
                right = [r[right_key] for r in rows]
            else:
                kind = 'admit' if label.endswith('warm_admit') else 'deny'
                right = [r[f'warm_{kind}']['phases_ms']['total_ms'] for r in rows]
            block['paired_deltas_ms'][label] = paired(f'n{size}:{label}', left, right,
                                                        bootstrap_iterations, seed)
        fresh_summary[str(size)] = block

    write_summary = {}
    write_failures = []
    for size in sizes:
        size_runs = [r for r in runs if r['size'] == size]
        block = {'arms': {}, 'paired_block_mean_deltas_ms': {}}
        maps: dict[str, dict[int, float]] = {}
        for arm in ('no-gate', 'symbol-admit', 'symbol-deny'):
            arm_runs = [r for r in size_runs if r['arm'] == arm]
            raw = [row['latency_ms'] for run in arm_runs for row in run['rows']]
            means = {run['block']: statistics.mean(row['latency_ms'] for row in run['rows']) for run in arm_runs}
            maps[arm] = means
            block['arms'][arm] = {'n_runs': len(arm_runs), 'n_writes': len(raw),
                                  'raw_write_latency_ms': describe(raw),
                                  'block_mean_latency_ms': describe(list(means.values())),
                                  'errnos': sorted({str(row['errno']) for run in arm_runs for row in run['rows']}),
                                  'all_run_checks': all(run['all_checks'] for run in arm_runs)}
            write_failures += [{'size': size, 'arm': arm, 'block': run['block'], 'checks': run['checks']}
                               for run in arm_runs if not run['all_checks']]
        common = sorted(set.intersection(*(set(m) for m in maps.values())))
        for label, left, right in [('symbol_admit_minus_no_gate', 'symbol-admit', 'no-gate'),
                                   ('symbol_deny_minus_no_gate', 'symbol-deny', 'no-gate'),
                                   ('symbol_deny_minus_admit', 'symbol-deny', 'symbol-admit')]:
            block['paired_block_mean_deltas_ms'][label] = paired(
                f'n{size}:{label}', [maps[left][b] for b in common], [maps[right][b] for b in common],
                bootstrap_iterations, seed)
            block['paired_block_mean_deltas_ms'][label]['cluster_unit'] = (
                f"mean of {config['writes_per_arm_block']} writes within one randomized block")
        write_summary[str(size)] = block

    decision_mismatches = [{'size': r['size'], 'block': r['block'], 'kind': kind}
                           for r in fresh for kind in ('admit', 'deny') if not r[f'{kind}_decision_match']]
    verdict_errors = []
    for r in fresh:
        for arm, expected in (('clean_admit', 'admit'), ('preloaded_admit', 'admit'), ('preloaded_deny', 'deny')):
            if r[arm + '_verdict'].get('decision') != expected:
                verdict_errors.append({'size': r['size'], 'block': r['block'], 'arm': arm})
    audit = {
        'fresh_rows': len(fresh), 'expected_fresh_rows': sum(config['blocks'] for _ in sizes),
        'write_runs': len(runs), 'expected_write_runs': len(sizes) * config['blocks'] * 3,
        'write_attempts': sum(len(r['rows']) for r in runs),
        'expected_write_attempts': len(sizes) * config['blocks'] * 3 * config['writes_per_arm_block'],
        'decision_mismatches': decision_mismatches, 'verdict_errors': verdict_errors,
        'write_run_failures': write_failures,
        'all_checks_pass': not decision_mismatches and not verdict_errors and not write_failures,
        'input_sha256': {'fresh.jsonl': sha256(out / 'fresh.jsonl'),
                         'write_runs.jsonl': sha256(out / 'write_runs.jsonl'),
                         'run_config.json': sha256(out / 'run_config.json')},
        'analyzer_sha256': sha256(Path(__file__)),
        'statistical_unit': 'fresh: one randomized block; writes: block mean, bootstrap whole blocks rather than individual writes',
        'evidence_boundaries': [
            'fresh-process wall includes fork/exec/wait, interpreter and imports; preloaded arms also load the production C gate',
            'warm split is measured in the already-running analyzer and is not an implemented persistent-parser optimization',
            'standalone differ stdout is a pipe, whereas the C gate redirects verdict stdout to /dev/null; this is a small context difference',
            'end-to-end per-close latency includes COW, OCC, lease and audit work in addition to AST verdict',
            'no LLM agents, CIR, Delta, Pi or Pi_obs are measured',
        ],
    }
    summary = {'config': config, 'fresh_by_size': fresh_summary, 'writes_by_size': write_summary,
               'audit_sha256_input': audit['input_sha256'], 'evidence': config['evidence']}
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n')
    (out / 'audit.json').write_text(json.dumps(audit, ensure_ascii=False, indent=2) + '\n')
    if not audit['all_checks_pass']:
        raise RuntimeError(f'AST cost audit failed: {audit}')
    return summary


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--bootstrap', type=int, default=5000)
    ap.add_argument('--seed', type=int, default=20261207)
    args = ap.parse_args()
    out = Path(args.out).resolve()
    summary = analyze(out, args.bootstrap, args.seed)
    print(json.dumps({'out': str(out), 'fresh_by_size': summary['fresh_by_size'],
                      'writes_by_size': summary['writes_by_size']}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
