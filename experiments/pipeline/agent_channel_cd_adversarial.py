"""Matched C/D adversarial mechanism-equivalence validation.

Twelve randomized blocks cover stale OCC, ordered concurrent close, TTL expiry
and verdict-error streams. C, D-no-read and D-posthoc-read execute identical
scenario writes. Local OCC errno and fixture behavior are compared separately
from server verdicts and observations. No LLM/CIR/task-success claim is made.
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
    from .agent_channel_cd_validation import (
        EXPECTED_FROZEN, config_equivalent, observation_accounting,
    )
    from .agent_channel_live import live_socket_path
    from .confirmatory_runner import RESULT_KEYS, RunSpec, canonical_hash
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from pipeline import symbol_gate
    from pipeline import persistent_symbol as ps
    from pipeline.agent_channel_cd import CD_CHANNEL_SCHEMA, MatchedCDRunner
    from pipeline.agent_channel_cd_validation import (
        EXPECTED_FROZEN, config_equivalent, observation_accounting,
    )
    from pipeline.agent_channel_live import live_socket_path
    from pipeline.confirmatory_runner import RESULT_KEYS, RunSpec, canonical_hash

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'tests' / 'fixtures' / 'matched_cd_adversarial_adapter.py'
from tests.fixtures.matched_cd_adversarial_adapter import (
    BASE, CONFLICT, OCC_FRESH, OCC_RETRY, OCC_STALE, SCENARIOS,
    TTL_EARLY_A, TTL_LATE_A, TTL_LATE_B, TTL_SECONDS, TTL_SLEEP_S,
    VERDICT_COMPAT, VERDICT_RETRY, concurrent_candidate, concurrent_retry_text,
)

ARMS = ('C', 'D-no-read', 'D-read')
FIXED_SEED = 20261207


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


def scenario_for_block(block: int) -> str:
    return SCENARIOS[block % len(SCENARIOS)]


def order_for_block(block: int) -> str:
    return 'AB' if (block // len(SCENARIOS)) % 2 == 0 else 'BA'


def semantic_row(role: str, path: str, outcome: str, decision: str, status: int,
                 old: str | None, new: str | None, changed: list[str] | None = None,
                 conflicts: list[str] | None = None, leased: list[str] | None = None,
                 symbols: str = 'api', error_type: str | None = None) -> dict[str, Any]:
    return {
        'role': role, 'path': path, 'outcome': outcome, 'decision': decision,
        'status': status, 'old_sha256': old, 'new_sha256': new,
        'changed_symbols': changed or [], 'conflicts': conflicts or [],
        'leased_symbols': leased or [], 'symbols': symbols, 'error_type': error_type,
    }


def expected_verdicts(scenario: str, close_order: str = 'AB') -> list[dict[str, Any]]:
    base_hash = text_sha(BASE)
    values: list[dict[str, Any]] = []
    if scenario == 'stale_occ':
        for role in ('A', 'B'):
            path = f'contract-{role}.py'
            values.extend([
                semantic_row(role, path, 'verdict', 'admit', 0, base_hash, text_sha(OCC_FRESH), leased=['api']),
                semantic_row(role, path, 'verdict', 'admit', 0, text_sha(OCC_FRESH), text_sha(OCC_RETRY), leased=['api']),
            ])
    elif scenario == 'concurrent_close':
        first, second = close_order[0], close_order[1]
        first_text = concurrent_candidate(first)
        final_text = first_text + concurrent_retry_text(second)
        values.extend([
            semantic_row(first, 'contract-shared.py', 'verdict', 'admit', 0,
                         base_hash, text_sha(first_text), leased=['api']),
            semantic_row(second, 'contract-shared.py', 'verdict', 'admit', 0,
                         text_sha(first_text), text_sha(final_text), leased=['api']),
        ])
    elif scenario == 'ttl':
        values.extend([
            semantic_row('A', 'contract-A.py', 'verdict', 'admit', 0,
                         base_hash, text_sha(TTL_EARLY_A), leased=['api']),
            semantic_row('B', 'contract-B.py', 'verdict', 'deny', 13,
                         base_hash, text_sha(CONFLICT), ['api'], ['api'], ['api']),
        ])
    elif scenario == 'verdict_error':
        for role in ('A', 'B'):
            path = f'contract-{role}.py'
            values.extend([
                semantic_row(role, path, 'verdict', 'admit', 0,
                             base_hash, text_sha(VERDICT_COMPAT), leased=['api']),
                semantic_row(role, path, 'verdict_error', 'deny', 2, None, None,
                             error_type='SyntaxError'),
                semantic_row(role, path, 'verdict', 'deny', 13,
                             text_sha(VERDICT_COMPAT), text_sha(CONFLICT), ['api'], ['api'], ['api']),
                semantic_row(role, path, 'verdict', 'admit', 0,
                             text_sha(VERDICT_COMPAT), text_sha(VERDICT_RETRY), leased=['api']),
            ])
    else:
        raise ValueError(f'unknown scenario: {scenario}')
    return sorted(values, key=canonical_hash)


def expected_counts(scenario: str) -> dict[str, int]:
    normal = {'stale_occ': 4, 'concurrent_close': 2, 'ttl': 2, 'verdict_error': 6}[scenario]
    errors = 2 if scenario == 'verdict_error' else 0
    requests = normal + errors
    return {
        'events': requests * 2, 'requests': requests, 'verdicts': normal,
        'verdict_errors': errors, 'traces': requests, 'response_errors': 0,
    }


def expected_behavior(scenario: str, close_order: str = 'AB') -> dict[str, dict[str, Any]]:
    if scenario == 'stale_occ':
        return {role: {
            'scenario': scenario, 'fresh_close_errno': None, 'stale_close_errno': 11,
            'retry_close_errno': None, 'stale_candidate_sha256': text_sha(OCC_STALE),
            'stale_candidate_committed': False, 'final_sha256': text_sha(OCC_RETRY),
        } for role in ('A', 'B')}
    if scenario == 'concurrent_close':
        first, second = close_order[0], close_order[1]
        final = concurrent_candidate(first) + concurrent_retry_text(second)
        return {role: {
            'scenario': scenario, 'close_order': close_order,
            'initial_close_errno': None if role == first else 11,
            'retry_attempted': role == second, 'retry_close_errno': None,
            'initial_candidate_sha256': text_sha(concurrent_candidate(role)),
            'final_sha256': text_sha(final),
        } for role in ('A', 'B')}
    if scenario == 'ttl':
        return {role: {
            'scenario': scenario, 'ttl_seconds': TTL_SECONDS, 'late_after_seconds': TTL_SLEEP_S,
            'early_errno': None if role == 'A' else 13, 'late_errno': None,
            'early_target_sha256': text_sha(TTL_EARLY_A if role == 'A' else BASE),
            'final_sha256': text_sha(TTL_LATE_A if role == 'A' else TTL_LATE_B),
        } for role in ('A', 'B')}
    if scenario == 'verdict_error':
        return {role: {
            'scenario': scenario, 'compatible_close_errno': None,
            'error_response_status': 2, 'error_response_decision': 'deny',
            'error_type': 'SyntaxError', 'target_unchanged_by_error': True,
            'conflict_close_errno': 13, 'retry_close_errno': None,
            'final_sha256': text_sha(VERDICT_RETRY),
        } for role in ('A', 'B')}
    raise ValueError(scenario)


def normalise_mechanism(run: dict[str, Any]) -> dict[str, Any]:
    mechanism = run['spec'].run_dir / 'mechanism'
    event_path = mechanism / 'matched-events-00.jsonl'
    trace_path = mechanism / 'matched-stages-00.jsonl'
    events = rows(event_path)
    traces = rows(trace_path)
    by_seq = {row.get('seq'): row for row in events}
    trace_by_verdict = {row.get('verdict_seq'): row for row in traces}
    pid_role = {process.pid: role for role, process in run['runner'].processes.items()}
    errors: list[dict[str, Any]] = []
    normalized: list[dict[str, Any]] = []
    for verdict in [row for row in events if row.get('event') in ('verdict', 'verdict_error')]:
        seq = verdict.get('seq')
        request = by_seq.get(verdict.get('request_seq'))
        trace = trace_by_verdict.get(seq)
        if not request or request.get('event') != 'request_received' or not trace:
            errors.append({'verdict_seq': seq, 'reason': 'missing_request_or_trace'})
            continue
        is_error = verdict.get('event') == 'verdict_error'
        for field in ('client_pid', 'target', 'candidate'):
            verdict_value = verdict.get(field)
            missing_error_identity = is_error and field in ('target', 'candidate') and field not in verdict
            if ((not missing_error_identity and verdict_value != request.get(field)) or
                    trace.get(field) != request.get(field)):
                errors.append({'verdict_seq': seq, 'reason': f'identity_mismatch:{field}'})
        for field in ('decision', 'changed_symbols', 'conflicts', 'leased_symbols'):
            expected_value = [] if is_error and field != 'decision' else verdict.get(field)
            if trace.get(field, expected_value) != expected_value:
                errors.append({'verdict_seq': seq, 'reason': f'trace_mismatch:{field}'})
        if (verdict.get('event') != trace.get('outcome_event') or
                verdict.get('request_seq') != trace.get('request_seq')):
            errors.append({'verdict_seq': seq, 'reason': 'trace_sequence_or_outcome'})
        for field in ('old_sha256', 'new_sha256'):
            if verdict.get(field) != trace.get(field):
                errors.append({'verdict_seq': seq, 'reason': f'hash_mismatch:{field}'})
        role = pid_role.get(verdict.get('client_pid'), 'UNMAPPED')
        raw_error = verdict.get('error')
        normalized.append({
            'role': role, 'path': Path(str(request.get('target', ''))).name,
            'outcome': verdict.get('event'), 'decision': verdict.get('decision'),
            'status': trace.get('status'), 'old_sha256': verdict.get('old_sha256'),
            'new_sha256': verdict.get('new_sha256'),
            'changed_symbols': verdict.get('changed_symbols', []),
            'conflicts': verdict.get('conflicts', []),
            'leased_symbols': verdict.get('leased_symbols', []),
            'symbols': request.get('symbols'),
            'error_type': raw_error.split(':', 1)[0] if isinstance(raw_error, str) and ':' in raw_error else None,
        })
    normalized.sort(key=canonical_hash)
    return {
        'rows': normalized, 'digest': canonical_hash(normalized), 'linkage_errors': errors,
        'counts': {
            'events': len(events),
            'requests': sum(row.get('event') == 'request_received' for row in events),
            'verdicts': sum(row.get('event') == 'verdict' for row in events),
            'verdict_errors': sum(row.get('event') == 'verdict_error' for row in events),
            'traces': len(traces),
            'response_errors': sum(row.get('event') == 'response_error' for row in events),
        },
        'events_sha256': sha(event_path) if event_path.exists() else None,
        'traces_sha256': sha(trace_path) if trace_path.exists() else None,
    }


def make_spec(root: Path, block: int, scenario: str, arm: str,
              socket_path: Path, close_order: str) -> RunSpec:
    name = f'b{block:02d}-{scenario}-{arm}'
    run_dir = root / 'runs' / name
    workspace = root / 'workspaces' / name
    workspace.mkdir(parents=True)
    (workspace / 'task.txt').write_text('adversarial matched C/D local-process fixture only\n', encoding='utf-8')
    (workspace / 'rejects').mkdir()
    if scenario == 'concurrent_close':
        target = workspace / 'contract-shared.py'
        target.write_text(BASE, encoding='utf-8')
        symbol_gate._lease(str(target), owner='owner', symbols='api')
    else:
        for role in ('A', 'B'):
            target = workspace / f'contract-{role}.py'
            target.write_text(BASE, encoding='utf-8')
            if scenario != 'ttl':
                symbol_gate._lease(str(target), owner='owner', symbols='api')
    read_flag = ('--read-observations',) if arm == 'D-read' else ()
    command = (sys.executable, str(FIXTURE), '--scenario', scenario,
               '--close-order', close_order, *read_flag)
    gate = (sys.executable, str(ROOT / 'tests' / 'fixtures' / 'fake_common_gate.py'), '--mode', 'accept')
    return RunSpec(
        run_id=name, workspace=workspace, run_dir=run_dir,
        arm='D' if arm.startswith('D') else 'C',
        agent_a_command=command, agent_b_command=command, gate_command=gate,
        agent_a_prompt=f'Adversarial fixture role A: execute {scenario} writes.',
        agent_b_prompt=f'Adversarial fixture role B: execute {scenario} writes.',
        task_id=f'adversarial-cd-{scenario}', model_pair='fixture/fixture',
        repeat_block=block, base_revision='fixture-base', random_seed=FIXED_SEED,
        gate_library=ps.PERSISTENT_SO,
        gate_env={
            'WG_SYMBOL_GATE': '1', 'WG_SYMBOL_SOCKET': str(socket_path),
            'WG_SYMBOL_DIFF': str(symbol_gate.SYMBOL_DIFF),
        },
        gate_timeout_s=5.0, ready_timeout_s=8.0, run_timeout_s=25.0,
    )


def run_one(root: Path, block: int, scenario: str, arm: str,
            socket_path: Path, close_order: str) -> dict[str, Any]:
    spec = make_spec(root, block, scenario, arm, socket_path, close_order)
    runner = MatchedCDRunner(spec, socket_path)
    record = runner.run()
    channel = json.loads((spec.run_dir / 'cd-channel.json').read_text(encoding='utf-8'))
    result = {
        'spec': spec, 'runner': runner, 'record': record, 'channel': channel,
        'label': arm, 'scenario': scenario, 'close_order': close_order,
    }
    result['mechanism'] = normalise_mechanism(result)
    return result


def expected_observation_outcomes(scenario: str) -> list[str]:
    return {
        'stale_occ': ['admitted'] * 4,
        'concurrent_close': ['admitted'] * 2,
        'ttl': ['admitted', 'contract_refusal'],
        'verdict_error': ['admitted'] * 4 + ['contract_refusal'] * 2 + ['verdict_error'] * 2,
    }[scenario]


def run_validation(out: Path, blocks: int = 12, seed: int = FIXED_SEED) -> dict[str, Any]:
    out = out.resolve()
    if blocks != 12 or seed != FIXED_SEED:
        raise ValueError(f'adversarial validation freezes blocks=12 and seed={FIXED_SEED}')
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f'refusing to overwrite non-empty adversarial validation: {out}')
    out.mkdir(parents=True, exist_ok=True)
    blocks_data: list[dict[str, Any]] = []
    for block in range(blocks):
        scenario = scenario_for_block(block)
        close_order = order_for_block(block)
        order = list(ARMS)
        random.Random(seed + block).shuffle(order)
        socket_path = live_socket_path(f'adversarial-cd-{block:02d}', 'shared')
        block_runs = {
            arm: run_one(out, block, scenario, arm, socket_path, close_order)
            for arm in order
        }
        blocks_data.append({
            'block': block, 'scenario': scenario, 'close_order': close_order,
            'order': order, 'socket_path': socket_path, 'runs': block_runs,
        })

    checks: list[dict[str, Any]] = []
    run_summaries: list[dict[str, Any]] = []
    all_normalized: list[list[dict[str, Any]]] = []
    normalized_export = (out / 'mechanism-normalized.jsonl').open('w', encoding='utf-8')
    try:
        for item in blocks_data:
            block, scenario, close_order = item['block'], item['scenario'], item['close_order']
            br = item['runs']
            prefix = f'b{block:02d}-{scenario}'
            expected = expected_verdicts(scenario, close_order)
            expected_semantic_counts = expected_counts(scenario)
            behavior_expected = expected_behavior(scenario, close_order)
            records = [br[arm]['record'] for arm in ARMS]
            channels = [br[arm]['channel'] for arm in ARMS]
            check(checks, f'{prefix}:status-null-and-cleanup', all(
                record['status'] == 'adapter_completed' and record['cir'] is None and
                all(record['real_agent_results'].get(key) is None for key in RESULT_KEYS) and
                channel['schema'] == CD_CHANNEL_SCHEMA and channel['channel_errors'] == [] and
                channel['socket_left_after_stop'] is False
                for record, channel in zip(records, channels)),
                {arm: {'status': br[arm]['record']['status'],
                       'failure_class': br[arm]['record'].get('failure_class'),
                       'channel_errors': br[arm]['channel']['channel_errors']} for arm in ARMS})

            config_ok, config_detail = config_equivalent(br)
            check(checks, f'{prefix}:matched-gate-and-environment', config_ok, config_detail)
            check(checks, f'{prefix}:linked-request-verdict-trace-and-exact-semantics', all(
                br[arm]['mechanism']['rows'] == expected and
                br[arm]['mechanism']['linkage_errors'] == [] and
                br[arm]['mechanism']['counts'] == expected_semantic_counts for arm in ARMS),
                {arm: {'counts': br[arm]['mechanism']['counts'],
                       'errors': br[arm]['mechanism']['linkage_errors'],
                       'digest': br[arm]['mechanism']['digest']} for arm in ARMS})
            check(checks, f'{prefix}:C-equals-D-no-read',
                  br['C']['mechanism']['rows'] == br['D-no-read']['mechanism']['rows'])
            check(checks, f'{prefix}:C-equals-D-posthoc-read',
                  br['C']['mechanism']['rows'] == br['D-read']['mechanism']['rows'])

            behavior_actual = {
                arm: {role: br[arm]['record'].get('agents', {}).get(role, {}).get('scenario_result')
                      for role in ('A', 'B')}
                for arm in ARMS
            }
            check(checks, f'{prefix}:expected-local-errno-behavior-and-final-hashes',
                  all(behavior_actual[arm] == behavior_expected for arm in ARMS), behavior_actual)
            check(checks, f'{prefix}:C-D-local-behavior-equivalent',
                  behavior_actual['C'] == behavior_actual['D-no-read'] == behavior_actual['D-read'])

            accounting = {arm: observation_accounting(br[arm]) for arm in ARMS}
            outcome_count = len(expected_observation_outcomes(scenario))
            c_zero = {'observations': 0, 'exposed': 0, 'actual_read': 0,
                      'behavior_uptake': 0, 'outcomes': [], 'whitelist_ok': True}
            check(checks, f'{prefix}:C-zero-and-D-no-read-zero-uptake',
                  accounting['C'] == c_zero and
                  accounting['D-no-read']['observations'] == outcome_count and
                  accounting['D-no-read']['exposed'] == outcome_count and
                  accounting['D-no-read']['actual_read'] == 0 and
                  accounting['D-no-read']['behavior_uptake'] == 0 and
                  accounting['D-no-read']['whitelist_ok'], accounting)
            check(checks, f'{prefix}:D-posthoc-read-count-outcomes-and-whitelist',
                  accounting['D-read']['observations'] == outcome_count and
                  accounting['D-read']['exposed'] == outcome_count and
                  accounting['D-read']['actual_read'] == outcome_count and
                  accounting['D-read']['behavior_uptake'] == outcome_count and
                  accounting['D-read']['whitelist_ok'] and
                  sorted(accounting['D-read']['outcomes']) == sorted(expected_observation_outcomes(scenario)),
                  accounting['D-read'])
            posthoc_ok = True
            for arm in ARMS:
                for role in ('A', 'B'):
                    behavior = br[arm]['record'].get('agents', {}).get(role, {}).get('live_behavior', {})
                    expected_reads = outcome_count // 2 if arm == 'D-read' else 0
                    read_times = behavior.get('read_monotonic_ns', [])
                    posthoc_ok = posthoc_ok and behavior.get('all_reads_posthoc') is True and len(read_times) == expected_reads
                    if arm == 'D-read':
                        posthoc_ok = posthoc_ok and all(
                            value >= behavior.get('final_write_monotonic_ns', -1) for value in read_times)
            check(checks, f'{prefix}:all-reads-are-posthoc', posthoc_ok)

            for arm in ARMS:
                run = br[arm]
                mechanism = run['mechanism']
                all_normalized.append(mechanism['rows'])
                normalized_export.write(json.dumps({
                    'block': block, 'scenario': scenario, 'close_order': close_order,
                    'arm': arm, 'run_id': run['spec'].run_id,
                    'digest': mechanism['digest'], 'rows': mechanism['rows'],
                }, sort_keys=True) + '\n')
                run_summaries.append({
                    'block': block, 'scenario': scenario, 'close_order': close_order,
                    'arm': arm, 'run_id': run['spec'].run_id,
                    'status': run['record']['status'], 'CIR': run['record']['cir'],
                    'run_json_sha256': sha(run['spec'].run_dir / 'run.json'),
                    'channel_json_sha256': sha(run['spec'].run_dir / 'cd-channel.json'),
                    'events_sha256': mechanism['events_sha256'],
                    'traces_sha256': mechanism['traces_sha256'],
                    'normalized_digest': mechanism['digest'],
                    'behavior_digest': canonical_hash(behavior_actual[arm]),
                    'observation_accounting': accounting[arm],
                })
    finally:
        normalized_export.close()

    all_runs = [run for item in blocks_data for run in item['runs'].values()]
    check(checks, 'global:common-gate-blind-and-accepted', all(
        run['record'].get('adapter_gate_accept') is True and
        run['record'].get('common_gate', {}).get('forbidden_arm_or_mediation_env_names') == []
        for run in all_runs))
    check(checks, 'global:scenario-coverage-and-close-orders',
          {name: sum(item['scenario'] == name for item in blocks_data) for name in SCENARIOS} ==
          {name: 3 for name in SCENARIOS} and
          [item['close_order'] for item in blocks_data if item['scenario'] == 'concurrent_close'] == ['AB', 'BA', 'AB'])
    check(checks, 'global:WGA1-flags-and-event-accounting', all(
        (stats := run['channel']['mechanism_server']['audit_stats']) is not None and
        stats['events'] == run['mechanism']['counts']['events'] and
        stats['write_calls'] >= stats['events'] and
        stats['o_append_at_init'] and stats['o_append_at_close'] and
        stats['cloexec_at_init'] and stats['cloexec_at_close'] and
        stats['userspace_buffering'] is False and stats['fsync_per_event'] is False and
        run['channel']['mechanism_server']['ready']['audit_mode'] ==
        'wga1-preopened-oappend-oswrite-v1' for run in all_runs))
    check(checks, 'global:observation-exposure-fields-unmutated', all(
        row['exposure'] == {'exposed': True, 'read': None, 'behavior_uptake': None}
        for item in blocks_data for arm in ('D-no-read', 'D-read')
        for row in rows(item['runs'][arm]['spec'].run_dir / 'observations.jsonl')))
    check(checks, 'global:posthoc-uptake-is-explicit-no-behavior-change', all(
        row.get('behavior_uptake') == 'no_behavior_change'
        for item in blocks_data for role in ('A', 'B')
        for row in rows(item['runs']['D-read']['spec'].run_dir / f'observation-uptake-{role}.jsonl')))

    metadata = {
        'matched_runner_sha256': sha(ROOT / 'pipeline' / 'agent_channel_cd.py'),
        'validation_sha256': sha(Path(__file__).resolve()),
        'base_validation_helper_sha256': sha(ROOT / 'pipeline' / 'agent_channel_cd_validation.py'),
        'fixture_sha256': sha(FIXTURE),
        'frozen_base_runner_sha256': sha(ROOT / 'pipeline' / 'confirmatory_runner.py'),
        'frozen_contract_adapter_sha256': sha(ROOT / 'pipeline' / 'agent_channel_adapters.py'),
        'frozen_live_runner_sha256': sha(ROOT / 'pipeline' / 'agent_channel_live.py'),
        'frozen_live_fixture_sha256': sha(ROOT / 'tests' / 'fixtures' / 'live_agent_adapter.py'),
        'append_server_sha256': sha(ROOT / 'cfs' / 'symbol' / 'symbol_server_append.py'),
        'trace_server_sha256': sha(ROOT / 'cfs' / 'symbol' / 'symbol_server_trace.py'),
        'persistent_so_sha256': sha(ps.PERSISTENT_SO),
        'python': sys.version, 'pid': os.getpid(), 'seed': seed, 'blocks': blocks,
    }
    check(checks, 'global:v027-frozen-files-byte-identical',
          all(metadata[key] == value for key, value in EXPECTED_FROZEN.items()), EXPECTED_FROZEN)

    passed = sum(row['passed'] for row in checks)
    totals = {
        'blocks': blocks, 'runs': len(all_runs), 'agent_processes': len(all_runs) * 2,
        'scenario_blocks': {name: sum(item['scenario'] == name for item in blocks_data) for name in SCENARIOS},
        'source_events': sum(run['mechanism']['counts']['events'] for run in all_runs),
        'requests': sum(run['mechanism']['counts']['requests'] for run in all_runs),
        'verdicts': sum(run['mechanism']['counts']['verdicts'] for run in all_runs),
        'verdict_errors': sum(run['mechanism']['counts']['verdict_errors'] for run in all_runs),
        'traces': sum(run['mechanism']['counts']['traces'] for run in all_runs),
        'local_stale_EAGAIN': sum(
            run['record'].get('agents', {}).get(role, {}).get('scenario_result', {}).get('stale_close_errno') == 11 or
            run['record'].get('agents', {}).get(role, {}).get('scenario_result', {}).get('initial_close_errno') == 11
            for run in all_runs for role in ('A', 'B')),
        'matched_C_D_comparisons': blocks * 2,
        'mechanism_mismatches': sum(
            run['mechanism']['rows'] != expected_verdicts(run['scenario'], run['close_order'])
            for run in all_runs),
        'D_observations': sum(
            len(rows(item['runs'][arm]['spec'].run_dir / 'observations.jsonl'))
            for item in blocks_data for arm in ('D-no-read', 'D-read')),
        'D_read_actual_reads': sum(
            item['runs']['D-read']['record'].get('agents', {}).get(role, {}).get('observation_reads', 0)
            for item in blocks_data for role in ('A', 'B')),
        'D_read_behavior_uptake': sum(
            item['runs']['D-read']['record'].get('agents', {}).get(role, {}).get('behavior_uptake_receipts', 0)
            for item in blocks_data for role in ('A', 'B')),
        'D_no_read_actual_reads': sum(
            item['runs']['D-no-read']['record'].get('agents', {}).get(role, {}).get('observation_reads', 0)
            for item in blocks_data for role in ('A', 'B')),
        'D_no_read_behavior_uptake': sum(
            item['runs']['D-no-read']['record'].get('agents', {}).get(role, {}).get('behavior_uptake_receipts', 0)
            for item in blocks_data for role in ('A', 'B')),
    }
    report = {
        'schema': 'agent-channel-cd-adversarial-validation-v1', 'metadata': metadata,
        'evidence_tier': 'matched-adversarial-local-process-adapter-plus-real-WGA1-mechanism; no LLM agents',
        'configuration': {
            'blocks': blocks, 'arms_per_block': list(ARMS), 'seed': seed,
            'scenario_assignment': 'SCENARIOS[block%4]', 'close_order_assignment': 'AB/BA alternating by block//4',
            'order_randomization': 'Random(seed+block).shuffle',
            'observation_policy': 'D-read reads only after all scenario writes; every uptake receipt=no_behavior_change',
            'normalization_excludes_only_after_linkage': [
                'client_pid_after_PID_role_mapping', 'absolute_target_and_candidate_paths',
                'sequence_numbers', 'monotonic_and_elapsed_times', 'concurrent_event_order',
                'raw_error_detail_after_error_type_validation'],
            'compared_semantics': [
                'role_and_target_name', 'request_verdict_trace_identity', 'outcome_decision_and_status',
                'old_and_new_sha256', 'changed_conflicting_leased_symbols', 'request_symbols',
                'verdict_error_type', 'local_fixture_errno_and_retry_behavior', 'final_target_hash',
            ],
            'evidence_separation': {
                'stale_OCC': 'local close EAGAIN is fixture/kernel-gate evidence; stale OCC has no server AST verdict',
                'TTL': 'expired writes are unleased passthrough and intentionally add no server verdict',
                'verdict_error': 'direct deterministic protocol fault with invalid-AST candidate; not an LLM or ordinary write',
                'observation_reads': 'posthoc read/no_behavior_change receipts are not uptake-driven task behavior',
            },
        },
        'totals': totals,
        'block_orders': [{
            'block': item['block'], 'scenario': item['scenario'],
            'close_order': item['close_order'], 'order': item['order'],
        } for item in blocks_data],
        'runs': run_summaries, 'checks': checks,
        'check_counts': {'passed': passed, 'total': len(checks)},
        'all_checks': passed == len(checks),
        'real_agent_results': {key: None for key in RESULT_KEYS},
        'real_agent_cost_results': {'wall': None, 'tail': None, 'throughput': None, 'tokens': None},
        'execution_readiness': {
            'matched_adversarial_C_D_adapter': passed == len(checks),
            'mechanism_equivalence_for_deterministic_fixtures': passed == len(checks),
            'confirmatory_execution_ready': False,
            'remaining_blockers': [
                'model_credentials', 'container_runtime', 'formal_task_admission', 'real_agent_execution'],
        },
    }
    (out / 'validation.json').write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, default=ROOT / 'results' / 'agent_channel_cd_adversarial')
    parser.add_argument('--blocks', type=int, default=12)
    parser.add_argument('--seed', type=int, default=FIXED_SEED)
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
