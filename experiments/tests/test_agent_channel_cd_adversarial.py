from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest

from pipeline.agent_channel_cd_adversarial import (
    ARMS, FIXED_SEED, config_equivalent, expected_behavior, expected_counts,
    expected_observation_outcomes, expected_verdicts, live_socket_path,
    observation_accounting, run_one, run_validation,
)


class AdversarialMatchedCDTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def assert_scenario_block(self, scenario: str, order: str = 'AB'):
        socket_path = live_socket_path(f'unit-adversarial-{scenario}-{order}', 'shared')
        scenario_root = self.root / f'{scenario}-{order}'
        runs = {
            arm: run_one(scenario_root, 0, scenario, arm, socket_path, order)
            for arm in ARMS
        }
        expected = expected_verdicts(scenario, order)
        counts = expected_counts(scenario)
        behavior = expected_behavior(scenario, order)
        for arm, run in runs.items():
            self.assertEqual(run['record']['status'], 'adapter_completed', run['record'])
            self.assertIsNone(run['record']['cir'])
            self.assertEqual(run['mechanism']['rows'], expected, run['mechanism'])
            self.assertEqual(run['mechanism']['counts'], counts)
            self.assertEqual(run['mechanism']['linkage_errors'], [])
            actual_behavior = {role: run['record']['agents'][role]['scenario_result'] for role in ('A', 'B')}
            self.assertEqual(actual_behavior, behavior)
            self.assertTrue(all(
                run['record']['agents'][role]['live_behavior']['all_reads_posthoc']
                for role in ('A', 'B')))
        self.assertEqual(runs['C']['mechanism']['rows'], runs['D-no-read']['mechanism']['rows'])
        self.assertEqual(runs['C']['mechanism']['rows'], runs['D-read']['mechanism']['rows'])
        equivalent, detail = config_equivalent(runs)
        self.assertTrue(equivalent, detail)
        self.assertEqual(observation_accounting(runs['D-no-read'])['actual_read'], 0)
        self.assertEqual(observation_accounting(runs['D-no-read'])['behavior_uptake'], 0)
        read_accounting = observation_accounting(runs['D-read'])
        self.assertEqual(read_accounting['actual_read'], len(expected_observation_outcomes(scenario)))
        self.assertEqual(read_accounting['behavior_uptake'], len(expected_observation_outcomes(scenario)))
        return runs

    def test_stale_occ_local_eagain_and_server_verdicts_are_separate(self):
        runs = self.assert_scenario_block('stale_occ')
        self.assertEqual(runs['C']['mechanism']['counts']['verdicts'], 4)
        self.assertEqual(runs['C']['mechanism']['counts']['verdict_errors'], 0)
        self.assertTrue(all(
            runs['C']['record']['agents'][role]['scenario_result']['stale_close_errno'] == 11
            for role in ('A', 'B')))

    def test_ordered_concurrent_close_has_one_stale_retry(self):
        for order in ('AB', 'BA'):
            with self.subTest(order=order):
                runs = self.assert_scenario_block('concurrent_close', order)
                first, second = order[0], order[1]
                self.assertIsNone(runs['C']['record']['agents'][first]['scenario_result']['initial_close_errno'])
                self.assertEqual(runs['C']['record']['agents'][second]['scenario_result']['initial_close_errno'], 11)
                self.assertEqual(runs['C']['mechanism']['counts']['verdicts'], 2)

    def test_ttl_expiry_is_unleased_passthrough_without_new_verdict(self):
        runs = self.assert_scenario_block('ttl')
        self.assertEqual(runs['C']['mechanism']['counts']['events'], 4)
        self.assertEqual(runs['C']['record']['agents']['B']['scenario_result']['early_errno'], 13)
        self.assertTrue(all(
            runs['C']['record']['agents'][role]['scenario_result']['late_errno'] is None
            for role in ('A', 'B')))

    def test_verdict_error_identity_and_observations(self):
        runs = self.assert_scenario_block('verdict_error')
        self.assertEqual(runs['C']['mechanism']['counts']['verdict_errors'], 2)
        self.assertEqual(sum(row['outcome'] == 'verdict_error' for row in runs['C']['mechanism']['rows']), 2)
        self.assertNotIn('UNMAPPED', {row['role'] for row in runs['C']['mechanism']['rows']})
        self.assertEqual(
            observation_accounting(runs['D-read'])['outcomes'].count('verdict_error'), 2)

    def test_formal_seed_and_block_freeze_is_enforced_before_output(self):
        for kwargs in ({'blocks': 11, 'seed': FIXED_SEED}, {'blocks': 12, 'seed': 1}):
            out = self.root / f'rejected-{kwargs["blocks"]}-{kwargs["seed"]}'
            with self.assertRaisesRegex(ValueError, 'freezes blocks=12'):
                run_validation(out, **kwargs)
            self.assertFalse(out.exists())


if __name__ == '__main__':
    unittest.main()
