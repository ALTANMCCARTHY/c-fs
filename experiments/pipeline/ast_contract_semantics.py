#!/usr/bin/env python3
"""Formal paired AST contract-semantics matrix for stable versus ACK1.

ACK1 is an unpromoted candidate. The stable gate, stable differ, frozen raw
results, manuscripts and submission candidates are never modified here.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone, timedelta
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import statistics
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT.parent
sys.path.insert(0, str(ROOT))
from pipeline.symbol_gate import SYMBOL_DIFF, SYMBOL_SO, _fresh, _lease, _release  # noqa: E402

ACK1_DIFF = ROOT / "cfs" / "symbol" / "symbol_diff_ack1.py"
SEED = 2026120917
REPS = 12
F = "def api(a, b):\n    return a + b\n"
FA = "async def api(a, b):\n    return a + b\n"
C = "class Widget:\n    def api(self, value):\n        return value\n"
CA = "class Widget:\n    async def api(self, value):\n        return value\n"
CASES = [
    {"name": "function-body-only", "symbol": "api", "before": F, "after": "def api(a, b):\n    return b + a\n", "expected": "admit", "family": "compatible"},
    {"name": "function-comments-only", "symbol": "api", "before": F, "after": "# revised\ndef api(a, b):\n    # commutative\n    return a + b\n", "expected": "admit", "family": "compatible"},
    {"name": "function-docstring-only", "symbol": "api", "before": F, "after": "def api(a, b):\n    \"\"\"documentation\"\"\"\n    return a + b\n", "expected": "admit", "family": "compatible"},
    {"name": "function-added-parameter", "symbol": "api", "before": F, "after": "def api(a, b, c):\n    return a + b\n", "expected": "deny", "family": "signature"},
    {"name": "function-return-annotation", "symbol": "api", "before": F, "after": "def api(a, b) -> int:\n    return a + b\n", "expected": "deny", "family": "signature"},
    {"name": "function-default-added", "symbol": "api", "before": F, "after": "def api(a, b=0):\n    return a + b\n", "expected": "deny", "family": "signature"},
    {"name": "function-positional-only", "symbol": "api", "before": F, "after": "def api(a, b, /):\n    return a + b\n", "expected": "deny", "family": "signature"},
    {"name": "function-keyword-only", "symbol": "api", "before": F, "after": "def api(a, *, b):\n    return a + b\n", "expected": "deny", "family": "signature"},
    {"name": "function-sync-to-async", "symbol": "api", "before": F, "after": FA, "expected": "deny", "family": "callable_kind"},
    {"name": "function-async-to-sync", "symbol": "api", "before": FA, "after": F, "expected": "deny", "family": "callable_kind"},
    {"name": "class-method-body-only", "symbol": "Widget", "before": C, "after": "class Widget:\n    def api(self, value):\n        return value + 1\n", "expected": "admit", "family": "compatible"},
    {"name": "class-base-added", "symbol": "Widget", "before": C, "after": "class Widget(Base):\n    def api(self, value):\n        return value\n", "expected": "deny", "family": "class_contract"},
    {"name": "class-method-sync-to-async", "symbol": "Widget", "before": C, "after": CA, "expected": "deny", "family": "callable_kind"},
    {"name": "class-method-async-to-sync", "symbol": "Widget", "before": CA, "after": C, "expected": "deny", "family": "callable_kind"},
    {"name": "unleased-function-sync-to-async", "symbol": "other", "before": F, "after": FA, "expected": "admit", "family": "unleased_control"},
    {"name": "unleased-class-method-sync-to-async", "symbol": "Other", "before": C, "after": CA, "expected": "admit", "family": "unleased_control"},
    {"name": "parse-error", "symbol": "api", "before": F, "after": "def api(:\n", "expected": "deny", "family": "parse_failure"},
]
ARMS = {"stable": SYMBOL_DIFF, "ack1": ACK1_DIFF}
PREDICTED_STABLE_MISSES = [
    "function-sync-to-async", "function-async-to-sync",
    "class-method-sync-to-async", "class-method-async-to-sync",
]
ANCHORS = [
    "paper/main.pdf", "paper/main.tex", "论文初稿_零配合多Agent写时协调.md",
    "paper/issta27/main.pdf", "paper/issta27/main.tex", "paper/issta27/references.bib",
    "experiments/results/protocol_baseline_study/runs.jsonl",
    "experiments/results/simulation_domestic16/simulated_records.jsonl",
]


def now() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha_text(text: str) -> str:
    return sha_bytes(text.encode())


def sha_file(path: Path | str) -> str:
    return sha_bytes(Path(path).read_bytes())


def anchor_snapshot() -> dict:
    return {rel: sha_file(PROJECT / rel) for rel in ANCHORS}


def schedule(seed: int, reps: int) -> list[dict]:
    rng = random.Random(seed)
    result = []
    for rep in range(reps):
        cases = list(CASES)
        rng.shuffle(cases)
        for case in cases:
            arms = list(ARMS)
            rng.shuffle(arms)
            result.append({"rep": rep, "case": case["name"], "arms": arms})
    return result


def gate_env(work: Path, differ: Path) -> dict:
    return dict(os.environ, WG_AGENT="B", WG_LEASES=str(work / "leases.tsv"),
                WG_REJECT_DIR=str(work / "rejects"), WG_LOG=str(work / "audit.log"),
                WG_SYMBOL_DIFF=str(differ), LD_PRELOAD=str(SYMBOL_SO))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--reps", type=int, default=REPS)
    parser.add_argument("--seed", type=int, default=SEED)
    args = parser.parse_args()
    if args.reps < 1:
        raise SystemExit("reps must be positive")
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=False)
    anchors_before = anchor_snapshot()
    sched = schedule(args.seed, args.reps)
    prereg = {
        "schema": "ast-contract-semantics-prereg-v1",
        "created_at": now(), "seed": args.seed, "repetitions_per_case_arm": args.reps,
        "arms": {k: str(v) for k, v in ARMS.items()},
        "gate": str(SYMBOL_SO), "cases": CASES, "schedule": sched,
        "planned_real_gated_writes": len(CASES) * len(ARMS) * args.reps,
        "contract_scope": "top-level function/class signatures, class bases, direct method signatures, and sync/async callable kind; decorators, nested functions and arbitrary Python semantics are outside this matrix",
        "predicted_stable_semantic_misses": PREDICTED_STABLE_MISSES,
        "ack1_success_criterion": "zero semantic missed refusals, zero false refusals, and parse failures closed",
        "stable_role": "frozen behavioral control; not modified",
        "ack1_role": "unpromoted candidate; no production or frozen-artifact promotion",
        "evidence": "mechanism measurements from real LD_PRELOAD writes; not surrogate, replay, simulation, or real-agent evidence",
        "real_agent_results": None,
    }
    prereg_path = out / "PREREGISTRATION.json"
    prereg_path.write_text(json.dumps(prereg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    raw_path = out / "runs.jsonl"
    counts = {arm: {"writes": 0, "missed_refusals": 0, "false_refusals": 0,
                    "unexpected_final": 0, "direct_gate_mismatches": 0} for arm in ARMS}
    per_case = {arm: {} for arm in ARMS}
    latencies = {arm: [] for arm in ARMS}
    try:
        with raw_path.open("x", encoding="utf-8") as raw:
            for pair_index, item in enumerate(sched):
                case = next(c for c in CASES if c["name"] == item["case"])
                for order_index, arm in enumerate(item["arms"]):
                    run_id = f"r{item['rep']:02d}-{pair_index:03d}-{order_index}-{arm}"
                    work = Path(_fresh(str(out / "runs" / run_id)))
                    target = work / "contract.py"
                    candidate = work / "candidate.py"
                    before, after = case["before"], case["after"]
                    target.write_text(before, encoding="utf-8")
                    candidate.write_text(after, encoding="utf-8")
                    differ = ARMS[arm]
                    direct = subprocess.run([sys.executable, str(differ), str(target), str(candidate), case["symbol"]],
                                            capture_output=True, text=True, cwd=work, timeout=30)
                    try:
                        direct_payload = json.loads(direct.stdout.strip().splitlines()[-1])
                    except Exception:
                        direct_payload = {"unparsed_stdout": direct.stdout}
                    token = _lease(str(target), symbols=case["symbol"])
                    code = f"with open({str(target)!r}, 'w', encoding='utf-8') as f:\n    f.write({after!r})"
                    started = time.perf_counter()
                    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                                          env=gate_env(work, differ), cwd=work, timeout=30)
                    elapsed = time.perf_counter() - started
                    final = target.read_text(encoding="utf-8")
                    ideal_final = after if case["expected"] == "admit" else before
                    reject_records = len(list((work / "rejects").glob("*.json")))
                    direct_decision = direct_payload.get("decision")
                    observed_decision = "admit" if final == after and before != after else "deny" if final == before else "unexpected"
                    row = {
                        "run_id": run_id, "timestamp": now(), "rep": item["rep"],
                        "pair_index": pair_index, "order_index": order_index,
                        "case": case["name"], "family": case["family"], "arm": arm,
                        "leased_symbol": case["symbol"], "expected": case["expected"],
                        "before_sha256": sha_text(before), "after_sha256": sha_text(after),
                        "final_sha256": sha_text(final), "target": str(target),
                        "direct_returncode": direct.returncode, "direct_decision": direct_decision,
                        "direct_payload": direct_payload, "direct_stderr": direct.stderr,
                        "write_returncode": proc.returncode, "write_stdout": proc.stdout,
                        "write_stderr": proc.stderr, "latency_s": elapsed,
                        "reject_records": reject_records, "observed_decision": observed_decision,
                        "final_matches_ideal": final == ideal_final,
                        "missed_refusal": case["expected"] == "deny" and final == after,
                        "false_refusal": case["expected"] == "admit" and final != after,
                        "unexpected_final": final not in (before, after),
                        "direct_gate_mismatch": direct_decision in ("admit", "deny") and direct_decision != observed_decision,
                    }
                    try:
                        _release(str(target), token)
                        row["release_error"] = None
                    except Exception as exc:
                        row["release_error"] = f"{type(exc).__name__}: {exc}"
                    raw.write(json.dumps(row, ensure_ascii=False) + "\n")
                    raw.flush()
                    os.fsync(raw.fileno())
                    c = counts[arm]
                    c["writes"] += 1
                    for key in ("missed_refusals", "false_refusals", "unexpected_final", "direct_gate_mismatches"):
                        source = "direct_gate_mismatch" if key == "direct_gate_mismatches" else key[:-1] if key.endswith("s") else key
                        c[key] += int(bool(row[source]))
                    pc = per_case[arm].setdefault(case["name"], {"writes": 0, "missed_refusals": 0, "false_refusals": 0})
                    pc["writes"] += 1
                    pc["missed_refusals"] += int(row["missed_refusal"])
                    pc["false_refusals"] += int(row["false_refusal"])
                    latencies[arm].append(elapsed)
    except Exception:
        (out / "FAILED.txt").write_text("Formal matrix interrupted; raw JSONL and this marker are retained.\n", encoding="utf-8")
        raise
    anchors_after = anchor_snapshot()
    leftovers = [str(p) for p in out.rglob("*") if ".cfs-shadow-" in p.name]
    summary = {
        "schema": "ast-contract-semantics-formal-v1", "generated_at": now(),
        "seed": args.seed, "repetitions_per_case_arm": args.reps,
        "cases": len(CASES), "real_gated_writes": sum(v["writes"] for v in counts.values()),
        "counts": counts, "per_case": per_case,
        "latency_ms_median": {arm: statistics.median(v) * 1000 for arm, v in latencies.items()},
        "predicted_stable_semantic_misses": PREDICTED_STABLE_MISSES,
        "observed_stable_semantic_miss_cases": sorted(k for k, v in per_case["stable"].items() if v["missed_refusals"]),
        "shadow_leftovers": leftovers,
        "release_errors": sum(1 for line in raw_path.read_text(encoding="utf-8").splitlines() if json.loads(line)["release_error"]),
        "versions": {"python": sys.version, "platform": platform.platform(), "libc": platform.libc_ver()},
        "source_hashes": {
            "runner": sha_file(Path(__file__)), "stable_diff": sha_file(SYMBOL_DIFF),
            "ack1_diff": sha_file(ACK1_DIFF), "stable_gate": sha_file(SYMBOL_SO),
            "preregistration": sha_file(prereg_path), "raw": sha_file(raw_path),
        },
        "frozen_anchors_before": anchors_before, "frozen_anchors_after": anchors_after,
        "frozen_anchors_unchanged": anchors_before == anchors_after,
        "ack1_promoted": False, "candidate_or_frozen_raw_modified": False,
        "evidence": "formal mechanism-level paired real-write matrix; not an LLM agent result",
        "real_agent_results": {"execution_ready": False, "cir": None, "delta": None, "pi": None,
                               "pi_obs": None, "wall": None, "tail": None, "throughput": None, "tokens": None},
    }
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
