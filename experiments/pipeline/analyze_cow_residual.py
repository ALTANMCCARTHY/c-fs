"""Audit and whole-block bootstrap analysis for direct COW residual timings."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import random
import statistics


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')


def median(values: list[float]) -> float:
    return statistics.median(values)


def percentile(sorted_values: list[float], q: float) -> float:
    if len(sorted_values) == 1:
        return sorted_values[0]
    pos = (len(sorted_values) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(sorted_values) - 1)
    frac = pos - lo
    return sorted_values[lo] * (1 - frac) + sorted_values[hi] * frac


def boot(values: list[float], resamples: int, rng: random.Random) -> dict:
    point = median(values)
    if not resamples:
        return {'median': point, 'ci95': [point, point]}
    draws = []
    n = len(values)
    for _ in range(resamples):
        draws.append(median([values[rng.randrange(n)] for _ in range(n)]))
    draws.sort()
    return {'median': point, 'ci95': [percentile(draws, 0.025), percentile(draws, 0.975)]}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def analyze(out: Path, bootstrap: int, seed: int) -> None:
    out = Path(out)
    runs = read_jsonl(out / 'write_runs.jsonl')
    config = json.loads((out / 'run_config.json').read_text())
    writes = config['writes_per_arm_block']
    sizes = config['sizes']
    blocks = config['blocks']
    expected_runs = len(sizes) * blocks * len(config['arms'])
    expected_writes = expected_runs * writes
    by_cell: dict[tuple[int, int, str], list[dict]] = {}
    for run in runs:
        by_cell.setdefault((run['size'], run['block'], run['arm']), []).append(run)
    duplicate_cells = sum(1 for rows in by_cell.values() if len(rows) != 1)

    block_latencies: dict[tuple[int, int, str], float] = {}
    raw_latencies: dict[tuple[int, str], list[float]] = {}
    for (size, block, arm), cell_runs in by_cell.items():
        if len(cell_runs) != 1:
            continue
        rows = cell_runs[0]['rows']
        block_latencies[(size, block, arm)] = statistics.mean(r['latency_ms'] for r in rows)
        raw_latencies.setdefault((size, arm), []).extend(r['latency_ms'] for r in rows)

    profile_rows: list[dict] = []
    derived_min = float('inf')
    for run in runs:
        if run['arm'] != 'profiled-admit':
            continue
        events = read_jsonl(Path(run['profile_path']))
        for i in range(writes):
            op = events[i * 2]
            cl = events[i * 2 + 1]
            latency_ms = run['rows'][i]['latency_ms']
            components = {
                'open_resolve': op['resolve_ns'] / 1e6,
                'open_lease': op['lease_ns'] / 1e6,
                'base_copy': op['base_copy_ns'] / 1e6,
                'shadow_copy': op['shadow_copy_ns'] / 1e6,
                'prepare_other': (op['prepare_ns'] - op['base_copy_ns'] - op['shadow_copy_ns']) / 1e6,
                'open_register': op['register_ns'] / 1e6,
                'open_other': (op['total_ns'] - op['resolve_ns'] - op['lease_ns'] - op['prepare_ns'] - op['register_ns']) / 1e6,
                'close_lock': cl['lock_ns'] / 1e6,
                'close_occ': cl['occ_ns'] / 1e6,
                'close_verdict': cl['verdict_ns'] / 1e6,
                'close_commit': cl['commit_ns'] / 1e6,
                'close_audit': cl['audit_ns'] / 1e6,
                'close_cleanup': cl['cleanup_ns'] / 1e6,
                'close_other': (cl['total_ns'] - cl['lock_ns'] - cl['occ_ns'] - cl['verdict_ns'] - cl['commit_ns'] - cl['audit_ns'] - cl['cleanup_ns']) / 1e6,
                'worker_other': latency_ms - (op['total_ns'] + cl['total_ns']) / 1e6,
                'open_total': op['total_ns'] / 1e6,
                'close_total': cl['total_ns'] / 1e6,
                'prepare_total': op['prepare_ns'] / 1e6,
            }
            derived_min = min(derived_min, components['prepare_other'], components['open_other'],
                              components['close_other'], components['worker_other'])
            profile_rows.append({'size': run['size'], 'block': run['block'], 'iteration': i,
                                 'writer_pid': run['writer_pid'], 'target': run['target'],
                                 'shadow': op['shadow'], 'latency_ms': latency_ms,
                                 'candidate_sha256': run['rows'][i]['candidate_sha256'],
                                 'components_ms': components})
    write_jsonl(out / 'profile_writes.jsonl', profile_rows)

    component_names = list(profile_rows[0]['components_ms']) if profile_rows else []
    block_components: list[dict] = []
    for size in sizes:
        for block in range(blocks):
            rows = [r for r in profile_rows if r['size'] == size and r['block'] == block]
            if not rows:
                continue
            values = {name: statistics.mean(r['components_ms'][name] for r in rows)
                      for name in component_names}
            block_components.append({'size': size, 'block': block, 'components_ms': values})
    write_jsonl(out / 'block_components.jsonl', block_components)

    event_files = sorted(out.glob('residual-events-*.jsonl'))
    server_events = [event for path in event_files for event in read_jsonl(path)]
    verdicts = [e for e in server_events if e.get('event') == 'verdict']
    verdict_by_key = {}
    duplicate_verdict_keys = 0
    for event in verdicts:
        key = (event.get('client_pid'), event.get('target'), event.get('candidate'))
        if key in verdict_by_key:
            duplicate_verdict_keys += 1
        verdict_by_key[key] = event
    expected_verdicts = 0
    matched_verdicts = 0
    verdict_mismatches = []
    for run in runs:
        if run['arm'] not in ('persistent-admit', 'profiled-admit'):
            continue
        for i, row in enumerate(run['rows']):
            expected_verdicts += 1
            candidate = f"{run['target']}.cfs-shadow-{run['writer_pid']}-{i + 1}"
            key = (run['writer_pid'], run['target'], candidate)
            event = verdict_by_key.get(key)
            if not event:
                verdict_mismatches.append({'key': key, 'reason': 'missing'})
                continue
            if event.get('new_sha256') != row['candidate_sha256'] or event.get('decision') != 'admit':
                verdict_mismatches.append({'key': key, 'reason': 'hash_or_decision'})
                continue
            matched_verdicts += 1

    rng = random.Random(seed + 991)
    summary_sizes = {}
    for size in sizes:
        arms = {}
        for arm in config['arms']:
            values = [block_latencies[(size, b, arm)] for b in range(blocks)]
            arms[arm] = {'raw_write_median_ms': median(raw_latencies[(size, arm)]),
                         'block_mean': boot(values, bootstrap, rng)}
        paired = {}
        for left, right, name in (
            ('profiled-admit', 'persistent-admit', 'profiled_minus_persistent'),
            ('persistent-admit', 'no-gate', 'persistent_minus_no_gate'),
            ('profiled-admit', 'no-gate', 'profiled_minus_no_gate'),
        ):
            diffs = [block_latencies[(size, b, left)] - block_latencies[(size, b, right)]
                     for b in range(blocks)]
            paired[name] = boot(diffs, bootstrap, rng)
        components = {}
        for name in component_names:
            values = [r['components_ms'][name] for r in block_components if r['size'] == size]
            components[name] = boot(values, bootstrap, rng)
        summary_sizes[str(size)] = {'arms': arms, 'paired_ms': paired, 'components_ms': components}

    run_checks = all(r.get('all_checks') for r in runs)
    audit = {
        'expected_runs': expected_runs, 'actual_runs': len(runs),
        'expected_writes': expected_writes,
        'actual_writes': sum(len(r['rows']) for r in runs),
        'expected_profile_writes': len(sizes) * blocks * writes,
        'actual_profile_writes': len(profile_rows),
        'duplicate_cells': duplicate_cells,
        'run_checks_pass': run_checks,
        'minimum_derived_component_ms': derived_min,
        'derived_components_nonnegative': derived_min >= -0.000001,
        'expected_verdicts': expected_verdicts, 'actual_verdicts': len(verdicts),
        'matched_verdicts': matched_verdicts,
        'verdict_mismatch_count': len(verdict_mismatches),
        'verdict_mismatches': verdict_mismatches[:20],
        'duplicate_verdict_keys': duplicate_verdict_keys,
        'server_error_events': sum(1 for e in server_events if e.get('event') == 'error'),
        'event_files': [str(p) for p in event_files],
    }
    audit['all_checks_pass'] = all([
        len(runs) == expected_runs,
        audit['actual_writes'] == expected_writes,
        audit['actual_profile_writes'] == audit['expected_profile_writes'],
        duplicate_cells == 0, run_checks, audit['derived_components_nonnegative'],
        len(verdicts) == expected_verdicts, matched_verdicts == expected_verdicts,
        not verdict_mismatches, duplicate_verdict_keys == 0, audit['server_error_events'] == 0,
    ])
    summary = {
        'seed': seed, 'bootstrap_resamples': bootstrap,
        'method': 'five writes averaged within each block; whole-block resampling; raw medians descriptive',
        'evidence': 'direct mechanism timings from independent profiled COW gate; no LLM-agent outcomes',
        'sizes': summary_sizes,
        'interpretation': [
            'open_total and close_total contain their named subcomponents; do not add totals to components.',
            'prepare_total contains base_copy, shadow_copy and prepare_other.',
            'worker_other is writer latency outside the C open/close hooks, not a no-gate measurement.',
            'profiled-minus-persistent measures observer disturbance; frozen v0.12 remains the official unprofiled latency result.',
            'server-side verdict time is not subtracted from close_verdict as an exact transport component.',
        ],
        'inputs': {
            'write_runs_sha256': digest(out / 'write_runs.jsonl'),
            'run_config_sha256': digest(out / 'run_config.json'),
            'profile_writes_sha256': digest(out / 'profile_writes.jsonl'),
            'block_components_sha256': digest(out / 'block_components.jsonl'),
            'event_sha256': {p.name: digest(p) for p in event_files},
        },
    }
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    (out / 'audit.json').write_text(json.dumps(audit, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'audit': audit, 'summary': str(out / 'summary.json')}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--bootstrap', type=int, default=5000)
    ap.add_argument('--seed', type=int, default=20261207)
    args = ap.parse_args()
    analyze(args.out.resolve(), args.bootstrap, args.seed)
