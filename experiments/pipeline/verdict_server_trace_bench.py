"""Five-arm paired benchmark for persistent verdict server stage tracing.

The frozen and independently traced servers run on separate endpoints. Two C
 gates (frozen persistent and frozen C-profiler) cross the two server arms, with
no-gate as an absolute reference. Real mechanism measurements only.
"""
from __future__ import annotations

import argparse
import gc
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import shutil
import subprocess
import sys
import time

from pipeline import ast_cost_breakdown as cost
from pipeline import cow_residual as residual
from pipeline.persistent_symbol import PERSISTENT_SO, SERVER, Server, digest
from pipeline.refmap_registration import frozen_hashes
from pipeline.verdict_server_trace import TRACE_SERVER, TraceServer

ROOT = Path(__file__).resolve().parents[1]
PROFILED_SO = ROOT / 'cfs' / 'symbol' / 'writegate_symbol_profiled.so'
ARMS = ('no-gate', 'persistent-frozen', 'persistent-trace',
        'profiled-frozen', 'profiled-trace')
GATED_ARMS = ARMS[1:]
PROFILED_ARMS = ('profiled-frozen', 'profiled-trace')
TRACE_ARMS = ('persistent-trace', 'profiled-trace')


def reject_count(work: Path) -> int:
    directory = work / 'rejects'
    return len(list(directory.glob('*.json'))) if directory.exists() else 0


def write_run(out: Path, size: int, block: int, arm: str, writes: int,
              frozen_socket: Path, trace_socket: Path) -> dict:
    if arm not in ARMS:
        raise ValueError(f'unknown arm {arm}')
    work = out / 'work' / f'write-n{size}-b{block:04d}-{arm}'
    work.mkdir(parents=True, exist_ok=True)
    (work / 'rejects').mkdir(exist_ok=True)
    target = work / 'contract.py'
    target.write_text(cost.make_source(size), encoding='utf-8')
    cost.acquire_lease(work, target)
    profile_path = work / 'profile.jsonl'
    if arm == 'no-gate':
        env = cost.clean_env()
    else:
        env = cost.production_env(work)
        env['WG_SYMBOL_SOCKET'] = str(trace_socket if arm.endswith('trace') else frozen_socket)
        env['WG_SYMBOL_SOCKET_TIMEOUT_MS'] = '10000'
        if arm.startswith('persistent'):
            env['LD_PRELOAD'] = str(PERSISTENT_SO)
        else:
            env['LD_PRELOAD'] = str(PROFILED_SO)
            env['WG_PROFILE'] = str(profile_path)
    command = [shutil.which('python3') or sys.executable, '-m', 'pipeline.ast_cost_worker',
               '--target', str(target), '--size', str(size), '--iterations', str(writes),
               '--mode', 'compatible']
    start = time.perf_counter_ns()
    proc = subprocess.Popen(command, cwd=ROOT, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)
    stdout, stderr = proc.communicate(timeout=300)
    wall_ms = (time.perf_counter_ns() - start) / 1e6
    if proc.returncode:
        raise RuntimeError(f'arm={arm} size={size} block={block} rc={proc.returncode}: {stderr[-3000:]}')
    payload = json.loads(stdout)
    final = target.read_text(encoding='utf-8')
    expected_final = cost.make_source(size, writes, False)
    checks = {
        'worker_rc_zero': proc.returncode == 0,
        'errnos_match': all(row['errno'] is None for row in payload['rows']),
        'final_matches_expected': final == expected_final,
        'reject_count_matches': reject_count(work) == 0,
        'attempt_count_matches': len(payload['rows']) == writes,
        'no_shadow_leftovers': not any('.cfs-shadow-' in path.name for path in work.rglob('*')),
    }
    result = {'size': size, 'block': block, 'arm': arm, 'wall_ms': wall_ms,
              'writer_pid': proc.pid, 'target': str(target), 'rows': payload['rows'],
              'checks': checks, 'final_sha256': digest(target),
              'expected_final_sha256': hashlib.sha256(expected_final.encode()).hexdigest(),
              'reject_records': reject_count(work), 'stderr_tail': stderr[-1000:]}
    if arm in PROFILED_ARMS:
        events, profile_checks = residual.load_profile(profile_path, writes, proc.pid, target)
        checks.update({f'profile_{key}': value for key, value in profile_checks.items()})
        result.update({'profile_path': str(profile_path), 'profile_sha256': digest(profile_path),
                       'profile_event_count': len(events), 'profile_rows': events})
    result['all_checks'] = all(checks.values())
    return result


