#!/usr/bin/env python3
"""Independent record-level replay for the pinned AgenticFlict release.

This is not an LLM-agent experiment.  It verifies textual Git merge labels from
public, pinned base/head commits using the official AgenticFlict merge routine.
The production CLI is deliberately limited to public GitHub repository slugs;
local fixture repositories are accepted only by explicitly marked test code.
"""
from __future__ import annotations

import argparse
import collections
import csv
import dataclasses
import datetime as dt
import hashlib
import importlib
import json
import os
from pathlib import Path
import platform
import random
import re
import shutil
import subprocess
import sys
import tempfile
import traceback
from typing import Any
import uuid

SCHEMA = "agenticflict-record-replay-v1"
SEED = 20261207
MIN_REAL_SAMPLE = 20
OFFICIAL_COMMIT = "e050289d12c37d90e81f90886a0ecde9a683385a"
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
HEX40 = re.compile(r"^[0-9a-f]{40}$")
NULL_AGENT_RESULTS = {"CIR": None, "Delta": None, "Pi": None, "Pi_obs": None}


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def digest_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def digest_text(value: str) -> str:
    return digest_bytes(value.encode("utf-8"))


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def atomic_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
    os.replace(tmp, path)


def run_command(cmd: list[str], cwd: Path | None = None, timeout: int = 300) -> dict[str, Any]:
    env = dict(os.environ)
    env.update({
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_EDITOR": ":",
        "GIT_AUTHOR_NAME": "AgenticFlict Replay",
        "GIT_AUTHOR_EMAIL": "replay@example.invalid",
        "GIT_COMMITTER_NAME": "AgenticFlict Replay",
        "GIT_COMMITTER_EMAIL": "replay@example.invalid",
        "GIT_AUTHOR_DATE": "2026-12-07T00:00:00+00:00",
        "GIT_COMMITTER_DATE": "2026-12-07T00:00:00+00:00",
        "LC_ALL": "C",
    })
    try:
        p = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd else None,
            env=env,
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        return {
            "cmd": cmd,
            "cwd": str(cwd) if cwd else None,
            "returncode": p.returncode,
            "stdout": p.stdout,
            "stderr": p.stderr,
        }
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {
            "cmd": cmd,
            "cwd": str(cwd) if cwd else None,
            "returncode": None,
            "stdout": "",
            "stderr": repr(exc),
        }


def git_metadata(repo: Path) -> dict[str, Any]:
    head = run_command(["git", "-C", str(repo), "rev-parse", "HEAD"])
    status = run_command(["git", "-C", str(repo), "status", "--porcelain"])
    return {
        "path": str(repo),
        "head": head["stdout"].strip() if head["returncode"] == 0 else None,
        "worktree_clean": status["returncode"] == 0 and not status["stdout"].strip(),
    }


def valid_repo_slug(value: str) -> bool:
    return bool(REPO_RE.fullmatch(value)) and all(part not in {".", ".."} for part in value.split("/"))


def parse_bool(value: Any) -> bool | None:
    text = str(value).strip().lower()
    if text in {"true", "1", "yes"}:
        return True
    if text in {"false", "0", "no"}:
        return False
    return None


