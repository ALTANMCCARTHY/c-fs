#!/usr/bin/env python3
"""Dynamically bind audited same-process AB/BA results into CMU and Chinese v0.60."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re

ROOT = Path('/home/user/Doubao/chats/38458499645828354')
BASE = ROOT / 'experiments/results/ast_ack5_interleaved_ablation'
FORMAL = BASE / 'formal01'
OUT = BASE / 'analysis01'
TEX = ROOT / 'paper/main.tex'
CN = ROOT / '论文初稿_零配合多Agent写时协调.md'
REPORT = OUT / 'PAIRED_ANALYSIS.json'
AUDIT = OUT / 'INDEPENDENT_AUDIT.json'
PLAN = OUT / 'ANALYSIS_PREREGISTRATION.json'
PLAN_AUDIT = OUT / 'ANALYSIS_PREREGISTRATION_AUDIT.json'
PAIRED = OUT / 'paired_rows.jsonl'
NPZ = OUT / 'bootstrap_replicates.npz'
RUNNER = ROOT / 'experiments/pipeline/ast_ack5_interleaved_ablation.py'
RUN_AUDITOR = ROOT / 'experiments/pipeline/ast_ack5_interleaved_ablation_audit.py'
ANALYZER = ROOT / 'experiments/pipeline/analyze_ack5_interleaved_ablation.py'
AUDITOR = ROOT / 'experiments/pipeline/audit_ack5_interleaved_ablation_analysis.py'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def f3(x):
    return f'{x:.3f}'


def f6(x):
    return f'{x:.6f}'


def signed(x, digits=3):
    return f'{x:+.{digits}f}'


def replace_once(text, old, new, label):
    count = text.count(old)
    if count != 1:
        raise AssertionError(f'{label}: expected one anchor, found {count}')
    return text.replace(old, new, 1)


def main():
    report = json.loads(REPORT.read_text(encoding='utf-8'))
    audit = json.loads(AUDIT.read_text(encoding='utf-8'))
    summary = json.loads((FORMAL / 'summary.json').read_text(encoding='utf-8'))
    full_audit = json.loads((FORMAL / 'INDEPENDENT_AUDIT.json').read_text(encoding='utf-8'))
    assert report['status'] == audit['status'] == summary['status'] == full_audit['status'] == 'passed'
    for item in (report, audit, summary, full_audit):
        assert item['checks_passed'] == item['checks_total']
    assert report['real_gated_writes_added'] == audit['new_gated_writes'] == 0
    assert not report['population_significance_claimed'] and not report['general_causal_identification_claimed']
    m, intervals = report['main'], report['main']['intervals']
    pairs = m['condition_pairs']
    values = {
        'CELLS': str(m['cells']), 'PAIRS': str(pairs), 'RECORDS': str(summary['record_partition']['total']),
        'WRITES': f"{summary['real_gated_writes']:,}",
        'B_N': str(m['barrier_closed_intersections']), 'D_N': str(m['dispatch_closed_intersections']),
        'B_STRICT': str(m['barrier_strict_intersections']), 'D_STRICT': str(m['dispatch_strict_intersections']),
        'OVERLAP': signed(m['observed_metrics']['overlap_delta'], 6),
        'OVERLAP_FL': f6(intervals['overlap_delta']['fixed_cell_ci95'][0]),
        'OVERLAP_FH': f6(intervals['overlap_delta']['fixed_cell_ci95'][1]),
        'OVERLAP_CL': f6(intervals['overlap_delta']['case_cluster_ci95'][0]),
        'OVERLAP_CH': f6(intervals['overlap_delta']['case_cluster_ci95'][1]),
        'WALL_MEAN': signed(m['wall_delta_ms_mean']), 'WALL_MEDIAN': signed(m['wall_delta_ms_median']),
        'WALL_MIN': signed(m['wall_delta_ms_min']), 'WALL_MAX': signed(m['wall_delta_ms_max']),
        'WALL_FL': f3(intervals['wall_delta']['fixed_cell_ci95'][0]),
        'WALL_FH': f3(intervals['wall_delta']['fixed_cell_ci95'][1]),
        'WALL_CL': f3(intervals['wall_delta']['case_cluster_ci95'][0]),
        'WALL_CH': f3(intervals['wall_delta']['case_cluster_ci95'][1]),
        'ORDER': signed(m['observed_metrics']['order_wall_delta_contrast']),
        'ORDER_FL': f3(intervals['order_wall_delta_contrast']['fixed_cell_ci95'][0]),
        'ORDER_FH': f3(intervals['order_wall_delta_contrast']['fixed_cell_ci95'][1]),
        'ORDER_CL': f3(intervals['order_wall_delta_contrast']['case_cluster_ci95'][0]),
        'ORDER_CH': f3(intervals['order_wall_delta_contrast']['case_cluster_ci95'][1]),
        'POSITION': signed(m['observed_metrics']['second_minus_first_wall']),
        'POSITION_MEDIAN': signed(m['second_minus_first_wall_ms_median']),
        'POSITION_FL': f3(intervals['second_minus_first_wall']['fixed_cell_ci95'][0]),
        'POSITION_FH': f3(intervals['second_minus_first_wall']['fixed_cell_ci95'][1]),
        'POSITION_CL': f3(intervals['second_minus_first_wall']['case_cluster_ci95'][0]),
        'POSITION_CH': f3(intervals['second_minus_first_wall']['case_cluster_ci95'][1]),
        'DID': signed(m['observed_metrics']['arm_overhead_did']),
        'DID_FL': f3(intervals['arm_overhead_did']['fixed_cell_ci95'][0]),
        'DID_FH': f3(intervals['arm_overhead_did']['fixed_cell_ci95'][1]),
        'DID_CL': f3(intervals['arm_overhead_did']['case_cluster_ci95'][0]),
        'DID_CH': f3(intervals['arm_overhead_did']['case_cluster_ci95'][1]),
        'ACK4_WALL': signed(m['observed_metrics']['wall_delta_ack4']),
        'ACK5_WALL': signed(m['observed_metrics']['wall_delta_ack5']),
        'AB_WALL': signed(m['AB_wall_delta_ms_mean']), 'BA_WALL': signed(m['BA_wall_delta_ms_mean']),
        'ACK4_MISSED': str(summary['observed_ideal_errors'].get('ack4:missed_refusal', 0)),
        'ACK4_FALSE': str(summary['observed_ideal_errors'].get('ack4:false_refusal', 0)),
        'FORMAL_CHECKS': str(summary['checks_total']), 'FULL_AUDIT_CHECKS': str(full_audit['checks_total']),
        'ANALYSIS_CHECKS': str(report['checks_total']), 'AUDIT_CHECKS': str(audit['checks_total']),
        'BOOT_DRAWS': f"{audit['bootstrap_estimates_recomputed']:,}",
        'LOO_WALL_LO': f3(report['leave_one_case_out_ranges']['wall_delta']['min']),
        'LOO_WALL_HI': f3(report['leave_one_case_out_ranges']['wall_delta']['max']),
        'LOO_ORDER_LO': f3(report['leave_one_case_out_ranges']['order_wall_delta_contrast']['min']),
        'LOO_ORDER_HI': f3(report['leave_one_case_out_ranges']['order_wall_delta_contrast']['max']),
        'LOO_POSITION_LO': f3(report['leave_one_case_out_ranges']['second_minus_first_wall']['min']),
        'LOO_POSITION_HI': f3(report['leave_one_case_out_ranges']['second_minus_first_wall']['max']),
        'LOO_DID_LO': f3(report['leave_one_case_out_ranges']['arm_overhead_did']['min']),
        'LOO_DID_HI': f3(report['leave_one_case_out_ranges']['arm_overhead_did']['max']),
        'PLAN_HASH': sha(PLAN), 'PLAN_AUDIT_HASH': sha(PLAN_AUDIT), 'REPORT_HASH': sha(REPORT),
        'PAIRED_HASH': sha(PAIRED), 'NPZ_HASH': sha(NPZ), 'AUDIT_HASH': sha(AUDIT),
        'RUN_PREREG_HASH': sha(FORMAL / 'PREREGISTRATION.json'),
        'RUN_PRERAUDIT_HASH': sha(FORMAL / 'PREREGISTRATION_AUDIT.json'),
        'RAW_HASH': sha(FORMAL / 'runs.jsonl'), 'SUMMARY_HASH': sha(FORMAL / 'summary.json'),
        'FULL_AUDIT_HASH': sha(FORMAL / 'INDEPENDENT_AUDIT.json'),
        'RUNNER_HASH': sha(RUNNER), 'RUN_AUDITOR_HASH': sha(RUN_AUDITOR),
        'ANALYZER_HASH': sha(ANALYZER), 'AUDITOR_HASH': sha(AUDITOR),
    }
    for scale in (1, 16, 64):
        row = next(r for r in report['stratified'] if r['field'] == 'scale' and r['value'] == scale)
        values[f'SCALE{scale}_MED'] = signed(row['wall_delta_ms_median'])
    for digits in (6, 3):
        counts = report['timestamp_rounding_sensitivity'][f'{digits}_decimal_digits']['counts']
        values[f'ROUND{digits}_B'] = str(counts['barrier_intersections'])
        values[f'ROUND{digits}_D'] = str(counts['dispatch_intersections'])
    transitions = m['dispatch_to_barrier_transitions']
    values['T00'] = str(transitions.get('0->0', 0))
    values['T01'] = str(transitions.get('0->1', 0))
    values['T10'] = str(transitions.get('1->0', 0))
    values['T11'] = str(transitions.get('1->1', 0))

    tex = TEX.read_text(encoding='utf-8')
    tex = replace_once(tex,
        r'\date{December 2026\\[2pt]\small Version 0.59 --- matched-dispatch paired raw analysis independently audited; real-agent execution remains open}',
        r'\date{December 2026\\[2pt]\small Version 0.60 --- same-driver AB/BA barrier ablation independently audited; real-agent execution remains open}',
        'version')
    old_abstract = """Matched raw analysis gives 0/768 versus
