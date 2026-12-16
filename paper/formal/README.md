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

The checked-in PDF was built with the `acmart` fallback (Computer Modern) fonts: the recorded
build environment did not provide the optional `libertine`, `zi4`, and `newtxmath` packages.
A TeX installation that includes those packages will select Libertine instead, which may
change pagination; the source compiles in either configuration, and the page-count checks
in `validate_pdf.py` match the fallback layout.

## Publication metadata

The Artifact, Source, and contact links are finalized in the paper and repository (`https://github.com/Ohalajonse/c-fs` and its `v0.66` release); this release uses no arXiv identifier. The contact email is `15001328501@163.com`. The paper deliberately reports no real-LLM-agent CIR, Delta, Pi, Pi_obs, throughput, latency, or token outcomes. Mechanism, algorithm-level, and local-process adapter evidence remain separately labelled.

The original 97-page working paper is not overwritten by this project.
