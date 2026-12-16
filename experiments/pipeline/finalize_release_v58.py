#!/usr/bin/env python3
"""Finalize v0.58 rollback, campaign state, milestone and verified evidence ZIP."""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import zipfile

R = Path('/home/user/Doubao/chats/38458499645828354')
E = R / 'experiments'
O = E / 'results/ast_ack5_barrier_overlap'
D = O / 'development01'
F = O / 'formal01'
NOW = datetime.now(timezone(timedelta(hours=8))).isoformat()


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def dump(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def load(path: Path):
    return json.loads(path.read_text(encoding='utf-8'))


def atomic_json(path: Path, value: dict) -> None:
    tmp = path.with_name(path.name + f'.tmp-{os.getpid()}')
    dump(tmp, value)
    os.replace(tmp, path)


summary, independent = load(F / 'summary.json'), load(F / 'INDEPENDENT_AUDIT.json')
visual, audit = load(R / 'paper/visual_review_v58.json'), load(R / 'paper/audit_v58.json')
analysis, postchain = load(F / 'OVERLAP_TIMING_ANALYSIS.json'), load(F / 'POSTCHAIN.json')
dev_summary, dev_analysis = load(D / 'summary.json'), load(D / 'OVERLAP_TIMING_ANALYSIS.json')
assert summary['status'] == 'passed' and summary['raw_records'] == 768 and summary['real_gated_writes'] == 4224
assert summary['checks_passed'] == summary['checks_total']
assert independent['status'] == 'passed' and independent['checks_passed'] == independent['checks_total']
assert visual['status'] == 'passed' and visual['checks_passed'] == visual['checks_total']
assert audit['status'] == 'passed' and audit['checks_passed'] == audit['checks_total']
assert analysis['status'] == 'passed' and analysis['barrier_events'] == 768
assert postchain['status'] == 'passed' and postchain['new_gated_writes'] == 0
for path, key in ((R / 'paper/main.pdf', 'pdf'), (R / 'paper/main.tex', 'tex'),
                  (R / '论文初稿_零配合多Agent写时协调.md', 'chinese'),
                  (R / 'paper/visual_review_v58.json', 'visual')):
    if sha(path) != audit['artifact_hashes'][key]:
        raise RuntimeError(f'joint-audit artifact mismatch: {path}')
if visual['pdf_sha256'] != sha(R / 'paper/main.pdf') or analysis['raw_runs_sha256'] != sha(F / 'runs.jsonl'):
    raise RuntimeError('visual/raw binding mismatch')
if independent['independent_barrier_overlap']['counts']['intersections'] != analysis['observed_interval_intersections']:
    raise RuntimeError('independent/raw-only overlap mismatch')

rollbacks = {R / 'paper/main_v58.pdf': R / 'paper/main.pdf',
             R / 'paper/main_v58.tex': R / 'paper/main.tex',
             E / 'results/chinese_draft_v58.md': R / '论文初稿_零配合多Agent写时协调.md'}
for destination, source in rollbacks.items():
    if destination.exists():
        if sha(destination) != sha(source):
            raise RuntimeError(f'existing rollback mismatch: {destination}')
    else:
        shutil.copy2(source, destination)
    if sha(destination) != sha(source):
        raise RuntimeError(f'rollback mismatch: {destination}')

formal_checks = f"{summary['checks_passed']}/{summary['checks_total']}"
independent_checks = f"{independent['checks_passed']}/{independent['checks_total']}"
overlap_count = analysis['observed_interval_intersections']
paper_update = {
    'schema': 'paper-v58-release-v1', 'created_at': NOW, 'status': 'passed', 'version': 'v0.58',
    'cmu': {'path': 'paper/main.pdf', 'pages': visual['pdf_pages'], 'sha256': sha(R / 'paper/main.pdf'),
            'tex_sha256': sha(R / 'paper/main.tex'), 'build_log': visual['campaign_build_log'],
            'build_diagnostics': visual['build_diagnostics']},
    'chinese': {'path': '论文初稿_零配合多Agent写时协调.md', 'sha256': sha(R / '论文初稿_零配合多Agent写时协调.md')},
    'visual': {'path': 'paper/visual_review_v58.json', 'checks': f"{visual['checks_passed']}/{visual['checks_total']}",
               'sha256': sha(R / 'paper/visual_review_v58.json'), 'pages': [p['page'] for p in visual['pages']],
               'geometry_pages': visual['pdf_pages']},
    'joint_audit': {'path': 'paper/audit_v58.json', 'checks': f"{audit['checks_passed']}/{audit['checks_total']}",
                    'sha256': sha(R / 'paper/audit_v58.json')},
    'mechanism': {'seed': 2026121031, 'raw_records': 768, 'real_gated_writes': 4224,
                  'scored_decisions_per_arm': 384, 'writes_per_arm': 2112,
                  'ack5_missed_refusal': 0, 'ack5_false_refusal': 0,
                  'ack4_missed_refusal': 144, 'ack4_false_refusal': 48,
                  'formal_checks': formal_checks, 'independent_checks': independent_checks,
                  'artifact_files_rehashed': independent['artifact_files_rehashed'],
                  'raw_sha256': sha(F / 'runs.jsonl'), 'summary_sha256': sha(F / 'summary.json'),
                  'independent_audit_sha256': sha(F / 'INDEPENDENT_AUDIT.json'),
                  'overlap_analysis_sha256': sha(F / 'OVERLAP_TIMING_ANALYSIS.json'),
                  'postchain_sha256': sha(F / 'POSTCHAIN.json')},
    'observed_overlap': {'barrier_events': 768, 'interval_intersections': overlap_count,
                         'positive_intersection_required_for_gate': False,
                         'artificial_post_release_delay': False,
                         'interpretation': analysis['interpretation']},
    'development': {'records': 16, 'real_gated_writes': 104, 'checks': '92/92',
                    'analysis_checks': '103/103', 'interval_intersections': '8/16',
                    'excluded_from_formal_denominator': True,
                    'analyzer_failure': 'single-partial-peer AssertionError preserved; raw and summary unchanged'},
    'rollbacks': {str(p.relative_to(R)): sha(p) for p in rollbacks},
    'v57_rollback_unchanged': True, 'ack5_promoted': False, 'stable_default_modified': False,
    'real_agent': {'execution_ready': False, 'cir': None, 'delta': None, 'pi': None, 'pi_obs': None},
    'scope': 'Selected lexical cases, two finite schedule families, three/four writers and 1/16/64 lease rows with writer-internal ready/release; no instruction-level, arbitrary-schedule, population or real-Agent claim.',
}
dump(F / 'PAPER_UPDATE.json', paper_update)

milestone = f'''# v0.58 里程碑：ACK5 写者内 barrier 真实重叠调度

时间：{NOW}

## 新实测

- 固定 seed=`2026121031`；独立预注册 **61/61**，16 个新鲜静态差分符合预言。完整重复 **768 条记录、4,224 次真实 `LD_PRELOAD` 写入**，唯一新增机制为写者内 ready/release barrier；无人工 sleep 或其他 post-release 延迟。
- 每臂 **2,112 次写入、384 个计分决策**。ACK5 **0 漏拒、0 误拒**；ACK4 保留预注册 **144 漏拒、48 误拒**。正式检查 **{formal_checks}**；独立审计 **{independent_checks}**，重读 **{independent['artifact_files_rehashed']:,}** 个证据文件，新增写入为 0。
- raw-only 分析 **{analysis['checks_passed']}/{analysis['checks_total']}**，在 **768** 个 barrier 事件中观察 **{overlap_count}** 个 close／末块闭区间相交。独立审计另行重算相同数量；不冒充指令级同时执行。

## 失败保留与论文

- development01 为 **16 条、104 次写入、92/92**；首个分析器 single-partial-peer 错误断言保留，修正后 **103/103、8/16** 相交，不进入正式分母。正式首轮脚本 f-string 语法失败也仅属开发工具预检，已留痕，未改正文或 raw。
- CMU／中文升级 **v0.58**；CMU **{visual['pdf_pages']} 页**，构建与全页几何通过，定向视觉 **{visual['checks_passed']}/{visual['checks_total']}**，联合审计 **{audit['checks_passed']}/{audit['checks_total']}**。
- 结论只覆盖八类案例、两类有限调度、3／4 写者和三层租约规模；不是总体显著性、任意调度活性、ACK5 晋升或真实 Agent 结果。真实 Agent 全部指标为空。

## 关键哈希

- raw：`{sha(F / 'runs.jsonl')}`
- summary：`{sha(F / 'summary.json')}`
- 独立审计：`{sha(F / 'INDEPENDENT_AUDIT.json')}`
- 重叠分析：`{sha(F / 'OVERLAP_TIMING_ANALYSIS.json')}`
- postchain：`{sha(F / 'POSTCHAIN.json')}`
- CMU PDF：`{sha(R / 'paper/main.pdf')}`
- CMU TeX：`{sha(R / 'paper/main.tex')}`
- 中文：`{sha(R / '论文初稿_零配合多Agent写时协调.md')}`
- 视觉：`{sha(R / 'paper/visual_review_v58.json')}`
- 联合审计：`{sha(R / 'paper/audit_v58.json')}`
'''
(E / 'results/MILESTONE_v58.md').write_text(milestone, encoding='utf-8')

handoff = f'''# v0.58 复现与接续说明

1. 正式入口：`experiments/results/ast_ack5_barrier_overlap/formal01/PREREGISTRATION.json`；独立授权 `PREREGISTRATION_AUDIT.json` 为 61/61，先于正式写入。
2. 机制 raw：`formal01/runs.jsonl`，768 条 JSONL、4,224 次真实写入；summary 为 {formal_checks}。完整工作树在 `formal01/work`，增量 ZIP 不替代该工作树。
3. 独立审计：`formal01/INDEPENDENT_AUDIT.json`，{independent_checks}，重读 {independent['artifact_files_rehashed']:,} 个文件且不新增写入；ready/release、PID、角色、阶段与 release 后操作入口均独立重读。
4. `OVERLAP_TIMING_ANALYSIS.json` 只从 raw 重算 barrier、close／末块时间窗和配对耗时，新增写入为 0；{overlap_count}/768 个实际区间相交不冒充指令级同时执行。
5. development01 的 104 次写入、92/92 和修正后 103/103、8/16 排除正式分母；`ANALYZER_FAILURE01.json` 保留 single-partial-peer 错误假设。`POSTCHAIN.json` 记录唯一正式驱动退出后的两项只读接续。
6. 当前论文为 v0.58：`paper/main.pdf`、`paper/main.tex`、中文主稿、`paper/visual_review_v58.json`、`paper/audit_v58.json`。v0.58 回退副本已冻结，v0.57 回退不变。
7. ACK5 未晋升，稳定默认未改；真实 Agent 的 CIR／Δ／Π／Π_obs 为空。后续优先对 v0.57／v0.58 同单元 raw 做无新增写入的配对重叠、耗时和分层敏感性分析；不得外推为一般活性或真实任务效果。
'''
(E / 'results/HANDOFF_v58.md').write_text(handoff, encoding='utf-8')

research_log_path = E / 'campaign/research_log.md'
research_entry = f'''\n# 里程碑：写者内 barrier 真实重叠与 v0.58（{NOW}）\n\n- 独立授权61/61后，正式768条、4224次真实写入，每臂384个计分决策，ACK5 0漏拒/0误拒，ACK4 144/48；正式{formal_checks}，独立{independent_checks}，重读{independent['artifact_files_rehashed']:,}文件。\n- 无post-release人工延迟；raw-only与独立审计均观察{overlap_count}/768个close／末块闭区间相交，不冒充指令级同时执行。development 104次写入92/92及103/103、8/16排除正式分母，错误断言保留。\n- CMU/中文v0.58，{visual['pdf_pages']}页，视觉{visual['checks_passed']}/{visual['checks_total']}，联合{audit['checks_passed']}/{audit['checks_total']}。未晋升，真实Agent=null，战役继续。\n'''
if '# 里程碑：写者内 barrier 真实重叠与 v0.58' not in research_log_path.read_text(encoding='utf-8'):
    with research_log_path.open('a', encoding='utf-8') as f:
        f.write(research_entry)
daily_path = E / 'campaign/daily/2026-12-10.md'
daily_entry = f'''\n## v0.58 写者内 barrier 闭合（{NOW[11:16]}）\n\n- 正式768条、4224次真实写入，ACK5零漏拒/零误拒，ACK4 144/48；61/61、{formal_checks}、{independent_checks}通过；实际重叠{overlap_count}/768。CMU/中文v0.58，视觉{visual['checks_passed']}/{visual['checks_total']}，联合{audit['checks_passed']}/{audit['checks_total']}。真实Agent=null。\n'''
if '## v0.58 写者内 barrier 闭合' not in daily_path.read_text(encoding='utf-8'):
    with daily_path.open('a', encoding='utf-8') as f:
        f.write(daily_entry)

qpath = E / 'campaign/queue.json'
queue = load(qpath)
task = next(t for t in queue['tasks'] if t['id'] == 'ast-ack5-barrier-overlap-v58')
task.update(status='completed', completed_at=NOW, attempts=1,
            summary=f'768 records, 4224 real writes; ACK5 zero missed/false over 384 scored decisions per arm, ACK4 144/48; 61/61 preregistration, {formal_checks} formal, {independent_checks} independent; {overlap_count}/768 observed barrier interval intersections; v0.58 audited; unpromoted, real Agent null')
counts = {s: sum(t['status'] == s for t in queue['tasks']) for s in ('completed', 'in_progress', 'pending')}
queue['counts'] = queue['queue_counts'] = counts
queue['updated_at'] = NOW
atomic_json(qpath, queue)
next_task = 'Paired raw-only v0.57/v0.58 comparison: barrier overlap contrast, descriptive uncertainty and timing sensitivity without new gated writes; no ACK5 promotion'
hp = E / 'campaign/heartbeat.json'
heartbeat = load(hp)
heartbeat.update(updated_at=NOW, timestamp=NOW, last_tick=NOW, iteration=max(heartbeat.get('iteration', 94), 95),
                 status='completed_ack5_barrier_overlap_v58_next_paired_raw_analysis', active=[], queue=counts,
                 queue_counts=counts, next_task=next_task,
                 process_recovery={'unexpected_experiment_processes': 0, 'defunct_processes': 0,
                                   'checked_at': NOW, 'action': 'formal driver exited; raw analysis, independent audit and paper release completed; no interrupted writer'})
heartbeat['papers'] = {'cmu_pdf': 'paper/main.pdf', 'cmu_pdf_sha256': sha(R / 'paper/main.pdf'),
                       'cmu_tex_sha256': sha(R / 'paper/main.tex'), 'chinese_sha256': sha(R / '论文初稿_零配合多Agent写时协调.md'),
                       'pages': visual['pdf_pages'], 'version': 'v0.58', 'audit': 'paper/audit_v58.json',
                       'audit_sha256': sha(R / 'paper/audit_v58.json'), 'visual': 'paper/visual_review_v58.json',
                       'visual_sha256': sha(R / 'paper/visual_review_v58.json'),
                       'checks': f"{audit['checks_passed']}/{audit['checks_total']}",
                       'visual_checks': f"{visual['checks_passed']}/{visual['checks_total']}"}
heartbeat['experiment_anchor'] = {'barrier_raw': 'experiments/results/ast_ack5_barrier_overlap/formal01/runs.jsonl',
                                  'barrier_summary': 'experiments/results/ast_ack5_barrier_overlap/formal01/summary.json',
                                  'barrier_independent_audit': 'experiments/results/ast_ack5_barrier_overlap/formal01/INDEPENDENT_AUDIT.json',
                                  'barrier_overlap': f'{overlap_count}/768', 'ack5_promoted': False, 'real_agent': 'all null'}
heartbeat.pop('current_experiment', None)
progress = f'{NOW} v0.58闭合：768条、4224次真实写入，ACK5零漏拒/零误拒，ACK4 144/48；61/61、{formal_checks}、{independent_checks}；实际重叠{overlap_count}/768；未晋升，真实Agent=null'
if not any('v0.58闭合：768条、4224次真实写入' in item for item in heartbeat.setdefault('progress_history', [])):
    heartbeat['progress_history'].append(progress)
atomic_json(hp, heartbeat)
rec_path = E / 'campaign/recovery.json'
recovery = load(rec_path)
recovery.update(updated_at=NOW, task='ast-ack5-barrier-overlap-v58',
                status='completed_ack5_barrier_overlap_v58_next_paired_raw_analysis', active=[], queue=counts,
                next_task=next_task, process_recovery=heartbeat['process_recovery'], papers=heartbeat['papers'])
if progress not in recovery.setdefault('history', []):
    recovery['history'].append(progress)
atomic_json(rec_path, recovery)

payload: dict[str, Path] = {}
def add(arc: str, path: Path) -> None:
    if not path.is_file():
        raise FileNotFoundError(path)
    if arc in payload:
        raise ValueError('duplicate member: ' + arc)
    payload[arc] = path

for arc, path in {'paper/main.pdf': R / 'paper/main.pdf', 'paper/main.tex': R / 'paper/main.tex',
                  'paper/chinese.md': R / '论文初稿_零配合多Agent写时协调.md',
                  'paper/audit_v58.json': R / 'paper/audit_v58.json',
                  'paper/visual_review_v58.json': R / 'paper/visual_review_v58.json',
                  'paper/visual_repeat_v58.json': R / 'paper/visual_repeat_v58.json',
                  'results/MILESTONE_v58.md': E / 'results/MILESTONE_v58.md',
                  'results/HANDOFF_v58.md': E / 'results/HANDOFF_v58.md'}.items():
    add(arc, path)
for page in visual['pages']:
    add(f"paper/preview/page-{page['page']:03d}.png", Path(page['image']))
for path in (sorted((R / 'paper').glob('visual_review_v58_*.json')) +
             sorted((R / 'paper').glob('visual_repeat_v58_*.json')) +
             sorted((R / 'paper').glob('audit_v58_failed*.json'))):
    add('paper/failures/' + path.name, path)
for name in ('PREREGISTRATION.json', 'PREREGISTRATION_AUDIT.json', 'STATIC_PREFLIGHT.json', 'runs.jsonl',
             'summary.json', 'INDEPENDENT_AUDIT.json', 'OVERLAP_TIMING_ANALYSIS.json', 'POSTCHAIN.json',
             'PAPER_UPDATE_PREBUILD.json', 'PAPER_UPDATE.json', 'driver_snapshot.py'):
    add('formal01/' + name, F / name)
for name in ('PREREGISTRATION.json', 'STATIC_PREFLIGHT.json', 'runs.jsonl', 'summary.json',
             'OVERLAP_TIMING_ANALYSIS.json', 'ANALYZER_FAILURE01.json'):
    add('development01/' + name, D / name)
for name in ('ast_ack5_barrier_overlap.py', 'ast_ack5_barrier_overlap_audit.py',
             'analyze_ack5_barrier_overlap.py', 'continue_ack5_barrier_v58.py',
             'update_paper_v58_barrier.py', 'visual_review_v58.py', 'repeat_visual_v58.py',
             'audit_cmu_v58.py', 'finalize_release_v58.py'):
    add('code/' + name, E / 'pipeline' / name)
for path in sorted((E / 'campaign/logs').glob('*barrier*.log')) + sorted((E / 'campaign/logs').glob('paper-v58*.log')):
    add('logs/' + path.name, path)
for name in ('queue.json', 'heartbeat.json', 'recovery.json', 'research_log.md', 'daily/2026-12-10.md'):
    add('campaign/' + name, E / 'campaign' / name)
credential_hits = [arc for arc in payload if any(x in arc.lower() for x in ('.env', 'id_rsa', 'credential', 'cookie', 'secret', 'token'))]
if credential_hits:
    raise RuntimeError(f'credential-like archive paths: {credential_hits}')
entries = []
for arc, path in sorted(payload.items()):
    tier = ('mechanism_raw' if arc.endswith('runs.jsonl') else 'development' if arc.startswith('development')
            else 'code' if arc.startswith('code/') else 'log' if arc.startswith('logs/')
            else 'campaign' if arc.startswith('campaign/') else 'paper' if arc.startswith('paper/') else 'mechanism_audit')
    entries.append({'archive_path': arc, 'source_path': str(path), 'bytes': path.stat().st_size,
                    'sha256': sha(path), 'evidence_tier': tier})
manifest = {'schema': 'ack5-v58-evidence-manifest-v1', 'created_at': NOW, 'payload_files': len(entries),
            'payload_bytes': sum(e['bytes'] for e in entries), 'members': entries,
            'formal_real_gated_writes': 4224, 'development_writes_excluded': 104,
            'observed_barrier_interval_intersections': overlap_count, 'barrier_events': 768,
            'artificial_post_release_delay': False, 'ack5_promoted': False,
            'real_agent': paper_update['real_agent'], 'credential_path_hits': credential_hits,
            'work_tree_not_replaced_by_zip': 'formal01/work'}
manifest_path = O / 'ACK5_V58_EVIDENCE_MANIFEST.json'
dump(manifest_path, manifest)
zip_path = O / 'ACK5_V58_EVIDENCE.zip'
if zip_path.exists():
    raise FileExistsError(zip_path)
with zipfile.ZipFile(zip_path, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as z:
    for entry in entries:
        z.write(payload[entry['archive_path']], entry['archive_path'])
    z.writestr('MANIFEST.json', json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
with zipfile.ZipFile(zip_path) as z:
    bad_crc = z.testzip()
    names = z.namelist()
    assert bad_crc is None and len(names) == len(entries) + 1 and len(set(names)) == len(names)
    assert set(names) == {e['archive_path'] for e in entries} | {'MANIFEST.json'}
    packed_manifest = json.loads(z.read('MANIFEST.json'))
    assert packed_manifest == manifest
    for entry in entries:
        data = z.read(entry['archive_path'])
        assert len(data) == entry['bytes'] and hashlib.sha256(data).hexdigest() == entry['sha256']
verification = {'schema': 'ack5-v58-evidence-verification-v1', 'created_at': NOW, 'status': 'passed',
                'zip': str(zip_path), 'zip_bytes': zip_path.stat().st_size, 'zip_sha256': sha(zip_path),
                'payload_members_reread': len(entries), 'manifest_reread': True, 'crc': 'passed',
                'member_set': 'exact', 'all_member_bytes_and_sha256': 'passed',
                'ack5_promoted': False, 'real_agent': paper_update['real_agent']}
dump(O / 'ACK5_V58_EVIDENCE_VERIFICATION.json', verification)
print(json.dumps({'status': 'passed', 'version': 'v0.58', 'formal_checks': formal_checks,
                  'independent_checks': independent_checks, 'overlap': f'{overlap_count}/768',
                  'paper_pdf_sha256': sha(R / 'paper/main.pdf'), 'paper_tex_sha256': sha(R / 'paper/main.tex'),
                  'chinese_sha256': sha(R / '论文初稿_零配合多Agent写时协调.md'),
                  'joint_audit_sha256': sha(R / 'paper/audit_v58.json'),
                  'zip': str(zip_path), 'zip_members': len(entries) + 1,
                  'zip_bytes': zip_path.stat().st_size, 'zip_sha256': sha(zip_path),
                  'payload_reread': f"{len(entries)}/{len(entries)}", 'real_agent': 'all null'}, ensure_ascii=False, indent=2))
