"""Validation for the independent persistent-verdict stage-tracing server.

Real LD_PRELOAD/COW/OCC/socket/AST processes only. The frozen gate and frozen
server are not modified; no LLM-agent outcomes are measured.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from pipeline import ast_cost_breakdown as cost
from pipeline import persistent_symbol as ps
from pipeline.cow_residual_validate import run_stale_retry
from pipeline.refmap_registration import frozen_hashes

ROOT = Path(__file__).resolve().parents[1]
SYMBOL_DIR = ROOT / 'cfs' / 'symbol'
TRACE_SERVER = SYMBOL_DIR / 'symbol_server_trace.py'


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


class TraceServer(ps.Server):
    def __init__(self, out: Path, label: str = 'trace'):
        super().__init__(out, label)
        self.traces: Path | None = None

    def start(self, delay_ms: int = 0) -> None:
        if self.proc is not None:
            raise RuntimeError('server already running')
        self.delay_ms = delay_ms
        self.events = self.out / f'{self.label}-events-{self.generation:02d}.jsonl'
        self.traces = self.out / f'{self.label}-stages-{self.generation:02d}.jsonl'
        self.ready.unlink(missing_ok=True)
        command = [sys.executable, str(TRACE_SERVER), '--socket', str(self.socket),
                   '--ready', str(self.ready), '--events', str(self.events),
                   '--traces', str(self.traces), '--pre-verdict-delay-ms', str(delay_ms)]
        with (self.out / f'{self.label}-stdout-{self.generation:02d}.log').open('w') as log:
            self.proc = subprocess.Popen(command, cwd=SYMBOL_DIR, env=cost.clean_env(),
                                         stdout=log, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + 10
        while not self.ready.exists():
            if self.proc.poll() is not None:
                log_path = self.out / f'{self.label}-stdout-{self.generation:02d}.log'
                raise RuntimeError(f'trace server exited rc={self.proc.returncode}: {log_path.read_text()[-2000:]}')
            if time.monotonic() > deadline:
                self.stop(signal.SIGKILL)
                raise TimeoutError('trace server readiness timeout')
            time.sleep(0.01)
        self.generation += 1


def validate_trace_files(out: Path) -> dict:
    trace_paths = sorted(out.glob('*-stages-*.jsonl'))
    rows = []
    event_accounting_failures = []
    linkage_failures = []
    stage_failures = []
    minimum_other_ns = None
    for trace_path in trace_paths:
        event_path = trace_path.with_name(trace_path.name.replace('-stages-', '-events-'))
        traces = read_jsonl(trace_path)
        events = read_jsonl(event_path)
        by_seq = {event['seq']: event for event in events}
        verdicts = [event for event in events if event.get('event') in ('verdict', 'verdict_error')]
        if len(traces) != len(verdicts):
            event_accounting_failures.append({'trace': str(trace_path), 'traces': len(traces),
                                              'verdicts': len(verdicts)})
        for row in traces:
            rows.append(row)
            request = by_seq.get(row.get('request_seq'))
            verdict = by_seq.get(row.get('verdict_seq'))
            if (not request or request.get('event') != 'request_received' or not verdict or
                    verdict.get('event') != row.get('outcome_event') or
                    verdict.get('request_seq') != row.get('request_seq') or
                    verdict.get('decision') != row.get('decision') or
                    verdict.get('client_pid') != row.get('client_pid')):
                linkage_failures.append({'trace': str(trace_path), 'request_seq': row.get('request_seq'),
                                         'verdict_seq': row.get('verdict_seq'), 'reason': 'seq_or_decision'})
                continue
            if verdict.get('event') == 'verdict' and (
                    verdict.get('target') != row.get('target') or
                    verdict.get('candidate') != row.get('candidate') or
                    verdict.get('old_sha256') != row.get('old_sha256') or
                    verdict.get('new_sha256') != row.get('new_sha256')):
                linkage_failures.append({'trace': str(trace_path), 'verdict_seq': row.get('verdict_seq'),
                                         'reason': 'identity_or_hash'})
            if abs(verdict.get('elapsed_ms', -1) - row['pre_verdict_elapsed_ns'] / 1e6) > 1e-9:
                linkage_failures.append({'trace': str(trace_path), 'verdict_seq': row.get('verdict_seq'),
                                         'reason': 'elapsed'})
            stages = row['stages_ns']
            for name in ('server_other', 'pre_verdict_other', 'request_audit_other', 'verdict_audit_other'):
                value = stages[name]
                minimum_other_ns = value if minimum_other_ns is None else min(minimum_other_ns, value)
                if value < 0:
                    stage_failures.append({'verdict_seq': row.get('verdict_seq'), 'component': name,
                                           'value_ns': value})
            if row['outcome_event'] == 'verdict':
                for name in ('read_old', 'read_new', 'ast_old', 'ast_new', 'hash_old', 'hash_new',
                             'request_audit_total', 'verdict_audit_total', 'response_serialize'):
                    if stages[name] <= 0:
                        stage_failures.append({'verdict_seq': row.get('verdict_seq'), 'component': name,
                                               'value_ns': stages[name]})
    successful = [row for row in rows if row['outcome_event'] == 'verdict']
    errors = [row for row in rows if row['outcome_event'] == 'verdict_error']
    checks = {
        'trace_files_present': bool(trace_paths),
        'trace_rows_present': bool(rows),
        'parse_or_error_rows_present': bool(errors),
        'event_counts_match': not event_accounting_failures,
        'seq_identity_decision_hash_elapsed_match': not linkage_failures,
        'stage_partitions_nonnegative': not stage_failures,
        'schema_match': all(row.get('trace_schema') == 'verdict-server-trace-v1' for row in rows),
        'frozen_unchanged': all(value['unchanged'] for value in frozen_hashes().values()),
    }
    return {'checks': checks, 'all_checks': all(checks.values()),
            'trace_files': [str(path) for path in trace_paths],
            'trace_file_sha256': {path.name: ps.digest(path) for path in trace_paths},
            'rows': len(rows), 'verdict_rows': len(successful), 'error_rows': len(errors),
            'event_accounting_failures': event_accounting_failures[:20],
            'linkage_failures': linkage_failures[:20], 'stage_failures': stage_failures[:20],
            'minimum_other_ns': minimum_other_ns}


def metadata() -> dict:
    return {'python': sys.version, 'trace_server_sha256': ps.digest(TRACE_SERVER),
            'frozen_server_sha256': ps.digest(ps.SERVER),
            'persistent_c_sha256': ps.digest(ps.PERSISTENT_SO.with_suffix('.c')),
            'persistent_so_sha256': ps.digest(ps.PERSISTENT_SO),
            'symbol_diff_sha256': ps.digest(SYMBOL_DIR / 'symbol_diff.py'),
            'driver_sha256': ps.digest(Path(__file__).resolve()),
            'frozen_at_launch': frozen_hashes(),
            'evidence': 'real persistent socket/COW/OCC/AST mechanism validation; no LLM agents'}


def run_validation(out: Path, concurrent_rounds: int = 5, concurrent_writers: int = 8) -> dict:
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    result = {'metadata': metadata()}
    original_server = ps.Server
    ps.Server = TraceServer
    try:
        server = TraceServer(out, 'semantic')
        server.start()
        try:
            result['semantics'] = ps.run_semantics(out, server)
            result['stale_retry'] = run_stale_retry(out, server.socket)
        finally:
            server.stop()
        result['missing_socket'] = ps.run_missing_socket(out)
        result['malformed_response'] = ps.run_malformed_response(out)
        result['crash_recovery'] = ps.run_crash_recovery(out)
        result['concurrent_independent'] = ps.run_concurrent_independent(
            out, rounds=concurrent_rounds, n=concurrent_writers)
    finally:
        ps.Server = original_server
    result['trace_audit'] = validate_trace_files(out)
    keys = ('semantics', 'stale_retry', 'missing_socket', 'malformed_response',
            'crash_recovery', 'concurrent_independent', 'trace_audit')
    result['all_checks'] = all(result[key]['all_checks'] for key in keys)
    (out / 'validation.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    return result


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--concurrent-rounds', type=int, default=5)
    ap.add_argument('--concurrent-writers', type=int, default=8)
    args = ap.parse_args()
    result = run_validation(args.out, args.concurrent_rounds, args.concurrent_writers)
    print(json.dumps({'all_checks': result['all_checks'],
                      'checks': {key: result[key]['all_checks'] for key in
                                 ('semantics', 'stale_retry', 'missing_socket', 'malformed_response',
                                  'crash_recovery', 'concurrent_independent', 'trace_audit')},
                      'trace_audit': result['trace_audit'], 'out': str(args.out.resolve())},
                     ensure_ascii=False, indent=2))
    if not result['all_checks']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
