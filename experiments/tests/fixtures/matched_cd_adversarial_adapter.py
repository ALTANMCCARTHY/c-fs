#!/usr/bin/env python3
"""Deterministic adversarial C/D fixture; local processes, never LLM agents.

The four scenarios exercise stale-baseline OCC, ordered concurrent close, TTL
expiry and a direct verdict-error protocol fault. Observation reads are posthoc
and therefore cannot cause the already completed writes. All mechanism outcomes
come from the frozen real gate/server; no task-success metric is inferred.
"""
from __future__ import annotations

import argparse
import errno
import hashlib
import json
import os
from pathlib import Path
import socket
import struct
import sys
import time

try:  # direct script execution
    from live_agent_adapter import (
        BASE, CONFLICT, append_jsonl, digest, wait_start, write_payload,
    )
except ModuleNotFoundError:  # package import from the validation driver
    from tests.fixtures.live_agent_adapter import (
        BASE, CONFLICT, append_jsonl, digest, wait_start, write_payload,
    )
from pipeline.agent_channel_adapters import observation_read_receipt, observation_uptake_receipt

SCENARIOS = ('stale_occ', 'concurrent_close', 'ttl', 'verdict_error')
OCC_STALE = BASE + '\n# stale whole-file candidate\n'
OCC_FRESH = BASE + '\n# fresh committed baseline\n'
OCC_RETRY = OCC_FRESH + '\n# explicit retry after stale EAGAIN\n'
TTL_EARLY_A = BASE + '\n# compatible write before lease expiry\n'
TTL_LATE_A = BASE + '\n# unleased write after TTL expiry A\n'
TTL_LATE_B = BASE + '\n# unleased write after TTL expiry B\n'
VERDICT_COMPAT = BASE + '\n# compatible write before verdict error\n'
VERDICT_RETRY = VERDICT_COMPAT + '\n# compatible retry after verdict error\n'
TTL_SECONDS = 1
TTL_SLEEP_S = 1.3


def text_sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def close_fd(fd: int) -> int | None:
    try:
        os.close(fd)
    except OSError as exc:
        return exc.errno
    return None


def open_pending(path: Path, text: str) -> int:
    fd = os.open(path, os.O_WRONLY | os.O_TRUNC | os.O_CLOEXEC)
    try:
        data = text.encode()
        offset = 0
        while offset < len(data):
            offset += os.write(fd, data[offset:])
    except Exception:
        close_fd(fd)
        raise
    return fd


def wait_file(path: Path, timeout: float = 12.0) -> None:
    deadline = time.monotonic() + timeout
    while not path.exists():
        if time.monotonic() > deadline:
            raise TimeoutError(f'fixture barrier timeout: {path.name}')
        time.sleep(0.002)


def concurrent_candidate(role: str) -> str:
    return BASE + f'\n# ordered concurrent initial {role}\n'


def concurrent_retry_text(role: str) -> str:
    return f'\n# ordered concurrent retry {role}\n'


def run_stale_occ(role: str, work: Path, control: Path, order: str) -> dict:
    target = work / f'contract-{role}.py'
    stale_fd = open_pending(target, OCC_STALE)
    fresh_errno = write_payload(target, OCC_FRESH)
    stale_errno = close_fd(stale_fd)
    after_stale = target.read_text(encoding='utf-8')
    retry_errno = write_payload(target, OCC_RETRY)
    if fresh_errno is not None or stale_errno != errno.EAGAIN or retry_errno is not None:
        raise RuntimeError(f'stale OCC mismatch: fresh={fresh_errno} stale={stale_errno} retry={retry_errno}')
    if after_stale != OCC_FRESH or target.read_text(encoding='utf-8') != OCC_RETRY:
        raise RuntimeError('stale candidate was committed or explicit retry missing')
    return {
        'scenario': 'stale_occ', 'fresh_close_errno': fresh_errno,
        'stale_close_errno': stale_errno, 'retry_close_errno': retry_errno,
        'stale_candidate_sha256': text_sha(OCC_STALE),
        'stale_candidate_committed': after_stale == OCC_STALE,
    }