def normalize_row(row: dict[str, Any], row_number: int) -> dict[str, Any]:
    repo = str(row.get("repo_full_name", "")).strip()
    github_base = str(row.get("base_oid", "")).strip().lower()
    github_head = str(row.get("head_oid", "")).strip().lower()
    # In the official RAW table, base_oid/head_oid are the GitHub-reported
    # anchors.  Closed-unmerged PRs are simulated at base_sim_oid instead.
    # Using the GitHub base for those rows replays a different merge.  Clean
    # tables remove the simulation columns and therefore cannot establish
    # closed-PR replay equivalence; local fixtures retain the explicit fallback.
    has_simulation_schema = "base_sim_oid" in row or "head_sim_oid" in row
    if has_simulation_schema:
        base = str(row.get("base_sim_oid", "")).strip().lower()
        head = str(row.get("head_sim_oid", "")).strip().lower()
        oid_source = "raw_simulation_oids"
    else:
        base = github_base
        head = github_head
        oid_source = "github_oids_fallback_fixtures_or_clean_only"
    pr_number = str(row.get("pr_number", "")).strip()
    pr_key = str(row.get("pr_key", "")).strip() or f"{repo}#{pr_number}"
    errors = []
    if not valid_repo_slug(repo):
        errors.append("invalid_repo_full_name")
    if not HEX40.fullmatch(base):
        errors.append("invalid_base_oid")
    if not HEX40.fullmatch(head):
        errors.append("invalid_head_oid")
    if base == head:
        errors.append("base_equals_head")
    if not pr_number.isdigit():
        errors.append("invalid_pr_number")
    if not pr_key:
        errors.append("missing_pr_key")
    return {
        "pr_key": pr_key,
        "repo_full_name": repo,
        "pr_number": int(pr_number) if pr_number.isdigit() else None,
        "agent": str(row.get("agent", "")).strip() or None,
        "base_oid": base,
        "head_oid": head,
        "github_base_oid": github_base,
        "github_head_oid": github_head,
        "oid_source": oid_source,
        "conflict_label": parse_bool(row.get("conflict_label")),
        "simulation_mode": str(row.get("simulation_mode", "")).strip() or None,
        "source_row_number": row_number,
        "source_row_sha256": digest_text(canonical(row)),
        "errors": errors,
    }


