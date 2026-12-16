"""Measure fresh-process and warm in-process costs of the production AST verdict.

This is a mechanism benchmark, not an LLM-agent experiment. The production COW
binary is not modified. Fresh subprocesses use the same LD_PRELOAD environment
as the real gate unless their arm is explicitly labelled ``clean``.
"""
from __future__ import annotations

import argparse
import ast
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

ROOT = Path(__file__).resolve().parents[1]
SYMBOL_DIR = ROOT / 'cfs' / 'symbol'
SYMBOL_SO = SYMBOL_DIR / 'writegate_symbol.so'
SYMBOL_DIFF = SYMBOL_DIR / 'symbol_diff.py'
sys.path.insert(0, str(SYMBOL_DIR))
import symbol_diff  # noqa: E402
import symbol_lease_table  # noqa: E402

SEED = 20261207
SIZES = (2, 16, 64, 256)


def sha256(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def make_source(n_functions: int, variant: int = 0, conflict: bool = False) -> str:
    """Deterministic Python source with an unchanged body or an api signature change."""
    if n_functions < 2:
        raise ValueError('n_functions must include api and at least one helper')
    args = 'a, b, c' if conflict else 'a, b'
    lines = [f'def api({args}):', f'    # variant {variant}', '    return a + b', '']
    for i in range(n_functions - 1):
        lines += [f'def helper_{i:04d}(a, b):',
                  f'    value_{i:04d} = a * {i + 1} + b',
                  f'    return value_{i:04d}', '']
    return '\n'.join(lines)


def contracts_from_tree(tree: ast.AST) -> dict[str, str]:
    """Exact tree-half of symbol_diff.contracts, exposed for phase timing."""
    out: dict[str, str] = {}
    for node in tree.body:  # type: ignore[attr-defined]
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out[node.name] = ast.dump(node.args, include_attributes=False) + '|returns=' + (
                ast.dump(node.returns, include_attributes=False) if node.returns else 'None')
        elif isinstance(node, ast.ClassDef):
            bases = ','.join(ast.dump(b, include_attributes=False) for b in node.bases)
            methods = {
                m.name: ast.dump(m.args, include_attributes=False) + '|returns=' + (
                    ast.dump(m.returns, include_attributes=False) if m.returns else 'None')
                for m in node.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))
            }
            out[node.name] = f'class({bases})|methods={methods}'
    return out


def split_verdict(old_path: Path, new_path: Path, symbol_arg: str = 'api') -> dict:
    """Warm equivalent of symbol_diff with read/parse/extract/compare phases."""
    phases: dict[str, float] = {}

    def mark(name: str, start: int) -> int:
        now = time.perf_counter_ns()
        phases[name] = (now - start) / 1e6
        return now

    total_start = time.perf_counter_ns()
    t = total_start
    old_src = symbol_diff.read(str(old_path))
    t = mark('read_old_ms', t)
    new_src = symbol_diff.read(str(new_path))
    t = mark('read_new_ms', t)
    old_tree = ast.parse(old_src or '\n')
    t = mark('parse_old_ms', t)
    new_tree = ast.parse(new_src or '\n')
    t = mark('parse_new_ms', t)
    old = contracts_from_tree(old_tree)
    t = mark('extract_old_ms', t)
    new = contracts_from_tree(new_tree)
    t = mark('extract_new_ms', t)
    leased = {s for s in symbol_arg.split(',') if s and s != '*'}
    changed = sorted(name for name in set(old) | set(new) if old.get(name) != new.get(name))
    conflicts = sorted(leased & set(changed))
    result = {'decision': 'deny' if conflicts else 'admit', 'changed_symbols': changed,
              'conflicts': conflicts, 'leased_symbols': sorted(leased)}
    json.dumps(result, ensure_ascii=False)
    mark('compare_json_ms', t)
    phases['total_ms'] = (time.perf_counter_ns() - total_start) / 1e6
    return {'result': result, 'phases_ms': phases}


def clean_env() -> dict[str, str]:
    env = dict(os.environ)
    for key in list(env):
        if key == 'LD_PRELOAD' or key.startswith('WG_'):
            env.pop(key, None)
    env['PYTHONHASHSEED'] = '0'
    return env


def production_env(work: Path) -> dict[str, str]:
    env = clean_env()
    env.update(WG_AGENT='B', WG_LEASES=str(work / 'leases.tsv'),
               WG_REJECT_DIR=str(work / 'rejects'), WG_LOG=str(work / 'audit.log'),
               WG_SYMBOL_DIFF=str(SYMBOL_DIFF), LD_PRELOAD=str(SYMBOL_SO))
    return env


