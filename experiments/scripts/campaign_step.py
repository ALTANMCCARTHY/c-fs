#!/usr/bin/env python3
"""One supervised campaign step: heartbeat, queue selection, checkpoint, daily log."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CAMP = os.path.join(ROOT, 'campaign')
QUEUE = os.path.join(CAMP, 'queue.json')
HEARTBEAT = os.path.join(CAMP, 'heartbeat.json')
RECOVERY = os.path.join(CAMP, 'recovery.json')
DEADLINE = dt.datetime(2026, 12, 21, 1, 0, 0, tzinfo=dt.timezone(dt.timedelta(hours=8)))


def now():
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=8)))


def iso(ts=None):
    return (ts or now()).isoformat()


def load(path, default):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save(path, obj):
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def heartbeat(queue, extra=None):
    counts = {}
    for t in queue['tasks']:
        counts[t['status']] = counts.get(t['status'], 0) + 1
    running = next((t for t in queue['tasks'] if t['status'] == 'running'), None)
    pending = sorted((t for t in queue['tasks'] if t['status'] == 'pending'),
                     key=lambda t: -t.get('priority', 0))
    data = {
        'ts': iso(), 'pid': os.getpid(), 'status': 'active' if now() < DEADLINE else 'deadline_reached',
        'campaign': '多Agent写时协调14天连续研究', 'deadline': iso(DEADLINE),
        'queue_counts': counts,
        'current': running['id'] if running else None,
        'next': pending[0]['id'] if pending else None,
        'host': os.uname().nodename,
    }
    if extra:
        data.update(extra)
    save(HEARTBEAT, data)
    return data


def daily_report(queue):
    day = now().strftime('%Y-%m-%d')
    path = os.path.join(CAMP, 'daily', day + '.md')
    hb = load(HEARTBEAT, {})
    latest = []
    research_path = os.path.join(CAMP, 'research_log.md')
    if os.path.exists(research_path):
        with open(research_path, encoding='utf-8') as research:
            for line in research.read().splitlines():
                if line.startswith('# '):
                    if latest:
                        break
                    latest.append('#' + line)
                elif latest:
                    latest.append(line)
    lines = [
        f'# 连续研究日报 {day}', '',
        f"- 最近心跳：{hb.get('ts', '无')}",
        f"- 当前任务：{hb.get('current') or '无运行中 shell 任务；开发任务由定时接续推进'}",
        f"- 下一任务：{hb.get('next') or '无'}",
        f"- 队列状态：{hb.get('queue_counts', {})}", '',
    ]
    lines += latest + ['',
        '## 任务台账', '',
        '| 优先级 | 任务 | 类型 | 状态 | 尝试次数 | 最近日志 |',
        '|---|---|---|---|---|---|',
    ]
    for t in sorted(queue['tasks'], key=lambda x: -x.get('priority', 0)):
        lines.append(f"| {t.get('priority', 0)} | {t['id']} | {t['kind']} | {t['status']} | "
                     f"{t.get('attempts', 0)} | {t.get('log', '')} |")
    lines += ['', '## 证据纪律', '',
              '机制实测、算法分析、surrogate 与真实 Agent 结果分开记录；失败不删除；真实 CIR/Δ/Π 无凭证时保持空白。']
    with open(path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
    return path


def run_next():
    queue = load(QUEUE, {'tasks': []})
    runnable = [t for t in queue['tasks'] if t['kind'] == 'run' and t['status'] == 'pending']
    if not runnable:
        hb = heartbeat(queue, {'note': 'no runnable shell task; waiting for development work from scheduled research step'})
        daily_report(queue)
        print(json.dumps(hb, ensure_ascii=False))
        return 0
    task = sorted(runnable, key=lambda t: -t.get('priority', 0))[0]
    task['status'] = 'running'
    task['attempts'] = task.get('attempts', 0) + 1
    task['started_at'] = iso()
    queue['updated_at'] = iso()
    save(QUEUE, queue)
    save(RECOVERY, {'task_id': task['id'], 'command': task['command'], 'started_at': task['started_at'],
                    'attempt': task['attempts'], 'state': 'running'})
    heartbeat(queue)
    log_path = os.path.join(CAMP, 'logs', task['id'] + '-' + now().strftime('%Y%m%dT%H%M%S') + '.log')
    task['log'] = log_path
    save(QUEUE, queue)
    with open(log_path, 'w', encoding='utf-8') as log:
        log.write(f"$ {task['command']}\n")
        log.flush()
        try:
            proc = subprocess.run(task['command'], shell=True, cwd=ROOT, stdout=log,
                                  stderr=subprocess.STDOUT, timeout=task.get('timeout_s', 3600))
            rc = proc.returncode
            error = None
        except subprocess.TimeoutExpired:
            rc, error = 124, f"timeout after {task.get('timeout_s', 3600)}s"
            log.write('\n' + error + '\n')
        except Exception as exc:
            rc, error = 125, f'{type(exc).__name__}: {exc}'
            log.write('\n' + error + '\n')
    queue = load(QUEUE, {'tasks': []})
    task = next(t for t in queue['tasks'] if t['id'] == task['id'])
    task['finished_at'] = iso()
    task['returncode'] = rc
    if rc == 0:
        task['status'] = 'completed'
    elif task['attempts'] < task.get('max_attempts', 3):
        task['status'] = 'pending'
        task['last_error'] = error or f'rc={rc}'
    else:
        task['status'] = 'failed'
        task['last_error'] = error or f'rc={rc}'
    save(QUEUE, queue)
    save(RECOVERY, {'task_id': task['id'], 'finished_at': task['finished_at'], 'returncode': rc,
                    'state': task['status'], 'log': log_path})
    heartbeat(queue, {'last_returncode': rc, 'last_task': task['id']})
    daily_report(queue)
    print(json.dumps({'task': task['id'], 'returncode': rc, 'log': log_path}, ensure_ascii=False))
    return rc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--heartbeat-only', action='store_true')
    args = ap.parse_args()
    os.makedirs(os.path.join(CAMP, 'logs'), exist_ok=True)
    os.makedirs(os.path.join(CAMP, 'daily'), exist_ok=True)
    if args.heartbeat_only:
        queue = load(QUEUE, {'tasks': []})
        print(json.dumps(heartbeat(queue), ensure_ascii=False))
        return 0
    return run_next()


if __name__ == '__main__':
    sys.exit(main())
