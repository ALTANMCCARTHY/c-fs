import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from pipeline import agent_study_prereg as prereg


class AgentStudyPreregTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config_path = prereg.DEFAULT_CONFIG
        cls.config = json.loads(cls.config_path.read_text(encoding='utf-8'))

    def test_registered_design_invariants_pass(self):
        checks = prereg.validate_config(self.config)
        self.assertTrue(all(checks.values()), checks)
        self.assertIsNone(self.config['page_limit'])
        self.assertFalse(self.config['common_protocol']['free_form_agent_chat'])

    def test_protocol_enforcement_hybrid_is_rejected(self):
        config = copy.deepcopy(self.config)
        config['arms'][1]['mandatory_write_gate'] = True
        checks = prereg.validate_config(config)
        self.assertFalse(checks['protocol_only_B_has_no_mandatory_gate'])

    def test_sequential_agent_execution_is_rejected(self):
        config = copy.deepcopy(self.config)
        config['common_protocol']['concurrent_agents'] = False
        config['common_protocol']['launch'] = 'run A to completion, then run B'
        checks = prereg.validate_config(config)
        self.assertFalse(checks['agents_must_run_concurrently'])

    def test_nonblank_real_agent_result_is_rejected(self):
        config = copy.deepcopy(self.config)
        config['results']['Pi_obs'] = 0.25
        checks = prereg.validate_config(config)
        self.assertFalse(checks['real_agent_results_remain_blank'])

    def test_cli_validates_design_without_manufacturing_agent_results(self):
        with tempfile.TemporaryDirectory(prefix='cfs-agent-prereg-test-') as tmp:
            out = Path(tmp) / 'validation.json'
            proc = subprocess.run(
                [sys.executable, '-m', 'pipeline.agent_study_prereg',
                 '--config', str(self.config_path), '--out', str(out)],
                cwd=prereg.ROOT, capture_output=True, text=True, timeout=30)
            self.assertEqual(0, proc.returncode, proc.stdout[-2000:] + proc.stderr[-2000:])
            report = json.loads(out.read_text(encoding='utf-8'))
            self.assertTrue(report['all_design_checks_pass'], report)
            self.assertFalse(report['preflight']['execution_ready'])
            self.assertEqual({key: None for key in prereg.RESULT_KEYS}, report['real_agent_results'])
            self.assertEqual('design-validation-only-not-a-real-agent-result', report['evidence'])


if __name__ == '__main__':
    unittest.main()
