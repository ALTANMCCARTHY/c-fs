#!/usr/bin/env python3
"""Lease table with optional symbol lists, backward compatible with path leases.

TSV: path<TAB>owner<TAB>expires_epoch<TAB>token[<TAB>symbol1,symbol2]
Missing symbols or '*' means a whole-path lease.
"""
from __future__ import annotations

import argparse
import fcntl
import os
import sys
import time

LEASE_FILE = os.environ.get('WG_LEASES', '/tmp/wg-symbol-leases.tsv')
LOCK_FILE = LEASE_FILE + '.lock'


def _read():
    if not os.path.exists(LEASE_FILE):
        return []
    rows = []
    with open(LEASE_FILE, encoding='utf-8') as f:
        for line in f:
            parts = line.rstrip('\n').split('\t')
            if len(parts) >= 3:
                rows.append({'path': parts[0], 'owner': parts[1], 'expires': int(parts[2]),
                             'token': parts[3] if len(parts) > 3 else '',
                             'symbols': parts[4] if len(parts) > 4 else '*'})
    return rows


def _write(rows):
    os.makedirs(os.path.dirname(LEASE_FILE) or '.', exist_ok=True)
    tmp = LEASE_FILE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        for r in rows:
            f.write(f"{r['path']}\t{r['owner']}\t{r['expires']}\t{r['token']}\t{r['symbols']}\n")
    os.replace(tmp, LEASE_FILE)


def _locked(fn):
    os.makedirs(os.path.dirname(LOCK_FILE) or '.', exist_ok=True)
    with open(LOCK_FILE, 'w') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            return fn()
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def acquire(path, owner, ttl, symbols='*'):
    now = int(time.time())
    rows = [r for r in _read() if r['expires'] > now]
    rows = [r for r in rows if not (r['path'] == path and r['owner'] == owner)]
    token = f'{os.getpid()}-{time.time_ns()}'
    rows.append({'path': path, 'owner': owner, 'expires': now + ttl,
                 'token': token, 'symbols': symbols or '*'})
    _write(rows)
    return token


def release(path, owner):
    _write([r for r in _read() if not (r['path'] == path and r['owner'] == owner)])


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('acquire')
    p.add_argument('path'); p.add_argument('owner')
    p.add_argument('--ttl', type=int, default=600); p.add_argument('--symbols', default='*')
    p = sub.add_parser('release'); p.add_argument('path'); p.add_argument('owner')
    sub.add_parser('list')
    a = ap.parse_args()
    if a.cmd == 'acquire':
        print(_locked(lambda: acquire(a.path, a.owner, a.ttl, a.symbols)))
    elif a.cmd == 'release':
        _locked(lambda: release(a.path, a.owner)); print('released')
    else:
        for r in _read():
            print(f"{r['path']}\t{r['owner']}\t{r['expires']}\t{r['token']}\t{r['symbols']}")


if __name__ == '__main__':
    main()
