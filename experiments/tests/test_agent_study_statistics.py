"""Algorithm-only fixtures; none of these records is a real-agent outcome."""
import copy
import tempfile
import unittest
from pathlib import Path

from pipeline import agent_study_statistics as stats


def row(task, repeat, arm, cir, model='pair-1', task_set='ALGORITHM'):
    return {
        'schema': 'agent-study-statistics-fixture-v1',
        'evidence': 'algorithm-fixture-not-a-real-agent-result',
        'execution_mode': 'algorithm-fixture',
        'task_set': task_set,
        'task_id': task,
        'model_pair': model,
        'repeat_block': repeat,
        'arm': arm,
        'cir': cir,
    }


class AgentStudyStatisticsTests(unittest.TestCase):
    def test_tasks_have_equal_weight_not_raw_episode_weight(self):
        records = []
        # t1 contributes three +1 pairs; t2 contributes one 0 pair.
        for repeat in range(3):
            records += [row('t1', repeat, 'C', 1), row('t1', repeat, 'B', 0)]
        records += [row('t2', 0, 'C', 0), row('t2', 0, 'B', 0)]
        result = stats.contrast_analysis(records, 'C', 'B', resamples=50)
        self.assertEqual(result['complete_pairs'], 4)
        self.assertAlmostEqual(result['effect'], 0.5)  # not raw-pair 0.75
        self.assertEqual(result['task_clusters'], 2)
        self.assertEqual(result['ci95_percentile'], [0.0, 1.0])

    def test_bootstrap_and_sign_flip_reproduce_under_fixed_seed(self):
        records = []
        for task, diff in [('t1', 1), ('t2', 0), ('t3', -1), ('t4', 1)]:
            records += [row(task, 0, 'C', int(diff == 1)), row(task, 0, 'B', int(diff == -1))]
        first = stats.contrast_analysis(records, 'C', 'B', resamples=100)
        second = stats.contrast_analysis(records, 'C', 'B', resamples=100)
        self.assertEqual(first, second)
        self.assertEqual(first['bootstrap']['seed'], 20261207)
        self.assertEqual(first['sign_flip']['seed'], 20261207)
        self.assertGreaterEqual(first['p_two_sided'], 1 / 101)
        self.assertLessEqual(first['p_two_sided'], 1.0)

    def test_sign_flip_uses_whole_task_effects(self):
        records = []
        for task in ('t1', 't2', 't3'):
            for repeat in range(2):
                records += [row(task, repeat, 'C', 1), row(task, repeat, 'B', 0)]
        result = stats.contrast_analysis(records, 'C', 'B', resamples=100)
        self.assertEqual(result['effect'], 1.0)
        # Only all-same signs reach |mean|=1; mixed signs give |mean|=1/3.
        # The fixed 100-draw plus-one result is 25/101.
        self.assertEqual(result['p_two_sided'], 25 / 101)

    def test_holm_monotonic_adjustment_over_three_contrasts(self):
        adjusted = stats.holm_adjust({'Delta': 0.01, 'Pi': 0.04, 'Pi_obs': 0.03})
        self.assertAlmostEqual(adjusted['Delta']['adjusted_p'], 0.03)
        self.assertAlmostEqual(adjusted['Pi']['adjusted_p'], 0.06)
        self.assertAlmostEqual(adjusted['Pi_obs']['adjusted_p'], 0.06)
        self.assertTrue(adjusted['Delta']['reject_0_05'])
        self.assertFalse(adjusted['Pi']['reject_0_05'])

    def test_holm_missing_p_is_not_a_pass(self):
        adjusted = stats.holm_adjust({'Delta': None, 'Pi': 0.01, 'Pi_obs': 0.02})
        self.assertIsNone(adjusted['Delta']['adjusted_p'])
        self.assertIsNone(adjusted['Delta']['reject_0_05'])
        self.assertAlmostEqual(adjusted['Pi']['adjusted_p'], 0.03)

    def test_wilson_interval_known_value(self):
        interval = stats.wilson_interval(5, 10)
        self.assertAlmostEqual(interval[0], 0.236593090512564)
        self.assertAlmostEqual(interval[1], 0.763406909487436)
        self.assertIsNone(stats.wilson_interval(0, 0))

    def test_missing_is_not_failure_and_bounds_contain_point(self):
        records = [
            row('t1', 0, 'C', None), row('t1', 0, 'B', 0),
            row('t1', 1, 'C', 1), row('t1', 1, 'B', 1),
        ]
        result = stats.contrast_analysis(records, 'C', 'B', resamples=50)
        self.assertEqual(result['effect'], 0.0)
        self.assertEqual(result['missing_left_on_complete_tasks'], 1)
        self.assertAlmostEqual(result['sensitivity_best_worst']['worst'], 0.0)
        self.assertAlmostEqual(result['sensitivity_best_worst']['best'], 0.5)
        summary = stats.arm_summary(records, 'C')
        self.assertEqual(summary['missing_runs'], 1)
        self.assertEqual(summary['observed_runs'], 1)
        self.assertEqual(summary['cir_equal_task_weight'], 1.0)

    def test_no_complete_pair_keeps_effect_and_interval_null(self):
        records = [row('t1', 0, 'C', None), row('t1', 0, 'B', 0)]
        result = stats.contrast_analysis(records, 'C', 'B', resamples=50)
        self.assertIsNone(result['effect'])
        self.assertIsNone(result['ci95_percentile'])
        self.assertIsNone(result['p_two_sided'])
        self.assertIsNone(result['multiplicity'] if 'multiplicity' in result else None)

    def test_empty_task_set_has_only_null_results(self):
        result = stats.analyze_task_set([], 'T1', resamples=20)
        self.assertEqual(result['record_count'], 0)
        for arm in stats.ARMS:
            self.assertIsNone(result['arms'][arm]['cir_equal_task_weight'])
        for name, _, _ in stats.CONTRASTS:
            self.assertIsNone(result['contrasts'][name]['effect'])
            self.assertIsNone(result['contrasts'][name]['multiplicity']['adjusted_p'])

    def test_adapter_and_surrogate_records_are_rejected(self):
        for evidence in ('adapter-validation', 'surrogate', 'algorithm-fixture-not-a-real-agent-result'):
            with self.subTest(evidence=evidence):
                record = row('t1', 0, 'A', 1)
                record['evidence'] = evidence
                with self.assertRaisesRegex(ValueError, 'evidence=real-agent'):
                    stats.validate_records([record], require_real=True)

    def test_explicit_real_schema_is_accepted_but_not_invented(self):
        record = row('t1', 0, 'A', 1)
        record['evidence'] = 'real-agent'
        record['execution_mode'] = 'real-agent'
        normalized = stats.validate_records([record], require_real=True)
        self.assertEqual(normalized[0]['cir'], 1)

    def test_duplicate_assignment_and_invalid_cir_are_rejected(self):
        record = row('t1', 0, 'A', 1)
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            stats.validate_records([record, copy.deepcopy(record)])
        invalid = row('t1', 0, 'A', 2)
        with self.assertRaisesRegex(ValueError, 'CIR'):
            stats.validate_records([invalid])

    def test_no_input_report_preserves_real_agent_nulls(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = stats.blocked_report(Path(tmp) / 'report.json', 'unit-test no-input shell')
        self.assertEqual(report['status'], 'blocked')
        self.assertEqual(report['real_agent_results'], {'CIR': None, 'Delta': None, 'Pi': None, 'Pi_obs': None})
        self.assertIn('no-input', report['evidence'])


if __name__ == '__main__':
    unittest.main()