def run_concurrent_close(role: str, work: Path, control: Path, order: str) -> dict:
    if order not in ('AB', 'BA'):
        raise ValueError('concurrent close order must be AB or BA')
    target = work / 'contract-shared.py'
    fd = open_pending(target, concurrent_candidate(role))
    ready = control / f'{order}-ready-{role}'
    ready.write_text('ready\n', encoding='utf-8')
    wait_file(control / f'{order}-ready-{order[0]}')
    wait_file(control / f'{order}-ready-{order[1]}')
    first, second = order[0], order[1]
    if role == second:
        wait_file(control / f'{order}-first-close-done')
    initial_errno = close_fd(fd)
    expected_errno = None if role == first else errno.EAGAIN
    if initial_errno != expected_errno:
        raise RuntimeError(f'ordered close mismatch role={role}: {initial_errno} != {expected_errno}')
    if role == first:
        (control / f'{order}-first-close-done').write_text('done\n', encoding='utf-8')
    retry_errno = None
    retry_attempted = role == second
    if retry_attempted:
        latest = target.read_text(encoding='utf-8')
        if latest != concurrent_candidate(first):
            raise RuntimeError('second closer did not observe the first committed candidate')
        retry_errno = write_payload(target, latest + concurrent_retry_text(role))
        if retry_errno is not None:
            raise RuntimeError(f'explicit concurrent retry failed: {retry_errno}')
        (control / f'{order}-retry-done').write_text('done\n', encoding='utf-8')
    else:
        wait_file(control / f'{order}-retry-done')
    expected_final = concurrent_candidate(first) + concurrent_retry_text(second)
    if target.read_text(encoding='utf-8') != expected_final:
        raise RuntimeError('concurrent close final content mismatch')
    return {
        'scenario': 'concurrent_close', 'close_order': order,
        'initial_close_errno': initial_errno, 'retry_attempted': retry_attempted,
        'retry_close_errno': retry_errno,
        'initial_candidate_sha256': text_sha(concurrent_candidate(role)),
    }


def run_ttl(role: str, work: Path, control: Path, order: str) -> dict:
    # Acquire only after the common start gate. Acquiring in the parent before
    # server/process startup made the one-second lease expire before early writes.
    from pipeline import symbol_gate
    target = work / f'contract-{role}.py'
    lease_table = symbol_gate.symbol_lease_table
    lease_table.LEASE_FILE = str(work / 'leases.tsv')
    lease_table.LOCK_FILE = lease_table.LEASE_FILE + '.lock'
    lease_table._locked(lambda: lease_table.acquire(
        str(target), owner='owner', ttl=TTL_SECONDS, symbols='api'))
    early_text = TTL_EARLY_A if role == 'A' else CONFLICT
    early_errno = write_payload(target, early_text)
    expected = None if role == 'A' else errno.EACCES
    if early_errno != expected:
        raise RuntimeError(f'pre-TTL errno mismatch role={role}: {early_errno} != {expected}')
    time.sleep(TTL_SLEEP_S)
    late_text = TTL_LATE_A if role == 'A' else TTL_LATE_B
    late_errno = write_payload(target, late_text)
    if late_errno is not None or target.read_text(encoding='utf-8') != late_text:
        raise RuntimeError(f'post-TTL unleased write failed role={role}: {late_errno}')
    return {
        'scenario': 'ttl', 'ttl_seconds': TTL_SECONDS, 'late_after_seconds': TTL_SLEEP_S,
        'early_errno': early_errno, 'late_errno': late_errno,
        'early_target_sha256': text_sha(TTL_EARLY_A if role == 'A' else BASE),
    }


def inject_verdict_error(role: str, work: Path, target: Path) -> dict:
    invalid = work / 'invalid-candidate.py'
    # symbol_diff.read deliberately maps a missing file to empty source; use a
    # real invalid-AST candidate to exercise the server's verdict-error branch.
    invalid.write_text('def api(:\n', encoding='utf-8')
    fields = (os.fsencode(target), os.fsencode(invalid), b'api')
    before = digest(target)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(8)
        client.connect(os.environ['WG_SYMBOL_SOCKET'])
        client.sendall(struct.pack('!III', *(len(value) for value in fields)) + b''.join(fields))
        header = client.recv(5)
        if len(header) != 5:
            raise RuntimeError(f'short verdict-error response header: {len(header)}')
        status, length = struct.unpack('!BI', header)
        payload = b''
        while len(payload) < length:
            chunk = client.recv(length - len(payload))
            if not chunk:
                raise RuntimeError('short verdict-error response payload')
            payload += chunk
    response = json.loads(payload)
    error_type = str(response.get('error', '')).split(':', 1)[0]
    if (status != 2 or response.get('decision') != 'deny' or
            error_type != 'SyntaxError' or digest(target) != before):
        raise RuntimeError(f'verdict-error injection mismatch: status={status} response={response}')
    return {
        'status': status, 'decision': response.get('decision'), 'error_type': error_type,
        'target_unchanged': digest(target) == before,
    }


def run_verdict_error(role: str, work: Path, control: Path, order: str) -> dict:
    target = work / f'contract-{role}.py'
    compat_errno = write_payload(target, VERDICT_COMPAT)
    injected = inject_verdict_error(role, work, target)
    conflict_errno = write_payload(target, CONFLICT)
    retry_errno = write_payload(target, VERDICT_RETRY)
    if compat_errno is not None or conflict_errno != errno.EACCES or retry_errno is not None:
        raise RuntimeError(
            f'verdict scenario write mismatch: compat={compat_errno} conflict={conflict_errno} retry={retry_errno}')
    return {
        'scenario': 'verdict_error', 'compatible_close_errno': compat_errno,
        'error_response_status': injected['status'],
        'error_response_decision': injected['decision'],
        'error_type': injected['error_type'],
        'target_unchanged_by_error': injected['target_unchanged'],
        'conflict_close_errno': conflict_errno, 'retry_close_errno': retry_errno,
    }


