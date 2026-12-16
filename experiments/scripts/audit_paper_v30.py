#!/usr/bin/env python3
"""Audit v0.30 PDF text, build log, adversarial evidence and targeted renders."""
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
    pdf_path = ROOT / 'paper/main.pdf'
    doc = pymupdf.open(pdf_path)
    texts = [re.sub(r'\s+', ' ', page.get_text('text', sort=True)) for page in doc]

    def pages_with(needle: str) -> list[int]:
        return [index + 1 for index, text in enumerate(texts) if needle in text]

    figures = sorted({int(number) for text in texts for number in re.findall(r'Figure\s+(\d+):', text)})
    log = (ROOT / 'experiments/campaign/logs/paper-v30-build-05.log').read_text(errors='replace')
    problems = re.findall(r'(?:LaTeX Warning|Package \w+ Warning|Overfull|Underfull|undefined|Error)', log)
    formal = json.loads((ROOT / 'experiments/results/agent_channel_cd_adversarial/validation.json').read_text())
    independent = json.loads((ROOT / 'experiments/results/agent_channel_cd_adversarial/audit.json').read_text())
    suite = (ROOT / 'experiments/campaign/logs/full-suite-35.log').read_text(errors='replace')
    chinese = (ROOT / '论文初稿_零配合多Agent写时协调.md').read_text()
    adversarial_pages = pages_with('Adversarial matched C/D equivalence.')
    real_agent_pages = pages_with('Pre-registered result shell')
    conclusion_pages = pages_with('8 Conclusion')
    provenance_pages = pages_with('Data and source provenance.')
    checks = {
        'pages_44': len(doc) == 44,
        'body_figures_18': len(figures) == 18,
        'bibitems_22': (ROOT / 'paper/main.bbl').read_text().count('\\bibitem') == 22,
        'version_030_on_first_page': 'Version 0.30' in texts[0],
        'abstract_has_adversarial_result': '288' in texts[0] and 'adversarial blocks' in texts[0],
        'abstract_complete_on_first_page': 'credentialed concurrent execution' in texts[0] and '1 Introduction' not in texts[0],
        'adversarial_section_present': bool(adversarial_pages),
        'adversarial_counts_present': all(pages_with(needle) for needle in (
            '126/126 checks', '36/36 checks', '288 source events', '48 posthoc reads')),
        'real_agent_empty_table_present': bool(real_agent_pages),
        'real_agent_cells_blocked': any(
            'Throughput and tokens A/B/C/D — — blocked' in texts[page - 1]
            for page in real_agent_pages),
        'build_log_clean': not problems,
        'formal_126': formal['all_checks'] and formal['check_counts'] == {'passed': 126, 'total': 126},
        'independent_36': independent['all_checks'] and independent['check_counts'] == {'passed': 36, 'total': 36},
        'suite_173': 'Ran 173 tests in 110.421s' in suite and '\nOK\n' in suite,
        'real_agent_metrics_null': all(value is None for value in formal['real_agent_results'].values()) and
                                   all(value is None for value in formal['real_agent_cost_results'].values()),
        'execution_not_ready': formal['execution_readiness']['confirmatory_execution_ready'] is False,
        'chinese_v030': '版本：v0.30' in chinese and '126/126' in chinese and '36/36' in chinese,
    }
    targets = {1, *(adversarial_pages[:1]), *(real_agent_pages[:1]),
               *(conclusion_pages[:1]), *(provenance_pages[:1])}
    rendered = []
    for number in sorted(targets):
        path = ROOT / f'paper/.preview/v30_final_p{number:02d}.png'
        doc[number - 1].get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False).save(path)
        rendered.append({'page': number, 'path': path.relative_to(ROOT).as_posix(), 'sha256': sha(path)})
    hash_paths = [
        'paper/main.pdf', 'paper/main.tex', 'paper/references.bib',
        '论文初稿_零配合多Agent写时协调.md',
        'experiments/results/agent_channel_cd_adversarial/validation.json',
        'experiments/results/agent_channel_cd_adversarial/audit.json',
        'experiments/results/agent_channel_cd_adversarial/mechanism-normalized.jsonl',
        'experiments/pipeline/agent_channel_cd_adversarial.py',
        'experiments/pipeline/agent_channel_cd_adversarial_audit.py',
        'experiments/tests/fixtures/matched_cd_adversarial_adapter.py',
        'experiments/tests/test_agent_channel_cd_adversarial.py',
        'experiments/campaign/logs/adversarial-cd-formal-02.log',
        'experiments/campaign/logs/adversarial-cd-audit-01.log',
        'experiments/campaign/logs/full-suite-35.log',
        'experiments/campaign/logs/paper-v30-build-05.log',
    ]
    audit = {
        'schema': 'v30-pdf-audit-v1', 'version': 'v0.30',
        'status': 'passed' if all(checks.values()) else 'failed',
        'checks': checks, 'build_log_problems': problems, 'pages': len(doc),
        'figure_numbers': figures,
        'locations': {
            'adversarial_cd': adversarial_pages, 'real_agent_empty': real_agent_pages,
            'conclusion': conclusion_pages, 'provenance': provenance_pages,
        },
        'hashes': {path: sha(ROOT / path) for path in hash_paths}, 'rendered': rendered,
        'visual_review_scope': 'Targeted pages rendered for separate visual review; renderer output alone is not a visual-pass claim.',
        'build_attempt_note': 'build-01 only recorded missing latexmk and did not modify the PDF; build-02 used pdflatex/bibtex; build-03 was clean before abstract compression; build-04/05 rebuilt the compact abstract and build-05 is clean.',
    }
    out = ROOT / 'paper/.preview/v30_audit.json'
    out.write_text(json.dumps(audit, ensure_ascii=False, indent=2, sort_keys=True) + '\n')
    print(json.dumps(audit, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if audit['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
