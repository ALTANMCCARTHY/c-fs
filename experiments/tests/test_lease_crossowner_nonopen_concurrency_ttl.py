from __future__ import annotations

import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from pipeline import lease_crossowner_nonopen_concurrency_ttl as driver

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'results' / 'lease_crossowner_nonopen_concurrency_ttl'


class NonopenConcurrencyLayoutTests(unittest.TestCase):
    def test_preregistered_formal_layout(self):
        prereq = json.loads((OUT / 'PREREGISTRATION.json').read_text(encoding='utf-8'))
        self.assertEqual(prereq['seed'], 2026120822)
        self.assertFalse(prereq['development'])
        self.assertEqual(prereq['expected_records']['total'], 744)
        self.assertEqual(prereq['expected_writer_attempts']['total'], 2232)
        self.assertEqual(prereq['expected_writer_attempts']['correct_admission'], 1328)
        self.assertEqual(prereq['expected_writer_attempts']['stale_occ_backpressure'], 688)
        self.assertEqual(prereq['expected_writer_attempts']['true_refusal'], 216)
        self.assertEqual(prereq['holm_family_size'], 48)

    def test_role_payload_partition(self):
        for order in ('AB', 'BA'):
            first, second = order
            for scenario in ('compatible', 'conflict'):
                first_text = driver.role_initial(first, scenario, order)
                second_text = driver.role_initial(second, scenario, order)
                retry = driver.role_retry(first_text, second, scenario)
                self.assertIn(f'def initial_{first}', first_text)
                self.assertIn(f'def retry_{second}', retry)
                expected_prefix = first_text if scenario == 'compatible' else first_text.replace(
                    'def _helper(x):', 'def _helper(x, y):')
                self.assertTrue(retry.startswith(expected_prefix))
                self.assertEqual('def _helper(x, y):' in second_text,
                                 scenario == 'conflict')
                self.assertEqual('def _helper(x, y):' in retry,
                                 scenario == 'conflict')

    def test_real_writer_sources_cover_all_operations(self):
        for source in (driver.CONCURRENT_WRITER, driver.TTL_WRITER):
            for operation in driver.OPERATIONS:
                self.assertIn(operation, source)
            self.assertNotIn('placeholder', source)
        self.assertIn('first-close-done', driver.CONCURRENT_WRITER)
        self.assertIn('retry-done', driver.CONCURRENT_WRITER)


class NonopenConcurrencyFormalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.validation = json.loads((OUT / 'validation.json').read_text(encoding='utf-8'))
        cls.audit = json.loads((OUT / 'audit.json').read_text(encoding='utf-8'))
        cls.records = [json.loads(line) for line in (OUT / 'runs.jsonl').read_text(encoding='utf-8').splitlines() if line]
        cls.attempts = [a for r in cls.records for a in r['attempts']]

    def test_formal_totals_and_independent_audit(self):
        self.assertEqual(self.validation['status'], 'passed')
        self.assertEqual(self.validation['raw_runs'], 744)
        self.assertEqual(self.validation['writer_attempts'], 2232)
        self.assertEqual(self.validation['checks_passed'], self.validation['checks_total'])
        self.assertEqual(self.audit['status'], 'passed')
        self.assertEqual(self.audit['checks_passed'], self.audit['checks_total'])
        self.assertEqual(self.audit['raw_runs_sha256'], self.validation['raw_runs_sha256'])
        outcomes = Counter(a['outcome'] for a in self.attempts)
        self.assertEqual(outcomes['correct_admission'], 1328)
        self.assertEqual(outcomes['stale_occ_backpressure'], 688)
        self.assertEqual(outcomes['true_refusal'], 216)
        for key in ('false_refusal', 'missed_refusal', 'missed_stale_occ', 'other_error'):
            self.assertEqual(outcomes[key], 0)

    def test_concurrent_occ_and_ast_are_separate(self):
        rows = [r for r in self.records if r['matrix'].startswith('concurrent')]
        self.assertEqual(len(rows), 688)
        for r in rows:
            first, stale, retry = r['attempts']
            self.assertIsNone(first['report']['close_errno'])
            self.assertEqual(stale['report']['close_errno'], 11)
            self.assertEqual(retry['report']['close_errno'],
                             None if r['scenario'] == 'compatible' else 13)
            rejects = r['reject_records_parsed']
            self.assertEqual(sum(x['errno'] == 'EAGAIN' for x in rejects), 1)
            self.assertEqual(sum(x['errno'] == 'EACCES' for x in rejects),
                             0 if r['scenario'] == 'compatible' else 1)
            observed = r['server_verdicts'] if r['socket_path'] else [
                x for values in r['trace_rows'].values() for x in values]
            self.assertEqual({x['new_sha256'] for x in observed},
                             {first['payload_sha256'], retry['payload_sha256']})
            self.assertNotIn(stale['payload_sha256'], {x['new_sha256'] for x in observed})
            self.assertTrue(r['outcome_ok'])

    def test_ttl_open_time_capture_and_late_passthrough(self):
        rows = [r for r in self.records if r['matrix'] == 'ttl']
        self.assertEqual(len(rows), 56)
        for r in rows:
            early, pending, late = r['attempts']
            expires = r['expires']
            self.assertEqual(early['outcome'], 'true_refusal')
            self.assertEqual(pending['outcome'], 'true_refusal')
            self.assertEqual(late['outcome'], 'correct_admission')
            self.assertLess(early['report']['close_started_epoch'], expires)
            self.assertLess(pending['report']['write_finished_epoch'], expires)
            self.assertGreaterEqual(pending['report']['close_started_epoch'], expires)
            self.assertGreaterEqual(late['report']['open_epoch'], expires)
            self.assertEqual(pending['report']['close_errno'], 13)
            self.assertEqual(r['final_sha256']['early'], r['final_sha256']['pending'])
            self.assertNotEqual(r['final_sha256']['pending'], r['final_sha256']['late'])
            self.assertTrue(r['pending_ast_observed'])
            self.assertEqual(len(r['reject_records_parsed']), 2)

    def test_matrix_arms_and_operation_balance(self):
        matrices = Counter(r['matrix'] for r in self.records)
        self.assertEqual(matrices, Counter({'concurrent_compatible': 584,
                                            'concurrent_conflict': 104, 'ttl': 56}))
        self.assertEqual(Counter(r['arm'] for r in self.records),
                         Counter({'original': 288, 'candidate': 432, 'reference': 24}))
        self.assertFalse(any(r['arm'] == 'original' and r['matrix'] == 'concurrent_conflict'
                             for r in self.records))
        self.assertEqual(Counter(r['operation'] for r in self.records),
                         Counter({op: 186 for op in driver.OPERATIONS}))

    def test_performance_family_and_unselected_signals(self):
        performance = self.validation['performance']
        self.assertEqual(performance['family_size'], 48)
        self.assertEqual(performance['bootstrap'], 10000)
        cells = [cell for ops in performance['variants'].values()
                 for orders in ops.values() for cell in orders.values()]
        self.assertEqual(len(cells), 48)
        self.assertTrue(all(cell['pairs'] == 6 for cell in cells))
        self.assertTrue(all(cell['sign_flip']['resamples'] == 10000 for cell in cells))
        nonzero = [c for c in cells if c['mean_delta_95ci'][0] * c['mean_delta_95ci'][1] > 0]
        raw = [c for c in cells if c['sign_flip']['p_two_sided'] < 0.05]
        self.assertEqual(len(nonzero), len(self.audit['performance']['nonzero_mean_ci']))
        self.assertEqual(len(raw), len(self.audit['performance']['raw_sign_flip_p_lt_0_05']))

    def test_artifact_hashes_and_development_evidence_preserved(self):
        self.assertGreater(self.audit['artifact_members_checked'], 10000)
        dev1 = json.loads((ROOT / 'results' / 'lease_crossowner_nonopen_concurrency_ttl_dev_01' / 'validation.json').read_text(encoding='utf-8'))
        dev2 = json.loads((ROOT / 'results' / 'lease_crossowner_nonopen_concurrency_ttl_dev_02' / 'validation.json').read_text(encoding='utf-8'))
        dev3 = json.loads((ROOT / 'results' / 'lease_crossowner_nonopen_concurrency_ttl_dev_03' / 'validation.json').read_text(encoding='utf-8'))
        self.assertEqual((dev1['status'], dev1['raw_runs']), ('failed', 14))
        self.assertEqual((dev2['status'], dev2['checks_passed'], dev2['checks_total']), ('passed', 153, 153))
        self.assertEqual((dev3['status'], dev3['checks_passed'], dev3['checks_total']), ('passed', 573, 573))
        self.assertEqual(dev1['attempt_outcomes']['missed_refusal'], 2)

    def test_frozen_assets_and_real_agent_boundary(self):
        self.assertFalse(self.validation['promoted'])
        self.assertTrue(all(not m['promoted'] for m in self.validation['candidate_builds']))
        self.assertEqual(self.validation['nonopen_validation_sha256'],
                         'df39ec5c6097bccb6d9460f887a661ef7da99313db18e835f8c4102306e4b861')
        for key, value in self.validation['real_agent'].items():
            self.assertIs(value, False if key == 'execution_ready' else None)


class RealMechanismSmokeTest(unittest.TestCase):
    def test_moa1_pwritev2_concurrent_retry_smoke(self):
        with tempfile.TemporaryDirectory(prefix='moa1-nonopen-concurrency-') as tmp:
            record = driver.run_concurrent(
                Path(tmp) / 'case', gate_label='moa1', variant=None, arm='test',
                operation='pwritev2', scenario='compatible', order='BA',
                gate=driver.overflow.MOA1_SO, socket_path=None,
                server_events_path=None, profiled=False, seed=driver.SEED)
            self.assertTrue(record['outcome_ok'], record)
            self.assertEqual([a['outcome'] for a in record['attempts']],
                             ['correct_admission', 'stale_occ_backpressure', 'correct_admission'])


if __name__ == '__main__':
    unittest.main()
