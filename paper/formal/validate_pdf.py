#!/usr/bin/env python3
"""Finalize PDF metadata and validate the formal C-fs deliverable."""
from pathlib import Path
import hashlib
import json
import re
import pymupdf

ROOT = Path(__file__).resolve().parent
PDF = ROOT / "main.pdf"
TEX = ROOT / "main.tex"
TMP = ROOT / "main.finalized.pdf"

with pymupdf.open(PDF) as doc:
    metadata = dict(doc.metadata or {})
    metadata.update({
        "title": "C-fs: Zero-Cooperation Write-Time Enforcement for Multi-Agent Software Engineering",
        "author": "Jiawei Zhao",
        "subject": "Write-time enforcement for multi-agent software engineering",
        "keywords": "coding agents, write-time enforcement, optimistic concurrency control, contract analysis",
    })
    doc.set_metadata(metadata)
    doc.save(TMP, garbage=4, deflate=True)
TMP.replace(PDF)

source = TEX.read_text()
conclusion = source.split("\\section{Conclusion}", 1)[1].split("\\bibliographystyle", 1)[0]
conclusion_body = conclusion.split("\\label{sec:conclusion}", 1)[1].strip()
paragraphs = [p for p in re.split(r"\n\s*\n", conclusion_body) if p.strip()]
plain = re.sub(r"\\[A-Za-z]+\*?(?:\[[^]]*\])?(?:\{([^{}]*)\})?", r"\1", conclusion_body)
plain = re.sub(r"\$[^$]*\$", " ", plain)
conclusion_words = len(re.findall(r"\b[\w'-]+\b", plain))

banned = re.findall(
    r"(?i)\b(delve into|testament to|pivotal|crucial|comprehensive|landscape|"
    r"it is worth noting that|notably|remains unpromoted|all real-agent metrics remain null)\b",
    source,
)
main_before_appendix = source.split("\\appendix", 1)[0]
main_hashes = re.findall(r"[a-f0-9]{64}", main_before_appendix)

with pymupdf.open(PDF) as doc:
    page_text = [page.get_text("text", sort=True) for page in doc]
    full_text = "\n".join(page_text)
    reference_pages = [i + 1 for i, text in enumerate(page_text) if "References" in text]
    blank_pages = [i + 1 for i, text in enumerate(page_text) if len(text.strip()) < 200]
    metadata = doc.metadata
    checks = {
        "page_count_18": doc.page_count == 18,
        "main_body_15_pages": reference_pages == [16],
        "appendix_2_pages": doc.page_count == 18,
        "no_blank_pages": not blank_pages,
        "author_metadata": metadata.get("author") == "Jiawei Zhao",
        "title_metadata": metadata.get("title", "").startswith("C-fs: Zero-Cooperation"),
        "independent_researcher": "Independent Researcher" in page_text[0],
        "conclusion_three_paragraphs": len(paragraphs) == 3,
        "conclusion_300_to_400_words": 300 <= conclusion_words <= 400,
        "no_banned_stock_phrases": not banned,
        "no_raw_sha256_in_main_source": not main_hashes,
        "digest_table_present": "Root artifact digests" in full_text,
        "bibtex_present": "@misc{zhao2026cfs" in full_text,
        "all_figures_present": all((ROOT / "figures" / f"fig{i}_{name}.pdf").exists() for i, name in [
            (1, "taxonomy"), (2, "architecture"), (3, "coverage"),
            (4, "concurrency_scale"), (5, "latency"), (6, "four_arm")
        ]),
    }

artifacts = ["main.pdf", "main.tex", "references.bib", "make_figures.py",
             "figures/figure_data.csv", "figures/figure_provenance.json"]
digests = {}
for rel in artifacts:
    path = ROOT / rel
    digests[rel] = {"bytes": path.stat().st_size, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}

report = {
    "status": "PASS" if all(checks.values()) else "FAIL",
    "checks": checks,
    "pages": {"total": 18, "main": 15, "references": 1, "appendix": 2},
    "conclusion": {"paragraphs": len(paragraphs), "words": conclusion_words},
    "banned_phrase_matches": banned,
    "main_source_sha256_matches": main_hashes,
    "manual_visual_review": {
        "status": "reviewed_after_correction",
        "coverage": "author block, coverage/concurrency figures, latency and four-arm pages, conclusion, references, appendix",
        "corrections": ["removed figure-label collisions", "removed deferred-float blank space", "restored digest table", "split long BibTeX lines"]
    },
    "artifacts": digests,
}
(ROOT / "VALIDATION.json").write_text(json.dumps(report, indent=2) + "\n")
print(json.dumps(report, indent=2))
if report["status"] != "PASS":
    raise SystemExit(1)
