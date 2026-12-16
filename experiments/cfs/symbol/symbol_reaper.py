#!/usr/bin/env python3
"""Conservative reaper for COW shadows left by SIGKILL or unclean shutdown.

The reaper never commits candidate bytes: an interrupted write may be partial.
It preserves the target, records hashes and provenance, then removes the shadow
and its base/refcount sidecars. Live writers are skipped unless --force is used
(the latter is intended only for controlled tests).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from pathlib import Path

MARK = '.cfs-shadow-'
SIDECARS = ('.cfs-base', '.cfs-refs')


def sha256(path: Path) -> str | None:
    try:
        h = hashlib.sha256()
        with path.open('rb') as f:
            for block in iter(lambda: f.read(1 << 20), b''):
                h.update(block)
        return h.hexdigest()
    except FileNotFoundError:
        return None


def writer_pid(path: Path) -> int | None:
    try:
        return int(path.name.rsplit(MARK, 1)[1].split('-', 1)[0])
    except (IndexError, ValueError):
        return None


def alive(pid: int | None) -> bool:
    if pid is None:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def reap(path: Path, reject_dir: Path, log: Path | None, force: bool, min_age: float) -> dict:
    path = path.resolve()
    target = Path(str(path).rsplit(MARK, 1)[0])
    pid = writer_pid(path)
    age = max(0.0, time.time() - path.stat().st_mtime) if path.exists() else None
    row = {'shadow': str(path), 'target': str(target), 'orphan_pid': pid,
           'age_seconds': age, 'action': 'skipped'}
    if not path.exists() or MARK not in path.name or path.name.endswith(SIDECARS):
        row['reason'] = 'not an existing primary shadow'
        return row
    if alive(pid) and not force:
        row['reason'] = 'writer pid is alive'
        return row
    if not force and age is not None and age < min_age:
        row['reason'] = 'younger than reaper grace period'
        return row
    row.update({
        'ts': time.time(), 'reaper_pid': os.getpid(),
        'shadow_sha256': sha256(path), 'target_sha256': sha256(target),
        'reason': 'unclean shutdown; uncommitted candidate may be partial and is never committed',
        'action': 'discard-uncommitted-shadow',
        'removed': [],
    })
    reject_dir.mkdir(parents=True, exist_ok=True)
    for p in (path, Path(str(path) + '.cfs-base'), Path(str(path) + '.cfs-refs')):
        try:
            p.unlink()
            row['removed'].append(str(p))
        except FileNotFoundError:
            pass
    record = reject_dir / f'cfs-reaper-{int(time.time())}-{os.getpid()}-{pid or 0}.json'
    record.write_text(json.dumps(row, ensure_ascii=False, indent=2) + '\n')
    row['record'] = str(record)
    if log:
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open('a', encoding='utf-8') as f:
            f.write(f'{int(time.time())} symbol-reaper {target} orphan_pid={pid}\n')
    return row


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('paths', nargs='*', type=Path)
    ap.add_argument('--root', type=Path)
    ap.add_argument('--reject-dir', type=Path, default=Path(os.environ.get('WG_REJECT_DIR', '/tmp')))
    ap.add_argument('--log', type=Path, default=Path(os.environ['WG_LOG']) if os.environ.get('WG_LOG') else None)
    ap.add_argument('--force', action='store_true')
    ap.add_argument('--min-age', type=float, default=300.0)
    args = ap.parse_args()
    paths = list(args.paths)
    if args.root:
        paths.extend(p for p in args.root.rglob(f'*{MARK}*') if not p.name.endswith(SIDECARS))
    rows = [reap(p, args.reject_dir, args.log, args.force, args.min_age) for p in dict.fromkeys(paths)]
    print(json.dumps({'reaped': sum(r['action'] == 'discard-uncommitted-shadow' for r in rows),
                      'skipped': sum(r['action'] == 'skipped' for r in rows), 'rows': rows},
                     ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
