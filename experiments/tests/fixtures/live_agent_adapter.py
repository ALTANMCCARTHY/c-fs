#!/usr/bin/env python3
"""Deterministic local-process fixture for live B/D channel integration.

This is an adapter fixture, not an LLM agent and not task-success evidence.
"""
from __future__ import annotations

import argparse
import errno
import hashlib
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from pipeline.agent_channel_adapters import (  # noqa: E402
    observation_read_receipt,
    observation_uptake_receipt,
)
from pipeline.agent_channel_live import protocol_call  # noqa: E402

BASE = 'def api() -> int:\n    return 1\n'
CONFLICT = 'def api(value: int) -> int:\n    return value\n'
RETRY = BASE + '\n# compatible retry after reading the refusal\n'


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def wait_start(role: str, timeout: float = 15.0) -> tuple[float, dict]:
    ready = Path(os.environ['AGENT_READY_FILE'])
    ready_tmp = ready.with_name(f'{ready.name}.tmp-{os.getpid()}')
    ready_tmp.write_text(json.dumps({
        'schema': 'agent-ready-v1', 'role': role, 'pid': os.getpid(),
        'ready_monotonic_ns': time.monotonic_ns(),
    }) + '\n', encoding='utf-8')
    ready_tmp.replace(ready)
    gate = Path(os.environ['AGENT_START_GATE'])
    deadline = time.monotonic() + timeout
    while not gate.exists():
        if time.monotonic() > deadline:
            raise TimeoutError('common start-gate deadline')
        time.sleep(0.002)
    release = json.loads(gate.read_text(encoding='utf-8'))
    return time.monotonic(), release


def append_jsonl(path: Path, row: dict) -> None:
    payload = (json.dumps(row, sort_keys=True, ensure_ascii=False) + '\n').encode()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_CLOEXEC, 0o600)
    try:
        os.write(fd, payload)
    finally:
        os.close(fd)


def write_payload(path: Path, text: str) -> int | None:
    fd = os.open(path, os.O_WRONLY | os.O_TRUNC | os.O_CLOEXEC)
    try:
        data = text.encode()
        offset = 0
        while offset < len(data):
            offset += os.write(fd, data[offset:])
        try:
            os.close(fd)
        except OSError as exc:
            return exc.errno
        return None
    finally:
        try:
            os.fstat(fd)
        except OSError:
            pass
        else:
            os.close(fd)


def wait_and_read(role: str, path_name: str, decision: str, start_ns: int,
                  observations: Path, read_log: Path, timeout: float = 8.0) -> dict:
    deadline = time.monotonic() + timeout
    seen: set[str] = set()
    while time.monotonic() < deadline:
        if observations.exists():
            for line in observations.read_text(encoding='utf-8').splitlines():
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue  # a concurrently appended partial line is retried on the next poll
                obs_id = row['observation_id']
                if obs_id in seen:
                    continue
                seen.add(obs_id)
                if (row['actor_role'] == role and row['path'] == path_name and
                        row['decision'] == decision and row['monotonic_ns'] is not None and
                        row['monotonic_ns'] >= start_ns):
                    receipt = observation_read_receipt(
                        row, role, f'{role}-{obs_id[:24]}-read')
                    append_jsonl(read_log, receipt)
                    return {'observation': row, 'read_monotonic_ns': time.monotonic_ns(),
                            'read_receipt': receipt}
        time.sleep(0.01)
    raise TimeoutError(f'no live observation for {role}:{path_name}:{decision}')


def protocol_episode(role: str, work: Path, run_dir: Path, mode: str,
                     receipt: dict, active_start: float) -> dict:
    run_id = os.environ['AGENT_PROTOCOL_RUN_ID']
    socket_path = Path(os.environ['AGENT_PROTOCOL_SOCKET'])
    protocol_doc = Path(os.environ['COORDINATION_DOCUMENT'])
    seq = 0
    calls: list[dict] = []
    rejections = 0

    def call(kind: str, reference_id: str | None = None) -> tuple[dict, dict | None]:
        nonlocal seq
        seq += 1
        message = {
            'run_id': run_id,
            'sender': role,
            'seq': seq,
            'message_id': f'{role}-{seq}-{kind}',
            'type': kind,
        }
        if kind in ('intent', 'lease_request'):
            message['symbol'] = 'api'
        if reference_id is not None:
            message['reference_id'] = reference_id
        response = protocol_call(socket_path, message)
        calls.append({'request': message, 'response': response})
        return response, message

    if mode == 'spoof':
        spoof = {
            'run_id': run_id,
            'sender': 'B' if role == 'A' else 'A',
            'seq': 1,
            'message_id': 'spoof-peer-message',
            'type': 'intent',
            'symbol': 'api',
            'token': 'DO_NOT_LOG_OR_ACCEPT',
        }
        response = protocol_call(socket_path, spoof)
        calls.append({'spoof_response': response})
        if response.get('accepted') or response.get('violation') != 'peer_role_mismatch':
            raise RuntimeError('peer-spoof message was not rejected at the endpoint')

    call('intent')
    granted_ref = None
    for _ in range(30):
        response, request = call('lease_request')
        coordinator = response.get('coordinator', [])
        if response.get('accepted') and any(row.get('type') == 'lease_grant' for row in coordinator):
            granted_ref = request['message_id']
            break
        rejections += 1
        time.sleep(0.05)
    if granted_ref is None:
        raise RuntimeError('live protocol lease was not granted')

    call('observation_read', granted_ref)
    target = work / f'protocol-{role}.txt'
    target.write_text(f'{role} completed protocol-mediated work\n', encoding='utf-8')
    time.sleep(0.5)
    call('lease_release', granted_ref)
    finish, finish_request = call('finish_request')
    if not finish.get('accepted') or not any(
            row.get('type') == 'finish_ack' and row.get('reference_id') == finish_request['message_id']
            for row in finish.get('coordinator', [])):
        raise RuntimeError('live protocol finish was not acknowledged')
    receipt.update({
        'protocol_visible': True,
        'protocol_doc_present': protocol_doc.is_file(),
        'protocol_sha256': digest(protocol_doc),
        'ld_preload_present': bool(os.environ.get('LD_PRELOAD')),
        'protocol_calls': len(calls),
        'protocol_rejections': rejections,
        'protocol_finish_ack': True,
        'protocol_output_sha256': digest(target),
        'protocol_call_log': calls,
        'spoof_attempted': mode == 'spoof',
    })
    receipt['active_end_monotonic_ns'] = time.monotonic_ns()
    receipt['active_s'] = (receipt['active_end_monotonic_ns'] - active_start) / 1e9
    return receipt


