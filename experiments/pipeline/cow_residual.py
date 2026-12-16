"""Direct open/close timing for the persistent COW write path.

Three arms (no-gate, frozen persistent, independently instrumented persistent)
run in randomized paired blocks. Profile rows are buffered by the C gate and
flushed at process exit. This is a mechanism experiment, never an agent result.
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
from pipeline.persistent_symbol import PERSISTENT_SO, SERVER, Server, digest

ROOT = Path(__file__).resolve().parents[1]
PROFILED_SO = ROOT / 'cfs' / 'symbol' / 'writegate_symbol_profiled.so'
ARMS = ('no-gate', 'persistent-admit', 'profiled-admit')


def reject_count(work: Path) -> int:
    directory = work / 'rejects'
    return len(list(directory.glob('*.json'))) if directory.exists() else 0


def load_profile(path: Path, expected_writes: int, writer_pid: int, target: Path) -> tuple[list[dict], dict]:
    rows = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()] if path.exists() else []
    opens = [r for r in rows if r.get('event') == 'open']
    closes = [r for r in rows if r.get('event') == 'close']
    checks = {
        'profile_exists': path.exists(),
        'event_count': len(rows) == expected_writes * 2,
        'open_count': len(opens) == expected_writes,
        'close_count': len(closes) == expected_writes,
        'pid_match': all(r.get('pid') == writer_pid for r in rows),
        'target_match': all(r.get('target') == str(target) for r in rows),
        'open_rc_zero': all(r.get('rc') == 0 and r.get('errno') == 0 for r in opens),
        'close_rc_zero': all(r.get('rc') == 0 and r.get('errno') == 0 for r in closes),
        'sequence_match': all(rows[i * 2].get('event') == 'open' and rows[i * 2 + 1].get('event') == 'close'
                              for i in range(expected_writes)) if len(rows) == expected_writes * 2 else False,
        'shadow_pair_match': all(rows[i * 2].get('shadow') == rows[i * 2 + 1].get('shadow') and
                                 rows[i * 2].get('shadow') for i in range(expected_writes)) if len(rows) == expected_writes * 2 else False,
        'prepare_complete': all(r.get('prepare_ns', 0) > 0 and r.get('base_copy_ns', 0) > 0 and
                                r.get('shadow_copy_ns', 0) > 0 for r in opens),
        'verdict_complete': all(r.get('verdict_ns', 0) > 0 for r in closes),
    }
    return rows, checks


def write_run(out: Path, size: int, block: int, arm: str, writes: int,
              socket_path: Path) -> dict:
    work = out / 'work' / f'write-n{size}-b{block:04d}-{arm}'
    work.mkdir(parents=True, exist_ok=True)
    (work / 'rejects').mkdir(exist_ok=True)
    target = work / 'contract.py'
    base = cost.make_source(size)
    target.write_text(base, encoding='utf-8')
    cost.acquire_lease(work, target)
    env = cost.clean_env() if arm == 'no-gate' else cost.production_env(work)
    profile_path = work / 'profile.jsonl'
    if arm.startswith('persistent'):
        env['LD_PRELOAD'] = str(PERSISTENT_SO)
        env['WG_SYMBOL_SOCKET'] = str(socket_path)
        env['WG_SYMBOL_SOCKET_TIMEOUT_MS'] = '10000'
    elif arm.startswith('profiled'):
        env['LD_PRELOAD'] = str(PROFILED_SO)
        env['WG_SYMBOL_SOCKET'] = str(socket_path)
        env['WG_SYMBOL_SOCKET_TIMEOUT_MS'] = '10000'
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
        'errnos_match': all(r['errno'] is None for r in payload['rows']),
        'final_matches_expected': final == expected_final,
        'reject_count_matches': reject_count(work) == 0,
        'attempt_count_matches': len(payload['rows']) == writes,
    }
    result = {'size': size, 'block': block, 'arm': arm, 'wall_ms': wall_ms,
              'writer_pid': proc.pid, 'target': str(target), 'rows': payload['rows'],
              'checks': checks, 'final_sha256': digest(target),
              'expected_final_sha256': hashlib.sha256(expected_final.encode()).hexdigest(),
              'reject_records': reject_count(work), 'stderr_tail': stderr[-1000:]}
    if arm.startswith('profiled'):
        events, profile_checks = load_profile(profile_path, writes, proc.pid, target)
        checks.update({f'profile_{k}': v for k, v in profile_checks.items()})
        result.update({'profile_path': str(profile_path), 'profile_sha256': digest(profile_path),
                       'profile_event_count': len(events)})
    result['all_checks'] = all(checks.values())
    return result


def metadata(args: argparse.Namespace, cpu: int | None, server: Server) -> dict:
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
            'server_sha256': digest(SERVER), 'symbol_diff_sha256': digest(cost.SYMBOL_DIFF),
            'driver_sha256': digest(Path(__file__).resolve()),
            'worker_sha256': digest(ROOT / 'pipeline' / 'ast_cost_worker.py'),
            'socket': str(server.socket), 'server_events': str(server.events),
            'server_pid': server.proc.pid if server.proc else None,
            'profile_clock': 'CLOCK_MONOTONIC_RAW; rows buffered in TLS and flushed at normal process exit',
            'evidence': 'real LD_PRELOAD/COW/persistent-socket/AST mechanism measurements; no LLM agents',
            'scope': 'direct open/close component timing with paired uninstrumented control; no agent CIR/Delta/Pi'}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', type=Path, default=ROOT / 'results' / 'cow_residual' / 'dev')
    ap.add_argument('--sizes', default='2,16,64,256')
    ap.add_argument('--blocks', type=int, default=2)
    ap.add_argument('--writes', type=int, default=5)
    ap.add_argument('--bootstrap', type=int, default=5000)
    ap.add_argument('--seed', type=int, default=cost.SEED)
    args = ap.parse_args()
    args.sizes = [int(x) for x in args.sizes.split(',') if x]
    if args.blocks < 1 or args.writes < 1 or any(n < 2 for n in args.sizes):
        ap.error('blocks/writes must be positive and sizes >=2')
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
    server = Server(out, 'residual')
    server.start()
    try:
        config = metadata(args, cpu, server)
        (out / 'run_config.json').write_text(json.dumps(config, ensure_ascii=False, indent=2) + '\n')
        print(json.dumps(config, ensure_ascii=False, indent=2), flush=True)
        start = time.perf_counter()
        with (out / 'write_runs.jsonl').open('w', encoding='utf-8') as write_file:
            for size in args.sizes:
                for block in range(args.blocks):
                    arms = list(ARMS)
                    rng.shuffle(arms)
                    for arm in arms:
                        row = write_run(out, size, block, arm, args.writes, server.socket)
                        row['order'] = arms
                        write_file.write(json.dumps(row, ensure_ascii=False) + '\n')
                        write_file.flush()
                    if block % 5 == 0:
                        print(f'writes size={size} block={block + 1}/{args.blocks}', flush=True)
        elapsed = time.perf_counter() - start
    finally:
        server.stop()
    (out / 'elapsed.json').write_text(json.dumps({'wall_seconds': elapsed}, indent=2) + '\n')
    from pipeline.analyze_cow_residual import analyze
    analyze(out, args.bootstrap, args.seed)
    print(json.dumps({'status': 'complete', 'wall_seconds': elapsed, 'out': str(out)}, indent=2), flush=True)


if __name__ == '__main__':
    main()
