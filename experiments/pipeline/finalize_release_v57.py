#!/usr/bin/env python3
"""Finalize v0.57 rollback, campaign state, milestone and verified evidence ZIP."""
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
O = E / 'results/ast_ack5_adversarial_scale'
F = O / 'formal02'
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
visual, audit = load(R / 'paper/visual_review_v57.json'), load(R / 'paper/audit_v57.json')
analysis = load(F / 'OVERLAP_TIMING_ANALYSIS.json')
assert summary['status'] == 'passed' and summary['checks_passed'] == summary['checks_total'] == 3851
assert independent['status'] == 'passed' and independent['checks_passed'] == independent['checks_total'] == 13516
assert visual['status'] == 'passed' and visual['checks_passed'] == visual['checks_total']
assert audit['status'] == 'passed' and audit['checks_passed'] == audit['checks_total']
for path, key in ((R / 'paper/main.pdf', 'pdf'), (R / 'paper/main.tex', 'tex'),
                  (R / '论文初稿_零配合多Agent写时协调.md', 'chinese'),
                  (R / 'paper/visual_review_v57.json', 'visual')):
    if sha(path) != audit['artifact_hashes'][key]:
        raise RuntimeError(f'joint-audit artifact mismatch: {path}')
if visual['pdf_sha256'] != sha(R / 'paper/main.pdf') or analysis['raw_runs_sha256'] != sha(F / 'runs.jsonl'):
    raise RuntimeError('visual/raw binding mismatch')

rollbacks = {R / 'paper/main_v57.pdf': R / 'paper/main.pdf',
             R / 'paper/main_v57.tex': R / 'paper/main.tex',
             E / 'results/chinese_draft_v57.md': R / '论文初稿_零配合多Agent写时协调.md'}
for destination, source in rollbacks.items():
    if destination.exists():
        if sha(destination) != sha(source):
            raise RuntimeError(f'existing rollback mismatch: {destination}')
    else:
        shutil.copy2(source, destination)
    if sha(destination) != sha(source):
        raise RuntimeError(f'rollback mismatch: {destination}')

paper_update = {
    'schema': 'paper-v57-release-v1', 'created_at': NOW, 'status': 'passed', 'version': 'v0.57',
    'cmu': {'path': 'paper/main.pdf', 'pages': visual['pdf_pages'], 'sha256': sha(R / 'paper/main.pdf'),
            'tex_sha256': sha(R / 'paper/main.tex'), 'build_log': visual['campaign_build_log'],
            'build_diagnostics': visual['build_diagnostics']},
    'chinese': {'path': '论文初稿_零配合多Agent写时协调.md', 'sha256': sha(R / '论文初稿_零配合多Agent写时协调.md')},
    'visual': {'path': 'paper/visual_review_v57.json', 'checks': f"{visual['checks_passed']}/{visual['checks_total']}",
               'sha256': sha(visual_path := R / 'paper/visual_review_v57.json'),
               'pages': [p['page'] for p in visual['pages']], 'geometry_pages': visual['pdf_pages']},
    'joint_audit': {'path': 'paper/audit_v57.json', 'checks': f"{audit['checks_passed']}/{audit['checks_total']}",
                    'sha256': sha(R / 'paper/audit_v57.json')},
    'mechanism': {'seed': 2026121030, 'raw_records': 768, 'real_gated_writes': 4224,
                  'scored_decisions_per_arm': 384, 'writes_per_arm': 2112,
                  'ack5_missed_refusal': 0, 'ack5_false_refusal': 0,
                  'ack4_missed_refusal': 144, 'ack4_false_refusal': 48,
                  'formal_checks': '3851/3851', 'independent_checks': '13516/13516',
                  'artifact_files_rehashed': independent['artifact_files_rehashed'],
                  'raw_sha256': sha(F / 'runs.jsonl'), 'summary_sha256': sha(F / 'summary.json'),
                  'independent_audit_sha256': sha(F / 'INDEPENDENT_AUDIT.json'),
                  'overlap_analysis_sha256': sha(F / 'OVERLAP_TIMING_ANALYSIS.json')},
    'observed_overlap': {'windows': analysis['required_partial_peer_windows'],
                         'interval_intersections': analysis['observed_interval_intersections'],
                         'records_with_intersection': analysis['records_with_at_least_one_intersection'],
                         'interpretation': analysis['interpretation']},
    'development': {'development01': 'zero gated writes; constant-key transform failure preserved',
                    'development02': '32 writes; 51/51; excluded from formal denominator',
                    'formal01': 'zero gated writes; parse-error trailing-newline transform failure preserved',
                    'auditor_failure_chain': 'mistaken path/owner-column edit, tuple-key serialization failure and 12748/13516 report preserved; final explicit five-column schema audit passes; raw unchanged'},
    'rollbacks': {str(p.relative_to(R)): sha(p) for p in rollbacks},
    'v56_rollback_unchanged': True, 'ack5_promoted': False, 'stable_default_modified': False,
    'real_agent': {'execution_ready': False, 'cir': None, 'delta': None, 'pi': None, 'pi_obs': None},
    'scope': 'Selected lexical cases, two finite schedule families, three/four writers and 1/16/64 lease rows; no arbitrary-schedule, population or real-Agent claim.',
}
dump(F / 'PAPER_UPDATE.json', paper_update)

