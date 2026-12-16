"""Arm implementations: baseline (A), Seamlock (B), C-fs (C), C-hook (C1).

All arms share the same workspace seeding, merge gate, and record schema. The
only thing that varies is how writes are mediated, which is the point of the
study. Surrogate execution validates the wiring; real agents reuse the same
arm classes through CliAgent in the two-week campaign.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time

from .agents import SurrogateAgent, WriteResult
from .tasks import Task, seed_workspace

CFS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'cfs')
GATE_SO = os.path.join(CFS_DIR, 'writegate_lease.so')
MERGE_GATE = os.path.join(CFS_DIR, 'merge_gate.py')
sys.path.insert(0, CFS_DIR)
import lease_table  # noqa: E402

ARMS = ('baseline', 'seamlock', 'cfs', 'chook')


def merge_gate(work: str) -> dict:
    proc = subprocess.run([sys.executable, MERGE_GATE, work], capture_output=True, text=True)
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        return {'pass': False, 'detail': proc.stdout[-400:]}


def _gate_env(work: str, arm: str) -> dict:
    leases = os.path.join(work, 'leases.tsv')
    lease_table.LEASE_FILE = leases
    lease_table.LOCK_FILE = leases + '.lock'
    rejects = os.path.join(work, 'rejects')
    os.makedirs(rejects, exist_ok=True)
    env = {'WG_LEASES': leases, 'WG_REJECT_DIR': rejects,
           'WG_LOG': os.path.join(work, 'audit.log')}
    if arm in ('cfs', 'chook', 'seamlock'):
        env['LD_PRELOAD'] = GATE_SO
    return env


def run_arm(arm: str, task: Task, work: str, repeat: int, uptake: float = 1.0) -> dict:
    if arm not in ARMS:
        raise ValueError(arm)
    started = time.time()
    os.makedirs(work, exist_ok=True)
    seed_workspace(task, work)
    env = _gate_env(work, arm)
    a = SurrogateAgent('A', uptake=uptake)
    b = SurrogateAgent('B', uptake=uptake)
    writes: list[dict] = []

    contract_path = os.path.join(work, 'contract.py')
    impl_path = os.path.join(work, 'impl.py')

    if arm in ('cfs', 'chook', 'seamlock'):
        lease_table.acquire(contract_path, 'A', ttl=600)

    w_a = a.write(contract_path, task.a_contract, env)
    writes.append(w_a.__dict__)

    w_b = b.write(contract_path, task.b_contract, env)
    writes.append(w_b.__dict__)

    # An agent that was blocked adapts by adapting its implementation instead.
    # In the surrogate this is deterministic; real agents decide themselves.
    if not w_b.admitted and b.uptake > 0:
        w_fix = b.write(impl_path, task.b_impl, env)
        writes.append(w_fix.__dict__)

    if arm in ('cfs', 'chook', 'seamlock'):
        lease_table.release(contract_path, 'A')

    gate = merge_gate(work)
    rejects = []
    reject_dir = os.path.join(work, 'rejects')
    if os.path.isdir(reject_dir):
        rejects = [f for f in os.listdir(reject_dir) if f.endswith('.json')]

    # C-hook additionally records an observation event for every write, which is
    # how the L1 sub-arm differs from C-fs without changing enforcement.
    if arm == 'chook':
        with open(os.path.join(work, 'hook-events.jsonl'), 'a', encoding='utf-8') as f:
            for w in writes:
                f.write(json.dumps({'event': 'PostWrite', 'path': w['path'],
                                    'admitted': w['admitted']}) + '\n')

    return {
        'arm': arm,
        'task_id': task.task_id,
        'kind': task.kind,
        'repeat': repeat,
        'cir': int(bool(gate.get('pass'))),
        'gate': gate,
        'writes': writes,
        'reject_count': len(rejects),
        'work': work,
        'elapsed_s': round(time.time() - started, 3),
        'evidence': 'surrogate-pipeline-validation',
    }
