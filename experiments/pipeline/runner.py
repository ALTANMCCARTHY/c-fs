"""Run orchestration with JSONL logging and resume support."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import time

from .arms import ARMS, run_arm
from .metrics import summarize
from .tasks import iter_tasks

RESULTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'results')


def _run_key(arm: str, task_id: str, repeat: int) -> str:
    return hashlib.sha1(f'{arm}|{task_id}|{repeat}'.encode()).hexdigest()[:12]


def run_matrix(source: str = 'synthetic', arms: tuple[str, ...] = ARMS, repeats: int = 2,
               out_dir: str = RESULTS, sample_path: str | None = None,
               uptake: float = 1.0) -> dict:
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    jsonl_path = os.path.join(out_dir, 'runs.jsonl')
    done = set()
    if os.path.exists(jsonl_path):
        with open(jsonl_path, encoding='utf-8') as f:
            for line in f:
                try:
                    r = json.loads(line)
                    done.add((r['arm'], r['task_id'], r['repeat']))
                except json.JSONDecodeError:
                    continue

    tasks = list(iter_tasks(source, sample_path))
    new_records = []
    with open(jsonl_path, 'a', encoding='utf-8') as out:
        for arm in arms:
            for task in tasks:
                for repeat in range(repeats):
                    if (arm, task.task_id, repeat) in done:
                        continue
                    work = os.path.join(out_dir, 'work', _run_key(arm, task.task_id, repeat))
                    record = run_arm(arm, task, work, repeat, uptake=uptake)
                    record['run_key'] = _run_key(arm, task.task_id, repeat)
                    record['ts'] = time.time()
                    out.write(json.dumps(record, ensure_ascii=False) + '\n')
                    out.flush()
                    new_records.append(record)

    all_records = []
    with open(jsonl_path, encoding='utf-8') as f:
        for line in f:
            all_records.append(json.loads(line))
    summary = summarize(all_records)
    summary['new_runs'] = len(new_records)
    with open(os.path.join(out_dir, 'summary.json'), 'w', encoding='utf-8') as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    return summary


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--source', default='synthetic')
    ap.add_argument('--arms', default=','.join(ARMS))
    ap.add_argument('--repeats', type=int, default=2)
    ap.add_argument('--out', default=RESULTS)
    ap.add_argument('--sample-path')
    ap.add_argument('--uptake', type=float, default=1.0)
    args = ap.parse_args()
    summary = run_matrix(source=args.source, arms=tuple(args.arms.split(',')),
                         repeats=args.repeats, out_dir=args.out,
                         sample_path=args.sample_path, uptake=args.uptake)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
