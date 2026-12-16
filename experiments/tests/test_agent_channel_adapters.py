import copy
import json
from pathlib import Path
import tempfile
import unittest

from pipeline.agent_channel_adapters import (
    ContractViolation,
    ProtocolStateMachine,
    VerdictObservationConverter,
    observation_read_receipt,
    observation_uptake_receipt,
    write_jsonl_new,
)
from pipeline.agent_channel_validation import message, observation_contract, protocol_contract, run_validation


class ProtocolAdapterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.run = 'run-test'

    def tearDown(self):
        self.tmp.cleanup()

    def machine(self, name='transcript.jsonl'):
        return ProtocolStateMachine(self.run, self.root / name)

    def test_full_protocol_contract(self):
        result = protocol_contract(self.root)
        self.assertTrue(result['all_checks'], result['checks'])
        self.assertEqual(result['happy_summary']['protocol_compliance_rate'], 1.0)
        self.assertTrue(all(row['clean_finish'] for row in result['happy_summary']['per_role'].values()))

    def test_malformed_and_secret_payload_do_not_leak(self):
        machine = self.machine()
        self.assertFalse(machine.apply([])['accepted'])
        secret = message(self.run, 'A', 1, 'A-intent', 'intent', 'api')
        secret['token'] = 'NEVER_WRITE_THIS'
        result = machine.apply(secret)
        self.assertFalse(result['accepted'])
        self.assertEqual(result['violation'], 'unexpected_message_field')
        self.assertNotIn('NEVER_WRITE_THIS', (self.root / 'transcript.jsonl').read_text())
        self.assertEqual(machine.sender_sequences['A'], 0)

    def test_double_grant_is_atomic(self):
        machine = self.machine()
        for row in [
            message(self.run, 'A', 1, 'A-i', 'intent', 'api'),
            message(self.run, 'A', 2, 'A-r', 'lease_request', 'api'),
            message(self.run, 'coordinator', 1, 'C-g-A', 'lease_grant', reference_id='A-r'),
            message(self.run, 'B', 1, 'B-i', 'intent', 'api'),
            message(self.run, 'B', 2, 'B-r', 'lease_request', 'api'),
        ]:
            self.assertTrue(machine.apply(row)['accepted'])
        denied = machine.apply(message(self.run, 'coordinator', 2, 'C-g-B', 'lease_grant', reference_id='B-r'))
        self.assertFalse(denied['accepted'])
        self.assertEqual(denied['violation'], 'symbol_already_leased')
        self.assertEqual(machine.symbol_owner['api'], 'A-r')
        self.assertEqual(machine.requests['B-r']['status'], 'pending')
        self.assertEqual(machine.sender_sequences['coordinator'], 1)

    def test_out_of_order_attempt_can_retry_same_sequence(self):
        machine = self.machine()
        early = message(self.run, 'A', 2, 'A-early', 'intent', 'api')
        self.assertEqual(machine.apply(early)['violation'], 'out_of_order_sender_sequence')
        valid = message(self.run, 'A', 1, 'A-valid', 'intent', 'api')
        self.assertTrue(machine.apply(valid)['accepted'])
        self.assertEqual(machine.sender_sequences['A'], 1)

    def test_finish_requires_release_then_ack(self):
        machine = self.machine()
        for row in [
            message(self.run, 'A', 1, 'A-i', 'intent', 'api'),
            message(self.run, 'A', 2, 'A-r', 'lease_request', 'api'),
            message(self.run, 'coordinator', 1, 'C-g-A', 'lease_grant', reference_id='A-r'),
        ]:
            machine.apply(row)
        self.assertEqual(machine.apply(message(self.run, 'A', 3, 'A-f-early', 'finish_request'))['violation'],
                         'finish_with_pending_or_held_lease')
        self.assertTrue(machine.apply(message(self.run, 'A', 3, 'A-release', 'lease_release', reference_id='A-r'))['accepted'])
        self.assertTrue(machine.apply(message(self.run, 'A', 4, 'A-f', 'finish_request'))['accepted'])
        self.assertTrue(machine.apply(message(self.run, 'coordinator', 2, 'C-f-A', 'finish_ack', reference_id='A-f'))['accepted'])
        self.assertTrue(machine.summary()['per_role']['A']['clean_finish'])


class ObservationAdapterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.target = str(self.root / 'contract.py')
        self.candidate = self.target + '.cfs-shadow-1'
        self.request = {'seq': 1, 'event': 'request_received', 'client_pid': 10,
                        'target': self.target, 'candidate': self.candidate, 'monotonic_ns': 1}
        self.verdict = {'seq': 2, 'event': 'verdict', 'request_seq': 1, 'client_pid': 10,
                        'target': self.target, 'candidate': self.candidate, 'monotonic_ns': 2,
                        'decision': 'deny', 'old_sha256': '0' * 64, 'new_sha256': '1' * 64,
                        'changed_symbols': ['api'], 'conflicts': ['api'], 'leased_symbols': ['api']}
        self.converter = VerdictObservationConverter(self.root, {10: 'A'})

    def tearDown(self):
        self.tmp.cleanup()

    def test_real_mechanism_record_contract(self):
        result = observation_contract(self.root)
        self.assertTrue(result['all_checks'], result['checks'])
        self.assertEqual(result['source_events'], 74)
        self.assertEqual(result['observations'], 37)
        self.assertEqual(result['outcome_counts']['contract_refusal'], 27)
        self.assertEqual(result['source_verdict_errors'], 1)

    def test_verdict_error_uses_request_identity_and_hides_detail(self):
        error = {'seq': 2, 'event': 'verdict_error', 'request_seq': 1, 'client_pid': 10,
                 'decision': 'deny', 'error': 'SyntaxError: invalid syntax (<unknown>, line 1)'}
        obs = self.converter.convert([self.request, error], 'error-stream')[0]
        self.assertEqual(obs['path'], 'contract.py')
        self.assertEqual(obs['outcome_class'], 'verdict_error')
        self.assertEqual(obs['error_type'], 'SyntaxError')
        self.assertNotIn(error['error'], json.dumps(obs))

    def test_verdict_error_explicit_target_mismatch_rejected(self):
        error = {'seq': 2, 'event': 'verdict_error', 'request_seq': 1, 'client_pid': 10,
                 'target': str(self.root / 'other.py'), 'decision': 'deny', 'error': 'SyntaxError: bad'}
        with self.assertRaisesRegex(ContractViolation, 'verdict_request_target_mismatch'):
            self.converter.convert([self.request, error], 'error-mismatch')

    def test_normal_verdict_missing_target_rejected(self):
        malformed = copy.deepcopy(self.verdict)
        del malformed['target']
        with self.assertRaisesRegex(ContractViolation, 'verdict_request_target_mismatch'):
            self.converter.convert([self.request, malformed], 'missing-target')

    def test_outside_root_and_sequence_gap_rejected(self):
        outside_request = copy.deepcopy(self.request)
        outside_request['target'] = '/etc/passwd'
        outside = copy.deepcopy(self.verdict)
        outside['target'] = '/etc/passwd'
        with self.assertRaisesRegex(ContractViolation, 'target_outside_workspace_root'):
            self.converter.convert([outside_request, outside], 'outside')
        gap = copy.deepcopy(self.verdict)
        gap['seq'] = 3
        with self.assertRaisesRegex(ContractViolation, 'audit_sequence_gap_or_reordering'):
            self.converter.convert([self.request, gap], 'gap')

    def test_read_and_uptake_are_separate_and_output_never_overwrites(self):
        obs = self.converter.convert([self.request, self.verdict], 'receipts')[0]
        read = observation_read_receipt(obs, 'A', 'read-1')
        uptake = observation_uptake_receipt(obs, 'A', 'uptake-1', 'retry_after_refusal')
        self.assertIsNone(read['behavior_uptake'])
        self.assertEqual(uptake['behavior_uptake'], 'retry_after_refusal')
        self.assertIsNone(obs['exposure']['behavior_uptake'])
        path = self.root / 'observations.jsonl'
        write_jsonl_new(path, [obs])
        with self.assertRaises(FileExistsError):
            write_jsonl_new(path, [obs])

    def test_full_validation_preserves_null_agent_results_and_not_ready(self):
        result = run_validation(self.root / 'formal')
        self.assertTrue(result['all_checks'])
        self.assertTrue(all(value is None for value in result['real_agent_results'].values()))
        self.assertFalse(result['execution_readiness']['live_stream_integration_complete'])
        self.assertFalse(result['execution_readiness']['confirmatory_execution_ready'])


if __name__ == '__main__':
    unittest.main()
