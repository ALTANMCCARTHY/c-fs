"""Whole-block bootstrap and semantic/profile audit for memfd registration."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import random
import statistics

from pipeline.analyze_cow_residual import boot, median, read_jsonl, write_jsonl
from pipeline.refmap_registration import frozen_hashes

GATED_ARMS = ('persistent-admit', 'refmap-admit', 'file-profiled-admit', 'refmap-profiled-admit')
PROFILED_ARMS = ('file-profiled-admit', 'refmap-profiled-admit')


def digest(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def components(open_row: dict, close_row: dict, latency_ms: float) -> dict:
    return {
        'open_resolve': open_row['resolve_ns'] / 1e6,
        'open_lease': open_row['lease_ns'] / 1e6,
        'base_copy': open_row['base_copy_ns'] / 1e6,
        'shadow_copy': open_row['shadow_copy_ns'] / 1e6,
        'prepare_other': (open_row['prepare_ns'] - open_row['base_copy_ns'] - open_row['shadow_copy_ns']) / 1e6,
        'open_register': open_row['register_ns'] / 1e6,
        'open_other': (open_row['total_ns'] - open_row['resolve_ns'] - open_row['lease_ns'] -
                       open_row['prepare_ns'] - open_row['register_ns']) / 1e6,
        'open_total': open_row['total_ns'] / 1e6,
        'prepare_total': open_row['prepare_ns'] / 1e6,
        'close_lock': close_row['lock_ns'] / 1e6,
        'close_occ': close_row['occ_ns'] / 1e6,
        'close_verdict': close_row['verdict_ns'] / 1e6,
        'close_commit': close_row['commit_ns'] / 1e6,
        'close_audit': close_row['audit_ns'] / 1e6,
        'close_cleanup': close_row['cleanup_ns'] / 1e6,
        'close_other': (close_row['total_ns'] - close_row['lock_ns'] - close_row['occ_ns'] -
                        close_row['verdict_ns'] - close_row['commit_ns'] - close_row['audit_ns'] -
                        close_row['cleanup_ns']) / 1e6,
        'close_total': close_row['total_ns'] / 1e6,
        'worker_other': latency_ms - (open_row['total_ns'] + close_row['total_ns']) / 1e6,
    }


def analyze(out: Path, bootstrap: int, seed: int) -> None:
    out = Path(out)
    runs = read_jsonl(out / 'write_runs.jsonl')
    profiles = read_jsonl(out / 'profiles.jsonl')
    config = json.loads((out / 'run_config.json').read_text())
    writes, sizes, blocks = config['writes_per_arm_block'], config['sizes'], config['blocks']
    expected_runs = len(sizes) * blocks * len(config['arms'])
    expected_writes = expected_runs * writes
    by_cell: dict[tuple[int, int, str], list[dict]] = {}
    for run in runs:
        by_cell.setdefault((run['size'], run['block'], run['arm']), []).append(run)
    duplicate_cells = sum(len(rows) != 1 for rows in by_cell.values())

    block_latencies, first_latencies, steady_latencies, wall_latencies = {}, {}, {}, {}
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

    profile_map: dict[tuple[int, int, str, int], list[dict]] = {}
    for event in profiles:
        key = (event['size'], event['block'], event['arm'], event['pid'])
        profile_map.setdefault(key, []).append(event)
    profile_writes = []
    block_components = []
    profile_run_mismatches = []
    derived_min = float('inf')
    for run in runs:
        if run['arm'] not in PROFILED_ARMS:
            continue
        key = (run['size'], run['block'], run['arm'], run['writer_pid'])
        events = sorted(profile_map.get(key, []), key=lambda e: e['seq'])
        if len(events) != writes * 2:
            profile_run_mismatches.append({'key': key, 'events': len(events)})
            continue
        run_components = []
        for i in range(writes):
            op, cl = events[i * 2], events[i * 2 + 1]
            if op['event'] != 'open' or cl['event'] != 'close' or op['shadow'] != cl['shadow']:
                profile_run_mismatches.append({'key': key, 'iteration': i, 'reason': 'event_pair'})
                continue
            value = components(op, cl, run['rows'][i]['latency_ms'])
            derived_min = min(derived_min, value['prepare_other'], value['open_other'],
                              value['close_other'], value['worker_other'])
            run_components.append(value)
            profile_writes.append({'size': run['size'], 'block': run['block'], 'arm': run['arm'],
                                   'iteration': i, 'writer_pid': run['writer_pid'], 'target': run['target'],
                                   'shadow': op['shadow'], 'latency_ms': run['rows'][i]['latency_ms'],
                                   'candidate_sha256': run['rows'][i]['candidate_sha256'],
                                   'components_ms': value})
        if len(run_components) == writes:
            names = list(run_components[0])
            block_components.append({'size': run['size'], 'block': run['block'], 'arm': run['arm'],
                                     'components_ms': {name: statistics.mean(c[name] for c in run_components)
                                                       for name in names}})
    write_jsonl(out / 'profile_writes.jsonl', profile_writes)
    write_jsonl(out / 'block_components.jsonl', block_components)
    component_map = {(r['size'], r['block'], r['arm']): r['components_ms'] for r in block_components}
    component_names = list(next(iter(component_map.values()))) if component_map else []

    event_paths = sorted(out.glob('refmap-events-*.jsonl'))
    events = [e for path in event_paths for e in read_jsonl(path)]
    verdicts = [e for e in events if e.get('event') == 'verdict']
    event_map = {}
    for event in verdicts:
        event_map[(event.get('client_pid'), event.get('target'), event.get('candidate'))] = event
    expected_verdicts = {arm: len(sizes) * blocks * writes for arm in GATED_ARMS}
    matched = {arm: 0 for arm in GATED_ARMS}
    actual_verdicts = {arm: 0 for arm in GATED_ARMS}
    run_pids = {arm: {r['writer_pid'] for r in runs if r['arm'] == arm} for arm in GATED_ARMS}
    for event in verdicts:
        for arm in GATED_ARMS:
            if event.get('client_pid') in run_pids[arm]:
                actual_verdicts[arm] += 1
                break
    mismatches = []
    tagged_verdicts = []
    for run in runs:
        arm = run['arm']
        if arm not in GATED_ARMS:
            continue
        for i, row in enumerate(run['rows']):
            candidate = f"{run['target']}.cfs-shadow-{run['writer_pid']}-{i + 1}"
            key = (run['writer_pid'], run['target'], candidate)
            event = event_map.get(key)
            if (not event or event.get('new_sha256') != row['candidate_sha256'] or
                    event.get('decision') != 'admit'):
                mismatches.append({'arm': arm, 'key': key, 'reason': 'missing_hash_or_decision'})
            else:
                matched[arm] += 1
                tagged_verdicts.append({'arm': arm, **event})
    write_jsonl(out / 'gated_verdicts.jsonl', tagged_verdicts)

    rng = random.Random(seed + 2029)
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
            ('refmap-admit', 'persistent-admit', 'refmap_minus_persistent'),
            ('refmap-profiled-admit', 'file-profiled-admit', 'refmap_profiled_minus_file_profiled'),
            ('refmap-profiled-admit', 'refmap-admit', 'refmap_profile_observer_disturbance'),
            ('file-profiled-admit', 'persistent-admit', 'file_profile_observer_disturbance'),
            ('refmap-admit', 'no-gate', 'refmap_minus_no_gate'),
            ('persistent-admit', 'no-gate', 'persistent_minus_no_gate'),
        ):
            paired[name] = {
                'all_writes_block_mean': boot([block_latencies[(size, b, left)] - block_latencies[(size, b, right)]
                                               for b in range(blocks)], bootstrap, rng),
                'first_write': boot([first_latencies[(size, b, left)] - first_latencies[(size, b, right)]
                                     for b in range(blocks)], bootstrap, rng),
                'steady_writes_2_to_n': boot([steady_latencies[(size, b, left)] - steady_latencies[(size, b, right)]
                                              for b in range(blocks)], bootstrap, rng),
                'whole_writer_wall': boot([wall_latencies[(size, b, left)] - wall_latencies[(size, b, right)]
                                           for b in range(blocks)], bootstrap, rng),
            }
        direct = {}
        for arm in PROFILED_ARMS:
            direct[arm] = {name: boot([component_map[(size, b, arm)][name] for b in range(blocks)],
                                      bootstrap, rng) for name in component_names}
        direct_paired = {name: boot([component_map[(size, b, 'file-profiled-admit')][name] -
                                     component_map[(size, b, 'refmap-profiled-admit')][name]
                                     for b in range(blocks)], bootstrap, rng)
                         for name in component_names}
        summary_sizes[str(size)] = {'arms': arms, 'paired_ms': paired,
                                    'direct_components_ms': direct,
                                    'file_profiled_minus_refmap_profiled_components_ms': direct_paired}

    expected_profile_events = len(sizes) * blocks * writes * 2
    actual_profile_events = {arm: sum(e['arm'] == arm for e in profiles) for arm in PROFILED_ARMS}
    frozen_after = frozen_hashes()
    audit = {
        'expected_runs': expected_runs, 'actual_runs': len(runs),
        'expected_writes': expected_writes, 'actual_writes': sum(len(r['rows']) for r in runs),
        'duplicate_cells': duplicate_cells, 'run_checks_pass': all(r.get('all_checks') for r in runs),
        'expected_verdicts': expected_verdicts, 'actual_verdicts': actual_verdicts,
        'matched_verdicts': matched, 'verdict_mismatch_count': len(mismatches),
        'verdict_mismatches': mismatches[:20], 'duplicate_verdict_keys': len(verdicts) - len(event_map),
        'expected_profile_events_per_arm': expected_profile_events,
        'actual_profile_events': actual_profile_events,
        'profile_run_mismatch_count': len(profile_run_mismatches),
        'profile_run_mismatches': profile_run_mismatches[:20],
        'profile_component_blocks_expected_per_arm': len(sizes) * blocks,
        'profile_component_blocks_actual': {arm: sum(r['arm'] == arm for r in block_components)
                                             for arm in PROFILED_ARMS},
        'derived_component_min_ms': derived_min,
        'ref_sidecar_failures': [{'arm': r['arm'], 'target': r['target']} for r in runs
                                 if r['arm'] in ('refmap-admit', 'refmap-profiled-admit') and
                                 not r['checks'].get('no_filesystem_ref_sidecar', False)],
        'server_error_events': sum(e.get('event') in ('error', 'verdict_error', 'response_error') for e in events),
        'event_files': [str(p) for p in event_paths],
        'frozen_after': frozen_after,
        'frozen_unchanged': all(v['unchanged'] for v in frozen_after.values()),
    }
    audit['all_checks_pass'] = all([
        len(runs) == expected_runs, audit['actual_writes'] == expected_writes,
        duplicate_cells == 0, audit['run_checks_pass'],
        all(actual_verdicts[a] == expected_verdicts[a] and matched[a] == expected_verdicts[a] for a in GATED_ARMS),
        not mismatches, audit['duplicate_verdict_keys'] == 0,
        all(actual_profile_events[a] == expected_profile_events for a in PROFILED_ARMS),
        not profile_run_mismatches,
        all(audit['profile_component_blocks_actual'][a] == len(sizes) * blocks for a in PROFILED_ARMS),
        not audit['ref_sidecar_failures'], audit['server_error_events'] == 0,
        audit['frozen_unchanged'],
    ])
    summary = {
        'seed': seed, 'bootstrap_resamples': bootstrap,
        'method': 'five writes averaged within each block; first and writes 2..N separated; whole-block resampling; raw medians descriptive',
        'evidence': 'real file-ref and memfd-ref COW mechanism timings with frozen and profiled controls; no LLM-agent outcomes',
        'sizes': summary_sizes,
        'interpretation': [
            'Negative refmap-minus-persistent values favor memfd; positive file-profiled-minus-refmap-profiled component values favor memfd.',
            'open_register includes the real shadow open plus ref creation/mapping; it is not a pure mmap or memfd_create syscall timing.',
            'close_cleanup contains munmap plus ref-fd close for memfd and munmap plus ref-sidecar unlink for the file variant, along with other cleanup.',
            'Profiler disturbance is measured independently for file and memfd arms; profiled timings never replace uninstrumented end-to-end results.',
            'Total open/close values contain their named subcomponents and must not be added to them.',
            'Server elapsed time is not subtracted as an exact transport component.',
            'Results are Linux-specific and do not establish arbitrary multithreaded behavior or general liveness.',
        ],
        'inputs': {'write_runs_sha256': digest(out / 'write_runs.jsonl'),
                   'profiles_sha256': digest(out / 'profiles.jsonl'),
                   'profile_writes_sha256': digest(out / 'profile_writes.jsonl'),
                   'block_components_sha256': digest(out / 'block_components.jsonl'),
                   'run_config_sha256': digest(out / 'run_config.json'),
                   'event_sha256': {p.name: digest(p) for p in event_paths}},
    }
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n')
    (out / 'audit.json').write_text(json.dumps(audit, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'audit': audit, 'summary': str(out / 'summary.json')}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--bootstrap', type=int, default=5000)
    ap.add_argument('--seed', type=int, default=20261207)
    args = ap.parse_args()
    analyze(args.out.resolve(), args.bootstrap, args.seed)
