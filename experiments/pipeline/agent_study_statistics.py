"""Preregistered four-arm statistics with strict real-agent input gating.

The confirmatory estimator first forms paired arm differences inside each
``task_id x model_pair x repeat_block`` cell, averages within each task, and
then gives every task equal weight. Task clusters are resampled or sign-flipped
as whole units. Infrastructure-missing CIR values remain null.

This module does not establish that an input really came from an LLM. The CLI
therefore accepts only records explicitly labelled ``evidence=real-agent`` and
``execution_mode=real-agent``; adapter and surrogate records are rejected.
Algorithm fixtures can exercise the numerical functions only through separate
validation code and must never be written as real-agent results.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import random
import statistics
import sys
from typing import Any, Iterable

ARMS = ('A', 'B', 'C', 'D')
CONTRASTS = (('Delta', 'C', 'B'), ('Pi', 'B', 'A'), ('Pi_obs', 'D', 'C'))
SEED = 20261207
RESAMPLES = 10000
Z_95 = 1.959963984540054
REAL_EVIDENCE = 'real-agent'
REAL_EXECUTION_MODE = 'real-agent'


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | Path) -> str:
    return sha256_bytes(Path(path).read_bytes())


def _mean(values: Iterable[float]) -> float:
    values = list(values)
    if not values:
        raise ValueError('mean requires at least one value')
    return statistics.fmean(values)


def percentile(values: list[float], probability: float) -> float:
    """Linear-interpolated percentile with a deterministic, documented rule."""
    if not values:
        raise ValueError('percentile requires at least one value')
    if not 0.0 <= probability <= 1.0:
        raise ValueError('probability must be in [0,1]')
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] * (1.0 - fraction) + ordered[upper] * fraction


def wilson_interval(successes: int, total: int, z: float = Z_95) -> list[float] | None:
    """Descriptive Wilson score interval; it does not model task clustering."""
    if total == 0:
        return None
    if not 0 <= successes <= total:
        raise ValueError('successes must be in [0,total]')
    proportion = successes / total
    denominator = 1.0 + z * z / total
    centre = (proportion + z * z / (2.0 * total)) / denominator
    radius = z * math.sqrt(
        proportion * (1.0 - proportion) / total + z * z / (4.0 * total * total)
    ) / denominator
    return [max(0.0, centre - radius), min(1.0, centre + radius)]


def holm_adjust(p_values: dict[str, float | None]) -> dict[str, dict[str, Any]]:
    """Holm adjustment over the full family; an unavailable p-value is not a pass."""
    if not p_values:
        raise ValueError('Holm family must not be empty')
    for name, value in p_values.items():
        if value is not None and not 0.0 <= value <= 1.0:
            raise ValueError(f'invalid p-value for {name}: {value}')
    # Missing p-values conservatively occupy the p=1 tail but remain null in output.
    ordered = sorted(p_values, key=lambda name: (
        p_values[name] is None,
        1.0 if p_values[name] is None else p_values[name],
    ))
    family_size = len(ordered)
    running = 0.0
    result: dict[str, dict[str, Any]] = {}
    for rank, name in enumerate(ordered):
        raw = p_values[name]
        multiplier = family_size - rank
        if raw is None:
            adjusted = None
        else:
            running = max(running, min(1.0, multiplier * raw))
            adjusted = running
        result[name] = {
            'raw_p': raw,
            'holm_multiplier': multiplier,
            'adjusted_p': adjusted,
            'reject_0_05': None if adjusted is None else adjusted < 0.05,
        }
    return result


def validate_records(records: list[dict[str, Any]], *, require_real: bool = False) -> list[dict[str, Any]]:
    """Validate schema, uniqueness, CIR domain and optional real-agent labels."""
    if not isinstance(records, list):
        raise ValueError('records must be a list')
    normalized: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str, int, str]] = set()
    for index, original in enumerate(records):
        if not isinstance(original, dict):
            raise ValueError(f'record {index} is not an object')
        record = dict(original)
        for field in ('task_set', 'task_id', 'model_pair', 'arm'):
            if not isinstance(record.get(field), str) or not record[field]:
                raise ValueError(f'record {index} has invalid {field}')
        if record['arm'] not in ARMS:
            raise ValueError(f'record {index} has unknown arm {record["arm"]!r}')
        repeat = record.get('repeat_block')
        if isinstance(repeat, bool) or not isinstance(repeat, int) or repeat < 0:
            raise ValueError(f'record {index} has invalid repeat_block')
        cir = record.get('cir')
        if cir is not None and not isinstance(cir, (bool, int)):
            raise ValueError(f'record {index} CIR must be 0, 1 or null')
        if isinstance(cir, int) and not isinstance(cir, bool) and cir not in (0, 1):
            raise ValueError(f'record {index} CIR must be 0, 1 or null')
        record['cir'] = None if cir is None else int(cir)
        key = (record['task_set'], record['task_id'], record['model_pair'], repeat, record['arm'])
        if key in seen:
            raise ValueError(f'duplicate task-arm-block assignment: {key}')
        seen.add(key)
        if require_real:
            if record.get('evidence') != REAL_EVIDENCE:
                raise ValueError(f'record {index} is not labelled evidence=real-agent')
            if record.get('execution_mode') != REAL_EXECUTION_MODE:
                raise ValueError(f'record {index} is not labelled execution_mode=real-agent')
        normalized.append(record)
    return normalized


def load_real_records(path: str | Path) -> tuple[list[dict[str, Any]], str]:
    """Load JSON/JSONL and reject every non-real-agent evidence class."""
    source = Path(path)
    raw = source.read_bytes()
    if source.suffix == '.jsonl':
        records = [json.loads(line) for line in raw.decode().splitlines() if line.strip()]
    else:
        value = json.loads(raw)
        records = value.get('records') if isinstance(value, dict) else value
    if not isinstance(records, list):
        raise ValueError('input JSON must be a list or an object containing a records list')
    return validate_records(records, require_real=True), sha256_bytes(raw)


def _paired_index(records: list[dict[str, Any]], left: str, right: str) -> dict[tuple[str, str, int], dict[str, Any]]:
    index: dict[tuple[str, str, int], dict[str, Any]] = {}
    for record in records:
        if record['arm'] not in (left, right):
            continue
        key = (record['task_id'], record['model_pair'], record['repeat_block'])
        cell = index.setdefault(key, {'task_id': record['task_id']})
        cell[record['arm']] = record['cir']
    return {key: cell for key, cell in index.items() if left in cell and right in cell}


def paired_task_differences(
    records: list[dict[str, Any]], left: str, right: str
) -> tuple[list[dict[str, Any]], dict[str, float | None]]:
    """Return complete-task statistics and all-paired-cell sensitivity bounds.

    The point estimate uses cells observed under both arms. Sensitivity bounds
    use every assigned paired cell for those same complete tasks. Consequently
    the complete-case task estimate lies between its best/worst imputations.
    """
    paired = _paired_index(records, left, right)
    by_task: dict[str, list[dict[str, Any]]] = {}
    for cell in paired.values():
        by_task.setdefault(cell['task_id'], []).append(cell)

    task_statistics: list[dict[str, Any]] = []
    for task_id in sorted(by_task):
        cells = by_task[task_id]
        complete_differences = [
            cell[left] - cell[right]
            for cell in cells if cell[left] is not None and cell[right] is not None
        ]
        if not complete_differences:
            continue
        best_differences: list[int] = []
        worst_differences: list[int] = []
        for cell in cells:
            left_value, right_value = cell[left], cell[right]
            best_differences.append((1 if left_value is None else left_value) - (0 if right_value is None else right_value))
            worst_differences.append((0 if left_value is None else left_value) - (1 if right_value is None else right_value))
        task_statistics.append({
            'task_id': task_id,
            'complete_pair_count': len(complete_differences),
            'assigned_pair_count': len(cells),
            'missing_left': sum(cell[left] is None for cell in cells),
            'missing_right': sum(cell[right] is None for cell in cells),
            'effect': _mean(complete_differences),
            'best_effect': _mean(best_differences),
            'worst_effect': _mean(worst_differences),
        })
    bounds = {
        'best': _mean(row['best_effect'] for row in task_statistics) if task_statistics else None,
        'worst': _mean(row['worst_effect'] for row in task_statistics) if task_statistics else None,
    }
    return task_statistics, bounds


def task_cluster_bootstrap(
    task_effects: list[float], *, resamples: int = RESAMPLES, seed: int = SEED
) -> dict[str, Any]:
    if not task_effects:
        return {'estimate': None, 'ci95_percentile': None, 'resamples': resamples, 'seed': seed}
    estimate = _mean(task_effects)
    rng = random.Random(seed)
    count = len(task_effects)
    draws: list[float] = []
    for _ in range(resamples):
        # random.choices resamples task clusters, not individual episodes or writes.
        draws.append(_mean(rng.choices(task_effects, k=count)))
    return {
        'estimate': estimate,
        'ci95_percentile': [percentile(draws, 0.025), percentile(draws, 0.975)],
        'resamples': resamples,
        'seed': seed,
        'task_clusters': count,
        'within_task': 'all paired blocks preserved together',
    }


def task_cluster_sign_flip(
    task_effects: list[float], *, resamples: int = RESAMPLES, seed: int = SEED
) -> dict[str, Any]:
    if not task_effects:
        return {'p_two_sided': None, 'resamples': resamples, 'seed': seed}
    observed = _mean(task_effects)
    rng = random.Random(seed)
    extreme = 0
    count = len(task_effects)
    for _ in range(resamples):
        permuted = _mean(value if rng.getrandbits(1) else -value for value in task_effects)
        if abs(permuted) >= abs(observed) - 1e-15:
            extreme += 1
    return {
        'observed_effect': observed,
        'p_two_sided': (extreme + 1) / (resamples + 1),
        'extreme_count': extreme,
        'resamples': resamples,
        'seed': seed,
        'task_clusters': count,
        'p_value_rule': '(1 + extreme) / (1 + resamples)',
    }


def contrast_analysis(
    records: list[dict[str, Any]], left: str, right: str,
    *, resamples: int = RESAMPLES, seed: int = SEED,
) -> dict[str, Any]:
    task_statistics, bounds = paired_task_differences(records, left, right)
    task_effects = [row['effect'] for row in task_statistics]
    bootstrap = task_cluster_bootstrap(task_effects, resamples=resamples, seed=seed)
    permutation = task_cluster_sign_flip(task_effects, resamples=resamples, seed=seed)
    return {
        'left': left,
        'right': right,
        'formula': f'CIR_{left}-CIR_{right}',
        'effect': bootstrap['estimate'],
        'ci95_percentile': bootstrap['ci95_percentile'],
        'task_clusters': len(task_effects),
        'complete_pairs': sum(row['complete_pair_count'] for row in task_statistics),
        'assigned_pairs_on_complete_tasks': sum(row['assigned_pair_count'] for row in task_statistics),
        'missing_left_on_complete_tasks': sum(row['missing_left'] for row in task_statistics),
        'missing_right_on_complete_tasks': sum(row['missing_right'] for row in task_statistics),
        'bootstrap': bootstrap,
        'sign_flip': permutation,
        'p_two_sided': permutation['p_two_sided'],
        'sensitivity_best_worst': bounds,
        'sensitivity_rule': 'left missing=1/right missing=0 for best; reversed for worst; equal task weight; no missing-as-failure point estimate',
        'task_statistics': task_statistics,
    }


def arm_summary(records: list[dict[str, Any]], arm: str) -> dict[str, Any]:
    selected = [record for record in records if record['arm'] == arm]
    by_task: dict[str, list[dict[str, Any]]] = {}
    for record in selected:
        by_task.setdefault(record['task_id'], []).append(record)
    task_means: list[float] = []
    per_task: list[dict[str, Any]] = []
    for task_id in sorted(by_task):
        rows = by_task[task_id]
        observed = [row['cir'] for row in rows if row['cir'] is not None]
        task_mean = _mean(observed) if observed else None
        if task_mean is not None:
            task_means.append(task_mean)
        per_task.append({
            'task_id': task_id,
            'assigned': len(rows),
            'observed': len(observed),
            'missing': len(rows) - len(observed),
            'task_cir': task_mean,
        })
    observed_all = [row['cir'] for row in selected if row['cir'] is not None]
    successes = sum(observed_all)
    return {
        'cir_equal_task_weight': _mean(task_means) if task_means else None,
        'tasks_assigned': len(by_task),
        'tasks_observed': len(task_means),
        'assigned_runs': len(selected),
        'observed_runs': len(observed_all),
        'missing_runs': len(selected) - len(observed_all),
        'missing_rate': (len(selected) - len(observed_all)) / len(selected) if selected else None,
        'raw_successes_for_wilson': successes,
        'wilson_ci95_descriptive_unclustered': wilson_interval(successes, len(observed_all)),
        'per_task_missingness': per_task,
    }


def analyze_task_set(
    records: list[dict[str, Any]], task_set: str,
    *, resamples: int = RESAMPLES, seed: int = SEED,
) -> dict[str, Any]:
    selected = [record for record in validate_records(records) if record['task_set'] == task_set]
    contrasts: dict[str, dict[str, Any]] = {}
    for name, left, right in CONTRASTS:
        contrasts[name] = contrast_analysis(selected, left, right, resamples=resamples, seed=seed)
    multiplicity = holm_adjust({name: contrasts[name]['p_two_sided'] for name, _, _ in CONTRASTS})
    for name in contrasts:
        contrasts[name]['multiplicity'] = multiplicity[name]
    return {
        'task_set': task_set,
        'record_count': len(selected),
        'arms': {arm: arm_summary(selected, arm) for arm in ARMS},
        'contrasts': contrasts,
        'holm_family': list(name for name, _, _ in CONTRASTS),
        'holm_family_size': len(CONTRASTS),
        'resamples': resamples,
        'seed': seed,
        'optional_stopping': False,
    }


def blocked_report(out: Path, reason: str) -> dict[str, Any]:
    return {
        'schema': 'agent-study-statistics-v1',
        'evidence': 'real-agent-statistics-blocked-no-input',
        'status': 'blocked',
        'reason': reason,
        'real_agent_results': {'CIR': None, 'Delta': None, 'Pi': None, 'Pi_obs': None},
        'python': sys.version,
        'code_sha256': sha256_file(__file__),
        'output': str(out),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--input', help='JSON/JSONL of real-agent task-arm-block records; omit to preserve a null shell')
    parser.add_argument('--task-set', choices=('T1', 'T2', 'T3', 'S1'))
    parser.add_argument('--out', required=True)
    parser.add_argument('--resamples', type=int, default=RESAMPLES)
    parser.add_argument('--seed', type=int, default=SEED)
    args = parser.parse_args()
    if args.resamples != RESAMPLES:
        raise ValueError(f'preregistration fixes resamples={RESAMPLES}; no significance-driven stopping')
    if args.seed != SEED:
        raise ValueError(f'preregistration fixes seed={SEED}')
    out = Path(args.out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    if not args.input:
        if out.exists():
            raise FileExistsError(f'refusing to overwrite existing report: {out}')
        result = blocked_report(out, 'no real-agent input supplied; credentials, admission and execution remain prerequisites')
    else:
        if not args.task_set:
            raise ValueError('--task-set is required with --input')
        records, input_sha256 = load_real_records(args.input)
        selected_count = sum(record['task_set'] == args.task_set for record in records)
        if not selected_count:
            raise ValueError(f'no real-agent records for task set {args.task_set}')
        result = {
            'schema': 'agent-study-statistics-v1',
            'evidence': 'real-agent',
            'status': 'analyzed',
            'input': str(Path(args.input).resolve()),
            'input_sha256': input_sha256,
            'python': sys.version,
            'code_sha256': sha256_file(__file__),
            'analysis': analyze_task_set(records, args.task_set, resamples=args.resamples, seed=args.seed),
        }
    if out.exists():
        raise FileExistsError(f'refusing to overwrite existing report: {out}')
    out.write_text(json.dumps(result, indent=2, sort_keys=True) + '\n')
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
