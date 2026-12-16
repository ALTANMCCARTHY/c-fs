#!/usr/bin/env python3
"""Posthoc raw-only timing/overlap analysis for the v0.57 formal matrix."""
from __future__ import annotations
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import statistics

R = Path('/home/user/Doubao/chats/38458499645828354')
O = R / 'experiments/results/ast_ack5_adversarial_scale/formal02'
RAW = O / 'runs.jsonl'


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def interval_intersects(a0: float, a1: float, b0: float, b1: float) -> bool:
    return max(a0, b0) <= min(a1, b1)


rows = [json.loads(line) for line in RAW.read_text(encoding='utf-8').splitlines() if line.strip()]
summary = json.loads((O / 'summary.json').read_text(encoding='utf-8'))
assert len(rows) == 768 and summary['raw_runs_sha256'] == sha(RAW)
assert summary['status'] == 'passed' and summary['real_gated_writes'] == 4224
windows = []
for row in rows:
    reports = row['writer_reports']
    for window in row['required_partial_windows']:
        close = reports[window['close_role']]['attempts'][window['close_phase']]
        assert close['close_started_epoch'] is not None and close['close_finished_epoch'] is not None
        for peer in window['partial_peers']:
            attempt = reports[peer['role']]['attempts'][peer['phase']]
            chunk = next(c for c in attempt['chunks'] if c['index'] == 2)
            overlap = interval_intersects(close['close_started_epoch'], close['close_finished_epoch'],
                                          chunk['started_epoch'], chunk['finished_epoch'])
            windows.append({'run_id': row['run_id'], 'arm': row['arm'], 'scale': row['scale'],
                            'family': row['family'], 'n_writers': row['n_writers'],
                            'close_role': window['close_role'], 'close_phase': window['close_phase'],
                            'peer_role': peer['role'], 'peer_phase': peer['phase'],
                            'close_start': close['close_started_epoch'], 'close_end': close['close_finished_epoch'],
                            'chunk_start': chunk['started_epoch'], 'chunk_end': chunk['finished_epoch'],
                            'intersects': overlap})

counts = Counter()
by_scale, by_family = defaultdict(Counter), defaultdict(Counter)
records_with_overlap = set()
for window in windows:
    counts['windows'] += 1
    counts['intersections'] += int(window['intersects'])
    for key, group in ((f"scale:{window['scale']}", by_scale), (window['family'], by_family)):
        group[key]['windows'] += 1
        group[key]['intersections'] += int(window['intersects'])
    if window['intersects']:
        records_with_overlap.add(window['run_id'])

pairs = defaultdict(dict)
for row in rows:
    key = tuple(row[k] for k in ('case', 'family', 'n_writers', 'operation', 'scale'))
    pairs[key][row['arm']] = row['wall_ms']
assert len(pairs) == 384 and all(set(pair) == {'ack4', 'ack5'} for pair in pairs.values())
timing = []
for scale in (1, 16, 64):
    deltas = [pair['ack5'] - pair['ack4'] for key, pair in pairs.items() if key[-1] == scale]
    ack4 = [pair['ack4'] for key, pair in pairs.items() if key[-1] == scale]
    ack5 = [pair['ack5'] for key, pair in pairs.items() if key[-1] == scale]
    timing.append({'scale': scale, 'pairs': len(deltas),
                   'ack4_wall_ms_median': statistics.median(ack4),
                   'ack5_wall_ms_median': statistics.median(ack5),
                   'ack5_minus_ack4_ms_mean': statistics.fmean(deltas),
                   'ack5_minus_ack4_ms_median': statistics.median(deltas),
                   'positive_pairs': sum(d > 0 for d in deltas), 'negative_pairs': sum(d < 0 for d in deltas),
                   'zero_pairs': sum(d == 0 for d in deltas), 'descriptive_only': True})

report = {
    'schema': 'ack5-adversarial-scale-raw-timing-analysis-v1',
    'created_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
    'raw_runs_sha256': sha(RAW), 'summary_sha256': sha(O / 'summary.json'),
    'records': len(rows), 'required_partial_peer_windows': len(windows),
    'observed_interval_intersections': counts['intersections'],
    'records_with_at_least_one_intersection': len(records_with_overlap),
    'intersection_fraction_of_windows': counts['intersections'] / len(windows) if windows else None,
    'by_scale': {k: dict(v) for k, v in sorted(by_scale.items())},
    'by_family': {k: dict(v) for k, v in sorted(by_family.items())},
    'paired_descriptive_timing': timing, 'window_records': windows,
    'interpretation': 'Closed-interval intersection of writer-reported close and peer final-chunk timestamps. It is descriptive observed overlap, not instruction-level simultaneity or a causal timing estimate.',
    'method': 'Recomputed only from formal raw writer_reports and required_partial_windows; no writer, gate, differ or model was executed.',
    'real_gated_writes_added': 0, 'population_significance_claimed': False,
    'real_agent': {'execution_ready': False, 'cir': None, 'delta': None, 'pi': None, 'pi_obs': None},
}
path = O / 'OVERLAP_TIMING_ANALYSIS.json'
path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
print(json.dumps({'status': 'passed', 'records': len(rows), 'windows': len(windows),
                  'intersections': counts['intersections'], 'records_with_overlap': len(records_with_overlap),
                  'by_scale': report['by_scale'], 'paired_timing': timing,
                  'sha256': sha(path), 'real_gated_writes_added': 0}, ensure_ascii=False, indent=2))
