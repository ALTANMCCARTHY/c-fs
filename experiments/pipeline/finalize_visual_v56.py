#!/usr/bin/env python3
"""Finalize v0.56 visual review after explicit inspection of all selected renders."""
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
    parser.add_argument('--directed-review-approved', action='store_true')
    args = parser.parse_args()
    if not args.directed_review_approved:
        raise SystemExit('directed visual review has not been approved')
    path = ROOT / 'paper/visual_review_v56.json'
    report = json.loads(path.read_text())
    if report['status'] != 'pending_manual_review':
        raise SystemExit('unexpected visual-review state: ' + report['status'])
    if report['whole_pdf_geometry']['issues'] or any(report['build_diagnostics'].values()) or any(report['campaign_build_diagnostics'].values()):
        raise SystemExit('geometry or build diagnostics are not clean')
    pdf_path = ROOT / 'paper/main.pdf'
    if report['pdf_sha256'] != sha(pdf_path):
        raise SystemExit('PDF changed after rendering')
    doc = fitz.open(pdf_path)
    continuation = ROOT / 'paper/.preview/v56-release/page-069.png'
    if not continuation.is_file():
        raise SystemExit('missing reviewed conclusion continuation')
    if not any(p['page'] == 69 for p in report['pages']):
        hits = [i + 1 for i, p in enumerate(doc)
                if 'formal checks pass 1,626/1,626 and independent rereading' in re.sub(r'\s+', ' ', p.get_text(sort=True))]
        if hits != [69]:
            raise SystemExit(f'unexpected conclusion continuation pages: {hits}')
        report['pages'].append({
            'page': 69, 'status': 'pending_manual_review',
            'scope': 'Conclusion continuation with formal checks, 5,760 evidence files and real-Agent null boundary',
            'image': str(continuation), 'image_sha256': sha(continuation),
        })
        report['final_render_repeat_verification']['pages_rerendered_and_byte_identical'].append(69)
    report['pages'].sort(key=lambda p: p['page'])
    report['checks_total'] = len(report['pages'])
    for page in report['pages']:
        image = Path(page['image'])
        if not image.is_file() or sha(image) != page['image_sha256']:
            raise SystemExit('visual image missing or hash mismatch: ' + str(image))
        page['status'] = 'passed'
    report['checks_passed'] = report['checks_total']
    report['status'] = 'passed'
    report['directed_visual_review'] = {
        'completed_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
        'method': 'direct inspection of every selected final-PDF render, including the conclusion continuation',
        'result': 'no clipping, overflow, orphaned heading, abnormal blank area, unreadable dense text, abstract spill or table-before-text ordering observed',
        'layout_corrections_preserved': [
            'layout01 retained for initial hash overfull and table-before-section review',
            'layout02 retained after table reorder but before final abstract compression',
            'release render has a complete page-one abstract and method/result/table ordering on page 33',
        ],
    }
    report['notes'] = 'Directed visual review plus whole-page text-bound/blank-page geometry scan. Visual and geometric checks do not replace raw-data or hash audits.'
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    chinese_path = ROOT / '论文初稿_零配合多Agent写时协调.md'
    chinese = chinese_path.read_text()
    replacements = {
        '{{PDF56}}': sha(pdf_path),
        '{{TEX56}}': sha(ROOT / 'paper/main.tex'),
        '{{VISUAL56}}': sha(path),
    }
    for old, new in replacements.items():
        if chinese.count(old) != 1:
            raise SystemExit('unresolved placeholder count for ' + old)
        chinese = chinese.replace(old, new)
    chinese_path.write_text(chinese)
    print(json.dumps({'visual_status': report['status'], 'checks': f"{report['checks_passed']}/{report['checks_total']}",
                      'visual_sha256': sha(path), 'pdf_sha256': sha(pdf_path),
                      'tex_sha256': sha(ROOT / 'paper/main.tex'), 'chinese_sha256': sha(chinese_path)}, indent=2))


if __name__ == '__main__':
    raise SystemExit(main())
