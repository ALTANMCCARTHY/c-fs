#!/usr/bin/env python3
"""Create and independently reread the ACK1 mechanism-evidence bundle."""
from __future__ import annotations
from datetime import datetime, timezone, timedelta
import hashlib
import json
from pathlib import Path
import zipfile

PROJECT = Path(__file__).resolve().parents[2]
OUT = PROJECT / "ACK1_AST_CONTRACT_SEMANTICS_20261209.zip"
REREAD = PROJECT / "experiments/results/ast_contract_semantics_ack1/ZIP_REREAD.json"
PREFIX = "ACK1_AST_CONTRACT_SEMANTICS"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def tier(rel: str) -> str:
    if "ast_contract_semantics_dev" in rel or "smoke" in rel:
        return "development_or_smoke_mechanism"
    if "/ast_contract_semantics_ack1/runs" in rel or rel.endswith("ast_contract_semantics_ack1/runs.jsonl"):
        return "formal_mechanism_measurement"
    if rel.endswith("audit.json") or "/logs/" in rel or "visual_review" in rel or "v46_audit" in rel:
        return "audit_or_build_evidence"
    if rel.startswith("paper/") or rel.startswith("论文"):
        return "working_paper_not_submission_candidate"
    if rel.startswith("experiments/cfs") or rel.startswith("experiments/pipeline"):
        return "source_snapshot"
    return "research_handoff"


def main() -> None:
    dirs = [
        "experiments/results/ast_contract_semantics_ack1",
        "experiments/results/ast_contract_semantics_dev_01",
        "experiments/results/ast_contract_semantics_smoke_01",
    ]
    files = [
        "experiments/pipeline/ast_contract_semantics.py",
        "experiments/pipeline/ast_contract_semantics_finalize.py",
        "experiments/pipeline/ast_contract_semantics_audit.py",
        "experiments/pipeline/package_ast_contract_semantics.py",
        "experiments/pipeline/symbol_gate.py",
        "experiments/cfs/symbol/symbol_diff.py",
        "experiments/cfs/symbol/symbol_diff_ack1.py",
        "experiments/cfs/symbol/symbol_lease_table.py",
        "experiments/cfs/symbol/writegate_symbol.so",
        "experiments/results/MILESTONE_v46.md",
        "paper/main.pdf", "paper/main.tex", "paper/references.bib", "paper/main.bbl",
        "paper/audit_v46.py", "paper/visual_review_v46.json",
        "paper/.preview/v46_audit.json", "paper/.preview/v46_geometry.json",
        "paper/paper-v46-build-01.log", "paper/paper-v46-build-02.log", "paper/paper-v46-build-03.log",
        "论文初稿_零配合多Agent写时协调.md",
        "experiments/campaign/logs/ast-contract-semantics-dev-01.log",
        "experiments/campaign/logs/ast-contract-semantics-formal-01.log",
        "experiments/campaign/logs/ast-contract-semantics-finalize-01.log",
        "experiments/campaign/logs/ast-contract-semantics-audit-01.log",
        "experiments/campaign/logs/ast-contract-semantics-smoke-01.log",
        "experiments/campaign/logs/cmu-v46-audit-01.log",
        "experiments/campaign/logs/cmu-v46-audit-02.log",
    ]
    paths = set(files)
    for d in dirs:
        paths.update(str(p.relative_to(PROJECT)) for p in (PROJECT / d).rglob("*") if p.is_file() and p.name != "ZIP_REREAD.json")
    paths.update(str(p.relative_to(PROJECT)) for p in (PROJECT / "paper/.preview/v46").glob("*.png"))
    rows = []
    for rel in sorted(paths):
        data = (PROJECT / rel).read_bytes()
        rows.append({"path": rel, "bytes": len(data), "sha256": sha(data), "evidence_tier": tier(rel)})
    manifest = {
        "schema": "ack1-mechanism-evidence-bundle-v1",
        "created_at": datetime.now(timezone(timedelta(hours=8))).isoformat(),
        "payload_members": len(rows),
        "payload_bytes": sum(r["bytes"] for r in rows),
        "formal_real_gated_writes": 408,
        "smoke_real_gated_writes": 34,
        "independent_audit": "482/482",
        "paper_audit": "94/94",
        "visual_review": "6/6",
        "ack1_promoted": False,
        "self_contained_reproduction_claim": False,
        "scope": "source/raw/log/paper evidence snapshot; not a submission archive and not real-agent evidence",
        "real_agent_results": None,
        "members": rows,
    }
    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode()
    sums = "".join(f"{r['sha256']}  {r['path']}\n" for r in rows).encode()
    if OUT.exists():
        raise SystemExit("refusing to overwrite existing bundle")
    with zipfile.ZipFile(OUT, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for r in rows:
            info = zipfile.ZipInfo(f"{PREFIX}/project/{r['path']}", date_time=(2026, 12, 9, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            z.writestr(info, (PROJECT / r["path"]).read_bytes())
        for name, data in ((f"{PREFIX}/BUNDLE_MANIFEST.json", manifest_bytes), (f"{PREFIX}/SHA256SUMS.txt", sums)):
            info = zipfile.ZipInfo(name, date_time=(2026, 12, 9, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            z.writestr(info, data)
    mismatches = []
    with zipfile.ZipFile(OUT) as z:
        crc = z.testzip()
        names = z.namelist()
        for r in rows:
            name = f"{PREFIX}/project/{r['path']}"
            data = z.read(name)
            if data != (PROJECT / r["path"]).read_bytes() or sha(data) != r["sha256"]:
                mismatches.append(name)
        manifest_ok = json.loads(z.read(f"{PREFIX}/BUNDLE_MANIFEST.json"))["members"] == rows
        sums_ok = z.read(f"{PREFIX}/SHA256SUMS.txt") == sums
    report = {
        "zip": str(OUT), "zip_sha256": sha(OUT.read_bytes()), "zip_bytes": OUT.stat().st_size,
        "members": len(names), "payload_members": len(rows), "crc_failure": crc,
        "member_mismatches": mismatches, "manifest_reread": manifest_ok, "sums_reread": sums_ok,
        "status": "passed" if crc is None and not mismatches and manifest_ok and sums_ok else "failed",
        "ack1_promoted": False, "real_agent_results": None,
    }
    REREAD.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["status"] != "passed":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
