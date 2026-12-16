#!/usr/bin/env python3
"""Run three frozen CooperBench local reference-admission probes without agents.

Each task executes base, two golden features, and the combined patch under two
independent test patches.  This is real public-reference execution on the cloud
host, not container admission, four-arm integration, or real-agent evidence.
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
import subprocess
import sys
from typing import Any
import uuid

from pipeline.agenticflict_replay import (
    NULL_AGENT_RESULTS, atomic_json, ensure_commit, ensure_repo, git_metadata,
    run_command, sha256,
)

SCHEMA = "t1-multilanguage-local-reference-admission-v1"
SEED = 20261205
EXPECTED_COOPERBENCH_COMMIT = "63b9d44d9f39a02fccf5bf0052db48a917a011fd"
PNPM = ["npx", "--yes", "pnpm@8.15.9"]
TASK_SPECS = [
    {
        "key": "python_outlines_task1655_feature2_feature4",
        "language": "Python", "repo": "dottxt_ai_outlines_task", "task": "task1655",
        "features": ["feature2", "feature4"], "slug": "dottxt-ai/outlines",
        "url": "https://github.com/dottxt-ai/outlines.git",
        "base": "4dd7802a8a5021f31dac75bc652f88d410a28675",
    },
    {
        "key": "typescript_react_hook_form_task85_feature1_feature5",
        "language": "TypeScript", "repo": "react_hook_form_task", "task": "task85",
        "features": ["feature1", "feature5"], "slug": "react-hook-form/react-hook-form",
        "url": "https://github.com/react-hook-form/react-hook-form.git",
        "base": "b5863b46346416972c025f4b621cb624ffc4a955",
    },
    {
        "key": "rust_typst_task6554_feature3_feature9",
        "language": "Rust", "repo": "typst_task", "task": "task6554",
        "features": ["feature3", "feature9"], "slug": "typst/typst",
        "url": "https://github.com/typst/typst.git",
        "base": "b8034a343831e8609aec2ec81eb7eeda57aa5d81",
    },
]


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def run_env_command(
    cmd: list[str], cwd: Path | None = None, timeout: int = 300,
    env_extra: dict[str, str] | None = None,
) -> dict[str, Any]:
    env = dict(os.environ)
    env.update({"GIT_TERMINAL_PROMPT": "0", "GIT_EDITOR": ":", "CI": "1", "LC_ALL": "C"})
    if env_extra:
        env.update(env_extra)
    started = utc_now()
    try:
        p = subprocess.run(cmd, cwd=str(cwd) if cwd else None, env=env, text=True, capture_output=True, timeout=timeout, check=False)
        result = {"cmd": cmd, "cwd": str(cwd) if cwd else None, "returncode": p.returncode, "stdout": p.stdout, "stderr": p.stderr}
    except subprocess.TimeoutExpired as exc:
        def text(value: Any) -> str:
            if value is None:
                return ""
            return value.decode(errors="replace") if isinstance(value, bytes) else str(value)
        result = {"cmd": cmd, "cwd": str(cwd) if cwd else None, "returncode": None, "stdout": text(exc.stdout), "stderr": repr(exc) + "\n" + text(exc.stderr)}
    except OSError as exc:
        result = {"cmd": cmd, "cwd": str(cwd) if cwd else None, "returncode": None, "stdout": "", "stderr": repr(exc)}
    result["started_at"] = started
    result["finished_at"] = utc_now()
    return result


class StageError(RuntimeError):
    def __init__(self, failure_class: str, message: str):
        super().__init__(message)
        self.failure_class = failure_class


def require_ok(record: dict[str, Any], failure_class: str, label: str) -> None:
    if record["returncode"] != 0:
        raise StageError(failure_class, f"{label}: {record['stderr'][-2500:]} {record['stdout'][-1000:]}")


def select_frozen_task(sample: dict[str, Any], spec: dict[str, Any]) -> dict[str, Any]:
    selected = [t for t in sample["tasks"] if t["repo"] == spec["repo"] and t["task"] == spec["task"] and t["features"] == spec["features"]]
    if len(selected) != 1:
        raise ValueError(f"frozen task identity is not unique: {spec['key']}")
    if selected[0]["language"] != spec["language"]:
        raise ValueError(f"language mismatch: {spec['key']}")
    return selected[0]


def stage_specs(spec: dict[str, Any], task_dir: Path) -> list[dict[str, Any]]:
    f1, f2 = spec["features"]
    patches = {
        "combined": task_dir / "combined.patch",
        f1: task_dir / f1 / "feature.patch",
        f"{f1}_tests": task_dir / f1 / "tests.patch",
        f2: task_dir / f2 / "feature.patch",
        f"{f2}_tests": task_dir / f2 / "tests.patch",
    }
    for path in patches.values():
        if not path.is_file():
            raise ValueError(f"missing frozen patch: {path}")
    return [
        {"name": "base", "patches": [], "test_patch": None},
        {"name": f"golden_{f1}", "patches": [patches[f1], patches[f"{f1}_tests"]], "test_patch": patches[f"{f1}_tests"]},
        {"name": f"golden_{f2}", "patches": [patches[f2], patches[f"{f2}_tests"]], "test_patch": patches[f"{f2}_tests"]},
        {"name": f"combined_gate_{f1}", "patches": [patches["combined"], patches[f"{f1}_tests"]], "test_patch": patches[f"{f1}_tests"]},
        {"name": f"combined_gate_{f2}", "patches": [patches["combined"], patches[f"{f2}_tests"]], "test_patch": patches[f"{f2}_tests"]},
    ]


def language_environment(spec: dict[str, Any], worktree: Path, experiments: Path) -> dict[str, str]:
    if spec["language"] == "Python":
        return {"UV_PYTHON": "3.11", "UV_PROJECT_ENVIRONMENT": str(worktree / ".venv")}
    if spec["language"] == "TypeScript":
        return {"CI": "1"}
    if spec["language"] == "Rust":
        cargo_home = experiments / "assets/toolchains/cargo"
        rustup_home = experiments / "assets/toolchains/rustup"
        return {
            "CARGO_HOME": str(cargo_home), "RUSTUP_HOME": str(rustup_home),
            "RUSTUP_TOOLCHAIN": "1.80.0", "CARGO_NET_GIT_FETCH_WITH_CLI": "true",
            "CARGO_TARGET_DIR": str(experiments / "assets/cooperbench/target_cache" / f"typst_{spec['base']}"),
        }
    raise ValueError(spec["language"])


def dependency_plan(spec: dict[str, Any], worktree: Path) -> list[list[str]]:
    if spec["language"] == "Python":
        plan = [["uv", "venv", "--python", "3.11", ".venv"]]
        if (worktree / "uv.lock").is_file():
            plan.append(["uv", "sync"])
        plan += [
            ["uv", "pip", "install", "--python", ".venv/bin/python", "-e", ".[test]"],
            ["uv", "pip", "install", "--python", ".venv/bin/python", "pytest", "pytest-xdist", "pytest_mock"],
        ]
        return plan
    if spec["language"] == "TypeScript":
        return [PNPM + ["install"]]
    if spec["language"] == "Rust":
        cargo = str(worktree / "CARGO_BIN_SENTINEL")  # replaced by execute_stage
        return [[cargo, "fetch"]]
    raise ValueError(spec["language"])


def validation_plan(spec: dict[str, Any], worktree: Path, experiments: Path) -> list[tuple[str, list[str], str]]:
    if spec["language"] == "Python":
        return [("reference_test_failed", [".venv/bin/python", "-m", "pytest", "tests/types/test_custom_types.py", "-q"], "pytest")]
    if spec["language"] == "TypeScript":
        return [("reference_test_failed", PNPM + ["test", "src/__tests__/useForm.test.tsx", "--", "--runInBand"], "jest")]
    if spec["language"] == "Rust":
        cargo = str(experiments / "assets/toolchains/cargo/bin/cargo")
        return [
            ("reference_build_failed", [cargo, "build", "--package", "typst", "--package", "typst-cli"], "cargo_build"),
            ("reference_test_failed", [cargo, "test", "-p", "typst-tests", "--", "foundations/str"], "cargo_targeted_test"),
            ("reference_test_failed", [cargo, "test", "-p", "typst-tests"], "cargo_full_test"),
        ]
    raise ValueError(spec["language"])


def should_resume(old: dict[str, Any], fingerprint: str, retry_failed: bool) -> bool:
    return old.get("source_fingerprint") == fingerprint and (old.get("passed") is True or not retry_failed)


def stage_status(failure_class: str | None, cleanup_ok: bool) -> str:
    if not cleanup_ok:
        return "cleanup_error"
    if failure_class is None:
        return "passed"
    if failure_class in {"reference_test_failed", "reference_build_failed"}:
        return failure_class
    return "infrastructure_error"


def apply_patch(worktree: Path, patch: Path, commands: list[dict[str, Any]], env: dict[str, str]) -> None:
    rec = run_env_command(["git", "-C", str(worktree), "apply", "--ignore-whitespace", "--ignore-space-change", str(patch)], timeout=120, env_extra=env)
    commands.append(rec)
    if rec["returncode"] == 0:
        return
    fallback = run_env_command(["git", "-C", str(worktree), "apply", "--3way", str(patch)], timeout=120, env_extra=env)
    commands.append(fallback)
    require_ok(fallback, "patch_apply_failed", patch.name)


def clean_worktree(repo: Path, worktree: Path, commands: list[dict[str, Any]], env: dict[str, str]) -> bool:
    if not worktree.exists():
        return True
    rec = run_env_command(["git", "-C", str(repo), "worktree", "remove", "--force", str(worktree)], timeout=180, env_extra=env)
    commands.append(rec)
    return rec["returncode"] == 0 and not worktree.exists()


def execute_stage(
    spec: dict[str, Any], stage: dict[str, Any], repo: Path, task_dir: Path,
    out_dir: Path, experiments: Path, fingerprint: str, retry_failed: bool,
) -> dict[str, Any]:
    result_path = out_dir / "stages" / f"{stage['name']}.json"
    if result_path.exists():
        old = json.loads(result_path.read_text())
        if should_resume(old, fingerprint, retry_failed):
            old["resumed_without_rerun"] = True
            return old
    work_root = out_dir / "work"
    work_root.mkdir(parents=True, exist_ok=True)
    worktree = (work_root / f"{stage['name']}-{uuid.uuid4().hex}").resolve()
    commands: list[dict[str, Any]] = []
    env = language_environment(spec, worktree, experiments)
    failure_class = None
    error = None
    cleanup_ok = False
    dependency_ok = False
    base_verified = False
    started = utc_now()
    try:
        add = run_env_command(["git", "-C", str(repo), "worktree", "add", "--detach", str(worktree), spec["base"]], timeout=1200, env_extra=env)
        commands.append(add)
        require_ok(add, "worktree_add_failed", "worktree add")
        head = run_env_command(["git", "-C", str(worktree), "rev-parse", "HEAD"], env_extra=env)
        commands.append(head)
        require_ok(head, "base_checkout_failed", "rev-parse HEAD")
        if head["stdout"].strip() != spec["base"]:
            raise StageError("base_checkout_failed", "base checkout identity mismatch")
        base_verified = True
        for patch in stage["patches"]:
            apply_patch(worktree, patch, commands, env)
        plan = dependency_plan(spec, worktree)
        if spec["language"] == "Rust":
            cargo = str(experiments / "assets/toolchains/cargo/bin/cargo")
            plan = [[cargo if part.endswith("CARGO_BIN_SENTINEL") else part for part in cmd] for cmd in plan]
        for index, cmd in enumerate(plan):
            rec = run_env_command(cmd, cwd=worktree, timeout=1800, env_extra=env)
            commands.append(rec)
            if spec["language"] == "Python" and cmd[-2:] == ["-e", ".[test]"] and rec["returncode"] != 0:
                fallback = run_env_command(["uv", "pip", "install", "--python", ".venv/bin/python", "-e", "."], cwd=worktree, timeout=1800, env_extra=env)
                commands.append(fallback)
                require_ok(fallback, "dependency_install_failed", "base package fallback")
            else:
                require_ok(rec, "dependency_install_failed", f"dependency step {index}")
        dependency_ok = True
        for failure, cmd, _label in validation_plan(spec, worktree, experiments):
            rec = run_env_command(cmd, cwd=worktree, timeout=3600, env_extra=env)
            commands.append(rec)
            require_ok(rec, failure, _label)
    except StageError as exc:
        failure_class = exc.failure_class
        error = str(exc)
    except Exception as exc:
        failure_class = "unexpected_infrastructure_error"
        error = repr(exc)
    finally:
        cleanup_ok = clean_worktree(repo, worktree, commands, env)
    status = stage_status(failure_class, cleanup_ok)
    result = {
        "schema": SCHEMA, "task_key": spec["key"], "stage": stage["name"],
        "language": spec["language"], "base_commit": spec["base"],
        "patches": [str(p) for p in stage["patches"]],
        "test_patch": str(stage["test_patch"]) if stage["test_patch"] else None,
        "passed": failure_class is None and cleanup_ok,
        "status": status, "failure_class": failure_class, "error": error,
        "dependency_install_verified": dependency_ok, "base_checkout_verified": base_verified,
        "cleanup_ok": cleanup_ok, "commands": commands, "source_fingerprint": fingerprint,
        "started_at": started, "finished_at": utc_now(), "resumed_without_rerun": False,
    }
    atomic_json(result_path, result)
    return result


def admission_from_stages(stages: list[dict[str, Any]]) -> dict[str, bool]:
    names = {s["stage"] for s in stages}
    expected = {"base"} | {name for name in names if name.startswith("golden_") or name.startswith("combined_gate_")}
    return {
        "base_checkout_verified": len(stages) == 5 and all(s["base_checkout_verified"] for s in stages),
        "dependency_install_verified": len(stages) == 5 and all(s["dependency_install_verified"] for s in stages),
        "base_reference_tests_verified": len(stages) == 5 and next(s for s in stages if s["stage"] == "base")["passed"],
        "individual_reference_tests_verified": len(stages) == 5 and all(s["passed"] for s in stages if s["stage"].startswith("golden_")) and sum(s["stage"].startswith("golden_") for s in stages) == 2,
        "independent_common_gate_verified": len(stages) == 5 and all(s["passed"] for s in stages if s["stage"].startswith("combined_gate_")) and sum(s["stage"].startswith("combined_gate_") for s in stages) == 2,
        "all_stage_cleanup_ok": len(stages) == 5 and names == expected and all(s["cleanup_ok"] for s in stages),
    }


def run_task(
    spec: dict[str, Any], sample: dict[str, Any], sample_path: Path,
    cooperbench: Path, out_root: Path, cache: Path, experiments: Path,
    retry_failed: bool,
) -> dict[str, Any]:
    task = select_frozen_task(sample, spec)
    task_dir = cooperbench / "dataset" / spec["repo"] / spec["task"]
    setup = (task_dir / "setup.sh").read_text()
    match = re.search(r'^BASE_COMMIT="([0-9a-f]{40})"', setup, re.M)
    if not match or match.group(1) != spec["base"] or f"github.com/{spec['slug']}" not in setup:
        raise ValueError(f"setup/base/source mismatch: {spec['key']}")
    stages = stage_specs(spec, task_dir)
    source_hashes = {name: sha256(path) for name, path in [
        ("sample", sample_path), ("setup", task_dir / "setup.sh"),
        ("run_tests", task_dir / "run_tests.sh"), ("dockerfile", task_dir / "Dockerfile"),
        ("driver", Path(__file__).resolve()),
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
    local_admission = all(gates.values()) and setup_error is None
    summary = {
        "schema": SCHEMA, "evidence_tier": "real public reference execution; NOT container admission or real-agent execution",
        "task": task, "task_key": spec["key"], "language": spec["language"],
        "public_source": spec["url"], "base_commit": spec["base"], "source_hashes": source_hashes,
        "source_fingerprint": fingerprint, "setup_error": setup_error, **gates,
        "local_reference_admission": local_admission,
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


def preflight(experiments: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    commands = []
    for cmd, env in [
        (["uv", "--version"], None), (["uv", "python", "find", "3.11"], None),
        (["node", "--version"], None), (["npm", "--version"], None), (PNPM + ["--version"], None),
        ([str(experiments / "assets/toolchains/cargo/bin/cargo"), "--version"], {"CARGO_HOME": str(experiments / "assets/toolchains/cargo"), "RUSTUP_HOME": str(experiments / "assets/toolchains/rustup"), "RUSTUP_TOOLCHAIN": "1.80.0"}),
        ([str(experiments / "assets/toolchains/cargo/bin/rustc"), "--version"], {"CARGO_HOME": str(experiments / "assets/toolchains/cargo"), "RUSTUP_HOME": str(experiments / "assets/toolchains/rustup"), "RUSTUP_TOOLCHAIN": "1.80.0"}),
    ]:
        rec = run_env_command(cmd, timeout=300, env_extra=env)
        commands.append(rec)
        require_ok(rec, "toolchain_preflight_failed", " ".join(cmd))
    return {"platform": platform.platform(), "python": sys.version, "tool_commands": commands}, commands


def run_campaign(sample_path: Path, cooperbench: Path, out_root: Path, cache: Path, retry_failed: bool = False) -> dict[str, Any]:
    sample_path = sample_path.resolve()
    cooperbench = cooperbench.resolve()
    out_root = out_root.resolve()
    cache = cache.resolve()
    experiments = out_root.parents[2]
    sample = json.loads(sample_path.read_text())
    if sample["seed"] != SEED:
        raise ValueError("unexpected sample seed")
    metadata = git_metadata(cooperbench)
    if metadata["head"] != EXPECTED_COOPERBENCH_COMMIT or not metadata["worktree_clean"]:
        raise ValueError(f"CooperBench source mismatch: {metadata}")
    out_root.mkdir(parents=True, exist_ok=True)
    toolchain, commands = preflight(experiments)
    task_summaries = []
    for spec in TASK_SPECS:
        try:
            summary = run_task(spec, sample, sample_path, cooperbench, out_root, cache, experiments, retry_failed)
        except Exception as exc:
            summary = {"task_key": spec["key"], "language": spec["language"], "local_reference_admission": False, "setup_error": repr(exc), "stage_results": [], "real_agent_results": dict(NULL_AGENT_RESULTS)}
            atomic_json(out_root / spec["key"] / "summary.json", summary)
        task_summaries.append(summary)
    go_path = out_root.parent / "executable_probe/summary.json"
    go_admitted = False
    if go_path.is_file():
        go = json.loads(go_path.read_text())
        go_admitted = go.get("local_reference_admission") is True
    batch_count = sum(s["local_reference_admission"] is True for s in task_summaries)
    result = {
        "schema": SCHEMA, "evidence_tier": "real public reference execution; NOT real-agent execution",
        "seed": SEED, "cooperbench_repository": metadata,
        "sample_sha256": sha256(sample_path), "driver_sha256": sha256(Path(__file__).resolve()),
        "toolchain": toolchain, "batch_task_count": len(task_summaries),
        "batch_local_reference_admission_count": batch_count,
        "prior_go_local_reference_admission": go_admitted,
        "cumulative_local_reference_admission_count": batch_count + int(go_admitted),
        "cumulative_frozen_task_count": 40,
        "language_status": {s["language"]: {"task_key": s["task_key"], "local_reference_admission": s["local_reference_admission"], "setup_error": s["setup_error"], "stage_results": s["stage_results"]} for s in task_summaries},
        "task_summary_sha256": {s["task_key"]: sha256(out_root / s["task_key"] / "summary.json") for s in task_summaries},
        "container_execution_verified": False, "four_arm_runner_integration_verified": False,
        "confirmatory_t1_admission": False, "confirmatory_t1_count": 0,
        "confirmatory_real_agent_count": 0, "real_agent_results": dict(NULL_AGENT_RESULTS),
        "created_at": utc_now(),
        "note": "Pass/fail counts here are local public golden/reference admission only. No Docker, model, concurrent four-arm run, CIR, Delta, Pi, Pi_obs, latency, throughput, or token result is inferred.",
    }
    atomic_json(out_root / "summary.json", result)
    return result


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    experiments = root / "experiments"
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=Path, default=root / "agents-compat-matrix/results/task_sample_40.json")
    ap.add_argument("--cooperbench", type=Path, default=root / "agents-compat-matrix/external/CooperBench")
    ap.add_argument("--out", type=Path, default=experiments / "results/agent_task_admission/multilanguage_reference")
    ap.add_argument("--cache", type=Path, default=experiments / "assets/cooperbench/repo_cache")
    ap.add_argument("--retry-failed", action="store_true")
    args = ap.parse_args()
    result = run_campaign(args.sample, args.cooperbench, args.out, args.cache, args.retry_failed)
    print(json.dumps({k: result[k] for k in ["batch_local_reference_admission_count", "cumulative_local_reference_admission_count", "confirmatory_t1_count", "language_status", "real_agent_results"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
