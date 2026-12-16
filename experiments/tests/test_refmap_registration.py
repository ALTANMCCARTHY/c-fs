from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from pipeline import cow_residual_validate as crv
from pipeline import persistent_symbol as ps
from pipeline.granularity import BASE
from pipeline import refmap_registration as rr


@contextmanager
def gate_context(so: Path, profiled: bool = False):
    old_so = ps.PERSISTENT_SO
    old_env = ps.writer_env
    ps.PERSISTENT_SO = so
    if profiled:
        def profiled_env(work: Path, socket_path: Path | None):
            env = old_env(work, socket_path)
            env['WG_PROFILE'] = str(work / 'profile.jsonl')
            return env
        ps.writer_env = profiled_env
    try:
        yield
    finally:
        ps.PERSISTENT_SO = old_so
        ps.writer_env = old_env


class RefmapRegistrationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='cfs-refmap-test-')
        self.out = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_admit_conflict_and_forced_memfd_failure(self):
        with gate_context(rr.REFMAP_SO):
            server = ps.Server(self.out, 'test')
            server.start()
            try:
                work = self.out / 'admit'
                target = ps.prepare(work)
                candidate = BASE.replace('return a + b', 'return b + a')
                row = ps.run_writer(work, target, candidate, server.socket)
                self.assertIsNone(row['close_errno'])
                self.assertEqual(row['final_text'], candidate)
                self.assertFalse(row['leftovers'])
                work2 = self.out / 'conflict'
                target2 = ps.prepare(work2)
                conflict = BASE.replace('def api(a, b):', 'def api(a, b, c):')
                row2 = ps.run_writer(work2, target2, conflict, server.socket)
                self.assertEqual(row2['close_errno'], 13)
                self.assertEqual(row2['final_text'], BASE)
                self.assertEqual(row2['reject_records'], 1)
                forced = rr.run_forced_memfd_failure(self.out, server.socket)
                self.assertTrue(forced['all_checks'], forced)
            finally:
                server.stop()
        self.assertFalse(rr.ref_sidecars(self.out))

    def test_fork_intermediate_and_exec_memfd_handoff(self):
        with gate_context(rr.REFMAP_SO):
            server = ps.Server(self.out, 'test')
            server.start()
            try:
                fork = rr.run_fork_matrix_with_socket(self.out / 'fork', 2, server.socket)
                self.assertTrue(fork['all_checks'], fork)
                self.assertEqual(fork['cases'], 4)
                observation = rr.run_exec_memfd_observation(self.out, server.socket)
                self.assertTrue(observation['all_checks'], observation)
                self.assertEqual(observation['before_exec']['fds'], observation['after_exec']['fds'])
                self.assertEqual(observation['after_exec']['mapping_count'], 1)
                execute = rr.run_exec_matrix(self.out / 'exec', 2, server.socket)
                self.assertTrue(execute['all_checks'], execute)
            finally:
                server.stop()

    def test_profiled_stale_occ_has_no_ast_verdict(self):
        with gate_context(rr.REFMAP_PROFILED_SO, profiled=True):
            server = ps.Server(self.out, 'test')
            server.start()
            try:
                work = self.out / 'profile-admit'
                target = ps.prepare(work)
                candidate = BASE.replace('return a + b', 'return b + a')
                row = ps.run_writer(work, target, candidate, server.socket)
                self.assertEqual(row['close_errno'], None)
                rows = crv.profile_rows(work)
                self.assertEqual(len(rows), 2)
                self.assertGreater(rows[0]['register_ns'], 0)
                self.assertGreater(rows[0]['total_ns'], 0)
                self.assertGreater(rows[1]['cleanup_ns'], 0)
                stale = crv.run_stale_retry(self.out, server.socket)
                self.assertTrue(stale['all_checks'], stale)
            finally:
                server.stop()
        closes = [r for r in crv.profile_rows(self.out / 'stale-retry') if r['event'] == 'close']
        self.assertEqual([r['errno'] for r in closes], [0, 11, 0])
        self.assertGreater(closes[0]['verdict_ns'], 0)
        self.assertEqual(closes[1]['verdict_ns'], 0)
        self.assertGreater(closes[2]['verdict_ns'], 0)

    def test_missing_malformed_and_sigkill_reaper(self):
        with gate_context(rr.REFMAP_SO):
            missing = ps.run_missing_socket(self.out)
            malformed = ps.run_malformed_response(self.out)
            self.assertTrue(missing['all_checks'], missing)
            self.assertTrue(malformed['all_checks'], malformed)
        reaper = rr.run_reaper_matrix(self.out / 'reaper', 2, rr.REFMAP_SO)
        self.assertTrue(reaper['all_checks'], reaper)

    def test_frozen_gate_inputs_unchanged(self):
        hashes = rr.frozen_hashes()
        self.assertTrue(all(v['unchanged'] for v in hashes.values()), hashes)

    def test_small_paired_benchmark_audit(self):
        out = self.out / 'bench'
        env = dict(os.environ, PYTHONPATH=str(rr.ROOT), PYTHONHASHSEED='0')
        proc = subprocess.run([sys.executable, '-W', 'error::ResourceWarning', '-m',
                               'pipeline.refmap_registration_bench', '--out', str(out),
                               '--sizes', '2', '--blocks', '2', '--writes', '2', '--bootstrap', '100'],
                              cwd=rr.ROOT, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stdout[-2000:] + proc.stderr[-3000:])
        audit = json.loads((out / 'audit.json').read_text())
        self.assertTrue(audit['all_checks_pass'], audit)
        self.assertEqual(audit['actual_runs'], 10)
        self.assertEqual(audit['actual_writes'], 20)
        self.assertEqual(audit['actual_profile_events'], {'file-profiled-admit': 8, 'refmap-profiled-admit': 8})


if __name__ == '__main__':
    unittest.main()
