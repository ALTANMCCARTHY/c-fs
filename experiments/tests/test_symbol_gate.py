"""End-to-end tests for the COW symbol gate, including dup2-heavy writers."""
import os
import shutil
import tempfile
import unittest

from pipeline.symbol_gate import SYMBOL_SO, run_matrix, run_regressions
from pipeline.write_paths import run_coverage

DOCUMENTED_BYPASSES = {'ctypes raw syscall', 'python hardlink alias'}


class SymbolMatrixTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='cfs-symbol-matrix-')
        cls.matrix = run_matrix(cls.tmp)
        cls.regressions = run_regressions(cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_all_eleven_scenarios(self):
        self.assertEqual(len(self.matrix), 11)
        self.assertTrue(all(r['symbol_correct'] for r in self.matrix))
        self.assertEqual(sum(r['expected'] == 'admit' and not r['symbol_correct'] for r in self.matrix), 0)
        self.assertEqual(sum(r['expected'] == 'deny' and not r['symbol_correct'] for r in self.matrix), 0)

    def test_path_arm_still_has_false_refusals(self):
        self.assertEqual(sum(r['expected'] == 'admit' and r['path']['returncode'] != 0 for r in self.matrix), 5)

    def test_implicit_close_is_safe(self):
        r = self.regressions['implicit_close']
        self.assertTrue(r['target_unchanged'])
        self.assertEqual(r['reject_records'], 1)

    def test_parse_failure_fails_closed(self):
        r = self.regressions['parse_error']
        self.assertTrue(r['target_unchanged'])
        self.assertGreaterEqual(r['reject_records'], 1)

    def test_rename_checks_before_commit(self):
        self.assertTrue(self.regressions['rename-compatible']['final_matches_expected'])
        self.assertTrue(self.regressions['rename-conflict']['target_unchanged'])
        self.assertTrue(self.regressions['rename-conflict']['candidate_exists'])

    def test_exec_redirection_gets_final_verdict(self):
        good = self.regressions['exec-redirect-compatible']
        bad = self.regressions['exec-redirect-conflict']
        self.assertEqual(good['returncode'], 0)
        self.assertTrue(good['final_matches_expected'])
        self.assertEqual(good['reject_records'], 0)
        self.assertTrue(bad['target_unchanged'])
        self.assertEqual(bad['reject_records'], 1)
        self.assertNotEqual(bad['returncode'], 0)

    def test_owner_and_unleased_writes(self):
        self.assertTrue(self.regressions['owner-write']['committed'])
        self.assertTrue(self.regressions['unleased-write']['committed'])

    def test_no_shadow_leftovers(self):
        self.assertEqual(self.regressions['shadow_cleanup']['leftovers'], [])

    def test_rerun_does_not_accumulate_reject_records(self):
        repeated = run_regressions(self.tmp)
        self.assertEqual(repeated['implicit_close']['reject_records'], 1)
        self.assertEqual(repeated['parse_error']['reject_records'], 1)
        self.assertEqual(repeated['rename-conflict']['reject_records'], 1)


class SymbolCoverageTest(unittest.TestCase):
    def test_symbol_conflict_idioms_including_dup2_dd(self):
        tmp = tempfile.mkdtemp(prefix='cfs-symbol-coverage-')
        try:
            s = run_coverage(tmp, gate_so=SYMBOL_SO, symbols='api', python_conflict=True)
            self.assertEqual(set(s['bypasses']), DOCUMENTED_BYPASSES)
            self.assertEqual(s['n_contained'], 20)
            self.assertEqual(s['n_contained_with_reject'], 20)
            self.assertEqual(s['shadow_leftovers'], [])
            dd = next(r for r in s['rows'] if r['idiom'] == 'shell dd conv=notrunc')
            self.assertFalse(dd['target_changed'])
            self.assertNotEqual(dd['returncode'], 0)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_wildcard_compatibility(self):
        tmp = tempfile.mkdtemp(prefix='cfs-symbol-wildcard-')
        try:
            s = run_coverage(tmp, gate_so=SYMBOL_SO)
            self.assertEqual(set(s['bypasses']), DOCUMENTED_BYPASSES)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