def metadata(args: argparse.Namespace, cpu: int | None,
             frozen: Server, traced: TraceServer) -> dict:
    gcc = subprocess.run(['gcc', '--version'], capture_output=True, text=True)
    return {'seed': args.seed, 'sizes': args.sizes, 'blocks': args.blocks,
            'writes_per_arm_block': args.writes, 'arms': ARMS, 'bootstrap': args.bootstrap,
            'python': sys.version, 'python_path': shutil.which('python3'),
            'platform': platform.platform(), 'cpu_affinity': cpu,
            'gcc_version': gcc.stdout.splitlines()[0] if gcc.stdout else gcc.stderr,
            'persistent_so_sha256': digest(PERSISTENT_SO),
            'persistent_c_sha256': digest(PERSISTENT_SO.with_suffix('.c')),
            'profiled_so_sha256': digest(PROFILED_SO),
            'profiled_c_sha256': digest(PROFILED_SO.with_suffix('.c')),
            'frozen_server_sha256': digest(SERVER), 'trace_server_sha256': digest(TRACE_SERVER),
            'symbol_diff_sha256': digest(cost.SYMBOL_DIFF),
            'driver_sha256': digest(Path(__file__).resolve()),
            'worker_sha256': digest(ROOT / 'pipeline' / 'ast_cost_worker.py'),
            'frozen_hashes_at_launch': frozen_hashes(),
            'frozen_socket': str(frozen.socket), 'trace_socket': str(traced.socket),
            'frozen_server_events': str(frozen.events), 'trace_server_events': str(traced.events),
            'trace_server_stages': str(traced.traces),
            'frozen_server_pid': frozen.proc.pid if frozen.proc else None,
            'trace_server_pid': traced.proc.pid if traced.proc else None,
            'profile_clock': 'C CLOCK_MONOTONIC_RAW; server time.perf_counter_ns; durations compared, never raw timestamps',
            'trace_storage': 'frozen-format request/verdict audit per request; in-memory stage traces flushed once at graceful shutdown',
            'evidence': 'real LD_PRELOAD/COW/persistent-socket/AST mechanism measurements; no LLM agents',
            'scope': 'paired end-to-end, direct C and direct server components; no agent CIR/Delta/Pi'}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', type=Path, default=ROOT / 'results' / 'verdict_server_trace' / 'benchmark_dev')
    ap.add_argument('--sizes', default='2,16,64,256')
    ap.add_argument('--blocks', type=int, default=2)
    ap.add_argument('--writes', type=int, default=5)
    ap.add_argument('--bootstrap', type=int, default=5000)
    ap.add_argument('--seed', type=int, default=cost.SEED)
    args = ap.parse_args()
    args.sizes = [int(value) for value in args.sizes.split(',') if value]
    if args.blocks < 1 or args.writes < 2 or any(size < 2 for size in args.sizes):
        ap.error('blocks positive, writes>=2 and sizes>=2 required')
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(args.seed)
    cpu = None
    try:
        cpu = min(os.sched_getaffinity(0))
        os.sched_setaffinity(0, {cpu})
    except (AttributeError, OSError) as exc:
        print(f'CPU affinity unavailable: {exc}', flush=True)
    gc.disable()
    frozen = Server(out, 'frozen')
    traced = TraceServer(out, 'trace')
    frozen.start()
    try:
        traced.start()
    except Exception:
        frozen.stop()
        raise
    try:
        config = metadata(args, cpu, frozen, traced)
        (out / 'run_config.json').write_text(json.dumps(config, ensure_ascii=False, indent=2) + '\n')
        print(json.dumps(config, ensure_ascii=False, indent=2), flush=True)
        start = time.perf_counter()
        with (out / 'write_runs.jsonl').open('w', encoding='utf-8') as write_file, \
                (out / 'profiles.jsonl').open('w', encoding='utf-8') as profile_file:
            for size in args.sizes:
                for block in range(args.blocks):
                    arms = list(ARMS)
                    rng.shuffle(arms)
                    for arm in arms:
                        row = write_run(out, size, block, arm, args.writes, frozen.socket, traced.socket)
                        row['order'] = arms
                        profile_rows = row.pop('profile_rows', [])
                        for event in profile_rows:
                            profile_file.write(json.dumps({'size': size, 'block': block, 'arm': arm, **event},
                                                          ensure_ascii=False) + '\n')
                        write_file.write(json.dumps(row, ensure_ascii=False) + '\n')
                        write_file.flush()
                        profile_file.flush()
                    if block % 5 == 0:
                        print(f'writes size={size} block={block + 1}/{args.blocks}', flush=True)
        elapsed = time.perf_counter() - start
    finally:
        traced.stop()
        frozen.stop()
    (out / 'elapsed.json').write_text(json.dumps({'wall_seconds': elapsed}, indent=2) + '\n')
    from pipeline.analyze_verdict_server_trace import analyze
    analyze(out, args.bootstrap, args.seed)
    print(json.dumps({'status': 'complete', 'wall_seconds': elapsed, 'out': str(out)}, indent=2), flush=True)


if __name__ == '__main__':
    main()
