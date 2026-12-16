#!/usr/bin/env python3
"""Execute one frozen CooperBench reference-admission probe without agents.

A local reference pass is not confirmatory T1 admission: container execution,
four-arm runner integration, and credentialed agents remain separate gates.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
from typing import Any
import uuid

from pipeline.agenticflict_replay import (
    NULL_AGENT_RESULTS,
    ensure_commit,
    ensure_repo,
    git_metadata,
    run_command,
    sha256,
)

SCHEMA = "t1-local-executable-reference-probe-v1"
SEED = 20261205
EXPECTED_COOPERBENCH_COMMIT = "63b9d44d9f39a02fccf5bf0052db48a917a011fd"


def atomic_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
    os.replace(tmp, path)


def test_pattern(patch: Path) -> str:
    names = sorted(set(re.findall(r"func (Test[A-Za-z0-9_]+)", patch.read_text())))
    if not names:
        raise ValueError(f"no Go test functions found in {patch}")
    return "|".join(names)


def apply_patch(repo: Path, patch: Path, commands: list[dict[str, Any]]) -> None:
    base = ["git", "-C", str(repo), "apply", "--ignore-whitespace", "--ignore-space-change", str(patch)]
    rec = run_command(base, timeout=120)
    commands.append(rec)
    if rec["returncode"] == 0:
        return
    fallback = run_command(["git", "-C", str(repo), "apply", "--3way", str(patch)], timeout=120)
    commands.append(fallback)
    if fallback["returncode"] != 0:
        raise RuntimeError(f"patch_apply_failed: {patch.name}: {fallback['stderr'][-1500:]}")


def clean_worktree(repo: Path, worktree: Path, commands: list[dict[str, Any]]) -> bool:
    if not worktree.exists():
        return True
    rec = run_command(["git", "-C", str(repo), "worktree", "remove", "--force", str(worktree)], timeout=120)
    commands.append(rec)
    return rec["returncode"] == 0 and not worktree.exists()


def execute_stage(
    name: str,
    repo: Path,
    base_commit: str,
    work_root: Path,
    result_dir: Path,
    patches: list[Path],
    pattern: str | None,
    commands: list[dict[str, Any]],
    source_fingerprint: str,
) -> dict[str, Any]:
    result_path = result_dir / f"{name}.json"
    if result_path.exists():
        old = json.loads(result_path.read_text())
        if old.get("source_fingerprint") == source_fingerprint and old.get("passed") is True:
            old["resumed_without_rerun"] = True
            return old
    worktree = work_root / f"{name}-{uuid.uuid4().hex}"
    started = dt.datetime.now(dt.timezone.utc).isoformat()
    stage_commands: list[dict[str, Any]] = []
    error = None
    passed = False
    cleanup_ok = False
    try:
        add = run_command(["git", "-C", str(repo), "worktree", "add", "--detach", str(worktree), base_commit], timeout=600)
        stage_commands.append(add)
        if add["returncode"] != 0:
            raise RuntimeError(f"worktree_add_failed: {add['stderr'][-1500:]}")
        head = run_command(["git", "-C", str(worktree), "rev-parse", "HEAD"])
        stage_commands.append(head)
        if head["returncode"] != 0 or head["stdout"].strip() != base_commit:
            raise RuntimeError("base checkout identity mismatch")
        for patch in patches:
            apply_patch(worktree, patch, stage_commands)
        mod = run_command(["go", "mod", "download"], cwd=worktree, timeout=600)
        stage_commands.append(mod)
        if mod["returncode"] != 0:
            raise RuntimeError(f"go_mod_download_failed: {mod['stderr'][-1500:]}")
        cmd = ["go", "test"]
        if pattern:
            cmd += ["-run", pattern]
        cmd.append("./...")
        test = run_command(cmd, cwd=worktree, timeout=900)
        stage_commands.append(test)
        passed = test["returncode"] == 0
        if not passed:
            error = f"go_test_failed: {test['stderr'][-2000:]} {test['stdout'][-2000:]}"
    except Exception as exc:
        error = repr(exc)
    finally:
        cleanup_ok = clean_worktree(repo, worktree, stage_commands)
    commands.extend(stage_commands)
    result = {
        "schema": SCHEMA,
        "stage": name,
        "base_commit": base_commit,
        "patches": [str(p) for p in patches],
        "test_pattern": pattern,
        "passed": passed and cleanup_ok,
        "test_passed": passed,
        "cleanup_ok": cleanup_ok,
        "error": error,
        "commands": stage_commands,
        "source_fingerprint": source_fingerprint,
        "started_at": started,
        "finished_at": dt.datetime.now(dt.timezone.utc).isoformat(),
    }
    atomic_json(result_path, result)
    return result


def run_probe(sample_path: Path, cooperbench: Path, out_dir: Path, cache: Path) -> dict[str, Any]:
    sample = json.loads(sample_path.read_text())
    selected = [t for t in sample["tasks"] if t["repo"] == "go_chi_task" and t["task"] == "task27" and t["features"] == ["feature1", "feature4"]]
    if len(selected) != 1:
        raise ValueError("frozen go_chi_task/task27 feature1+feature4 probe identity is not unique")
    task = selected[0]
    metadata = git_metadata(cooperbench)
    if metadata["head"] != EXPECTED_COOPERBENCH_COMMIT or not metadata["worktree_clean"]:
        raise ValueError(f"CooperBench source is not clean at {EXPECTED_COOPERBENCH_COMMIT}: {metadata}")
    task_dir = cooperbench / "dataset/go_chi_task/task27"
    setup = (task_dir / "setup.sh").read_text()
    base_match = re.search(r'^BASE_COMMIT="([0-9a-f]{40})"$', setup, re.M)
    if not base_match:
        raise ValueError("cannot independently parse base commit from setup.sh")
    base_commit = base_match.group(1)
    if base_commit != "9436cc85db0d35be06e66b91b4f74bbc0295b07b":
        raise ValueError("task27 base commit differs from the frozen probe")
    if "https://github.com/go-chi/chi" not in setup:
        raise ValueError("task27 setup no longer contains the expected public source")
    patches = {
        "combined": task_dir / "combined.patch",
        "feature1": task_dir / "feature1/feature.patch",
        "tests1": task_dir / "feature1/tests.patch",
        "feature4": task_dir / "feature4/feature.patch",
        "tests4": task_dir / "feature4/tests.patch",
    }
    for path in patches.values():
        if not path.is_file():
            raise ValueError(f"missing frozen patch: {path}")
    source_hashes = {name: sha256(path) for name, path in patches.items()}
    source_hashes["sample"] = sha256(sample_path)
    source_hashes["setup.sh"] = sha256(task_dir / "setup.sh")
    source_fingerprint = hashlib.sha256(json.dumps(source_hashes, sort_keys=True).encode()).hexdigest()

    out_dir.mkdir(parents=True, exist_ok=True)
    result_dir = out_dir / "stages"
    work_root = out_dir / "work"
    work_root.mkdir(exist_ok=True)
    commands: list[dict[str, Any]] = []
    repo = ensure_repo("go-chi/chi", "https://github.com/go-chi/chi.git", cache, commands)
    ensure_commit(repo, base_commit, None, "base", commands)
    base_checkout_verified = True

    stage_specs = [
        ("base", [], None),
        ("golden_feature1", [patches["feature1"], patches["tests1"]], test_pattern(patches["tests1"])),
        ("golden_feature4", [patches["feature4"], patches["tests4"]], test_pattern(patches["tests4"])),
        ("combined_gate_feature1", [patches["combined"], patches["tests1"]], test_pattern(patches["tests1"])),
        ("combined_gate_feature4", [patches["combined"], patches["tests4"]], test_pattern(patches["tests4"])),
    ]
    stages = []
    for name, stage_patches, pattern in stage_specs:
        result = execute_stage(name, repo, base_commit, work_root, result_dir, stage_patches, pattern, commands, source_fingerprint)
        stages.append(result)
        print(json.dumps({"stage": name, "passed": result["passed"], "resumed": result.get("resumed_without_rerun", False), "error": result["error"]}, sort_keys=True), flush=True)

    dependency_install_verified = all(
        any(c["cmd"][:2] == ["go", "mod"] and c["returncode"] == 0 for c in stage["commands"])
        for stage in stages
    )
    individual_reference_tests_verified = all(next(s for s in stages if s["stage"] == name)["passed"] for name in ["golden_feature1", "golden_feature4"])
    independent_common_gate_verified = all(next(s for s in stages if s["stage"] == name)["passed"] for name in ["combined_gate_feature1", "combined_gate_feature4"])
    local_reference_admission = (
        base_checkout_verified and dependency_install_verified and stages[0]["passed"]
        and individual_reference_tests_verified and independent_common_gate_verified
        and all(s["cleanup_ok"] for s in stages)
    )
    summary = {
        "schema": SCHEMA,
        "evidence_tier": "real public reference repository execution; NOT real-agent execution",
        "seed": SEED,
        "task": task,
        "cooperbench_repository": metadata,
        "public_source": "https://github.com/go-chi/chi.git",
        "base_commit": base_commit,
        "source_hashes": source_hashes,
        "source_fingerprint": source_fingerprint,
        "platform": platform.platform(),
        "python": sys.version,
        "go_version": run_command(["go", "version"])["stdout"].strip(),
        "git_version": run_command(["git", "--version"])["stdout"].strip(),
        "base_checkout_verified": base_checkout_verified,
        "dependency_install_verified": dependency_install_verified,
        "base_reference_tests_verified": stages[0]["passed"],
        "individual_reference_tests_verified": individual_reference_tests_verified,
        "independent_common_gate_verified": independent_common_gate_verified,
        "all_stage_cleanup_ok": all(s["cleanup_ok"] for s in stages),
        "local_reference_admission": local_reference_admission,
        "container_execution_verified": False,
        "four_arm_runner_integration_verified": False,
        "confirmatory_t1_admission": False,
        "confirmatory_t1_count": 0,
        "confirmatory_real_agent_count": 0,
        "real_agent_results": dict(NULL_AGENT_RESULTS),
        "stage_results": [{k: s[k] for k in ["stage", "passed", "cleanup_ok", "error"]} for s in stages],
        "commands": commands,
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "note": "A local golden/reference pass does not satisfy container, four-arm integration, model-credential, or confirmatory T1 quotas.",
    }
    atomic_json(out_dir / "summary.json", summary)
    try:
        work_root.rmdir()
    except OSError:
        pass
    return summary


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    experiments = root / "experiments"
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=Path, default=root / "agents-compat-matrix/results/task_sample_40.json")
    ap.add_argument("--cooperbench", type=Path, default=root / "agents-compat-matrix/external/CooperBench")
    ap.add_argument("--out", type=Path, default=experiments / "results/agent_task_admission/executable_probe")
    ap.add_argument("--cache", type=Path, default=experiments / "assets/cooperbench/repo_cache")
    args = ap.parse_args()
    summary = run_probe(args.sample, args.cooperbench, args.out, args.cache)
    print(json.dumps({k: summary[k] for k in ["local_reference_admission", "confirmatory_t1_admission", "confirmatory_t1_count", "stage_results", "real_agent_results"]}, indent=2, sort_keys=True))
    return 0 if summary["local_reference_admission"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