def run_process(label: str, argv: list[str], env: dict[str, str], expected_rc: int = 0) -> dict:
    start = time.perf_counter_ns()
    proc = subprocess.run(argv, capture_output=True, text=True, env=env, timeout=60)
    elapsed = (time.perf_counter_ns() - start) / 1e6
    row = {'label': label, 'ms': elapsed, 'returncode': proc.returncode,
           'stdout': proc.stdout, 'stderr_tail': proc.stderr[-1000:]}
    if proc.returncode != expected_rc:
        raise RuntimeError(f'{label} rc={proc.returncode}, expected={expected_rc}: {proc.stderr[-2000:]}')
    return row


def acquire_lease(work: Path, target: Path) -> None:
    symbol_lease_table.LEASE_FILE = str(work / 'leases.tsv')
    symbol_lease_table.LOCK_FILE = str(work / 'leases.tsv.lock')
    symbol_lease_table.acquire(str(target), 'A', 600, 'api')


def reject_count(work: Path) -> int:
    directory = work / 'rejects'
    return len(list(directory.glob('*.json'))) if directory.exists() else 0


def fresh_block(out: Path, size: int, block: int, rng: random.Random) -> dict:
    work = out / 'work' / f'fresh-n{size}-b{block:04d}'
    work.mkdir(parents=True, exist_ok=True)
    (work / 'rejects').mkdir(exist_ok=True)
    target = work / 'contract.py'
    admit = work / 'candidate_admit.py'
    deny = work / 'candidate_deny.py'
    target.write_text(make_source(size), encoding='utf-8')
    admit.write_text(make_source(size, block + 1, False), encoding='utf-8')
    deny.write_text(make_source(size, block + 1, True), encoding='utf-8')
    acquire_lease(work, target)
    clean = clean_env()
    loaded = production_env(work)
    python = shutil.which('python3') or sys.executable
    commands = {
        'clean_empty': ([python, '-c', 'pass'], clean, 0),
        'preloaded_empty': ([python, '-c', 'pass'], loaded, 0),
        'preloaded_import_ast': ([python, '-c', 'import ast'], loaded, 0),
        'clean_admit': ([python, str(SYMBOL_DIFF), str(target), str(admit), 'api'], clean, 0),
        'preloaded_admit': ([python, str(SYMBOL_DIFF), str(target), str(admit), 'api'], loaded, 0),
        'preloaded_deny': ([python, str(SYMBOL_DIFF), str(target), str(deny), 'api'], loaded, 13),
    }
    names = list(commands) + ['warm_admit', 'warm_deny']
    rng.shuffle(names)
    row: dict = {'size': size, 'block': block, 'order': names,
                 'source_bytes': len(target.read_bytes()),
                 'candidate_bytes': len(admit.read_bytes())}
    for name in names:
        if name in commands:
            argv, env, expected = commands[name]
            measured = run_process(name, argv, env, expected)
            row[name + '_ms'] = measured['ms']
            row[name + '_stderr_tail'] = measured['stderr_tail']
            if name.endswith('admit') or name.endswith('deny'):
                verdict = json.loads(measured['stdout'])
                row[name + '_verdict'] = verdict
        else:
            candidate = admit if name == 'warm_admit' else deny
            warm = split_verdict(target, candidate)
            row[name] = warm
    for kind in ('admit', 'deny'):
        fresh = row[f'preloaded_{kind}_verdict']
        warm = row[f'warm_{kind}']['result']
        row[f'{kind}_decision_match'] = all(fresh.get(k) == warm.get(k) for k in
                                            ('decision', 'changed_symbols', 'conflicts', 'leased_symbols'))
    return row


def write_run(out: Path, size: int, block: int, arm: str) -> dict:
    work = out / 'work' / f'write-n{size}-b{block:04d}-{arm}'
    work.mkdir(parents=True, exist_ok=True)
    (work / 'rejects').mkdir(exist_ok=True)
    target = work / 'contract.py'
    base = make_source(size)
    target.write_text(base, encoding='utf-8')
    acquire_lease(work, target)
    conflict = arm == 'symbol-deny'
    env = production_env(work) if arm != 'no-gate' else clean_env()
    command = [shutil.which('python3') or sys.executable, '-m', 'pipeline.ast_cost_worker',
               '--target', str(target), '--size', str(size), '--iterations', str(WRITES),
               '--mode', 'conflict' if conflict else 'compatible']
    start = time.perf_counter_ns()
    proc = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
    wall_ms = (time.perf_counter_ns() - start) / 1e6
    if proc.returncode:
        raise RuntimeError(f'write arm={arm} size={size} block={block} rc={proc.returncode}: {proc.stderr[-3000:]}')
    payload = json.loads(proc.stdout)
    final = target.read_text(encoding='utf-8')
    expected_final = base if conflict else make_source(size, WRITES, False)
    expected_errno = 13 if conflict else None
    errnos = [r['errno'] for r in payload['rows']]
    checks = {
        'worker_rc_zero': proc.returncode == 0,
        'errnos_match': all(e == expected_errno for e in errnos),
        'final_matches_expected': final == expected_final,
        'reject_count_matches': reject_count(work) == (WRITES if conflict else 0),
    }
    return {'size': size, 'block': block, 'arm': arm, 'wall_ms': wall_ms,
            'rows': payload['rows'], 'checks': checks, 'all_checks': all(checks.values()),
            'final_sha256': sha256(target), 'expected_final_sha256': hashlib.sha256(expected_final.encode()).hexdigest(),
            'reject_records': reject_count(work), 'stderr_tail': proc.stderr[-1000:]}


