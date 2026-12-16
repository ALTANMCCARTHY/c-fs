#!/usr/bin/env python3
"""Bind only independently validated self-contained results into CMU/Chinese v0.55."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re

ROOT = Path('/home/user/Doubao/chats/38458499645828354')
OUT = ROOT / 'experiments/results/ast_ack5_self_contained/attempt02'
TEX = ROOT / 'paper/main.tex'
CHINESE = ROOT / '论文初稿_零配合多Agent写时协调.md'
EXPECTED_TEX54 = '1974bc880c145b98536cc5f0b0cf20fb32f83c320d4ac18a6e16f098a1c6dadb'
EXPECTED_CHINESE54 = '932b491f0dd0145c79d405d29b74c299ed25d4e458b052deca52066b8af7be39'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise RuntimeError(f'expected exactly one anchor, found {text.count(old)}: {old[:100]!r}')
    return text.replace(old, new)


def main():
    build = json.loads((OUT / 'BUILD_REPORT.json').read_text())
    execution = json.loads((OUT / 'ARCHIVE_COLD_EXECUTION.json').read_text())
    cold = json.loads((OUT / 'cold_run/COLD_RUN_REPORT.json').read_text())
    audit = json.loads((OUT / 'INDEPENDENT_AUDIT.json').read_text())
    if audit['status'] != 'passed' or audit['passed_checks'] != audit['total_checks']:
        raise SystemExit('independent archive audit has not passed; refusing paper update')
    if sha(TEX) != EXPECTED_TEX54 or sha(CHINESE) != EXPECTED_CHINESE54:
        raise SystemExit('v0.54 manuscript anchors do not match')
    if cold['status'] != 'passed' or cold['suite']['tests_run'] != 299 or not cold['default_probes_passed']:
        raise SystemExit('cold-run result is not complete')
    zip_hash = build['zip_sha256']
    members = build['zip_members']
    payload = build['payload_files']
    fixtures = build['fixture_files']
    zip_bytes = build['zip_bytes']
    audit_count = f"{audit['passed_checks']}/{audit['total_checks']}"
    match = re.search(r'Ran 299 tests in ([0-9.]+)s', cold['suite']['stderr'])
    test_seconds = match.group(1) if match else None
    if not test_seconds:
        raise SystemExit('suite timing marker absent')
    audit_hash = sha(OUT / 'INDEPENDENT_AUDIT.json')
    build_hash = sha(OUT / 'BUILD_REPORT.json')
    execution_hash = sha(OUT / 'ARCHIVE_COLD_EXECUTION.json')
    cold_hash = sha(OUT / 'cold_run/COLD_RUN_REPORT.json')
    suite_log_hash = cold['suite']['log_sha256']
    manifest_hash = build['manifest_sha256']
    runner_hash = sha(ROOT / 'experiments/pipeline/ack5_self_contained_runner_v2.py')
    builder_hash = sha(ROOT / 'experiments/pipeline/build_ack5_self_contained_bundle_v2.py')
    prior_path = OUT.parent / 'attempt01/cold_run/COLD_RUN_REPORT.json'
    prior = json.loads(prior_path.read_text())
    if (prior['status'], prior['suite']['tests_run'], prior['suite']['failed_markers']) != ('failed', 233, 49):
        raise SystemExit('attempt01 failure evidence missing or unexpected')
    prior_hash = sha(prior_path)

    tex = TEX.read_text()
    tex = replace_once(tex,
        r'\date{December 2026\\[2pt]\small Version 0.54 --- ACK5 integrated-source cold reproduction closed with explicit fixture boundaries; real-agent execution remains open}',
        r'\date{December 2026\\[2pt]\small Version 0.55 --- ACK5 source+fixture archive independently cold-reproduced; real-agent execution remains open}')
    tex = replace_once(tex,
        'cold-reproduction campaign closes at 299/299 with 81/81 and 32/32 independent\naudits, but source-only self-containment remains false. ACK5-minus-ACK4 mean',
        f'cold-reproduction campaign closes at 299/299 with 81/81 and 32/32 audits.\nA {members:,}-member source+fixture archive then passes a fresh 299/299 run and\n{audit_count} audit; source-only self-containment remains false. ACK5-minus-ACK4 mean')
    tex = replace_once(tex,
        r'\subsection{Cross-process lifetime and optimistic commit}',
        f'''\\paragraph{{Single-archive source+fixture closure (v0.55).}}
The external fixture alias is next incorporated into one downloadable archive.
Its {members:,} members comprise {payload:,} hashed payloads plus one manifest:
the original 233-member source ZIP, {fixtures:,} declared fixture files
(735,086,065 bytes), the fixture ledger, a standalone runner and instructions.
The archive is {zip_bytes:,} bytes with SHA-256
\\par\\noindent\\texttt{{{zip_hash[:32]}}}\\newline
\\texttt{{{zip_hash[32:]}}}.

The first archive layout overlaid the 233 source members onto an otherwise empty
runtime. Its fresh run preserves 233 tests with 48 errors and one failure:
configs, frozen results, provenance and repository metadata were absent. Thus a
single fixture symlink and a populated historical cold tree are not interchangeable
with an explicit fresh-runtime reconstruction. Attempt02 instead materializes
every frozen runtime file independently, verifies its length and SHA-256, and
only then overlays the ACK5 source. The prior failure remains unchanged.

A separate driver safely extracts the attempt02 ZIP into an empty external
directory. The extracted runner, without importing the original project,
verifies every payload before execution, reconstructs a fresh full-runtime ACK5
tree, and hides the original project path behind the archive's read-only fixture view.
Eight C defaults rebuild with zero warnings; the new-process suite passes
299/299 in {test_seconds}~s, followed by 3/3 real default-path writes. Fixture
hashes are unchanged afterward. This is a fresh archive extraction and fresh
code tree, not the verified-tree rerun retained at v0.54, and it adds no formal
matrix writes.

An independent whole-archive reread verifies all {payload:,} payload lengths,
SHA-256 values and CRCs, the cold C/source binaries, raw logs, terminal report
and unchanged current anchors; {audit_count} checks pass. The claim is therefore
self-containment of the declared source+fixture data closure under the recorded
Linux user-namespace/Python/GCC requirements. The original absolute path remains
a required mountpoint. This is neither source-only portability, an ACK5 promotion,
a fix proof for the earlier live-adapter timing failure, nor real-Agent evidence.

\\subsection{{Cross-process lifetime and optimistic commit}}''')
    tex = replace_once(tex,
        'targeted passes, and neither cold closure nor 81/81 + 32/32 audits add real-Agent\nevidence.',
        f'''targeted passes, and neither cold closure nor 81/81 + 32/32 audits add real-Agent
evidence. The v0.55 archive closes the declared data dependencies and passes a
fresh 299/299 extraction run plus {audit_count} independent checks, but still
requires the recorded absolute mountpoint and Linux namespace/GCC toolchain;
it does not establish source-only or cross-platform portability, repair the
timing caveat by construction, or add real-Agent evidence.''')
    tex = replace_once(tex,
        'frozen-fixture, two-tree reproduction rather than source-only self-containment.\nACK5 remains unpromoted and real-agent outcomes remain null.',
        f'''frozen-fixture, two-tree reproduction rather than source-only self-containment.
A single {members:,}-member archive then carries that declared closure. After
preserving an initial 233-test source-overlay failure, attempt02 passes a fresh
archive-extracted 299/299 run, eight C rebuilds, three real default writes and
{audit_count} independent whole-archive checks. This closes
only the declared reproduction dependencies under the recorded toolchain.
ACK5 remains unpromoted and real-agent outcomes remain null.''')
    tex = replace_once(tex,
        r'\paragraph{Data and source provenance.} The machine-readable',
        f'''\\paragraph{{ACK5 self-contained source+fixture archive.}}
Under \\path{{experiments/results/}}\\newline
\\path{{ast_ack5_self_contained/attempt02/}}, the archive, build report, archive execution
report and fresh cold-run report have SHA-256 values
\\par\\noindent\\texttt{{{zip_hash[:32]}}}\\newline\\texttt{{{zip_hash[32:]}}},
\\par\\noindent\\texttt{{{build_hash[:32]}}}\\newline\\texttt{{{build_hash[32:]}}},
\\par\\noindent\\texttt{{{execution_hash[:32]}}}\\newline\\texttt{{{execution_hash[32:]}}}
\\par\\noindent and
\\par\\noindent\\texttt{{{cold_hash[:32]}}}\\newline\\texttt{{{cold_hash[32:]}}}.
The package manifest, 299-test log and independent {audit_count} audit have
SHA-256 values
\\par\\noindent\\texttt{{{manifest_hash[:32]}}}\\newline\\texttt{{{manifest_hash[32:]}}},
\\par\\noindent\\texttt{{{suite_log_hash[:32]}}}\\newline\\texttt{{{suite_log_hash[32:]}}}
\\par\\noindent and
\\par\\noindent\\texttt{{{audit_hash[:32]}}}\\newline\\texttt{{{audit_hash[32:]}}}.
The builder and standalone runner hashes are
\\par\\noindent\\texttt{{{builder_hash[:32]}}}\\newline\\texttt{{{builder_hash[32:]}}}
\\par\\noindent and
\\par\\noindent\\texttt{{{runner_hash[:32]}}}\\newline\\texttt{{{runner_hash[32:]}}}.
The preserved attempt01 cold report has SHA-256
\\par\\noindent\\texttt{{{prior_hash[:32]}}}\\newline\\texttt{{{prior_hash[32:]}}}.
All {payload:,} payload bytes, hashes and CRCs pass independent reread. The
original path is a hidden mountpoint, not a data input; source-only portability,
ACK5 promotion and real-Agent execution are not claimed.

\\paragraph{{Data and source provenance.}} The machine-readable''')
    TEX.write_text(tex)

    zh = CHINESE.read_text()
    zh = zh.replace('版本：v0.54（2026-12-10）｜对应英文稿：CMU Working Paper v0.54',
                    '版本：v0.55（2026-12-10）｜对应英文稿：CMU Working Paper v0.55')
    zh = replace_once(zh,
        '该闭合不等于源码-only 自包含，候选仍未晋升。真实模型凭证',
        f'该闭合不等于源码-only 自包含，候选仍未晋升。v0.55 进一步把源码与声明冻结夹具封装为 **{members:,} 成员、{zip_bytes:,} bytes** 的单一 ZIP，首版新鲜运行 233 项、48 errors＋1 failure 保留后，attempt02 从实际 ZIP 空目录解包并独立物化完整冻结运行时，完成 **299/299、8/8 C 重编译、3/3 默认真实写入**，独立逐成员／CRC／哈希与冷证据审计 **{audit_count}** 通过；该结论仍不包含源码-only 或跨平台可移植性。真实模型凭证')
    zh = replace_once(zh,
        '索引化租约在 1,000、5,000、20,000 条时相对线性扫描的配对中位节省分别为',
        f'''**v0.55 单一源码＋声明夹具包的实际冷复现。** 新 ZIP 含 **{members:,} 个成员**：{payload:,} 个带路径、字节数和 SHA-256 的载荷及 1 个总账，其中包括原 233 成员源码 ZIP、**{fixtures:,}** 个冻结夹具文件（735,086,065 bytes）、夹具总账、独立运行器和 README。ZIP 为 **{zip_bytes:,} bytes**，SHA-256=`{zip_hash}`。封包前的凭证类文件路径预检为 0 命中，构建前后稳定版、ACK5、源码 ZIP 与 v0.54 三稿锚点不变。

首版包只把 233 个源码成员覆盖到空运行时，真实新鲜运行仅执行 **233 项，48 errors＋1 failure**；缺失的是配置、冻结结果、provenance 和仓库元数据。这证明“一个显式夹具链接＋历史冷树已有目录”不能替代完整的新环境运行时重建，首版失败终态保持不变。attempt02 改为先独立物化全部冻结运行时并逐文件核验，再覆盖 ACK5 源码。

独立驱动从 attempt02 ZIP 安全解包到空的外部目录，运行器只读取解包内容，不导入原项目模块；原绝对项目路径仅作挂载点，并在测试与探针期间被包内只读夹具树覆盖。新鲜完整运行时树上 8 个 C 默认路径零警告重编译，新进程全套 **299/299、{test_seconds} 秒**通过，随后 3 个默认路径真实写入全部符合预期；夹具前后哈希不变，正式矩阵新增写入为 0。独立审计直接重读 ZIP 全部 **{payload:,}** 个载荷的字节数、SHA-256 和 CRC，并复核冷树 C 源码／二进制、原始日志、终态报告和当前冻结锚点，最终 **{audit_count}** 通过。

这只证明声明的源码＋夹具数据闭包在记录的 Linux user-namespace／Python／GCC 条件下自包含可复现；原绝对路径仍需作为挂载点存在。它不证明源码-only 或跨平台可移植，不覆盖 v0.54 的 live adapter 失败，不证明时序问题已根治，也不晋升 ACK5 或增加真实 Agent 证据。

索引化租约在 1,000、5,000、20,000 条时相对线性扫描的配对中位节省分别为''')
    zh = replace_once(zh,
        '81/81＋32/32 审计不增加真实 Agent 证据，ACK2–ACK5 均未晋升。OCC 也会拒绝基线陈旧但语义兼容的写入。',
        f'81/81＋32/32 审计不增加真实 Agent 证据；v0.55 虽以单一 ZIP 闭合声明数据依赖并通过新鲜 299/299 与 {audit_count} 审计，仍依赖记录的绝对挂载点和 Linux namespace／GCC 工具链，不等于源码-only、跨平台可移植或时序问题根治，ACK2–ACK5 均未晋升。OCC 也会拒绝基线陈旧但语义兼容的写入。')
    zh = replace_once(zh,
        'T1 的四语言本地参考执行和 T2 的 18 条有效公共记录 replay',
        f'''v0.55 将上述声明闭包实际封装为 **{members:,} 成员**的单一 ZIP；首版 233 项、48 errors＋1 failure 保留后，attempt02 从该 ZIP 空目录解包并物化完整冻结运行时，完成 **299/299**、8 个 C 重编译和 3 个默认真实写入，独立全包字节／哈希／CRC 与冷证据审计 **{audit_count}** 通过。结论仅限声明数据闭包在记录工具链下的可复现性；源码-only、跨平台可移植、ACK5 晋升和真实 Agent 结果仍不成立。

T1 的四语言本地参考执行和 T2 的 18 条有效公共记录 replay''')
    zh = replace_once(zh,
        'v0.7–v0.54 的主要回填链为：',
        'v0.7–v0.55 的主要回填链为：')
    zh = replace_once(zh,
        '（仍未晋升，源码-only 不自包含，真实 Agent 空值）。旧 v0.4 中文稿已独立冻结，不与本版混用。',
        f'（仍未晋升，源码-only 不自包含，真实 Agent 空值）→ 单一 {members:,} 成员源码＋声明夹具 ZIP 的实际空目录解包、新鲜 299/299、8 个 C 重编译、3 个默认真实写入与 {audit_count} 独立全包审计（仅限记录工具链下的数据闭包自包含，真实 Agent 空值）。旧 v0.4 中文稿已独立冻结，不与本版混用。')
    provenance = f'''
- v0.55 ACK5 自包含源码＋声明夹具包：ZIP **{members:,} 成员／{zip_bytes:,} bytes**，SHA-256=`{zip_hash}`；总账=`{manifest_hash}`，build=`{build_hash}`，archive execution=`{execution_hash}`，新鲜 cold report=`{cold_hash}`，299 项日志=`{suite_log_hash}`。独立审计 **{audit_count}**=`{audit_hash}`，全部 {payload:,} 个载荷的字节数、SHA-256 与 CRC 逐读通过；builder=`{builder_hash}`，standalone runner=`{runner_hash}`。CMU v0.55 PDF=`{{{{PDF55}}}}`，TeX=`{{{{TEX55}}}}`；视觉报告=`{{{{VISUAL55}}}}`。v0.54 三稿回退副本保持冻结；ACK5 未晋升，真实 Agent 指标为空。
'''
    zh = replace_once(zh,
        '\nv0.7–v0.55 的主要回填链为：', provenance + '\nv0.7–v0.55 的主要回填链为：')
    CHINESE.write_text(zh)
    report = {
        'schema': 'ack5-v55-paper-update-v1', 'status': 'tex_and_chinese_updated_pending_pdf_visual_joint_audit',
        'updated_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
        'zip_sha256': zip_hash, 'independent_archive_audit': audit_count,
        'suite_seconds': test_seconds, 'tex_sha256_pending_build': sha(TEX),
        'chinese_sha256_pending_final_hashes': sha(CHINESE),
        'placeholders_pending': ['PDF55', 'TEX55', 'VISUAL55'],
        'ack5_promoted': False, 'real_agent_results': None,
    }
    (OUT / 'PAPER_UPDATE.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    raise SystemExit(main())
