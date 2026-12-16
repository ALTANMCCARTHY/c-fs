#!/usr/bin/env python3
"""Build and independently audit the v0.27 source and experiment archives."""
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
SOURCE = ROOT / "CMU工作论文_v0.27_源码图件.zip"
EXPERIMENT = ROOT / "零配合写时协调_v0.27_实验包.zip"
BASE = ROOT / "零配合写时协调_v0.26_实验包.zip"
PDF_COPY = ROOT / "CMU工作论文_零配合多Agent写时协调_v0.27.pdf"
AUDIT = ROOT / "v0.27_package_audit.json"
SUMS = ROOT / "v0.27_SHA256SUMS.txt"
FIXED_TIME = (2026, 12, 7, 21, 18, 52)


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


# Paper/source archive.
source: dict[str, bytes] = {}
for rel in (
    "paper/README.md", "paper/main.pdf", "paper/main.tex", "paper/references.bib",
    "paper/WHITE_FIGURE_STYLE.md", "paper/.preview/v27_audit.json",
    "paper/figure_style_archive/white-background-audit.json",
    "paper/figure_style_archive/white-pdf-audit.json",
    "论文初稿_零配合多Agent写时协调.md",
    "experiments/results/MILESTONE_v27.md",
    "experiments/results/v27_REPRODUCTION_MANIFEST.json",
):
    add_file(source, ROOT / rel)
for pattern in ("make*.py",):
    for path in sorted(PAPER.glob(pattern)):
        add_file(source, path)
add_tree(source, PAPER / "figures", {".png", ".svg", ".json"})
write_zip(SOURCE, source)

# Start with the audited v0.26 selective evidence set, replacing files from disk
# where a newer version exists. This does not repackage large external repositories.
experiment: dict[str, bytes] = {}
with zipfile.ZipFile(BASE) as old:
    if old.testzip() is not None:
        raise RuntimeError("v0.26 base archive CRC failure")
    for name in old.namelist():
        current = ROOT / name
        experiment[name] = current.read_bytes() if current.is_file() else old.read(name)

for rel in (
    "experiments/results/MILESTONE_v27.md",
    "experiments/results/v27_REPRODUCTION_MANIFEST.json",
    "experiments/scripts/package_v27.py",
):
    add_file(experiment, ROOT / rel)
for path in sorted((EXP / "results").glob("agent_channel_live*")):
    if path.is_dir():
        add_tree(experiment, path)
for path in sorted((EXP / "pipeline").glob("*.py")):
    add_file(experiment, path)
add_tree(experiment, EXP / "tests", {".py"})
add_tree(experiment, EXP / "scripts", {".py", ".sh"})
for name in (
    "agent-channel-live-tests-01.log", "agent-channel-live-formal-01.log", "full-suite-32.log",
    *(f"agent-channel-live-dev-{i:02d}.log" for i in range(1, 7)),
    *(f"paper-v27-build-{i:02d}.log" for i in range(1, 5)),
):
    add_file(experiment, EXP / "campaign" / "logs" / name)
write_zip(EXPERIMENT, experiment)
shutil.copyfile(PAPER / "main.pdf", PDF_COPY)

