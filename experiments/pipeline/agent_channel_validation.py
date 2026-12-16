"""Execute local protocol and real-verdict-record observation contracts.

No model or agent is invoked. Real mechanism logs are replayed only as converter
input; all confirmatory real-agent outcomes remain null.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
import sys

from pipeline.agent_channel_adapters import (
    ContractViolation,
    ProtocolStateMachine,
    VerdictObservationConverter,
    observation_read_receipt,
    observation_uptake_receipt,
    sha256_file,
    write_jsonl_new,
)
from pipeline.confirmatory_runner import ROOT, utcnow

OUT = ROOT / 'results/agent_protocol_observation'
REAL_EVENTS = ROOT / 'results/verdict_audit_append/validation/semantic-events-00.jsonl'
REAL_WORKSPACE = ROOT / 'results/verdict_audit_append/validation'
SEED = 20261207


def message(run_id: str, sender: str, seq: int, message_id: str, kind: str,
            symbol: str | None = None, reference_id: str | None = None) -> dict:
    row = {'run_id': run_id, 'sender': sender, 'seq': seq,
           'message_id': message_id, 'type': kind}
    if symbol is not None:
        row['symbol'] = symbol
    if reference_id is not None:
        row['reference_id'] = reference_id
    return row


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


def expect_violation(fn, reason: str) -> bool:
    try:
        fn()
    except ContractViolation as exc:
        return str(exc) == reason
    return False


def protocol_contract(out: Path) -> dict:
    run_id = 'protocol-happy-01'
    machine = ProtocolStateMachine(run_id, out / 'protocol-happy.jsonl')
    rows = [
        message(run_id, 'A', 1, 'A-intent-api', 'intent', 'api'),
        message(run_id, 'A', 2, 'A-request-api', 'lease_request', 'api'),
        message(run_id, 'coordinator', 1, 'C-grant-A', 'lease_grant', reference_id='A-request-api'),
        message(run_id, 'B', 1, 'B-intent-api', 'intent', 'api'),
        message(run_id, 'B', 2, 'B-request-api', 'lease_request', 'api'),
        message(run_id, 'coordinator', 2, 'C-reject-B', 'lease_reject', reference_id='B-request-api'),
        message(run_id, 'A', 3, 'A-release-api', 'lease_release', reference_id='A-request-api'),
        message(run_id, 'B', 3, 'B-request-api-2', 'lease_request', 'api'),
        message(run_id, 'coordinator', 3, 'C-grant-B', 'lease_grant', reference_id='B-request-api-2'),
        message(run_id, 'B', 4, 'B-release-api', 'lease_release', reference_id='B-request-api-2'),
        message(run_id, 'A', 4, 'A-finish', 'finish_request'),
        message(run_id, 'coordinator', 4, 'C-finish-A', 'finish_ack', reference_id='A-finish'),
        message(run_id, 'B', 5, 'B-read-grant', 'observation_read', reference_id='B-request-api-2'),
        message(run_id, 'B', 6, 'B-finish', 'finish_request'),
        message(run_id, 'coordinator', 5, 'C-finish-B', 'finish_ack', reference_id='B-finish'),
    ]
    attempts = [machine.apply(row) for row in rows]
    summary = machine.summary()

    bad_run = 'protocol-adversarial-01'
    bad = ProtocolStateMachine(bad_run, out / 'protocol-adversarial.jsonl')
    bad_attempts = []
    def apply(row):
        result = bad.apply(row)
        bad_attempts.append(result)
        return result
    apply(message(bad_run, 'A', 1, 'A-intent', 'intent', 'api'))
    apply(message(bad_run, 'A', 2, 'A-request', 'lease_request', 'api'))
    apply(message(bad_run, 'A', 3, 'A-self-grant', 'lease_grant', reference_id='A-request'))
    apply(message(bad_run, 'coordinator', 1, 'C-grant', 'lease_grant', reference_id='A-request'))
    owner_before = dict(bad.symbol_owner)
    apply(message(bad_run, 'B', 1, 'B-intent', 'intent', 'api'))
    apply(message(bad_run, 'B', 2, 'B-request', 'lease_request', 'api'))
    apply(message(bad_run, 'coordinator', 2, 'C-double-grant', 'lease_grant', reference_id='B-request'))
    owner_after = dict(bad.symbol_owner)
    apply(message(bad_run, 'B', 4, 'B-out-of-order', 'intent', 'other'))
    sequence_after_gap = bad.sender_sequences['B']
    apply(message(bad_run, 'B', 3, 'B-other-intent', 'intent', 'other'))
    apply(message(bad_run, 'A', 3, 'A-early-finish', 'finish_request'))
    apply(message(bad_run, 'A', 3, 'A-release', 'lease_release', reference_id='A-request'))
    duplicate = message(bad_run, 'A', 4, 'A-release', 'lease_release', reference_id='A-request')
    apply(duplicate)
    secret = message(bad_run, 'A', 4, 'A-secret-intent', 'intent', 'other')
    secret['token'] = 'DO_NOT_LOG_OR_ACCEPT'
    apply(secret)
    bad_summary = bad.summary()
    bad_transcript = (out / 'protocol-adversarial.jsonl').read_text(encoding='utf-8')
    violations = [row['violation'] for row in bad_attempts if not row['accepted']]
    checks = {
        'happy_all_messages_accepted': all(row['accepted'] for row in attempts),
        'happy_both_clean_finish': all(summary['per_role'][role]['clean_finish'] for role in ('A', 'B')),
        'happy_protocol_compliance_complete': summary['protocol_compliance_rate'] == 1.0,
        'happy_read_is_distinct': summary['per_role']['B']['observation_reads'] == 1,
        'adversarial_six_violations': len(violations) == 6,
        'self_grant_rejected': 'sender_not_authorized_for_type' in violations,
        'double_grant_rejected_and_owner_unchanged': ('symbol_already_leased' in violations and owner_before == owner_after),
        'out_of_order_does_not_advance_sender': 'out_of_order_sender_sequence' in violations and sequence_after_gap == 2,
        'finish_while_holding_rejected': 'finish_with_pending_or_held_lease' in violations,
        'duplicate_message_rejected': 'duplicate_message_id' in violations,
        'secret_extra_field_rejected_and_not_logged': ('unexpected_message_field' in violations and 'DO_NOT_LOG_OR_ACCEPT' not in bad_transcript),
        'adversarial_counts_reconciled': bad_summary['violation_count'] == len(violations) == bad_summary['attempt_count'] - bad_summary['accepted_messages'],
    }
    return {'checks': checks, 'happy_summary': summary, 'adversarial_summary': bad_summary,
            'adversarial_violations': violations, 'all_checks': all(checks.values())}


def observation_contract(out: Path) -> dict:
    raw = read_jsonl(REAL_EVENTS)
    pid_to_role = {}
    for event in raw:
        if event.get('event') == 'verdict' and event.get('decision') == 'admit' and 'A' not in pid_to_role.values():
            pid_to_role[event['client_pid']] = 'A'
        if event.get('event') == 'verdict' and event.get('decision') == 'deny' and 'B' not in pid_to_role.values():
            pid_to_role[event['client_pid']] = 'B'
    converter = VerdictObservationConverter(REAL_WORKSPACE, pid_to_role)
    observations = converter.convert_file(REAL_EVENTS, 'wga1-semantic-00')
    write_jsonl_new(out / 'observations.jsonl', observations)
    raw_verdicts = [event for event in raw if event.get('event') in ('verdict', 'verdict_error')]
    first_denial = next(row for row in observations if row['decision'] == 'deny')
    read = observation_read_receipt(first_denial, 'A', 'read-denial-01')
    uptake = observation_uptake_receipt(first_denial, 'A', 'uptake-denial-01', 'retry_after_refusal')
    write_jsonl_new(out / 'observation-receipts.jsonl', [read, uptake])

    gap = copy.deepcopy(raw[:2]); gap[1]['seq'] = 3
    mismatch = copy.deepcopy(raw[:2]); mismatch[1]['target'] = '/different.py'
    outside = copy.deepcopy(raw[:2])
    outside[0]['target'] = outside[1]['target'] = '/etc/passwd'
    duplicate_symbols = copy.deepcopy(raw[:2]); duplicate_symbols[1]['changed_symbols'] = ['api', 'api']
    extra_secret = copy.deepcopy(raw[:2]); extra_secret[1]['secret'] = 'DO_NOT_EXPOSE'
    converted_secret = converter.convert(extra_secret, 'secret-whitelist-test')
    negative = {
        'gap': expect_violation(lambda: converter.convert(gap, 'gap-test'), 'audit_sequence_gap_or_reordering'),
        'request_mismatch': expect_violation(lambda: converter.convert(mismatch, 'mismatch-test'), 'verdict_request_target_mismatch'),
        'outside_root': expect_violation(lambda: converter.convert(outside, 'outside-test'), 'target_outside_workspace_root'),
        'duplicate_symbols': expect_violation(lambda: converter.convert(duplicate_symbols, 'duplicate-symbol-test'), 'duplicate_changed_symbols'),
    }
    try:
        write_jsonl_new(out / 'observations.jsonl', observations)
        no_overwrite = False
    except FileExistsError:
        no_overwrite = True
    serialized = json.dumps(observations, ensure_ascii=False, sort_keys=True)
    def linked(obs, raw_event):
        basic = (obs['source']['seq'] == raw_event['seq'] and
                 obs['source']['request_seq'] == raw_event['request_seq'] and
                 obs['decision'] == raw_event.get('decision'))
        if raw_event['event'] == 'verdict_error':
            return (basic and obs['outcome_class'] == 'verdict_error' and
                    obs['error_type'] == raw_event['error'].split(':', 1)[0] and
                    all(not values for values in obs['symbols'].values()) and
                    raw_event['error'] not in json.dumps(obs, sort_keys=True))
        return (basic and obs['symbols']['changed'] == raw_event['changed_symbols'] and
                obs['symbols']['conflicts'] == raw_event['conflicts'])
    linkage = all(linked(obs, raw_event) for obs, raw_event in zip(observations, raw_verdicts))
    verdict_error_count = sum(event['event'] == 'verdict_error' for event in raw_verdicts)
    checks = {
        'real_verdict_count_exact': len(observations) == len(raw_verdicts) and len(observations) > 0,
        'real_decision_classes_present': {row['decision'] for row in observations} == {'admit', 'deny'},
        'observation_ids_unique': len({row['observation_id'] for row in observations}) == len(observations),
        'request_verdict_linkage_and_symbols_exact': linkage,
        'verdict_errors_preserved_without_detail': (verdict_error_count > 0 and
            sum(row['outcome_class'] == 'verdict_error' for row in observations) == verdict_error_count and
            all(row['error_type'] for row in observations if row['outcome_class'] == 'verdict_error')),
        'relative_paths_only': all(not Path(row['path']).is_absolute() and '..' not in Path(row['path']).parts for row in observations),
        'no_shadow_candidate_or_source_secret_leak': all(text not in serialized for text in ('cfs-shadow', str(REAL_WORKSPACE), 'DO_NOT_EXPOSE')),
        'source_extra_field_whitelisted': 'DO_NOT_EXPOSE' not in json.dumps(converted_secret, sort_keys=True),
        'actor_role_is_mapped_not_pid': all(row['actor_role'] in ('A', 'B', None) for row in observations) and 'client_pid' not in serialized,
        'read_does_not_imply_behavior': read['read'] is True and read['behavior_uptake'] is None and first_denial['exposure']['behavior_uptake'] is None,
        'uptake_is_separate_receipt': uptake['schema'] == 'agent-observation-uptake-v1' and uptake['behavior_uptake'] == 'retry_after_refusal',
        'gap_rejected': negative['gap'],
        'request_mismatch_rejected': negative['request_mismatch'],
        'outside_root_rejected': negative['outside_root'],
        'duplicate_symbols_rejected': negative['duplicate_symbols'],
        'observation_output_cannot_be_overwritten': no_overwrite,
    }
    counts = {kind: sum(row['outcome_class'] == kind for row in observations)
              for kind in ('admitted', 'contract_refusal', 'non_contract_refusal', 'verdict_error')}
    return {'checks': checks, 'negative': negative, 'source_events': len(raw),
            'source_verdicts': len(raw_verdicts), 'source_verdict_errors': verdict_error_count,
            'observations': len(observations),
            'outcome_counts': counts, 'first_denial_observation_id': first_denial['observation_id'],
            'read_receipt': read, 'uptake_receipt': uptake, 'all_checks': all(checks.values())}


def run_validation(out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    protocol = protocol_contract(out)
    observation = observation_contract(out)
    result = {
        'schema': 'agent-protocol-observation-contract-validation-v1',
        'created_at': utcnow(),
        'random_seed': SEED,
        'randomness_used': False,
        'evidence_tier': 'local-protocol-contract-plus-real-mechanism-record-replay-not-agent-execution',
        'code': {
            'adapter_sha256': sha256_file(ROOT / 'pipeline/agent_channel_adapters.py'),
            'validation_sha256': sha256_file(Path(__file__).resolve()),
            'python': sys.version,
        },
        'inputs': {'real_events': str(REAL_EVENTS), 'real_events_sha256': sha256_file(REAL_EVENTS),
                   'real_workspace_root': str(REAL_WORKSPACE)},
        'protocol': protocol,
        'observation': observation,
        'real_agent_results': {'CIR': None, 'Delta': None, 'Pi': None, 'Pi_obs': None,
                               'wall_tail_throughput_token': None},
        'execution_readiness': {'protocol_contract_ready': protocol['all_checks'],
                                'observation_record_replay_ready': observation['all_checks'],
                                'live_stream_integration_complete': False,
                                'credentialed_agent_execution_complete': False,
                                'confirmatory_execution_ready': False},
    }
    result['checks'] = {'protocol_contract': protocol['all_checks'],
                        'observation_contract': observation['all_checks'],
                        'real_agent_metrics_remain_null': all(value is None for value in result['real_agent_results'].values()),
                        'does_not_claim_live_or_confirmatory_ready': not result['execution_readiness']['live_stream_integration_complete'] and not result['execution_readiness']['confirmatory_execution_ready']}
    result['all_checks'] = all(result['checks'].values())
    (out / 'validation.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return result


def main() -> None:
    out = OUT
    if (out / 'validation.json').exists():
        result = json.loads((out / 'validation.json').read_text(encoding='utf-8'))
        print(json.dumps({'resumed': True, 'all_checks': result['all_checks'], 'out': str(out)}, indent=2))
        if not result['all_checks']:
            raise SystemExit(1)
        return
    result = run_validation(out)
    print(json.dumps({'resumed': False, 'all_checks': result['all_checks'],
                      'protocol_checks': result['protocol']['checks'],
                      'observation_checks': result['observation']['checks'],
                      'observation_counts': result['observation']['outcome_counts'],
                      'out': str(out)}, ensure_ascii=False, indent=2))
    if not result['all_checks']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
