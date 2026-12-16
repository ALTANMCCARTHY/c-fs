#!/usr/bin/env python3
"""Validated v0.57 -> v0.58 update after formal barrier and independent audits."""
from pathlib import Path
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json

R = Path(__file__).resolve().parents[2]
E = R / 'experiments'
O = E / 'results/ast_ack5_barrier_overlap'
D = O / 'development01'
F = O / 'formal01'
TEX = R / 'paper/main.tex'
ZH = R / '论文初稿_零配合多Agent写时协调.md'
V57 = {
    TEX: '5194518cac6c64f94564b49a2dc49f8221a80aae4b689dc56635b7d1169e8b77',
    ZH: 'e23b08595d892b363dbba7206fc1082f458616ebb214d68602a1f0d88590e1f3',
    R / 'paper/main.pdf': '20a91f66d155793262def84f3371315b05434f2fc856f93b3d70a4a72d476754',
    R / 'paper/main_v57.tex': '5194518cac6c64f94564b49a2dc49f8221a80aae4b689dc56635b7d1169e8b77',
    R / 'paper/main_v57.pdf': '20a91f66d155793262def84f3371315b05434f2fc856f93b3d70a4a72d476754',
    E / 'results/chinese_draft_v57.md': 'e23b08595d892b363dbba7206fc1082f458616ebb214d68602a1f0d88590e1f3',
}
PATHS = {'preregistration': F / 'PREREGISTRATION.json', 'preregistration_audit': F / 'PREREGISTRATION_AUDIT.json',
         'static_preflight': F / 'STATIC_PREFLIGHT.json', 'raw': F / 'runs.jsonl', 'summary': F / 'summary.json',
         'independent_audit': F / 'INDEPENDENT_AUDIT.json', 'overlap_analysis': F / 'OVERLAP_TIMING_ANALYSIS.json',
         'postchain': F / 'POSTCHAIN.json'}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise RuntimeError(f'{label}: expected one anchor, found {count}')
    return text.replace(old, new, 1)


def commas(value: int) -> str:
    return f'{value:,}'


for path, expected in V57.items():
    if sha(path) != expected:
        raise RuntimeError(f'v0.57 anchor mismatch: {path}: {sha(path)}')
summary = json.loads(PATHS['summary'].read_text(encoding='utf-8'))
audit = json.loads(PATHS['independent_audit'].read_text(encoding='utf-8'))
preaudit = json.loads(PATHS['preregistration_audit'].read_text(encoding='utf-8'))
overlap = json.loads(PATHS['overlap_analysis'].read_text(encoding='utf-8'))
postchain = json.loads(PATHS['postchain'].read_text(encoding='utf-8'))
dev_summary = json.loads((D / 'summary.json').read_text(encoding='utf-8'))
dev_overlap = json.loads((D / 'OVERLAP_TIMING_ANALYSIS.json').read_text(encoding='utf-8'))
assert summary['status'] == 'passed' and summary['raw_records'] == 768 and summary['real_gated_writes'] == 4224
assert summary['checks_passed'] == summary['checks_total']
assert summary['observed_ideal_errors']['ack4:missed_refusal'] == 144
assert summary['observed_ideal_errors']['ack4:false_refusal'] == 48
assert not any(k.startswith('ack5:') for k in summary['observed_ideal_errors'])
assert audit['status'] == 'passed' and audit['checks_passed'] == audit['checks_total'] and audit['real_gated_writes'] == 0
assert preaudit['status'] == 'passed' and preaudit['checks_passed'] == preaudit['checks_total'] == 61
assert preaudit['fresh_static_differentials_completed'] and preaudit['real_gated_writes'] == 0
assert overlap['status'] == 'passed' and overlap['checks_passed'] == overlap['checks_total']
assert overlap['raw_runs_sha256'] == sha(PATHS['raw']) and overlap['real_gated_writes_added'] == 0
assert overlap['barrier_events'] == len(overlap['observations']) == 768
assert postchain['status'] == 'passed' and postchain['new_gated_writes'] == 0
assert dev_summary['status'] == 'passed' and dev_summary['raw_records'] == 16 and dev_summary['real_gated_writes'] == 104
assert dev_summary['checks_passed'] == dev_summary['checks_total'] == 92
assert dev_overlap['status'] == 'passed' and dev_overlap['checks_passed'] == dev_overlap['checks_total'] == 103
assert dev_overlap['observed_interval_intersections'] == 8 and dev_overlap['barrier_events'] == 16
ind = audit['independent_barrier_overlap']
assert ind['counts']['events'] == 768 and len(ind['observations']) == 768
assert ind['counts']['intersections'] == overlap['observed_interval_intersections']
H = {name: sha(path) for name, path in PATHS.items()}
ART = audit['artifact_files_rehashed']
OVERLAP = overlap['observed_interval_intersections']
WINDOWS = overlap['barrier_events']
FORMAL = f"{summary['checks_passed']:,}/{summary['checks_total']:,}"
AUDIT = f"{audit['checks_passed']:,}/{audit['checks_total']:,}"
ANALYSIS = f"{overlap['checks_passed']:,}/{overlap['checks_total']:,}"

