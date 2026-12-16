#!/usr/bin/env python3
"""Raw-only barrier handshake, interval-overlap and descriptive timing analysis."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import platform
import statistics
import sys

REAL_AGENT = {'execution_ready': False, 'cir': None, 'delta': None, 'pi': None,
              'pi_obs': None, 'wall': None, 'tail': None, 'throughput': None,
              'tokens': None, 'uptake': None}


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def median(values: list[float]) -> float | None:
    return statistics.median(values) if values else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    args = ap.parse_args()
    out = Path(args.out).resolve()
    raw_path = out / 'runs.jsonl'
    prereg = json.loads((out / 'PREREGISTRATION.json').read_text(encoding='utf-8'))
    summary = json.loads((out / 'summary.json').read_text(encoding='utf-8'))
    rows = [json.loads(line) for line in raw_path.read_text(encoding='utf-8').splitlines() if line.strip()]
    checks = []

    def check(name: str, actual, expected) -> None:
        checks.append({'id': name, 'passed': actual == expected, 'actual': actual, 'expected': expected})

    check('raw.count', len(rows), len(prereg['plan']))
    check('raw.summary_hash', summary['raw_runs_sha256'], sha(raw_path))
    check('raw.summary_status', summary['status'], 'passed')
    check('raw.plan_order', [r['run_id'] for r in rows], [r['run_id'] for r in prereg['plan']])
    counts = Counter()
    observations = []
    for row in rows:
        rid = row['run_id']
        parallel_events = [e for e in row['schedule_events'] if e['kind'] == 'parallel']
        check(f'{rid}.one_parallel', len(parallel_events), 1)
        check(f'{rid}.one_barrier', len(row['barrier_dispatches']), 1)
        event = parallel_events[0]
        barrier = row['barrier_dispatches'][0]
        close_action = next(a for a in event['actions'] if a['kind'] == 'close')
        write_action = next(a for a in event['actions'] if a['kind'] == 'write' and a.get('chunk') == 2)
        close = row['writer_reports'][close_action['role']]['attempts'][close_action.get('phase', 'initial')]
        write = row['writer_reports'][write_action['role']]['attempts'][write_action.get('phase', 'initial')]
        chunk = next(c for c in write['chunks'] if c['index'] == 2)
        close_interval = [close['close_started_epoch'], close['close_finished_epoch']]
        write_interval = [chunk['started_epoch'], chunk['finished_epoch']]
        release = barrier['release_epoch']
        ready_epochs = [r['ready_epoch'] for r in barrier['ready']]
        check(f'{rid}.ready_count', len(ready_epochs), 2)
        check(f'{rid}.release_after_ready', release >= max(ready_epochs), True)
        check(f'{rid}.operations_after_release',
              [close_interval[0] >= release, write_interval[0] >= release], [True, True])
        check(f'{rid}.barrier_id', barrier['barrier_id'], f"barrier-{event['event_index']:03d}")
        intersection = max(close_interval[0], write_interval[0]) <= min(close_interval[1], write_interval[1])
        dimensions = ['total', row['arm'], row['family'], f"n{row['n_writers']}",
                      f"scale:{row['scale']}", f"operation:{row['operation']}", f"case:{row['case']}"]
        for key in dimensions:
            counts[f'{key}:events'] += 1
            counts[f'{key}:intersections'] += int(intersection)
        observations.append({
            'run_id': rid, 'arm': row['arm'], 'family': row['family'], 'n_writers': row['n_writers'],
            'scale': row['scale'], 'operation': row['operation'], 'case': row['case'],
            'barrier_id': barrier['barrier_id'], 'ready_epochs': ready_epochs, 'release_epoch': release,
            'close_interval': close_interval, 'write_interval': write_interval,
            'interval_intersection': intersection,
            'release_to_close_start_ms': (close_interval[0] - release) * 1000,
            'release_to_write_start_ms': (write_interval[0] - release) * 1000,
            'close_duration_ms': (close_interval[1] - close_interval[0]) * 1000,
            'write_duration_ms': (write_interval[1] - write_interval[0]) * 1000,
            'wall_ms': row['wall_ms'],
        })
    check('global.barrier_events', counts['total:events'], len(rows))
    check('global.observations', len(observations), len(rows))
    check('global.no_new_gate_writes', summary['real_gated_writes'], prereg['expected']['real_gated_writes'])
    paired = []
    by_cell = {}
    for row in rows:
        key = (row['case'], row['family'], row['n_writers'], row['operation'], row['scale'])
        by_cell.setdefault(key, {})[row['arm']] = row
    for key, arms in sorted(by_cell.items()):
        if set(arms) != {'ack4', 'ack5'}:
            continue
        paired.append({'cell': {'case': key[0], 'family': key[1], 'n_writers': key[2],
                                'operation': key[3], 'scale': key[4]},
                       'ack5_minus_ack4_wall_ms': arms['ack5']['wall_ms'] - arms['ack4']['wall_ms']})
    paired_timing = []
    for scale in prereg['scales']:
        values = [p['ack5_minus_ack4_wall_ms'] for p in paired if p['cell']['scale'] == scale]
        paired_timing.append({'scale': scale, 'pairs': len(values),
                              'ack5_minus_ack4_wall_ms_median': median(values),
                              'min': min(values) if values else None, 'max': max(values) if values else None,
                              'descriptive_only': True, 'population_significance_claimed': False})
    report = {
        'schema': 'ack5-barrier-overlap-raw-only-analysis-v1',
        'created_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
        'development': prereg['development'], 'seed': prereg['seed'],
        'raw_records': len(rows), 'raw_runs_sha256': sha(raw_path),
        'preregistration_sha256': sha(out / 'PREREGISTRATION.json'),
        'summary_sha256': sha(out / 'summary.json'),
        'analysis_script_sha256': sha(Path(__file__).resolve()),
        'barrier_events': counts['total:events'],
        'observed_interval_intersections': counts['total:intersections'],
        'counts': dict(counts), 'observations': observations,
        'paired_descriptive_timing': paired_timing,
        'checks': checks, 'checks_passed': sum(c['passed'] for c in checks), 'checks_total': len(checks),
        'status': 'passed' if all(c['passed'] for c in checks) else 'failed',
        'real_gated_writes_added': 0, 'real_agent': REAL_AGENT,
        'environment': {'python': sys.version, 'platform': platform.platform(), 'kernel': platform.release()},
        'interpretation': ('Observed writer-reported close/final-chunk operation-window intersection after a real '
                           'ready/release barrier, without an artificial post-release delay. This is not '
                           'instruction-level simultaneity, arbitrary-schedule liveness or real-Agent evidence.'),
        'positive_intersection_required_for_gate': False,
    }
    path = out / 'OVERLAP_TIMING_ANALYSIS.json'
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': report['status'], 'records': len(rows),
                      'intersections': report['observed_interval_intersections'],
                      'checks': f"{report['checks_passed']}/{report['checks_total']}",
                      'report': str(path), 'sha256': sha(path), 'real_gated_writes_added': 0},
                     ensure_ascii=False, indent=2))
    return 0 if report['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
