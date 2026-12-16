#!/usr/bin/env python3
"""Generate the v0.55 joint auditor from the frozen v0.54 auditor and current final artifacts."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path('/home/user/Doubao/chats/38458499645828354')
OUT = ROOT / 'experiments/results/ast_ack5_self_contained/attempt02'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise RuntimeError(f'anchor count {text.count(old)}: {old[:120]!r}')
    return text.replace(old, new)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--campaign-build-log', required=True)
    args = parser.parse_args()
    visual = json.loads((ROOT / 'paper/visual_review_v55.json').read_text())
    if visual['status'] != 'passed':
        raise SystemExit('visual review has not passed')
    chinese = (ROOT / '论文初稿_零配合多Agent写时协调.md').read_text()
    if any(x in chinese for x in ('{{PDF55}}', '{{TEX55}}', '{{VISUAL55}}')):
        raise SystemExit('Chinese manuscript still has unresolved paper-hash placeholders')
    import fitz
    pages = len(fitz.open(ROOT / 'paper/main.pdf'))
    pdf_hash = sha(ROOT / 'paper/main.pdf')
    tex_hash = sha(ROOT / 'paper/main.tex')
    visual_hash = sha(ROOT / 'paper/visual_review_v55.json')
    audit = json.loads((OUT / 'INDEPENDENT_AUDIT.json').read_text())
    count = f"{audit['passed_checks']}/{audit['total_checks']}"
    s = (ROOT / 'experiments/pipeline/audit_cmu_v54.py').read_text()
    s = s.replace('v54', 'v55').replace('0.54', '0.55')
    s = s.replace('Version 0.53 ---', 'Version 0.54 ---')
    s = replace_once(s, "check('pdf-pages', len(doc), 78)", f"check('pdf-pages', len(doc), {pages})")
    s = replace_once(s, "(visual['checks_passed'], visual['checks_total']), (11, 11)",
                     f"(visual['checks_passed'], visual['checks_total']), ({visual['checks_total']}, {visual['checks_total']})")
    s = s.replace('paper-v55-build-03.log', Path(args.campaign_build_log).name)
    for old, new in [
        ('d2277801235956646659c37faab232b799cbb1e9fa15d4f178c5dfcdb7883152', pdf_hash),
        ('1974bc880c145b98536cc5f0b0cf20fb32f83c320d4ac18a6e16f098a1c6dadb', tex_hash),
        ('36bfbdf7c3623c9ac08cd383153e4fea5a656865a67a98c88559acfc4ad75139', visual_hash),
    ]:
        s = s.replace(old, new)
    s = replace_once(s,
        "        'pdf-real-null': 'real-agent outcomes remain null',",
        f"""        'pdf-real-null': 'real-agent outcomes remain null',
        'pdf-self-contained-members': '132,267-member',
        'pdf-self-contained-fresh': 'fresh archive-extracted 299/299 run',
        'pdf-self-contained-audit': '{count} independent whole-archive checks',
        'pdf-self-contained-mountpoint': 'original absolute path remains',""")
    s = replace_once(s,
        "        'chinese-real-null': '真实 Agent 结果仍为空',",
        f"""        'chinese-real-null': '真实 Agent 结果仍为空',
        'chinese-self-contained-members': '132,267 成员',
        'chinese-self-contained-fresh': '新鲜 299/299',
        'chinese-self-contained-audit': '{count}',
        'chinese-self-contained-boundary': '跨平台可移植',""")
    s = replace_once(s,
        "    hash_check('old-visual-v53', 'paper/visual_review_v53.json', 'a3e0aaa0603db387de442e9296186c9c9f61e68a6b2b5557adb7aba2c6766db1')",
        """    hash_check('old-visual-v53', 'paper/visual_review_v53.json', 'a3e0aaa0603db387de442e9296186c9c9f61e68a6b2b5557adb7aba2c6766db1')
    hash_check('rollback-pdf-v54', 'paper/main_v54.pdf', 'd2277801235956646659c37faab232b799cbb1e9fa15d4f178c5dfcdb7883152')
    hash_check('rollback-tex-v54', 'paper/main_v54.tex', '1974bc880c145b98536cc5f0b0cf20fb32f83c320d4ac18a6e16f098a1c6dadb')
    hash_check('rollback-chinese-v54', 'experiments/results/chinese_draft_v54.md', '932b491f0dd0145c79d405d29b74c299ed25d4e458b052deca52066b8af7be39')
    hash_check('old-audit-v54', 'paper/audit_v54.json', '1d738a23b1df16e91d0131df5d3c170cb210dc60a0fc098e84a7198c9d079fa7')
    hash_check('old-visual-v54', 'paper/visual_review_v54.json', '36bfbdf7c3623c9ac08cd383153e4fea5a656865a67a98c88559acfc4ad75139')""")
    self_anchors = f"""        'self-contained-zip': ('experiments/results/ast_ack5_self_contained/attempt02/ACK5_SELF_CONTAINED_COLD.zip', '{sha(OUT / 'ACK5_SELF_CONTAINED_COLD.zip')}'),
        'self-contained-manifest': ('experiments/results/ast_ack5_self_contained/attempt02/ACK5_SELF_CONTAINED_MANIFEST.json', '{sha(OUT / 'ACK5_SELF_CONTAINED_MANIFEST.json')}'),
        'self-contained-build': ('experiments/results/ast_ack5_self_contained/attempt02/BUILD_REPORT.json', '{sha(OUT / 'BUILD_REPORT.json')}'),
        'self-contained-execution': ('experiments/results/ast_ack5_self_contained/attempt02/ARCHIVE_COLD_EXECUTION.json', '{sha(OUT / 'ARCHIVE_COLD_EXECUTION.json')}'),
        'self-contained-cold-report': ('experiments/results/ast_ack5_self_contained/attempt02/cold_run/COLD_RUN_REPORT.json', '{sha(OUT / 'cold_run/COLD_RUN_REPORT.json')}'),
        'self-contained-suite-log': ('experiments/results/ast_ack5_self_contained/attempt02/cold_run/logs/cold-full-suite.log', '{sha(OUT / 'cold_run/logs/cold-full-suite.log')}'),
        'self-contained-independent-audit': ('experiments/results/ast_ack5_self_contained/attempt02/INDEPENDENT_AUDIT.json', '{sha(OUT / 'INDEPENDENT_AUDIT.json')}'),
        'self-contained-builder': ('experiments/pipeline/build_ack5_self_contained_bundle_v2.py', '{sha(ROOT / 'experiments/pipeline/build_ack5_self_contained_bundle_v2.py')}'),
        'self-contained-runner': ('experiments/pipeline/ack5_self_contained_runner_v2.py', '{sha(ROOT / 'experiments/pipeline/ack5_self_contained_runner_v2.py')}'),
        'self-contained-attempt01-failure': ('experiments/results/ast_ack5_self_contained/attempt01/cold_run/COLD_RUN_REPORT.json', '{sha(OUT.parent / 'attempt01/cold_run/COLD_RUN_REPORT.json')}'),
        'self-contained-attempt01-failure-audit': ('experiments/results/ast_ack5_self_contained/attempt01/INDEPENDENT_FAILURE_AUDIT.json', '{sha(OUT.parent / 'attempt01/INDEPENDENT_FAILURE_AUDIT.json')}'),