cells = Counter()
for row in overlap['observations']:
    key = (row['family'], row['n_writers'])
    cells[(key, 'events')] += 1
    cells[(key, 'intersections')] += int(row['interval_intersection'])
writes = {('fresh_chain', 3): 384, ('fresh_chain', 4): 576,
          ('preopen_reverse_retry', 3): 480, ('preopen_reverse_retry', 4): 672}
labels = {'fresh_chain': 'Fresh chain', 'preopen_reverse_retry': 'Preopen/reverse retry'}
table_rows = []
for key in (('fresh_chain', 3), ('fresh_chain', 4), ('preopen_reverse_retry', 3), ('preopen_reverse_retry', 4)):
    table_rows.append(f"{labels[key[0]]} & {key[1]} & {writes[key]:,} & {cells[(key, 'events')]} & "
                      f"{cells[(key, 'intersections')]} & 0/0 & 36/12 " + r'\\')
table_rows.append(f"Total & 3/4 & 2,112 & {WINDOWS} & {OVERLAP} & 0/0 & 144/48 " + r'\\')
timing = {row['scale']: row for row in overlap['paired_descriptive_timing']}
timing_text = '; '.join(f"scale {scale}: median {timing[scale]['ack5_minus_ack4_wall_ms_median']:+.3f} ms over "
                        f"{timing[scale]['pairs']} pairs" for scale in (1, 16, 64))

tex = TEX.read_text(encoding='utf-8')
tex = replace_once(tex,
    'Version 0.57 --- ACK5 adversarial interleavings and lease-scale robustness independently audited; real-agent execution remains open',
    'Version 0.58 --- ACK5 writer-internal barrier overlap independently audited; real-agent execution remains open',
    'version')
tex = replace_once(tex,
'''A 4,224-write
staggered-open/lease-scale matrix adds zero ACK5 missed/false refusals over 384
scored decisions and 13,516/13,516 independent checks; ACK4 retains 144/48
corresponding errors.''',
f'''A 4,224-write lease-scale matrix gives zero ACK5 errors in 384 decisions versus
ACK4's 144/48; barrier repetition passes {FORMAL} formal and {AUDIT}
independent checks, with {OVERLAP}/768 close/final-chunk intersections and no added delay.''', 'abstract')
tex = replace_once(tex,
'''A paired 704-write non-open/alias/concurrency/TTL matrix yields
zero ACK5 missed/false refusals over 192 scored decisions and 4,288/4,288
independent checks; ACK4 retains 72/24 corresponding errors.''',
'''A 704-write non-open/alias/TTL matrix gives zero ACK5 errors
in 192 decisions and 4,288/4,288 checks, versus ACK4's 72/24.''', 'abstract layout compression')

