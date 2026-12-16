"""Repeated matched live C/D mechanism-equivalence validation.

Three cells per randomized block run the same real WGA1 writes: C, D without
reads, and D with actual observation reads.  Semantic verdict tuples must match
exactly; PID, absolute paths, timestamps and concurrent ordering are excluded
only after request/verdict/trace linkage has been checked.  This is local
process adapter evidence, never real-agent CIR or task-success evidence.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import sys
from typing import Any

if __package__:
    from . import symbol_gate
    from . import persistent_symbol as ps
    from .agent_channel_cd import CD_CHANNEL_SCHEMA, MatchedCDRunner
    from .agent_channel_live import live_socket_path
    from .confirmatory_runner import RESULT_KEYS, RunSpec, canonical_hash
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from pipeline import symbol_gate
    from pipeline import persistent_symbol as ps
    from pipeline.agent_channel_cd import CD_CHANNEL_SCHEMA, MatchedCDRunner
    from pipeline.agent_channel_live import live_socket_path
    from pipeline.confirmatory_runner import RESULT_KEYS, RunSpec, canonical_hash

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'tests' / 'fixtures' / 'matched_cd_adapter.py'
from tests.fixtures.matched_cd_adapter import BASE, COMPATIBLE_A, COMPATIBLE_RETRY, CONFLICT

ARMS = ('C', 'D-no-read', 'D-read')
ALLOWED_ENV_DIFF = {
    'AGENT_WORKSPACE', 'AGENT_READY_FILE', 'AGENT_START_GATE', 'AGENT_RECEIPT',
    'CFS_AGENT_OBSERVATION', 'CFS_AGENT_OBSERVATION_FILE',
    'AGENT_OBSERVATION_READ_LOG', 'AGENT_OBSERVATION_UPTAKE_LOG',
    # Run-scoped paths are compared after explicit workspace templating below.
    'WG_LEASES', 'WG_LOG', 'WG_REJECT_DIR',
}
EXPECTED_FROZEN = {
    'frozen_base_runner_sha256': '44e75f493093327b6b9f8a1bd0fc6da6101110637a2a31e7f8de26cf07696668',
    'frozen_contract_adapter_sha256': 'f1fc335de920780cfb3890357d505e1d208d2a2d4850ce870e749daba238f556',
    'frozen_live_runner_sha256': 'e9c5f60946c96c5cc1140ace9aface8feba8af75bdcd8e3bc0c75b94f0b48e8a',
    'frozen_live_fixture_sha256': 'd299aaa42acadf788494d056aa310cbcd5ba85500c363c3427c3b51b50fba6c4',
}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def text_sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def rows(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line]


def check(checks: list[dict[str, Any]], name: str, condition: bool, detail: Any = None) -> None:
    checks.append({'check': name, 'passed': bool(condition), 'detail': detail})


def expected_verdicts() -> list[dict[str, Any]]:
    base_hash = text_sha(BASE)
    values = [
        {'role': 'A', 'path': 'contract-A.py', 'decision': 'admit', 'status': 0,
         'old_sha256': base_hash, 'new_sha256': text_sha(COMPATIBLE_A),
         'changed_symbols': [], 'conflicts': [], 'leased_symbols': ['api'], 'symbols': 'api'},
        {'role': 'B', 'path': 'contract-B.py', 'decision': 'deny', 'status': 13,
         'old_sha256': base_hash, 'new_sha256': text_sha(CONFLICT),
         'changed_symbols': ['api'], 'conflicts': ['api'], 'leased_symbols': ['api'], 'symbols': 'api'},
        {'role': 'B', 'path': 'contract-B.py', 'decision': 'admit', 'status': 0,
         'old_sha256': base_hash, 'new_sha256': text_sha(COMPATIBLE_RETRY),
         'changed_symbols': [], 'conflicts': [], 'leased_symbols': ['api'], 'symbols': 'api'},
    ]
    return sorted(values, key=lambda row: canonical_hash(row))


def normalise_mechanism(run: dict[str, Any]) -> dict[str, Any]:
    mechanism = run['spec'].run_dir / 'mechanism'
    event_path = mechanism / 'matched-events-00.jsonl'
    trace_path = mechanism / 'matched-stages-00.jsonl'
    events = rows(event_path)
    traces = rows(trace_path)
    by_seq = {row.get('seq'): row for row in events}
    trace_by_verdict = {row.get('verdict_seq'): row for row in traces}
    errors: list[dict[str, Any]] = []
    normalized: list[dict[str, Any]] = []
    verdicts = [row for row in events if row.get('event') in ('verdict', 'verdict_error')]
    for verdict in verdicts:
        seq = verdict.get('seq')
        request = by_seq.get(verdict.get('request_seq'))
        trace = trace_by_verdict.get(seq)
        if not request or request.get('event') != 'request_received' or not trace:
            errors.append({'verdict_seq': seq, 'reason': 'missing_request_or_trace'})
            continue
        for field in ('client_pid', 'target', 'candidate'):
            if verdict.get(field) != request.get(field) or verdict.get(field) != trace.get(field):
                errors.append({'verdict_seq': seq, 'reason': f'identity_mismatch:{field}'})
        for field in ('decision', 'changed_symbols', 'conflicts', 'leased_symbols'):
            if verdict.get(field) != trace.get(field):
                errors.append({'verdict_seq': seq, 'reason': f'trace_mismatch:{field}'})
        if (verdict.get('event') != trace.get('outcome_event') or
                verdict.get('request_seq') != trace.get('request_seq')):
            errors.append({'verdict_seq': seq, 'reason': 'trace_sequence_or_outcome'})
        for field in ('old_sha256', 'new_sha256'):
            if verdict.get(field) != trace.get(field):
                errors.append({'verdict_seq': seq, 'reason': f'hash_mismatch:{field}'})
        target_name = Path(str(verdict.get('target', ''))).name
        role = target_name.removeprefix('contract-').removesuffix('.py')
        normalized.append({
            'role': role,
            'path': target_name,
            'decision': verdict.get('decision'),
            'status': trace.get('status'),
            'old_sha256': verdict.get('old_sha256'),
            'new_sha256': verdict.get('new_sha256'),
            'changed_symbols': verdict.get('changed_symbols'),
            'conflicts': verdict.get('conflicts'),
            'leased_symbols': verdict.get('leased_symbols'),
            'symbols': request.get('symbols'),
        })
    normalized.sort(key=canonical_hash)
    return {
        'rows': normalized,
        'digest': canonical_hash(normalized),
        'linkage_errors': errors,
        'counts': {
            'events': len(events),
            'requests': sum(row.get('event') == 'request_received' for row in events),
            'verdicts': sum(row.get('event') == 'verdict' for row in events),
            'verdict_errors': sum(row.get('event') == 'verdict_error' for row in events),
            'traces': len(traces),
        },
        'events_sha256': sha(event_path) if event_path.exists() else None,
        'traces_sha256': sha(trace_path) if trace_path.exists() else None,
    }


def make_spec(root: Path, block: int, arm: str, socket_path: Path) -> RunSpec:
    name = f'b{block:02d}-{arm}'
    run_dir = root / 'runs' / name
    workspace = root / 'workspaces' / name
    workspace.mkdir(parents=True)
    (workspace / 'task.txt').write_text('matched live C/D local-process fixture only\n', encoding='utf-8')
    (workspace / 'rejects').mkdir()
    for role in ('A', 'B'):
        target = workspace / f'contract-{role}.py'
        target.write_text(BASE, encoding='utf-8')
        symbol_gate._lease(str(target), owner='owner', symbols='api')
    read_flag = ('--read-observations',) if arm == 'D-read' else ()
    command = (sys.executable, str(FIXTURE), *read_flag)
    gate = (sys.executable, str(ROOT / 'tests' / 'fixtures' / 'fake_common_gate.py'), '--mode', 'accept')
    return RunSpec(
        run_id=name, workspace=workspace, run_dir=run_dir,
        arm='D' if arm.startswith('D') else 'C',
        agent_a_command=command, agent_b_command=command, gate_command=gate,
        agent_a_prompt='Matched fixture role A: execute the frozen write sequence.',
        agent_b_prompt='Matched fixture role B: execute the frozen write sequence.',
        task_id='matched-cd-live-adapter', model_pair='fixture/fixture',
        repeat_block=block, base_revision='fixture-base', random_seed=20261207,
        gate_library=ps.PERSISTENT_SO,
        gate_env={
            'WG_SYMBOL_GATE': '1',
            'WG_SYMBOL_SOCKET': str(socket_path),
            'WG_SYMBOL_DIFF': str(symbol_gate.SYMBOL_DIFF),
        },
        gate_timeout_s=5.0, ready_timeout_s=8.0, run_timeout_s=20.0,
    )


def run_one(root: Path, block: int, arm: str, socket_path: Path) -> dict[str, Any]:
    spec = make_spec(root, block, arm, socket_path)
    runner = MatchedCDRunner(spec, socket_path)
    record = runner.run()
    channel = json.loads((spec.run_dir / 'cd-channel.json').read_text(encoding='utf-8'))
    result = {'spec': spec, 'runner': runner, 'record': record, 'channel': channel, 'label': arm}
    result['mechanism'] = normalise_mechanism(result)
    return result


def observation_accounting(run: dict[str, Any]) -> dict[str, Any]:
    run_dir = run['spec'].run_dir
    read: list[dict[str, Any]] = []
    uptake: list[dict[str, Any]] = []
    for role in ('A', 'B'):
        read.extend(rows(run_dir / f'observation-read-{role}.jsonl'))
        uptake.extend(rows(run_dir / f'observation-uptake-{role}.jsonl'))
    observation_path = run_dir / 'observations.jsonl'
    observations = rows(observation_path)
    observation_text = observation_path.read_text(encoding='utf-8') if observation_path.exists() else ''
    return {
        'observations': len(observations),
        'exposed': len(rows(run_dir / 'observation-exposures.jsonl')),
        'actual_read': len(read),
        'behavior_uptake': len(uptake),
        'outcomes': [row.get('outcome_class') for row in observations],
        'whitelist_ok': all(
            value not in observation_text
            for value in ('/home/user', 'cfs-shadow', 'client_pid')),
    }


def environment_diff(left: dict[str, Any], right: dict[str, Any]) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for role in ('A', 'B'):
        a = left['runner'].agent_environments.get(role, {})
        b = right['runner'].agent_environments.get(role, {})
        result[role] = sorted(key for key in set(a) | set(b) if a.get(key) != b.get(key))
    return result


def mediation_template_hash(run: dict[str, Any], role: str) -> str:
    """Hash mechanism configuration after replacing only run-scoped path roots."""
    spec = run['spec']
    env = run['runner'].agent_environments[role]
    selected = {
        key: value for key, value in env.items()
        if key == 'LD_PRELOAD' or key.startswith('WG_SYMBOL_') or
        key in ('WG_AGENT', 'WG_LEASES', 'WG_REJECT_DIR', 'WG_LOG')
    }
    template = {
        key: value.replace(str(spec.workspace), '${WORKSPACE}').replace(str(spec.run_dir), '${RUN_DIR}')
        for key, value in selected.items()
    }
    return canonical_hash(template)


def config_equivalent(block_runs: dict[str, dict[str, Any]]) -> tuple[bool, dict[str, Any]]:
    records = [block_runs[arm]['record'] for arm in ARMS]
    gate_env = {record['gate_environment_sha256'] for record in records}
    gate_lib = {record['gate_library_sha256'] for record in records}
    per_role = {
        role: {mediation_template_hash(block_runs[arm], role) for arm in ARMS}
        for role in ('A', 'B')
    }
    diffs = {
        'C-vs-D-no-read': environment_diff(block_runs['C'], block_runs['D-no-read']),
        'C-vs-D-read': environment_diff(block_runs['C'], block_runs['D-read']),
    }
    diff_ok = all(set(keys) <= ALLOWED_ENV_DIFF for pair in diffs.values() for keys in pair.values())
    same_commands = all(
        block_runs['C']['spec'].agent_a_command == block_runs['D-no-read']['spec'].agent_a_command and
        block_runs['C']['spec'].agent_b_command == block_runs['D-no-read']['spec'].agent_b_command
        for _ in (0,))
    ok = (len(gate_env) == len(gate_lib) == 1 and all(len(values) == 1 for values in per_role.values())
          and diff_ok and same_commands)
    return ok, {
        'gate_environment_hashes': sorted(gate_env), 'gate_library_hashes': sorted(gate_lib),
        'mediation_template_role_hashes': {role: sorted(values) for role, values in per_role.items()},
        'environment_diff_keys': diffs, 'C_D_no_read_commands_equal': same_commands,
    }


def run_validation(out: Path, blocks: int = 12, seed: int = 20261207) -> dict[str, Any]:
    out = out.resolve()
    if blocks < 1 or seed != 20261207:
        raise ValueError('matched validation requires blocks>=1 and fixed seed=20261207')
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f'refusing to overwrite non-empty C/D validation: {out}')
    out.mkdir(parents=True, exist_ok=True)
    blocks_data: list[dict[str, Any]] = []
    for block in range(blocks):
        order = list(ARMS)
        random.Random(seed + block).shuffle(order)
        socket_path = live_socket_path(f'matched-cd-{block:02d}', 'shared')
        block_runs = {arm: run_one(out, block, arm, socket_path) for arm in order}
        blocks_data.append({'block': block, 'order': order, 'socket_path': socket_path, 'runs': block_runs})

    checks: list[dict[str, Any]] = []
    expected = expected_verdicts()
    all_normalized: list[list[dict[str, Any]]] = []
    run_summaries: list[dict[str, Any]] = []
    normalized_export = (out / 'mechanism-normalized.jsonl').open('w', encoding='utf-8')
    try:
        for item in blocks_data:
            block = item['block']
            br = item['runs']
            prefix = f'b{block:02d}'
            records = [br[arm]['record'] for arm in ARMS]
            channels = [br[arm]['channel'] for arm in ARMS]
            status_ok = all(
                record['status'] == 'adapter_completed' and record['cir'] is None and
                all(record['real_agent_results'].get(key) is None for key in RESULT_KEYS) and
                channel['schema'] == CD_CHANNEL_SCHEMA and channel['channel_errors'] == [] and
                channel['socket_left_after_stop'] is False
                for record, channel in zip(records, channels))
            check(checks, f'{prefix}:status-null-and-cleanup', status_ok,
                  {arm: {'status': br[arm]['record']['status'],
                         'failure_class': br[arm]['record'].get('failure_class'),
                         'channel_errors': br[arm]['channel']['channel_errors'],
                         'socket_left': br[arm]['channel']['socket_left_after_stop']} for arm in ARMS})

            config_ok, config_detail = config_equivalent(br)
            check(checks, f'{prefix}:matched-gate-and-environment', config_ok, config_detail)

            mechanism_ok = all(
                br[arm]['mechanism']['rows'] == expected and
                br[arm]['mechanism']['linkage_errors'] == [] and
                br[arm]['mechanism']['counts'] == {
                    'events': 6, 'requests': 3, 'verdicts': 3, 'verdict_errors': 0, 'traces': 3}
                for arm in ARMS)
            check(checks, f'{prefix}:six-events-three-linked-verdicts-and-exact-semantics', mechanism_ok,
                  {arm: {'counts': br[arm]['mechanism']['counts'],
                         'errors': br[arm]['mechanism']['linkage_errors'],
                         'digest': br[arm]['mechanism']['digest']} for arm in ARMS})
            check(checks, f'{prefix}:C-equals-D-no-read',
                  br['C']['mechanism']['rows'] == br['D-no-read']['mechanism']['rows'])
            check(checks, f'{prefix}:C-equals-D-read',
                  br['C']['mechanism']['rows'] == br['D-read']['mechanism']['rows'])
            final_hashes = {
                arm: {role: br[arm]['record']['agents'][role]['target_sha256_at_exit'] for role in ('A', 'B')}
                for arm in ARMS}
            check(checks, f'{prefix}:final-target-hashes-match',
                  final_hashes['C'] == final_hashes['D-no-read'] == final_hashes['D-read'], final_hashes)

            accounting = {arm: observation_accounting(br[arm]) for arm in ARMS}
            check(checks, f'{prefix}:C-has-no-observation-and-D-no-read-has-zero-uptake',
                  accounting['C'] == {'observations': 0, 'exposed': 0, 'actual_read': 0,
                                      'behavior_uptake': 0, 'outcomes': [], 'whitelist_ok': True} and
                  accounting['D-no-read']['observations'] == 3 and
                  accounting['D-no-read']['exposed'] == 3 and
                  accounting['D-no-read']['actual_read'] == 0 and
                  accounting['D-no-read']['behavior_uptake'] == 0 and
                  accounting['D-no-read']['whitelist_ok'], accounting)
            check(checks, f'{prefix}:D-read-has-three-exposures-two-reads-two-uptakes',
                  accounting['D-read']['observations'] == 3 and
                  accounting['D-read']['exposed'] == 3 and
                  accounting['D-read']['actual_read'] == 2 and
                  accounting['D-read']['behavior_uptake'] == 2 and
                  accounting['D-read']['whitelist_ok'] and
                  sorted(accounting['D-read']['outcomes']) == ['admitted', 'admitted', 'contract_refusal'],
                  accounting['D-read'])

            for arm in ARMS:
                run = br[arm]
                mechanism = run['mechanism']
                all_normalized.append(mechanism['rows'])
                normalized_export.write(json.dumps({
                    'block': block, 'arm': arm, 'run_id': run['spec'].run_id,
                    'digest': mechanism['digest'], 'rows': mechanism['rows'],
                }, sort_keys=True) + '\n')
                run_summaries.append({
                    'block': block, 'arm': arm, 'run_id': run['spec'].run_id,
                    'status': run['record']['status'], 'CIR': run['record']['cir'],
                    'run_json_sha256': sha(run['spec'].run_dir / 'run.json'),
                    'channel_json_sha256': sha(run['spec'].run_dir / 'cd-channel.json'),
                    'events_sha256': mechanism['events_sha256'],
                    'traces_sha256': mechanism['traces_sha256'],
                    'normalized_digest': mechanism['digest'],
                    'observation_accounting': accounting[arm],
                })
    finally:
        normalized_export.close()

    all_runs = [run for item in blocks_data for run in item['runs'].values()]
    check(checks, 'global:common-gate-blind-and-accepted',
          all(run['record'].get('adapter_gate_accept') is True and
              run['record'].get('common_gate', {}).get('forbidden_arm_or_mediation_env_names') == []
              for run in all_runs))
    check(checks, 'global:repeatability-across-all-blocks-and-arms',
          all(value == expected for value in all_normalized) and len(all_normalized) == blocks * 3)
    check(checks, 'global:WGA1-flags-and-six-event-accounting',
          all((stats := run['channel']['mechanism_server']['audit_stats']) is not None and
              stats['events'] == 6 and stats['write_calls'] >= 6 and
              stats['o_append_at_init'] and stats['o_append_at_close'] and
              stats['cloexec_at_init'] and stats['cloexec_at_close'] and
              stats['userspace_buffering'] is False and stats['fsync_per_event'] is False and
              run['channel']['mechanism_server']['ready']['audit_mode'] ==
              'wga1-preopened-oappend-oswrite-v1' for run in all_runs))
    check(checks, 'global:D-read-retry-follows-actual-read',
          all((behavior := item['runs']['D-read']['record']['agents']['B']['live_behavior']) and
              behavior['retry_start_monotonic_ns'] > behavior['read_monotonic_ns'] and
              behavior['retry_errno'] is None for item in blocks_data))
    check(checks, 'global:observation-exposure-fields-unmutated',
          all(row['exposure'] == {'exposed': True, 'read': None, 'behavior_uptake': None}
              for item in blocks_data for arm in ('D-no-read', 'D-read')
              for row in rows(item['runs'][arm]['spec'].run_dir / 'observations.jsonl')))

    metadata = {
        'matched_runner_sha256': sha(ROOT / 'pipeline' / 'agent_channel_cd.py'),
        'validation_sha256': sha(Path(__file__).resolve()),
        'fixture_sha256': sha(FIXTURE),
        'frozen_base_runner_sha256': sha(ROOT / 'pipeline' / 'confirmatory_runner.py'),
        'frozen_contract_adapter_sha256': sha(ROOT / 'pipeline' / 'agent_channel_adapters.py'),
        'frozen_live_runner_sha256': sha(ROOT / 'pipeline' / 'agent_channel_live.py'),
        'frozen_live_fixture_sha256': sha(ROOT / 'tests' / 'fixtures' / 'live_agent_adapter.py'),
        'append_server_sha256': sha(ROOT / 'pipeline' / 'verdict_audit_append.py'),
        'persistent_so_sha256': sha(ps.PERSISTENT_SO),
        'python': sys.version, 'pid': os.getpid(), 'seed': seed, 'blocks': blocks,
    }
    check(checks, 'global:v027-frozen-files-byte-identical',
          all(metadata[key] == value for key, value in EXPECTED_FROZEN.items()), EXPECTED_FROZEN)

    passed = sum(row['passed'] for row in checks)
    d_read_accounting = [observation_accounting(item['runs']['D-read']) for item in blocks_data]
    d_no_read_accounting = [observation_accounting(item['runs']['D-no-read']) for item in blocks_data]
    report = {
        'schema': 'agent-channel-cd-equivalence-validation-v1',
        'metadata': metadata,
        'evidence_tier': 'matched-live-local-process-adapter-plus-real-WGA1-mechanism; no LLM agents',
        'configuration': {
            'blocks': blocks, 'arms_per_block': list(ARMS), 'seed': seed,
            'order_randomization': 'Random(seed+block).shuffle',
            'normalization_excludes_only_after_linkage': [
                'client_pid', 'absolute_target_and_candidate_paths', 'sequence_numbers',
                'monotonic_and_elapsed_times', 'concurrent_event_order'],
            'compared_semantics': [
                'role_and_target_name', 'decision_and_errno_status', 'old_and_new_sha256',
                'changed_symbols', 'conflicts', 'leased_symbols', 'request_symbols',
                'request_verdict_trace_identity'],
        },
        'totals': {
            'blocks': blocks, 'runs': len(all_runs), 'agent_processes': len(all_runs) * 2,
            'source_events': sum(run['mechanism']['counts']['events'] for run in all_runs),
            'verdicts': sum(run['mechanism']['counts']['verdicts'] for run in all_runs),
            'traces': sum(run['mechanism']['counts']['traces'] for run in all_runs),
            'matched_C_D_comparisons': blocks * 2,
            'mechanism_mismatches': sum(value != expected for value in all_normalized),
            'D_observations': sum(value['observations'] for value in d_read_accounting + d_no_read_accounting),
            'D_read_actual_reads': sum(value['actual_read'] for value in d_read_accounting),
            'D_read_behavior_uptake': sum(value['behavior_uptake'] for value in d_read_accounting),
            'D_no_read_actual_reads': sum(value['actual_read'] for value in d_no_read_accounting),
            'D_no_read_behavior_uptake': sum(value['behavior_uptake'] for value in d_no_read_accounting),
        },
        'block_orders': [{'block': item['block'], 'order': item['order']} for item in blocks_data],
        'runs': run_summaries,
        'checks': checks,
        'check_counts': {'passed': passed, 'total': len(checks)},
        'all_checks': passed == len(checks),
        'real_agent_results': {key: None for key in RESULT_KEYS},
        'real_agent_cost_results': {
            'wall': None, 'tail': None, 'throughput': None, 'tokens': None},
        'execution_readiness': {
            'matched_live_C_D_adapter': True,
            'mechanism_equivalence_for_deterministic_fixture': passed == len(checks),
            'confirmatory_execution_ready': False,
            'remaining_blockers': [
                'model_credentials', 'container_runtime',
                'formal_task_admission', 'real_agent_execution'],
        },
    }
    (out / 'validation.json').write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, default=ROOT / 'results' / 'agent_channel_cd_equivalence')
    parser.add_argument('--blocks', type=int, default=12)
    parser.add_argument('--seed', type=int, default=20261207)
    args = parser.parse_args()
    report = run_validation(args.out, blocks=args.blocks, seed=args.seed)
    print(json.dumps({
        'all_checks': report['all_checks'], 'check_counts': report['check_counts'],
        'totals': report['totals'], 'real_agent_results': report['real_agent_results'],
        'real_agent_cost_results': report['real_agent_cost_results'],
        'execution_readiness': report['execution_readiness'], 'out': str(args.out.resolve()),
    }, ensure_ascii=False, indent=2))
    if not report['all_checks']:
        for row in report['checks']:
            if not row['passed']:
                print(json.dumps(row, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(1)


if __name__ == '__main__':
    main()
