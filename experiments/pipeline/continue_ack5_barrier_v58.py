#!/usr/bin/env python3
"""One-shot post-processing for the already-running v0.58 formal driver.

Never starts or resumes gated writes. Waits for the exact driver PID to exit,
requires a complete 768-record raw prefix and passing summary, then runs the
frozen raw-only analyzer and independent full auditor separately.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

R = Path('/home/user/Doubao/chats/38458499645828354')
E = R / 'experiments'


def now() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def atomic_dump(path: Path, value: dict) -> None:
    tmp = path.with_name(path.name + f'.tmp-{os.getpid()}')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(tmp, path)


def driver_alive(pid: int, expected: str) -> bool:
    try:
        raw = Path(f'/proc/{pid}/cmdline').read_bytes()
    except FileNotFoundError:
        return False
    except ProcessLookupError:
        return False
    argv = [x.decode(errors='replace') for x in raw.split(b'\0') if x]
    return any('ast_ack5_barrier_overlap.py' in x for x in argv) and any(expected in x for x in argv)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--driver-pid', type=int, required=True)
    ap.add_argument('--out', type=Path, required=True)
    args = ap.parse_args()
    out = args.out.resolve()
    expected = str(out)
    report_path = out / 'POSTCHAIN.json'
    if report_path.exists():
        raise SystemExit(f'refusing to overwrite {report_path}')
    started = now()
    initially_alive = driver_alive(args.driver_pid, expected)
    while driver_alive(args.driver_pid, expected):
        time.sleep(20)
    finished_waiting = now()
    raw_path = out / 'runs.jsonl'
    summary_path = out / 'summary.json'
    raw_records = sum(1 for line in raw_path.open('rb') if line.strip()) if raw_path.exists() else 0
    summary = json.loads(summary_path.read_text(encoding='utf-8')) if summary_path.exists() else None
    preconditions = {
        'driver_was_observed_or_already_finished': True,
        'driver_initially_alive': initially_alive,
        'driver_alive_after_wait': driver_alive(args.driver_pid, expected),
        'raw_records': raw_records,
        'raw_complete': raw_records == 768,
        'summary_exists': summary is not None,
        'summary_passed': bool(summary and summary.get('status') == 'passed'),
        'summary_writes': summary.get('real_gated_writes') if summary else None,
    }
    commands = [
        ('overlap_analysis', [sys.executable, str(E / 'pipeline/analyze_ack5_barrier_overlap.py'), '--out', str(out)],
         E / 'campaign/logs/ack5-barrier-formal01-overlap-analysis.log'),
        ('independent_full_audit', [sys.executable, str(E / 'pipeline/ast_ack5_barrier_overlap_audit.py'),
                                    '--phase', 'full', '--out', str(out)],
         E / 'campaign/logs/ack5-barrier-formal01-independent-audit.log'),
    ]
    results = []
    if preconditions['raw_complete'] and preconditions['summary_passed'] and summary.get('real_gated_writes') == 4224:
        for name, command, log_path in commands:
            with log_path.open('w', encoding='utf-8') as log:
                proc = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=False)
            results.append({'name': name, 'command': command, 'returncode': proc.returncode,
                            'log': str(log_path), 'log_sha256': sha(log_path)})
    else:
        for name, command, log_path in commands:
            results.append({'name': name, 'command': command, 'returncode': None,
                            'skipped': 'complete passing formal summary required', 'log': str(log_path)})
    analysis_path = out / 'OVERLAP_TIMING_ANALYSIS.json'
    audit_path = out / 'INDEPENDENT_AUDIT.json'
    analysis = json.loads(analysis_path.read_text(encoding='utf-8')) if analysis_path.exists() else None
    audit = json.loads(audit_path.read_text(encoding='utf-8')) if audit_path.exists() else None
    passed = (len(results) == 2 and all(x['returncode'] == 0 for x in results) and
              analysis and analysis.get('status') == 'passed' and audit and audit.get('status') == 'passed')
    report = {
        'schema': 'ack5-barrier-v58-postchain-v1', 'started_at': started,
        'driver_exit_observed_at': finished_waiting, 'created_at': now(),
        'status': 'passed' if passed else 'failed', 'driver_pid': args.driver_pid,
        'preconditions': preconditions, 'steps': results,
        'analysis': None if not analysis else {
            'checks': f"{analysis['checks_passed']}/{analysis['checks_total']}",
            'barrier_events': analysis['barrier_events'],
            'observed_interval_intersections': analysis['observed_interval_intersections'],
            'sha256': sha(analysis_path)},
        'independent_audit': None if not audit else {
            'checks': f"{audit['checks_passed']}/{audit['checks_total']}",
            'artifact_files_rehashed': audit['artifact_files_rehashed'],
            'sha256': sha(audit_path)},
        'new_gated_writes': 0, 'paper_modified': False, 'ack5_promoted': False,
        'real_agent': {'execution_ready': False, 'cir': None, 'delta': None, 'pi': None,
                       'pi_obs': None, 'wall': None, 'tail': None, 'throughput': None, 'tokens': None, 'uptake': None},
    }
    atomic_dump(report_path, report)
    print(json.dumps({'status': report['status'], 'preconditions': preconditions,
                      'steps': [{'name': x['name'], 'returncode': x['returncode']} for x in results],
                      'analysis': report['analysis'], 'independent_audit': report['independent_audit'],
                      'report': str(report_path), 'sha256': sha(report_path)}, ensure_ascii=False, indent=2))
    return 0 if passed else 1


if __name__ == '__main__':
    raise SystemExit(main())