new_section = r'''
\paragraph{Writer-internal barrier overlap (v0.58).}
The v0.57 matrix established concurrent dispatch but observed no close/final-chunk
timestamp intersection. Seed=2026121031 therefore repeats its complete 768-cell
plan with exactly one added mechanism: participants in each declared parallel
close/final-chunk event publish writer-local ready records, a controller verifies
both PIDs and emits one release, and only then do the original operations run.
No artificial sleep or other post-release delay is inserted. The eight lexical
cases, two schedule families, three/four writers, four APIs, 1/16/64 lease rows,
MOA1 C/SO and ACK4/ACK5 differs remain frozen. Positive overlap is an observation,
not a passing condition.

Development01 executes 16 records and 104 real writes with 92/92 checks. Its first
analyzer incorrectly assumes one live partial peer for every parallel close; the
AssertionError is preserved without changing raw. Selecting the actually
dispatched chunk-2 action yields 103/103 checks and 8/16 development interval
intersections, none of which enters the formal denominator. Formal preregistration
then passes 16/16 static differentials and a 61/61 independent audit before any
formal gated write. The formal driver executes 768 records and 4,224 real writes;
each arm again contributes 2,112 writes and 384 scored decisions. ACK5 retains
zero missed/false refusals, while ACK4 retains the preregistered 144/48 errors.

\begin{table}[!ht]
\centering
\caption{Writer-internal barrier schedule and observed operation-window overlap.
Writes and error counts are per arm; barrier events and intersections pool both
arms. An intersection is a writer-reported closed-interval observation, not
instruction-level simultaneity.}
\label{tab:ack5-barrier-overlap}
\scriptsize
\setlength{\tabcolsep}{3pt}
\begin{tabular}{llrrrll}
\toprule
Schedule & Writers & Writes & Events & Intersections & ACK5 miss/false & ACK4 miss/false \\
\midrule
@ROWS@
\bottomrule
\end{tabular}
\end{table}

Formal checks pass @FORMAL@. The raw-only analyzer passes @ANALYSIS@ and observes
@OVERLAP@/@WINDOWS@ closed-interval intersections after verified ready/release
handshakes. The independent auditor separately rereads ready records, release
PIDs, roles, phases and post-release operation entry, rehashes @ART@ evidence
files, recomputes the same @OVERLAP@ intersections and passes @AUDIT@ checks with
zero added gated writes. Paired wall-clock deltas remain descriptive only
(@TIMING@); they are not causal or population estimates. These observations close
the preceding zero-intersection gap only for the declared finite schedules. They
do not establish arbitrary-schedule liveness, starvation freedom, instruction-level
simultaneity, ACK5 promotion or real-Agent effectiveness.

'''.replace('@ROWS@', '\n'.join(table_rows)).replace('@FORMAL@', FORMAL).replace(
    '@ANALYSIS@', ANALYSIS).replace('@OVERLAP@', commas(OVERLAP)).replace('@WINDOWS@', commas(WINDOWS)).replace(
    '@ART@', commas(ART)).replace('@AUDIT@', AUDIT).replace('@TIMING@', timing_text)
tex = replace_once(tex, '\\subsection{Cross-process lifetime and optimistic commit}',
                   new_section + '\\subsection{Cross-process lifetime and optimistic commit}', 'main section')
tex = replace_once(tex,
'''real-Agent behavior remain open.
The single-factor ablations intentionally compile broken, result-directory-only''',
f'''real-Agent behavior remain open. The v0.58 barrier matrix repeats only those
finite cells and adds a writer-internal handshake without post-release delay.
Its {OVERLAP}/768 intersections are closed-interval observations, not proof of
instruction-level simultaneity or arbitrary-schedule progress. Timing deltas are
paired descriptive summaries, not population significance. ACK5 remains
unpromoted and real-Agent behavior remains unmeasured.
The single-factor ablations intentionally compile broken, result-directory-only''', 'limitations')
tex = replace_once(tex,
'''windows. ACK5 remains unpromoted and real-agent outcomes remain null.''',
f'''windows. A writer-internal ready/release barrier then repeats all 4,224 writes
without artificial post-release delay: formal checks pass {FORMAL}, independent
rereading passes {AUDIT}, and {OVERLAP}/768 close/final-chunk intervals intersect.
This supplies observed operation-window overlap for the declared schedules, not
instruction-level simultaneity or general liveness. ACK5 remains unpromoted and
real-agent outcomes remain null.''', 'conclusion')


def lh(value: str) -> str:
    return '\\par\\noindent\\texttt{' + value[:32] + '}\\newline\\texttt{' + value[32:] + '}'


