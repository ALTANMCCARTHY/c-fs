#!/usr/bin/env python3
"""Validated v0.56 -> v0.57 update after formal and independent audits."""
from pathlib import Path
from datetime import datetime, timedelta, timezone
import hashlib
import json

R = Path(__file__).resolve().parents[2]
E = R / 'experiments'
O = E / 'results/ast_ack5_adversarial_scale'
F = O / 'formal02'
TEX = R / 'paper/main.tex'
ZH = R / '论文初稿_零配合多Agent写时协调.md'
V56 = {
    TEX: '6e5f2381578cadba81ee0c97efeb58ad9da401983e14e0d053879572eeea6b3d',
    ZH: '97892b639e499d5ad4605e65462b34aa1fbf9fbc77d44e90137abe1226061ced',
    R / 'paper/main.pdf': '3a968e919b96aaedb7dca45bbb7677e2f77bb7f24fe20643b27642bf4589f542',
    R / 'paper/main_v56.tex': '6e5f2381578cadba81ee0c97efeb58ad9da401983e14e0d053879572eeea6b3d',
    R / 'paper/main_v56.pdf': '3a968e919b96aaedb7dca45bbb7677e2f77bb7f24fe20643b27642bf4589f542',
    E / 'results/chinese_draft_v56.md': '97892b639e499d5ad4605e65462b34aa1fbf9fbc77d44e90137abe1226061ced',
}
PATHS = {'preregistration': F / 'PREREGISTRATION.json', 'preregistration_audit': F / 'PREREGISTRATION_AUDIT.json',
         'static_preflight': F / 'STATIC_PREFLIGHT.json', 'raw': F / 'runs.jsonl', 'summary': F / 'summary.json',
         'independent_audit': F / 'INDEPENDENT_AUDIT.json', 'overlap_analysis': F / 'OVERLAP_TIMING_ANALYSIS.json'}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise RuntimeError(f'{label}: expected one anchor, found {count}')
    return text.replace(old, new, 1)


for path, expected in V56.items():
    if sha(path) != expected:
        raise RuntimeError(f'v0.56 anchor mismatch: {path}: {sha(path)}')
summary = json.loads(PATHS['summary'].read_text(encoding='utf-8'))
audit = json.loads(PATHS['independent_audit'].read_text(encoding='utf-8'))
preaudit = json.loads(PATHS['preregistration_audit'].read_text(encoding='utf-8'))
overlap = json.loads(PATHS['overlap_analysis'].read_text(encoding='utf-8'))
assert summary['status'] == 'passed' and summary['raw_records'] == 768 and summary['real_gated_writes'] == 4224
assert summary['checks_passed'] == summary['checks_total'] == 3851
assert summary['observed_ideal_errors']['ack4:missed_refusal'] == 144
assert summary['observed_ideal_errors']['ack4:false_refusal'] == 48
assert not any(k.startswith('ack5:') for k in summary['observed_ideal_errors'])
assert audit['status'] == 'passed' and audit['checks_passed'] == audit['checks_total'] == 13516
assert audit['real_gated_writes'] == 0
assert preaudit['status'] == 'passed' and preaudit['checks_passed'] == preaudit['checks_total'] == 60
assert preaudit['fresh_static_differentials_completed'] and preaudit['real_gated_writes'] == 0
assert overlap['raw_runs_sha256'] == sha(PATHS['raw']) and overlap['real_gated_writes_added'] == 0
H = {name: sha(path) for name, path in PATHS.items()}
ART = audit['artifact_files_rehashed']
OVERLAP = overlap['observed_interval_intersections']
WINDOWS = overlap['required_partial_peer_windows']

tex = TEX.read_text(encoding='utf-8')
tex = replace_once(tex,
    'Version 0.56 --- ACK5 non-open, alias, concurrency and TTL robustness independently audited; real-agent execution remains open',
    'Version 0.57 --- ACK5 adversarial interleavings and lease-scale robustness independently audited; real-agent execution remains open',
    'version')
tex = replace_once(tex,
'''A paired 704-write non-open/alias/concurrency/TTL matrix yields
zero ACK5 missed/false refusals over 192 scored decisions and 4,288/4,288
independent checks; ACK4 retains 72/24 corresponding errors.''',
'''A paired 704-write non-open/alias/concurrency/TTL matrix yields
zero ACK5 missed/false refusals over 192 scored decisions and 4,288/4,288
independent checks; ACK4 retains 72/24 corresponding errors. A 4,224-write
staggered-open/lease-scale matrix adds zero ACK5 missed/false refusals over 384
scored decisions and 13,516/13,516 independent checks; ACK4 retains 144/48
corresponding errors.''', 'abstract')

