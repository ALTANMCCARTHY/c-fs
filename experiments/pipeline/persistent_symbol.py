"""Correctness, transport-failure, and crash-recovery checks for persistent AST verdicts.

All checks use real local processes, the compiled LD_PRELOAD COW gate and the
persistent AST server. No LLM agents or surrogate outcome metrics are involved.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import struct
import subprocess
import sys
import threading
import time

from pipeline import ast_cost_breakdown as cost
from pipeline import symbol_gate
from pipeline.granularity import BASE
from pipeline.write_paths import run_coverage

ROOT = Path(__file__).resolve().parents[1]
SYMBOL_DIR = ROOT / 'cfs' / 'symbol'
PERSISTENT_SO = SYMBOL_DIR / 'writegate_symbol_persistent.so'
SERVER = SYMBOL_DIR / 'symbol_server.py'
WRITER = r'''
import json, sys
path, content = sys.argv[1:]
error = None
try:
    fd = os.open(path, os.O_WRONLY | os.O_TRUNC)
    os.write(fd, content.encode())
    os.close(fd)
except OSError as exc:
    error = exc.errno
print(json.dumps({'close_errno': error}))
'''
# os is deliberately imported in the worker source without depending on site state.
WRITER = 'import os\n' + WRITER
CONCURRENT_WRITER = r'''
import base64, json, os, sys, time
path, payload_b64, ready, release = sys.argv[1:]
payload = base64.b64decode(payload_b64)
fd = os.open(path, os.O_WRONLY | os.O_TRUNC)
view = memoryview(payload)
while view:
    n = os.write(fd, view)
    view = view[n:]
with open(ready, 'w') as handle:
    handle.write('ready')
while not os.path.exists(release):
    time.sleep(0.001)
error = None
try:
    os.close(fd)
except OSError as exc:
    error = exc.errno
print(json.dumps({'close_errno': error}))
'''


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def reject_count(work: Path) -> int:
    return len(list((work / 'rejects').glob('*.json')))


def leftovers(work: Path) -> list[str]:
    return [str(p) for p in work.rglob('*') if '.cfs-shadow-' in p.name]


def prepare(work: Path, base: str = BASE) -> Path:
    shutil.rmtree(work, ignore_errors=True)
    (work / 'rejects').mkdir(parents=True)
    target = work / 'contract.py'
    target.write_text(base, encoding='utf-8')
    symbol_gate._lease(str(target), symbols='api')
    return target


def writer_env(work: Path, socket_path: Path | None) -> dict[str, str]:
    env = cost.production_env(work)
    env['LD_PRELOAD'] = str(PERSISTENT_SO)
    if socket_path is not None:
        env['WG_SYMBOL_SOCKET'] = str(socket_path)
        env['WG_SYMBOL_SOCKET_TIMEOUT_MS'] = '5000'
    return env


def run_writer(work: Path, target: Path, content: str, socket_path: Path | None,
               timeout: float = 20) -> dict:
    start = time.perf_counter_ns()
    proc = subprocess.run([sys.executable, '-c', WRITER, str(target), content],
                          env=writer_env(work, socket_path), capture_output=True,
                          text=True, timeout=timeout)
    try:
        report = json.loads(proc.stdout)
    except json.JSONDecodeError:
        report = {'close_errno': 'missing'}
    return {'returncode': proc.returncode, **report,
            'wall_ms': (time.perf_counter_ns() - start) / 1e6,
            'stdout': proc.stdout, 'stderr_tail': proc.stderr[-2000:],
            'final_text': target.read_text(encoding='utf-8'),
            'final_sha256': digest(target), 'reject_records': reject_count(work),
            'leftovers': leftovers(work)}


class Server:
    def __init__(self, out: Path, label: str = 'server'):
        self.out = out
        self.label = label
        self.socket = Path(f'/tmp/wgps-{os.getpid()}-{label}.sock')
        self.ready = out / f'{label}-ready.json'
        self.generation = 0
        self.proc: subprocess.Popen | None = None
        self.delay_ms = 0
        self.events: Path | None = None
        self.out.mkdir(parents=True, exist_ok=True)

    def start(self, delay_ms: int = 0) -> None:
        if self.proc is not None:
            raise RuntimeError('server already running')
        self.delay_ms = delay_ms
        self.events = self.out / f'{self.label}-events-{self.generation:02d}.jsonl'
        self.ready.unlink(missing_ok=True)
        command = [sys.executable, str(SERVER), '--socket', str(self.socket),
                   '--ready', str(self.ready), '--events', str(self.events),
                   '--pre-verdict-delay-ms', str(delay_ms)]
        with (self.out / f'{self.label}-stdout-{self.generation:02d}.log').open('w') as log:
            self.proc = subprocess.Popen(command, cwd=SYMBOL_DIR, env=cost.clean_env(),
                                         stdout=log, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + 10
        while not self.ready.exists():
            if self.proc.poll() is not None:
                raise RuntimeError(f'server exited rc={self.proc.returncode}')
            if time.monotonic() > deadline:
                self.stop(signal.SIGKILL)
                raise TimeoutError('server readiness timeout')
            time.sleep(0.01)
        self.generation += 1

    def stop(self, sig: int = signal.SIGTERM) -> None:
        if self.proc is None:
            return
        if self.proc.poll() is None:
            self.proc.send_signal(sig)
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=10)
        self.proc = None

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *args):
        self.stop()


def run_semantics(out: Path, server: Server) -> dict:
    old_gate = symbol_gate.SYMBOL_SO
    old_socket = os.environ.get('WG_SYMBOL_SOCKET')
    try:
        symbol_gate.SYMBOL_SO = PERSISTENT_SO
        os.environ['WG_SYMBOL_SOCKET'] = str(server.socket)
        matrix = symbol_gate.run_matrix(str(out / 'matrix'))
        regressions = symbol_gate.run_regressions(str(out / 'matrix'))
        coverage = run_coverage(str(out / 'coverage'), gate_so=str(PERSISTENT_SO),
                                symbols='api', python_conflict=True)
    finally:
        symbol_gate.SYMBOL_SO = old_gate
        if old_socket is None:
            os.environ.pop('WG_SYMBOL_SOCKET', None)
        else:
            os.environ['WG_SYMBOL_SOCKET'] = old_socket
    checks = {
        'matrix_11_correct': len(matrix) == 11 and all(r['symbol_correct'] for r in matrix),
        'zero_symbol_false_refusals': sum(r['expected'] == 'admit' and not r['symbol_correct'] for r in matrix) == 0,
        'zero_symbol_missed_conflicts': sum(r['expected'] == 'deny' and not r['symbol_correct'] for r in matrix) == 0,
        'implicit_close_contained': regressions['implicit_close']['target_unchanged'],
        'parse_failure_contained': regressions['parse_error']['target_unchanged'],
        'rename_semantics': (regressions['rename-compatible']['final_matches_expected'] and
                             regressions['rename-conflict']['target_unchanged'] and
                             regressions['rename-conflict']['candidate_exists']),
        'exec_redirection_semantics': (regressions['exec-redirect-compatible']['final_matches_expected'] and
                                       regressions['exec-redirect-conflict']['target_unchanged']),
        'owner_and_unleased_passthrough': (regressions['owner-write']['committed'] and
                                           regressions['unleased-write']['committed']),
        'coverage_documented_bypasses_only': set(coverage['bypasses']) == {'ctypes raw syscall', 'python hardlink alias'},
        'coverage_20_contained': coverage['n_contained'] == 20,
        'coverage_20_reject_records': coverage['n_contained_with_reject'] == 20,
        'no_shadow_leftovers': not regressions['shadow_cleanup']['leftovers'] and not coverage['shadow_leftovers'],
    }
    return {'checks': checks, 'all_checks': all(checks.values()), 'matrix': matrix,
            'regressions': regressions, 'coverage': coverage,
            'evidence': 'real persistent socket server + real COW gate + real AST; no LLM agents'}


def run_missing_socket(out: Path) -> dict:
    work = out / 'missing-socket'
    target = prepare(work)
    candidate = BASE.replace('return a + b', 'return b + a')
    row = run_writer(work, target, candidate, Path(f'/tmp/wgps-missing-{os.getpid()}.sock'))
    row['checks'] = {'close_eacces': row['close_errno'] == 13,
                     'base_preserved': row['final_text'] == BASE,
                     'one_reject': row['reject_records'] == 1,
                     'no_leftovers': not row['leftovers']}
    row['all_checks'] = all(row['checks'].values())
    return row


def run_malformed_response(out: Path) -> dict:
    work = out / 'malformed-response'
    target = prepare(work)
    sock = Path(f'/tmp/wgps-malformed-{os.getpid()}.sock')
    sock.unlink(missing_ok=True)
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(sock))
    listener.listen(1)
    observed = {}

    def fake():
        conn, _ = listener.accept()
        with conn:
            header = conn.recv(12)
            lengths = struct.unpack('!III', header)
            remaining = sum(lengths)
            while remaining:
                part = conn.recv(remaining)
                if not part:
                    break
                remaining -= len(part)
            # Forged status=admit but no decision field: must fail closed.
            conn.sendall(struct.pack('!BI', 0, 2) + b'{}')
            observed['request_bytes'] = 12 + sum(lengths)
        listener.close()

    thread = threading.Thread(target=fake, daemon=True)
    thread.start()
    candidate = BASE.replace('return a + b', 'return b + a')
    try:
        row = run_writer(work, target, candidate, sock)
        thread.join(timeout=5)
    finally:
        sock.unlink(missing_ok=True)
    row['observed'] = observed
    row['checks'] = {'fake_server_replied': 'request_bytes' in observed,
                     'close_eacces': row['close_errno'] == 13,
                     'base_preserved': row['final_text'] == BASE,
                     'one_reject': row['reject_records'] == 1,
                     'no_leftovers': not row['leftovers']}
    row['all_checks'] = all(row['checks'].values())
    return row


def run_crash_recovery(out: Path) -> dict:
    work = out / 'crash-recovery'
    target = prepare(work)
    candidate = BASE.replace('return a + b', 'return b + a')
    server = Server(out, 'crash')
    server.start(delay_ms=3000)
    env = writer_env(work, server.socket)
    proc = subprocess.Popen([sys.executable, '-c', WRITER, str(target), candidate], env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    assert server.events is not None
    deadline = time.monotonic() + 10
    while True:
        text = server.events.read_text(encoding='utf-8') if server.events.exists() else ''
        if 'request_received' in text:
            break
        if proc.poll() is not None or time.monotonic() > deadline:
            proc.kill()
            raise RuntimeError('writer did not reach delayed persistent server')
        time.sleep(0.01)
    server.stop(signal.SIGKILL)
    stdout, stderr = proc.communicate(timeout=15)
    try:
        report = json.loads(stdout)
    except json.JSONDecodeError:
        report = {'close_errno': 'missing'}
    crashed = {'writer': report, 'writer_rc': proc.returncode, 'stderr_tail': stderr[-2000:],
               'final_text': target.read_text(), 'reject_records': reject_count(work),
               'leftovers': leftovers(work),
               'server_returncode': -signal.SIGKILL,
               'server_events_before_kill': text}
    crashed['checks'] = {'close_eacces': report.get('close_errno') == 13,
                         'base_preserved': crashed['final_text'] == BASE,
                         'one_reject': crashed['reject_records'] == 1,
                         'no_leftovers': not crashed['leftovers']}
    # Restart the same endpoint with a fresh event log; no candidate is replayed
    # automatically. A new application write must explicitly request admission.
    server.start(delay_ms=0)
    recovered = run_writer(work, target, candidate, server.socket)
    server.stop()
    recovered['checks'] = {'close_success': recovered['close_errno'] is None,
                           'candidate_committed': recovered['final_text'] == candidate,
                           'zero_new_reject': recovered['reject_records'] == 1,
                           'no_leftovers': not recovered['leftovers']}
    return {'crash': crashed, 'restart': recovered,
            'all_checks': all(crashed['checks'].values()) and all(recovered['checks'].values()),
            'note': 'server restart does not replay interrupted candidate; a fresh write is explicit'}


def run_concurrent_independent(out: Path, rounds: int = 30, n: int = 8) -> dict:
    """Release N independent-file closes simultaneously; half change the api contract."""
    import base64
    if rounds < 1 or n < 2:
        raise ValueError('rounds>=1 and n>=2 required')
    server = Server(out, 'concurrent')
    server.start()
    rows = []
    try:
        for round_idx in range(rounds):
            release = out / f'concurrent-release-{round_idx:03d}'
            release.unlink(missing_ok=True)
            pending = []
            for idx in range(n):
                work = out / 'concurrent-work' / f'round-{round_idx:03d}' / f'writer-{idx:02d}'
                base = cost.make_source(64, 0, False)
                target = prepare(work, base)
                conflict = idx % 2 == 1
                candidate = cost.make_source(64, round_idx + 1, conflict)
                ready = work / 'ready'
                payload = base64.b64encode(candidate.encode()).decode()
                proc = subprocess.Popen([sys.executable, '-c', CONCURRENT_WRITER, str(target), payload,
                                         str(ready), str(release)], env=writer_env(work, server.socket),
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                pending.append({'round': round_idx, 'writer': idx, 'work': work, 'target': target,
                                'base': base, 'candidate': candidate, 'conflict': conflict,
                                'ready': ready, 'proc': proc})
            deadline = time.monotonic() + 20
            for row in pending:
                while not row['ready'].exists():
                    if row['proc'].poll() is not None:
                        raise RuntimeError(f"concurrent writer exited early: {row['proc'].stderr.read()[-2000:]}")
                    if time.monotonic() > deadline:
                        raise TimeoutError('concurrent writer readiness timeout')
                    time.sleep(0.002)
            release.write_text('go', encoding='utf-8')
            for row in pending:
                stdout, stderr = row['proc'].communicate(timeout=30)
                report = json.loads(stdout)
                expected_errno = 13 if row['conflict'] else None
                expected_final = row['base'] if row['conflict'] else row['candidate']
                final = row['target'].read_text(encoding='utf-8')
                checks = {'close_errno_match': report.get('close_errno') == expected_errno,
                          'final_matches': final == expected_final,
                          'reject_count_match': reject_count(row['work']) == (1 if row['conflict'] else 0),
                          'no_leftovers': not leftovers(row['work'])}
                rows.append({'round': row['round'], 'writer': row['writer'], 'writer_pid': row['proc'].pid,
                             'target': str(row['target']), 'conflict': row['conflict'],
                             'candidate_sha256': hashlib.sha256(row['candidate'].encode()).hexdigest(),
                             'final_sha256': hashlib.sha256(final.encode()).hexdigest(),
                             'close_errno': report.get('close_errno'), 'process_rc': row['proc'].returncode,
                             'stderr_tail': stderr[-1000:], 'checks': checks, 'all_checks': all(checks.values())})
    finally:
        server.stop()
    assert server.events is not None
    events = [json.loads(line) for line in server.events.read_text(encoding='utf-8').splitlines() if line.strip()]
    verdicts = [e for e in events if e['event'] in ('verdict', 'verdict_error')]
    by_target = {r['target']: r for r in rows}
    event_mismatches = []
    active = 0
    max_active = 0
    for event in events:
        if event['event'] == 'request_received':
            active += 1
            max_active = max(max_active, active)
        elif event['event'] in ('verdict', 'verdict_error'):
            active = max(0, active - 1)
            row = by_target.get(event.get('target'))
            expected = 'deny' if row and row['conflict'] else 'admit'
            if (row is None or event.get('decision') != expected or
                    event.get('new_sha256') != row['candidate_sha256'] or
                    event.get('client_pid') != row['writer_pid']):
                event_mismatches.append({'seq': event['seq'], 'target': event.get('target')})
    checks = {'writer_count': len(rows) == rounds * n,
              'all_writer_checks': all(r['all_checks'] for r in rows),
              'verdict_count': len(verdicts) == rounds * n,
              'event_mismatches_zero': not event_mismatches,
              'admit_count': sum(e.get('decision') == 'admit' for e in verdicts) == ((n + 1) // 2) * rounds,
              'deny_count': sum(e.get('decision') == 'deny' for e in verdicts) == (n // 2) * rounds,
              'no_response_errors': not any(e['event'] == 'response_error' for e in events)}
    return {'rounds': rounds, 'n_writers_per_round': n, 'writers': len(rows),
            'max_observed_in_flight_requests': max_active, 'checks': checks,
            'all_checks': all(checks.values()), 'event_mismatches': event_mismatches,
            'rows': rows, 'server_events_sha256': digest(server.events),
            'note': 'independent targets isolate socket concurrency from same-target OCC; overlap depth is observed, not required for correctness'}


def metadata() -> dict:
    return {'python': sys.version, 'persistent_source_sha256': digest(SYMBOL_DIR / 'writegate_symbol_persistent.c'),
            'persistent_binary_sha256': digest(PERSISTENT_SO), 'server_sha256': digest(SERVER),
            'frozen_fresh_binary_sha256': digest(SYMBOL_DIR / 'writegate_symbol.so'),
            'symbol_diff_sha256': digest(SYMBOL_DIR / 'symbol_diff.py'),
            'driver_sha256': digest(Path(__file__).resolve()),
            'evidence': 'mechanism-level real process/socket/COW/AST checks; no LLM agents'}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', type=Path, default=ROOT / 'results' / 'persistent_symbol' / 'validation')
    ap.add_argument('--concurrent-rounds', type=int, default=30)
    ap.add_argument('--concurrent-writers', type=int, default=8)
    args = ap.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    result = {'metadata': metadata()}
    server = Server(out, 'semantic')
    server.start()
    try:
        result['semantics'] = run_semantics(out, server)
    finally:
        server.stop()
    result['missing_socket'] = run_missing_socket(out)
    result['malformed_response'] = run_malformed_response(out)
    result['crash_recovery'] = run_crash_recovery(out)
    result['concurrent_independent'] = run_concurrent_independent(
        out, rounds=args.concurrent_rounds, n=args.concurrent_writers)
    result['all_checks'] = all((result['semantics']['all_checks'], result['missing_socket']['all_checks'],
                                result['malformed_response']['all_checks'], result['crash_recovery']['all_checks'],
                                result['concurrent_independent']['all_checks']))
    (out / 'validation.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'all_checks': result['all_checks'],
                      'semantic_checks': result['semantics']['checks'],
                      'missing_socket': result['missing_socket']['checks'],
                      'malformed_response': result['malformed_response']['checks'],
                      'crash': result['crash_recovery']['crash']['checks'],
                      'restart': result['crash_recovery']['restart']['checks'],
                      'concurrent_independent': result['concurrent_independent']['checks'],
                      'max_in_flight': result['concurrent_independent']['max_observed_in_flight_requests'],
                      'out': str(out)}, ensure_ascii=False, indent=2))
    if not result['all_checks']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
