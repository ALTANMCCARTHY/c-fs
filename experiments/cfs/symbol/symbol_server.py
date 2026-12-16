#!/usr/bin/env python3
"""Persistent AST verdict server for the opt-in C write-gate socket protocol.

Protocol (one request per connection):
  request  = !III target_bytes candidate_bytes symbol_bytes
  response = !BI status json_length, followed by one UTF-8 JSON object
Status 0 admits, 13 is a contract conflict, and 2 is a parse/I/O/protocol error.
The C client treats every incomplete or invalid response as a refusal.

This is a local mechanism prototype, not an LLM-agent experiment. The threaded
server deliberately logs every request; those audit costs remain in benchmarks.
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
        self.request.settimeout(10)
        log: EventLog = self.server.event_log  # type: ignore[attr-defined]
        try:
            cred = self.request.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('3i'))
            client_pid = struct.unpack('3i', cred)[0]
        except OSError:
            client_pid = None
        request_seq = None
        start = time.perf_counter_ns()
        try:
            header = self.recv_exact(12)
            lengths = struct.unpack('!III', header)
            if (lengths[0] < 1 or lengths[1] < 1 or lengths[0] > MAX_FIELD or
                    lengths[1] > MAX_FIELD or lengths[2] > MAX_SYMBOLS):
                raise ValueError(f'invalid field lengths: {lengths}')
            raw = [self.recv_exact(n) if n else b'' for n in lengths]
            target, candidate, symbols = (os.fsdecode(x) for x in raw)
            request_seq = log.write({'event': 'request_received', 'client_pid': client_pid,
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
                       'target': target, 'candidate': candidate,
                       'old_sha256': hashlib.sha256(old_src.encode()).hexdigest(),
                       'new_sha256': hashlib.sha256(new_src.encode()).hexdigest(),
                       'elapsed_ms': (time.perf_counter_ns() - start) / 1e6, **result})
        except Exception as exc:
            status = 2
            result = {'decision': 'deny', 'error': f'{type(exc).__name__}: {exc}'}
            log.write({'event': 'verdict_error', 'request_seq': request_seq, 'client_pid': client_pid,
                       'elapsed_ms': (time.perf_counter_ns() - start) / 1e6, **result})
        payload = json.dumps(result, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        if len(payload) > MAX_RESPONSE:
            status = 2
            payload = b'{"decision":"deny","error":"response too large"}'
        try:
            self.request.sendall(struct.pack('!BI', status, len(payload)) + payload)
        except OSError as exc:
            log.write({'event': 'response_error', 'request_seq': request_seq,
                       'client_pid': client_pid, 'error': f'{type(exc).__name__}: {exc}'})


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
    args.events.write_text('', encoding='utf-8')
    server = ThreadedUnixServer(str(socket_path), VerdictHandler)
    server.event_log = EventLog(args.events)
    server.pre_verdict_delay_ms = args.pre_verdict_delay_ms
    os.chmod(socket_path, 0o600)
    ready = {'pid': os.getpid(), 'socket': str(socket_path), 'events': str(args.events),
             'python': sys.version, 'started_ns': time.time_ns(),
             'pre_verdict_delay_ms': args.pre_verdict_delay_ms}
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
