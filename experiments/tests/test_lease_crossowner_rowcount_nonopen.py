"""Regression tests for non-open writes and alias robustness evidence."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
FORMAL = ROOT / 'results' / 'lease_crossowner_rowcount_nonopen'
DEV = ROOT / 'results' / 'lease_crossowner_rowcount_nonopen_dev_01'
PROBE = ROOT / 'results' / 'lease_crossowner_rowcount_nonopen_probe_01'

from pipeline import lease_crossowner_rowcount_nonopen as nonopen


def load(path: Path):
    return json.loads(path.read_text(encoding='utf-8'))


def rows(path: Path):
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


class TestNonopenLayout(unittest.TestCase):
    def test_core_and_bypass_partition(self):
        self.assertEqual(len(nonopen.core_cases()), 16)
        self.assertEqual(len(nonopen.hardlink_cases()), 4)
        self.assertEqual(len(nonopen.MEDIATED_OPERATIONS), 5)
        self.assertEqual(7 * (16 * 5 + 4), 588)
        self.assertEqual(6 * 4 * 3 * 6 * 2, 864)
        self.assertEqual(588 + 864, 1452)

    def test_vectored_writer_and_interface_probe_preserved(self):
        probe = load(PROBE / 'probe.json')
        self.assertEqual(len(probe), 6)
        self.assertEqual({r['operation'] for r in probe}, set(nonopen.OPERATIONS))
        for row in probe:
            self.assertTrue(row['outcome_correct'] and row['layout_valid'] and
                            row['reject_semantics_ok'] and row['alias_evidence_ok'])


class TestNonopenFormalEvidence(unittest.TestCase):
    def test_formal_totals_and_independent_audit(self):
        formal = load(FORMAL / 'validation.json')
        audit = load(FORMAL / 'audit.json')
        self.assertEqual(formal['status'], 'passed')
        self.assertEqual((formal['checks_passed'], formal['checks_total']), (5051, 5051))
        self.assertEqual((formal['raw_runs'], formal['core_raw_runs'], formal['performance_raw_runs']),
                         (1452, 588, 864))
        self.assertEqual(len(rows(FORMAL / 'runs.jsonl')), 1452)
        self.assertEqual(audit['status'], 'passed')
        self.assertEqual((audit['checks_passed'], audit['checks_total']), (42, 42))

    def test_core_outcomes_per_gate_operation_and_zero_errors(self):
        formal = load(FORMAL / 'validation.json')
        self.assertEqual(formal['core_outcomes'], {
            'correct_admission': 245, 'true_refusal': 105, 'overflow_refusal': 140,
            'path_refusal': 70, 'documented_hardlink_bypass': 28,
            'rows': 588, 'infrastructure_errors': 0})
        for gate in nonopen.GATES:
            self.assertEqual(formal['per_gate'][gate], {
                'correct_admission': 35, 'true_refusal': 15, 'overflow_refusal': 20,
                'path_refusal': 10, 'documented_hardlink_bypass': 4,
                'rows': 84, 'infrastructure_errors': 0}, gate)
        raw = [r for r in rows(FORMAL / 'runs.jsonl') if r['matrix'] == 'core']
        for operation in nonopen.MEDIATED_OPERATIONS:
            selected = [r for r in raw if r['operation'] == operation]
            self.assertEqual(len(selected), 112)
            self.assertEqual(sum(r['outcome'] == 'correct_admission' for r in selected), 49)
            self.assertEqual(sum(r['outcome'] == 'true_refusal' for r in selected), 21)
            self.assertEqual(sum(r['outcome'] == 'overflow_refusal' for r in selected), 28)
            self.assertEqual(sum(r['outcome'] == 'path_refusal' for r in selected), 14)

    def test_above64_overflow_path_and_tail_semantics(self):
        raw = [r for r in rows(FORMAL / 'runs.jsonl') if r['matrix'] == 'core']
        above = [r for r in raw if r['family'].startswith('exact-') and
                 r['configured_symbol_rows'] > 64 and r['operation'] != 'hardlink']
        self.assertEqual(len(above), 140)
        self.assertEqual(sum(r['outcome'] == 'correct_admission' for r in above), 70)
        self.assertEqual(sum(r['outcome'] == 'true_refusal' for r in above), 70)
        self.assertTrue(all(r['active_symbol_union_chars'] == 1023 and r['outcome_correct'] for r in above))
        overflow = [r for r in raw if r['expected'] == 'overflow_refusal']
        self.assertEqual(len(overflow), 140)
        self.assertTrue(all(not r['ast_invoked'] and not r['server_ast_invoked'] and
                            not r['final_changed'] for r in overflow))
        paths = [r for r in raw if r['expected'] == 'path_refusal']
        self.assertEqual(len(paths), 70)
        self.assertTrue(all(not r['ast_invoked'] and not r['server_ast_invoked'] and
                            not r['final_changed'] for r in paths))
        filtered = [r for r in raw if r['family'] in ('expired-tail', 'own-tail')]
        self.assertEqual(len(filtered), 140)
        self.assertTrue(all(r['outcome'] == 'correct_admission' for r in filtered))

    def test_alias_partition_is_not_safety_claim(self):
        formal = load(FORMAL / 'validation.json')
        raw = [r for r in rows(FORMAL / 'runs.jsonl') if r['matrix'] == 'core']
        symlinks = [r for r in raw if r['operation'] == 'symlink']
        self.assertEqual(len(symlinks), 112)
        self.assertTrue(all(r['outcome_correct'] and r['alias_is_symlink'] and
                            r['alias_same_inode'] and r['alias_evidence_ok'] for r in symlinks))
        hardlinks = [r for r in raw if r['operation'] == 'hardlink']
        self.assertEqual(len(hardlinks), 28)
        self.assertTrue(all(r['outcome'] == 'documented_hardlink_bypass' and not r['denied'] and
                            not r['ast_invoked'] and not r['server_ast_invoked'] and
                            r['reject_records'] == 0 and r['alias_same_inode'] and
                            not r['alias_is_symlink'] and r['alias_link_count'] >= 2 and
                            r['final_sha256'] == r['payload_sha256'] == r['alias_sha256'] for r in hardlinks))
        self.assertEqual(formal['descriptive_statistics']['documented_hardlink_bypasses'], 28)
        self.assertIn('outside refusal safety denominators', formal['descriptive_statistics']['note'])

    def test_vectored_chunks_and_close_refusal_reports(self):
        raw = [r for r in rows(FORMAL / 'runs.jsonl') if r['matrix'] == 'core']
        for operation in ('writev', 'pwritev', 'pwritev2'):
            selected = [r for r in raw if r['operation'] == operation]
            for row in selected:
                report = row['writer_report']
                if report['write_complete']:
                    self.assertEqual(len(report['chunks']), 3)
                    self.assertEqual(sum(report['chunks']), report['bytes_reported'])
                if operation == 'pwritev2' and report['write_complete']:
                    self.assertEqual(report['pwritev2_flags'], 0)
                if row['outcome'] == 'true_refusal':
                    self.assertEqual(report['close_errno'], 13)

    def test_performance_cells_holm_and_unselected_intervals(self):
        formal = load(FORMAL / 'validation.json')
        self.assertEqual(formal['performance']['family_size'], 72)
        self.assertEqual(formal['performance']['bootstrap'], 10000)
        adjusted = []
        for variant in nonopen.VARIANTS:
            for operation in nonopen.PERFORMANCE_OPERATIONS:
                for n in nonopen.EXACT_COUNTS:
                    result = formal['performance']['variants'][variant][operation][str(n)]
                    self.assertEqual(result['pairs'], 6, (variant, operation, n))
                    self.assertEqual(len(result['mean_delta_95ci']), 2)
                    self.assertEqual(len(result['median_delta_95ci']), 2)
                    adjusted.append(result['holm']['adjusted_p'])
        self.assertEqual(adjusted, [1.0] * 72)
        positive = formal['performance']['variants']['persistent']['writev']['65']
        self.assertGreater(positive['mean_delta_95ci'][0], 0)
        self.assertEqual(positive['holm']['adjusted_p'], 1.0)
        wide = formal['performance']['variants']['persistent']['pwritev']['65']
        self.assertGreater(wide['delta']['mean'], 20)
        self.assertLess(wide['mean_delta_95ci'][0], 0)
        self.assertGreater(wide['mean_delta_95ci'][1], 70)
        self.assertIn('no zero-overhead', formal['performance']['interpretation'])

    def test_frozen_assets_source_chain_and_no_promotion(self):
        formal = load(FORMAL / 'validation.json')
        prereg = load(FORMAL / 'PREREGISTRATION.json')
        self.assertFalse(formal['promoted'])
        self.assertEqual(formal['metadata']['rowcount_validation_sha256'],
                         prereg['source_reference']['rowcount_validation_sha256'])
        self.assertEqual(formal['metadata']['propagation_validation_sha256'],
                         prereg['source_reference']['propagation_validation_sha256'])
        for item in formal['metadata']['asset_hashes'].values():
            self.assertEqual(nonopen.sha256(Path(item['path'])), item['sha256'])
        for meta in formal['metadata']['candidate_builds']:
            self.assertFalse(meta['promoted'])
            self.assertEqual(nonopen.sha256(Path(meta['candidate_so'])), meta['candidate_so_sha256'])

    def test_development_raw_and_audit_preserved(self):
        dev = load(DEV / 'validation.json')
        audit = load(DEV / 'audit.json')
        self.assertEqual(dev['status'], 'passed')
        self.assertEqual((dev['raw_runs'], dev['core_raw_runs'], dev['performance_raw_runs']), (119, 87, 32))
        self.assertEqual((dev['checks_passed'], dev['checks_total']), (678, 678))
        self.assertEqual((audit['checks_passed'], audit['checks_total']), (42, 42))
        self.assertTrue((DEV / 'driver_snapshot.py').is_file())
        self.assertTrue((DEV / 'audit_snapshot.py').is_file())

    def test_real_moa1_operation_smoke_and_agent_null(self):
        cases = [('pwrite', 'exact-noncontract', 'correct_admission'),
                 ('writev', 'exact-conflict', 'true_refusal'),
                 ('pwritev', 'overflow-noncontract', 'overflow_refusal'),
                 ('pwritev2', 'path-priority', 'path_refusal'),
                 ('symlink', 'own-tail', 'correct_admission'),
                 ('hardlink', 'exact-conflict', 'documented_hardlink_bypass')]
        with tempfile.TemporaryDirectory(dir=ROOT / 'results', prefix='nonopen-test-') as tmp:
            root = Path(tmp)
            for operation, family, expected in cases:
                work = root / operation
                work.mkdir()
                record = nonopen.execute_write(
                    work, gate_label='moa1', arm='reference', family=family, n=65, operation=operation,
                    gate_path=nonopen.overflow.MOA1_SO, socket_path=None,
                    server_events_path=None, profiled=False, seed=nonopen.SEED)
                self.assertEqual(record['outcome'], expected, (operation, record))
                self.assertTrue(record['layout_valid'] and record['reject_semantics_ok'] and
                                record['alias_evidence_ok'] and record['lease_table_unchanged'] and
                                not record['residual_gate_files'])
        formal = load(FORMAL / 'validation.json')
        self.assertTrue(all(value is None for key, value in formal['real_agent_results'].items()
                            if key != 'execution_ready'))
        self.assertFalse(formal['real_agent_results']['execution_ready'])
        self.assertIn('no LLM agents', formal['evidence'])


if __name__ == '__main__':
    unittest.main()