milestone = f'''# v0.57 里程碑：ACK5 对抗交叉调度与租约规模交互

时间：{NOW}

## 新实测

- 固定 seed=`2026121030`；独立预注册 **60/60**，16 个新鲜静态差分符合预言。正式 **768 条记录、4,224 次真实 `LD_PRELOAD` 写入**，覆盖非同步 open、分块写入、OCC 重试、3／4 写者、四种 API 与 1／16／64 租约行。
- 每臂 **2,112 次写入、384 个计分决策**。ACK5：240 应拒、144 放行、**0 漏拒、0 误拒**；ACK4 保留预注册 **144 漏拒、48 误拒**。每臂 768 个 stale OCC 不进入 AST 冲突评分。
- 正式检查 **3851/3851**；独立审计 **13516/13516**，重读 **{independent['artifact_files_rehashed']:,}** 个证据文件，新增写入为 0。
- raw-only 分析观察 **{analysis['observed_interval_intersections']:,}/{analysis['required_partial_peer_windows']:,}** 个 close／末块闭区间相交；只作描述，不等同指令级同时执行。

## 失败保留与论文

- development01 常量 key 变换漏删赋值、formal01 parse-error 漏末尾换行，均在 0 次写入时停止；development02 的 32 次写入、51/51 不进入正式分母。审计器 path／owner 列误改、tuple-key 序列化失败及 **12748/13516** 报告均保留；最终显式五列 schema 审计只修审计器，raw 未改。
- CMU／中文升级 **v0.57**；CMU **{visual['pdf_pages']} 页**，构建与全页几何通过，定向视觉 **{visual['checks_passed']}/{visual['checks_total']}**，联合审计 **{audit['checks_passed']}/{audit['checks_total']}**。
- 结论只覆盖八类案例、两类有限调度、3／4 写者和三层租约规模；不是总体显著性、任意调度活性、ACK5 晋升或真实 Agent 结果。真实 Agent 全部指标为空。

## 关键哈希

- raw：`{sha(F / 'runs.jsonl')}`
- summary：`{sha(F / 'summary.json')}`
- 独立审计：`{sha(F / 'INDEPENDENT_AUDIT.json')}`
- 重叠分析：`{sha(F / 'OVERLAP_TIMING_ANALYSIS.json')}`
- CMU PDF：`{sha(R / 'paper/main.pdf')}`
- CMU TeX：`{sha(R / 'paper/main.tex')}`
- 中文：`{sha(R / '论文初稿_零配合多Agent写时协调.md')}`
- 视觉：`{sha(R / 'paper/visual_review_v57.json')}`
- 联合审计：`{sha(R / 'paper/audit_v57.json')}`
'''
(E / 'results/MILESTONE_v57.md').write_text(milestone, encoding='utf-8')

handoff = f'''# v0.57 复现与接续说明

1. 正式入口：`experiments/results/ast_ack5_adversarial_scale/formal02/PREREGISTRATION.json`；独立授权 `PREREGISTRATION_AUDIT.json` 为 60/60，先于正式写入。
2. 机制 raw：`formal02/runs.jsonl`，768 条 JSONL、4,224 次真实写入；summary 为 3851/3851。完整工作树在 `formal02/work`，增量 ZIP 不替代该工作树。
3. 独立审计：`formal02/INDEPENDENT_AUDIT.json`，13516/13516，重读 {independent['artifact_files_rehashed']:,} 个文件且不新增写入。
4. `OVERLAP_TIMING_ANALYSIS.json` 只从 raw 重算 close／末块时间窗和配对耗时，新增写入为 0；实际区间相交不冒充指令级同时执行。
5. development01 与 formal01 都是预写入驱动失败，各保留 driver snapshot 和失败报告；development02 的 32 次写入、51/51 排除正式分母。`AUDITOR_FAILURE_RECLASSIFICATION.json`、两轮失败报告和各版审计器快照保留列误改与序列化失败，最终 13516/13516 不覆盖历史。
6. 当前论文为 v0.57：`paper/main.pdf`、`paper/main.tex`、中文主稿、`paper/visual_review_v57.json`、`paper/audit_v57.json`。v0.57 回退副本已冻结，v0.56 回退不变。
7. ACK5 未晋升，稳定默认未改；真实 Agent 的 CIR／Δ／Π／Π_obs 为空。若实际闭区间相交仍为 0，后续优先用写者内 barrier 同步 close／末块，再检验真实重叠与租约规模；不得外推为一般活性或真实任务效果。
'''
(E / 'results/HANDOFF_v57.md').write_text(handoff, encoding='utf-8')

