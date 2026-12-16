"""Validation for the independent WGA1 preopened-O_APPEND audit server.

Real LD_PRELOAD/COW/OCC/socket/AST processes only. Frozen gate/server files are
not modified and no LLM-agent outcomes are measured.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from pipeline import ast_cost_breakdown as cost
from pipeline import persistent_symbol as ps
from pipeline import verdict_server_trace as vst
from pipeline.cow_residual_validate import run_stale_retry
from pipeline.refmap_registration import frozen_hashes

ROOT = vst.ROOT
SYMBOL_DIR = vst.SYMBOL_DIR
APPEND_SERVER = SYMBOL_DIR / 'symbol_server_append.py'
AUDIT_MODE = 'wga1-preopened-oappend-oswrite-v1'


class AppendServer(vst.TraceServer):
    def __init__(self, out: Path, label: str = 'append'):
        super().__init__(out, label)
        self.audit_stats: Path | None = None
        self.ready_snapshot: dict | None = None
        self.proc_fd_flags: int | None = None

    def start(self, delay_ms: int = 0) -> None:
        if self.proc is not None:
            raise RuntimeError('server already running')
        self.delay_ms = delay_ms
        self.events = self.out / f'{self.label}-events-{self.generation:02d}.jsonl'
        self.traces = self.out / f'{self.label}-stages-{self.generation:02d}.jsonl'
        self.audit_stats = self.out / f'{self.label}-audit-stats-{self.generation:02d}.json'
        self.ready.unlink(missing_ok=True)
        command = [sys.executable, str(APPEND_SERVER), '--socket', str(self.socket),
                   '--ready', str(self.ready), '--events', str(self.events),
                   '--traces', str(self.traces), '--audit-stats', str(self.audit_stats),
                   '--pre-verdict-delay-ms', str(delay_ms)]
        with (self.out / f'{self.label}-stdout-{self.generation:02d}.log').open('w') as log:
            self.proc = subprocess.Popen(command, cwd=SYMBOL_DIR, env=cost.clean_env(),
                                         stdout=log, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + 10
        while not self.ready.exists():
            if self.proc.poll() is not None:
                log_path = self.out / f'{self.label}-stdout-{self.generation:02d}.log'
                raise RuntimeError(
                    f'append server exited rc={self.proc.returncode}: {log_path.read_text()[-2000:]}')
            if time.monotonic() > deadline:
                self.stop()
                raise TimeoutError('append server readiness timeout')
            time.sleep(0.01)
        self.ready_snapshot = json.loads(self.ready.read_text(encoding='utf-8'))
        if self.ready_snapshot.get('audit_mode') != AUDIT_MODE:
            raise RuntimeError('append server ready metadata has wrong audit mode')
        fd = self.ready_snapshot['audit_fd']
        fdinfo = Path(f"/proc/{self.proc.pid}/fdinfo/{fd}").read_text(encoding='utf-8')
        flag_line = next(line for line in fdinfo.splitlines() if line.startswith('flags:'))
        self.proc_fd_flags = int(flag_line.split()[1], 8)
        if not self.proc_fd_flags & os.O_APPEND:
            raise RuntimeError('append server kernel descriptor lacks O_APPEND')
        self.generation += 1


def validate_append_accounting(out: Path, min_servers: int = 3) -> dict:
    rows = []
    failures = []
    for path in sorted(out.glob('*-audit-stats-*.json')):
        stats = json.loads(path.read_text(encoding='utf-8'))
        events_path = Path(stats['path'])
        event_rows = vst.read_jsonl(events_path)
        checks = {
            'mode': stats.get('audit_mode') == AUDIT_MODE,
            'event_count': stats.get('events') == len(event_rows),
            'sequence': [row.get('seq') for row in event_rows] == list(range(1, len(event_rows) + 1)),
            'write_calls_cover_events': stats.get('write_calls', 0) >= len(event_rows),
            'bytes_match': stats.get('bytes_written') == stats.get('file_bytes') == events_path.stat().st_size,
            'o_append_init_close': stats.get('o_append_at_init') and stats.get('o_append_at_close'),
            'cloexec_init_close': stats.get('cloexec_at_init') and stats.get('cloexec_at_close'),
            'no_userspace_buffer': stats.get('userspace_buffering') is False,
            'no_fsync_claim': stats.get('fsync_per_event') is False,
        }
        rows.append({'stats_path': str(path), 'events_path': str(events_path),
                     'checks': checks, 'stats': stats,
                     'events_sha256': ps.digest(events_path), 'stats_sha256': ps.digest(path)})
        if not all(checks.values()):
            failures.append({'stats_path': str(path), 'checks': checks})
    checks = {
        'graceful_stats_present': bool(rows),
        'all_graceful_logs_match': not failures,
        'minimum_servers_validated': len(rows) >= min_servers,
    }
    return {'checks': checks, 'all_checks': all(checks.values()), 'rows': rows,
            'failures': failures, 'audit_mode': AUDIT_MODE}


def metadata() -> dict:
    return {
        'python': sys.version,
        'append_server_sha256': ps.digest(APPEND_SERVER),
        'base_trace_server_sha256': ps.digest(vst.TRACE_SERVER),
        'frozen_server_sha256': ps.digest(ps.SERVER),
        'persistent_c_sha256': ps.digest(ps.PERSISTENT_SO.with_suffix('.c')),
        'persistent_so_sha256': ps.digest(ps.PERSISTENT_SO),
        'symbol_diff_sha256': ps.digest(SYMBOL_DIR / 'symbol_diff.py'),
        'driver_sha256': ps.digest(Path(__file__).resolve()),
        'frozen_at_launch': frozen_hashes(),
        'audit_mode': AUDIT_MODE,
        'evidence': 'real persistent socket/COW/OCC/AST mechanism validation; no LLM agents',
    }


def run_validation(out: Path, concurrent_rounds: int = 5, concurrent_writers: int = 8) -> dict:
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    result = {'metadata': metadata()}
    original_server = ps.Server
    ps.Server = AppendServer
    try:
        server = AppendServer(out, 'semantic')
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
    result['trace_audit'] = vst.validate_trace_files(out)
    result['append_audit'] = validate_append_accounting(out)
    crash_text = result['crash_recovery']['crash']['server_events_before_kill']
    crash_rows = [json.loads(line) for line in crash_text.splitlines() if line.strip()]
    result['crash_audit_order'] = {
        'request_received_present_before_sigkill': any(
            row.get('event') == 'request_received' for row in crash_rows),
        'no_verdict_before_delayed_crash': not any(
            row.get('event') in ('verdict', 'verdict_error') for row in crash_rows),
        'writer_failed_closed': result['crash_recovery']['crash']['checks']['close_eacces'],
    }
    result['crash_audit_order']['all_checks'] = all(result['crash_audit_order'].values())
    keys = ('semantics', 'stale_retry', 'missing_socket', 'malformed_response',
            'crash_recovery', 'concurrent_independent', 'trace_audit',
            'append_audit', 'crash_audit_order')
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
                                 ('semantics', 'stale_retry', 'missing_socket',
                                  'malformed_response', 'crash_recovery',
                                  'concurrent_independent', 'trace_audit',
                                  'append_audit', 'crash_audit_order')},
                      'append_audit': result['append_audit'],
                      'out': str(args.out.resolve())}, ensure_ascii=False, indent=2))
    if not result['all_checks']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
