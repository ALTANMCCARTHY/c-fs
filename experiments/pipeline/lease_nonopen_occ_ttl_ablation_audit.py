#!/usr/bin/env python3
"""Independent disk audit for the v0.38 OCC/AST/TTL ablation matrix."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REAL_AGENT = {"CIR": None, "Delta": None, "Pi": None, "Pi_obs": None, "wall": None,
              "tail": None, "throughput": None, "tokens": None, "execution_ready": False}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def shab(data: bytes | str) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def initial(base: str, role: str, scenario: str, order: str) -> str:
    text = base + f"\ndef initial_{role}(x):\n    return x + 1\n"
    if scenario == "conflict" and role == order[1]:
        text = text.replace("def _helper(x):", "def _helper(x, y):")
    return text


def retry(latest: str, scenario: str) -> str:
    text = latest + "\ndef retry_B(x):\n    return x + 2\n"
    # Role is corrected by the caller; this helper is not used directly.
    return text.replace("def _helper(x):", "def _helper(x, y):") if scenario == "conflict" else text


def retry_for(latest: str, role: str, scenario: str) -> str:
    text = latest + f"\ndef retry_{role}(x):\n    return x + 2\n"
    return text.replace("def _helper(x):", "def _helper(x, y):") if scenario == "conflict" else text


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--result", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    result = Path(args.result).resolve()
    out = Path(args.out).resolve()
    validation = json.loads((result / "validation.json").read_text(encoding="utf-8"))
    prereg = json.loads((result / "PREREGISTRATION.json").read_text(encoding="utf-8"))
    rows = [json.loads(line) for line in (result / "runs.jsonl").read_text(encoding="utf-8").splitlines() if line]
    checks: list[dict] = []

    def check(name: str, passed: bool, actual, expected) -> None:
        checks.append({"id": name, "passed": bool(passed), "actual": actual, "expected": expected})

    counts = Counter(row["ablation"] for row in rows)
    expected_counts = Counter({k: v for k, v in prereg["expected_records"].items() if k != "total"})
    attempts = Counter()
    for row in rows:
        attempts[row["ablation"]] += row["writer_attempts"]
    expected_attempts = Counter({k: v for k, v in prereg["expected_writer_attempts"].items() if k != "total"})
    check("raw_count_and_partition", len(rows) == prereg["expected_records"]["total"] == 120 and counts == expected_counts,
          {"total": len(rows), "arms": dict(counts)}, prereg["expected_records"])
    check("attempt_partition", sum(attempts.values()) == prereg["expected_writer_attempts"]["total"] == 344 and attempts == expected_attempts,
          {"total": sum(attempts.values()), "arms": dict(attempts)}, prereg["expected_writer_attempts"])
    check("validation_terminal", validation["status"] == "passed" and validation["checks_passed"] == validation["checks_total"] == 609,
          [validation["status"], validation["checks_passed"], validation["checks_total"]], ["passed", 609, 609])
    check("raw_hash", validation["raw_runs_sha256"] == sha(result / "runs.jsonl"), validation["raw_runs_sha256"], sha(result / "runs.jsonl"))
    check("all_internal_ablations_pass", all(row["outcome_ok"] and row["ablation_ok"] for row in rows), "all rows", True)
    check("no_infrastructure_or_residual", all(not row["infrastructure_error"] and not row["residual_gate_files"] for row in rows), "all rows", True)
    check("lease_tables_unchanged", all(row["lease_table_unchanged"] and row["lease_sha256_before"] == row["lease_sha256_after"] for row in rows), "all rows", True)

    semantic_failures: list[dict] = []
    artifact_failures: list[dict] = []
    artifact_members = 0
    final_by_cell: dict[tuple[str, str, int, str], str] = {}
    for row in rows:
        arm = row["ablation"]
        rid = row["run_id"]
        work = Path(row["work"])
        base_text = (work / "base.py").read_text(encoding="utf-8")
        ok = True
        if row["matrix"] == "ttl":
            report = row["writer_report"]
            expires = row["expires"]
            payload = base_text.replace("def _helper(x):", "def _helper(x, y):")
            early, pending, late = (report[k] for k in ("early", "pending", "late"))
            timing = (early["close_started_epoch"] < expires and pending["write_finished_epoch"] < expires and
                      pending["close_started_epoch"] >= expires and not pending["deadline_missed"] and late["open_epoch"] >= expires)
            ok = (timing and all(report[k]["close_errno"] is None for k in ("early", "pending", "late")) and
                  all(row["final_sha256"][k] == shab(payload) for k in ("early", "pending", "late")) and
                  not row["reject_records_parsed"] and not row["trace_rows"])
        else:
            order = row["close_order"]
            first, second = order[0], order[1]
            scenario = row["scenario"]
            first_initial = initial(base_text, first, scenario, order)
            second_initial = initial(base_text, second, scenario, order)
            first_report = row["writer_reports"][first]["initial"]
            second_report = row["writer_reports"][second]["initial"]
            retry_report = row["writer_reports"][second].get("retry") or {}
            rejects = row["reject_records_parsed"]
            eagain = [r for r in rejects if r.get("errno") == "EAGAIN"]
            eacces = [r for r in rejects if r.get("errno") == "EACCES"]
            if arm in {"control", "server_on", "server_off"}:
                expected_retry = retry_for(first_initial, second, scenario)
                ok = (first_report["close_errno"] is None and second_report["close_errno"] == 11 and
                      retry_report.get("close_errno") is None and row["final_sha256"] == shab(expected_retry) and
                      len(eagain) == 1 and not eacces and row["normal_v37_outcome_ok"])
                final_by_cell[(row["operation"], order, row["block"], arm)] = row["final_sha256"]
            elif arm == "no_retry":
                ok = (first_report["close_errno"] is None and second_report["close_errno"] == 11 and
                      retry_report.get("skipped") is True and row["final_sha256"] == shab(first_initial) and
                      row["after_stale_sha256"] == shab(first_initial) and len(eagain) == 1 and not eacces)
            elif arm == "no_occ":
                expected_final = retry_for(second_initial, second, scenario)
                ok = (first_report["close_errno"] is None and second_report["close_errno"] is None and
                      row["after_stale_sha256"] == shab(second_initial) and
                      row["after_stale_sha256"] != row["first_committed_sha256"] and
                      row["final_sha256"] == shab(expected_final) and not eagain)
            elif arm == "no_ast":
                conflicting = retry_for(first_initial, second, scenario)
                ok = (first_report["close_errno"] is None and second_report["close_errno"] == 11 and
                      retry_report.get("close_errno") is None and row["final_sha256"] == shab(conflicting) and
                      len(eagain) == 1 and not eacces)
            elif arm == "client_trace_fail":
                ok = (first_report["close_errno"] == 13 and second_report["close_errno"] == 13 and
                      retry_report.get("close_errno") == 13 and row["final_sha256"] == shab(base_text) and
                      not eagain and len(eacces) == 3 and all(r.get("syscall") == "close-symbol" for r in eacces) and
                      not (work / "missing-trace-dir").exists())
            else:
                ok = False
        if not ok:
            semantic_failures.append({"run_id": rid, "arm": arm})
        for artifact in row["artifacts"]:
            artifact_members += 1
            path = Path(artifact["path"])
            try:
                path.relative_to(result)
                valid = path.is_file() and path.stat().st_size == artifact["bytes"] and sha(path) == artifact["sha256"]
            except (ValueError, OSError):
                valid = False
            if not valid:
                artifact_failures.append({"run_id": rid, "path": str(path)})
    check("independent_semantics", not semantic_failures, semantic_failures, [])
    check("artifact_hashes", not artifact_failures, {"members": artifact_members, "failures": artifact_failures[:10]}, [])

    equivalence_failures = []
    for row in rows:
        if row["ablation"] not in {"control", "server_on", "server_off"}:
            continue
        key = (row["operation"], row["close_order"], row["block"])
        values = {arm: final_by_cell.get((*key, arm)) for arm in ("control", "server_on", "server_off")}
        if len(set(values.values())) != 1 or None in values.values():
            equivalence_failures.append({"cell": key, "values": values})
    check("control_server_final_equivalence", not equivalence_failures, equivalence_failures, [])
    server_on = [r for r in rows if r["ablation"] == "server_on"]
    server_off = [r for r in rows if r["ablation"] == "server_off"]
    check("server_channels", all(r["server_verdicts"] and r["ast_evidence_channel"] == "server-verdict" for r in server_on) and
          all(not r["server_verdicts"] and r["ast_evidence_channel"] == "client-symbol-diff-trace" and
              all(r["trace_rows"].values()) for r in server_off),
          {"on": len(server_on), "off": len(server_off)}, "16 server verdict; 16 local fallback")

    frozen_failures = []
    for path_text, old_hash in validation["frozen_before"].items():
        path = Path(path_text)
        if not path.is_file() or sha(path) != old_hash or validation["frozen_after"][path_text] != old_hash:
            frozen_failures.append(path_text)
    check("frozen_sources_unchanged", not frozen_failures, frozen_failures, [])
    check("isolated_builds", len(validation["builds"]) == 2 and all(
        b["returncode"] == 0 and not b["promoted"] and Path(b["so"]).is_file() and sha(Path(b["so"])) == b["so_sha256"] and
        Path(b["c"]).is_file() and sha(Path(b["c"])) == b["c_sha256"] for b in validation["builds"]),
          [b["name"] for b in validation["builds"]], "no_occ/no_ast built and hashed")
    check("unpromoted", validation["promoted"] is False and prereg["candidate_promotion"] is False, "both false", True)
    check("real_agent_null", validation["real_agent"] == REAL_AGENT and prereg["real_agent"] == REAL_AGENT, "validation/prereg", REAL_AGENT)

    dev_root = result.parent
    dev1 = dev_root / "lease_nonopen_occ_ttl_ablation_dev_01"
    dev2 = dev_root / "lease_nonopen_occ_ttl_ablation_dev_02"
    dev3 = json.loads((dev_root / "lease_nonopen_occ_ttl_ablation_dev_03/validation.json").read_text(encoding="utf-8"))
    dev4 = json.loads((dev_root / "lease_nonopen_occ_ttl_ablation_dev_04/validation.json").read_text(encoding="utf-8"))
    dev_ok = ((dev1 / "ablation_build/no_occ/build.stderr").is_file() and not (dev1 / "runs.jsonl").exists() and
              (dev2 / "runs.jsonl").is_file() and not (dev2 / "validation.json").exists() and
              dev3["status"] == "failed" and dev3["checks_passed"] == 80 and dev3["checks_total"] == 82 and
              dev4["status"] == "passed" and dev4["raw_runs"] == 15 and dev4["writer_attempts"] == 43 and
              dev4["checks_passed"] == dev4["checks_total"] == 84)
    check("development_failures_preserved", dev_ok, "dev01 compile; dev02 retry schema; dev03 TTL/count; dev04 84/84", True)
    check("driver_snapshot", (result / "driver_snapshot.py").is_file() and
          sha(result / "driver_snapshot.py") == sha(ROOT / "pipeline/lease_nonopen_occ_ttl_ablation.py"),
          sha(result / "driver_snapshot.py"), sha(ROOT / "pipeline/lease_nonopen_occ_ttl_ablation.py"))

    report = {
        "schema": "lease-nonopen-occ-ttl-ablation-independent-audit-v1", "status": "passed" if all(c["passed"] for c in checks) else "failed",
        "raw_runs": len(rows), "writer_attempts": sum(attempts.values()), "arm_records": dict(counts),
        "artifact_members_checked": artifact_members, "raw_runs_sha256": sha(result / "runs.jsonl"),
        "validation_sha256": sha(result / "validation.json"), "preregistration_sha256": sha(result / "PREREGISTRATION.json"),
        "checks": checks, "checks_passed": sum(c["passed"] for c in checks), "checks_total": len(checks),
        "real_agent": REAL_AGENT, "evidence_tier": "mechanism_real_ld_preload_independent_disk_audit",
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": report["status"], "checks": f"{report['checks_passed']}/{report['checks_total']}",
                      "raw_runs": len(rows), "attempts": sum(attempts.values()), "artifacts": artifact_members,
                      "failed": [c for c in checks if not c["passed"]], "audit_sha256": sha(out)}, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
