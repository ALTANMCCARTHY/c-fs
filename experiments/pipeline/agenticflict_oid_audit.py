"""Paired diagnosis for the GitHub-OID versus simulation-OID replay error.

This is an adapter audit, not the preregistered frozen sample.  It reruns only
records whose previous label mismatch is explained by using raw GitHub anchors
instead of the official closed-PR simulation anchors.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from pipeline.agenticflict_replay import (
    SEED, OfficialMerge, NULL_AGENT_RESULTS, atomic_json, canonical, digest_text,
    read_candidates, replay_record,
)


def run_oid_audit(root: Path, cache: Path, official_repo: Path, out_dir: Path) -> dict[str, Any]:
    root = root.resolve()
    cache = cache.resolve()
    official_repo = official_repo.resolve()
    out_dir = out_dir.resolve()
    previous = root / "formal_github_oid_semantics_failure"
    csv_path = root / "archive_preflight/pr_table.csv"
    candidates, candidate_audit = read_candidates(csv_path)
    by_key: dict[str, list[dict[str, Any]]] = {}
    for row in candidates:
        by_key.setdefault(row["pr_key"], []).append(row)
    previous_records = []
    for path in sorted((previous / "records").glob("*.json")):
        obj = json.loads(path.read_text())
        if obj.get("label_match") is False:
            previous_records.append((path, obj))
    if len(previous_records) != 7:
        raise ValueError(f"paired audit expects exactly seven prior mismatches, got {len(previous_records)}")
    official = OfficialMerge(official_repo)
    rows = []
    out_dir.mkdir(parents=True, exist_ok=True)
    for old_path, old in previous_records:
        matches = by_key.get(old["pr_key"], [])
        if len(matches) != 1:
            raise ValueError(f"corrected candidate is not unique for {old['pr_key']}: {len(matches)}")
        corrected = matches[0]
        if corrected["oid_source"] != "raw_simulation_oids":
            raise ValueError("paired audit refuses non-simulation OIDs")
        result = replay_record(corrected, official, cache, out_dir / "work", out_dir)
        row = {
            "pr_key": old["pr_key"],
            "simulation_mode": corrected["simulation_mode"],
            "old_github_base_oid": old["base_oid"],
            "old_github_head_oid": old["head_oid"],
            "corrected_base_sim_oid": corrected["base_oid"],
            "corrected_head_sim_oid": corrected["head_oid"],
            "base_changed": old["base_oid"] != corrected["base_oid"],
            "head_changed": old["head_oid"] != corrected["head_oid"],
            "old_status": old["status"],
            "old_observed_conflict": old["observed_conflict"],
            "expected_conflict": old["expected_conflict"],
            "corrected_status": result["status"],
            "corrected_observed_conflict": result["observed_conflict"],
            "corrected_label_match": result["label_match"],
            "corrected_cleanup_ok": result["cleanup_ok"],
            "corrected_result_path": result["result_path"],
            "old_record_path": str(old_path),
            "source_row_sha256": corrected["source_row_sha256"],
        }
        rows.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
    summary = {
        "schema": "agenticflict-oid-semantics-paired-audit-v1",
        "evidence_tier": "paired_public_record_adapter_audit; NOT real-agent execution",
        "seed": SEED,
        "paired_record_count": len(rows),
        "base_changed_count": sum(row["base_changed"] for row in rows),
        "head_changed_count": sum(row["head_changed"] for row in rows),
        "corrected_label_match_count": sum(row["corrected_label_match"] is True for row in rows),
        "corrected_label_mismatch_count": sum(row["corrected_label_match"] is False for row in rows),
        "corrected_infrastructure_error_count": sum(row["corrected_status"] == "infrastructure_error" for row in rows),
        "all_cleanup_ok": all(row["corrected_cleanup_ok"] for row in rows),
        "candidate_audit": candidate_audit,
        "previous_run_config_sha256": digest_text(canonical(json.loads((previous / "run_config.json").read_text()))),
        "official_extractor_sha256": hashlib.sha256((official_repo / "src/extractor.py").read_bytes()).hexdigest(),
        "official_git_ops_sha256": official.source_sha256,
        "rows": rows,
        "note": "The prior mismatches used GitHub-reported base/head OIDs. This paired audit uses the official RAW base_sim_oid/head_sim_oid. It does not replace the corrected fresh frozen sample and supplies no real-agent metric.",
        "real_agent_results": dict(NULL_AGENT_RESULTS),
    }
    atomic_json(out_dir / "summary.json", summary)
    return summary


if __name__ == "__main__":
    base = Path(__file__).resolve().parents[1]
    result = run_oid_audit(
        base / "results/agenticflict_replay",
        base / "assets/agenticflict/repo_cache",
        base / "assets/agenticflict/AgenticFlict",
        base / "results/agenticflict_replay/oid_semantics_paired",
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
