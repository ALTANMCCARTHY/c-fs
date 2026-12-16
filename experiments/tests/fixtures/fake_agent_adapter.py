"""Local process adapter for runner tests; never a coding-agent result."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import time


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--mode', default='normal',
                    choices=['normal', 'crash-before-ready', 'crash-after-ready', 'provider-error'])
    args = ap.parse_args()
    role = os.environ['AGENT_ROLE']
    if args.mode == 'crash-before-ready':
        raise SystemExit(7)
    ready_path = Path(os.environ['AGENT_READY_FILE'])
    ready_path.write_text(json.dumps({
        'schema': 'agent-ready-v1', 'role': role, 'pid': os.getpid(),
        'ready_monotonic_ns': time.monotonic_ns(),
    }) + '\n')
    if args.mode == 'crash-after-ready':
        raise SystemExit(9)
    gate = Path(os.environ['AGENT_START_GATE'])
    deadline = time.monotonic() + 10
    while not gate.exists():
        if time.monotonic() > deadline:
            raise SystemExit(8)
        time.sleep(0.002)
    release = json.loads(gate.read_text())
    start = time.monotonic_ns()
    time.sleep(0.25)
    end = time.monotonic_ns()
    protocol = os.environ.get('COORDINATION_DOCUMENT')
    protocol_hash = hashlib.sha256(Path(protocol).read_bytes()).hexdigest() if protocol else None
    receipt = {
        'schema': 'agent-episode-receipt-v1',
        'episode_status': 'provider_error' if args.mode == 'provider-error' else 'completed',
        'adapter': 'deterministic-local-process-fixture-not-an-agent',
        'role': role,
        'pid': os.getpid(),
        'release_monotonic_ns': release['monotonic_ns'],
        'active_start_monotonic_ns': start,
        'active_end_monotonic_ns': end,
        'ld_preload_present': bool(os.environ.get('LD_PRELOAD')),
        'protocol_visible': bool(protocol),
        'protocol_document_sha256': protocol_hash,
        'structured_observation_visible': bool(os.environ.get('CFS_AGENT_OBSERVATION_FILE')),
        'prompt_sha256': hashlib.sha256(os.environ.get('AGENT_PROMPT', '').encode()).hexdigest(),
    }
    Path(os.environ['AGENT_RECEIPT']).write_text(json.dumps(receipt, indent=2) + '\n')


if __name__ == '__main__':
    main()
