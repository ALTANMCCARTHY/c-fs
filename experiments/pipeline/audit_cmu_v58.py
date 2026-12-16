#!/usr/bin/env python3
"""Read-only joint audit for CMU/Chinese v0.58 and barrier-overlap evidence."""
from __future__ import annotations
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import fitz

R = Path('/home/user/Doubao/chats/38458499645828354')
E = R / 'experiments'
O = E / 'results/ast_ack5_barrier_overlap'
D = O / 'development01'
F = O / 'formal01'
OUT = R / 'paper/audit_v58.json'
checks: list[dict] = []


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def check(name: str, actual, expected) -> None:
    checks.append({'name': name, 'passed': actual == expected, 'actual': actual, 'expected': expected})


def load(path: Path):
    return json.loads(path.read_text(encoding='utf-8'))


def main() -> int:
    pdf_path, tex_path = R / 'paper/main.pdf', R / 'paper/main.tex'
    zh_path = R / '论文初稿_零配合多Agent写时协调.md'
    visual_path = R / 'paper/visual_review_v58.json'
    doc = fitz.open(pdf_path)
    texts = [re.sub(r'\s+', ' ', p.get_text(sort=True)) for p in doc]
    pdf_text = '\n'.join(texts)
    compact_pdf = re.sub(r'\s+', '', pdf_text)
    tex, chinese = tex_path.read_text(encoding='utf-8'), zh_path.read_text(encoding='utf-8')
    visual = load(visual_path)
    build = (R / 'paper/main.log').read_text(encoding='utf-8')
    campaign_build = Path(visual['campaign_build_log']).read_text(encoding='utf-8')
    summary, audit, preaudit = load(F / 'summary.json'), load(F / 'INDEPENDENT_AUDIT.json'), load(F / 'PREREGISTRATION_AUDIT.json')
    analysis, postchain = load(F / 'OVERLAP_TIMING_ANALYSIS.json'), load(F / 'POSTCHAIN.json')
    raw = [json.loads(x) for x in (F / 'runs.jsonl').read_text(encoding='utf-8').splitlines() if x.strip()]
    formal = f"{summary['checks_passed']:,}/{summary['checks_total']:,}"
    independent = f"{audit['checks_passed']:,}/{audit['checks_total']:,}"
    overlap_count = analysis['observed_interval_intersections']
    overlap_token = f'{overlap_count}/768'

    check('pdf-version', 'Version 0.58' in texts[0], True)
    check('abstract-closes-page-one', 'credentialed concurrent execution.' in texts[0] and 'Keywords:' not in texts[0], True)
    check('keywords-start-page-two', 'Keywords:' in texts[1] and 'Status of evidence.' in texts[1], True)
    check('references-22', (R / 'paper/main.bbl').read_text(encoding='utf-8').count('\\bibitem'), 22)
    check('tex-version', 'Version 0.58' in tex, True)
    check('tex-old-version-absent', 'Version 0.57 ---' in tex, False)
    needles = ('Seed=2026121031 therefore repeats', 'The formal driver executes',
               'Writer-internal barrier schedule and observed operation-window overlap.')
    hits = [[i + 1 for i, text in enumerate(texts) if needle in text] for needle in needles]
    order_ok = all(len(x) == 1 for x in hits)
    if order_ok:
        method_page, result_page, table_page = (x[0] for x in hits)
        result_positions = [texts[result_page - 1].find(needles[1]), texts[result_page - 1].find(needles[2])]
        order_ok = (method_page <= result_page == table_page and result_page - method_page <= 1 and
                    min(result_positions) >= 0 and result_positions[0] < result_positions[1])
    check('method-result-table-order', order_ok, True)
    for label, needle in {
        'pdf-new-writes': '4,224 real writes', 'pdf-new-records': '768 records',
        'pdf-new-scored': '384 scored decisions', 'pdf-new-internal': formal,
        'pdf-new-independent': independent, 'pdf-new-prereg': '61/61 independent',
        'pdf-new-ack4-errors': '144/48 errors', 'pdf-new-overlap': overlap_token,
        'pdf-new-no-delay': 'No artificial sleep or other post-release delay',
        'pdf-new-limit': 'The v0.58 barrier matrix repeats only',
        'pdf-new-conclusion': 'A writer-internal ready/release barrier then repeats',
        'pdf-new-ledger': 'ACK5 writer-internal barrier overlap.',
        'pdf-overlap-boundary': 'not instruction-level simultaneity',
        'pdf-unpromoted': 'ACK5 remains unpromoted', 'pdf-real-null': 'real-agent outcomes remain null',
        'pdf-v57-retained': 'Adversarial ACK5 interleavings and lease-scale interaction (v0.57)',
    }.items():
        check(label, needle in pdf_text, True)
    for token in ('Warning', 'Overfull', 'Underfull', 'undefined', 'Undefined', 'Error', 'Fatal'):
        check('build-clean:' + token, token in build, False)
        check('campaign-build-clean:' + token, token in campaign_build, False)
    check('visual-status', visual['status'], 'passed')
    check('visual-count', visual['checks_passed'] == visual['checks_total'] == len(visual['pages']), True)
    check('visual-pdf-binding', visual['pdf_sha256'], sha(pdf_path))
    check('visual-pages', visual['pdf_pages'], len(doc))
    check('visual-null', visual['real_agent_results'], None)
    check('visual-geometry', visual['whole_pdf_geometry']['issues'], [])
    check('visual-build', visual['build_diagnostics'], {k: 0 for k in visual['build_diagnostics']})
    check('visual-campaign-build', visual['campaign_build_diagnostics'], {k: 0 for k in visual['campaign_build_diagnostics']})
    for page in visual['pages']:
        image = Path(page['image'])
        check('visual-image:' + str(page['page']), image.is_file() and sha(image) == page['image_sha256'] and page['status'] == 'passed', True)

    for label, needle in {
        'chinese-version': '版本：v0.58', 'chinese-writes': '4,224 次真实写入',
        'chinese-scored': '每臂仍为 **2,112 次写入、384 个计分决策**',
        'chinese-internal': formal.replace(',', ''), 'chinese-independent': independent.replace(',', ''),
        'chinese-prereg': '61/61', 'chinese-ack4': '144 次漏拒、48 次误拒',
        'chinese-overlap': overlap_token, 'chinese-no-delay': '没有人工 sleep 或其他 post-release 延迟',
        'chinese-unpromoted': 'ACK5 未晋升', 'chinese-real-null': '真实 Agent 结果仍为空',
        'chinese-pdf-hash': sha(pdf_path), 'chinese-tex-hash': sha(tex_path),
        'chinese-visual-hash': sha(visual_path), 'chinese-chain': 'v0.7–v0.58 的主要回填链为：',
    }.items():
        check(label, needle in chinese, True)
    for marker in ('{{PDF58}}', '{{TEX58}}', '{{VISUAL58}}'):
        check('chinese-placeholder-absent:' + marker, marker in chinese, False)

    anchors = {
        'rollback-pdf-v57': ('paper/main_v57.pdf', '20a91f66d155793262def84f3371315b05434f2fc856f93b3d70a4a72d476754'),
        'rollback-tex-v57': ('paper/main_v57.tex', '5194518cac6c64f94564b49a2dc49f8221a80aae4b689dc56635b7d1169e8b77'),
        'rollback-chinese-v57': ('experiments/results/chinese_draft_v57.md', 'e23b08595d892b363dbba7206fc1082f458616ebb214d68602a1f0d88590e1f3'),
        'old-audit-v57': ('paper/audit_v57.json', 'e68415f814c3e5bab2aad0dd4b4120dd07dcdb279bd3cf5fefe794061b8f5f39'),
        'old-visual-v57': ('paper/visual_review_v57.json', 'baabddec45c467568ec79e39a4f6dd0ab046fcb7a2f5f6fdfaa2bdf54ac04237'),
        'stable-source': ('experiments/cfs/symbol/symbol_diff.py', '02ef442de6384dc65b1bb175c3aa80e26de80673766d139f117f2a8ba91729d4'),
        'ack4-source': ('experiments/cfs/symbol/symbol_diff_ack4.py', '1881a71e6aa3059faea803fb054b09913ff55d804b11cd61fceed79b033630c6'),
        'ack5-source': ('experiments/cfs/symbol/symbol_diff_ack5.py', 'a45aab2bdb53705a4e3a2a9681feaffbc1e53a9c9684818758a8366762b422f1'),
        'moa1-c': ('experiments/cfs/symbol/writegate_symbol_crossowner.c', 'bb86f5765a3424b030171759cb7bb1dd57eadb4afec21c37c1330dae34b527f6'),
        'moa1-so': ('experiments/cfs/symbol/writegate_symbol_crossowner.so', '46cd5a492c28ce07459b2ed79e9079356984ffbdb77eb73a06151125f7d215bc'),
        'v57-raw': ('experiments/results/ast_ack5_adversarial_scale/formal02/runs.jsonl', '3ed9db2541ff783fa87d103f8a4552c828073aceaafea93ca3a76e19d59e2a19'),
        'v57-audit': ('experiments/results/ast_ack5_adversarial_scale/formal02/INDEPENDENT_AUDIT.json', '16d5a1efc3203ec5910e0afeb7b70da4154e2b1de375760a174f23d582e3a50d'),
        'new-prereg': ('experiments/results/ast_ack5_barrier_overlap/formal01/PREREGISTRATION.json', 'ab08d5a30f5c672bde3112c7ef0ca8e0f43b786202ba5920c0c547447c065de1'),
        'new-preaudit': ('experiments/results/ast_ack5_barrier_overlap/formal01/PREREGISTRATION_AUDIT.json', 'b55cecb374726cea240b660306d67cba439e6444f584983e0ea9f77f0be39388'),
        'development-raw': ('experiments/results/ast_ack5_barrier_overlap/development01/runs.jsonl', '8c7b6ecad54827ca16a1928c51442902a51eca01115036770e6c797285f2ecf3'),
        'development-summary': ('experiments/results/ast_ack5_barrier_overlap/development01/summary.json', '1ae84685c225eaebc04fee6218536f23f5640dd85b0839d89956e5606befa774'),
        'development-analysis': ('experiments/results/ast_ack5_barrier_overlap/development01/OVERLAP_TIMING_ANALYSIS.json', 'cdb3d9f185d7c7578767b2cb656fca43057ef25b40d020aa3c0bc875adc44bb1'),
    }
    for name, (relative, expected) in anchors.items():
        check('anchor:' + name, sha(R / relative) if (R / relative).is_file() else 'MISSING', expected)
    evidence_paths = {'preregistration': F / 'PREREGISTRATION.json', 'preaudit': F / 'PREREGISTRATION_AUDIT.json',
                      'raw': F / 'runs.jsonl', 'summary': F / 'summary.json', 'independent': F / 'INDEPENDENT_AUDIT.json',
                      'overlap': F / 'OVERLAP_TIMING_ANALYSIS.json', 'postchain': F / 'POSTCHAIN.json',
                      'runner': E / 'pipeline/ast_ack5_barrier_overlap.py',
                      'auditor': E / 'pipeline/ast_ack5_barrier_overlap_audit.py',
                      'analyzer': E / 'pipeline/analyze_ack5_barrier_overlap.py',
                      'postchain_code': E / 'pipeline/continue_ack5_barrier_v58.py'}
    for name, path in evidence_paths.items():
        digest = sha(path)
        check('pdf-ledger-hash:' + name, digest in compact_pdf, True)
        check('chinese-ledger-hash:' + name, digest in chinese, True)

    check('summary-status', summary['status'], 'passed')
    check('summary-records-writes', [summary['raw_records'], summary['real_gated_writes']], [768, 4224])
    check('summary-checks', [summary['checks_passed'], summary['checks_total']], [summary['checks_total'], summary['checks_total']])
    check('summary-errors', {k: v for k, v in summary['observed_ideal_errors'].items() if k.startswith('ack4:')},
          {'ack4:missed_refusal': 144, 'ack4:false_refusal': 48})
    check('summary-ack5-zero', {k: v for k, v in summary['observed_ideal_errors'].items() if k.startswith('ack5:')}, {})
    check('summary-decisions', {k: v for k, v in summary['observed_scored_decisions'].items() if k in ('ack4:admit', 'ack4:deny', 'ack5:admit', 'ack5:deny')},
          {'ack4:admit': 240, 'ack4:deny': 144, 'ack5:admit': 144, 'ack5:deny': 240})
    check('preaudit-pass', [preaudit['status'], preaudit['checks_passed'], preaudit['checks_total'], preaudit['real_gated_writes']], ['passed', 61, 61, 0])
    check('preaudit-fresh-static', preaudit['fresh_static_differentials_completed'], True)
    check('independent-pass', [audit['status'], audit['checks_passed'], audit['checks_total'], audit['real_gated_writes']], ['passed', audit['checks_total'], audit['checks_total'], 0])
    check('independent-errors', audit['independent_observed_errors'], summary['observed_ideal_errors'])
    check('independent-physical', audit['independent_physical_outcomes'], summary['physical_outcomes'])
    check('independent-artifacts', audit['artifact_files_rehashed'], sum(len(r['artifacts']) for r in raw))
    check('postchain-pass', [postchain['status'], postchain['new_gated_writes'], postchain['paper_modified']], ['passed', 0, False])
    check('raw-count-unique', [len(raw), len({r['run_id'] for r in raw})], [768, 768])
    check('raw-attempts', sum(r['writer_attempts'] for r in raw), 4224)
    partitions = Counter((r['family'], r['n_writers'], r['arm']) for r in raw)
    writes = Counter()
    for r in raw:
        writes[(r['family'], r['n_writers'], r['arm'])] += r['writer_attempts']
    for family, n, expected_writes in (('fresh_chain', 3, 384), ('fresh_chain', 4, 576),
                                       ('preopen_reverse_retry', 3, 480), ('preopen_reverse_retry', 4, 672)):
        for arm in ('ack4', 'ack5'):
            check(f'partition:{family}:n{n}:{arm}', [partitions[(family, n, arm)], writes[(family, n, arm)]], [96, expected_writes])
    for scale in (1, 16, 64):
        for arm in ('ack4', 'ack5'):
            selected = [r for r in raw if r['scale'] == scale and r['arm'] == arm]
            check(f'scale-partition:{scale}:{arm}', [len(selected), sum(r['writer_attempts'] for r in selected)], [128, 704])
    for row in raw:
        actual = [row['outcome_ok'], row['lease_table_unchanged'], row['residual_gate_files'], row['infrastructure_error'],
                  row['barrier_semantics_ok'], row['differ_sha256'] == anchors[row['arm'] + '-source'][1],
                  all(row['real_agent'][k] is None for k in ('cir', 'delta', 'pi', 'pi_obs'))]
        check('raw-record:' + row['run_id'], actual, [True, True, [], False, True, True, True])
    check('summary-not-promoted', [summary['ack5_promoted'], summary['stable_default_modified'], summary['historical_matrices_rerun']], [False, False, False])

    recomputed = Counter()
    for row in raw:
        parallel = [e for e in row['schedule_events'] if e['kind'] == 'parallel']
        check('one-parallel:' + row['run_id'], len(parallel), 1)
        close_action = next(a for a in parallel[0]['actions'] if a['kind'] == 'close')
        write_action = next(a for a in parallel[0]['actions'] if a['kind'] == 'write' and a.get('chunk') == 2)
        close = row['writer_reports'][close_action['role']]['attempts'][close_action.get('phase', 'initial')]
        write = row['writer_reports'][write_action['role']]['attempts'][write_action.get('phase', 'initial')]
        chunk = next(c for c in write['chunks'] if c['index'] == 2)
        release = row['barrier_dispatches'][0]['release_epoch']
        check('post-release:' + row['run_id'], [close['close_started_epoch'] >= release, chunk['started_epoch'] >= release], [True, True])
        recomputed['events'] += 1
        recomputed['intersections'] += int(max(close['close_started_epoch'], chunk['started_epoch']) <=
                                           min(close['close_finished_epoch'], chunk['finished_epoch']))
    check('overlap-recompute', [analysis['barrier_events'], analysis['observed_interval_intersections']],
          [recomputed['events'], recomputed['intersections']])
    check('overlap-independent-recompute', audit['independent_barrier_overlap']['counts']['intersections'], recomputed['intersections'])
    check('overlap-raw-binding', analysis['raw_runs_sha256'], sha(F / 'runs.jsonl'))
    check('overlap-zero-new-writes', analysis['real_gated_writes_added'], 0)
    check('overlap-three-scale-timing', [x['scale'] for x in analysis['paired_descriptive_timing']], [1, 16, 64])
    check('overlap-pairs', sum(x['pairs'] for x in analysis['paired_descriptive_timing']), 384)

    dev_summary, dev_analysis = load(D / 'summary.json'), load(D / 'OVERLAP_TIMING_ANALYSIS.json')
    analyzer_failure = load(D / 'ANALYZER_FAILURE01.json')
    check('development-passed', [dev_summary['status'], dev_summary['raw_records'], dev_summary['real_gated_writes'],
                                 dev_summary['checks_passed'], dev_summary['checks_total']], ['passed', 16, 104, 92, 92])
    check('development-analysis', [dev_analysis['status'], dev_analysis['checks_passed'], dev_analysis['checks_total'],
                                   dev_analysis['observed_interval_intersections'], dev_analysis['barrier_events']], ['passed', 103, 103, 8, 16])
    check('analyzer-failure-preserved', [analyzer_failure['failure'], analyzer_failure['raw_or_summary_modified'],
                                         analyzer_failure['production_gate_modified'], analyzer_failure['real_gated_writes_added']],
          ['AssertionError', False, False, 0])
    check('development-excluded-formal', summary['development'], False)

    report = {'schema': 'cmu-chinese-v58-joint-audit-v1',
              'created_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
              'status': 'passed' if all(c['passed'] for c in checks) else 'failed', 'version': 'v0.58',
              'pdf_pages': len(doc), 'checks': checks, 'checks_passed': sum(c['passed'] for c in checks),
              'checks_total': len(checks),
              'artifact_hashes': {'pdf': sha(pdf_path), 'tex': sha(tex_path), 'chinese': sha(zh_path), 'visual': sha(visual_path)},
              'new_evidence_hashes': {name: sha(path) for name, path in evidence_paths.items()},
              'observed_barrier_overlap': {'events': recomputed['events'], 'intersections': recomputed['intersections']},
              'ack5_promoted': False, 'stable_default_modified': False,
              'real_agent': {'execution_ready': False, 'cir': None, 'delta': None, 'pi': None, 'pi_obs': None},
              'scope': 'Deterministic mechanism counts and closed-interval observations over selected lexical cases and finite barrier schedules; no instruction-level, real-Agent or population claim.'}
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': report['status'], 'checks': f"{report['checks_passed']}/{report['checks_total']}",
                      'pdf_pages': len(doc), 'overlap': f"{recomputed['intersections']}/{recomputed['events']}",
                      'artifact_hashes': report['artifact_hashes'], 'report_sha256': sha(OUT)}, ensure_ascii=False, indent=2))
    return 0 if report['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
