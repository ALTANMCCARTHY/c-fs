from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import unittest

from pipeline import persistent_symbol as ps
from pipeline.agent_channel_cd import MatchedCDRunner
from pipeline.agent_channel_cd_validation import (
    ARMS,
    config_equivalent,
    expected_verdicts,
    live_socket_path,
    mediation_template_hash,
    observation_accounting,
    run_one,
    run_validation,
)
from pipeline.confirmatory_runner import RunSpec


class MatchedCDTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_rejects_non_cd_and_socket_mismatch(self):
        workspace = self.root / 'workspace'
        workspace.mkdir()
        command = (sys.executable, '-c', 'pass')
        base = dict(run_id='unit-cd', workspace=workspace, run_dir=self.root / 'run',
                    agent_a_command=command, agent_b_command=command, gate_command=command)
        with self.assertRaisesRegex(ValueError, 'only C or D'):
            MatchedCDRunner(RunSpec(arm='A', **base), Path('/tmp/unit-cd.sock'))
        spec = RunSpec(arm='C', gate_library=ps.PERSISTENT_SO,
                       gate_env={'WG_SYMBOL_GATE': '1', 'WG_SYMBOL_SOCKET': '/tmp/expected.sock'}, **base)
        with self.assertRaisesRegex(ValueError, 'paired runner identity'):
            MatchedCDRunner(spec, Path('/tmp/other.sock'))

    def test_mediation_template_normalizes_only_run_paths(self):
        def fake(workspace_name):
            workspace = self.root / workspace_name
            run_dir = self.root / f'{workspace_name}-run'
            env = {
                'LD_PRELOAD': '/frozen/gate.so', 'WG_SYMBOL_GATE': '1',
                'WG_LEASES': str(workspace / 'leases.tsv'),
                'WG_LOG': str(workspace / 'audit.log'),
                'WG_REJECT_DIR': str(workspace / 'rejects'),
            }
            return {'spec': type('Spec', (), {'workspace': workspace, 'run_dir': run_dir})(),
                    'runner': type('Runner', (), {'agent_environments': {'A': env}})()}
        left = fake('left')
        right = fake('right')
        self.assertEqual(mediation_template_hash(left, 'A'), mediation_template_hash(right, 'A'))
        right['runner'].agent_environments['A']['WG_SYMBOL_GATE'] = '0'
        self.assertNotEqual(mediation_template_hash(left, 'A'), mediation_template_hash(right, 'A'))

    def test_one_real_matched_block(self):
        socket_path = live_socket_path('unit-matched', 'shared')
        runs = {arm: run_one(self.root, 0, arm, socket_path) for arm in ARMS}
        expected = expected_verdicts()
        self.assertTrue(all(run['record']['status'] == 'adapter_completed' for run in runs.values()))
        self.assertTrue(all(run['mechanism']['rows'] == expected for run in runs.values()))
        self.assertTrue(all(run['mechanism']['linkage_errors'] == [] for run in runs.values()))
        self.assertEqual(runs['C']['mechanism']['rows'], runs['D-no-read']['mechanism']['rows'])
        self.assertEqual(runs['C']['mechanism']['rows'], runs['D-read']['mechanism']['rows'])
        equivalent, detail = config_equivalent(runs)
        self.assertTrue(equivalent, detail)
        self.assertEqual(observation_accounting(runs['D-no-read'])['actual_read'], 0)
        self.assertEqual(observation_accounting(runs['D-no-read'])['behavior_uptake'], 0)
        self.assertEqual(observation_accounting(runs['D-read'])['actual_read'], 2)
        self.assertEqual(observation_accounting(runs['D-read'])['behavior_uptake'], 2)
        self.assertTrue(all(run['record']['cir'] is None for run in runs.values()))

    def test_expected_semantics_include_errno_and_distinct_payloads(self):
        expected = expected_verdicts()
        self.assertEqual(len(expected), 3)
        self.assertEqual({row['status'] for row in expected}, {0, 13})
        self.assertEqual(len({row['new_sha256'] for row in expected}), 3)
        self.assertEqual(sum(row['decision'] == 'deny' for row in expected), 1)
        self.assertEqual(sum(row['decision'] == 'admit' for row in expected), 2)

    def test_seed_change_is_rejected_before_output_creation(self):
        out = self.root / 'rejected-seed'
        with self.assertRaisesRegex(ValueError, 'fixed seed'):
            run_validation(out, blocks=1, seed=1)
        self.assertFalse(out.exists())


if __name__ == '__main__':
    unittest.main()
