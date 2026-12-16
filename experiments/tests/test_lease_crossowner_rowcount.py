"""Regression tests for row-count versus symbol-union-overflow evidence."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
FORMAL = ROOT / 'results' / 'lease_crossowner_rowcount'
DEV = ROOT / 'results' / 'lease_crossowner_rowcount_dev_01'

from pipeline import lease_crossowner_rowcount as rowcount


def load(path: Path):
    return json.loads(path.read_text(encoding='utf-8'))


def rows(path: Path):
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


class TestRowcountLayout(unittest.TestCase):
    def test_exact_fit_including_above_64(self):
        for n in rowcount.EXACT_COUNTS:
            for conflict in (False, True):
                symbols = rowcount.exact_symbols(n, conflict)
                self.assertEqual(rowcount.union_bytes(symbols), 1023, (n, conflict))
                self.assertEqual(len(symbols), n)
                self.assertEqual(len(set(symbols)), n)
                self.assertEqual(symbols[-1] == '_helper', conflict)
        self.assertEqual(rowcount.union_bytes(rowcount.exact_symbols(64, False)), 1023)
        self.assertEqual(rowcount.union_bytes(rowcount.exact_symbols(65, False)), 1023)

    def test_overflow_is_byte_trigger_not_row_trigger(self):
        for n in rowcount.OVERFLOW_COUNTS:
            for conflict in (False, True):
                symbols = rowcount.overflow_symbols(n, conflict)
                self.assertGreater(rowcount.union_bytes(symbols), 1023)
                self.assertEqual(len(symbols), n)
        self.assertEqual(rowcount.union_bytes(rowcount.overflow_symbols(65, True)), 1031)
        self.assertEqual(rowcount.union_bytes(rowcount.overflow_symbols(65, False)), 1039)

    def test_path_and_filter_rows_do_not_change_active_exact_union(self):
        now = 2000000000
        for family in ('path-priority', 'expired-tail', 'own-tail'):
            lease_rows = rowcount.make_lease_rows(family, 128, now)
            self.assertEqual(len(lease_rows), 129)
            union = rowcount.overflow.foreign_symbol_union(lease_rows, now)
            self.assertEqual(len(union.encode()), 1023)
            self.assertFalse(union.endswith('_helper'))

    def test_core_case_partition(self):
        cases = rowcount.core_cases()
        self.assertEqual(len(cases), 26)
        self.assertEqual(sum(rowcount.EXPECTED[f] == 'correct_admission' for f, _ in cases), 10)
        self.assertEqual(sum(rowcount.EXPECTED[f] == 'true_refusal' for f, _ in cases), 6)
        self.assertEqual(sum(rowcount.EXPECTED[f] == 'overflow_refusal' for f, _ in cases), 8)
        self.assertEqual(sum(rowcount.EXPECTED[f] == 'path_refusal' for f, _ in cases), 2)


class TestRowcountFormalEvidence(unittest.TestCase):
    def test_formal_totals_and_independent_audit(self):
        formal = load(FORMAL / 'validation.json')
        audit = load(FORMAL / 'audit.json')
        self.assertEqual(formal['status'], 'passed')
        self.assertEqual((formal['checks_passed'], formal['checks_total']), (1798, 1798))
        self.assertEqual((formal['raw_runs'], formal['core_raw_runs'], formal['performance_raw_runs']),
                         (1046, 182, 864))
        self.assertEqual(len(rows(FORMAL / 'runs.jsonl')), 1046)
        self.assertEqual(audit['status'], 'passed')
        self.assertEqual((audit['checks_passed'], audit['checks_total']), (35, 35))

    def test_core_outcomes_per_gate_and_zero_errors(self):
        formal = load(FORMAL / 'validation.json')
        self.assertEqual(formal['core_outcomes'], {
            'correct_admission': 70, 'true_refusal': 42, 'overflow_refusal': 56,
            'path_refusal': 14, 'rows': 182, 'infrastructure_errors': 0})
        for gate in rowcount.GATES:
            self.assertEqual(formal['per_gate'][gate], {
                'correct_admission': 10, 'true_refusal': 6, 'overflow_refusal': 8,
                'path_refusal': 2, 'rows': 26, 'infrastructure_errors': 0}, gate)

    def test_above_64_exact_fit_is_not_false_overflow(self):
        raw = [r for r in rows(FORMAL / 'runs.jsonl') if r['matrix'] == 'core']
        above = [r for r in raw if r['family'].startswith('exact-') and r['configured_symbol_rows'] > 64]
        self.assertEqual(len(above), 42)
        self.assertTrue(all(r['active_symbol_union_chars'] == 1023 and r['outcome_correct'] and
                            r['layout_valid'] and r['reject_semantics_ok'] for r in above))
        self.assertEqual(sum(r['outcome'] == 'correct_admission' for r in above), 21)
        self.assertEqual(sum(r['outcome'] == 'true_refusal' for r in above), 21)

    def test_overflow_path_and_filter_fail_closed_semantics(self):
        raw = [r for r in rows(FORMAL / 'runs.jsonl') if r['matrix'] == 'core']
        overflow = [r for r in raw if r['expected'] == 'overflow_refusal']
        self.assertEqual(len(overflow), 56)
        self.assertTrue(all(not r['ast_invoked'] and not r['server_ast_invoked'] and
                            not r['final_changed'] and r['lease_table_unchanged'] and
                            not r['residual_gate_files'] for r in overflow))
        paths = [r for r in raw if r['family'] == 'path-priority']
        self.assertEqual(len(paths), 14)
        self.assertTrue(all(r['outcome'] == 'path_refusal' and not r['ast_invoked'] and
                            not r['server_ast_invoked'] for r in paths))
        filtered = [r for r in raw if r['family'] in ('expired-tail', 'own-tail')]
        self.assertEqual(len(filtered), 28)
        self.assertTrue(all(r['outcome'] == 'correct_admission' and
                            r['active_symbol_union_chars'] == 1023 and
                            not r['active_symbol_union'].endswith('_helper') for r in filtered))

    def test_frozen_v34_assets_and_no_promotion(self):
        formal = load(FORMAL / 'validation.json')
        prereg = load(FORMAL / 'PREREGISTRATION.json')
        self.assertFalse(formal['promoted'])
        self.assertEqual(formal['metadata']['propagation_validation_sha256'],
                         prereg['source_reference']['propagation_validation_sha256'])
        for item in formal['metadata']['asset_hashes'].values():
            self.assertEqual(rowcount.sha256(Path(item['path'])), item['sha256'])
        for meta in formal['metadata']['candidate_builds']:
            self.assertFalse(meta['promoted'])
            self.assertEqual(rowcount.sha256(Path(meta['candidate_so'])), meta['candidate_so_sha256'])

    def test_performance_cells_and_holm_family(self):
        formal = load(FORMAL / 'validation.json')
        self.assertEqual(formal['performance']['family_size'], 36)
        self.assertEqual(formal['performance']['bootstrap'], 10000)
        for variant in rowcount.VARIANTS:
            for n in rowcount.EXACT_COUNTS:
                result = formal['performance']['variants'][variant][str(n)]
                self.assertEqual(result['pairs'], 12, (variant, n))
                self.assertEqual(len(result['mean_delta_95ci']), 2)
                self.assertEqual(len(result['median_delta_95ci']), 2)
                self.assertIn('adjusted_p', result['holm'])
        self.assertIn('no zero-overhead', formal['performance']['interpretation'])

    def test_development_raw_and_audit_preserved(self):
        dev = load(DEV / 'validation.json')
        audit = load(DEV / 'audit.json')
        self.assertEqual(dev['status'], 'passed')
        self.assertEqual((dev['raw_runs'], dev['core_raw_runs'], dev['performance_raw_runs']), (43, 27, 16))
        self.assertEqual((dev['checks_passed'], dev['checks_total']), (171, 171))
        self.assertEqual((audit['checks_passed'], audit['checks_total']), (35, 35))
        self.assertTrue((DEV / 'driver_snapshot.py').is_file())
        self.assertTrue((DEV / 'audit_snapshot.py').is_file())

    def test_real_moa1_above64_smoke_and_agent_null(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'results', prefix='rowcount-test-') as tmp:
            root = Path(tmp)
            for family, expected in [('exact-noncontract', 'correct_admission'),
                                     ('exact-conflict', 'true_refusal'),
                                     ('overflow-conflict', 'overflow_refusal')]:
                work = root / family
                work.mkdir()
                record = rowcount.execute_write(
                    work, gate_label='moa1', arm='reference', family=family, n=65,
                    gate_path=rowcount.overflow.MOA1_SO, socket_path=None,
                    server_events_path=None, profiled=False, seed=rowcount.SEED,
                )
                self.assertEqual(record['outcome'], expected, (family, record))
                self.assertTrue(record['layout_valid'] and record['reject_semantics_ok'])
                self.assertTrue(record['lease_table_unchanged'] and not record['residual_gate_files'])
        formal = load(FORMAL / 'validation.json')
        self.assertTrue(all(value is None for key, value in formal['real_agent_results'].items()
                            if key != 'execution_ready'))
        self.assertFalse(formal['real_agent_results']['execution_ready'])
        self.assertIn('no LLM agents', formal['evidence'])


if __name__ == '__main__':
    unittest.main()
