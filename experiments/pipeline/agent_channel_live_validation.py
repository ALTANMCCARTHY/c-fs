"""Formal live local-process B/D channel integration validation.

B uses real Unix-socket messages between two local processes and a peer-bound
protocol endpoint.  D uses real persistent COW/AST writes and an incrementally
tailed WGA1 audit stream.  All CIR/agent-success fields remain null.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
from typing import Any

if __package__:
    from . import symbol_gate
    from .agent_channel_live import (
        LIVE_CHANNEL_SCHEMA,
        LiveConfirmatoryRunner,
        live_socket_path,
    )
    from .confirmatory_runner import RESULT_KEYS, RunSpec
    from . import persistent_symbol as ps
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from pipeline import symbol_gate
    from pipeline.agent_channel_live import LIVE_CHANNEL_SCHEMA, LiveConfirmatoryRunner, live_socket_path
    from pipeline.confirmatory_runner import RESULT_KEYS, RunSpec
    from pipeline import persistent_symbol as ps

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'tests' / 'fixtures' / 'live_agent_adapter.py'
BASE = 'def api() -> int:\n    return 1\n'


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rows(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line]


def make_spec(root: Path, name: str, arm: str, mode_a: str, mode_b: str) -> RunSpec:
    run_dir = root / 'runs' / name
    workspace = root / 'workspaces' / name
    workspace.mkdir(parents=True)
    task = workspace / 'task.txt'
    task.write_text('live local-process channel validation only\n', encoding='utf-8')
    protocol = root / 'protocol.md' if arm == 'B' else None
    if arm == 'D':
        (workspace / 'rejects').mkdir()
        for role in ('A', 'B'):
            target = workspace / f'contract-{role}.py'
            target.write_text(BASE, encoding='utf-8')
            symbol_gate._lease(str(target), owner='owner', symbols='api')
    socket_path = live_socket_path(name, arm)
    gate_env = ({
        'WG_SYMBOL_GATE': '1',
        'WG_SYMBOL_SOCKET': str(socket_path),
        'WG_SYMBOL_DIFF': str(symbol_gate.SYMBOL_DIFF),
    } if arm == 'D' else {})
    def command(mode: str) -> tuple[str, ...]:
        return (sys.executable, str(FIXTURE), '--mode', mode)
    gate = (sys.executable, str(ROOT / 'tests' / 'fixtures' / 'fake_common_gate.py'), '--mode', 'accept')
    return RunSpec(
        run_id=name, workspace=workspace, run_dir=run_dir, arm=arm,
        agent_a_command=command(mode_a), agent_b_command=command(mode_b), gate_command=gate,
        agent_a_prompt='Live adapter role A: coordinate and complete the local fixture.',
        agent_b_prompt='Live adapter role B: coordinate and complete the local fixture.',
        task_id='live-channel-adapter', model_pair='fixture/fixture', base_revision='fixture-base',
        protocol_document=protocol,
        gate_library=ps.PERSISTENT_SO if arm == 'D' else None,
        gate_env=gate_env, gate_timeout_s=5.0,
        ready_timeout_s=8.0, run_timeout_s=20.0,
    )


def run_one(root: Path, name: str, arm: str, mode_a: str = 'normal', mode_b: str = 'normal') -> dict[str, Any]:
    spec = make_spec(root, name, arm, mode_a, mode_b)
    record = LiveConfirmatoryRunner(spec).run()
    live = json.loads((spec.run_dir / 'live-channel.json').read_text(encoding='utf-8'))
    return {'spec': spec, 'record': record, 'live': live}


def check(checks: list[dict[str, Any]], name: str, condition: bool, detail: Any = None) -> None:
    checks.append({'check': name, 'passed': bool(condition), 'detail': detail})


def d_rows(run: dict[str, Any]) -> dict[str, Any]:
    run_dir = run['spec'].run_dir
    read = []
    uptake = []
    for role in ('A', 'B'):
        read.extend(rows(run_dir / f'observation-read-{role}.jsonl'))
        uptake.extend(rows(run_dir / f'observation-uptake-{role}.jsonl'))
    return {
        'observations': rows(run_dir / 'observations.jsonl'),
        'exposures': rows(run_dir / 'observation-exposures.jsonl'),
        'read_receipts': read,
        'uptake_receipts': uptake,
        'audit_events': rows(run_dir / 'mechanism' / 'live-events-00.jsonl'),
    }


def run_validation(out: Path) -> dict[str, Any]:
    out = out.resolve()
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f'refusing to overwrite non-empty live validation: {out}')
    out.mkdir(parents=True, exist_ok=True)
    (out / 'protocol.md').write_text(
        'Intent, lease request/grant or reject/release, observation read, finish request/ack; '
        'peer identity is checked with SO_PEERCRED.\n', encoding='utf-8')
    runs = {
        'B-happy': run_one(out, 'B-happy', 'B'),
        'B-peer-spoof': run_one(out, 'B-peer-spoof', 'B', mode_b='spoof'),
        'D-live': run_one(out, 'D-live', 'D'),
        'D-no-read': run_one(out, 'D-no-read', 'D', mode_a='no-read', mode_b='no-read'),
    }
    checks: list[dict[str, Any]] = []
    for name, run in runs.items():
        check(checks, f'{name}:adapter-status', run['record']['status'] == 'adapter_completed', run['record']['status'])
        check(checks, f'{name}:CIR-null', run['record']['cir'] is None)
        check(checks, f'{name}:live-real-results-null',
              all(run['live']['real_agent_results'].get(key) is None for key in RESULT_KEYS))
        check(checks, f'{name}:channel-errors-empty', run['live']['channel_errors'] == [], run['live']['channel_errors'])
        check(checks, f'{name}:schema-and-evidence-tier',
              run['live']['schema'] == LIVE_CHANNEL_SCHEMA and
              run['live']['evidence_tier'] == 'live-local-process-adapter-plus-real-mechanism-stream-not-llm-agent')

    happy = runs['B-happy']
    hp = happy['live']['protocol']['protocol']
    check(checks, 'B-happy:both-clean',
          all(hp['per_role'][role]['clean_finish'] for role in ('A', 'B')), hp['per_role'])
    check(checks, 'B-happy:both-actually-read',
          all(hp['per_role'][role]['observation_reads'] >= 1 for role in ('A', 'B')),
          {role: hp['per_role'][role]['observation_reads'] for role in ('A', 'B')})
    check(checks, 'B-happy:live-contention-rejected',
          sum(run['record']['agents'][role]['protocol_rejections'] for run in [happy] for role in ('A', 'B')) >= 1,
          {role: happy['record']['agents'][role]['protocol_rejections'] for role in ('A', 'B')})
    check(checks, 'B-happy:endpoint-and-no-preload',
          happy['live']['protocol']['transport'] == 'unix-stream-peer-credentials-v1' and
          all(not happy['record']['agents'][role]['ld_preload_present'] for role in ('A', 'B')))

    spoof = runs['B-peer-spoof']
    sp = spoof['live']['protocol']
    transcript_text = (spoof['spec'].run_dir / 'protocol-transcript.jsonl').read_text(encoding='utf-8')
    endpoint_text = (spoof['spec'].run_dir / 'endpoint-violations.jsonl').read_text(encoding='utf-8')
    check(checks, 'B-peer-spoof:one-peer-violation', sp['peer_violations'] == 1, sp['peer_violations'])
    check(checks, 'B-peer-spoof:secret-not-persisted',
          'DO_NOT_LOG_OR_ACCEPT' not in transcript_text + endpoint_text)
    check(checks, 'B-peer-spoof:spoof-did-not-advance-state',
          'spoof-peer-message' not in transcript_text and all(
              sp['protocol']['per_role'][role]['clean_finish'] for role in ('A', 'B')))

    live = runs['D-live']
    dl = d_rows(live)
    observations = dl['observations']
    outcomes = [row['outcome_class'] for row in observations]
    check(checks, 'D-live:three-real-verdict-observations', len(observations) == 3, len(observations))
    check(checks, 'D-live:two-admit-one-contract-refusal',
          outcomes.count('admitted') == 2 and outcomes.count('contract_refusal') == 1, outcomes)
    check(checks, 'D-live:exposure-read-uptake-counts',
          (len(dl['exposures']), len(dl['read_receipts']), len(dl['uptake_receipts'])) == (3, 2, 2),
          {'exposed': len(dl['exposures']), 'read': len(dl['read_receipts']), 'uptake': len(dl['uptake_receipts'])})
    check(checks, 'D-live:source-is-six-new-audit-events',
          len(dl['audit_events']) == 6 and live['live']['observation_stream']['source_events'] == 6,
          len(dl['audit_events']))
    check(checks, 'D-live:exposure-does-not-mutate-observation',
          all(row['exposure'] == {'exposed': True, 'read': None, 'behavior_uptake': None} for row in observations))
    b_obs = [row for row in observations if row['actor_role'] == 'B']
    b_deny = next((row for row in b_obs if row['decision'] == 'deny'), None)
    b_admit = next((row for row in b_obs if row['decision'] == 'admit'), None)
    check(checks, 'D-live:denial-precedes-compatible-retry-observation',
          b_deny is not None and b_admit is not None and
          b_deny['source']['seq'] < b_admit['source']['seq'] and b_deny['path'] == b_admit['path'] == 'contract-B.py')
    behavior = live['record']['agents']['B']['live_behavior']
    check(checks, 'D-live:actual-retry-after-actual-read',
          behavior['retry_start_monotonic_ns'] > behavior['read_monotonic_ns'] and
          behavior['retry_errno'] is None and b_admit is not None and
          behavior['retry_target_sha256'] == b_admit['new_sha256'])
    stats = live['live']['mechanism_server']['audit_stats']
    ready = live['live']['mechanism_server']['ready']
    check(checks, 'D-live:WGA1-flags-and-accounting',
          stats['events'] == 6 and stats['write_calls'] >= 6 and stats['o_append_at_init'] and
          stats['o_append_at_close'] and stats['cloexec_at_init'] and stats['cloexec_at_close'] and
          stats['userspace_buffering'] is False and stats['fsync_per_event'] is False and
          ready['audit_mode'] == 'wga1-preopened-oappend-oswrite-v1')
    obs_text = (live['spec'].run_dir / 'observations.jsonl').read_text(encoding='utf-8')
    check(checks, 'D-live:observation-whitelist',
          '/home/user' not in obs_text and 'cfs-shadow' not in obs_text and 'client_pid' not in obs_text)
    check(checks, 'D-live:shared-mediation-env-hash',
          len(set(live['live']['mediation_environment_sha256'].values())) == 1,
          live['live']['mediation_environment_sha256'])

    unread = runs['D-no-read']
    dn = d_rows(unread)
    check(checks, 'D-no-read:two-exposed-zero-read-zero-uptake',
          (len(dn['observations']), len(dn['exposures']), len(dn['read_receipts']), len(dn['uptake_receipts'])) == (2, 2, 0, 0),
          {'observations': len(dn['observations']), 'exposed': len(dn['exposures']),
           'read': len(dn['read_receipts']), 'uptake': len(dn['uptake_receipts'])})
    check(checks, 'D-no-read:agent-receipts-also-zero',
          all(unread['record']['agents'][role]['observation_reads'] == 0 and
              unread['record']['agents'][role]['behavior_uptake_receipts'] == 0 for role in ('A', 'B')))
    check(checks, 'D-no-read:rejection-remains-unread',
          any(row['outcome_class'] == 'contract_refusal' and row['exposure']['read'] is None
              for row in dn['observations']))

    passed = sum(row['passed'] for row in checks)
    report = {
        'schema': 'agent-channel-live-validation-v1',
        'metadata': {
            'live_runner_sha256': sha(ROOT / 'pipeline' / 'agent_channel_live.py'),
            'validation_sha256': sha(Path(__file__).resolve()),
            'fixture_sha256': sha(FIXTURE),
            'frozen_base_runner_sha256': sha(ROOT / 'pipeline' / 'confirmatory_runner.py'),
            'frozen_contract_adapter_sha256': sha(ROOT / 'pipeline' / 'agent_channel_adapters.py'),
            'append_server_sha256': sha(ROOT / 'pipeline' / 'verdict_audit_append.py'),
            'persistent_so_sha256': sha(ps.PERSISTENT_SO),
            'python': sys.version,
            'pid': os.getpid(),
            'seed': 20261207,
        },
        'evidence_tier': 'live-local-process-adapter-plus-real-WGA1-mechanism-stream; no LLM agents',
        'runs': {
            name: {
                'status': run['record']['status'],
                'CIR': run['record']['cir'],
                'run_json_sha256': sha(run['spec'].run_dir / 'run.json'),
                'live_channel_sha256': sha(run['spec'].run_dir / 'live-channel.json'),
            } for name, run in runs.items()
        },
        'checks': checks,
        'check_counts': {'passed': passed, 'total': len(checks)},
        'all_checks': passed == len(checks),
        'D_live_accounting': {
            'exposed': len(dl['exposures']), 'actual_read': len(dl['read_receipts']),
            'behavior_uptake': len(dl['uptake_receipts']), 'source_events': len(dl['audit_events']),
        },
        'D_no_read_accounting': {
            'exposed': len(dn['exposures']), 'actual_read': len(dn['read_receipts']),
            'behavior_uptake': len(dn['uptake_receipts']), 'source_events': len(dn['audit_events']),
        },
        'real_agent_results': {key: None for key in RESULT_KEYS},
        'execution_readiness': {
            'live_protocol_endpoint_adapter': True,
            'live_verdict_stream_adapter': True,
            'separate_exposed_read_uptake_adapter': True,
            'confirmatory_execution_ready': False,
            'remaining_blockers': ['model_credentials', 'container_runtime', 'formal_task_admission', 'real_agent_execution'],
        },
    }
    (out / 'validation.json').write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + '\n',
                                          encoding='utf-8')
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, default=ROOT / 'results' / 'agent_channel_live')
    args = parser.parse_args()
    report = run_validation(args.out)
    print(json.dumps({'all_checks': report['all_checks'], 'check_counts': report['check_counts'],
                      'D_live_accounting': report['D_live_accounting'],
                      'D_no_read_accounting': report['D_no_read_accounting'],
                      'real_agent_results': report['real_agent_results'],
                      'execution_readiness': report['execution_readiness'],
                      'out': str(args.out.resolve())}, ensure_ascii=False, indent=2))
    if not report['all_checks']:
        for row in report['checks']:
            if not row['passed']:
                print(json.dumps(row, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(1)


if __name__ == '__main__':
    main()