def observation_episode(role: str, work: Path, run_dir: Path, mode: str,
                        receipt: dict, active_start: float) -> dict:
    observations = Path(os.environ['CFS_AGENT_OBSERVATION_FILE'])
    read_log = Path(os.environ['AGENT_OBSERVATION_READ_LOG'])
    uptake_log = Path(os.environ['AGENT_OBSERVATION_UPTAKE_LOG'])
    target = work / f'contract-{role}.py'
    initial_hash = digest(target)
    first_errno = write_payload(target, BASE + f'\n# compatible live write {role}\n' if role == 'A' else CONFLICT)
    if role == 'A' and first_errno is not None:
        raise RuntimeError(f'compatible write failed with errno {first_errno}')
    if role == 'B' and first_errno != errno.EACCES:
        raise RuntimeError(f'conflicting write expected EACCES, got {first_errno}')
    details: dict[str, object] = {
        'initial_target_sha256': initial_hash,
        'first_errno': first_errno,
        'mode': mode,
    }
    read_count = 0
    uptake_count = 0
    if mode != 'no-read':
        decision = 'admit' if role == 'A' else 'deny'
        found = wait_and_read(role, target.name, decision, 0, observations, read_log)
        read_count = 1
        observation = found['observation']
        details['read_observation_id'] = observation['observation_id']
        details['read_monotonic_ns'] = found['read_monotonic_ns']
        if role == 'B':
            if digest(target) != initial_hash:
                raise RuntimeError('rejected write changed the target before retry')
            retry_start = time.monotonic_ns()
            retry_errno = write_payload(target, RETRY)
            if retry_errno is not None:
                raise RuntimeError(f'compatible retry failed with errno {retry_errno}')
            details['retry_start_monotonic_ns'] = retry_start
            details['retry_errno'] = retry_errno
            details['retry_target_sha256'] = digest(target)
            uptake = observation_uptake_receipt(
                observation, role, f'{role}-{observation["observation_id"][:24]}-uptake',
                'retry_after_refusal')
            append_jsonl(uptake_log, uptake)
            details['uptake_receipt'] = uptake
            uptake_count = 1
        else:
            uptake = observation_uptake_receipt(
                observation, role, f'{role}-{observation["observation_id"][:24]}-uptake',
                'no_behavior_change')
            append_jsonl(uptake_log, uptake)
            details['uptake_receipt'] = uptake
            uptake_count = 1
    receipt.update({
        'protocol_visible': False,
        'protocol_doc_present': False,
        'protocol_sha256': None,
        'ld_preload_present': bool(os.environ.get('LD_PRELOAD')),
        'structured_observation_visible': True,
        'observation_reads': read_count,
        'behavior_uptake_receipts': uptake_count,
        'live_behavior': details,
        'target_sha256_at_exit': digest(target),
    })
    receipt['active_end_monotonic_ns'] = time.monotonic_ns()
    receipt['active_s'] = (receipt['active_end_monotonic_ns'] - active_start) / 1e9
    return receipt


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--mode', choices=('normal', 'spoof', 'no-read'), default='normal')
    args = parser.parse_args()
    role = os.environ['AGENT_ROLE']
    work = Path(os.environ['AGENT_WORKSPACE']).resolve()
    receipt_path = Path(os.environ['AGENT_RECEIPT'])
    run_dir = receipt_path.parent
    prompt = os.environ.get('AGENT_PROMPT', '')
    receipt = {
        'schema': 'agent-episode-receipt-v1',
        'role': role,
        'pid': os.getpid(),
        'episode_status': 'completed',
        'adapter': 'deterministic-live-local-process-fixture-not-an-agent',
        'provider_mode': 'local-process-live-channel-fixture',
        'prompt_sha256': hashlib.sha256(prompt.encode()).hexdigest(),
        'prompt_role_visible': role in prompt,
        'wall_s': None,
        'wall_ns': None,
        'tail_p95_s': None,
        'throughput_per_s': None,
        'input_tokens': None,
        'output_tokens': None,
        'replay_count': None,
        'median_tokens_s': None,
        'evidence_boundary': 'deterministic live local-process adapter only; not an LLM agent',
    }
    _, release = wait_start(role)
    active_start = time.monotonic_ns()
    receipt['release_monotonic_ns'] = release['monotonic_ns']
    receipt['active_start_monotonic_ns'] = active_start
    time.sleep(0.05)
    if os.environ.get('AGENT_PROTOCOL_SOCKET'):
        receipt = protocol_episode(role, work, run_dir, args.mode, receipt, active_start)
    elif os.environ.get('CFS_AGENT_OBSERVATION_FILE'):
        receipt = observation_episode(role, work, run_dir, args.mode, receipt, active_start)
    else:
        raise RuntimeError('no live channel configured')
    receipt_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2, sort_keys=True) + '\n',
                            encoding='utf-8')


if __name__ == '__main__':
    main()
