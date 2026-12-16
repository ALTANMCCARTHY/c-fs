from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

from pipeline.agent_channel_live import (
    LiveConfirmatoryRunner,
    LiveObservationStream,
    LiveProtocolEndpoint,
    live_socket_path,
    protocol_call,
)
from pipeline.confirmatory_runner import RunSpec


class LiveChannelTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def endpoint(self, run_id: str) -> LiveProtocolEndpoint:
        return LiveProtocolEndpoint(run_id, live_socket_path(run_id, 'B'),
                                    self.root / f'{run_id}-transcript.jsonl',
                                    self.root / f'{run_id}-endpoint.jsonl')

    def test_endpoint_full_transition(self):
        endpoint = self.endpoint('unit-full')
        endpoint.register_pid('A', os.getpid())
        endpoint.start()
        try:
            base = {'run_id': 'unit-full', 'sender': 'A'}
            intent = dict(base, seq=1, message_id='A-1', type='intent', symbol='api')
            self.assertTrue(protocol_call(endpoint.socket_path, intent)['accepted'])
            request = dict(base, seq=2, message_id='A-2', type='lease_request', symbol='api')
            granted = protocol_call(endpoint.socket_path, request)
            self.assertEqual(granted['coordinator'][0]['type'], 'lease_grant')
            read = dict(base, seq=3, message_id='A-3', type='observation_read', reference_id='A-2')
            self.assertTrue(protocol_call(endpoint.socket_path, read)['accepted'])
            release = dict(base, seq=4, message_id='A-4', type='lease_release', reference_id='A-2')
            self.assertTrue(protocol_call(endpoint.socket_path, release)['accepted'])
            finish = dict(base, seq=5, message_id='A-5', type='finish_request')
            finished = protocol_call(endpoint.socket_path, finish)
            self.assertEqual(finished['coordinator'][0]['type'], 'finish_ack')
        finally:
            endpoint.stop()
        summary = endpoint.summary()['protocol']
        self.assertTrue(summary['per_role']['A']['clean_finish'])
        self.assertEqual(summary['per_role']['A']['observation_reads'], 1)
        self.assertEqual(summary['violation_count'], 0)

    def test_peer_spoof_is_hash_only_and_does_not_mutate(self):
        endpoint = self.endpoint('unit-spoof')
        endpoint.register_pid('A', os.getpid())
        endpoint.start()
        try:
            response = protocol_call(endpoint.socket_path, {
                'run_id': 'unit-spoof', 'sender': 'B', 'seq': 1,
                'message_id': 'spoof', 'type': 'intent', 'symbol': 'api',
                'token': 'DO_NOT_LOG_OR_ACCEPT',
            })
        finally:
            endpoint.stop()
        self.assertFalse(response['accepted'])
        self.assertEqual(response['violation'], 'peer_role_mismatch')
        self.assertEqual(endpoint.machine.messages, {})
        self.assertEqual(endpoint.peer_violations, 1)
        text = endpoint.endpoint_log.read_text()
        self.assertNotIn('DO_NOT_LOG_OR_ACCEPT', text)
        self.assertIn('message_hash', text)

    def test_duplicate_sequence_rejected_without_state_mutation(self):
        endpoint = self.endpoint('unit-sequence')
        endpoint.register_pid('A', os.getpid())
        endpoint.start()
        try:
            message = {'run_id': 'unit-sequence', 'sender': 'A', 'seq': 1,
                       'message_id': 'A-1', 'type': 'intent', 'symbol': 'api'}
            self.assertTrue(protocol_call(endpoint.socket_path, message)['accepted'])
            before = dict(endpoint.machine.sender_sequences)
            response = protocol_call(endpoint.socket_path, message)
        finally:
            endpoint.stop()
        self.assertFalse(response['accepted'])
        self.assertEqual(response['violation'], 'out_of_order_sender_sequence')
        self.assertEqual(endpoint.machine.sender_sequences, before)
        self.assertEqual(endpoint.summary()['protocol']['violation_count'], 1)

    def test_stream_handles_partial_lines_and_never_duplicates(self):
        work = self.root / 'work'
        work.mkdir()
        target = work / 'target.py'
        target.write_text('def api() -> int:\n    return 1\n')
        candidate = work / 'candidate.py'
        candidate.write_text('def api() -> int:\n    return 2\n')
        events = self.root / 'events.jsonl'
        request = {
            'seq': 1, 'event': 'request_received', 'client_pid': os.getpid(),
            'target': str(target), 'candidate': str(candidate), 'monotonic_ns': 1,
        }
        old = hashlib.sha256(target.read_bytes()).hexdigest()
        new = hashlib.sha256(candidate.read_bytes()).hexdigest()
        verdict = {
            'seq': 2, 'event': 'verdict', 'request_seq': 1, 'client_pid': os.getpid(),
            'target': str(target), 'candidate': str(candidate), 'monotonic_ns': 2,
            'decision': 'admit', 'old_sha256': old, 'new_sha256': new,
            'changed_symbols': [], 'conflicts': [], 'leased_symbols': [],
        }
        events.write_text(json.dumps(request), encoding='utf-8')
        output = self.root / 'observations.jsonl'
        stream = LiveObservationStream(events, work, output, self.root / 'exposures.jsonl', 'unit-stream')
        stream.register_pid('A', os.getpid())
        stream.start()
        try:
            stream.poll()
            self.assertEqual(len(stream.raw_events), 0)
            with events.open('a', encoding='utf-8') as handle:
                handle.write('\n' + json.dumps(verdict))
                handle.flush()
            stream.poll()
            self.assertEqual(len(stream.raw_events), 1)
            self.assertEqual(len(stream.observations), 0)
            with events.open('a', encoding='utf-8') as handle:
                handle.write('\n')
                handle.flush()
            stream.drain()
        finally:
            stream.stop()
        first_hash = hashlib.sha256(output.read_bytes()).hexdigest()
        stream.poll()
        self.assertEqual(hashlib.sha256(output.read_bytes()).hexdigest(), first_hash)
        rows = [json.loads(line) for line in output.read_text().splitlines()]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['actor_role'], 'A')
        self.assertEqual(rows[0]['path'], 'target.py')
        self.assertEqual(rows[0]['new_sha256'], new)
        self.assertEqual(stream.summary()['source_events'], 2)
        self.assertEqual(stream.summary()['exposed_observations'], 1)

    def test_live_runner_rejects_non_live_arms(self):
        workspace = self.root / 'workspace'
        workspace.mkdir()
        command = (sys.executable, '-c', 'pass')
        spec = RunSpec(run_id='unit-arm', workspace=workspace,
                       run_dir=self.root / 'run', arm='A',
                       agent_a_command=command, agent_b_command=command,
                       gate_command=command)
        with self.assertRaisesRegex(ValueError, 'only B or D'):
            LiveConfirmatoryRunner(spec)


if __name__ == '__main__':
    unittest.main()
