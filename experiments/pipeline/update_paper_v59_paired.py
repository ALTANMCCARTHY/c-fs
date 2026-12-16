#!/usr/bin/env python3
"""Dynamically bind the independently audited paired analysis into v0.59."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path

ROOT = Path('/home/user/Doubao/chats/38458499645828354')
OUT = ROOT / 'experiments/results/ast_ack5_barrier_paired'
TEX = ROOT / 'paper/main.tex'
CN = ROOT / '论文初稿_零配合多Agent写时协调.md'
REPORT = OUT / 'PAIRED_ANALYSIS.json'
AUDIT = OUT / 'INDEPENDENT_AUDIT.json'
PLAN = OUT / 'ANALYSIS_PREREGISTRATION.json'
PAIRED = OUT / 'paired_rows.jsonl'
NPZ = OUT / 'bootstrap_replicates.npz'
ANALYZER = ROOT / 'experiments/pipeline/analyze_ack5_barrier_paired.py'
AUDITOR = ROOT / 'experiments/pipeline/audit_ack5_barrier_paired.py'
PREREG = ROOT / 'experiments/pipeline/preregister_ack5_barrier_paired.py'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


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
    assert report['status'] == audit['status'] == 'passed'
    assert report['checks_passed'] == report['checks_total']
    assert audit['checks_passed'] == audit['checks_total']
    assert report['real_gated_writes_added'] == audit['new_gated_writes'] == 0
    assert not report['population_significance_claimed'] and not report['causal_effect_claimed']
    p = report['primary']
    fixed = report['bootstrap']['fixed_cell']['metrics']
    case = report['bootstrap']['case_cluster']['metrics']
    scales = report['by_scale']
    loo = report['leave_one_case_out']
    strict = report['sensitivity']['strict_positive_duration_intersection']
    rounding = report['sensitivity']['timestamp_rounding']
    values = {
        'V57_N': str(p['v57_matched_dispatch_intersections']),
        'V58_N': str(p['v58_matched_dispatch_intersections']),
        'PAIRS': str(p['paired_records']), 'CELLS': str(p['paired_cells']),
        'OVERLAP_RATE': f6(p['v58_minus_v57_rate']),
        'OVERLAP_FIXED_LO': f6(fixed['overlap_delta']['ci95_percentile'][0]),
        'OVERLAP_FIXED_HI': f6(fixed['overlap_delta']['ci95_percentile'][1]),
        'OVERLAP_CASE_LO': f6(case['overlap_delta']['ci95_percentile'][0]),
        'OVERLAP_CASE_HI': f6(case['overlap_delta']['ci95_percentile'][1]),
        'WALL_MEAN': signed(p['wall_delta_mean_ms']), 'WALL_MEDIAN': signed(p['wall_delta_median_ms']),
        'WALL_FIXED_LO': f3(fixed['wall_delta']['ci95_percentile'][0]),
        'WALL_FIXED_HI': f3(fixed['wall_delta']['ci95_percentile'][1]),
        'WALL_CASE_LO': f3(case['wall_delta']['ci95_percentile'][0]),
        'WALL_CASE_HI': f3(case['wall_delta']['ci95_percentile'][1]),
        'ARM_V57': signed(p['ack5_minus_ack4_v57_mean_ms']),
        'ARM_V58': signed(p['ack5_minus_ack4_v58_mean_ms']),
        'DID': signed(p['arm_overhead_did_mean_ms']),
        'DID_FIXED_LO': f3(fixed['arm_overhead_did']['ci95_percentile'][0]),
        'DID_FIXED_HI': f3(fixed['arm_overhead_did']['ci95_percentile'][1]),
        'DID_CASE_LO': f3(case['arm_overhead_did']['ci95_percentile'][0]),
        'DID_CASE_HI': f3(case['arm_overhead_did']['ci95_percentile'][1]),
        'SCALE1_MED': signed(scales[0]['v58_minus_v57_wall_median_ms']),
        'SCALE16_MED': signed(scales[1]['v58_minus_v57_wall_median_ms']),
        'SCALE64_MED': signed(scales[2]['v58_minus_v57_wall_median_ms']),
        'LOO_OVERLAP_LO': f6(min(x['overlap_delta_rate'] for x in loo)),
        'LOO_OVERLAP_HI': f6(max(x['overlap_delta_rate'] for x in loo)),
        'LOO_WALL_LO': f3(min(x['wall_delta_mean_ms'] for x in loo)),
        'LOO_WALL_HI': f3(max(x['wall_delta_mean_ms'] for x in loo)),
        'LOO_DID_LO': f3(min(x['arm_overhead_did_mean_ms'] for x in loo)),
        'LOO_DID_HI': f3(max(x['arm_overhead_did_mean_ms'] for x in loo)),
        'ANALYSIS_CHECKS': str(report['checks_total']), 'AUDIT_CHECKS': str(audit['checks_total']),
        'RAW_REREAD': str(audit['raw_records_independently_reread']),
        'BOOT_DRAWS': f"{audit['bootstrap_draws_independently_recomputed']:,}",
        'STRICT_V57': str(strict['v57']), 'STRICT_V58': str(strict['v58']),
        'ROUND1MS_V57': str(rounding[1]['v57']), 'ROUND1MS_V58': str(rounding[1]['v58']),
        'PLAN_HASH': sha(PLAN), 'REPORT_HASH': sha(REPORT), 'PAIRED_HASH': sha(PAIRED),
        'NPZ_HASH': sha(NPZ), 'AUDIT_HASH': sha(AUDIT), 'ANALYZER_HASH': sha(ANALYZER),
        'AUDITOR_HASH': sha(AUDITOR), 'PREREG_HASH': sha(PREREG),
    }

    tex = TEX.read_text(encoding='utf-8')
    tex = replace_once(tex,
        r'\date{December 2026\\[2pt]\small Version 0.58 --- ACK5 writer-internal barrier overlap independently audited; real-agent execution remains open}',
        r'\date{December 2026\\[2pt]\small Version 0.59 --- matched-dispatch paired raw analysis independently audited; real-agent execution remains open}',
        'version')
    old_abstract = """ACK4's 144/48; barrier repetition passes 3,852/3,852 formal and 14,287/14,287