475/768 intersections and +32.136 ms median wall delta, with 2,404/2,404 audit;
these are not population or causal claims. ACK5 remains unpromoted."""
    new_abstract = """A same-driver @WRITES@-write AB/BA matrix gives @B_N@/@PAIRS@ barrier versus
@D_N@/@PAIRS@ dispatch intersections and @WALL_MEDIAN@ ms median wall delta,
with @AUDIT_CHECKS@/@AUDIT_CHECKS@ independent analysis audit. These are finite
mechanism contrasts, not population or general causal claims. ACK5 remains unpromoted."""
    for key, value in values.items():
        new_abstract = new_abstract.replace(f'@{key}@', value)
    tex = replace_once(tex, old_abstract, new_abstract, 'abstract')

    english = r"""
\paragraph{Same-driver AB/BA barrier ablation (v0.60).}
To reduce the temporal confounding of the separately executed v0.57 and v0.58
matrices, a new frozen plan uses one driver process for @RECORDS@ records and
@WRITES@ real gated writes. The full crossing has @CELLS@ cells and @PAIRS@
condition pairs. Each cell retains ACK4 and ACK5; each arm executes barrier and
immediate-dispatch in AB or BA order. Condition order is shared by the two arms,
while arm order is independently balanced. Writers remain fresh subprocesses.
Only the declared parallel close/final-chunk event changes: barrier publishes
ready records and awaits one release, whereas dispatch has no ready/go files.
No artificial post-release delay is added.

