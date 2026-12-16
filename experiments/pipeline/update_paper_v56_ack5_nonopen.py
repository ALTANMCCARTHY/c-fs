#!/usr/bin/env python3
"""Validated v0.55 -> v0.56 paper update for the ACK5 non-open robustness matrix."""
from pathlib import Path
from datetime import datetime, timedelta, timezone
import hashlib
import json

R = Path(__file__).resolve().parents[2]
E = R / 'experiments'
O = E / 'results/ast_ack5_nonopen_robustness'
TEX = R / 'paper/main.tex'
ZH = R / '论文初稿_零配合多Agent写时协调.md'
V55 = {
    TEX: 'a427b1b56919ee800813dce9d0d3d83106e5a027da8753f0e379eda2ce6f8bab',
    ZH: 'b88916901daee8779a1d26a3452a37e47a41c733c47b83c55e080f4defa7fec4',
    R / 'paper/main_v55.tex': 'a427b1b56919ee800813dce9d0d3d83106e5a027da8753f0e379eda2ce6f8bab',
    E / 'results/chinese_draft_v55.md': 'b88916901daee8779a1d26a3452a37e47a41c733c47b83c55e080f4defa7fec4',
    R / 'paper/main.pdf': 'cf048cf4db939bf8d89a39ab75c78f22c5e2fc38a5a20744c34b591f2cba3956',
}
RESULT_HASHES = {
    'preregistration': '16208d1100d63235ba2aa28d3ae49e9cd808c889eac46e724f21631a60063573',
    'preregistration_audit': 'ffc927bee78c89d30560cacab8bf057eafd107a11486f30d5660ef49f92cad3e',
    'static_preflight': '024c4f0c3325cfaf12147e6d1ee91fd4dbab190f18bc3721d85fe2f6a5254416',
    'raw': 'ee457518771400ddff76e58fc8e50ae68b593a86d5f3469141c2d58556ee2b19',
    'summary': '29924ea86d0c76af33cb73649a875f66995a80cf6a7900aa49c1017f9c36eb39',
    'independent_audit': 'f72681bdb5cfac334ee3f9591d72d76d5da5c02d65ff6bd2558aa5f29d8d90a9',
}
PATHS = {
    'preregistration': O / 'formal01/PREREGISTRATION.json',
    'preregistration_audit': O / 'formal01/PREREGISTRATION_AUDIT.json',
    'static_preflight': O / 'formal01/STATIC_PREFLIGHT.json',
    'raw': O / 'formal01/runs.jsonl',
    'summary': O / 'formal01/summary.json',
    'independent_audit': O / 'formal01/INDEPENDENT_AUDIT.json',
}


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise RuntimeError(f'{label}: expected one anchor, found {count}')
    return text.replace(old, new, 1)


for path, expected in V55.items():
    if sha(path) != expected:
        raise RuntimeError(f'v0.55 anchor mismatch: {path}: {sha(path)}')
for name, path in PATHS.items():
    if sha(path) != RESULT_HASHES[name]:
        raise RuntimeError(f'result hash mismatch: {name}')
summary = json.loads(PATHS['summary'].read_text())
audit = json.loads(PATHS['independent_audit'].read_text())
preaudit = json.loads(PATHS['preregistration_audit'].read_text())
assert summary['status'] == 'passed' and summary['raw_records'] == 320 and summary['real_gated_writes'] == 704
assert summary['checks_passed'] == summary['checks_total'] == 1626
assert summary['observed_ideal_errors']['ack4:missed_refusal'] == 72
assert summary['observed_ideal_errors']['ack4:false_refusal'] == 24
assert not any(k.startswith('ack5:') for k in summary['observed_ideal_errors'])
assert audit['status'] == 'passed' and audit['checks_passed'] == audit['checks_total'] == 4288
assert audit['artifact_files_rehashed'] == 5760 and audit['real_gated_writes'] == 0
assert preaudit['status'] == 'passed' and preaudit['checks_passed'] == preaudit['checks_total'] == 52
assert preaudit['fresh_static_differentials_completed'] and preaudit['real_gated_writes'] == 0