independent checks, with 475/768 close/final-chunk intersections and no added delay. ACK5-minus-ACK4
mean timing is
+1.897 ms with a fixed-scenario bootstrap interval [0.798, 2.891] ms, not
population significance. ACK5 remains unpromoted."""
    new_abstract = """ACK4's 144/48; barrier repetition passes 3,852/3,852 formal and 14,287/14,287
independent checks without added delay. Matched raw analysis gives 0/768 versus
475/768 intersections and +32.136 ms median wall delta, with 2,404/2,404 audit;
these are not population or causal claims. ACK5 remains unpromoted."""
    tex = replace_once(tex, old_abstract, new_abstract, 'abstract')

    english = r"""
\paragraph{Paired matched-dispatch raw analysis (v0.59).}
The historical v0.57 result of 0/2,880 required partial-peer windows and the
v0.58 result of 475/768 barrier events have different denominators and are not
a valid direct ratio comparison. A retrospective analysis plan was therefore
frozen before computing the new contrast. It rereads both formal raw files,
matches @PAIRS@ records by case, schedule family, writer count, arm, API and
lease scale, and selects exactly one declared parallel close/chunk-2 event per
record in each version. The resulting @CELLS@ design cells retain both arms.
No writer, gate, differ or model is executed.

Under this common denominator, v0.57 has @V57_N@/@PAIRS@ closed-interval
intersections and v0.58 has @V58_N@/@PAIRS@. There are 475 matched 0-to-1
transitions, 293 0-to-0 transitions and no reverse transitions. Strict
positive-duration intersection gives the same @STRICT_V57@ and @STRICT_V58@
counts. This establishes a same-event observed contrast for the two separately
executed finite matrices; it does not make them independent tasks or identify
a causal barrier effect.

