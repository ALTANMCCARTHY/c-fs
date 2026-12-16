"""Independent structural audit of the frozen AgenticFlict public-record replay."""
from __future__ import annotations

import collections
import hashlib
import json
from pathlib import Path
from typing import Any

from pipeline.agenticflict_replay import (
    NULL_AGENT_RESULTS, SEED, atomic_json, read_candidates, select_records,
)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def error_class(record: dict[str, Any]) -> str | None:
    if record["status"] != "infrastructure_error":
        return None
    text = record.get("error") or ""
    if "could not read Username" in text and "clone_failed" in text:
        return "anonymous_clone_unavailable"
    if "commit_unavailable" in text:
        return "pinned_commit_unavailable"
    return "other_infrastructure_error"


def audit_replay(experiments: Path) -> dict[str, Any]:
    experiments = experiments.resolve()
    formal = experiments / "results/agenticflict_replay/formal"
    config = json.loads((formal / "run_config.json").read_text())
    summary = json.loads((formal / "summary.json").read_text())
    candidates, _ = read_candidates(Path(config["input_csv"]))
    selected, selection = select_records(candidates, config["sample_size"], config["seed"])
    if config["seed"] != SEED:
        raise ValueError("unexpected seed")
    selected_by_key = {row["pr_key"]: row for row in selected}
    records = {}
    for path in sorted((formal / "records").glob("*.json")):
        obj = json.loads(path.read_text())
        if obj["pr_key"] in records:
            raise ValueError(f"duplicate result: {obj['pr_key']}")
        records[obj["pr_key"]] = (path, obj)
    if set(records) != set(selected_by_key):
        raise ValueError("selected/result key mismatch")
    rows = []
    structural_checks = []
    for key in selection["selected_pr_keys"]:
        path, record = records[key]
        row = selected_by_key[key]
        expected = row["conflict_label"]
        observed = record["observed_conflict"]
        status = record["status"]
        checks = {
            "source_row_sha256": record["source_row_sha256"] == row["source_row_sha256"],
            "simulation_base": record["base_oid"] == row["base_oid"],
            "simulation_head": record["head_oid"] == row["head_oid"],
            "raw_oid_source": record["oid_source"] == "raw_simulation_oids",
            "github_provenance": record["github_base_oid"] == row["github_base_oid"] and record["github_head_oid"] == row["github_head_oid"],
            "expected_label": record["expected_conflict"] == expected,
            "status_observation_consistent": (
                (status == "clean_merge" and observed is False)
                or (status == "textual_conflict" and observed is True)
                or (status == "infrastructure_error" and observed is None)
            ),
            "label_match_consistent": record["label_match"] == (expected == observed if observed is not None else None),
            "official_source": record["official_git_ops_sha256"] == config["official_git_ops_sha256"],
            "cleanup": record["cleanup_ok"] is True,
            "real_agent_null": record["real_agent_results"] == NULL_AGENT_RESULTS,
        }
        structural_checks.extend(checks.values())
        rows.append({
            "pr_key": key,
            "simulation_mode": row["simulation_mode"],
            "expected_conflict": expected,
            "observed_conflict": observed,
            "status": status,
            "label_match": record["label_match"],
            "error_class": error_class(record),
            "cleanup_ok": record["cleanup_ok"],
            "record_sha256": sha256(path),
            "checks": checks,
        })
    work = formal / "work"
    residual = sorted(str(p) for p in work.iterdir()) if work.exists() else []
    derived = {
        "processed": len(rows),
        "executable": sum(row["status"] in {"clean_merge", "textual_conflict"} for row in rows),
        "clean": sum(row["status"] == "clean_merge" for row in rows),
        "textual_conflict": sum(row["status"] == "textual_conflict" for row in rows),
        "infrastructure_error": sum(row["status"] == "infrastructure_error" for row in rows),
        "label_match": sum(row["label_match"] is True for row in rows),
        "label_mismatch": sum(row["label_match"] is False for row in rows),
    }
    count_checks = {
        "processed": summary["processed_record_count"] == derived["processed"],
        "executable": summary["independent_executable_replay_count"] == derived["executable"],
        "observed_conflict": summary["observed_conflict_count"] == derived["textual_conflict"],
        "status_counts": summary["status_counts"] == {
            "clean_merge": derived["clean"],
            "infrastructure_error": derived["infrastructure_error"],
            "textual_conflict": derived["textual_conflict"],
        },
        "label_match": summary["label_match_count"] == derived["label_match"],
        "label_mismatch": summary["label_mismatch_count"] == derived["label_mismatch"],
        "selection_reproduced": selection["selection_sha256"] == config["selection_audit"]["selection_sha256"],
        "selected_keys_reproduced": selection["selected_pr_keys"] == config["selection_audit"]["selected_pr_keys"],
        "summary_real_agent_null": summary["real_agent_results"] == NULL_AGENT_RESULTS,
        "no_residual_worktrees": not residual,
    }
    error_counts = collections.Counter(row["error_class"] for row in rows if row["error_class"])
    audit = {
        "schema": "agenticflict-replay-structural-audit-v1",
        "evidence_tier": "real_public_record_level_git_replay_audit; NOT real-agent execution",
        "derived_counts": derived,
        "infrastructure_error_class_counts": dict(sorted(error_counts.items())),
        "simulation_mode_counts": dict(sorted(collections.Counter(str(row["simulation_mode"]) for row in rows).items())),
        "count_and_selection_checks": count_checks,
        "all_record_structural_checks_pass": all(structural_checks),
        "all_count_and_selection_checks_pass": all(count_checks.values()),
        "residual_worktree_paths": residual,
        "run_config_sha256": sha256(formal / "run_config.json"),
        "summary_sha256": sha256(formal / "summary.json"),
        "replay_driver_sha256": sha256(experiments / "pipeline/agenticflict_replay.py"),
        "archive_preflight_sha256": sha256(experiments / "results/agenticflict_replay/archive_preflight/archive_audit.json"),
        "paired_oid_audit_sha256": sha256(experiments / "results/agenticflict_replay/oid_semantics_paired/summary.json"),
        "records": rows,
        "note": "Structural checks validate provenance and accounting, not the semantic success of coding agents. Anonymous clone failures remain missing infrastructure observations. No CIR, Delta, Pi, Pi_obs, latency, throughput or token metric is inferred.",
        "real_agent_results": dict(NULL_AGENT_RESULTS),
    }
    atomic_json(formal / "audit.json", audit)
    return audit


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    result = audit_replay(root)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not result["all_record_structural_checks_pass"] or not result["all_count_and_selection_checks_pass"]:
        raise SystemExit(1)
