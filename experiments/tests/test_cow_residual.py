import json
from pathlib import Path
import tempfile
import unittest

from pipeline import cow_residual as cr
from pipeline import cow_residual_validate as crv
from pipeline import persistent_symbol as ps
from pipeline.granularity import BASE


class CowResidualTests(unittest.TestCase):
    def setUp(self):
        self.tmp_obj = tempfile.TemporaryDirectory(prefix='cfs-cow-residual-test-')
        self.tmp = Path(self.tmp_obj.name)
        self.server = ps.Server(self.tmp, 'test')
        self.server.start()
        self.old_so = ps.PERSISTENT_SO
        self.old_writer_env = ps.writer_env
        ps.PERSISTENT_SO = cr.PROFILED_SO
        def profiled_env(work, socket_path):
            env = self.old_writer_env(work, socket_path)
            env['WG_PROFILE'] = str(work / 'profile.jsonl')
            return env
        ps.writer_env = profiled_env

    def tearDown(self):
        ps.PERSISTENT_SO = self.old_so
        ps.writer_env = self.old_writer_env
        self.server.stop()
        self.tmp_obj.cleanup()

    def test_three_arm_smoke_and_buffered_event_pairing(self):
        for arm in cr.ARMS:
            with self.subTest(arm=arm):
                row = cr.write_run(self.tmp, 2, 0, arm, 2, self.server.socket)
                self.assertTrue(row['all_checks'], row)
        profile = self.tmp / 'work' / 'write-n2-b0000-profiled-admit' / 'profile.jsonl'
        rows = [json.loads(x) for x in profile.read_text().splitlines()]
        self.assertEqual(['open', 'close', 'open', 'close'], [r['event'] for r in rows])
        self.assertTrue(all(r['verdict_ns'] > 0 for r in rows if r['event'] == 'close'))

    def test_profiled_conflict_and_forged_response_fail_closed(self):
        work = self.tmp / 'conflict'
        target = ps.prepare(work)
        conflict = BASE.replace('def api(a, b):', 'def api(a, b, c):')
        row = ps.run_writer(work, target, conflict, self.server.socket)
        self.assertEqual(13, row['close_errno'])
        self.assertEqual(BASE, row['final_text'])
        self.assertEqual(1, row['reject_records'])
        self.assertEqual({'event_count': True, 'close_errno_match': True, 'verdict_timed': True},
                         crv.profile_check(work, [13]))
        malformed = ps.run_malformed_response(self.tmp)
        self.assertTrue(malformed['all_checks'], malformed)
        self.assertTrue(all(crv.profile_check(self.tmp / 'malformed-response', [13]).values()))

    def test_profiled_stale_occ_and_explicit_retry(self):
        row = crv.run_stale_retry(self.tmp, self.server.socket)
        self.assertTrue(row['all_checks'], row)
        self.assertEqual(11, row['initial'][1]['report']['close_errno'])
        self.assertIsNone(row['retry']['close_errno'])


if __name__ == '__main__':
    unittest.main()
