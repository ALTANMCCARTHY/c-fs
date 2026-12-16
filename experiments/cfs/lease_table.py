#!/usr/bin/env python3
"""C-fs 最小原型：符号级租约表。

租约文件格式（TSV，便于 LD_PRELOAD 门禁直接读取）：
    path<TAB>owner<TAB>expires_epoch<TAB>token

用法:
    lease_table.py acquire <path> <owner> [--ttl 600]
    lease_table.py release <path> <owner>
    lease_table.py check   <path> <owner>     # 退出码 0=可写, 1=冲突
    lease_table.py list
    lease_table.py gc
"""
import argparse
import fcntl
import os
import sys
import time

LEASE_FILE = os.environ.get('WG_LEASES', '/tmp/wg-leases.tsv')
LOCK_FILE = LEASE_FILE + '.lock'


def _read():
    if not os.path.exists(LEASE_FILE):
        return []
    rows = []
    with open(LEASE_FILE, encoding='utf-8') as fh:
        lines = fh.readlines()
    for line in lines:
        line = line.rstrip('\n')
        if not line:
            continue
        parts = line.split('\t')
        if len(parts) >= 3:
            rows.append({'path': parts[0], 'owner': parts[1],
                         'expires': int(parts[2]), 'token': parts[3] if len(parts) > 3 else ''})
    return rows


def _write(rows):
    tmp = LEASE_FILE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        for r in rows:
            f.write(f"{r['path']}\t{r['owner']}\t{r['expires']}\t{r['token']}\n")
    os.replace(tmp, LEASE_FILE)


def _locked(fn):
    os.makedirs(os.path.dirname(LEASE_FILE) or '.', exist_ok=True)
    with open(LOCK_FILE, 'w') as lf:
        fcntl.flock(lf, fcntl.LOCK_EX)
        try:
            return fn()
        finally:
            fcntl.flock(lf, fcntl.LOCK_UN)


def acquire(path, owner, ttl):
    now = int(time.time())
    rows = [r for r in _read() if r['expires'] > now]
    # 同一 owner 可重入续租
    rows = [r for r in rows if not (r['path'] == path and r['owner'] == owner)]
    token = f'{os.getpid()}-{time.time_ns()}'
    rows.append({'path': path, 'owner': owner, 'expires': now + ttl, 'token': token})
    _write(rows)
    return token


def release(path, owner):
    rows = [r for r in _read() if not (r['path'] == path and r['owner'] == owner)]
    _write(rows)


def check(path, owner):
    now = int(time.time())
    for r in _read():
        if r['path'] == path and r['owner'] != owner and r['expires'] > now:
            return r
    return None


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('acquire'); p.add_argument('path'); p.add_argument('owner'); p.add_argument('--ttl', type=int, default=600)
    p = sub.add_parser('release'); p.add_argument('path'); p.add_argument('owner')
    p = sub.add_parser('check'); p.add_argument('path'); p.add_argument('owner')
    sub.add_parser('list'); sub.add_parser('gc')
    a = ap.parse_args()

    if a.cmd == 'acquire':
        tok = _locked(lambda: acquire(a.path, a.owner, a.ttl))
        print(tok)
    elif a.cmd == 'release':
        _locked(lambda: release(a.path, a.owner)); print('released')
    elif a.cmd == 'check':
        c = _locked(lambda: check(a.path, a.owner))
        if c:
            print(f"CONFLICT owner={c['owner']} expires_in={c['expires'] - int(time.time())}s token={c['token']}")
            sys.exit(1)
        print('OK')
    elif a.cmd == 'list':
        for r in _read():
            print(f"{r['path']}\t{r['owner']}\t{r['expires']}\t{r['token']}")
    elif a.cmd == 'gc':
        now = int(time.time())
        rows = [r for r in _read() if r['expires'] > now]
        _locked(lambda: _write(rows)); print(f'gc kept {len(rows)}')


if __name__ == '__main__':
    main()
