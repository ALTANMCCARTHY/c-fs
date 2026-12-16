#!/usr/bin/env python3
"""Audit the v0.29 PDF text, build log and targeted page renders."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parents[2]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    pdf_path = ROOT / "paper/main.pdf"
    doc = pymupdf.open(pdf_path)
    raw_texts = [p.get_text("text", sort=True) for p in doc]
    texts = [re.sub(r"\s+", " ", t) for t in raw_texts]

    def pages_with(needle: str) -> list[int]:
        return [i + 1 for i, text in enumerate(texts) if needle in text]

    figures = sorted({int(n) for text in texts for n in re.findall(r"Figure\s+(\d+):", text)})
    log = (ROOT / "experiments/campaign/logs/paper-v29-build-03.log").read_text(errors="replace")
    problems = re.findall(
        r"(?:LaTeX Warning|Package \w+ Warning|Overfull|Underfull|undefined|Error)", log
    )
    registry = json.loads((ROOT / "experiments/provenance/SOURCE_REGISTRY.json").read_text())
    real_agent = registry["real_agent_results"]
    checks = {
        "pages_43": len(doc) == 43,
        "body_figures_18": len(figures) == 18,
        "bibitems_22": (ROOT / "paper/main.bbl").read_text().count("\\bibitem") == 22,
        "abstract_has_provenance": "5,955 archived files" in texts[0],
        "provenance_section_present": bool(pages_with("Data and source provenance.")),
        "real_agent_empty_table_present": bool(pages_with("Pre-registered result shell")),
        "real_agent_cells_blocked": "Throughput and tokens A/B/C/D — — blocked" in texts[37],
        "build_log_clean": not problems,
        "real_agent_metrics_null": all(
            real_agent[k] is None
            for k in ("CIR", "Delta", "Pi", "Pi_obs", "wall", "tail", "throughput", "tokens")
        ),
    }
    rendered = []
    for number in (1, 38, 41, 42):
        path = ROOT / f"paper/.preview/v29_final_p{number:02d}.png"
        doc[number - 1].get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False).save(path)
        rendered.append(
            {"page": number, "path": path.relative_to(ROOT).as_posix(), "sha256": sha(path)}
        )
    hash_paths = [
        "paper/main.pdf",
        "paper/main.tex",
        "paper/references.bib",
        "论文初稿_零配合多Agent写时协调.md",
        "experiments/provenance/SOURCE_REGISTRY.json",
        "experiments/provenance/ARTIFACT_MANIFEST.jsonl",
        "experiments/provenance/PROVENANCE_AUDIT.json",
        "experiments/provenance/PROVENANCE.md",
        "experiments/campaign/logs/full-suite-34.log",
    ]
    audit = {
        "schema": "v29-pdf-audit-v2",
        "version": "v0.29",
        "status": "passed" if all(checks.values()) else "failed",
        "checks": checks,
        "build_log_problems": problems,
        "pages": len(doc),
        "figure_numbers": figures,
        "locations": {
            "provenance": pages_with("Data and source provenance."),
            "real_agent_empty": pages_with("Pre-registered result shell"),
            "conclusion": pages_with("8 Conclusion"),
        },
        "hashes": {path: sha(ROOT / path) for path in hash_paths},
        "rendered": rendered,
        "visual_review_scope": "Pages 1, 38, 41 and 42 rendered for targeted human review; renderer output alone is not a visual-pass claim.",
        "prior_audit_failure": "v1 used raw newline-sensitive strings for the abstract and a stale table heading; v2 normalizes whitespace and uses the actual Table 8 caption.",
    }
    out = ROOT / "paper/.preview/v29_audit.json"
    out.write_text(json.dumps(audit, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    print(json.dumps(audit, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if audit["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
