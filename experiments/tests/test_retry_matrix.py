from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from pipeline import adversarial
from pipeline.retry_matrix import ROOT, conflict_needle, repeat_case


class RetryMatrixRegressionTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        adversarial.SYMBOL_SO = ROOT / 'cfs' / 'symbol' / 'writegate_symbol.so'
        self.attempts_path = self.root / 'attempts.jsonl'

    def tearDown(self):
        adversarial.SYMBOL_SO = ROOT / 'cfs' / 'symbol' / 'writegate_symbol.so'
        self._tmp.cleanup()

    def run_case(self, arm: str, n: int):
        with self.attempts_path.open('a', encoding='utf-8') as f:
            return repeat_case(self.root / arm, arm, n, 0, f)

    def test_serial_compatible_control_has_no_occ_backpressure(self):
        row = self.run_case('serial_compatible', 3)
        self.assertTrue(row['all_compatible_committed'], row)
        self.assertEqual(row['compatible_attempts'], 3, row)
        self.assertEqual(row['compatible_eagain'], 0, row)
        self.assertEqual(row['compatible_semantic_false_refusals'], 0, row)
        self.assertTrue(all(w['attempts'] == 1 for w in row['writer_rows']), row)

    def test_pinned_writer_converges_at_declared_bound(self):
        row = self.run_case('concurrent_pinned', 3)
        self.assertTrue(row['all_compatible_committed'], row)
        self.assertEqual(row['pinned_writer_attempts'], 3, row)
        self.assertTrue(row['pinned_writer_committed'], row)
        self.assertEqual(row['starved_compatible_writers'], 0, row)
        self.assertEqual(row['compatible_eagain'], 3, row)
        self.assertEqual(row['compatible_semantic_false_refusals'], 0, row)

    def test_conflict_never_commits_while_compatible_writers_finish(self):
        row = self.run_case('mixed_conflict', 4)
        self.assertTrue(row['all_compatible_committed'], row)
        self.assertTrue(row['conflict_never_committed'], row)
        self.assertTrue(row['conflict_signature_absent_final'], row)
        self.assertNotIn(conflict_needle(), row['final_target_text'])
        self.assertEqual(row['conflict_close_successes'], 0, row)
        self.assertEqual(row['conflict_eacces'], 4, row)
        self.assertEqual(row['conflict_eagain'], 0, row)
        self.assertEqual(row['compatible_eagain'], 3, row)

    def test_attempt_trace_has_close_and_final_byte_evidence(self):
        row = self.run_case('concurrent_random', 3)
        events = [json.loads(x) for x in self.attempts_path.read_text().splitlines() if x]
        self.assertEqual(len(events), 6, row)
        self.assertEqual(sum(e['close_errno'] == 11 for e in events), 3, row)
        for event in events:
            self.assertEqual(len(event['base_sha256']), 64)
            self.assertEqual(len(event['candidate_sha256']), 64)
            self.assertEqual(len(event['final_target_sha256_after_round']), 64)
            self.assertIn('base_text', event)
            self.assertIn('candidate_text', event)
            self.assertIn('writer_process_rc', event)
            self.assertIn('close_errno', event)
            self.assertIn('reject_reasons_this_attempt', event)
        self.assertTrue(row['final_target_text'])


if __name__ == '__main__':
    unittest.main()