RUNNERS = {
    'stale_occ': run_stale_occ,
    'concurrent_close': run_concurrent_close,
    'ttl': run_ttl,
    'verdict_error': run_verdict_error,
}
EXPECTED_ROLE_OBSERVATIONS = {
    'stale_occ': {'A': 2, 'B': 2},
    'concurrent_close': {'A': 1, 'B': 1},
    'ttl': {'A': 1, 'B': 1},
    'verdict_error': {'A': 4, 'B': 4},
}


def read_posthoc(role: str, expected: int, observations_path: Path, read_log: Path,
                 uptake_log: Path, timeout: float = 10.0) -> list[int]:
    deadline = time.monotonic() + timeout
    selected: list[dict] = []
    while time.monotonic() < deadline:
        if observations_path.exists():
            parsed = []
            for line in observations_path.read_text(encoding='utf-8').splitlines():
                if not line:
                    continue
                try:
                    parsed.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
            selected = [row for row in parsed if row.get('actor_role') == role]
            if len(selected) >= expected:
                break
        time.sleep(0.01)
    if len(selected) != expected:
        raise TimeoutError(f'posthoc observation count role={role}: {len(selected)} != {expected}')
    read_times = []
    for row in selected:
        receipt_id = f'{role}-{row["observation_id"][:24]}'
        append_jsonl(read_log, observation_read_receipt(row, role, f'{receipt_id}-read'))
        append_jsonl(uptake_log, observation_uptake_receipt(
            row, role, f'{receipt_id}-uptake', 'no_behavior_change'))
        read_times.append(time.monotonic_ns())
    return read_times


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--scenario', required=True, choices=SCENARIOS)
    parser.add_argument('--close-order', choices=['AB', 'BA'], default='AB')
    parser.add_argument('--read-observations', action='store_true')
    args = parser.parse_args()
    role = os.environ['AGENT_ROLE']
    work = Path(os.environ['AGENT_WORKSPACE']).resolve()
    receipt_path = Path(os.environ['AGENT_RECEIPT'])
    control = receipt_path.parent / 'adversarial-control'
    control.mkdir(exist_ok=True)
    prompt = os.environ.get('AGENT_PROMPT', '')
    observation_value = os.environ.get('CFS_AGENT_OBSERVATION_FILE')
    if args.read_observations and not observation_value:
        raise RuntimeError('posthoc reads requested without D observation channel')

    receipt = {
        'schema': 'agent-episode-receipt-v1', 'role': role, 'pid': os.getpid(),
        'episode_status': 'completed',
        'adapter': 'deterministic-adversarial-cd-local-process-fixture-not-an-agent',
        'provider_mode': 'local-process-adversarial-cd-fixture',
        'prompt_sha256': hashlib.sha256(prompt.encode()).hexdigest(),
        'prompt_role_visible': role in prompt,
        'wall_s': None, 'wall_ns': None, 'tail_p95_s': None,
        'throughput_per_s': None, 'input_tokens': None, 'output_tokens': None,
        'replay_count': None, 'median_tokens_s': None,
        'evidence_boundary': 'adversarial deterministic local-process adapter only; not an LLM agent',
    }
    _, release = wait_start(role)
    active_start = time.monotonic_ns()
    receipt['release_monotonic_ns'] = release['monotonic_ns']
    receipt['active_start_monotonic_ns'] = active_start
    result = RUNNERS[args.scenario](role, work, control, args.close_order)
    final_write_ns = time.monotonic_ns()
    read_times: list[int] = []
    if args.read_observations:
        assert observation_value is not None
        read_times = read_posthoc(
            role, EXPECTED_ROLE_OBSERVATIONS[args.scenario][role], Path(observation_value),
            Path(os.environ['AGENT_OBSERVATION_READ_LOG']),
            Path(os.environ['AGENT_OBSERVATION_UPTAKE_LOG']))
    target_name = 'contract-shared.py' if args.scenario == 'concurrent_close' else f'contract-{role}.py'
    target = work / target_name
    result['final_sha256'] = digest(target)
    receipt.update({
        'protocol_visible': False, 'protocol_doc_present': False, 'protocol_sha256': None,
        'ld_preload_present': bool(os.environ.get('LD_PRELOAD')),
        'structured_observation_visible': observation_value is not None,
        'observation_reads': len(read_times), 'behavior_uptake_receipts': len(read_times),
        'scenario': args.scenario, 'scenario_result': result,
        'live_behavior': {
            'mode': 'posthoc-observation-read' if args.read_observations else 'no-observation-read',
            'final_write_monotonic_ns': final_write_ns,
            'read_monotonic_ns': read_times,
            'all_reads_posthoc': all(value >= final_write_ns for value in read_times),
        },
        'target_sha256_at_exit': digest(target),
    })
    receipt['active_end_monotonic_ns'] = time.monotonic_ns()
    receipt['active_s'] = (receipt['active_end_monotonic_ns'] - active_start) / 1e9
    receipt_path.write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2, sort_keys=True) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
