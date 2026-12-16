"""Execute local-process validation of the four-arm confirmatory runner."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import sys
import time

from pipeline.confirmatory_runner import ConfirmatoryRunner, RunSpec, RESULT_KEYS, sha256_file

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'tests' / 'fixtures'
DEFAULT_GATE_SO = ROOT / 'cfs' / 'symbol' / 'writegate_symbol_persistent.so'


def make_spec(root: Path, name: str, arm: str = 'A', agent_mode: str = 'normal',
              gate_mode: str = 'accept') -> RunSpec:
    workspace = root / 'workspaces' / name
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / 'task.txt').write_text('local adapter fixture; no real coding task\n')
    protocol = root / 'protocol.md'
    protocol.write_text('# Seamlock-style adapter contract\nAcquire, observe, finish.\n')
    agent = [sys.executable, str(FIXTURES / 'fake_agent_adapter.py'), '--mode', agent_mode]
    gate = [sys.executable, str(FIXTURES / 'fake_common_gate.py'), '--mode', gate_mode]
    gated = arm in ('C', 'D')
    return RunSpec(
        run_id=name, workspace=workspace, run_dir=root / 'work' / name, arm=arm,
        agent_a_command=tuple(agent), agent_b_command=tuple(agent), gate_command=tuple(gate),
        task_id='adapter-concurrency', model_pair='fixture/fixture', base_revision='fixture-base',
        gate_library=DEFAULT_GATE_SO if gated else None,
        gate_env={'WG_SYMBOL_GATE': '1'} if gated else {},
        protocol_document=protocol if arm == 'B' else None,
        ready_timeout_s=3, run_timeout_s=8, gate_timeout_s=5)


def overlap(record: dict) -> bool:
    agents = record.get('agents', {})
    if set(agents) != {'A', 'B'}:
        return False
    a, b = agents['A'], agents['B']
    return (max(a['active_start_monotonic_ns'], b['active_start_monotonic_ns']) <
            min(a['active_end_monotonic_ns'], b['active_end_monotonic_ns']) and
            all(agent['active_start_monotonic_ns'] >= agent['release_monotonic_ns']
                for agent in agents.values()))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', type=Path, default=ROOT / 'results' / 'confirmatory_runner')
    args = ap.parse_args()
    root = args.out.resolve()
    root.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    specifications = [
        ('A-normal', 'A', 'normal', 'accept'),
        ('B-protocol-only', 'B', 'normal', 'accept'),
        ('C-enforcement', 'C', 'normal', 'accept'),
        ('D-observation', 'D', 'normal', 'accept'),
        ('valid-task-reject', 'A', 'normal', 'reject'),
        ('agent-not-ready-crash', 'A', 'crash-before-ready', 'accept'),
        ('provider-error', 'A', 'provider-error', 'accept'),
        ('malformed-gate', 'A', 'normal', 'malformed'),
    ]
    records = {}
    for name, arm, agent_mode, gate_mode in specifications:
        spec = make_spec(root, name, arm, agent_mode, gate_mode)
        record = ConfirmatoryRunner(spec).run()
        records[name] = record
        print(name, record['status'], record.get('adapter_gate_accept'), record.get('failure_class'), flush=True)
    normal = [records[name] for name in ('A-normal', 'B-protocol-only', 'C-enforcement', 'D-observation')]
    successful = normal + [records['valid-task-reject'], records['malformed-gate']]
    for name in ('A-normal', 'B-protocol-only', 'C-enforcement', 'D-observation'):
        assert records[name]['status'] == 'adapter_completed', (name, records[name])
    checks = {
        'all_four_normal_arms_overlap_after_release': all(overlap(record) for record in normal),
        'A_has_no_gate_protocol_or_structured_observation': all(
            not agent['ld_preload_present'] and not agent['protocol_visible'] and not agent['structured_observation_visible']
            for agent in records['A-normal']['agents'].values()),
        'B_protocol_visible_without_preload_or_C_structured_observation': all(
            not agent['ld_preload_present'] and agent['protocol_visible'] and not agent['structured_observation_visible'] and
            agent['protocol_document_sha256']
            for agent in records['B-protocol-only']['agents'].values()),
        'C_has_gate_without_protocol_or_structured_observation': all(
            agent['ld_preload_present'] and not agent['protocol_visible'] and not agent['structured_observation_visible']
            for agent in records['C-enforcement']['agents'].values()),
        'D_has_same_gate_and_only_additional_structured_observation': (
            all(agent['ld_preload_present'] and not agent['protocol_visible'] and agent['structured_observation_visible']
                for agent in records['D-observation']['agents'].values()) and
            records['C-enforcement']['gate_environment_sha256'] == records['D-observation']['gate_environment_sha256'] and
            records['C-enforcement']['gate_library_sha256'] == records['D-observation']['gate_library_sha256']),
        'common_gate_receives_no_arm_or_mediation_environment': all(
            record.get('common_gate', {}).get('forbidden_arm_or_mediation_env_names') == []
            for record in successful if record.get('common_gate')),
        'valid_gate_rejection_is_not_infrastructure_error': (
            records['valid-task-reject']['status'] == 'adapter_completed' and
            records['valid-task-reject']['adapter_gate_accept'] is False and
            records['valid-task-reject']['cir'] is None),
        'agent_ready_crash_is_infrastructure_null': (
            records['agent-not-ready-crash']['status'] == 'infrastructure_error' and
            records['agent-not-ready-crash']['cir'] is None),
        'provider_error_is_infrastructure_null': (
            records['provider-error']['status'] == 'infrastructure_error' and
            records['provider-error']['cir'] is None),
        'malformed_gate_is_infrastructure_null': (
            records['malformed-gate']['status'] == 'infrastructure_error' and
            records['malformed-gate']['cir'] is None),
        'all_adapter_real_agent_metrics_remain_null': all(
            all(record['real_agent_results'][key] is None for key in RESULT_KEYS)
            for record in records.values()),
        'all_adapter_cir_fields_remain_null': all(record['cir'] is None for record in records.values()),
        'failure_raw_records_and_tracebacks_exist': all(
            (root / 'work' / name / 'errors.log').is_file()
            for name in ('agent-not-ready-crash', 'provider-error', 'malformed-gate')),
        'all_event_and_stdout_stderr_records_exist': all(
            all((root / 'work' / name / filename).is_file() for filename in
                ('events.jsonl', 'agent-A.stdout', 'agent-A.stderr', 'agent-B.stdout', 'agent-B.stderr', 'run.json'))
            for name in records),
    }
    run_summaries = []
    for name, record in records.items():
        run_path = root / 'work' / name / 'run.json'
        run_summaries.append({
            'name': name, 'arm': record['arm'], 'status': record['status'],
            'adapter_gate_accept': record.get('adapter_gate_accept'),
            'failure_class': record.get('failure_class'),
            'overlap_after_release': overlap(record) if record.get('agents') else False,
            'run_json': str(run_path), 'run_json_sha256': sha256_file(run_path),
            'real_agent_results': record['real_agent_results'],
        })
    report = {
        'schema': 'confirmatory-runner-validation-v1',
        'evidence': 'adapter-validation-only-not-a-real-agent-result',
        'python': sys.version,
        'platform': platform.platform(),
        'pid': os.getpid(),
        'runner_sha256': sha256_file(ROOT / 'pipeline' / 'confirmatory_runner.py'),
        'fake_agent_fixture_sha256': sha256_file(FIXTURES / 'fake_agent_adapter.py'),
        'fake_gate_fixture_sha256': sha256_file(FIXTURES / 'fake_common_gate.py'),
        'gate_library_sha256': sha256_file(DEFAULT_GATE_SO),
        'checks': checks,
        'all_checks_pass': all(checks.values()),
        'runs': run_summaries,
        'real_agent_results': {key: None for key in RESULT_KEYS},
        'elapsed_seconds': time.monotonic() - started,
    }
    (root / 'validation.json').write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + '\n')
    print(json.dumps({'all_checks_pass': report['all_checks_pass'], 'checks': checks,
                      'elapsed_seconds': report['elapsed_seconds']}, indent=2))
    if not report['all_checks_pass']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