research_log_path = E / 'campaign/research_log.md'
research_entry = f'''\n# 里程碑：ACK5 对抗交叉调度×租约规模与 v0.57（{NOW}）\n\n- 两次预写入驱动失败均保留且为0次门禁写入；development02 32次写入51/51，排除正式分母。独立授权60/60后，正式768条、4224次真实写入，每臂384个计分决策，ACK5 0漏拒/0误拒，ACK4 144/48；正式3851/3851，独立13516/13516，重读{independent['artifact_files_rehashed']:,}文件。\n- raw-only重叠分析{analysis['observed_interval_intersections']:,}/{analysis['required_partial_peer_windows']:,}，不冒充指令级同时执行。CMU/中文v0.57，{visual['pdf_pages']}页，视觉{visual['checks_passed']}/{visual['checks_total']}，联合{audit['checks_passed']}/{audit['checks_total']}。未晋升，真实Agent=null，战役继续。\n'''
if '# 里程碑：ACK5 对抗交叉调度×租约规模与 v0.57' not in research_log_path.read_text(encoding='utf-8'):
    with research_log_path.open('a', encoding='utf-8') as f:
        f.write(research_entry)
daily_path = E / 'campaign/daily/2026-12-10.md'
daily_entry = f'''\n## v0.57 对抗交叉调度与租约规模闭合（{NOW[11:16]}）\n\n- 正式768条、4224次真实写入，ACK5每臂384个计分决策零漏拒/零误拒，ACK4 144/48；60/60、3851/3851、13516/13516通过。CMU/中文v0.57，视觉{visual['checks_passed']}/{visual['checks_total']}，联合{audit['checks_passed']}/{audit['checks_total']}。真实Agent=null。\n'''
if '## v0.57 对抗交叉调度与租约规模闭合' not in daily_path.read_text(encoding='utf-8'):
    with daily_path.open('a', encoding='utf-8') as f:
        f.write(daily_entry)

qpath = E / 'campaign/queue.json'
queue = load(qpath)
task = next(t for t in queue['tasks'] if t['id'] == 'ast-ack5-adversarial-scale-v57')
task.update(status='completed', completed_at=NOW, attempts=1,
            summary='768 records, 4224 real writes; ACK5 zero missed/false over 384 scored decisions per arm, ACK4 144/48; 60/60 preregistration, 3851/3851 formal, 13516/13516 independent; raw overlap analysis and v0.57 audited; unpromoted, real Agent null')
counts = {s: sum(t['status'] == s for t in queue['tasks']) for s in ('completed', 'in_progress', 'pending')}
queue['counts'] = queue['queue_counts'] = counts
queue['updated_at'] = NOW
atomic_json(qpath, queue)
next_task = 'Add barrier-synchronized close/final-chunk overlap with bounded lease scales; preserve v0.57 anchors and keep real-Agent cells null'
hp = E / 'campaign/heartbeat.json'
heartbeat = load(hp)
heartbeat.update(updated_at=NOW, timestamp=NOW, last_tick=NOW, iteration=max(heartbeat.get('iteration', 91), 92),
                 status='completed_ack5_adversarial_scale_v57_next_barrier_overlap', active=[], queue=counts,
                 queue_counts=counts, next_task=next_task,
                 process_recovery={'unexpected_experiment_processes': 0, 'defunct_processes': 0,
                                   'checked_at': NOW, 'action': 'formal matrix, independent audit and paper release completed; no interrupted writer'})