The formal matrix passes @FORMAL_CHECKS@/@FORMAL_CHECKS@ checks and independent
rereading passes @FULL_AUDIT_CHECKS@/@FULL_AUDIT_CHECKS@. ACK5 has zero missed
and false refusals; ACK4 retains the preregistered @ACK4_MISSED@ missed and
@ACK4_FALSE@ false refusals across both schedule modes (144 and 48 per mode).
Unrounded writer timestamps give @B_N@/@PAIRS@ barrier and @D_N@/@PAIRS@
dispatch closed-interval intersections, with strict-positive-duration counts
@B_STRICT@ and @D_STRICT@. Dispatch-to-barrier transitions are @T00@ 0-to-0,
@T01@ 0-to-1, @T10@ 1-to-0 and @T11@ 1-to-1. These are observed finite
schedules, not instruction-level simultaneity or arbitrary-schedule liveness.

\begin{table}[!ht]
\centering
\caption{Same-driver condition and order contrasts. Fixed-cell intervals resample
384 cells with both arms; case-cluster intervals resample eight cases with all
48 cells. Both use 10,000 shared-index percentile resamples over 14 preregistered
metrics and describe fixed-design sensitivity, not population significance.}
\label{tab:ack5-interleaved-ablation}
\scriptsize
\setlength{\tabcolsep}{2.7pt}
\begin{tabular}{lrrr}
\toprule
Measure & Observed & Fixed-cell 95\% interval & Case-cluster 95\% interval \\
\midrule
Barrier$-$dispatch intersection contrast & $@OVERLAP@$ & $[@OVERLAP_FL@,@OVERLAP_FH@]$ & $[@OVERLAP_CL@,@OVERLAP_CH@]$ \\
Barrier$-$dispatch mean wall (ms) & $@WALL_MEAN@$ & $[@WALL_FL@,@WALL_FH@]$ & $[@WALL_CL@,@WALL_CH@]$ \\
AB$-$BA wall-delta contrast (ms) & $@ORDER@$ & $[@ORDER_FL@,@ORDER_FH@]$ & $[@ORDER_CL@,@ORDER_CH@]$ \\
Second$-$first wall (ms) & $@POSITION@$ & $[@POSITION_FL@,@POSITION_FH@]$ & $[@POSITION_CL@,@POSITION_CH@]$ \\
Arm-overhead difference-in-differences (ms) & $@DID@$ & $[@DID_FL@,@DID_FH@]$ & $[@DID_CL@,@DID_CH@]$ \\
\bottomrule
\end{tabular}
\end{table}

