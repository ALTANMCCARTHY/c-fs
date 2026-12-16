"""Matched live C/D mechanism runner with an optional observation stream.

C and D use the same frozen gate library, WGA1 server implementation and shared
WG_SYMBOL_* environment.  D alone exposes the incremental observation channel.
Only deterministic local-process fixtures are supported by the validation; no
LLM outcome, CIR, Delta, Pi or Pi_obs is inferred.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import stat
from typing import Any

from pipeline.agent_channel_live import LiveObservationStream
from pipeline.confirmatory_runner import (
    ConfirmatoryRunner,
    RESULT_KEYS,
    RunSpec,
    canonical_hash,
    utcnow,
)
from pipeline.verdict_audit_append import AppendServer, AUDIT_MODE

CD_CHANNEL_SCHEMA = 'agent-matched-cd-channel-v1'
MEDIATION_KEYS = ('WG_AGENT', 'WG_LEASES', 'WG_REJECT_DIR', 'WG_LOG')


class MatchedCDRunner(ConfirmatoryRunner):
    """Run C or D with an independently stopped real WGA1 mechanism server."""

    def __init__(self, spec: RunSpec, socket_path: Path):
        if spec.arm not in ('C', 'D'):
            raise ValueError('matched live runner validates only C or D')
        super().__init__(spec)
        self.socket_path = Path(socket_path)
        if spec.gate_env.get('WG_SYMBOL_SOCKET') != str(self.socket_path):
            raise ValueError('C/D gate socket must match the paired runner identity')
        self.server: AppendServer | None = None
        self.stream: LiveObservationStream | None = None
        self.mediation_environment_sha256: dict[str, str] = {}
        # Kept in memory for whitelist-only environment diffing; never persisted.
        self.agent_environments: dict[str, dict[str, str]] = {}

    def _ensure_channels(self) -> None:
        if self.server is not None:
            return
        spec = self.spec
        self.server = AppendServer(spec.run_dir / 'mechanism', 'matched')
        self.server.socket = self.socket_path
        self.server.start()
        if spec.arm == 'D':
            assert self.server.events is not None
            self.stream = LiveObservationStream(
                self.server.events, spec.workspace,
                spec.run_dir / 'observations.jsonl',
                spec.run_dir / 'observation-exposures.jsonl',
                f'matched-{spec.run_id}')
            self.stream.start()

    def _agent_environment(self, role: str, prompt: str) -> dict[str, str]:
        env = super()._agent_environment(role, prompt)
        spec = self.spec
        env.update({
            'WG_AGENT': 'B',
            'WG_LEASES': str(spec.workspace / 'leases.tsv'),
            'WG_REJECT_DIR': str(spec.workspace / 'rejects'),
            'WG_LOG': str(spec.workspace / 'audit.log'),
        })
        if spec.arm == 'D':
            env.update({
                'AGENT_OBSERVATION_READ_LOG': str(spec.run_dir / f'observation-read-{role}.jsonl'),
                'AGENT_OBSERVATION_UPTAKE_LOG': str(spec.run_dir / f'observation-uptake-{role}.jsonl'),
            })
        mediation = {
            key: value for key, value in env.items()
            if key == 'LD_PRELOAD' or key.startswith('WG_SYMBOL_') or key in MEDIATION_KEYS
        }
        self.mediation_environment_sha256[role] = canonical_hash(mediation)
        self.agent_environments[role] = env
        return env

    def _launch(self, role: str, command: tuple[str, ...], prompt: str) -> None:
        self._ensure_channels()
        super()._launch(role, command, prompt)
        if self.stream is not None:
            self.stream.register_pid(role, self.processes[role].pid)
        self.event('matched_cd_peer_registered', role=role, arm=self.spec.arm)

    def _wait_agents(self) -> dict[str, dict]:
        receipts = super()._wait_agents()
        if self.stream is not None:
            self.stream.drain()
            if self.stream.error is not None:
                raise RuntimeError(f'matched observation stream failed: {self.stream.error}')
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
            socket_left = self.socket_path.exists() or self.socket_path.is_symlink()
            socket_kind = None
            if socket_left:
                socket_kind = 'socket' if stat.S_ISSOCK(self.socket_path.lstat().st_mode) else 'non_socket'
            summary = {
                'schema': CD_CHANNEL_SCHEMA,
                'created_at': utcnow(),
                'run_id': self.spec.run_id,
                'repeat_block': self.spec.repeat_block,
                'arm': self.spec.arm,
                'evidence_tier': 'matched-live-local-process-adapter-plus-real-WGA1-mechanism; no LLM agents',
                'observation_stream': self.stream.summary() if self.stream is not None else None,
                'mechanism_server': ({
                    'audit_mode': AUDIT_MODE,
                    'ready': self.server.ready_snapshot,
                    'audit_stats': (
                        json.loads(self.server.audit_stats.read_text())
                        if self.server.audit_stats and self.server.audit_stats.exists() else None),
                } if self.server is not None else None),
                'mediation_environment_sha256': self.mediation_environment_sha256,
                'channel_errors': channel_errors,
                'socket_left_after_stop': socket_left,
                'socket_kind_after_stop': socket_kind,
                'run_status': record.get('status') if record is not None else 'runner_setup_error',
                'real_agent_results': {key: None for key in RESULT_KEYS},
                'execution_readiness': {
                    'matched_cd_adapter_executed': (
                        record is not None and record.get('status') == 'adapter_completed'
                        and not channel_errors),
                    'confirmatory_execution_ready': False,
                    'remaining_blockers': [
                        'model_credentials', 'container_runtime',
                        'formal_task_admission', 'real_agent_execution'],
                },
            }
            if self.spec.run_dir.exists():
                (self.spec.run_dir / 'cd-channel.json').write_text(
                    json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + '\n',
                    encoding='utf-8')
        assert record is not None
        return record
