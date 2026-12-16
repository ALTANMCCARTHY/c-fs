"""Rust reference runner with semantic validation of CooperBench's variable GitHub URL.

Stage execution remains the original t1_multilanguage_reference.execute_stage code;
this wrapper only fixes setup-source admission and records its own provenance.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
from typing import Any

from pipeline.agenticflict_replay import NULL_AGENT_RESULTS, atomic_json
from pipeline.t1_multilanguage_reference import (
    SCHEMA, TASK_SPECS, admission_from_stages, ensure_commit, ensure_repo,
    execute_stage, select_frozen_task, sha256, stage_specs, utc_now,
)


def semantic_setup_identity(setup: str, spec: dict[str, Any]) -> dict[str, Any]:
    base = re.search(r'^BASE_COMMIT="([0-9a-f]{40})"', setup, re.M)
    owner = re.search(r'^REPO_OWNER="([^"]+)"', setup, re.M)
    name = re.search(r'^REPO_NAME="([^"]+)"', setup, re.M)
    expected_owner, expected_name = spec["slug"].split("/", 1)
    variable_url = "github.com/${REPO_OWNER}/${REPO_NAME}" in setup
    literal_url = f"github.com/{spec['slug']}" in setup
    ok = bool(base and base.group(1) == spec["base"] and ((owner and name and owner.group(1) == expected_owner and name.group(1) == expected_name and variable_url) or literal_url))
    return {
        "ok": ok, "base_commit": base.group(1) if base else None,
        "owner": owner.group(1) if owner else None, "name": name.group(1) if name else None,
        "expected_slug": spec["slug"], "variable_github_url": variable_url,
        "literal_github_url": literal_url,
    }


def run_rust_task(sample: dict[str, Any], sample_path: Path, cooperbench: Path,
                  out_root: Path, cache: Path, experiments: Path,
                  retry_failed: bool = False) -> dict[str, Any]:
    spec = next(s for s in TASK_SPECS if s["language"] == "Rust")
    task = select_frozen_task(sample, spec)
    task_dir = cooperbench / "dataset" / spec["repo"] / spec["task"]
    setup = (task_dir / "setup.sh").read_text()
    identity = semantic_setup_identity(setup, spec)
    if not identity["ok"]:
        raise ValueError(f"semantic setup/base/source mismatch: {identity}")
    stages = stage_specs(spec, task_dir)
    driver_path = experiments / "pipeline/t1_multilanguage_reference.py"
    wrapper_path = Path(__file__).resolve()
    source_hashes = {name: sha256(path) for name, path in [
        ("sample", sample_path), ("setup", task_dir / "setup.sh"),
        ("run_tests", task_dir / "run_tests.sh"), ("dockerfile", task_dir / "Dockerfile"),
        ("driver", driver_path),
    ]}
    for stage in stages:
        for patch in stage["patches"]:
            source_hashes[str(patch.relative_to(task_dir))] = sha256(patch)
    fingerprint = hashlib.sha256(json.dumps(source_hashes, sort_keys=True).encode()).hexdigest()
    out_dir = out_root / spec["key"]
    out_dir.mkdir(parents=True, exist_ok=True)
    commands: list[dict[str, Any]] = []
    setup_error = None
    results = []
    try:
        repo = ensure_repo(spec["slug"], spec["url"], cache, commands)
        ensure_commit(repo, spec["base"], None, "base", commands)
        for stage in stages:
            result = execute_stage(spec, stage, repo, task_dir, out_dir, experiments, fingerprint, retry_failed)
            results.append(result)
            print(json.dumps({"task": spec["key"], "stage": result["stage"], "status": result["status"], "resumed": result["resumed_without_rerun"], "error": result["error"]}, ensure_ascii=False), flush=True)
    except Exception as exc:
        setup_error = repr(exc)
    gates = admission_from_stages(results) if len(results) == 5 else {k: False for k in ["base_checkout_verified", "dependency_install_verified", "base_reference_tests_verified", "individual_reference_tests_verified", "independent_common_gate_verified", "all_stage_cleanup_ok"]}
    summary = {
        "schema": SCHEMA, "evidence_tier": "real public reference execution; NOT container admission or real-agent execution",
        "task": task, "task_key": spec["key"], "language": "Rust",
        "public_source": spec["url"], "base_commit": spec["base"], "source_hashes": source_hashes,
        "source_fingerprint": fingerprint, "setup_error": setup_error, **gates,
        "local_reference_admission": all(gates.values()) and setup_error is None,
        "semantic_setup_identity": identity,
        "adapter_wrapper_sha256": sha256(wrapper_path),
        "adapter_note": "Only variable-form GitHub setup-source validation changed; stage execution and fingerprint inputs are unchanged.",
        "container_execution_verified": False, "four_arm_runner_integration_verified": False,
        "confirmatory_t1_admission": False, "confirmatory_t1_count": 0,
        "confirmatory_real_agent_count": 0, "real_agent_results": dict(NULL_AGENT_RESULTS),
        "stage_results": [{k: s[k] for k in ["stage", "status", "passed", "failure_class", "error", "cleanup_ok", "resumed_without_rerun"]} for s in results],
        "setup_commands": commands, "created_at": utc_now(),
    }
    atomic_json(out_dir / "summary.json", summary)
    try:
        (out_dir / "work").rmdir()
    except OSError:
        pass
    return summary


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[2]
    experiments = root / "experiments"
    sample_path = root / "agents-compat-matrix/results/task_sample_40.json"
    result = run_rust_task(
        json.loads(sample_path.read_text()), sample_path,
        root / "agents-compat-matrix/external/CooperBench",
        experiments / "results/agent_task_admission/multilanguage_reference",
        experiments / "assets/cooperbench/repo_cache", experiments,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
