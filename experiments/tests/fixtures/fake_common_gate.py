"""Independent common-gate fixture with fault injection and blindness probes."""
import argparse
import json
import os
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--mode', default='accept', choices=['accept', 'reject', 'malformed', 'crash'])
    args = ap.parse_args()
    output = Path(os.environ['COMMON_GATE_OUTPUT'])
    forbidden = [key for key in os.environ if
                 key == 'EXPERIMENT_ARM' or key == 'LD_PRELOAD' or
                 key.startswith('WG_SYMBOL_') or key.startswith('CFS_') or
                 key.startswith('COORDINATION_') or key.startswith('AGENT_')]
    if args.mode == 'crash':
        raise SystemExit(4)
    if args.mode == 'malformed':
        output.write_text('{not-json')
        return
    accept = args.mode == 'accept'
    result = {
        'schema': 'common-gate-result-v1',
        'status': 'evaluated',
        'compile_pass': accept,
        'tests_pass': accept,
        'contract_pass': accept,
        'forbidden_arm_or_mediation_env_names': sorted(forbidden),
        'fixture': 'deterministic-local-common-gate-not-an-agent-result',
    }
    output.write_text(json.dumps(result, indent=2) + '\n')


if __name__ == '__main__':
    main()
