#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
python make_figures.py
pdflatex -interaction=nonstopmode -halt-on-error main.tex > build01.log
bibtex main > bibtex.log
pdflatex -interaction=nonstopmode -halt-on-error main.tex > build02.log
pdflatex -interaction=nonstopmode -halt-on-error main.tex > build03.log
python validate_pdf.py