new_section = r'''
\paragraph{Adversarial ACK5 interleavings and lease-scale interaction (v0.57).}
The preceding ordered-close matrix says nothing about partially overlapping
write phases or lease-union size. Seed=2026121030 controls a new paired matrix
using the frozen staggered-open schedule constructors, the same eight lexical
cases and four non-open APIs, and only the external ACK4/ACK5 differ as the arm
variable. Fresh-chain permits later initial opens after commits;
preopen/reverse-retry holds all initial opens before any close. Three and four
writers are both tested. Each close is dispatched concurrently with a peer's
final chunk, and only the last explicit retry carries the scored lexical edit.
Same-target active lease rows number 1, 16 or 64; unrelated symbols precede the
\code{api} claim so the tested claim is at the union tail. Historical raw
outcomes are not rerun or imported.

Two prewrite driver failures remain frozen: development01 omitted removal of the
constant-key assignment, and formal01 omitted the parse-error after-image's
trailing newline. Both stop before any gated write. Corrected development02
executes 32 writes with 51/51 checks and is excluded from formal counts.
Formal02 then passes 16/16 static differentials and a 60/60 independent
preregistration audit before executing 768 records and 4,224 real writes. Each
arm contributes 2,112 writes and 384 scored decisions; 768 stale OCC outcomes
per arm remain physical evidence but are excluded from AST conflict scoring.
The audit chain also preserves a mistaken path/owner-column edit, a tuple-key
serialization failure and the resulting 12748/13516 report. An explicit
five-column lease-schema reread corrects only the auditor; neither raw records
nor summary results change.

Each lease scale independently contributes 704 writes and 128 scored decisions
per arm, with ACK4's 48 missed and 16 false refusals repeated at each scale.
ACK5 has zero missed/false refusals throughout. Formal checks pass
3,851/3,851. The independent auditor reconstructs all plans and schedules,
rereads @ART@ evidence files and passes 13,516/13,516 checks without adding a
gated write.

\begin{table}[!ht]
\centering
\caption{ACK5 adversarial schedules and lease-scale interaction. Writes and
scored decisions are per arm. Denials include parse-failure controls; ACK4
errors are preregistered differential outcomes, not infrastructure failures.}
\label{tab:ack5-adversarial-scale}
\scriptsize
\setlength{\tabcolsep}{2.6pt}
\begin{tabular}{llrrrrrrr}
\toprule
Schedule & Writers & Writes & Deny & Admit & ACK5 miss & ACK5 false & ACK4 miss & ACK4 false \\
\midrule
Fresh chain & 3 & 384 & 60 & 36 & 0 & 0 & 36 & 12 \\
Fresh chain & 4 & 576 & 60 & 36 & 0 & 0 & 36 & 12 \\
Preopen/reverse retry & 3 & 480 & 60 & 36 & 0 & 0 & 36 & 12 \\
Preopen/reverse retry & 4 & 672 & 60 & 36 & 0 & 0 & 36 & 12 \\
\midrule
Total & 3/4 & 2,112 & 240 & 144 & 0 & 0 & 144 & 48 \\
\bottomrule
\end{tabular}
\end{table}

Required partial-peer windows and concurrent dispatch are checked
in every record. A separate raw-only analysis finds @OVERLAP@/@WINDOWS@ closed-
interval intersections between writer-reported close and peer final-chunk
timestamps; this is descriptive observed overlap, not instruction-level
simultaneity or a causal timing estimate. These deterministic counts do not
establish arbitrary-schedule liveness, population accuracy, ACK5 promotion or
real-Agent effectiveness.

'''.replace('@ART@', f'{ART:,}').replace('@OVERLAP@', f'{OVERLAP:,}').replace('@WINDOWS@', f'{WINDOWS:,}')
tex = replace_once(tex, '\\subsection{Cross-process lifetime and optimistic commit}',
                   new_section + '\\subsection{Cross-process lifetime and optimistic commit}', 'main section')
