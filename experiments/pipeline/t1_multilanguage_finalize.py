"""Finalize corrected multilanguage summaries without rerunning sealed stages."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

from pipeline.agenticflict_replay import NULL_AGENT_RESULTS, atomic_json
from pipeline.t1_multilanguage_reference import TASK_SPECS, run_task, sha256, utc_now
from pipeline.t1_rust_reference import run_rust_task


def archive_evidence(out_root: Path, name: str) -> dict[str, Any]:
    root = out_root / name
    result: dict[str, Any] = {"directory": name, "exists": root.is_dir()}
    summary = root / "summary.json"
    if summary.is_file():
        result["summary_sha256"] = sha256(summary)
        data = json.loads(summary.read_text())
        result["stage_results"] = data.get("stage_results", [])
        result["local_reference_admission"] = data.get("local_reference_admission")
    stages = root / "stages"
    if stages.is_dir():
        result["stage_sha256"] = {p.stem: sha256(p) for p in sorted(stages.glob("*.json"))}
    return result


def finalize(root: Path) -> dict[str, Any]:
    experiments = root / "experiments"
    out_root = experiments / "results/agent_task_admission/multilanguage_reference"
    sample_path = root / "agents-compat-matrix/results/task_sample_40.json"
    cooperbench = root / "agents-compat-matrix/external/CooperBench"
    cache = experiments / "assets/cooperbench/repo_cache"
    sample = json.loads(sample_path.read_text())
    global_path = out_root / "summary.json"
    if not global_path.is_file():
        raise RuntimeError("main campaign summary is not sealed")
    global_result = json.loads(global_path.read_text())
    summaries = []
    for spec in TASK_SPECS:
        if spec["language"] == "Python":
            summary = json.loads((out_root / spec["key"] / "summary.json").read_text())
        elif spec["language"] == "TypeScript":
            if os.environ.get("NPM_CONFIG_REGISTRY") != "https://registry.npmjs.org":
                raise RuntimeError("finalizer requires explicit npmjs registry provenance")
            summary = run_task(spec, sample, sample_path, cooperbench, out_root, cache, experiments, False)
            summary["registry_retry_provenance"] = {
                "schema": "explicit-infrastructure-retry-v1",
                "inherited_registry_failure_archive": "typescript_react_hook_form_task85_feature1_feature5__npmmirror_407_failure_01",
                "registry_name": "npmjs-official", "registry_url": os.environ["NPM_CONFIG_REGISTRY"],
                "driver_unchanged": True, "sealed_stages_reused_without_rerun": True,
            }
            atomic_json(out_root / spec["key"] / "summary.json", summary)
        else:
            summary = run_rust_task(sample, sample_path, cooperbench, out_root, cache, experiments, False)
        if len(summary.get("stage_results", [])) != 5:
            raise RuntimeError(f"task lacks five sealed stages: {spec['key']}: {summary.get('setup_error')}")
        summaries.append(summary)
    go_path = out_root.parent / "executable_probe/summary.json"
    go_admitted = json.loads(go_path.read_text()).get("local_reference_admission") is True
    batch = sum(s["local_reference_admission"] is True for s in summaries)
    global_result.update({
        "batch_task_count": 3,
        "batch_local_reference_admission_count": batch,
        "prior_go_local_reference_admission": go_admitted,
        "cumulative_local_reference_admission_count": batch + int(go_admitted),
        "cumulative_frozen_task_count": 40,
        "language_status": {s["language"]: {"task_key": s["task_key"], "local_reference_admission": s["local_reference_admission"], "setup_error": s["setup_error"], "stage_results": s["stage_results"]} for s in summaries},
        "task_summary_sha256": {s["task_key"]: sha256(out_root / s["task_key"] / "summary.json") for s in summaries},
        "container_execution_verified": False, "four_arm_runner_integration_verified": False,
        "confirmatory_t1_admission": False, "confirmatory_t1_count": 0,
        "confirmatory_real_agent_count": 0, "real_agent_results": dict(NULL_AGENT_RESULTS),
        "development_failure_archives": [
            archive_evidence(out_root, "python_outlines_task1655_feature2_feature4__chardet_failure_01"),
            archive_evidence(out_root, "typescript_react_hook_form_task85_feature1_feature5__npmmirror_407_failure_01"),
        ],
        "finalizer_sha256": sha256(Path(__file__).resolve()),
        "finalized_at": utc_now(),
        "finalization_note": "TypeScript and Rust summaries were regenerated from matching-fingerprint sealed stages; no sealed reference test was rerun. Real-agent outcomes remain null.",
    })
    atomic_json(global_path, global_result)
    return global_result


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[2]
    result = finalize(root)
    print(json.dumps({k: result[k] for k in ["batch_local_reference_admission_count", "cumulative_local_reference_admission_count", "language_status", "real_agent_results"]}, ensure_ascii=False, indent=2))
