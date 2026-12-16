"""Paired no-gate / frozen one-shot / WGR2 audit+lite real-COW benchmark.

Mechanism timings only. Five sequential writes in each writer process expose
connection amortization; randomized blocks and final-text/hash audits are fixed.
The lite ablation removes only connection-open/close log writes, while retaining
per-request events, connection ids and all AST/COW behavior.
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
from pipeline.connection_reuse import REUSE_SERVER, REUSE_SO, ReuseServer, digest
from pipeline.persistent_symbol import PERSISTENT_SO, SERVER, Server

ROOT = Path(__file__).resolve().parents[1]
ARMS = ('no-gate', 'persistent-admit', 'reuse-audit-admit', 'reuse-lite-admit')


def reject_count(work: Path) -> int:
    directory = work / 'rejects'
    return len(list(directory.glob('*.json'))) if directory.exists() else 0


def write_run(out: Path, size: int, block: int, arm: str, writes: int,
              sockets: dict[str, Path]) -> dict:
    work = out / 'work' / f'write-n{size}-b{block:04d}-{arm}'
    work.mkdir(parents=True, exist_ok=True)
    (work / 'rejects').mkdir(exist_ok=True)
    target = work / 'contract.py'
    base = cost.make_source(size)
    target.write_text(base, encoding='utf-8')
    cost.acquire_lease(work, target)
    if arm == 'no-gate':
        env = cost.clean_env()
    else:
        env = cost.production_env(work)
        env['WG_SYMBOL_SOCKET_TIMEOUT_MS'] = '10000'
        if arm == 'persistent-admit':
            env['LD_PRELOAD'] = str(PERSISTENT_SO)
            env['WG_SYMBOL_SOCKET'] = str(sockets['persistent'])
        else:
            env['LD_PRELOAD'] = str(REUSE_SO)
            env['WG_SYMBOL_SOCKET'] = str(sockets[arm.removesuffix('-admit')])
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
    checks = {'worker_rc_zero': proc.returncode == 0,
              'errnos_match': all(r['errno'] is None for r in payload['rows']),
              'final_matches_expected': final == expected_final,
              'reject_count_matches': reject_count(work) == 0,
              'attempt_count_matches': len(payload['rows']) == writes}
    return {'size': size, 'block': block, 'arm': arm, 'wall_ms': wall_ms,
            'writer_pid': proc.pid, 'target': str(target), 'rows': payload['rows'],
            'checks': checks, 'all_checks': all(checks.values()),
            'final_sha256': digest(target),
            'expected_final_sha256': hashlib.sha256(expected_final.encode()).hexdigest(),
            'reject_records': reject_count(work), 'stderr_tail': stderr[-1000:]}


def metadata(args: argparse.Namespace, cpu: int | None, servers: dict[str, Server]) -> dict:
    gcc = subprocess.run(['gcc', '--version'], capture_output=True, text=True)
    persistent, audit, lite = servers['persistent'], servers['reuse-audit'], servers['reuse-lite']
    return {'seed': args.seed, 'sizes': args.sizes, 'blocks': args.blocks,
            'writes_per_arm_block': args.writes, 'arms': ARMS, 'bootstrap': args.bootstrap,
            'python': sys.version, 'python_path': shutil.which('python3'),
            'platform': platform.platform(), 'cpu_affinity': cpu,
            'gcc_version': gcc.stdout.splitlines()[0] if gcc.stdout else gcc.stderr,
            'frozen_fresh_so_sha256': digest(cost.SYMBOL_SO),
            'persistent_so_sha256': digest(PERSISTENT_SO),
            'persistent_c_sha256': digest(PERSISTENT_SO.with_suffix('.c')),
            'persistent_server_sha256': digest(SERVER),
            'reuse_so_sha256': digest(REUSE_SO), 'reuse_c_sha256': digest(REUSE_SO.with_suffix('.c')),
            'reuse_server_sha256': digest(REUSE_SERVER),
            'symbol_diff_sha256': digest(cost.SYMBOL_DIFF),
            'driver_sha256': digest(Path(__file__).resolve()),
            'worker_sha256': digest(ROOT / 'pipeline' / 'ast_cost_worker.py'),
            'sockets': {k: str(v.socket) for k, v in servers.items()},
            'event_files': {k: str(v.events) for k, v in servers.items()},
            'server_pids': {k: v.proc.pid if v.proc else None for k, v in servers.items()},
            'protocols': {'persistent': 'one request per connection; frozen v1',
                          'reuse-audit': 'WGR2; cached connection plus open/close audit',
                          'reuse-lite': 'WGR2; cached connection; per-request connection_id retained; open/close audit ablated'},
            'evidence': 'real LD_PRELOAD/COW/socket/AST mechanism measurements; no LLM agents',
            'scope': 'paired net reuse and connection-audit ablation; no same-request replay; no agent CIR/Delta/Pi'}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', type=Path, default=ROOT / 'results' / 'connection_reuse' / 'benchmark_dev')
    ap.add_argument('--sizes', default='2,16,64,256')
    ap.add_argument('--blocks', type=int, default=40)
    ap.add_argument('--writes', type=int, default=5)
    ap.add_argument('--bootstrap', type=int, default=5000)
    ap.add_argument('--seed', type=int, default=cost.SEED)
    args = ap.parse_args()
    args.sizes = [int(x) for x in args.sizes.split(',') if x]
    if args.blocks < 1 or args.writes < 2 or any(n < 2 for n in args.sizes):
        ap.error('blocks positive, writes>=2, sizes>=2 required')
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
    servers = {'persistent': Server(out, 'persistent'),
               'reuse-audit': ReuseServer(out, 'reuse-audit', connection_events=True),
               'reuse-lite': ReuseServer(out, 'reuse-lite', connection_events=False)}
    for server in servers.values():
        server.start()
    try:
        config = metadata(args, cpu, servers)
        (out / 'run_config.json').write_text(json.dumps(config, ensure_ascii=False, indent=2) + '\n')
        print(json.dumps(config, ensure_ascii=False, indent=2), flush=True)
        start = time.perf_counter()
        sockets = {k: v.socket for k, v in servers.items()}
        with (out / 'write_runs.jsonl').open('w', encoding='utf-8') as write_file:
            for size in args.sizes:
                for block in range(args.blocks):
                    arms = list(ARMS)
                    rng.shuffle(arms)
                    for arm in arms:
                        row = write_run(out, size, block, arm, args.writes, sockets)
                        row['order'] = arms
                        write_file.write(json.dumps(row, ensure_ascii=False) + '\n')
                        write_file.flush()
                    if block % 5 == 0:
                        print(f'writes size={size} block={block + 1}/{args.blocks}', flush=True)
        elapsed = time.perf_counter() - start
    finally:
        for server in servers.values():
            server.stop()
    (out / 'elapsed.json').write_text(json.dumps({'wall_seconds': elapsed}, indent=2) + '\n')
    from pipeline.analyze_connection_reuse import analyze
    analyze(out, args.bootstrap, args.seed)
    print(json.dumps({'status': 'complete', 'wall_seconds': elapsed, 'out': str(out)}, indent=2), flush=True)


if __name__ == '__main__':
    main()