ledger = r'''
\paragraph{ACK5 writer-internal barrier overlap.} Under
\path{experiments/results/ast_ack5_barrier_overlap/formal01/}, the
preregistration, independent 61/61 authorization, 768-record raw JSONL,
summary, independent @AUDIT@ audit, raw-only overlap analysis and postchain report have SHA-256
values @PRE@, @PREAUDIT@, @RAW@, @SUMMARY@, @AUDITHASH@, @OVERLAPHASH@ and @POSTREPORT@.

The runner, independent auditor, analyzer and one-shot postchain code hashes are
@RUNNER@, @AUDITOR@, @ANALYZER@ and @POSTCHAIN@. Development01 executes 104
writes with 92/92 checks; its single-partial-peer analyzer failure is preserved,
and the corrected 103/103 analysis with 8/16 intersections is excluded from
formal counts. ACK5 is unpromoted, analysis and audit add zero writes and all
real-Agent metrics remain null.

'''
for marker, value in {'@PRE@': lh(H['preregistration']), '@PREAUDIT@': lh(H['preregistration_audit']),
                      '@RAW@': lh(H['raw']), '@SUMMARY@': lh(H['summary']),
                      '@AUDITHASH@': lh(H['independent_audit']), '@OVERLAPHASH@': lh(H['overlap_analysis']),
                      '@POSTREPORT@': lh(H['postchain']),
                      '@RUNNER@': lh(sha(E / 'pipeline/ast_ack5_barrier_overlap.py')),
                      '@AUDITOR@': lh(sha(E / 'pipeline/ast_ack5_barrier_overlap_audit.py')),
                      '@ANALYZER@': lh(sha(E / 'pipeline/analyze_ack5_barrier_overlap.py')),
                      '@POSTCHAIN@': lh(sha(E / 'pipeline/continue_ack5_barrier_v58.py')),
                      '@AUDIT@': AUDIT}.items():
    ledger = ledger.replace(marker, value)
tex = replace_once(tex, '\\paragraph{Data and source provenance.}', ledger + '\\paragraph{Data and source provenance.}', 'ledger')

zh = ZH.read_text(encoding='utf-8')
zh = replace_once(zh, '版本：v0.57（2026-12-10）｜对应英文稿：CMU Working Paper v0.57',
                  '版本：v0.58（2026-12-10）｜对应英文稿：CMU Working Paper v0.58', 'zh version')
zh = replace_once(zh,
'独立预注册 **60/60**、正式检查 **3851/3851**、独立证据审计 **13516/13516** 通过。真实模型凭证',
f'''独立预注册 **60/60**、正式检查 **3851/3851**、独立证据审计 **13516/13516** 通过。v0.58 以写者内 ready/release barrier 重跑同一 **768 条、4,224 次真实写入**计划，不加入人工 post-release 延迟；正式检查 **{FORMAL.replace(',', '')}**、独立审计 **{AUDIT.replace(',', '')}** 通过，观察到 **{OVERLAP}/768** 个 close／末块闭区间相交。真实模型凭证''', 'zh abstract')