# Independent archive audit: CRC, exact formal bytes, code identity and null metrics.
with zipfile.ZipFile(SOURCE) as zs, zipfile.ZipFile(EXPERIMENT) as ze:
    assert zs.testzip() is None and ze.testzip() is None
    assert len(zs.namelist()) == len(set(zs.namelist()))
    assert len(ze.namelist()) == len(set(ze.namelist()))
    assert sha_bytes(zs.read("paper/main.pdf")) == sha_file(PAPER / "main.pdf")
    assert sha_bytes(zs.read("paper/main.tex")) == sha_file(PAPER / "main.tex")
    assert sha_bytes(zs.read("论文初稿_零配合多Agent写时协调.md")) == sha_file(ROOT / "论文初稿_零配合多Agent写时协调.md")
    validation_name = "experiments/results/agent_channel_live/validation.json"
    assert sha_bytes(ze.read(validation_name)) == "7effbaa52c4acc7c7a0fd5d38dccb70c7141dee967a9db74f4626722d3fa2ab8"
    validation = json.loads(ze.read(validation_name))
    assert validation["all_checks"] is True
    assert validation["check_counts"] == {"passed": 40, "total": 40}
    assert len(validation["checks"]) == 40 and all(row["passed"] is True for row in validation["checks"])
    assert validation["execution_readiness"]["confirmatory_execution_ready"] is False
    assert all(validation["real_agent_results"][key] is None for key in ("CIR", "Delta", "Pi", "Pi_obs"))
    assert sha_bytes(ze.read("experiments/pipeline/agent_channel_live.py")) == "e9c5f60946c96c5cc1140ace9aface8feba8af75bdcd8e3bc0c75b94f0b48e8a"
    assert sha_bytes(ze.read("experiments/pipeline/confirmatory_runner.py")) == "44e75f493093327b6b9f8a1bd0fc6da6101110637a2a31e7f8de26cf07696668"
    assert sha_bytes(ze.read("experiments/campaign/logs/full-suite-32.log")) == "09005d2b8920f42f1749dea109ebc93e7eff42d4eca341ecd74335f47eeef3af"
    for i in range(1, 7):
        assert f"experiments/campaign/logs/agent-channel-live-dev-{i:02d}.log" in ze.namelist()
        assert f"experiments/results/agent_channel_live_dev_{i:02d}" in "\n".join(ze.namelist())
    manifest = json.loads(ze.read("experiments/results/v27_REPRODUCTION_MANIFEST.json"))
    assert all(manifest["real_agent_metrics"][key] is None for key in (
        "CIR_A", "CIR_B", "CIR_C", "CIR_D", "Delta", "Pi", "Pi_obs", "wall", "tail", "throughput", "tokens"
    ))
    assert manifest["real_agent_metrics"]["execution_ready"] is False
    audit = {
        "schema": "zero-coordination-package-audit-v1",
        "version": "0.27",
        "source_zip": {"path": SOURCE.name, "items": len(zs.namelist()), "uncompressed_bytes": sum(i.file_size for i in zs.infolist()), "crc_ok": True},
        "experiment_zip": {"path": EXPERIMENT.name, "items": len(ze.namelist()), "uncompressed_bytes": sum(i.file_size for i in ze.infolist()), "crc_ok": True},
        "pdf_copy_sha256": sha_file(PDF_COPY),
        "formal_live_validation_sha256": sha_bytes(ze.read(validation_name)),
        "frozen_runner_sha256": sha_bytes(ze.read("experiments/pipeline/confirmatory_runner.py")),
        "real_agent_metrics_all_null": True,
        "development_failures_preserved": True,
        "assertions": [
            "source and experiment CRC pass", "no duplicate archive members", "PDF/TeX/Chinese bytes match current files",
            "formal live validation is exactly 40/40", "frozen runner identity unchanged", "all six development failure logs retained",
            "real-agent metrics and execution readiness remain null/false"
        ]
    }
AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n")

artifacts = [
    PDF_COPY, PAPER / "main.pdf", PAPER / "main.tex", ROOT / "论文初稿_零配合多Agent写时协调.md",
    PAPER / "README.md", EXP / "README.md", EXP / "results/MILESTONE_v27.md",
    EXP / "results/v27_REPRODUCTION_MANIFEST.json", EXP / "results/agent_channel_live/validation.json",
    EXP / "campaign/logs/full-suite-32.log", SOURCE, EXPERIMENT, AUDIT,
]
SUMS.write_text("".join(f"{sha_file(path)}  {arc(path)}\n" for path in artifacts))
print(json.dumps({"source": str(SOURCE), "source_items": len(source), "experiment": str(EXPERIMENT), "experiment_items": len(experiment), "audit": str(AUDIT), "sums": str(SUMS), "source_sha256": sha_file(SOURCE), "experiment_sha256": sha_file(EXPERIMENT), "pdf_sha256": sha_file(PDF_COPY)}, ensure_ascii=False, indent=2))
