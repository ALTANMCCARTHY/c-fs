"""Regression tests for MOA1 union overflow and isolated propagation probes."""
import json
import tempfile
import unittest
from pathlib import Path

from pipeline import lease_crossowner_overflow as exp
from pipeline import lease_crossowner_overflow_audit as independent

ROOT = Path(__file__).resolve().parents[1]
FORMAL = ROOT / 'results' / 'lease_crossowner_overflow'
DEV01 = ROOT / 'results' / 'lease_crossowner_overflow_dev_01'
DEV02 = ROOT / 'results' / 'lease_crossowner_overflow_dev_02'


class LeaseCrossownerOverflowTests(unittest.TestCase):
    def test_exact_fit_and_overflow_union_lengths(self):
        now = 1_800_000_000
        expected = dict(independent.EXPECTED_UNION)
        for scenario, length in expected.items():
            rows = exp.lease_rows(scenario, now)
            union = exp.foreign_symbol_union(rows, now)
            self.assertEqual(len(union.encode()), length, scenario)
        self.assertEqual(len(','.join(exp.exact_fit_symbols()).encode()), 1023)
        self.assertGreater(len(exp.foreign_symbol_union(exp.lease_rows('overflow-tail-conflict', now), now)), 1023)

    def test_real_core_boundary_filter_and_path_priority(self):
        with tempfile.TemporaryDirectory(prefix='cfs-overflow-core-test-') as tmp:
            out = Path(tmp) / 'core'
            out.mkdir()
            records = []
            with (out / 'runs.jsonl').open('w') as raw:
                for scenario in exp.CORE_SCENARIOS:
                    exp.run_pair(out, raw, records, matrix='core', block=0,
                                 scenario=scenario, operation='open', seed=exp.SEED)
            moa1 = [r for r in records if r['arm'] == 'moa1']
            self.assertEqual(len(moa1), 7)
            self.assertTrue(all(r['outcome_correct'] for r in moa1), [r['outcome'] for r in moa1])
            self.assertTrue(all(r['reject_semantics_ok'] for r in moa1))
            self.assertTrue(all(r['lease_table_unchanged'] and not r['residual_gate_files'] for r in moa1))
            for row in records:
                outcome, evidence, _, _ = independent.disk_evidence(row)
                self.assertEqual(row['outcome'], outcome)
                self.assertTrue(all(evidence.values()), evidence)

    def test_real_seven_write_paths_fail_closed_before_ast(self):
        with tempfile.TemporaryDirectory(prefix='cfs-overflow-paths-test-') as tmp:
            out = Path(tmp) / 'paths'
            out.mkdir()
            records = []
            with (out / 'runs.jsonl').open('w') as raw:
                for operation in exp.WRITE_PATHS:
                    exp.run_pair(out, raw, records, matrix='paths', block=0,
                                 scenario='overflow-tail-conflict', operation=operation,
                                 seed=exp.SEED + 700000)
            moa1 = [r for r in records if r['arm'] == 'moa1']
            self.assertEqual({r['operation'] for r in moa1}, set(exp.WRITE_PATHS))
            self.assertTrue(all(r['outcome'] == 'overflow_refusal' for r in moa1))
            self.assertTrue(all(not r['ast_invoked'] and not r['final_changed'] for r in moa1))
            self.assertTrue(all(r['reject_records_parsed'][0]['lease_holder'] ==
                                'symbol-union-overflow' for r in moa1))

    def test_isolated_propagation_candidates_compile_and_pass_two_cases(self):
        with tempfile.TemporaryDirectory(prefix='cfs-overflow-propagation-test-') as tmp:
            out = Path(tmp) / 'propagation'
            out.mkdir()
            records = []
            with (out / 'propagation-runs.jsonl').open('w') as raw:
                metadata = exp.run_propagation(out, raw, records)
            self.assertEqual(len(metadata), 6)
            self.assertEqual(len(records), 12)
            self.assertTrue(all(m['build_returncode'] == 0 for m in metadata))
            self.assertTrue(all(m['original_nonlease_sha256'] == m['candidate_nonlease_sha256']
                                for m in metadata))
            self.assertTrue(all(not m['promoted'] for m in metadata))
            self.assertTrue(all(r['outcome_correct'] and r['reject_semantics_ok'] for r in records))

    def test_formal_main_counts_and_validation(self):
        result = json.loads((FORMAL / 'validation.json').read_text(encoding='utf-8'))
        self.assertEqual(result['status'], 'passed')
        self.assertEqual((result['raw_runs'], result['propagation_runs']), (224, 12))
        self.assertEqual(result['checks_passed'], result['checks_total'])
        self.assertEqual(result['moa1']['correct_admission'], 36)
        self.assertEqual(result['moa1']['true_refusal'], 12)
        self.assertEqual(result['moa1']['overflow_refusal'], 52)
        self.assertEqual(result['moa1']['path_refusal'], 12)
        self.assertNotIn('missed_refusal', result['moa1'])
        self.assertNotIn('false_refusal', result['moa1'])
        self.assertEqual(exp.sha256(FORMAL / 'runs.jsonl'), result['raw_runs_sha256'])
        self.assertEqual(exp.sha256(FORMAL / 'propagation-runs.jsonl'), result['propagation_runs_sha256'])

    def test_formal_independent_audit(self):
        audit = json.loads((FORMAL / 'audit.json').read_text(encoding='utf-8'))
        self.assertEqual(audit['status'], 'passed')
        self.assertEqual(audit['checks_passed'], audit['checks_total'])
        self.assertGreaterEqual(audit['checks_total'], 35)
        self.assertEqual(audit['recomputed_moa1']['overflow_refusal'], 52)
        self.assertEqual(audit['recomputed_moa1']['rows'], 112)

    def test_formal_freezes_original_gates_and_propagation_boundary(self):
        result = json.loads((FORMAL / 'validation.json').read_text(encoding='utf-8'))
        self.assertEqual(exp.sha256(exp.MOA1_C), 'bb86f5765a3424b030171759cb7bb1dd57eadb4afec21c37c1330dae34b527f6')
        self.assertEqual(exp.sha256(exp.MOA1_SO), '46cd5a492c28ce07459b2ed79e9079356984ffbdb77eb73a06151125f7d215bc')
        self.assertEqual(exp.sha256(exp.BASELINE_SO), '3e58d0312216b68aed7f97ab59394dbc479d79bf78dbc634a890a06569a1aab2')
        for item in result['metadata']['original_legacy_hashes'].values():
            self.assertEqual(exp.sha256(Path(item['path'])), item['sha256'])
        self.assertFalse(result['propagation']['promoted'])
        self.assertIn('full propagation regression remains separate', result['propagation']['boundary'])

    def test_development_failure_and_success_are_preserved(self):
        failed = json.loads((DEV01 / 'validation.json').read_text(encoding='utf-8'))
        passed = json.loads((DEV02 / 'validation.json').read_text(encoding='utf-8'))
        self.assertEqual(failed['status'], 'failed')
        self.assertEqual([m['build_returncode'] for m in failed['propagation']['candidates']], [1] * 6)
        self.assertIn('-std=c11', failed['propagation']['candidates'][0]['build_command'])
        self.assertEqual(passed['status'], 'passed')
        self.assertEqual((passed['checks_passed'], passed['checks_total']), (103, 103))
        self.assertTrue((ROOT / 'campaign/logs/overflow-dev-01.log').exists())
        self.assertTrue((ROOT / 'campaign/logs/overflow-dev-02.log').exists())


if __name__ == '__main__':
    unittest.main()
