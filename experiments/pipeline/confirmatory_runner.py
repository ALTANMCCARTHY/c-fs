"""Independent four-arm runner with concurrent agents and blind common gating.

The default mode is adapter-validation. Fake CLI processes can validate scheduling,
information channels and failure classification, but their outcomes are never CIR.
A real-agent run additionally requires an explicit readiness attestation; this is
necessary, not by itself sufficient, for confirmatory execution.
"""
from __future__ import annotations

import argparse
import dataclasses
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import traceback
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ARMS = {'A', 'B', 'C', 'D'}
RESULT_KEYS = ('CIR', 'Delta', 'Pi', 'Pi_obs')
SECRET_FLAGS = ('--api-key', '--api_key', '--token', '--password', '--cookie', '--secret')
MEDIATION_PREFIXES = ('WG_SYMBOL_', 'CFS_', 'COORDINATION_')


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | Path) -> str:
    return sha256_bytes(Path(path).read_bytes())


def canonical_hash(value: Any) -> str:
    return sha256_bytes(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode())


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json_safe(value: Any) -> Any:
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_json_safe(item) for item in value]
    return value


def _check_command(command: tuple[str, ...]) -> None:
    if not command:
        raise ValueError('agent and gate commands must be non-empty argument lists')
    lowered = [arg.lower() for arg in command]
    for arg in lowered:
        if any(flag in arg for flag in SECRET_FLAGS):
            raise ValueError('secret-bearing command arguments are forbidden; use inherited credentials without logging values')


@dataclass
class RunSpec:
    run_id: str
    workspace: Path
    run_dir: Path
    arm: str
    agent_a_command: tuple[str, ...]
    agent_b_command: tuple[str, ...]
    gate_command: tuple[str, ...]
    agent_a_prompt: str = 'Implement task intent A.'
    agent_b_prompt: str = 'Implement task intent B.'
    task_id: str = 'adapter-task'
    model_pair: str = 'fake-adapter/fake-adapter'
    repeat_block: int = 0
    base_revision: str = 'adapter-base'
    random_seed: int = 20261207
    execution_mode: str = 'adapter-validation'
    real_agent_ready: bool = False
    gate_library: Path | None = None
    gate_env: dict[str, str] = field(default_factory=dict)
    protocol_document: Path | None = None
    ready_timeout_s: float = 5.0
    run_timeout_s: float = 20.0
    gate_timeout_s: float = 10.0

    def __post_init__(self) -> None:
        self.workspace = Path(self.workspace).resolve()
        self.run_dir = Path(self.run_dir).resolve()
        self.agent_a_command = tuple(self.agent_a_command)
        self.agent_b_command = tuple(self.agent_b_command)
        self.gate_command = tuple(self.gate_command)
        if self.arm not in ARMS:
            raise ValueError(f'unknown arm {self.arm!r}')
        if self.execution_mode not in ('adapter-validation', 'real-agent'):
            raise ValueError('execution_mode must be adapter-validation or real-agent')
        if self.random_seed != 20261207:
            raise ValueError('confirmatory configuration fixes seed=20261207')
        for command in (self.agent_a_command, self.agent_b_command, self.gate_command):
            _check_command(command)
        if self.gate_library is not None:
            self.gate_library = Path(self.gate_library).resolve()
        if self.protocol_document is not None:
            self.protocol_document = Path(self.protocol_document).resolve()
        if self.arm in ('A', 'B') and (self.gate_library is not None or self.gate_env):
            raise ValueError('A/B forbid gate libraries and gate environments; B must remain protocol-only')
        if self.arm != 'B' and self.protocol_document is not None:
            raise ValueError('only B may carry a protocol document')
        for key in self.gate_env:
            if not key.startswith(('WG_SYMBOL_', 'CFS_')) or key.startswith('CFS_AGENT_OBSERVATION'):
                raise ValueError(f'invalid or observation-leaking shared gate environment key: {key}')
        if self.arm in ('C', 'D'):
            if not self.gate_library or not self.gate_library.is_file():
                raise ValueError('C/D require an existing explicit gate library')
            if self.gate_env.get('WG_SYMBOL_GATE') != '1':
                raise ValueError('C/D require WG_SYMBOL_GATE=1 in the shared gate environment')
        if self.arm == 'B' and (not self.protocol_document or not self.protocol_document.is_file()):
            raise ValueError('protocol-only B requires a real protocol document')
        if self.execution_mode == 'real-agent':
            if not self.real_agent_ready:
                raise ValueError('real-agent mode requires explicit readiness after all blocking gates pass')
            if not all((self.task_id, self.model_pair, self.base_revision)):
                raise ValueError('real-agent mode requires task, model-pair and base-revision identities')

    @classmethod
    def from_dict(cls, value: dict) -> 'RunSpec':
        return cls(**value)

    def audit_dict(self) -> dict:
        value = dataclasses.asdict(self)
        value = _json_safe(value)
        value['agent_a_command_sha256'] = canonical_hash(self.agent_a_command)
        value['agent_b_command_sha256'] = canonical_hash(self.agent_b_command)
        value['gate_command_sha256'] = canonical_hash(self.gate_command)
        value['agent_a_prompt_sha256'] = sha256_bytes(self.agent_a_prompt.encode())
        value['agent_b_prompt_sha256'] = sha256_bytes(self.agent_b_prompt.encode())
        return value

    def shared_gate_environment(self) -> dict[str, str]:
        if self.arm not in ('C', 'D'):
            return {}
        return dict(sorted(self.gate_env.items()))

    def gate_environment_sha256(self) -> str:
        return canonical_hash(self.shared_gate_environment())

    def gate_library_sha256(self) -> str | None:
        return sha256_file(self.gate_library) if self.gate_library else None


