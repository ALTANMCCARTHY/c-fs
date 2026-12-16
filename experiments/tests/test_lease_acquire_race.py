"""Regression tests for fenced, atomic, concurrently acquired symbol leases."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from cfs.symbol import symbol_lease_table as leases
from pipeline.lease_acquire_race import concurrency

ROOT = Path(__file__).resolve().parents[1]
FORMAL = ROOT / 'results' / 'lease_acquire_race' / 'validation.json'
BASELINE = ROOT / 'results' / 'lease_acquire_race_baseline' / 'baseline.json'


class LeaseAcquireRaceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='cfs-lease-race-test-'))
        leases.LEASE_FILE = str(self.tmp / 'leases.tsv')
        leases.LOCK_FILE = leases.LEASE_FILE + '.lock'
        self.target = str(self.tmp / 'contract.py')

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_fenced_renew_and_release(self):
        first = leases.acquire(self.target, 'A', 60, 'api')
        second = leases.acquire(self.target, 'A', 60, 'api', expected_token=first)
        self.assertNotEqual(first, second)
        with self.assertRaises(leases.LeaseFencingError):
            leases.acquire(self.target, 'A', 60, 'api', expected_token=first)
        self.assertFalse(leases.release(self.target, 'A', token=first))
        self.assertEqual(leases.check(self.target, 'B')['token'], second)
        self.assertTrue(leases.release(self.target, 'A', token=second))
        self.assertIsNone(leases.check(self.target, 'B'))

    def test_missing_and_nonowner_tokens_fail_closed(self):
        token = leases.acquire(self.target, 'A', 60, 'api')
        with self.assertRaises(leases.LeaseFencingError):
            leases.release(self.target, 'A')
        self.assertFalse(leases.release(self.target, 'B', token='invalid'))
        self.assertEqual(leases.check(self.target, 'B')['token'], token)

    def test_ttl_exact_boundary(self):
        leases.acquire(self.target, 'A', 30, 'api')
        row = next(r for r in leases._read() if r['path'] == self.target)
        self.assertIsNotNone(leases.check(self.target, 'B', now=row['expires'] - 1))
        self.assertIsNone(leases.check(self.target, 'B', now=row['expires']))
        self.assertIsNone(leases.check(self.target, 'B', now=row['expires'] + 1))

    def test_nested_lock_is_reentrant(self):
        token = leases._locked(lambda: leases.acquire(self.target, 'A', 60, 'api'))
        self.assertTrue(leases._locked(lambda: leases.release(self.target, 'A', token=token)))

    def test_small_direct_process_race(self):
        out = self.tmp / 'small-race'
        result, checks = concurrency(out, ROOT / 'cfs' / 'symbol' / 'symbol_lease_table.py',
                                     blocks=1, workers=4, seed=20261208, formal=True)
        self.assertEqual(result['errors'], 0)
        self.assertEqual(result['completed'], 4)
        self.assertEqual(result['unique_returned_tokens'], 4)
        self.assertTrue(all(c['passed'] for c in checks), [c for c in checks if not c['passed']])

    def test_formal_validation_and_independent_audit(self):
        result = json.loads(FORMAL.read_text(encoding='utf-8'))
        audit_path = FORMAL.with_name('audit.json')
        self.assertEqual(result['status'], 'passed')
        self.assertEqual(result['checks_passed'], result['checks_total'])
        self.assertEqual(result['concurrent']['worker_processes'], 288)
        self.assertEqual(result['concurrent']['errors'], 0)
        self.assertEqual(result['concurrent']['unique_returned_tokens'], 288)
        self.assertTrue(audit_path.exists())
        audit = json.loads(audit_path.read_text(encoding='utf-8'))
        self.assertEqual(audit['status'], 'passed')
        self.assertEqual(audit['checks_passed'], audit['checks_total'])

    def test_legacy_failures_are_ablation_not_formal(self):
        baseline = json.loads(BASELINE.read_text(encoding='utf-8'))
        formal = json.loads(FORMAL.read_text(encoding='utf-8'))
        self.assertEqual(baseline['concurrent']['worker_processes'], 192)
        self.assertEqual(baseline['concurrent']['errors'], 183)
        self.assertTrue(baseline['fencing']['stale_release_deletes_current'])
        self.assertTrue(baseline['baseline_not_in_formal_counts'])
        self.assertTrue(formal['baseline_excluded_from_formal_counts'])

    def test_real_agent_metrics_remain_null(self):
        formal = json.loads(FORMAL.read_text(encoding='utf-8'))
        self.assertTrue(all(v is None for v in formal['real_agent_results'].values()))
        self.assertNotIn('execution_ready', formal['real_agent_results'])


if __name__ == '__main__':
    unittest.main()