Barrier-minus-dispatch wall time has mean @WALL_MEAN@ ms, median @WALL_MEDIAN@ ms
and range @WALL_MIN@ to @WALL_MAX@ ms. Scale-specific medians are
@SCALE1_MED@, @SCALE16_MED@ and @SCALE64_MED@ ms for 1, 16 and 64 lease rows.
Mean wall deltas are @ACK4_WALL@ ms for ACK4 and @ACK5_WALL@ ms for ACK5;
the arm-overhead difference-in-differences is @DID@ ms. AB and BA cells have
mean wall deltas @AB_WALL@ and @BA_WALL@ ms, giving an AB-minus-BA contrast of
@ORDER@ ms. Second-minus-first wall time has mean @POSITION@ ms and median
@POSITION_MEDIAN@ ms. These order and position estimates are reported separately
from the condition contrast; they do not turn sequential finite runs into general
causal identification or a universal arm ranking.

Leave-one-case-out ranges are @LOO_WALL_LO@ to @LOO_WALL_HI@ ms for mean wall
delta, @LOO_ORDER_LO@ to @LOO_ORDER_HI@ ms for the AB/BA contrast,
@LOO_POSITION_LO@ to @LOO_POSITION_HI@ ms for second-minus-first wall, and
@LOO_DID_LO@ to @LOO_DID_HI@ ms for arm-overhead difference-in-differences.
Unrounded timestamps are primary. Six-decimal rounding gives @ROUND6_B@ barrier
and @ROUND6_D@ dispatch intersections; three-decimal rounding gives @ROUND3_B@
and @ROUND3_D@, respectively, and is retained only as a resolution warning.

