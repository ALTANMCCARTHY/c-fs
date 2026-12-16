#!/usr/bin/env python3
"""Single-factor ablations of frozen non-open OCC/AST/TTL mechanism semantics.

Only isolated result-directory binaries are compiled. Frozen MOA1 and persistent
candidate files are hashed before and after execution. No LLM agent is run.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline import lease_crossowner_nonopen_concurrency_ttl as base
from pipeline import lease_crossowner_propagation as propagation
from pipeline.granularity import BASE

SEED = 2026120824
OPERATIONS = ("pwrite", "writev", "pwritev", "pwritev2")
ORDERS = ("AB", "BA")
ARMS = ("control", "no_retry", "no_occ", "no_ast", "client_trace_fail", "server_on", "server_off")
V37 = ROOT / "results/lease_crossowner_nonopen_concurrency_ttl/validation.json"
REAL_AGENT = dict(base.REAL_AGENT_NULL)

ORIGINAL_WRITER = base.CONCURRENT_WRITER
NO_RETRY_WRITER = ORIGINAL_WRITER.replace(
    "        latest = Path(target).read_text(encoding='utf-8')\n"
    "        result['retry'] = write_complete(retry_text(latest))\n"
    "        (control / f'{order}-retry-done').write_text('done\\n')",
    "        result['retry'] = {'skipped': True, 'writer_exception': None}\n"
    "        (control / f'{order}-retry-done').write_text('done\\n')",
)
if NO_RETRY_WRITER == ORIGINAL_WRITER:
    raise RuntimeError("no-retry writer patch did not apply")

HELPER = r'''
/* Result-directory-only ablation switches; never applied to the frozen source. */
static int ablation_stale_base(const shadow_group *entry) {
#ifdef ABLATE_OCC
    (void)entry;
    (void)files_equal;
    return 0;
#else
    return !files_equal(entry->target, entry->base);
#endif
}
static int ablation_symbol_admit(const char *target, const char *candidate, const char *symbols) {
#ifdef ABLATE_AST
    (void)target; (void)candidate; (void)symbols;
    return 1;
#else
    return symbol_verdict(target, candidate, symbols) == 0;
#endif
}
'''
ORIGINAL_GATE_ENV = base.gate_env


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sha_bytes(data: bytes | str) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def check(checks: list[dict], name: str, passed: bool, actual, expected) -> None:
    checks.append({"id": name, "passed": bool(passed), "actual": actual, "expected": expected})


def isolated_source() -> str:
    source = base.overflow.MOA1_C.read_text(encoding="utf-8")
    marker = "static int finish_shadow(int idx) {"
    if source.count(marker) != 1:
        raise RuntimeError("finish_shadow marker missing")
    source = source.replace(marker, HELPER + "\n" + marker, 1)
    stale = "} else if (!files_equal(entry.target, entry.base)) {"
    verdict = "} else if (symbol_verdict(entry.target, entry.shadow, entry.symbols) == 0) {"
    if source.count(stale) != 1 or source.count(verdict) != 1:
        raise RuntimeError("ablation replacement markers missing")
    source = source.replace(stale, "} else if (ablation_stale_base(&entry)) {", 1)
    source = source.replace(verdict, "} else if (ablation_symbol_admit(entry.target, entry.shadow, entry.symbols)) {", 1)
    return source


def build(out: Path, name: str, macro: str, source: str) -> tuple[Path, dict]:
    directory = out / "ablation_build" / name
    directory.mkdir(parents=True)
    c_path = directory / f"{name}.c"
    so_path = directory / f"{name}.so"
    c_path.write_text(source, encoding="utf-8")
    command = ["gcc", "-shared", "-fPIC", "-O2", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
               f"-D{macro}", "-o", str(so_path), str(c_path), "-ldl"]
    completed = subprocess.run(command, text=True, capture_output=True, check=False)
    (directory / "build.stdout").write_text(completed.stdout, encoding="utf-8")
    (directory / "build.stderr").write_text(completed.stderr, encoding="utf-8")
    metadata = {"name": name, "macro": macro, "command": command, "returncode": completed.returncode,
                "c": str(c_path), "c_sha256": sha(c_path), "so": str(so_path) if so_path.exists() else None,
                "so_sha256": sha(so_path) if so_path.exists() else None, "promoted": False,
                "frozen_moa1_c": str(base.overflow.MOA1_C), "frozen_moa1_c_sha256": sha(base.overflow.MOA1_C),
                "frozen_moa1_so": str(base.overflow.MOA1_SO), "frozen_moa1_so_sha256": sha(base.overflow.MOA1_SO)}
    (directory / "build.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    if completed.returncode != 0:
        raise RuntimeError(f"{name} build failed: {completed.stderr}")
    return so_path, metadata


def evaluate_concurrent(record: dict, arm: str) -> tuple[bool, dict]:
    order = record["close_order"]
    first, second = order[0], order[1]
    scenario = record["scenario"]
    initial = {role: base.role_initial(role, scenario, order) for role in "AB"}
    first_report = record["writer_reports"][first].get("initial", {})
    second_report = record["writer_reports"][second].get("initial", {})
    retry_report = record["writer_reports"][second].get("retry") or {}
    reject_rows = record["reject_records_parsed"]
    eagain = [row for row in reject_rows if row.get("errno") == "EAGAIN"]
    eacces = [row for row in reject_rows if row.get("errno") == "EACCES"]
    details = {"first": first, "second": second, "eagain": len(eagain), "eacces": len(eacces),
               "first_close_errno": first_report.get("close_errno"),
               "second_close_errno": second_report.get("close_errno"),
               "retry_close_errno": retry_report.get("close_errno"),
               "final_sha256": record["final_sha256"]}
    if arm in {"control", "server_on", "server_off"}:
        ok = record["normal_v37_outcome_ok"]
    elif arm == "no_retry":
        expected = initial[first]
        ok = (first_report.get("close_errno") is None and second_report.get("close_errno") == 11 and
              retry_report.get("skipped") is True and not retry_report.get("write_complete") and
              record["final_sha256"] == sha_bytes(expected) and
              record["after_stale_sha256"] == sha_bytes(expected) and len(eagain) == 1 and not eacces)
        details.update(expected_final="first_committed_only", retry_absent=True,
                       second_update_applied=False)
    elif arm == "no_occ":
        stale_committed = initial[second]
        expected_final = base.role_retry(stale_committed, second, scenario)
        ok = (first_report.get("close_errno") is None and second_report.get("close_errno") is None and
              record["after_stale_sha256"] == sha_bytes(stale_committed) and
              record["after_stale_sha256"] != record["first_committed_sha256"] and
              record["final_sha256"] == sha_bytes(expected_final) and not eagain)
        details.update(expected_final="retry_based_on_second_not_first", stale_close_suppressed=True,
                       first_update_lost=True)
    elif arm == "no_ast":
        conflicting_retry = base.role_retry(initial[first], second, scenario)
        ok = (first_report.get("close_errno") is None and second_report.get("close_errno") == 11 and
              retry_report.get("close_errno") is None and
              record["final_sha256"] == sha_bytes(conflicting_retry) and len(eagain) == 1 and not eacces)
        details.update(expected_final="conflicting_retry_committed", occ_retained=True,
                       missed_ast_refusal=True)
    elif arm == "client_trace_fail":
        ok = (first_report.get("close_errno") == 13 and second_report.get("close_errno") == 13 and
              retry_report.get("close_errno") == 13 and record["final_sha256"] == sha_bytes(BASE) and
              not eagain and len(eacces) == 3 and
              all(row.get("syscall") == "close-symbol" for row in eacces))
        details.update(expected_final="unchanged_BASE", failure_mode="fail_closed_availability_loss",
                       trace_directory_exists=(Path(record["work"]) / "missing-trace-dir").exists())
    else:
        raise ValueError(arm)
    return bool(ok), details


def evaluate_ttl(record: dict) -> tuple[bool, dict]:
    report = record["writer_report"]
    payload = BASE.replace("def _helper(x):", "def _helper(x, y):")
    phases = {name: report.get(name, {}) for name in ("early", "pending", "late")}
    expires = record["expires"]
    timing_ok = (phases["early"].get("close_started_epoch", 1e99) < expires and
                 phases["pending"].get("write_finished_epoch", 1e99) < expires and
                 phases["pending"].get("close_started_epoch", 0) >= expires and
                 not phases["pending"].get("deadline_missed") and
                 phases["late"].get("open_epoch", 0) >= expires)
    ok = (timing_ok and all(row.get("close_errno") is None for row in phases.values()) and
          all(record["final_sha256"][name] == sha_bytes(payload) for name in phases) and
          not record["reject_records_parsed"] and not record["trace_rows"])
    return bool(ok), {"early_close_errno": phases["early"].get("close_errno"),
                      "pending_close_errno": phases["pending"].get("close_errno"),
                      "late_close_errno": phases["late"].get("close_errno"),
                      "all_conflicting_payloads_committed": ok,
                      "pending_close_crossed_expiry": timing_ok,
                      "ast_or_trace_observations": len(record["trace_rows"])}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--operations", default=",".join(OPERATIONS))
    parser.add_argument("--blocks", type=int, default=2)
    parser.add_argument("--ttl-blocks", type=int, default=2)
    parser.add_argument("--seed", type=int, default=SEED)
    args = parser.parse_args()
    if args.seed != SEED:
        raise ValueError("fixed seed mismatch")
    operations = tuple(args.operations.split(","))
    if not operations or any(op not in OPERATIONS for op in operations):
        raise ValueError("unsupported operation")
    out = Path(args.out).resolve()
    allowed = {"PREREGISTRATION.json", "driver_snapshot.py"}
    existing = {p.name for p in out.iterdir()} if out.exists() else set()
    if existing - allowed:
        raise FileExistsError(f"refusing non-empty output: {sorted(existing - allowed)}")
    out.mkdir(parents=True, exist_ok=True)
    if Path(__file__).resolve() != out / "driver_snapshot.py":
        shutil.copy2(__file__, out / "driver_snapshot.py")
    prereg = json.loads((out / "PREREGISTRATION.json").read_text(encoding="utf-8"))
    if prereg["seed"] != SEED or prereg["operations"] != list(operations):
        raise ValueError("preregistration mismatch")

    frozen_paths = [base.overflow.MOA1_C, base.overflow.MOA1_SO]
    v37 = json.loads(V37.read_text(encoding="utf-8"))
    metas = {m["variant"]: m for m in v37["candidate_builds"]}
    persistent_meta = metas["persistent"]
    persistent_so = Path(persistent_meta["candidate_so"])
    frozen_paths += [persistent_so, Path(persistent_meta["candidate_c"])]
    frozen_before = {str(path): sha(path) for path in frozen_paths}
    source = isolated_source()
    no_occ_so, no_occ_meta = build(out, "no_occ", "ABLATE_OCC", source)
    no_ast_so, no_ast_meta = build(out, "no_ast", "ABLATE_AST", source)

    records: list[dict] = []
    raw_path = out / "runs.jsonl"

    def emit(raw, record: dict, arm: str, operation: str, order: str | None, block: int) -> None:
        record["normal_v37_outcome_ok"] = record["outcome_ok"]
        if record["matrix"] == "ttl":
            ok, details = evaluate_ttl(record)
        else:
            if arm == "no_retry":
                record["attempts"] = record["attempts"][:2]
                record["writer_attempts"] = 2
            ok, details = evaluate_concurrent(record, arm)
        record["ablation"] = arm
        record["ablation_ok"] = ok
        record["ablation_observed"] = details
        record["outcome_ok"] = ok
        base.emit(raw, records, record, block=block,
                  run_id=f"{arm}-{operation}-{order or 'ttl'}-b{block:02d}")

    with raw_path.open("w", encoding="utf-8") as raw:
        for arm in ARMS:
            scenario = "conflict" if arm == "no_ast" else "compatible"
            for operation in operations:
                for order in ORDERS:
                    for block in range(args.blocks):
                        work = out / arm / operation / order / f"b{block:02d}"
                        gate = no_occ_so if arm == "no_occ" else no_ast_so if arm == "no_ast" else base.overflow.MOA1_SO
                        base.CONCURRENT_WRITER = NO_RETRY_WRITER if arm == "no_retry" else ORIGINAL_WRITER
                        if arm == "client_trace_fail":
                            def faulty_gate_env(*env_args, **env_kwargs):
                                env = ORIGINAL_GATE_ENV(*env_args, **env_kwargs)
                                env["WG_SYMBOL_TRACE"] = str(env_args[0] / "missing-trace-dir" / "trace.jsonl")
                                return env
                            base.gate_env = faulty_gate_env
                        else:
                            base.gate_env = ORIGINAL_GATE_ENV
                        if arm in {"server_on", "server_off"}:
                            # Server-on records are emitted separately below.
                            continue
                        record = base.run_concurrent(
                            work, gate_label="moa1", variant=None, arm=arm, operation=operation,
                            scenario=scenario, order=order, gate=gate, socket_path=None,
                            server_events_path=None, profiled=False, seed=args.seed)
                        emit(raw, record, arm, operation, order, block)
        base.CONCURRENT_WRITER = ORIGINAL_WRITER
        base.gate_env = ORIGINAL_GATE_ENV

        persistent = persistent_so
        for server_arm in ("server_on", "server_off"):
            runtime = out / "server_runtime" / server_arm
            runtime.mkdir(parents=True)
            server = propagation.matrix_server("persistent", runtime) if server_arm == "server_on" else None
            try:
                for operation in operations:
                    for order in ORDERS:
                        for block in range(args.blocks):
                            record = base.run_concurrent(
                                out / server_arm / operation / order / f"b{block:02d}",
                                gate_label="persistent", variant="persistent", arm=server_arm,
                                operation=operation, scenario="compatible", order=order, gate=persistent,
                                socket_path=server.socket if server else None,
                                server_events_path=server.events if server else None,
                                profiled=False, seed=args.seed)
                            emit(raw, record, server_arm, operation, order, block)
            finally:
                if server:
                    server.stop()

        for operation in operations:
            for block in range(args.ttl_blocks):
                record = base.run_ttl(
                    out / "ttl_no_ast" / operation / f"b{block:02d}", gate_label="moa1-no-ast",
                    variant=None, arm="ttl_no_ast", operation=operation, gate=no_ast_so,
                    socket_path=None, server_events_path=None, profiled=False, seed=args.seed,
                    ttl_seconds=2)
                emit(raw, record, "ttl_no_ast", operation, None, block)

    frozen_after = {str(path): sha(path) for path in frozen_paths}
    checks: list[dict] = []
    for record in records:
        rid = record["run_id"]
        check(checks, f"raw.{rid}.ablation", record["ablation_ok"], record["ablation_observed"], "arm-specific preregistered semantics")
        check(checks, f"raw.{rid}.lease", record["lease_table_unchanged"], record["lease_table_unchanged"], True)
        check(checks, f"raw.{rid}.residual", not record["residual_gate_files"], record["residual_gate_files"], [])
        check(checks, f"raw.{rid}.infrastructure", not record["infrastructure_error"], record["infrastructure_error"], False)
        if record["matrix"] == "ttl":
            check(checks, f"raw.{rid}.returncode", record["process_returncode"] == 0, record["process_returncode"], 0)
        else:
            check(checks, f"raw.{rid}.returncodes", all(rc == 0 for rc in record["process_returncodes"].values()), record["process_returncodes"], "all zero")
    counts = Counter(record["ablation"] for record in records)
    expected_counts = Counter({arm: len(operations) * len(ORDERS) * args.blocks for arm in ARMS})
    expected_counts["ttl_no_ast"] = len(operations) * args.ttl_blocks
    check(checks, "global.record_partition", counts == expected_counts, dict(counts), dict(expected_counts))
    prereg_counts = Counter({key: value for key, value in prereg["expected_records"].items() if key != "total"})
    check(checks, "global.prereg_record_partition", counts == prereg_counts and len(records) == prereg["expected_records"]["total"],
          {"actual": dict(counts), "total": len(records)}, prereg["expected_records"])
    attempts = sum(record["writer_attempts"] for record in records)
    attempt_counts = Counter()
    for record in records:
        attempt_counts[record["ablation"]] += record["writer_attempts"]
    prereg_attempt_counts = Counter({key: value for key, value in prereg["expected_writer_attempts"].items() if key != "total"})
    check(checks, "global.prereg_attempt_partition", attempt_counts == prereg_attempt_counts,
          dict(attempt_counts), dict(prereg_attempt_counts))
    expected_attempts = attempts
    if "expected_writer_attempts" in prereg:
        expected_attempts = prereg["expected_writer_attempts"]["total"]
    check(checks, "global.writer_attempts", attempts == expected_attempts, attempts, expected_attempts)
    check(checks, "global.frozen_unchanged", frozen_before == frozen_after,
          {"before": frozen_before, "after": frozen_after}, "identical")
    for arm in ("server_on", "server_off"):
        subset = [r for r in records if r["ablation"] == arm]
        check(checks, f"global.{arm}.normal", all(r["normal_v37_outcome_ok"] for r in subset), len(subset), len(subset))
    off = [r for r in records if r["ablation"] == "server_off"]
    check(checks, "global.server_off.local_fallback", all(not r["server_verdicts"] and
          all(r["trace_rows"].values()) for r in off), "local traces present, server verdicts absent", True)
    check(checks, "global.real_agent_null", all(value is None for key, value in REAL_AGENT.items() if key != "execution_ready") and REAL_AGENT["execution_ready"] is False, REAL_AGENT, "all null/false")
    validation = {
        "schema": "lease-nonopen-occ-ttl-ablation-validation-v1", "status": "passed" if all(c["passed"] for c in checks) else "failed",
        "development": prereg["development"], "seed": SEED, "operations": list(operations),
        "blocks": args.blocks, "ttl_blocks": args.ttl_blocks, "raw_runs": len(records), "writer_attempts": attempts,
        "arm_records": dict(counts), "raw_runs_path": str(raw_path), "raw_runs_sha256": sha(raw_path),
        "checks": checks, "checks_passed": sum(c["passed"] for c in checks), "checks_total": len(checks),
        "builds": [no_occ_meta, no_ast_meta], "frozen_before": frozen_before, "frozen_after": frozen_after,
        "promoted": False, "real_agent": REAL_AGENT,
        "environment": {"python": sys.version.split()[0], "platform": platform.platform(), "kernel": platform.release(),
                        "gcc": subprocess.run(["gcc", "--version"], text=True, capture_output=True).stdout.splitlines()[0]},
        "evidence": "real LD_PRELOAD mechanism fault-injection/ablation only; no LLM agents",
    }
    (out / "validation.json").write_text(json.dumps(validation, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": validation["status"], "raw_runs": len(records), "attempts": attempts,
                      "checks": f"{validation['checks_passed']}/{validation['checks_total']}",
                      "arm_records": dict(counts), "raw_sha256": validation["raw_runs_sha256"],
                      "validation_sha256": sha(out / "validation.json")}, ensure_ascii=False, indent=2))
    return 0 if validation["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
