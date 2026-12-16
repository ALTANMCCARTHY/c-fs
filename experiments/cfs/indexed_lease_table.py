#!/usr/bin/env python3
"""Hashed-bucket lease store compatible with writegate_lease.c.

Each path maps to one FNV-1a-64 bucket. A bucket may contain multiple records;
full-path comparison preserves correctness under hash collisions. Writes are
serialized per bucket with flock and committed by os.replace. The implementation
uses only the Python standard library and no daemon.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import sys
import time
from collections import defaultdict

MASK64 = (1 << 64) - 1


def lease_hash(path: str) -> int:
    h = 14695981039346656037
    for b in os.fsencode(path):
        h ^= b
        h = (h * 1099511628211) & MASK64
    return h


class IndexedLeaseStore:
    def __init__(self, directory: str):
        self.directory = os.path.abspath(directory)
        os.makedirs(self.directory, exist_ok=True)

    def bucket_file(self, path: str) -> str:
        return os.path.join(self.directory, f'{lease_hash(path):016x}.tsv')

    @staticmethod
    def _parse(file: str) -> list[dict]:
        if not os.path.exists(file):
            return []
        rows = []
        with open(file, encoding='utf-8') as f:
            for line in f:
                p = line.rstrip('\n').split('\t')
                if len(p) >= 3:
                    rows.append({'path': p[0], 'owner': p[1], 'expires': int(p[2]),
                                 'token': p[3] if len(p) > 3 else ''})
        return rows

    @staticmethod
    def _write(file: str, rows: list[dict]) -> None:
        tmp = f'{file}.tmp-{os.getpid()}-{time.time_ns()}'
        with open(tmp, 'w', encoding='utf-8') as f:
            for r in rows:
                f.write(f"{r['path']}\t{r['owner']}\t{r['expires']}\t{r['token']}\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, file)

    def _update_bucket(self, path: str, fn):
        bucket = self.bucket_file(path)
        lock = bucket + '.lock'
        with open(lock, 'w') as lf:
            fcntl.flock(lf, fcntl.LOCK_EX)
            try:
                rows = self._parse(bucket)
                result = fn(rows)
                self._write(bucket, rows)
                return result
            finally:
                fcntl.flock(lf, fcntl.LOCK_UN)

    def acquire(self, path: str, owner: str, ttl: int = 600, token: str | None = None) -> str:
        now = int(time.time())
        token = token or f'{os.getpid()}-{time.time_ns()}'

        def update(rows):
            rows[:] = [r for r in rows if r['expires'] > now and not (r['path'] == path and r['owner'] == owner)]
            rows.append({'path': path, 'owner': owner, 'expires': now + ttl, 'token': token})
            return token

        return self._update_bucket(path, update)

    def release(self, path: str, owner: str) -> None:
        def update(rows):
            rows[:] = [r for r in rows if not (r['path'] == path and r['owner'] == owner)]
        self._update_bucket(path, update)

    def check(self, path: str, owner: str, now: int | None = None) -> dict | None:
        now = int(time.time()) if now is None else now
        for r in self._parse(self.bucket_file(path)):
            if r['path'] == path and r['owner'] != owner and r['expires'] > now:
                return r
        return None

    def bulk_load(self, records: list[dict]) -> int:
        grouped = defaultdict(list)
        for r in records:
            grouped[self.bucket_file(r['path'])].append(r)
        for bucket, rows in grouped.items():
            lock = bucket + '.lock'
            with open(lock, 'w') as lf:
                fcntl.flock(lf, fcntl.LOCK_EX)
                self._write(bucket, rows)
                fcntl.flock(lf, fcntl.LOCK_UN)
        return len(grouped)

    def legacy_snapshot(self, output: str) -> int:
        rows = []
        for name in sorted(os.listdir(self.directory)):
            if name.endswith('.tsv'):
                rows.extend(self._parse(os.path.join(self.directory, name)))
        rows.sort(key=lambda r: r['path'])
        self._write(output, rows)
        return len(rows)

    def gc(self, now: int | None = None) -> int:
        now = int(time.time()) if now is None else now
        kept = 0
        for name in sorted(os.listdir(self.directory)):
            if not name.endswith('.tsv'):
                continue
            file = os.path.join(self.directory, name)
            rows = [r for r in self._parse(file) if r['expires'] > now]
            self._write(file, rows)
            kept += len(rows)
        return kept


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--index', default=os.environ.get('WG_LEASE_INDEX', '/tmp/wg-lease-index'))
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('acquire'); p.add_argument('path'); p.add_argument('owner'); p.add_argument('--ttl', type=int, default=600)
    p = sub.add_parser('release'); p.add_argument('path'); p.add_argument('owner')
    p = sub.add_parser('check'); p.add_argument('path'); p.add_argument('owner')
    p = sub.add_parser('snapshot'); p.add_argument('output')
    sub.add_parser('gc')
    a = ap.parse_args()
    store = IndexedLeaseStore(a.index)
    if a.cmd == 'acquire':
        print(store.acquire(a.path, a.owner, a.ttl))
    elif a.cmd == 'release':
        store.release(a.path, a.owner); print('released')
    elif a.cmd == 'check':
        hit = store.check(a.path, a.owner)
        print(json.dumps(hit, ensure_ascii=False) if hit else 'OK')
        sys.exit(1 if hit else 0)
    elif a.cmd == 'snapshot':
        print(store.legacy_snapshot(a.output))
    else:
        print(f'gc kept {store.gc()}')


if __name__ == '__main__':
    main()
