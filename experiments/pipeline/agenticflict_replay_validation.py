#!/usr/bin/env python3
"""Algorithm-only validation of the AgenticFlict replay adapter.

The two local repositories are synthetic fixtures.  They exercise the pinned
official merge routine but never count toward the real T2 replay quota.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from typing import Any

from pipeline.agenticflict_replay import (
    NULL_AGENT_RESULTS,
    OFFICIAL_COMMIT,
    OfficialMerge,
    atomic_json,
    normalize_row,
    replay_record,
    run_replay_campaign,
    select_records,
)


def git(repo: Path, *args: str) -> str:
    env = dict(os.environ)
    env.update({
        "GIT_AUTHOR_NAME": "Fixture",
        "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
        "GIT_COMMITTER_NAME": "Fixture",
        "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
        "GIT_AUTHOR_DATE": "2026-01-01T00:00:00+00:00",
        "GIT_COMMITTER_DATE": "2026-01-01T00:00:00+00:00",
        "GIT_TERMINAL_PROMPT": "0",
    })
    p = subprocess.run(["git", "-C", str(repo), *args], env=env, text=True, capture_output=True)
    if p.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {p.stderr}")
    return p.stdout.strip()


def make_fixture(root: Path, name: str, conflict: bool) -> tuple[Path, dict[str, Any]]:
    repo = root / name
    repo.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True, capture_output=True)
    git(repo, "config", "user.name", "Fixture")
    git(repo, "config", "user.email", "fixture@example.invalid")
    (repo / "a.txt").write_text("initial\n")
    git(repo, "add", "a.txt")
    git(repo, "commit", "-q", "-m", "initial")
    git(repo, "checkout", "-q", "-b", "agent")
    if conflict:
        (repo / "a.txt").write_text("agent side\n")
        git(repo, "add", "a.txt")
    else:
        (repo / "b.txt").write_text("new independent file\n")
        git(repo, "add", "b.txt")
    git(repo, "commit", "-q", "-m", "agent change")
    head = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "main")
    (repo / "a.txt").write_text("base side\n" if conflict else "base independent change\n")
    git(repo, "add", "a.txt")
    git(repo, "commit", "-q", "-m", "base change")
    base = git(repo, "rev-parse", "HEAD")
    raw = {
        "pr_key": f"fixture/{name}#1",
        "repo_full_name": f"fixture/{name}",
        "pr_number": "1",
        "agent": "synthetic-fixture",
        "base_oid": base,
        "head_oid": head,
        "conflict_label": str(conflict),
        "simulation_mode": "algorithm_fixture",
    }
    return repo, normalize_row(raw, 2)


def validate(official_repo: Path, out_dir: Path) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def check(name: str, passed: bool, detail: Any = None) -> None:
        checks.append({"name": name, "pass": bool(passed), "detail": detail})

    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="agenticflict-fixture-") as td:
        temp = Path(td)
        conflict_repo, conflict_row = make_fixture(temp, "conflict", True)
        clean_repo, clean_row = make_fixture(temp, "clean", False)
        official = OfficialMerge(official_repo)
        conflict = replay_record(
            conflict_row, official, temp / "cache", temp / "work", out_dir,
            allow_local_fixture=True, fixture_repo_url=str(conflict_repo),
        )
        clean = replay_record(
            clean_row, official, temp / "cache", temp / "work", out_dir,
            allow_local_fixture=True, fixture_repo_url=str(clean_repo),
        )

    check("official source pinned", official.metadata["head"] == OFFICIAL_COMMIT, official.metadata)
    check("conflict fixture executes", conflict["executable_replay"] and conflict["status"] == "textual_conflict", conflict["status"])
    check("clean fixture executes", clean["executable_replay"] and clean["status"] == "clean_merge", clean["status"])
    check(
        "official conflict metrics and label agree",
        conflict["label_match"] is True and conflict["metrics"]["num_conflict_hunks"] == 1,
        conflict["metrics"],
    )
    check("clean label agrees", clean["label_match"] is True and clean["observed_conflict"] is False)
    check(
        "official no-commit merge was actually invoked",
        any("merge" in rec["cmd"] and "--no-commit" in rec["cmd"] for rec in conflict["commands"] + clean["commands"]),
    )
    check(
        "raw source previews are not exported",
        all("ours_preview" not in r and "theirs_preview" not in r for r in conflict["regions"]),
    )
    check("fixture worktrees cleaned", conflict["cleanup_ok"] and clean["cleanup_ok"])
    check(
        "fixtures never become real-agent results",
        conflict["real_agent_results"] == NULL_AGENT_RESULTS == clean["real_agent_results"]
        and "NOT a T2 record" in conflict["evidence_tier"],
    )

    candidates = []
    for i in range(40):
        repo = f"fixture/repo{i % 20}"
        raw = {
            "pr_key": f"{repo}#{i + 1}",
            "repo_full_name": repo,
            "pr_number": str(i + 1),
            "base_oid": hashlib.sha256(f"base-{i}".encode()).hexdigest()[:40],
            "head_oid": hashlib.sha256(f"head-{i}".encode()).hexdigest()[:40],
            "conflict_label": str(i % 2 == 0),
        }
        candidates.append(normalize_row(raw, i + 2))
    selected1, audit1 = select_records(candidates, 20)
    selected2, audit2 = select_records(candidates, 20)
    check("fixed-seed selection is reproducible", audit1["selection_sha256"] == audit2["selection_sha256"])
    check(
        "selection is balanced and repository-diverse",
        audit1["selected_label_counts"] == {"True": 10, "False": 10}
        and audit1["selected_repository_count"] == 20,
        audit1,
    )
    try:
        run_replay_campaign(Path("missing.csv"), official_repo, out_dir / "must_not_exist", temp / "unused", sample_size=19)
        floor_rejected = False
    except ValueError:
        floor_rejected = True
    check("real CLI refuses fewer than twenty records", floor_rejected and not (out_dir / "must_not_exist").exists())

    return {
        "schema": "agenticflict-replay-adapter-validation-v1",
        "evidence_tier": "algorithm fixture using the official merge adapter; NOT real T2 record replay",
        "all_checks_pass": all(c["pass"] for c in checks),
        "check_count": len(checks),
        "checks": checks,
        "independent_executable_t2_replay_count": 0,
        "confirmatory_real_agent_count": 0,
        "real_agent_results": dict(NULL_AGENT_RESULTS),
        "official_repository": official.metadata,
        "official_git_ops_sha256": official.source_sha256,
        "python": sys.version,
    }


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    experiments = root / "experiments"
    ap = argparse.ArgumentParser()
    ap.add_argument("--official-repo", type=Path, default=experiments / "assets/agenticflict/AgenticFlict")
    ap.add_argument("--out", type=Path, default=experiments / "results/agenticflict_replay/validation")
    args = ap.parse_args()
    report = validate(args.official_repo, args.out)
    atomic_json(args.out / "validation.json", report)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["all_checks_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