\begin{table}[!ht]
\centering
\caption{Paired matched-dispatch contrasts. Fixed-cell intervals resample 384
cells with both arms; case-cluster intervals resample eight cases with all 48
cells per case. Both use 10,000 shared-index percentile resamples and describe
only fixed-design sensitivity, not population significance.}
\label{tab:ack5-barrier-paired}
\scriptsize
\setlength{\tabcolsep}{3.2pt}
\begin{tabular}{lrrr}
\toprule
Measure & Observed & Fixed-cell 95\% interval & Case-cluster 95\% interval \\
\midrule
Intersection-rate contrast & $+@OVERLAP_RATE@$ & $[@OVERLAP_FIXED_LO@,@OVERLAP_FIXED_HI@]$ & $[@OVERLAP_CASE_LO@,@OVERLAP_CASE_HI@]$ \\
v0.58$-$v0.57 mean wall (ms) & $@WALL_MEAN@$ & $[@WALL_FIXED_LO@,@WALL_FIXED_HI@]$ & $[@WALL_CASE_LO@,@WALL_CASE_HI@]$ \\
Arm-overhead difference-in-differences (ms) & $@DID@$ & $[@DID_FIXED_LO@,@DID_FIXED_HI@]$ & $[@DID_CASE_LO@,@DID_CASE_HI@]$ \\
\bottomrule
\end{tabular}
\end{table}

The v0.58-minus-v0.57 wall-clock difference has mean @WALL_MEAN@ ms and median
@WALL_MEDIAN@ ms; scale-specific medians are @SCALE1_MED@, @SCALE16_MED@ and
@SCALE64_MED@ ms for 1, 16 and 64 lease rows. ACK5-minus-ACK4 mean wall time is
@ARM_V57@ ms in v0.57 and @ARM_V58@ ms in v0.58, giving a @DID@ ms
 difference-in-differences whose two intervals cross zero. Leave-one-case-out
ranges are @LOO_OVERLAP_LO@ to @LOO_OVERLAP_HI@ for the intersection-rate
contrast, @LOO_WALL_LO@ to @LOO_WALL_HI@ ms for mean wall delta, and
@LOO_DID_LO@ to @LOO_DID_HI@ ms for arm-overhead difference-in-differences.
Unrounded timestamps are primary: rounding to six decimal places leaves counts
unchanged, whereas rounding to three decimals would produce @ROUND1MS_V58@
v0.58 intersections and is retained only as a resolution sensitivity warning.

The raw-only analysis passes @ANALYSIS_CHECKS@/@ANALYSIS_CHECKS@ checks. An
independent auditor rereads @RAW_REREAD@ source records, regenerates both random
index streams, recomputes @BOOT_DRAWS@ bootstrap estimates and passes
@AUDIT_CHECKS@/@AUDIT_CHECKS@ checks. Both analyses add zero gated writes.
ACK5 remains unpromoted and all real-Agent metrics remain null.
"""
    for key, value in values.items():
        english = english.replace(f'@{key}@', value)
    tex = replace_once(tex, '\n\\subsection{Cross-process lifetime and optimistic commit}',
                       english + '\n\\subsection{Cross-process lifetime and optimistic commit}', 'new english section')

    validity_anchor = """Timing deltas are
paired descriptive summaries, not population significance. ACK5 remains
unpromoted and real-Agent behavior remains unmeasured."""
    validity_new = validity_anchor + """ The v0.59 comparison matches design
cells from two separate executions rather than independent tasks. Its fixed-cell
and eight-case intervals are descriptive resampling sensitivities, not causal or
population inference; the arm-overhead difference-in-differences intervals cross
zero. Primary overlaps use unrounded timestamps because millisecond rounding
changes the v0.58 count from 475 to 672. No new gated write or real-Agent result
is created."""
    tex = replace_once(tex, validity_anchor, validity_new, 'validity')

    conclusion_anchor = """This supplies observed operation-window overlap for the declared schedules, not
