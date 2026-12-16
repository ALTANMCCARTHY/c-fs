#!/usr/bin/env python3
"""Independently instrumented persistent AST verdict server.

The socket protocol, decisions and per-request audit events match symbol_server.py.
Fine-grained timings are retained in memory and flushed once at graceful shutdown,
so observing a request does not add a third per-request audit write. This is a
mechanism-measurement variant, not an LLM-agent experiment.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import socketserver
import stat
import struct
import sys
import threading
import time

from symbol_diff import contracts, read

MAX_FIELD = 4096
MAX_SYMBOLS = 1024
MAX_RESPONSE = 1 << 20
TRACE_SCHEMA = 'verdict-server-trace-v1'

AUDIT_SUBCOMPONENTS = ('lock_wait', 'json', 'io', 'other')
PRIMARY_STAGES = (
    'peer_cred', 'receive_header', 'header_parse', 'receive_payload', 'decode',
    'request_audit_total', 'pre_verdict_delay', 'read_old', 'read_new',
    'ast_old', 'ast_new', 'symbol_diff', 'hash_old', 'hash_new',
    'verdict_audit_total', 'response_serialize', 'response_send',
    'response_error_audit_total',
)
PRE_VERDICT_STAGES = PRIMARY_STAGES[:PRIMARY_STAGES.index('verdict_audit_total')]


class EventLog:
    """Frozen-format event log with separately returned observer timings."""

    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.Lock()
        self.seq = 0
        path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, row: dict, timings: dict | None = None) -> int:
        total_start = time.perf_counter_ns()
        lock_start = time.perf_counter_ns()
        with self.lock:
            lock_acquired = time.perf_counter_ns()
            self.seq += 1
            row = {'seq': self.seq, 'monotonic_ns': time.monotonic_ns(), **row}
            json_start = time.perf_counter_ns()
            line = json.dumps(row, ensure_ascii=False) + '\n'
            io_start = time.perf_counter_ns()
            with self.path.open('a', encoding='utf-8') as handle:
                handle.write(line)
            io_end = time.perf_counter_ns()
        total_end = time.perf_counter_ns()
        if timings is not None:
            timings.update({
                'lock_wait': lock_acquired - lock_start,
                'json': io_start - json_start,
                'io': io_end - io_start,
                'total': total_end - total_start,
            })
            timings['other'] = timings['total'] - sum(timings[k] for k in ('lock_wait', 'json', 'io'))
        return row['seq']


class TraceStore:
    def __init__(self):
        self.lock = threading.Lock()
        self.rows: list[dict] = []

    def add(self, row: dict) -> None:
        with self.lock:
            self.rows.append(row)

    def flush(self, path: Path) -> None:
        with self.lock:
            rows = list(self.rows)
        tmp = path.with_suffix(path.suffix + '.tmp')
        tmp.write_text(''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in rows),
                       encoding='utf-8')
        os.replace(tmp, path)


class VerdictHandler(socketserver.BaseRequestHandler):
    def recv_exact(self, n: int) -> bytes:
        chunks = bytearray()
        while len(chunks) < n:
            part = self.request.recv(n - len(chunks))
            if not part:
                raise EOFError(f'short frame: wanted {n}, got {len(chunks)}')
            chunks.extend(part)
        return bytes(chunks)

    def handle(self) -> None:
        handle_start = time.perf_counter_ns()
        stages = {name: 0 for name in PRIMARY_STAGES}
        for prefix in ('request_audit', 'verdict_audit'):
            for name in AUDIT_SUBCOMPONENTS:
                stages[f'{prefix}_{name}'] = 0

        @contextmanager
        def timed(name: str):
            start = time.perf_counter_ns()
            try:
                yield
            finally:
                stages[name] += time.perf_counter_ns() - start

        def apply_audit(prefix: str, values: dict) -> None:
            for name, value in values.items():
                stages[f'{prefix}_{name}'] = value

        log: EventLog = self.server.event_log  # type: ignore[attr-defined]
        self.request.settimeout(10)
        request_seq = None
        verdict_seq = None
        client_pid = None
        target = candidate = symbols = ''
        old_hash = new_hash = None
        old_src = new_src = ''
        outcome_event = 'verdict_error'
        status = 2
        result: dict = {'decision': 'deny', 'error': 'request did not complete'}
        pre_verdict_elapsed_ns = 0
        try:
            with timed('peer_cred'):
                try:
                    cred = self.request.getsockopt(
                        socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('3i'))
                    client_pid = struct.unpack('3i', cred)[0]
                except OSError:
                    client_pid = None
            with timed('receive_header'):
                header = self.recv_exact(12)
            with timed('header_parse'):
                lengths = struct.unpack('!III', header)
                if (lengths[0] < 1 or lengths[1] < 1 or lengths[0] > MAX_FIELD or
                        lengths[1] > MAX_FIELD or lengths[2] > MAX_SYMBOLS):
                    raise ValueError(f'invalid field lengths: {lengths}')
            with timed('receive_payload'):
                raw = [self.recv_exact(n) if n else b'' for n in lengths]
            with timed('decode'):
                target, candidate, symbols = (os.fsdecode(x) for x in raw)
            audit = {}
            request_seq = log.write({'event': 'request_received', 'client_pid': client_pid,
                                     'target': target, 'candidate': candidate, 'symbols': symbols}, audit)
            apply_audit('request_audit', audit)
            delay_ms = self.server.pre_verdict_delay_ms  # type: ignore[attr-defined]
            if delay_ms:
                with timed('pre_verdict_delay'):
                    time.sleep(delay_ms / 1000)
            with timed('read_old'):
                old_src = read(target)
            with timed('read_new'):
                new_src = read(candidate)
            with timed('ast_old'):
                old = contracts(old_src)
            with timed('ast_new'):
                new = contracts(new_src)
            with timed('symbol_diff'):
                leased = {s for s in symbols.split(',') if s and s != '*'}
                changed = sorted(name for name in set(old) | set(new) if old.get(name) != new.get(name))
                conflicts = sorted(leased & set(changed))
                result = {'decision': 'deny' if conflicts else 'admit', 'changed_symbols': changed,
                          'conflicts': conflicts, 'leased_symbols': sorted(leased)}
                status = 13 if conflicts else 0
            with timed('hash_old'):
                old_hash = hashlib.sha256(old_src.encode()).hexdigest()
            with timed('hash_new'):
                new_hash = hashlib.sha256(new_src.encode()).hexdigest()
            pre_verdict_elapsed_ns = time.perf_counter_ns() - handle_start
            audit = {}
            verdict_seq = log.write({'event': 'verdict', 'request_seq': request_seq,
                                     'client_pid': client_pid, 'target': target, 'candidate': candidate,
                                     'old_sha256': old_hash, 'new_sha256': new_hash,
                                     'elapsed_ms': pre_verdict_elapsed_ns / 1e6, **result}, audit)
            apply_audit('verdict_audit', audit)
            outcome_event = 'verdict'
        except Exception as exc:
            status = 2
            result = {'decision': 'deny', 'error': f'{type(exc).__name__}: {exc}'}
            pre_verdict_elapsed_ns = time.perf_counter_ns() - handle_start
            audit = {}
            verdict_seq = log.write({'event': 'verdict_error', 'request_seq': request_seq,
                                     'client_pid': client_pid,
                                     'elapsed_ms': pre_verdict_elapsed_ns / 1e6, **result}, audit)
            apply_audit('verdict_audit', audit)
            outcome_event = 'verdict_error'
        with timed('response_serialize'):
            payload = json.dumps(result, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        if len(payload) > MAX_RESPONSE:
            status = 2
            payload = b'{"decision":"deny","error":"response too large"}'
        try:
            with timed('response_send'):
                self.request.sendall(struct.pack('!BI', status, len(payload)) + payload)
        except OSError as exc:
            audit = {}
            log.write({'event': 'response_error', 'request_seq': request_seq,
                       'client_pid': client_pid, 'error': f'{type(exc).__name__}: {exc}'}, audit)
            apply_audit('response_error_audit', audit)
        handle_total_ns = time.perf_counter_ns() - handle_start
        stages['server_other'] = handle_total_ns - sum(stages[name] for name in PRIMARY_STAGES)
        stages['pre_verdict_other'] = pre_verdict_elapsed_ns - sum(stages[name] for name in PRE_VERDICT_STAGES)
        self.server.trace_store.add({  # type: ignore[attr-defined]
            'trace_schema': TRACE_SCHEMA, 'event': 'request_trace',
            'request_seq': request_seq, 'verdict_seq': verdict_seq,
            'outcome_event': outcome_event, 'client_pid': client_pid,
            'target': target, 'candidate': candidate, 'symbols': symbols,
            'old_sha256': old_hash, 'new_sha256': new_hash,
            'status': status, **result,
            'pre_verdict_elapsed_ns': pre_verdict_elapsed_ns,
            'handle_total_ns': handle_total_ns, 'stages_ns': stages,
        })


class ThreadedUnixServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    block_on_close = False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--socket', required=True, type=Path)
    ap.add_argument('--ready', required=True, type=Path)
    ap.add_argument('--events', required=True, type=Path)
    ap.add_argument('--traces', required=True, type=Path)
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
    args.ready.parent.mkdir(parents=True, exist_ok=True)
    args.events.parent.mkdir(parents=True, exist_ok=True)
    args.traces.parent.mkdir(parents=True, exist_ok=True)
    args.events.write_text('', encoding='utf-8')
    args.traces.unlink(missing_ok=True)
    server = ThreadedUnixServer(str(socket_path), VerdictHandler)
    server.event_log = EventLog(args.events)
    server.trace_store = TraceStore()
    server.pre_verdict_delay_ms = args.pre_verdict_delay_ms
    os.chmod(socket_path, 0o600)
    ready = {'pid': os.getpid(), 'socket': str(socket_path), 'events': str(args.events),
             'traces': str(args.traces), 'trace_schema': TRACE_SCHEMA,
             'python': sys.version, 'started_ns': time.time_ns(),
             'pre_verdict_delay_ms': args.pre_verdict_delay_ms}
    tmp = args.ready.with_suffix(args.ready.suffix + '.tmp')
    tmp.write_text(json.dumps(ready, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(tmp, args.ready)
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
        socket_path.unlink(missing_ok=True)
        args.ready.unlink(missing_ok=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
