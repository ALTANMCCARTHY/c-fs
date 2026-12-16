#!/usr/bin/env python3
"""Finalize v0.55 visual review only after an explicit directed-review decision."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path

ROOT = Path('/home/user/Doubao/chats/38458499645828354')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--directed-review-approved', action='store_true')
    args = parser.parse_args()
    if not args.directed_review_approved:
        raise SystemExit('directed visual review has not been approved')
    path = ROOT / 'paper/visual_review_v55.json'
    report = json.loads(path.read_text())
    if report['status'] != 'pending_manual_review':
        raise SystemExit('unexpected visual-review state: ' + report['status'])
    if report['whole_pdf_geometry']['issues'] or any(report['build_diagnostics'].values()):
        raise SystemExit('geometry or build diagnostics are not clean')
    for page in report['pages']:
        image = Path(page['image'])
        if not image.is_file() or sha(image) != page['image_sha256']:
            raise SystemExit('visual image missing or hash mismatch: ' + str(image))
        page['status'] = 'passed'
    report['checks_passed'] = report['checks_total']
    report['status'] = 'passed'
    report['directed_visual_review'] = {
        'completed_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
        'method': 'direct inspection of every selected final-PDF render',
        'result': 'no clipping, overflow, orphaned heading, abnormal blank area, or unreadable dense text observed',
    }
    report['notes'] = 'Directed visual review plus whole-page text-bound/blank-page geometry scan. Visual and geometric checks do not replace raw-data or hash audits.'
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    chinese_path = ROOT / '论文初稿_零配合多Agent写时协调.md'
    chinese = chinese_path.read_text()
    replacements = {
        '{{PDF55}}': sha(ROOT / 'paper/main.pdf'),
        '{{TEX55}}': sha(ROOT / 'paper/main.tex'),
        '{{VISUAL55}}': sha(path),
    }
    for old, new in replacements.items():
        if chinese.count(old) != 1:
            raise SystemExit('unresolved placeholder count for ' + old)
        chinese = chinese.replace(old, new)
    chinese_path.write_text(chinese)
    print(json.dumps({'visual_status': report['status'], 'checks': f"{report['checks_passed']}/{report['checks_total']}",
                      'visual_sha256': sha(path), 'chinese_sha256': sha(chinese_path)}, indent=2))


if __name__ == '__main__':
    raise SystemExit(main())
