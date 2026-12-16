"""Validation for the independent memfd shared-reference COW variants.

Real LD_PRELOAD, fork/exec, file-system, socket, AST and failure mechanisms only.
The frozen fresh/persistent/profiled/reuse binaries are never replaced. No LLM
agent outcome is measured or inferred.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import subprocess
import sys
import time

from pipeline import adversarial
from pipeline import ast_cost_breakdown as cost
from pipeline import cow_residual_validate as crv
from pipeline import persistent_symbol as ps
from pipeline.granularity import BASE
from pipeline.write_paths import CONFLICT

ROOT = Path(__file__).resolve().parents[1]
REFMAP_SO = ROOT / 'cfs' / 'symbol' / 'writegate_symbol_refmap.so'
REFMAP_PROFILED_SO = ROOT / 'cfs' / 'symbol' / 'writegate_symbol_refmap_profiled.so'
FROZEN = {
    'fresh_so': (ROOT / 'cfs/symbol/writegate_symbol.so',
                 '3e58d0312216b68aed7f97ab59394dbc479d79bf78dbc634a890a06569a1aab2'),
    'persistent_c': (ROOT / 'cfs/symbol/writegate_symbol_persistent.c',
                     '1978ef2685a53511eab4d996e2dadd55cd00c328b685664c30b690d61d66d63c'),
    'persistent_so': (ROOT / 'cfs/symbol/writegate_symbol_persistent.so',
                      '8f2a2ada963c10bca3358f9a612081cefa029180d59c3832cf43d81c0704007e'),
    'profiled_c': (ROOT / 'cfs/symbol/writegate_symbol_profiled.c',
                   'af96b9b3399f4916c2133d4dba327a81e9a919d38616ba11b908d398a3d836fd'),
    'profiled_so': (ROOT / 'cfs/symbol/writegate_symbol_profiled.so',
                    '2807860fda2c44e6b6ac15d1df2c8e132b95c8a906fd3c6c2196cb6f548884fd'),
    'reuse_c': (ROOT / 'cfs/symbol/writegate_symbol_reuse.c',
                '15ce89abf48d4e35166b8fb8849aa854a2fc128a8d83cc1d9ed1415acbe1c168'),
    'reuse_so': (ROOT / 'cfs/symbol/writegate_symbol_reuse.so',
                 'f4671156bbcbe1979796f648267b87b85a3405477c2336e06fb31026fedcee80'),
}

FORK_OBSERVE_WRITER = r'''
import base64, json, os, sys
path = sys.argv[1]
payload = base64.b64decode(sys.argv[2])
fd = os.open(path, os.O_WRONLY)
a_r, a_w = os.pipe()
b_r, b_w = os.pipe()
pid = os.fork()
if pid == 0:
    os.close(a_w); os.close(b_r)
    os.read(a_r, 1)
    os.lseek(fd, 0, 0)
    os.write(fd, payload)
    try:
        os.close(fd); error = None
    except OSError as exc:
        error = exc.errno
    os.write(b_w, json.dumps({'close_error': error}).encode())
    os._exit(0)
os.close(a_r); os.close(b_w)
try:
    os.close(fd); parent_error = None
except OSError as exc:
    parent_error = exc.errno
with open(path, 'r', encoding='utf-8') as handle:
    target_after_parent_close = handle.read()
os.write(a_w, b'x')
child = json.loads(os.read(b_r, 65536).decode())
os.waitpid(pid, 0)
print(json.dumps({'parent_close_error': parent_error,
                  'target_after_parent_close': target_after_parent_close,
                  'child': child}))
'''

EXEC_OBSERVE_WRITER = r'''
import base64, json, os, sys, time
stage, path, payload_b64 = sys.argv[1:4]
ready1, exec_go, ready2, close_go = sys.argv[4:8]
if stage == 'before':
    code = sys.argv[8]
    payload = base64.b64decode(payload_b64)
    fd = os.open(path, os.O_WRONLY | os.O_TRUNC)
    view = memoryview(payload)
    while view:
        n = os.write(fd, view)
        view = view[n:]
    # Python os.open is non-inheritable by default; this case intentionally
    # models the shell-redirection contract and must opt in before exec.
    os.set_inheritable(fd, True)
    with open(ready1, 'w') as handle:
        handle.write(str(fd))
    while not os.path.exists(exec_go):
        time.sleep(0.001)
    os.execve(sys.executable, [sys.executable, '-c', code, 'after', path,
                               payload_b64, ready1, exec_go, ready2, close_go,
                               str(fd)], os.environ)
else:
    fd = int(sys.argv[8])
    with open(ready2, 'w') as handle:
        handle.write(str(fd))
    while not os.path.exists(close_go):
        time.sleep(0.001)
    error = None
    try:
        os.close(fd)
    except OSError as exc:
        error = exc.errno
    print(json.dumps({'close_errno': error}))
'''


def digest(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def ref_sidecars(path: Path) -> list[str]:
    return [str(p) for p in Path(path).rglob('*.cfs-refs')]


def wait_file(path: Path, proc: subprocess.Popen, timeout: float = 20) -> None:
    deadline = time.monotonic() + timeout
    while not path.exists():
        if proc.poll() is not None:
            raise RuntimeError(f'writer exited before {path.name}: rc={proc.returncode}')
        if time.monotonic() > deadline:
            proc.kill()
            raise TimeoutError(f'timeout waiting for {path}')
        time.sleep(0.002)


def memfd_snapshot(pid: int) -> dict:
    fds = []
    targets = {}
    for entry in Path(f'/proc/{pid}/fd').iterdir():
        try:
            target = os.readlink(entry)
        except FileNotFoundError:
            continue
        if 'memfd:cfs-symbol-refmap' in target:
            fds.append(int(entry.name))
            targets[entry.name] = target
    maps = Path(f'/proc/{pid}/maps').read_text(encoding='utf-8').splitlines()
    map_lines = [line for line in maps if 'memfd:cfs-symbol-refmap' in line]
    return {'pid': pid, 'fds': sorted(fds), 'fd_targets': targets,
            'mapping_count': len(map_lines), 'map_lines': map_lines}


def run_fork_matrix(out: Path, rounds: int, socket_path: Path) -> dict:
    return run_fork_matrix_with_socket(out, rounds, socket_path)


def run_fork_matrix_with_socket(out: Path, rounds: int, socket_path: Path) -> dict:
    rows = []
    for round_idx in range(rounds):
        for conflict in (False, True):
            name = f'round-{round_idx:03d}-' + ('conflict' if conflict else 'compatible')
            work = out / name
            target = ps.prepare(work)
            candidate = CONFLICT if conflict else BASE.replace('return a + b', 'return b + a')
            payload = base64.b64encode(candidate.encode()).decode()
            proc = subprocess.run([sys.executable, '-c', FORK_OBSERVE_WRITER, str(target), payload],
                                  env=ps.writer_env(work, socket_path), capture_output=True,
                                  text=True, timeout=30)
            report = json.loads(proc.stdout)
            final = target.read_text(encoding='utf-8')
            expected = BASE if conflict else candidate
            expected_child_errno = 13 if conflict else None
            checks = {
                'process_rc_zero': proc.returncode == 0,
                'parent_close_success': report.get('parent_close_error') is None,
                'child_errno_match': report.get('child', {}).get('close_error') == expected_child_errno,
                'parent_close_did_not_commit': report.get('target_after_parent_close') == BASE,
                'final_match': final == expected,
                'reject_count_match': ps.reject_count(work) == (1 if conflict else 0),
                'no_leftovers': not ps.leftovers(work),
                'no_ref_sidecar': not ref_sidecars(work),
            }
            rows.append({'round': round_idx, 'conflict': conflict, 'report': report,
                         'stderr_tail': proc.stderr[-1000:], 'checks': checks,
                         'all_checks': all(checks.values())})
    return {'rounds': rounds, 'cases': len(rows), 'rows': rows,
            'all_checks': all(r['all_checks'] for r in rows),
            'note': 'target is read after parent close and before child release; parent close must not commit'}


def run_exec_matrix(out: Path, rounds: int, socket_path: Path) -> dict:
    rows = []
    for round_idx in range(rounds):
        for conflict in (False, True):
            name = f'round-{round_idx:03d}-' + ('conflict' if conflict else 'compatible')
            work = out / name
            target = ps.prepare(work)
            candidate = CONFLICT if conflict else BASE.replace('return a + b', 'return b + a')
            b64 = base64.b64encode(candidate.encode()).decode()
            command = f'printf %s {b64} | base64 -d > {shlex.quote(str(target))}'
            proc = subprocess.run(['bash', '-c', command], env=ps.writer_env(work, socket_path),
                                  capture_output=True, text=True, timeout=30)
            final = target.read_text(encoding='utf-8')
            checks = {
                'returncode_match': (proc.returncode != 0) if conflict else (proc.returncode == 0),
                'final_match': final == (BASE if conflict else candidate),
                'reject_count_match': ps.reject_count(work) == (1 if conflict else 0),
                'no_leftovers': not ps.leftovers(work),
                'no_ref_sidecar': not ref_sidecars(work),
            }
            rows.append({'round': round_idx, 'conflict': conflict, 'returncode': proc.returncode,
                         'stderr_tail': proc.stderr[-1000:], 'checks': checks,
                         'all_checks': all(checks.values())})
    return {'rounds': rounds, 'cases': len(rows), 'rows': rows,
            'all_checks': all(r['all_checks'] for r in rows)}


def run_reaper_matrix(out: Path, rounds: int, gate_so: Path) -> dict:
    old_so = adversarial.SYMBOL_SO
    adversarial.SYMBOL_SO = gate_so
    rows = []
    try:
        for round_idx in range(rounds):
            row = adversarial.crash_case(out / f'round-{round_idx:03d}', reap=True)
            post = row.get('post_reaper', {})
            checks = {'sigkill_observed': row['writer_rc'] == -9,
                      'target_preserved': row.get('target_unchanged_after_reaper') is True,
                      'reaper_rc_zero': row.get('reaper', {}).get('returncode') == 0,
                      'no_post_reaper_leftovers': not post.get('shadow_leftovers'),
                      'one_reject_after_reaper': post.get('reject_records') == 1,
                      'no_ref_sidecar': not ref_sidecars(out / f'round-{round_idx:03d}')}
            rows.append({'round': round_idx, 'result': row, 'checks': checks,
                         'all_checks': all(checks.values())})
    finally:
        adversarial.SYMBOL_SO = old_so
    return {'rounds': rounds, 'rows': rows, 'all_checks': all(r['all_checks'] for r in rows),
            'note': 'SIGKILL closes the memfd by kernel teardown; reaper discards shadow/base and never commits'}


def run_exec_memfd_observation(out: Path, socket_path: Path) -> dict:
    work = out / 'exec-observe'
    target = ps.prepare(work)
    candidate = BASE.replace('return a + b', 'return b + a')
    payload = base64.b64encode(candidate.encode()).decode()
    ready1, exec_go = work / 'ready-before', work / 'exec-go'
    ready2, close_go = work / 'ready-after', work / 'close-go'
    proc = subprocess.Popen([sys.executable, '-c', EXEC_OBSERVE_WRITER, 'before', str(target), payload,
                             str(ready1), str(exec_go), str(ready2), str(close_go), EXEC_OBSERVE_WRITER],
                            env=ps.writer_env(work, socket_path), stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)
    try:
        wait_file(ready1, proc)
        before = memfd_snapshot(proc.pid)
        exec_go.write_text('go')
        wait_file(ready2, proc)
        after = memfd_snapshot(proc.pid)
        close_go.write_text('go')
        stdout, stderr = proc.communicate(timeout=30)
    except Exception:
        proc.kill()
        proc.wait(timeout=10)
        raise
    report = json.loads(stdout)
    final = target.read_text(encoding='utf-8')
    checks = {
        'one_memfd_before_exec': len(before['fds']) == 1 and before['mapping_count'] == 1,
        'one_memfd_after_exec': len(after['fds']) == 1 and after['mapping_count'] == 1,
        'same_pid': before['pid'] == after['pid'] == proc.pid,
        'same_ref_fd_across_exec': before['fds'] == after['fds'],
        'same_shadow_fd_across_exec': ready1.read_text() == ready2.read_text(),
        'close_success': report.get('close_errno') is None,
        'candidate_committed': final == candidate,
        'process_rc_zero': proc.returncode == 0,
        'no_leftovers': not ps.leftovers(work),
        'no_ref_sidecar': not ref_sidecars(work),
    }
    return {'before_exec': before, 'after_exec': after, 'writer_report': report,
            'stderr_tail': stderr[-1000:], 'checks': checks, 'all_checks': all(checks.values())}


def run_forced_memfd_failure(out: Path, socket_path: Path) -> dict:
    work = out / 'forced-memfd-failure'
    target = ps.prepare(work)
    candidate = BASE.replace('return a + b', 'return b + a')
    env = ps.writer_env(work, socket_path)
    env['WG_REFMAP_FAIL_MEMFD'] = '1'
    proc = subprocess.run([sys.executable, '-c', ps.WRITER, str(target), candidate],
                          env=env, capture_output=True, text=True, timeout=30)
    report = json.loads(proc.stdout)
    checks = {'open_fails_with_emfile': report.get('close_errno') == 24,
              'base_preserved': target.read_text(encoding='utf-8') == BASE,
              'no_reject_because_open_not_close_denial': ps.reject_count(work) == 0,
              'no_leftovers': not ps.leftovers(work), 'no_ref_sidecar': not ref_sidecars(work)}
    return {'writer_report': report, 'returncode': proc.returncode,
            'stderr_tail': proc.stderr[-1000:], 'checks': checks, 'all_checks': all(checks.values()),
            'note': 'test-only WG_REFMAP_FAIL_MEMFD forces memfd_create failure; no file-ref fallback is allowed'}


def concurrent_profile_audit(rows: list[dict]) -> dict:
    checks = []
    for row in rows:
        work = Path(row['target']).parent
        expected = 13 if row['conflict'] else 0
        result = crv.profile_check(work, [expected])
        checks.append({'target': row['target'], 'checks': result, 'all_checks': all(result.values())})
    return {'profiles': len(checks), 'all_checks': all(r['all_checks'] for r in checks),
            'failures': [r for r in checks if not r['all_checks']][:20]}


def frozen_hashes() -> dict:
    return {name: {'path': str(path), 'expected': expected, 'actual': digest(path),
                   'unchanged': digest(path) == expected}
            for name, (path, expected) in FROZEN.items()}


def run_validation(out: Path, variant: str, rounds: int, concurrent_rounds: int,
                   concurrent_writers: int) -> dict:
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    if variant not in ('refmap', 'refmap-profiled'):
        raise ValueError('variant must be refmap or refmap-profiled')
    gate_so = REFMAP_SO if variant == 'refmap' else REFMAP_PROFILED_SO
    original_so = ps.PERSISTENT_SO
    original_writer_env = ps.writer_env
    ps.PERSISTENT_SO = gate_so
    if variant == 'refmap-profiled':
        def profiled_env(work: Path, socket_path: Path | None):
            env = original_writer_env(work, socket_path)
            env['WG_PROFILE'] = str(work / 'profile.jsonl')
            return env
        ps.writer_env = profiled_env
    result = {'metadata': {
        'variant': variant, 'seed': cost.SEED, 'rounds': rounds,
        'python': sys.version, 'platform': platform.platform(),
        'gate_c_sha256': digest(gate_so.with_suffix('.c')), 'gate_so_sha256': digest(gate_so),
        'server_sha256': digest(ps.SERVER), 'driver_sha256': digest(Path(__file__).resolve()),
        'frozen_before': frozen_hashes(),
        'evidence': 'real LD_PRELOAD/memfd/COW/fork/exec/OCC/socket/AST/failure mechanism validation; no LLM agents',
    }}
    server = ps.Server(out, 'semantic')
    server.start()
    try:
        result['semantics'] = ps.run_semantics(out, server)
        result['stale_retry'] = crv.run_stale_retry(out, server.socket)
        result['fork_matrix'] = run_fork_matrix_with_socket(out / 'fork', rounds, server.socket)
        result['exec_matrix'] = run_exec_matrix(out / 'exec', rounds, server.socket)
        result['exec_memfd_observation'] = run_exec_memfd_observation(out, server.socket)
        result['forced_memfd_failure'] = run_forced_memfd_failure(out, server.socket)
        result['missing_socket'] = ps.run_missing_socket(out)
        result['malformed_response'] = ps.run_malformed_response(out)
        result['crash_recovery'] = ps.run_crash_recovery(out)
        result['concurrent_independent'] = ps.run_concurrent_independent(
            out, rounds=concurrent_rounds, n=concurrent_writers)
        result['sigkill_reaper_matrix'] = run_reaper_matrix(out / 'reaper', rounds, gate_so)
    finally:
        server.stop()
        ps.PERSISTENT_SO = original_so
        ps.writer_env = original_writer_env
    if variant == 'refmap-profiled':
        stale_profile = crv.profile_check(out / 'stale-retry', [0, 11, 0])
        stale_profile.pop('verdict_timed')
        stale_closes = [r for r in crv.profile_rows(out / 'stale-retry') if r.get('event') == 'close']
        stale_profile['verdict_schedule_match'] = (
            len(stale_closes) == 3 and stale_closes[0].get('verdict_ns', 0) > 0 and
            stale_closes[1].get('verdict_ns', -1) == 0 and stale_closes[2].get('verdict_ns', 0) > 0)
        result['profile_checks'] = {
            'stale_retry': stale_profile,
            'missing_socket': crv.profile_check(out / 'missing-socket', [13]),
            'malformed_response': crv.profile_check(out / 'malformed-response', [13]),
            'crash_recovery': crv.profile_check(out / 'crash-recovery', [13, 0]),
            'concurrent': concurrent_profile_audit(result['concurrent_independent']['rows']),
        }
    result['metadata']['frozen_after'] = frozen_hashes()
    aggregate = [result['semantics']['all_checks'], result['stale_retry']['all_checks'],
                 result['fork_matrix']['all_checks'], result['exec_matrix']['all_checks'],
                 result['exec_memfd_observation']['all_checks'], result['forced_memfd_failure']['all_checks'],
                 result['missing_socket']['all_checks'], result['malformed_response']['all_checks'],
                 result['crash_recovery']['all_checks'], result['concurrent_independent']['all_checks'],
                 result['sigkill_reaper_matrix']['all_checks'],
                 not ref_sidecars(out),
                 all(v['unchanged'] for v in result['metadata']['frozen_after'].values())]
    if variant == 'refmap-profiled':
        for key, value in result['profile_checks'].items():
            if key == 'concurrent':
                aggregate.append(value['all_checks'])
            else:
                aggregate.append(all(value.values()))
    result['all_checks'] = all(aggregate)
    (out / 'validation.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    return result


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--variant', choices=('refmap', 'refmap-profiled'), required=True)
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--rounds', type=int, default=30)
    ap.add_argument('--concurrent-rounds', type=int, default=30)
    ap.add_argument('--concurrent-writers', type=int, default=8)
    args = ap.parse_args()
    if min(args.rounds, args.concurrent_rounds) < 1 or args.concurrent_writers < 2:
        ap.error('rounds>=1 and concurrent-writers>=2 required')
    result = run_validation(args.out, args.variant, args.rounds,
                            args.concurrent_rounds, args.concurrent_writers)
    print(json.dumps({'all_checks': result['all_checks'], 'variant': args.variant,
                      'semantics': result['semantics']['all_checks'],
                      'fork_cases': result['fork_matrix']['cases'],
                      'exec_cases': result['exec_matrix']['cases'],
                      'sigkill_reaper_rounds': result['sigkill_reaper_matrix']['rounds'],
                      'concurrent_writers': result['concurrent_independent']['writers'],
                      'memfd_observation': result['exec_memfd_observation']['checks'],
                      'frozen_unchanged': all(v['unchanged'] for v in result['metadata']['frozen_after'].values()),
                      'out': str(args.out.resolve())}, ensure_ascii=False, indent=2))
    if not result['all_checks']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
