#!/usr/bin/env python3
"""Finalize the completed ACK1 raw matrix without repeating any gated write."""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import datetime, timezone, timedelta
import difflib
import hashlib
import json
from pathlib import Path
import platform
import statistics
import sys

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT.parent
STABLE_DIFF = ROOT / "cfs" / "symbol" / "symbol_diff.py"
ACK1_DIFF = ROOT / "cfs" / "symbol" / "symbol_diff_ack1.py"
GATE = ROOT / "cfs" / "symbol" / "writegate_symbol.so"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--failure-log", required=True)
    args = ap.parse_args()
    root = Path(args.root).resolve()
    failure_log = Path(args.failure_log).resolve()
    summary_path = root / "summary.json"
    if summary_path.exists():
        raise SystemExit("summary already exists; refusing to overwrite")
    prereg = json.loads((root / "PREREGISTRATION.json").read_text(encoding="utf-8"))
    raw_path = root / "runs.jsonl"
    rows = [json.loads(line) for line in raw_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    planned = prereg["planned_real_gated_writes"]
    if len(rows) != planned:
        raise SystemExit(f"incomplete raw matrix: {len(rows)} != {planned}")
    execution_runner = root / "runner_failed_01.py"
    if not execution_runner.is_file():
        raise SystemExit("preserved execution runner missing")
    diff_text = "".join(difflib.unified_diff(
        STABLE_DIFF.read_text(encoding="utf-8").splitlines(keepends=True),
        ACK1_DIFF.read_text(encoding="utf-8").splitlines(keepends=True),
        fromfile="symbol_diff.py", tofile="symbol_diff_ack1.py"))
    diff_path = root / "symbol_diff_stable_to_ack1.diff"
    diff_path.write_text(diff_text, encoding="utf-8")
    counts = {}
    per_case = {}
    for arm in ("stable", "ack1"):
        ar = [r for r in rows if r["arm"] == arm]
        counts[arm] = {
            "writes": len(ar),
            "semantic_denial_cases": sum(r["expected"] == "deny" and r["family"] != "parse_failure" for r in ar),
            "compatible_or_unleased_admit_cases": sum(r["expected"] == "admit" for r in ar),
            "parse_failure_cases": sum(r["family"] == "parse_failure" for r in ar),
            "missed_refusals": sum(r["missed_refusal"] for r in ar),
            "false_refusals": sum(r["false_refusal"] for r in ar),
            "unexpected_final": sum(r["unexpected_final"] for r in ar),
            "direct_gate_mismatches": sum(r["direct_gate_mismatch"] for r in ar),
            "release_errors": sum(bool(r["release_error"]) for r in ar),
        }
        per_case[arm] = {}
        for case in prereg["cases"]:
            cr = [r for r in ar if r["case"] == case["name"]]
            per_case[arm][case["name"]] = {
                "writes": len(cr), "missed_refusals": sum(r["missed_refusal"] for r in cr),
                "false_refusals": sum(r["false_refusal"] for r in cr),
                "final_matches_ideal": sum(r["final_matches_ideal"] for r in cr),
            }
    hb = json.loads((ROOT / "campaign" / "heartbeat.json").read_text(encoding="utf-8"))
    cp = hb["latest_checkpoint"]
    refs = {
        "paper/main.pdf": cp["cmu"]["pdf_sha256"],
        "paper/main.tex": cp["cmu"]["tex_sha256"],
        "论文初稿_零配合多Agent写时协调.md": cp["chinese"]["sha256"],
        "paper/issta27/main.pdf": cp["issta27_candidate"]["pdf_sha256"],
        "paper/issta27/main.tex": cp["issta27_candidate"]["tex_sha256"],
        "paper/issta27/references.bib": cp["issta27_candidate"]["bib_sha256"],
        "paper/sais27/main.pdf": cp["sais"]["pdf_sha256"],
        "SAIS2027_匿名复现包_candidate.zip": cp["anonymous_package"]["zip_sha256"],
        "ISSTA2027_匿名复现包_candidate.zip": cp["issta27_candidate"]["zip_sha256"],
        "experiments/results/simulation_domestic16/simulated_records.jsonl": cp["design_simulation"]["raw_sha256"],
        "experiments/results/protocol_baseline_study/runs.jsonl": "9b0b8e3dd41640ebf34e4093ea237f3c24b5519e026defae90072a5d35b48e6d",
    }
    anchor_rows = {rel: {"reference_sha256": ref, "current_sha256": sha(PROJECT / rel),
                         "unchanged": sha(PROJECT / rel) == ref} for rel, ref in refs.items()}
    leftovers = [str(p.relative_to(root)) for p in root.rglob("*") if ".cfs-shadow-" in p.name]
    summary = {
        "schema": "ast-contract-semantics-formal-v1",
        "generated_at": datetime.now(timezone(timedelta(hours=8))).isoformat(),
        "seed": prereg["seed"], "repetitions_per_case_arm": prereg["repetitions_per_case_arm"],
        "cases": len(prereg["cases"]), "real_gated_writes": len(rows),
        "counts": counts, "per_case": per_case,
        "latency_ms_median": {arm: statistics.median([r["latency_s"] for r in rows if r["arm"] == arm]) * 1000
                              for arm in ("stable", "ack1")},
        "predicted_stable_semantic_misses": prereg["predicted_stable_semantic_misses"],
        "observed_stable_semantic_miss_cases": sorted(k for k, v in per_case["stable"].items() if v["missed_refusals"]),
        "ack1_success_criterion_met": counts["ack1"]["missed_refusals"] == 0 and counts["ack1"]["false_refusals"] == 0
                                      and counts["ack1"]["unexpected_final"] == 0 and counts["ack1"]["direct_gate_mismatches"] == 0,
        "shadow_leftovers": leftovers,
        "versions": {"python": sys.version, "platform": platform.platform(), "libc": platform.libc_ver()},
        "summary_repair": {
            "reason": "execution completed all raw writes; summary crashed because sha_file expected Path but stable differ was str",
            "failure": "AttributeError: 'str' object has no attribute 'read_bytes'",
            "failure_log": str(failure_log.relative_to(PROJECT)), "failure_log_sha256": sha(failure_log),
            "writes_rerun": False, "raw_records_reused": len(rows),
        },
        "source_hashes": {
            "execution_runner_failed_01": sha(execution_runner), "current_runner": sha(ROOT / "pipeline" / "ast_contract_semantics.py"),
            "stable_diff": sha(STABLE_DIFF), "ack1_diff": sha(ACK1_DIFF), "stable_gate": sha(GATE),
            "preregistration": sha(root / "PREREGISTRATION.json"), "raw": sha(raw_path), "stable_to_ack1_diff": sha(diff_path),
        },
        "frozen_anchors": anchor_rows,
        "frozen_anchors_unchanged": all(v["unchanged"] for v in anchor_rows.values()),
        "ack1_promoted": False, "candidate_or_frozen_raw_modified": False,
        "evidence": "formal mechanism-level paired real-write matrix; not an LLM agent result",
        "real_agent_results": {"execution_ready": False, "cir": None, "delta": None, "pi": None,
                               "pi_obs": None, "wall": None, "tail": None, "throughput": None, "tokens": None},
    }
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