tex = replace_once(tex,
'''hard-link bypasses, automatic merging and real-Agent behavior remain open.''',
'''hard-link bypasses, automatic merging and real-Agent behavior remain open.
The v0.57 adversarial matrix covers only eight selected lexical cases, two
finite schedule families, three/four writers, four APIs and 1/16/64 lease rows.
Its 4,224 attempts and zero ACK5 errors are deterministic counts, not a random
task sample or a proof of starvation freedom. The timestamp intersections are
posthoc closed-interval observations, not instruction-level simultaneity.
Scale strata share the frozen linear union gate and do not claim a new indexed
C implementation. Arbitrary schedules, hard links, automatic merging and
real-Agent behavior remain open.''', 'limitations')
tex = replace_once(tex,
'''not arbitrary-schedule or population-level generality. ACK5 remains unpromoted
and real-agent outcomes remain null.''',
'''not arbitrary-schedule or population-level generality. A further adversarial
matrix executes 4,224 real writes over staggered opens, chunked writes, OCC
retries and three lease scales. ACK5 has zero missed/false refusals over 384
scored decisions, while ACK4 retains 144 missed and 48 false refusals; formal
checks pass 3,851/3,851 and independent rereading passes 13,516/13,516. The
observed timing intersections are reported separately from required schedule
windows. ACK5 remains unpromoted and real-agent outcomes remain null.''', 'conclusion')


def lh(value: str) -> str:
    return '\\par\\noindent\\texttt{' + value[:32] + '}\\newline\\texttt{' + value[32:] + '}'


ledger = r'''
\paragraph{ACK5 adversarial schedule and lease-scale robustness.} Under
\path{experiments/results/ast_ack5_adversarial_scale/formal02/}, the
preregistration, independent 60/60 authorization, 768-record raw JSONL,
summary and independent 13,516/13,516 audit have SHA-256 values
@PRE@,
@PREAUDIT@,
@RAW@,
@SUMMARY@
@AUDIT@.
The runner, independent auditor and raw-only timing analysis hashes are
@RUNNER@,
@AUDITOR@
@OVERLAPHASH@.
The preserved development01 and formal01 prewrite failure snapshots have zero
gated writes; corrected development02 executes 32 writes with 51/51 checks and
is excluded from formal counts. The frozen MOA1 C/SO, ACK4, ACK5 and stable
default remain unchanged. ACK5 is unpromoted, the audit adds zero writes and
all real-Agent metrics remain null.

'''
for marker, value in {'@PRE@': lh(H['preregistration']), '@PREAUDIT@': lh(H['preregistration_audit']),
                      '@RAW@': lh(H['raw']), '@SUMMARY@': lh(H['summary']), '@AUDIT@': lh(H['independent_audit']),
                      '@RUNNER@': lh(sha(E / 'pipeline/ast_ack5_adversarial_scale.py')),
                      '@AUDITOR@': lh(sha(E / 'pipeline/ast_ack5_adversarial_scale_audit.py')),
                      '@OVERLAPHASH@': lh(H['overlap_analysis'])}.items():
    ledger = ledger.replace(marker, value)
tex = replace_once(tex, '\\paragraph{Data and source provenance.}', ledger + '\\paragraph{Data and source provenance.}', 'ledger')
# Keep the English update in memory until every Chinese anchor also succeeds.
zh = ZH.read_text(encoding='utf-8')
zh = replace_once(zh, '版本：v0.56（2026-12-10）｜对应英文稿：CMU Working Paper v0.56',
                  '版本：v0.57（2026-12-10）｜对应英文稿：CMU Working Paper v0.57', 'zh version')
zh = replace_once(zh, '真实模型凭证、容器运行时和 T3 第二框架仍未解锁。',
'''v0.57 新增 **768 条记录、4,224 次真实写入**的 ACK4／ACK5 对抗交叉调度与租约规模矩阵，覆盖非同步 open、分块写入、OCC 重试、3／4 写者、四种非 open API 和 1／16／64 租约行；每臂 384 个计分决策中，ACK5 漏拒／误拒均为 0，ACK4 保留预注册的 144 次漏拒与 48 次误拒。独立预注册 **60/60**、正式检查 **3851/3851**、独立证据审计 **13516/13516** 通过。真实模型凭证、容器运行时和 T3 第二框架仍未解锁。''', 'zh abstract')

