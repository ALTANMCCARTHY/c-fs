"""End-to-end assertions for the experiment pipeline (no LLM required)."""
import json
import os
import shutil
import tempfile
import unittest

from pipeline.arms import run_arm
from pipeline.metrics import cir, delta, summarize, wilson_interval
from pipeline.runner import run_matrix
from pipeline.tasks import synthetic_tasks


class ArmBehaviorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='cfs-test-')
        self.conflict = synthetic_tasks()[0]
        self.compat = synthetic_tasks()[-1]

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_baseline_conflict_fails_integration(self):
        r = run_arm('baseline', self.conflict, os.path.join(self.tmp, 'b'), 0)
        self.assertEqual(r['cir'], 0)
        self.assertEqual(r['reject_count'], 0)

    def test_gated_arms_recover_conflict(self):
        for arm in ('seamlock', 'cfs', 'chook'):
            r = run_arm(arm, self.conflict, os.path.join(self.tmp, arm), 0)
            self.assertEqual(r['cir'], 1, msg=f'{arm} should recover the conflict')
            self.assertGreater(r['reject_count'], 0, msg=f'{arm} must emit a reject record')
            self.assertEqual(r['writes'][1]['errno'], 13)

    def test_compatible_tasks_pass_everywhere(self):
        for arm in ('baseline', 'seamlock', 'cfs', 'chook'):
            r = run_arm(arm, self.compat, os.path.join(self.tmp, arm + '-c'), 0)
            self.assertEqual(r['cir'], 1, msg=f'{arm} broke a compatible task')

    def test_chook_emits_observation_events(self):
        r = run_arm('chook', self.conflict, os.path.join(self.tmp, 'hook'), 0)
        hook = os.path.join(r['work'], 'hook-events.jsonl')
        self.assertTrue(os.path.exists(hook))
        with open(hook, encoding='utf-8') as f:
            self.assertGreater(len(f.readlines()), 0)


class MetricsTest(unittest.TestCase):
    def test_wilson(self):
        lo, hi = wilson_interval(50, 100)
        self.assertAlmostEqual((lo + hi) / 2, 0.5, delta=0.03)
        self.assertLess(lo, 0.5)
        self.assertGreater(hi, 0.5)

    def test_cir_and_delta(self):
        records = [
            {'arm': 'cfs', 'task_id': 't1', 'repeat': 0, 'cir': 1},
            {'arm': 'cfs', 'task_id': 't2', 'repeat': 0, 'cir': 0},
            {'arm': 'seamlock', 'task_id': 't1', 'repeat': 0, 'cir': 1},
            {'arm': 'seamlock', 'task_id': 't2', 'repeat': 0, 'cir': 1},
        ]
        self.assertEqual(cir(records, 'cfs')['cir'], 0.5)
        self.assertEqual(cir(records, 'seamlock')['cir'], 1.0)
        d = delta(records, 'cfs', 'seamlock')
        self.assertEqual(d['n_pairs'], 2)
        self.assertAlmostEqual(d['delta'], -0.5)


class RunnerTest(unittest.TestCase):
    def test_matrix_and_resume(self):
        out = tempfile.mkdtemp(prefix='cfs-matrix-')
        try:
            s1 = run_matrix(repeats=1, out_dir=out)
            self.assertEqual(s1['new_runs'], 24)  # 4 arms × 6 tasks × 1 repeat
            self.assertEqual(s1['per_arm']['baseline']['cir'], 0.5)
            self.assertEqual(s1['per_arm']['cfs']['cir'], 1.0)
            self.assertEqual(s1['per_arm']['seamlock']['cir'], 1.0)
            self.assertLess(s1['delta_cfs_minus_seamlock']['delta'], 1e-9)
            s2 = run_matrix(repeats=1, out_dir=out)
            self.assertEqual(s2['new_runs'], 0)
            self.assertEqual(s2['n_runs'], 24)
        finally:
            shutil.rmtree(out, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()


class RelativePathRegressionTest(unittest.TestCase):
    def test_relative_out_dir(self):
        out = 'results-test-relative'
        try:
            s = run_matrix(repeats=1, out_dir=out, arms=('baseline', 'cfs'))
            self.assertEqual(s['per_arm']['cfs']['cir'], 1.0)
            self.assertEqual(s['per_arm']['baseline']['cir'], 0.5)
        finally:
            shutil.rmtree(os.path.abspath(out), ignore_errors=True)