zh_section = f'''
**v0.58 新增写者内 barrier 真实重叠调度。** v0.57 虽验证并发派发，却没有观察到 close／末块时间戳相交。本轮固定 seed=`2026121031`，完整重复同一 768 单元计划，唯一新增机制是：每个声明为 parallel 的 close／末块事件，两名写者分别写 ready 文件，控制器核对 PID 后写统一 release，随后执行原有操作；**没有人工 sleep 或其他 post-release 延迟**。八类案例、两类有限调度、3／4 写者、四种 API、1／16／64 租约行、MOA1 C／SO 和 ACK4／ACK5 均冻结；是否相交不是通过条件。

development01 实际执行 **16 条、104 次真实写入、92/92** 检查。首个分析器误设 parallel close 只有一个 live partial peer，AssertionError 单独保留且 raw 未改；改为选取实际派发的 chunk-2 action 后达到 **103/103**，观察到 **8/16** 个开发重叠，全部排除正式分母。正式 16/16 静态预检与独立预注册 **61/61** 先于任何正式门禁写入。正式矩阵为 **768 条、4,224 次真实写入**，每臂仍为 **2,112 次写入、384 个计分决策**；ACK5 漏拒／误拒均为 0，ACK4 保留预注册的 **144 次漏拒、48 次误拒**。

| 调度 | 写者 | 每臂写入 | 双臂 barrier 事件 | 双臂区间相交 | ACK5 漏拒／误拒 | ACK4 漏拒／误拒 |
|---|---:|---:|---:|---:|---:|---:|
| fresh-chain | 3 | 384 | {cells[(('fresh_chain', 3), 'events')]} | {cells[(('fresh_chain', 3), 'intersections')]} | 0／0 | 36／12 |
| fresh-chain | 4 | 576 | {cells[(('fresh_chain', 4), 'events')]} | {cells[(('fresh_chain', 4), 'intersections')]} | 0／0 | 36／12 |
| preopen／reverse retry | 3 | 480 | {cells[(('preopen_reverse_retry', 3), 'events')]} | {cells[(('preopen_reverse_retry', 3), 'intersections')]} | 0／0 | 36／12 |
| preopen／reverse retry | 4 | 672 | {cells[(('preopen_reverse_retry', 4), 'events')]} | {cells[(('preopen_reverse_retry', 4), 'intersections')]} | 0／0 | 36／12 |
| 合计 | 3／4 | 2,112 | {WINDOWS} | {OVERLAP} | 0／0 | 144／48 |

正式检查 **{FORMAL.replace(',', '')}** 通过。raw-only 分析达到 **{ANALYSIS.replace(',', '')}**，在全部 **{WINDOWS}** 个经验证的 ready/release 事件后观察到 **{OVERLAP}** 个闭区间相交。独立审计另行重读 ready、release、PID、角色、阶段与 release 后操作入口，重算相同 **{OVERLAP}** 个相交，重读 **{ART:,}** 个证据文件并通过 **{AUDIT.replace(',', '')}**，新增门禁写入为 0。配对 wall-clock 差仅作描述：{timing_text.replace('scale', '租约规模').replace('median', '中位数').replace('pairs', '对')}；不作因果或总体显著性推断。闭区间相交不等于指令级同时执行，也不支持任意调度活性、免饥饿、ACK5 晋升或真实 Agent 效果。

'''
zh = replace_once(zh,
'每个租约规模在每臂均独立贡献 **704 次写入、128 个计分决策**，ACK4 在每一层均为 48 次漏拒、16 次误拒，ACK5 均为 0／0。正式检查 **3851/3851** 通过；独立审计重建全部计划和调度，重读 **72,576** 个证据文件并通过 **13516/13516**，新增门禁写入为 0。raw-only 时间戳分析观察到 **0/2,880** 个 close／对端末块闭区间相交；这只是描述性重叠，不是指令级同时执行或因果耗时估计。结论不支持任意调度活性、总体准确率、ACK5 晋升或真实 Agent 效果。',
'每个租约规模在每臂均独立贡献 **704 次写入、128 个计分决策**，ACK4 在每一层均为 48 次漏拒、16 次误拒，ACK5 均为 0／0。正式检查 **3851/3851** 通过；独立审计重建全部计划和调度，重读 **72,576** 个证据文件并通过 **13516/13516**，新增门禁写入为 0。raw-only 时间戳分析观察到 **0/2,880** 个 close／对端末块闭区间相交；这只是描述性重叠，不是指令级同时执行或因果耗时估计。结论不支持任意调度活性、总体准确率、ACK5 晋升或真实 Agent 效果。\n\n' + zh_section,
'zh main section')
zh = replace_once(zh, 'OCC 也会拒绝基线陈旧但语义兼容的写入。',
'''OCC 也会拒绝基线陈旧但语义兼容的写入。v0.58 只在上述有限单元中增加写者内 handshake，且没有 post-release 人工延迟；其闭区间相交不是指令级同时执行或任意调度活性证明，配对耗时差也不是总体显著性。ACK5 未晋升，真实 Agent 仍未测量。''', 'zh limitations')
zh = replace_once(zh,
'v0.57 再执行 **4,224 次真实写入**，把 ACK5 特有语义放入非同步 open、分块写入、OCC 重试和三层租约规模。ACK5 在 384 个计分决策中零漏拒／零误拒，ACK4 保留 144 次漏拒和 48 次误拒；正式检查 **3851/3851**、独立 **13516/13516** 审计通过。调度必需窗口与实际时间戳相交分开报告；ACK5 未晋升，真实 Agent 结果仍为空。',
f'''v0.57 再执行 **4,224 次真实写入**，把 ACK5 特有语义放入非同步 open、分块写入、OCC 重试和三层租约规模。ACK5 在 384 个计分决策中零漏拒／零误拒，ACK4 保留 144 次漏拒和 48 次误拒；正式检查 **3851/3851**、独立 **13516/13516** 审计通过。调度必需窗口与实际时间戳相交分开报告；ACK5 未晋升，真实 Agent 结果仍为空。

v0.58 再用写者内 ready/release barrier 重复全部 **4,224 次真实写入**，不加入人工 post-release 延迟；正式 **{FORMAL.replace(',', '')}**、独立 **{AUDIT.replace(',', '')}** 通过，观察到 **{OVERLAP}/768** 个 close／末块区间相交。这只补足有限调度的操作窗口重叠证据，不冒充指令级同时执行或一般活性；ACK5 未晋升，真实 Agent 结果仍为空。''', 'zh conclusion')

