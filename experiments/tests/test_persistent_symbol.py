import json
from pathlib import Path
import tempfile
import unittest

from pipeline import persistent_symbol as ps
from pipeline.granularity import BASE


class PersistentSymbolTests(unittest.TestCase):
    def setUp(self):
        self.tmp_obj = tempfile.TemporaryDirectory(prefix='cfs-persistent-test-')
        self.tmp = Path(self.tmp_obj.name)
        self.server = ps.Server(self.tmp, 'test')
        self.server.start()

    def tearDown(self):
        self.server.stop()
        self.tmp_obj.cleanup()

    def test_admit_conflict_and_parse_failure(self):
        cases = (
            ('admit', BASE.replace('return a + b', 'return b + a'), None, False),
            ('conflict', BASE.replace('def api(a, b):', 'def api(a, b, c):'), 13, True),
            ('parse', 'def api(:\n', 13, True),
        )
        for name, candidate, expected_errno, preserve in cases:
            with self.subTest(name=name):
                work = self.tmp / name
                target = ps.prepare(work)
                row = ps.run_writer(work, target, candidate, self.server.socket)
                self.assertEqual(expected_errno, row['close_errno'], row['stderr_tail'])
                self.assertEqual(BASE if preserve else candidate, row['final_text'])
                self.assertEqual(1 if preserve else 0, row['reject_records'])
                self.assertEqual([], row['leftovers'])
        events = [json.loads(line) for line in self.server.events.read_text().splitlines()]
        verdicts = [e for e in events if e['event'].startswith('verdict')]
        self.assertEqual(['admit', 'deny', 'deny'], [e['decision'] for e in verdicts])
        self.assertTrue(all(e.get('client_pid') for e in verdicts))

    def test_missing_socket_never_falls_back_to_fresh(self):
        row = ps.run_missing_socket(self.tmp)
        self.assertTrue(row['all_checks'], row)

    def test_forged_empty_admit_response_fails_closed(self):
        row = ps.run_malformed_response(self.tmp)
        self.assertTrue(row['all_checks'], row)

    def test_sigkill_is_contained_and_restart_requires_new_write(self):
        row = ps.run_crash_recovery(self.tmp)
        self.assertTrue(row['all_checks'], row)
        self.assertEqual(-9, row['crash']['server_returncode'])

    def test_simultaneous_close_independent_files(self):
        row = ps.run_concurrent_independent(self.tmp, rounds=2, n=4)
        self.assertTrue(row['all_checks'], row)
        self.assertEqual(8, row['writers'])
        self.assertGreaterEqual(row['max_observed_in_flight_requests'], 1)

    def test_frozen_fresh_binary_and_explicit_opt_in(self):
        self.assertEqual('3e58d0312216b68aed7f97ab59394dbc479d79bf78dbc634a890a06569a1aab2',
                         ps.digest(ps.SYMBOL_DIR / 'writegate_symbol.so'))
        self.assertNotEqual(ps.digest(ps.SYMBOL_DIR / 'writegate_symbol.so'), ps.digest(ps.PERSISTENT_SO))
        env = ps.cost.production_env(self.tmp)
        self.assertNotIn('WG_SYMBOL_SOCKET', env)
        persistent = ps.writer_env(self.tmp, self.server.socket)
        self.assertEqual(str(ps.PERSISTENT_SO), persistent['LD_PRELOAD'])
        self.assertEqual(str(self.server.socket), persistent['WG_SYMBOL_SOCKET'])


if __name__ == '__main__':
    unittest.main()
