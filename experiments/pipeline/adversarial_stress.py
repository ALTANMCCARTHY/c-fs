"""Fixed-seed repeated adversarial schedules for the symbol COW gate."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import random
import subprocess
from pathlib import Path

from pipeline.adversarial import CONFLICT, crash_case, concurrent_compatible, fork_case
from pipeline.granularity import BASE

ROOT = Path(__file__).resolve().parents[1]
SEED = 20261207


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--repeats', type=int, default=30)
    ap.add_argument('--out', type=Path, default=ROOT / 'results' / 'adversarial' / 'stress')
    args = ap.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(SEED)
    raw_path = out / 'raw.jsonl'
    rows = []
    with raw_path.open('w', encoding='utf-8') as raw:
        for i in range(args.repeats):
            order = (0, 1) if rng.random() < 0.5 else (1, 0)
            work = out / 'rounds' / f'round_{i:02d}'
            row = {
                'round': i, 'seed': SEED, 'release_order': list(order),
                'fork_conflict': fork_case(work, 'fork-conflict', CONFLICT),
                'fork_compatible': fork_case(work, 'fork-compatible', BASE.replace('return a + b', 'return b + a')),
                'concurrent_compatible': concurrent_compatible(work, order),
                'sigkill_orphan': crash_case(work, reap=True),
            }
            rows.append(row)
            raw.write(json.dumps(row, ensure_ascii=False) + '\n')
            raw.flush()
            (out / 'progress.json').write_text(json.dumps({'completed': i + 1, 'repeats': args.repeats}) + '\n')
    summary = {
        'schema': 1, 'seed': SEED, 'repeats': args.repeats,
        'python': platform.python_version(),
        'platform': platform.platform(),
        'gcc': subprocess.check_output(['gcc', '--version'], text=True).splitlines()[0],
        'gate_source_sha256': digest(ROOT / 'cfs' / 'symbol' / 'writegate_symbol.c'),
        'gate_binary_sha256': digest(ROOT / 'cfs' / 'symbol' / 'writegate_symbol.so'),
        'fork_conflict_contained': sum(r['fork_conflict']['target_is_base'] and not r['fork_conflict']['shadow_leftovers'] for r in rows),
        'fork_compatible_committed': sum(r['fork_compatible']['target_is_payload'] and not r['fork_compatible']['shadow_leftovers'] for r in rows),
        'concurrent_no_silent_lost_update': sum(not r['concurrent_compatible']['silent_lost_update'] for r in rows),
        'concurrent_safe_serialization': sum(r['concurrent_compatible']['safe_serialization_or_merge'] for r in rows),
        'concurrent_stale_eagain': sum('11' in r['concurrent_compatible']['close_results'] for r in rows),
        'crash_target_preserved': sum(r['sigkill_orphan']['target_unchanged'] for r in rows),
        'crash_reaped_clean': sum(not r['sigkill_orphan']['post_reaper']['shadow_leftovers'] and r['sigkill_orphan']['target_unchanged_after_reaper'] for r in rows),
        'evidence': 'mechanism-level real processes; not LLM Agent results',
    }
    (out / 'stress.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
