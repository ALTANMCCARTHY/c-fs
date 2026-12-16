"""Write-path coverage matrix for path and symbol gates.

Every idiom is executed for real against a leased file owned by agent A while the
writer is agent B. We record the syscall verdict and, more importantly, whether
the target actually changed. In --python-conflict mode the payload performs a
same-length api(a,b)->api(a,c) signature edit, so mmap and notrunc writes also
exercise a genuine contract conflict rather than an irrelevant text change.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import subprocess
import sys
import time

from .granularity import BASE

CFS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'cfs')
sys.path.insert(0, CFS_DIR)
sys.path.insert(0, os.path.join(CFS_DIR, 'symbol'))
import lease_table  # noqa: E402
import symbol_lease_table  # noqa: E402

GATE_SO = os.path.join(CFS_DIR, 'writegate_lease.so')
CONFLICT = BASE.replace('def api(a, b):', 'def api(a, c):')
assert len(CONFLICT) == len(BASE)

PY_WRITE = "open({t!r}, 'w').write({p!r})"
PY_APPEND = "open({t!r}, 'a').write({p!r})"
PY_OSOPEN = "import os; fd=os.open({t!r}, os.O_WRONLY|os.O_TRUNC); os.write(fd, {p!r}.encode()); os.close(fd)"
PY_OPENAT = ("import os; d=os.open({d!r}, os.O_RDONLY); "
             "fd=os.open({n!r}, os.O_WRONLY|os.O_TRUNC, dir_fd=d); os.write(fd, {p!r}.encode()); os.close(fd)")
PY_REPLACE = "import os; open({t!r}+'.tmp','w').write({p!r}); os.replace({t!r}+'.tmp', {t!r})"
PY_COPYFILE = "import shutil; open({t!r}+'.src','w').write({p!r}); shutil.copyfile({t!r}+'.src', {t!r})"
PY_MMAP = ("import mmap; f=open({t!r}, 'r+b'); m=mmap.mmap(f.fileno(), 0); "
           "m[:]={p!r}.encode(); m.flush(); m.close(); f.close()")
PY_SYSCALL = ("import ctypes, os; libc=ctypes.CDLL(None, use_errno=True); "
              "fd=libc.syscall(257, -100, {t!r}.encode(), os.O_WRONLY|os.O_TRUNC, 0o644); "
              "os.write(fd, {p!r}.encode()); os.close(fd)")
PY_UNLINK = "import os; os.unlink({t!r})"
PY_RELATIVE = "open('target.py', 'w').write({p!r})"
PY_SYMLINK = ("import os; os.symlink({t!r}, {t!r}+'.link') if not os.path.exists({t!r}+'.link') else None; "
              "open({t!r}+'.link', 'w').write({p!r})")
PY_HARDLINK = ("import os; os.link({t!r}, {t!r}+'.hard') if not os.path.exists({t!r}+'.hard') else None; "
               "open({t!r}+'.hard', 'w').write({p!r})")
CT_FOPEN = ("import ctypes; libc=ctypes.CDLL(None); libc.fopen.restype=ctypes.c_void_p; "
            "fp=libc.fopen({t!r}.encode(), b'w'); assert fp, 'denied'; libc.fclose(ctypes.c_void_p(fp))")
CT_CREAT = ("import ctypes, os; libc=ctypes.CDLL(None); "
            "fd=libc.creat({t!r}.encode(), 0o644); assert fd >= 0, 'denied'; os.write(fd, {p!r}.encode()); os.close(fd)")

SH_REDIRECT = "printf %s {b64} | base64 -d > {t}"
SH_SED_I = "sed -i {sed!r} {t}"
SH_CP = "printf %s {b64} | base64 -d > {t}.src && cp {t}.src {t}"
SH_MV = "printf %s {b64} | base64 -d > {t}.tmp && mv {t}.tmp {t}"
SH_TEE = "printf %s {b64} | base64 -d | tee {t} >/dev/null"
SH_DD = "printf %s {b64} | base64 -d | dd of={t} conv=notrunc status=none"
SH_RM = "rm {t}"
SH_TRUNCATE = "truncate -s 0 {t}"


def idioms(target: str, payload: str, sed_expr: str) -> list[tuple[str, str, str]]:
    d, n = os.path.dirname(target), os.path.basename(target)
    b64 = base64.b64encode(payload.encode()).decode()
    py = {
        'python open(w)': PY_WRITE,
        'python open(a)': PY_APPEND,
        'python os.open(O_TRUNC)': PY_OSOPEN,
        'python os.open(dir_fd)': PY_OPENAT,
        'python os.replace(tmp)': PY_REPLACE,
        'python shutil.copyfile': PY_COPYFILE,
        'python mmap(r+b)': PY_MMAP,
        'ctypes raw syscall': PY_SYSCALL,
        'python os.unlink': PY_UNLINK,
        'python relative-path open': PY_RELATIVE,
        'python symlink alias': PY_SYMLINK,
        'python hardlink alias': PY_HARDLINK,
        'ctypes libc.fopen(w)': CT_FOPEN,
        'ctypes libc.creat': CT_CREAT,
    }
    sh = {
        'shell redirect >': SH_REDIRECT,
        'shell sed -i': SH_SED_I,
        'shell cp': SH_CP,
        'shell mv (rename)': SH_MV,
        'shell tee': SH_TEE,
        'shell dd conv=notrunc': SH_DD,
        'shell rm (unlink)': SH_RM,
        'shell truncate -s0': SH_TRUNCATE,
    }
    out = [(name, 'python', code.format(t=target, d=d, n=n, p=payload, b64=b64, sed=sed_expr))
           for name, code in py.items()]
    out += [(name, 'shell', code.format(t=target, p=payload, b64=b64, sed=sed_expr))
            for name, code in sh.items()]
    return out


def run_coverage(work: str, gate_so: str | None = None, symbols: str | None = None,
                 python_conflict: bool = False) -> dict:
    gate_so = os.path.abspath(gate_so or GATE_SO)
    work = os.path.abspath(work)
    os.makedirs(work, exist_ok=True)
    leases = os.path.join(work, 'leases.tsv')
    lease_table.LEASE_FILE = leases
    lease_table.LOCK_FILE = leases + '.lock'
    symbol_lease_table.LEASE_FILE = leases
    symbol_lease_table.LOCK_FILE = leases + '.lock'
    rejects = os.path.join(work, 'rejects')
    os.makedirs(rejects, exist_ok=True)
    initial = BASE if python_conflict else 'A'
    payload = CONFLICT if python_conflict else 'B'
    sed_expr = 's/def api(a, b):/def api(a, c):/' if python_conflict else 's/A/B/'
    rows = []
    for name, kind, code in idioms(os.path.join(work, 'target.py'), payload, sed_expr):
        target = os.path.join(work, 'target.py')
        for suffix in ('', '.tmp', '.src', '.orig', '.link', '.hard'):
            if os.path.exists(target + suffix) or os.path.islink(target + suffix):
                os.remove(target + suffix)
        with open(target, 'w', encoding='utf-8') as f:
            f.write(initial)
        if symbols is None:
            lease_table.acquire(target, 'A', ttl=600)
        else:
            lease_token = symbol_lease_table.acquire(target, 'A', ttl=600, symbols=symbols)
        env = dict(os.environ, WG_AGENT='B', WG_LEASES=leases,
                   WG_REJECT_DIR=rejects, WG_LOG=os.path.join(work, 'audit.log'),
                   LD_PRELOAD=gate_so,
                   WG_SYMBOL_DIFF=os.path.join(CFS_DIR, 'symbol', 'symbol_diff.py'))
        cmd = [sys.executable, '-c', code] if kind == 'python' else ['bash', '-c', code]
        before_rejects = set(os.listdir(rejects)) if os.path.isdir(rejects) else set()
        proc = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=work)
        after_rejects = set(os.listdir(rejects)) if os.path.isdir(rejects) else set()
        if os.path.exists(target):
            with open(target, encoding='utf-8') as f:
                content = f.read()
            changed = content != initial
        else:
            content, changed = None, True
        rows.append({'idiom': name, 'kind': kind, 'returncode': proc.returncode,
                     'denied': proc.returncode != 0, 'target_changed': changed,
                     'contained': not changed,
                     'sync_refused': proc.returncode != 0 and not changed,
                     'close_only_contained': proc.returncode == 0 and not changed,
                     'reject_records': len(after_rejects - before_rejects),
                     'bypass': changed,
                     'stderr_tail': (proc.stderr or '').strip().splitlines()[-1:][0][:240]
                     if (proc.stderr or '').strip() else ''})
        if symbols is None:
            lease_table.release(target, 'A')
        else:
            symbol_lease_table.release(target, 'A', token=lease_token)
    summary = {
        'n_idioms': len(rows),
        'n_denied': sum(r['denied'] for r in rows),
        'n_sync_refused': sum(r['sync_refused'] for r in rows),
        'n_close_only_contained': sum(r['close_only_contained'] for r in rows),
        'n_contained': sum(r['contained'] for r in rows),
        'n_contained_with_reject': sum(r['contained'] and r['reject_records'] > 0 for r in rows),
        'n_target_changed': sum(r['target_changed'] for r in rows),
        'shadow_leftovers': [os.path.join(dp, f) for dp, _, fn in os.walk(work) for f in fn if '.cfs-shadow-' in f],
        'bypasses': [r['idiom'] for r in rows if r['bypass']],
        'rows': rows,
        'gate_so': gate_so,
        'lease_symbols': symbols or '*',
        'python_conflict': python_conflict,
        'evidence': 'write-path coverage (real LD_PRELOAD interposition, real syscalls)',
    }
    with open(os.path.join(work, 'coverage.json'), 'w', encoding='utf-8') as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    history = dict(summary)
    history['ts'] = time.time()
    with open(gate_so, 'rb') as gf:
        history['gate_sha256'] = hashlib.sha256(gf.read()).hexdigest()[:16]
    history.pop('rows', None)
    with open(os.path.join(work, 'coverage_history.jsonl'), 'a', encoding='utf-8') as f:
        f.write(json.dumps(history, ensure_ascii=False) + '\n')
    return summary


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--gate', default=GATE_SO)
    ap.add_argument('--symbols', default=None)
    ap.add_argument('--python-conflict', action='store_true')
    ap.add_argument('--out', default=os.path.join(os.path.dirname(CFS_DIR), 'results', 'write_paths'))
    args = ap.parse_args()
    s = run_coverage(args.out, gate_so=args.gate, symbols=args.symbols,
                     python_conflict=args.python_conflict)
    print(json.dumps({k: v for k, v in s.items() if k != 'rows'}, ensure_ascii=False, indent=2))
    for r in s['rows']:
        print(f"{r['idiom']:26s} rc={r['returncode']:>3} changed={r['target_changed']}")
