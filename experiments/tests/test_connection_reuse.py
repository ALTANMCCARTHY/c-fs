import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from pipeline import ast_cost_breakdown as cost
from pipeline import connection_reuse as cr
from pipeline import persistent_symbol as ps


class ConnectionReuseTests(unittest.TestCase):
    def setUp(self):
        self.tmp_obj = tempfile.TemporaryDirectory(prefix='cfs-reuse-test-')
        self.tmp = Path(self.tmp_obj.name)

    def tearDown(self):
        self.tmp_obj.cleanup()

    def test_valid_denial_reuses_connection_and_fork_is_isolated(self):
        server = cr.ReuseServer(self.tmp, 'semantic')
        server.start()
        try:
            denial = cr.run_valid_denial_reuse(self.tmp, server)
            fork = cr.run_fork_cache_isolation(self.tmp, server)
        finally:
            server.stop()
        self.assertTrue(denial['all_checks'], denial)
        self.assertEqual([1, 2, 3, 4], [e['request_on_connection'] for e in denial['verdicts']])
        self.assertTrue(fork['all_checks'], fork)

    def test_half_close_never_replays_interrupted_candidate(self):
        row = cr.run_half_close(self.tmp)
        self.assertTrue(row['all_checks'], row)
        self.assertEqual([None, 13, None], [r['errno'] for r in row['row']['rows']])

    def test_restart_stale_fd_requires_explicit_third_write(self):
        row = cr.run_restart_stale_fd(self.tmp)
        self.assertTrue(row['all_checks'], row)
        self.assertEqual([None, 13, None], [r['errno'] for r in row['rows']])

    def test_inflight_sigkill_fails_closed_and_recovers(self):
        row = cr.run_inflight_crash(self.tmp)
        self.assertTrue(row['all_checks'], row)
        self.assertEqual(-9, row['crash']['server_returncode'])

    def test_missing_malformed_and_frozen_binaries(self):
        self.assertTrue(cr.run_missing_socket(self.tmp)['all_checks'])
        self.assertTrue(cr.run_malformed_response(self.tmp)['all_checks'])
        self.assertEqual('3e58d0312216b68aed7f97ab59394dbc479d79bf78dbc634a890a06569a1aab2',
                         cr.digest(cr.FROZEN_FRESH_SO))
        self.assertEqual('8f2a2ada963c10bca3358f9a612081cefa029180d59c3832cf43d81c0704007e',
                         cr.digest(cr.FROZEN_PERSISTENT_SO))
        self.assertEqual('2807860fda2c44e6b6ac15d1df2c8e132b95c8a906fd3c6c2196cb6f548884fd',
                         cr.digest(cr.SYMBOL_DIR / 'writegate_symbol_profiled.so'))
        env = cr.writer_env(self.tmp, Path('/tmp/explicit-reuse.sock'))
        self.assertEqual(str(cr.REUSE_SO), env['LD_PRELOAD'])
        self.assertEqual('/tmp/explicit-reuse.sock', env['WG_SYMBOL_SOCKET'])
        self.assertNotIn('WG_SYMBOL_SOCKET', cost.clean_env())

    def test_four_arm_smoke_and_connection_audit(self):
        out = self.tmp / 'benchmark'
        proc = subprocess.run([sys.executable, '-m', 'pipeline.connection_reuse_bench',
                               '--out', str(out), '--sizes', '2', '--blocks', '1',
                               '--writes', '5', '--bootstrap', '100'],
                              cwd=cr.ROOT, capture_output=True, text=True, timeout=120)
        self.assertEqual(0, proc.returncode, proc.stdout[-2000:] + proc.stderr[-3000:])
        audit = json.loads((out / 'audit.json').read_text())
        self.assertTrue(audit['all_checks_pass'], audit)
        self.assertEqual(20, audit['actual_writes'])
        self.assertEqual({'reuse-audit-admit': 1, 'reuse-lite-admit': 0},
                         audit['actual_reuse_connection_open_events'])
        self.assertEqual({'reuse-audit-admit': 1, 'reuse-lite-admit': 1},
                         audit['distinct_reuse_connections_from_verdicts'])
        self.assertEqual(5, audit['persistent_connections_by_protocol'])


if __name__ == '__main__':
    unittest.main()
