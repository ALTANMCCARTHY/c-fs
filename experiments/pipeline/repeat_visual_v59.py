#!/usr/bin/env python3
"""Independently rerender every selected v0.59 page and compare pixels."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import pymupdf

ROOT = Path('/home/user/Doubao/chats/38458499645828354')
PAPER = ROOT / 'paper'
PDF = PAPER / 'main.pdf'
SOURCE = PAPER / 'visual_review_v59.json'
OUT = PAPER / 'visual_repeat_v59.json'
PREVIEW = PAPER / '.preview/v59-repeat'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    source = json.loads(SOURCE.read_text(encoding='utf-8'))
    doc = pymupdf.open(PDF)
    PREVIEW.mkdir(parents=True, exist_ok=True)
    rows = []
    for item in source['images']:
        number = item['page']
        pix = doc[number - 1].get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False)
        path = PREVIEW / f'page-{number:03d}.png'
        pix.save(path)
        pixel = hashlib.sha256(pix.samples).hexdigest()
        rows.append({'page': number, 'path': str(path), 'expected_pixel_sha256': item['pixel_sha256'],
                     'actual_pixel_sha256': pixel, 'pixel_equal': pixel == item['pixel_sha256'],
                     'png_sha256': sha(path), 'png_equal': sha(path) == item['png_sha256']})
    report = {'schema': 'cmu-v59-independent-rerender-v1',
              'created_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
              'status': 'passed' if source['status'] == 'passed' and source['pdf_sha256'] == sha(PDF) and
                        all(x['pixel_equal'] and x['png_equal'] for x in rows) else 'failed',
              'source_visual_sha256': sha(SOURCE), 'pdf_sha256': sha(PDF), 'pages': rows,
              'checks_passed': sum(x['pixel_equal'] and x['png_equal'] for x in rows), 'checks_total': len(rows),
              'ack5_promoted': False, 'real_agent': {'execution_ready': False, 'cir': None, 'delta': None, 'pi': None}}
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': report['status'], 'checks': f"{report['checks_passed']}/{report['checks_total']}",
                      'pdf_sha256': report['pdf_sha256'], 'report': str(OUT), 'report_sha256': sha(OUT)},
                     ensure_ascii=False, indent=2))
    return 0 if report['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
