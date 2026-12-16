"""Recover residual worktrees only after the multilanguage campaign is sealed.

Original stage JSON files are immutable evidence. Cleanup recovery is recorded separately.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from typing import Any

from pipeline.agenticflict_replay import atomic_json
from pipeline.t1_multilanguage_reference import TASK_SPECS, utc_now

ARCHIVES = {
    "python_outlines_task1655_feature2_feature4__chardet_failure_01": "python_outlines_task1655_feature2_feature4",
    "typescript_react_hook_form_task85_feature1_feature5__npmmirror_407_failure_01": "typescript_react_hook_form_task85_feature1_feature5",
}


def command(cmd: list[str], timeout: int = 1800) -> dict[str, Any]:
    started = utc_now()
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return {"cmd": cmd, "returncode": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr, "started_at": started, "finished_at": utc_now()}
    except subprocess.TimeoutExpired as exc:
        return {"cmd": cmd, "returncode": None, "stdout": exc.stdout or "", "stderr": f"TimeoutExpired({timeout})", "started_at": started, "finished_at": utc_now()}


def recover(out_root: Path) -> dict[str, Any]:
    out_root = out_root.resolve()
    experiments = out_root.parents[2]
    cache = experiments / "assets/cooperbench/repo_cache"
    summary_path = out_root / "summary.json"
    if not summary_path.is_file():
        raise RuntimeError("refuse cleanup before global summary is sealed")
    rows = []
    directories = [(spec["key"], spec) for spec in TASK_SPECS]
    by_key = {spec["key"]: spec for spec in TASK_SPECS}
    directories += [(archive, by_key[key]) for archive, key in ARCHIVES.items()]
    for directory_name, spec in directories:
        task_dir = (out_root / directory_name).resolve()
        work_dir = (task_dir / "work").resolve()
        if work_dir.parent != task_dir or not work_dir.is_dir():
            continue
        safe = spec["slug"].replace("/", "__")
        repo = (cache / f"{safe}__{hashlib.sha1(spec['slug'].encode()).hexdigest()[:12]}").resolve()
        for worktree in sorted(work_dir.iterdir()):
            worktree = worktree.resolve()
            if worktree.parent != work_dir or not worktree.is_dir():
                raise RuntimeError(f"unsafe or non-directory residual: {worktree}")
            remove = command(["git", "-C", str(repo), "worktree", "remove", "--force", str(worktree)])
            commands = [remove]
            fallback = None
            if worktree.exists():
                try:
                    shutil.rmtree(worktree)
                    fallback = {"operation": "shutil.rmtree", "ok": True}
                except Exception as exc:
                    fallback = {"operation": "shutil.rmtree", "ok": False, "error": repr(exc)}
            prune = command(["git", "-C", str(repo), "worktree", "prune", "--expire", "now"], timeout=120)
            commands.append(prune)
            rows.append({
                "directory": directory_name, "task_key": spec["key"],
                "worktree": str(worktree), "repo": str(repo),
                "removed": not worktree.exists(), "fallback": fallback, "commands": commands,
            })
    # Remove only empty whitelisted work directories after their children are gone.
    for directory_name, _spec in directories:
        work = out_root / directory_name / "work"
        if work.is_dir() and not any(work.iterdir()):
            work.rmdir()
    residual_after = []
    for directory_name, _spec in directories:
        work = out_root / directory_name / "work"
        if work.is_dir():
            residual_after.extend(str(p) for p in work.iterdir())
    task_outcomes = []
    for spec in TASK_SPECS:
        task_dir = out_root / spec["key"]
        stages = [json.loads(p.read_text()) for p in sorted((task_dir / "stages").glob("*.json"))]
        stage_rows = []
        for stage in stages:
            add = next((c for c in stage["commands"] if "worktree" in c["cmd"] and "add" in c["cmd"]), None)
            worktree = Path(add["cmd"][add["cmd"].index("add") + 2]).resolve() if add else None
            reference_ok = stage["failure_class"] is None and stage["dependency_install_verified"] and stage["base_checkout_verified"]
            stage_rows.append({
                "stage": stage["stage"], "reference_execution_succeeded": reference_ok,
                "initial_stage_passed": stage["passed"], "initial_cleanup_ok": stage["cleanup_ok"],
                "worktree": str(worktree) if worktree else None,
                "worktree_absent_after_recovery": worktree is not None and not worktree.exists(),
            })
        reference_all = len(stages) == 5 and all(s["reference_execution_succeeded"] for s in stage_rows)
        cleanup_all = len(stages) == 5 and all(s["worktree_absent_after_recovery"] for s in stage_rows)
        task_outcomes.append({
            "task_key": spec["key"], "language": spec["language"],
            "strict_initial_local_reference_admission": len(stages) == 5 and all(s["initial_stage_passed"] for s in stage_rows),
            "all_reference_executions_succeeded": reference_all,
            "all_stage_worktrees_absent_after_recovery": cleanup_all,
            "local_reference_admission_after_cleanup_recovery": reference_all and cleanup_all,
            "stages": stage_rows,
        })
    go_path = out_root.parent / "executable_probe/summary.json"
    go_admitted = json.loads(go_path.read_text()).get("local_reference_admission") is True
    recovered_batch = sum(t["local_reference_admission_after_cleanup_recovery"] for t in task_outcomes)
    recovered_summary = {
        "schema": "t1-post-cleanup-reference-admission-v1",
        "evidence_tier": "derived local public reference admission after verified cleanup recovery; NOT real-agent execution",
        "strict_initial_batch_count": sum(t["strict_initial_local_reference_admission"] for t in task_outcomes),
        "post_cleanup_batch_count": recovered_batch,
        "prior_go_local_reference_admission": go_admitted,
        "post_cleanup_cumulative_count": recovered_batch + int(go_admitted),
        "cumulative_frozen_task_count": 40,
        "confirmatory_t1_count": 0, "confirmatory_real_agent_count": 0,
        "real_agent_results": {"CIR": None, "Delta": None, "Pi": None, "Pi_obs": None},
        "tasks": task_outcomes,
        "note": "Initial stage JSON remains unchanged. This derived view requires every reference command to have succeeded and every original stage worktree to be absent after separately logged cleanup recovery.",
    }
    result = {
        "schema": "t1-multilanguage-cleanup-recovery-v2",
        "evidence_tier": "infrastructure cleanup recovery; does not alter reference-test evidence",
        "started_from_sealed_summary": str(summary_path),
        "summary_sha256_at_cleanup": hashlib.sha256(summary_path.read_bytes()).hexdigest(),
        "residual_count_before": len(rows),
        "residual_count_after": len(residual_after),
        "residual_paths_after": residual_after,
        "all_residuals_removed": not residual_after,
        "whitelist_includes_unsealed_python_archive": True,
        "stage_json_modified": False,
        "post_cleanup_reference_admission": recovered_summary,
        "rows": rows,
        "finished_at": utc_now(),
    }
    atomic_json(out_root / "recovered_admission.json", recovered_summary)
    atomic_json(out_root / "cleanup_recovery.json", result)
    return result


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    result = recover(root / "results/agent_task_admission/multilanguage_reference")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not result["all_residuals_removed"]:
        raise SystemExit(1)