tex = TEX.read_text(encoding='utf-8')
tex = replace_once(tex,
    'Version 0.55 --- ACK5 source+fixture archive independently cold-reproduced; real-agent execution remains open',
    'Version 0.56 --- ACK5 non-open, alias, concurrency and TTL robustness independently audited; real-agent execution remains open',
    'version')
tex = replace_once(tex,
'''A 132,267-member source+fixture archive then passes a fresh 299/299 run and
39/39 audit; source-only self-containment remains false. ACK5-minus-ACK4 mean
timing is +1.897 ms with a fixed-scenario block-bootstrap interval [0.798,
2.891] ms, not population significance. ACK5 remains unpromoted.''',
'''A 132,267-member source+fixture archive then passes a fresh 299/299 run and
39/39 audit; source-only self-containment remains false. A paired 704-write
non-open/symlink/concurrent-close/TTL matrix adds 192 scored ACK5 decisions with
zero missed/false refusals and 4,288/4,288 independent checks; ACK4 retains its
preregistered 72 missed and 24 false refusals. ACK5-minus-ACK4 mean timing is
+1.897 ms with a fixed-scenario bootstrap interval [0.798, 2.891] ms, not
population significance. ACK5 remains unpromoted.''', 'abstract')

new_section = r'''
\paragraph{Paired ACK5 non-open, alias, concurrency and TTL robustness (v0.56).}
The preceding archive result says nothing about whether ACK5's new lexical
semantics survive the write and lease paths. A new paired matrix therefore keeps
the frozen MOA1 C gate unchanged and switches only the external ACK4/ACK5 differ.
Seed=2026121029 controls the schedule. Eight scored cases cover direct returns,
constant-key aliases, dynamic-key membership, transparent identity calls, their
body-only controls and parse failure. Single writes execute through
\code{pwrite}, \code{writev}, \code{pwritev} and \code{pwritev2}, with direct and
symbolic-link paths. Two-writer records use AB and BA close orders, one stale
OCC refusal and an explicit retry. TTL records distinguish early, pending-open
past expiry and late-open writes. No stable or historical non-open matrix is
rerun.

Before any formal gated write, 16/16 static preflight differentials and a 52/52
independent preregistration audit pass. Two 96-write development runs remain
outside the formal denominator: the first preserves 235/259 checks caused by a
collector that scanned only \path{rejects-*} while single/TTL evidence was correctly
written to \path{rejects/}; the corrected collector passes 259/259. The formal
matrix has 320 records and 704 real writes: 128 single, 384 concurrent-close and
192 TTL attempts. Each arm has 352 writes and 192 scored decisions; stale OCC
and late unleased writes are retained physically but are not mislabeled as AST
conflicts.

\begin{table}[t]
\centering
\caption{Paired ACK4/ACK5 robustness. Writes are per arm and include stale OCC
or unleased TTL phases. Each matrix contributes 64 scored decisions per arm;
denial counts include the eight parse-failure controls per matrix and arm.}
\label{tab:ack5-nonopen-robustness}
\scriptsize
\setlength{\tabcolsep}{3pt}
\begin{tabular}{lrrrrrrr}
\toprule
Matrix & ACK5 writes & Deny & Admit & ACK5 miss & ACK5 false & ACK4 miss & ACK4 false \\
\midrule
Single non-open/symlink & 64 & 40 & 24 & 0 & 0 & 24 & 8 \\
Concurrent close/retry & 192 & 40 & 24 & 0 & 0 & 24 & 8 \\
Early/pending/late TTL & 96 & 40 & 24 & 0 & 0 & 24 & 8 \\
\midrule
Total & 352 & 120 & 72 & 0 & 0 & 72 & 24 \\
\bottomrule
\end{tabular}
\end{table}

ACK5 has zero missed and zero false refusals over its 192 scored decisions;
ACK4 preserves the preregistered differential of 72 missed and 24 false refusals.
All 64 symbolic-link records resolve to the canonical target. Every concurrent
second initial close receives stale OCC \code{EAGAIN}; every pending write
finishes before expiry but closes after it and retains the open-time lease,
whereas every late open is unleased. Formal checks pass 1,626/1,626. A separate
auditor reconstructs the plan and outcome partitions, rereads 5,760 evidence
files and passes 4,288/4,288 checks with zero additional gated writes. These
are deterministic mechanism counts over eight selected cases and finite
schedules, not population accuracy, arbitrary-schedule liveness, hard-link
repair, ACK5 promotion or real-Agent evidence.

'''
tex = replace_once(tex, '\\subsection{Cross-process lifetime and optimistic commit}',
                   new_section + '\\subsection{Cross-process lifetime and optimistic commit}',
                   'new main section')