instruction-level simultaneity or general liveness. ACK5 remains unpromoted and
real-agent outcomes remain null."""
    conclusion_new = """This supplies observed operation-window overlap for the declared schedules, not
instruction-level simultaneity or general liveness. A preregistered raw-only
reanalysis then puts both versions on the same 768-event denominator: v0.57 has
0/768 and v0.58 has 475/768 intersections. The paired wall delta has mean
+50.102 ms and median +32.136 ms; fixed-cell and case-cluster intervals are
finite-design sensitivities, and the arm-overhead difference-in-differences
intervals cross zero. Independent recomputation passes 2,404/2,404 checks with
zero added writes. ACK5 remains unpromoted and real-agent outcomes remain null."""
    tex = replace_once(tex, conclusion_anchor, conclusion_new, 'conclusion')

    ledger = r"""
\paragraph{ACK5 matched-dispatch paired raw analysis.} Under
\path{experiments/results/ast_ack5_barrier_paired/}, the frozen analysis plan,
@ANALYSIS_CHECKS@/@ANALYSIS_CHECKS@ report, 768 paired rows, bootstrap arrays and
independent @AUDIT_CHECKS@/@AUDIT_CHECKS@ audit have SHA-256 values
\par\noindent\texttt{@PLAN_HASH@},
\par\noindent\texttt{@REPORT_HASH@},
\par\noindent\texttt{@PAIRED_HASH@},
\par\noindent\texttt{@NPZ_HASH@} and
\par\noindent\texttt{@AUDIT_HASH@}.
The preregistration generator, analyzer and independent auditor hashes are
\par\noindent\texttt{@PREREG_HASH@},
\par\noindent\texttt{@ANALYZER_HASH@} and
\par\noindent\texttt{@AUDITOR_HASH@}. Seed=2026121032 controls two PCG64 child
streams and 10,000 replicates per view. All source raw, summary, prior-analysis
and independent-audit hashes are rebound in the frozen plan. Analysis and audit
add zero writes; ACK5 is unpromoted and real-Agent metrics remain null.

"""
    for key, value in values.items():
        if key.endswith('_HASH') and len(value) == 64:
            value = value[:32] + r'}\newline\texttt{' + value[32:]
        ledger = ledger.replace(f'@{key}@', value)
    tex = replace_once(tex, '\n\\paragraph{Data and source provenance.}', '\n' + ledger + '\\paragraph{Data and source provenance.}', 'ledger')

    cn = CN.read_text(encoding='utf-8')
    cn = replace_once(cn, '版本：v0.58（2026-12-10）｜对应英文稿：CMU Working Paper v0.58',
                      '版本：v0.59（2026-12-10）｜对应英文稿：CMU Working Paper v0.59', 'cn version')
    cn58 = 'v0.58 以写者内 ready/release barrier 重跑同一 **768 条、4,224 次真实写入**计划，不加入人工 post-release 延迟；正式检查 **3852/3852**、独立审计 **14287/14287** 通过，观察到 **475/768** 个 close／末块闭区间相交。'
    cn59 = cn58 + 'v0.59 冻结回顾性 raw-only 配对计划，以相同 768 个 parallel dispatch 为分母重算两轮：v0.57 为 **0/768**、v0.58 为 **475/768**；wall-clock 配对差中位数 **+32.136 ms**，独立 **2404/2404** 审计通过。所有区间只描述固定设计敏感性，不作总体显著性或因果声明。'
    cn = replace_once(cn, cn58, cn59, 'cn abstract')

    chinese = """
**v0.59 同口径配对 raw-only 统计与稳健性。** 历史 **0/2,880** 是 required partial-peer windows，**475/768** 是每记录一个 barrier close／末块事件，不能直接作同分母提升。新分析在执行新对比前冻结计划，只重读两轮正式 raw，按案例、调度族、写者数、臂、API 和租约规模匹配 **@PAIRS@** 条记录，并在每版本中选取每记录唯一的 parallel close／chunk-2 事件；**@CELLS@** 个设计单元均保留双臂。全程不执行 writer、gate、differ 或模型。

