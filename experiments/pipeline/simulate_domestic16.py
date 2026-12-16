#!/usr/bin/env python3
"""Monte Carlo design simulation for a 16-model four-arm study.

This is an algorithm-level synthetic simulation. It does not execute an LLM,
does not calibrate to any named provider, and cannot estimate real-agent CIR,
Delta, Pi or Pi_obs. The 16 model slots are deliberately anonymous so that
assumed capability parameters cannot be mistaken for measured vendor results.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from pipeline import agent_study_statistics as stats

SEED = 2026120816
STAT_SEED = 20261207
ARMS = ('A', 'B', 'C', 'D')
CONTRASTS = ('Delta', 'Pi', 'Pi_obs')
EVIDENCE = 'synthetic-monte-carlo-design-simulation-not-a-real-agent-result'
REAL_NULL = {'CIR': None, 'Delta': None, 'Pi': None, 'Pi_obs': None,
             'wall': None, 'tail': None, 'throughput': None, 'tokens': None,
             'execution_ready': False}


def clamp(x: float, lo: float = 0.001, hi: float = 0.999) -> float:
    return max(lo, min(hi, x))


def logistic(x: float) -> float:
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    e = math.exp(x)
    return e / (1.0 + e)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def dump(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + '\n', encoding='utf-8')


def build_records(models: int = 16, tasks: int = 40, blocks: int = 10) -> tuple[list[dict], list[dict], list[dict]]:
    rng = random.Random(SEED)
    profiles = []
    for index in range(models):
        capability = clamp((index + 0.5) / models + rng.uniform(-0.035, 0.035), 0.02, 0.98)
        adherence = clamp(0.20 + 0.70 * capability + rng.uniform(-0.08, 0.08), 0.02, 0.98)
        uptake = clamp(0.10 + 0.80 * capability + rng.uniform(-0.08, 0.08), 0.02, 0.98)
        stability = clamp(0.75 + 0.24 * capability + rng.uniform(-0.03, 0.03), 0.50, 0.999)
        profiles.append({
            'model_slot': f'anon-{index + 1:02d}',
            'capability_prior': capability,
            'protocol_adherence_prior': adherence,
            'observation_uptake_prior': uptake,
            'runtime_stability_prior': stability,
            'evidence': EVIDENCE,
        })
    task_rows = []
    for index in range(tasks):
        task_rows.append({
            'task_id': f'sim-t{index + 1:02d}',
            'conflict': index < int(round(tasks * 0.65)),
            'difficulty_prior': rng.gauss(0.0, 0.55),
        })
    records = []
    for model in profiles:
        for task in task_rows:
            shared_model_task = rng.gauss(0.0, 0.25)
            conflict = 1.0 if task['conflict'] else 0.0
            for block in range(blocks):
                shared_block = rng.gauss(0.0, 0.12)
                base = (
                    -0.20 + 2.20 * (model['capability_prior'] - 0.5)
                    - 0.80 * task['difficulty_prior'] - 1.30 * conflict
                    + shared_model_task + shared_block
                )
                logits = {
                    'A': base,
                    'B': base + conflict * (0.30 + 1.50 * model['protocol_adherence_prior'])
                         + (1.0 - conflict) * (0.10 + 0.25 * model['protocol_adherence_prior']),
                    'C': base + conflict * (1.80 + 0.50 * (1.0 - model['capability_prior']))
                         + (1.0 - conflict) * 0.20,
                }
                logits['D'] = (
                    logits['C'] + conflict * (0.20 + 0.80 * model['observation_uptake_prior'])
                    + (1.0 - conflict) * (0.05 + 0.10 * model['observation_uptake_prior'])
                )
                for arm in ARMS:
                    missing_probability = 0.005 + 0.04 * (1.0 - model['runtime_stability_prior'])
                    missing = rng.random() < missing_probability
                    cir = None if missing else int(rng.random() < logistic(logits[arm]))
                    records.append({
                        'schema': 'domestic16-design-simulation-record-v1',
                        'evidence': EVIDENCE,
                        'execution_mode': 'monte-carlo-simulation',
                        'task_set': 'SIM16',
                        'task_id': task['task_id'],
                        'model_pair': f"{model['model_slot']}/{model['model_slot']}",
                        'repeat_block': block,
                        'arm': arm,
                        'cir': cir,
                        'simulated_conflict': bool(task['conflict']),
                        'simulated_missing': missing,
                    })
    return records, profiles, task_rows


def random_effects(model_estimates: list[dict]) -> dict:
    rows = [row for row in model_estimates if row['variance'] is not None and row['variance'] > 0]
    if len(rows) < 2:
        return {'models': len(rows), 'estimate': None}
    weights = [1.0 / row['variance'] for row in rows]
    fixed = sum(w * row['effect'] for w, row in zip(weights, rows)) / sum(weights)
    q = sum(w * (row['effect'] - fixed) ** 2 for w, row in zip(weights, rows))
    df = len(rows) - 1
    c = sum(weights) - sum(w * w for w in weights) / sum(weights)
    tau2 = max(0.0, (q - df) / c) if c > 0 else 0.0
    re_weights = [1.0 / (row['variance'] + tau2) for row in rows]
    estimate = sum(w * row['effect'] for w, row in zip(re_weights, rows)) / sum(re_weights)
    variance = 1.0 / sum(re_weights)
    se = math.sqrt(variance)
    prediction_se = math.sqrt(tau2 + variance)
    return {
        'models': len(rows),
        'fixed_effect_Q': q,
        'df': df,
        'I2': max(0.0, (q - df) / q) if q > 0 else 0.0,
        'tau2_between_models': tau2,
        'random_effects_estimate': estimate,
        'random_effects_se': se,
        'random_effects_ci95': [estimate - 1.959963984540054 * se, estimate + 1.959963984540054 * se],
        'new_model_prediction_interval95': [estimate - 1.959963984540054 * prediction_se,
                                            estimate + 1.959963984540054 * prediction_se],
        'method': 'DerSimonian-Laird random effects over per-model equal-task estimates; descriptive design simulation',
    }


def per_model_analysis(records: list[dict], profiles: list[dict]) -> tuple[list[dict], dict]:
    summaries = []
    meta_input = {name: [] for name in CONTRASTS}
    for profile in profiles:
        pair = f"{profile['model_slot']}/{profile['model_slot']}"
        selected = [r for r in records if r['model_pair'] == pair]
        analysis = stats.analyze_task_set(selected, 'SIM16', resamples=10000, seed=STAT_SEED)
        row = {
            'model_slot': profile['model_slot'],
            'capability_prior': profile['capability_prior'],
            'protocol_adherence_prior': profile['protocol_adherence_prior'],
            'observation_uptake_prior': profile['observation_uptake_prior'],
            'runtime_stability_prior': profile['runtime_stability_prior'],
            'arms': {arm: analysis['arms'][arm]['cir_equal_task_weight'] for arm in ARMS},
            'missing_rates': {arm: analysis['arms'][arm]['missing_rate'] for arm in ARMS},
            'contrasts': {},
            'evidence': EVIDENCE,
        }
        for name in CONTRASTS:
            contrast = analysis['contrasts'][name]
            effects = [r['effect'] for r in contrast['task_statistics']]
            variance = statistics.variance(effects) / len(effects) if len(effects) > 1 else None
            row['contrasts'][name] = {
                'effect': contrast['effect'],
                'ci95_percentile': contrast['ci95_percentile'],
                'p_two_sided': contrast['p_two_sided'],
                'holm_adjusted_p': contrast['multiplicity']['adjusted_p'],
                'task_clusters': contrast['task_clusters'],
            }
            meta_input[name].append({'model_slot': profile['model_slot'], 'effect': contrast['effect'], 'variance': variance})
        summaries.append(row)
    return summaries, meta_input


def subset_meta(meta_input: dict, profiles: list[dict]) -> dict:
    # Fixed stratified subsets cover low/middle/high assumed capability slots.
    subsets = {
        '3_models_stratified': [0, 7, 15],
        '8_models_stratified': [0, 2, 4, 6, 9, 11, 13, 15],
        '16_models_all': list(range(16)),
    }
    output = {}
    for subset_name, indices in subsets.items():
        slots = {profiles[i]['model_slot'] for i in indices}
        output[subset_name] = {}
        for contrast, rows in meta_input.items():
            selected = [row for row in rows if row['model_slot'] in slots]
            result = random_effects(selected)
            output[subset_name][contrast] = {
                'random_effects_estimate': result.get('random_effects_estimate'),
                'ci95_width': (result['random_effects_ci95'][1] - result['random_effects_ci95'][0])
                              if result.get('random_effects_ci95') else None,
                'prediction_interval95_width': (result['new_model_prediction_interval95'][1] - result['new_model_prediction_interval95'][0])
                                               if result.get('new_model_prediction_interval95') else None,
                'I2': result.get('I2'),
                'tau2_between_models': result.get('tau2_between_models'),
            }
    return output


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', type=Path, required=True)
    args = ap.parse_args()
    out = args.out.resolve()
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f'refusing to overwrite non-empty simulation directory: {out}')
    out.mkdir(parents=True, exist_ok=True)

    records, profiles, tasks = build_records()
    records_path = out / 'simulated_records.jsonl'
    with records_path.open('w', encoding='utf-8') as fh:
        for row in records:
            fh.write(json.dumps(row, sort_keys=True, ensure_ascii=False) + '\n')
    repeated, _, _ = build_records()
    deterministic = records == repeated

    summaries, meta_input = per_model_analysis(records, profiles)
    meta = {name: random_effects(rows) for name, rows in meta_input.items()}
    subset_comparison = subset_meta(meta_input, profiles)

    checks = {
        'record_count_exact': len(records) == 16 * 40 * 10 * 4,
        'simulated_agent_episode_count_exact': 2 * len(records) == 51200,
        'sixteen_anonymous_slots': len(profiles) == 16 and all(p['model_slot'].startswith('anon-') for p in profiles),
        'no_named_provider_in_records': not any(any(term in json.dumps(r).lower() for term in ('deepseek', 'qwen', 'kimi', 'glm', 'ernie', 'hunyuan', 'pangu', 'spark', 'mimo', 'longcat', 'joyai', 'seed', 'minimax', 'step', 'baichuan', 'yi')) for r in records[:100]),
        'all_records_synthetic': all(r['evidence'] == EVIDENCE and r['execution_mode'] == 'monte-carlo-simulation' for r in records),
        'deterministic_regeneration': deterministic,
        'all_sixteen_models_analyzed': len(summaries) == 16,
        'all_contrasts_present': all(set(row['contrasts']) == set(CONTRASTS) for row in summaries),
        'real_agent_results_remain_null': all(v is None for k, v in REAL_NULL.items() if k != 'execution_ready') and REAL_NULL['execution_ready'] is False,
    }
    report = {
        'schema': 'domestic16-design-simulation-v1',
        'evidence': EVIDENCE,
        'status': 'simulation-completed' if all(checks.values()) else 'simulation-validation-failed',
        'seed': SEED,
        'statistics_seed': STAT_SEED,
        'design': {
            'anonymous_model_slots': 16,
            'tasks_per_model': 40,
            'repeat_blocks': 10,
            'arms': list(ARMS),
            'simulated_arm_runs': len(records),
            'simulated_agent_episodes': 2 * len(records),
            'conflict_tasks': sum(t['conflict'] for t in tasks),
            'compatible_tasks': sum(not t['conflict'] for t in tasks),
            'bootstrap_resamples': 10000,
        },
        'generative_assumptions': {
            'purpose': 'design and heterogeneity analysis only; not a prediction of any real provider',
            'model_effects': 'anonymous capability, protocol-adherence, observation-uptake and runtime-stability priors',
            'arm_effects': 'B adds adherence-scaled protocol premium; C adds enforcement; D adds uptake-scaled observation premium',
            'task_sharing': 'task/model and repeat-block random terms are shared across arms to preserve pairing',
            'missingness': 'synthetic runtime missingness remains CIR=null, never CIR=0',
        },
        'checks': checks,
        'all_checks_pass': all(checks.values()),
        'profiles': profiles,
        'per_model': summaries,
        'cross_model_random_effects': meta,
        'model_subset_comparison': subset_comparison,
        'real_agent_results': REAL_NULL,
        'code_sha256': sha256(Path(__file__).resolve()),
        'statistics_code_sha256': sha256(Path(stats.__file__).resolve()),
        'records_sha256': sha256(records_path),
        'python': sys.version,
        'prohibited_interpretation': [
            'not a real LLM Agent experiment',
            'not calibrated to or predictive of any named domestic provider',
            'not evidence that write-time coordination works in production',
            'not a substitute for T1/T2/T3 task admission or real-agent CIR/Delta/Pi/Pi_obs',
        ],
    }
    dump(out / 'summary.json', report)
    dump(out / 'profiles.json', {'evidence': EVIDENCE, 'profiles': profiles})
    dump(out / 'task_design.json', {'evidence': EVIDENCE, 'tasks': tasks})
    readme = f'''# 16-model design simulation (not real-agent evidence)\n\n- Seed: {SEED}; statistics seed: {STAT_SEED}.\n- 16 anonymous model slots × 40 tasks × 10 repeat blocks × 4 arms.\n- 25,600 simulated arm-runs / 51,200 simulated agent episodes; no LLM was called.\n- Raw simulated records: `simulated_records.jsonl` (SHA-256 `{report['records_sha256']}`).\n- Summary: `summary.json`; profiles and task design are separately frozen.\n- The simulation evaluates between-model heterogeneity and 3/8/16-model design precision under explicit synthetic assumptions.\n- Provider names are intentionally absent. Do not map slots to real vendors or cite these values as measured model behavior.\n- Real CIR, Delta, Pi, Pi_obs, wall/tail, throughput and tokens remain null.\n'''
    (out / 'README.md').write_text(readme, encoding='utf-8')
    print(json.dumps({
        'status': report['status'],
        'checks': f"{sum(checks.values())}/{len(checks)}",
        'records': len(records),
        'simulated_episodes': 2 * len(records),
        'records_sha256': report['records_sha256'],
        'summary_sha256': sha256(out / 'summary.json'),
        'cross_model_random_effects': meta,
        'subset_comparison': subset_comparison,
        'real_agent_results': REAL_NULL,
    }, ensure_ascii=False, indent=2))
    if not all(checks.values()):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
