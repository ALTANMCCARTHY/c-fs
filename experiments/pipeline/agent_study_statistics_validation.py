"""Execute the preregistered statistics on explicitly non-agent fixtures.

The generated report is algorithm validation, not a surrogate or real-agent
experiment. It deliberately keeps every real-agent result field null.
"""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
import sys
import time

from . import agent_study_statistics as stats


def fixture_row(task: str, repeat: int, arm: str, cir: int | None) -> dict:
    return {
        'schema': 'agent-study-statistics-fixture-v1',
        'evidence': 'algorithm-fixture-not-a-real-agent-result',
        'execution_mode': 'algorithm-fixture',
        'task_set': 'ALGORITHM',
        'task_id': task,
        'model_pair': 'algorithm-pair',
        'repeat_block': repeat,
        'arm': arm,
        'cir': cir,
    }


def build_fixture() -> list[dict]:
    # Deliberately unequal repeat counts: t1=3, t2=1, t3=2, t4=2.
    values = {
        't1': [(0, 0, 1, 1), (0, 0, 1, 1), (0, 0, None, 1)],
        't2': [(1, 0, 0, 1)],
        't3': [(0, 1, 1, 0), (0, 1, 1, 0)],
        't4': [(1, 1, 0, 1), (1, None, 0, 1)],
    }
    records = []
    for task, blocks in values.items():
        for repeat, arm_values in enumerate(blocks):
            for arm, cir in zip(stats.ARMS, arm_values):
                records.append(fixture_row(task, repeat, arm, cir))
    return records


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', required=True)
    args = parser.parse_args()
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    report_path = out / 'validation.json'
    fixture_path = out / 'algorithm_fixture_records.json'
    if report_path.exists() or fixture_path.exists():
        raise FileExistsError(f'refusing to overwrite algorithm validation in {out}')

    started = time.monotonic()
    records = build_fixture()
    analysis = stats.analyze_task_set(records, 'ALGORITHM')
    # Repeat one full 10,000-resample contrast to test bitwise JSON reproducibility.
    repeated_pi_obs = stats.contrast_analysis(records, 'D', 'C')

    weight_records = []
    for repeat in range(3):
        weight_records += [fixture_row('weight-t1', repeat, 'C', 1), fixture_row('weight-t1', repeat, 'B', 0)]
    weight_records += [fixture_row('weight-t2', 0, 'C', 0), fixture_row('weight-t2', 0, 'B', 0)]
    weighted = stats.contrast_analysis(weight_records, 'C', 'B', resamples=100)

    adapter_rejected = False
    try:
        bad = copy.deepcopy(records[0])
        bad['evidence'] = 'adapter-validation'
        stats.validate_records([bad], require_real=True)
    except ValueError:
        adapter_rejected = True

    bounds_ok = all(
        result['effect'] is not None
        and result['sensitivity_best_worst']['worst'] <= result['effect'] <= result['sensitivity_best_worst']['best']
        for result in analysis['contrasts'].values()
    )
    checks = {
        'unequal_repeat_tasks_are_equal_weight': weighted['effect'] == 0.5 and weighted['complete_pairs'] == 4,
        'fixed_10000_resamples_and_seed': analysis['resamples'] == 10000 and analysis['seed'] == 20261207,
        'delta_known_fixture_effect': analysis['contrasts']['Delta']['effect'] == 0.0,
        'pi_known_fixture_effect': analysis['contrasts']['Pi']['effect'] == 0.0,
        'pi_obs_known_fixture_effect': analysis['contrasts']['Pi_obs']['effect'] == 0.25,
        'whole_cluster_sign_flip_reproducible': (
            repeated_pi_obs['bootstrap'] == analysis['contrasts']['Pi_obs']['bootstrap']
            and repeated_pi_obs['sign_flip'] == analysis['contrasts']['Pi_obs']['sign_flip']
        ),
        'holm_family_is_exactly_three': analysis['holm_family'] == ['Delta', 'Pi', 'Pi_obs'] and analysis['holm_family_size'] == 3,
        'all_three_holm_adjustments_present': all(result['multiplicity']['adjusted_p'] is not None for result in analysis['contrasts'].values()),
        'sensitivity_bounds_contain_all_point_estimates': bounds_ok,
        'missing_cir_is_not_counted_as_failure': analysis['arms']['C']['assigned_runs'] == 8 and analysis['arms']['C']['observed_runs'] == 7 and analysis['arms']['C']['missing_runs'] == 1,
        'adapter_evidence_is_rejected': adapter_rejected,
        'no_optional_stopping': analysis['optional_stopping'] is False,
        'empty_real_agent_shell_remains_null': stats.blocked_report(out / 'unused-null-shell.json', 'algorithm validation only')['real_agent_results'] == {'CIR': None, 'Delta': None, 'Pi': None, 'Pi_obs': None},
    }
    report = {
        'schema': 'agent-study-statistics-validation-v1',
        'evidence': 'algorithm-fixture-validation-only-not-surrogate-not-real-agent',
        'status': 'algorithm-validated' if all(checks.values()) else 'failed',
        'checks': checks,
        'all_checks_pass': all(checks.values()),
        'check_count': len(checks),
        'passed_checks': sum(checks.values()),
        'algorithm_fixture_records': len(records),
        'algorithm_fixture_analysis': analysis,
        'real_agent_results': {'CIR': None, 'Delta': None, 'Pi': None, 'Pi_obs': None},
        'python': sys.version,
        'analysis_code_sha256': stats.sha256_file(stats.__file__),
        'validation_code_sha256': stats.sha256_file(__file__),
        'elapsed_s': time.monotonic() - started,
    }
    fixture_path.write_text(json.dumps({'evidence': report['evidence'], 'records': records}, indent=2, sort_keys=True) + '\n')
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')
    print(json.dumps({key: value for key, value in report.items() if key != 'algorithm_fixture_analysis'}, indent=2, sort_keys=True))
    if not report['all_checks_pass']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
