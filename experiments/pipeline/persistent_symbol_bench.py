"""Paired fresh-vs-persistent real COW write benchmark.

The no-gate and frozen fresh arms reproduce ast_cost_breakdown's writer and
block structure. The persistent arm changes only the opt-in verdict transport
and server. This is a mechanism benchmark, never an LLM-agent outcome.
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
ARMS = ('no-gate', 'fresh-admit', 'persistent-admit', 'fresh-deny', 'persistent-deny')


def reject_count(work: Path) -> int:
    directory = work / 'rejects'
    return len(list(directory.glob('*.json'))) if directory.exists() else 0


def write_run(out: Path, size: int, block: int, arm: str, writes: int,
              socket_path: Path) -> dict:
    work = out / 'work' / f'write-n{size}-b{block:04d}-{arm}'
    work.mkdir(parents=True, exist_ok=True)
    (work / 'rejects').mkdir(exist_ok=True)
    target = work / 'contract.py'
    base = cost.make_source(size)
    target.write_text(base, encoding='utf-8')
    cost.acquire_lease(work, target)
    conflict = arm.endswith('deny')
    if arm == 'no-gate':
        env = cost.clean_env()
    else:
        env = cost.production_env(work)
        if arm.startswith('persistent'):
            env['LD_PRELOAD'] = str(PERSISTENT_SO)
            env['WG_SYMBOL_SOCKET'] = str(socket_path)
            env['WG_SYMBOL_SOCKET_TIMEOUT_MS'] = '10000'
    command = [shutil.which('python3') or sys.executable, '-m', 'pipeline.ast_cost_worker',
               '--target', str(target), '--size', str(size), '--iterations', str(writes),
               '--mode', 'conflict' if conflict else 'compatible']
    start = time.perf_counter_ns()
    proc = subprocess.Popen(command, cwd=ROOT, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)
    stdout, stderr = proc.communicate(timeout=300)
    wall_ms = (time.perf_counter_ns() - start) / 1e6
    if proc.returncode:
        raise RuntimeError(f'arm={arm} size={size} block={block} rc={proc.returncode}: {stderr[-3000:]}')
    payload = json.loads(stdout)
    final = target.read_text(encoding='utf-8')
    expected_final = base if conflict else cost.make_source(size, writes, False)
    expected_errno = 13 if conflict else None
    errnos = [r['errno'] for r in payload['rows']]
    checks = {
        'worker_rc_zero': proc.returncode == 0,
        'errnos_match': all(e == expected_errno for e in errnos),
        'final_matches_expected': final == expected_final,
        'reject_count_matches': reject_count(work) == (writes if conflict else 0),
        'attempt_count_matches': len(payload['rows']) == writes,
    }
    return {'size': size, 'block': block, 'arm': arm, 'wall_ms': wall_ms,
            'writer_pid': proc.pid, 'target': str(target), 'rows': payload['rows'],
            'checks': checks, 'all_checks': all(checks.values()),
            'final_sha256': digest(target),
            'expected_final_sha256': hashlib.sha256(expected_final.encode()).hexdigest(),
            'reject_records': reject_count(work), 'stderr_tail': stderr[-1000:]}


def metadata(args: argparse.Namespace, cpu: int | None, server: Server) -> dict:
    gcc = subprocess.run(['gcc', '--version'], capture_output=True, text=True)
    return {'seed': args.seed, 'sizes': args.sizes, 'blocks': args.blocks,
            'writes_per_arm_block': args.writes, 'arms': ARMS, 'bootstrap': args.bootstrap,
            'python': sys.version, 'python_path': shutil.which('python3'),
            'platform': platform.platform(), 'cpu_affinity': cpu,
            'gcc_version': gcc.stdout.splitlines()[0] if gcc.stdout else gcc.stderr,
            'fresh_so_sha256': digest(cost.SYMBOL_SO),
            'fresh_c_sha256': digest(cost.SYMBOL_DIR / 'writegate_symbol.c'),
            'persistent_so_sha256': digest(PERSISTENT_SO),
            'persistent_c_sha256': digest(PERSISTENT_SO.with_suffix('.c')),
            'server_sha256': digest(SERVER), 'symbol_diff_sha256': digest(cost.SYMBOL_DIFF),
            'driver_sha256': digest(Path(__file__).resolve()),
            'worker_sha256': digest(ROOT / 'pipeline' / 'ast_cost_worker.py'),
            'socket': str(server.socket), 'server_events': str(server.events),
            'server_pid': server.proc.pid if server.proc else None,
            'evidence': 'real LD_PRELOAD/COW/fresh-process/persistent-socket/AST mechanism measurements; no LLM agents',
            'scope': 'paired close latency; persistent audit logging included; no automatic server replay; no agent CIR/Delta/Pi'}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', type=Path, default=ROOT / 'results' / 'persistent_symbol' / 'benchmark_dev')
    ap.add_argument('--sizes', default='2,16,64,256')
    ap.add_argument('--blocks', type=int, default=40)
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
    server = Server(out, 'benchmark')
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
    from pipeline.analyze_persistent_symbol import analyze
    analyze(out, args.bootstrap, args.seed)
    print(json.dumps({'status': 'complete', 'wall_seconds': elapsed, 'out': str(out)}, indent=2), flush=True)


if __name__ == '__main__':
    main()
