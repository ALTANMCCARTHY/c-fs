"""Whole-block paired bootstrap and connection/verdict audit for WGR2 reuse."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import random
import statistics

from pipeline.analyze_cow_residual import boot, median, read_jsonl, write_jsonl

GATED_ARMS = ('persistent-admit', 'reuse-audit-admit', 'reuse-lite-admit')
REUSE_ARMS = ('reuse-audit-admit', 'reuse-lite-admit')
PREFIX = {'persistent-admit': 'persistent', 'reuse-audit-admit': 'reuse-audit',
          'reuse-lite-admit': 'reuse-lite'}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def analyze(out: Path, bootstrap: int, seed: int) -> None:
    out = Path(out)
    runs = read_jsonl(out / 'write_runs.jsonl')
    config = json.loads((out / 'run_config.json').read_text())
    writes, sizes, blocks = config['writes_per_arm_block'], config['sizes'], config['blocks']
    expected_runs = len(sizes) * blocks * len(config['arms'])
    expected_writes = expected_runs * writes
    by_cell: dict[tuple[int, int, str], list[dict]] = {}
    for run in runs:
        by_cell.setdefault((run['size'], run['block'], run['arm']), []).append(run)
    duplicate_cells = sum(len(rows) != 1 for rows in by_cell.values())
    block_latencies: dict[tuple[int, int, str], float] = {}
    first_latencies: dict[tuple[int, int, str], float] = {}
    steady_latencies: dict[tuple[int, int, str], float] = {}
    wall_latencies: dict[tuple[int, int, str], float] = {}
    raw_latencies: dict[tuple[int, str], list[float]] = {}
    for (size, block, arm), cell_runs in by_cell.items():
        if len(cell_runs) != 1:
            continue
        run = cell_runs[0]
        rows = run['rows']
        block_latencies[(size, block, arm)] = statistics.mean(r['latency_ms'] for r in rows)
        first_latencies[(size, block, arm)] = rows[0]['latency_ms']
        steady_latencies[(size, block, arm)] = statistics.mean(r['latency_ms'] for r in rows[1:])
        wall_latencies[(size, block, arm)] = run['wall_ms']
        raw_latencies.setdefault((size, arm), []).extend(r['latency_ms'] for r in rows)

    paths = {arm: sorted(out.glob(f'{PREFIX[arm]}-events-*.jsonl')) for arm in GATED_ARMS}
    events = {arm: [e for p in paths[arm] for e in read_jsonl(p)] for arm in GATED_ARMS}
    verdicts = {arm: [e for e in events[arm] if e.get('event') == 'verdict'] for arm in GATED_ARMS}

    def key(event: dict):
        return event.get('client_pid'), event.get('target'), event.get('candidate')

    event_maps = {arm: {key(e): e for e in verdicts[arm]} for arm in GATED_ARMS}
    mismatches = []
    matched = {arm: 0 for arm in GATED_ARMS}
    expected = {arm: len(sizes) * blocks * writes for arm in GATED_ARMS}
    reuse_connection_mismatches = []
    reuse_connections = {arm: set() for arm in REUSE_ARMS}
    for run in runs:
        arm = run['arm']
        if arm == 'no-gate':
            continue
        is_reuse = arm in REUSE_ARMS
        run_events = []
        for i, row in enumerate(run['rows']):
            candidate = f"{run['target']}.cfs-shadow-{run['writer_pid']}-{i + 1}"
            k = (run['writer_pid'], run['target'], candidate)
            event = event_maps[arm].get(k)
            if not event:
                mismatches.append({'arm': arm, 'key': k, 'reason': 'missing'})
                continue
            if event.get('new_sha256') != row['candidate_sha256'] or event.get('decision') != 'admit':
                mismatches.append({'arm': arm, 'key': k, 'reason': 'hash_or_decision'})
                continue
            matched[arm] += 1
            if is_reuse:
                run_events.append(event)
                reuse_connections[arm].add((run['writer_pid'], event.get('connection_id')))
        if is_reuse:
            ordinals = [e.get('request_on_connection') for e in run_events]
            ids = {e.get('connection_id') for e in run_events}
            if len(run_events) != writes or len(ids) != 1 or ordinals != list(range(1, writes + 1)):
                reuse_connection_mismatches.append({'arm': arm, 'writer_pid': run['writer_pid'],
                                                    'target': run['target'], 'ordinals': ordinals,
                                                    'connection_ids': sorted(ids)})

    expected_reuse_runs_per_arm = len(sizes) * blocks
    open_counts = {arm: sum(e.get('event') == 'connection_open' for e in events[arm])
                   for arm in REUSE_ARMS}
    duplicate_keys = sum(len(verdicts[arm]) - len(event_maps[arm]) for arm in GATED_ARMS)
    rng = random.Random(seed + 1771)
    summary_sizes = {}
    for size in sizes:
        arms = {}
        for arm in config['arms']:
            arms[arm] = {
                'raw_write_median_ms': median(raw_latencies[(size, arm)]),
                'all_writes_block_mean': boot([block_latencies[(size, b, arm)] for b in range(blocks)], bootstrap, rng),
                'first_write': boot([first_latencies[(size, b, arm)] for b in range(blocks)], bootstrap, rng),
                'steady_writes_2_to_n': boot([steady_latencies[(size, b, arm)] for b in range(blocks)], bootstrap, rng),
                'whole_writer_wall': boot([wall_latencies[(size, b, arm)] for b in range(blocks)], bootstrap, rng),
            }
        paired = {}
        for left, right, name in (
            ('reuse-lite-admit', 'persistent-admit', 'reuse_lite_minus_persistent'),
            ('reuse-audit-admit', 'persistent-admit', 'reuse_audit_minus_persistent'),
            ('reuse-audit-admit', 'reuse-lite-admit', 'reuse_audit_minus_lite'),
            ('reuse-lite-admit', 'no-gate', 'reuse_lite_minus_no_gate'),
            ('persistent-admit', 'no-gate', 'persistent_minus_no_gate'),
        ):
            paired[name] = {
                'all_writes_block_mean': boot([block_latencies[(size, b, left)] - block_latencies[(size, b, right)] for b in range(blocks)], bootstrap, rng),
                'first_write': boot([first_latencies[(size, b, left)] - first_latencies[(size, b, right)] for b in range(blocks)], bootstrap, rng),
                'steady_writes_2_to_n': boot([steady_latencies[(size, b, left)] - steady_latencies[(size, b, right)] for b in range(blocks)], bootstrap, rng),
                'whole_writer_wall': boot([wall_latencies[(size, b, left)] - wall_latencies[(size, b, right)] for b in range(blocks)], bootstrap, rng),
            }
        server_elapsed = {}
        for arm in GATED_ARMS:
            pids = {r['writer_pid'] for r in runs if r['size'] == size and r['arm'] == arm}
            values = [e['elapsed_ms'] for e in verdicts[arm] if e.get('client_pid') in pids]
            server_elapsed[arm] = {'median_ms': median(values), 'count': len(values)} if values else {'median_ms': None, 'count': 0}
        summary_sizes[str(size)] = {'arms': arms, 'paired_ms': paired,
                                    'server_verdict_elapsed_descriptive': server_elapsed}

    audit = {
        'expected_runs': expected_runs, 'actual_runs': len(runs),
        'expected_writes': expected_writes, 'actual_writes': sum(len(r['rows']) for r in runs),
        'duplicate_cells': duplicate_cells,
        'run_checks_pass': all(r.get('all_checks') for r in runs),
        'expected_verdicts': expected, 'actual_verdicts': {a: len(verdicts[a]) for a in GATED_ARMS},
        'matched_verdicts': matched,
        'verdict_mismatch_count': len(mismatches), 'verdict_mismatches': mismatches[:20],
        'duplicate_verdict_keys': duplicate_keys,
        'expected_reuse_connections_per_arm': expected_reuse_runs_per_arm,
        'actual_reuse_connection_open_events': open_counts,
        'distinct_reuse_connections_from_verdicts': {a: len(reuse_connections[a]) for a in REUSE_ARMS},
        'persistent_connections_by_protocol': len(verdicts['persistent-admit']),
        'writes_per_reuse_connection': {a: writes if len(reuse_connections[a]) == expected_reuse_runs_per_arm else None for a in REUSE_ARMS},
        'reuse_connection_mismatch_count': len(reuse_connection_mismatches),
        'reuse_connection_mismatches': reuse_connection_mismatches[:20],
        'server_error_events': sum(e.get('event') in ('error', 'verdict_error', 'response_error')
                                   for arm in GATED_ARMS for e in events[arm]),
        'event_files': {a: [str(p) for p in paths[a]] for a in GATED_ARMS},
    }
    audit['all_checks_pass'] = all([
        len(runs) == expected_runs, audit['actual_writes'] == expected_writes,
        duplicate_cells == 0, audit['run_checks_pass'],
        all(len(verdicts[a]) == expected[a] and matched[a] == expected[a] for a in GATED_ARMS),
        not mismatches, duplicate_keys == 0,
        open_counts['reuse-audit-admit'] == expected_reuse_runs_per_arm,
        open_counts['reuse-lite-admit'] == 0,
        all(len(reuse_connections[a]) == expected_reuse_runs_per_arm for a in REUSE_ARMS),
        not reuse_connection_mismatches, audit['server_error_events'] == 0,
    ])
    summary = {
        'seed': seed, 'bootstrap_resamples': bootstrap,
        'method': 'five writes per process; all-five and writes 2..N averaged within block; first write separate; whole-block resampling',
        'evidence': 'real mechanism timings for frozen one-shot versus independent WGR2 audit/lite variants; no LLM-agent outcomes',
        'sizes': summary_sizes,
        'interpretation': [
            'Negative reuse-minus-persistent values favor reuse; positive values favor the frozen one-shot path.',
            'reuse-audit minus reuse-lite isolates connection-open/close log cost under the same WGR2 client and per-request audit.',
            'reuse-lite retains per-request events and connection ids; it is not a no-audit or no-logging arm.',
            'First-write and steady-write contrasts locate connection amortization; neither is treated as pure connect(2) time.',
            'Persistent has one connection per verdict by v1 protocol; each reuse arm must have one connection per five-write writer process.',
            'No transport failure triggers same-request replay; failure validation is stored separately.',
            'Server elapsed times are descriptive and are not subtracted as exact transport components.',
        ],
        'inputs': {'write_runs_sha256': digest(out / 'write_runs.jsonl'),
                   'run_config_sha256': digest(out / 'run_config.json'),
                   'event_sha256': {a: {p.name: digest(p) for p in paths[a]} for a in GATED_ARMS}},
    }
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n')
    (out / 'audit.json').write_text(json.dumps(audit, ensure_ascii=False, indent=2) + '\n')
    tagged_verdicts = [{'arm': arm, **e} for arm in GATED_ARMS for e in verdicts[arm]]
    write_jsonl(out / 'gated_verdicts.jsonl', tagged_verdicts)
    print(json.dumps({'audit': audit, 'summary': str(out / 'summary.json')}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--bootstrap', type=int, default=5000)
    ap.add_argument('--seed', type=int, default=20261207)
    args = ap.parse_args()
    analyze(args.out.resolve(), args.bootstrap, args.seed)