The preregistered raw-only analysis passes @ANALYSIS_CHECKS@/@ANALYSIS_CHECKS@
checks. Without importing the analyzer, an independent auditor rereads @RECORDS@
raw records and @PAIRS@ paired rows, rebuilds both random index streams,
recomputes @BOOT_DRAWS@ bootstrap estimates and passes @AUDIT_CHECKS@/@AUDIT_CHECKS@
checks. Analysis adds zero gated writes. ACK5 remains unpromoted and all real-Agent
metrics remain null.
"""
    for key, value in values.items():
        english = english.replace(f'@{key}@', value)
    tex = replace_once(tex, '\n\\subsection{Cross-process lifetime and optimistic commit}',
                       english + '\n\\subsection{Cross-process lifetime and optimistic commit}', 'new english section')

    validity_anchor = """Primary overlaps use unrounded timestamps because millisecond rounding
changes the v0.58 count from 475 to 672. No new gated write or real-Agent result
is created."""
    validity_new = validity_anchor + """ The v0.60 design uses one sequential
driver but fresh writer subprocesses. Its AB/BA and position contrasts measure
order sensitivity within the declared finite cells; they are not independent-task
samples, arbitrary-schedule identification or proof of starvation freedom. The
condition contrast, order contrast and arm-overhead difference-in-differences are
kept distinct, and unrounded timestamps remain primary."""
    tex = replace_once(tex, validity_anchor, validity_new, 'validity')

    conclusion_anchor = """zero added writes. ACK5 remains unpromoted and real-agent outcomes remain null.
A separate cross-owner audit"""
    conclusion_new = """zero added writes. A same-driver AB/BA matrix then executes
@WRITES@ real writes over @CELLS@ cells and @PAIRS@ condition pairs. It observes
@B_N@/@PAIRS@ barrier and @D_N@/@PAIRS@ dispatch intersections; mean and median
barrier-minus-dispatch wall time are @WALL_MEAN@ and @WALL_MEDIAN@ ms. AB/BA,
second-minus-first and arm-overhead contrasts remain distinct finite-design
sensitivities. Independent numerical recomputation passes @AUDIT_CHECKS@/@AUDIT_CHECKS@
checks. No general causal or real-Agent claim is made. ACK5 remains unpromoted and
real-agent outcomes remain null.
A separate cross-owner audit"""
    for key, value in values.items():
        conclusion_new = conclusion_new.replace(f'@{key}@', value)
    tex = replace_once(tex, conclusion_anchor, conclusion_new, 'conclusion')

    ledger = r"""
\paragraph{ACK5 same-driver AB/BA barrier ablation.} Under
\path{experiments/results/ast_ack5_interleaved_ablation/}, formal preregistration,
92/92 authorization, 1,536 raw records, summary and full independent audit have
SHA-256 values
\par\noindent\texttt{@RUN_PREREG_HASH@},
\par\noindent\texttt{@RUN_PRERAUDIT_HASH@},
\par\noindent\texttt{@RAW_HASH@},
\par\noindent\texttt{@SUMMARY_HASH@} and
\par\noindent\texttt{@FULL_AUDIT_HASH@}.
The analysis plan, 41/41 plan audit, @ANALYSIS_CHECKS@/@ANALYSIS_CHECKS@ analysis,
768 paired rows, bootstrap NPZ and independent @AUDIT_CHECKS@/@AUDIT_CHECKS@
analysis audit have hashes
\par\noindent\texttt{@PLAN_HASH@},
\par\noindent\texttt{@PLAN_AUDIT_HASH@},
\par\noindent\texttt{@REPORT_HASH@},
\par\noindent\texttt{@PAIRED_HASH@},
\par\noindent\texttt{@NPZ_HASH@} and
\par\noindent\texttt{@AUDIT_HASH@}.
Runner, run auditor, analyzer and analysis auditor hashes are
\par\noindent\texttt{@RUNNER_HASH@},
\par\noindent\texttt{@RUN_AUDITOR_HASH@},
\par\noindent\texttt{@ANALYZER_HASH@} and
\par\noindent\texttt{@AUDITOR_HASH@}. Seeds 2026121033 and 2026121034 control
execution and two PCG64 analysis streams. All 280,000 estimates are retained.
ACK5 is unpromoted and real-Agent metrics remain null.

