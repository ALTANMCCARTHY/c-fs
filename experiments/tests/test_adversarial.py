from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from pipeline.adversarial import CONFLICT, crash_case, concurrent_compatible, fork_case
from pipeline.granularity import BASE
from cfs.symbol.symbol_reaper import reap


class ForkLifetimeTest(unittest.TestCase):
    def test_fork_conflict_waits_for_last_process(self):
        with tempfile.TemporaryDirectory() as d:
            row = fork_case(Path(d).resolve(), 'fork-conflict', CONFLICT)
            self.assertTrue(row['target_is_base'], row)
            self.assertGreaterEqual(row['reject_records'], 1)
            self.assertEqual(row['shadow_leftovers'], [])

    def test_fork_compatible_commits_once(self):
        with tempfile.TemporaryDirectory() as d:
            payload = BASE.replace('return a + b', 'return b + a')
            row = fork_case(Path(d).resolve(), 'fork-compatible', payload)
            self.assertTrue(row['target_is_payload'], row)
            self.assertEqual(row['reject_records'], 0)
            self.assertEqual(row['shadow_leftovers'], [])


class ConcurrentCommitTest(unittest.TestCase):
    def test_stale_cow_candidate_is_refused_not_silently_lost(self):
        with tempfile.TemporaryDirectory() as d:
            row = concurrent_compatible(Path(d).resolve())
            self.assertFalse(row['silent_lost_update'], row)
            self.assertTrue(row['safe_serialization_or_merge'], row)
            self.assertIn('11', row['close_results'])
            self.assertEqual(row['shadow_leftovers'], [])


class CrashRecoveryTest(unittest.TestCase):
    def test_sigkill_preserves_target_and_reaper_cleans(self):
        with tempfile.TemporaryDirectory() as d:
            row = crash_case(Path(d).resolve(), reap=True)
            self.assertTrue(row['target_unchanged'], row)
            self.assertTrue(row['pre_reaper']['shadow_leftovers'])
            self.assertEqual(row['post_reaper']['shadow_leftovers'], [])
            self.assertTrue(row['target_unchanged_after_reaper'])

    def test_reaper_skips_live_writer(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            shadow = root / f'target.py.cfs-shadow-{os.getpid()}-1'
            shadow.write_text('partial')
            row = reap(shadow, root / 'rejects', None, force=False, min_age=0)
            self.assertEqual(row['action'], 'skipped')
            self.assertTrue(shadow.exists())


if __name__ == '__main__':
    unittest.main()
