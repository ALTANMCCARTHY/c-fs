import dataclasses
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from pipeline import confirmatory_runner_validation as validation
from pipeline.confirmatory_runner import ConfirmatoryRunner, RESULT_KEYS


class ConfirmatoryRunnerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='cfs-confirmatory-runner-test-')
        cls.root = Path(cls.tmp.name)
        proc = subprocess.run(
            [sys.executable, '-m', 'pipeline.confirmatory_runner_validation', '--out', str(cls.root)],
            cwd=validation.ROOT, capture_output=True, text=True, timeout=60)
        if proc.returncode != 0:
            raise AssertionError(proc.stdout[-4000:] + proc.stderr[-4000:])
        cls.report = json.loads((cls.root / 'validation.json').read_text())
        cls.runs = {row['name']: row for row in cls.report['runs']}
        cls.records = {name: json.loads(Path(row['run_json']).read_text()) for name, row in cls.runs.items()}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_ready_barrier_produces_overlap_and_blind_common_gate(self):
        for name in ('A-normal', 'B-protocol-only', 'C-enforcement', 'D-observation'):
            self.assertTrue(self.runs[name]['overlap_after_release'], self.records[name])
            self.assertEqual('adapter_completed', self.records[name]['status'])
            self.assertEqual([], self.records[name]['common_gate']['forbidden_arm_or_mediation_env_names'])
            gate_env = self.records[name]['common_gate_environment_names']
            self.assertNotIn('EXPERIMENT_ARM', gate_env)
            self.assertNotIn('LD_PRELOAD', gate_env)

    def test_protocol_only_B_never_loads_cfs(self):
        for agent in self.records['B-protocol-only']['agents'].values():
            self.assertFalse(agent['ld_preload_present'])
            self.assertTrue(agent['protocol_visible'])
            self.assertTrue(agent['protocol_document_sha256'])
            self.assertFalse(agent['structured_observation_visible'])

    def test_C_D_share_gate_and_differ_only_in_observation(self):
        c, d = self.records['C-enforcement'], self.records['D-observation']
        self.assertEqual(c['gate_environment_sha256'], d['gate_environment_sha256'])
        self.assertEqual(c['gate_library_sha256'], d['gate_library_sha256'])
        for agent in c['agents'].values():
            self.assertTrue(agent['ld_preload_present'])
            self.assertFalse(agent['structured_observation_visible'])
        for agent in d['agents'].values():
            self.assertTrue(agent['ld_preload_present'])
            self.assertTrue(agent['structured_observation_visible'])

    def test_valid_task_rejection_is_not_infrastructure_failure(self):
        reject = self.records['valid-task-reject']
        self.assertEqual('adapter_completed', reject['status'])
        self.assertFalse(reject['adapter_gate_accept'])
        self.assertIsNone(reject['cir'])
        for name in ('agent-not-ready-crash', 'provider-error', 'malformed-gate'):
            record = self.records[name]
            self.assertEqual('infrastructure_error', record['status'])
            self.assertIsNone(record['cir'])
            self.assertTrue((self.root / 'work' / name / 'errors.log').is_file())

    def test_all_adapter_real_agent_metrics_are_null(self):
        self.assertTrue(self.report['all_checks_pass'], self.report)
        for record in self.records.values():
            self.assertIsNone(record['cir'])
            self.assertEqual({key: None for key in RESULT_KEYS}, record['real_agent_results'])
        self.assertEqual({key: None for key in RESULT_KEYS}, self.report['real_agent_results'])
        self.assertEqual('adapter-validation-only-not-a-real-agent-result', self.report['evidence'])

    def test_real_mode_and_secret_arguments_fail_closed(self):
        spec = validation.make_spec(self.root / 'guards', 'real-guard', 'A')
        with self.assertRaisesRegex(ValueError, 'explicit readiness'):
            dataclasses.replace(spec, execution_mode='real-agent', real_agent_ready=False)
        with self.assertRaisesRegex(ValueError, 'secret-bearing'):
            dataclasses.replace(spec, agent_a_command=('python3', '--token', 'not-allowed'))

    def test_hybrid_and_observation_leaking_configs_are_rejected(self):
        b = validation.make_spec(self.root / 'guards', 'B-hybrid', 'B')
        with self.assertRaisesRegex(ValueError, 'must remain protocol-only'):
            dataclasses.replace(b, gate_library=validation.DEFAULT_GATE_SO)
        c = validation.make_spec(self.root / 'guards', 'C-leak', 'C')
        with self.assertRaisesRegex(ValueError, 'observation-leaking'):
            dataclasses.replace(c, gate_env={'WG_SYMBOL_GATE': '1', 'CFS_AGENT_OBSERVATION': 'structured-v1'})
        with self.assertRaisesRegex(ValueError, 'only B may carry'):
            dataclasses.replace(c, protocol_document=self.root / 'protocol.md')

    def test_completed_cell_cannot_be_overwritten(self):
        run_json = self.root / 'work' / 'A-normal' / 'run.json'
        before = hashlib.sha256(run_json.read_bytes()).hexdigest()
        spec = validation.make_spec(self.root, 'A-normal', 'A')
        with self.assertRaises(FileExistsError):
            ConfirmatoryRunner(spec).run()
        after = hashlib.sha256(run_json.read_bytes()).hexdigest()
        self.assertEqual(before, after)


if __name__ == '__main__':
    unittest.main()
