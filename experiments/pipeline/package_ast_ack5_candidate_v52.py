#!/usr/bin/env python3
"""Package and independently reread the ACK5-candidate/v0.52 evidence set."""
from __future__ import annotations

import hashlib
import json
import zipfile
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path("/home/user/Doubao/chats/38458499645828354")
OUT = ROOT / "ACK5_CANDIDATE_V52_20261209.zip"
RESULT_REL = "experiments/results/ast_ack5_candidate_precheck"
MANIFEST = ROOT / f"{RESULT_REL}/PACKAGE_MANIFEST.jsonl"
REPORT = ROOT / f"{RESULT_REL}/PACKAGE_REPORT.json"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


explicit = [
    "experiments/cfs/symbol/symbol_diff_ack5.py",
    "experiments/pipeline/ast_ack5_candidate_precheck.py",
    "experiments/pipeline/ast_ack5_candidate_precheck_audit.py",
    "experiments/pipeline/package_ast_ack5_candidate_v52.py",
    "experiments/results/MILESTONE_v52.md",
    "paper/main.tex",
    "paper/main.pdf",
    "paper/main.bbl",
    "paper/references.bib",
    "paper/audit_v52.py",
    "paper/audit_v52.json",
    "paper/render_v52.py",
    "paper/finalize_visual_v52.py",
    "paper/visual_review_v52.json",
    "paper/visual_review_v52_pre_hash_fix.json",
    "paper/paper-v52-build-05.log",
    "paper/.preview/v52_geometry.json",
    "paper/main_v51.tex",
    "paper/main_v51.pdf",
    "experiments/results/chinese_draft_v51.md",
    "论文初稿_零配合多Agent写时协调.md",
]
result_root = ROOT / RESULT_REL
result_files = sorted(
    p for p in result_root.rglob("*")
    if p.is_file() and p.name not in {MANIFEST.name, REPORT.name}
)
preview_root = ROOT / "paper/.preview/v52"
preview_files = sorted(p for p in preview_root.rglob("*") if p.is_file())
log_root = ROOT / "experiments/campaign/logs"
log_files = sorted(log_root.glob("paper-v52-*.log"))
files = {str(p.relative_to(ROOT)): p for p in result_files + preview_files + log_files}
for rel in explicit:
    path = ROOT / rel
    if not path.is_file():
        raise FileNotFoundError(rel)
    files[rel] = path

rows = []
for rel in sorted(files):
    path = files[rel]
    if rel.endswith("/runs.jsonl") or "/disks/" in rel:
        tier = "candidate_direct_differential_raw"
    elif "core_regression" in rel:
        tier = "temporary_core_fixture_or_audit"
    elif rel.endswith("audit.json") or "audit-" in rel or "visual_review" in rel:
        tier = "independent_or_joint_audit"
    elif rel.startswith("paper/") or rel.startswith("论文"):
        tier = "working_paper_or_visual_evidence"
    elif "attempt01" in rel or "attempt02" in rel or "attempt03" in rel:
        tier = "retained_failed_attempt"
    else:
        tier = "source_plan_or_execution_log"
    rows.append({"path": rel, "bytes": path.stat().st_size, "sha256": sha(path), "evidence_tier": tier})
MANIFEST.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))

with zipfile.ZipFile(OUT, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
    for row in rows:
        archive.write(files[row["path"]], row["path"])
    archive.write(MANIFEST, str(MANIFEST.relative_to(ROOT)))

verification = []
with zipfile.ZipFile(OUT) as archive:
    bad_crc = archive.testzip()
    if bad_crc is not None:
        raise RuntimeError(f"CRC failure: {bad_crc}")
    names = archive.namelist()
    if len(names) != len(rows) + 1 or len(set(names)) != len(names):
        raise RuntimeError("member count or uniqueness mismatch")
    for row in rows:
        data = archive.read(row["path"])
        actual = hashlib.sha256(data).hexdigest()
        verification.append({"path": row["path"], "passed": len(data) == row["bytes"] and actual == row["sha256"]})
    manifest_data = archive.read(str(MANIFEST.relative_to(ROOT)))
    if hashlib.sha256(manifest_data).hexdigest() != sha(MANIFEST):
        raise RuntimeError("manifest reread mismatch")

failed = [row for row in verification if not row["passed"]]
report = {
    "schema": "ack5-candidate-v52-package-report-v1",
    "generated_at": datetime.now(timezone(timedelta(hours=8))).isoformat(),
    "zip": OUT.name,
    "zip_sha256": sha(OUT),
    "zip_bytes": OUT.stat().st_size,
    "payload_members": len(rows),
    "members_including_manifest": len(rows) + 1,
    "manifest_sha256": sha(MANIFEST),
    "member_reread_passed": len(verification) - len(failed),
    "member_reread_total": len(verification),
    "failed_members": failed,
    "paper_pdf_sha256": sha(ROOT / "paper/main.pdf"),
    "paper_tex_sha256": sha(ROOT / "paper/main.tex"),
    "chinese_sha256": sha(ROOT / "论文初稿_零配合多Agent写时协调.md"),
    "paper_joint_audit": "191/191",
    "paper_targeted_visual": "12/12",
    "candidate_acceptance": "118/118",
    "candidate_independent_audit": "434/434",
    "direct_differentials": 107,
    "temporary_core_fixture_tests": 11,
    "new_formal_gated_writes": 0,
    "ack5_candidate_created": True,
    "ack5_formal_preregistration_created": False,
    "ack5_promoted": False,
    "real_agent_results": None,
    "status": "passed" if not failed else "failed",
}
REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
print(json.dumps({k: report[k] for k in ("zip", "zip_sha256", "zip_bytes", "members_including_manifest", "member_reread_passed", "member_reread_total", "status")}, indent=2))
if failed:
    raise SystemExit(1)