tex = replace_once(tex,
'''it does not establish source-only or cross-platform portability, repair the
timing caveat by construction, or add real-Agent evidence.''',
'''it does not establish source-only or cross-platform portability, repair the
timing caveat by construction, or add real-Agent evidence. The v0.56 paired
matrix covers only eight selected lexical cases, four non-open APIs, direct or
symbolic-link paths, AB/BA ordered closes and three TTL phases. Its 704 attempts
and zero ACK5 errors are deterministic counts, not independent-task accuracy or
significance estimates. ACK4's 72/24 differential errors concern the selected
boundary cases and do not retract its closed formal matrix. Stale OCC and late
unleased writes are excluded from conflict scoring; arbitrary schedules,
hard-link bypasses, automatic merging and real-Agent behavior remain open.''',
                   'limitations')
tex = replace_once(tex,
'''only the declared reproduction dependencies under the recorded toolchain.
ACK5 remains unpromoted and real-agent outcomes remain null.
A separate cross-owner audit''',
'''only the declared reproduction dependencies under the recorded toolchain.
A further paired matrix executes 704 real writes over non-open APIs,
symbolic-link aliases, ordered concurrent closes and TTL phases. ACK5 has zero
missed/false refusals over 192 scored decisions, while ACK4 retains 72 missed
and 24 false refusals; formal checks pass 1,626/1,626 and independent rereading
of 5,760 evidence files passes 4,288/4,288. This adds finite-path robustness,
not arbitrary-schedule or population-level generality. ACK5 remains unpromoted
and real-agent outcomes remain null.
A separate cross-owner audit''', 'conclusion')

ledger = r'''
\paragraph{ACK5 paired non-open robustness.} Under
\path{experiments/results/ast_ack5_nonopen_robustness/formal01/}, the
preregistration, independent 52/52 authorization, 320-record raw JSONL, summary
and independent 4,288/4,288 audit have SHA-256 values
\par\noindent\texttt{16208d1100d63235ba2aa28d3ae49e9c}\newline\texttt{d808c889eac46e724f21631a60063573},
\par\noindent\texttt{ffc927bee78c89d30560cacab8bf057e}\newline\texttt{afd107a11486f30d5660ef49f92cad3e},
\par\noindent\texttt{ee457518771400ddff76e58fc8e50ae6}\newline\texttt{8b593a86d5f3469141c2d58556ee2b19},
\par\noindent\texttt{29924ea86d0c76af33cb73649a875f66}\newline\texttt{995a80cf6a7900aa49c1017f9c36eb39}
\par\noindent and
\par\noindent\texttt{f72681bdb5cfac334ee3f9591d72d76d}\newline\texttt{5da5c02d65ff6bd2558aa5f29d8d90a9}.
The runner and independent auditor hashes are
\par\noindent\texttt{62bafa4022bf40ed64d84f6be3c291e9}\newline\texttt{ef48c65d21c03b228fc077d3069f1f52}
\par\noindent and
\par\noindent\texttt{64f897385faad02dc1d86de66fde0e539e}\newline\texttt{84f8be333595d9c21d4382d9b4bdbe}.
The preserved development01 raw and failure-analysis hashes are
\par\noindent\texttt{cd1253b5e5d2ed10af1dd201f431ff47}\newline\texttt{20752da1c544588966160b434ab30bdc}
\par\noindent and
\par\noindent\texttt{88f021ea08fbf6f336ef207ce12d49b3}\newline\texttt{1829e9e1a188a53684cb927cc642f9ef}.
Development02 passes 259/259 but is excluded from formal counts. The frozen
MOA1 C and SO hashes are \texttt{bb86f5765a3424b030171759cb7bb1dd57eadb4afec21c37c1330dae34b527f6}
and \texttt{46cd5a492c28ce07459b2ed79e9079356984ffbdb77eb73a06151125f7d215bc}.
ACK5 and the stable default are unchanged and unpromoted; the audit adds zero
writes and all real-Agent metrics remain null.

'''
tex = replace_once(tex, '\\paragraph{Data and source provenance.}', ledger + '\\paragraph{Data and source provenance.}', 'ledger')
TEX.write_text(tex, encoding='utf-8')

