"""Independent structural audit for the multilanguage T1 reference campaign."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from pipeline.agenticflict_replay import NULL_AGENT_RESULTS, atomic_json
from pipeline.t1_multilanguage_reference import TASK_SPECS


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def audit(out_root: Path) -> dict[str, Any]:
    out_root = out_root.resolve()
    summary = json.loads((out_root / "summary.json").read_text())
    rows = []
    all_checks = []
    for spec in TASK_SPECS:
        task_dir = out_root / spec["key"]
        task = json.loads((task_dir / "summary.json").read_text())
        stage_files = sorted((task_dir / "stages").glob("*.json"))
        stages = [json.loads(path.read_text()) for path in stage_files]
        expected_names = ["base", f"golden_{spec['features'][0]}", f"golden_{spec['features'][1]}", f"combined_gate_{spec['features'][0]}", f"combined_gate_{spec['features'][1]}"]
        checks = {
            "task_identity": task["task"]["repo"] == spec["repo"] and task["task"]["task"] == spec["task"] and task["task"]["features"] == spec["features"],
            "base_identity": task["base_commit"] == spec["base"],
            "five_stages_if_setup_completed": bool(task["setup_error"]) or [s["stage"] for s in task["stage_results"]] == expected_names,
            "stage_file_count": bool(task["setup_error"]) or len(stages) == 5,
            "stage_fingerprints": all(s["source_fingerprint"] == task["source_fingerprint"] for s in stages),
            "stage_base_commits": all(s["base_commit"] == spec["base"] for s in stages),
            "status_pass_consistent": all(s["passed"] == (s["status"] == "passed") for s in stages),
            "local_admission_consistent": task["local_reference_admission"] == (len(stages) == 5 and all(s["passed"] for s in stages)),
            "confirmatory_zero": task["confirmatory_t1_count"] == 0 and task["confirmatory_real_agent_count"] == 0 and not task["confirmatory_t1_admission"],
            "container_and_four_arm_false": not task["container_execution_verified"] and not task["four_arm_runner_integration_verified"],
            "real_agent_null": task["real_agent_results"] == NULL_AGENT_RESULTS,
            "summary_hash": summary["task_summary_sha256"][spec["key"]] == sha256(task_dir / "summary.json"),
        }
        command_checks = []
        for stage in stages:
            for command in stage["commands"]:
                cmd = command["cmd"]
                if spec["language"] == "TypeScript" and "pnpm" in " ".join(cmd):
                    command_checks.append("pnpm@8.15.9" in cmd)
                if spec["language"] == "Python" and cmd[:3] == ["uv", "venv", "--python"]:
                    command_checks.append(cmd[3] == "3.11")
                if spec["language"] == "Rust" and cmd and "cargo/bin/cargo" in cmd[0]:
                    command_checks.append(cmd[0].endswith("assets/toolchains/cargo/bin/cargo"))
        checks["toolchain_commands_pinned"] = all(command_checks)
        work = task_dir / "work"
        residual = sorted(str(p) for p in work.iterdir()) if work.exists() else []
        checks["no_residual_worktrees"] = not residual
        all_checks.extend(checks.values())
        rows.append({
            "task_key": spec["key"], "language": spec["language"],
            "local_reference_admission": task["local_reference_admission"],
            "setup_error": task["setup_error"],
            "stage_status_counts": {status: sum(s["status"] == status for s in stages) for status in sorted({s["status"] for s in stages})},
            "residual_worktree_paths": residual, "checks": checks,
            "task_summary_sha256": sha256(task_dir / "summary.json"),
        })
    go_path = out_root.parent / "executable_probe/summary.json"
    go_admitted = json.loads(go_path.read_text())["local_reference_admission"] is True
    batch = sum(row["local_reference_admission"] for row in rows)
    archive_names = [
        "python_outlines_task1655_feature2_feature4__chardet_failure_01",
        "typescript_react_hook_form_task85_feature1_feature5__npmmirror_407_failure_01",
    ]
    archive_residual = []
    for name in archive_names:
        work = out_root / name / "work"
        if work.is_dir():
            archive_residual.extend(str(p) for p in work.iterdir())
    cleanup_path = out_root / "cleanup_recovery.json"
    cleanup = json.loads(cleanup_path.read_text()) if cleanup_path.is_file() else {}
    recovered = cleanup.get("post_cleanup_reference_admission", {})
    recovered_tasks = recovered.get("tasks", [])
    recovered_checks = []
    for item in recovered_tasks:
        task_dir = out_root / item["task_key"]
        stages = [json.loads(p.read_text()) for p in sorted((task_dir / "stages").glob("*.json"))]
        expected_reference = len(stages) == 5 and all(s["failure_class"] is None and s["dependency_install_verified"] and s["base_checkout_verified"] for s in stages)
        expected_cleanup = len(stages) == 5
        for s in stages:
            add = next((c for c in s["commands"] if "worktree" in c["cmd"] and "add" in c["cmd"]), None)
            expected_cleanup = expected_cleanup and add is not None and not Path(add["cmd"][add["cmd"].index("add") + 2]).exists()
        recovered_checks.append(item["all_reference_executions_succeeded"] == expected_reference)
        recovered_checks.append(item["all_stage_worktrees_absent_after_recovery"] == expected_cleanup)
        recovered_checks.append(item["local_reference_admission_after_cleanup_recovery"] == (expected_reference and expected_cleanup))
    expected_recovered_batch = sum(t["local_reference_admission_after_cleanup_recovery"] for t in recovered_tasks)
    provenance = summary.get("adapter_recovery_provenance", {})
    constraint_path = Path(provenance.get("uv_constraint_path", "/nonexistent"))
    constraint_ok = constraint_path.is_file() and sha256(constraint_path) == provenance.get("uv_constraint_sha256") and "chardet>=3.0.2,<6" in constraint_path.read_text()
    global_checks = {
        "finalized_summary": bool(summary.get("finalizer_sha256")) and bool(summary.get("finalized_at")),
        "failure_archives_preserved": len(summary.get("development_failure_archives", [])) == 2 and all((out_root / name).is_dir() for name in archive_names),
        "python_constraint_provenance": constraint_ok,
        "cleanup_recovery_matches_summary": cleanup.get("summary_sha256_at_cleanup") == sha256(out_root / "summary.json"),
        "cleanup_recovery_complete": cleanup.get("all_residuals_removed") is True and cleanup.get("residual_count_after") == 0,
        "archive_residuals_removed": not archive_residual,
        "recovered_task_count": len(recovered_tasks) == 3 and all(recovered_checks),
        "recovered_batch_count": recovered.get("post_cleanup_batch_count") == expected_recovered_batch,
        "strict_initial_batch_count_preserved": recovered.get("strict_initial_batch_count") == batch,
        "recovered_cumulative_count": recovered.get("post_cleanup_cumulative_count") == expected_recovered_batch + int(go_admitted),
        "recovered_real_agent_null": recovered.get("real_agent_results") == NULL_AGENT_RESULTS and recovered.get("confirmatory_t1_count") == 0,
        "batch_count": summary["batch_local_reference_admission_count"] == batch,
        "cumulative_count": summary["cumulative_local_reference_admission_count"] == batch + int(go_admitted),
        "frozen_total": summary["cumulative_frozen_task_count"] == 40,
        "confirmatory_zero": summary["confirmatory_t1_count"] == 0 and summary["confirmatory_real_agent_count"] == 0 and not summary["confirmatory_t1_admission"],
        "container_and_four_arm_false": not summary["container_execution_verified"] and not summary["four_arm_runner_integration_verified"],
        "real_agent_null": summary["real_agent_results"] == NULL_AGENT_RESULTS,
    }
    all_checks.extend(global_checks.values())
    result = {
        "schema": "t1-multilanguage-reference-structural-audit-v1",
        "evidence_tier": "local public reference admission audit; NOT real-agent execution",
        "batch_local_reference_admission_count": batch,
        "cumulative_local_reference_admission_count": batch + int(go_admitted),
        "cumulative_frozen_task_count": 40,
        "global_checks": global_checks,
        "all_structural_checks_pass": all(all_checks),
        "tasks": rows,
        "archive_residual_paths": archive_residual,
        "post_cleanup_batch_count": recovered.get("post_cleanup_batch_count"),
        "post_cleanup_cumulative_count": recovered.get("post_cleanup_cumulative_count"),
        "cleanup_recovery_sha256": sha256(cleanup_path) if cleanup_path.is_file() else None,
        "recovered_admission_sha256": sha256(out_root / "recovered_admission.json") if (out_root / "recovered_admission.json").is_file() else None,
        "summary_sha256": sha256(out_root / "summary.json"),
        "driver_sha256": sha256(out_root.parents[2] / "pipeline/t1_multilanguage_reference.py"),
        "rust_wrapper_sha256": sha256(out_root.parents[2] / "pipeline/t1_rust_reference.py"),
        "finalizer_sha256": sha256(out_root.parents[2] / "pipeline/t1_multilanguage_finalize.py"),
        "cleanup_script_sha256": sha256(out_root.parents[2] / "pipeline/t1_multilanguage_cleanup.py"),
        "tests_sha256": sha256(out_root.parents[2] / "tests/test_t1_multilanguage_reference.py"),
        "real_agent_results": dict(NULL_AGENT_RESULTS),
        "note": "Audit validates provenance and accounting only. Local reference failures remain evidence; no failed stage is converted into a pass or an agent outcome.",
    }
    atomic_json(out_root / "audit.json", result)
    return result


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    result = audit(root / "results/agent_task_admission/multilanguage_reference")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not result["all_structural_checks_pass"]:
        raise SystemExit(1)
