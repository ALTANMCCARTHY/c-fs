#!/usr/bin/env python3
"""Deterministic matched C/D write-sequence fixture; never an LLM agent."""
from __future__ import annotations

import argparse
import errno
import hashlib
import json
import os
from pathlib import Path
import time

try:  # direct script execution
    from live_agent_adapter import (
        BASE, CONFLICT, append_jsonl, digest, wait_and_read, wait_start, write_payload,
    )
except ModuleNotFoundError:  # package import from the validation driver
    from tests.fixtures.live_agent_adapter import (
        BASE, CONFLICT, append_jsonl, digest, wait_and_read, wait_start, write_payload,
    )
from pipeline.agent_channel_adapters import observation_uptake_receipt

COMPATIBLE_A = BASE + '\n# compatible matched write A\n'
COMPATIBLE_RETRY = BASE + '\n# compatible fixed-sequence retry\n'


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--read-observations', action='store_true')
    parser.add_argument('--fixed-delay-ms', type=int, default=200)
    args = parser.parse_args()
    if args.fixed_delay_ms != 200:
        raise ValueError('matched confirmatory fixture fixes delay=200ms')

    role = os.environ['AGENT_ROLE']
    work = Path(os.environ['AGENT_WORKSPACE']).resolve()
    receipt_path = Path(os.environ['AGENT_RECEIPT'])
    prompt = os.environ.get('AGENT_PROMPT', '')
    observation_value = os.environ.get('CFS_AGENT_OBSERVATION_FILE')
    if args.read_observations and not observation_value:
        raise RuntimeError('observation reads requested without the D observation channel')

    receipt = {
        'schema': 'agent-episode-receipt-v1',
        'role': role,
        'pid': os.getpid(),
        'episode_status': 'completed',
        'adapter': 'deterministic-matched-cd-local-process-fixture-not-an-agent',
        'provider_mode': 'local-process-matched-cd-fixture',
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
        'evidence_boundary': 'matched deterministic local-process adapter only; not an LLM agent',
    }
    _, release = wait_start(role)
    active_start = time.monotonic_ns()
    receipt['release_monotonic_ns'] = release['monotonic_ns']
    receipt['active_start_monotonic_ns'] = active_start
    time.sleep(0.05)

    target = work / f'contract-{role}.py'
    initial_hash = digest(target)
    first_text = COMPATIBLE_A if role == 'A' else CONFLICT
    first_errno = write_payload(target, first_text)
    if role == 'A' and first_errno is not None:
        raise RuntimeError(f'compatible matched write failed with errno {first_errno}')
    if role == 'B' and first_errno != errno.EACCES:
        raise RuntimeError(f'conflicting matched write expected EACCES, got {first_errno}')

    read_count = 0
    uptake_count = 0
    observation = None
    read_monotonic_ns = None
    if args.read_observations:
        assert observation_value is not None
        decision = 'admit' if role == 'A' else 'deny'
        found = wait_and_read(
            role, target.name, decision, 0, Path(observation_value),
            Path(os.environ['AGENT_OBSERVATION_READ_LOG']))
        observation = found['observation']
        read_monotonic_ns = found['read_monotonic_ns']
        read_count = 1
    else:
        time.sleep(args.fixed_delay_ms / 1000)

    retry_attempted = role == 'B'
    retry_start = None
    retry_errno = None
    if role == 'B':
        if digest(target) != initial_hash:
            raise RuntimeError('rejected matched write changed the target before retry')
        retry_start = time.monotonic_ns()
        retry_errno = write_payload(target, COMPATIBLE_RETRY)
        if retry_errno is not None:
            raise RuntimeError(f'compatible matched retry failed with errno {retry_errno}')

    if observation is not None:
        uptake = observation_uptake_receipt(
            observation, role, f'{role}-{observation["observation_id"][:24]}-uptake',
            'retry_after_refusal' if role == 'B' else 'no_behavior_change')
        append_jsonl(Path(os.environ['AGENT_OBSERVATION_UPTAKE_LOG']), uptake)
        uptake_count = 1

    receipt.update({
        'protocol_visible': False,
        'protocol_doc_present': False,
        'protocol_sha256': None,
        'ld_preload_present': bool(os.environ.get('LD_PRELOAD')),
        'structured_observation_visible': observation_value is not None,
        'observation_reads': read_count,
        'behavior_uptake_receipts': uptake_count,
        'live_behavior': {
            'mode': 'observation-read' if args.read_observations else 'fixed-sequence-no-read',
            'initial_target_sha256': initial_hash,
            'first_errno': first_errno,
            'read_observation_id': observation['observation_id'] if observation else None,
            'read_monotonic_ns': read_monotonic_ns,
            'retry_attempted': retry_attempted,
            'retry_start_monotonic_ns': retry_start,
            'retry_errno': retry_errno,
            'retry_target_sha256': digest(target) if retry_attempted else None,
        },
        'target_sha256_at_exit': digest(target),
    })
    if role == 'B' and read_monotonic_ns is not None and retry_start is not None:
        if retry_start <= read_monotonic_ns:
            raise RuntimeError('matched retry did not follow the actual observation read')
    receipt['active_end_monotonic_ns'] = time.monotonic_ns()
    receipt['active_s'] = (receipt['active_end_monotonic_ns'] - active_start) / 1e9
    receipt_path.write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2, sort_keys=True) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