同口径下，v0.57 为 **@V57_N@/@PAIRS@**，v0.58 为 **@V58_N@/@PAIRS@**；配对转移为 475 个 0→1、293 个 0→0，无反向转移。严格正时长相交仍分别为 **@STRICT_V57@／@STRICT_V58@**。这只能说明两次独立执行的有限矩阵在同一事件口径下的观察差异，不能把设计单元当作独立任务或识别 barrier 的因果效应。

| 配对指标 | 观测值 | 固定单元 95% 区间 | 八案例簇 95% 区间 |
|---|---:|---:|---:|
| 相交率差 | +@OVERLAP_RATE@ | [@OVERLAP_FIXED_LO@, @OVERLAP_FIXED_HI@] | [@OVERLAP_CASE_LO@, @OVERLAP_CASE_HI@] |
| v0.58−v0.57 平均 wall（ms） | @WALL_MEAN@ | [@WALL_FIXED_LO@, @WALL_FIXED_HI@] | [@WALL_CASE_LO@, @WALL_CASE_HI@] |
| 臂间开销双重差分（ms） | @DID@ | [@DID_FIXED_LO@, @DID_FIXED_HI@] | [@DID_CASE_LO@, @DID_CASE_HI@] |

wall-clock 配对差均值为 **@WALL_MEAN@ ms**、中位数为 **@WALL_MEDIAN@ ms**；1／16／64 租约行的中位差分别为 **@SCALE1_MED@／@SCALE16_MED@／@SCALE64_MED@ ms**。ACK5−ACK4 平均 wall 在 v0.57 与 v0.58 分别为 **@ARM_V57@／@ARM_V58@ ms**，双重差分为 **@DID@ ms**，两种区间均跨零。逐案例剔除后，相交率差范围为 **@LOO_OVERLAP_LO@–@LOO_OVERLAP_HI@**，平均 wall 差为 **@LOO_WALL_LO@–@LOO_WALL_HI@ ms**，双重差分为 **@LOO_DID_LO@–@LOO_DID_HI@ ms**。主分析使用未取圆时间戳：保留六位小数时计数不变，保留三位小数会把 v0.58 相交数变为 **@ROUND1MS_V58@**，仅作为分辨率敏感性警告。

分析通过 **@ANALYSIS_CHECKS@/@ANALYSIS_CHECKS@**；独立审计重读 **@RAW_REREAD@** 条源记录，重建两条随机索引流，重算 **@BOOT_DRAWS@** 个 bootstrap 估计并通过 **@AUDIT_CHECKS@/@AUDIT_CHECKS@**。新增门禁写入为 0；ACK5 未晋升，真实 Agent 指标继续为空。

"""
    for key, value in values.items():
        chinese = chinese.replace(f'@{key}@', value)
    cn_anchor = '索引化租约在 1,000、5,000、20,000 条时'
    cn = replace_once(cn, cn_anchor, chinese + cn_anchor, 'cn section')

    cn_validity = 'v0.58 只在上述有限单元中增加写者内 handshake，且没有 post-release 人工延迟；其闭区间相交不是指令级同时执行或任意调度活性证明，配对耗时差也不是总体显著性。ACK5 未晋升，真实 Agent 仍未测量。'
    cn_validity_new = cn_validity + 'v0.59 配对的是两次独立执行中的相同设计单元，不是独立任务样本；固定单元与八案例簇区间只描述重加权敏感性，臂间开销双重差分区间跨零。主结果使用未取圆时间戳，因为毫秒取圆会把 v0.58 的 475 改为 672；本轮没有新增门禁写入或真实 Agent 结果。'
    cn = replace_once(cn, cn_validity, cn_validity_new, 'cn validity')

    cn_conclusion = 'v0.58 再用写者内 ready/release barrier 重复全部 **4,224 次真实写入**，不加入人工 post-release 延迟；正式 **3852/3852**、独立 **14287/14287** 通过，观察到 **475/768** 个 close／末块区间相交。这只补足有限调度的操作窗口重叠证据，不冒充指令级同时执行或一般活性；ACK5 未晋升，真实 Agent 结果仍为空。'
    cn_conclusion_new = cn_conclusion + '\n\nv0.59 以同一 **768 事件**分母重新配对两轮 raw：v0.57 为 **0/768**、v0.58 为 **475/768**；wall 差均值 **+50.102 ms**、中位数 **+32.136 ms**，独立 **2404/2404** 重算通过且零新增写入。固定单元和案例簇区间不作总体推断，臂间开销双重差分区间跨零；ACK5 未晋升，真实 Agent 结果仍为空。'
    cn = replace_once(cn, cn_conclusion, cn_conclusion_new, 'cn conclusion')

    cn_ledger = """
