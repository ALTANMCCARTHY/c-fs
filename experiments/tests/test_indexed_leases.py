import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from cfs.indexed_lease_table import IndexedLeaseStore, lease_hash

ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / 'cfs' / 'writegate_lease.so'


class IndexedStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='cfs-index-test-'))
        self.store = IndexedLeaseStore(str(self.tmp / 'index'))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_fnv1a_known_vector(self):
        self.assertEqual(f'{lease_hash("abc"):016x}', 'e71fa2190541574b')

    def test_acquire_reentrant_check_release(self):
        path = str(self.tmp / 'a.py')
        first = self.store.acquire(path, 'A', ttl=60)
        self.assertIsNotNone(self.store.check(path, 'B'))
        self.assertIsNone(self.store.check(path, 'A'))
        second = self.store.acquire(path, 'A', ttl=60)
        self.assertNotEqual(first, second)
        rows = self.store._parse(self.store.bucket_file(path))
        self.assertEqual(len([r for r in rows if r['path'] == path and r['owner'] == 'A']), 1)
        self.store.release(path, 'A')
        self.assertIsNone(self.store.check(path, 'B'))

    def test_bucket_collision_still_compares_full_path(self):
        target = str(self.tmp / 'target.py')
        collision = str(self.tmp / 'different-path.py')
        now = int(time.time()) + 60
        # Artificially place two paths in one bucket to exercise collision logic.
        self.store._write(self.store.bucket_file(target), [
            {'path': target, 'owner': 'A', 'expires': now, 'token': 'a'},
            {'path': collision, 'owner': 'X', 'expires': now, 'token': 'x'},
        ])
        self.assertEqual(self.store.check(target, 'B')['owner'], 'A')
        self.assertIsNone(self.store.check(target, 'A'))
        self.assertIsNone(self.store.check(str(self.tmp / 'unrelated.py'), 'B'))

    def test_snapshot(self):
        now = int(time.time()) + 60
        records = [{'path': str(self.tmp / f'{i}.py'), 'owner': f'A{i}', 'expires': now, 'token': str(i)}
                   for i in range(10)]
        self.store.bulk_load(records)
        output = self.tmp / 'snapshot.tsv'
        self.assertEqual(self.store.legacy_snapshot(str(output)), 10)
        self.assertEqual(len(output.read_text().splitlines()), 10)

    def write(self, target, leases, indexed, agent, content):
        env = dict(os.environ, LD_PRELOAD=str(GATE), WG_AGENT=agent, WG_LEASES=str(leases),
                   WG_REJECT_DIR=str(self.tmp / 'rejects'))
        env.pop('WG_LOG', None)
        if indexed:
            env['WG_LEASE_INDEX'] = str(self.tmp / 'index')
        else:
            env.pop('WG_LEASE_INDEX', None)
        return subprocess.run([sys.executable, '-c', f"open({str(target)!r}, 'w').write({content!r})"],
                              env=env, capture_output=True, text=True)

    def test_real_gate_linear_and_indexed_equivalence(self):
        (self.tmp / 'rejects').mkdir()
        target = self.tmp / 'target.py'
        target.write_text('base')
        now = int(time.time()) + 60
        record = {'path': str(target), 'owner': 'A', 'expires': now, 'token': 't'}
        self.store.bulk_load([record])
        leases = self.tmp / 'leases.tsv'
        leases.write_text(f'{target}\tA\t{now}\tt\n')
        for indexed in (False, True):
            target.write_text('base')
            p = self.write(target, leases, indexed, 'B', 'bad')
            self.assertNotEqual(p.returncode, 0)
            self.assertEqual(target.read_text(), 'base')
            p = self.write(target, leases, indexed, 'A', 'owner')
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(target.read_text(), 'owner')

    def test_indexed_ttl(self):
        (self.tmp / 'rejects').mkdir(exist_ok=True)
        target = self.tmp / 'ttl.py'
        target.write_text('base')
        leases = self.tmp / 'empty.tsv'
        leases.write_text('')
        self.store.acquire(str(target), 'A', ttl=2)
        p = self.write(target, leases, True, 'B', 'early')
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(target.read_text(), 'base')
        time.sleep(2.2)
        p = self.write(target, leases, True, 'B', 'late')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(target.read_text(), 'late')


if __name__ == '__main__':
    unittest.main()
