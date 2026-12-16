#!/usr/bin/env python3
"""Freeze v0.59 campaign state and build the paired-analysis evidence archive."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import zipfile

R = Path('/home/user/Doubao/chats/38458499645828354')
E = R / 'experiments'
O = E / 'results/ast_ack5_barrier_paired'
NOW = datetime.now(timezone(timedelta(hours=8))).isoformat()
REAL = {'execution_ready': False, 'cir': None, 'delta': None, 'pi': None, 'pi_obs': None,
        'wall': None, 'tail': None, 'throughput': None, 'tokens': None, 'uptake': None}


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def atomic_json(path, value):
    tmp = path.with_name(path.name + f'.tmp-{os.getpid()}')
    dump(tmp, value)
    os.replace(tmp, path)


analysis = load(O / 'PAIRED_ANALYSIS.json')
independent = load(O / 'INDEPENDENT_AUDIT.json')
visual = load(R / 'paper/visual_review_v59.json')
repeat = load(R / 'paper/visual_repeat_v59.json')
joint = load(R / 'paper/audit_v59.json')
plan = load(O / 'ANALYSIS_PREREGISTRATION.json')
assert analysis['status'] == independent['status'] == visual['status'] == repeat['status'] == joint['status'] == 'passed'
assert analysis['checks_passed'] == analysis['checks_total'] == 19634
assert independent['checks_passed'] == independent['checks_total'] == 2404
assert visual['checks_passed'] == visual['checks_total'] == 44
assert repeat['checks_passed'] == repeat['checks_total'] == 12
assert joint['checks_passed'] == joint['checks_total'] == 22221
assert analysis['primary']['v57_matched_dispatch_intersections'] == 0
assert analysis['primary']['v58_matched_dispatch_intersections'] == 475
assert analysis['real_gated_writes_added'] == independent['new_gated_writes'] == joint['new_gated_writes'] == 0
for path, key in ((R / 'paper/main.pdf', 'pdf_sha256'), (R / 'paper/main.tex', 'tex_sha256'),
                  (R / '论文初稿_零配合多Agent写时协调.md', 'chinese_sha256')):
    assert sha(path) == joint[key]
assert visual['pdf_sha256'] == repeat['pdf_sha256'] == sha(R / 'paper/main.pdf')

rollbacks = {R / 'paper/main_v59.pdf': R / 'paper/main.pdf',
             R / 'paper/main_v59.tex': R / 'paper/main.tex',
             E / 'results/chinese_draft_v59.md': R / '论文初稿_零配合多Agent写时协调.md'}
for dst, src in rollbacks.items():
    if dst.exists():
        assert sha(dst) == sha(src), f'rollback mismatch: {dst}'
    else:
        shutil.copy2(src, dst)
    assert sha(dst) == sha(src)

p = analysis['primary']
fixed = analysis['bootstrap']['fixed_cell']['metrics']
case = analysis['bootstrap']['case_cluster']['metrics']
paper_update = {
    'schema': 'paper-v59-release-v1', 'created_at': NOW, 'status': 'passed', 'version': 'v0.59',
    'cmu': {'path': 'paper/main.pdf', 'pages': 86, 'sha256': sha(R / 'paper/main.pdf'),
            'tex_sha256': sha(R / 'paper/main.tex'),
            'build_log': 'experiments/campaign/logs/paper-v59-build-final-02.log', 'build_diagnostics': 'clean'},
    'chinese': {'path': '论文初稿_零配合多Agent写时协调.md', 'sha256': sha(R / '论文初稿_零配合多Agent写时协调.md')},
    'visual': {'path': 'paper/visual_review_v59.json', 'checks': '44/44', 'direct_pages': '12/12',
               'sha256': sha(R / 'paper/visual_review_v59.json'), 'geometry_pages': 86},
    'repeat': {'path': 'paper/visual_repeat_v59.json', 'checks': '12/12', 'sha256': sha(R / 'paper/visual_repeat_v59.json')},
    'joint_audit': {'path': 'paper/audit_v59.json', 'checks': '22221/22221', 'sha256': sha(R / 'paper/audit_v59.json')},
    'paired_analysis': {'seed': 2026121032, 'new_gated_writes': 0, 'paired_records': 768, 'paired_cells': 384,
                        'v57_intersections': '0/768', 'v58_intersections': '475/768',
                        'wall_delta_mean_ms': p['wall_delta_mean_ms'], 'wall_delta_median_ms': p['wall_delta_median_ms'],
                        'arm_overhead_did_mean_ms': p['arm_overhead_did_mean_ms'],
                        'analysis_checks': '19634/19634', 'independent_checks': '2404/2404',
                        'bootstrap_estimates_independently_recomputed': 140000,
                        'preregistration_sha256': sha(O / 'ANALYSIS_PREREGISTRATION.json'),
                        'analysis_sha256': sha(O / 'PAIRED_ANALYSIS.json'),
                        'paired_rows_sha256': sha(O / 'paired_rows.jsonl'),
                        'bootstrap_sha256': sha(O / 'bootstrap_replicates.npz'),
                        'independent_audit_sha256': sha(O / 'INDEPENDENT_AUDIT.json')},
    'rollbacks': {str(path.relative_to(R)): sha(path) for path in rollbacks},
    'v58_rollback_unchanged': True, 'ack5_promoted': False, 'stable_default_modified': False,
    'population_significance_claimed': False, 'causal_effect_claimed': False, 'real_agent': REAL,
    'scope': 'Retrospective matched design cells from two separate finite mechanism executions; descriptive resampling only; no independent-task, population, causal, instruction-level, arbitrary-schedule or real-Agent claim.',
}
dump(O / 'PAPER_UPDATE.json', paper_update)

milestone = f'''# v0.59 里程碑：v0.57／v0.58 同口径配对 raw-only 分析

时间：{NOW}

## 新分析（零新增门禁写入）

- 固定 seed=`2026121032`，在新对比执行前冻结回顾性分析计划及两轮输入哈希。按案例、调度族、写者数、臂、API、租约规模匹配 **768 条记录／384 个双臂设计单元**，统一选取每记录一个 parallel close／chunk-2 事件。
- 同口径下 v0.57 为 **0/768**、v0.58 为 **475/768**；475 个 0→1、293 个 0→0，无反向转移。历史 0/2,880 与 475/768 不再直接作同分母比较。
- v0.58−v0.57 wall 差均值 **{p['wall_delta_mean_ms']:.3f} ms**、中位数 **{p['wall_delta_median_ms']:.3f} ms**；固定单元区间 [{fixed['wall_delta']['ci95_percentile'][0]:.3f}, {fixed['wall_delta']['ci95_percentile'][1]:.3f}]，八案例簇区间 [{case['wall_delta']['ci95_percentile'][0]:.3f}, {case['wall_delta']['ci95_percentile'][1]:.3f}]。臂间开销双重差分为 **{p['arm_overhead_did_mean_ms']:.3f} ms**，两种区间均跨零。
- 严格正时长相交仍为 0／475；毫秒取圆会把 v0.58 变为 672，主结果保留未取圆时间戳。逐案例剔除、分层和租约规模结果全部写入报告。
- 分析 **19634/19634**；独立审计 **2404/2404**，重读两轮共 1,536 条 raw，重建 3,920,000 个随机索引并重算 **140,000** 个 bootstrap 估计。新增门禁写入为 0。

## 论文与失败链

- CMU／中文升级 **v0.59**，CMU **86 页**。定向视觉 **12/12**、独立复渲染 **12/12**、联合审计 **22221/22221**；首轮视觉锚点 **31/32** 和首轮联合 **22220/22221** 均保留并修复，未改数据。
- 结果只描述两次独立执行的有限设计单元，不是独立任务样本、总体显著性、因果效应、指令级同时执行或任意调度活性。ACK5 未晋升，真实 Agent 全部指标为空。

## 关键哈希

- 预注册：`{sha(O / 'ANALYSIS_PREREGISTRATION.json')}`
- 分析：`{sha(O / 'PAIRED_ANALYSIS.json')}`
- paired rows：`{sha(O / 'paired_rows.jsonl')}`
- bootstrap：`{sha(O / 'bootstrap_replicates.npz')}`
- 独立审计：`{sha(O / 'INDEPENDENT_AUDIT.json')}`
- PDF：`{sha(R / 'paper/main.pdf')}`
- TeX：`{sha(R / 'paper/main.tex')}`
- 中文：`{sha(R / '论文初稿_零配合多Agent写时协调.md')}`
- 联合审计：`{sha(R / 'paper/audit_v59.json')}`
'''
(E / 'results/MILESTONE_v59.md').write_text(milestone, encoding='utf-8')

handoff = f'''# v0.59 复现与接续说明

1. 冻结计划：`experiments/results/ast_ack5_barrier_paired/ANALYSIS_PREREGISTRATION.json`，先于新 matched-dispatch 对比；seed=2026121032，两轮源文件哈希均在计划内。
2. `PAIRED_ANALYSIS.json` 为 19634/19634；`paired_rows.jsonl` 为 768 条同设计单元配对；`bootstrap_replicates.npz` 保存固定单元与八案例簇全部索引和估计。
3. `INDEPENDENT_AUDIT.json` 为 2404/2404，独立重读 1,536 条源 raw 并重算 140,000 个 bootstrap 估计；没有执行 writer、gate、differ 或模型。
4. 当前论文为 v0.59：`paper/main.pdf`、`paper/main.tex`、中文主稿、`paper/visual_review_v59.json`、`paper/visual_repeat_v59.json`、`paper/audit_v59.json`。v0.59 回退已冻结，v0.58 回退不变。
5. `paper/visual_review_v59_pending01.json` 保留 Unicode 数学负号导致的 31/32 锚点失败；`paper/audit_v59_failed01.json` 保留 22220/22221 的错误语义锚点。两者均只修审计锚点，未改 raw 或论文结论。
6. ACK5 未晋升，真实 Agent 指标为空。下一项为同进程 AB/BA barrier 消融与顺序效应实验，目标是降低两次分开执行的时序混杂；须先开发验证和独立预注册，不提前宣称因果或一般活性。
'''
(E / 'results/HANDOFF_v59.md').write_text(handoff, encoding='utf-8')

research_path = E / 'campaign/research_log.md'
research_entry = f'''\n# 里程碑：同口径配对 raw-only 与 v0.59（{NOW}）\n\n- seed=2026121032；768对／384双臂单元，零新增门禁写入。v0.57同事件0/768，v0.58为475/768；wall差均值{p['wall_delta_mean_ms']:.3f}ms、中位{p['wall_delta_median_ms']:.3f}ms。臂间开销双重差分{p['arm_overhead_did_mean_ms']:.3f}ms，两区间跨零；毫秒取圆敏感性672保留。\n- 分析19634/19634，独立2404/2404，重读1536条raw并重算140000个bootstrap估计。86页论文，视觉12/12、复渲染12/12、联合22221/22221。失败31/32与22220/22221留痕修复。未晋升，真实Agent=null。\n- 下一项：同进程AB/BA barrier消融与顺序效应，先开发和独立预注册，不把有限调度外推为总体或因果结论。\n'''
if '# 里程碑：同口径配对 raw-only 与 v0.59' not in research_path.read_text(encoding='utf-8'):
    with research_path.open('a', encoding='utf-8') as f:
        f.write(research_entry)
daily_path = E / 'campaign/daily/2026-12-10.md'
daily_entry = f'''\n## v0.59 同口径配对统计闭合（{NOW[11:16]}）\n\n- 零新增写入；同分母0/768对475/768，wall差中位+32.136ms；19634/19634分析、2404/2404独立重算、140000个bootstrap估计。86页英中稿，12/12视觉、12/12复渲染、22221/22221联合审计。ACK5未晋升，真实Agent=null。\n'''
if '## v0.59 同口径配对统计闭合' not in daily_path.read_text(encoding='utf-8'):
    with daily_path.open('a', encoding='utf-8') as f:
        f.write(daily_entry)

qpath = E / 'campaign/queue.json'
queue = load(qpath)
task_id = 'ast-ack5-barrier-paired-v59'
task = next((t for t in queue['tasks'] if t['id'] == task_id), None)
if task is None:
    task = {'id': task_id, 'kind': 'raw_only_paired_analysis', 'created_at': NOW, 'attempts': 1}
    queue['tasks'].append(task)
task.update(status='completed', completed_at=NOW,
            summary='768 matched records/384 cells; v57 0/768 and v58 475/768 same-event intersections; wall median +32.136 ms; 19634/19634 analysis, 2404/2404 independent, 140000 bootstrap estimates; v0.59 audited; zero new writes; unpromoted, real Agent null')
next_id = 'ast-ack5-interleaved-barrier-ablation-v60'
next_task = next((t for t in queue['tasks'] if t['id'] == next_id), None)
if next_task is None:
    next_task = {'id': next_id, 'kind': 'mechanism_ablation', 'created_at': NOW, 'status': 'pending',
                 'summary': 'Same-process AB/BA barrier ablation and order effects; development and independent preregistration before new writes'}
    queue['tasks'].append(next_task)
counts = {s: sum(t['status'] == s for t in queue['tasks']) for s in ('completed', 'in_progress', 'pending')}
queue['counts'] = queue['queue_counts'] = counts
queue['updated_at'] = NOW
atomic_json(qpath, queue)

next_description = 'Same-process AB/BA barrier ablation and order-effect controls; development and independent preregistration before real writes; no population or real-Agent claim'
hp = E / 'campaign/heartbeat.json'
heartbeat = load(hp)
heartbeat.update(updated_at=NOW, timestamp=NOW, last_tick=NOW, iteration=max(heartbeat.get('iteration', 95), 96),
                 status='completed_paired_raw_analysis_v59_next_interleaved_ablation', active=[], queue=counts,
                 queue_counts=counts, next_task=next_description,
                 process_recovery={'unexpected_experiment_processes': 0, 'defunct_processes': 0, 'checked_at': NOW,
                                   'action': 'raw-only iteration completed; no writer started and no interrupted process'})
heartbeat['papers'] = {'cmu_pdf': 'paper/main.pdf', 'cmu_pdf_sha256': sha(R / 'paper/main.pdf'),
                       'cmu_tex_sha256': sha(R / 'paper/main.tex'), 'chinese_sha256': sha(R / '论文初稿_零配合多Agent写时协调.md'),
                       'pages': 86, 'version': 'v0.59', 'audit': 'paper/audit_v59.json',
                       'audit_sha256': sha(R / 'paper/audit_v59.json'), 'visual': 'paper/visual_review_v59.json',
                       'visual_sha256': sha(R / 'paper/visual_review_v59.json'), 'repeat_sha256': sha(R / 'paper/visual_repeat_v59.json'),
                       'checks': '22221/22221', 'visual_checks': '44/44', 'repeat_checks': '12/12'}
heartbeat['experiment_anchor'] = {'paired_analysis': 'experiments/results/ast_ack5_barrier_paired/PAIRED_ANALYSIS.json',
                                  'paired_independent_audit': 'experiments/results/ast_ack5_barrier_paired/INDEPENDENT_AUDIT.json',
                                  'matched_intersections': 'v57=0/768; v58=475/768', 'new_gated_writes': 0,
                                  'ack5_promoted': False, 'real_agent': 'all null'}
heartbeat.pop('current_experiment', None)
progress = f'{NOW} v0.59闭合：同口径0/768对475/768，wall差中位+32.136ms；19634/19634、2404/2404、联合22221/22221；零新增写入，未晋升，真实Agent=null'
if not any('v0.59闭合：同口径0/768对475/768' in item for item in heartbeat.setdefault('progress_history', [])):
    heartbeat['progress_history'].append(progress)
atomic_json(hp, heartbeat)
rec_path = E / 'campaign/recovery.json'
recovery = load(rec_path)
recovery.update(updated_at=NOW, task=task_id, status='completed_paired_raw_analysis_v59_next_interleaved_ablation',
                active=[], queue=counts, next_task=next_description,
                process_recovery=heartbeat['process_recovery'], papers=heartbeat['papers'])
if progress not in recovery.setdefault('history', []):
    recovery['history'].append(progress)
atomic_json(rec_path, recovery)

payload = {}
def add(arc, path):
    if not path.is_file():
        raise FileNotFoundError(path)
    if arc in payload:
        raise ValueError('duplicate archive member: ' + arc)
    payload[arc] = path

for arc, path in {'paper/main.pdf': R / 'paper/main.pdf', 'paper/main.tex': R / 'paper/main.tex',
                  'paper/chinese.md': R / '论文初稿_零配合多Agent写时协调.md',
                  'paper/audit_v59.json': R / 'paper/audit_v59.json',
                  'paper/visual_review_v59.json': R / 'paper/visual_review_v59.json',
                  'paper/visual_repeat_v59.json': R / 'paper/visual_repeat_v59.json',
                  'results/MILESTONE_v59.md': E / 'results/MILESTONE_v59.md',
                  'results/HANDOFF_v59.md': E / 'results/HANDOFF_v59.md'}.items():
    add(arc, path)
for item in visual['images']:
    add(f"paper/preview/page-{item['page']:03d}.png", Path(item['path']))
for name in ('visual_review_v59_pending01.json', 'visual_review_v59_precheck02.json', 'audit_v59_failed01.json'):
    add('paper/failures/' + name, R / 'paper' / name)
for name in ('ANALYSIS_PREREGISTRATION.json', 'PAIRED_ANALYSIS.json', 'paired_rows.jsonl',
             'bootstrap_replicates.npz', 'INDEPENDENT_AUDIT.json', 'PAPER_UPDATE_PREBUILD.json', 'PAPER_UPDATE.json'):
    add('paired/' + name, O / name)
for version, prefix in (('v57', 'experiments/results/ast_ack5_adversarial_scale/formal02'),
                        ('v58', 'experiments/results/ast_ack5_barrier_overlap/formal01')):
    for name in ('PREREGISTRATION.json', 'PREREGISTRATION_AUDIT.json', 'runs.jsonl', 'summary.json',
                 'INDEPENDENT_AUDIT.json', 'OVERLAP_TIMING_ANALYSIS.json'):
        add(f'sources/{version}/{name}', R / prefix / name)
for name in ('preregister_ack5_barrier_paired.py', 'analyze_ack5_barrier_paired.py',
             'audit_ack5_barrier_paired.py', 'update_paper_v59_paired.py', 'visual_review_v59.py',
             'repeat_visual_v59.py', 'audit_cmu_v59.py', 'finalize_release_v59.py'):
    add('code/' + name, E / 'pipeline' / name)
log_paths = []
for pattern in ('*paired*.log', 'paper-v59*.log', 'visual-v59*.log', 'audit-v59*.log'):
    log_paths.extend((E / 'campaign/logs').glob(pattern))
for path in sorted(set(log_paths)):
    add('logs/' + path.name, path)
for name in ('queue.json', 'heartbeat.json', 'recovery.json', 'research_log.md', 'daily/2026-12-10.md'):
    add('campaign/' + name, E / 'campaign' / name)
credential_hits = [arc for arc in payload if any(x in arc.lower() for x in ('.env', 'id_rsa', 'credential', 'cookie', 'secret', 'token'))]
assert not credential_hits, credential_hits
entries = []
for arc, path in sorted(payload.items()):
    tier = ('source_mechanism_raw' if arc.startswith('sources/') and arc.endswith('runs.jsonl')
            else 'source_mechanism_audit' if arc.startswith('sources/')
            else 'derived_raw_only' if arc.startswith('paired/') else 'code' if arc.startswith('code/')
            else 'log' if arc.startswith('logs/') else 'campaign' if arc.startswith('campaign/')
            else 'paper' if arc.startswith('paper/') else 'milestone')
    entries.append({'archive_path': arc, 'source_path': str(path), 'bytes': path.stat().st_size,
                    'sha256': sha(path), 'evidence_tier': tier})
manifest = {'schema': 'ack5-v59-paired-evidence-manifest-v1', 'created_at': NOW,
            'payload_files': len(entries), 'payload_bytes': sum(x['bytes'] for x in entries), 'members': entries,
            'new_gated_writes': 0, 'source_real_writes_not_rerun': {'v57': 4224, 'v58': 4224},
            'matched_intersections': {'v57': '0/768', 'v58': '475/768'},
            'analysis_checks': '19634/19634', 'independent_checks': '2404/2404', 'joint_checks': '22221/22221',
            'ack5_promoted': False, 'population_significance_claimed': False, 'causal_effect_claimed': False,
            'real_agent': REAL, 'credential_path_hits': credential_hits}
manifest_path = O / 'ACK5_V59_PAIRED_EVIDENCE_MANIFEST.json'
dump(manifest_path, manifest)
zip_path = O / 'ACK5_V59_PAIRED_EVIDENCE.zip'
if zip_path.exists():
    raise FileExistsError(zip_path)
with zipfile.ZipFile(zip_path, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as z:
    for entry in entries:
        z.write(payload[entry['archive_path']], entry['archive_path'])
    z.writestr('MANIFEST.json', json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
with zipfile.ZipFile(zip_path) as z:
    assert z.testzip() is None
    names = z.namelist()
    assert len(names) == len(entries) + 1 and len(set(names)) == len(names)
    assert set(names) == {x['archive_path'] for x in entries} | {'MANIFEST.json'}
    assert json.loads(z.read('MANIFEST.json')) == manifest
    for entry in entries:
        data = z.read(entry['archive_path'])
        assert len(data) == entry['bytes'] and hashlib.sha256(data).hexdigest() == entry['sha256']
verification = {'schema': 'ack5-v59-paired-evidence-verification-v1', 'created_at': NOW, 'status': 'passed',
                'zip_bytes': zip_path.stat().st_size, 'zip_sha256': sha(zip_path),
                'payload_members_reread': len(entries), 'manifest_reread': True, 'crc': 'passed',
                'member_set': 'exact', 'all_member_bytes_and_sha256': 'passed',
                'new_gated_writes': 0, 'ack5_promoted': False, 'real_agent': REAL}
dump(O / 'ACK5_V59_PAIRED_EVIDENCE_VERIFICATION.json', verification)
print(json.dumps({'status': 'passed', 'version': 'v0.59', 'matched_intersections': '0/768 vs 475/768',
                  'wall_median_ms': round(p['wall_delta_median_ms'], 3), 'analysis_checks': '19634/19634',
                  'independent_checks': '2404/2404', 'joint_checks': '22221/22221',
                  'pdf_sha256': sha(R / 'paper/main.pdf'), 'zip': str(zip_path),
                  'zip_members': len(entries) + 1, 'zip_bytes': zip_path.stat().st_size,
                  'zip_sha256': sha(zip_path), 'payload_reread': f'{len(entries)}/{len(entries)}',
                  'new_gated_writes': 0, 'real_agent': 'all null'}, ensure_ascii=False, indent=2))
