"""Concurrent acquire, fencing, TTL and crash-recovery lease-store experiment.

The formal arm uses real Linux processes and the real symbol LD_PRELOAD gate.
The frozen legacy arm is an ablation only. No LLM agent is executed.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import random
import shutil
import signal
import subprocess
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEFAULT_STORE = ROOT / 'cfs' / 'symbol' / 'symbol_lease_table.py'
LEGACY_STORE = ROOT / 'tests' / 'fixtures' / 'legacy_symbol_lease_table.py'
SYMBOL_SO = ROOT / 'cfs' / 'symbol' / 'writegate_symbol.so'
SYMBOL_DIFF = ROOT / 'cfs' / 'symbol' / 'symbol_diff.py'
SEED = 20261208


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def load_store(path: Path):
    name = f'lease_store_{hashlib.sha256(str(path).encode()).hexdigest()[:16]}_{os.getpid()}'
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f'cannot load lease store: {path}')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def bind_store(module, leases: Path) -> None:
    module.LEASE_FILE = str(leases)
    module.LOCK_FILE = str(leases) + '.lock'


def rows_for(module, path: str, owner: str | None = None) -> list[dict]:
    return [r for r in module._read()
            if r['path'] == path and (owner is None or r['owner'] == owner)]


def check(checks: list[dict], name: str, passed: bool, actual, expected) -> None:
    checks.append({'id': name, 'passed': bool(passed), 'actual': actual, 'expected': expected})


def write_worker(args: argparse.Namespace) -> int:
    result_path = Path(args.result)
    try:
        store = load_store(Path(args.store))
        bind_store(store, Path(args.leases))
        Path(args.ready).write_text('ready\n', encoding='utf-8')
        start = Path(args.start)
        deadline = time.monotonic() + 60
        while not start.exists():
            if time.monotonic() > deadline:
                raise TimeoutError('common start gate timed out')
            time.sleep(0.001)
        token = store.acquire(args.path, args.owner, ttl=60, symbols='api')
        payload = {'worker': args.index, 'status': 'completed', 'token': token,
                   'pid': os.getpid(), 'token_length': len(token)}
        result_path.write_text(json.dumps(payload), encoding='utf-8')
        return 0
    except BaseException as exc:
        payload = {'worker': args.index, 'status': 'error', 'pid': os.getpid(),
                   'error_type': type(exc).__name__, 'error': str(exc),
                   'traceback': traceback.format_exc()}
        result_path.write_text(json.dumps(payload), encoding='utf-8')
        return 2


def concurrency(out: Path, store_path: Path, blocks: int, workers: int, seed: int,
                formal: bool, scratch: Path | None = None) -> tuple[dict, list[dict]]:
    checks: list[dict] = []
    block_rows = []
    all_tokens: list[str] = []
    data_out = scratch.resolve() if scratch else out
    if scratch and data_out.exists() and any(data_out.iterdir()):
        raise FileExistsError(f'refusing to reuse non-empty concurrency scratch: {data_out}')
    data_out.mkdir(parents=True, exist_ok=True)
    raw_path = out / 'concurrent-runs.jsonl'
    with raw_path.open('w', encoding='utf-8') as raw:
        for block in range(blocks):
            work = data_out / 'concurrent' / f'b{block:02d}'
            work.mkdir(parents=True, exist_ok=False)
            leases = work / 'leases.tsv'
            target = work / 'contract.py'
            target.write_text('base\n', encoding='utf-8')
            start = work / 'START'
            order = list(range(workers))
            random.Random(seed + block).shuffle(order)
            processes = {}
            for index in order:
                ready = work / f'worker-{index:02d}.ready'
                result = work / f'worker-{index:02d}.json'
                cmd = [sys.executable, str(Path(__file__).resolve()), 'worker',
                       '--store', str(store_path), '--leases', str(leases),
                       '--path', str(target), '--owner', 'A', '--index', str(index),
                       '--ready', str(ready), '--start', str(start), '--result', str(result)]
                processes[index] = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE,
                                                    stderr=subprocess.PIPE, text=True)
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                ready_count = sum((work / f'worker-{i:02d}.ready').exists() for i in range(workers))
                if ready_count == workers or all(p.poll() is not None for p in processes.values()):
                    break
                time.sleep(0.01)
            start.write_text('go\n', encoding='utf-8')
            worker_rows = []
            for index in range(workers):
                p = processes[index]
                try:
                    stdout, stderr = p.communicate(timeout=120)
                except subprocess.TimeoutExpired:
                    p.kill()
                    stdout, stderr = p.communicate()
                (work / f'worker-{index:02d}.stdout').write_text(stdout, encoding='utf-8')
                (work / f'worker-{index:02d}.stderr').write_text(stderr, encoding='utf-8')
                result_path = work / f'worker-{index:02d}.json'
                if result_path.exists():
                    result = json.loads(result_path.read_text(encoding='utf-8'))
                else:
                    result = {'worker': index, 'status': 'missing_result',
                              'error_type': 'MissingResult', 'error': 'worker produced no result'}
                result['returncode'] = p.returncode
                worker_rows.append(result)
                raw.write(json.dumps({'block': block, **result}, ensure_ascii=False) + '\n')
                raw.flush()
            store = load_store(store_path)
            bind_store(store, leases)
            parse_error = None
            try:
                final_rows = rows_for(store, str(target), 'A')
            except BaseException as exc:
                final_rows = []
                parse_error = f'{type(exc).__name__}: {exc}'
            tokens = [r['token'] for r in worker_rows if r.get('status') == 'completed' and r.get('token')]
            all_tokens.extend(tokens)
            errors = [r for r in worker_rows if r.get('status') != 'completed' or r['returncode'] != 0]
            summary = {
                'block': block, 'worker_processes': workers,
                'completed': len(tokens), 'errors': len(errors),
                'error_types': sorted({r.get('error_type', 'unknown') for r in errors}),
                'unique_returned_tokens': len(set(tokens)),
                'final_rows': len(final_rows),
                'final_token': final_rows[0]['token'] if len(final_rows) == 1 else None,
                'final_token_was_returned': len(final_rows) == 1 and final_rows[0]['token'] in tokens,
                'parse_error': parse_error,
                'lease_sha256': sha256(leases) if leases.exists() else None,
                'shared_fixed_tmp_exists': Path(str(leases) + '.tmp').exists(),
                'unique_tmp_leftovers': len(list(work.glob('leases.tsv.tmp-*'))),
            }
            archive_hash_match = True
            if scratch:
                final_work = out / 'concurrent' / f'b{block:02d}'
                final_work.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(work, final_work)
                archived_leases = final_work / 'leases.tsv'
                archive_hash_match = (archived_leases.exists() and
                                      sha256(archived_leases) == summary['lease_sha256'])
                summary['scratch_work'] = str(work)
                summary['archived_work'] = str(final_work)
                summary['archive_hash_match'] = archive_hash_match
            block_rows.append(summary)
            if formal:
                prefix = f'concurrent.b{block:02d}'
                check(checks, prefix + '.all_workers_completed', not errors,
                      {'errors': len(errors), 'types': summary['error_types']}, 0)
                check(checks, prefix + '.returned_tokens_unique', len(set(tokens)) == workers,
                      len(set(tokens)), workers)
                check(checks, prefix + '.single_current_row', len(final_rows) == 1,
                      len(final_rows), 1)
                check(checks, prefix + '.final_token_was_returned', summary['final_token_was_returned'],
                      summary['final_token_was_returned'], True)
                check(checks, prefix + '.table_parseable', parse_error is None,
                      parse_error, None)
                check(checks, prefix + '.no_shared_tmp_race_artifact', not summary['shared_fixed_tmp_exists'],
                      summary['shared_fixed_tmp_exists'], False)
                check(checks, prefix + '.archive_hash_match', archive_hash_match,
                      archive_hash_match, True)
    result = {'blocks': block_rows, 'worker_processes': sum(b['worker_processes'] for b in block_rows),
              'completed': sum(b['completed'] for b in block_rows),
              'errors': sum(b['errors'] for b in block_rows),
              'unique_returned_tokens': len(set(all_tokens)),
              'returned_tokens': len(all_tokens),
              'raw_runs': str(raw_path),
              'scratch': str(data_out) if scratch else None}
    if formal:
        check(checks, 'concurrent.global_token_uniqueness', len(set(all_tokens)) == len(all_tokens),
              {'unique': len(set(all_tokens)), 'returned': len(all_tokens)}, 'all distinct')
        check(checks, 'concurrent.zero_worker_errors', result['errors'] == 0,
              result['errors'], 0)
    return result, checks


def fencing(out: Path, store_path: Path, formal: bool) -> tuple[dict, list[dict]]:
    checks: list[dict] = []
    work = out / 'fencing'
    work.mkdir(parents=True, exist_ok=False)
    leases = work / 'leases.tsv'
    target = work / 'contract.py'
    store = load_store(store_path)
    bind_store(store, leases)
    first = store.acquire(str(target), 'A', ttl=60, symbols='api')
    if not formal:
        second = store.acquire(str(target), 'A', ttl=60, symbols='api')
        before = rows_for(store, str(target), 'A')
        try:
            store.release(str(target), 'A', token=first)
            release_api = 'unexpected_token_parameter_support'
        except TypeError:
            store.release(str(target), 'A')
            release_api = 'owner_only_no_fencing'
        after = rows_for(store, str(target), 'A')
        return {'schema': 'legacy-fencing-ablation-v1', 'first_token': first,
                'second_token': second, 'rows_before_release': len(before),
                'release_api': release_api, 'rows_after_stale_owner_release': len(after),
                'stale_release_deletes_current': len(before) == 1 and not after}, checks
    renewed = store.acquire(str(target), 'A', ttl=60, symbols='api', expected_token=first)
    check(checks, 'fencing.renew_rotates_token', renewed != first,
          {'first': first, 'renewed': renewed}, 'distinct')
    current = rows_for(store, str(target), 'A')
    check(checks, 'fencing.renew_single_row', len(current) == 1, len(current), 1)
    check(checks, 'fencing.current_token_is_renewed', len(current) == 1 and current[0]['token'] == renewed,
          current[0]['token'] if current else None, renewed)
    stale_renew_error = None
    try:
        store.acquire(str(target), 'A', ttl=60, symbols='api', expected_token=first)
    except BaseException as exc:
        stale_renew_error = type(exc).__name__
    check(checks, 'fencing.stale_renew_rejected', stale_renew_error == 'LeaseFencingError',
          stale_renew_error, 'LeaseFencingError')
    current_after_stale_renew = rows_for(store, str(target), 'A')
    check(checks, 'fencing.stale_renew_preserves_current',
          len(current_after_stale_renew) == 1 and current_after_stale_renew[0]['token'] == renewed,
          current_after_stale_renew, 'one row with renewed token')
    stale_release = store.release(str(target), 'A', token=first)
    check(checks, 'fencing.stale_release_rejected', stale_release is False, stale_release, False)
    current_after_stale_release = rows_for(store, str(target), 'A')
    check(checks, 'fencing.stale_release_preserves_current',
          len(current_after_stale_release) == 1 and current_after_stale_release[0]['token'] == renewed,
          current_after_stale_release, 'one row with renewed token')
    nonowner_release = store.release(str(target), 'B', token='invalid-nonowner-token')
    check(checks, 'fencing.nonowner_release_rejected', nonowner_release is False,
          nonowner_release, False)
    missing_token_error = None
    try:
        store.release(str(target), 'A')
    except BaseException as exc:
        missing_token_error = type(exc).__name__
    check(checks, 'fencing.missing_token_rejected', missing_token_error == 'LeaseFencingError',
          missing_token_error, 'LeaseFencingError')
    current_release = store.release(str(target), 'A', token=renewed)
    check(checks, 'fencing.current_release_succeeds', current_release is True, current_release, True)
    check(checks, 'fencing.current_release_removes_row', not rows_for(store, str(target), 'A'),
          rows_for(store, str(target), 'A'), [])
    check(checks, 'fencing.no_fixed_tmp', not Path(str(leases) + '.tmp').exists(),
          Path(str(leases) + '.tmp').exists(), False)
    return {'first_token': first, 'renewed_token': renewed,
            'stale_renew_error': stale_renew_error, 'stale_release': stale_release,
            'nonowner_release': nonowner_release, 'missing_token_error': missing_token_error,
            'current_release': current_release}, checks


def write_with_real_gate(work: Path, target: Path, content: str) -> subprocess.CompletedProcess:
    from pipeline.write_paths import CONFLICT
    env = dict(os.environ, WG_AGENT='B', WG_LEASES=str(work / 'leases.tsv'),
               WG_REJECT_DIR=str(work / 'rejects'), WG_LOG=str(work / 'audit.log'),
               WG_SYMBOL_DIFF=str(SYMBOL_DIFF), LD_PRELOAD=str(SYMBOL_SO))
    code = f"with open({str(target)!r}, 'w', encoding='utf-8') as f:\n    f.write({content!r})"
    return subprocess.run([sys.executable, '-c', code], cwd=work, env=env,
                          capture_output=True, text=True, timeout=30)


def ttl_and_gate(out: Path, store_path: Path) -> tuple[dict, list[dict]]:
    from pipeline.granularity import BASE
    from pipeline.write_paths import CONFLICT
    checks: list[dict] = []
    work = out / 'ttl'
    (work / 'rejects').mkdir(parents=True, exist_ok=False)
    leases = work / 'leases.tsv'
    store = load_store(store_path)
    bind_store(store, leases)
    target = work / 'boundary.py'
    boundary_token = store.acquire(str(target), 'B-holder', ttl=30, symbols='api')
    boundary_row = rows_for(store, str(target), 'B-holder')[0]
    expires = boundary_row['expires']
    before = store.check(str(target), 'A', now=expires - 1)
    exact = store.check(str(target), 'A', now=expires)
    after = store.check(str(target), 'A', now=expires + 1)
    check(checks, 'ttl.store_before_boundary_active', before is not None, before, 'active row')
    check(checks, 'ttl.store_exact_boundary_expired', exact is None, exact, None)
    check(checks, 'ttl.store_after_boundary_expired', after is None, after, None)
    check(checks, 'ttl.boundary_fenced_release', store.release(str(target), 'B-holder', token=boundary_token),
          'current token', True)

    target = work / 'contract.py'
    target.write_text(BASE, encoding='utf-8')
    token = store.acquire(str(target), 'owner', ttl=2, symbols='api')
    row = rows_for(store, str(target), 'owner')[0]
    early = write_with_real_gate(work, target, CONFLICT)
    early_unchanged = target.read_text(encoding='utf-8') == BASE
    early_rejects = len(list((work / 'rejects').glob('*.json')))
    wait_s = max(0.0, row['expires'] - time.time() + 0.08)
    time.sleep(wait_s)
    late = write_with_real_gate(work, target, CONFLICT)
    late_content = target.read_text(encoding='utf-8')
    late_rejects = len(list((work / 'rejects').glob('*.json')))
    expired_release = store.release(str(target), 'owner', token=token)
    check(checks, 'ttl.real_gate_early_refused', early.returncode != 0, early.returncode, 'nonzero')
    check(checks, 'ttl.real_gate_early_target_unchanged', early_unchanged, early_unchanged, True)
    check(checks, 'ttl.real_gate_early_reject_record', early_rejects >= 1, early_rejects, '>=1')
    check(checks, 'ttl.real_gate_late_admitted', late.returncode == 0,
          {'returncode': late.returncode, 'stderr': late.stderr[-500:]}, 0)
    check(checks, 'ttl.real_gate_late_content_committed', late_content == CONFLICT,
          hashlib.sha256(late_content.encode()).hexdigest(), hashlib.sha256(CONFLICT.encode()).hexdigest())
    check(checks, 'ttl.expiry_adds_no_reject', late_rejects == early_rejects,
          {'early': early_rejects, 'late': late_rejects}, 'unchanged')
    check(checks, 'ttl.expired_release_not_current', expired_release is False, expired_release, False)
    check(checks, 'ttl.no_fixed_tmp', not Path(str(leases) + '.tmp').exists(),
          Path(str(leases) + '.tmp').exists(), False)
    return {'boundary_expires': expires, 'real_ttl_expires': row['expires'],
            'early_returncode': early.returncode, 'early_target_unchanged': early_unchanged,
            'wait_seconds': wait_s, 'late_returncode': late.returncode,
            'late_content_sha256': hashlib.sha256(late_content.encode()).hexdigest(),
            'early_rejects': early_rejects, 'late_rejects': late_rejects,
            'expired_release': expired_release}, checks


def crash_worker(args: argparse.Namespace) -> int:
    store = load_store(Path(args.store))
    bind_store(store, Path(args.leases))
    original_replace = store.os.replace
    if args.phase == 'before':
        def injected(tmp, dst):
            os.kill(os.getpid(), signal.SIGKILL)
            raise AssertionError('unreachable')
    else:
        def injected(tmp, dst):
            original_replace(tmp, dst)
            os.kill(os.getpid(), signal.SIGKILL)
            raise AssertionError('unreachable')
    store.os.replace = injected
    store.acquire(args.path, args.owner, ttl=60, symbols='api')
    return 99


def crash_case(out: Path, store_path: Path, phase: str) -> tuple[dict, list[dict]]:
    checks: list[dict] = []
    work = out / f'crash-{phase}'
    work.mkdir(parents=True, exist_ok=False)
    leases = work / 'leases.tsv'
    store = load_store(store_path)
    bind_store(store, leases)
    old_path = str(work / 'old.py')
    old_token = store.acquire(old_path, 'old-owner', ttl=60, symbols='api')
    before_bytes = leases.read_bytes()
    new_path = str(work / 'new.py')
    cmd = [sys.executable, str(Path(__file__).resolve()), 'crash-worker',
           '--store', str(store_path), '--leases', str(leases), '--path', new_path,
           '--owner', 'new-owner', '--phase', phase]
    proc = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    stdout, stderr = proc.communicate(timeout=30)
    (work / 'crash.stdout').write_text(stdout, encoding='utf-8')
    (work / 'crash.stderr').write_text(stderr, encoding='utf-8')
    after_bytes = leases.read_bytes()
    parse_error = None
    try:
        rows = store._read()
        valid_rows = all(len(line.split('\t')) >= 5 for line in after_bytes.decode().splitlines() if line)
    except BaseException as exc:
        rows = []
        valid_rows = False
        parse_error = f'{type(exc).__name__}: {exc}'
    new_rows = [r for r in rows if r['path'] == new_path and r['owner'] == 'new-owner']
    old_rows = [r for r in rows if r['path'] == old_path and r['owner'] == 'old-owner']
    check(checks, f'crash.{phase}.sigkill_observed', proc.returncode == -signal.SIGKILL,
          proc.returncode, -signal.SIGKILL)
    check(checks, f'crash.{phase}.table_parseable', parse_error is None and valid_rows,
          parse_error, None)
    check(checks, f'crash.{phase}.old_row_preserved',
          len(old_rows) == 1 and old_rows[0]['token'] == old_token,
          old_rows, 'one old row with original token')
    if phase == 'before':
        check(checks, f'crash.{phase}.old_table_bytes_unchanged', after_bytes == before_bytes,
              {'before': sha256_from_bytes(before_bytes), 'after': sha256_from_bytes(after_bytes)}, 'identical')
        check(checks, f'crash.{phase}.uncommitted_row_absent', not new_rows, new_rows, [])
    else:
        check(checks, f'crash.{phase}.replace_committed_once', len(new_rows) == 1,
              new_rows, 'one complete new row')
        check(checks, f'crash.{phase}.committed_token_available',
              len(new_rows) == 1 and bool(new_rows[0]['token']),
              new_rows[0]['token'] if new_rows else None, 'nonempty recovered token')
    recovery_path = str(work / 'recovery.py')
    started = time.monotonic()
    recovery_token = store.acquire(recovery_path, 'recovery-owner', ttl=60, symbols='api')
    recovery_elapsed = time.monotonic() - started
    recovery_rows = [r for r in store._read() if r['path'] == recovery_path and r['owner'] == 'recovery-owner']
    check(checks, f'crash.{phase}.recovery_not_blocked', recovery_elapsed < 5,
          recovery_elapsed, '<5 seconds')
    check(checks, f'crash.{phase}.recovery_single_row', len(recovery_rows) == 1,
          recovery_rows, 'one recovery row')
    check(checks, f'crash.{phase}.recovery_token_current',
          len(recovery_rows) == 1 and recovery_rows[0]['token'] == recovery_token,
          recovery_rows[0]['token'] if recovery_rows else None, recovery_token)
    released = store.release(recovery_path, 'recovery-owner', token=recovery_token)
    check(checks, f'crash.{phase}.recovery_fenced_release', released is True, released, True)
    leftovers = sorted(p.name for p in work.glob('leases.tsv.tmp-*'))
    if phase == 'before':
        check(checks, f'crash.{phase}.orphan_temp_preserved_for_audit', len(leftovers) >= 1,
              leftovers, '>=1 unique orphan')
    else:
        check(checks, f'crash.{phase}.temp_renamed_not_duplicated', len(leftovers) == 0,
              leftovers, [])
    check(checks, f'crash.{phase}.no_shared_fixed_tmp', not Path(str(leases) + '.tmp').exists(),
          Path(str(leases) + '.tmp').exists(), False)
    return {'phase': phase, 'returncode': proc.returncode, 'parse_error': parse_error,
            'before_sha256': sha256_from_bytes(before_bytes),
            'after_sha256': sha256_from_bytes(after_bytes), 'new_rows': len(new_rows),
            'recovery_elapsed_s': recovery_elapsed, 'unique_tmp_leftovers': leftovers}, checks


def sha256_from_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def nested_lock(out: Path, store_path: Path) -> tuple[dict, list[dict]]:
    checks: list[dict] = []
    work = out / 'nested-lock'
    work.mkdir(parents=True, exist_ok=False)
    store = load_store(store_path)
    bind_store(store, work / 'leases.tsv')
    target = str(work / 'contract.py')
    started = time.monotonic()
    token = store._locked(lambda: store.acquire(target, 'A', ttl=60, symbols='api'))
    elapsed = time.monotonic() - started
    rows = rows_for(store, target, 'A')
    check(checks, 'nested_lock.reentrant_acquire_not_blocked', elapsed < 5, elapsed, '<5 seconds')
    check(checks, 'nested_lock.single_row', len(rows) == 1, rows, 'one row')
    released = store._locked(lambda: store.release(target, 'A', token=token))
    check(checks, 'nested_lock.reentrant_release', released is True, released, True)
    check(checks, 'nested_lock.empty_after_release', not rows_for(store, target, 'A'),
          rows_for(store, target, 'A'), [])
    return {'elapsed_s': elapsed, 'release': released}, checks


def run(args: argparse.Namespace) -> int:
    out = Path(args.out).resolve()
    formal = args.phase == 'formal'
    allowed_existing = {'PREREGISTRATION.json', 'FORMAL_02_PLAN.json'} if formal else set()
    existing = {p.name for p in out.iterdir()} if out.exists() else set()
    if existing - allowed_existing:
        raise FileExistsError(
            f'refusing to overwrite non-empty experiment output: {out}; existing={sorted(existing)}')
    out.mkdir(parents=True, exist_ok=True)
    store_path = Path(args.store).resolve()
    all_checks: list[dict] = []
    scratch = Path(args.scratch).resolve() if args.scratch else None
    concurrent, checks = concurrency(out, store_path, args.blocks, args.workers, args.seed, formal,
                                     scratch=scratch)
    all_checks.extend(checks)
    fenced, checks = fencing(out, store_path, formal)
    all_checks.extend(checks)
    result = {
        'schema': 'lease-acquire-race-validation-v1' if formal else 'lease-acquire-race-legacy-ablation-v1',
        'phase': args.phase, 'seed': args.seed, 'blocks': args.blocks,
        'workers_per_block': args.workers, 'store': str(store_path),
        'store_sha256': sha256(store_path), 'driver_sha256': sha256(Path(__file__).resolve()),
        'python': sys.version, 'concurrent': concurrent, 'fencing': fenced,
        'evidence': 'real Linux processes and filesystem mechanism; no LLM agents',
        'real_agent_results': {'CIR': None, 'Delta': None, 'Pi': None, 'Pi_obs': None,
                               'wall': None, 'tail': None, 'throughput': None, 'tokens': None},
    }
    if formal:
        ttl, checks = ttl_and_gate(out, store_path)
        all_checks.extend(checks)
        result['ttl'] = ttl
        result['crash'] = {}
        for phase in ('before', 'after'):
            crash, checks = crash_case(out, store_path, phase)
            result['crash'][phase] = crash
            all_checks.extend(checks)
        nested, checks = nested_lock(out, store_path)
        all_checks.extend(checks)
        result['nested_lock'] = nested
        passed = sum(c['passed'] for c in all_checks)
        result['checks'] = all_checks
        result['checks_passed'] = passed
        result['checks_total'] = len(all_checks)
        result['status'] = 'passed' if passed == len(all_checks) else 'failed'
        result['baseline_excluded_from_formal_counts'] = True
        output = out / 'validation.json'
    else:
        result['status'] = 'ablation_recorded'
        result['baseline_not_in_formal_counts'] = True
        output = out / 'baseline.json'
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({k: v for k, v in result.items() if k not in ('checks', 'concurrent', 'fencing', 'ttl', 'crash')},
                     ensure_ascii=False, indent=2))
    if formal:
        print(json.dumps({'checks_passed': result['checks_passed'], 'checks_total': result['checks_total'],
                          'status': result['status'], 'worker_errors': concurrent['errors'],
                          'validation': str(output)}, ensure_ascii=False))
    else:
        print(json.dumps({'worker_errors': concurrent['errors'], 'legacy_fencing': fenced,
                          'baseline': str(output)}, ensure_ascii=False))
    return 0 if not formal or result['status'] == 'passed' else 1


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest='command', required=True)
    run_parser = sub.add_parser('run')
    run_parser.add_argument('--store', default=str(DEFAULT_STORE))
    run_parser.add_argument('--out', required=True)
    run_parser.add_argument('--phase', choices=('baseline', 'formal'), required=True)
    run_parser.add_argument('--blocks', type=int, required=True)
    run_parser.add_argument('--workers', type=int, default=24)
    run_parser.add_argument('--seed', type=int, default=SEED)
    run_parser.add_argument('--scratch', default=None,
                            help='empty high-concurrency work area; each block is copied back to --out')
    worker_parser = sub.add_parser('worker')
    for name in ('store', 'leases', 'path', 'owner', 'ready', 'start', 'result'):
        worker_parser.add_argument('--' + name, required=True)
    worker_parser.add_argument('--index', type=int, required=True)
    crash_parser = sub.add_parser('crash-worker')
    for name in ('store', 'leases', 'path', 'owner', 'phase'):
        crash_parser.add_argument('--' + name, required=True)
    args = parser.parse_args()
    if args.command == 'run':
        return run(args)
    if args.command == 'worker':
        return write_worker(args)
    return crash_worker(args)


if __name__ == '__main__':
    raise SystemExit(main())
