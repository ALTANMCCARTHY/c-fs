#!/usr/bin/env python3
"""WGA1: traced verdict server with one preopened O_APPEND audit descriptor.

The request protocol, AST decisions, trace schema, and per-request event schema
are inherited from symbol_server_trace.py. Only audit I/O changes: one fd is
opened before readiness, and every event is serialized and immediately written
with os.write while holding the sequence lock. There is no userspace buffer and
no fsync claim. This is a Linux mechanism variant, not an LLM-agent experiment.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
from pathlib import Path
import signal
import socket
import stat
import sys
import threading
import time

from symbol_server_trace import TRACE_SCHEMA, ThreadedUnixServer, TraceStore, VerdictHandler

AUDIT_MODE = 'wga1-preopened-oappend-oswrite-v1'


class AppendEventLog:
    """Frozen-format JSONL events written immediately through a persistent fd."""

    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.Lock()
        self.seq = 0
        self.write_calls = 0
        self.bytes_written = 0
        path.parent.mkdir(parents=True, exist_ok=True)
        flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_APPEND
        if hasattr(os, 'O_CLOEXEC'):
            flags |= os.O_CLOEXEC
        self.fd = os.open(path, flags, 0o600)
        try:
            os.chmod(path, 0o600)
            self.open_flags = fcntl.fcntl(self.fd, fcntl.F_GETFL)
            self.fd_flags = fcntl.fcntl(self.fd, fcntl.F_GETFD)
        except Exception:
            os.close(self.fd)
            raise

    def write(self, row: dict, timings: dict | None = None) -> int:
        total_start = time.perf_counter_ns()
        lock_start = time.perf_counter_ns()
        with self.lock:
            lock_acquired = time.perf_counter_ns()
            self.seq += 1
            row = {'seq': self.seq, 'monotonic_ns': time.monotonic_ns(), **row}
            json_start = time.perf_counter_ns()
            payload = (json.dumps(row, ensure_ascii=False) + '\n').encode('utf-8')
            io_start = time.perf_counter_ns()
            view = memoryview(payload)
            while view:
                written = os.write(self.fd, view)
                if written <= 0:
                    raise OSError('short os.write to append audit descriptor')
                self.write_calls += 1
                self.bytes_written += written
                view = view[written:]
            io_end = time.perf_counter_ns()
        total_end = time.perf_counter_ns()
        if timings is not None:
            timings.update({
                'lock_wait': lock_acquired - lock_start,
                'json': io_start - json_start,
                'io': io_end - io_start,
                'total': total_end - total_start,
            })
            timings['other'] = timings['total'] - sum(
                timings[k] for k in ('lock_wait', 'json', 'io'))
        return row['seq']

    def close(self) -> dict:
        with self.lock:
            flags = fcntl.fcntl(self.fd, fcntl.F_GETFL)
            fd_flags = fcntl.fcntl(self.fd, fcntl.F_GETFD)
            os.close(self.fd)
            return {
                'audit_mode': AUDIT_MODE,
                'path': str(self.path),
                'events': self.seq,
                'write_calls': self.write_calls,
                'bytes_written': self.bytes_written,
                'file_bytes': self.path.stat().st_size,
                'open_flags_at_init': self.open_flags,
                'fd_flags_at_init': self.fd_flags,
                'open_flags_at_close': flags,
                'fd_flags_at_close': fd_flags,
                'o_append_at_init': bool(self.open_flags & os.O_APPEND),
                'o_append_at_close': bool(flags & os.O_APPEND),
                'cloexec_at_init': bool(self.fd_flags & fcntl.FD_CLOEXEC),
                'cloexec_at_close': bool(fd_flags & fcntl.FD_CLOEXEC),
                'userspace_buffering': False,
                'fsync_per_event': False,
            }


def atomic_json(path: Path, value: dict) -> None:
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(tmp, path)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--socket', required=True, type=Path)
    ap.add_argument('--ready', required=True, type=Path)
    ap.add_argument('--events', required=True, type=Path)
    ap.add_argument('--traces', required=True, type=Path)
    ap.add_argument('--audit-stats', required=True, type=Path)
    ap.add_argument('--pre-verdict-delay-ms', type=int, default=0,
                    help='test-only crash-injection delay after request_received')
    args = ap.parse_args()
    if args.pre_verdict_delay_ms < 0:
        ap.error('delay must be nonnegative')
    socket_path = args.socket.resolve()
    if len(os.fsencode(socket_path)) >= 100:
        ap.error('Unix socket path must be shorter than 100 bytes')
    if socket_path.exists() or socket_path.is_symlink():
        if not stat.S_ISSOCK(socket_path.lstat().st_mode):
            raise RuntimeError(f'refusing to remove non-socket path: {socket_path}')
        socket_path.unlink()
    for directory in (args.ready.parent, args.events.parent,
                      args.traces.parent, args.audit_stats.parent):
        directory.mkdir(parents=True, exist_ok=True)
    args.traces.unlink(missing_ok=True)
    args.audit_stats.unlink(missing_ok=True)
    server = ThreadedUnixServer(str(socket_path), VerdictHandler)
    event_log = AppendEventLog(args.events)
    server.event_log = event_log
    server.trace_store = TraceStore()
    server.pre_verdict_delay_ms = args.pre_verdict_delay_ms
    os.chmod(socket_path, 0o600)
    ready = {
        'pid': os.getpid(), 'socket': str(socket_path), 'events': str(args.events),
        'traces': str(args.traces), 'audit_stats': str(args.audit_stats),
        'trace_schema': TRACE_SCHEMA, 'audit_mode': AUDIT_MODE,
        'audit_fd': event_log.fd, 'audit_open_flags': event_log.open_flags,
        'audit_fd_flags': event_log.fd_flags, 'python': sys.version,
        'started_ns': time.time_ns(), 'pre_verdict_delay_ms': args.pre_verdict_delay_ms,
    }
    atomic_json(args.ready, ready)
    print(json.dumps({'status': 'ready', **ready}, ensure_ascii=False), flush=True)

    def stop(signum, frame):
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        server.serve_forever(poll_interval=0.05)
    finally:
        server.server_close()
        server.trace_store.flush(args.traces)
        stats = event_log.close()
        atomic_json(args.audit_stats, stats)
        socket_path.unlink(missing_ok=True)
        args.ready.unlink(missing_ok=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