zh_ledger = f'''
- v0.58 ACK5 写者内 barrier：预注册=`{H['preregistration']}`，独立 61/61 授权=`{H['preregistration_audit']}`，768 条 raw=`{H['raw']}`，summary=`{H['summary']}`，独立 **{AUDIT.replace(',', '')}** 审计=`{H['independent_audit']}`，raw-only **{OVERLAP}/768** 重叠分析=`{H['overlap_analysis']}`，postchain=`{H['postchain']}`。runner=`{sha(E / 'pipeline/ast_ack5_barrier_overlap.py')}`，审计器=`{sha(E / 'pipeline/ast_ack5_barrier_overlap_audit.py')}`，分析器=`{sha(E / 'pipeline/analyze_ack5_barrier_overlap.py')}`，postchain 代码=`{sha(E / 'pipeline/continue_ack5_barrier_v58.py')}`。development01 的 104 次写入、92/92 与修正后 103/103、8/16 不进入正式分母；single-partial-peer 分析失败已保留。MOA1 C／SO、ACK4、ACK5 与稳定默认未改，ACK5 未晋升，真实 Agent 全部为空。本版机器锚点：CMU PDF=`{{{{PDF58}}}}`，TeX=`{{{{TEX58}}}}`，视觉报告=`{{{{VISUAL58}}}}`。

'''
zh = replace_once(zh, 'v0.7–v0.57 的主要回填链为：', zh_ledger + 'v0.7–v0.58 的主要回填链为：', 'zh ledger')
zh = replace_once(zh, '真实 Agent 空值）。旧 v0.4 中文稿已独立冻结，不与本版混用。',
f'''真实 Agent 空值）→ 写者内 ready/release barrier、无 post-release 人工延迟、768 条记录、4,224 次真实写入、ACK5 零漏拒／零误拒、61/61 预注册、{FORMAL.replace(',', '')} 正式检查、{AUDIT.replace(',', '')} 独立审计及 {OVERLAP}/768 个实际闭区间相交（有限机制观察，未晋升，真实 Agent 空值）。旧 v0.4 中文稿已独立冻结，不与本版混用。''', 'zh chain')
required_tex = ['Version 0.58', 'Writer-internal barrier overlap', f'{OVERLAP}/768', AUDIT, f'{ART:,} evidence']
required_zh = ['版本：v0.58', f'{OVERLAP}/768', AUDIT.replace(',', ''), '没有人工 sleep 或其他 post-release 延迟']
assert all(x in tex for x in required_tex)
assert all(x in zh for x in required_zh)
TEX.write_text(tex, encoding='utf-8')
ZH.write_text(zh, encoding='utf-8')
report = {'schema': 'paper-v58-prebuild-update-v1',
          'created_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
          'status': 'prebuild_text_update_passed', 'version': 'v0.58',
          'v57_anchors': {str(p): h for p, h in V57.items()}, 'result_hashes': H,
          'formal_checks': FORMAL, 'independent_checks': AUDIT, 'analysis_checks': ANALYSIS,
          'barrier_events': WINDOWS, 'observed_interval_intersections': OVERLAP,
          'new_tex_sha256': sha(TEX), 'new_chinese_sha256': sha(ZH),
          'ack5_promoted': False, 'stable_default_modified': False,
          'real_agent': {'execution_ready': False, 'cir': None, 'delta': None, 'pi': None, 'pi_obs': None}}
path = F / 'PAPER_UPDATE_PREBUILD.json'
path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
print(json.dumps({'status': report['status'], 'tex_sha256': report['new_tex_sha256'],
                  'chinese_sha256': report['new_chinese_sha256'], 'intersections': f'{OVERLAP}/{WINDOWS}',
                  'report': str(path), 'report_sha256': sha(path)}, ensure_ascii=False, indent=2))
