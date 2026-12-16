#!/usr/bin/env python3
"""Read-only joint audit for CMU/Chinese v0.56 and the paired ACK5 robustness evidence."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re

import fitz

ROOT = Path('/home/user/Doubao/chats/38458499645828354')
OUT = ROOT / 'paper/audit_v56.json'
O = ROOT / 'experiments/results/ast_ack5_nonopen_robustness'
checks: list[dict] = []


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def check(name: str, actual, expected) -> None:
    checks.append({'name': name, 'passed': actual == expected, 'actual': actual, 'expected': expected})


def hash_check(name: str, relative: str, expected: str) -> None:
    path = ROOT / relative
    check(name, sha(path) if path.is_file() else 'MISSING', expected)


def load(path: Path):
    return json.loads(path.read_text(encoding='utf-8'))


def main() -> int:
    pdf_path = ROOT / 'paper/main.pdf'
    tex_path = ROOT / 'paper/main.tex'
    chinese_path = ROOT / '论文初稿_零配合多Agent写时协调.md'
    visual_path = ROOT / 'paper/visual_review_v56.json'
    doc = fitz.open(pdf_path)
    texts = [re.sub(r'\s+', ' ', p.get_text(sort=True)) for p in doc]
    pdf_text = '\n'.join(texts)
    compact_pdf = re.sub(r'\s+', '', pdf_text)
    tex = tex_path.read_text(encoding='utf-8')
    chinese = chinese_path.read_text(encoding='utf-8')
    visual = load(visual_path)
    build = (ROOT / 'paper/main.log').read_text(encoding='utf-8')
    campaign_build = (ROOT / 'experiments/campaign/logs/paper-v56-build-04.log').read_text(encoding='utf-8')

    check('pdf-pages', len(doc), 82)
    check('pdf-version', 'Version 0.56' in texts[0], True)
    check('abstract-closes-page-one', 'credentialed concurrent execution.' in texts[0] and 'Keywords:' not in texts[0], True)
    check('keywords-start-page-two', 'Keywords:' in texts[1] and 'Status of evidence.' in texts[1], True)
    check('references-22', (ROOT / 'paper/main.bbl').read_text().count('\\bibitem'), 22)
    check('tex-version', 'Version 0.56' in tex, True)
    check('tex-old-version-absent', 'Version 0.55 ---' in tex, False)
    page33 = texts[32]
    order = [page33.find(x) for x in ('Paired ACK5 non-open, alias, concurrency and TTL robustness',
                                     'ACK5 has zero missed and zero false refusals',
                                     'Table 23: Paired ACK4/ACK5 robustness.')]
    check('method-result-table-order', order[0] < order[1] < order[2] and min(order) >= 0, True)
    for label, needle in {
        'pdf-new-writes': '704 real writes', 'pdf-new-records': '320 records',
        'pdf-new-scored': '192 scored decisions', 'pdf-new-internal': '1,626/1,626',
        'pdf-new-independent': '4,288/4,288', 'pdf-new-artifacts': '5,760 evidence files',
        'pdf-new-prereg': '52/52 independent preregistration audit',
        'pdf-new-ack4-errors': '72 missed and 24 false refusals',
        'pdf-new-scope': 'not population accuracy, arbitrary-schedule liveness',
        'pdf-new-limit': 'The v0.56 paired matrix covers only eight selected lexical cases',
        'pdf-new-conclusion': 'A further paired matrix executes 704 real writes',
        'pdf-new-ledger': 'ACK5 paired non-open robustness.',
        'pdf-unpromoted': 'ACK5 remains unpromoted', 'pdf-real-null': 'real-agent outcomes remain null',
        'pdf-v55-retained': 'fresh archive-extracted 299/299 run',
        'pdf-v55-source-only': 'source-only self-containment remains false',
    }.items():
        check(label, needle in pdf_text, True)
    for token in ['Warning', 'Overfull', 'Underfull', 'undefined', 'Undefined', 'Error', 'Fatal']:
        check('build-clean:' + token, token in build, False)
        check('campaign-build-clean:' + token, token in campaign_build, False)

    check('visual-status', visual['status'], 'passed')
    check('visual-count', (visual['checks_passed'], visual['checks_total']), (8, 8))
    check('visual-pdf-binding', visual['pdf_sha256'], sha(pdf_path))
    check('visual-pages', visual['pdf_pages'], len(doc))
    check('visual-selected-pages', [p['page'] for p in visual['pages']], [1, 33, 66, 68, 69, 79, 81, 82])
    check('visual-null', visual['real_agent_results'], None)
    check('visual-geometry', visual['whole_pdf_geometry']['issues'], [])
    check('visual-build', visual['build_diagnostics'], {k: 0 for k in visual['build_diagnostics']})
    check('visual-campaign-build', visual['campaign_build_diagnostics'], {k: 0 for k in visual['campaign_build_diagnostics']})
    for page in visual['pages']:
        image = Path(page['image'])
        check('visual-image:' + str(page['page']), image.is_file() and sha(image) == page['image_sha256'] and page['status'] == 'passed', True)

    for label, needle in {
        'chinese-version': '版本：v0.56', 'chinese-writes': '704 次真实写入',
        'chinese-scored': '每臂 192 个计分决策', 'chinese-internal': '1626/1626',
        'chinese-independent': '4288/4288', 'chinese-artifacts': '5,760',
        'chinese-prereg': '52/52', 'chinese-ack4': '72 次漏拒、24 次误拒',
        'chinese-scope': '不是总体准确率、统计显著性、任意调度活性',
        'chinese-unpromoted': 'ACK5 未晋升', 'chinese-real-null': '真实 Agent 结果仍为空',
        'chinese-pdf-hash': sha(pdf_path), 'chinese-tex-hash': sha(tex_path),
        'chinese-visual-hash': sha(visual_path), 'chinese-chain': 'v0.7–v0.56 的主要回填链为：',
    }.items():
        check(label, needle in chinese, True)
    for placeholder in ('{{PDF56}}', '{{TEX56}}', '{{VISUAL56}}'):
        check('chinese-placeholder-absent:' + placeholder, placeholder in chinese, False)

    anchors = {
        'rollback-pdf-v55': ('paper/main_v55.pdf', 'cf048cf4db939bf8d89a39ab75c78f22c5e2fc38a5a20744c34b591f2cba3956'),
        'rollback-tex-v55': ('paper/main_v55.tex', 'a427b1b56919ee800813dce9d0d3d83106e5a027da8753f0e379eda2ce6f8bab'),
        'rollback-chinese-v55': ('experiments/results/chinese_draft_v55.md', 'b88916901daee8779a1d26a3452a37e47a41c733c47b83c55e080f4defa7fec4'),
        'old-audit-v55': ('paper/audit_v55.json', '0f27b6d11cb1efd0aef2f1144fda4452176510c04a4cfe1a1a86fed0e6ee7911'),
        'old-visual-v55': ('paper/visual_review_v55.json', 'ccc09f63fded341544e5c6655f356c2a1d677c1a3b3b15ce38f7723955090c49'),
        'rollback-pdf-v54': ('paper/main_v54.pdf', 'd2277801235956646659c37faab232b799cbb1e9fa15d4f178c5dfcdb7883152'),
        'rollback-tex-v54': ('paper/main_v54.tex', '1974bc880c145b98536cc5f0b0cf20fb32f83c320d4ac18a6e16f098a1c6dadb'),
        'stable-source': ('experiments/cfs/symbol/symbol_diff.py', '02ef442de6384dc65b1bb175c3aa80e26de80673766d139f117f2a8ba91729d4'),
        'ack4-source': ('experiments/cfs/symbol/symbol_diff_ack4.py', '1881a71e6aa3059faea803fb054b09913ff55d804b11cd61fceed79b033630c6'),
        'ack5-source': ('experiments/cfs/symbol/symbol_diff_ack5.py', 'a45aab2bdb53705a4e3a2a9681feaffbc1e53a9c9684818758a8366762b422f1'),
        'moa1-c': ('experiments/cfs/symbol/writegate_symbol_crossowner.c', 'bb86f5765a3424b030171759cb7bb1dd57eadb4afec21c37c1330dae34b527f6'),
        'moa1-so': ('experiments/cfs/symbol/writegate_symbol_crossowner.so', '46cd5a492c28ce07459b2ed79e9079356984ffbdb77eb73a06151125f7d215bc'),
        'self-contained-zip': ('experiments/results/ast_ack5_self_contained/attempt02/ACK5_SELF_CONTAINED_COLD.zip', '907e3c0de341dabda5d65faac4ab80ab501532a5ccaa2be90e2f37d36e8e7ece'),
        'self-contained-report': ('experiments/results/ast_ack5_self_contained/attempt02/cold_run/COLD_RUN_REPORT.json', 'f8af80ef0872ee6f3d4017a6b43ba8c6da6b813565d10db4722817081fc111a3'),
        'self-contained-audit': ('experiments/results/ast_ack5_self_contained/attempt02/INDEPENDENT_AUDIT.json', 'acce6124c7345a5fbcbcb5017117c6346631419158de1365623c5e39ed91e763'),
        'ack5-formal-raw': ('experiments/results/ast_ack5_formal/attempt01/runs.jsonl', 'c0d1d09d4da6f9436e9a3f4f97fd1cdf8433c00a01e27bcf25e3b0548405621d'),
        'ack5-formal-audit': ('experiments/results/ast_ack5_formal/attempt01/audit.json', '85ee4e41418d7d1a5c25a71a9834bcbd2a9efa887b95024021de0353ac3b34dd'),
        'robustness-runner': ('experiments/pipeline/ast_ack5_nonopen_robustness.py', '62bafa4022bf40ed64d84f6be3c291e9ef48c65d21c03b228fc077d3069f1f52'),
        'robustness-auditor': ('experiments/pipeline/ast_ack5_nonopen_robustness_audit.py', '64f897385faad02dc1d86de66fde0e539e84f8be333595d9c21d4382d9b4bdbe'),
        'robustness-prereg': ('experiments/results/ast_ack5_nonopen_robustness/formal01/PREREGISTRATION.json', '16208d1100d63235ba2aa28d3ae49e9cd808c889eac46e724f21631a60063573'),
        'robustness-preaudit': ('experiments/results/ast_ack5_nonopen_robustness/formal01/PREREGISTRATION_AUDIT.json', 'ffc927bee78c89d30560cacab8bf057eafd107a11486f30d5660ef49f92cad3e'),
        'robustness-static': ('experiments/results/ast_ack5_nonopen_robustness/formal01/STATIC_PREFLIGHT.json', '024c4f0c3325cfaf12147e6d1ee91fd4dbab190f18bc3721d85fe2f6a5254416'),
        'robustness-raw': ('experiments/results/ast_ack5_nonopen_robustness/formal01/runs.jsonl', 'ee457518771400ddff76e58fc8e50ae68b593a86d5f3469141c2d58556ee2b19'),
        'robustness-summary': ('experiments/results/ast_ack5_nonopen_robustness/formal01/summary.json', '29924ea86d0c76af33cb73649a875f66995a80cf6a7900aa49c1017f9c36eb39'),
        'robustness-independent': ('experiments/results/ast_ack5_nonopen_robustness/formal01/INDEPENDENT_AUDIT.json', 'f72681bdb5cfac334ee3f9591d72d76d5da5c02d65ff6bd2558aa5f29d8d90a9'),
        'development01-raw': ('experiments/results/ast_ack5_nonopen_robustness/development01/runs.jsonl', 'cd1253b5e5d2ed10af1dd201f431ff4720752da1c544588966160b434ab30bdc'),
        'development01-analysis': ('experiments/results/ast_ack5_nonopen_robustness/development01/DEVELOPMENT_FAILURE_ANALYSIS.json', '88f021ea08fbf6f336ef207ce12d49b31829e9e1a188a53684cb927cc642f9ef'),
        'development02-raw': ('experiments/results/ast_ack5_nonopen_robustness/development02/runs.jsonl', '3ac9fac88d767020526b719e7b0b0180322b6ec6952c6ea96e9bf3070f36bc72'),
        'development02-summary': ('experiments/results/ast_ack5_nonopen_robustness/development02/summary.json', 'febd0387a2b453a534bbe10521c7d7ad16d6a73243f532159d0001c68d839f24'),
    }
    for name, (relative, expected) in anchors.items():
        hash_check(name, relative, expected)
    for name, expected in {
        'preregistration': anchors['robustness-prereg'][1], 'preaudit': anchors['robustness-preaudit'][1],
        'raw': anchors['robustness-raw'][1], 'summary': anchors['robustness-summary'][1],
        'independent': anchors['robustness-independent'][1], 'runner': anchors['robustness-runner'][1],
        'auditor': anchors['robustness-auditor'][1], 'development01': anchors['development01-raw'][1],
        'development-analysis': anchors['development01-analysis'][1],
        'moa1-c-ledger': anchors['moa1-c'][1], 'moa1-so-ledger': anchors['moa1-so'][1],
    }.items():
        check('pdf-ledger-hash:' + name, expected in compact_pdf, True)
        check('chinese-ledger-hash:' + name, expected in chinese, True)

    summary = load(O / 'formal01/summary.json')
    audit = load(O / 'formal01/INDEPENDENT_AUDIT.json')
    preaudit = load(O / 'formal01/PREREGISTRATION_AUDIT.json')
    raw = [json.loads(x) for x in (O / 'formal01/runs.jsonl').read_text().splitlines()]
    check('summary-status', summary['status'], 'passed')
    check('summary-records-writes', [summary['raw_records'], summary['real_gated_writes']], [320, 704])
    check('summary-checks', [summary['checks_passed'], summary['checks_total']], [1626, 1626])
    check('summary-matrices', summary['matrix_records'], {'single': 128, 'concurrent': 128, 'ttl': 64})
    check('summary-arms', summary['arm_records'], {'ack4': 160, 'ack5': 160})
    check('summary-errors', summary['observed_ideal_errors'], {
        'ack4:missed_refusal': 72, 'ack4:false_refusal': 24,
        'single:ack4:missed_refusal': 24, 'single:ack4:false_refusal': 8,
        'concurrent:ack4:missed_refusal': 24, 'concurrent:ack4:false_refusal': 8,
        'ttl:ack4:missed_refusal': 24, 'ttl:ack4:false_refusal': 8,
    })
    check('summary-ack5-decisions', {k: v for k, v in summary['observed_scored_decisions'].items() if k in ('ack5:admit', 'ack5:deny')}, {'ack5:deny': 120, 'ack5:admit': 72})
    check('summary-ack4-decisions', {k: v for k, v in summary['observed_scored_decisions'].items() if k in ('ack4:admit', 'ack4:deny')}, {'ack4:deny': 72, 'ack4:admit': 120})
    check('preaudit-pass', [preaudit['status'], preaudit['checks_passed'], preaudit['checks_total'], preaudit['real_gated_writes']], ['passed', 52, 52, 0])
    check('preaudit-fresh-static', preaudit['fresh_static_differentials_completed'], True)
    check('independent-pass', [audit['status'], audit['checks_passed'], audit['checks_total'], audit['real_gated_writes']], ['passed', 4288, 4288, 0])
    check('independent-artifacts', audit['artifact_files_rehashed'], 5760)
    check('independent-errors', audit['independent_observed_errors'], summary['observed_ideal_errors'])
    check('raw-count-unique', [len(raw), len({r['run_id'] for r in raw})], [320, 320])
    check('raw-matrix-counts', dict(Counter(r['matrix'] for r in raw)), summary['matrix_records'])
    check('raw-attempts', sum(r['writer_attempts'] for r in raw), 704)
    check('raw-symlinks', sum(r['matrix'] == 'single' and r['alias_mode'] == 'symlink' and r['alias_semantics_ok'] for r in raw), 64)
    check('raw-concurrent-eagain', sum(r['matrix'] == 'concurrent' and r['writer_reports'][r['close_order'][1]]['initial']['close_errno'] == 11 for r in raw), 128)
    check('raw-ttl-cross-expiry', sum(r['matrix'] == 'ttl' and r['ttl_timing_ok'] for r in raw), 64)
    for row in raw:
        actual = [row['outcome_ok'], row['lease_table_unchanged'], row['residual_gate_files'], row['infrastructure_error'],
                  row['differ_sha256'] == anchors[row['arm'] + '-source'][1],
                  all(row['real_agent'][k] is None for k in ('cir', 'delta', 'pi', 'pi_obs'))]
        check('raw-record:' + row['run_id'], actual, [True, True, [], False, True, True])
    check('summary-not-promoted', [summary['ack5_promoted'], summary['stable_default_modified'], summary['historical_matrices_rerun']], [False, False, False])
    check('summary-real-agent-null', {k: summary['real_agent'][k] for k in ('cir', 'delta', 'pi', 'pi_obs')}, {'cir': None, 'delta': None, 'pi': None, 'pi_obs': None})
    dev1 = load(O / 'development01/summary.json')
    dev1a = load(O / 'development01/DEVELOPMENT_FAILURE_ANALYSIS.json')
    dev2 = load(O / 'development02/summary.json')
    check('development01-preserved', [dev1['status'], dev1['checks_passed'], dev1['checks_total'], dev1['real_gated_writes']], ['failed', 235, 259, 96])
    check('development01-root-cause', [dev1a['failed_records'], dev1a['failed_by_matrix'], dev1a['not_a_production_or_gate_failure']], [24, {'single': 16, 'ttl': 8}, True])
    check('development02-corrected', [dev2['status'], dev2['checks_passed'], dev2['checks_total'], dev2['real_gated_writes']], ['passed', 259, 259, 96])
    check('development-excluded-formal', summary['development'], False)

    report = {
        'schema': 'cmu-chinese-v56-joint-audit-v1',
        'created_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
        'status': 'passed' if all(c['passed'] for c in checks) else 'failed',
        'version': 'v0.56', 'pdf_pages': len(doc),
        'checks': checks, 'checks_passed': sum(c['passed'] for c in checks), 'checks_total': len(checks),
        'artifact_hashes': {'pdf': sha(pdf_path), 'tex': sha(tex_path), 'chinese': sha(chinese_path), 'visual': sha(visual_path)},
        'new_evidence_hashes': {name: sha(path) for name, path in {
            'preregistration': O / 'formal01/PREREGISTRATION.json',
            'preregistration_audit': O / 'formal01/PREREGISTRATION_AUDIT.json',
            'raw': O / 'formal01/runs.jsonl', 'summary': O / 'formal01/summary.json',
            'independent_audit': O / 'formal01/INDEPENDENT_AUDIT.json'}.items()},
        'ack5_promoted': False, 'stable_default_modified': False,
        'real_agent': {'execution_ready': False, 'cir': None, 'delta': None, 'pi': None, 'pi_obs': None},
        'scope': 'Deterministic mechanism counts over selected lexical cases and finite paths; not real-Agent or population-level evidence.',
    }
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': report['status'], 'checks': f"{report['checks_passed']}/{report['checks_total']}",
                      'pdf_pages': len(doc), 'artifact_hashes': report['artifact_hashes'],
                      'report_sha256': sha(OUT)}, ensure_ascii=False, indent=2))
    return 0 if report['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
