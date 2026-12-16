#!/usr/bin/env python3
"""Independently rerender every approved v0.58 visual-selection page."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import fitz

R = Path('/home/user/Doubao/chats/38458499645828354')
PDF = R / 'paper/main.pdf'
VISUAL = R / 'paper/visual_review_v58.json'
OUT = R / 'paper/visual_repeat_v58.json'


def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


visual = json.loads(VISUAL.read_text(encoding='utf-8'))
assert visual['status'] == 'passed' and visual['pdf_sha256'] == sha(PDF)
doc = fitz.open(PDF)
rows = []
for item in visual['pages']:
    number = item['page']
    data = doc[number - 1].get_pixmap(matrix=fitz.Matrix(visual['render_scale'], visual['render_scale']), alpha=False).tobytes('png')
    path = Path(item['image'])
    rows.append({'page': number, 'image': str(path), 'original_sha256': sha(path),
                 'rerender_sha256': sha_bytes(data), 'byte_identical': data == path.read_bytes()})
report = {'schema': 'cmu-v58-visual-repeat-v1',
          'created_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
          'status': 'passed' if all(r['byte_identical'] for r in rows) else 'failed',
          'pdf_sha256': sha(PDF), 'visual_sha256': sha(VISUAL), 'pages': rows,
          'checks_passed': sum(r['byte_identical'] for r in rows), 'checks_total': len(rows),
          'interpretation': 'Independent rerender of the same approved final PDF; not a new build or a substitute for direct image review.',
          'real_agent_results': None}
OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
print(json.dumps({'status': report['status'], 'checks': f"{report['checks_passed']}/{report['checks_total']}",
                  'sha256': sha(OUT)}, indent=2))
raise SystemExit(0 if report['status'] == 'passed' else 1)
