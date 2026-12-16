#!/usr/bin/env python3
"""WGR2 multi-request AST verdict server for the independent reuse C gate.

Protocol (many sequential requests per connection):
  request  = b"WGR2" + !III target_bytes candidate_bytes symbol_bytes
  response = b"WGR2" + !BI status json_length + one UTF-8 JSON object
Status 0 admits, 13 is a contract conflict, and 2 is a parse/I/O/protocol error.
The C client refuses incomplete/invalid responses and never replays a request.

Connection ids and per-connection ordinals are logged for reuse audits. This is
a local mechanism prototype, not an LLM-agent experiment; per-request audit
logging remains enabled in all benchmarks.
"""
from __future__ import annotations

import argparse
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


class EventLog:
    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.Lock()
        self.seq = 0
        path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, row: dict) -> int:
        with self.lock:
            self.seq += 1
            row = {'seq': self.seq, 'monotonic_ns': time.monotonic_ns(), **row}
            with self.path.open('a', encoding='utf-8') as handle:
                handle.write(json.dumps(row, ensure_ascii=False) + '\n')
        return row['seq']


class ProtocolError(Exception):
    pass


class VerdictHandler(socketserver.BaseRequestHandler):
    def recv_exact(self, n: int, clean_eof: bool = False) -> bytes | None:
        chunks = bytearray()
        while len(chunks) < n:
            part = self.request.recv(n - len(chunks))
            if not part:
                if clean_eof and not chunks:
                    return None
                raise ProtocolError(f'short frame: wanted {n}, got {len(chunks)}')
            chunks.extend(part)
        return bytes(chunks)

    def handle(self) -> None:
        self.request.settimeout(10)
        log: EventLog = self.server.event_log  # type: ignore[attr-defined]
        with self.server.connection_lock:  # type: ignore[attr-defined]
            self.server.connection_count += 1  # type: ignore[attr-defined]
            connection_id = self.server.connection_count  # type: ignore[attr-defined]
        try:
            cred = self.request.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('3i'))
            client_pid = struct.unpack('3i', cred)[0]
        except OSError:
            client_pid = None
        if self.server.connection_events:  # type: ignore[attr-defined]
            log.write({'event': 'connection_open', 'connection_id': connection_id,
                       'client_pid': client_pid, 'protocol': 'WGR2'})
        request_on_connection = 0
        close_reason = 'client_eof'
        while True:
            request_seq = None
            start = time.perf_counter_ns()
            fatal = False
            try:
                header = self.recv_exact(16, clean_eof=True)
                if header is None:
                    break
                if header[:4] != b'WGR2':
                    raise ProtocolError('bad request magic')
                lengths = struct.unpack('!III', header[4:])
                if (lengths[0] < 1 or lengths[1] < 1 or lengths[0] > MAX_FIELD or
                        lengths[1] > MAX_FIELD or lengths[2] > MAX_SYMBOLS):
                    raise ProtocolError(f'invalid field lengths: {lengths}')
                raw = [self.recv_exact(n) if n else b'' for n in lengths]
                target, candidate, symbols = (os.fsdecode(x) for x in raw)
                request_on_connection += 1
                request_seq = log.write({'event': 'request_received', 'client_pid': client_pid,
                                         'connection_id': connection_id,
                                         'request_on_connection': request_on_connection,
                                         'target': target, 'candidate': candidate, 'symbols': symbols})
                delay_ms = self.server.pre_verdict_delay_ms  # type: ignore[attr-defined]
                if delay_ms:
                    time.sleep(delay_ms / 1000)
                old_src, new_src = read(target), read(candidate)
                old, new = contracts(old_src), contracts(new_src)
                leased = {s for s in symbols.split(',') if s and s != '*'}
                changed = sorted(name for name in set(old) | set(new) if old.get(name) != new.get(name))
                conflicts = sorted(leased & set(changed))
                result = {'decision': 'deny' if conflicts else 'admit', 'changed_symbols': changed,
                          'conflicts': conflicts, 'leased_symbols': sorted(leased)}
                status = 13 if conflicts else 0
                log.write({'event': 'verdict', 'request_seq': request_seq, 'client_pid': client_pid,
                           'connection_id': connection_id,
                           'request_on_connection': request_on_connection,
                           'target': target, 'candidate': candidate,
                           'old_sha256': hashlib.sha256(old_src.encode()).hexdigest(),
                           'new_sha256': hashlib.sha256(new_src.encode()).hexdigest(),
                           'elapsed_ms': (time.perf_counter_ns() - start) / 1e6, **result})
            except (ProtocolError, EOFError, socket.timeout) as exc:
                fatal = True
                close_reason = 'protocol_or_transport_error'
                status = 2
                result = {'decision': 'deny', 'error': f'{type(exc).__name__}: {exc}'}
                log.write({'event': 'verdict_error', 'request_seq': request_seq,
                           'client_pid': client_pid, 'connection_id': connection_id,
                           'request_on_connection': request_on_connection,
                           'elapsed_ms': (time.perf_counter_ns() - start) / 1e6, **result})
            except Exception as exc:
                status = 2
                result = {'decision': 'deny', 'error': f'{type(exc).__name__}: {exc}'}
                log.write({'event': 'verdict_error', 'request_seq': request_seq,
                           'client_pid': client_pid, 'connection_id': connection_id,
                           'request_on_connection': request_on_connection,
                           'elapsed_ms': (time.perf_counter_ns() - start) / 1e6, **result})
            payload = json.dumps(result, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
            if len(payload) > MAX_RESPONSE:
                status = 2
                payload = b'{"decision":"deny","error":"response too large"}'
                fatal = True
            try:
                self.request.sendall(b'WGR2' + struct.pack('!BI', status, len(payload)) + payload)
            except OSError as exc:
                log.write({'event': 'response_error', 'request_seq': request_seq,
                           'client_pid': client_pid, 'connection_id': connection_id,
                           'error': f'{type(exc).__name__}: {exc}'})
                break
            if fatal:
                break
            limit = self.server.close_after_responses  # type: ignore[attr-defined]
            if limit and request_on_connection >= limit:
                close_reason = 'test_close_after_responses'
                break
        if self.server.connection_events:  # type: ignore[attr-defined]
            log.write({'event': 'connection_closed', 'connection_id': connection_id,
                       'client_pid': client_pid, 'requests': request_on_connection,
                       'reason': close_reason})


class ThreadedUnixServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    block_on_close = False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--socket', required=True, type=Path)
    ap.add_argument('--ready', required=True, type=Path)
    ap.add_argument('--events', required=True, type=Path)
    ap.add_argument('--pre-verdict-delay-ms', type=int, default=0,
                    help='test-only crash-injection delay after request_received')
    ap.add_argument('--close-after-responses', type=int, default=0,
                    help='test-only half-close after N responses on each connection; 0 disables')
    ap.add_argument('--disable-connection-events', action='store_true',
                    help='ablate open/close audit writes; per-request connection_id remains')
    args = ap.parse_args()
    if args.pre_verdict_delay_ms < 0 or args.close_after_responses < 0:
        ap.error('delay and close-after-responses must be nonnegative')
    socket_path = args.socket.resolve()
    if len(os.fsencode(socket_path)) >= 100:
        ap.error('Unix socket path must be shorter than 100 bytes')
    if socket_path.exists() or socket_path.is_symlink():
        if not stat.S_ISSOCK(socket_path.lstat().st_mode):
            raise RuntimeError(f'refusing to remove non-socket path: {socket_path}')
        socket_path.unlink()
    args.ready.parent.mkdir(parents=True, exist_ok=True)
    args.events.parent.mkdir(parents=True, exist_ok=True)
    args.events.write_text('', encoding='utf-8')
    server = ThreadedUnixServer(str(socket_path), VerdictHandler)
    server.event_log = EventLog(args.events)
    server.pre_verdict_delay_ms = args.pre_verdict_delay_ms
    server.close_after_responses = args.close_after_responses
    server.connection_events = not args.disable_connection_events
    server.connection_lock = threading.Lock()
    server.connection_count = 0
    os.chmod(socket_path, 0o600)
    ready = {'pid': os.getpid(), 'socket': str(socket_path), 'events': str(args.events),
             'python': sys.version, 'started_ns': time.time_ns(), 'protocol': 'WGR2',
             'pre_verdict_delay_ms': args.pre_verdict_delay_ms,
             'close_after_responses': args.close_after_responses,
             'connection_events': not args.disable_connection_events}
    tmp = args.ready.with_suffix(args.ready.suffix + '.tmp')
    tmp.write_text(json.dumps(ready, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(tmp, args.ready)
    print(json.dumps({'status': 'ready', **ready}, ensure_ascii=False), flush=True)

    def stop(signum, frame):
        # shutdown must run outside the serve_forever thread.
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        server.serve_forever(poll_interval=0.05)
    finally:
        server.server_close()
        socket_path.unlink(missing_ok=True)
        args.ready.unlink(missing_ok=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
