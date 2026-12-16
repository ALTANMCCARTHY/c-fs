#!/usr/bin/env python3
"""Build and independently audit the v0.28 source and experiment archives."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import shutil
import stat
import zipfile

ROOT = Path(__file__).resolve().parents[2]
EXP = ROOT / "experiments"
PAPER = ROOT / "paper"
SOURCE = ROOT / "CMU工作论文_v0.28_源码图件.zip"
EXPERIMENT = ROOT / "零配合写时协调_v0.28_实验包.zip"
BASE = ROOT / "零配合写时协调_v0.27_实验包.zip"
PDF_COPY = ROOT / "CMU工作论文_零配合多Agent写时协调_v0.28.pdf"
AUDIT = ROOT / "v0.28_package_audit.json"
SUMS = ROOT / "v0.28_SHA256SUMS.txt"
FIXED_TIME = (2026, 12, 7, 22, 21, 24)


def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def arc(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def add_file(files: dict[str, bytes], path: Path) -> None:
    if not path.is_file():
        raise FileNotFoundError(path)
    files[arc(path)] = path.read_bytes()


def add_tree(files: dict[str, bytes], path: Path, suffixes: set[str] | None = None) -> None:
    if not path.exists():
        raise FileNotFoundError(path)
    for item in sorted(path.rglob("*")):
        if not item.is_file() or "__pycache__" in item.parts or item.suffix == ".pyc":
            continue
        if suffixes is not None and item.suffix not in suffixes:
            continue
        add_file(files, item)


def write_zip(path: Path, files: dict[str, bytes]) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            z.writestr(info, files[name])
    tmp.replace(path)


source: dict[str, bytes] = {}
for rel in (
    "paper/README.md", "paper/main.pdf", "paper/main.tex", "paper/references.bib",
    "paper/WHITE_FIGURE_STYLE.md", "paper/.preview/v28_audit.json",
    "paper/figure_style_archive/white-background-audit.json",
    "paper/figure_style_archive/white-pdf-audit.json",
    "论文初稿_零配合多Agent写时协调.md",
    "experiments/results/MILESTONE_v28.md",
    "experiments/results/v28_REPRODUCTION_MANIFEST.json",
):
    add_file(source, ROOT / rel)
for path in sorted(PAPER.glob("make*.py")):
    add_file(source, path)
add_tree(source, PAPER / "figures", {".png", ".svg", ".json"})
write_zip(SOURCE, source)

# Inherit the audited v0.27 selective evidence set and refresh any path from disk.
experiment: dict[str, bytes] = {}
with zipfile.ZipFile(BASE) as old:
    if old.testzip() is not None:
        raise RuntimeError("v0.27 base archive CRC failure")
    for name in old.namelist():
        current = ROOT / name
        experiment[name] = current.read_bytes() if current.is_file() else old.read(name)
for rel in (
    "experiments/results/MILESTONE_v28.md",
    "experiments/results/v28_REPRODUCTION_MANIFEST.json",
    "experiments/scripts/package_v28.py",
):
    add_file(experiment, ROOT / rel)
for path in sorted((EXP / "results").glob("agent_channel_cd_equivalence*")):
    if path.is_dir():
        add_tree(experiment, path)
for path in sorted((EXP / "pipeline").glob("*.py")):
    add_file(experiment, path)
add_tree(experiment, EXP / "tests", {".py"})
add_tree(experiment, EXP / "scripts", {".py", ".sh"})
for name in (
    "agent-channel-cd-tests-01.log", "agent-channel-cd-formal-01.log",
    "agent-channel-cd-audit-dev-01.log", "agent-channel-cd-audit-finalize-01.log",
    "full-suite-33.log", "paper-v28-build-01.log", "paper-v28-build-02.log",
    *(f"agent-channel-cd-dev-{i:02d}.log" for i in range(1, 4)),
):
    add_file(experiment, EXP / "campaign" / "logs" / name)
write_zip(EXPERIMENT, experiment)
shutil.copyfile(PAPER / "main.pdf", PDF_COPY)

with zipfile.ZipFile(SOURCE) as zs, zipfile.ZipFile(EXPERIMENT) as ze:
    assert zs.testzip() is None and ze.testzip() is None
    assert len(zs.namelist()) == len(set(zs.namelist()))
    assert len(ze.namelist()) == len(set(ze.namelist()))
    assert sha_bytes(zs.read("paper/main.pdf")) == sha_file(PAPER / "main.pdf")
    assert sha_bytes(zs.read("paper/main.tex")) == sha_file(PAPER / "main.tex")
    assert sha_bytes(zs.read("论文初稿_零配合多Agent写时协调.md")) == sha_file(ROOT / "论文初稿_零配合多Agent写时协调.md")
    validation_name = "experiments/results/agent_channel_cd_equivalence/validation.json"
    audit_name = "experiments/results/agent_channel_cd_equivalence/audit.json"
    assert sha_bytes(ze.read(validation_name)) == "4ff4f5fa92dc562b775d90d3de03c11e97dd8a22bd6f5bba074ce5e5f1676e73"
    assert sha_bytes(ze.read(audit_name)) == "e87915bfd46d78f5882cb7724587c3ea1103a5dad85dbfe66e28b8ca48a1efaa"
    validation = json.loads(ze.read(validation_name))
    assert validation["all_checks"] is True
    assert validation["check_counts"] == {"passed": 102, "total": 102}
    assert len(validation["checks"]) == 102 and all(row["passed"] is True for row in validation["checks"])
    assert validation["totals"]["mechanism_mismatches"] == 0
    assert validation["execution_readiness"]["confirmatory_execution_ready"] is False
    assert all(validation["real_agent_results"][key] is None for key in ("CIR", "Delta", "Pi", "Pi_obs"))
    assert all(value is None for value in validation["real_agent_cost_results"].values())
    independent = json.loads(ze.read(audit_name))
    assert independent["all_checks"] is True and independent["check_counts"] == {"passed": 24, "total": 24}
    assert independent["execution_ready"] is False
    historical = json.loads(ze.read("experiments/results/agent_channel_live/validation.json"))
    assert historical["check_counts"] == {"passed": 40, "total": 40} and historical["all_checks"] is True
    assert sha_bytes(ze.read("experiments/pipeline/agent_channel_live.py")) == "e9c5f60946c96c5cc1140ace9aface8feba8af75bdcd8e3bc0c75b94f0b48e8a"
    assert sha_bytes(ze.read("experiments/pipeline/confirmatory_runner.py")) == "44e75f493093327b6b9f8a1bd0fc6da6101110637a2a31e7f8de26cf07696668"
    assert sha_bytes(ze.read("experiments/campaign/logs/full-suite-33.log")) == "d32aa2a59cc0c6b26d9fe4831330760d41d0c8b565445fcdacadc11a75b86646"
    names_text = "\n".join(ze.namelist())
    for i in range(1, 4):
        assert f"experiments/campaign/logs/agent-channel-cd-dev-{i:02d}.log" in ze.namelist()
    # dev-01 failed before any write and is intentionally empty; its raw log is the evidence.
    assert "experiments/results/agent_channel_cd_equivalence_dev_01/" not in names_text
    for i in (2, 3):
        assert f"experiments/results/agent_channel_cd_equivalence_dev_{i:02d}" in names_text
    manifest = json.loads(ze.read("experiments/results/v28_REPRODUCTION_MANIFEST.json"))
    assert all(manifest["real_agent_metrics"][key] is None for key in (
        "CIR_A", "CIR_B", "CIR_C", "CIR_D", "Delta", "Pi", "Pi_obs", "wall", "tail", "throughput", "tokens"
    ))
    assert manifest["real_agent_metrics"]["execution_ready"] is False
    audit = {
        "schema": "zero-coordination-package-audit-v1",
        "version": "0.28",
        "source_zip": {"path": SOURCE.name, "items": len(zs.namelist()), "uncompressed_bytes": sum(i.file_size for i in zs.infolist()), "crc_ok": True},
        "experiment_zip": {"path": EXPERIMENT.name, "items": len(ze.namelist()), "uncompressed_bytes": sum(i.file_size for i in ze.infolist()), "crc_ok": True},
        "pdf_copy_sha256": sha_file(PDF_COPY),
        "formal_cd_validation_sha256": sha_bytes(ze.read(validation_name)),
        "independent_cd_audit_sha256": sha_bytes(ze.read(audit_name)),
        "historical_live_validation_sha256": sha_bytes(ze.read("experiments/results/agent_channel_live/validation.json")),
        "frozen_runner_sha256": sha_bytes(ze.read("experiments/pipeline/confirmatory_runner.py")),
        "real_agent_metrics_all_null": True,
        "development_failures_preserved": True,
        "assertions": [
            "source and experiment CRC pass", "no duplicate archive members",
            "PDF/TeX/Chinese bytes match current files", "formal matched C/D validation is exactly 102/102",
            "independent disk audit is exactly 24/24", "historical v0.27 live validation remains 40/40",
            "frozen base/live runner identities unchanged",
            "three development logs retained; pre-write dev-01 is empty; dev-02/03 directories retained",
            "real-agent metrics and execution readiness remain null/false"
        ]
    }
AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n")
artifacts = [
    PDF_COPY, PAPER / "main.pdf", PAPER / "main.tex", ROOT / "论文初稿_零配合多Agent写时协调.md",
    PAPER / "README.md", EXP / "README.md", EXP / "results/MILESTONE_v28.md",
    EXP / "results/v28_REPRODUCTION_MANIFEST.json", EXP / "results/agent_channel_cd_equivalence/validation.json",
    EXP / "results/agent_channel_cd_equivalence/audit.json",
    EXP / "campaign/logs/agent-channel-cd-formal-01.log", EXP / "campaign/logs/full-suite-33.log",
    SOURCE, EXPERIMENT, AUDIT,
]
SUMS.write_text("".join(f"{sha_file(path)}  {arc(path)}\n" for path in artifacts))
print(json.dumps({
    "source": str(SOURCE), "source_items": len(source),
    "experiment": str(EXPERIMENT), "experiment_items": len(experiment),
    "audit": str(AUDIT), "sums": str(SUMS), "source_sha256": sha_file(SOURCE),
    "experiment_sha256": sha_file(EXPERIMENT), "pdf_sha256": sha_file(PDF_COPY)
}, ensure_ascii=False, indent=2))
