"""Task model and synthetic/CooperBench task sources.

Synthetic tasks are used only for pipeline validation: they are deterministic,
require no LLM, and exercise the same arm/gate/metrics code path as real runs.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Iterable

BASE_CONTRACT = 'def api(a, b):\n    return a + b\n'
A_CONTRACT = 'def api(a, b, c):\n    return a + b + c\n'
B_CONTRACT = 'def api(a, b, *, scale=1):\n    return (a + b) * scale\n'
COMPAT_CONTRACT = 'def api(a, b):\n    return a + b  # docstring clarified\n'
IMPL = 'from contract import api\n\n\ndef run(x):\n    return api(x, 1)\n'
IMPL_FIXED = 'from contract import api\n\n\ndef run(x):\n    return api(x, 1, 0)\n'
TEST_API = ('import unittest\nfrom contract import api\n\n\nclass T(unittest.TestCase):\n'
            '    def test_api(self):\n        self.assertEqual(api(1, 2, 0), 3)\n')
TEST_RUN = ('import unittest\nfrom impl import run\n\n\nclass T(unittest.TestCase):\n'
            '    def test_run(self):\n        self.assertEqual(run(5), 6)\n')
TEST_API_COMPAT = ('import unittest\nfrom contract import api\n\n\nclass T(unittest.TestCase):\n'
                   '    def test_api(self):\n        self.assertEqual(api(1, 2), 3)\n')


@dataclass
class Task:
    task_id: str
    repo: str
    kind: str  # 'contract_conflict' | 'compatible'
    language: str = 'python'
    difficulty: int = 0
    seed_contract: str = BASE_CONTRACT
    a_contract: str = A_CONTRACT
    b_contract: str = B_CONTRACT
    a_impl: str = IMPL
    b_impl: str = IMPL_FIXED
    test_api: str = TEST_API
    test_run: str = TEST_RUN
    metadata: dict = field(default_factory=dict)


def synthetic_tasks() -> list[Task]:
    tasks = []
    for i in range(3):
        tasks.append(Task(task_id=f'syn-conflict-{i}', repo='synthetic', kind='contract_conflict', difficulty=i))
    for i in range(3):
        tasks.append(Task(task_id=f'syn-compat-{i}', repo='synthetic', kind='compatible', difficulty=i,
                          a_contract=COMPAT_CONTRACT, b_contract=BASE_CONTRACT,
                          a_impl=IMPL, b_impl=IMPL, test_api=TEST_API_COMPAT))
    return tasks


def seed_workspace(task: Task, work: str) -> None:
    os.makedirs(os.path.join(work, 'tests'), exist_ok=True)
    files = {
        'contract.py': task.seed_contract,
        'impl.py': task.a_impl,
        'tests/test_api.py': task.test_api,
        'tests/test_run.py': task.test_run,
    }
    for rel, content in files.items():
        with open(os.path.join(work, rel), 'w', encoding='utf-8') as f:
            f.write(content)


def load_cooperbench_sample(path: str) -> list[Task]:
    """Load the frozen 40-task sample produced in Phase 0.

    These tasks describe real CooperBench work items; executing them requires
    the real benchmark harness and LLM agents (see run_two_weeks.sh).
    """
    with open(path, encoding='utf-8') as f:
        raw = json.load(f)
    tasks = []
    items = raw if isinstance(raw, list) else raw.get('tasks', raw.get('items', []))
    for i, item in enumerate(items):
        tasks.append(Task(
            task_id=str(item.get('task_id', item.get('id', f'cb-{i}'))),
            repo=str(item.get('repo', 'cooperbench')),
            kind='contract_conflict',
            language=str(item.get('language', 'python')),
            difficulty=int(item.get('difficulty', item.get('quintile', 0))),
            metadata=item,
        ))
    return tasks


def iter_tasks(source: str, sample_path: str | None = None) -> Iterable[Task]:
    if source == 'synthetic':
        return synthetic_tasks()
    if source == 'cooperbench':
        if not sample_path:
            raise ValueError('cooperbench source requires sample_path')
        return load_cooperbench_sample(sample_path)
    raise ValueError(f'unknown task source: {source}')
