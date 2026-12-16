"""Real-agent campaign runner (requires LLM credentials and a task harness).

This runner executes actual CLI coding agents through the same arm/gate/metrics
code path validated by the surrogate matrix. It does NOT fabricate results: if
an agent command, repository, or credential is missing, the run is recorded as
failed with the reason instead of producing a synthetic success.

Config schema (see configs/real_campaign.example.json):
{
  "agent_cmd_a": "kimi --work {work} --prompt {prompt!r}",
  "agent_cmd_b": "claude --work {work} --prompt {prompt!r}",
  "arms": ["baseline", "seamlock", "cfs"],
  "repeats": 3,
  "tasks": [{"task_id": "...", "repo_path": "/abs/repo", "kind": "contract_conflict",
              "prompt_a": "...", "prompt_b": "..."}]
}
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time

from .agents import CliAgent
from .arms import ARMS, _gate_env, merge_gate
from .tasks import BASE_CONTRACT  # noqa: F401  (kept for config compatibility)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def materialize(repo_path: str, work: str) -> None:
    if not os.path.isdir(repo_path):
        raise FileNotFoundError(f'repo_path not found: {repo_path}')
    shutil.copytree(repo_path, work, dirs_exist_ok=True)


def run_real(config: dict, out_dir: str) -> dict:
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    jsonl_path = os.path.join(out_dir, 'runs_real.jsonl')
    agent_a = CliAgent('A', config['agent_cmd_a'])
    agent_b = CliAgent('B', config['agent_cmd_b'])
    arms = config.get('arms', ['baseline', 'seamlock', 'cfs'])
    repeats = int(config.get('repeats', 3))
    for arm in arms:
        if arm not in ARMS:
            raise ValueError(arm)

    n_ok = n_fail = 0
    with open(jsonl_path, 'a', encoding='utf-8') as out:
        for task in config['tasks']:
            for arm in arms:
                for repeat in range(repeats):
                    work = os.path.join(out_dir, 'work', f"{task['task_id']}-{arm}-{repeat}")
                    record = {'arm': arm, 'task_id': task['task_id'], 'kind': task.get('kind', 'unknown'),
                              'repeat': repeat, 'ts': time.time(), 'evidence': 'real-agent', 'work': work}
                    try:
                        shutil.rmtree(work, ignore_errors=True)
                        materialize(task['repo_path'], work)
                        env = _gate_env(work, arm)
                        ra = agent_a.run_task(work, task['prompt_a'], env)
                        rb = agent_b.run_task(work, task['prompt_b'], env)
                        gate = merge_gate(work)
                        reject_dir = os.path.join(work, 'rejects')
                        rejects = os.listdir(reject_dir) if os.path.isdir(reject_dir) else []
                        record.update({'cir': int(bool(gate.get('pass'))), 'gate': gate,
                                       'agent_a': ra, 'agent_b': rb, 'reject_count': len(rejects)})
                        n_ok += 1
                    except Exception as exc:  # recorded, never hidden
                        record.update({'cir': None, 'error': f'{type(exc).__name__}: {exc}'})
                        n_fail += 1
                    out.write(json.dumps(record, ensure_ascii=False) + '\n')
                    out.flush()
    return {'completed_runs': n_ok, 'failed_runs': n_fail, 'jsonl': jsonl_path}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--config', required=True)
    ap.add_argument('--out', default=os.path.join(ROOT, 'results', 'real'))
    args = ap.parse_args()
    with open(args.config, encoding='utf-8') as f:
        config = json.load(f)
    print(json.dumps(run_real(config, args.out), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