"""
    for key, value in values.items():
        if key.endswith('_HASH') and len(value) == 64:
            value = value[:32] + r'}\newline\texttt{' + value[32:]
        ledger = ledger.replace(f'@{key}@', value)
    tex = replace_once(tex, '\n\\paragraph{Data and source provenance.}', '\n' + ledger + '\\paragraph{Data and source provenance.}', 'ledger')

    cn = CN.read_text(encoding='utf-8')
    cn = replace_once(cn, '版本：v0.59（2026-12-10）｜对应英文稿：CMU Working Paper v0.59',
                      '版本：v0.60（2026-12-10）｜对应英文稿：CMU Working Paper v0.60', 'cn version')
    cn59 = 'v0.59 冻结回顾性 raw-only 配对计划，以相同 768 个 parallel dispatch 为分母重算两轮：v0.57 为 **0/768**、v0.58 为 **475/768**；wall-clock 配对差中位数 **+32.136 ms**，独立 **2404/2404** 审计通过。'
    cn60 = cn59 + 'v0.60 在同一 driver 下执行 **@WRITES@ 次真实写入**的 AB/BA 消融，barrier／dispatch 分别为 **@B_N@/@PAIRS@／@D_N@/@PAIRS@**，wall 差中位数 **@WALL_MEDIAN@ ms**，独立分析审计 **@AUDIT_CHECKS@/@AUDIT_CHECKS@**；条件、顺序和位次指标严格分开。'
    for key, value in values.items():
        cn60 = cn60.replace(f'@{key}@', value)
    cn = replace_once(cn, cn59, cn60, 'cn abstract')

    chinese = """
**v0.60 同进程 AB/BA barrier 消融与顺序效应。** 为降低 v0.57 与 v0.58 两次分开执行的时序混杂，新实验用一个 driver 顺序执行 **@RECORDS@ 条记录、@WRITES@ 次真实写入**，完整交叉为 **@CELLS@ 个单元、@PAIRS@ 个条件对**。每单元保留 ACK4／ACK5，每臂都执行 barrier 与 immediate-dispatch；双臂共享 AB／BA 条件顺序，臂顺序独立平衡，writer 子进程仍按记录新建。只有声明的 parallel close／末块事件增加或移除 ready/release，没有人工 post-release 延迟。

正式检查 **@FORMAL_CHECKS@/@FORMAL_CHECKS@**、独立全量审计 **@FULL_AUDIT_CHECKS@/@FULL_AUDIT_CHECKS@** 通过。ACK5 漏拒／误拒均为 0；ACK4 在两种调度合计保留 **@ACK4_MISSED@／@ACK4_FALSE@**（每种调度 144／48）。未取圆时间戳下，barrier 为 **@B_N@/@PAIRS@**、dispatch 为 **@D_N@/@PAIRS@**；严格正时长相交为 **@B_STRICT@／@D_STRICT@**。0→0、0→1、1→0、1→1 转移分别为 **@T00@／@T01@／@T10@／@T11@**。

| 同 driver 配对指标 | 观测值 | 固定单元 95% 区间 | 八案例簇 95% 区间 |
|---|---:|---:|---:|
| barrier−dispatch 相交率差 | @OVERLAP@ | [@OVERLAP_FL@, @OVERLAP_FH@] | [@OVERLAP_CL@, @OVERLAP_CH@] |
| barrier−dispatch 平均 wall（ms） | @WALL_MEAN@ | [@WALL_FL@, @WALL_FH@] | [@WALL_CL@, @WALL_CH@] |
| AB−BA wall 差对比（ms） | @ORDER@ | [@ORDER_FL@, @ORDER_FH@] | [@ORDER_CL@, @ORDER_CH@] |
| 第二位次−第一位次 wall（ms） | @POSITION@ | [@POSITION_FL@, @POSITION_FH@] | [@POSITION_CL@, @POSITION_CH@] |
| 臂间开销双重差分（ms） | @DID@ | [@DID_FL@, @DID_FH@] | [@DID_CL@, @DID_CH@] |

