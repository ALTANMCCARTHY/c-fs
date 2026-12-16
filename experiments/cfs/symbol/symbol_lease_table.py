#!/usr/bin/env python3
"""Atomic symbol/path lease table with opaque fencing tokens.

TSV remains backward compatible with the C gates:
    path<TAB>owner<TAB>expires_epoch<TAB>token[<TAB>symbol1,symbol2]
Missing symbols or '*' means a whole-path lease.

Every mutation acquires the inter-process lock internally. Reentrant use through
_locked is supported for legacy callers and across fork. Tokens fence store
renewal/release only; the C write gate remains owner/TTL based.
"""
from __future__ import annotations

import argparse
import fcntl
import os
import secrets
import sys
import tempfile
import threading
import time

LEASE_FILE = os.environ.get('WG_LEASES', '/tmp/wg-symbol-leases.tsv')
LOCK_FILE = LEASE_FILE + '.lock'
_LOCK_STATE = threading.local()


class LeaseFencingError(RuntimeError):
    """A renewal/release token is absent, stale, ambiguous or not current."""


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
    """Write one complete TSV generation; no fixed shared temporary pathname."""
    directory = os.path.dirname(LEASE_FILE) or '.'
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=os.path.basename(LEASE_FILE) + '.tmp-', dir=directory)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            os.fchmod(f.fileno(), 0o644)
            for r in rows:
                f.write(f"{r['path']}\t{r['owner']}\t{r['expires']}\t{r['token']}\t{r['symbols']}\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, LEASE_FILE)
        # Persist the directory entry where supported. This is not a power-loss
        # durability claim for the whole system, only ordered filesystem writes.
        dirfd = os.open(directory, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
        try:
            os.fsync(dirfd)
        finally:
            os.close(dirfd)
    finally:
        # Ordinary exceptions clean this generation. SIGKILL cannot execute this
        # cleanup, leaving a uniquely named orphan for crash-recovery auditing.
        if os.path.exists(tmp):
            os.unlink(tmp)


def _locked(fn):
    """Serialize a mutation, including callers that still wrap public methods.

    flock locks are associated with open file descriptions, so nested acquisition
    through another descriptor would deadlock even in one process. Track the
    lock stack per thread and reset inherited state after fork.
    """
    pid = os.getpid()
    stack = getattr(_LOCK_STATE, 'stack', None)
    owner_pid = getattr(_LOCK_STATE, 'pid', None)
    if stack is None or owner_pid != pid:
        stack = []
        _LOCK_STATE.pid = pid
        _LOCK_STATE.stack = stack
    lock_path = os.path.abspath(LOCK_FILE)
    if lock_path in stack:
        stack.append(lock_path)
        try:
            return fn()
        finally:
            stack.pop()
    os.makedirs(os.path.dirname(lock_path) or '.', exist_ok=True)
    with open(lock_path, 'a+') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        stack.append(lock_path)
        try:
            return fn()
        finally:
            stack.pop()
            fcntl.flock(f, fcntl.LOCK_UN)


def _new_token(rows) -> str:
    existing = {r.get('token', '') for r in rows}
    while True:
        token = f'{os.getpid()}-{time.time_ns()}-{secrets.token_hex(8)}'
        if token not in existing:
            return token


def acquire(path, owner, ttl, symbols='*', expected_token=None):
    """Create or reentrantly renew one row, atomically and under flock.

    Supplying expected_token turns renewal into compare-and-renew. Omitting it
    preserves legacy first/reentrant acquisition, which still rotates the token.
    """
    def mutate():
        now = int(time.time())
        rows = [r for r in _read() if r['expires'] > now]
        current = [r for r in rows if r['path'] == path and r['owner'] == owner]
        if expected_token is not None:
            if len(current) != 1 or current[0].get('token') != expected_token:
                raise LeaseFencingError(
                    f'stale or ambiguous renewal token for path={path!r} owner={owner!r}')
        token = _new_token(rows)
        rows = [r for r in rows if not (r['path'] == path and r['owner'] == owner)]
        rows.append({'path': path, 'owner': owner, 'expires': now + ttl,
                     'token': token, 'symbols': symbols or '*'})
        _write(rows)
        return token
    return _locked(mutate)


def release(path, owner, token=None):
    """Compare-and-delete; return False without rewriting on a stale token."""
    if not token:
        raise LeaseFencingError('a nonempty current fencing token is required for release')

    def mutate():
        now = int(time.time())
        rows = [r for r in _read() if r['expires'] > now]
        current = [r for r in rows if r['path'] == path and r['owner'] == owner]
        if len(current) != 1 or current[0].get('token') != token:
            return False
        rows = [r for r in rows if not (r['path'] == path and r['owner'] == owner)]
        _write(rows)
        return True
    return _locked(mutate)


def check(path, owner, now=None):
    """Return another owner's active row; expires == now is already expired."""
    def read_locked():
        instant = int(time.time()) if now is None else int(now)
        for row in _read():
            if (row['path'] == path and row['owner'] != owner and row['expires'] > instant):
                return row
        return None
    return _locked(read_locked)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('acquire')
    p.add_argument('path'); p.add_argument('owner')
    p.add_argument('--ttl', type=int, default=600); p.add_argument('--symbols', default='*')
    p.add_argument('--expected-token', default=None)
    p = sub.add_parser('release')
    p.add_argument('path'); p.add_argument('owner'); p.add_argument('--token', required=True)
    sub.add_parser('list')
    a = ap.parse_args()
    try:
        if a.cmd == 'acquire':
            print(acquire(a.path, a.owner, a.ttl, a.symbols, expected_token=a.expected_token))
        elif a.cmd == 'release':
            released = release(a.path, a.owner, token=a.token)
            print('released' if released else 'stale-or-absent')
            raise SystemExit(0 if released else 1)
        else:
            for r in _read():
                print(f"{r['path']}\t{r['owner']}\t{r['expires']}\t{r['token']}\t{r['symbols']}")
    except LeaseFencingError as exc:
        print(f'LeaseFencingError: {exc}', file=sys.stderr)
        raise SystemExit(2)


if __name__ == '__main__':
    main()
