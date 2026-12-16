"""Block-paired analysis and event-level audit for persistent AST verdicts."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import statistics

from pipeline.analyze_ast_cost import describe, paired, read_jsonl, sha256

ARMS = ('no-gate', 'fresh-admit', 'persistent-admit', 'fresh-deny', 'persistent-deny')


def analyze(out: Path, bootstrap_iterations: int = 5000, seed: int = 20261207) -> dict:
    runs = read_jsonl(out / 'write_runs.jsonl')
    config = json.loads((out / 'run_config.json').read_text())
    sizes = config['sizes']
    events_path = Path(config['server_events'])
    events = read_jsonl(events_path)
    verdicts = [e for e in events if e['event'] in ('verdict', 'verdict_error')]
    requests = {e['seq']: e for e in events if e['event'] == 'request_received'}
    expected_events = []
    for run in runs:
        if run['arm'].startswith('persistent'):
            for attempt in run['rows']:
                expected_events.append((run, attempt))

    event_mismatches = []
    for index, ((run, attempt), event) in enumerate(zip(expected_events, verdicts)):
        expected_decision = 'deny' if run['arm'].endswith('deny') else 'admit'
        request = requests.get(event.get('request_seq'), {})
        problems = []
        if event.get('decision') != expected_decision:
            problems.append('decision')
        if event.get('target') != run['target'] or request.get('target') != run['target']:
            problems.append('target')
        if event.get('new_sha256') != attempt['candidate_sha256']:
            problems.append('candidate_sha256')
        if event.get('client_pid') != run['writer_pid'] or request.get('client_pid') != run['writer_pid']:
            problems.append('client_pid')
        if problems:
            event_mismatches.append({'index': index, 'size': run['size'], 'block': run['block'],
                                     'arm': run['arm'], 'iteration': attempt['iteration'],
                                     'problems': problems})
    if len(verdicts) != len(expected_events):
        event_mismatches.append({'count_mismatch': {'expected': len(expected_events), 'actual': len(verdicts)}})

    writes = {}
    write_failures = []
    for size in sizes:
        size_runs = [r for r in runs if r['size'] == size]
        block = {'arms': {}, 'paired_block_mean_deltas_ms': {}, 'server_verdict_ms': {}}
        maps: dict[str, dict[int, float]] = {}
        for arm in ARMS:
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
        pair_specs = [
            ('fresh_admit_minus_persistent_admit', 'fresh-admit', 'persistent-admit'),
            ('fresh_deny_minus_persistent_deny', 'fresh-deny', 'persistent-deny'),
            ('persistent_admit_minus_no_gate', 'persistent-admit', 'no-gate'),
            ('persistent_deny_minus_no_gate', 'persistent-deny', 'no-gate'),
            ('fresh_admit_minus_no_gate', 'fresh-admit', 'no-gate'),
            ('fresh_deny_minus_no_gate', 'fresh-deny', 'no-gate'),
            ('persistent_deny_minus_admit', 'persistent-deny', 'persistent-admit'),
        ]
        for label, left, right in pair_specs:
            result = paired(f'n{size}:{label}', [maps[left][b] for b in common],
                            [maps[right][b] for b in common], bootstrap_iterations, seed)
            result['cluster_unit'] = f"mean of {config['writes_per_arm_block']} writes within one randomized block"
            if label.startswith('fresh_') and 'persistent' in label:
                result['median_latency_ratio_left_over_right'] = result['left_median'] / result['right_median']
                result['median_relative_latency_reduction'] = (
                    (result['left_median'] - result['right_median']) / result['left_median'])
            block['paired_block_mean_deltas_ms'][label] = result
        size_verdicts = [e for (run, _), e in zip(expected_events, verdicts)
                         if run['size'] == size and isinstance(e, dict)]
        for decision in ('admit', 'deny'):
            selected = [e['elapsed_ms'] for e in size_verdicts if e.get('decision') == decision]
            if selected:
                block['server_verdict_ms'][decision] = describe(selected)
        writes[str(size)] = block

    response_errors = [e for e in events if e['event'] == 'response_error']
    audit = {
        'write_runs': len(runs),
        'expected_write_runs': len(sizes) * config['blocks'] * len(ARMS),
        'write_attempts': sum(len(r['rows']) for r in runs),
        'expected_write_attempts': len(sizes) * config['blocks'] * len(ARMS) * config['writes_per_arm_block'],
        'persistent_attempts': len(expected_events),
        'server_verdict_events': len(verdicts),
        'event_mismatches': event_mismatches,
        'response_errors': response_errors,
        'write_run_failures': write_failures,
        'all_counts_match': (len(runs) == len(sizes) * config['blocks'] * len(ARMS) and
                             sum(len(r['rows']) for r in runs) == len(sizes) * config['blocks'] * len(ARMS) * config['writes_per_arm_block']),
        'all_checks_pass': (not event_mismatches and not response_errors and not write_failures and
                            len(runs) == len(sizes) * config['blocks'] * len(ARMS) and
                            sum(len(r['rows']) for r in runs) == len(sizes) * config['blocks'] * len(ARMS) * config['writes_per_arm_block']),
        'input_sha256': {'write_runs.jsonl': sha256(out / 'write_runs.jsonl'),
                         'run_config.json': sha256(out / 'run_config.json'),
                         'server_events.jsonl': sha256(events_path)},
        'analyzer_sha256': sha256(Path(__file__).resolve()),
        'statistical_unit': 'mean of writes within one randomized block; bootstrap whole blocks, never individual writes',
        'event_audit': 'ordered persistent attempts matched to server verdict decision, target, candidate SHA-256 and writer PID',
        'evidence_boundaries': [
            'fresh and persistent arms use separate real compiled gates; frozen fresh binary is unchanged',
            'persistent server audit logging and hashing are included in the measured path',
            'single-CPU affinity is inherited by driver, writers and server',
            'paired CIs apply to latency deltas; ratios are descriptive and have no ratio CI',
            'no LLM agents, CIR, Delta, Pi or Pi_obs are measured',
        ],
    }
    summary = {'config': config, 'writes_by_size': writes,
               'audit_sha256_input': audit['input_sha256'], 'evidence': config['evidence']}
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n')
    (out / 'audit.json').write_text(json.dumps(audit, ensure_ascii=False, indent=2) + '\n')
    if not audit['all_checks_pass']:
        raise RuntimeError(f'persistent benchmark audit failed: {audit}')
    return summary


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True, type=Path)
    ap.add_argument('--bootstrap', type=int, default=5000)
    ap.add_argument('--seed', type=int, default=20261207)
    args = ap.parse_args()
    summary = analyze(args.out.resolve(), args.bootstrap, args.seed)
    print(json.dumps({'out': str(args.out), 'writes_by_size': summary['writes_by_size']},
                     ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
