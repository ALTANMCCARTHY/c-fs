#!/usr/bin/env python3
"""Joint English/Chinese/PDF/raw/bootstrap audit for the v0.59 milestone."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import pymupdf

ROOT = Path('/home/user/Doubao/chats/38458499645828354')
OUT = ROOT / 'experiments/results/ast_ack5_barrier_paired'
PAPER = ROOT / 'paper'
TEX = PAPER / 'main.tex'
CN = ROOT / '论文初稿_零配合多Agent写时协调.md'
PDF = PAPER / 'main.pdf'
REPORT = OUT / 'PAIRED_ANALYSIS.json'
INDEPENDENT = OUT / 'INDEPENDENT_AUDIT.json'
PLAN = OUT / 'ANALYSIS_PREREGISTRATION.json'
VISUAL = PAPER / 'visual_review_v59.json'
REPEAT = PAPER / 'visual_repeat_v59.json'
PREBUILD = OUT / 'PAPER_UPDATE_PREBUILD.json'
AUDIT_OUT = PAPER / 'audit_v59.json'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compact(text):
    return re.sub(r'\s+', '', text.replace('\u2212', '-'))


def norm(text):
    return re.sub(r'\s+', ' ', text.replace('\u2212', '-'))


def main():
    report = json.loads(REPORT.read_text(encoding='utf-8'))
    independent = json.loads(INDEPENDENT.read_text(encoding='utf-8'))
    plan = json.loads(PLAN.read_text(encoding='utf-8'))
    visual = json.loads(VISUAL.read_text(encoding='utf-8'))
    repeat = json.loads(REPEAT.read_text(encoding='utf-8'))
    prebuild = json.loads(PREBUILD.read_text(encoding='utf-8'))
    pending = json.loads((PAPER / 'visual_review_v59_pending01.json').read_text(encoding='utf-8'))
    precheck = json.loads((PAPER / 'visual_review_v59_precheck02.json').read_text(encoding='utf-8'))
    tex = TEX.read_text(encoding='utf-8')
    cn = CN.read_text(encoding='utf-8')
    doc = pymupdf.open(PDF)
    page_text = [norm(page.get_text('text', sort=True)) for page in doc]
    pdf_text = '\n'.join(page_text)
    pdf_compact = compact(pdf_text)
    checks = []

    def check(name, condition, actual=None, expected=True):
        checks.append({'id': name, 'passed': bool(condition)})
        if not condition:
            checks[-1]['actual'] = actual
            checks[-1]['expected'] = expected

    for item in report['checks']:
        check('analysis.' + item['id'], item['passed'])
    for item in independent['checks']:
        check('independent.' + item['id'], item['passed'])
    for item in visual['checks']:
        check('visual.' + item['id'], item['passed'])
    for item in repeat['pages']:
        check(f"repeat.page{item['page']}", item['pixel_equal'] and item['png_equal'])

    check('analysis.status', report['status'] == 'passed' and report['checks_passed'] == report['checks_total'])
    check('independent.status', independent['status'] == 'passed' and independent['checks_passed'] == independent['checks_total'])
    check('visual.status', visual['status'] == 'passed' and visual['checks_passed'] == visual['checks_total'])
    check('repeat.status', repeat['status'] == 'passed' and repeat['checks_passed'] == repeat['checks_total'])
    check('visual.direct_pages', len(visual['direct_visual_notes']) == 12 and len(visual['selected_pages']) == 12)
    check('repeat.pages', len(repeat['pages']) == 12)
    check('visual.pdf_binding', visual['pdf_sha256'] == repeat['pdf_sha256'] == sha(PDF))
    check('visual.failure01_preserved', pending['status'] == 'failed' and pending['checks_passed'] == 31 and pending['checks_total'] == 32)
    check('visual.precheck02_passed', precheck['status'] == 'pending_direct_visual' and precheck['checks_passed'] == precheck['checks_total'] == 32)

    check('version.tex', tex.count('Version 0.59') == 1)
    check('version.chinese', cn.count('版本：v0.59') == 1 and 'CMU Working Paper v0.59' in cn)
    check('placeholders.tex', not re.search(r'@[A-Z][A-Z0-9_]+@', tex))
    check('placeholders.chinese', not re.search(r'@[A-Z][A-Z0-9_]+@', cn))
    check('prebuild.tex_binding', prebuild['tex_prebuild_sha256'] == sha(TEX))
    check('prebuild.chinese_binding', prebuild['chinese_prebuild_sha256'] == sha(CN))
    check('prebuild.after_analysis', report['created_at'] < prebuild['created_at'] and independent['created_at'] < prebuild['created_at'])

    p = report['primary']
    check('primary.records', p['paired_records'] == 768 and p['paired_cells'] == 384)
    check('primary.overlap', p['v57_matched_dispatch_intersections'] == 0 and p['v58_matched_dispatch_intersections'] == 475)
    check('primary.transitions', p['paired_transition_counts'] == {'0->0': 293, '0->1': 475})
    check('primary.audit_recompute', independent['primary_recomputed']['v57'] == 0 and independent['primary_recomputed']['v58'] == 475)
    check('primary.bootstrap_recomputed', independent['bootstrap_draws_independently_recomputed'] == 140000)
    check('primary.indices_recomputed', independent['bootstrap_indices_independently_regenerated'] == 3920000)
    check('evidence.zero_new_writes', report['real_gated_writes_added'] == independent['new_gated_writes'] == 0)
    check('evidence.no_population_or_causal', not report['population_significance_claimed'] and not report['causal_effect_claimed'] and not independent['population_significance_claimed'] and not independent['causal_effect_claimed'])
    check('evidence.ack5_unpromoted', not report['ack5_promoted'] and not independent['ack5_promoted'])
    for label, container in [('analysis', report), ('independent', independent), ('visual', visual), ('repeat', repeat)]:
        real = container['real_agent']
        check(f'real_agent.{label}', real['execution_ready'] is False and all(real.get(k) is None for k in ('cir', 'delta', 'pi')))

    required_tex = [
        'Paired matched-dispatch raw analysis (v0.59)', '0/2,880 required partial-peer',
        'v0.57 has 0/768', 'v0.58 has 475/768', '+50.102', '+32.136',
        '0.583333,0.653646', '0.589844,0.649740', '-21.222,29.671', '-25.295,29.891',
        '19634/19634', '2404/2404', '140,000 bootstrap estimates',
        'rounding to three decimals would produce 672', 'not population significance',
        'a causal barrier effect', 'zero gated writes', 'real-Agent metrics remain null',
    ]
    for text in required_tex:
        check('tex.content.' + text, text in tex)
    required_cn = [
        'v0.59 同口径配对 raw-only 统计与稳健性', '**0/768**', '**475/768**',
        '**+50.102 ms**', '**+32.136 ms**', '0.583333, 0.653646', '0.589844, 0.649740',
        '-21.222, 29.671', '-25.295, 29.891', '**19634/19634**', '**2404/2404**',
        '**140,000** 个 bootstrap', '**672**', '不作总体显著性或因果声明', '新增门禁写入为 0',
    ]
    for text in required_cn:
        check('cn.content.' + text, text in cn)
    required_pdf = [
        'Version 0.59', '0/768 versus 475/768', 'Paired matched-dispatch raw analysis',
        'Paired matched-dispatch contrasts', 'v0.57 has 0/768', 'v0.58 has 475/768',
        'mean +50.102 ms and median +32.136 ms', '19634/19634 checks', '2404/2404 checks',
        '140,000 bootstrap estimates', 'rounding to three decimals would produce 672',
        'Analysis and audit add zero writes', 'real-Agent metrics remain null',
    ]
    for text in required_pdf:
        check('pdf.content.' + text, text in pdf_text)

    artifacts = {
        'plan': PLAN, 'analysis': REPORT, 'paired_rows': OUT / 'paired_rows.jsonl',
        'bootstrap': OUT / 'bootstrap_replicates.npz', 'independent': INDEPENDENT,
        'analyzer': ROOT / 'experiments/pipeline/analyze_ack5_barrier_paired.py',
        'auditor': ROOT / 'experiments/pipeline/audit_ack5_barrier_paired.py',
        'preregister': ROOT / 'experiments/pipeline/preregister_ack5_barrier_paired.py',
    }
    for name, path in artifacts.items():
        digest = sha(path)
        check(f'ledger.chinese.{name}', digest in cn)
        check(f'ledger.pdf.{name}', digest in pdf_compact)
        check(f'ledger.tex_split.{name}', digest[:32] in tex and digest[32:] in tex)

    for version, spec in plan['inputs'].items():
        for kind in ('raw', 'summary', 'independent_audit', 'prior_overlap_analysis'):
            check(f'input.{version}.{kind}', sha(ROOT / spec[kind]['path']) == spec[kind]['sha256'])
    check('preregistration.time', plan['created_at'] < report['created_at'] < independent['created_at'])
    check('preregistration.hash', report['preregistration_sha256'] == independent['preregistration_sha256'] == sha(PLAN))
    check('analysis.hash', independent['analysis_sha256'] == sha(REPORT))
    check('analysis.script_hash', report['analysis_script_sha256'] == independent['analysis_script_sha256'] == sha(artifacts['analyzer']))
    check('random.seed', report['randomness']['seed'] == plan['randomness']['seed'] == 2026121032)
    check('random.replicates', report['randomness']['replicates'] == 10000)

    check('pdf.pages', doc.page_count == visual['pdf_pages'] == 86)
    check('pdf.abstract_complete', 'remain empty pending credentialed concurrent execution' in page_text[0])
    check('pdf.abstract_not_spilled', 'remain empty pending credentialed concurrent execution' not in page_text[1] and 'Keywords:' in page_text[1])
    page35 = doc[34]
    method = page35.search_for('Paired matched-dispatch raw analysis')
    caption = page35.search_for('Paired matched-dispatch contrasts')
    following = page35.search_for('The v0.58-minus-v0.57')
    check('pdf.method_table_order', bool(method and caption and following) and method[0].y0 < caption[0].y0 < following[0].y0)
    check('pdf.ledger_page', 'ACK5 matched-dispatch paired raw analysis' in page_text[82])
    check('pdf.references', 'References' in page_text[84] and '[22] George Xu' in page_text[85])
    geometry = []
    blank = []
    for i, page in enumerate(doc):
        if len(page.get_text('text', sort=True).strip()) < 20:
            blank.append(i + 1)
        rect = page.rect
        for block in page.get_text('blocks', sort=True):
            x0, y0, x1, y1 = block[:4]
            if x0 < rect.x0 - .5 or y0 < rect.y0 - .5 or x1 > rect.x1 + .5 or y1 > rect.y1 + .5:
                geometry.append({'page': i + 1, 'bbox': [x0, y0, x1, y1]})
    check('pdf.geometry', not geometry, geometry, [])
    check('pdf.no_blank_pages', not blank, blank, [])
    for name in ('paper-v59-build-final-02.log',):
        log = (ROOT / 'experiments/campaign/logs' / name).read_text(encoding='utf-8', errors='replace')
        check('build.final_log_clean', not re.search(r'LaTeX Warning|Overfull|Underfull|undefined references|^!', log, flags=re.M))
    main_log = (PAPER / 'main.log').read_text(encoding='utf-8', errors='replace')
    check('build.main_log_clean', not re.search(r'LaTeX Warning|Overfull|Underfull|undefined references|^!', main_log, flags=re.M))

    frozen = {
        PAPER / 'main_v58.pdf': 'edfae69379dbe6fde3c9b612df263bcfdc47db30f3e0e267dfcc0171642f854b',
        PAPER / 'main_v58.tex': '8e4668b3a89a94554ea1bf8990015b7ed37a6a7673b4935938cebdff59771bbb',
        ROOT / 'experiments/results/chinese_draft_v58.md': 'd274c04f35bee81e081df6b1b7cdd6cb0c5c291b7a29081d71051eeedb1703ae',
        ROOT / 'experiments/cfs/symbol/symbol_diff.py': '02ef442de6384dc65b1bb175c3aa80e26de80673766d139f117f2a8ba91729d4',
    }
    for path, expected in frozen.items():
        check('frozen.' + path.name, sha(path) == expected)

    result = {
        'schema': 'cmu-v59-joint-audit-v1', 'created_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
        'status': 'passed' if all(x['passed'] for x in checks) else 'failed',
        'pdf_sha256': sha(PDF), 'tex_sha256': sha(TEX), 'chinese_sha256': sha(CN),
        'visual_sha256': sha(VISUAL), 'repeat_sha256': sha(REPEAT),
        'analysis_sha256': sha(REPORT), 'independent_audit_sha256': sha(INDEPENDENT),
        'preregistration_sha256': sha(PLAN), 'joint_auditor_sha256': sha(Path(__file__).resolve()),
        'pdf_pages': doc.page_count, 'direct_visual_pages': len(visual['selected_pages']),
        'rerendered_pages': len(repeat['pages']), 'analysis_checks_included': len(report['checks']),
        'independent_checks_included': len(independent['checks']), 'checks': checks,
        'checks_passed': sum(x['passed'] for x in checks), 'checks_total': len(checks),
        'new_gated_writes': 0, 'ack5_promoted': False, 'population_significance_claimed': False,
        'causal_effect_claimed': False, 'real_agent': report['real_agent'],
    }
    AUDIT_OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': result['status'], 'checks': f"{result['checks_passed']}/{result['checks_total']}",
                      'analysis_checks_included': len(report['checks']),
                      'independent_checks_included': len(independent['checks']),
                      'pdf_pages': doc.page_count, 'visual': '12/12', 'repeat': '12/12',
                      'pdf_sha256': result['pdf_sha256'], 'report': str(AUDIT_OUT),
                      'report_sha256': sha(AUDIT_OUT)}, ensure_ascii=False, indent=2))
    return 0 if result['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
