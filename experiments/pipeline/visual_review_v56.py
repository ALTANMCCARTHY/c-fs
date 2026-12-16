#!/usr/bin/env python3
"""Render changed v0.56 regions and scan whole-PDF geometry before directed review."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import fitz

ROOT = Path('/home/user/Doubao/chats/38458499645828354')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--campaign-build-log', required=True)
    args = parser.parse_args()
    pdf_path = ROOT / 'paper/main.pdf'
    preview = ROOT / 'paper/.preview/v56-release'
    if preview.exists():
        raise SystemExit('preview directory already exists; refusing to mix builds')
    preview.mkdir(parents=True)
    doc = fitz.open(pdf_path)
    texts = [re.sub(r'\s+', ' ', p.get_text('text', sort=True)) for p in doc]

    def locate(label, needle):
        hits = [i + 1 for i, text in enumerate(texts) if needle in text]
        if len(hits) != 1:
            raise RuntimeError(f'{label}: expected one page for {needle!r}, got {hits}')
        return hits[0]

    method_page = locate('new-method', 'The preceding archive result says nothing')
    table_page = locate('new-table', 'Paired ACK4/ACK5 robustness. Writes are per arm')
    if method_page != table_page:
        raise RuntimeError(f'method/table page mismatch: {method_page} != {table_page}')
    selected = {
        1: 'Version 0.56 and complete one-page abstract; no clipping or spill',
        method_page: 'Paired ACK4/ACK5 method, result paragraph and correctly ordered table on one page',
        locate('validity', 'The v0.56 paired matrix covers only'): 'Threats-to-validity boundary for finite paths and deterministic counts',
        locate('conclusion', 'A further paired matrix executes'): 'Conclusion with 704 writes, 4,288/4,288 audit and unchanged evidence tier',
        locate('provenance', 'ACK5 paired non-open robustness.'): 'Paired-matrix raw, audit, runner and development-failure provenance',
        len(doc) - 1: 'References penultimate page; unchanged verified bibliography layout',
        len(doc): 'References final page; complete ending without truncation',
    }
    geometry = []
    for number, page in enumerate(doc, 1):
        rect = page.rect
        for block in page.get_text('blocks', sort=True):
            x0, y0, x1, y1 = block[:4]
            if x0 < -1 or y0 < -1 or x1 > rect.width + 1 or y1 > rect.height + 1:
                geometry.append({'page': number, 'out_of_bounds': [x0, y0, x1, y1]})
        if not page.get_text('text').strip():
            geometry.append({'page': number, 'blank_text_page': True})
    pages, repeated = [], []
    for number, scope in sorted(selected.items()):
        page = doc[number - 1]
        data = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False).tobytes('png')
        path = preview / f'page-{number:03d}.png'
        path.write_bytes(data)
        repeat = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False).tobytes('png')
        if repeat != data:
            raise RuntimeError(f'non-deterministic rendering on page {number}')
        repeated.append(number)
        pages.append({'page': number, 'status': 'pending_manual_review', 'scope': scope,
                      'image': str(path), 'image_sha256': sha(path)})
    build = (ROOT / 'paper/main.log').read_text()
    campaign_build = Path(args.campaign_build_log).read_text()
    patterns = {
        'warning': r'Warning', 'overfull': r'Overfull', 'underfull': r'Underfull',
        'undefined': r'[Uu]ndefined', 'error': r'(?:^|\n)!|Fatal error'}
    diagnostics = {key: len(re.findall(pattern, build)) for key, pattern in patterns.items()}
    campaign_diagnostics = {key: len(re.findall(pattern, campaign_build)) for key, pattern in patterns.items()}
    report = {
        'schema': 'cmu-ack5-v56-directed-visual-review-v1',
        'generated_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
        'version': '0.56', 'pdf': 'paper/main.pdf', 'pdf_sha256': sha(pdf_path),
        'pdf_pages': len(doc), 'preview_dir': 'paper/.preview/v56-release', 'render_scale': 1.5,
        'pages': pages, 'checks_passed': 0, 'checks_total': len(pages),
        'status': 'pending_manual_review' if not geometry and not any(diagnostics.values()) and not any(campaign_diagnostics.values()) else 'geometry_or_build_failed',
        'whole_pdf_geometry': {'pages_scanned': len(doc), 'issues': geometry,
                               'text_outside_page': sum('out_of_bounds' in x for x in geometry),
                               'blank_pages': sum('blank_text_page' in x for x in geometry)},
        'build_log': 'paper/main.log', 'campaign_build_log': args.campaign_build_log,
        'build_diagnostics': diagnostics, 'campaign_build_diagnostics': campaign_diagnostics,
        'final_render_repeat_verification': {'pages_rerendered_and_byte_identical': repeated,
                                             'interpretation': 'Repeated rendering of the same final PDF, not a comparison between builds.'},
        'ack5_promoted': False, 'real_agent_results': None,
        'notes': 'Machine geometry and deterministic rendering are complete. Every selected page still requires direct visual review before status can become passed.',
    }
    out = ROOT / 'paper/visual_review_v56.json'
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'status': report['status'], 'pdf_pages': len(doc), 'selected_pages': sorted(selected),
                      'geometry': report['whole_pdf_geometry'], 'build_diagnostics': diagnostics,
                      'campaign_build_diagnostics': campaign_diagnostics,
                      'report_sha256': sha(out)}, ensure_ascii=False, indent=2))
    return 0 if report['status'] == 'pending_manual_review' else 2


if __name__ == '__main__':
    raise SystemExit(main())