zh_section = f'''
**v0.57 新增 ACK5 对抗交叉调度与租约规模交互。** 固定 seed=`2026121030`，冻结 MOA1 C、稳定默认和历史 raw，只切换外部 ACK4／ACK5 差分器。fresh-chain 允许提交后新 open，preopen/reverse-retry 在任何 close 前完成全部初始 open；3／4 写者均覆盖，每个 close 与对端最后一个分块并发派发，只有最后一个显式 retry 携带计分词法变更。1／16／64 条同目标活动租约行把无关符号放在前、`api` 放在并集尾部；四种真实非 open API 与八类 ACK5 边界案例完整交叉。历史普通控制门结果不被重跑或冒认为本轮新结果。

development01 漏删常量 key 赋值、formal01 漏掉 parse-error after-image 末尾换行，两次均在 **0 次门禁写入** 时停止并保留驱动快照。修正后的 development02 实际执行 **32 次写入、51/51** 检查通过，不计入正式分母。formal02 的 16/16 静态预检和独立预注册 **60/60** 先于正式写入。正式矩阵共 **768 条记录、4,224 次真实写入**；每臂 **2,112 次写入、384 个计分决策**，每臂 768 个 stale OCC `EAGAIN` 只进入物理分账。审计链另保留一次错误的 path／owner 列修改、一次 tuple-key 序列化失败及其导致的 **12748/13516** 报告；最终按显式五列租约 schema 只修审计器重读，raw 与 summary 均未改。

| 调度 | 写者 | 每臂写入 | ACK5 应拒 | ACK5 放行 | ACK5 漏拒 | ACK5 误拒 | ACK4 漏拒 | ACK4 误拒 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| fresh-chain | 3 | 384 | 60 | 36 | 0 | 0 | 36 | 12 |
| fresh-chain | 4 | 576 | 60 | 36 | 0 | 0 | 36 | 12 |
| preopen／reverse retry | 3 | 480 | 60 | 36 | 0 | 0 | 36 | 12 |
| preopen／reverse retry | 4 | 672 | 60 | 36 | 0 | 0 | 36 | 12 |
| 合计 | 3／4 | 2,112 | 240 | 144 | 0 | 0 | 144 | 48 |

每个租约规模在每臂均独立贡献 **704 次写入、128 个计分决策**，ACK4 在每一层均为 48 次漏拒、16 次误拒，ACK5 均为 0／0。正式检查 **3851/3851** 通过；独立审计重建全部计划和调度，重读 **{ART:,}** 个证据文件并通过 **13516/13516**，新增门禁写入为 0。raw-only 时间戳分析观察到 **{OVERLAP:,}/{WINDOWS:,}** 个 close／对端末块闭区间相交；这只是描述性重叠，不是指令级同时执行或因果耗时估计。结论不支持任意调度活性、总体准确率、ACK5 晋升或真实 Agent 效果。

'''
zh = replace_once(zh,
'每个矩阵每臂有 64 个计分决策，应拒数包含该矩阵每臂 8 个 parse fail-closed 对照。ACK5 在全部 192 个计分决策中漏拒／误拒均为 0；ACK4 保留预注册的 **72 次漏拒、24 次误拒**。64 条符号链接记录均指向 canonical target；所有并发 second initial close 均得到 stale OCC `EAGAIN`；所有 pending 均在 expiry 前完成写入、expiry 后 close 并保留 open-time lease，late 则确为无租约写入。正式检查 **1626/1626** 通过；独立审计重建计划与结果分账、重读 **5,760** 个证据文件并通过 **4288/4288**，新增门禁写入为 0。结论仅限八类选定案例和有限调度，不是总体准确率、统计显著性、任意调度活性、硬链接修复、ACK5 晋升或真实 Agent 证据。',
'每个矩阵每臂有 64 个计分决策，应拒数包含该矩阵每臂 8 个 parse fail-closed 对照。ACK5 在全部 192 个计分决策中漏拒／误拒均为 0；ACK4 保留预注册的 **72 次漏拒、24 次误拒**。64 条符号链接记录均指向 canonical target；所有并发 second initial close 均得到 stale OCC `EAGAIN`；所有 pending 均在 expiry 前完成写入、expiry 后 close 并保留 open-time lease，late 则确为无租约写入。正式检查 **1626/1626** 通过；独立审计重建计划与结果分账、重读 **5,760** 个证据文件并通过 **4288/4288**，新增门禁写入为 0。结论仅限八类选定案例和有限调度，不是总体准确率、统计显著性、任意调度活性、硬链接修复、ACK5 晋升或真实 Agent 证据。\n\n' + zh_section,
'zh main section')
zh = replace_once(zh, 'stale OCC 与 late 无租约写入不计入冲突评分，任意调度、硬链接、自动合并和真实 Agent 行为仍未覆盖。',
'''stale OCC 与 late 无租约写入不计入冲突评分，任意调度、硬链接、自动合并和真实 Agent 行为仍未覆盖。v0.57 只覆盖八类案例、两类有限调度、3／4 写者、四种 API 和 1／16／64 租约行；4,224 次尝试与零 ACK5 错误是确定性机制计数，不是随机任务样本或免饥饿证明。时间戳闭区间相交不等于指令级同时执行，规模层也不宣称新的 C 索引实现。''', 'zh limitations')
zh = replace_once(zh, '它只增加有限路径稳健性，不构成任意调度或总体层面的推广；ACK5 未晋升，真实 Agent 结果仍为空。',
'''它只增加有限路径稳健性，不构成任意调度或总体层面的推广；ACK5 未晋升，真实 Agent 结果仍为空。

v0.57 再执行 **4,224 次真实写入**，把 ACK5 特有语义放入非同步 open、分块写入、OCC 重试和三层租约规模。ACK5 在 384 个计分决策中零漏拒／零误拒，ACK4 保留 144 次漏拒和 48 次误拒；正式检查 **3851/3851**、独立 **13516/13516** 审计通过。调度必需窗口与实际时间戳相交分开报告；ACK5 未晋升，真实 Agent 结果仍为空。''', 'zh conclusion')

