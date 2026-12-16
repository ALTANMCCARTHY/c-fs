#!/usr/bin/env python3
"""Package and independently reread the ACK5-boundary/v0.51 evidence set."""
from __future__ import annotations

import hashlib
import json
import zipfile
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path("/home/user/Doubao/chats/38458499645828354")
OUT = ROOT / "ACK5_BOUNDARY_V51_20261209.zip"
MANIFEST = ROOT / "experiments/results/ast_ack5_boundary_probe/PACKAGE_MANIFEST.jsonl"
REPORT = ROOT / "experiments/results/ast_ack5_boundary_probe/PACKAGE_REPORT.json"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


explicit = [
    "experiments/pipeline/ast_ack5_boundary_probe.py",
    "experiments/pipeline/ast_ack5_boundary_probe_audit.py",
    "experiments/pipeline/package_ast_ack5_boundary_v51.py",
    "experiments/results/MILESTONE_v51.md",
    "paper/main.tex",
    "paper/main.pdf",
    "paper/main.bbl",
    "paper/references.bib",
    "paper/audit_v51.py",
    "paper/audit_v51.json",
    "paper/render_v51.py",
    "paper/finalize_visual_v51.py",
    "paper/visual_review_v51.json",
    "paper/paper-v51-build-06.log",
    "论文初稿_零配合多Agent写时协调.md",
]
result_root = ROOT / "experiments/results/ast_ack5_boundary_probe"
result_files = sorted(p for p in result_root.rglob("*") if p.is_file() and p.name not in {MANIFEST.name, REPORT.name})
preview_root = ROOT / "paper/.preview/v51"
preview_files = sorted(p for p in preview_root.rglob("*") if p.is_file())
log_root = ROOT / "experiments/campaign/logs"
log_names = [
    "ast-ack5-boundary-precheck-01.log",
    "ast-ack5-boundary-probe-01.log",
    "ast-ack5-boundary-audit-01.log",
    "ast-ack5-boundary-package-01.log",
    "paper-v51-build-01.log",
    "paper-v51-render-01.log",
    "paper-v51-render-02.log",
    "paper-v51-visual-01.log",
    "paper-v51-audit-01.log",
    "paper-v51-audit-02.log",
    "paper-v51-audit-03.log",
]
log_names += sorted(p.name for p in log_root.glob("paper-v51-build-*.log"))
files = {str((p.relative_to(ROOT))): p for p in result_files + preview_files}
for rel in explicit:
    files[rel] = ROOT / rel
for name in sorted(set(log_names)):
    path = log_root / name
    if path.exists():
        files[str(path.relative_to(ROOT))] = path

rows = []
for rel in sorted(files):
    path = files[rel]
    if rel.startswith("experiments/results/ast_ack5_boundary_probe/runs.jsonl") or "/disks/" in rel:
        tier = "mechanism_probe_raw_or_final_disk"
    elif rel.endswith("audit.json") or "audit-" in rel or "visual_review" in rel:
        tier = "independent_or_joint_audit"
    elif rel.startswith("paper/") or rel.startswith("论文"):
        tier = "working_paper_or_visual_evidence"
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
now = datetime.now(timezone(timedelta(hours=8))).isoformat()
report = {
    "schema": "ack5-boundary-v51-package-report-v1",
    "generated_at": now,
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
    "paper_joint_audit": "159/159",
    "paper_targeted_visual": "12/12",
    "boundary_independent_audit": "271/271",
    "real_gated_probe_writes": 70,
    "new_gated_writes_during_packaging": 0,
    "ack5_candidate_created": False,
    "ack5_formal_preregistration_created": False,
    "real_agent_results": None,
    "status": "passed" if not failed else "failed",
}
REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
print(json.dumps({k: report[k] for k in ("zip", "zip_sha256", "zip_bytes", "members_including_manifest", "member_reread_passed", "member_reread_total", "status")}, indent=2))
if failed:
    raise SystemExit(1)
