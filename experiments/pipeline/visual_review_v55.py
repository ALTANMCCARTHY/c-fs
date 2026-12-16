#!/usr/bin/env python3
"""Render changed v0.55 regions and audit whole-PDF geometry; manual review remains pending."""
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
    preview = ROOT / 'paper/.preview/v55'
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
    selected = {
        1: 'Version 0.55 and complete one-page abstract; no clipping or spill',
        locate('new-method', 'The external fixture alias is next incorporated'): 'Single-archive source+fixture method and fresh archive-extracted results',
        locate('validity', 'The v0.55 archive closes the declared data dependencies'): 'Threats-to-validity boundary for mountpoint/toolchain and source-only portability',
        locate('conclusion', 'A single 132,267-member archive then carries'): 'Conclusion with single-archive closure and unchanged evidence tier',
        locate('provenance', 'ACK5 self-contained source+fixture archive.'): 'Self-contained archive hashes and package-reread provenance',
        len(doc) - 1: 'References penultimate page; unchanged verified bibliography layout',
        len(doc): 'References final page; complete ending without truncation',
    }
    geometry = []
    for number, page in enumerate(doc, 1):
        rect = page.rect
        outside = []
        for block in page.get_text('blocks', sort=True):
            x0, y0, x1, y1 = block[:4]
            if x0 < -1 or y0 < -1 or x1 > rect.width + 1 or y1 > rect.height + 1:
                outside.append([x0, y0, x1, y1])
        if not page.get_text('text').strip():
            geometry.append({'page': number, 'blank_text_page': True})
        for box in outside:
            geometry.append({'page': number, 'out_of_bounds': box})
    pages = []
    repeated = []
    for number, scope in sorted(selected.items()):
        page = doc[number - 1]
        pixmap = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False)
        data = pixmap.tobytes('png')
        path = preview / f'page-{number:03d}.png'
        path.write_bytes(data)
        repeat = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False).tobytes('png')
        if repeat != data:
            raise RuntimeError(f'non-deterministic rendering on page {number}')
        repeated.append(number)
        pages.append({'page': number, 'status': 'pending_manual_review', 'scope': scope,
                      'image': str(path), 'image_sha256': sha(path)})
    build = (ROOT / 'paper/main.log').read_text()
    diagnostics = {key: len(re.findall(pattern, build)) for key, pattern in {
        'warning': r'Warning', 'overfull': r'Overfull', 'underfull': r'Underfull',
        'undefined': r'[Uu]ndefined', 'error': r'(?:^|\n)!|Fatal error'}.items()}
    report = {
        'schema': 'cmu-ack5-v55-directed-visual-review-v1',
        'generated_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
        'version': '0.55', 'pdf': 'paper/main.pdf', 'pdf_sha256': sha(pdf_path),
        'pdf_pages': len(doc), 'preview_dir': 'paper/.preview/v55', 'render_scale': 1.5,
        'pages': pages, 'checks_passed': 0, 'checks_total': len(pages),
        'status': 'pending_manual_review' if not geometry and not any(diagnostics.values()) else 'geometry_or_build_failed',
        'whole_pdf_geometry': {'pages_scanned': len(doc), 'issues': geometry,
                               'text_outside_page': sum('out_of_bounds' in x for x in geometry),
                               'blank_pages': sum('blank_text_page' in x for x in geometry)},
        'build_log': 'paper/main.log', 'campaign_build_log': args.campaign_build_log,
        'build_diagnostics': diagnostics,
        'final_render_repeat_verification': {'pages_rerendered_and_byte_identical': repeated,
                                             'interpretation': 'Repeated rendering of the same final PDF, not a comparison between builds.'},
        'ack5_promoted': False, 'real_agent_results': None,
        'notes': 'Machine geometry and deterministic rendering are complete. Every selected page still requires direct visual review before status can become passed.',
    }
    out = ROOT / 'paper/visual_review_v55.json'
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'status': report['status'], 'pdf_pages': len(doc), 'selected_pages': sorted(selected),
                      'geometry': report['whole_pdf_geometry'], 'build_diagnostics': diagnostics,
                      'report_sha256': sha(out)}, ensure_ascii=False, indent=2))
    return 0 if report['status'] == 'pending_manual_review' else 2


if __name__ == '__main__':
    raise SystemExit(main())
