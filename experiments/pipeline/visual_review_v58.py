#!/usr/bin/env python3
"""Directed final-PDF visual workflow for v0.58; approval requires image review."""
from __future__ import annotations
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import fitz

R = Path('/home/user/Doubao/chats/38458499645828354')
REPORT = R / 'paper/visual_review_v58.json'
PREVIEW = R / 'paper/.preview/v58-release'


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--campaign-build-log')
    ap.add_argument('--directed-review-approved', action='store_true')
    args = ap.parse_args()
    pdf = R / 'paper/main.pdf'
    if args.directed_review_approved:
        report = json.loads(REPORT.read_text(encoding='utf-8'))
        if report['status'] != 'pending_manual_review' or report['pdf_sha256'] != sha(pdf):
            raise SystemExit('visual report is not pending on the current PDF')
        if report['whole_pdf_geometry']['issues'] or any(report['build_diagnostics'].values()) or any(report['campaign_build_diagnostics'].values()):
            raise SystemExit('geometry/build diagnostics are not clean')
        for page in report['pages']:
            image = Path(page['image'])
            if not image.is_file() or sha(image) != page['image_sha256']:
                raise SystemExit('selected image missing/changed: ' + str(image))
            page['status'] = 'passed'
        report['checks_passed'] = report['checks_total'] = len(report['pages'])
        report['status'] = 'passed'
        report['directed_visual_review'] = {
            'completed_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
            'method': 'direct inspection of every selected final-PDF render after the formal independent audit',
            'result': 'no clipping, overflow, orphaned heading, abnormal blank area, unreadable dense text, abstract spill or table-before-result ordering observed',
        }
        report['notes'] = 'Directed visual review plus whole-page text-bound/blank-page geometry; neither replaces raw-data or hash audits.'
        REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        zh_path = R / '论文初稿_零配合多Agent写时协调.md'
        zh = zh_path.read_text(encoding='utf-8')
        for marker, value in {'{{PDF58}}': sha(pdf), '{{TEX58}}': sha(R / 'paper/main.tex'),
                              '{{VISUAL58}}': sha(REPORT)}.items():
            if zh.count(marker) != 1:
                raise SystemExit('unexpected placeholder count: ' + marker)
            zh = zh.replace(marker, value)
        zh_path.write_text(zh, encoding='utf-8')
        print(json.dumps({'status': report['status'], 'checks': f"{len(report['pages'])}/{len(report['pages'])}",
                          'visual_sha256': sha(REPORT), 'pdf_sha256': sha(pdf),
                          'chinese_sha256': sha(zh_path)}, indent=2))
        return 0

    if not args.campaign_build_log:
        ap.error('--campaign-build-log is required for rendering')
    if PREVIEW.exists() or REPORT.exists():
        raise SystemExit('v0.58 visual artifacts already exist; refusing to mix builds')
    PREVIEW.mkdir(parents=True)
    doc = fitz.open(pdf)
    texts = [re.sub(r'\s+', ' ', p.get_text('text', sort=True)) for p in doc]

    def locate(label: str, needle: str) -> int:
        hits = [i + 1 for i, text in enumerate(texts) if needle in text]
        if len(hits) != 1:
            raise RuntimeError(f'{label}: expected one page, got {hits}')
        return hits[0]

    method = locate('method', 'Seed=2026121031 therefore repeats')
    result = locate('result', 'The raw-only analyzer passes')
    table = locate('table', 'Writer-internal barrier schedule and observed operation-window overlap.')
    if table != result or method > result or result - method > 1:
        raise RuntimeError(f'method/result/table page order mismatch: {method}/{result}/{table}')
    conclusion = locate('conclusion', 'A writer-internal ready/release barrier then repeats')
    provenance = locate('provenance', 'ACK5 writer-internal barrier overlap.')
    selected = {
        1: 'Version 0.58 and complete one-page abstract',
        method: 'Barrier method and frozen mechanism, preceding the result',
        result: 'Barrier result and table in the correct order',
        locate('validity', 'The v0.58 barrier matrix repeats only'): 'Finite barrier schedule and real-Agent validity boundary',
        conclusion: 'Conclusion with observed operation-window overlap and unchanged evidence tier',
        provenance: 'Raw, summary, independent audit and barrier-analysis provenance',
        len(doc) - 1: 'References penultimate page',
        len(doc): 'References final page and complete ending',
    }
    if conclusion + 1 < provenance:
        selected[conclusion + 1] = 'Conclusion continuation with formal/independent checks and null real-Agent boundary'
    if provenance + 1 < len(doc) - 1:
        selected[provenance + 1] = 'Provenance continuation with runner/audit hashes and development failure boundary'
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
        data = doc[number - 1].get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False).tobytes('png')
        path = PREVIEW / f'page-{number:03d}.png'
        path.write_bytes(data)
        if doc[number - 1].get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False).tobytes('png') != data:
            raise RuntimeError(f'non-deterministic render on page {number}')
        repeated.append(number)
        pages.append({'page': number, 'status': 'pending_manual_review', 'scope': scope,
                      'image': str(path), 'image_sha256': sha(path)})
    build = (R / 'paper/main.log').read_text(encoding='utf-8')
    campaign_build = Path(args.campaign_build_log).read_text(encoding='utf-8')
    patterns = {'warning': r'Warning', 'overfull': r'Overfull', 'underfull': r'Underfull',
                'undefined': r'[Uu]ndefined', 'error': r'(?:^|\n)!|Fatal error'}
    diagnostics = {k: len(re.findall(p, build)) for k, p in patterns.items()}
    campaign = {k: len(re.findall(p, campaign_build)) for k, p in patterns.items()}
    report = {
        'schema': 'cmu-ack5-v58-directed-visual-review-v1',
        'generated_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
        'version': '0.58', 'pdf': 'paper/main.pdf', 'pdf_sha256': sha(pdf), 'pdf_pages': len(doc),
        'preview_dir': 'paper/.preview/v58-release', 'render_scale': 1.5, 'pages': pages,
        'checks_passed': 0, 'checks_total': len(pages),
        'status': 'pending_manual_review' if not geometry and not any(diagnostics.values()) and not any(campaign.values()) else 'geometry_or_build_failed',
        'whole_pdf_geometry': {'pages_scanned': len(doc), 'issues': geometry,
                               'text_outside_page': sum('out_of_bounds' in x for x in geometry),
                               'blank_pages': sum('blank_text_page' in x for x in geometry)},
        'build_log': 'paper/main.log', 'campaign_build_log': args.campaign_build_log,
        'build_diagnostics': diagnostics, 'campaign_build_diagnostics': campaign,
        'final_render_repeat_verification': {'pages_rerendered_and_byte_identical': repeated,
                                             'interpretation': 'Repeated rendering of the same final PDF, not comparison between builds.'},
        'ack5_promoted': False, 'real_agent_results': None,
        'notes': 'Machine checks are complete; every selected page still requires direct visual inspection before approval.',
    }
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': report['status'], 'pdf_pages': len(doc), 'selected_pages': sorted(selected),
                      'geometry': report['whole_pdf_geometry'], 'build_diagnostics': diagnostics,
                      'campaign_build_diagnostics': campaign, 'report_sha256': sha(REPORT)}, ensure_ascii=False, indent=2))
    return 0 if report['status'] == 'pending_manual_review' else 2


if __name__ == '__main__':
    raise SystemExit(main())
