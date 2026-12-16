"""Whole-block audit and paired analysis for the WGA1 append-fd experiment."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import random
import statistics

from pipeline.analyze_cow_residual import boot, median, read_jsonl, write_jsonl
from pipeline.ast_cost_breakdown import make_source
from pipeline.refmap_registration import frozen_hashes
from pipeline.verdict_audit_append import validate_append_accounting

GATED_ARMS = ('persistent-openclose', 'persistent-append')


def digest(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def components(row: dict) -> dict:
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


def unique_map(rows: list[dict]) -> tuple[dict, int]:
    grouped: dict[tuple, list[dict]] = {}
    for row in rows:
        key = (row.get('client_pid'), row.get('target'), row.get('candidate'))
        grouped.setdefault(key, []).append(row)
    return ({key: values[0] for key, values in grouped.items() if len(values) == 1},
            sum(len(values) - 1 for values in grouped.values()))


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
    duplicate_cells = sum(1 for rows in by_cell.values() if len(rows) != 1)

    block_all, block_first, block_steady, block_wall = {}, {}, {}, {}
    raw_latencies: dict[tuple[int, str], list[float]] = {}
    expected_by_mode: dict[str, dict[tuple, tuple]] = {'openclose': {}, 'append': {}}
    for (size, block, arm), cell_runs in by_cell.items():
        if len(cell_runs) != 1:
            continue
        run = cell_runs[0]
        rows = run['rows']
        block_all[(size, block, arm)] = statistics.mean(row['latency_ms'] for row in rows)
        block_first[(size, block, arm)] = rows[0]['latency_ms']
        block_steady[(size, block, arm)] = statistics.mean(row['latency_ms'] for row in rows[1:])
        block_wall[(size, block, arm)] = run['wall_ms']
        raw_latencies.setdefault((size, arm), []).extend(row['latency_ms'] for row in rows)
        if arm in GATED_ARMS:
            mode = 'append' if arm.endswith('append') else 'openclose'
            for iteration, row in enumerate(rows):
                candidate = f"{run['target']}.cfs-shadow-{run['writer_pid']}-{iteration + 1}"
                expected_by_mode[mode][(run['writer_pid'], run['target'], candidate)] = (
                    run, iteration, row)

    tagged_verdicts, server_trace_writes = [], []
    actual_verdicts = {arm: 0 for arm in GATED_ARMS}
    matched_verdicts = {arm: 0 for arm in GATED_ARMS}
    actual_traces = {arm: 0 for arm in GATED_ARMS}
    matched_traces = {arm: 0 for arm in GATED_ARMS}
    mismatches, trace_link_failures = [], []
    duplicate_verdict_keys = duplicate_trace_keys = 0
    unexpected_verdicts = unexpected_traces = 0
    server_other_min = float('inf')
    all_events = []

    for mode in ('openclose', 'append'):
        event_paths = sorted(out.glob(f'{mode}-events-*.jsonl'))
        trace_paths = sorted(out.glob(f'{mode}-stages-*.jsonl'))
        events = [event for path in event_paths for event in read_jsonl(path)]
        traces = [row for path in trace_paths for row in read_jsonl(path)]
        all_events.extend(events)
        verdicts = [event for event in events if event.get('event') == 'verdict']
        verdict_map, duplicate_verdicts = unique_map(verdicts)
        trace_map, duplicate_traces = unique_map(traces)
        duplicate_verdict_keys += duplicate_verdicts
        duplicate_trace_keys += duplicate_traces
        request_by_seq = {event['seq']: event for event in events
                          if event.get('event') == 'request_received'}
        verdict_by_seq = {event['seq']: event for event in events
                          if event.get('event') in ('verdict', 'verdict_error')}
        expected = expected_by_mode[mode]
        unexpected_verdicts += sum(
            (event.get('client_pid'), event.get('target'), event.get('candidate')) not in expected
            for event in verdicts)
        unexpected_traces += sum(
            (row.get('client_pid'), row.get('target'), row.get('candidate')) not in expected
            for row in traces)
        for key, (run, iteration, write_row) in expected.items():
            arm, size, block = run['arm'], run['size'], run['block']
            event = verdict_map.get(key)
            trace = trace_map.get(key)
            if not event:
                mismatches.append({'arm': arm, 'key': key, 'reason': 'missing_verdict'})
                continue
            actual_verdicts[arm] += 1
            expected_old = hashlib.sha256(make_source(size, iteration, False).encode()).hexdigest()
            if (event.get('new_sha256') != write_row['candidate_sha256'] or
                    event.get('old_sha256') != expected_old or event.get('decision') != 'admit'):
                mismatches.append({'arm': arm, 'key': key, 'reason': 'old_new_hash_or_decision'})
            else:
                matched_verdicts[arm] += 1
            tagged_verdicts.append({'arm': arm, **event})
            if not trace:
                trace_link_failures.append({'arm': arm, 'key': key, 'reason': 'missing_trace'})
                continue
            actual_traces[arm] += 1
            request = request_by_seq.get(trace.get('request_seq'))
            verdict = verdict_by_seq.get(trace.get('verdict_seq'))
            stage_values = components(trace)
            server_other_min = min(
                server_other_min, stage_values['server_other'],
                stage_values['pre_verdict_other'], stage_values['request_audit_other'],
                stage_values['verdict_audit_other'])
            if (not request or not verdict or verdict.get('seq') != event.get('seq') or
                    verdict.get('request_seq') != request.get('seq') or
                    trace.get('trace_schema') != 'verdict-server-trace-v1' or
                    trace.get('outcome_event') != 'verdict' or trace.get('decision') != 'admit' or
                    trace.get('status') != 0 or
                    trace.get('new_sha256') != write_row['candidate_sha256'] or
                    trace.get('old_sha256') != expected_old or
                    abs(verdict.get('elapsed_ms', -1) - trace['pre_verdict_elapsed_ns'] / 1e6) > 1e-9):
                trace_link_failures.append({'arm': arm, 'key': key,
                                            'reason': 'seq_schema_decision_hash_elapsed'})
            else:
                matched_traces[arm] += 1
            server_trace_writes.append({
                'size': size, 'block': block, 'arm': arm, 'iteration': iteration,
                'writer_pid': run['writer_pid'], 'target': run['target'],
                'candidate_sha256': write_row['candidate_sha256'],
                'request_seq': trace['request_seq'], 'verdict_seq': trace['verdict_seq'],
                'components_ms': stage_values,
            })

    write_jsonl(out / 'gated_verdicts.jsonl', tagged_verdicts)
    write_jsonl(out / 'server_trace_writes.jsonl', server_trace_writes)
    block_server = []
    for arm in GATED_ARMS:
        for size in sizes:
            for block in range(blocks):
                rows = [row for row in server_trace_writes
                        if row['arm'] == arm and row['size'] == size and row['block'] == block]
                if len(rows) != writes:
                    continue
                names = list(rows[0]['components_ms'])
                block_server.append({
                    'size': size, 'block': block, 'arm': arm,
                    'components_ms': {
                        name: statistics.mean(row['components_ms'][name] for row in rows)
                        for name in names},
                })
    write_jsonl(out / 'block_server_components.jsonl', block_server)
    server_map = {(row['size'], row['block'], row['arm']): row['components_ms']
                  for row in block_server}
    server_names = list(next(iter(server_map.values()))) if server_map else []

    rng = random.Random(seed + 5119)
    summary_sizes = {}
    for size in sizes:
        arms = {}
        for arm in config['arms']:
            arms[arm] = {
                'raw_write_median_ms': median(raw_latencies[(size, arm)]),
                'all_writes_block_mean': boot(
                    [block_all[(size, b, arm)] for b in range(blocks)], bootstrap, rng),
                'first_write': boot(
                    [block_first[(size, b, arm)] for b in range(blocks)], bootstrap, rng),
                'steady_writes_2_to_n': boot(
                    [block_steady[(size, b, arm)] for b in range(blocks)], bootstrap, rng),
                'whole_writer_wall': boot(
                    [block_wall[(size, b, arm)] for b in range(blocks)], bootstrap, rng),
            }
        paired = {}
        for left, right, name in (
            ('persistent-append', 'persistent-openclose', 'append_minus_openclose'),
            ('persistent-openclose', 'no-gate', 'openclose_minus_no_gate'),
            ('persistent-append', 'no-gate', 'append_minus_no_gate'),
        ):
            paired[name] = {
                'all_writes_block_mean': boot(
                    [block_all[(size, b, left)] - block_all[(size, b, right)]
                     for b in range(blocks)], bootstrap, rng),
                'first_write': boot(
                    [block_first[(size, b, left)] - block_first[(size, b, right)]
                     for b in range(blocks)], bootstrap, rng),
                'steady_writes_2_to_n': boot(
                    [block_steady[(size, b, left)] - block_steady[(size, b, right)]
                     for b in range(blocks)], bootstrap, rng),
                'whole_writer_wall': boot(
                    [block_wall[(size, b, left)] - block_wall[(size, b, right)]
                     for b in range(blocks)], bootstrap, rng),
            }
        direct_server = {
            arm: {name: boot([server_map[(size, b, arm)][name] for b in range(blocks)],
                              bootstrap, rng) for name in server_names}
            for arm in GATED_ARMS}
        append_minus_openclose_server = {
            name: boot([server_map[(size, b, 'persistent-append')][name] -
                        server_map[(size, b, 'persistent-openclose')][name]
                        for b in range(blocks)], bootstrap, rng)
            for name in server_names}
        summary_sizes[str(size)] = {
            'arms': arms, 'paired_ms': paired,
            'direct_server_components_ms': direct_server,
            'append_minus_openclose_server_components_ms': append_minus_openclose_server,
        }

    expected_gated = {arm: len(sizes) * blocks * writes for arm in GATED_ARMS}
    append_audit = validate_append_accounting(out, min_servers=1)
    frozen_after = frozen_hashes()
    audit = {
        'expected_runs': expected_runs, 'actual_runs': len(runs),
        'expected_writes': expected_writes,
        'actual_writes': sum(len(run['rows']) for run in runs),
        'duplicate_cells': duplicate_cells,
        'run_checks_pass': all(run.get('all_checks') for run in runs),
        'expected_verdicts': expected_gated, 'actual_verdicts': actual_verdicts,
        'matched_verdicts': matched_verdicts, 'verdict_mismatch_count': len(mismatches),
        'verdict_mismatches': mismatches[:20], 'duplicate_verdict_keys': duplicate_verdict_keys,
        'unexpected_verdicts': unexpected_verdicts,
        'expected_trace_rows': expected_gated, 'actual_trace_rows': actual_traces,
        'matched_trace_rows': matched_traces,
        'trace_link_failure_count': len(trace_link_failures),
        'trace_link_failures': trace_link_failures[:20],
        'duplicate_trace_keys': duplicate_trace_keys,
        'unexpected_trace_rows': unexpected_traces,
        'server_component_blocks_actual': {
            arm: sum(row['arm'] == arm for row in block_server) for arm in GATED_ARMS},
        'derived_server_other_min_ms': server_other_min,
        'server_error_events': sum(
            event.get('event') in ('error', 'verdict_error', 'response_error')
            for event in all_events),
        'append_audit': append_audit,
        'frozen_after': frozen_after,
        'frozen_unchanged': all(value['unchanged'] for value in frozen_after.values()),
    }
    audit['all_checks_pass'] = all([
        len(runs) == expected_runs, audit['actual_writes'] == expected_writes,
        duplicate_cells == 0, audit['run_checks_pass'],
        all(actual_verdicts[arm] == expected_gated[arm] and
            matched_verdicts[arm] == expected_gated[arm] for arm in GATED_ARMS),
        not mismatches, duplicate_verdict_keys == 0, unexpected_verdicts == 0,
        all(actual_traces[arm] == expected_gated[arm] and
            matched_traces[arm] == expected_gated[arm] for arm in GATED_ARMS),
        not trace_link_failures, duplicate_trace_keys == 0, unexpected_traces == 0,
        all(audit['server_component_blocks_actual'][arm] == len(sizes) * blocks
            for arm in GATED_ARMS),
        server_other_min >= 0, audit['server_error_events'] == 0,
        append_audit['all_checks'], audit['frozen_unchanged'],
    ])
    summary = {
        'seed': seed, 'bootstrap_resamples': bootstrap,
        'method': 'five writes averaged within each randomized block; first/steady/wall separated; whole-block resampling; raw medians descriptive',
        'evidence': 'direct real persistent-server and COW-path mechanism timings; no LLM-agent outcomes',
        'sizes': summary_sizes,
        'interpretation': [
            'Both gated arms use the same frozen persistent SO and traced server protocol.',
            'append minus openclose isolates the intended audit-fd change with the same stage observer.',
            'audit_io_total is direct request+verdict write timing; append uses immediate os.write and openclose uses per-event open/write/close.',
            'No fsync is performed; crash visibility is not a durability or power-loss guarantee.',
            'Stage traces flush only at graceful shutdown and are never added to the frozen-format audit totals.',
            'Negative differences favor append; confidence intervals crossing zero are not evidence of no effect.',
            'Results are Linux mechanism measurements and do not establish agent success, production availability, or general liveness.',
        ],
        'inputs': {
            'write_runs_sha256': digest(out / 'write_runs.jsonl'),
            'run_config_sha256': digest(out / 'run_config.json'),
            'gated_verdicts_sha256': digest(out / 'gated_verdicts.jsonl'),
            'server_trace_writes_sha256': digest(out / 'server_trace_writes.jsonl'),
        },
    }
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n')
    (out / 'audit.json').write_text(json.dumps(audit, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'all_checks_pass': audit['all_checks_pass'],
                      'actual_writes': audit['actual_writes'],
                      'matched_verdicts': matched_verdicts,
                      'matched_trace_rows': matched_traces,
                      'append_audit': append_audit['all_checks']}, indent=2), flush=True)
    if not audit['all_checks_pass']:
        raise SystemExit(1)