heartbeat['papers'] = {'cmu_pdf': 'paper/main.pdf', 'cmu_pdf_sha256': sha(R / 'paper/main.pdf'),
                       'cmu_tex_sha256': sha(R / 'paper/main.tex'), 'chinese_sha256': sha(R / '论文初稿_零配合多Agent写时协调.md'),
                       'pages': visual['pdf_pages'], 'version': 'v0.57', 'audit': 'paper/audit_v57.json',
                       'audit_sha256': sha(R / 'paper/audit_v57.json'), 'visual': 'paper/visual_review_v57.json',
                       'visual_sha256': sha(R / 'paper/visual_review_v57.json'),
                       'checks': f"{audit['checks_passed']}/{audit['checks_total']}",
                       'visual_checks': f"{visual['checks_passed']}/{visual['checks_total']}"}
heartbeat['experiment_anchor'] = {'adversarial_raw': 'experiments/results/ast_ack5_adversarial_scale/formal02/runs.jsonl',
                                  'adversarial_summary': 'experiments/results/ast_ack5_adversarial_scale/formal02/summary.json',
                                  'adversarial_independent_audit': 'experiments/results/ast_ack5_adversarial_scale/formal02/INDEPENDENT_AUDIT.json',
                                  'ack5_promoted': False, 'real_agent': 'all null'}
if not any('v0.57闭合：768条、4224次真实写入' in item for item in heartbeat.setdefault('progress_history', [])):
    heartbeat['progress_history'].append(f'{NOW} v0.57闭合：768条、4224次真实写入，ACK5每臂384决策0漏拒/0误拒，ACK4 144/48；60/60、3851/3851、13516/13516；未晋升，真实Agent=null')
atomic_json(hp, heartbeat)
rec_path = E / 'campaign/recovery.json'
recovery = load(rec_path)
recovery.update(updated_at=NOW, task='ast-ack5-adversarial-scale-v57',
                status='completed_ack5_adversarial_scale_v57_next_barrier_overlap', active=[], queue=counts,
                next_task=next_task, process_recovery=heartbeat['process_recovery'], papers=heartbeat['papers'])
if heartbeat['progress_history'][-1] not in recovery.setdefault('history', []):
    recovery['history'].append(heartbeat['progress_history'][-1])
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
                  'paper/audit_v57.json': R / 'paper/audit_v57.json',
                  'paper/visual_review_v57.json': R / 'paper/visual_review_v57.json',
                  'paper/visual_repeat_v57.json': R / 'paper/visual_repeat_v57.json',
                  'paper/visual_review_v57_layout01.json': R / 'paper/visual_review_v57_layout01.json',
                  'paper/visual_review_v57_pending02.json': R / 'paper/visual_review_v57_pending02.json',
                  'results/MILESTONE_v57.md': E / 'results/MILESTONE_v57.md',
                  'results/HANDOFF_v57.md': E / 'results/HANDOFF_v57.md'}.items():
    add(arc, path)
for page in visual['pages']:
    add(f"paper/preview/page-{page['page']:03d}.png", Path(page['image']))
for name in ('PREREGISTRATION.json', 'PREREGISTRATION_AUDIT.json', 'STATIC_PREFLIGHT.json', 'runs.jsonl',
             'summary.json', 'INDEPENDENT_AUDIT.json', 'OVERLAP_TIMING_ANALYSIS.json',
             'AUDITOR_PRE_FULL_FIX.json', 'auditor_prereg_snapshot.py',
             'AUDITOR_FAILURE_RECLASSIFICATION.json', 'INDEPENDENT_AUDIT_FAILED01.json',
             'INDEPENDENT_AUDIT_FAILED02.json', 'auditor_full_failed01_snapshot.py',
             'auditor_full_failed02_snapshot.py',
             'PAPER_UPDATE_PREBUILD.json', 'PAPER_UPDATE.json'):
    add('formal02/' + name, F / name)
add('development01/DEVELOPMENT_FAILURE_ANALYSIS.json', O / 'development01/DEVELOPMENT_FAILURE_ANALYSIS.json')
add('development01/driver_snapshot.py', O / 'development01/driver_snapshot.py')
add('formal01/PREREGISTRATION_FAILURE.json', O / 'formal01/PREREGISTRATION_FAILURE.json')
add('formal01/driver_snapshot.py', O / 'formal01/driver_snapshot.py')
for name in ('PREREGISTRATION.json', 'STATIC_PREFLIGHT.json', 'runs.jsonl', 'summary.json'):
    add('development02/' + name, O / 'development02' / name)
for name in ('ast_ack5_adversarial_scale.py', 'ast_ack5_adversarial_scale_audit.py',
             'analyze_ack5_adversarial_scale.py', 'update_paper_v57_ack5_adversarial.py',
             'visual_review_v57.py', 'audit_cmu_v57.py', 'finalize_release_v57.py'):
    add('code/' + name, E / 'pipeline' / name)