"""
    s = replace_once(s, "    }\n    for name, (relative, expected) in anchors.items():",
                     self_anchors + "    }\n    for name, (relative, expected) in anchors.items():")
    self_checks = f"""    self_base = 'experiments/results/ast_ack5_self_contained/attempt02/'
    self_build = load(self_base + 'BUILD_REPORT.json')
    self_execution = load(self_base + 'ARCHIVE_COLD_EXECUTION.json')
    self_cold = load(self_base + 'cold_run/COLD_RUN_REPORT.json')
    self_audit = load(self_base + 'INDEPENDENT_AUDIT.json')
    check('self-build-terminal', self_build['status'], 'built_pending_cold_validation')
    check('self-archive-execution', self_execution['status'], 'passed')
    check('self-fresh-cold-299', (self_cold['fresh_tree'], self_cold['archive_extraction'], self_cold['suite']['tests_run'], self_cold['suite']['failed_markers']), (True, True, 299, 0))
    check('self-cold-builds-probes', (len(self_cold['c_rebuilds']), self_cold['c_rebuilds_passed'], len(self_cold['default_probes']), self_cold['default_probes_passed']), (8, True, 3, True))
    check('self-cold-fixtures', (self_cold['fixture_alias']['files'], self_cold['fixture_alias_unchanged']), (132262, True))
    check('self-full-runtime-materialization', (self_cold['cold_fixture_materialization']['files'], self_cold['cold_fixture_materialization']['passed']), (132262, True))
    self_prior = load('experiments/results/ast_ack5_self_contained/attempt01/cold_run/COLD_RUN_REPORT.json')
    check('self-attempt01-failure-preserved', (self_prior['status'], self_prior['suite']['tests_run'], self_prior['suite']['failed_markers']), ('failed', 233, 49))
    self_prior_audit = load('experiments/results/ast_ack5_self_contained/attempt01/INDEPENDENT_FAILURE_AUDIT.json')
    check('self-attempt01-failure-audit', (self_prior_audit['status'], self_prior_audit['experiment_status']), ('passed', 'failed'))
    check('self-package-reread', (self_audit['package_reread']['payload_verified'], self_audit['package_reread']['crc_verified']), (132266, 132266))
    check('self-independent-audit', (self_audit['status'], self_audit['passed_checks'], self_audit['total_checks']), ('passed', {audit['passed_checks']}, {audit['total_checks']}))
    check('self-scope', (self_cold['source_only_self_contained_claimed'], self_cold['source_plus_declared_fixtures_self_contained_claimed'], self_cold['ack5_promoted'], self_cold['real_agent_results']), (False, True, False, None))
    check('self-no-new-formal-writes', (self_build['new_formal_matrix_writes'], self_cold['new_formal_matrix_writes']), (0, 0))

