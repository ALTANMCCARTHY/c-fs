"""Validate the real-agent four-arm study pre-registration without running agents.

This command validates experimental invariants and records execution blockers. It
never creates CIR/Delta/Pi/Pi_obs observations. In particular, a passing design
check is not evidence about real coding-agent behavior.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = ROOT / 'configs' / 'agent_study_matrix.json'
DEFAULT_OUT = ROOT / 'results' / 'agent_study_prereg' / 'validation.json'
RESULT_KEYS = ('CIR', 'Delta', 'Pi', 'Pi_obs')
EXPECTED_CONTRASTS = {
    'Delta': ('C', 'B', 'CIR_C-CIR_B'),
    'Pi': ('B', 'A', 'CIR_B-CIR_A'),
    'Pi_obs': ('D', 'C', 'CIR_D-CIR_C'),
}
CREDENTIAL_ENV_NAMES = (
    'OPENAI_API_KEY', 'ANTHROPIC_API_KEY', 'MOONSHOT_API_KEY',
    'DEEPSEEK_API_KEY', 'GOOGLE_API_KEY', 'AZURE_OPENAI_API_KEY',
)


def digest(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def validate_config(config: dict) -> dict[str, bool]:
    arms = {arm.get('id'): arm for arm in config.get('arms', [])}
    contrasts = {row.get('name'): row for row in config.get('contrasts', [])}
    task_sets = {row.get('id'): row for row in config.get('task_sets', [])}
    common = config.get('common_protocol', {})
    stats = config.get('statistics', {})
    results = config.get('results', {})
    required_budgets = {
        'wall_clock', 'model_token_budget', 'agent_step_budget',
        'write_retry_budget', 'tool_timeout',
    }
    checks = {
        'schema_and_evidence_are_preregistration_only': (
            config.get('schema') == 'agent-study-prereg-v1' and
            config.get('evidence') == 'real-agent-preregistration-and-design-validation-only' and
            config.get('status') == 'blocked_before_real_agent_execution'
        ),
        'four_primary_arms_exactly_once': set(arms) == {'A', 'B', 'C', 'D'} and len(config.get('arms', [])) == 4,
        'protocol_only_B_has_no_mandatory_gate': (
            'B' in arms and arms['B'].get('level') == 'L2' and
            arms['B'].get('mandatory_write_gate') is False and
            arms['B'].get('protocol_tools') is True
        ),
        'A_has_no_mediation_or_structured_observation': (
            'A' in arms and arms['A'].get('mandatory_write_gate') is False and
            arms['A'].get('protocol_tools') is False and
            arms['A'].get('structured_observation') is False
        ),
        'C_is_L0_enforcement_without_protocol_or_structured_observation': (
            'C' in arms and arms['C'].get('level') == 'L0' and
            arms['C'].get('mandatory_write_gate') is True and
            arms['C'].get('protocol_tools') is False and
            arms['C'].get('structured_observation') is False
        ),
        'D_differs_from_C_only_by_structured_observation': (
            'C' in arms and 'D' in arms and
            arms['D'].get('level') == 'L1' and
            arms['D'].get('mandatory_write_gate') == arms['C'].get('mandatory_write_gate') is True and
            arms['D'].get('protocol_tools') == arms['C'].get('protocol_tools') is False and
            arms['D'].get('structured_observation') is True
        ),
        'three_confirmatory_contrasts_are_exact': (
            set(contrasts) == set(EXPECTED_CONTRASTS) and
            all(
                (contrasts[name].get('left'), contrasts[name].get('right'), contrasts[name].get('formula')) == expected
                and contrasts[name].get('confirmatory') is True
                for name, expected in EXPECTED_CONTRASTS.items()
            )
        ),
        'agents_must_run_concurrently': (
            common.get('concurrent_agents') is True and
            'Popen' in common.get('launch', '') and
            'sequential A-then-B execution is invalid' in common.get('launch', '')
        ),
        'common_independent_merge_gate': (
            common.get('merge_gate_id') == 'independent-common-merge-gate-v1' and
            'not the Seamlock finish gate' in common.get('merge_gate', '') and
            'not the C-fs verdict server' in common.get('merge_gate', '')
        ),
        'budgets_and_counterbalancing_fixed': (
            required_budgets.issubset(set(common.get('same_budgets', []))) and
            common.get('same_model_pair_within_block') is True and
            common.get('same_base_revision_within_block') is True and
            common.get('agent_role_counterbalancing') is True and
            common.get('model_position_counterbalancing') is True and
            common.get('intention_to_treat') is True
        ),
        'infrastructure_failures_cannot_become_binary_outcomes': (
            'cir=null' in common.get('infrastructure_failure_policy', '') and
            'never become cir=0 or cir=1' in common.get('infrastructure_failure_policy', '')
        ),
        'primary_and_external_validity_task_sets_present': all(name in task_sets for name in ('T1', 'T2', 'T3', 'S1')),
        'confirmatory_task_sizes_are_sufficient_for_tail_reporting': (
            task_sets.get('T1', {}).get('minimum_tasks', 0) >= 40 and
            task_sets.get('T1', {}).get('repeat_blocks', 0) >= 10 and
            task_sets.get('T1', {}).get('runs_per_arm', 0) >= 400 and
            task_sets.get('T2', {}).get('minimum_tasks', 0) >= 20 and
            task_sets.get('T2', {}).get('repeat_blocks', 0) >= 10
        ),
        'statistics_use_paired_task_clusters_and_fixed_seed': (
            stats.get('experimental_unit') == 'task_id' and
            stats.get('confidence_interval', {}).get('cluster') == 'task_id' and
            stats.get('confidence_interval', {}).get('resamples', 0) >= 10000 and
            stats.get('confidence_interval', {}).get('seed') == config.get('seed') == 20261207 and
            'Holm' in stats.get('multiplicity', '') and
            'no significance-driven optional stopping' in stats.get('sample_size', '')
        ),
        'real_agent_results_remain_blank': set(results) == set(RESULT_KEYS) | {'reason'} and all(results.get(key) is None for key in RESULT_KEYS),
        'no_page_limit_imposed_on_research_writeup': config.get('page_limit') is None,
        'coverage_scope_is_explicit': all(
            term in config.get('claim', {}).get('safety_scope', '')
            for term in ('raw syscalls', 'static linking', 'hard-link aliases', 'SYS_clone')
        ),
    }
    return checks


def preflight(config: dict) -> dict:
    credential_present = any(bool(os.environ.get(name)) for name in CREDENTIAL_ENV_NAMES)
    docker = shutil.which('docker')
    podman = shutil.which('podman')
    blockers = []
    if not credential_present:
        blockers.append('no recognized model credential environment variable is set')
    if not docker and not podman:
        blockers.append('neither Docker nor Podman is available')
    blockers.append('T1/T2 executable task admission has not completed')
    runner_path = ROOT / 'results' / 'confirmatory_runner' / 'validation.json'
    runner_validated = False
    runner_hash = None
    if runner_path.is_file():
        try:
            runner = json.loads(runner_path.read_text(encoding='utf-8'))
            runner_validated = (
                runner.get('all_checks_pass') is True and
                runner.get('evidence') == 'adapter-validation-only-not-a-real-agent-result')
            runner_hash = digest(runner_path)
        except Exception:
            runner_validated = False
    if not runner_validated:
        blockers.append('confirmatory runner concurrency and information-channel refactors have not completed')
    blockers.append('real protocol and structured-observation adapters have not completed')
    return {
        'recognized_model_credential_present': credential_present,
        'docker_path': docker,
        'podman_path': podman,
        'adapter_runner_validated': runner_validated,
        'adapter_runner_validation_sha256': runner_hash,
        'execution_ready': not blockers,
        'blockers': blockers,
        'note': 'Only presence/absence is recorded; no credential value is read into the output.',
    }


def run(config_path: Path, out_path: Path) -> dict:
    config_path = config_path.resolve()
    out_path = out_path.resolve()
    config = json.loads(config_path.read_text(encoding='utf-8'))
    checks = validate_config(config)
    report = {
        'schema': 'agent-study-prereg-validation-v1',
        'evidence': 'design-validation-only-not-a-real-agent-result',
        'config': str(config_path),
        'config_sha256': digest(config_path),
        'validator_sha256': digest(Path(__file__).resolve()),
        'python': sys.version,
        'checks': checks,
        'all_design_checks_pass': all(checks.values()),
        'preflight': preflight(config),
        'real_agent_results': {key: None for key in RESULT_KEYS},
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return report


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--config', type=Path, default=DEFAULT_CONFIG)
    ap.add_argument('--out', type=Path, default=DEFAULT_OUT)
    ap.add_argument('--require-execution-ready', action='store_true')
    args = ap.parse_args()
    report = run(args.config, args.out)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report['all_design_checks_pass']:
        raise SystemExit(1)
    if args.require_execution_ready and not report['preflight']['execution_ready']:
        raise SystemExit(2)


if __name__ == '__main__':
    main()
