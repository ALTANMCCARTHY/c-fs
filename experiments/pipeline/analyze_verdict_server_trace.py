"""Whole-block bootstrap and full-event audit for verdict server stage traces."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import random
import statistics

from pipeline.analyze_cow_residual import boot, median, read_jsonl, write_jsonl
from pipeline.analyze_refmap_registration import components as c_components
from pipeline.ast_cost_breakdown import make_source
from pipeline.refmap_registration import frozen_hashes

GATED_ARMS = ('persistent-frozen', 'persistent-trace', 'profiled-frozen', 'profiled-trace')
PROFILED_ARMS = ('profiled-frozen', 'profiled-trace')
TRACE_ARMS = ('persistent-trace', 'profiled-trace')


def digest(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def server_components(row: dict) -> dict:
    stages = row['stages_ns']
    values = {name: value / 1e6 for name, value in stages.items()}
    values.update({
        'receive_total': (stages['receive_header'] + stages['receive_payload']) / 1e6,
        'read_total': (stages['read_old'] + stages['read_new']) / 1e6,
        'ast_total': (stages['ast_old'] + stages['ast_new']) / 1e6,
        'hash_total': (stages['hash_old'] + stages['hash_new']) / 1e6,
        'audit_total': (stages['request_audit_total'] + stages['verdict_audit_total']) / 1e6,
        'audit_json_total': (stages['request_audit_json'] + stages['verdict_audit_json']) / 1e6,
        'audit_io_total': (stages['request_audit_io'] + stages['verdict_audit_io']) / 1e6,
        'audit_lock_wait_total': (stages['request_audit_lock_wait'] + stages['verdict_audit_lock_wait']) / 1e6,
        'audit_other_total': (stages['request_audit_other'] + stages['verdict_audit_other']) / 1e6,
        'pre_verdict_elapsed': row['pre_verdict_elapsed_ns'] / 1e6,
        'handle_total': row['handle_total_ns'] / 1e6,
    })
    return values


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
    duplicate_cells = sum(1 for rows in by_cell.values() if len(rows) != 1)

    block_latencies, first_latencies, steady_latencies, wall_latencies = {}, {}, {}, {}
    raw_latencies: dict[tuple[int, str], list[float]] = {}
    expected_by_key = {}
    for (size, block, arm), cell_runs in by_cell.items():
        if len(cell_runs) != 1:
            continue
        run = cell_runs[0]
        rows = run['rows']
        block_latencies[(size, block, arm)] = statistics.mean(row['latency_ms'] for row in rows)
        first_latencies[(size, block, arm)] = rows[0]['latency_ms']
        steady_latencies[(size, block, arm)] = statistics.mean(row['latency_ms'] for row in rows[1:])
        wall_latencies[(size, block, arm)] = run['wall_ms']
        raw_latencies.setdefault((size, arm), []).extend(row['latency_ms'] for row in rows)
        if arm in GATED_ARMS:
            for iteration, row in enumerate(rows):
                candidate = f"{run['target']}.cfs-shadow-{run['writer_pid']}-{iteration + 1}"
                key = (run['writer_pid'], run['target'], candidate)
                expected_by_key[key] = (run, iteration, row)

    profile_map: dict[tuple[int, int, str, int], list[dict]] = {}
    for event in profiles:
        key = (event['size'], event['block'], event['arm'], event['pid'])
        profile_map.setdefault(key, []).append(event)
    profile_components = {}
    profile_writes, block_c_components = [], []
    profile_run_mismatches = []
    derived_c_min = float('inf')
    for run in runs:
        if run['arm'] not in PROFILED_ARMS:
            continue
        key = (run['size'], run['block'], run['arm'], run['writer_pid'])
        events = sorted(profile_map.get(key, []), key=lambda event: event['seq'])
        if len(events) != writes * 2:
            profile_run_mismatches.append({'key': key, 'events': len(events)})
            continue
        run_components = []
        for iteration in range(writes):
            op, close = events[iteration * 2], events[iteration * 2 + 1]
            if op['event'] != 'open' or close['event'] != 'close' or op['shadow'] != close['shadow']:
                profile_run_mismatches.append({'key': key, 'iteration': iteration, 'reason': 'event_pair'})
                continue
            value = c_components(op, close, run['rows'][iteration]['latency_ms'])
            derived_c_min = min(derived_c_min, value['prepare_other'], value['open_other'],
                                value['close_other'], value['worker_other'])
            profile_components[(run['size'], run['block'], run['arm'], iteration)] = value
            run_components.append(value)
            profile_writes.append({'size': run['size'], 'block': run['block'], 'arm': run['arm'],
                                   'iteration': iteration, 'writer_pid': run['writer_pid'],
                                   'target': run['target'], 'shadow': op['shadow'],
                                   'latency_ms': run['rows'][iteration]['latency_ms'],
                                   'candidate_sha256': run['rows'][iteration]['candidate_sha256'],
                                   'components_ms': value})
        if len(run_components) == writes:
            names = list(run_components[0])
            block_c_components.append({'size': run['size'], 'block': run['block'], 'arm': run['arm'],
                                       'components_ms': {name: statistics.mean(c[name] for c in run_components)
                                                         for name in names}})
    write_jsonl(out / 'profile_writes.jsonl', profile_writes)
    write_jsonl(out / 'block_c_components.jsonl', block_c_components)
    c_component_map = {(row['size'], row['block'], row['arm']): row['components_ms']
                       for row in block_c_components}
    c_component_names = list(next(iter(c_component_map.values()))) if c_component_map else []

    frozen_event_paths = sorted(out.glob('frozen-events-*.jsonl'))
    trace_event_paths = sorted(out.glob('trace-events-*.jsonl'))
    trace_paths = sorted(out.glob('trace-stages-*.jsonl'))
    frozen_events = [event for path in frozen_event_paths for event in read_jsonl(path)]
    trace_events = [event for path in trace_event_paths for event in read_jsonl(path)]
    all_events = frozen_events + trace_events
    verdicts = [event for event in all_events if event.get('event') == 'verdict']
    verdict_lists: dict[tuple, list[dict]] = {}
    for event in verdicts:
        key = (event.get('client_pid'), event.get('target'), event.get('candidate'))
        verdict_lists.setdefault(key, []).append(event)
    verdict_map = {key: values[0] for key, values in verdict_lists.items() if len(values) == 1}
    duplicate_verdict_keys = sum(len(values) - 1 for values in verdict_lists.values())
    traces = [row for path in trace_paths for row in read_jsonl(path)]
    trace_lists: dict[tuple, list[dict]] = {}
    for row in traces:
        key = (row.get('client_pid'), row.get('target'), row.get('candidate'))
        trace_lists.setdefault(key, []).append(row)
    trace_map = {key: values[0] for key, values in trace_lists.items() if len(values) == 1}
    duplicate_trace_keys = sum(len(values) - 1 for values in trace_lists.values())
    trace_request_by_seq = {event['seq']: event for event in trace_events if event.get('event') == 'request_received'}
    trace_verdict_by_seq = {event['seq']: event for event in trace_events
                            if event.get('event') in ('verdict', 'verdict_error')}

    actual_verdicts = {arm: 0 for arm in GATED_ARMS}
    actual_traces = {arm: 0 for arm in TRACE_ARMS}
    matched_verdicts = {arm: 0 for arm in GATED_ARMS}
    matched_traces = {arm: 0 for arm in TRACE_ARMS}
    mismatches, trace_link_failures = [], []
    tagged_verdicts, server_trace_writes, alignment_writes = [], [], []
    server_other_min = float('inf')
    for key, (run, iteration, write_row) in expected_by_key.items():
        arm, size, block = run['arm'], run['size'], run['block']
        event = verdict_map.get(key)
        if not event:
            mismatches.append({'arm': arm, 'key': key, 'reason': 'missing_verdict'})
            continue
        actual_verdicts[arm] += 1
        expected_old_hash = hashlib.sha256(make_source(size, iteration, False).encode()).hexdigest()
        if (event.get('new_sha256') != write_row['candidate_sha256'] or
                event.get('old_sha256') != expected_old_hash or event.get('decision') != 'admit'):
            mismatches.append({'arm': arm, 'key': key, 'reason': 'old_new_hash_or_decision'})
        else:
            matched_verdicts[arm] += 1
        tagged_verdicts.append({'arm': arm, **event})
        if arm in PROFILED_ARMS:
            c_value = profile_components.get((size, block, arm, iteration))
            if c_value:
                alignment = {'c_close_verdict': c_value['close_verdict'],
                             'server_pre_verdict': event['elapsed_ms'],
                             'c_minus_server_pre_verdict': c_value['close_verdict'] - event['elapsed_ms']}
                if arm == 'profiled-trace':
                    trace = trace_map.get(key)
                    if trace:
                        alignment.update({'server_handle_total': trace['handle_total_ns'] / 1e6,
                                          'c_minus_server_handle': c_value['close_verdict'] - trace['handle_total_ns'] / 1e6})
                alignment_writes.append({'size': size, 'block': block, 'arm': arm, 'iteration': iteration,
                                         'writer_pid': run['writer_pid'], 'target': run['target'],
                                         'components_ms': alignment})
        if arm not in TRACE_ARMS:
            continue
        trace = trace_map.get(key)
        if not trace:
            trace_link_failures.append({'arm': arm, 'key': key, 'reason': 'missing_trace'})
            continue
        actual_traces[arm] += 1
        request = trace_request_by_seq.get(trace.get('request_seq'))
        verdict = trace_verdict_by_seq.get(trace.get('verdict_seq'))
        stage_values = server_components(trace)
        server_other_min = min(server_other_min, stage_values['server_other'],
                               stage_values['pre_verdict_other'], stage_values['request_audit_other'],
                               stage_values['verdict_audit_other'])
        if (not request or not verdict or verdict.get('seq') != event.get('seq') or
                verdict.get('request_seq') != request.get('seq') or
                trace.get('trace_schema') != 'verdict-server-trace-v1' or
                trace.get('outcome_event') != 'verdict' or trace.get('decision') != 'admit' or
                trace.get('status') != 0 or trace.get('new_sha256') != write_row['candidate_sha256'] or
                trace.get('old_sha256') != expected_old_hash or
                abs(verdict.get('elapsed_ms', -1) - trace['pre_verdict_elapsed_ns'] / 1e6) > 1e-9):
            trace_link_failures.append({'arm': arm, 'key': key, 'reason': 'seq_schema_decision_hash_elapsed'})
        else:
            matched_traces[arm] += 1
        server_trace_writes.append({'size': size, 'block': block, 'arm': arm, 'iteration': iteration,
                                    'writer_pid': run['writer_pid'], 'target': run['target'],
                                    'candidate_sha256': write_row['candidate_sha256'],
                                    'request_seq': trace['request_seq'], 'verdict_seq': trace['verdict_seq'],
                                    'components_ms': stage_values})
    write_jsonl(out / 'gated_verdicts.jsonl', tagged_verdicts)
    write_jsonl(out / 'server_trace_writes.jsonl', server_trace_writes)
    write_jsonl(out / 'server_c_alignment.jsonl', alignment_writes)

    block_server_components = []
    for arm in TRACE_ARMS:
        for size in sizes:
            for block in range(blocks):
                rows = [row for row in server_trace_writes
                        if row['arm'] == arm and row['size'] == size and row['block'] == block]
                if len(rows) != writes:
                    continue
                names = list(rows[0]['components_ms'])
                block_server_components.append({'size': size, 'block': block, 'arm': arm,
                    'components_ms': {name: statistics.mean(row['components_ms'][name] for row in rows)
                                      for name in names}})
    write_jsonl(out / 'block_server_components.jsonl', block_server_components)
    server_component_map = {(row['size'], row['block'], row['arm']): row['components_ms']
                            for row in block_server_components}
    server_component_names = list(next(iter(server_component_map.values()))) if server_component_map else []
    block_alignment = []
    for arm in PROFILED_ARMS:
        for size in sizes:
            for block in range(blocks):
                rows = [row for row in alignment_writes
                        if row['arm'] == arm and row['size'] == size and row['block'] == block]
                if len(rows) != writes:
                    continue
                names = list(rows[0]['components_ms'])
                block_alignment.append({'size': size, 'block': block, 'arm': arm,
                    'components_ms': {name: statistics.mean(row['components_ms'][name] for row in rows)
                                      for name in names}})
    alignment_map = {(row['size'], row['block'], row['arm']): row['components_ms'] for row in block_alignment}

    rng = random.Random(seed + 3037)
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
            ('persistent-trace', 'persistent-frozen', 'trace_server_observer_disturbance'),
            ('profiled-frozen', 'persistent-frozen', 'c_profiler_disturbance_frozen_server'),
            ('profiled-trace', 'persistent-trace', 'c_profiler_disturbance_trace_server'),
            ('profiled-trace', 'profiled-frozen', 'trace_server_disturbance_with_c_profiler'),
            ('profiled-trace', 'persistent-frozen', 'combined_observers_minus_frozen'),
            ('persistent-frozen', 'no-gate', 'persistent_frozen_minus_no_gate'),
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
        direct_c = {arm: {name: boot([c_component_map[(size, b, arm)][name] for b in range(blocks)],
                                      bootstrap, rng) for name in c_component_names}
                    for arm in PROFILED_ARMS}
        direct_server = {arm: {name: boot([server_component_map[(size, b, arm)][name] for b in range(blocks)],
                                           bootstrap, rng) for name in server_component_names}
                         for arm in TRACE_ARMS}
        trace_minus_frozen_c = {name: boot([c_component_map[(size, b, 'profiled-trace')][name] -
                                            c_component_map[(size, b, 'profiled-frozen')][name]
                                            for b in range(blocks)], bootstrap, rng)
                                for name in c_component_names}
        alignment = {arm: {name: boot([alignment_map[(size, b, arm)][name] for b in range(blocks)],
                                       bootstrap, rng)
                           for name in alignment_map[(size, 0, arm)]}
                     for arm in PROFILED_ARMS}
        summary_sizes[str(size)] = {'arms': arms, 'paired_ms': paired,
                                    'direct_c_components_ms': direct_c,
                                    'profiled_trace_minus_profiled_frozen_c_components_ms': trace_minus_frozen_c,
                                    'direct_server_components_ms': direct_server,
                                    'server_c_alignment_ms': alignment}

    expected_verdicts = {arm: len(sizes) * blocks * writes for arm in GATED_ARMS}
    expected_traces = {arm: len(sizes) * blocks * writes for arm in TRACE_ARMS}
    expected_profile_events = len(sizes) * blocks * writes * 2
    unexpected_verdicts = [event for event in verdicts
                           if (event.get('client_pid'), event.get('target'), event.get('candidate')) not in expected_by_key]
    unexpected_traces = [row for row in traces
                         if (row.get('client_pid'), row.get('target'), row.get('candidate')) not in expected_by_key]
    frozen_after = frozen_hashes()
    audit = {
        'expected_runs': expected_runs, 'actual_runs': len(runs),
        'expected_writes': expected_writes, 'actual_writes': sum(len(run['rows']) for run in runs),
        'duplicate_cells': duplicate_cells, 'run_checks_pass': all(run.get('all_checks') for run in runs),
        'expected_verdicts': expected_verdicts, 'actual_verdicts': actual_verdicts,
        'matched_verdicts': matched_verdicts, 'verdict_mismatch_count': len(mismatches),
        'verdict_mismatches': mismatches[:20], 'duplicate_verdict_keys': duplicate_verdict_keys,
        'unexpected_verdicts': len(unexpected_verdicts),
        'expected_trace_rows': expected_traces, 'actual_trace_rows': actual_traces,
        'matched_trace_rows': matched_traces, 'trace_link_failure_count': len(trace_link_failures),
        'trace_link_failures': trace_link_failures[:20], 'duplicate_trace_keys': duplicate_trace_keys,
        'unexpected_trace_rows': len(unexpected_traces),
        'expected_profile_events_per_arm': expected_profile_events,
        'actual_profile_events': {arm: sum(event['arm'] == arm for event in profiles) for arm in PROFILED_ARMS},
        'profile_run_mismatch_count': len(profile_run_mismatches),
        'profile_run_mismatches': profile_run_mismatches[:20],
        'profile_component_blocks_actual': {arm: sum(row['arm'] == arm for row in block_c_components)
                                             for arm in PROFILED_ARMS},
        'server_component_blocks_actual': {arm: sum(row['arm'] == arm for row in block_server_components)
                                            for arm in TRACE_ARMS},
        'alignment_blocks_actual': {arm: sum(row['arm'] == arm for row in block_alignment)
                                     for arm in PROFILED_ARMS},
        'derived_c_component_min_ms': derived_c_min, 'derived_server_other_min_ms': server_other_min,
        'server_error_events': sum(event.get('event') in ('error', 'verdict_error', 'response_error')
                                   for event in all_events),
        'event_files': [str(path) for path in frozen_event_paths + trace_event_paths],
        'trace_files': [str(path) for path in trace_paths],
        'frozen_after': frozen_after,
        'frozen_unchanged': all(value['unchanged'] for value in frozen_after.values()),
    }
    audit['all_checks_pass'] = all([
        len(runs) == expected_runs, audit['actual_writes'] == expected_writes,
        duplicate_cells == 0, audit['run_checks_pass'],
        all(actual_verdicts[arm] == expected_verdicts[arm] and matched_verdicts[arm] == expected_verdicts[arm]
            for arm in GATED_ARMS),
        not mismatches, duplicate_verdict_keys == 0, not unexpected_verdicts,
        all(actual_traces[arm] == expected_traces[arm] and matched_traces[arm] == expected_traces[arm]
            for arm in TRACE_ARMS),
        not trace_link_failures, duplicate_trace_keys == 0, not unexpected_traces,
        all(audit['actual_profile_events'][arm] == expected_profile_events for arm in PROFILED_ARMS),
        not profile_run_mismatches,
        all(audit['profile_component_blocks_actual'][arm] == len(sizes) * blocks for arm in PROFILED_ARMS),
        all(audit['server_component_blocks_actual'][arm] == len(sizes) * blocks for arm in TRACE_ARMS),
        all(audit['alignment_blocks_actual'][arm] == len(sizes) * blocks for arm in PROFILED_ARMS),
        derived_c_min >= -0.000001, server_other_min >= 0,
        audit['server_error_events'] == 0, audit['frozen_unchanged'],
    ])
    summary = {
        'seed': seed, 'bootstrap_resamples': bootstrap,
        'method': 'five writes averaged within each randomized block; first/steady/wall separated; whole-block resampling; raw medians descriptive',
        'evidence': 'direct real persistent-server and C-path mechanism timings with frozen controls; no LLM-agent outcomes',
        'sizes': summary_sizes,
        'interpretation': [
            'AST old/new include parsing and contract extraction; symbol_diff excludes AST parsing and file reads.',
            'Hash old/new are direct SHA-256 durations; audit totals contain lock, JSON, file I/O and audit-other.',
            'Do not add audit totals to their subcomponents, or handle totals to their named stages.',
            'C close_verdict covers the complete client socket call. C minus server handle is client/transport/accept-scheduling residual, not a pure network RTT.',
            'Frozen-server and C-profiler observer disturbances are independently paired; direct stage values never replace uninstrumented end-to-end results.',
            'Stage traces use the original two audit writes per request and flush in-memory observer rows only at graceful shutdown.',
            'Results are Linux mechanism measurements and do not establish agent success, arbitrary multithreaded behavior or general liveness.',
        ],
        'inputs': {'write_runs_sha256': digest(out / 'write_runs.jsonl'),
                   'profiles_sha256': digest(out / 'profiles.jsonl'),
                   'profile_writes_sha256': digest(out / 'profile_writes.jsonl'),
                   'block_c_components_sha256': digest(out / 'block_c_components.jsonl'),
                   'server_trace_writes_sha256': digest(out / 'server_trace_writes.jsonl'),
                   'block_server_components_sha256': digest(out / 'block_server_components.jsonl'),
                   'server_c_alignment_sha256': digest(out / 'server_c_alignment.jsonl'),
                   'run_config_sha256': digest(out / 'run_config.json'),
                   'event_sha256': {path.name: digest(path) for path in frozen_event_paths + trace_event_paths},
                   'trace_sha256': {path.name: digest(path) for path in trace_paths}},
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
