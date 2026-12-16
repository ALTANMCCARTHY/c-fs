"""Safety and transport regression for the independent WGR2 connection-reuse gate.

Real LD_PRELOAD/COW/AST/socket processes only; no LLM-agent outcomes.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import struct
import subprocess
import sys
import threading
import time

from pipeline import ast_cost_breakdown as cost
from pipeline import persistent_symbol as ps
from pipeline.granularity import BASE

ROOT = Path(__file__).resolve().parents[1]
SYMBOL_DIR = ROOT / 'cfs' / 'symbol'
REUSE_SO = SYMBOL_DIR / 'writegate_symbol_reuse.so'
REUSE_SERVER = SYMBOL_DIR / 'symbol_server_reuse.py'
FROZEN_PERSISTENT_SO = SYMBOL_DIR / 'writegate_symbol_persistent.so'
FROZEN_FRESH_SO = SYMBOL_DIR / 'writegate_symbol.so'

SEQUENCE_WRITER = r'''
import base64, json, os, pathlib, sys, time
path, payload_b64, gate = sys.argv[1:]
contents = json.loads(base64.b64decode(payload_b64))
rows = []
for i, content in enumerate(contents):
    error = None
    start = time.perf_counter_ns()
    try:
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(content)
    except OSError as exc:
        error = exc.errno
    rows.append({'iteration': i, 'errno': error,
                 'latency_ms': (time.perf_counter_ns() - start) / 1e6,
                 'candidate_sha256': __import__('hashlib').sha256(content.encode()).hexdigest()})
    if gate and i + 1 < len(contents):
        pathlib.Path(gate, f'done-{i}').write_text(json.dumps(rows[-1]))
        release = pathlib.Path(gate, f'release-{i}')
        while not release.exists():
            time.sleep(0.001)
print(json.dumps({'rows': rows}), flush=True)
'''

FORK_WRITER = r'''
import base64, json, os, sys
path, payload_b64 = sys.argv[1:]
contents = json.loads(base64.b64decode(payload_b64))
rows = []
def write_one(i):
    error = None
    try:
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(contents[i])
    except OSError as exc:
        error = exc.errno
    return {'iteration': i, 'errno': error,
            'candidate_sha256': __import__('hashlib').sha256(contents[i].encode()).hexdigest()}
rows.append(write_one(0))
child = os.fork()
if child == 0:
    row = write_one(1)
    os._exit(0 if row['errno'] is None else 90)
pid, status = os.waitpid(child, 0)
child_rc = os.waitstatus_to_exitcode(status)
rows.append(write_one(2))
print(json.dumps({'rows': rows, 'child_pid': child, 'child_rc': child_rc}), flush=True)
'''


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def reject_count(work: Path) -> int:
    directory = work / 'rejects'
    return len(list(directory.glob('*.json'))) if directory.exists() else 0


def leftovers(work: Path) -> list[str]:
    return [str(p) for p in work.rglob('*') if '.cfs-shadow-' in p.name]


def writer_env(work: Path, socket_path: Path | None) -> dict[str, str]:
    env = cost.production_env(work)
    env['LD_PRELOAD'] = str(REUSE_SO)
    if socket_path is not None:
        env['WG_SYMBOL_SOCKET'] = str(socket_path)
        env['WG_SYMBOL_SOCKET_TIMEOUT_MS'] = '5000'
    return env


class ReuseServer(ps.Server):
    def __init__(self, out: Path, label: str = 'reuse', close_after: int = 0,
                 connection_events: bool = True):
        super().__init__(out, label)
        self.close_after = close_after
        self.connection_events = connection_events

    def start(self, delay_ms: int = 0) -> None:
        if self.proc is not None:
            raise RuntimeError('server already running')
        self.delay_ms = delay_ms
        self.events = self.out / f'{self.label}-events-{self.generation:02d}.jsonl'
        self.ready.unlink(missing_ok=True)
        command = [sys.executable, str(REUSE_SERVER), '--socket', str(self.socket),
                   '--ready', str(self.ready), '--events', str(self.events),
                   '--pre-verdict-delay-ms', str(delay_ms),
                   '--close-after-responses', str(self.close_after)]
        if not self.connection_events:
            command.append('--disable-connection-events')
        with (self.out / f'{self.label}-stdout-{self.generation:02d}.log').open('w') as log:
            self.proc = subprocess.Popen(command, cwd=SYMBOL_DIR, env=cost.clean_env(),
                                         stdout=log, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + 10
        while not self.ready.exists():
            if self.proc.poll() is not None:
                log_path = self.out / f'{self.label}-stdout-{self.generation:02d}.log'
                raise RuntimeError(f'reuse server exited rc={self.proc.returncode}: {log_path.read_text()[-2000:]}')
            if time.monotonic() > deadline:
                self.stop(signal.SIGKILL)
                raise TimeoutError('reuse server readiness timeout')
            time.sleep(0.01)
        self.generation += 1


def encode_contents(contents: list[str]) -> str:
    return base64.b64encode(json.dumps(contents).encode()).decode()


def run_sequence(work: Path, target: Path, contents: list[str], socket_path: Path,
                 timeout: float = 30) -> dict:
    proc = subprocess.run([sys.executable, '-c', SEQUENCE_WRITER, str(target),
                           encode_contents(contents), ''], env=writer_env(work, socket_path),
                          capture_output=True, text=True, timeout=timeout)
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        payload = {'rows': []}
    return {'writer_pid': None, 'returncode': proc.returncode, **payload,
            'final_text': target.read_text(), 'reject_records': reject_count(work),
            'leftovers': leftovers(work), 'stdout': proc.stdout,
            'stderr_tail': proc.stderr[-2000:]}


def start_gated_sequence(work: Path, target: Path, contents: list[str], socket_path: Path):
    gate = work / 'gate'
    gate.mkdir(exist_ok=True)
    proc = subprocess.Popen([sys.executable, '-c', SEQUENCE_WRITER, str(target),
                             encode_contents(contents), str(gate)],
                            env=writer_env(work, socket_path), stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)
    return proc, gate


def wait_done(proc: subprocess.Popen, gate: Path, index: int, timeout: float = 20) -> None:
    path = gate / f'done-{index}'
    deadline = time.monotonic() + timeout
    while not path.exists():
        if proc.poll() is not None:
            raise RuntimeError(f'gated writer exited early rc={proc.returncode}: {proc.stderr.read()[-2000:]}')
        if time.monotonic() > deadline:
            proc.kill()
            raise TimeoutError(f'gated writer did not reach done-{index}')
        time.sleep(0.005)


def read_events(paths: list[Path]) -> list[dict]:
    return [json.loads(line) for path in paths if path.exists()
            for line in path.read_text().splitlines() if line.strip()]


def run_single(work: Path, target: Path, content: str, socket_path: Path | None) -> dict:
    result = run_sequence(work, target, [content], socket_path) if socket_path else None
    if result is None:
        env = writer_env(work, None)
        proc = subprocess.run([sys.executable, '-c', SEQUENCE_WRITER, str(target),
                               encode_contents([content]), ''], env=env,
                              capture_output=True, text=True, timeout=20)
        try:
            payload = json.loads(proc.stdout)
        except json.JSONDecodeError:
            payload = {'rows': []}
        result = {'returncode': proc.returncode, **payload, 'final_text': target.read_text(),
                  'reject_records': reject_count(work), 'leftovers': leftovers(work),
                  'stderr_tail': proc.stderr[-2000:]}
    row = result['rows'][0] if result['rows'] else {'errno': 'missing'}
    result.update({'close_errno': row['errno'], 'final_sha256': digest(target)})
    return result


def run_missing_socket(out: Path) -> dict:
    work = out / 'missing-socket'
    target = ps.prepare(work)
    candidate = BASE.replace('return a + b', 'return b + a')
    row = run_single(work, target, candidate, Path(f'/tmp/wgr2-missing-{os.getpid()}.sock'))
    row['checks'] = {'close_eacces': row['close_errno'] == 13,
                     'base_preserved': row['final_text'] == BASE,
                     'one_reject': row['reject_records'] == 1,
                     'no_leftovers': not row['leftovers']}
    row['all_checks'] = all(row['checks'].values())
    return row


def run_malformed_response(out: Path) -> dict:
    work = out / 'malformed-response'
    target = ps.prepare(work)
    sock = Path(f'/tmp/wgr2-malformed-{os.getpid()}.sock')
    sock.unlink(missing_ok=True)
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(sock))
    listener.listen(1)
    observed = {}

    def fake():
        conn, _ = listener.accept()
        with conn:
            header = conn.recv(16)
            lengths = struct.unpack('!III', header[4:])
            remaining = sum(lengths)
            while remaining:
                part = conn.recv(remaining)
                if not part:
                    break
                remaining -= len(part)
            conn.sendall(b'WGR2' + struct.pack('!BI', 0, 2) + b'{}')
            observed.update({'magic': header[:4].decode(errors='replace'),
                             'request_bytes': 16 + sum(lengths)})
        listener.close()

    thread = threading.Thread(target=fake, daemon=True)
    thread.start()
    candidate = BASE.replace('return a + b', 'return b + a')
    try:
        row = run_single(work, target, candidate, sock)
        thread.join(timeout=5)
    finally:
        sock.unlink(missing_ok=True)
    row['observed'] = observed
    row['checks'] = {'wgr2_request_received': observed.get('magic') == 'WGR2',
                     'close_eacces': row['close_errno'] == 13,
                     'base_preserved': row['final_text'] == BASE,
                     'one_reject': row['reject_records'] == 1,
                     'no_leftovers': not row['leftovers']}
    row['all_checks'] = all(row['checks'].values())
    return row


def run_valid_denial_reuse(out: Path, server: ReuseServer) -> dict:
    work = out / 'valid-denial-reuse'
    base = cost.make_source(8)
    target = ps.prepare(work, base)
    contents = [cost.make_source(8, 1, False), cost.make_source(8, 2, True),
                cost.make_source(8, 3, False), cost.make_source(8, 4, True)]
    row = run_sequence(work, target, contents, server.socket)
    assert server.events is not None
    events = read_events([server.events])
    verdicts = [e for e in events if e['event'] == 'verdict' and e.get('target') == str(target)]
    checks = {'errnos_match': [r['errno'] for r in row['rows']] == [None, 13, None, 13],
              'final_is_third_candidate': row['final_text'] == contents[2],
              'two_rejects': row['reject_records'] == 2,
              'four_verdicts': len(verdicts) == 4,
              'one_connection': len({e['connection_id'] for e in verdicts}) == 1,
              'ordinals_1_to_4': [e['request_on_connection'] for e in verdicts] == [1, 2, 3, 4],
              'decisions_match': [e['decision'] for e in verdicts] == ['admit', 'deny', 'admit', 'deny'],
              'no_leftovers': not row['leftovers']}
    return {'row': row, 'verdicts': verdicts, 'checks': checks, 'all_checks': all(checks.values())}


def run_half_close(out: Path) -> dict:
    work = out / 'half-close'
    base = cost.make_source(8)
    target = ps.prepare(work, base)
    contents = [cost.make_source(8, i + 1, False) for i in range(3)]
    server = ReuseServer(out, 'half-close', close_after=1)
    server.start()
    try:
        row = run_sequence(work, target, contents, server.socket)
    finally:
        server.stop()
    assert server.events is not None
    events = read_events([server.events])
    verdicts = [e for e in events if e['event'] == 'verdict']
    interrupted_hash = hashlib.sha256(contents[1].encode()).hexdigest()
    checks = {'errnos_success_refusal_success': [r['errno'] for r in row['rows']] == [None, 13, None],
              'third_candidate_committed': row['final_text'] == contents[2],
              'one_reject': row['reject_records'] == 1,
              'only_first_and_third_reached_server': len(verdicts) == 2,
              'interrupted_candidate_not_replayed': all(e.get('new_sha256') != interrupted_hash for e in verdicts),
              'two_connections': len({e['connection_id'] for e in verdicts}) == 2,
              'new_connection_per_explicit_recovery': [e['request_on_connection'] for e in verdicts] == [1, 1],
              'no_leftovers': not row['leftovers']}
    return {'row': row, 'verdicts': verdicts, 'checks': checks, 'all_checks': all(checks.values()),
            'note': 'server half-close after first response; second request fails without replay; third explicit write reconnects'}


def run_inflight_crash(out: Path) -> dict:
    work = out / 'inflight-crash'
    target = ps.prepare(work)
    candidate = BASE.replace('return a + b', 'return b + a')
    server = ReuseServer(out, 'inflight')
    server.start(delay_ms=3000)
    single = subprocess.Popen([sys.executable, '-c', SEQUENCE_WRITER, str(target),
                               encode_contents([candidate]), ''], env=writer_env(work, server.socket),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    assert server.events is not None
    deadline = time.monotonic() + 10
    while 'request_received' not in (server.events.read_text() if server.events.exists() else ''):
        if single.poll() is not None or time.monotonic() > deadline:
            single.kill()
            raise RuntimeError('single writer did not reach delayed WGR2 server')
        time.sleep(0.01)
    server.stop(signal.SIGKILL)
    stdout, stderr = single.communicate(timeout=15)
    row = json.loads(stdout)
    crashed = {'rows': row['rows'], 'returncode': single.returncode,
               'final_text': target.read_text(), 'reject_records': reject_count(work),
               'leftovers': leftovers(work), 'stderr_tail': stderr[-1000:],
               'server_returncode': -signal.SIGKILL}
    crashed['checks'] = {'close_eacces': row['rows'][0]['errno'] == 13,
                         'base_preserved': crashed['final_text'] == BASE,
                         'one_reject': crashed['reject_records'] == 1,
                         'no_leftovers': not crashed['leftovers']}
    server.start()
    recovered = run_single(work, target, candidate, server.socket)
    server.stop()
    recovered['checks'] = {'close_success': recovered['close_errno'] is None,
                           'candidate_committed': recovered['final_text'] == candidate,
                           'zero_new_reject': recovered['reject_records'] == 1,
                           'no_leftovers': not recovered['leftovers']}
    return {'crash': crashed, 'restart': recovered,
            'all_checks': all(crashed['checks'].values()) and all(recovered['checks'].values())}


def run_restart_stale_fd(out: Path) -> dict:
    work = out / 'restart-stale-fd'
    base = cost.make_source(8)
    target = ps.prepare(work, base)
    contents = [cost.make_source(8, i + 1, False) for i in range(3)]
    server = ReuseServer(out, 'restart-stale')
    server.start()
    proc, gate = start_gated_sequence(work, target, contents, server.socket)
    wait_done(proc, gate, 0)
    server.stop(signal.SIGKILL)
    (gate / 'release-0').write_text('go')
    wait_done(proc, gate, 1)
    server.start()
    (gate / 'release-1').write_text('go')
    stdout, stderr = proc.communicate(timeout=30)
    server.stop()
    payload = json.loads(stdout)
    event_paths = [out / f'restart-stale-events-{i:02d}.jsonl' for i in range(server.generation)]
    events = read_events(event_paths)
    verdicts = [e for e in events if e['event'] == 'verdict']
    interrupted_hash = hashlib.sha256(contents[1].encode()).hexdigest()
    row = {'rows': payload['rows'], 'returncode': proc.returncode, 'writer_pid': proc.pid,
           'final_text': target.read_text(), 'reject_records': reject_count(work),
           'leftovers': leftovers(work), 'stderr_tail': stderr[-1000:]}
    checks = {'errnos_success_refusal_success': [r['errno'] for r in row['rows']] == [None, 13, None],
              'third_candidate_committed': row['final_text'] == contents[2],
              'one_reject': row['reject_records'] == 1,
              'only_first_and_third_reached_server': len(verdicts) == 2,
              'interrupted_candidate_not_replayed': all(e.get('new_sha256') != interrupted_hash for e in verdicts),
              'client_pid_stable_across_restart': all(e['client_pid'] == proc.pid for e in verdicts),
              'two_connections': sum(e['event'] == 'connection_open' for e in events) == 2,
              'new_connection_per_explicit_recovery': [e['request_on_connection'] for e in verdicts] == [1, 1],
              'no_leftovers': not row['leftovers']}
    row.update({'verdicts': verdicts, 'checks': checks, 'all_checks': all(checks.values())})
    return row


def run_fork_cache_isolation(out: Path, server: ReuseServer) -> dict:
    work = out / 'fork-cache'
    base = cost.make_source(8)
    target = ps.prepare(work, base)
    contents = [cost.make_source(8, i + 1, False) for i in range(3)]
    proc = subprocess.run([sys.executable, '-c', FORK_WRITER, str(target), encode_contents(contents)],
                          env=writer_env(work, server.socket), capture_output=True,
                          text=True, timeout=30)
    payload = json.loads(proc.stdout)
    assert server.events is not None
    verdicts = [e for e in read_events([server.events])
                if e['event'] == 'verdict' and e.get('target') == str(target)]
    parent_pid = None
    # SO_PEERCRED identifies the actual parent/child processes; the parent pid is
    # recovered from the two requests sharing a connection and ordinals 1 and 2.
    by_connection = {}
    for event in verdicts:
        by_connection.setdefault(event['connection_id'], []).append(event)
    parent_conn = next((rows for rows in by_connection.values() if len(rows) == 2), [])
    if parent_conn:
        parent_pid = parent_conn[0]['client_pid']
    checks = {'all_three_writes_success': [r['errno'] for r in payload['rows']] == [None, None] and payload['child_rc'] == 0,
              'final_parent_candidate': target.read_text() == contents[2],
              'three_verdicts': len(verdicts) == 3,
              'two_connections': len(by_connection) == 2,
              'parent_reused_original_connection': bool(parent_conn) and [e['request_on_connection'] for e in parent_conn] == [1, 2],
              'child_used_distinct_pid_connection': bool(parent_pid) and sum(e['client_pid'] != parent_pid for e in verdicts) == 1,
              'zero_rejects': reject_count(work) == 0,
              'no_leftovers': not leftovers(work)}
    return {'payload': payload, 'parent_pid': parent_pid, 'verdicts': verdicts,
            'checks': checks, 'all_checks': all(checks.values()), 'stderr_tail': proc.stderr[-1000:]}


def metadata() -> dict:
    return {'protocol': 'WGR2', 'python': sys.version,
            'reuse_source_sha256': digest(REUSE_SO.with_suffix('.c')),
            'reuse_binary_sha256': digest(REUSE_SO), 'reuse_server_sha256': digest(REUSE_SERVER),
            'frozen_persistent_binary_sha256': digest(FROZEN_PERSISTENT_SO),
            'frozen_fresh_binary_sha256': digest(FROZEN_FRESH_SO),
            'symbol_diff_sha256': digest(SYMBOL_DIR / 'symbol_diff.py'),
            'driver_sha256': digest(Path(__file__).resolve()),
            'evidence': 'real WGR2/LD_PRELOAD/COW/AST/socket mechanism regression; no LLM agents'}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--concurrent-rounds', type=int, default=5)
    ap.add_argument('--concurrent-writers', type=int, default=8)
    args = ap.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    result = {'metadata': metadata()}
    old_so, old_env, old_run, old_server = ps.PERSISTENT_SO, ps.writer_env, ps.run_writer, ps.Server
    ps.PERSISTENT_SO, ps.writer_env, ps.run_writer, ps.Server = REUSE_SO, writer_env, run_single, ReuseServer
    try:
        server = ReuseServer(out, 'semantic')
        server.start()
        try:
            result['semantics'] = ps.run_semantics(out, server)
            result['valid_denial_reuse'] = run_valid_denial_reuse(out, server)
            from pipeline.cow_residual_validate import run_stale_retry
            result['stale_retry'] = run_stale_retry(out, server.socket)
            result['fork_cache'] = run_fork_cache_isolation(out, server)
        finally:
            server.stop()
        result['missing_socket'] = run_missing_socket(out)
        result['malformed_response'] = run_malformed_response(out)
        result['half_close'] = run_half_close(out)
        result['inflight_crash'] = run_inflight_crash(out)
        result['restart_stale_fd'] = run_restart_stale_fd(out)
        result['concurrent_independent'] = ps.run_concurrent_independent(
            out, rounds=args.concurrent_rounds, n=args.concurrent_writers)
    finally:
        ps.PERSISTENT_SO, ps.writer_env, ps.run_writer, ps.Server = old_so, old_env, old_run, old_server
    keys = ['semantics', 'valid_denial_reuse', 'stale_retry', 'fork_cache', 'missing_socket',
            'malformed_response', 'half_close', 'inflight_crash', 'restart_stale_fd', 'concurrent_independent']
    result['all_checks'] = all(result[k]['all_checks'] for k in keys)
    (out / 'validation.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'all_checks': result['all_checks'],
                      'checks': {k: result[k]['all_checks'] for k in keys},
                      'half_close': result['half_close']['checks'],
                      'restart_stale': result['restart_stale_fd']['checks'],
                      'fork_cache': result['fork_cache']['checks'],
                      'out': str(out)}, ensure_ascii=False, indent=2))
    if not result['all_checks']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