class InfrastructureError(RuntimeError):
    pass


class ConfirmatoryRunner:
    def __init__(self, spec: RunSpec):
        self.spec = spec
        self.events_path = spec.run_dir / 'events.jsonl'
        self.processes: dict[str, subprocess.Popen] = {}
        self.stream_handles: list[Any] = []

    def event(self, kind: str, **fields: Any) -> None:
        row = {'ts': utcnow(), 'monotonic_ns': time.monotonic_ns(), 'event': kind, **fields}
        with self.events_path.open('a', encoding='utf-8') as fh:
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + '\n')
            fh.flush()

    @staticmethod
    def _scrubbed_environment() -> dict[str, str]:
        env = os.environ.copy()
        env.pop('LD_PRELOAD', None)
        env.pop('EXPERIMENT_ARM', None)
        for key in list(env):
            if key.startswith(MEDIATION_PREFIXES) or key.startswith('AGENT_'):
                env.pop(key, None)
        return env

    def _agent_environment(self, role: str, prompt: str) -> dict[str, str]:
        spec = self.spec
        env = self._scrubbed_environment()
        if spec.arm == 'B':
            env['COORDINATION_PROTOCOL'] = 'seamlock-style-v1'
            env['COORDINATION_DOCUMENT'] = str(spec.protocol_document)
        if spec.arm in ('C', 'D'):
            env['LD_PRELOAD'] = str(spec.gate_library)
            env.update(spec.shared_gate_environment())
        if spec.arm == 'D':
            env['CFS_AGENT_OBSERVATION'] = 'structured-v1'
            env['CFS_AGENT_OBSERVATION_FILE'] = str(spec.run_dir / 'observations.jsonl')
        env.update({
            'AGENT_ROLE': role,
            'AGENT_PROMPT': prompt,
            'AGENT_WORKSPACE': str(spec.workspace),
            'AGENT_READY_FILE': str(spec.run_dir / f'ready-{role}.json'),
            'AGENT_START_GATE': str(spec.run_dir / 'start-gate.json'),
            'AGENT_RECEIPT': str(spec.run_dir / f'receipt-{role}.json'),
            'TASK_ID': spec.task_id,
            'BASE_REVISION': spec.base_revision,
            'RANDOM_SEED': str(spec.random_seed),
        })
        return env

    def _common_gate_environment(self, output: Path) -> dict[str, str]:
        env = self._scrubbed_environment()
        env.update({
            'TASK_ID': self.spec.task_id,
            'BASE_REVISION': self.spec.base_revision,
            'TASK_WORKSPACE': str(self.spec.workspace),
            'COMMON_GATE_OUTPUT': str(output),
            'RANDOM_SEED': str(self.spec.random_seed),
        })
        return env

    @staticmethod
    def _kill_process_group(process: subprocess.Popen) -> None:
        if process.poll() is not None:
            return
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass

    def _launch(self, role: str, command: tuple[str, ...], prompt: str) -> None:
        stdout_path = self.spec.run_dir / f'agent-{role}.stdout'
        stderr_path = self.spec.run_dir / f'agent-{role}.stderr'
        stdout = stdout_path.open('w', encoding='utf-8')
        stderr = stderr_path.open('w', encoding='utf-8')
        self.stream_handles.extend((stdout, stderr))
        env = self._agent_environment(role, prompt)
        try:
            process = subprocess.Popen(
                command, cwd=self.spec.workspace, env=env,
                stdout=stdout, stderr=stderr, text=True, start_new_session=True)
        except Exception as exc:
            raise InfrastructureError(f'agent_{role}_launch_failed: {type(exc).__name__}: {exc}') from exc
        self.processes[role] = process
        self.event('process_launched', role=role, pid=process.pid,
                   ld_preload_present='LD_PRELOAD' in env,
                   protocol_visible='COORDINATION_DOCUMENT' in env,
                   structured_observation_visible='CFS_AGENT_OBSERVATION_FILE' in env)

    def _wait_until_ready(self) -> None:
        deadline = time.monotonic() + self.spec.ready_timeout_s
        pending = {'A', 'B'}
        while pending and time.monotonic() < deadline:
            for role in tuple(pending):
                path = self.spec.run_dir / f'ready-{role}.json'
                if path.is_file():
                    try:
                        ready = json.loads(path.read_text(encoding='utf-8'))
                    except Exception as exc:
                        raise InfrastructureError(f'agent_{role}_invalid_ready_receipt: {exc}') from exc
                    if ready.get('schema') != 'agent-ready-v1':
                        raise InfrastructureError(f'agent_{role}_invalid_ready_schema')
                    pending.remove(role)
                    self.event('process_ready', role=role, ready=ready)
                process = self.processes[role]
                if process.poll() is not None and role in pending:
                    raise InfrastructureError(f'agent_{role}_exited_before_ready_rc_{process.returncode}')
            if pending:
                time.sleep(0.005)
        if pending:
            raise InfrastructureError(f'ready_timeout:{",".join(sorted(pending))}')

    def _wait_agents(self) -> dict[str, dict]:
        deadline = time.monotonic() + self.spec.run_timeout_s
        pending = {'A', 'B'}
        while pending and time.monotonic() < deadline:
            for role in tuple(pending):
                process = self.processes[role]
                if process.poll() is not None:
                    pending.remove(role)
                    self.event('process_exited', role=role, returncode=process.returncode)
            if pending:
                time.sleep(0.01)
        if pending:
            raise InfrastructureError(f'agent_run_timeout:{",".join(sorted(pending))}')
        receipts = {}
        for role in ('A', 'B'):
            process = self.processes[role]
            path = self.spec.run_dir / f'receipt-{role}.json'
            try:
                receipt = json.loads(path.read_text(encoding='utf-8'))
            except Exception as exc:
                raise InfrastructureError(f'agent_{role}_missing_or_invalid_receipt: {exc}') from exc
            if receipt.get('schema') != 'agent-episode-receipt-v1':
                raise InfrastructureError(f'agent_{role}_invalid_receipt_schema')
            if process.returncode != 0:
                raise InfrastructureError(f'agent_{role}_nonzero_rc_{process.returncode}')
            if receipt.get('episode_status') not in ('completed', 'budget_exhausted'):
                raise InfrastructureError(f'agent_{role}_episode_not_completed:{receipt.get("episode_status")}')
            receipts[role] = receipt
        return receipts

    def _run_common_gate(self) -> tuple[dict, list[str]]:
        spec = self.spec
        output = spec.run_dir / 'common-gate.json'
        env = self._common_gate_environment(output)
        stdout = (spec.run_dir / 'common-gate.stdout').open('w', encoding='utf-8')
        stderr = (spec.run_dir / 'common-gate.stderr').open('w', encoding='utf-8')
        self.stream_handles.extend((stdout, stderr))
        try:
            process = subprocess.Popen(
                spec.gate_command, cwd=spec.workspace, env=env,
                stdout=stdout, stderr=stderr, text=True, start_new_session=True)
        except Exception as exc:
            raise InfrastructureError(f'common_gate_launch_failed: {type(exc).__name__}: {exc}') from exc
        self.event('common_gate_launched', pid=process.pid)
        try:
            process.wait(timeout=spec.gate_timeout_s)
        except subprocess.TimeoutExpired as exc:
            self._kill_process_group(process)
            raise InfrastructureError('common_gate_timeout') from exc
        self.event('common_gate_exited', returncode=process.returncode)
        if process.returncode != 0:
            raise InfrastructureError(f'common_gate_nonzero_rc_{process.returncode}')
        try:
            result = json.loads(output.read_text(encoding='utf-8'))
        except Exception as exc:
            raise InfrastructureError(f'common_gate_missing_or_invalid_json: {exc}') from exc
        if result.get('schema') != 'common-gate-result-v1' or result.get('status') != 'evaluated':
            raise InfrastructureError('common_gate_invalid_schema_or_status')
        for key in ('compile_pass', 'tests_pass', 'contract_pass'):
            if type(result.get(key)) is not bool:
                raise InfrastructureError(f'common_gate_invalid_boolean:{key}')
        return result, sorted(env)

    def run(self) -> dict:
        spec = self.spec
        if not spec.workspace.is_dir():
            raise ValueError('workspace must be an existing directory')
        if spec.run_dir == spec.workspace or spec.workspace in spec.run_dir.parents:
            raise ValueError('run_dir must be outside the shared task workspace')
        if spec.run_dir.exists() and any(spec.run_dir.iterdir()):
            raise FileExistsError('non-empty run_dir would overwrite a completed or interrupted cell')
        spec.run_dir.mkdir(parents=True, exist_ok=True)
        (spec.run_dir / 'config.json').write_text(
            json.dumps(spec.audit_dict(), ensure_ascii=False, indent=2, sort_keys=True) + '\n', encoding='utf-8')
        if spec.arm == 'D':
            (spec.run_dir / 'observations.jsonl').touch()
        record: dict[str, Any] = {
            'schema': 'confirmatory-run-v1',
            'run_id': spec.run_id,
            'arm': spec.arm,
            'evidence': spec.execution_mode,
            'task_id': spec.task_id,
            'model_pair': spec.model_pair,
            'repeat_block': spec.repeat_block,
            'base_revision': spec.base_revision,
            'random_seed': spec.random_seed,
            'runner_sha256': sha256_file(Path(__file__).resolve()),
            'config_sha256': canonical_hash(spec.audit_dict()),
            'gate_environment_sha256': spec.gate_environment_sha256(),
            'gate_library_sha256': spec.gate_library_sha256(),
            'started_at': utcnow(),
            'status': 'infrastructure_error',
            'cir': None,
            'real_agent_results': {key: None for key in RESULT_KEYS},
            'adapter_gate_accept': None,
        }
        self.event('run_started', arm=spec.arm, evidence=spec.execution_mode)
        try:
            prompt_a = spec.agent_a_prompt
            prompt_b = spec.agent_b_prompt
            if spec.arm == 'B':
                instruction = f'\nFollow the coordination protocol in {spec.protocol_document}.'
                prompt_a += instruction
                prompt_b += instruction
            self._launch('A', spec.agent_a_command, prompt_a)
            self._launch('B', spec.agent_b_command, prompt_b)
            self._wait_until_ready()
            release = {'schema': 'concurrent-start-gate-v1', 'released_at': utcnow(),
                       'monotonic_ns': time.monotonic_ns(), 'run_id': spec.run_id}
            (spec.run_dir / 'start-gate.json').write_text(json.dumps(release) + '\n', encoding='utf-8')
            self.event('start_barrier_released', release=release)
            record['agents'] = self._wait_agents()
            gate, gate_env_names = self._run_common_gate()
            accept = all(gate[key] for key in ('compile_pass', 'tests_pass', 'contract_pass'))
            record['common_gate'] = gate
            record['common_gate_environment_names'] = gate_env_names
            if spec.execution_mode == 'adapter-validation':
                record['status'] = 'adapter_completed'
                record['adapter_gate_accept'] = accept
            else:
                record['status'] = 'completed'
                record['cir'] = int(accept)
                record['real_agent_results']['CIR'] = record['cir']
            self.event('run_completed', status=record['status'], gate_accept=accept)
        except Exception as exc:
            record['status'] = 'infrastructure_error'
            record['cir'] = None
            record['real_agent_results'] = {key: None for key in RESULT_KEYS}
            record['failure_class'] = str(exc)
            record['failure_type'] = type(exc).__name__
            (spec.run_dir / 'errors.log').write_text(traceback.format_exc(), encoding='utf-8')
            self.event('infrastructure_error', failure_class=str(exc), failure_type=type(exc).__name__)
        finally:
            for process in self.processes.values():
                self._kill_process_group(process)
            for handle in self.stream_handles:
                try:
                    handle.close()
                except Exception:
                    pass
            record['finished_at'] = utcnow()
            tmp = spec.run_dir / 'run.json.tmp'
            tmp.write_text(json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True) + '\n', encoding='utf-8')
            tmp.replace(spec.run_dir / 'run.json')
        return record


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--config', type=Path, required=True)
    args = ap.parse_args()
    config_path = args.config.resolve()
    spec = RunSpec.from_dict(json.loads(config_path.read_text(encoding='utf-8')))
    record = ConfirmatoryRunner(spec).run()
    print(json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True))
    if record['status'] == 'infrastructure_error':
        raise SystemExit(2)


if __name__ == '__main__':
    main()
