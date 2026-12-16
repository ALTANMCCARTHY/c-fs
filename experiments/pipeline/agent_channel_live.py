"""Live local-process protocol endpoints and streaming verdict observations.

The module adds process/channel integration without changing the frozen v0.26
runner or contract adapters.  B uses a peer-credential-checked Unix socket and
D incrementally converts a running WGA1 audit stream.  Deterministic local
processes validate exposure/read/uptake plumbing only; they are not LLM agents.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import socket
import socketserver
import stat
import struct
import threading
import time
from typing import Any

from pipeline.agent_channel_adapters import (
    ContractViolation,
    ProtocolStateMachine,
    ROLES,
    VerdictObservationConverter,
    sha256_file,
)
from pipeline.confirmatory_runner import (
    ConfirmatoryRunner,
    RESULT_KEYS,
    RunSpec,
    canonical_hash,
    utcnow,
)
from pipeline.verdict_audit_append import AppendServer, AUDIT_MODE

LIVE_CHANNEL_SCHEMA = 'agent-live-channel-validation-v1'
LIVE_PROTOCOL_RESPONSE_SCHEMA = 'agent-live-protocol-response-v1'
LIVE_EXPOSURE_SCHEMA = 'agent-live-observation-exposure-v1'
MAX_PROTOCOL_MESSAGE_BYTES = 65536


def live_socket_path(run_id: str, arm: str) -> Path:
    """Short deterministic per-process path, suitable for Linux AF_UNIX."""
    digest = hashlib.sha256(f'{run_id}:{arm}'.encode()).hexdigest()[:10]
    return Path(f'/tmp/wgl-{os.getpid()}-{digest}.sock')


def protocol_call(socket_path: Path, message: dict[str, Any], timeout: float = 5.0) -> dict[str, Any]:
    """Send one framed message on a fresh connection and read one response."""
    payload = (json.dumps(message, sort_keys=True, ensure_ascii=False) + '\n').encode()
    if len(payload) > MAX_PROTOCOL_MESSAGE_BYTES:
        raise ValueError('protocol message too large')
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(timeout)
        client.connect(str(socket_path))
        client.sendall(payload)
        data = bytearray()
        while not data.endswith(b'\n'):
            chunk = client.recv(8192)
            if not chunk:
                raise EOFError('protocol endpoint closed before response')
            data.extend(chunk)
            if len(data) > MAX_PROTOCOL_MESSAGE_BYTES:
                raise ValueError('protocol response too large')
    response = json.loads(bytes(data).decode())
    if response.get('schema') != LIVE_PROTOCOL_RESPONSE_SCHEMA:
        raise ValueError('invalid protocol response schema')
    return response


class _ThreadedUnixServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    block_on_close = False


class LiveProtocolEndpoint:
    """Serve ProtocolStateMachine messages over a peer-authenticated socket."""

    def __init__(self, run_id: str, socket_path: Path, transcript: Path, endpoint_log: Path):
        self.run_id = run_id
        self.socket_path = Path(socket_path)
        self.endpoint_log = Path(endpoint_log)
        self.machine = ProtocolStateMachine(run_id, transcript)
        self.pid_to_role: dict[int, str] = {}
        self.peer_violations = 0
        self._transition_lock = threading.Lock()
        self._server: _ThreadedUnixServer | None = None
        self._thread: threading.Thread | None = None

    def register_pid(self, role: str, pid: int) -> None:
        if role not in ROLES or type(pid) is not int or pid <= 0:
            raise ValueError('invalid live protocol peer binding')
        with self._transition_lock:
            self.pid_to_role[pid] = role

    def start(self) -> None:
        if self._server is not None:
            raise RuntimeError('protocol endpoint already started')
        if self.socket_path.exists() or self.socket_path.is_symlink():
            if not stat.S_ISSOCK(self.socket_path.lstat().st_mode):
                raise RuntimeError('refusing to replace a non-socket protocol path')
            self.socket_path.unlink()
        if len(os.fsencode(self.socket_path)) >= 100:
            raise ValueError('protocol Unix socket path must be shorter than 100 bytes')
        self.endpoint_log.parent.mkdir(parents=True, exist_ok=True)
        if self.endpoint_log.exists() and self.endpoint_log.stat().st_size:
            raise FileExistsError('non-empty endpoint log cannot be overwritten')
        endpoint = self

        class Handler(socketserver.BaseRequestHandler):
            def handle(self) -> None:
                self.request.settimeout(10)
                try:
                    cred = self.request.getsockopt(
                        socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('3i'))
                    peer_pid = struct.unpack('3i', cred)[0]
                    data = bytearray()
                    while not data.endswith(b'\n'):
                        chunk = self.request.recv(8192)
                        if not chunk:
                            break
                        data.extend(chunk)
                        if len(data) > MAX_PROTOCOL_MESSAGE_BYTES:
                            break
                    response = endpoint._handle_bytes(bytes(data), peer_pid)
                except Exception as exc:  # transport/parser failure is explicit, never silent
                    response = {
                        'schema': LIVE_PROTOCOL_RESPONSE_SCHEMA,
                        'accepted': False,
                        'violation': f'endpoint_{type(exc).__name__}',
                        'coordinator': [],
                    }
                self.request.sendall((json.dumps(response, sort_keys=True) + '\n').encode())

        self._server = _ThreadedUnixServer(str(self.socket_path), Handler)
        os.chmod(self.socket_path, 0o600)
        self._thread = threading.Thread(target=self._server.serve_forever,
                                        kwargs={'poll_interval': 0.02}, daemon=True)
        self._thread.start()

    def _endpoint_rejection(self, message: dict[str, Any], peer_pid: int, reason: str) -> dict[str, Any]:
        self.peer_violations += 1
        row = {
            'schema': 'agent-live-endpoint-attempt-v1',
            'recorded_at': utcnow(),
            'accepted': False,
            'violation': reason,
            'message_hash': canonical_hash(message),
            'peer_pid': peer_pid,
            'claimed_sender': message.get('sender') if message.get('sender') in (*ROLES, 'coordinator') else None,
        }
        with self.endpoint_log.open('a', encoding='utf-8') as handle:
            handle.write(json.dumps(row, sort_keys=True) + '\n')
            handle.flush()
        return {
            'schema': LIVE_PROTOCOL_RESPONSE_SCHEMA,
            'accepted': False,
            'violation': reason,
            'message_hash': row['message_hash'],
            'coordinator': [],
        }

    def _coordinator(self, kind: str, reference_id: str) -> dict[str, Any]:
        seq = self.machine.sender_sequences['coordinator'] + 1
        message = {
            'run_id': self.run_id,
            'sender': 'coordinator',
            'seq': seq,
            'message_id': f'coordinator-{seq}-{kind}',
            'type': kind,
            'reference_id': reference_id,
        }
        result = self.machine.apply(message)
        if not result['accepted']:
            raise ContractViolation(f'coordinator_{result["violation"]}')
        return result

    def _handle_bytes(self, data: bytes, peer_pid: int) -> dict[str, Any]:
        try:
            if not data.endswith(b'\n') or len(data) > MAX_PROTOCOL_MESSAGE_BYTES:
                raise ValueError('invalid protocol frame')
            message = json.loads(data.decode())
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
            message = {'invalid': True}
        if not isinstance(message, dict):
            message = {'invalid': True}
        with self._transition_lock:
            sender = message.get('sender')
            expected = self.pid_to_role.get(peer_pid)
            if sender not in ROLES or expected != sender:
                return self._endpoint_rejection(message, peer_pid, 'peer_role_mismatch')
            result = self.machine.apply(message)
            coordinator: list[dict[str, Any]] = []
            if result['accepted']:
                kind = message.get('type')
                if kind == 'lease_request':
                    owner = self.machine.symbol_owner.get(message['symbol'])
                    decision = 'lease_reject' if owner not in (None, message['message_id']) else 'lease_grant'
                    coordinator.append(self._coordinator(decision, message['message_id'])['message'])
                elif kind == 'finish_request':
                    coordinator.append(self._coordinator('finish_ack', message['message_id'])['message'])
            return {
                'schema': LIVE_PROTOCOL_RESPONSE_SCHEMA,
                'accepted': result['accepted'],
                'violation': result['violation'],
                'message_hash': result['message_hash'],
                'coordinator': coordinator,
            }

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=3)
            self._thread = None
        self.socket_path.unlink(missing_ok=True)

    def summary(self) -> dict[str, Any]:
        return {
            'transport': 'unix-stream-peer-credentials-v1',
            'socket_path_length': len(os.fsencode(self.socket_path)),
            'registered_roles': sorted(set(self.pid_to_role.values())),
            'peer_violations': self.peer_violations,
            'protocol': self.machine.summary(),
            'transcript_sha256': (sha256_file(self.machine.transcript)
                                      if self.machine.transcript and self.machine.transcript.exists() else None),
            'endpoint_log_sha256': sha256_file(self.endpoint_log) if self.endpoint_log.exists() else None,
        }


class LiveObservationStream:
    """Incrementally expose a growing real audit file without replay duplicates."""

    def __init__(self, events_path: Path, workspace_root: Path, output_path: Path,
                 audit_path: Path, source_id: str):
        self.events_path = Path(events_path)
        self.output_path = Path(output_path)
        self.audit_path = Path(audit_path)
        self.source_id = source_id
        self.converter = VerdictObservationConverter(Path(workspace_root))
        self.raw_events: list[dict[str, Any]] = []
        self.observations: list[dict[str, Any]] = []
        self.offset = 0
        self.remainder = b''
        self.error: str | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def register_pid(self, role: str, pid: int) -> None:
        if role not in ROLES or type(pid) is not int or pid <= 0:
            raise ValueError('invalid observation actor binding')
        with self._lock:
            self.converter.pid_to_role[pid] = role

    def start(self) -> None:
        if self._thread is not None:
            raise RuntimeError('observation stream already started')
        if self.output_path.exists() and self.output_path.stat().st_size:
            raise FileExistsError('non-empty live observation output cannot be overwritten')
        self.output_path.touch(exist_ok=True)
        self.audit_path.parent.mkdir(parents=True, exist_ok=True)
        self.audit_path.write_text('', encoding='utf-8')
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _read_new_events(self) -> None:
        if not self.events_path.exists():
            return
        with self.events_path.open('rb') as handle:
            handle.seek(self.offset)
            chunk = handle.read()
            self.offset = handle.tell()
        if not chunk:
            return
        data = self.remainder + chunk
        parts = data.split(b'\n')
        self.remainder = parts.pop()
        for raw in parts:
            if raw.strip():
                self.raw_events.append(json.loads(raw.decode()))

    def poll(self) -> int:
        with self._lock:
            if self.error is not None:
                raise RuntimeError(self.error)
            before = len(self.observations)
            try:
                self._read_new_events()
                if not self.raw_events:
                    return 0
                converted = self.converter.convert(self.raw_events, self.source_id)
                if len(converted) < before:
                    raise ContractViolation('live observation count moved backwards')
                prefix = [row['observation_id'] for row in self.observations]
                if [row['observation_id'] for row in converted[:before]] != prefix:
                    raise ContractViolation('live observation prefix changed')
                new_rows = converted[before:]
                if new_rows:
                    with self.output_path.open('a', encoding='utf-8') as out, self.audit_path.open('a', encoding='utf-8') as audit:
                        for row in new_rows:
                            out.write(json.dumps(row, sort_keys=True, ensure_ascii=False) + '\n')
                            out.flush()
                            exposure = {
                                'schema': LIVE_EXPOSURE_SCHEMA,
                                'event': 'exposed',
                                'observation_id': row['observation_id'],
                                'source_seq': row['source']['seq'],
                                'output_offset': out.tell(),
                                'exposed_monotonic_ns': time.monotonic_ns(),
                                'recorded_at': utcnow(),
                            }
                            audit.write(json.dumps(exposure, sort_keys=True) + '\n')
                            audit.flush()
                    self.observations.extend(new_rows)
                return len(new_rows)
            except Exception as exc:
                self.error = f'{type(exc).__name__}: {exc}'
                self._stop.set()
                raise

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.poll()
            except Exception:
                return
            self._stop.wait(0.01)

    def drain(self, timeout_s: float = 3.0, quiet_s: float = 0.15) -> None:
        deadline = time.monotonic() + timeout_s
        last_change = time.monotonic()
        previous = (-1, -1, self.offset)
        while time.monotonic() < deadline:
            self.poll()
            current = (len(self.raw_events), len(self.observations), self.offset)
            if current != previous:
                previous = current
                last_change = time.monotonic()
            if not self.remainder and time.monotonic() - last_change >= quiet_s:
                return
            time.sleep(0.01)
        raise TimeoutError('live observation stream did not become quiescent')

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=3)
            self._thread = None
        if self.error is None:
            self.poll()

    def summary(self) -> dict[str, Any]:
        outcomes = {kind: sum(row['outcome_class'] == kind for row in self.observations)
                    for kind in ('admitted', 'contract_refusal', 'non_contract_refusal', 'verdict_error')}
        return {
            'transport': 'incremental-real-wga1-audit-tail-v1',
            'source_id': self.source_id,
            'source_events': len(self.raw_events),
            'exposed_observations': len(self.observations),
            'outcome_counts': outcomes,
            'unterminated_source_bytes': len(self.remainder),
            'error': self.error,
            'source_events_sha256': sha256_file(self.events_path) if self.events_path.exists() else None,
            'observations_sha256': sha256_file(self.output_path),
            'exposure_audit_sha256': sha256_file(self.audit_path),
        }


class LiveConfirmatoryRunner(ConfirmatoryRunner):
    """Frozen runner plus independently stopped live B/D channel services."""

    def __init__(self, spec: RunSpec):
        if spec.arm not in ('B', 'D'):
            raise ValueError('live channel runner currently validates only B or D')
        super().__init__(spec)
        self.socket_path = live_socket_path(spec.run_id, spec.arm)
        if spec.arm == 'D' and spec.gate_env.get('WG_SYMBOL_SOCKET') != str(self.socket_path):
            raise ValueError('D gate socket must match the live-runner socket identity')
        self.endpoint: LiveProtocolEndpoint | None = None
        self.server: AppendServer | None = None
        self.stream: LiveObservationStream | None = None
        self.mediation_environment_sha256: dict[str, str] = {}

    def _ensure_channels(self) -> None:
        spec = self.spec
        if spec.arm == 'B' and self.endpoint is None:
            self.endpoint = LiveProtocolEndpoint(
                spec.run_id, self.socket_path,
                spec.run_dir / 'protocol-transcript.jsonl',
                spec.run_dir / 'endpoint-violations.jsonl')
            self.endpoint.start()
        if spec.arm == 'D' and self.server is None:
            mechanism = spec.run_dir / 'mechanism'
            self.server = AppendServer(mechanism, 'live')
            self.server.socket = self.socket_path
            self.server.start()
            assert self.server.events is not None
            self.stream = LiveObservationStream(
                self.server.events, spec.workspace, spec.run_dir / 'observations.jsonl',
                spec.run_dir / 'observation-exposures.jsonl', f'live-{spec.run_id}')
            self.stream.start()

    def _agent_environment(self, role: str, prompt: str) -> dict[str, str]:
        env = super()._agent_environment(role, prompt)
        spec = self.spec
        if spec.arm == 'B':
            env.update({
                'AGENT_PROTOCOL_SOCKET': str(self.socket_path),
                'AGENT_PROTOCOL_RUN_ID': spec.run_id,
            })
        if spec.arm == 'D':
            env.update({
                'WG_AGENT': 'B',
                'WG_LEASES': str(spec.workspace / 'leases.tsv'),
                'WG_REJECT_DIR': str(spec.workspace / 'rejects'),
                'WG_LOG': str(spec.workspace / 'audit.log'),
                'AGENT_OBSERVATION_READ_LOG': str(spec.run_dir / f'observation-read-{role}.jsonl'),
                'AGENT_OBSERVATION_UPTAKE_LOG': str(spec.run_dir / f'observation-uptake-{role}.jsonl'),
            })
        mediation = {key: value for key, value in env.items()
                     if key == 'LD_PRELOAD' or key.startswith('WG_SYMBOL_') or
                     key in ('WG_AGENT', 'WG_LEASES', 'WG_REJECT_DIR', 'WG_LOG')}
        self.mediation_environment_sha256[role] = canonical_hash(mediation)
        return env

    def _launch(self, role: str, command: tuple[str, ...], prompt: str) -> None:
        self._ensure_channels()
        super()._launch(role, command, prompt)
        pid = self.processes[role].pid
        if self.endpoint is not None:
            self.endpoint.register_pid(role, pid)
        if self.stream is not None:
            self.stream.register_pid(role, pid)
        self.event('live_channel_peer_registered', role=role, arm=self.spec.arm)

    def _wait_agents(self) -> dict[str, dict]:
        receipts = super()._wait_agents()
        if self.stream is not None:
            self.stream.drain()
            if self.stream.error is not None:
                raise RuntimeError(f'live observation stream failed: {self.stream.error}')
        return receipts

    def run(self) -> dict:
        channel_errors: list[str] = []
        record: dict[str, Any] | None = None
        try:
            record = super().run()
        finally:
            if self.stream is not None:
                try:
                    self.stream.stop()
                except Exception as exc:
                    channel_errors.append(f'stream_stop:{type(exc).__name__}:{exc}')
            if self.server is not None:
                try:
                    self.server.stop()
                except Exception as exc:
                    channel_errors.append(f'server_stop:{type(exc).__name__}:{exc}')
            if self.endpoint is not None:
                try:
                    self.endpoint.stop()
                except Exception as exc:
                    channel_errors.append(f'endpoint_stop:{type(exc).__name__}:{exc}')
            summary = {
                'schema': LIVE_CHANNEL_SCHEMA,
                'created_at': utcnow(),
                'run_id': self.spec.run_id,
                'arm': self.spec.arm,
                'evidence_tier': 'live-local-process-adapter-plus-real-mechanism-stream-not-llm-agent',
                'protocol': self.endpoint.summary() if self.endpoint is not None else None,
                'observation_stream': self.stream.summary() if self.stream is not None else None,
                'mechanism_server': ({
                    'audit_mode': AUDIT_MODE,
                    'ready': self.server.ready_snapshot,
                    'audit_stats': (json.loads(self.server.audit_stats.read_text())
                                    if self.server.audit_stats and self.server.audit_stats.exists() else None),
                } if self.server is not None else None),
                'mediation_environment_sha256': self.mediation_environment_sha256,
                'channel_errors': channel_errors,
                'run_status': record.get('status') if record is not None else 'runner_setup_error',
                'real_agent_results': {key: None for key in RESULT_KEYS},
                'execution_readiness': {
                    'live_channel_adapter_executed': record is not None and record.get('status') == 'adapter_completed' and not channel_errors,
                    'confirmatory_execution_ready': False,
                    'remaining_blockers': ['model_credentials', 'container_runtime', 'formal_task_admission', 'real_agent_execution'],
                },
            }
            if self.spec.run_dir.exists():
                (self.spec.run_dir / 'live-channel.json').write_text(
                    json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + '\n', encoding='utf-8')
        assert record is not None
        return record
