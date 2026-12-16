"""Independent disk-only audit for the matched live C/D formal result."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
from typing import Any

from pipeline.confirmatory_runner import RESULT_KEYS, canonical_hash
from tests.fixtures.matched_cd_adapter import BASE, COMPATIBLE_A, COMPATIBLE_RETRY, CONFLICT

ROOT = Path(__file__).resolve().parents[1]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rows(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line]


def expected() -> list[dict[str, Any]]:
    old = hashlib.sha256(BASE.encode()).hexdigest()
    result = [
        ('A', 'contract-A.py', 'admit', 0, old, hashlib.sha256(COMPATIBLE_A.encode()).hexdigest(), [], [], ['api'], 'api'),
        ('B', 'contract-B.py', 'deny', 13, old, hashlib.sha256(CONFLICT.encode()).hexdigest(), ['api'], ['api'], ['api'], 'api'),
        ('B', 'contract-B.py', 'admit', 0, old, hashlib.sha256(COMPATIBLE_RETRY.encode()).hexdigest(), [], [], ['api'], 'api'),
    ]
    keys = ('role', 'path', 'decision', 'status', 'old_sha256', 'new_sha256',
            'changed_symbols', 'conflicts', 'leased_symbols', 'symbols')
    return sorted((dict(zip(keys, row)) for row in result), key=canonical_hash)


def reconstruct(run_dir: Path) -> tuple[list[dict[str, Any]], list[str], dict[str, int]]:
    mechanism = run_dir / 'mechanism'
    events = rows(mechanism / 'matched-events-00.jsonl')
    traces = rows(mechanism / 'matched-stages-00.jsonl')
    requests = {row.get('seq'): row for row in events if row.get('event') == 'request_received'}
    trace_map = {row.get('verdict_seq'): row for row in traces}
    errors: list[str] = []
    result: list[dict[str, Any]] = []
    verdicts = [row for row in events if row.get('event') in ('verdict', 'verdict_error')]
    for verdict in verdicts:
        request = requests.get(verdict.get('request_seq'))
        trace = trace_map.get(verdict.get('seq'))
        if not request or not trace:
            errors.append(f'missing-link:{verdict.get("seq")}')
            continue
        for field in ('client_pid', 'target', 'candidate'):
            if len({str(verdict.get(field)), str(request.get(field)), str(trace.get(field))}) != 1:
                errors.append(f'identity:{verdict.get("seq")}:{field}')
        for field in ('old_sha256', 'new_sha256', 'decision', 'changed_symbols', 'conflicts', 'leased_symbols'):
            if verdict.get(field) != trace.get(field):
                errors.append(f'trace:{verdict.get("seq")}:{field}')
        name = Path(str(verdict.get('target'))).name
        result.append({
            'role': name.removeprefix('contract-').removesuffix('.py'), 'path': name,
            'decision': verdict.get('decision'), 'status': trace.get('status'),
            'old_sha256': verdict.get('old_sha256'), 'new_sha256': verdict.get('new_sha256'),
            'changed_symbols': verdict.get('changed_symbols'), 'conflicts': verdict.get('conflicts'),
            'leased_symbols': verdict.get('leased_symbols'), 'symbols': request.get('symbols'),
        })
    result.sort(key=canonical_hash)
    counts = {
        'events': len(events),
        'requests': len(requests),
        'verdicts': sum(row.get('event') == 'verdict' for row in events),
        'verdict_errors': sum(row.get('event') == 'verdict_error' for row in events),
        'traces': len(traces),
    }
    return result, errors, counts


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, default=ROOT / 'results' / 'agent_channel_cd_equivalence')
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    out = (args.out or root / 'audit.json').resolve()
    if out.exists():
        raise FileExistsError(out)
    validation = json.loads((root / 'validation.json').read_text(encoding='utf-8'))
    failures: list[dict[str, Any]] = []
    checks: dict[str, bool] = {}

    def require(name: str, condition: bool, detail: Any = None) -> None:
        checks[name] = checks.get(name, True) and bool(condition)
        if not condition:
            failures.append({'check': name, 'detail': detail})

    require('schema', validation.get('schema') == 'agent-channel-cd-equivalence-validation-v1')
    require('formal_checks', validation.get('all_checks') is True and
            validation.get('check_counts', {}).get('passed') ==
            validation.get('check_counts', {}).get('total'))
    expected_rows = expected()
    by_block: dict[int, list[dict[str, Any]]] = {}
    recomputed = {'runs': 0, 'agent_processes': 0, 'events': 0, 'verdicts': 0, 'traces': 0,
                  'observations': 0, 'read_actual': 0, 'uptake_actual': 0,
                  'no_read_actual': 0, 'no_read_uptake': 0}
    for summary in validation['runs']:
        label = summary['arm']
        run_id = summary['run_id']
        run_dir = root / 'runs' / run_id
        record = json.loads((run_dir / 'run.json').read_text(encoding='utf-8'))
        channel = json.loads((run_dir / 'cd-channel.json').read_text(encoding='utf-8'))
        config = json.loads((run_dir / 'config.json').read_text(encoding='utf-8'))
        mechanism, linkage_errors, counts = reconstruct(run_dir)
        require('raw_linkage_and_expected_semantics', not linkage_errors and mechanism == expected_rows,
                {'run_id': run_id, 'errors': linkage_errors})
        require('event_accounting', counts == {'events': 6, 'requests': 3, 'verdicts': 3,
                                                'verdict_errors': 0, 'traces': 3},
                {'run_id': run_id, 'counts': counts})
        require('normalized_digest', canonical_hash(mechanism) == summary['normalized_digest'], run_id)
        for key, path in (
                ('run_json_sha256', run_dir / 'run.json'),
                ('channel_json_sha256', run_dir / 'cd-channel.json'),
                ('events_sha256', run_dir / 'mechanism' / 'matched-events-00.jsonl'),
                ('traces_sha256', run_dir / 'mechanism' / 'matched-stages-00.jsonl')):
            require('raw_file_hashes', sha(path) == summary[key], {'run_id': run_id, 'field': key})
        require('adapter_null_and_cleanup', record['status'] == 'adapter_completed' and
                record['cir'] is None and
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
        require('actual_mediation_hash',
                all(channel['mediation_environment_sha256'].get(role) == canonical_hash(expected_mediation)
                    for role in ('A', 'B')), run_id)
        template = {key: value.replace(config['workspace'], '${WORKSPACE}').replace(
            str(run_dir), '${RUN_DIR}') for key, value in expected_mediation.items()}
        stats = channel['mechanism_server']['audit_stats']
        require('WGA1_flags', stats['events'] == 6 and stats['write_calls'] >= 6 and
                stats['o_append_at_init'] and stats['o_append_at_close'] and
                stats['cloexec_at_init'] and stats['cloexec_at_close'] and
                stats['userspace_buffering'] is False and stats['fsync_per_event'] is False, run_id)

        observations = rows(run_dir / 'observations.jsonl')
        exposures = rows(run_dir / 'observation-exposures.jsonl')
        read = sum((rows(run_dir / f'observation-read-{role}.jsonl') for role in ('A', 'B')), [])
        uptake = sum((rows(run_dir / f'observation-uptake-{role}.jsonl') for role in ('A', 'B')), [])
        expected_accounting = {
            'C': (0, 0, 0, 0), 'D-no-read': (3, 3, 0, 0), 'D-read': (3, 3, 2, 2)}[label]
        actual_accounting = (len(observations), len(exposures), len(read), len(uptake))
        require('observation_accounting', actual_accounting == expected_accounting,
                {'run_id': run_id, 'actual': actual_accounting, 'expected': expected_accounting})
        require('exposure_not_mutated', all(row.get('exposure') == {
            'exposed': True, 'read': None, 'behavior_uptake': None} for row in observations), run_id)
        observation_text = (run_dir / 'observations.jsonl').read_text(encoding='utf-8') if observations else ''
        require('observation_whitelist', all(value not in observation_text for value in
                                             ('/home/user', 'cfs-shadow', 'client_pid')), run_id)
        item = {'label': label, 'run_id': run_id, 'record': record, 'config': config,
                'mechanism': mechanism, 'template_hash': canonical_hash(template)}
        by_block.setdefault(summary['block'], []).append(item)
        recomputed['runs'] += 1
        recomputed['agent_processes'] += 2
        recomputed['events'] += counts['events']
        recomputed['verdicts'] += counts['verdicts']
        recomputed['traces'] += counts['traces']
        recomputed['observations'] += len(observations)
        if label == 'D-read':
            recomputed['read_actual'] += len(read)
            recomputed['uptake_actual'] += len(uptake)
        elif label == 'D-no-read':
            recomputed['no_read_actual'] += len(read)
            recomputed['no_read_uptake'] += len(uptake)

    for block, items in by_block.items():
        require('matched_block_membership', len(items) == 3 and
                {item['label'] for item in items} == {'C', 'D-no-read', 'D-read'}, block)
        require('matched_block_verdicts', all(item['mechanism'] == items[0]['mechanism'] for item in items), block)
        require('matched_block_gate_env', len({item['record']['gate_environment_sha256'] for item in items}) == 1, block)
        require('matched_block_gate_binary', len({item['record']['gate_library_sha256'] for item in items}) == 1, block)
        require('matched_block_mediation_templates', len({item['template_hash'] for item in items}) == 1, block)
        require('matched_block_final_hashes', all(
            {role: item['record']['agents'][role]['target_sha256_at_exit'] for role in ('A', 'B')} ==
            {role: items[0]['record']['agents'][role]['target_sha256_at_exit'] for role in ('A', 'B')}
            for item in items), block)
        c = next(item for item in items if item['label'] == 'C')
        dn = next(item for item in items if item['label'] == 'D-no-read')
        require('C_D_no_read_same_commands',
                c['config']['agent_a_command'] == dn['config']['agent_a_command'] and
                c['config']['agent_b_command'] == dn['config']['agent_b_command'], block)

    totals = validation['totals']
    require('recomputed_run_event_totals',
            recomputed['runs'] == totals['runs'] and recomputed['events'] == totals['source_events'] and
            recomputed['verdicts'] == totals['verdicts'] and recomputed['traces'] == totals['traces'] and
            recomputed['agent_processes'] == totals['agent_processes'], recomputed)
    require('recomputed_observation_totals',
            recomputed['observations'] == totals['D_observations'] and
            recomputed['read_actual'] == totals['D_read_actual_reads'] and
            recomputed['uptake_actual'] == totals['D_read_behavior_uptake'] and
            recomputed['no_read_actual'] == totals['D_no_read_actual_reads'] and
            recomputed['no_read_uptake'] == totals['D_no_read_behavior_uptake'], recomputed)
    require('real_agent_all_null', all(validation['real_agent_results'].get(key) is None for key in RESULT_KEYS) and
            all(value is None for value in validation['real_agent_cost_results'].values()))
    require('execution_not_ready', validation['execution_readiness']['confirmatory_execution_ready'] is False)

    report = {
        'schema': 'agent-channel-cd-independent-audit-v1',
        'audit_implementation_sha256': sha(Path(__file__).resolve()),
        'validation_sha256': sha(root / 'validation.json'),
        'normalized_export_sha256': sha(root / 'mechanism-normalized.jsonl'),
        'evidence_tier': 'independent disk-only audit of local-process adapter and real mechanism; not LLM agents',
        'checks': checks, 'check_counts': {'passed': sum(checks.values()), 'total': len(checks)},
        'all_checks': all(checks.values()), 'failures': failures, 'recomputed': recomputed,
        'matched_blocks': len(by_block), 'expected_semantic_digest': canonical_hash(expected_rows),
        'real_agent_results': {key: None for key in RESULT_KEYS},
        'execution_ready': False,
    }
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if failures:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
