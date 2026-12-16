# C-fs Formal Paper

**Author:** Jiawei Zhao, Independent Researcher  
**Title:** C-fs: Zero-Cooperation Write-Time Enforcement for Multi-Agent Software Engineering

## Deliverable

- `main.pdf`: final 18-page paper (15-page main text, 1-page references, 2-page appendix).
- `main.tex`: ACM `sigplan`, 10pt, two-column, `nonacm` source.
- `VALIDATION.json`: final structural, language, metadata, and SHA-256 checks.
- `make_figures.py`: deterministic figure-generation script using frozen result summaries.
- `figures/figure_data.csv`: plotted values and source directories.
- `figures/figure_provenance.json`: transformations, software versions, and raw-result roots.

## Rebuild

Requirements: Python 3 with Matplotlib and PyMuPDF, plus a TeX installation with `pdflatex` and `bibtex`.

```bash
./build.sh
```

The script rebuilds the figures, compiles the manuscript and bibliography, writes PDF metadata, and reruns validation. The supplied `acmart.cls` and `ACM-Reference-Format.bst` make the template self-contained.

## Publication placeholders

The contact email is set to `15001328501@163.com`. Replace the Artifact/GitHub URLs and arXiv identifier before public distribution. The paper deliberately reports no real-LLM-agent CIR, Delta, Pi, Pi_obs, throughput, latency, or token outcomes. Mechanism, algorithm-level, and local-process adapter evidence remain separately labelled.

The original 97-page working paper is not overwritten by this project.