zh = ZH.read_text(encoding='utf-8')
zh = replace_once(zh,
    '版本：v0.55（2026-12-10）｜对应英文稿：CMU Working Paper v0.55',
    '版本：v0.56（2026-12-10）｜对应英文稿：CMU Working Paper v0.56', 'zh version')
zh = replace_once(zh, '真实模型凭证、容器运行时和 T3 第二框架仍未解锁。',
'''v0.56 新增 **320 条记录、704 次真实写入**的 ACK4／ACK5 非 open 配对矩阵，覆盖四种 pwrite／vectored API、direct／符号链接、AB／BA 并发 close 与 early／pending／late TTL；每臂 192 个计分决策中，ACK5 漏拒／误拒均为 0，ACK4 保留预注册的 72 次漏拒与 24 次误拒。独立预注册授权 **52/52**、正式检查 **1626/1626**、独立证据审计 **4288/4288** 通过，审计重读 **5,760** 个文件且不新增写入；这些仍是八类案例与有限调度的机制计数，不是总体显著性或真实 Agent 结果。真实模型凭证、容器运行时和 T3 第二框架仍未解锁。''', 'zh abstract')

zh_section = '''
**v0.56 新增 ACK5 非 open、别名、并发与 TTL 配对稳健性。** 冻结 MOA1 C 门禁和稳定默认不变，只切换外部 ACK4／ACK5 差分器，固定 seed=`2026121029`。八类计分案例覆盖直接返回、常量 key 别名、动态 key 成员、透明 identity 调用、body-only 对照和 parse failure；单次写入覆盖 `pwrite/writev/pwritev/pwritev2` 与 direct／符号链接，双写者覆盖 AB／BA close 顺序、一次 stale OCC 与显式 retry，TTL 覆盖 early、open 后等待跨 expiry 的 pending 和 expiry 后新 open 的 late。不重跑稳定版、历史非 open 矩阵或 ACK5 正式 1,800 次矩阵。

正式写入前，16/16 静态预检与独立预注册审计 **52/52** 通过。两轮各 96 次开发写入不进入正式分母：首轮保留 **235/259**，根因是收集器只扫描 `rejects-*`，而 single／TTL 的拒绝证据实际已正确写入 `rejects/`；只修收集器后为 **259/259**，未改 C 门禁或候选。正式矩阵共 **320 条记录、704 次真实写入**，其中 single／concurrent／TTL 分别为 128／384／192 次。每臂 352 次写入、192 个计分决策；stale OCC 和 late 无租约写入保留在物理分账，但不冒充 AST 冲突。

| 矩阵 | 每臂 ACK5 写入 | ACK5 应拒 | ACK5 放行 | ACK5 漏拒 | ACK5 误拒 | ACK4 漏拒 | ACK4 误拒 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 单次非 open／符号链接 | 64 | 40 | 24 | 0 | 0 | 24 | 8 |
| 并发 close／retry | 192 | 40 | 24 | 0 | 0 | 24 | 8 |
| early／pending／late TTL | 96 | 40 | 24 | 0 | 0 | 24 | 8 |
| 合计 | 352 | 120 | 72 | 0 | 0 | 72 | 24 |

每个矩阵每臂有 64 个计分决策，应拒数包含该矩阵每臂 8 个 parse fail-closed 对照。ACK5 在全部 192 个计分决策中漏拒／误拒均为 0；ACK4 保留预注册的 **72 次漏拒、24 次误拒**。64 条符号链接记录均指向 canonical target；所有并发 second initial close 均得到 stale OCC `EAGAIN`；所有 pending 均在 expiry 前完成写入、expiry 后 close 并保留 open-time lease，late 则确为无租约写入。正式检查 **1626/1626** 通过；独立审计重建计划与结果分账、重读 **5,760** 个证据文件并通过 **4288/4288**，新增门禁写入为 0。结论仅限八类选定案例和有限调度，不是总体准确率、统计显著性、任意调度活性、硬链接修复、ACK5 晋升或真实 Agent 证据。

'''
zh = replace_once(zh,
    '这只证明声明的源码＋夹具数据闭包在记录的 Linux user-namespace／Python／GCC 条件下自包含可复现；原绝对路径仍需作为挂载点存在。它不证明源码-only 或跨平台可移植，不覆盖 v0.54 的 live adapter 失败，不证明时序问题已根治，也不晋升 ACK5 或增加真实 Agent 证据。',
    '这只证明声明的源码＋夹具数据闭包在记录的 Linux user-namespace／Python／GCC 条件下自包含可复现；原绝对路径仍需作为挂载点存在。它不证明源码-only 或跨平台可移植，不覆盖 v0.54 的 live adapter 失败，不证明时序问题已根治，也不晋升 ACK5 或增加真实 Agent 证据。\n\n' + zh_section,
    'zh main section')
