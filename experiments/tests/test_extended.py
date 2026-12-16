"""Tests for the extended synthetic/adversarial suite."""
import os
import shutil
import tempfile
import unittest

from pipeline.granularity import run as run_granularity
from pipeline.stress import concurrency, ttl
from pipeline.write_paths import run_coverage

DOCUMENTED_BYPASSES = {'ctypes raw syscall', 'python hardlink alias'}


class WritePathCoverageTest(unittest.TestCase):
    def test_only_documented_bypasses_remain(self):
        tmp = tempfile.mkdtemp(prefix='cfs-coverage-')
        try:
            s = run_coverage(tmp)
            self.assertGreaterEqual(s['n_idioms'], 20)
            self.assertEqual(set(s['bypasses']), DOCUMENTED_BYPASSES)
            for row in s['rows']:
                if row['idiom'] not in DOCUMENTED_BYPASSES:
                    self.assertFalse(row['target_changed'], msg=f"bypass in {row['idiom']}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class GranularityTest(unittest.TestCase):
    def test_symbol_level_beats_path_level(self):
        tmp = tempfile.mkdtemp(prefix='cfs-gran-')
        try:
            s = run_granularity(tmp)
            self.assertEqual(s['symbol_level']['missed_conflicts'], 0)
            self.assertEqual(s['symbol_level']['false_refusals'], 0)
            self.assertGreater(s['path_level']['false_refusals'], 0)
            self.assertEqual(s['path_level']['missed_conflicts'], 0)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class StressTest(unittest.TestCase):
    def test_gate_preserves_invariant_under_concurrency(self):
        tmp = tempfile.mkdtemp(prefix='cfs-stress-')
        try:
            rows = concurrency(tmp, agents=(3,))
            gated = [r for r in rows if r['gated']][0]
            open_arm = [r for r in rows if not r['gated']][0]
            self.assertEqual(gated['lost_updates'], 0)
            self.assertEqual(gated['final'], 'seed')
            self.assertEqual(gated['refused'], 3)
            self.assertEqual(open_arm['lost_updates'], 2)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_ttl_expiry(self):
        tmp = tempfile.mkdtemp(prefix='cfs-ttl-')
        try:
            r = ttl(tmp)
            self.assertFalse(r['early_admitted'])
            self.assertTrue(r['late_admitted'])
            self.assertEqual(r['final'], 'b-late')
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
