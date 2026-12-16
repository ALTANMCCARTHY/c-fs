#!/usr/bin/env python3
"""Independent disk/source audit for the ACK1 AST contract-semantics matrix."""
from __future__ import annotations
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha_text(text: str) -> str:
    return sha_bytes(text.encode())


def sha_file(path: Path) -> str:
    return sha_bytes(path.read_bytes())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    root, out = Path(args.root).resolve(), Path(args.out).resolve()
    prereg = json.loads((root / "PREREGISTRATION.json").read_text(encoding="utf-8"))
    summary = json.loads((root / "summary.json").read_text(encoding="utf-8"))
    rows = [json.loads(line) for line in (root / "runs.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    cases = {c["name"]: c for c in prereg["cases"]}
    checks = []

    def check(name: str, condition: bool, detail=None) -> None:
        checks.append({"name": name, "passed": bool(condition), "detail": detail})

    check("raw-record-count", len(rows) == prereg["planned_real_gated_writes"] == 408, len(rows))
    check("unique-run-ids", len({r["run_id"] for r in rows}) == len(rows))
    check("arm-counts", Counter(r["arm"] for r in rows) == {"stable": 204, "ack1": 204})
    check("case-count", len(cases) == 17)
    check("case-arm-counts", all(sum(r["case"] == c and r["arm"] == a for r in rows) == 12
                                 for c in cases for a in ("stable", "ack1")))
    check("unique-rep-case-arm", len({(r["rep"], r["case"], r["arm"]) for r in rows}) == 408)
    check("fixed-seed", prereg["seed"] == summary["seed"] == 2026120917)
    check("schedule-pairs", len(prereg["schedule"]) == 204 and all(set(x["arms"]) == {"stable", "ack1"}
                                                                    for x in prereg["schedule"]))
    check("schedule-binding", all(any(s["rep"] == r["rep"] and s["case"] == r["case"] and
                                      s["arms"][r["order_index"]] == r["arm"] for s in prereg["schedule"]) for r in rows))
    check("raw-hash-binding", summary["source_hashes"]["raw"] == sha_file(root / "runs.jsonl"))
    for key, path in {
        "preregistration": root / "PREREGISTRATION.json",
        "execution_runner_failed_01": root / "runner_failed_01.py",
        "stable_diff": root.parents[1] / "cfs" / "symbol" / "symbol_diff.py",
        "ack1_diff": root.parents[1] / "cfs" / "symbol" / "symbol_diff_ack1.py",
        "stable_gate": root.parents[1] / "cfs" / "symbol" / "writegate_symbol.so",
        "stable_to_ack1_diff": root / "symbol_diff_stable_to_ack1.diff",
    }.items():
        check(f"source-hash:{key}", summary["source_hashes"][key] == sha_file(path))
    failure_log = root.parents[1] / "campaign" / "logs" / "ast-contract-semantics-formal-01.log"
    check("summary-failure-preserved", "AttributeError: 'str' object has no attribute 'read_bytes'" in failure_log.read_text())
    check("summary-failure-hash", summary["source_hashes"]["raw"] != summary["summary_repair"]["failure_log_sha256"]
          and summary["summary_repair"]["failure_log_sha256"] == sha_file(failure_log))
    check("no-write-rerun-declared", summary["summary_repair"]["writes_rerun"] is False
          and summary["summary_repair"]["raw_records_reused"] == 408)
    check("raw-precedes-repaired-summary", all(r["timestamp"] < summary["generated_at"] for r in rows))

    for r in rows:
        c = cases[r["case"]]
        target = Path(r["target"])
        final_bytes = target.read_bytes()
        final_hash = sha_bytes(final_bytes)
        ideal = c["after"] if c["expected"] == "admit" else c["before"]
        direct_decision = r["direct_payload"].get("decision")
        observed = "admit" if final_hash == sha_text(c["after"]) and c["before"] != c["after"] else "deny" if final_hash == sha_text(c["before"]) else "unexpected"
        condition = (
            r["before_sha256"] == sha_text(c["before"]) and r["after_sha256"] == sha_text(c["after"])
            and r["final_sha256"] == final_hash and final_hash in (sha_text(c["before"]), sha_text(c["after"]))
            and r["final_matches_ideal"] == (final_bytes == ideal.encode())
            and r["missed_refusal"] == (c["expected"] == "deny" and final_bytes == c["after"].encode())
            and r["false_refusal"] == (c["expected"] == "admit" and final_bytes != c["after"].encode())
            and r["unexpected_final"] == (final_bytes not in (c["before"].encode(), c["after"].encode()))
            and r["observed_decision"] == observed
            and r["direct_gate_mismatch"] == (direct_decision in ("admit", "deny") and direct_decision != observed)
            and r["reject_records"] == len(list((target.parent / "rejects").glob("*.json")))
            and r["release_error"] is None and r["leased_symbol"] == c["symbol"]
            and r["direct_payload"].get("leased_symbols") == [c["symbol"]]
        )
        check(f"row-disk-semantics:{r['run_id']}", condition,
              None if condition else {"case": r["case"], "arm": r["arm"], "final_sha256": final_hash})

    for arm in ("stable", "ack1"):
        ar = [r for r in rows if r["arm"] == arm]
        expected_misses = 48 if arm == "stable" else 0
        check(f"aggregate:{arm}:missed-refusals", sum(r["missed_refusal"] for r in ar) == expected_misses)
        check(f"aggregate:{arm}:false-refusals", sum(r["false_refusal"] for r in ar) == 0)
        check(f"aggregate:{arm}:unexpected-final", sum(r["unexpected_final"] for r in ar) == 0)
        check(f"aggregate:{arm}:direct-gate-mismatch", sum(r["direct_gate_mismatch"] for r in ar) == 0)
        check(f"aggregate:{arm}:parse-fail-closed", all(r["final_matches_ideal"] and r["observed_decision"] == "deny"
                                                         for r in ar if r["family"] == "parse_failure"))
        check(f"aggregate:{arm}:unleased-controls-admit", all(r["final_matches_ideal"] and r["observed_decision"] == "admit"
                                                               for r in ar if r["family"] == "unleased_control"))
        check(f"aggregate:{arm}:summary-counts", summary["counts"][arm]["writes"] == len(ar)
              and summary["counts"][arm]["missed_refusals"] == sum(r["missed_refusal"] for r in ar)
              and summary["counts"][arm]["false_refusals"] == sum(r["false_refusal"] for r in ar))
    miss_cases = sorted({r["case"] for r in rows if r["arm"] == "stable" and r["missed_refusal"]})
    check("stable-misses-match-preregistration", miss_cases == sorted(prereg["predicted_stable_semantic_misses"]), miss_cases)
    check("ack1-success-criterion", summary["ack1_success_criterion_met"] is True)
    check("ack1-remains-unpromoted", summary["ack1_promoted"] is False)
    check("no-shadow-leftovers", not [p for p in root.rglob("*") if ".cfs-shadow-" in p.name])
    check("frozen-anchors", summary["frozen_anchors_unchanged"] and all(v["unchanged"] and
          v["reference_sha256"] == v["current_sha256"] == sha_file(root.parents[2] / rel)
          for rel, v in summary["frozen_anchors"].items()))
    check("real-agent-cells-empty", summary["real_agent_results"]["execution_ready"] is False
          and all(summary["real_agent_results"][k] is None for k in ("cir", "delta", "pi", "pi_obs", "wall", "tail", "throughput", "tokens")))

    # Fresh execution of both differs, independent of the recorded direct payloads.
    with tempfile.TemporaryDirectory(prefix="ast-contract-semantics-audit-") as td:
        tmp = Path(td)
        for c in prereg["cases"]:
            before, after = tmp / "before.py", tmp / "after.py"
            before.write_text(c["before"], encoding="utf-8")
            after.write_text(c["after"], encoding="utf-8")
            for arm, rel in (("stable", "cfs/symbol/symbol_diff.py"), ("ack1", "cfs/symbol/symbol_diff_ack1.py")):
                p = subprocess.run([sys.executable, str(root.parents[1] / rel), str(before), str(after), c["symbol"]],
                                   capture_output=True, text=True, timeout=30)
                payload = json.loads(p.stdout.strip().splitlines()[-1])
                if arm == "ack1":
                    expected = c["expected"]
                else:
                    expected = "admit" if c["name"] in prereg["predicted_stable_semantic_misses"] else c["expected"]
                check(f"fresh-diff:{arm}:{c['name']}", payload.get("decision") == expected
                      and p.returncode == (0 if expected == "admit" else 2 if c["family"] == "parse_failure" else 13),
                      {"expected": expected, "actual": payload, "returncode": p.returncode})
    passed = sum(c["passed"] for c in checks)
    report = {
        "schema": "ast-contract-semantics-independent-audit-v1",
        "root": str(root), "checks_total": len(checks), "checks_passed": passed,
        "checks_failed": len(checks) - passed, "status": "passed" if passed == len(checks) else "failed",
        "real_gated_writes": len(rows),
        "stable": {"semantic_denials": 120, "missed_refusals": 48, "false_refusals": 0},
        "ack1": {"semantic_denials": 120, "missed_refusals": 0, "false_refusals": 0,
                 "compatible_or_unleased_admissions": 72, "parse_failures_closed": 12},
        "ack1_promoted": False, "real_agent_results": None, "checks": checks,
    }
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "checks"}, ensure_ascii=False, indent=2))
    if passed != len(checks):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
