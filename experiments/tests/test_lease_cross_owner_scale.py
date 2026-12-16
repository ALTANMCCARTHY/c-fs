"""Regression tests for multi-owner aggregation and immutable run evidence."""
import json
import tempfile
import unittest
from pathlib import Path

from pipeline import lease_cross_owner_scale as exp
from pipeline import lease_cross_owner_scale_audit as independent

ROOT = Path(__file__).resolve().parents[1]
FORMAL = ROOT / 'results' / 'lease_cross_owner_scale'
FAILED = ROOT / 'results' / 'lease_cross_owner_scale_failed_01'


class LeaseCrossOwnerScaleTests(unittest.TestCase):
    def test_frozen_v31_gate_and_independent_variant_hashes(self):
        self.assertEqual(exp.sha256(exp.BASELINE_SO),
                         '3e58d0312216b68aed7f97ab59394dbc479d79bf78dbc634a890a06569a1aab2')
        self.assertEqual(exp.sha256(exp.BASELINE_C),
                         'fdc72f16400014dabe682c8cdb12afabe224710a30250367097eea7e1811cae9')
        self.assertEqual(exp.sha256(ROOT / 'cfs' / 'symbol' / 'writegate_symbol.so'),
                         exp.sha256(exp.BASELINE_SO))
        self.assertNotEqual(exp.sha256(exp.CROSSOWNER_SO), exp.sha256(exp.BASELINE_SO))

    def test_small_real_process_matrix_detects_and_repairs(self):
        with tempfile.TemporaryDirectory(prefix='cfs-crossowner-test-') as tmp:
            out = Path(tmp) / 'matrix'
            out.mkdir()
            records = []
            with (out / 'runs.jsonl').open('w') as raw:
                for scenario in exp.SCENARIOS:
                    exp.run_scale_pair(out, raw, records, block=0, scale=2,
                                       scenario=scenario, seed=exp.SEED)
            baseline = [r for r in records if r['arm'] == 'baseline']
            crossowner = [r for r in records if r['arm'] == 'crossowner']
            self.assertEqual([r['outcome'] for r in baseline].count('missed_refusal'), 2)
            self.assertTrue(all(r['outcome_correct'] for r in crossowner), crossowner)
            for row in records:
                outcome, evidence = independent.independent_outcome(row)
                self.assertEqual(row['outcome'], outcome)
                self.assertTrue(all(evidence.values()), evidence)

    def test_ttl_early_late_snapshots_remain_independently_auditable(self):
        old_file, old_lock = exp.lease_store.LEASE_FILE, exp.lease_store.LOCK_FILE
        try:
            with tempfile.TemporaryDirectory(prefix='cfs-crossowner-ttl-test-') as tmp:
                out = Path(tmp) / 'ttl'
                out.mkdir()
                records = []
                with (out / 'runs.jsonl').open('w') as raw:
                    exp.run_ttl_pair(out, raw, records, block=0, seed=exp.SEED, ttl_seconds=2)
                self.assertEqual(len(records), 4)
                for row in records:
                    self.assertIn(row['phase'], row['artifact_dir'])
                    outcome, evidence = independent.independent_outcome(row)
                    self.assertEqual(row['outcome'], outcome)
                    self.assertTrue(all(evidence.values()), evidence)
                cross = [r for r in records if r['arm'] == 'crossowner']
                self.assertEqual([r['outcome'] for r in cross].count('true_refusal'), 1)
                self.assertEqual([r['outcome'] for r in cross].count('correct_admission'), 1)
        finally:
            exp.lease_store.LEASE_FILE, exp.lease_store.LOCK_FILE = old_file, old_lock

    def test_formal_counts_and_checks(self):
        result = json.loads((FORMAL / 'validation.json').read_text(encoding='utf-8'))
        self.assertEqual(result['status'], 'passed')
        self.assertEqual(result['raw_runs'], 520)
        self.assertEqual((result['checks_passed'], result['checks_total']), (286, 286))
        self.assertEqual(result['by_arm']['baseline']['missed_refusals'], 148)
        self.assertEqual(result['by_arm']['baseline']['false_refusals'], 0)
        self.assertEqual(result['by_arm']['crossowner']['missed_refusals'], 0)
        self.assertEqual(result['by_arm']['crossowner']['false_refusals'], 0)
        self.assertEqual(result['by_arm']['crossowner']['true_refusals'], 172)
        self.assertEqual(result['by_arm']['crossowner']['correct_admissions'], 88)

    def test_independent_audit_and_failed_run_preserved(self):
        audit = json.loads((FORMAL / 'audit.json').read_text(encoding='utf-8'))
        self.assertEqual((audit['checks_passed'], audit['checks_total']), (51, 51))
        failed = json.loads((FAILED / 'audit.json').read_text(encoding='utf-8'))
        self.assertEqual((failed['checks_passed'], failed['checks_total']), (46, 51))
        failure = json.loads((FAILED / 'FORMAL_FAILURE_01.json').read_text(encoding='utf-8'))
        self.assertTrue(failure['excluded_from_final_counts'])
        self.assertTrue((FORMAL / 'FORMAL_02_PLAN.json').exists())

    def test_primary_safety_and_multiplicity_statistics(self):
        result = json.loads((FORMAL / 'validation.json').read_text(encoding='utf-8'))
        primary = result['analysis']['primary_safety']
        self.assertAlmostEqual(primary['effect'], -0.8603174603174603)
        self.assertLess(primary['ci95_percentile'][1], 0)
        self.assertLess(primary['p_two_sided'], 0.001)
        performance = result['analysis']['performance']
        self.assertEqual(len(performance), 7)
        self.assertTrue(all(row['holm']['adjusted_p'] is not None for row in performance))
        self.assertFalse(any(row['holm']['reject_0_05'] for row in performance))
        scale2 = next(row for row in performance if row['scale'] == 2)
        self.assertLess(scale2['raw_p_two_sided'], 0.05)
        self.assertGreater(scale2['holm']['adjusted_p'], 0.05)

    def test_ttl_formal_and_real_agent_boundaries(self):
        result = json.loads((FORMAL / 'validation.json').read_text(encoding='utf-8'))
        self.assertEqual(len(result['ttl']), 8)
        self.assertTrue(all(row['rows_after_acquire'] == 2 for row in result['ttl']))
        self.assertTrue(all(row['exact_boundary_expired'] for row in result['ttl']))
        self.assertTrue(all(row['expired_release'] is False for row in result['ttl']))
        self.assertTrue(all(value is None for value in result['real_agent_results'].values()))
        self.assertIn('no LLM agents', result['evidence'])

    def test_formal_driver_and_raw_hashes(self):
        result = json.loads((FORMAL / 'validation.json').read_text(encoding='utf-8'))
        self.assertEqual(exp.sha256(FORMAL / 'runs.jsonl'), result['raw_runs_sha256'])
        self.assertEqual(exp.sha256(FORMAL / 'runs.jsonl'),
                         'f9c71f1f594f33ecd7e7794f018b644896fcb6b74b7ad1db92d3aa6f1a81fc92')
        self.assertEqual(result['metadata']['driver_sha256'],
                         '3040bad391b7f155bbb8ec3964eeac16bd47f20450149e8a0111b3186af753d8')
        self.assertEqual(exp.sha256(ROOT / 'pipeline' / 'lease_cross_owner_scale.py'),
                         result['metadata']['driver_sha256'])


if __name__ == '__main__':
    unittest.main()