zh = replace_once(zh, 'ACK2–ACK5 均未晋升。OCC 也会拒绝基线陈旧但语义兼容的写入。',
'''ACK2–ACK5 均未晋升。v0.56 的 704 次尝试只覆盖八类案例、四种非 open API、direct／符号链接、AB／BA 顺序 close 与三类 TTL 相位；零 ACK5 错误是确定性机制计数，不是独立任务准确率或显著性。ACK4 的 72／24 差分错误只针对这些边界案例，不回撤其既有正式矩阵。stale OCC 与 late 无租约写入不计入冲突评分，任意调度、硬链接、自动合并和真实 Agent 行为仍未覆盖。OCC 也会拒绝基线陈旧但语义兼容的写入。''', 'zh limitations')
zh = replace_once(zh,
'''v0.55 将上述声明闭包实际封装为 **132,267 成员**的单一 ZIP；首版 233 项、48 errors＋1 failure 保留后，attempt02 从该 ZIP 空目录解包并物化完整冻结运行时，完成 **299/299**、8 个 C 重编译和 3 个默认真实写入，独立全包字节／哈希／CRC 与冷证据审计 **39/39** 通过。结论仅限声明数据闭包在记录工具链下的可复现性；源码-only、跨平台可移植、ACK5 晋升和真实 Agent 结果仍不成立。''',
'''v0.55 将上述声明闭包实际封装为 **132,267 成员**的单一 ZIP；首版 233 项、48 errors＋1 failure 保留后，attempt02 从该 ZIP 空目录解包并物化完整冻结运行时，完成 **299/299**、8 个 C 重编译和 3 个默认真实写入，独立全包字节／哈希／CRC 与冷证据审计 **39/39** 通过。结论仅限声明数据闭包在记录工具链下的可复现性；源码-only、跨平台可移植、ACK5 晋升和真实 Agent 结果仍不成立。

v0.56 进一步执行 **704 次配对真实写入**，把 ACK5 特有语义放入非 open API、符号链接、顺序并发 close 与 TTL。ACK5 在 192 个计分决策中零漏拒／零误拒，ACK4 保留 72 次漏拒和 24 次误拒；正式检查 **1626/1626**、独立重读 5,760 个文件的 **4288/4288** 审计通过。它只增加有限路径稳健性，不构成任意调度或总体层面的推广；ACK5 未晋升，真实 Agent 结果仍为空。''', 'zh conclusion')

