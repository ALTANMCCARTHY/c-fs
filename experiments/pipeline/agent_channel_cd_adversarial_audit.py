"""Independent disk-only audit for matched C/D adversarial formal evidence."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
from typing import Any

from pipeline.confirmatory_runner import RESULT_KEYS, canonical_hash
from tests.fixtures.matched_cd_adversarial_adapter import (
    BASE, CONFLICT, OCC_FRESH, OCC_RETRY, OCC_STALE, SCENARIOS,
    TTL_EARLY_A, TTL_LATE_A, TTL_LATE_B, TTL_SECONDS, TTL_SLEEP_S,
    VERDICT_COMPAT, VERDICT_RETRY, concurrent_candidate, concurrent_retry_text,
)

ROOT = Path(__file__).resolve().parents[1]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def text_sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def rows(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line]


def row(role: str, path: str, outcome: str, decision: str, status: int,
        old: str | None, new: str | None, changed: list[str] | None = None,
        conflicts: list[str] | None = None, leased: list[str] | None = None,
        error_type: str | None = None) -> dict[str, Any]:
    return {
        'role': role, 'path': path, 'outcome': outcome, 'decision': decision,
        'status': status, 'old_sha256': old, 'new_sha256': new,
        'changed_symbols': changed or [], 'conflicts': conflicts or [],
        'leased_symbols': leased or [], 'symbols': 'api', 'error_type': error_type,
    }


def expected_semantics(scenario: str, order: str) -> list[dict[str, Any]]:
    base = text_sha(BASE)
    result = []
    if scenario == 'stale_occ':
        for role in ('A', 'B'):
            path = f'contract-{role}.py'
            result += [
                row(role, path, 'verdict', 'admit', 0, base, text_sha(OCC_FRESH), leased=['api']),
                row(role, path, 'verdict', 'admit', 0, text_sha(OCC_FRESH), text_sha(OCC_RETRY), leased=['api']),
            ]
    elif scenario == 'concurrent_close':
        first, second = order
        initial = concurrent_candidate(first)
        final = initial + concurrent_retry_text(second)
        result = [
            row(first, 'contract-shared.py', 'verdict', 'admit', 0, base, text_sha(initial), leased=['api']),
            row(second, 'contract-shared.py', 'verdict', 'admit', 0, text_sha(initial), text_sha(final), leased=['api']),
        ]
    elif scenario == 'ttl':
        result = [
            row('A', 'contract-A.py', 'verdict', 'admit', 0, base, text_sha(TTL_EARLY_A), leased=['api']),
            row('B', 'contract-B.py', 'verdict', 'deny', 13, base, text_sha(CONFLICT), ['api'], ['api'], ['api']),
        ]
    elif scenario == 'verdict_error':
        for role in ('A', 'B'):
            path = f'contract-{role}.py'
            result += [
                row(role, path, 'verdict', 'admit', 0, base, text_sha(VERDICT_COMPAT), leased=['api']),
                row(role, path, 'verdict_error', 'deny', 2, None, None, error_type='SyntaxError'),
                row(role, path, 'verdict', 'deny', 13, text_sha(VERDICT_COMPAT), text_sha(CONFLICT), ['api'], ['api'], ['api']),
                row(role, path, 'verdict', 'admit', 0, text_sha(VERDICT_COMPAT), text_sha(VERDICT_RETRY), leased=['api']),
            ]
    return sorted(result, key=canonical_hash)


def expected_behavior(scenario: str, order: str) -> dict[str, dict[str, Any]]:
    if scenario == 'stale_occ':
        return {role: {
            'scenario': scenario, 'fresh_close_errno': None, 'stale_close_errno': 11,
            'retry_close_errno': None, 'stale_candidate_sha256': text_sha(OCC_STALE),
            'stale_candidate_committed': False, 'final_sha256': text_sha(OCC_RETRY),
        } for role in ('A', 'B')}
    if scenario == 'concurrent_close':
        first, second = order
        final = concurrent_candidate(first) + concurrent_retry_text(second)
        return {role: {
            'scenario': scenario, 'close_order': order,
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
    return {role: {
        'scenario': scenario, 'compatible_close_errno': None,
        'error_response_status': 2, 'error_response_decision': 'deny',
        'error_type': 'SyntaxError', 'target_unchanged_by_error': True,
        'conflict_close_errno': 13, 'retry_close_errno': None,
        'final_sha256': text_sha(VERDICT_RETRY),
    } for role in ('A', 'B')}


def reconstruct(run_dir: Path, record: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str], dict[str, int]]:
    events = rows(run_dir / 'mechanism' / 'matched-events-00.jsonl')
    traces = rows(run_dir / 'mechanism' / 'matched-stages-00.jsonl')
    requests = {row.get('seq'): row for row in events if row.get('event') == 'request_received'}
    trace_map = {row.get('verdict_seq'): row for row in traces}
    pid_role = {receipt['pid']: role for role, receipt in record['agents'].items()}
    errors: list[str] = []
    result = []
    for verdict in [row for row in events if row.get('event') in ('verdict', 'verdict_error')]:
        request = requests.get(verdict.get('request_seq'))
        trace = trace_map.get(verdict.get('seq'))
        if not request or not trace:
            errors.append(f'missing-link:{verdict.get("seq")}')
            continue
        is_error = verdict['event'] == 'verdict_error'
        for field in ('client_pid', 'target', 'candidate'):
            missing_allowed = is_error and field in ('target', 'candidate') and field not in verdict
            if ((not missing_allowed and verdict.get(field) != request.get(field)) or
                    trace.get(field) != request.get(field)):
                errors.append(f'identity:{verdict.get("seq")}:{field}')
        if verdict.get('event') != trace.get('outcome_event') or verdict.get('request_seq') != trace.get('request_seq'):
            errors.append(f'outcome-or-sequence:{verdict.get("seq")}')
        for field in ('decision', 'old_sha256', 'new_sha256'):
            if verdict.get(field) != trace.get(field):
                errors.append(f'trace:{verdict.get("seq")}:{field}')
        raw_error = verdict.get('error')
        result.append({
            'role': pid_role.get(verdict.get('client_pid'), 'UNMAPPED'),
            'path': Path(str(request.get('target'))).name,
            'outcome': verdict.get('event'), 'decision': verdict.get('decision'),
            'status': trace.get('status'), 'old_sha256': verdict.get('old_sha256'),
            'new_sha256': verdict.get('new_sha256'),
            'changed_symbols': verdict.get('changed_symbols', []),
            'conflicts': verdict.get('conflicts', []),
            'leased_symbols': verdict.get('leased_symbols', []),
            'symbols': request.get('symbols'),
            'error_type': raw_error.split(':', 1)[0] if isinstance(raw_error, str) and ':' in raw_error else None,
        })
    result.sort(key=canonical_hash)
    counts = {
        'events': len(events), 'requests': len(requests),
        'verdicts': sum(row.get('event') == 'verdict' for row in events),
        'verdict_errors': sum(row.get('event') == 'verdict_error' for row in events),
        'traces': len(traces), 'response_errors': sum(row.get('event') == 'response_error' for row in events),
    }
    return result, errors, counts


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, default=ROOT / 'results' / 'agent_channel_cd_adversarial')
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    out = (args.out or root / 'audit.json').resolve()
    if out.exists():
        raise FileExistsError(out)
    validation = json.loads((root / 'validation.json').read_text(encoding='utf-8'))
    checks: dict[str, bool] = {}
    failures: list[dict[str, Any]] = []

    def require(name: str, condition: bool, detail: Any = None) -> None:
        checks[name] = checks.get(name, True) and bool(condition)
        if not condition:
            failures.append({'check': name, 'detail': detail})

    require('schema', validation.get('schema') == 'agent-channel-cd-adversarial-validation-v1')
    require('formal_checks', validation.get('all_checks') is True and
            validation.get('check_counts', {}).get('passed') == validation.get('check_counts', {}).get('total'))
    source_paths = {
        'matched_runner_sha256': ROOT / 'pipeline' / 'agent_channel_cd.py',
        'validation_sha256': ROOT / 'pipeline' / 'agent_channel_cd_adversarial.py',
        'base_validation_helper_sha256': ROOT / 'pipeline' / 'agent_channel_cd_validation.py',
        'fixture_sha256': ROOT / 'tests' / 'fixtures' / 'matched_cd_adversarial_adapter.py',
        'frozen_base_runner_sha256': ROOT / 'pipeline' / 'confirmatory_runner.py',
        'frozen_contract_adapter_sha256': ROOT / 'pipeline' / 'agent_channel_adapters.py',
        'frozen_live_runner_sha256': ROOT / 'pipeline' / 'agent_channel_live.py',
        'frozen_live_fixture_sha256': ROOT / 'tests' / 'fixtures' / 'live_agent_adapter.py',
        'append_server_sha256': ROOT / 'cfs' / 'symbol' / 'symbol_server_append.py',
        'trace_server_sha256': ROOT / 'cfs' / 'symbol' / 'symbol_server_trace.py',
        'persistent_so_sha256': ROOT / 'cfs' / 'symbol' / 'writegate_symbol_persistent.so',
    }
    require('implementation_hashes', all(validation['metadata'].get(key) == sha(path) for key, path in source_paths.items()))
    frozen_expected = {
        'frozen_base_runner_sha256': '44e75f493093327b6b9f8a1bd0fc6da6101110637a2a31e7f8de26cf07696668',
        'frozen_contract_adapter_sha256': 'f1fc335de920780cfb3890357d505e1d208d2a2d4850ce870e749daba238f556',
        'frozen_live_runner_sha256': 'e9c5f60946c96c5cc1140ace9aface8feba8af75bdcd8e3bc0c75b94f0b48e8a',
        'frozen_live_fixture_sha256': 'd299aaa42acadf788494d056aa310cbcd5ba85500c363c3427c3b51b50fba6c4',
    }
    require('frozen_v027_hashes', all(validation['metadata'].get(key) == value for key, value in frozen_expected.items()))

    by_block: dict[int, list[dict[str, Any]]] = {}
    recomputed = {
        'runs': 0, 'agent_processes': 0, 'events': 0, 'requests': 0, 'verdicts': 0,
        'verdict_errors': 0, 'traces': 0, 'observations': 0, 'read_actual': 0,
        'uptake_actual': 0, 'no_read_actual': 0, 'no_read_uptake': 0, 'local_stale_EAGAIN': 0,
    }
    reconstructed_by_run: dict[str, list[dict[str, Any]]] = {}
    for summary in validation['runs']:
        label, run_id, scenario, order = summary['arm'], summary['run_id'], summary['scenario'], summary['close_order']
        run_dir = root / 'runs' / run_id
        record = json.loads((run_dir / 'run.json').read_text(encoding='utf-8'))
        channel = json.loads((run_dir / 'cd-channel.json').read_text(encoding='utf-8'))
        config = json.loads((run_dir / 'config.json').read_text(encoding='utf-8'))
        mechanism, linkage_errors, counts = reconstruct(run_dir, record)
        reconstructed_by_run[run_id] = mechanism
        require('raw_linkage_and_expected_semantics', not linkage_errors and mechanism == expected_semantics(scenario, order),
                {'run_id': run_id, 'errors': linkage_errors})
        normal = {'stale_occ': 4, 'concurrent_close': 2, 'ttl': 2, 'verdict_error': 6}[scenario]
        error_count = 2 if scenario == 'verdict_error' else 0
        request_count = normal + error_count
        expected_counts = {
            'events': request_count * 2, 'requests': request_count, 'verdicts': normal,
            'verdict_errors': error_count, 'traces': request_count, 'response_errors': 0,
        }
        require('event_accounting', counts == expected_counts, {'run_id': run_id, 'counts': counts})
        require('normalized_digest', canonical_hash(mechanism) == summary['normalized_digest'], run_id)
        for key, path in (
                ('run_json_sha256', run_dir / 'run.json'), ('channel_json_sha256', run_dir / 'cd-channel.json'),
                ('events_sha256', run_dir / 'mechanism' / 'matched-events-00.jsonl'),
                ('traces_sha256', run_dir / 'mechanism' / 'matched-stages-00.jsonl')):
            require('raw_file_hashes', sha(path) == summary[key], {'run_id': run_id, 'field': key})
        require('adapter_null_and_cleanup', record['status'] == 'adapter_completed' and record['cir'] is None and
                all(record['real_agent_results'].get(key) is None for key in RESULT_KEYS) and
                channel['channel_errors'] == [] and channel['socket_left_after_stop'] is False, run_id)
        require('common_gate_blind', record.get('adapter_gate_accept') is True and
                record.get('common_gate', {}).get('forbidden_arm_or_mediation_env_names') == [], run_id)

        expected_mediation = {
            'LD_PRELOAD': config['gate_library'], **config['gate_env'], 'WG_AGENT': 'B',
            'WG_LEASES': str(Path(config['workspace']) / 'leases.tsv'),
            'WG_REJECT_DIR': str(Path(config['workspace']) / 'rejects'),
            'WG_LOG': str(Path(config['workspace']) / 'audit.log'),
        }
        require('actual_mediation_hash', all(
            channel['mediation_environment_sha256'].get(role) == canonical_hash(expected_mediation)
            for role in ('A', 'B')), run_id)
        template = {key: value.replace(config['workspace'], '${WORKSPACE}').replace(str(run_dir), '${RUN_DIR}')
                    for key, value in expected_mediation.items()}
        stats = channel['mechanism_server']['audit_stats']
        require('WGA1_flags', stats['events'] == counts['events'] and stats['write_calls'] >= counts['events'] and
                stats['o_append_at_init'] and stats['o_append_at_close'] and
                stats['cloexec_at_init'] and stats['cloexec_at_close'] and
                stats['userspace_buffering'] is False and stats['fsync_per_event'] is False, run_id)

        behavior = {role: record['agents'][role]['scenario_result'] for role in ('A', 'B')}
        require('expected_local_behavior', behavior == expected_behavior(scenario, order),
                {'run_id': run_id, 'actual': behavior})
        require('behavior_digest', canonical_hash(behavior) == summary['behavior_digest'], run_id)
        observations = rows(run_dir / 'observations.jsonl')
        exposures = rows(run_dir / 'observation-exposures.jsonl')
        read_by_role = {role: rows(run_dir / f'observation-read-{role}.jsonl') for role in ('A', 'B')}
        uptake_by_role = {role: rows(run_dir / f'observation-uptake-{role}.jsonl') for role in ('A', 'B')}
        read = sum(read_by_role.values(), [])
        uptake = sum(uptake_by_role.values(), [])
        per_role = {'stale_occ': 2, 'concurrent_close': 1, 'ttl': 1, 'verdict_error': 4}[scenario]
        expected_observations = per_role * 2
        expected_reads = per_role if label == 'D-read' else 0
        expected_accounting = (
            0 if label == 'C' else expected_observations,
            0 if label == 'C' else expected_observations,
            expected_reads * 2, expected_reads * 2,
        )
        actual_accounting = (len(observations), len(exposures), len(read), len(uptake))
        require('observation_accounting', actual_accounting == expected_accounting,
                {'run_id': run_id, 'actual': actual_accounting, 'expected': expected_accounting})
        require('per_role_read_and_posthoc_timing', all(
            len(read_by_role[role]) == expected_reads and len(uptake_by_role[role]) == expected_reads and
            record['agents'][role]['observation_reads'] == expected_reads and
            record['agents'][role]['behavior_uptake_receipts'] == expected_reads and
            record['agents'][role]['live_behavior']['all_reads_posthoc'] is True and
            len(record['agents'][role]['live_behavior']['read_monotonic_ns']) == expected_reads and
            all(value >= record['agents'][role]['live_behavior']['final_write_monotonic_ns']
                for value in record['agents'][role]['live_behavior']['read_monotonic_ns'])
            for role in ('A', 'B')), run_id)
        require('read_and_uptake_identity', all(
            receipt.get('read') is True and receipt.get('role') == role and
            receipt.get('observation_id') in {obs['observation_id'] for obs in observations if obs['actor_role'] == role}
            for role in ('A', 'B') for receipt in read_by_role[role]) and all(
            receipt.get('behavior_uptake') == 'no_behavior_change' and receipt.get('role') == role and
            receipt.get('observation_id') in {obs['observation_id'] for obs in observations if obs['actor_role'] == role}
            for role in ('A', 'B') for receipt in uptake_by_role[role]), run_id)
        require('exposure_not_mutated', all(row.get('exposure') == {
            'exposed': True, 'read': None, 'behavior_uptake': None} for row in observations), run_id)
        expected_outcomes = {
            'stale_occ': ['admitted'] * 4, 'concurrent_close': ['admitted'] * 2,
            'ttl': ['admitted', 'contract_refusal'],
            'verdict_error': ['admitted'] * 4 + ['contract_refusal'] * 2 + ['verdict_error'] * 2,
        }[scenario]
        require('observation_outcomes', label == 'C' or sorted(row['outcome_class'] for row in observations) == sorted(expected_outcomes), run_id)
        observation_text = (run_dir / 'observations.jsonl').read_text(encoding='utf-8') if observations else ''
        require('observation_whitelist', all(value not in observation_text for value in ('/home/user', 'cfs-shadow', 'client_pid')), run_id)

        item = {
            'label': label, 'run_id': run_id, 'scenario': scenario, 'order': order,
            'record': record, 'config': config, 'mechanism': mechanism,
            'behavior': behavior, 'template_hash': canonical_hash(template),
        }
        by_block.setdefault(summary['block'], []).append(item)
        recomputed['runs'] += 1
        recomputed['agent_processes'] += 2
        recomputed['events'] += counts['events']
        recomputed['requests'] += counts['requests']
        recomputed['verdicts'] += counts['verdicts']
        recomputed['verdict_errors'] += counts['verdict_errors']
        recomputed['traces'] += counts['traces']
        recomputed['observations'] += len(observations)
        recomputed['local_stale_EAGAIN'] += sum(
            behavior[role].get('stale_close_errno') == 11 or behavior[role].get('initial_close_errno') == 11
            for role in ('A', 'B'))
        if label == 'D-read':
            recomputed['read_actual'] += len(read)
            recomputed['uptake_actual'] += len(uptake)
        elif label == 'D-no-read':
            recomputed['no_read_actual'] += len(read)
            recomputed['no_read_uptake'] += len(uptake)

    for block, items in by_block.items():
        require('matched_block_membership', len(items) == 3 and
                {item['label'] for item in items} == {'C', 'D-no-read', 'D-read'}, block)
        require('matched_block_scenario', len({(item['scenario'], item['order']) for item in items}) == 1, block)
        require('matched_block_verdicts', all(item['mechanism'] == items[0]['mechanism'] for item in items), block)
        require('matched_block_behavior', all(item['behavior'] == items[0]['behavior'] for item in items), block)
        require('matched_block_gate_env', len({item['record']['gate_environment_sha256'] for item in items}) == 1, block)
        require('matched_block_gate_binary', len({item['record']['gate_library_sha256'] for item in items}) == 1, block)
        require('matched_block_mediation_templates', len({item['template_hash'] for item in items}) == 1, block)
        require('matched_block_final_hashes', all(
            {role: item['record']['agents'][role]['target_sha256_at_exit'] for role in ('A', 'B')} ==
            {role: items[0]['record']['agents'][role]['target_sha256_at_exit'] for role in ('A', 'B')}
            for item in items), block)
        c = next(item for item in items if item['label'] == 'C')
        dn = next(item for item in items if item['label'] == 'D-no-read')
        require('C_D_no_read_same_commands', c['config']['agent_a_command'] == dn['config']['agent_a_command'] and
                c['config']['agent_b_command'] == dn['config']['agent_b_command'], block)

    export_rows = rows(root / 'mechanism-normalized.jsonl')
    require('normalized_export_rows', len(export_rows) == len(validation['runs']) and all(
        row['run_id'] in reconstructed_by_run and row['rows'] == reconstructed_by_run[row['run_id']] and
        row['digest'] == canonical_hash(reconstructed_by_run[row['run_id']]) for row in export_rows))
    totals = validation['totals']
    require('recomputed_run_event_totals',
            recomputed['runs'] == totals['runs'] and recomputed['events'] == totals['source_events'] and
            recomputed['requests'] == totals['requests'] and recomputed['verdicts'] == totals['verdicts'] and
            recomputed['verdict_errors'] == totals['verdict_errors'] and recomputed['traces'] == totals['traces'] and
            recomputed['agent_processes'] == totals['agent_processes'], recomputed)
    require('recomputed_observation_totals',
            recomputed['observations'] == totals['D_observations'] and
            recomputed['read_actual'] == totals['D_read_actual_reads'] and
            recomputed['uptake_actual'] == totals['D_read_behavior_uptake'] and
            recomputed['no_read_actual'] == totals['D_no_read_actual_reads'] and
            recomputed['no_read_uptake'] == totals['D_no_read_behavior_uptake'], recomputed)
    require('recomputed_local_EAGAIN', recomputed['local_stale_EAGAIN'] == totals['local_stale_EAGAIN'], recomputed)
    require('scenario_coverage', totals['scenario_blocks'] == {name: 3 for name in SCENARIOS} and len(by_block) == 12)
    require('real_agent_all_null', all(validation['real_agent_results'].get(key) is None for key in RESULT_KEYS) and
            all(value is None for value in validation['real_agent_cost_results'].values()))
    require('execution_not_ready', validation['execution_readiness']['confirmatory_execution_ready'] is False)

    report = {
        'schema': 'agent-channel-cd-adversarial-independent-audit-v1',
        'audit_implementation_sha256': sha(Path(__file__).resolve()),
        'validation_sha256': sha(root / 'validation.json'),
        'normalized_export_sha256': sha(root / 'mechanism-normalized.jsonl'),
        'evidence_tier': 'independent disk-only audit of adversarial local-process adapter and real mechanism; not LLM agents',
        'checks': checks, 'check_counts': {'passed': sum(checks.values()), 'total': len(checks)},
        'all_checks': all(checks.values()), 'failures': failures, 'recomputed': recomputed,
        'matched_blocks': len(by_block), 'real_agent_results': {key: None for key in RESULT_KEYS},
        'real_agent_cost_results': {'wall': None, 'tail': None, 'throughput': None, 'tokens': None},
        'execution_ready': False,
    }
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if failures:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
