"""Process-lifetime and concurrent-COW adversarial experiments.

These tests use the real symbol gate and record both syscall outcomes and final
bytes. They are intentionally useful even when the current implementation fails:
before/after artifacts form an ablation of the lifetime and concurrency fixes.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from pipeline.granularity import BASE
from pipeline.write_paths import CONFLICT
from cfs.symbol import symbol_lease_table as leases

ROOT = Path(__file__).resolve().parents[1]
SYMBOL_SO = ROOT / 'cfs' / 'symbol' / 'writegate_symbol.so'
SYMBOL_DIFF = ROOT / 'cfs' / 'symbol' / 'symbol_diff.py'

FORK_WRITER = r'''
import json, os, sys
path, payload = sys.argv[1], sys.argv[2].encode('latin1')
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
    except OSError as e:
        error = e.errno
    os.write(b_w, json.dumps({'close_error': error}).encode())
    os._exit(0)
os.close(a_r); os.close(b_w)
try:
    os.close(fd); parent_error = None
except OSError as e:
    parent_error = e.errno
os.write(a_w, b'x')
child = json.loads(os.read(b_r, 1000).decode())
os.waitpid(pid, 0)
print(json.dumps({'parent_close_error': parent_error, 'child': child}))
'''

CONCURRENT_WRITER = r'''
import os, sys
path, payload, ready, release = sys.argv[1:]
fd = os.open(path, os.O_WRONLY)
os.lseek(fd, 0, 0)
os.write(fd, payload.encode('latin1'))
open(ready, 'w').write('ready')
while not os.path.exists(release):
    import time; time.sleep(0.01)
try:
    os.close(fd); rc = 0
except OSError as e:
    rc = e.errno or 1
open(ready + '.done', 'w').write(str(rc))
'''

CRASH_WRITER = r'''
import os, signal, sys
path, payload = sys.argv[1], sys.argv[2].encode('latin1')
fd = os.open(path, os.O_WRONLY | os.O_TRUNC)
os.write(fd, payload)
os.kill(os.getpid(), signal.SIGKILL)
'''


def env(work: Path) -> dict:
    return dict(os.environ, WG_AGENT='B', WG_LEASES=str(work / 'leases.tsv'),
                WG_REJECT_DIR=str(work / 'rejects'), WG_LOG=str(work / 'audit.log'),
                WG_SYMBOL_DIFF=str(SYMBOL_DIFF), LD_PRELOAD=str(SYMBOL_SO))


def fresh(root: Path, name: str) -> tuple[Path, Path]:
    work = root / name
    shutil.rmtree(work, ignore_errors=True)
    (work / 'rejects').mkdir(parents=True)
    target = work / 'target.py'
    target.write_text(BASE)
    leases.LEASE_FILE = str(work / 'leases.tsv')
    leases.LOCK_FILE = leases.LEASE_FILE + '.lock'
    leases.acquire(str(target), 'A', 600, 'api')
    return work, target


def artifacts(work: Path) -> dict:
    leftovers = [str(p) for p in work.rglob('*') if '.cfs-shadow-' in p.name]
    return {'reject_records': len(list((work / 'rejects').glob('*.json'))),
            'shadow_leftovers': leftovers,
            'audit': (work / 'audit.log').read_text() if (work / 'audit.log').exists() else ''}


def fork_case(root: Path, name: str, payload: str) -> dict:
    work, target = fresh(root, name)
    p = subprocess.run([sys.executable, '-c', FORK_WRITER, str(target), payload.encode('latin1').decode('latin1')],
                       env=env(work), capture_output=True, text=True)
    final = target.read_text()
    return {'writer_rc': p.returncode, 'writer_stdout': p.stdout.strip(), 'stderr_tail': p.stderr[-1000:],
            'target_is_base': final == BASE, 'target_is_payload': final == payload,
            'target_changed': final != BASE, **artifacts(work)}


def concurrent_compatible(root: Path, order: tuple[int, int] = (0, 1)) -> dict:
    work, target = fresh(root, 'concurrent-compatible')
    payload1 = BASE.replace('return x * 2', 'return x + x')
    payload2 = BASE + '\n# independent compatible comment\n'
    rows = []
    for i, payload in enumerate((payload1, payload2), 1):
        ready = work / f'ready{i}'
        release = work / f'release{i}'
        p = subprocess.Popen([sys.executable, '-c', CONCURRENT_WRITER, str(target),
                              payload.encode('latin1').decode('latin1'), str(ready), str(release)],
                             env=env(work), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        rows.append({'p': p, 'ready': ready, 'release': release, 'payload': payload})
    for r in rows:
        deadline = time.monotonic() + 15
        while not r['ready'].exists():
            if r['p'].poll() is not None:
                raise RuntimeError(f"writer exited before ready: rc={r['p'].returncode} stderr={r['p'].stderr.read()[-2000:]}")
            if time.monotonic() > deadline:
                r['p'].kill()
                raise TimeoutError(f"writer did not become ready: {r['ready']}")
            time.sleep(0.01)
    for idx in order:
        r = rows[idx]
        r['release'].write_text('go')
        r['stdout_text'], r['stderr_text'] = r['p'].communicate(timeout=30)
    final = target.read_text()
    close_results = [Path(str(r['ready'])+'.done').read_text() if Path(str(r['ready'])+'.done').exists() else 'missing' for r in rows]
    first_present = 'return x + x' in final
    second_present = 'independent compatible comment' in final
    out = {'returncodes': [r['p'].returncode for r in rows],
           'release_order': list(order),
           'close_results': close_results,
           'first_edit_present': first_present,
           'second_edit_present': second_present,
           'silent_lost_update': all(x == '0' for x in close_results) and first_present != second_present,
           'safe_serialization_or_merge': (first_present and second_present) or (any(x != '0' for x in close_results) and first_present != second_present),
           'stderr': [r['stderr_text'][-1000:] for r in rows], **artifacts(work)}
    return out


def crash_case(root: Path, reap: bool = False) -> dict:
    work, target = fresh(root, 'sigkill-orphan')
    p = subprocess.run([sys.executable, '-c', CRASH_WRITER, str(target), CONFLICT.encode('latin1').decode('latin1')],
                       env=env(work), capture_output=True, text=True)
    before = artifacts(work)
    result = {'writer_rc': p.returncode, 'target_unchanged': target.read_text() == BASE,
              'pre_reaper': before}
    if reap:
        reaper = ROOT / 'cfs' / 'symbol' / 'symbol_reaper.py'
        shadows = [x for x in before['shadow_leftovers'] if not x.endswith(('.cfs-base', '.cfs-refs'))]
        rp = subprocess.run([sys.executable, str(reaper), *shadows, '--force',
                             '--reject-dir', str(work / 'rejects'), '--log', str(work / 'audit.log')],
                            capture_output=True, text=True)
        result['reaper'] = {'returncode': rp.returncode, 'stdout': rp.stdout.strip(), 'stderr': rp.stderr[-1000:]}
        result['post_reaper'] = artifacts(work)
        result['target_unchanged_after_reaper'] = target.read_text() == BASE
    else:
        result.update(before)
    return result


def run(out: Path, reap: bool = False) -> dict:
    # Lease paths and the C gate's realpath() comparison must use the same
    # absolute spelling; otherwise the workload silently bypasses the gate.
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    result = {
        'fork_conflict': fork_case(out, 'fork-conflict', CONFLICT),
        'fork_compatible': fork_case(out, 'fork-compatible', BASE.replace('return a + b', 'return b + a')),
        'concurrent_compatible': concurrent_compatible(out),
        'sigkill_orphan': crash_case(out, reap=reap),
        'evidence': 'real processes and LD_PRELOAD COW symbol gate; no LLM agents',
    }
    (out / 'adversarial.json').write_text(json.dumps(result, ensure_ascii=False, indent=2))
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=str(ROOT / 'results' / 'adversarial'))
    ap.add_argument('--reap', action='store_true')
    a = ap.parse_args()
    print(json.dumps(run(Path(a.out), reap=a.reap), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