"""
    s = replace_once(s, "    precheck = load('experiments/results/ast_ack5_candidate_precheck/attempt04/summary.json')",
                     self_checks + "    precheck = load('experiments/results/ast_ack5_candidate_precheck/attempt04/summary.json')")
    s = replace_once(s, "        'ack5_promoted': False, 'real_agent_results': None,",
        f"""        'self_contained_zip_sha256': sha(ROOT / 'experiments/results/ast_ack5_self_contained/attempt02/ACK5_SELF_CONTAINED_COLD.zip'),
        'self_contained_cold_report_sha256': sha(ROOT / 'experiments/results/ast_ack5_self_contained/attempt02/cold_run/COLD_RUN_REPORT.json'),
        'self_contained_independent_audit_sha256': sha(ROOT / 'experiments/results/ast_ack5_self_contained/attempt02/INDEPENDENT_AUDIT.json'),
        'rollback_v54': {{'pdf_sha256': sha(ROOT / 'paper/main_v54.pdf'), 'tex_sha256': sha(ROOT / 'paper/main_v54.tex'), 'chinese_sha256': sha(ROOT / 'experiments/results/chinese_draft_v54.md')}},
        'ack5_promoted': False, 'real_agent_results': None,""")
    s = s.replace('and two-tree frozen-fixture cold reproduction; source-only self-containment is false and this is not stable-tree promotion or real-Agent execution.',
                  'two-tree cold reproduction and single-archive source+fixture cold reproduction; source-only/cross-platform portability, stable-tree promotion and real-Agent execution are not claimed.')
    out = ROOT / 'experiments/pipeline/audit_cmu_v55.py'
    out.write_text(s)
    compile(s, str(out), 'exec')
    print(json.dumps({'audit_script': str(out), 'audit_script_sha256': sha(out), 'pdf_pages': pages,
                      'visual_checks': visual['checks_total'], 'self_contained_audit': count}, indent=2))


if __name__ == '__main__':
    raise SystemExit(main())