def metadata(args: argparse.Namespace, cpu: int | None) -> dict:
    gcc = subprocess.run(['gcc', '--version'], capture_output=True, text=True)
    return {'seed': args.seed, 'sizes': args.sizes, 'blocks': args.blocks, 'writes_per_arm_block': args.writes,
            'bootstrap': args.bootstrap, 'python': sys.version, 'python_path': shutil.which('python3'),
            'platform': platform.platform(), 'cpu_affinity': cpu,
            'gcc_version': gcc.stdout.splitlines()[0] if gcc.stdout else gcc.stderr,
            'symbol_so_sha256': sha256(SYMBOL_SO), 'symbol_c_sha256': sha256(SYMBOL_DIR / 'writegate_symbol.c'),
            'symbol_diff_sha256': sha256(SYMBOL_DIFF), 'driver_sha256': sha256(__file__),
            'worker_sha256': sha256(ROOT / 'pipeline' / 'ast_cost_worker.py'),
            'evidence': 'real fork/exec/LD_PRELOAD/COW/AST mechanism measurements; no LLM agents',
            'scope': 'fresh subprocess wall includes spawn/wait/interpreter/imports/preload; warm split excludes process lifecycle; no persistent parser is implemented'}


WRITES = 5


def main() -> None:
    global WRITES
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=str(ROOT / 'results' / 'ast_cost'))
    ap.add_argument('--sizes', default=','.join(map(str, SIZES)))
    ap.add_argument('--blocks', type=int, default=40)
    ap.add_argument('--writes', type=int, default=5)
    ap.add_argument('--bootstrap', type=int, default=5000)
    ap.add_argument('--seed', type=int, default=SEED)
    args = ap.parse_args()
    args.sizes = [int(x) for x in args.sizes.split(',') if x]
    if args.blocks < 1 or args.writes < 1 or any(n < 2 for n in args.sizes):
        ap.error('blocks/writes must be positive and sizes must be >=2')
    WRITES = args.writes
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(args.seed)
    cpu = None
    try:
        cpu = min(os.sched_getaffinity(0))
        os.sched_setaffinity(0, {cpu})
    except (AttributeError, OSError) as exc:
        print(f'CPU affinity unavailable: {exc}', flush=True)
    gc.disable()
    config = metadata(args, cpu)
    (out / 'run_config.json').write_text(json.dumps(config, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(config, ensure_ascii=False, indent=2), flush=True)
    start = time.perf_counter()
    with (out / 'fresh.jsonl').open('w', encoding='utf-8') as fresh_file:
        for size in args.sizes:
            for block in range(args.blocks):
                row = fresh_block(out, size, block, rng)
                fresh_file.write(json.dumps(row, ensure_ascii=False) + '\n')
                fresh_file.flush()
                if block % 10 == 0:
                    print(f'fresh size={size} block={block + 1}/{args.blocks}', flush=True)
    with (out / 'write_runs.jsonl').open('w', encoding='utf-8') as write_file:
        for size in args.sizes:
            for block in range(args.blocks):
                arms = ['no-gate', 'symbol-admit', 'symbol-deny']
                rng.shuffle(arms)
                for arm in arms:
                    row = write_run(out, size, block, arm)
                    row['order'] = arms
                    write_file.write(json.dumps(row, ensure_ascii=False) + '\n')
                    write_file.flush()
                if block % 5 == 0:
                    print(f'writes size={size} block={block + 1}/{args.blocks}', flush=True)
    elapsed = time.perf_counter() - start
    (out / 'elapsed.json').write_text(json.dumps({'wall_seconds': elapsed}, indent=2) + '\n')
    from .analyze_ast_cost import analyze
    analyze(out, args.bootstrap, args.seed)
    print(json.dumps({'status': 'complete', 'wall_seconds': elapsed, 'out': str(out)}, indent=2), flush=True)


if __name__ == '__main__':
    main()