- v0.59 同口径配对 raw-only 分析：固定 seed=`2026121032`，分析计划 SHA-256=`@PLAN_HASH@`，**@ANALYSIS_CHECKS@/@ANALYSIS_CHECKS@** 报告=`@REPORT_HASH@`，768 条 paired rows=`@PAIRED_HASH@`，两组各 10,000 次重采样 NPZ=`@NPZ_HASH@`，独立 **@AUDIT_CHECKS@/@AUDIT_CHECKS@** 审计=`@AUDIT_HASH@`。预注册生成器=`@PREREG_HASH@`，分析器=`@ANALYZER_HASH@`，独立审计器=`@AUDITOR_HASH@`。两条 PCG64 子流、全部索引和 140,000 个估计均保留；两轮源 raw／summary／历史分析／独立审计哈希在计划中重新绑定。新增门禁写入为 0；ACK5 未晋升，真实 Agent 指标为空。

"""
    for key, value in values.items():
        cn_ledger = cn_ledger.replace(f'@{key}@', value)
    cn = replace_once(cn, '\n\nv0.7–v0.58 的主要回填链为：', '\n' + cn_ledger + '\nv0.7–v0.59 的主要回填链为：', 'cn ledger')
    chain_tail = '写者内 ready/release barrier、无 post-release 人工延迟、768 条记录、4,224 次真实写入、ACK5 零漏拒／零误拒、61/61 预注册、3852/3852 正式检查、14287/14287 独立审计及 475/768 个实际闭区间相交（有限机制观察，未晋升，真实 Agent 空值）。旧 v0.4 中文稿已独立冻结，不与本版混用。'
    chain_new = chain_tail.replace('）。旧', '）→ 同口径 768 事件配对 raw-only 重算、0/768 对 475/768、wall 差中位 +32.136 ms、19634/19634 分析、2404/2404 独立审计、140,000 个 bootstrap 估计与毫秒取圆敏感性（零新增写入，未晋升，真实 Agent 空值）。旧')
    cn = replace_once(cn, chain_tail, chain_new, 'cn chain')
    TEX.write_text(tex, encoding='utf-8')
    CN.write_text(cn, encoding='utf-8')

    prebuild = {
        'schema': 'ack5-v59-paper-update-prebuild-v1',
        'created_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
        'version': 'v0.59', 'status': 'sources_updated_pending_build',
        'analysis_sha256': sha(REPORT), 'independent_audit_sha256': sha(AUDIT),
        'preregistration_sha256': sha(PLAN), 'paired_rows_sha256': sha(PAIRED),
        'bootstrap_replicates_sha256': sha(NPZ),
        'tex_prebuild_sha256': sha(TEX), 'chinese_prebuild_sha256': sha(CN),
        'primary': p, 'real_gated_writes_added': 0, 'ack5_promoted': False,
        'real_agent': report['real_agent'],
    }
    path = OUT / 'PAPER_UPDATE_PREBUILD.json'
    path.write_text(json.dumps(prebuild, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': prebuild['status'], 'version': 'v0.59',
                      'tex_sha256': prebuild['tex_prebuild_sha256'],
                      'chinese_sha256': prebuild['chinese_prebuild_sha256'],
                      'report': str(path), 'report_sha256': sha(path)}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