def read_candidates(csv_path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    with csv_path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        fields = reader.fieldnames or []
        required = {"repo_full_name", "pr_number", "base_oid", "head_oid"}
        missing = sorted(required - set(fields))
        if missing:
            raise ValueError(f"missing required CSV columns: {missing}")
        rows = [normalize_row(row, i) for i, row in enumerate(reader, start=2)]
    reason_counts = collections.Counter()
    valid = []
    seen_keys = set()
    seen_pairs = set()
    for row in rows:
        reasons = list(row["errors"])
        identity = (row["repo_full_name"], row["base_oid"], row["head_oid"])
        if row["pr_key"] in seen_keys:
            reasons.append("duplicate_pr_key")
        if identity in seen_pairs:
            reasons.append("duplicate_repo_base_head")
        if reasons:
            reason_counts.update(reasons)
            continue
        seen_keys.add(row["pr_key"])
        seen_pairs.add(identity)
        valid.append(row)
    audit = {
        "input_row_count": len(rows),
        "valid_candidate_count": len(valid),
        "excluded_row_count": len(rows) - len(valid),
        "exclusion_reason_counts": dict(sorted(reason_counts.items())),
        "oid_source_counts_all_rows": dict(sorted(collections.Counter(r["oid_source"] for r in rows).items())),
        "oid_source_counts_valid_candidates": dict(sorted(collections.Counter(r["oid_source"] for r in valid).items())),
    }
    return valid, audit


def select_records(
    candidates: list[dict[str, Any]], sample_size: int, seed: int = SEED,
    max_per_repo: int = 1,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Deterministic conflict/non-conflict stratified sample, without replacement."""
    rng = random.Random(seed)
    groups = {True: [], False: [], None: []}
    for row in sorted(candidates, key=lambda x: x["pr_key"]):
        groups[row["conflict_label"]].append(row)

    def draw(group: list[dict[str, Any]], n: int, used_repos: set[str]) -> list[dict[str, Any]]:
        pool = list(group)
        rng.shuffle(pool)
        picked = []
        deferred = []
        for row in pool:
            if len(picked) >= n:
                break
            if row["repo_full_name"] in used_repos and len(picked) + len(deferred) < n:
                deferred.append(row)
                continue
            if row["repo_full_name"] in used_repos:
                continue
            picked.append(row)
            used_repos.add(row["repo_full_name"])
        return picked

    used: set[str] = set()
    selected: list[dict[str, Any]] = []
    strategy = "conflict-label-stratified; one repository per record where possible"
    if groups[True] and groups[False]:
        selected += draw(groups[True], sample_size // 2, used)
        selected += draw(groups[False], sample_size - len(selected), used)
        # Fill an under-full stratum only from the other labeled strata.
        if len(selected) < sample_size:
            remainder = [r for r in groups[True] + groups[False] if r not in selected]
            selected += draw(remainder, sample_size - len(selected), used)
    else:
        strategy = "unstratified deterministic random sample; one repository per record where possible"
        selected += draw(groups[True] + groups[False] + groups[None], sample_size, used)
    unique_shortfall = len(selected) < sample_size
    if unique_shortfall:
        chosen = {r["pr_key"] for r in selected}
        remainder = [r for r in groups[True] + groups[False] + groups[None] if r["pr_key"] not in chosen]
        rng.shuffle(remainder)
        selected += remainder[: sample_size - len(selected)]
    if len(selected) < sample_size:
        raise ValueError(f"only {len(selected)} selectable records, need {sample_size}")
    rng.shuffle(selected)
    audit = {
        "seed": seed,
        "sample_size": sample_size,
        "max_per_repo_target": max_per_repo,
        "strategy": strategy,
        "available_label_counts": {str(k): len(v) for k, v in groups.items()},
        "selected_label_counts": dict(collections.Counter(str(r["conflict_label"]) for r in selected)),
        "selected_repository_count": len({r["repo_full_name"] for r in selected}),
        "unique_repository_shortfall_required_reuse": unique_shortfall,
        "selected_pr_keys": [r["pr_key"] for r in selected],
        "selection_sha256": digest_text(canonical(selected)),
    }
    return selected, audit


class OfficialMerge:
    def __init__(self, official_repo: Path):
        self.official_repo = official_repo.resolve()
        self.metadata = git_metadata(self.official_repo)
        if self.metadata["head"] != OFFICIAL_COMMIT:
            raise ValueError(f"official repository is not at pinned commit {OFFICIAL_COMMIT}")
        src = self.official_repo / "src"
        sys.path.insert(0, str(src))
        self.module = importlib.import_module("git_ops")
        if Path(self.module.__file__).resolve() != src / "git_ops.py":
            raise RuntimeError("imported git_ops is not the pinned official implementation")
        self.source_sha256 = sha256(src / "git_ops.py")

    def merge(self, worktree: Path, base: str, head: str, commands: list[dict[str, Any]]) -> Any:
        original_run = self.module.run

        def traced(cmd: list[str], cwd: str | None = None, timeout: int = 300) -> tuple[int, str, str]:
            rec = run_command(cmd, Path(cwd) if cwd else None, timeout)
            commands.append(rec)
            return rec["returncode"] if rec["returncode"] is not None else 124, rec["stdout"], rec["stderr"]

        self.module.run = traced
        try:
            return self.module.merge_test(str(worktree), base, head)
        finally:
            self.module.run = original_run


def public_repo_url(repo_full_name: str) -> str:
    if not valid_repo_slug(repo_full_name):
        raise ValueError("production replay accepts only owner/repository GitHub slugs")
    return f"https://github.com/{repo_full_name}.git"


def ensure_repo(repo_full_name: str, repo_url: str, cache: Path, commands: list[dict[str, Any]]) -> Path:
    safe = repo_full_name.replace("/", "__")
    path = cache / f"{safe}__{hashlib.sha1(repo_full_name.encode()).hexdigest()[:12]}"
    if not path.exists():
        cache.mkdir(parents=True, exist_ok=True)
        rec = run_command(["git", "clone", "--filter=blob:none", "--no-checkout", repo_url, str(path)], timeout=600)
        commands.append(rec)
        if rec["returncode"] != 0:
            if path.exists():
                shutil.rmtree(path, ignore_errors=True)
            raise RuntimeError(f"clone_failed: {rec['stderr'][-1000:]}")
    if not (path / ".git").exists():
        raise RuntimeError(f"invalid repository cache: {path}")
    remote = run_command(["git", "-C", str(path), "remote", "get-url", "origin"])
    commands.append(remote)
    if remote["returncode"] != 0:
        raise RuntimeError("cached repository has no usable origin")
    return path


def ensure_commit(repo: Path, oid: str, pr_number: int | None, kind: str, commands: list[dict[str, Any]]) -> None:
    check = run_command(["git", "-C", str(repo), "cat-file", "-e", f"{oid}^{{commit}}"])
    commands.append(check)
    if check["returncode"] == 0:
        return
    attempts = [["git", "-C", str(repo), "fetch", "--no-tags", "origin", oid]]
    if kind == "head" and pr_number is not None:
        attempts.append(["git", "-C", str(repo), "fetch", "--no-tags", "origin", f"refs/pull/{pr_number}/head"])
    for cmd in attempts:
        rec = run_command(cmd, timeout=600)
        commands.append(rec)
        check = run_command(["git", "-C", str(repo), "cat-file", "-e", f"{oid}^{{commit}}"])
        commands.append(check)
        if check["returncode"] == 0:
            return
    raise RuntimeError(f"{kind}_commit_unavailable: {oid}")


def sanitized_regions(regions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    excluded = {"ours_preview", "theirs_preview", "ours_text", "theirs_text"}
    return [{k: v for k, v in region.items() if k not in excluded} for region in regions]


def replay_record(
    row: dict[str, Any], official: OfficialMerge, cache: Path, work_root: Path,
    out_dir: Path, *, allow_local_fixture: bool = False, fixture_repo_url: str | None = None,
) -> dict[str, Any]:
    # ``git -C <cache> worktree add <relative-path>`` resolves the worktree
    # against the cache repository, not the caller's cwd.  Normalize every path
    # before any Git command so later official ``cwd=worktree`` calls name the
    # same directory.  Relative-path production runs must not become spurious
    # infrastructure failures.
    cache = cache.resolve()
    work_root = work_root.resolve()
    out_dir = out_dir.resolve()
    started = dt.datetime.now(dt.timezone.utc).isoformat()
    commands: list[dict[str, Any]] = []
    worktree: Path | None = None
    repo: Path | None = None
    cleanup_ok = True
    evidence_tier = (
        "algorithm_fixture_official_merge_adapter; NOT a T2 record"
        if allow_local_fixture else
        "real_public_record_level_git_replay; NOT real-agent execution"
    )
    try:
        if allow_local_fixture:
            if not fixture_repo_url:
                raise ValueError("fixture replay requires an explicit local repository")
            repo_url = fixture_repo_url
        else:
            repo_url = public_repo_url(row["repo_full_name"])
        repo = ensure_repo(row["repo_full_name"], repo_url, cache, commands)
        ensure_commit(repo, row["base_oid"], row["pr_number"], "base", commands)
        ensure_commit(repo, row["head_oid"], row["pr_number"], "head", commands)
        work_root.mkdir(parents=True, exist_ok=True)
        worktree = work_root / f"replay-{uuid.uuid4().hex}"
        add = run_command(["git", "-C", str(repo), "worktree", "add", "--detach", str(worktree), row["base_oid"]], timeout=600)
        commands.append(add)
        if add["returncode"] != 0:
            raise RuntimeError(f"worktree_add_failed: {add['stderr'][-1000:]}")
        clean, metrics, regions, conflict_files, detail = official.merge(
            worktree, row["base_oid"], row["head_oid"], commands
        )
        typed_files = []
        for path in conflict_files:
            conflict_type, stage_mask = official.module.conflict_type_for_path(str(worktree), path)
            typed_files.append({"file_path": path, "conflict_type": conflict_type, "stage_mask": stage_mask})
        if clean:
            status = "clean_merge"
            observed_conflict = False
        elif metrics is not None and conflict_files:
            status = "textual_conflict"
            observed_conflict = True
        elif metrics is None:
            status = "infrastructure_error"
            observed_conflict = None
        else:
            status = "merge_error"
            observed_conflict = None
        metrics_dict = dataclasses.asdict(metrics) if metrics is not None else None
        error = None if status in {"clean_merge", "textual_conflict"} else detail
    except Exception as exc:
        status = "infrastructure_error"
        observed_conflict = None
        metrics_dict = None
        typed_files = []
        regions = []
        detail = repr(exc)
        error = traceback.format_exc()
    finally:
        if repo is not None and worktree is not None and worktree.exists():
            cleanup = run_command(["git", "-C", str(repo), "worktree", "remove", "--force", str(worktree)], timeout=120)
            commands.append(cleanup)
            cleanup_ok = cleanup["returncode"] == 0
            if not cleanup_ok and worktree.exists():
                shutil.rmtree(worktree, ignore_errors=True)

    expected = row["conflict_label"]
    result = {
        "schema": SCHEMA,
        "evidence_tier": evidence_tier,
        "pr_key": row["pr_key"],
        "repo_full_name": row["repo_full_name"],
        "pr_number": row["pr_number"],
        "agent": row.get("agent"),
        "base_oid": row["base_oid"],
        "head_oid": row["head_oid"],
        "github_base_oid": row.get("github_base_oid"),
        "github_head_oid": row.get("github_head_oid"),
        "oid_source": row.get("oid_source"),
        "simulation_mode": row.get("simulation_mode"),
        "source_row_sha256": row["source_row_sha256"],
        "status": status,
        "executable_replay": status in {"clean_merge", "textual_conflict"},
        "observed_conflict": observed_conflict,
        "expected_conflict": expected,
        "label_match": expected == observed_conflict if expected is not None and observed_conflict is not None else None,
        "metrics": metrics_dict,
        "conflict_files": typed_files,
        "regions": sanitized_regions(regions),
        "official_detail": detail,
        "error": error,
        "cleanup_ok": cleanup_ok,
        "commands": commands,
        "official_repository": official.metadata,
        "official_git_ops_sha256": official.source_sha256,
        "started_at": started,
        "finished_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "real_agent_results": dict(NULL_AGENT_RESULTS),
    }
    key = re.sub(r"[^A-Za-z0-9_.-]+", "_", row["pr_key"])
    result_path = out_dir / "records" / f"{key}-{digest_text(row['pr_key'])[:12]}.json"
    atomic_json(result_path, result)
    result["result_path"] = str(result_path)
    return result


def run_replay_campaign(
    csv_path: Path, official_repo: Path, out_dir: Path, cache: Path,
    *, sample_size: int = MIN_REAL_SAMPLE, seed: int = SEED,
) -> dict[str, Any]:
    csv_path = csv_path.resolve()
    out_dir = out_dir.resolve()
    cache = cache.resolve()
    if seed != SEED:
        raise ValueError(f"seed is frozen at {SEED}")
    if sample_size < MIN_REAL_SAMPLE:
        raise ValueError(f"real T2 replay requires at least {MIN_REAL_SAMPLE} records")
    candidates, candidate_audit = read_candidates(csv_path)
    if not candidates or any(row["oid_source"] != "raw_simulation_oids" for row in candidates):
        raise ValueError(
            "production replay requires the RAW table's base_sim_oid/head_sim_oid "
            "columns for every valid candidate; GitHub-only or CLEAN-table OIDs "
            "cannot reproduce closed_base_at_close merges"
        )
    selected, selection_audit = select_records(candidates, sample_size, seed)
    official = OfficialMerge(official_repo)
    out_dir.mkdir(parents=True, exist_ok=True)
    work_root = out_dir / "work"
    config = {
        "schema": SCHEMA,
        "evidence_tier": "real_public_record_level_git_replay; NOT real-agent execution",
        "oid_semantics": "base_oid/head_oid in replay records are RAW base_sim_oid/head_sim_oid; github_* preserve original GitHub anchors",
        "seed": seed,
        "sample_size": sample_size,
        "input_csv": str(csv_path),
        "input_csv_sha256": sha256(csv_path),
        "candidate_audit": candidate_audit,
        "selection_audit": selection_audit,
        "official_repository": official.metadata,
        "official_git_ops_sha256": official.source_sha256,
        "python": sys.version,
        "platform": platform.platform(),
        "git_version": run_command(["git", "--version"])["stdout"].strip(),
        "confirmatory_real_agent_count": 0,
        "real_agent_results": dict(NULL_AGENT_RESULTS),
    }
    config_path = out_dir / "run_config.json"
    if config_path.exists():
        previous = json.loads(config_path.read_text())
        for key in ("input_csv_sha256", "official_git_ops_sha256", "seed", "sample_size"):
            if previous.get(key) != config[key]:
                raise ValueError(f"existing output configuration differs at {key}; choose a new out_dir")
        if previous["selection_audit"]["selection_sha256"] != selection_audit["selection_sha256"]:
            raise ValueError("existing output has a different frozen selection")
    atomic_json(config_path, config)

    results = []
    resumed = 0
    for index, row in enumerate(selected, start=1):
        key = re.sub(r"[^A-Za-z0-9_.-]+", "_", row["pr_key"])
        path = out_dir / "records" / f"{key}-{digest_text(row['pr_key'])[:12]}.json"
        existing = None
        if path.exists():
            existing = json.loads(path.read_text())
        if (
            existing and existing.get("source_row_sha256") == row["source_row_sha256"]
            and existing.get("official_git_ops_sha256") == official.source_sha256
            and existing.get("executable_replay") is True
        ):
            existing["resumed_without_rerun"] = True
            result = existing
            resumed += 1
        else:
            result = replay_record(row, official, cache, work_root, out_dir)
        results.append(result)
        print(json.dumps({
            "index": index, "of": sample_size, "pr_key": row["pr_key"],
            "status": result["status"], "label_match": result["label_match"],
            "resumed_without_rerun": result.get("resumed_without_rerun", False),
        }, sort_keys=True), flush=True)
        summary = summarize(config, results, resumed)
        atomic_json(out_dir / "summary.json", summary)
    return summary


def summarize(config: dict[str, Any], results: list[dict[str, Any]], resumed: int) -> dict[str, Any]:
    executable = [r for r in results if r["executable_replay"]]
    labels = [r for r in executable if r["label_match"] is not None]
    return {
        "schema": SCHEMA,
        "evidence_tier": config["evidence_tier"],
        "selected_record_count": config["sample_size"],
        "processed_record_count": len(results),
        "independent_executable_replay_count": len(executable),
        "resumed_without_rerun_count": resumed,
        "status_counts": dict(collections.Counter(r["status"] for r in results)),
        "observed_conflict_count": sum(r["observed_conflict"] is True for r in executable),
        "label_comparable_count": len(labels),
        "label_match_count": sum(r["label_match"] is True for r in labels),
        "label_mismatch_count": sum(r["label_match"] is False for r in labels),
        "all_cleanup_ok": all(r["cleanup_ok"] for r in results),
        "confirmatory_real_agent_count": 0,
        "real_agent_results": dict(NULL_AGENT_RESULTS),
        "note": "Textual record replay cannot supply CIR, Delta, Pi, Pi_obs, wall/tail, throughput, or token metrics for real LLM agents.",
    }


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    experiments = root / "experiments"
    ap = argparse.ArgumentParser()
    ap.add_argument("--pr-csv", type=Path, required=True)
    ap.add_argument("--official-repo", type=Path, default=experiments / "assets/agenticflict/AgenticFlict")
    ap.add_argument("--out", type=Path, default=experiments / "results/agenticflict_replay/formal")
    ap.add_argument("--cache", type=Path, default=experiments / "assets/agenticflict/repo_cache")
    ap.add_argument("--sample-size", type=int, default=MIN_REAL_SAMPLE)
    ap.add_argument("--seed", type=int, default=SEED)
    args = ap.parse_args()
    summary = run_replay_campaign(
        args.pr_csv, args.official_repo, args.out, args.cache,
        sample_size=args.sample_size, seed=args.seed,
    )
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
