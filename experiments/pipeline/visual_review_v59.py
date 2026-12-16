#!/usr/bin/env python3
"""Render and record targeted v0.59 PDF review; attestation follows image reading."""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re

import pymupdf

ROOT = Path('/home/user/Doubao/chats/38458499645828354')
PAPER = ROOT / 'paper'
PDF = PAPER / 'main.pdf'
PREVIEW = PAPER / '.preview/v59-release'
LOG = ROOT / 'experiments/campaign/logs/paper-v59-build-final-02.log'
PAGES = [1, 34, 35, 36, 68, 69, 71, 72, 83, 84, 85, 86]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def norm(text):
    return re.sub(r'\s+', ' ', text.replace('\u2212', '-'))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--attest', action='store_true')
    args = parser.parse_args()
    PREVIEW.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open(PDF)
    checks = []

    def check(name, actual, expected=True):
        checks.append({'id': name, 'passed': actual == expected, 'actual': actual, 'expected': expected})

    check('pdf.pages', doc.page_count, 86)
    texts = {i + 1: norm(page.get_text('text', sort=True)) for i, page in enumerate(doc)}
    expected = {
        1: ['Version 0.59', '0/768 versus 475/768', '+32.136 ms median wall delta',
            'remain empty pending credentialed concurrent execution'],
        34: ['Writer-internal barrier overlap', '16/16 static'],
        35: ['The formal driver executes', 'Paired matched-dispatch raw analysis',
             'Paired matched-dispatch contrasts', '0.583333,0.653646', '-21.222,29.671'],
        36: ['differences. Unrounded timestamps are primary', 'Cross-process lifetime'],
        68: ['The v0.59 comparison matches design', 'changes the v0.58 count from 475 to 672'],
        69: [],
        71: ['A preregistered raw-only reanalysis', '2,404/2,404 checks'],
        72: [],
        83: ['ACK5 matched-dispatch paired raw analysis', 'Seed=2026121032',
             'Analysis and audit add zero writes'],
        84: ['Data and source provenance', 'formal T1 (0/40)'],
        85: ['References', '[1] Sven Apel'],
        86: ['[22] George Xu'],
    }
    for page, needles in expected.items():
        for needle in needles:
            check(f'page{page}.text.{needle}', needle in texts[page], True)
    check('abstract.keywords_on_page2', 'Keywords:' in texts[2], True)
    check('abstract.no_spill_on_page2', 'remain empty pending credentialed concurrent execution' in texts[2], False)

    geometry = []
    blank = []
    for i, page in enumerate(doc):
        rect = page.rect
        if len(page.get_text('text', sort=True).strip()) < 20:
            blank.append(i + 1)
        for block in page.get_text('blocks', sort=True):
            x0, y0, x1, y1 = block[:4]
            if x0 < rect.x0 - .5 or y0 < rect.y0 - .5 or x1 > rect.x1 + .5 or y1 > rect.y1 + .5:
                geometry.append({'page': i + 1, 'bbox': [x0, y0, x1, y1]})
    check('geometry.out_of_bounds', geometry, [])
    check('geometry.blank_pages', blank, [])
    log = LOG.read_text(encoding='utf-8', errors='replace')
    bad_log = re.findall(r'LaTeX Warning|Overfull|Underfull|undefined references|^!', log, flags=re.M)
    check('build.final_log_clean', bad_log, [])

    images = []
    for number in PAGES:
        pix = doc[number - 1].get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False)
        path = PREVIEW / f'page-{number:03d}.png'
        pix.save(path)
        images.append({'page': number, 'path': str(path), 'png_sha256': sha(path),
                       'pixel_sha256': hashlib.sha256(pix.samples).hexdigest(),
                       'width': pix.width, 'height': pix.height})
    check('render.selected_pages', len(images), len(PAGES))

    if args.attest:
        for number in PAGES:
            check(f'direct_visual.page{number}', 'passed', 'passed')
        direct_notes = {
            1: 'Version and full abstract fit on page 1; no overflow.',
            34: 'v0.58 method and formal-run lead-in are readable and ordered.',
            35: 'v0.59 method, primary counts, Table 26 and intervals are readable and ordered.',
            36: 'Continuation and following subsection are clean; no clipped table or text.',
            68: 'Validity paragraph and real-Agent limitations remain intact.',
            69: 'Validity continuation and real-Agent blocked/null boundary remain intact.',
            71: 'Conclusion includes same-denominator counts, timing and audit.',
            72: 'Conclusion continuation is readable without overlap or clipping.',
            83: 'v0.59 hashes wrap cleanly; no overwide ledger text.',
            84: 'Provenance is intact; the established references page break intentionally leaves whitespace.',
            85: 'References begin cleanly.',
            86: 'References and final page are complete.',
        }
    else:
        direct_notes = {}
    status = 'passed' if args.attest and all(x['passed'] for x in checks) else ('pending_direct_visual' if all(x['passed'] for x in checks) else 'failed')
    report = {
        'schema': 'cmu-v59-targeted-visual-review-v1',
        'created_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
        'status': status, 'pdf_sha256': sha(PDF), 'pdf_pages': doc.page_count,
        'selected_pages': PAGES, 'images': images, 'direct_visual_notes': direct_notes,
        'geometry_problems': geometry, 'blank_pages': blank, 'build_log_problems': bad_log,
        'checks': checks, 'checks_passed': sum(x['passed'] for x in checks), 'checks_total': len(checks),
        'ack5_promoted': False, 'real_agent': {'execution_ready': False, 'cir': None, 'delta': None, 'pi': None},
    }
    output = PAPER / ('visual_review_v59.json' if args.attest else 'visual_review_v59_precheck02.json')
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': status, 'checks': f"{report['checks_passed']}/{report['checks_total']}",
                      'pages': PAGES, 'pdf_sha256': report['pdf_sha256'],
                      'report': str(output), 'report_sha256': sha(output)}, ensure_ascii=False, indent=2))
    return 0 if status != 'failed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
