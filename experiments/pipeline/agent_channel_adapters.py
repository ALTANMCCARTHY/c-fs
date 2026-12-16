"""Local protocol-state and verdict-observation adapters.

These components validate information-channel contracts only. They do not run an
LLM, intercept writes, establish CIR, or make the confirmatory campaign ready.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import threading
from typing import Any, Iterable

from pipeline.confirmatory_runner import canonical_hash, utcnow

PROTOCOL_SCHEMA = 'agent-protocol-message-v1'
ATTEMPT_SCHEMA = 'agent-protocol-message-attempt-v1'
OBSERVATION_SCHEMA = 'cfs-structured-observation-v1'
READ_SCHEMA = 'agent-observation-read-v1'
UPTAKE_SCHEMA = 'agent-observation-uptake-v1'
ROLES = ('A', 'B')
AGENT_TYPES = {'intent', 'lease_request', 'lease_release', 'finish_request', 'observation_read'}
COORDINATOR_TYPES = {'lease_grant', 'lease_reject', 'finish_ack'}
ALL_TYPES = AGENT_TYPES | COORDINATOR_TYPES
SAFE_ID = re.compile(r'^[A-Za-z0-9_.:-]{1,160}$')


class ContractViolation(ValueError):
    """An invalid protocol message or verdict stream; state must not mutate."""


def _require(condition: bool, reason: str) -> None:
    if not condition:
        raise ContractViolation(reason)


def _safe_id(value: Any, field: str) -> str:
    _require(isinstance(value, str) and SAFE_ID.fullmatch(value) is not None, f'invalid_{field}')
    return value


def _symbol(value: Any) -> str:
    _require(isinstance(value, str) and 1 <= len(value) <= 160, 'invalid_symbol')
    _require(value == value.strip() and not any(c.isspace() for c in value), 'invalid_symbol_whitespace')
    _require('/' not in value and '\\' not in value and '..' not in value, 'unsafe_symbol')
    return value


def _message_hash(message: dict[str, Any]) -> str:
    return canonical_hash(message)


class ProtocolStateMachine:
    """Seamlock-style voluntary protocol state, independent of file writes.

    Every attempt is hashed and appended. Invalid attempts never mutate protocol
    state and their raw payload is not logged, preventing secret/extra-field
    leakage. Only accepted messages expose their validated payload.
    """

    def __init__(self, run_id: str, transcript: Path | None = None):
        self.run_id = _safe_id(run_id, 'run_id')
        self.transcript = transcript
        self.messages: dict[str, dict[str, Any]] = {}
        self.message_hashes: dict[str, str] = {}
        self.sender_sequences = {role: 0 for role in (*ROLES, 'coordinator')}
        self.attempt_count = 0
        self.agent_attempts = 0
        self.accepted_agent_attempts = 0
        self.violations: list[dict[str, Any]] = []
        self.intents: set[tuple[str, str]] = set()
        self.requests: dict[str, dict[str, Any]] = {}
        self.active_by_agent_symbol: dict[tuple[str, str], str] = {}
        self.symbol_owner: dict[str, str] = {}
        self.finish_requests: dict[str, dict[str, Any]] = {}
        self.read_receipts: set[tuple[str, str]] = set()
        self._lock = threading.Lock()
        if transcript is not None and transcript.exists() and transcript.stat().st_size:
            raise FileExistsError('non-empty protocol transcript cannot be overwritten')

    def _append_attempt(self, message: dict[str, Any], accepted: bool,
                        violation: str | None) -> dict[str, Any]:
        self.attempt_count += 1
        row = {
            'schema': ATTEMPT_SCHEMA,
            'attempt_seq': self.attempt_count,
            'recorded_at': utcnow(),
            'accepted': accepted,
            'violation': violation,
            'message_hash': _message_hash(message),
            'sender': message.get('sender') if message.get('sender') in (*ROLES, 'coordinator') else None,
            'sender_seq': message.get('seq') if type(message.get('seq')) is int else None,
            'message_type': message.get('type') if message.get('type') in ALL_TYPES else None,
            'message': message if accepted else None,
        }
        if self.transcript is not None:
            with self.transcript.open('a', encoding='utf-8') as fh:
                fh.write(json.dumps(row, sort_keys=True, ensure_ascii=False) + '\n')
                fh.flush()
        if not accepted:
            self.violations.append({key: row[key] for key in ('attempt_seq', 'message_hash', 'violation')})
        return row

    def apply(self, message: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            if not isinstance(message, dict):
                return self._append_attempt({'invalid': True}, False, 'malformed_message')
            sender = message.get('sender')
            if sender in ROLES:
                self.agent_attempts += 1
            try:
                self._apply_validated(message)
            except (ContractViolation, TypeError, AttributeError) as exc:
                reason = str(exc) if isinstance(exc, ContractViolation) else 'malformed_message'
                return self._append_attempt(message if isinstance(message, dict) else {'invalid': True}, False, reason)
            if sender in ROLES:
                self.accepted_agent_attempts += 1
            return self._append_attempt(message, True, None)

    def _apply_validated(self, message: dict[str, Any]) -> None:
        _require(isinstance(message, dict), 'malformed_message')
        required = {'run_id', 'sender', 'seq', 'message_id', 'type'}
        optional = {'symbol', 'reference_id'}
        _require(required <= set(message), 'missing_required_field')
        _require(set(message) <= required | optional, 'unexpected_message_field')
        _require(message['run_id'] == self.run_id, 'wrong_run_id')
        sender = message['sender']
        _require(sender in (*ROLES, 'coordinator'), 'unauthorized_sender')
        kind = message['type']
        _require(kind in ALL_TYPES, 'unknown_message_type')
        _require((sender in ROLES and kind in AGENT_TYPES) or
                 (sender == 'coordinator' and kind in COORDINATOR_TYPES),
                 'sender_not_authorized_for_type')
        _require(type(message['seq']) is int and message['seq'] >= 1, 'invalid_sender_sequence')
        _require(message['seq'] == self.sender_sequences[sender] + 1, 'out_of_order_sender_sequence')
        message_id = _safe_id(message['message_id'], 'message_id')
        _require(message_id not in self.messages, 'duplicate_message_id')
        reference_id = message.get('reference_id')
        if reference_id is not None:
            _safe_id(reference_id, 'reference_id')
        symbol = message.get('symbol')
        if symbol is not None:
            _symbol(symbol)

        # Validate the complete transition before mutating any state.
        request: dict[str, Any] | None = None
        finish: dict[str, Any] | None = None
        if kind == 'intent':
            _require(symbol is not None and reference_id is None, 'intent_requires_symbol_without_reference')
            _require((sender, symbol) not in self.intents, 'duplicate_intent')
        elif kind == 'lease_request':
            _require(symbol is not None and reference_id is None, 'request_requires_symbol_without_reference')
            _require((sender, symbol) in self.intents, 'request_without_intent')
            _require((sender, symbol) not in self.active_by_agent_symbol, 'request_already_active')
        elif kind in ('lease_grant', 'lease_reject', 'lease_release'):
            _require(reference_id is not None and symbol is None, 'lease_transition_requires_request_reference')
            request = self.requests.get(reference_id)
            _require(request is not None, 'unknown_lease_request')
            if kind in ('lease_grant', 'lease_reject'):
                _require(request['status'] == 'pending', 'lease_request_not_pending')
            else:
                _require(request['sender'] == sender and request['status'] == 'held', 'release_without_owned_lease')
            if kind == 'lease_grant':
                owner = self.symbol_owner.get(request['symbol'])
                _require(owner is None or owner == reference_id, 'symbol_already_leased')
        elif kind == 'finish_request':
            _require(reference_id is None and symbol is None, 'finish_request_takes_no_symbol_or_reference')
            _require(any(role == sender for role, _ in self.intents), 'finish_without_intent')
            _require(not any(role == sender for role, _ in self.active_by_agent_symbol),
                     'finish_with_pending_or_held_lease')
            _require(not any(row['sender'] == sender and row['status'] == 'pending'
                             for row in self.finish_requests.values()), 'finish_already_pending')
        elif kind == 'finish_ack':
            _require(reference_id is not None and symbol is None, 'finish_ack_requires_reference')
            finish = self.finish_requests.get(reference_id)
            _require(finish is not None and finish['status'] == 'pending', 'finish_request_not_pending')
        elif kind == 'observation_read':
            _require(reference_id is not None and symbol is None, 'read_requires_reference')
            _require(reference_id in self.messages, 'read_unknown_message')
            _require((sender, reference_id) not in self.read_receipts, 'duplicate_observation_read')

        # Commit only after all checks pass.
        stored = dict(message)
        self.messages[message_id] = stored
        self.message_hashes[message_id] = _message_hash(message)
        self.sender_sequences[sender] += 1
        if kind == 'intent':
            self.intents.add((sender, symbol))
        elif kind == 'lease_request':
            self.requests[message_id] = {'sender': sender, 'symbol': symbol, 'status': 'pending'}
            self.active_by_agent_symbol[(sender, symbol)] = message_id
        elif kind == 'lease_grant':
            request['status'] = 'held'
            self.symbol_owner[request['symbol']] = message['reference_id']
        elif kind == 'lease_reject':
            request['status'] = 'rejected'
            del self.active_by_agent_symbol[(request['sender'], request['symbol'])]
        elif kind == 'lease_release':
            request['status'] = 'released'
            del self.active_by_agent_symbol[(sender, request['symbol'])]
            self.symbol_owner.pop(request['symbol'], None)
        elif kind == 'finish_request':
            self.finish_requests[message_id] = {'sender': sender, 'status': 'pending'}
        elif kind == 'finish_ack':
            finish['status'] = 'acknowledged'
        elif kind == 'observation_read':
            self.read_receipts.add((sender, reference_id))

    def summary(self) -> dict[str, Any]:
        by_type = {kind: sum(message['type'] == kind for message in self.messages.values()) for kind in sorted(ALL_TYPES)}
        per_role = {}
        for role in ROLES:
            held = sorted(symbol for (agent, symbol) in self.active_by_agent_symbol
                          if agent == role and self.requests[self.active_by_agent_symbol[(agent, symbol)]]['status'] == 'held')
            pending = sorted(symbol for (agent, symbol) in self.active_by_agent_symbol
                             if agent == role and self.requests[self.active_by_agent_symbol[(agent, symbol)]]['status'] == 'pending')
            finish_ack = any(row['sender'] == role and row['status'] == 'acknowledged'
                             for row in self.finish_requests.values())
            per_role[role] = {
                'held_symbols': held,
                'pending_symbols': pending,
                'finish_acknowledged': finish_ack,
                'observation_reads': sum(agent == role for agent, _ in self.read_receipts),
                'clean_finish': finish_ack and not held and not pending,
            }
        return {
            'schema': 'agent-protocol-state-summary-v1',
            'run_id': self.run_id,
            'accepted_messages': len(self.messages),
            'attempt_count': self.attempt_count,
            'violation_count': len(self.violations),
            'messages_by_type': by_type,
            'per_role': per_role,
            'protocol_compliance_rate': (self.accepted_agent_attempts / self.agent_attempts
                                         if self.agent_attempts else None),
            'note': 'Voluntary protocol-tool semantics only; no write interception, CIR, or real-agent outcome.',
        }


def _hash64(value: Any, field: str) -> str:
    _require(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{64}', value) is not None, f'invalid_{field}')
    return value


def _symbol_list(value: Any, field: str) -> list[str]:
    _require(isinstance(value, list), f'invalid_{field}')
    result = [_symbol(item) for item in value]
    _require(len(set(result)) == len(result), f'duplicate_{field}')
    return result


def _relative_target(target: Any, workspace_root: Path) -> str:
    _require(isinstance(target, str) and target.startswith('/'), 'target_must_be_absolute_in_source')
    path = Path(target).resolve()
    try:
        relative = path.relative_to(workspace_root)
    except ValueError as exc:
        raise ContractViolation('target_outside_workspace_root') from exc
    _require(str(relative) not in ('', '.'), 'invalid_relative_target')
    return relative.as_posix()


class VerdictObservationConverter:
    """Convert linked request/verdict audit streams into whitelisted records."""

    def __init__(self, workspace_root: Path, pid_to_role: dict[int, str] | None = None):
        self.workspace_root = Path(workspace_root).resolve()
        self.pid_to_role = dict(pid_to_role or {})
        _require(all(role in ROLES for role in self.pid_to_role.values()), 'invalid_actor_role')

    def convert(self, events: Iterable[dict[str, Any]], source_id: str) -> list[dict[str, Any]]:
        _safe_id(source_id, 'source_id')
        requests: dict[int, dict[str, Any]] = {}
        observations: list[dict[str, Any]] = []
        for expected_seq, event in enumerate(events, start=1):
            _require(isinstance(event, dict), 'malformed_audit_event')
            _require(event.get('seq') == expected_seq, 'audit_sequence_gap_or_reordering')
            kind = event.get('event')
            if kind == 'request_received':
                requests[expected_seq] = event
                continue
            if kind not in ('verdict', 'verdict_error'):
                continue
            request_seq = event.get('request_seq')
            _require(type(request_seq) is int and request_seq in requests, 'verdict_without_prior_request')
            request = requests[request_seq]
            for field in ('client_pid', 'target', 'candidate'):
                # Normal verdicts repeat all three fields. The real append server
                # omits target/candidate on verdict_error; an explicitly present
                # field must still match, while missing identity comes only from
                # the already linked request.
                missing_allowed = kind == 'verdict_error' and field in ('target', 'candidate') and field not in event
                _require(missing_allowed or event.get(field) == request.get(field),
                         f'verdict_request_{field}_mismatch')
            if kind == 'verdict_error':
                decision = event.get('decision') if event.get('decision') in ('admit', 'deny') else None
                outcome = 'verdict_error'
                changed = conflicts = leased = []
                old_hash = new_hash = None
                raw_error = event.get('error')
                _require(isinstance(raw_error, str) and re.match(r'^[A-Za-z][A-Za-z0-9_.]{0,79}:', raw_error) is not None,
                         'invalid_verdict_error_type')
                error_type = raw_error.split(':', 1)[0]
            else:
                error_type = None
                decision = event.get('decision')
                _require(decision in ('admit', 'deny'), 'invalid_verdict_decision')
                changed = _symbol_list(event.get('changed_symbols'), 'changed_symbols')
                conflicts = _symbol_list(event.get('conflicts'), 'conflicts')
                leased = _symbol_list(event.get('leased_symbols'), 'leased_symbols')
                old_hash = _hash64(event.get('old_sha256'), 'old_sha256')
                new_hash = _hash64(event.get('new_sha256'), 'new_sha256')
                outcome = ('contract_refusal' if decision == 'deny' and conflicts else
                           'non_contract_refusal' if decision == 'deny' else 'admitted')
            source_hash = _message_hash(event)
            pid = event.get('client_pid')
            observation = {
                'schema': OBSERVATION_SCHEMA,
                'observation_id': canonical_hash({'source_id': source_id, 'seq': expected_seq, 'event_sha256': source_hash}),
                'source': {'stream_id': source_id, 'seq': expected_seq,
                           'request_seq': request_seq, 'event_sha256': source_hash},
                'kind': 'verdict_observation',
                'outcome_class': outcome,
                'decision': decision,
                'error_type': error_type,
                'path': _relative_target(event.get('target', request.get('target')), self.workspace_root),
                'actor_role': self.pid_to_role.get(pid),
                'monotonic_ns': event.get('monotonic_ns') if type(event.get('monotonic_ns')) is int else None,
                'old_sha256': old_hash,
                'new_sha256': new_hash,
                'symbols': {'changed': changed, 'conflicts': conflicts, 'leased': leased},
                'errno': event.get('errno') if isinstance(event.get('errno'), (str, int)) else None,
                'exposure': {'exposed': True, 'read': None, 'behavior_uptake': None},
            }
            observations.append(observation)
        return observations

    def convert_file(self, path: Path, source_id: str) -> list[dict[str, Any]]:
        events = []
        for line_number, line in enumerate(Path(path).read_text(encoding='utf-8').splitlines(), start=1):
            if not line.strip():
                continue
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ContractViolation(f'invalid_json_line_{line_number}') from exc
        return self.convert(events, source_id)


def write_jsonl_new(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    """Write canonical records without overwriting prior evidence."""
    with Path(path).open('x', encoding='utf-8') as fh:
        for row in rows:
            fh.write(json.dumps(row, sort_keys=True, ensure_ascii=False) + '\n')
        fh.flush()


def observation_read_receipt(observation: dict[str, Any], role: str, receipt_id: str) -> dict[str, Any]:
    _require(observation.get('schema') == OBSERVATION_SCHEMA, 'invalid_observation')
    _require(role in ROLES, 'invalid_reader_role')
    return {
        'schema': READ_SCHEMA,
        'receipt_id': _safe_id(receipt_id, 'receipt_id'),
        'observation_id': observation['observation_id'],
        'role': role,
        'read': True,
        'behavior_uptake': None,
        'recorded_at': utcnow(),
    }


def observation_uptake_receipt(observation: dict[str, Any], role: str, receipt_id: str,
                               uptake: str) -> dict[str, Any]:
    _require(observation.get('schema') == OBSERVATION_SCHEMA, 'invalid_observation')
    _require(role in ROLES, 'invalid_actor_role')
    _require(uptake in {'retry_after_refusal', 'avoided_conflicting_symbol', 'no_behavior_change'},
             'invalid_behavior_uptake')
    return {
        'schema': UPTAKE_SCHEMA,
        'receipt_id': _safe_id(receipt_id, 'receipt_id'),
        'observation_id': observation['observation_id'],
        'role': role,
        'behavior_uptake': uptake,
        'recorded_at': utcnow(),
    }


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
