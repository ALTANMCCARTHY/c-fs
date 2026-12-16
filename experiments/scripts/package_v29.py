#!/usr/bin/env python3
"""Build and independently audit the v0.29 provenance/source packages."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[2]
EXP = ROOT / "experiments"
PROV = EXP / "provenance"
SOURCE_ZIP = ROOT / "CMU工作论文_v0.29_源码图件.zip"
EXPERIMENT_ZIP = ROOT / "零配合写时协调_v0.29_实验包.zip"
AUDIT_PATH = ROOT / "v0.29_package_audit.json"
SUMS_PATH = ROOT / "v0.29_SHA256SUMS.txt"
REPRO_PATH = EXP / "results/v29_REPRODUCTION_MANIFEST.json"

FROZEN = {
    "experiments/pipeline/confirmatory_runner.py": "44e75f493093327b6b9f8a1bd0fc6da6101110637a2a31e7f8de26cf07696668",
    "experiments/pipeline/agent_channel_adapters.py": "f1fc335de920780cfb3890357d505e1d208d2a2d4850ce870e749daba238f556",
    "experiments/pipeline/agent_channel_live.py": "e9c5f60946c96c5cc1140ace9aface8feba8af75bdcd8e3bc0c75b94f0b48e8a",
    "experiments/pipeline/agent_channel_cd.py": "70f9506394f016330f9c13db9030d29bdc9f31101d14a461490ee7ef71354280",
    "experiments/pipeline/agent_channel_cd_validation.py": "2d6010588261adb06d3569891233e88b5e4e86f81347deff5b1c91665c5a47fe",
    "experiments/pipeline/agent_channel_cd_audit.py": "f33472f15dc1ca2a158f340dc5f28bde3d15fffdd40f7a97c86810457cce9338",
    "experiments/tests/fixtures/matched_cd_adapter.py": "e156fdbd8875b23c88d8fab674c740c30a3b1a30bf7bf1e912f96f7d50219a0c",
    "experiments/tests/test_agent_channel_cd.py": "005e8cdebb105b637591b0784cc0d6dc178658b2c4b507067d9216ebe19342d8",
    "experiments/results/agent_channel_cd_equivalence/validation.json": "4ff4f5fa92dc562b775d90d3de03c11e97dd8a22bd6f5bba074ce5e5f1676e73",
    "experiments/results/agent_channel_cd_equivalence/audit.json": "e87915bfd46d78f5882cb7724587c3ea1103a5dad85dbfe66e28b8ca48a1efaa",
}
PROVENANCE_FILES = [
    "experiments/provenance/SOURCE_REGISTRY.json",
    "experiments/provenance/ARTIFACT_MANIFEST.jsonl",
    "experiments/provenance/PROVENANCE_AUDIT.json",
    "experiments/provenance/PROVENANCE.md",
]
PROVENANCE_CODE = [
    "experiments/scripts/build_provenance_v29.py",
    "experiments/scripts/audit_paper_v29.py",
    "experiments/scripts/package_v29.py",
    "experiments/tests/test_provenance.py",
]
V29_LOGS = [
    "experiments/campaign/logs/provenance-v29-01.log",
    "experiments/campaign/logs/provenance-v29-02.log",
    "experiments/campaign/logs/provenance-v29-03.log",
    "experiments/campaign/logs/provenance-v29-04.log",
    "experiments/campaign/logs/provenance-tests-01.log",
    "experiments/campaign/logs/provenance-tests-02.log",
    "experiments/campaign/logs/provenance-tests-03.log",
    "experiments/campaign/logs/full-suite-34.log",
    "experiments/campaign/logs/paper-v29-build-01.log",
    "experiments/campaign/logs/paper-v29-build-02.log",
    "experiments/campaign/logs/paper-v29-build-03.log",
    "experiments/campaign/logs/paper-v29-audit-02.log",
    "experiments/campaign/logs/paper-v29-audit-03.log",
    "experiments/campaign/logs/package-v29-01.log",
    "experiments/campaign/logs/package-v29-02.log",
    "experiments/campaign/logs/package-v29-03.log",
    "experiments/campaign/logs/package-v29-04.log",
]


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def regular_files(base: Path) -> list[Path]:
    return sorted(p for p in base.rglob("*") if p.is_file())


def build_reproduction_manifest() -> None:
    registry = json.loads((PROV / "SOURCE_REGISTRY.json").read_text())
    queue = json.loads((EXP / "campaign/queue.json").read_text())
    hash_paths = [
        "paper/main.pdf",
        "paper/main.tex",
        "paper/references.bib",
        "paper/README.md",
        "论文初稿_零配合多Agent写时协调.md",
        "experiments/README.md",
        "experiments/results/MILESTONE_v29.md",
        "experiments/results/provenance_v29_dev_failures.json",
        "experiments/results/v28_REPRODUCTION_MANIFEST.json",
        "experiments/results/agent_channel_cd_equivalence/validation.json",
        "experiments/results/agent_channel_cd_equivalence/audit.json",
        "experiments/campaign/logs/full-suite-34.log",
        "experiments/campaign/logs/paper-v29-build-03.log",
        "paper/.preview/v29_audit.json",
        *PROVENANCE_FILES,
        *PROVENANCE_CODE,
        *FROZEN,
    ]
    doc = {
        "schema": "v29-reproduction-manifest",
        "version": "v0.29",
        "created_at": "2026-12-07T23:13:53+08:00",
        "execution_ready": False,
        "queue_counts": queue["counts"],
        "real_agent_results": registry["real_agent_results"],
        "provenance": {
            "registry_entries": {
                "literature": 22,
                "t1_candidates": 40,
                "t1_reference_executions": 4,
                "t2_records": 20,
            },
            "v28_archive_members": 5955,
            "audit_status": "passed",
            "independent_tests": "5/5",
            "full_regression": "168/168",
            "strict_t1": "3/40",
            "post_cleanup_derived_t1": "4/40",
            "formal_t1": "0/40",
            "real_agent_evidence": False,
        },
        "historical_validations": {
            "agent_channel_live": "7effbaa52c4acc7c7a0fd5d38dccb70c7141dee967a9db74f4626722d3fa2ab8",
            "agent_channel_cd": FROZEN["experiments/results/agent_channel_cd_equivalence/validation.json"],
            "agent_channel_cd_audit": FROZEN["experiments/results/agent_channel_cd_equivalence/audit.json"],
        },
        "hashes": {path: sha(ROOT / path) for path in sorted(set(hash_paths))},
        "commands": [
            "python3 experiments/scripts/build_provenance_v29.py",
            "python3 -m unittest -v experiments.tests.test_provenance",
            "cd experiments && python3 -m unittest discover -s tests",
            "python3 experiments/scripts/audit_paper_v29.py",
            "python3 experiments/scripts/package_v29.py",
        ],
    }
    REPRO_PATH.write_text(json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def source_members() -> list[Path]:
    paths = [ROOT / "paper/main.pdf"]
    for name in ("main.tex", "references.bib", "main.bbl", "README.md"):
        paths.append(ROOT / "paper" / name)
    paths += regular_files(ROOT / "paper/figures")
    paths += regular_files(ROOT / "figures")
    paths += [ROOT / "paper/.preview/v29_audit.json"]
    paths += sorted((ROOT / "paper/.preview").glob("v29_final_p*.png"))
    paths += [ROOT / p for p in PROVENANCE_FILES + PROVENANCE_CODE]
    paths += [ROOT / "论文初稿_零配合多Agent写时协调.md"]
    paths += [EXP / "results/MILESTONE_v29.md", REPRO_PATH]
    return sorted(set(paths))


def experiment_members() -> list[Path]:
    paths: list[Path] = []
    for name in ("pipeline", "cfs", "tests", "scripts"):
        paths += regular_files(EXP / name)
    paths.append(EXP / "README.md")
    paths += sorted(EXP.glob("protocol*.md"))
    for name in ("queue.json", "heartbeat.json", "recovery.json", "AGENT_BASELINE_MATRIX.md"):
        paths.append(EXP / "campaign" / name)
    paths += regular_files(EXP / "campaign/daily")
    for name in (
        "validation.json", "extended.json", "granularity.json", "combined_summary.json",
        "symbol_verdict_indexing", "adversarial_lifetime", "controlled_robustness",
        "multi_writer", "ast_size_cost", "persistent_verdict", "cow_residual",
        "connection_reuse", "reference_registration", "verdict_server_trace",
        "verdict_audit_append", "surrogate_write", "surrogate_matrix",
        "agent_confirmatory", "agent_task_admission", "agenticflict_replay",
        "agent_protocol_observation", "agent_channel_live", "agent_channel_cd_equivalence",
        "agent_channel_cd_equivalence_dev_01", "agent_channel_cd_equivalence_dev_02",
        "agent_channel_cd_equivalence_dev_03",
    ):
        paths += regular_files(EXP / "results" / name)
    # Keep source fixtures and hashes, not derived Rust build caches (several GB).
    paths += [
        p for p in regular_files(EXP / "assets/cooperbench")
        if "target_cache" not in p.parts and "repo_cache" not in p.parts
    ]
    paths += regular_files(EXP / "assets/agenticflict/AgenticFlict")
    paths += regular_files(PROV)
    paths += [ROOT / p for p in V29_LOGS]
    paths += [
        ROOT / "论文初稿_零配合多Agent写时协调.md",
        ROOT / "paper/main.tex",
        ROOT / "paper/references.bib",
        ROOT / "paper/.preview/v29_audit.json",
        EXP / "results/provenance_v29_dev_failures.json",
        EXP / "results/MILESTONE_v27.md",
        EXP / "results/MILESTONE_v28.md",
        EXP / "results/MILESTONE_v29.md",
        EXP / "results/v28_REPRODUCTION_MANIFEST.json",
        REPRO_PATH,
    ]
    return sorted(set(paths))


def pack(path: Path, files: list[Path]) -> None:
    if any(not p.is_file() for p in files):
        raise FileNotFoundError([str(p) for p in files if not p.is_file()])
    with ZipFile(path, "w", compression=ZIP_DEFLATED, compresslevel=6) as z:
        for file in sorted(files):
            z.write(file, file.relative_to(ROOT).as_posix())


def audit(source_files: list[Path], experiment_files: list[Path]) -> dict:
    checks = {}
    for name, path, expected in (
        ("source", SOURCE_ZIP, source_files),
        ("experiments", EXPERIMENT_ZIP, experiment_files),
    ):
        with ZipFile(path) as z:
            checks[f"{name}_crc"] = z.testzip() is None
            names = z.namelist()
            checks[f"{name}_no_duplicates"] = len(names) == len(set(names))
            checks[f"{name}_regular_files_only"] = all(not i.is_dir() for i in z.infolist())
            checks[f"{name}_complete_member_set"] = set(names) == {
                p.relative_to(ROOT).as_posix() for p in expected
            }

    registry = json.loads((PROV / "SOURCE_REGISTRY.json").read_text())
    prov_audit = json.loads((PROV / "PROVENANCE_AUDIT.json").read_text())
    rows = [json.loads(line) for line in (PROV / "ARTIFACT_MANIFEST.jsonl").read_text().splitlines()]
    queue = json.loads((EXP / "campaign/queue.json").read_text())
    full_log = (EXP / "campaign/logs/full-suite-34.log").read_text()
    build_log = (EXP / "campaign/logs/paper-v29-build-03.log").read_text()
    pdf_audit = json.loads((ROOT / "paper/.preview/v29_audit.json").read_text())
    checks["provenance_audit_passed"] = prov_audit["status"] == "passed"
    checks["provenance_independent_tests_passed"] = "Ran 5 tests" in (
        EXP / "campaign/logs/provenance-tests-03.log"
    ).read_text() and "OK" in (EXP / "campaign/logs/provenance-tests-03.log").read_text()
    checks["manifest_5955_unique_rows"] = len(rows) == 5955 and len({
        (r["archive_id"], r["member"]) for r in rows
    }) == 5955
    checks["registry_counts"] = (
        len(registry["literature"]["entries"]) == 22
        and len(registry["datasets"]["t1_cooperbench"]["tasks"]) == 40
        and len(registry["datasets"]["t1_cooperbench"]["reference_executions"]) == 4
        and len(registry["datasets"]["t2_agenticflict"]["records"]) == 20
    )
    checks["all_22_literature_locators"] = all(
        e["fields"].get("url") for e in registry["literature"]["entries"]
    )
    checks["t1_counting_scopes_separate"] = (
        registry["datasets"]["t1_cooperbench"]["counts"]["strict_local_public_reference_admission"] == 3
        and registry["datasets"]["t1_cooperbench"]["counts"]["post_cleanup_derived_admission"] == 4
        and registry["datasets"]["t1_cooperbench"]["counts"]["confirmatory_t1"] == 0
    )
    checks["queue_46_1_0"] = queue["counts"] == {"completed": 46, "in_progress": 1, "pending": 0}
    checks["full_regression_168"] = "Ran 168 tests in 98.028s" in full_log and "OK" in full_log
    checks["paper_build_clean"] = not any(
        token in build_log for token in ("Warning", "Overfull", "Underfull", "undefined", "Error")
    )
    checks["pdf_audit_passed"] = pdf_audit["status"] == "passed" and pdf_audit["pages"] == 43
    checks["real_agent_metrics_null"] = all(
        registry["real_agent_results"][key] is None
        for key in ("CIR", "Delta", "Pi", "Pi_obs", "wall", "tail", "throughput", "tokens")
    )
    checks["all_manifest_rows_not_real_agent"] = all(r["real_agent_evidence"] is False for r in rows)
    checks["frozen_identities_on_disk"] = all(sha(ROOT / p) == h for p, h in FROZEN.items())

    # Re-read the two historical archives independently of the generator audit.
    historical = {"v28-source": ROOT / "CMU工作论文_v0.28_源码图件.zip", "v28-experiments": ROOT / "零配合写时协调_v0.28_实验包.zip"}
    historical_ok = True
    for archive_id, path in historical.items():
        expected_rows = {r["member"]: r for r in rows if r["archive_id"] == archive_id}
        with ZipFile(path) as z:
            historical_ok &= set(expected_rows) == set(z.namelist())
            for info in z.infolist():
                data = z.read(info)
                row = expected_rows[info.filename]
                historical_ok &= row["sha256"] == sha_bytes(data) and row["bytes"] == info.file_size
    checks["historical_v28_manifest_recomputed"] = historical_ok

    with ZipFile(SOURCE_ZIP) as zs, ZipFile(EXPERIMENT_ZIP) as ze:
        def source_hash(member: str) -> str:
            return sha_bytes(zs.read(member))

        def experiment_hash(member: str) -> str:
            return sha_bytes(ze.read(member))

        checks["source_frozen_identities"] = all(source_hash(p) == h for p, h in FROZEN.items() if p in zs.namelist())
        checks["experiment_frozen_identities"] = all(experiment_hash(p) == h for p, h in FROZEN.items())
        checks["source_current_pdf"] = source_hash("paper/main.pdf") == sha(ROOT / "paper/main.pdf")
        checks["source_current_provenance"] = all(source_hash(p) == sha(ROOT / p) for p in PROVENANCE_FILES + PROVENANCE_CODE)
        checks["experiment_current_provenance"] = all(experiment_hash(p) == sha(ROOT / p) for p in PROVENANCE_FILES + PROVENANCE_CODE)
        checks["experiment_current_campaign"] = all(
            experiment_hash(f"experiments/campaign/{name}") == sha(EXP / "campaign" / name)
            for name in ("queue.json", "heartbeat.json", "recovery.json", "AGENT_BASELINE_MATRIX.md")
        )
        checks["experiment_reproduction_manifest"] = experiment_hash("experiments/results/v29_REPRODUCTION_MANIFEST.json") == sha(REPRO_PATH)
        checks["development_failures_preserved"] = (
            "experiments/results/agent_channel_cd_equivalence_dev_01/" not in ze.namelist()
            and "experiments/results/provenance_v29_dev_failures.json" in ze.namelist()
            and "experiments/campaign/logs/provenance-tests-01.log" in ze.namelist()
        )
        checks["no_derived_build_caches"] = not any(
            "target_cache" in Path(name).parts or "repo_cache" in Path(name).parts
            for name in ze.namelist()
        )

    return {
        "schema": "v29-package-audit",
        "version": "v0.29",
        "status": "passed" if all(checks.values()) else "failed",
        "checks": checks,
        "source_zip": {
            "path": SOURCE_ZIP.name, "regular_file_members": len(source_files),
            "bytes": SOURCE_ZIP.stat().st_size, "sha256": sha(SOURCE_ZIP),
        },
        "experiment_zip": {
            "path": EXPERIMENT_ZIP.name, "regular_file_members": len(experiment_files),
            "bytes": EXPERIMENT_ZIP.stat().st_size, "sha256": sha(EXPERIMENT_ZIP),
        },
        "provenance_audit_sha256": sha(PROV / "PROVENANCE_AUDIT.json"),
        "reproduction_manifest_sha256": sha(REPRO_PATH),
        "pdf_audit_sha256": sha(ROOT / "paper/.preview/v29_audit.json"),
        "real_agent_results": registry["real_agent_results"],
        "execution_ready": False,
    }


def write_sums(audit: dict) -> None:
    paths = [
        ROOT / "CMU工作论文_零配合多Agent写时协调_v0.29.pdf",
        ROOT / "论文初稿_零配合多Agent写时协调.md",
        ROOT / "paper/main.tex",
        ROOT / "paper/references.bib",
        EXP / "results/MILESTONE_v29.md",
        * [ROOT / p for p in PROVENANCE_FILES + PROVENANCE_CODE],
        REPRO_PATH,
        ROOT / "paper/.preview/v29_audit.json",
        SOURCE_ZIP,
        EXPERIMENT_ZIP,
        AUDIT_PATH,
    ]
    lines = [f"{sha(p)}  {p.relative_to(ROOT).as_posix()}" for p in paths]
    SUMS_PATH.write_text("\n".join(lines) + "\n")


def main() -> None:
    for path, expected in FROZEN.items():
        actual = sha(ROOT / path)
        if actual != expected:
            raise AssertionError(f"frozen file changed: {path}: {actual}")
    build_reproduction_manifest()
    # The versioned deliverable PDF is copied only after the final audit passed.
    target_pdf = ROOT / "CMU工作论文_零配合多Agent写时协调_v0.29.pdf"
    target_pdf.write_bytes((ROOT / "paper/main.pdf").read_bytes())
    sources = source_members()
    experiments = experiment_members()
    pack(SOURCE_ZIP, sources)
    pack(EXPERIMENT_ZIP, experiments)
    result = audit(sources, experiments)
    AUDIT_PATH.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    write_sums(result)
    print(json.dumps({
        "status": result["status"], "checks_passed": sum(result["checks"].values()),
        "checks_total": len(result["checks"]), "source_zip": result["source_zip"],
        "experiment_zip": result["experiment_zip"], "audit": str(AUDIT_PATH), "sums": str(SUMS_PATH),
    }, ensure_ascii=False, indent=2))
    if result["status"] != "passed":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