for path in sorted((E / 'campaign/logs').glob('*v57*.log')) + sorted((E / 'campaign/logs').glob('ack5-adversarial-*.log')):
    add('logs/' + path.name, path)
for name in ('queue.json', 'heartbeat.json', 'recovery.json', 'research_log.md', 'daily/2026-12-10.md'):
    add('campaign/' + name, E / 'campaign' / name)
credential_hits = [arc for arc in payload if any(x in arc.lower() for x in ('.env', 'id_rsa', 'credential', 'cookie', 'secret', 'token'))]
if credential_hits:
    raise RuntimeError(f'credential-like archive paths: {credential_hits}')
entries = []
for arc, path in sorted(payload.items()):
    tier = ('mechanism_raw' if arc.endswith('runs.jsonl') else 'development' if arc.startswith(('development', 'formal01'))
            else 'code' if arc.startswith('code/') else 'log' if arc.startswith('logs/')
            else 'campaign' if arc.startswith('campaign/') else 'paper' if arc.startswith('paper/') else 'mechanism_audit')
    entries.append({'archive_path': arc, 'source_path': str(path), 'bytes': path.stat().st_size,
                    'sha256': sha(path), 'evidence_tier': tier})
manifest = {'schema': 'ack5-v57-evidence-manifest-v1', 'created_at': NOW, 'payload_files': len(entries),
            'payload_bytes': sum(e['bytes'] for e in entries), 'members': entries,
            'formal_real_gated_writes': 4224, 'development_writes_excluded': 32,
            'prewrite_failure_attempts': ['development01', 'formal01'], 'ack5_promoted': False,
            'real_agent': paper_update['real_agent'], 'credential_path_hits': credential_hits,
            'work_tree_not_replaced_by_zip': 'formal02/work'}
manifest_path = O / 'ACK5_V57_EVIDENCE_MANIFEST.json'
dump(manifest_path, manifest)
zip_path = O / 'ACK5_V57_EVIDENCE.zip'
if zip_path.exists():
    raise FileExistsError(zip_path)
with zipfile.ZipFile(zip_path, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as z:
    for entry in entries:
        z.write(entry['source_path'], entry['archive_path'])
    z.write(manifest_path, 'ACK5_V57_EVIDENCE_MANIFEST.json')
with zipfile.ZipFile(zip_path) as z:
    bad_crc = z.testzip()
    names = z.namelist()
    mismatches = []
    for entry in entries:
        data = z.read(entry['archive_path'])
        if len(data) != entry['bytes'] or hashlib.sha256(data).hexdigest() != entry['sha256']:
            mismatches.append(entry['archive_path'])
    manifest_ok = hashlib.sha256(z.read('ACK5_V57_EVIDENCE_MANIFEST.json')).hexdigest() == sha(manifest_path)
    expected_names = {e['archive_path'] for e in entries} | {'ACK5_V57_EVIDENCE_MANIFEST.json'}
    exact = set(names) == expected_names and len(names) == len(expected_names)
verification = {'schema': 'ack5-v57-evidence-verification-v1', 'created_at': NOW,
                'status': 'passed' if bad_crc is None and not mismatches and manifest_ok and exact else 'failed',
                'zip': str(zip_path), 'zip_bytes': zip_path.stat().st_size, 'zip_sha256': sha(zip_path),
                'payload_files_rehashed': len(entries) - len(mismatches), 'payload_files_expected': len(entries),
                'manifest_sha256': sha(manifest_path), 'manifest_reread_ok': manifest_ok,
                'crc_failure': bad_crc, 'hash_mismatches': mismatches, 'exact_member_set': exact,
                'archive_members': len(names), 'real_gated_writes_added_by_packaging': 0}
dump(O / 'ACK5_V57_EVIDENCE_VERIFICATION.json', verification)
if verification['status'] != 'passed':
    raise RuntimeError('evidence ZIP verification failed')
print(json.dumps({'status': 'passed', 'version': 'v0.57', 'queue': counts,
                  'paper_update': str(F / 'PAPER_UPDATE.json'), 'evidence_zip': str(zip_path),
                  'zip_bytes': verification['zip_bytes'], 'zip_sha256': verification['zip_sha256'],
                  'payload_rehashed': f"{len(entries)}/{len(entries)}",
                  'verification': str(O / 'ACK5_V57_EVIDENCE_VERIFICATION.json')}, ensure_ascii=False, indent=2))
