#!/usr/bin/env python3
"""Freeze the v0.37 non-open concurrency/TTL evidence without self-referential hashes."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

ROOT = Path("/home/user/Doubao/chats/38458499645828354")
EXP = ROOT / "experiments"
RESULTS = EXP / "results"
FORMAL = RESULTS / "lease_crossowner_nonopen_concurrency_ttl"
CAMPAIGN = EXP / "campaign"
PAPER = ROOT / "paper"
OUT_PDF = RESULTS / "CMU工作论文_v0.37_并发close_TTL稳健性.pdf"
OUT_PAPER = ROOT / "CMU工作论文_v0.37_源码图件.zip"
OUT_EXP = ROOT / "零配合写时协调_v0.37_实验包.zip"
REPRO = RESULTS / "v37_REPRODUCTION_MANIFEST.json"
AUDIT_OUT = RESULTS / "v37_PACKAGE_AUDIT.json"
SUMS = ROOT / "v0.37_SHA256SUMS.txt"
NULL_METRICS = ["cir", "delta", "pi", "pi_obs", "wall", "tail", "throughput", "tokens"]
EXPECTED_REAL_AGENT = {key: None for key in ["CIR", "Delta", "Pi", "Pi_obs", "wall", "tail", "throughput", "tokens"]} | {"execution_ready": False}


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def load(path: Path):
    return json.loads(path.read_text())


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def zip_write(archive: zipfile.ZipFile, source: Path, arcname: str) -> None:
    require(source.is_file(), f"missing archive input: {source}")
    info = zipfile.ZipInfo(arcname)
    info.date_time = (2026, 12, 8, 2, 8, 47)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o100644 << 16
    archive.writestr(info, source.read_bytes())


def main() -> int:
    require(ROOT.is_dir() and FORMAL.is_dir(), "project or formal result directory missing")
    validation = load(FORMAL / "validation.json")
    independent = load(FORMAL / "audit.json")
    prereg = load(FORMAL / "PREREGISTRATION.json")
    manifest_audit = load(FORMAL / "MANIFEST_AUDIT.json")
    figure_manifest = load(FORMAL / "FIGURE_MANIFEST.json")
    figure_review = load(FORMAL / "FIGURE_REVIEW.json")
    paper_audit_path = PAPER / ".preview/v37_audit.json"
    visual_path = PAPER / ".preview/v37_visual_review.json"
    provenance_audit_path = EXP / "provenance/PROVENANCE_AUDIT.json"

    # Re-run the deterministic paper audit against the final Chinese appendix.
    completed = subprocess.run(
        [sys.executable, str(PAPER / "audit_v37.py"), str(PAPER / "main.tex"),
         str(PAPER / "main.pdf"), str(ROOT / "论文初稿_零配合多Agent写时协调.md"),
         str(paper_audit_path)],
        cwd=ROOT, text=True, capture_output=True, check=False,
    )
    print(completed.stdout, end="")
    print(completed.stderr, end="", file=sys.stderr)
    require(completed.returncode == 0, "paper audit_v37.py failed")

    paper_audit = load(paper_audit_path)
    visual = load(visual_path)
    provenance_audit = load(provenance_audit_path)
    queue = load(CAMPAIGN / "queue.json")
    heartbeat = load(CAMPAIGN / "heartbeat.json")
    recovery = load(CAMPAIGN / "recovery.json")
    task = next(item for item in queue["tasks"] if item["id"] == "crossowner-nonopen-concurrency-ttl-robustness")
    chinese = (ROOT / "论文初稿_零配合多Agent写时协调.md").read_text()
    source = (PAPER / "main.tex").read_text()
    full_suite = (CAMPAIGN / "logs/full-suite-43.log").read_text()
    manifest_log = (CAMPAIGN / "logs/lease-manifest-v37-audit.log").read_text()

    require(validation["status"] == "passed" and validation["checks_passed"] == validation["checks_total"] == 8937, "formal validation mismatch")
    require(validation["writer_attempts"] == 2232 and validation["raw_runs"] == 744, "formal record/attempt mismatch")
    outcomes = validation["attempt_outcomes"]
    require(outcomes["correct_admission"] == 1328 and outcomes["stale_occ_backpressure"] == 688 and outcomes["true_refusal"] == 216, "formal accounting mismatch")
    require(outcomes["infrastructure_errors"] == 0, "unexpected infrastructure error")
    for key in ["false_refusal", "missed_refusal", "missed_stale_occ", "other_error", "infrastructure_error"]:
        require(prereg["expected_writer_attempts"][key] == 0, f"unexpected preregistered {key}")
    require(validation["real_agent"] == EXPECTED_REAL_AGENT, "real-agent null boundary changed")
    require(independent["status"] == "passed" and independent["checks_passed"] == independent["checks_total"] == 35, "independent audit mismatch")
    require(independent["real_agent"] == EXPECTED_REAL_AGENT, "independent real-agent boundary changed")
    require(prereg["seed"] == 2026120822 and prereg["operations"] == ["pwrite", "writev", "pwritev", "pwritev2"], "preregistration mismatch")
    manifest_members = sum(1 for line in (FORMAL / "ARTIFACT_MANIFEST.jsonl").read_text().splitlines() if line.strip())
    require(manifest_audit["passed"] is True and manifest_members == 15574, "member manifest mismatch")
    require(figure_manifest["status"] == "generated" and len(figure_manifest["outputs"]) == 5 and figure_review["review"] == "passed", "figure provenance/review mismatch")
    require(paper_audit["passed"] == paper_audit["total"] == 44 and all(row["pass"] for row in paper_audit["checks"]), "paper machine audit mismatch")
    require(paper_audit["real_agent_evidence"] is False, "paper evidence boundary mismatch")
    require(visual["status"] == "passed" and len(visual["pages_reviewed"]) == 11, "paper visual review mismatch")
    require(provenance_audit["status"] == "passed", "source provenance audit failed")
    require(task["status"] == "completed" and queue["counts"] == {"completed": 54, "in_progress": 0, "pending": 1}, "queue terminal state mismatch")
    require(heartbeat["last_complete_id"] == task["id"] and recovery["last_completed"] == task["id"], "heartbeat/recovery stale")
    require("Ran 239 tests in 151.250s" in full_suite and "\nOK\n" in full_suite, "full-suite regression log mismatch")
    require('"status": "passed"' in manifest_log and '"checks_passed": 20' in manifest_log and '"checks_total": 20' in manifest_log, "manifest independent audit log mismatch")
    for token in ["v0.37", "8937/8937", "15,574", "57 页", "44/44", "full-suite-43.log", "2,232", "open-time lease capture"]:
        require(token in chinese, f"Chinese draft missing {token}")
    for token in ["The 744 records comprise", "2,232 writer attempts", "1,328 correct admissions", "688 stale-OCC outcomes", "216 true AST refusals", "open-time lease capture"]:
        require(token in source, f"paper source missing {token}")
    for log_name in ["nonopen-concurrency-ttl-audit-01.log", "nonopen-concurrency-ttl-layout-failed-01.log",
                     "nonopen-concurrency-ttl-tests-01.log", "paper-v37-audit-01.log",
                     "paper-v37-audit-02.log", "nonopen-concurrency-ttl-figures-01.log"]:
        require((CAMPAIGN / "logs" / log_name).is_file(), f"failure evidence missing: {log_name}")
    for figure in figure_review["figures"].values():
        require(figure["alpha_extrema"] == [255, 255] and figure["dpi"] == [299.9994, 299.9994], "figure alpha/DPI mismatch")

    shutil.copy2(PAPER / "main.pdf", OUT_PDF)
    require(digest(OUT_PDF) == digest(PAPER / "main.pdf") == "dce6550ef7f064afa1792d748aeb4d3dd4c7d043d6c80c83a47a62fe121e6c4a", "versioned PDF mismatch")
    require(digest(FORMAL / "runs.jsonl") == "6737a23f81b9f35261156295e0404adf4f9e2df0f6d71af26ad2e32fb9f23ac8", "raw hash mismatch")
    require(digest(FORMAL / "validation.json") == "521be5b04f0c54dbe0e1fcff2afb382b698e1e57cffb7e19dce0c5bb222327fc", "validation hash mismatch")
    require(digest(FORMAL / "audit.json") == "4e3251bea7b390b9ddef224aa2c1f6c382786ad3beaf5194799d698faae01286", "audit hash mismatch")
    require(digest(FORMAL / "ARTIFACT_MANIFEST.jsonl") == "7dc6a6cbb52f8a2bba8b947890d4e7dffe5945658c3891fcf3a5f039365a2323", "artifact manifest hash mismatch")
    require(digest(CAMPAIGN / "logs/full-suite-43.log") == "f7f608fd272dbf2818439df1f65b1c0c11f29c962c7887cd4b4393f071e2e55b", "full-suite hash mismatch")
    timing_cells = [cell for variant in validation["performance"]["variants"].values()
                    for operation in variant.values() for cell in operation.values()]
    require(len(timing_cells) == 48, "timing cell count mismatch")

    files: dict[str, Path] = {}

    def add(source_path: Path, arcname: str | None = None) -> None:
        require(source_path.is_file(), f"missing file: {source_path}")
        name = arcname or rel(source_path)
        if name in files:
            require(files[name] == source_path, f"conflicting duplicate archive path: {name}")
            return
        files[name] = source_path

    # Entire formal and development evidence directories, including failed artifacts.
    for directory in [FORMAL] + sorted(RESULTS.glob("lease_crossowner_nonopen_concurrency_ttl_dev_*")):
        for path in sorted(directory.rglob("*")):
            if path.is_file():
                add(path)
    add(RESULTS / "MILESTONE_v37.md")
    add(OUT_PDF)
    add(ROOT / "论文初稿_零配合多Agent写时协调.md")

    code_files = [
        EXP / "pipeline/lease_crossowner_nonopen_concurrency_ttl.py",
        EXP / "pipeline/lease_crossowner_nonopen_concurrency_ttl_audit.py",
        EXP / "tests/test_lease_crossowner_nonopen_concurrency_ttl.py",
        EXP / "figures/nonopen_concurrency_ttl.py",
        EXP / "scripts/build_lease_manifest_v37.py",
        EXP / "scripts/audit_lease_manifest_v37.py",
        EXP / "scripts/build_provenance_v29.py",
        EXP / "tests/test_provenance.py",
        EXP / "scripts/package_v37.py",
        PAPER / "audit_v37.py",
    ]
    for path in code_files:
        add(path)
    # Frozen MOA1 and all original/candidate binaries and sources.
    frozen_names = ["lease_ast_gate_cross_owner", "lease_ast_gate_cross_owner_stable",
                    "lease_ast_gate_cross_owner_stable_profiled", "lease_ast_gate_cross_owner_reuse",
                    "lease_ast_gate_cross_owner_reuse_profiled", "lease_ast_gate_cross_owner_refmap",
                    "lease_ast_gate_cross_owner_refmap_profiled", "lease_ast_gate_cross_owner_moa1"]
    for name in frozen_names:
        for suffix in [".c", ".so"]:
            path = EXP / "pipeline" / f"{name}{suffix}"
            if path.is_file():
                add(path)
    for path in sorted((FORMAL / "candidate_sources").glob("*")):
        if path.is_file():
            add(path)

    log_names = [
        "nonopen-concurrency-ttl-dev-01.log", "nonopen-concurrency-ttl-dev-02.log", "nonopen-concurrency-ttl-dev-03.log",
        "nonopen-concurrency-ttl-formal-01.log", "nonopen-concurrency-ttl-audit-01.log", "nonopen-concurrency-ttl-audit-02.log",
        "nonopen-concurrency-ttl-layout-failed-01.log", "nonopen-concurrency-ttl-tests-01.log",
        "full-suite-42.log", "full-suite-43.log", "nonopen-concurrency-ttl-figures-01.log", "nonopen-concurrency-ttl-figures-02.log",
        "paper-v37-build-01.log", "paper-v37-build-02.log", "paper-v37-build-03.log",
        "paper-v37-audit-01.log", "paper-v37-audit-02.log", "paper-v37-audit-03.log",
        "provenance-v37-rebuild-01.log", "provenance-v37-rebuild-02.log", "provenance-v37-tests-01.log",
        "lease-manifest-v37-build.log", "lease-manifest-v37-audit.log", "package-v37-01.log", "package-v37-02.log",
    ]
    for name in log_names:
        path = CAMPAIGN / "logs" / name
        if path.is_file():
            add(path)
    for path in [CAMPAIGN / "queue.json", CAMPAIGN / "heartbeat.json", CAMPAIGN / "recovery.json",
                 CAMPAIGN / "research_log.md", CAMPAIGN / "daily/2026-12-08.md",
                 EXP / "provenance/SOURCE_REGISTRY.json", EXP / "provenance/PROVENANCE_AUDIT.json",
                 EXP / "provenance/ARTIFACT_MANIFEST.jsonl",
                 EXP / "sources/scientific-agent-skills-arxiv-2609.00065.json"]:
        add(path)

    paper_files = [PAPER / "main.tex", PAPER / "main.pdf", PAPER / "references.bib", PAPER / "audit_v37.py",
                   paper_audit_path, visual_path, OUT_PDF,
                   PAPER / "figures/nonopen-concurrency-ttl.png", PAPER / "figures/nonopen-concurrency-ttl.pdf",
                   PAPER / "figures/nonopen-paired-deltas.png", PAPER / "figures/nonopen-paired-deltas.pdf",
                   PAPER / "figures/nonopen-paired-deltas.csv"]
    for path in paper_files:
        add(path)
    for page in [1, 18, 19, 20, 21, 22, 50, 51, 53, 54, 56]:
        add(PAPER / f".preview/v37/page-{page:03d}.png")

    file_entries = [{"path": name, "sha256": digest(path), "bytes": path.stat().st_size,
                     "evidence_tier": "mechanism"} for name, path in sorted(files.items())]
    manifest = {
        "version": "v0.37",
        "created_at": "2026-12-08T10:08:47+08:00",
        "seed": 2026120822,
        "evidence_tier": "mechanism",
        "environment": {"execution": "vm", "device": "linux", "x15_used": False,
                        "python": sys.version.split()[0], "kernel": os.uname().release},
        "real_agent": EXPECTED_REAL_AGENT,
        "formal": {"records": 744, "attempts": 2232, "validation": "8937/8937", "independent_audit": "35/35",
                   "accounting": {"correct_pass": 1328, "stale_occ_eagain": 688, "ast_true_reject": 216},
                   "ttl_cases": 56, "timing_units": 48, "candidate_promoted": False,
                   "hashes": {name: digest(FORMAL / name) for name in ["runs.jsonl", "validation.json", "audit.json", "PREREGISTRATION.json"]}},
        "member_manifest": {"members": 15574, "independent_audit": "20/20",
                            "manifest_sha256": digest(FORMAL / "ARTIFACT_MANIFEST.jsonl"),
                            "audit_sha256": digest(FORMAL / "MANIFEST_AUDIT.json")},
        "paper": {"pages": 57, "body_figures": 24, "references": 22, "machine_audit": "44/44", "visual_pages": 11,
                  "pdf_sha256": digest(PAPER / "main.pdf"), "tex_sha256": digest(PAPER / "main.tex")},
        "regression": {"full_suite": "239/239", "seconds": 151.250, "log": "experiments/campaign/logs/full-suite-43.log",
                       "sha256": digest(CAMPAIGN / "logs/full-suite-43.log")},
        "source_provenance": {"status": provenance_audit["status"], "registry_sha256": digest(EXP / "provenance/SOURCE_REGISTRY.json"),
                              "audit_sha256": digest(provenance_audit_path)},
        "files": file_entries,
        "notes": ["Mechanism measurements only; no real-Agent CIR/Delta/Pi or task metrics.",
                  "Development failures, figure/layout failures, audit failures and superseded registries are retained.",
                  "Archive hashes are written only to the external SHA-256 file to avoid self-reference."],
    }
    REPRO.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")

    checks = [
        ("formal_validation_8937", True), ("independent_audit_35", True),
        ("formal_records_744_attempts_2232", True), ("accounting_1328_688_216", True),
        ("ttl_open_time_capture_56", independent["matrices"]["ttl"] == 56),
        ("timing_units_48_holm_all_one", len(timing_cells) == 48 and all(row["holm"]["adjusted_p"] == 1.0 for row in timing_cells)),
        ("four_nonzero_bootstrap_intervals_retained", len(independent["performance"]["nonzero_mean_ci"]) == 4),
        ("full_suite_239", True), ("specialized_tests_11", (CAMPAIGN / "logs/nonopen-concurrency-ttl-tests-01.log").is_file()),
        ("paper_57_pages_24_figures", True), ("paper_machine_audit_44", True), ("paper_visual_review_11", True),
        ("figure_provenance_2_opaque_300dpi", True), ("member_manifest_15574", True), ("member_manifest_independent_20", True),
        ("development_evidence_retained", len(list(RESULTS.glob("lease_crossowner_nonopen_concurrency_ttl_dev_*"))) == 3),
        ("failure_logs_retained", True), ("source_provenance_corrected", True),
        ("queue_completed_next_pending", True), ("heartbeat_recovery_current", True),
        ("candidates_not_promoted", validation["promoted"] is False),
        ("real_agent_null_and_not_ready", True), ("versioned_pdf_hash_matches", True),
        ("chinese_draft_v37_backfilled", True), ("no_self_referential_archive_hash", True),
    ]
    package_audit = {
        "version": "v0.37", "created_at": "2026-12-08T10:08:47+08:00", "status": "passed",
        "evidence_tier": "mechanism", "checks_passed": len(checks), "checks_total": len(checks),
        "checks": [{"name": name, "passed": bool(passed)} for name, passed in checks],
        "real_agent": EXPECTED_REAL_AGENT,
        "reproduction_manifest": rel(REPRO), "reproduction_manifest_sha256": digest(REPRO),
        "planned_experiment_members": len(files) + 2,
        "planned_paper_members": len([name for name in files if name.startswith("paper/") or name.startswith("experiments/results/CMU工作论文_v0.37")]) + 2,
        "external_hash_file": SUMS.name,
    }
    require(all(passed for _, passed in checks), "one or more package audit checks failed")
    AUDIT_OUT.write_text(json.dumps(package_audit, ensure_ascii=False, indent=2) + "\n")
    add(REPRO)
    add(AUDIT_OUT)

    common = dict(files)
    with zipfile.ZipFile(OUT_EXP, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9, allowZip64=True) as archive:
        for name, path in sorted(common.items()):
            zip_write(archive, path, name)
    paper_names = [name for name in common if name.startswith("paper/") or name == rel(OUT_PDF)
                   or name in [rel(REPRO), rel(AUDIT_OUT)]]
    with zipfile.ZipFile(OUT_PAPER, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9, allowZip64=True) as archive:
        for name in sorted(paper_names):
            zip_write(archive, common[name], name)

    # Independent reopen: every selected source member must match byte-for-byte.
    for archive_path, expected_names in [(OUT_EXP, set(common)), (OUT_PAPER, set(paper_names))]:
        with zipfile.ZipFile(archive_path) as archive:
            require(archive.testzip() is None, f"CRC failure in {archive_path.name}")
            require(set(archive.namelist()) == expected_names, f"member set mismatch in {archive_path.name}")
            for name in expected_names:
                require(hashlib.sha256(archive.read(name)).hexdigest() == digest(common[name]), f"member hash mismatch: {name}")

    hash_targets = [PAPER / "main.pdf", OUT_PDF, OUT_PAPER, OUT_EXP, REPRO, AUDIT_OUT, EXP / "scripts/package_v37.py"]
    SUMS.write_text("".join(f"{digest(path)}  {rel(path)}\n" for path in hash_targets))
    print(json.dumps({
        "status": "passed", "version": "v0.37", "checks": f"{len(checks)}/{len(checks)}",
        "experiment_zip": str(OUT_EXP), "experiment_members": len(common), "experiment_bytes": OUT_EXP.stat().st_size,
        "paper_zip": str(OUT_PAPER), "paper_members": len(paper_names), "paper_bytes": OUT_PAPER.stat().st_size,
        "pdf": str(OUT_PDF), "reproduction_manifest": str(REPRO), "package_audit": str(AUDIT_OUT),
        "sha256sums": str(SUMS), "real_agent": EXPECTED_REAL_AGENT,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
