#!/usr/bin/env python3
"""Static admission audit for the real-agent task sets.

This program deliberately separates static dataset completeness from executable
admission.  A statically complete CooperBench pair is NOT an admitted real-agent
unit until its base checkout, installation, reference tests, and common gate have
actually run.  AgenticFlict source code without its PR records is not a replay.
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any

SCHEMA = "agent-task-admission-v1"
EXPECTED_SAMPLE_SEED = 20261205
EXPECTED_SAMPLE_SIZE = 40
HEX40 = re.compile(r"^[0-9a-fA-F]{40}$")
REQUIRED_TASK_FILES = (
    "Dockerfile",
    "combined.patch",
    "setup.sh",
    "runner.sh",
    "run_tests.sh",
)
REQUIRED_SHELL_FILES = ("setup.sh", "runner.sh", "run_tests.sh")
OPTIONAL_SHELL_FILES = ("test_all.sh",)  # Present in the Go tasks, not in every language.
AGENTICFLICT_EXPECTED_BYTES = 148_997_478
AGENTICFLICT_EXPECTED_MD5 = "588815eab05114e4305ec01dfd371cde"
REQUIRED_FEATURE_FILES = ("feature.md", "feature.patch", "tests.patch")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def md5(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def run(cmd: list[str], cwd: Path | None = None, timeout: int = 30) -> dict[str, Any]:
    try:
        p = subprocess.run(cmd, cwd=cwd, text=True, capture_output=True, timeout=timeout)
        return {
            "cmd": cmd,
            "returncode": p.returncode,
            "stdout": p.stdout[-4000:],
            "stderr": p.stderr[-4000:],
        }
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"cmd": cmd, "returncode": None, "stdout": "", "stderr": repr(exc)}


def git_metadata(repo: Path) -> dict[str, Any]:
    if not repo.is_dir():
        return {"present": False}
    head = run(["git", "-C", str(repo), "rev-parse", "HEAD"])
    remote = run(["git", "-C", str(repo), "remote", "get-url", "origin"])
    status = run(["git", "-C", str(repo), "status", "--porcelain"])
    return {
        "present": True,
        "path": str(repo),
        "head": head["stdout"].strip() if head["returncode"] == 0 else None,
        "remote": remote["stdout"].strip() if remote["returncode"] == 0 else None,
        "worktree_clean": status["returncode"] == 0 and not status["stdout"].strip(),
        "status": status["stdout"],
    }


def extract_base_commits(setup: str, dockerfile: str) -> list[str]:
    found: list[str] = []
    patterns = (
        r"BASE_COMMIT\s*=\s*[\"']?([0-9a-fA-F]{40})",
        r"git\s+checkout\s+([0-9a-fA-F]{40})(?:\s|$)",
    )
    for text in (setup, dockerfile):
        for pattern in patterns:
            found.extend(re.findall(pattern, text))
    return sorted(set(x.lower() for x in found))


def extract_repo_urls(setup: str, dockerfile: str) -> list[str]:
    urls = re.findall(r"https://github\.com/[^\s\"']+", setup + "\n" + dockerfile)
    return sorted(set(u.rstrip("/").removesuffix(".git") for u in urls))


def audit_pair(item: dict[str, Any], dataset: Path) -> dict[str, Any]:
    identity = {
        "repo": item["repo"],
        "task": item["task"],
        "features": list(item["features"]),
        "language": item.get("language"),
        "difficulty_quintile": item.get("difficulty_quintile"),
        "difficulty_proxy": "sum of lines in two golden feature.patch files; not Solo success rate",
    }
    task_dir = dataset / item["repo"] / item["task"]
    errors: list[str] = []
    files: dict[str, Any] = {}
    for rel in REQUIRED_TASK_FILES:
        path = task_dir / rel
        ok = path.is_file() and path.stat().st_size > 0
        files[rel] = {"present": ok, "sha256": sha256(path) if ok else None}
        if not ok:
            errors.append(f"missing-or-empty:{rel}")

    setup_text = (task_dir / "setup.sh").read_text(errors="replace") if (task_dir / "setup.sh").is_file() else ""
    docker_text = (task_dir / "Dockerfile").read_text(errors="replace") if (task_dir / "Dockerfile").is_file() else ""
    base_commits = extract_base_commits(setup_text, docker_text)
    repo_urls = extract_repo_urls(setup_text, docker_text)
    if len(base_commits) != 1 or not HEX40.match(base_commits[0]):
        errors.append("base-revision-not-uniquely-pinned")
    if not repo_urls:
        errors.append("source-repository-url-missing")

    feature_records: dict[str, Any] = {}
    prompt_hashes: list[str] = []
    recomputed_gold_lines = 0
    for feature in item["features"]:
        feature_dir = task_dir / feature
        rec: dict[str, Any] = {"files": {}}
        for rel in REQUIRED_FEATURE_FILES:
            path = feature_dir / rel
            ok = path.is_file() and path.stat().st_size > 0
            rec["files"][rel] = {"present": ok, "sha256": sha256(path) if ok else None}
            if not ok:
                errors.append(f"missing-or-empty:{feature}/{rel}")
        prompt = feature_dir / "feature.md"
        if prompt.is_file():
            prompt_hashes.append(sha256(prompt))
        patch = feature_dir / "feature.patch"
        if patch.is_file():
            recomputed_gold_lines += len(patch.read_text(errors="replace").splitlines())
        feature_records[feature] = rec
    if len(set(prompt_hashes)) != 2:
        errors.append("feature-prompts-not-distinct")
    if recomputed_gold_lines != item.get("gold_patch_lines"):
        errors.append("gold-patch-line-count-mismatch")

    shell_checks = []
    for rel in REQUIRED_SHELL_FILES + OPTIONAL_SHELL_FILES:
        path = task_dir / rel
        if path.is_file():
            check = run(["bash", "-n", str(path)])
            shell_checks.append({"file": rel, "returncode": check["returncode"], "stderr": check["stderr"]})
            if check["returncode"] != 0:
                errors.append(f"shell-syntax-failed:{rel}")
    shell_by_file = {x["file"]: x for x in shell_checks}
    required_shell_pass = all(
        rel in shell_by_file and shell_by_file[rel]["returncode"] == 0
        for rel in REQUIRED_SHELL_FILES
    )

    patch_checks = []
    patch_paths = [task_dir / "combined.patch"]
    for feature in item["features"]:
        patch_paths.extend((task_dir / feature / "feature.patch", task_dir / feature / "tests.patch"))
    for path in patch_paths:
        if path.is_file():
            check = run(["git", "apply", "--numstat", str(path)], cwd=task_dir)
            rel = str(path.relative_to(task_dir))
            patch_checks.append({
                "file": rel,
                "returncode": check["returncode"],
                "numstat": check["stdout"],
                "stderr": check["stderr"],
            })
            if check["returncode"] != 0:
                errors.append(f"patch-parse-failed:{rel}")

    static_pass = not errors
    return {
        "identity": identity,
        "task_dir": str(task_dir),
        "files": files,
        "features": feature_records,
        "source_repo_urls": repo_urls,
        "base_commits": base_commits,
        "recomputed_gold_patch_lines": recomputed_gold_lines,
        "prompt_sha256": prompt_hashes,
        "shell_syntax_checks": shell_checks,
        "patch_parse_checks": patch_checks,
        "static_checks": {
            "metadata_complete": not any(e.startswith("missing-or-empty") for e in errors),
            "base_revision_uniquely_pinned": len(base_commits) == 1,
            "two_distinct_prompts": len(set(prompt_hashes)) == 2,
            "shell_syntax_pass": required_shell_pass and all(x["returncode"] == 0 for x in shell_checks),
            "patch_parse_pass": all(x["returncode"] == 0 for x in patch_checks) and len(patch_checks) == 5,
        },
        "static_pass": static_pass,
        "errors": errors,
        "executable_admission": {
            "admitted": False,
            "counts_toward_confirmatory_quota": False,
            "base_checkout_verified": False,
            "dependency_install_verified": False,
            "reference_tests_verified": False,
            "independent_common_gate_verified": False,
            "reason": "static audit only; no container runtime, no executed base/install/reference-test proof, and no per-task common-gate integration",
        },
        "real_agent_results": {"CIR": None, "Delta": None, "Pi": None, "Pi_obs": None},
    }


def audit_t1(sample_path: Path, dataset: Path, cooperbench_repo: Path) -> dict[str, Any]:
    sample = json.loads(sample_path.read_text())
    if sample.get("seed") != EXPECTED_SAMPLE_SEED:
        raise ValueError("unexpected frozen sample seed")
    if sample.get("n_picked") != EXPECTED_SAMPLE_SIZE or len(sample.get("tasks", [])) != EXPECTED_SAMPLE_SIZE:
        raise ValueError("unexpected frozen sample size")
    identities = [
        (x["repo"], x["task"], tuple(sorted(x["features"]))) for x in sample["tasks"]
    ]
    if len(set(identities)) != len(identities):
        raise ValueError("duplicate task identity in frozen sample")
    tasks = [audit_pair(item, dataset) for item in sample["tasks"]]
    language_counts = dict(sorted(collections.Counter(x["identity"]["language"] for x in tasks).items()))
    quintile_counts = dict(sorted(collections.Counter(str(x["identity"]["difficulty_quintile"]) for x in tasks).items()))
    static_pass = sum(bool(x["static_pass"]) for x in tasks)
    executable = sum(bool(x["executable_admission"]["admitted"]) for x in tasks)
    return {
        "sample_path": str(sample_path),
        "sample_sha256": sha256(sample_path),
        "seed": sample["seed"],
        "candidate_count": len(tasks),
        "available_combo_count_claim_in_sample": sample.get("n_available_combos"),
        "language_counts": language_counts,
        "difficulty_quintile_counts": quintile_counts,
        "cooperbench_repository": git_metadata(cooperbench_repo),
        "static_pass_count": static_pass,
        "executable_admitted_count": executable,
        "confirmatory_real_agent_count": 0,
        "execution_blockers": [
            "no Docker/Podman runtime on the research VM",
            "CooperBench package and its official tests are not installed in the active Python environment",
            "no per-task base checkout, dependency installation, and reference-test execution",
            "no independent common mediation gate connected to all four arms",
            "no model credentials or self-hosted model endpoint",
        ],
        "tasks": tasks,
    }


def audit_t2(official_repo: Path, archive: Path, clean_zip: Path) -> dict[str, Any]:
    candidates = []
    for label, path in (("zenodo_v1_archive", archive), ("readme_clean_zip", clean_zip)):
        size = path.stat().st_size if path.is_file() else 0
        expected_bytes = AGENTICFLICT_EXPECTED_BYTES if label == "zenodo_v1_archive" else None
        size_matches = size == expected_bytes if expected_bytes is not None else None
        # Never hash a growing partial download and never equate non-emptiness
        # with a verified dataset.  The clean ZIP has no pinned digest here.
        md5_value = md5(path) if size_matches else None
        integrity_verified = bool(
            size_matches and md5_value == AGENTICFLICT_EXPECTED_MD5
        )
        candidates.append({
            "label": label,
            "path": str(path),
            "present_nonempty": size > 0,
            "bytes": size,
            "expected_bytes": expected_bytes,
            "size_matches": size_matches,
            "expected_md5": AGENTICFLICT_EXPECTED_MD5 if expected_bytes is not None else None,
            "observed_md5": md5_value,
            "integrity_verified": integrity_verified,
            "sha256": sha256(path) if integrity_verified else None,
        })
    dataset_ready = any(x["integrity_verified"] for x in candidates)
    return {
        "official_repository": git_metadata(official_repo),
        "official_sources": [
            "https://arxiv.org/abs/2604.03551",
            "https://zenodo.org/records/19396917",
            "https://github.com/unlv-evol/AgenticFlict",
        ],
        "download_attempts": candidates,
        "dataset_records_available": dataset_ready,
        "candidate_record_count": 0,
        "independent_executable_replay_count": 0,
        "confirmatory_real_agent_count": 0,
        "execution_blockers": [
            "no byte-complete and MD5-verified local PR archive is available",
            "record-level replay requires repo_full_name, base_oid, and head_oid for each selected PR",
            "official code does not bundle the PR records or raw source snapshots",
            "repository accessibility and pinned commit availability have not been tested for any selected record",
            "textual conflict replay alone would not establish tests, CIR, Delta, Pi, or Pi_obs",
        ],
        "real_agent_results": {"CIR": None, "Delta": None, "Pi": None, "Pi_obs": None},
    }


def build_report(args: argparse.Namespace) -> dict[str, Any]:
    t1 = audit_t1(args.sample, args.dataset, args.cooperbench_repo)
    t2 = audit_t2(args.agenticflict_repo, args.agenticflict_archive, args.agenticflict_clean_zip)
    return {
        "schema": SCHEMA,
        "evidence_tier": "static task-set admission and source acquisition; NOT real-agent execution",
        "seed": EXPECTED_SAMPLE_SEED,
        "python": sys.version,
        "platform": sys.platform,
        "executables": {name: shutil.which(name) for name in ("docker", "podman", "git", "bash")},
        "python_packages": {
            name: importlib.util.find_spec(name) is not None for name in ("cooperbench", "pytest")
        },
        "t1_cooperbench": t1,
        "t2_agenticflict": t2,
        "summary": {
            "static_t1_pass": t1["static_pass_count"],
            "executable_t1_admitted": t1["executable_admitted_count"],
            "executable_t2_replay": t2["independent_executable_replay_count"],
            "execution_ready": False,
            "real_agent_metrics": {"CIR": None, "Delta": None, "Pi": None, "Pi_obs": None},
        },
    }


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    experiments = root / "experiments"
    compat = root / "agents-compat-matrix"
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=Path, default=compat / "results/task_sample_40.json")
    ap.add_argument("--dataset", type=Path, default=compat / "external/CooperBench/dataset")
    ap.add_argument("--cooperbench-repo", type=Path, default=compat / "external/CooperBench")
    ap.add_argument("--agenticflict-repo", type=Path, default=experiments / "assets/agenticflict/AgenticFlict")
    ap.add_argument("--agenticflict-archive", type=Path, default=experiments / "assets/agenticflict/AgenticFlict.tar.gz")
    ap.add_argument("--agenticflict-clean-zip", type=Path, default=experiments / "assets/agenticflict/agenticflict_clean.zip")
    ap.add_argument("--out", type=Path, default=experiments / "results/agent_task_admission/validation.json")
    args = ap.parse_args()
    report = build_report(args)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(json.dumps(report["summary"], indent=2, sort_keys=True))
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