zh_ledger = f'''
- v0.57 ACK5 对抗交叉调度与租约规模：预注册=`{H['preregistration']}`，独立 60/60 授权=`{H['preregistration_audit']}`，768 条 raw=`{H['raw']}`，summary=`{H['summary']}`，独立 **13516/13516** 审计=`{H['independent_audit']}`，raw-only 重叠／耗时分析=`{H['overlap_analysis']}`。runner=`{sha(E / 'pipeline/ast_ack5_adversarial_scale.py')}`，审计器=`{sha(E / 'pipeline/ast_ack5_adversarial_scale_audit.py')}`。development01 与 formal01 的预写入失败快照均保留且为 0 次门禁写入，development02 的 32 次写入不进入正式分母。MOA1 C／SO、ACK4、ACK5 与稳定默认未改，ACK5 未晋升，真实 Agent 全部为空。本版机器锚点：CMU PDF=`{{{{PDF57}}}}`，TeX=`{{{{TEX57}}}}`，视觉报告=`{{{{VISUAL57}}}}`。

'''
zh = replace_once(zh, 'v0.7–v0.56 的主要回填链为：', zh_ledger + 'v0.7–v0.57 的主要回填链为：', 'zh ledger')
zh = replace_once(zh, '真实 Agent 空值）。旧 v0.4 中文稿已独立冻结，不与本版混用。',
'''真实 Agent 空值）→ ACK5 对抗交叉调度×1／16／64 租约规模、768 条记录、4,224 次真实写入、每臂 384 个计分决策、ACK5 零漏拒／零误拒、ACK4 144／48 差分错误、60/60 预注册、3851/3851 正式检查、13516/13516 独立审计与实际时间戳重叠分账（有限机制计数，未晋升，真实 Agent 空值）。旧 v0.4 中文稿已独立冻结，不与本版混用。''', 'zh chain')
required_tex = ['Version 0.57', 'Adversarial ACK5 interleavings', '4,224 real writes', '13,516/13,516', f'{ART:,} evidence files']
required_zh = ['版本：v0.57', '4,224 次真实写入', '13516/13516', 'ACK4 保留预注册的 144 次漏拒与 48 次误拒']
assert all(x in tex for x in required_tex)
assert all(x in zh for x in required_zh)
TEX.write_text(tex, encoding='utf-8')
ZH.write_text(zh, encoding='utf-8')
report = {'schema': 'paper-v57-prebuild-update-v1',
          'created_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
          'status': 'prebuild_text_update_passed', 'version': 'v0.57',
          'v56_anchors': {str(p): h for p, h in V56.items()}, 'result_hashes': H,
          'new_tex_sha256': sha(TEX), 'new_chinese_sha256': sha(ZH),
          'ack5_promoted': False, 'stable_default_modified': False,
          'real_agent': {'execution_ready': False, 'cir': None, 'delta': None, 'pi': None, 'pi_obs': None}}
path = F / 'PAPER_UPDATE_PREBUILD.json'
path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
print(json.dumps({'status': report['status'], 'tex_sha256': report['new_tex_sha256'],
                  'chinese_sha256': report['new_chinese_sha256'], 'report': str(path),
                  'report_sha256': sha(path)}, ensure_ascii=False, indent=2))