zh_ledger = '''
- v0.56 ACK5 非 open 配对稳健性：预注册 SHA-256=`16208d1100d63235ba2aa28d3ae49e9cd808c889eac46e724f21631a60063573`，独立 52/52 授权=`ffc927bee78c89d30560cacab8bf057eafd107a11486f30d5660ef49f92cad3e`，320 条 raw=`ee457518771400ddff76e58fc8e50ae68b593a86d5f3469141c2d58556ee2b19`，summary=`29924ea86d0c76af33cb73649a875f66995a80cf6a7900aa49c1017f9c36eb39`，独立 **4288/4288** 审计=`f72681bdb5cfac334ee3f9591d72d76d5da5c02d65ff6bd2558aa5f29d8d90a9`。runner=`62bafa4022bf40ed64d84f6be3c291e9ef48c65d21c03b228fc077d3069f1f52`，审计器=`64f897385faad02dc1d86de66fde0e539e84f8be333595d9c21d4382d9b4bdbe`；开发首轮 raw=`cd1253b5e5d2ed10af1dd201f431ff4720752da1c544588966160b434ab30bdc`，失败分析=`88f021ea08fbf6f336ef207ce12d49b31829e9e1a188a53684cb927cc642f9ef`，修正后 259/259 开发轮不进入正式计数。冻结 MOA1 C／SO=`bb86f5765a3424b030171759cb7bb1dd57eadb4afec21c37c1330dae34b527f6`／`46cd5a492c28ce07459b2ed79e9079356984ffbdb77eb73a06151125f7d215bc`。稳定默认与 ACK5 未改、未晋升，审计新增写入为 0，真实 Agent 全部指标为空。

'''
zh = replace_once(zh, 'v0.7–v0.55 的主要回填链为：', zh_ledger + 'v0.7–v0.56 的主要回填链为：', 'zh ledger')
zh = replace_once(zh, '真实 Agent 空值）。旧 v0.4 中文稿已独立冻结，不与本版混用。',
'''真实 Agent 空值）→ 八类 ACK5 边界语义的非 open／符号链接／并发 close／TTL 配对矩阵、704 次真实写入、每臂 192 个计分决策、ACK5 零漏拒／零误拒、ACK4 72／24 差分错误、52/52 预注册授权、1626/1626 正式检查、4288/4288 独立审计与 5,760 个证据文件重读（有限机制计数，未晋升，真实 Agent 空值）。旧 v0.4 中文稿已独立冻结，不与本版混用。''', 'zh chain')
ZH.write_text(zh, encoding='utf-8')

required_tex = ['Version 0.56', 'Paired ACK5 non-open', '704 real writes', '4,288/4,288', '5,760 evidence files']
required_zh = ['版本：v0.56', '704 次真实写入', '4288/4288', '5,760', 'ACK4 保留预注册的 **72 次漏拒、24 次误拒**']
assert all(x in TEX.read_text(encoding='utf-8') for x in required_tex)
assert all(x in ZH.read_text(encoding='utf-8') for x in required_zh)
report = {
    'schema': 'paper-v56-prebuild-update-v1',
    'created_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
    'status': 'prebuild_text_update_passed', 'version': 'v0.56',
    'v55_anchors': {str(p): h for p, h in V55.items()},
    'result_hashes': RESULT_HASHES,
    'new_tex_sha256': sha(TEX), 'new_chinese_sha256': sha(ZH),
    'ack5_promoted': False, 'stable_default_modified': False,
    'real_agent': {'execution_ready': False, 'cir': None, 'delta': None, 'pi': None, 'pi_obs': None},
}
path = O / 'formal01/PAPER_UPDATE_PREBUILD.json'
path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
print(json.dumps({'status': report['status'], 'tex_sha256': report['new_tex_sha256'],
                  'chinese_sha256': report['new_chinese_sha256'],
                  'report': str(path), 'report_sha256': sha(path)}, ensure_ascii=False, indent=2))
