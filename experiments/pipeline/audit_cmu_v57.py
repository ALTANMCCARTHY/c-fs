#!/usr/bin/env python3
"""Read-only joint audit for CMU/Chinese v0.57 and adversarial-scale evidence."""
from __future__ import annotations
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import fitz

R = Path('/home/user/Doubao/chats/38458499645828354')
E = R / 'experiments'
O = E / 'results/ast_ack5_adversarial_scale'
F = O / 'formal02'
OUT = R / 'paper/audit_v57.json'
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
    visual_path = R / 'paper/visual_review_v57.json'
    doc = fitz.open(pdf_path)
    texts = [re.sub(r'\s+', ' ', p.get_text(sort=True)) for p in doc]
    pdf_text = '\n'.join(texts)
    compact_pdf = re.sub(r'\s+', '', pdf_text)
    tex, chinese = tex_path.read_text(encoding='utf-8'), zh_path.read_text(encoding='utf-8')
    visual = load(visual_path)
    build = (R / 'paper/main.log').read_text(encoding='utf-8')
    campaign_build = Path(visual['campaign_build_log']).read_text(encoding='utf-8')
    summary, audit, preaudit = load(F / 'summary.json'), load(F / 'INDEPENDENT_AUDIT.json'), load(F / 'PREREGISTRATION_AUDIT.json')
    analysis = load(F / 'OVERLAP_TIMING_ANALYSIS.json')
    raw = [json.loads(x) for x in (F / 'runs.jsonl').read_text(encoding='utf-8').splitlines() if x.strip()]

    check('pdf-version', 'Version 0.57' in texts[0], True)
    check('abstract-closes-page-one', 'credentialed concurrent execution.' in texts[0] and 'Keywords:' not in texts[0], True)
    check('keywords-start-page-two', 'Keywords:' in texts[1] and 'Status of evidence.' in texts[1], True)
    check('references-22', (R / 'paper/main.bbl').read_text(encoding='utf-8').count('\\bibitem'), 22)
    check('tex-version', 'Version 0.57' in tex, True)
    check('tex-old-version-absent', 'Version 0.56 ---' in tex, False)
    method_pages = []
    for number, text in enumerate(texts, 1):
        positions = [text.find(x) for x in ('The preceding ordered-close matrix says nothing',
                                           'Each lease scale independently contributes',
                                           'ACK5 adversarial schedules and lease-scale interaction.')]
        if min(positions) >= 0:
            method_pages.append((number, positions))
    check('method-result-table-order', len(method_pages) == 1 and method_pages[0][1][0] < method_pages[0][1][1] < method_pages[0][1][2], True)
    for label, needle in {
        'pdf-new-writes': '4,224 real writes', 'pdf-new-records': '768 records',
        'pdf-new-scored': '384 scored decisions', 'pdf-new-internal': '3,851/3,851',
        'pdf-new-independent': '13,516/13,516', 'pdf-new-prereg': '60/60 independent preregistration audit',
        'pdf-new-ack4-errors': '144 missed and 48 false refusals',
        'pdf-new-limit': 'The v0.57 adversarial matrix covers only',
        'pdf-new-conclusion': 'A further adversarial matrix executes 4,224 real writes',
        'pdf-new-ledger': 'ACK5 adversarial schedule and lease-scale robustness.',
        'pdf-overlap-boundary': 'not instruction-level simultaneity',
        'pdf-unpromoted': 'ACK5 remains unpromoted', 'pdf-real-null': 'real-agent outcomes remain null',
        'pdf-v56-retained': 'A paired 704-write non-open/alias/concurrency/TTL matrix',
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
        'chinese-version': '版本：v0.57', 'chinese-writes': '4,224 次真实写入',
        'chinese-scored': '每臂 384 个计分决策', 'chinese-internal': '3851/3851',
        'chinese-independent': '13516/13516', 'chinese-prereg': '60/60',
        'chinese-ack4': '144 次漏拒与 48 次误拒', 'chinese-overlap': '闭区间相交',
        'chinese-unpromoted': 'ACK5 未晋升', 'chinese-real-null': '真实 Agent 结果仍为空',
        'chinese-pdf-hash': sha(pdf_path), 'chinese-tex-hash': sha(tex_path),
        'chinese-visual-hash': sha(visual_path), 'chinese-chain': 'v0.7–v0.57 的主要回填链为：',
    }.items():
        check(label, needle in chinese, True)
    for marker in ('{{PDF57}}', '{{TEX57}}', '{{VISUAL57}}'):
        check('chinese-placeholder-absent:' + marker, marker in chinese, False)

    anchors = {
        'rollback-pdf-v56': ('paper/main_v56.pdf', '3a968e919b96aaedb7dca45bbb7677e2f77bb7f24fe20643b27642bf4589f542'),
        'rollback-tex-v56': ('paper/main_v56.tex', '6e5f2381578cadba81ee0c97efeb58ad9da401983e14e0d053879572eeea6b3d'),
        'rollback-chinese-v56': ('experiments/results/chinese_draft_v56.md', '97892b639e499d5ad4605e65462b34aa1fbf9fbc77d44e90137abe1226061ced'),
        'old-audit-v56': ('paper/audit_v56.json', '18a056a2bbee85d167563d4592ac8097d69097846ae0bf2725fd83d644785e82'),
        'old-visual-v56': ('paper/visual_review_v56.json', 'be3697c39a65e70fc7f6e467d437b6d36b3eb2fa35d0ea0f376ed0668e3e0263'),
        'stable-source': ('experiments/cfs/symbol/symbol_diff.py', '02ef442de6384dc65b1bb175c3aa80e26de80673766d139f117f2a8ba91729d4'),
        'ack4-source': ('experiments/cfs/symbol/symbol_diff_ack4.py', '1881a71e6aa3059faea803fb054b09913ff55d804b11cd61fceed79b033630c6'),
        'ack5-source': ('experiments/cfs/symbol/symbol_diff_ack5.py', 'a45aab2bdb53705a4e3a2a9681feaffbc1e53a9c9684818758a8366762b422f1'),
        'moa1-c': ('experiments/cfs/symbol/writegate_symbol_crossowner.c', 'bb86f5765a3424b030171759cb7bb1dd57eadb4afec21c37c1330dae34b527f6'),
        'moa1-so': ('experiments/cfs/symbol/writegate_symbol_crossowner.so', '46cd5a492c28ce07459b2ed79e9079356984ffbdb77eb73a06151125f7d215bc'),
        'v56-raw': ('experiments/results/ast_ack5_nonopen_robustness/formal01/runs.jsonl', 'ee457518771400ddff76e58fc8e50ae68b593a86d5f3469141c2d58556ee2b19'),
        'v56-audit': ('experiments/results/ast_ack5_nonopen_robustness/formal01/INDEPENDENT_AUDIT.json', 'f72681bdb5cfac334ee3f9591d72d76d5da5c02d65ff6bd2558aa5f29d8d90a9'),
        'new-prereg': ('experiments/results/ast_ack5_adversarial_scale/formal02/PREREGISTRATION.json', 'eb5b5bb645747092ab5658383120d72ec296a5f9ec6c3808e23e29788951061c'),
        'new-preaudit': ('experiments/results/ast_ack5_adversarial_scale/formal02/PREREGISTRATION_AUDIT.json', '0774a871f60183c549ee9dfb3058eef51643e0339bc53a27853ae522a23b2241'),
        'old-auditor-snapshot': ('experiments/results/ast_ack5_adversarial_scale/formal02/auditor_prereg_snapshot.py', '2ad835a04ff78536018902a0c28292724e885d4885eef7cdadc7df1655d705d9'),
        'failed01-auditor-snapshot': ('experiments/results/ast_ack5_adversarial_scale/formal02/auditor_full_failed01_snapshot.py', 'd71c6588614f74bd5c76d1f9bdd651d5dc66ed8a141a4d119f6d48ac37cb7f43'),
        'failed02-auditor-snapshot': ('experiments/results/ast_ack5_adversarial_scale/formal02/auditor_full_failed02_snapshot.py', 'd203bc38582112043ee4b37ff38df7569418e32d4400fc68c83ffc6555ab11ca'),
        'failed02-audit': ('experiments/results/ast_ack5_adversarial_scale/formal02/INDEPENDENT_AUDIT_FAILED02.json', 'c7e2716069426fb2d790788216db2ffb1cafd02fd0061e419a9ef8dd8830ca49'),
    }
    for name, (relative, expected) in anchors.items():
        check('anchor:' + name, sha(R / relative) if (R / relative).is_file() else 'MISSING', expected)
    evidence_paths = {'preregistration': F / 'PREREGISTRATION.json', 'preaudit': F / 'PREREGISTRATION_AUDIT.json',
                      'raw': F / 'runs.jsonl', 'summary': F / 'summary.json', 'independent': F / 'INDEPENDENT_AUDIT.json',
                      'overlap': F / 'OVERLAP_TIMING_ANALYSIS.json',
                      'runner': E / 'pipeline/ast_ack5_adversarial_scale.py',
                      'auditor': E / 'pipeline/ast_ack5_adversarial_scale_audit.py'}
    for name, path in evidence_paths.items():
        digest = sha(path)
        check('pdf-ledger-hash:' + name, digest in compact_pdf, True)
        check('chinese-ledger-hash:' + name, digest in chinese, True)

    check('summary-status', summary['status'], 'passed')
    check('summary-records-writes', [summary['raw_records'], summary['real_gated_writes']], [768, 4224])
    check('summary-checks', [summary['checks_passed'], summary['checks_total']], [3851, 3851])
    check('summary-errors', {k: v for k, v in summary['observed_ideal_errors'].items() if k.startswith('ack4:')},
          {'ack4:missed_refusal': 144, 'ack4:false_refusal': 48})
    check('summary-ack5-zero', {k: v for k, v in summary['observed_ideal_errors'].items() if k.startswith('ack5:')}, {})
    check('summary-decisions', {k: v for k, v in summary['observed_scored_decisions'].items() if k in ('ack4:admit', 'ack4:deny', 'ack5:admit', 'ack5:deny')},
          {'ack4:admit': 240, 'ack4:deny': 144, 'ack5:admit': 144, 'ack5:deny': 240})
    check('preaudit-pass', [preaudit['status'], preaudit['checks_passed'], preaudit['checks_total'], preaudit['real_gated_writes']], ['passed', 60, 60, 0])
    check('preaudit-fresh-static', preaudit['fresh_static_differentials_completed'], True)
    check('independent-pass', [audit['status'], audit['checks_passed'], audit['checks_total'], audit['real_gated_writes']], ['passed', 13516, 13516, 0])
    check('independent-errors', audit['independent_observed_errors'], summary['observed_ideal_errors'])
    check('independent-physical', audit['independent_physical_outcomes'], summary['physical_outcomes'])
    check('independent-artifacts', audit['artifact_files_rehashed'], sum(len(r['artifacts']) for r in raw))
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
                  row['differ_sha256'] == anchors[row['arm'] + '-source'][1],
                  all(row['real_agent'][k] is None for k in ('cir', 'delta', 'pi', 'pi_obs'))]
        check('raw-record:' + row['run_id'], actual, [True, True, [], False, True, True])
    check('summary-not-promoted', [summary['ack5_promoted'], summary['stable_default_modified'], summary['historical_matrices_rerun']], [False, False, False])

    recomputed = Counter()
    for row in raw:
        for window in row['required_partial_windows']:
            close = row['writer_reports'][window['close_role']]['attempts'][window['close_phase']]
            for peer in window['partial_peers']:
                attempt = row['writer_reports'][peer['role']]['attempts'][peer['phase']]
                chunk = next(c for c in attempt['chunks'] if c['index'] == 2)
                recomputed['windows'] += 1
                recomputed['intersections'] += int(max(close['close_started_epoch'], chunk['started_epoch']) <=
                                                   min(close['close_finished_epoch'], chunk['finished_epoch']))
    check('overlap-recompute', [analysis['required_partial_peer_windows'], analysis['observed_interval_intersections']],
          [recomputed['windows'], recomputed['intersections']])
    check('overlap-raw-binding', analysis['raw_runs_sha256'], sha(F / 'runs.jsonl'))
    check('overlap-zero-new-writes', analysis['real_gated_writes_added'], 0)
    check('overlap-three-scale-timing', [x['scale'] for x in analysis['paired_descriptive_timing']], [1, 16, 64])
    check('overlap-pairs', sum(x['pairs'] for x in analysis['paired_descriptive_timing']), 384)

    dev1 = load(O / 'development01/DEVELOPMENT_FAILURE_ANALYSIS.json')
    dev2 = load(O / 'development02/summary.json')
    failed_formal = load(O / 'formal01/PREREGISTRATION_FAILURE.json')
    auditor_reclassification = load(F / 'AUDITOR_FAILURE_RECLASSIFICATION.json')
    auditor_failed02 = load(F / 'INDEPENDENT_AUDIT_FAILED02.json')
    check('development01-zero-write-failure', [dev1['real_gated_writes'], dev1['production_gate_failure']], [0, False])
    check('development02-passed', [dev2['status'], dev2['raw_records'], dev2['real_gated_writes'], dev2['checks_passed'], dev2['checks_total']], ['passed', 8, 32, 51, 51])
    check('formal01-zero-write-failure', [failed_formal['real_gated_writes'], failed_formal['production_gate_failure']], [0, False])
    check('auditor-failure-chain-preserved', [auditor_reclassification['lease_schema'], auditor_reclassification['raw_or_summary_modified'], auditor_reclassification['production_gate_modified']],
          [['path', 'owner', 'expires', 'token', 'symbols'], False, False])
    check('auditor-failed02-preserved', [auditor_failed02['status'], auditor_failed02['checks_passed'], auditor_failed02['checks_total'], auditor_failed02['real_gated_writes']], ['failed', 12748, 13516, 0])
    check('development-excluded-formal', summary['development'], False)

    report = {'schema': 'cmu-chinese-v57-joint-audit-v1',
              'created_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
              'status': 'passed' if all(c['passed'] for c in checks) else 'failed', 'version': 'v0.57',
              'pdf_pages': len(doc), 'checks': checks, 'checks_passed': sum(c['passed'] for c in checks),
              'checks_total': len(checks),
              'artifact_hashes': {'pdf': sha(pdf_path), 'tex': sha(tex_path), 'chinese': sha(zh_path), 'visual': sha(visual_path)},
              'new_evidence_hashes': {name: sha(path) for name, path in evidence_paths.items()},
              'ack5_promoted': False, 'stable_default_modified': False,
              'real_agent': {'execution_ready': False, 'cir': None, 'delta': None, 'pi': None, 'pi_obs': None},
              'scope': 'Deterministic mechanism counts over selected lexical cases, finite schedules and lease scales; no real-Agent or population claim.'}
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': report['status'], 'checks': f"{report['checks_passed']}/{report['checks_total']}",
                      'pdf_pages': len(doc), 'artifact_hashes': report['artifact_hashes'],
                      'report_sha256': sha(OUT)}, ensure_ascii=False, indent=2))
    return 0 if report['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