wall 配对差均值／中位数为 **@WALL_MEAN@／@WALL_MEDIAN@ ms**，1／16／64 租约行中位差为 **@SCALE1_MED@／@SCALE16_MED@／@SCALE64_MED@ ms**。ACK4／ACK5 的平均 wall 差为 **@ACK4_WALL@／@ACK5_WALL@ ms**；AB／BA 的平均 wall 差为 **@AB_WALL@／@BA_WALL@ ms**。第二位次−第一位次的均值／中位数为 **@POSITION@／@POSITION_MEDIAN@ ms**。顺序与位次只描述有限设计的执行顺序敏感性，不与条件对比混写，也不推出普遍臂间排名。

逐案例剔除后，平均 wall 差、AB−BA 对比、位次差和臂间双重差分范围分别为 **@LOO_WALL_LO@–@LOO_WALL_HI@ ms**、**@LOO_ORDER_LO@–@LOO_ORDER_HI@ ms**、**@LOO_POSITION_LO@–@LOO_POSITION_HI@ ms**、**@LOO_DID_LO@–@LOO_DID_HI@ ms**。六位小数下 barrier／dispatch 为 **@ROUND6_B@／@ROUND6_D@**，三位小数下为 **@ROUND3_B@／@ROUND3_D@**；未取圆时间戳始终是主结果。

分析通过 **@ANALYSIS_CHECKS@/@ANALYSIS_CHECKS@**。独立复核器不导入分析器，重读 **@RECORDS@** 条 raw 与 **@PAIRS@** 条 paired rows，重建全部随机索引并重算 **@BOOT_DRAWS@** 个估计，通过 **@AUDIT_CHECKS@/@AUDIT_CHECKS@**。分析新增写入为 0；区间不是独立任务总体推断或一般因果识别，ACK5 未晋升，真实 Agent 指标为空。

"""
    for key, value in values.items():
        chinese = chinese.replace(f'@{key}@', value)
    cn_anchor = '索引化租约在 1,000、5,000、20,000 条时'
    cn = replace_once(cn, cn_anchor, chinese + cn_anchor, 'cn section')

    cn_validity = 'v0.59 配对的是两次独立执行中的相同设计单元，不是独立任务样本；固定单元与八案例簇区间只描述重加权敏感性，臂间开销双重差分区间跨零。主结果使用未取圆时间戳，因为毫秒取圆会把 v0.58 的 475 改为 672；本轮没有新增门禁写入或真实 Agent 结果。'
    cn_validity_new = cn_validity + 'v0.60 虽在同一 driver 内交替执行，但 writer 仍为独立子进程且记录顺序固定；AB／BA 与位次对比只覆盖所声明的有限调度，不是独立任务样本、任意调度因果识别或免饥饿证明。条件差、顺序差、位次差和臂间双重差分不混用，未取圆时间戳仍为主口径。'
    cn = replace_once(cn, cn_validity, cn_validity_new, 'cn validity')

    cn_conclusion = 'v0.59 以同一 **768 事件**分母重新配对两轮 raw：v0.57 为 **0/768**、v0.58 为 **475/768**；wall 差均值 **+50.102 ms**、中位数 **+32.136 ms**，独立 **2404/2404** 重算通过且零新增写入。固定单元和案例簇区间不作总体推断，臂间开销双重差分区间跨零；ACK5 未晋升，真实 Agent 结果仍为空。'
    cn_conclusion_new = cn_conclusion + '\n\nv0.60 在同一 driver 下完成 **@WRITES@ 次真实写入、@PAIRS@ 个条件对**：barrier／dispatch 为 **@B_N@/@PAIRS@／@D_N@/@PAIRS@**，wall 差均值／中位数为 **@WALL_MEAN@／@WALL_MEDIAN@ ms**，独立数值重算 **@AUDIT_CHECKS@/@AUDIT_CHECKS@** 通过。AB／BA、位次和臂间开销分别报告，不作一般因果或真实 Agent 推断；ACK5 未晋升。'
    for key, value in values.items():
        cn_conclusion_new = cn_conclusion_new.replace(f'@{key}@', value)
    cn = replace_once(cn, cn_conclusion, cn_conclusion_new, 'cn conclusion')

    cn_ledger = """
- v0.60 同 driver AB/BA barrier 消融：运行 seed=`2026121033`，正式预注册=`@RUN_PREREG_HASH@`，92/92 授权=`@RUN_PRERAUDIT_HASH@`，1536 条 raw=`@RAW_HASH@`，summary=`@SUMMARY_HASH@`，独立 **@FULL_AUDIT_CHECKS@/@FULL_AUDIT_CHECKS@** 全量审计=`@FULL_AUDIT_HASH@`。分析 seed=`2026121034`，计划=`@PLAN_HASH@`，41/41 计划审计=`@PLAN_AUDIT_HASH@`，**@ANALYSIS_CHECKS@/@ANALYSIS_CHECKS@** 分析=`@REPORT_HASH@`，768 对=`@PAIRED_HASH@`，NPZ=`@NPZ_HASH@`，独立 **@AUDIT_CHECKS@/@AUDIT_CHECKS@** 数值审计=`@AUDIT_HASH@`。runner=`@RUNNER_HASH@`，运行审计器=`@RUN_AUDITOR_HASH@`，分析器=`@ANALYZER_HASH@`，独立分析审计器=`@AUDITOR_HASH@`。两条 PCG64 子流与 280,000 个估计全部保留；分析新增写入为 0，ACK5 未晋升，真实 Agent 为空。

"""
    for key, value in values.items():
        cn_ledger = cn_ledger.replace(f'@{key}@', value)
    cn = replace_once(cn, '\n\nv0.7–v0.59 的主要回填链为：', '\n' + cn_ledger + '\nv0.7–v0.60 的主要回填链为：', 'cn ledger')
    chain_tail = '同口径 768 事件配对 raw-only 重算、0/768 对 475/768、wall 差中位 +32.136 ms、19634/19634 分析、2404/2404 独立审计、140,000 个 bootstrap 估计与毫秒取圆敏感性（零新增写入，未晋升，真实 Agent 空值）。旧 v0.4 中文稿已独立冻结，不与本版混用。'
    chain_new = chain_tail.replace('）。旧', '）→ 同 driver AB/BA barrier 消融、@WRITES@ 次真实写入、@PAIRS@ 条件对、barrier/dispatch=@B_N@/@D_N@、wall 差中位 @WALL_MEDIAN@ ms、@ANALYSIS_CHECKS@ 分析与 @AUDIT_CHECKS@ 独立数值审计（有限机制与顺序敏感性，未晋升，真实 Agent 空值）。旧')
    for key, value in values.items():
        chain_new = chain_new.replace(f'@{key}@', value)
    cn = replace_once(cn, chain_tail, chain_new, 'cn chain')
    unresolved = re.findall(r'@[A-Z0-9_]+@', tex + '\n' + cn)
    assert not unresolved, f'unresolved placeholders: {sorted(set(unresolved))}'
    TEX.write_text(tex, encoding='utf-8')
    CN.write_text(cn, encoding='utf-8')

    prebuild = {'schema': 'ack5-v60-paper-update-prebuild-v1',
                'created_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
                'version': 'v0.60', 'status': 'sources_updated_pending_build',
                'formal_summary_sha256': sha(FORMAL / 'summary.json'),
                'formal_independent_audit_sha256': sha(FORMAL / 'INDEPENDENT_AUDIT.json'),
                'analysis_sha256': sha(REPORT), 'independent_analysis_audit_sha256': sha(AUDIT),
                'tex_prebuild_sha256': sha(TEX), 'chinese_prebuild_sha256': sha(CN),
                'main': m, 'real_gated_writes_added': 0, 'ack5_promoted': False,
                'real_agent': report['real_agent']}
    path = OUT / 'PAPER_UPDATE_PREBUILD.json'
    path.write_text(json.dumps(prebuild, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': prebuild['status'], 'version': 'v0.60',
                      'tex_sha256': prebuild['tex_prebuild_sha256'],
                      'chinese_sha256': prebuild['chinese_prebuild_sha256'],
                      'report': str(path), 'report_sha256': sha(path)}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
